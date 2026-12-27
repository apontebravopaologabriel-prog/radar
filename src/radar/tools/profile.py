"""Herramientas de perfil, memoria, carreras y seguimiento de postulaciones."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from radar.agent.history import search_conversations
from radar.agent.memory import save_memory, search_memories
from radar.careers import CareerPackError, list_packs, load_pack, save_custom_pack
from radar.cv import profile_edit
from radar.db.queries import (
    applications,
    career_timeline,
    change_favorites,
    get_job,
    get_profile,
    list_favorite_jobs,
    set_job_user_status,
)
from radar.db.repository import (
    add_career_event,
    save_profile,
    set_application_archive,
    track_application,
    untrack_application,
)
from radar.inbox import (
    INBOX_LABELS,
    InboxAction,
    InboxBatch,
    apply_inbox,
    preview_inbox,
    propose_inbox,
)
from radar.settings import get_setting, set_setting
from radar.tools.registry import tool


@tool(chat=False)
def get_user_profile() -> dict:
    """Devuelve el perfil separado de las estadísticas del mercado."""
    return {"profile": get_profile()}


@tool()
def get_user_memory(query: str = "", limit: int = 8) -> dict:
    """Busca memoria durable aprobada por la persona. No incluye el historial completo del chat."""
    return {"memories": search_memories(query, min(max(limit, 1), 20))}


@tool()
def search_past_conversations(query: str, limit: int = 5) -> dict:
    """Busca en tus conversaciones anteriores con el agente (todas las palabras de `query`) y devuelve título, fecha y
    fragmentos. Úsala cuando digan «como hablamos», «lo de ayer» o pidan retomar algo; no cargues conversaciones enteras."""
    return {"conversations": search_conversations(query, limit)}


@tool(write=True)
def remember_user(topic_key: str, content: str, memory_type: str = "preference") -> dict:
    """Guarda una preferencia, meta o decisión durable después de que la persona la confirme."""
    return {"memory": save_memory(content, topic_key=topic_key, memory_type=memory_type, source="chat")}


@tool()
def get_my_profile() -> dict:
    """Tu perfil completo tal como lo ve la persona en Ajustes: nombre, titular, resumen, distrito de casa, contacto,
    formación, áreas objetivo, lugares, modalidades y skills con su nivel, más qué le falta y por qué importa. Úsala
    antes de editar algo, para partir de lo que hay."""
    return profile_edit.get_full()


@tool(write=True)
def update_profile_fields(
    name: str | None = None,
    headline: str | None = None,
    summary: str | None = None,
    home_district: str | None = None,
    education: str | None = None,
    contact: dict[str, str] | None = None,
    areas: list[str] | None = None,
    areas_add: list[str] | None = None,
    areas_remove: list[str] | None = None,
    locations: list[str] | None = None,
    locations_add: list[str] | None = None,
    locations_remove: list[str] | None = None,
    work_modes: list[str] | None = None,
    skills: dict[str, str] | None = None,
) -> dict:
    """Edita SOLO los campos que pases del perfil (lo que se ve y edita en Ajustes); lo demás no se toca. Pasa
    únicamente lo que la persona pidió cambiar y con lo que ella dijo: nunca inventes datos ni niveles. Escalares:
    name, headline, summary, home_district (distrito de casa), education; un texto vacío borra el campo (no name).
    contact: {email, phone, linkedin, location} (fusiona; vacío quita ese dato). Listas: areas/locations reemplazan
    todo; *_add y *_remove agregan o quitan elementos sueltos (preferidos). work_modes: onsite (presencial), hybrid o
    remote. skills: {skill: none|basic|intermediate|advanced|remove} (solo skills del catálogo de la carrera).
    Devuelve el antes/después y un `undo`. Experiencia, certificados y proyectos van con update_cv."""
    fields = {k: v for k, v in {
        "name": name, "headline": headline, "summary": summary, "home_district": home_district,
        "education": education, "contact": contact, "areas": areas, "areas_add": areas_add,
        "areas_remove": areas_remove, "locations": locations, "locations_add": locations_add,
        "locations_remove": locations_remove, "work_modes": work_modes, "skills": skills,
    }.items() if v is not None}
    if not fields:
        raise ValueError("Indica al menos un campo a cambiar")
    return profile_edit.patch(fields)


_STATUS_PREVIEW_ES = {
    "saved": "Guardada",
    "applied": "Postulé (sale de ofertas activas)",
    "interview": "Entrevista",
    "offer": "Oferta recibida",
    "rejected": "Descartada",
    "ignored": "Oculta (no me interesa)",
    "visible": "Restaurar a activas",
}


def _preview_job_label(job_id: str) -> str:
    if not job_id:
        return "Oferta desconocida"
    row = get_job(str(job_id))
    if not row:
        return f"ID {str(job_id)[:12]}"
    title = row.get("title") or "Sin título"
    company = row.get("company") or "Empresa confidencial"
    loc = row.get("location")
    return f"{title} · {company}" + (f" ({loc})" if loc else "")


def _preview_track(args: dict[str, Any]) -> list[str]:
    job_ids = args.get("job_ids")
    job_id = str(args.get("job_id") or "")
    status = str(args.get("status") or "saved")
    notes = str(args.get("notes") or "").strip()
    if isinstance(job_ids, list) and job_ids:
        target = f"{len(job_ids)} ofertas seleccionadas"
    elif job_id:
        target = _preview_job_label(job_id) if get_job(job_id) else f"Búsqueda: {job_id}"
    else:
        target = "Oferta desconocida"
    lines = [
        f"Oferta: {target}",
        f"Estado: {_STATUS_PREVIEW_ES.get(status, status)}",
    ]
    if notes:
        lines.append(f"Nota: {notes[:120]}")
    return lines


def _preview_favorite(args: dict[str, Any]) -> list[str]:
    job_id = str(args.get("job_id") or "")
    fav = bool(args.get("favorite", True))
    action = "★ Marcar como favorita" if fav else "☆ Quitar de favoritas"
    return [f"{action}: {_preview_job_label(job_id)}"]


def _preview_import_url(args: dict[str, Any]) -> list[str]:
    from radar.single_import import (
        _extract_portal_offer_info,
        _lookup_existing_in_db,
        _source_name_from_url,
    )

    url = str(args.get("url") or "").strip()
    source = _source_name_from_url(url) if url else "Web"
    raw_id, cand_ids, _, _ = _extract_portal_offer_info(url) if url else (None, [], "", False)
    existing = _lookup_existing_in_db(url, cand_ids) if url else None
    lines = [f"Portal: {source}" + (f" · ID {raw_id[:16]}" if raw_id else "")]
    if existing and existing.get("title"):
        comp = existing.get("company") or "Empresa confidencial"
        lines.append(f"Detectada en Radar: {existing['title']} · {comp}")
    elif args.get("title") or args.get("company"):
        t = args.get("title") or "(título automático)"
        c = args.get("company") or "(empresa automática)"
        lines.append(f"Puesto: {t} · {c}")
    else:
        lines.append(f"Enlace: {url[:90]}{'…' if len(url) > 90 else ''}")
    flags = []
    if args.get("favorite"):
        flags.append("★ Favorita")
    app_st = str(args.get("application_status") or "").strip()
    if app_st:
        flags.append(_STATUS_PREVIEW_ES.get(app_st, app_st))
    if flags:
        lines.append("Seguimiento: " + " · ".join(flags))
    return lines


def _preview_inbox(args: dict[str, Any]) -> list[str]:
    batch = InboxBatch.model_validate(args)
    return [f"{INBOX_LABELS[batch.action]}: {row['title']} — {row['company'] or 'Empresa no indicada'}"
            for row in preview_inbox(batch)]


PREVIEWS: dict[str, Callable[[dict[str, Any]], list[str]]] = {
    "change_inbox": _preview_inbox,
    "update_profile_fields": lambda args: profile_edit.preview(args),
    "track_job_application": _preview_track,
    "favorite_job": _preview_favorite,
    "import_job_url": _preview_import_url,
    "remember_user": lambda args: [f"[{args.get('topic_key', 'memoria')}] {str(args.get('content', ''))[:140]}"],
}


@tool(write=True, chat=False)
def update_profile(
    name: str,
    areas: list[str],
    locations: list[str],
    skills: dict[str, str],
    education: str | None = None,
    work_modes: list[str] | None = None,
) -> dict:
    """Crea o actualiza el perfil real. `skills` mapea skill -> none|basic|intermediate|advanced.
    Solo con lo que el usuario afirmó; nunca inventes niveles."""
    valid = {"none", "basic", "intermediate", "advanced"}
    bad = {k: v for k, v in skills.items() if v not in valid}
    if bad:
        raise ValueError(f"Niveles inválidos: {bad}")
    return {"profile_id": save_profile(name, education, areas, locations, work_modes or [], skills)}


@tool()
def get_career_timeline(limit: int = 50) -> dict:
    """Devuelve la evolución del perfil y los eventos profesionales registrados."""
    return {"events": career_timeline(limit)}


@tool(write=True)
def record_career_event(
    event_type: str,
    title: str,
    description: str | None = None,
    started_on: str | None = None,
    ended_on: str | None = None,
) -> dict:
    """Registra en la línea de tiempo una meta, nota, entrevista o logro. Certificaciones, empleos y estudios que deban
    verse en tu CV se guardan con update_cv, no aquí."""
    return {"event_id": add_career_event(None, event_type, title, description, started_on, ended_on)}


@tool()
def list_career_tracks() -> dict:
    """Carreras disponibles y la carrera activa (define áreas, competencias y pesos del score)."""
    active = get_setting("career") or "industrial_engineering"
    return {
        "active": active,
        "tracks": [{"id": p.id, "name": p.name, "areas": p.all_areas} for p in list_packs()],
    }


@tool(write=True)
def set_career_track(career_id: str) -> dict:
    """Cambia la carrera de referencia y recalcula el encaje del perfil actual."""
    try:
        pack = load_pack(career_id)
    except CareerPackError as exc:
        raise ValueError(str(exc)) from exc
    from radar.db.repository import recompute_other_market_scores, recompute_scores

    set_setting("career", pack.id)
    if profile := get_profile():
        recompute_scores(profile['id'])
        recompute_other_market_scores(profile['id'])
    return {"active": pack.id, "name": pack.name}


@tool(write=True, chat=False)
def create_career_pack(
    name: str,
    areas: dict[str, list[str]],
    skills: list[str] | None = None,
) -> dict:
    """Crea una carrera propia y la activa. `areas` mapea cada área de trabajo a sus palabras clave
    (por ejemplo {"Tributación": ["sunat", "igv"]}); `skills` son las competencias que se buscarán en
    las ofertas. Úsala solo con datos que el usuario dio o aprobó."""
    try:
        pack = save_custom_pack(name, areas, skills)
    except CareerPackError as exc:
        raise ValueError(str(exc)) from exc
    return {**set_career_track(pack.id), "areas": pack.all_areas}


@tool(write=True)
def favorite_job(job_id: str, favorite: bool = True, job_ids: list[str] | None = None) -> dict:
    """Marca o desmarca una o varias ofertas con estrella (★). `job_id` acepta ID o puesto/empresa único; `job_ids` aplica en lote."""
    targets, candidates = _resolve_track_targets(job_id=job_id, job_ids=job_ids)
    if candidates:
        return {"updated": 0, "ambiguous": True, "matches": candidates}
    if not targets:
        raise ValueError("No se encontró ninguna oferta coincidente; indica job_id o texto más específico.")
    change_favorites(targets, favorite)
    if len(targets) == 1:
        return {"job_id": targets[0], "is_favorite": favorite}
    return {"updated": len(targets), "is_favorite": favorite, "job_ids": targets}


@tool(write=True)
def change_inbox(action: InboxAction, job_ids: list[str]) -> dict:
    """Quita ★, oculta, restaura o registra un envío ya realizado. Usa IDs exactos y confirma el lote. Nunca postula."""
    return apply_inbox(InboxBatch(action=action, job_ids=job_ids))


@tool(write=True, chat=False)
def propose_inbox_action(action: InboxAction, job_ids: list[str]) -> dict:
    """Prepara un lote con IDs exactos; no cambia estados. La persona debe aprobar el enlace en Radar."""
    return propose_inbox(InboxBatch(action=action, job_ids=job_ids))


@tool()
def list_favorites(limit: int = 20, offset: int = 0, max_age_days: int | None = 7, preferred: bool = False) -> dict:
    """Lista la bandeja ★ de Radar. `preferred=true` filtra por «Condiciones verificadas».
    Es opcional: comprueba prioridades guardadas y formación exigida; no autoriza envíos.
    Pasa `max_age_days=null` para quitar el límite de antigüedad. Usa next_offset para continuar."""
    limit, offset = min(max(limit, 1), 30), max(offset, 0)
    rows = list_favorite_jobs(limit=limit + 1, offset=offset, max_age_days=max_age_days, preferred=preferred)
    fields = ("id", "title", "company", "location", "work_mode", "published_at", "url",
              "application_status", "application_checked_at", "user_application", "apply_type", "schedule_text", "hours_per_week",
              "salary_min", "salary_max", "salary_currency", "salary_period")
    return {
        "jobs": [{key: row[key] for key in fields} for row in rows[:limit]],
        "next_offset": offset + limit if len(rows) > limit else None,
    }


def _resolve_track_targets(
    job_id: str,
    job_ids: list[str] | None = None,
) -> tuple[list[str], list[dict[str, Any]]]:
    if job_ids:
        return [str(item) for item in job_ids if str(item).strip()], []
    needle = job_id.strip()
    if not needle:
        return [], []
    from radar.db.database import connection

    with connection() as conn:
        if conn.execute("SELECT 1 FROM jobs WHERE id=%s", (needle,)).fetchone():
            return [needle], []
    app_matches = applications(limit=8, query=needle, compact=True)
    if len(app_matches) == 1:
        return [app_matches[0]["job_id"]], []
    if len(app_matches) > 1:
        compact = [
            {"job_id": r["job_id"], "title": r["title"], "company": r["company"], "status": r["status"]}
            for r in app_matches[:8]
        ]
        return [], compact
    from radar.db.queries import tracking_candidates

    candidates = tracking_candidates(needle)
    if len(candidates) == 1:
        return [candidates[0]["job_id"]], []
    return [], candidates


def _apply_track_one(job_id: str, status: str, notes: str | None) -> dict[str, Any]:
    if status in {"archived", "unarchived"}:
        archived = set_application_archive(job_id, status == "archived")
        return {"job_id": job_id, "status": status, "archived": archived}
    if status == "visible":
        untrack_application(job_id)
        set_job_user_status(job_id, "visible")
        return {"job_id": job_id, "status": "visible"}
    if status == "ignored":
        set_job_user_status(job_id, "hidden", "not_interested", notes)
    return {"application_id": track_application(job_id, status, notes), "job_id": job_id, "status": status}


@tool(write=True)
def track_job_application(
    job_id: str,
    status: str = "saved",
    notes: str | None = None,
    job_ids: list[str] | None = None,
) -> dict:
    """Registra o actualiza el estado de una o varias ofertas en 1 llamada.
    `job_id` acepta ID o puesto/empresa único; `job_ids` aplica en lote.
    Para etapas y detalles usa update_process en MCP. Compatibilidad: responded, interview, offer. rejected archiva.
    Otros estados: saved, applied, ignored (oculta), visible (restaura), archived/unarchived
    (archiva en Mi búsqueda conservando la etapa). No postula."""
    targets, candidates = _resolve_track_targets(job_id=job_id, job_ids=job_ids)
    if candidates:
        return {"updated": 0, "ambiguous": True, "matches": candidates}
    if not targets:
        raise ValueError("No se encontró ninguna oferta coincidente; indica job_id o texto más específico.")
    if len(targets) == 1:
        return _apply_track_one(targets[0], status, notes)
    results = [_apply_track_one(item, status, notes) for item in targets]
    return {"updated": len(results), "status": status, "results": results}


@tool()
def list_job_applications(limit: int = 20, compact: bool = False, query: str = "", status: str = "") -> dict:
    """Historial por `query` o `status`; compact=true omite notas. Para registrar respuestas usa update_process directamente en MCP."""
    include_archived = status not in {"applied", "responded", "interview", "offer"}
    rows = applications(
        limit,
        include_tracking_details=True,
        query=query or None,
        status=status or None,
        include_archived=include_archived,
        compact=compact,
    )
    return {"applications": rows}


@tool(chat=False)
def list_company_vetoes(include_reasons: bool = False) -> dict:
    """Lista empresas vetadas. Solo incluye motivos privados si se solicitan con include_reasons=true."""
    from radar.company_registry import list_excluded_companies

    fields = ("name", "created_at", "reason") if include_reasons else ("name", "created_at")
    return {"companies": [{key: item.get(key) for key in fields} for item in list_excluded_companies()]}


@tool(write=True, chat=False)
def manage_company_veto(name: str, action: Literal["exclude", "restore"], reason: str | None = None) -> dict:
    """Veta (exclude) o quita el veto (restore) por nombre completo, solo por petición explícita. No borra ofertas."""
    from radar.company_registry import company_key, exclude_company, unexclude_company

    name = name.strip()
    if not name or len(name) > 200:
        raise ValueError("Indica el nombre completo de la empresa (hasta 200 caracteres).")
    if action == "restore":
        return {"name": name, "action": action, "removed": unexclude_company(company_key(name))}
    if action != "exclude":
        raise ValueError("Usa exclude o restore.")
    entry = exclude_company(name, reason)
    return {"name": entry["name"], "action": action, "excluded": True}


@tool(write=True, chat=False)
def update_process(
    target: str,
    stage: Literal["contact", "assessment", "interview", "offer"] | None = None,
    due_date: str | None = None,
    due_time: str | None = None,
    meeting_mode: str | None = None,
    recruiter: str | None = None,
    url: str | None = None,
    next_step: str | None = None,
    notes: str | None = None,
) -> dict:
    """Actualiza en una llamada por empresa/puesto o ID de proceso u oferta. Sin búsqueda previa.
    Contacto=contact, prueba=assessment, entrevista=interview, oferta=offer. Solo seguimiento activo o postulaciones.
    Fecha AAAA-MM-DD, hoy o mañana; hora HH:MM de Lima. notes añade texto; omite datos desconocidos.
    Si hay varios devuelve candidatos sin escribir. No postula."""
    from radar.freshness import visible_date_bounds
    from radar.processes import change_process

    if due_date in ("hoy", "mañana"):
        due_date = visible_date_bounds(1)[int(due_date == "mañana")]
    return change_process(target, stage, due_date=due_date, due_time=due_time, meeting_mode=meeting_mode,
                          recruiter=recruiter, url=url, next_step=next_step, notes=notes)


@tool(chat=False)
def list_active_processes(limit: int = 20, offset: int = 0) -> dict:
    """Procesos activos por fecha y hora, incluso sin oferta. Omite notas, reclutador y enlace del proceso."""
    from radar.processes import active_processes

    limit, offset = min(max(limit, 1), 30), max(offset, 0)
    rows = active_processes(limit + 1, offset)
    return {"processes": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}


@tool(write=True, chat=False)
def import_job_url(
    url: str,
    title: str = "",
    company: str = "",
    location: str = "",
    description: str = "",
    favorite: bool = False,
    application_status: str = "",
) -> dict:
    """Importa una oferta por su URL (Computrabajo, LinkedIn, Bumeran, Empleos Perú u otra web) y calcula su encaje."""
    from radar.single_import import fetch_and_ingest_single_job

    return fetch_and_ingest_single_job(
        url,
        title=title or None,
        company=company or None,
        location=location or None,
        description=description or None,
        favorite=favorite,
        application_status=application_status or None,
    )


@tool(chat=False)
def list_apply_attempts(job_id: str | None = None, limit: int = 20) -> dict:
    """Lista los últimos intentos de auto-postulación (enviados, en revisión, ATS externo o cerrados)."""
    from radar.apply_runner import apply_manager
    from radar.apply_runner import list_apply_attempts as _list_attempts

    return {
        "status": apply_manager.get_status(),
        "attempts": _list_attempts(job_id=job_id, limit=limit),
    }


@tool(write=True, chat=False)
def start_auto_apply(
    job_ids: list[str] | None = None,
    portal: str | None = None,
    limit: int = 5,
    submit: bool = False,
) -> dict:
    """Previsualiza favoritos sin abrir portales. Para enviar, confirma job_ids exactos y submit=true."""
    from radar.apply_runner import apply_manager

    return apply_manager.start_run(job_ids=job_ids, portal=portal, limit=limit, submit=submit)
