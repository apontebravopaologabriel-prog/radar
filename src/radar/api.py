from __future__ import annotations

import logging
import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.gzip import GZipMiddleware

from radar import __version__
from radar.analysis import AnalysisScope, Dimension, matching_jobs, offer_conditions
from radar.analysis import router as analysis_router
from radar.auth import AccessMiddleware
from radar.auth import router as auth_router
from radar.db.analytics import QueryError, QueryTimeout, describe_schema, run_readonly_query
from radar.db.queries import (
    get_job,
    get_profile,
    list_applied_jobs,
    list_favorite_jobs,
    list_hidden_jobs,
    list_jobs,
    market_history,
    market_summary,
    remove_job_favorite,
    set_job_favorite,
    set_job_user_status,
    skill_history,
    skill_overview,
)
from radar.inbox import router as inbox_router
from radar.paths import frontend_dir
from radar.processes import router as processes_router
from radar.routers.agent import router as agent_router
from radar.routers.apply import router as apply_router
from radar.routers.cv import router as cv_router
from radar.routers.market import router as market_router
from radar.routers.mcp import router as mcp_router
from radar.routers.me import router as me_router
from radar.routers.tracking import router as tracking_router
from radar.security import LocalGuardMiddleware, restrict_umask

FRONTEND_OUT = frontend_dir()

def _warm_startup() -> None:
    """Pre-warm in-process caches and recent location cache off the request path."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    try:
        from radar.careers import active_pack
        from radar.company_registry import company_records
        from radar.db.repository import backfill_location_cache
        from radar.markets import backfill_market

        pack = active_pack()
        company_records()
        backfill_market(pack.id)
        backfill_location_cache()
    except Exception:
        logging.getLogger(__name__).debug("Startup warmup skipped", exc_info=True)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    from radar import scheduler

    scheduler.start()  # solo si no hay temporizador de systemd (Windows, macOS, instalador)
    threading.Thread(target=_warm_startup, daemon=True, name="radar-warmup").start()
    yield
    scheduler.stop()


app = FastAPI(title="Radar Career Intelligence API", version=__version__, lifespan=_lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("RADAR_API_ALLOW_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://127.0.0.1:8100").split(","),
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["*"],
)

class _SelectiveGZip(GZipMiddleware):
    """Comprime las respuestas grandes (listas de ofertas ~6 MB) sin tocar el streaming del chat."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith(("/api/chat", "/api/processes/events")):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


app.add_middleware(_SelectiveGZip, minimum_size=1024, compresslevel=5)
app.add_middleware(AccessMiddleware)
app.add_middleware(LocalGuardMiddleware)
app.include_router(auth_router)
app.include_router(cv_router)
app.include_router(me_router)
app.include_router(mcp_router)
app.include_router(agent_router)
app.include_router(apply_router)
app.include_router(market_router)
app.include_router(tracking_router)
app.include_router(processes_router)
app.include_router(inbox_router)

if FRONTEND_OUT.exists():
    next_dir = FRONTEND_OUT / "_next"
    if next_dir.exists():
        app.mount("/_next", StaticFiles(directory=str(next_dir)), name="next_static")

    maplibre_dir = FRONTEND_OUT / "maplibre"  # worker de MapLibre (ver frontend/scripts/copy-maplibre-worker.mjs)
    if maplibre_dir.exists():
        app.mount("/maplibre", StaticFiles(directory=str(maplibre_dir)), name="maplibre_worker")

    @app.get("/radar", include_in_schema=False)
    @app.get("/radar/", include_in_schema=False)
    def serve_radar_ui():
        # The HTML shell must always revalidate: it references content-hashed
        # /_next/static assets that are replaced (not versioned) on every build,
        # so a cached stale shell can point at files that no longer exist.
        headers = {"Cache-Control": "no-cache"}
        radar_html = FRONTEND_OUT / "radar.html"
        if radar_html.exists():
            return FileResponse(str(radar_html), headers=headers)
        return FileResponse(str(FRONTEND_OUT / "index.html"), headers=headers)

    @app.get("/ajustes", include_in_schema=False)
    @app.get("/ajustes/", include_in_schema=False)
    def serve_settings_ui():
        return FileResponse(str(FRONTEND_OUT / "ajustes.html"), headers={"Cache-Control": "no-cache"})

    _ROOT_ASSETS = {
        "icon-192.png": "image/png",
    }

    @app.get("/{asset_name}", include_in_schema=False)
    def serve_root_asset(asset_name: str):
        media_type = _ROOT_ASSETS.get(asset_name)
        path = FRONTEND_OUT / asset_name
        if media_type is None or not path.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(str(path), media_type=media_type, headers={"Cache-Control": "no-cache"})

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(url="/radar")


def _slimmed(job: dict[str, Any], slim: bool) -> dict[str, Any]:
    if slim:
        if "has_description" not in job:
            job["has_description"] = bool(job.get("description"))
        job.pop("description", None)
    return job


def _with_location(job: dict[str, Any], *, records: dict[str, Any] | None = None) -> dict[str, Any]:
    from radar.analysis import job_company_identity
    from radar.company_registry import company_key, company_records
    from radar.geolocation import with_location

    enriched = with_location(job)
    table = company_records() if records is None else records
    registry = table.get(company_key(job.get("company")))
    if registry and (registry['ruc'] or registry.get('candidates')):
        enriched["company_registry"] = registry
    is_intermediary, client_company, client_source = job_company_identity(job)
    enriched["is_intermediary"] = is_intermediary
    enriched["client_company"] = client_company
    enriched["client_source"] = client_source
    return enriched


class CompanyCandidate(BaseModel):
    ruc: str
    legal_name: str


class CompanyEvidence(CompanyCandidate):
    fiscal_address: str
    ubigeo: str
    large: bool
    remype: bool
    match: Literal['exact', 'legal_suffix', 'confirmed', 'review'] = 'exact'
    candidates: list[CompanyCandidate] = Field(default_factory=list)


class JobFields(BaseModel):
    id: str
    title: str
    company: str | None
    company_registry: CompanyEvidence | None = None
    is_intermediary: bool = False
    client_company: str | None = None
    client_source: Literal["client_mention", "description_intro"] | None = None
    location: str | None
    seniority: str | None
    work_mode: str | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_period: str | None = None
    url: str | None
    published_at: str | None
    primary_area: str | None
    sector: str | None
    relevance_tier: str
    relevance_score: float
    relevance_evidence: str | None
    hours_per_week: float | None
    schedule_text: str | None
    application_status: str
    application_checked_at: str | None
    user_status: str
    user_reason: str | None
    is_favorite: bool
    user_application: str | None
    latitude: float | None
    longitude: float | None
    district: str | None
    province: str | None = None
    province_key: str | None = None
    department: str | None = None
    department_key: str | None = None
    country_code: str = "PE"
    country_name: str | None = None
    place_id: str | None
    location_precision: str
    location_confidence: float
    geocoding_source: str | None
    score: float | None = None


class SlimJob(JobFields):
    has_description: bool


class FullJob(JobFields):
    description: str | None


class _Page(BaseModel):
    total: int
    offset: int


class JobPage(_Page):
    jobs: list[SlimJob | FullJob]
    provisional: bool = False


class FullJobList(BaseModel):
    jobs: list[FullJob]
    total: int


class JobById(BaseModel):
    job: SlimJob


_SLIM_JOB_KEYS = frozenset(SlimJob.model_fields)
_FULL_JOB_KEYS = frozenset(FullJob.model_fields)


def _project_job_fields(item: dict[str, Any], slim: bool) -> dict[str, Any]:
    keys = _SLIM_JOB_KEYS if slim else _FULL_JOB_KEYS
    projected = {k: item[k] for k in keys if k in item}
    projected.setdefault("score", None)
    projected.setdefault("company_registry", None)
    projected.setdefault("is_intermediary", False)
    projected.setdefault("client_company", None)
    projected.setdefault("client_source", None)
    return projected


class FitBreakdownItem(BaseModel):
    label: str
    value: str
    tone: str


class FitBreakdown(BaseModel):
    score: float | None = None
    lower_bound: float | None = None
    upper_bound: float | None = None
    coverage: float | None = None
    summary: str
    alerts: list[str] = []
    items: list[FitBreakdownItem] = []


class JobDescription(BaseModel):
    id: str
    description: str | None
    worksite_evidence: str | None = None
    labor_evidence: str | None = None
    company_evidence: str | None = None
    fit_breakdown: FitBreakdown | None = None


class JobMapPoint(BaseModel):
    type: Literal["Point"]
    coordinates: tuple[float, float]


class JobMapFeature(BaseModel):
    type: Literal["Feature"]
    geometry: JobMapPoint
    properties: SlimJob | FullJob


class JobMap(BaseModel):
    type: Literal["FeatureCollection"]
    features: list[JobMapFeature]
    total: int
    mapped: int


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}

app.include_router(analysis_router)


class AnalysisOffersScope(AnalysisScope):
    dimension: Dimension | None = None
    value: str | None = None
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class AnalysisJob(SlimJob):
    condition_evidence: str | None = None


class AnalysisJobPage(_Page):
    jobs: list[AnalysisJob]


@app.get("/api/analytics/offers", response_model=AnalysisJobPage)
def analysis_offers(
    scope: Annotated[AnalysisOffersScope, Query()],
):
    from radar.analysis import job_company_identity

    base = AnalysisScope.model_validate(scope.model_dump(exclude={"dimension", "value", "limit", "offset"}))
    rows = matching_jobs(base, scope.dimension, scope.value)
    jobs = []
    for row in rows[scope.offset:scope.offset + scope.limit]:
        job = _slimmed(dict(row), True)
        is_intermediary, client_company, client_source = job_company_identity(row)
        job["is_intermediary"] = is_intermediary
        job["client_company"] = client_company
        job["client_source"] = client_source
        if scope.dimension in {"work_days", "shift", "labor_regime", "work_mode"}:
            job["condition_evidence"] = offer_conditions(row)[scope.dimension][1] or None
        jobs.append(job)
    return {"jobs": jobs, "total": len(rows), "offset": scope.offset}


@app.get("/api/jobs", response_model=JobPage)
def jobs(
    geo_scope: str | None = Query(default=None, pattern="^(lima_callao|peru|world)$"),
    country: str | None = None,
    market_id: str | None = None,
    include_secondary: bool = False,
    profile_mode: str = Query(default="market", pattern="^(market|saved)$"),
    search: str | None = None,
    seniority: str | None = None,
    area: str | None = None,
    work_mode: str | None = None,
    source: str | None = None,
    work_days: str | None = Query(default=None, pattern="^(Lunes a viernes|Lunes a sábado|Otros|No indicado)$"),
    labor_regime: str | None = Query(default=None, pattern="^(sin_mype|general|general_sin_mype|mype|honorarios)$"),
    contract_type: str | None = Query(default=None, pattern="^(sin_temporal|temporal|renovable|indeterminado)$"),
    education_path: str | None = Query(default=None, pattern="^(technical|in_progress|either)$"),
    skill: str | None = None,
    relevance_tier: str | None = None,
    min_salary: Annotated[float | None, Query(ge=0)] = None,
    max_salary: Annotated[float | None, Query(ge=0)] = None,
    include_unlisted_salary: bool = False,
    max_age_days: int = Query(default=14, ge=1, le=365),
    include_hidden: bool = False,
    include_applied: bool = True,
    slim: bool = False,
    preview: bool = False,
    limit: int | None = Query(default=None, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Sin `limit` devuelve todo (lo que usa el mapa); con `limit`/`offset` pagina y `total` sigue siendo el conteo completo."""
    if min_salary is not None and max_salary is not None and min_salary > max_salary:
        raise HTTPException(422, "El mínimo no puede superar el máximo")
    if profile_mode == "saved" and not market_id:
        raise HTTPException(status_code=422, detail="El perfil necesita un mercado")
    if market_id:
        from radar.careers import CareerPackError, load_pack

        try:
            load_pack(market_id)
        except CareerPackError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    from radar.markets import market_needs_backfill

    provisional = bool(preview and slim and market_id and market_needs_backfill(market_id))
    rows = list_jobs(
        limit=None,
        preview_market=provisional,
        market_id=market_id,
        geo_scope=geo_scope,
        country=country,
        profile_mode=profile_mode,
        seniority=seniority,
        include_secondary=include_secondary,
        area=area,
        max_age_days=max_age_days,
        search=search,
        work_mode=work_mode,
        min_salary=min_salary,
        max_salary=max_salary,
        include_unlisted_salary=include_unlisted_salary,
        include_hidden=include_hidden,
        include_applied=include_applied,
        source=source,
        work_days=work_days,
        labor_regime=labor_regime,
        contract_type=contract_type,
        education_path=education_path,
        skill=skill,
        relevance_tier=relevance_tier,
        include_description=not slim,
    )
    from radar.company_registry import company_records
    from radar.db.queries import attach_job_scores

    attach_job_scores(rows, market_id)
    if labor_regime != "general_sin_mype":
        rows.sort(key=lambda row: (row.get("score") is None, -(row.get("score") or 0)))
    page = rows[offset : offset + limit] if limit is not None else rows[offset:]
    records = company_records()
    from fastapi.responses import JSONResponse

    payload = {
        "jobs": [_project_job_fields(_slimmed(_with_location(row, records=records), slim), slim) for row in page],
        "total": len(rows),
        "offset": offset,
        "provisional": provisional,
    }
    return JSONResponse(content=payload)


@app.get("/api/jobs/{job_id}/description", response_model=JobDescription, response_model_exclude_unset=True)
def job_description(job_id: str, market_id: str | None = None) -> dict[str, Any]:
    """Descripción completa de una oferta, evidencia opcional de sede y desglose rápido del match."""
    from radar.company_identity import analyze_company_identity
    from radar.db.database import connection
    from radar.feed import build_fit_breakdown
    from radar.work_conditions import work_conditions
    from radar.work_sites import additional_worksite

    with connection() as conn:
        row = conn.execute(
            "SELECT j.description_clean, j.location, j.title, c.name FROM jobs j LEFT JOIN companies c ON c.id=j.company_id WHERE j.id=%s",
            (job_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Oferta no encontrada")
    evidence = additional_worksite(row[0], row[1], row[2])
    label, quote = work_conditions(row[0] or "")["labor_regime"]
    identity = analyze_company_identity(row[3], row[0], row[2])
    breakdown = build_fit_breakdown(job_id, market_id=market_id)
    return {
        "id": job_id,
        "description": row[0],
        **({"worksite_evidence": evidence} if evidence else {}),
        **({"labor_evidence": f"{label}: {quote}"} if quote else {}),
        **({"company_evidence": identity.evidence} if identity.evidence else {}),
        **({"fit_breakdown": breakdown} if breakdown else {}),
    }


@app.get("/api/map/jobs", response_model=JobMap)
def map_jobs(
    search: str | None = None,
    seniority: str | None = None,
    area: str | None = None,
    work_mode: str | None = None,
    source: str | None = None,
    relevance_tier: str | None = None,
    min_salary: Annotated[float | None, Query(ge=0)] = None,
    max_salary: Annotated[float | None, Query(ge=0)] = None,
    include_unlisted_salary: bool = False,
    max_age_days: int = Query(default=14, ge=1, le=365),
    slim: bool = False,
) -> dict[str, Any]:
    if min_salary is not None and max_salary is not None and min_salary > max_salary:
        raise HTTPException(422, "El mínimo no puede superar el máximo")
    rows = list_jobs(
        limit=None,
        seniority=seniority,
        area=area,
        max_age_days=max_age_days,
        search=search,
        work_mode=work_mode,
        min_salary=min_salary,
        max_salary=max_salary,
        include_unlisted_salary=include_unlisted_salary,
        source=source,
        relevance_tier=relevance_tier,
        include_description=not slim,
    )
    from radar.company_registry import company_records

    records = company_records()
    features = []
    for row in rows:
        item = _slimmed(_with_location(row, records=records), slim)
        if item["latitude"] is None or item["longitude"] is None:
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [item["longitude"], item["latitude"]]},
                "properties": item,
            }
        )
    return {"type": "FeatureCollection", "features": features, "total": len(rows), "mapped": len(features)}


@app.get("/api/market/summary")
def market() -> dict[str, Any]:
    return market_summary()


@app.get("/api/market/history")
def history(limit: int = Query(default=90, ge=1, le=500)) -> dict[str, Any]:
    return {"snapshots": market_history(limit)}


@app.get("/api/profile")
def profile() -> dict[str, Any]:
    return {"profile": get_profile()}


@app.get("/api/skills/overview")
def skills_overview(
    geo_scope: str | None = Query(default=None, pattern="^(lima_callao|peru|world)$"),
    market_id: str | None = None,
    profile_mode: str = Query(default="market", pattern="^(market|saved)$"),
    relevance_tier: str | None = None,
    search: str | None = None,
    source: str | None = None,
    min_salary: Annotated[float | None, Query(ge=0)] = None,
    max_salary: Annotated[float | None, Query(ge=0)] = None,
    max_age_days: int = Query(default=30, ge=1, le=365),
    area: str | None = None,
    seniority: str | None = None,
    work_mode: str | None = None,
    include_applied: bool = True,
) -> dict[str, Any]:
    if min_salary is not None and max_salary is not None and min_salary > max_salary:
        raise HTTPException(422, "El mínimo no puede superar el máximo")
    if profile_mode == "saved" and not market_id:
        raise HTTPException(status_code=422, detail="El perfil necesita un mercado")
    if market_id:
        from radar.careers import CareerPackError
        from radar.markets import market_skills

        try:
            return market_skills(market_id, geo_scope=geo_scope, max_age_days=max_age_days, area=area, seniority=seniority,
                                 work_mode=work_mode, profile_mode=profile_mode, relevance_tier=relevance_tier,
                                 search=search, source=source, min_salary=min_salary, max_salary=max_salary, include_applied=include_applied)
        except CareerPackError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    return skill_overview(max_age_days=max_age_days, area=area, seniority=seniority, work_mode=work_mode,
                          include_applied=include_applied)


@app.get("/api/skills/history")
def skills_history(limit: int = Query(default=180, ge=1, le=2000)) -> dict[str, Any]:
    return {"snapshots": skill_history(limit)}


class JobStatusUpdate(BaseModel):
    status: str = Field(pattern="^(visible|hidden)$")
    reason: str | None = Field(default=None, pattern="^(closed|not_interested|applied|duplicate|other)$")
    note: str | None = Field(default=None, max_length=1000)


def _validate_market(market_id: str | None) -> None:
    if not market_id:
        return
    from radar.careers import CareerPackError, load_pack

    try:
        load_pack(market_id)
    except CareerPackError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _attach_and_sort_scores(rows: list[dict[str, Any]], market_id: str | None) -> None:
    from radar.db.queries import attach_job_scores

    attach_job_scores(rows, market_id)
    rows.sort(key=lambda row: (row.get("score") is None, -(row.get("score") or 0)))


@app.get("/api/jobs/hidden", response_model=FullJobList)
def hidden_jobs(market_id: str | None = None) -> dict[str, Any]:
    _validate_market(market_id)
    rows = list_hidden_jobs()
    _attach_and_sort_scores(rows, market_id)
    return {"jobs": [_with_location(row) for row in rows], "total": len(rows)}


@app.get("/api/jobs/favorites", response_model=FullJobList)
def favorite_jobs(preferred: bool = False, market_id: str | None = None) -> dict[str, Any]:
    _validate_market(market_id)
    rows = list_favorite_jobs(preferred=preferred)
    if not preferred:
        _attach_and_sort_scores(rows, market_id)
    return {"jobs": [_with_location(row) for row in rows], "total": len(rows)}


@app.get("/api/jobs/applied", response_model=FullJobList)
def applied_jobs() -> dict[str, Any]:
    rows = list_applied_jobs()
    return {"jobs": [_with_location(row) for row in rows], "total": len(rows)}


class JobUrlImport(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    title: str | None = Field(default=None, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=30000)
    favorite: bool = False
    application_status: str | None = Field(
        default=None, pattern="^(saved|applied|responded|interview|offer|rejected|ignored|visible)$"
    )
    notes: str | None = Field(default=None, max_length=1000)


@app.post("/api/jobs/import-url")
def import_job_by_url(payload: JobUrlImport) -> dict[str, Any]:
    """Importa una sola oferta desde su URL pública, calcula su encaje y opcionalmente registra seguimiento."""
    from radar.security import UnsafeUrlError
    from radar.single_import import fetch_and_ingest_single_job

    try:
        return fetch_and_ingest_single_job(
            payload.url,
            title=payload.title,
            company=payload.company,
            location=payload.location,
            description=payload.description,
            favorite=payload.favorite,
            application_status=payload.application_status,
            notes=payload.notes,
        )
    except (ValueError, UnsafeUrlError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}", response_model=JobById)
def job_by_id(job_id: str) -> dict[str, Any]:
    """Una oferta por id: lo usa el chat para abrir en el mapa una oferta que no está en la vista actual."""
    row = get_job(job_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Oferta no encontrada")
    return {"job": _slimmed(_with_location(row), True)}


@app.put("/api/jobs/{job_id}/favorite")
def add_favorite(job_id: str) -> dict[str, bool]:
    try:
        set_job_favorite(job_id)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=404, detail="Oferta no encontrada") from exc
    return {"is_favorite": True}


@app.delete("/api/jobs/{job_id}/favorite")
def delete_favorite(job_id: str) -> dict[str, bool]:
    remove_job_favorite(job_id)
    return {"is_favorite": False}


@app.patch("/api/jobs/{job_id}/status")
def update_job_status(job_id: str, payload: JobStatusUpdate) -> dict[str, str]:
    try:
        set_job_user_status(job_id, payload.status, payload.reason, payload.note)
        if payload.status == "hidden" and payload.reason == "applied":
            from radar.db.repository import track_application

            track_application(job_id, "applied", payload.note)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=404, detail="Oferta no encontrada") from exc
    return {"status": payload.status}


class AnalyticsQueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=4000)


@app.post("/api/analytics/query")
def analytics_query(payload: AnalyticsQueryRequest) -> dict[str, Any]:
    try:
        return run_readonly_query(payload.sql)
    except QueryTimeout as exc:
        raise HTTPException(status_code=408, detail=str(exc)) from exc
    except QueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/analytics/schema")
def analytics_schema() -> dict[str, Any]:
    return describe_schema()


def main() -> None:
    from multiprocessing import freeze_support

    freeze_support()
    restrict_umask()
    uvicorn.run(
        "radar.api:app",
        host=os.getenv("RADAR_API_HOST", "127.0.0.1"),
        port=int(os.getenv("RADAR_API_PORT", "8100")),
        reload=False,
    )


if __name__ == "__main__":
    main()
