"""Endpoints de mercado, feed, lugares, carreras, refresh y diagnóstico."""

from __future__ import annotations

from subprocess import TimeoutExpired
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from radar import __version__, system, tools
from radar.agent.loop import agent_enabled, read_only
from radar.agent.provider import load_config
from radar.careers import (
    WEIGHT_KEYS,
    CareerPackError,
    active_pack,
    effective_weights,
    list_packs,
    load_pack,
)
from radar.db.database import connection
from radar.db.queries import get_profile
from radar.db.repository import recompute_other_market_scores, recompute_scores
from radar.feed import (
    default_place,
    nearby,
    setup_status,
    skill_impact,
    today_feed,
)
from radar.geolocation import place_catalog
from radar.refresh import refresh_status, start_refresh
from radar.settings import set_json_setting

router = APIRouter(prefix="/api")


class SalaryContext(BaseModel):
    median: float
    count: int


class DailyOffer(BaseModel):
    id: str
    title: str
    company: str | None
    location: str | None
    url: str | None
    published_at: str | None
    work_mode: str | None
    score: float | None
    fit_assessment: dict[str, Any] | None = None
    strong_matches: list[str]
    missing_skills: list[str]
    why: str
    is_favorite: bool
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_period: str | None
    priority_tier: Literal['A', 'B', 'C']
    preference_status: Literal['conflict', 'verify', 'compatible']
    priority_flags: list[str]
    labor_regime: str
    work_days: str
    contract_type: str
    distance_km: float | None
    effective_salary: float | None
    salary_context: SalaryContext | None = None
    model_config = {'extra': 'allow'}


class DailySelection(BaseModel):
    profile_configured: bool
    market_id: str
    market_name: str
    considered: int
    jobs: list[DailyOffer]


class PlaceGroup(BaseModel):
    label: str
    places: list[str]


class Places(BaseModel):
    groups: list[PlaceGroup]
    default: str | None


class SkillGain(BaseModel):
    skill: str
    jobs: int
    avg_gain: float
    total_gain: float
    crossing: int


class SkillImpact(BaseModel):
    profile_configured: bool
    threshold: float | None = None
    jobs_considered: int | None = None
    level: str | None = None
    skills: list[SkillGain]


@router.get("/today", response_model=DailySelection, response_model_exclude_unset=True)
def today(limit: int = Query(default=5, ge=1, le=20)) -> dict[str, Any]:
    return today_feed(limit)


@router.get("/setup/status")
def setup() -> dict[str, Any]:
    return setup_status()


@router.get("/places", response_model=Places)
def places() -> dict[str, Any]:
    groups = [{"label": "Lima y Callao" if key == "lima" else "Otras ciudades",
               "places": [item["name"] for item in items]} for key, items in place_catalog().items()]
    return {"groups": groups, "default": default_place()}


@router.get("/nearby")
def nearby_jobs(
    place: str = Query(min_length=2, max_length=60),
    radius_km: float = Query(default=10.0, gt=0, le=50),
    limit: int = Query(default=40, ge=1, le=100),
) -> dict[str, Any]:
    result = nearby(place, radius_km, limit)
    if result is None:
        raise HTTPException(status_code=404, detail="Lugar no encontrado")
    return result


@router.get("/skills/impact", response_model=SkillImpact, response_model_exclude_unset=True)
def impact(limit: int = Query(default=8, ge=1, le=30),
           level: Literal['basic', 'intermediate', 'advanced'] = 'basic') -> dict[str, Any]:
    return skill_impact(limit, level=level)


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    education: str | None = Field(default=None, max_length=200)
    areas: list[str] = Field(default_factory=list, max_length=20)
    locations: list[str] = Field(default_factory=list, max_length=20)
    work_modes: list[str] = Field(default_factory=list, max_length=5)
    skills: dict[str, str] = Field(default_factory=dict)


@router.put("/profile")
def save_user_profile(payload: ProfileUpdate) -> dict[str, Any]:
    try:
        profile_id = tools.update_profile(
            payload.name, payload.areas, payload.locations, payload.skills,
            payload.education, payload.work_modes,
        )["profile_id"]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"profile_id": profile_id, "profile": get_profile()}


def _career_payload() -> dict[str, Any]:
    pack = active_pack()
    return {
        "active": pack.id,
        "name": pack.name,
        "areas": {"core": sorted(pack.core_areas), "adjacent": sorted(pack.adjacent_areas)},
        "skills": [
            {"name": s.name, "type": s.type, "category": s.category}
            for s in pack.skills.values()
        ],
        "queries": list(pack.queries),
        "weights": effective_weights(pack),
        "tracks": [{"id": p.id, "name": p.name} for p in list_packs()],
    }


@router.get("/career")
def career() -> dict[str, Any]:
    return _career_payload()


class CareerUpdate(BaseModel):
    career_id: str = Field(min_length=1, max_length=64)


@router.put("/career")
def set_career(payload: CareerUpdate) -> dict[str, Any]:
    try:
        pack = load_pack(payload.career_id)
    except CareerPackError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    tools.set_career_track(pack.id)
    return _career_payload()


class CustomCareer(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    areas: dict[str, list[str]] = Field(min_length=1, max_length=20)
    skills: list[str] = Field(default_factory=list, max_length=60)
    queries: list[str] = Field(default_factory=list, max_length=6)


@router.post("/career/custom")
def create_custom_career(payload: CustomCareer) -> dict[str, Any]:
    from radar.careers import save_custom_pack

    try:
        pack = save_custom_pack(payload.name, payload.areas, payload.skills, payload.queries)
    except CareerPackError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    tools.set_career_track(pack.id)
    return _career_payload()


class RefreshRequest(BaseModel):
    mode: Literal['regular', 'incremental', 'districts', 'regions', 'global', 'deep'] = 'regular'
    market_ids: list[str] = Field(default_factory=list, max_length=4)
    places: list[str] = Field(default_factory=list, max_length=3)
    limit: int = Field(default=50, ge=1, le=50)


class RefreshSourceCounts(BaseModel):
    succeeded: int
    failed: int
    skipped: int


class RefreshStatus(BaseModel):
    running: bool
    done: int
    total: int
    created: int
    errors: list[str]
    current: str | None
    started_at: float | None
    finished_at: float | None
    market_ids: list[str] = Field(default_factory=list)
    mode: str = "focused"
    status: str = "idle"
    source_counts: dict[str, RefreshSourceCounts] = Field(default_factory=dict)


@router.post("/refresh", status_code=202, response_model=RefreshStatus, response_model_exclude_unset=True)
def refresh(payload: RefreshRequest) -> dict[str, Any]:
    try:
        return start_refresh(payload.places or None, limit=payload.limit, market_ids=payload.market_ids or None, mode=payload.mode)
    except (CareerPackError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/refresh/status", response_model=RefreshStatus, response_model_exclude_unset=True)
def refresh_state() -> dict[str, Any]:
    return refresh_status()


@router.get("/updates/check")
def updates_check() -> dict[str, Any]:
    from radar.updates import check_for_update

    return check_for_update()


@router.post("/updates/install", status_code=202)
def updates_install() -> dict[str, Any]:
    from radar.updates import start_self_update

    try:
        return start_self_update()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/updates/status")
def updates_status() -> dict[str, Any]:
    from radar.updates import install_status

    return install_status()


class ScheduleRequest(BaseModel):
    days: int = Field(strict=True, ge=0, le=system.MAX_INTERVAL_DAYS)


class RefreshSchedule(BaseModel):
    backend: Literal["systemd", "internal"]
    days: int
    state: str | None
    next_run: str | None
    last_run: str | None


@router.get("/refresh/schedule", response_model=RefreshSchedule)
def refresh_schedule() -> dict[str, Any]:
    try:
        return system.schedule_status()
    except (RuntimeError, OSError, TimeoutExpired) as exc:
        raise HTTPException(503, "No se pudo consultar la programación automática.") from exc


@router.put("/refresh/schedule", response_model=RefreshSchedule)
def update_refresh_schedule(payload: ScheduleRequest) -> dict[str, Any]:
    try:
        return system.set_schedule(payload.days)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (RuntimeError, OSError, TimeoutExpired) as exc:
        raise HTTPException(503, "No se pudo aplicar la frecuencia. Revisa el planificador local.") from exc


class CaptureCoverageRow(BaseModel):
    source: str
    location: str | None
    query: str
    succeeded: int
    failed: int
    skipped: int
    found: int
    created: int
    pages: int | None
    reused: int
    discarded: int
    last_stop: str
    saturated: int
    updated: int
    relevant: int | None


@router.get("/refresh/coverage", response_model=list[CaptureCoverageRow])
def capture_coverage():
    """Aggregate recorded search outcomes, not distinct offers, over the past 30 days."""
    from radar.db.database import readonly_connection

    with readonly_connection() as conn:
        return [dict(zip(CaptureCoverageRow.model_fields, row, strict=True)) for row in conn.execute(
            """WITH runs AS (
                 SELECT json_extract(context,'$.source') portal,
                        coalesce(json_extract(context,'$.district'),json_extract(context,'$.location')) place,
                        query,status,jobs_found,jobs_created,jobs_updated,context,started_at,rowid seq,
                        coalesce(json_extract(context,'$.stop'),CASE WHEN status='skipped' THEN 'restricted'
                            WHEN status IN ('timeout','failed') THEN 'failed' ELSE 'unverified' END) reason
                 FROM ingestion_runs
                 WHERE finished_at IS NOT NULL AND datetime(started_at) >= datetime('now','-30 days')
                   AND json_type(context,'$.source')='text' AND json_type(context,'$.location') IS NOT NULL
               ), ranked AS (SELECT *,row_number() OVER(PARTITION BY portal,place,query ORDER BY started_at DESC,seq DESC) rn FROM runs)
               SELECT portal,place,query,sum(status='success'),sum(status IN ('failed','timeout')),sum(status='skipped'),
                      sum(jobs_found),sum(jobs_created),sum(json_extract(context,'$.pages')),
                      coalesce(sum(json_extract(context,'$.details_reused')),0),coalesce(sum(json_extract(context,'$.discarded')),0),
                      max(CASE WHEN rn=1 THEN reason END),sum(reason='budget'),sum(jobs_updated),
                      CASE WHEN count(json_extract(context,'$.relevant'))=sum(status='success')
                           THEN sum(json_extract(context,'$.relevant')) END
               FROM ranked GROUP BY 1,2,3 ORDER BY 7 DESC, 1,2,3"""
        )]


class WeightsUpdate(BaseModel):
    weights: dict[str, float]


@router.put("/career/weights")
def set_weights(payload: WeightsUpdate) -> dict[str, Any]:
    unknown = set(payload.weights) - set(WEIGHT_KEYS)
    if unknown or any(v < 0 or v > 1 for v in payload.weights.values()):
        raise HTTPException(status_code=422, detail="Pesos inválidos")
    set_json_setting("score_weights", payload.weights)
    profile = get_profile()
    if profile:
        recompute_scores(profile["id"])
        recompute_other_market_scores(profile["id"])
    return _career_payload()


@router.get("/doctor")
def doctor() -> dict[str, Any]:
    """Diagnóstico rápido de la instalación (equivale a /doctor)."""
    from radar.db.database import connection, database_path

    path = database_path()
    with connection() as conn:
        jobs = conn.execute("SELECT count(*) FROM jobs WHERE is_active=1").fetchone()[0]
        fresh = conn.execute(
            "SELECT count(*) FROM jobs WHERE is_active=1 AND date(published_at) >= date('now','-14 days')"
        ).fetchone()[0]
        newest = conn.execute("SELECT max(published_at) FROM jobs").fetchone()[0]
        conversations = conn.execute("SELECT count(*) FROM conversations").fetchone()[0]
        freshness_rows = conn.execute(
            """SELECT s.name, max(js.last_seen_at),
            sum(j.published_at >= datetime('now', '-7 days'))
            FROM job_sources js JOIN sources s ON s.id = js.source_id
            JOIN jobs j ON j.id = js.job_id GROUP BY s.name ORDER BY 3 DESC"""
        ).fetchall()
    backups = sorted((path.parent / "backups").glob("radar-*.db"))
    config = load_config()
    return {
        "version": __version__,
        "database": {
            "path": str(path),
            "size_mb": round(path.stat().st_size / 1e6, 1) if path.exists() else 0,
            "backups": [b.name for b in backups][-5:],
        },
        "jobs": {"active": jobs, "last_14_days": fresh, "newest_published": str(newest) if newest else None},
        "sources_freshness": [{"source": name, "last_seen": str(last_seen),
                               "published_7d": int(count or 0)} for name, last_seen, count in freshness_rows],
        "career": active_pack().name,
        "agent": {
            "enabled": agent_enabled(),
            "provider": config.provider,
            "model": config.model,
            "key": bool(config.api_key),
            "read_only": read_only(),
            "conversations": conversations,
        },
        "refresh": refresh_status(),
        "tools": len(tools.chat_tools()),
    }


@router.post("/system/backup")
def create_backup() -> dict[str, Any]:
    """Crea una copia consistente de la base de datos SQLite en la carpeta `backups/`."""
    from radar.system import backup_database

    return backup_database()


@router.get("/markets")
def markets() -> dict:
    """Describe both independent market taxonomies without changing the active career."""
    target_roles = (get_profile() or {}).get('target_roles', [])
    with connection() as conn:
        has_offers = bool(conn.execute('SELECT EXISTS(SELECT 1 FROM jobs)').fetchone()[0])
    return {
        "active": active_pack().id,
        "has_offers": has_offers,
        "markets": [
            {
                "id": pack.id,
                "name": pack.name,
                "skills": sorted(skill.name for skill in pack.skills.values()),
                "focus_areas": [area for area in target_roles if area in pack.core_areas | pack.adjacent_areas],
                "areas": {"core": sorted(pack.core_areas), "adjacent": sorted(pack.adjacent_areas)},
            }
            for pack in list_packs()
        ]
    }


@router.get("/markets/{market_id}/profile")
def market_profile(market_id: str) -> dict:
    from radar.markets import search_profile

    try:
        return search_profile(market_id)
    except CareerPackError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/markets/{market_id}/profile")
def update_market_profile(market_id: str, preferences: dict[str, Any]) -> dict:
    from radar.markets import save_search_profile

    try:
        return save_search_profile(market_id, preferences)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
