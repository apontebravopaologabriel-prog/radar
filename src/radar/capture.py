"""Cross-platform scheduled market capture driven by the active career packs.

Download workers have bounded lifetimes; database writes and maintenance stay
in the parent. Independent source failures do not stop the remaining searches.
The CLI, systemd service and internal scheduler share this entry point.
"""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from radar.capture_plan import CaptureMode, Checkpoint, prepare_steps
from radar.careers import active_pack, load_pack
from radar.sources.base import http_status

STEP_TIMEOUT = 180
DEFAULT_MAX_AGE_DAYS = 10
DEFAULT_STALE_DAYS = 45
DEFAULT_LIVENESS_LIMIT = 150
LIMA_LIMIT = 50
CITY_LIMIT = 25


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() not in {"0", "false", "no", ""}


def _cities(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        raw = os.getenv("RADAR_CITIES", "")
    items = raw.split(",") if isinstance(raw, str) else raw
    return [city.strip() for city in items if city and city.strip()]


def _env_limit(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def _rotation_offset(source: str, limit: int) -> int:
    # JobSpy siempre devuelve la misma primera pagina: rotar 3 paginas por dia para
    # cosechar el top-150 reciente en 3 corridas sin repetir requests identicos.
    if source not in {"indeed", "linkedin"} or os.getenv("RADAR_JOBSPY_NO_ROTATION") == "1":
        return 0
    return (datetime.now(UTC).date().toordinal() % 3) * limit


def jobspy_sites() -> list[str]:
    from radar.sources.jobspy import JobSpySource

    if not importlib.util.find_spec('jobspy'):
        return []
    return [site for site in JobSpySource().sites if site in {'indeed', 'linkedin'}]


def available_sources(computrabajo: bool | None = None, extra_sources: list[str] | None = None) -> list[str]:
    """Shared by focused, scheduled and exhaustive searches, including optional installs."""
    sites = jobspy_sites()
    if computrabajo is None:
        computrabajo = _flag('RADAR_COMPUTRABAJO_ENABLED', True)
    if computrabajo:
        sites.append('computrabajo')
    if extra_sources is None:
        configured = os.getenv('RADAR_EXTRA_SOURCES', '').strip()
        extra_sources = configured.split(',') if configured else [
            source for source, flag in [('bumeran', 'RADAR_BUMERAN_ENABLED'), ('empleos', 'RADAR_EMPLEOS_ENABLED')]
            if _flag(flag, True)]
    extras = [item.strip().lower() for item in extra_sources if item.strip().lower() in {'bumeran', 'empleos'}]
    return list(dict.fromkeys([*sites, *extras]))


def national_steps(queries: tuple[str, ...], sources: list[str], limit: int, *, exhaustive: bool = False) -> list[dict[str, Any]]:
    """Rotate small batches weekly; only adapters with an unfiltered national search participate."""
    if queries and not exhaustive:
        batches = [queries[i:i + 4] for i in range(0, len(queries), 4)]
        queries = batches[(datetime.now(UTC).date().toordinal() // 7) % len(batches)]
    return [{"source": source, "query": query, "location": None, "limit": limit, "offset": 0}
            for query in queries for source in sources if source in {"computrabajo", "bumeran"}]


def plan_steps(
    cities: list[str],
    computrabajo: bool,
    queries: tuple[str, ...],
    city_queries: tuple[str, ...],
    extra_sources: list[str] | None = None,
    *,
    lima_limit: int | None = None,
    city_limit: int | None = None,
    no_rotation: bool = False,
    national_queries: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Lista ordenada de búsquedas: Lima con las amplias del paquete y cada ciudad con las cortas."""
    sources = available_sources(computrabajo, extra_sources)

    def expand(base_limit: int) -> list[tuple[str, int]]:
        # Indeed y LinkedIn como pasos separados: limites propios, aislamiento de
        # fallos/429 por sitio y rotacion de pagina independiente. Computrabajo,
        # Indeed y Bumeran son las fuentes gratuitas que mas rinden y no se bloquean
        # en rafaga: piden el doble de resultados. LinkedIn queda a la mitad (guest, 429).
        expanded: list[tuple[str, int]] = []
        for name in sources:
            if name == 'linkedin':
                expanded.append((name, max(10, base_limit // 2)))
            elif name in {'indeed', 'computrabajo', 'bumeran'}:
                expanded.append((name, base_limit * 2))
            else:
                expanded.append((name, base_limit))
        return expanded

    lima_limit = lima_limit or _env_limit("RADAR_LIMA_LIMIT", LIMA_LIMIT)
    city_limit = city_limit or _env_limit("RADAR_CITY_LIMIT", CITY_LIMIT)
    def offset(source: str, limit: int) -> int:
        return 0 if no_rotation else _rotation_offset(source, limit)
    steps = [
        {"source": s, "query": q, "location": "Lima", "limit": lim, "offset": offset(s, lim)}
        for q in queries for s, lim in expand(lima_limit)
    ]
    for city in cities:
        steps += [
            {"source": s, "query": q, "location": city, "limit": lim, "offset": offset(s, lim)}
            for q in city_queries for s, lim in expand(city_limit)
        ]
    national = national_steps(national_queries, sources, city_limit, exhaustive=no_rotation)
    return [*national, *steps]


def run_capture(
    cities: str | list[str] | None = None,
    max_age_days: int | None = None,
    computrabajo: bool | None = None,
    log: Callable[[str], None] = lambda line: print(line, flush=True),  # sin búfer: `tail -f refresh.log` ve el avance
    step_timeout: float = STEP_TIMEOUT,
    market_ids: list[str] | None = None,
    lima_limit: int | None = None,
    city_limit: int | None = None,
    no_rotation: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
    mode: CaptureMode = 'regular',
) -> dict[str, Any]:
    from radar.db.repository import capture_market_snapshot, expire_stale_jobs, repair_data_quality
    from radar.liveness import check_application_status
    from radar.pipeline import run_ingestion
    from radar.system import backup_database

    if no_rotation:
        mode = 'deep'
    if mode == 'deep':
        no_rotation = True
        lima_limit, city_limit = lima_limit or 100, city_limit or 50
    age = max_age_days if max_age_days is not None else (2 if mode == 'incremental' else int(os.getenv('RADAR_MAX_AGE_DAYS', DEFAULT_MAX_AGE_DAYS)))
    use_computrabajo = computrabajo if computrabajo is not None else _flag("RADAR_COMPUTRABAJO_ENABLED", True)
    from radar.settings import get_json_setting

    selected = market_ids or get_json_setting("capture_market_ids", []) or [active_pack().id]
    packs = [load_pack(key) for key in dict.fromkeys(selected)]
    planned = [plan_steps(_cities(cities), use_computrabajo, tuple(dict.fromkeys((*p.market_queries, *p.queries))),
                          p.national_queries[:4] or p.queries,
                          lima_limit=lima_limit, city_limit=city_limit, no_rotation=no_rotation,
                          national_queries=p.national_queries) for p in packs]
    steps = []
    # Interleave packs so a limited run does not systematically starve the second market.
    by_key = {}
    for i in range(max((len(p) for p in planned), default=0)):
        for pack, plan in zip(packs, planned, strict=True):
            if i >= len(plan):
                continue
            step = plan[i]
            key = (step["source"], step["query"], step["location"])
            if key not in by_key:
                by_key[key] = {**step, "market_ids": []}
                steps.append(by_key[key])
            by_key[key]["market_ids"].append(pack.id)
    steps = prepare_steps(steps, packs, available_sources(use_computrabajo), mode)
    checkpoint = Checkpoint(steps, mode, manual=False, max_age_days=age, market_ids=[p.id for p in packs])
    steps = checkpoint.steps
    failed: list[str] = []
    created = 0
    created_by_source: dict[str, int] = {}
    source_counts: dict[str, dict[str, int]] = {}
    blocked_counts: dict[str, int] = {}
    skipped: list[str] = []
    maintenance_failed: list[str] = []

    def run_step(label: str, fn: Callable[[], Any], *, source: str | None = None) -> Any:
        log(f"[{label}]")
        try:
            result = fn()
            if source:
                blocked_counts[source] = 0
            return result
        except Exception as exc:  # noqa: BLE001 - isolate independent source failures
            log(f"[{label}] FAILED: {str(exc)[:200]}")
            failed.append(label)
            if source:
                status = http_status(exc)
                blocked_counts[source] = 2 if status == 429 else blocked_counts.get(source, 0) + 1 if status == 403 else 0
            else:
                maintenance_failed.append(label)
            return None

    log(f"{datetime.now(UTC).isoformat(timespec='seconds')} Radar capture: markets={','.join(p.id for p in packs)} max_age_days={age} steps={len(steps)}")
    if progress:
        progress({"event": "started", "total": len(steps), "market_ids": [p.id for p in packs]})
    for step in steps:
        counts = source_counts.setdefault(step["source"], {"succeeded": 0, "failed": 0, "skipped": 0})
        where = "" if step["location"] == "Lima" else f" [{step['location'] or 'Perú'}]"
        if blocked_counts.get(step["source"], 0) >= 2:
            from radar.pipeline import record_paused

            record_paused(step, mode, age)
            checkpoint.advance()
            counts["skipped"] += 1
            skipped.append(f"{step['source']}{where}: {step['query']}")
            if progress:
                progress({"event": "step", "current": f"{step['source']} · {step['query']}{where}", "skipped": True})
            continue
        stats = run_step(
            f"{step['source']}{where}: {step['query']}",
            lambda s=step: run_ingestion(s["source"], s["query"], s["location"], s["limit"], age,
                                         search_timeout=step_timeout, market_ids=s["market_ids"],
                                         offset=s.get("offset", 0), district=s.get('district'), mode=mode), source=step["source"],
        )
        if isinstance(stats, dict) and stats.get("skipped"):
            # Fuente en cooldown (p. ej. LinkedIn 429): no es un exito vacio ni un fallo.
            counts["skipped"] += 1
            skipped.append(f"{step['source']}{where}: {step['query']}")
        else:
            counts["failed" if stats is None else "succeeded"] += 1
        if isinstance(stats, dict):
            if stats.get('stop') == 'restricted':
                blocked_counts[step['source']] = 2
                failed.append(f"{step['source']}{where}: {step['query']} (details restricted; cards preserved)")
            created += int(stats.get("created", 0))
            created_by_source[step["source"]] = created_by_source.get(step["source"], 0) + int(stats.get("created", 0))
            log(f"[{step['source']}] {step['query']} created={stats.get('created', 0)} "
                f"stale_discarded={stats.get('discarded_stale_or_undated', 0)}")
        checkpoint.advance()
        if progress:
            progress({"event": "step", "current": f"{step['source']} · {step['query']}{where}",
                      "created": int(stats.get("created", 0)) if isinstance(stats, dict) else 0,
                      "failed": stats is None})
    checkpoint.finish()
    from radar.source_fetch import close_worker

    close_worker()
    if progress:
        progress({"event": "maintenance"})
    run_step("quality: repair-data", repair_data_quality)
    run_step("quality: expire-stale", lambda: expire_stale_jobs(int(os.getenv("RADAR_STALE_AFTER_DAYS", DEFAULT_STALE_DAYS))))
    run_step("quality: check-applications", lambda: check_application_status(int(os.getenv("RADAR_LIVENESS_CHECK_LIMIT", DEFAULT_LIVENESS_LIMIT))))
    from radar.company_registry import refresh_cached_companies

    run_step("market: snapshot", capture_market_snapshot)
    run_step("companies: local SUNAT lookup", refresh_cached_companies)
    run_step("backup: sqlite", backup_database)
    source_successes = sum(counts["succeeded"] for counts in source_counts.values())
    summary = {"steps": len(steps), "failed": failed, "created": created, "created_by_source": created_by_source,
               "source_successes": source_successes, "source_counts": source_counts,
               "skipped": skipped, "maintenance_failed": maintenance_failed,
               "status": "failed" if maintenance_failed or not source_successes else "partial" if failed or skipped else "success"}
    if progress:
        progress({"event": "finished", **summary})
    log(f"SUMMARY: {len(failed)} step(s) failed: {', '.join(failed)}" if failed else "SUMMARY: all steps completed")
    if skipped:
        log(f"PAUSED: {len(skipped)} searches skipped by source restrictions or cooldown")
    log(datetime.now(UTC).isoformat(timespec="seconds"))
    return summary
