"""Herramientas de mercado y ofertas de Radar."""

from __future__ import annotations

from typing import Literal

from radar import __version__, insights
from radar.db.queries import job_history, list_jobs, market_history, recommendations
from radar.db.repository import capture_market_snapshot
from radar.feed import nearby, today_feed
from radar.freshness import DEFAULT_MAX_AGE_DAYS, visible_date_bounds
from radar.links import google_maps_search_url
from radar.tools.registry import tool


@tool(write=True, chat=False)
def ingest_jobs(
    source: str,
    query: str,
    location: str = "Lima",
    limit: int = 25,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> dict:
    """Busca e importa ofertas. Nunca postula ni modifica el perfil del usuario."""
    if source not in {"computrabajo", "jobspy", "bumeran", "empleos"}:
        raise ValueError("source debe ser computrabajo, jobspy, bumeran o empleos")
    from radar.pipeline import run_ingestion

    return run_ingestion(source, query, location, min(limit, 100), max_age_days)


@tool(chat=False)
def health() -> dict:
    """Indica que Radar está disponible."""
    return {"status": "ok", "version": __version__}


def _smart_snippet(description: str, search: str | None, default_len: int = 110, match_len: int = 160) -> str:
    """Si hay `search`, centra el extracto en la primera aparición del término buscado (ej. almuerzo, SAP, horario)
    para que el agente vea la evidencia sin llamar a get_job_details en cada oferta."""
    flat = " ".join((description or "").split())
    if not flat:
        return ""
    if not search or not search.strip():
        return flat[:default_len]
    from radar.normalize import normalize_text

    norm_flat = normalize_text(flat)
    terms = [t for t in normalize_text(search).split() if len(t) > 1]
    pos = min((norm_flat.find(t) for t in terms if norm_flat.find(t) >= 0), default=-1)
    if pos < 0:
        return flat[:default_len]
    start = max(0, pos - match_len // 3)
    piece = flat[start : start + match_len]
    return ("…" if start > 0 else "") + piece + ("…" if start + match_len < len(flat) else "")


@tool()
def search_saved_jobs(
    limit: int = 8,
    seniority: str | None = None,
    area: str | None = None,
    max_age_days: int = 7,
    search: str | None = None,
    work_mode: str | None = None,
    work_days: Literal["Lunes a viernes", "Lunes a sábado", "Otros", "No indicado"] | None = None,
    labor_regime: Literal["sin_mype", "general", "mype", "honorarios"] | None = None,
    contract_type: Literal["sin_temporal", "temporal", "renovable", "indeterminado"] | None = None,
    exclude_terms: str | None = None,
    min_salary: float | None = None,
    max_salary: float | None = None,
    include_unlisted_salary: bool = True,
    place: str | None = None,
    skill: str | None = None,
    relevance_tier: str | None = None,
    sector: str | None = None,
    exclude_sector: str | None = None,
    include_applied: bool = False,
    include_hidden: bool = False,
    near: str | None = None,
    radius_km: float | None = None,
    sort: Literal["recent", "fit", "distance"] = "recent",
    source: str | None = None,
    offset: int = 0,
    triage: Literal['eligible', 'compatible', 'verify', 'conflict', 'all'] | None = None,
) -> dict:
    """Busca ofertas vigentes. Continúa con offset=next_offset. Para selección personal usa triage='eligible'
    (compatible + por verificar); 'all' incluye conflictos con motivos. Sin triage no aplica preferencias. `place` filtra por lugar; `near` usa radio aproximado (5 km si se omite).
    `sort=fit` usa el encaje de referencia cuando existe; `sort=distance` requiere `near`. `work_days` usa los grupos
    del panel (lunes a viernes, lunes a sábado, otros). Salarios en S/ al mes."""
    from radar.geolocation import infer_location
    from radar.query_context import CURRENT_QUERY

    near = CURRENT_QUERY.get().values().get("near") or None
    if (target := near or place) and infer_location(target) is None:
        raise ValueError(f"Lugar desconocido: {target}")
    if (near and place) or (not near and (radius_km is not None or sort == "distance")):
        raise ValueError("Usa place o near; el radio y el orden por distancia requieren near.")
    if radius_km is not None and not 0.5 <= radius_km <= 100:
        raise ValueError("El radio debe estar entre 0.5 y 100 km.")
    limit = min(max(limit, 1), 30)
    if offset < 0:
        raise ValueError('offset debe ser no negativo')
    stop = offset + limit
    excluded = [x.strip() for x in (exclude_sector or "").split(",") if x.strip()]
    excluded_text = [x.strip() for x in (exclude_terms or "").split(",") if x.strip()]
    jobs = list_jobs(
        stop + 1 if sort == 'recent' and not triage else None,
        seniority,
        area,
        max_age_days,
        search=search,
        work_mode=work_mode,
        work_days=work_days,
        labor_regime=labor_regime,
        contract_type=contract_type,
        exclude_terms=excluded_text or None,
        min_salary=min_salary,
        max_salary=max_salary,
        include_unlisted_salary=include_unlisted_salary,
        skill=skill,
        relevance_tier=relevance_tier,
        sector=sector,
        exclude_sectors=excluded or None,
        include_applied=include_applied,
        include_hidden=include_hidden,
        source=source,
    )
    ranking = sort
    if sort == "fit":
        # Search cards need only scores, not the full assessment JSON of every candidate.
        from radar.db.queries import current_scores
        from radar.preferences import selected_market

        scores = current_scores([job['id'] for job in jobs], selected_market(), details=False)
        for job in jobs:
            job['score'] = scores[job['id']][0] if job['id'] in scores else None
        jobs.sort(key=lambda job: job['score'] if job['score'] is not None else -1, reverse=True)
        ranking = 'reference_score' if scores else 'recent'
    if near:
        from radar.cv.store import distance_km
        from radar.geolocation import infer_job_location

        origin = infer_location(near)
        for job in jobs:
            point = infer_job_location(job["location"], job["title"], job["description"])
            if point:
                job.update(distance_km=distance_km(origin, point), location_precision=point.precision)
        if sort == "distance":
            jobs.sort(key=lambda job: job.get("distance_km", float("inf")))
    if triage:
        from radar.db.queries import get_profile
        from radar.evaluation import Evaluator

        evaluator = Evaluator(get_profile() or {})
        selected = []
        allowed = {'compatible', 'verify'} if triage == 'eligible' else {triage}
        for job in jobs:
            check = evaluator.evaluate(job)
            if triage != 'all' and check['preference_status'] not in allowed:
                continue
            job.update({key: check[key] for key in ('preference_status', 'conflicts', 'unconfirmed')})
            selected.append(job)
            if len(selected) > stop:
                break
        jobs = selected
    slim = []
    for job in jobs[offset:stop]:
        item = {k: job.get(k) for k in ("id", "title", "company", "location", "seniority", "work_mode", "salary_min",
                                        "salary_max", "salary_currency", "salary_period", "published_at", "primary_area", "sector",
                                        "relevance_tier", "relevance_score", "url", "is_favorite", "user_application")}
        if triage:
            item.update({key: job.get(key) for key in ('preference_status', 'conflicts', 'unconfirmed', 'required_years_min')})
        item["snippet"] = _smart_snippet(job.get("description") or job.get("description_clean") or "", search)
        item["google_maps_url"] = google_maps_search_url(job.get("company"), job.get("location"))
        if near and "distance_km" in job:
            item.update(distance_km=round(job["distance_km"], 1), location_precision=job["location_precision"])
        if sort == "fit":
            item["reference_fit"] = job.get("score")
        slim.append(item)
    start, end = visible_date_bounds(max_age_days)
    return {"jobs": slim, "returned": len(slim), "ranking": ranking,
            "next_offset": stop if len(jobs) > stop else None,
            **({'triage': triage, 'preferences': evaluator.filters} if triage else {}),
            "published_from": start, "published_before": end,
            **({"radius_km": radius_km or 5} if near else {})}


@tool(chat=False)
def get_market_summary() -> dict:
    """Devuelve métricas objetivas del mercado almacenado."""
    areas = insights.market_breakdown("area", limit=30)
    demand = insights.skill_demand(limit=30)
    return {"total_active_jobs": areas["total"],
            "by_area": [{"area": r["value"], "job_count": r["jobs"]} for r in areas["rows"]],
            "top_skills": [{"skill": r["skill"], "job_count": r["jobs"]} for r in demand["skills"]]}


@tool(chat=False)
def list_recommended_jobs(
    limit: int = 10,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    include_applied: bool = False,
    include_hidden: bool = False,
    min_salary: float | None = None,
) -> dict:
    """Prioriza según tu perfil de búsqueda. min_salary sustituye tu piso mensual PEN solo en esta consulta."""
    from radar.feed import prioritize_recommendations

    cap = min(max(limit, 1), 20)
    rec = recommendations(None, max_age_days, include_applied=include_applied, include_hidden=include_hidden)
    if rec.get("profile_configured") and rec.get("jobs"):
        rec["jobs"] = prioritize_recommendations(rec["jobs"], min_salary=min_salary)[:cap]
    else:
        rec["jobs"] = rec.get("jobs", [])[:cap]
    return rec


@tool()
def get_today_feed(limit: int = 5, min_salary: float | None = None) -> dict:
    """Ofertas recientes según tus preferencias. min_salary sustituye el mínimo mensual PEN solo en esta consulta.
    Excluye las ocultas o ya gestionadas."""
    return today_feed(limit, min_salary=min_salary)


@tool()
def find_jobs_near(
    place: str,
    radius_km: float = 5.0,
    limit: int = 15,
    include_applied: bool = False,
    include_hidden: bool = False,
) -> dict:
    """Ofertas en un radio (km) de un distrito o ciudad. Excluye postuladas/ocultas salvo `include_applied` o
    `include_hidden`. `precision`: district, city o department."""
    return nearby(place, radius_km, limit, include_applied=include_applied, include_hidden=include_hidden)


@tool()
def get_job_details(job_id: str, include_tracking_notes: bool = False) -> dict:
    """Ficha por ID o URL exacta guardada: descripción, skills, salario, ubicación, seguimiento y encaje."""
    job = insights.job_details(job_id)
    if job["your_tracking"] and not include_tracking_notes:
        job["your_tracking"].pop("notes", None)
    return job


@tool()
def compare_jobs(job_ids: list[str]) -> dict:
    """Compara 2 a 4 ofertas: datos clave, encaje, skills comunes y exclusivas de cada una."""
    return insights.compare(job_ids)


@tool()
def get_skill_demand(area: str | None = None, max_age_days: int = 30, limit: int = 15) -> dict:
    """Skills más pedidas por el mercado (nº de ofertas y % del total), con tu nivel en cada una.
    `area` filtra por área primaria."""
    return insights.skill_demand(area, max_age_days, limit)


@tool()
def get_screen_analysis(
    focus: Literal["overview", "skills", "areas", "districts", "work_modes", "seniorities", "companies",
                   "sources", "salaries", "publications"] = "overview",
) -> dict:
    """Lee el panel Análisis con sus filtros exactos. Usa focus para un gráfico concreto."""
    from radar.analysis import overview
    from radar.query_context import CURRENT_QUERY, using_query

    query = CURRENT_QUERY.get()
    if query is None or query.analysis_scope is None:
        return {"error": "Abre Análisis y comparte el contexto de pantalla para consultar el panel."}
    with using_query(None):
        report = overview(query.analysis_scope)
    result = report.model_dump(mode='json', include={"scope", "start_date", "end_date", "total", "employers", "salary_count", "coverage"},
                               exclude_none=True)
    dimensions = ("skills", "areas", "work_modes") if focus == "overview" else (focus,)
    for name in dimensions:
        rows = getattr(report, name)
        # Keep both endpoints of a long time series, with the omitted count explicit.
        selected = [*rows[:10], *rows[-10:]] if name == "publications" and len(rows) > 20 else rows[:20 if name == "publications" else 8]
        exclude = {"bins"} if name == "salaries" else None
        result[name] = [row.model_dump(exclude=exclude, exclude_none=True) for row in selected]
        if len(rows) > len(selected):
            result[f"{name}_omitted"] = len(rows) - len(selected)
    return result


MarketSection = Literal["skills", "salaries", "areas", "districts", "companies", "work_modes",
                        "seniorities", "sectors", "sources", "education", "experience", "roles", "departments", "monthly", "matrix"]


@tool(chat=False)
def analyze_market(
    sections: list[MarketSection] | None = None,
    max_age_days: int = 7,
    limit: int = 10,
    place: str | None = None,
    area: str | None = None,
    search: str | None = None,
    work_mode: str | None = None,
    seniority: str | None = None,
    skill: str | None = None,
    source: str | None = None,
    sector: str | None = None,
    exclude_sector: str | None = None,
    published_from: str | None = None,
    published_to: str | None = None,
    include_inactive: bool = False,
    geo_scope: Literal['lima_callao', 'peru', 'world'] | None = None,
) -> dict:
    """Muestra independiente de la bandeja. `monthly`: evolución; `matrix`: áreas × herramientas.
    Fechas YYYY-MM-DD inclusivas en Lima sustituyen max_age_days. Para histórico usa include_inactive=true."""
    from radar.analysis import AnalysisScope, market_report
    from radar.geolocation import infer_location
    from radar.query_context import CURRENT_QUERY

    if place and infer_location(place) is None:
        raise ValueError(f"Lugar desconocido: {place}")
    scope = AnalysisScope(market_id=CURRENT_QUERY.get().values()["market_id"], max_age_days=max_age_days,
                          published_from=published_from, published_to=published_to,
                          include_inactive=include_inactive, geo_scope=geo_scope, sector=sector,
                          area=area, search=search, work_mode=work_mode, seniority=seniority, skill=skill, source=source)
    return market_report(scope, list(dict.fromkeys(sections or ["areas", "skills", "salaries"])), limit)


@tool()
def get_market_breakdown(by: str, max_age_days: int = 14, limit: int = 10, area: str | None = None,
                         place: str | None = None, sector: str | None = None, exclude_sector: str | None = None,
                         search: str | None = None) -> dict:
    """Cuenta ofertas por area/place/company/work_mode/seniority/sector/source (`exclude_sector` con coma)."""
    return insights.market_breakdown(by, max_age_days, limit, area, place, sector, exclude_sector, search)


@tool()
def get_place_profile(place: str, max_age_days: int = 30) -> dict:
    """Radiografía de un distrito o ciudad: ofertas de ese lugar, áreas, empresas, modalidad, seniority y salario mediano."""
    return insights.place_profile(place, max_age_days)


@tool()
def compare_places(place_a: str, place_b: str, max_age_days: int = 30, focus: str | None = None) -> dict:
    """Compara dos distritos en volumen, áreas, modalidad, seniority, salario mediano y señales de producción.
    `focus` solo resalta un tramo si la persona lo pidió; sin él, la comparación es general."""
    return insights.compare_places(place_a, place_b, max_age_days, focus)


@tool()
def get_salary_stats(area: str | None = None, place: str | None = None, max_age_days: int = 60) -> dict:
    """Mínimo, mediana y máximo de los salarios publicados (solo ofertas que los declaran)."""
    return insights.salary_stats(area, place, max_age_days)


@tool()
def plan_learning(limit: int = 5) -> dict:
    """Skills que más suben tu encaje si las aprendes, con su demanda en el mercado. Base para un plan."""
    return insights.learning_plan(limit)


@tool(chat=False)
def get_data_schema() -> dict:
    """Tablas y columnas consultables con run_readonly_sql."""
    return insights.data_schema()


@tool(chat=False)
def run_readonly_sql(sql: str) -> dict:
    """SELECT/WITH en SQLite (máx. 50 filas; último recurso). Empresa: `LEFT JOIN companies c ON c.id=j.company_id` (`c.name`, no existe `j.company`); fechas SQLite: `date('now','-7 days')` (no `INTERVAL`). Clasificación por mercado: `job_market_classifications m ON m.job_id=j.id AND m.market_id='...'` (`m.relevance_tier`, `m.areas`, `m.skills`). Prefiere `search_saved_jobs`."""
    return {**insights.readonly_sql(sql), "query_scope": "unscoped_sql"}


@tool(chat=False)
def get_skill_impact(limit: int = 8) -> dict:
    """Simula qué skill faltante sube más el encaje si se aprende (nivel básico)."""
    from radar.feed import skill_impact

    return skill_impact(limit)


@tool(chat=False)
def get_job_history(job_id: str, limit: int = 20) -> dict:
    """Devuelve observaciones históricas de una oferta sin borrar registros antiguos."""
    return {"job_id": job_id, "observations": job_history(job_id, limit)}


@tool()
def get_market_history(limit: int = 90) -> dict:
    """Consulta snapshots históricos semanales o mensuales del mercado."""
    return {"snapshots": market_history(min(limit, 90)), "scope": "legacy_reference_snapshots"}


@tool(write=True, chat=False)
def capture_market_history(snapshot_date: str | None = None) -> dict:
    """Guarda una fotografía del mercado activo para comparaciones futuras."""
    return {"metrics_saved": capture_market_snapshot(snapshot_date)}
