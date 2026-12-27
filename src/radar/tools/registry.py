"""Registro base y decorador `@tool` compartido por las familias de herramientas de Radar."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache, wraps
from typing import Any, get_type_hints

from pydantic import create_model

from radar.freshness import DEFAULT_MAX_AGE_DAYS


@cache
def _argument_model(name: str, fn: Callable[..., dict]):
    annotations = get_type_hints(fn)
    fields = {
        key: (
            annotations.get(key, param.annotation if param.annotation is not inspect.Parameter.empty else Any),
            ... if param.default is inspect.Parameter.empty else param.default,
        )
        for key, param in inspect.signature(fn).parameters.items()
    }
    return create_model(f"{name}_args", **fields)  # type: ignore[call-overload]


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    fn: Callable[..., dict]
    write: bool
    chat: bool  # expuesta al agente de chat de la app

    def json_schema(self) -> dict[str, Any]:
        """Esquema JSON de los parámetros, derivado de la firma de la función."""
        schema = _argument_model(self.name, self.fn).model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
            # El modelo decide qué omitir por `required` (o su ausencia), no por el valor por defecto:
            # Tool.call() ya lo aplica al ejecutar. Quitarlo ahorra bytes en cada mensaje sin cambiar nada.
            prop.pop("default", None)
            any_of = prop.get("anyOf")
            if isinstance(any_of, list) and len(any_of) == 2 and {"type": "null"} in any_of:
                non_null = next(item for item in any_of if item != {"type": "null"})
                prop.pop("anyOf")
                prop.update(non_null)
        return schema

    def call(self, arguments: dict[str, Any]) -> dict:
        """Valida los argumentos contra la firma (tipos y requeridos) y ejecuta."""
        parsed = _argument_model(self.name, self.fn)(**arguments)
        return self.fn(**parsed.model_dump(exclude_unset=True))


REGISTRY: dict[str, Tool] = {}

MARKET_LOOKUPS = frozenset({"get_job_details", "compare_jobs", "get_interview_dossier"})
MARKET_READS = MARKET_LOOKUPS | frozenset({
    "search_saved_jobs", "get_market_summary", "list_recommended_jobs", "get_today_feed",
    "find_jobs_near", "get_skill_demand",
    "get_market_breakdown", "get_place_profile", "compare_places", "get_salary_stats",
    "plan_learning", "get_skill_impact", "audit_classification", "analyze_market",
})


def _market_reader(fn):
    from radar.query_context import CURRENT_QUERY, resolve_context, using_query

    signature = inspect.signature(fn)

    @wraps(fn)
    def scoped(*args, **kwargs):
        market_id = kwargs.pop("market_id", None)
        supplied = dict(signature.bind_partial(*args, **kwargs).arguments)
        # Feed salary is a soft ranking override, not an SQL exclusion of unlisted pay.
        if fn.__name__ in {'get_today_feed', 'list_recommended_jobs'}:
            supplied.pop('min_salary', None)
        if fn.__name__ in {"find_jobs_near", "compare_places"}:
            supplied["place"] = ""
            supplied["near"] = ""
        base = CURRENT_QUERY.get()
        if "max_age_days" not in supplied and not (base and "max_age_days" in base.values()):
            parameter = signature.parameters.get("max_age_days")
            supplied["max_age_days"] = parameter.default if parameter else DEFAULT_MAX_AGE_DAYS
        scope = resolve_context({**supplied, "market_id": market_id}, base)
        bound = signature.bind_partial(*args, **kwargs)
        for name, value in scope.values().items():
            if name == 'min_salary' and fn.__name__ in {'get_today_feed', 'list_recommended_jobs'}:
                continue
            if name == "place" and fn.__name__ == "find_jobs_near":
                continue
            if name in signature.parameters:
                bound.arguments[name] = None if value == "" else value
        with using_query(scope):
            result = fn(*bound.args, **bound.kwargs)
        if fn.__name__ in MARKET_LOOKUPS:
            return {**result, "classification_market_id": scope.values()["market_id"]}
        return {**result, "query_context": scope.values()}

    scoped.__signature__ = signature.replace(parameters=[*signature.parameters.values(),
        inspect.Parameter("market_id", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=str | None)])
    return scoped


def tool(*, write: bool = False, chat: bool = True):
    def register(fn: Callable[..., dict]) -> Callable[..., dict]:
        if fn.__name__ in MARKET_READS:
            fn = _market_reader(fn)
        REGISTRY[fn.__name__] = Tool(
            fn.__name__, inspect.getdoc(fn) or fn.__name__, fn, write, chat
        )
        return fn

    return register


def chat_tools() -> list[Tool]:
    return [t for t in REGISTRY.values() if t.chat]


# Legacy MCP calls remain available for clients migrating to search_saved_jobs and analyze_market.
MCP_LEGACY_TOOLS = frozenset({"get_today_feed", "find_jobs_near", "get_market_breakdown", "get_skill_demand",
                             "get_salary_stats", "get_place_profile"})

# Superficie curada para el servidor MCP externo (Antigravity, Claude Code, etc.).
# Excluye herramientas acopladas a la UI web (get_help, get_setup_status, cv_doc_*, memoria del chat interno),
# alias duplicados (get_user_profile, get_my_profile, plan_learning, get_skill_impact,
# get_market_summary, list_recommended_jobs) y escrituras administrativas pesadas sin tarjeta de confirmación.
MCP_TOOLS: frozenset[str] = frozenset({
    # War-Room, exploración y detalle de ofertas (con fit integrado)
    "get_interview_dossier",
    "get_today_feed",
    "search_saved_jobs",
    "find_jobs_near",
    "get_job_details",
    "compare_jobs",
    # Seguimiento e Inbox
    "track_job_application",
    "update_process",
    "list_company_vetoes",
    "manage_company_veto",
    "favorite_job",
    "propose_inbox_action",
    "change_inbox",
    "list_favorites",
    "list_active_processes",
    "list_job_applications",
    "import_job_url",
    # CV y perfil
    "get_my_cv",
    "update_cv",
    "update_profile_fields",
    # Inteligencia de mercado y SQL
    "analyze_market",
    "get_market_breakdown",
    "get_skill_demand",
    "get_salary_stats",
    "get_place_profile",
    "run_readonly_sql",
    # Diagnóstico
    "health",
})


def mcp_tools() -> list[Tool]:
    return [t for t in REGISTRY.values() if t.name in MCP_TOOLS]


# Grupos que el chat carga bajo demanda con `load_tools`: sus esquemas pesan en cada mensaje y casi nunca
# se usan. Las herramientas fuera de estos grupos (mercado, ofertas, seguimiento, memoria) van siempre.
TOOL_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "bandeja": ("revisar favoritos y proponer quitar ★, ocultar, restaurar o registrar que ya postulaste",
                ("list_favorites", "change_inbox")),
    "analitica": ("comparar ofertas o zonas y analizar el mercado",
                  ("get_screen_analysis", "compare_jobs", "compare_places", "get_place_profile", "get_salary_stats", "get_skill_demand", "plan_learning")),
    "cv": ("consultar la trayectoria factual",
           ("get_my_cv",)),
    "historial": ("buscar conversaciones y consultar memoria",
                  ("get_user_memory", "search_past_conversations", "remember_user")),
    "perfil": ("ver o editar el perfil, la línea profesional y la carrera activa",
               ("get_my_profile", "update_profile_fields", "record_career_event", "get_career_timeline",
                "list_career_tracks", "set_career_track")),
    "sistema": ("estado, configuración y mantenimiento del sistema, captura puntual o amplia de mercado, evolución histórica y auditoría de áreas",
                ("audit_classification", "reclassify_jobs", "refresh_market", "exhaustive_market_capture", "get_refresh_status",
                 "get_system_status", "get_setup_status", "get_market_history",
                 "set_refresh_schedule", "run_maintenance")),
}


def group_of(name: str) -> str | None:
    return next((group for group, (_, names) in TOOL_GROUPS.items() if name in names), None)
