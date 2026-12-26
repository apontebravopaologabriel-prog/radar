"""Herramientas de CV real y dossier de entrevista."""

from __future__ import annotations

from radar.cv import baseline as cv_baseline
from radar.cv import edit as cv_edit
from radar.cv import store as cv_store
from radar.tools.registry import tool


@tool()
def get_my_cv(preferences_only: bool = False, market_id: str | None = None) -> dict:
    """CV real, competencias y preferencias de búsqueda. preferences_only=true devuelve solo criterios,
    áreas, sedes y modalidades sin datos de contacto. market_id por defecto: carrera activa."""
    from radar.db.queries import get_profile
    from radar.markets import search_profile
    from radar.preferences import selected_market

    profile = get_profile()
    search = search_profile(market_id or selected_market())
    if preferences_only:
        return {'search_profile': search, 'profile': {k: (profile or {}).get(k, [])
                for k in ('target_roles', 'locations', 'work_modes')}}
    cv = cv_store.load_profile()
    if cv is None:
        return {
            "cv": None,
            "search_profile": search,
            "profile": profile,
            "note": "Aún no hay CV cargado. Abre Mi CV para importar un PDF/Word o completar tus datos.",
        }
    return {
        "cv": {k: v for k, v in cv.items() if not k.startswith("_") and k != "has_photo"},
        "profile": profile,
        "search_profile": search,
    }


@tool(write=True, chat=False)
def update_cv(section: str, action: str, item: dict | None = None, match: str | None = None) -> dict:
    """Edita tu CV real (Mi CV). section: certifications {name, issuer, date AAAA-MM}, experience {role,
    company, location, from, to, bullets[]}, education {institution, program, from, to, status, skills[]}, languages
    {name, level, evidence}, projects {name, description, skills[], date, link}, contact {email, phone, linkedin,
    location} (action update), gaps {text}, summary o headline {text}. action: add | update | remove; en update y remove,
    `match` es un texto que identifica el ítem. Solo con lo que la persona dictó: pregunta lo que falte (emisor,
    fecha). Guarda copia previa. Skills y herramientas: update_profile."""
    return cv_edit.update_cv(section, action, item, match)


@tool(chat=False)
def resolve_nearest_districts(reference: str, limit: int = 3) -> dict:
    """Distritos más cercanos a una zona mencionada en una oferta, con km aproximados."""
    return {"districts": cv_store.districts_near(reference, limit)}


@tool(chat=False)
def get_interview_dossier(query_or_job_id: str, include_full_cv: bool = False) -> dict:
    """Oferta por ID, URL guardada o nombre; si hay varias, devuelve candidatos antes de preparar el dossier."""
    from radar import insights
    from radar.db.database import connection
    from radar.normalize import normalize_text
    from radar.query_context import CURRENT_QUERY

    needle = (query_or_job_id or "").strip()
    if not needle:
        raise ValueError("Indica el ID de la oferta o el nombre de la empresa/puesto")

    try:
        details = insights.job_details(needle, compact=True)
    except ValueError:
        if needle.startswith(("https://", "http://")):
            return {"found": False, "query": needle, "matches": []}
        term = normalize_text(needle)
        if not term:
            return {"found": False, "query": needle, "matches": []}
        with connection() as conn:
            rows = conn.execute(
                """SELECT j.id, j.title, c.name, j.location, j.published_at,
                          a.status AS user_application,
                          EXISTS(SELECT 1 FROM job_user_favorites f WHERE f.job_id=j.id) AS is_favorite
                   FROM jobs j
                   LEFT JOIN companies c ON c.id=j.company_id
                   LEFT JOIN applications a ON a.job_id=j.id
                   WHERE j.duplicate_status='canonical'
                     AND (instr(j.title_normalized, %s)>0 OR instr(c.normalized_name, %s)>0)
                   ORDER BY CASE a.status
                              WHEN 'interview' THEN 0
                              WHEN 'interviewing' THEN 0
                              WHEN 'offer' THEN 1
                              WHEN 'applied' THEN 2
                              WHEN 'saved' THEN 3
                              ELSE 4
                            END,
                            is_favorite DESC,
                            j.published_at DESC NULLS LAST, j.id
                   LIMIT 9""",
                (term, term),
            ).fetchall()
        if not rows:
            return {"found": False, "query": needle, "matches": []}
        if len(rows) > 1:
            matches = [{"id": r[0], "title": r[1], "company": r[2], "location": r[3],
                        "published_at": r[4], "user_application": r[5], "is_favorite": bool(r[6])} for r in rows[:8]]
            return {"found": False, "ambiguous": True, "query": needle, "has_more": len(rows) > 8, "matches": matches}
        details = insights.job_details(str(rows[0][0]), compact=True)

    job_id = str(details["id"])
    raw_cv = cv_store.load_profile() or {}
    market_id = CURRENT_QUERY.get().values()["market_id"]
    base = cv_baseline.baseline(job_id, raw_cv, market_id=market_id) if raw_cv else None
    readiness = cv_baseline.readiness(base, details.get("description") or "") if base else None

    return {
        "found": True,
        "job": details,
        "baseline": base,
        "readiness": readiness,
        **({"real_cv": {k: v for k, v in raw_cv.items() if not k.startswith("_") and k != "has_photo"} or None}
           if include_full_cv else {}),
    }
