"""Immutable per-call market context; never shared between requests or workers."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from radar.careers import active_pack, load_pack

if TYPE_CHECKING:
    from radar.analysis import AnalysisScope


@dataclass(frozen=True)
class QueryContext:
    filters: tuple[tuple[str, str | int | float], ...]
    analysis_scope: AnalysisScope | None = None

    def values(self):
        return dict(self.filters)


CURRENT_QUERY: ContextVar[QueryContext | None] = ContextVar("radar_query", default=None)
FILTERS = {"geo_scope", "market_id", "max_age_days", "area", "seniority", "work_mode", "min_salary", "max_salary",
           "source", "skill", "work_days", "search", "relevance_tier", "profile_mode", "place", "near", "radius_km",
           "include_applied", "include_hidden", "sector", "exclude_sector"}


def resolve_context(values: dict, base: QueryContext | None = None) -> QueryContext:
    result = base.values() if base else {"market_id": active_pack().id, "relevance_tier": "market",
                                       "include_applied": False, "include_hidden": False}
    market = values.get("market_id") or result["market_id"]
    load_pack(market)
    if market != result["market_id"]:
        result = {k: v for k, v in result.items() if k not in {"area", "skill", "profile_mode"}}
    result["market_id"] = market
    for key in FILTERS - {"market_id"}:
        if key in values and values[key] is not None:
            value = values[key]
            if key in {"include_applied", "include_hidden"} and not isinstance(value, bool):
                raise ValueError(f"Filtro booleano inválido: {key}")
            if not isinstance(value, (str, int, float)):
                raise ValueError(f"Filtro inválido: {key}")
            result[key] = value
    if "max_age_days" in result:
        result["max_age_days"] = int(result["max_age_days"])
        if not 1 <= result["max_age_days"] <= 365:
            raise ValueError("Antigüedad inválida")
    for key in ("min_salary", "max_salary"):
        if key in result and result[key] != "":
            result[key] = float(result[key])
            if result[key] < 0:
                raise ValueError("Sueldo inválido")
    if result.get("min_salary", "") != "" and result.get("max_salary", "") != "" and result["min_salary"] > result["max_salary"]:
        raise ValueError("El mínimo no puede superar el máximo")
    return QueryContext(tuple(sorted(result.items())))


def ui_context(context: dict | None) -> QueryContext | None:
    context = context or {}
    analysis = context.get("analysis")
    if context.get("screen") == "analysis" and isinstance(analysis, dict) and isinstance(analysis.get("scope"), dict):
        from radar.analysis import AnalysisScope

        screen_scope = AnalysisScope.model_validate(analysis["scope"])
        values = screen_scope.model_dump(include=FILTERS)
        values["place"] = screen_scope.district or ""
        radar = context.get("radar")
        if screen_scope.radius_km is not None and isinstance(radar, dict):
            values.update(near=radar.get("center") or "", radius_km=screen_scope.radius_km)
        query = resolve_context(values)
        return QueryContext(query.filters, screen_scope)
    filters = context.get("filters") or {}
    if not isinstance(filters, dict) or not filters.get("market_id"):
        return None
    geo = {"place": context.get("district") or ""}
    radar = context.get("radar")
    if context.get("mode") == "radar" and isinstance(radar, dict):
        geo = {"place": "", "near": radar.get("center") or "", "radius_km": float(radar.get("radiusKm", 5))}
    return resolve_context({"max_age_days": 7, **geo, **filters})


@contextmanager
def using_query(context: QueryContext | None):
    token = CURRENT_QUERY.set(context)
    try:
        yield
    finally:
        CURRENT_QUERY.reset(token)
