"""Actualización del mercado desde la app: captura ofertas de la carrera activa en segundo plano.

Usa la misma ingesta que `radar refresh` (Computrabajo y, si `python-jobspy` está instalado, Indeed/LinkedIn),
dentro del proceso y un paso a la vez. Solo una actualización a la vez.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from typing import Any

from radar.capture_plan import CaptureMode, Checkpoint, district_location, prepare_steps
from radar.careers import active_pack, load_pack
from radar.db.queries import get_profile
from radar.db.repository import recompute_other_market_scores, recompute_scores
from radar.geolocation import infer_location
from radar.scheduled_capture import capture_lock
from radar.sources.base import http_status

STEP_TIMEOUT = 150
MAX_LOCATIONS = 3
# Place-focused requests remain small; full multi-market refresh uses all configured queries.
MAX_QUERIES = 4
MAX_STEPS = 24

_lock = threading.Lock()
_state: dict[str, Any] = {"running": False, "done": 0, "total": 0, "created": 0, "errors": [],
                          "started_at": None, "finished_at": None, "current": None, "mode": "focused", "status": "idle"}


def _sources() -> list[str]:
    from radar.capture import available_sources

    return available_sources()


def search_locations(places: list[str] | None = None) -> list[str]:
    """Nombres que entienden las fuentes: 'Lima' para cualquier distrito de Lima/Callao, o la ciudad."""
    names: list[str] = []
    for place in places or (get_profile() or {}).get("locations", []) or ["Lima"]:
        point = infer_location(place)
        if point is None:
            continue
        name = "Lima" if point.precision == "district" else point.label
        if name not in names:
            names.append(name)
    return (names or ["Lima"])[:MAX_LOCATIONS]


def _run_step(step: dict[str, Any]) -> dict[str, Any]:
    """Ejecuta una búsqueda de ingesta en el proceso y devuelve su resumen; falla si el portal no responde a tiempo."""
    from radar.pipeline import run_ingestion

    result = run_ingestion(step["source"], step["query"], step["location"], step["limit"], step["max_age_days"],
                           search_timeout=STEP_TIMEOUT, market_ids=step.get("market_ids"), district=step.get('district'),
                           mode=step.get('mode', 'focused'))
    return result if isinstance(result, dict) else {}


def _start_worker(target: Callable[..., None], args: tuple, *, mode: str, total: int, market_ids: list[str],
                  current: str | None = None) -> dict[str, Any]:
    def finished(error: Exception | None = None) -> None:
        with _lock:
            if error is not None:
                _state["errors"].append(str(error)[:160])
                _state["status"] = "failed"
            _state.update(running=False, current=None, finished_at=time.time())

    def work(guard: ExitStack) -> None:
        try:
            with guard:
                target(*args)
        except Exception as exc:  # noqa: BLE001 - visible through the shared capture status
            finished(exc)
        else:
            finished()

    with ExitStack() as stack:
        with _lock:
            if _state["running"] or not stack.enter_context(capture_lock()):
                raise RuntimeError("Ya hay una captura en curso.")
            _state.update(running=True, done=0, total=total, created=0, errors=[], source_counts={},
                          started_at=time.time(), finished_at=None, current=current, mode=mode,
                          status="running", market_ids=market_ids)
        guard = stack.pop_all()  # Keep the file lock until the background work ends.
        try:
            threading.Thread(target=work, args=(guard,), daemon=True, name="radar-refresh").start()
        except Exception as exc:
            guard.close()
            finished(exc)
            raise
    return refresh_status()


def _work(steps: list[dict[str, Any]]) -> None:
    from radar.pipeline import record_paused

    checkpoint = None
    if steps and 'mode' in steps[0]:
        checkpoint = Checkpoint(steps, steps[0]['mode'], manual=True, max_age_days=steps[0]['max_age_days'],
                                market_ids=_state['market_ids'])
        steps = checkpoint.steps
        with _lock:
            _state['total'] = len(steps)
    blocked = {}
    for step in steps:
        with _lock:
            _state["current"] = f"{step['source']} · {step['query']} · {step['location'] or 'Perú'}"
            counts = _state["source_counts"].setdefault(step["source"], {"succeeded": 0, "failed": 0, "skipped": 0})
        try:
            if blocked.get(step['source'], 0) >= 2:
                record_paused(step, step.get('mode', 'focused'), step['max_age_days'])
                summary = {'skipped': True}
            else:
                summary = _run_step(step)
                blocked[step['source']] = 2 if summary.get('stop') == 'restricted' else 0
            with _lock:
                if summary.get('stop') == 'restricted':
                    _state['errors'].append(f"{step['source']}: acceso a detalles restringido; se conservaron las tarjetas.")
                _state["created"] += int(summary.get("created", 0))
                counts["skipped" if summary.get("skipped") else "succeeded"] += 1
        except Exception as exc:  # noqa: BLE001 - un portal caído no detiene la actualización
            code = http_status(exc)
            blocked[step['source']] = 2 if code == 429 else blocked.get(step['source'], 0) + 1 if code == 403 else 0
            with _lock:
                counts["failed"] += 1
                _state["errors"].append(str(exc)[:160])
        if checkpoint:
            checkpoint.advance()
        with _lock:
            _state["done"] += 1
    if checkpoint:
        checkpoint.finish()
    profile = get_profile()
    if profile:
        try:
            recompute_scores(profile["id"])
            recompute_other_market_scores(profile["id"])
        except Exception as exc:  # noqa: BLE001 - se informa, no se interrumpe
            with _lock:
                _state["errors"].append(f"puntaje: {exc}"[:160])
    from radar.company_registry import refresh_cached_companies
    from radar.source_fetch import close_worker

    close_worker()
    with _lock:
        _state["current"] = "Empresas · SUNAT local"
    refresh_cached_companies()
    with _lock:
        succeeded = any(counts["succeeded"] for counts in _state["source_counts"].values())
        partial = _state['errors'] or any(counts['skipped'] for counts in _state['source_counts'].values())
        _state["status"] = "failed" if not succeeded else "partial" if partial else "success"


def start_refresh(
    places: list[str] | None = None,
    queries: list[str] | None = None,
    limit: int = 50,
    max_age_days: int = 14,
    market_ids: list[str] | None = None,
    mode: CaptureMode = 'regular',
) -> dict[str, Any]:
    from radar.capture import national_steps

    sources = _sources()
    locations = search_locations(places)
    packs = [load_pack(key) for key in dict.fromkeys(market_ids)] if market_ids else [active_pack()]
    if mode == 'deep':
        ids = [pack.id for pack in packs]
        return _start_worker(_run_exhaustive, (ids, [place for place in locations if place != 'Lima']), mode=mode,
                             total=0, market_ids=ids, current='Preparando captura profunda')
    if mode == 'incremental':
        max_age_days = min(2, max_age_days)
    per_pack = [list(dict.fromkeys([*getattr(pack, "market_queries", ()), *pack.queries])) for pack in packs]
    # Give each selected market an early turn; merge shared queries without duplicate downloads.
    interleaved = [items[i] for i in range(max((len(items) for items in per_pack), default=0)) for items in per_pack if i < len(items)]
    chosen = list(dict.fromkeys(q for q in (queries if queries is not None else interleaved)
                                if q and not q.startswith("-")))
    steps = [
        {"source": source, "query": query, "location": location, "limit": min(max(limit, 1), 50), "max_age_days": max_age_days,
         "market_ids": [pack.id for pack, items in zip(packs, per_pack, strict=True) if queries is not None or query in items]}
        for query in chosen for location in locations for source in sources
    ]
    if queries is None:
        national = {}
        for pack in packs:
            for step in national_steps(pack.national_queries, sources, min(max(limit, 1), 25)):
                key = (step["source"], step["query"])
                entry = national.setdefault(key, {**step, "max_age_days": max_age_days, "market_ids": []})
                entry["market_ids"].append(pack.id)
        steps = [*national.values(), *steps]
        if not places or mode in {'districts', 'regions', 'global'}:
            steps = prepare_steps(steps, packs, sources, mode, manual=True, limit=limit)
            for step in steps:
                step.update(mode=mode, max_age_days=max_age_days)
    return _start_worker(_work, (steps,), mode=mode, total=len(steps), market_ids=[pack.id for pack in packs])


def start_place_refresh(place: str, limit: int = 25, max_age_days: int = 14) -> dict[str, Any]:
    """Trae ofertas nuevas enfocadas en un distrito o ciudad, en segundo plano.

    Computrabajo uses a district path, JobSpy a location hint and other sources a keyword.
    These are discovery hints, not confirmed job locations.
    """
    point = infer_location(place)
    if point is None or (point.precision == "department" and point.label == "Lima" and place.strip().lower() != "lima"):
        raise ValueError(f"Lugar desconocido: {place}")
    sources = _sources()
    is_district = point.precision == "district"
    city = "Lima" if is_district else point.label
    pack = active_pack()
    queries = pack.queries if city == "Lima" else pack.national_queries or pack.queries
    chosen = [q for q in queries if q and not q.startswith("-")][:MAX_QUERIES]
    steps: list[dict[str, Any]] = []
    for query in chosen:
        for name in sources:
            if name == 'computrabajo' and is_district:
                where, keyword = district_location(point.label), query
            elif name in {'jobspy', 'indeed', 'linkedin'}:
                where, keyword = (f"{point.label}, Lima" if is_district else city), query
            else:
                where, keyword = city, (f"{query} {point.label}" if is_district else query)
            steps.append({"source": name, "query": keyword, "location": where,
                          "district": point.label if is_district else None,
                          "limit": min(max(limit, 1), 50), "max_age_days": max_age_days})
    steps = steps[:MAX_STEPS]
    started = _start_worker(_work, (steps,), mode="focused", total=len(steps), market_ids=[pack.id])
    return {**started, "place": point.label, "note": "Se ejecuta en segundo plano; consulta get_refresh_status."}


def _apply_capture_event(event: dict[str, Any]) -> None:
    with _lock:
        if event["event"] == "started":
            _state["total"] = int(event["total"])
            _state["market_ids"] = list(event["market_ids"])
        elif event["event"] == "step":
            _state["done"] += 1
            _state["current"] = event.get("current")
            _state["created"] += int(event.get("created", 0))
            if event.get("failed"):
                _state["errors"].append(f"Falló: {event.get('current', 'búsqueda')}")
        elif event["event"] == "maintenance":
            _state["current"] = "Control de calidad, resumen y respaldo"
        elif event["event"] == "finished":
            _state["status"] = event["status"]
            _state["source_counts"] = event["source_counts"]
            _state["errors"].extend(str(item)[:160] for item in event.get("maintenance_failed", []))


@contextmanager
def scheduled_capture_progress() -> Iterator[Callable[[dict[str, Any]], None]]:
    """Publish internal scheduler progress through refresh_status() so the UI shows activity."""
    with _lock:
        _state.update(
            running=True, done=0, total=0, created=0, errors=[], source_counts={},
            started_at=time.time(), finished_at=None, current="Captura programada",
            mode="scheduled", status="running", market_ids=[],
        )
    try:
        yield _apply_capture_event
    except Exception as exc:
        with _lock:
            _state["errors"].append(str(exc)[:160])
            _state["status"] = "failed"
        raise
    finally:
        with _lock:
            if _state["status"] == "running":
                _state["status"] = "success"
            _state.update(running=False, current=None, finished_at=time.time())


def _run_exhaustive(market_ids: list[str], cities: list[str]) -> None:
    """Run the regular capture pipeline with a wider one-off search window and publish progress."""
    from radar.capture import run_capture

    run_capture(cities=cities, market_ids=market_ids, max_age_days=10, lima_limit=100, city_limit=50,
                no_rotation=True, progress=_apply_capture_event)


def start_exhaustive_refresh() -> dict[str, Any]:
    """Start a one-off broad capture using every configured market and the normal capture pipeline."""
    from radar.settings import get_json_setting

    market_ids = get_json_setting("capture_market_ids", []) or [active_pack().id]
    # Validate selected pack IDs before launching the background thread.
    packs = [load_pack(key) for key in dict.fromkeys(market_ids)]
    if not packs:
        packs = [active_pack()]
    cities = [item.strip() for item in os.getenv("RADAR_CITIES", "").split(",") if item.strip()]
    ids = [pack.id for pack in packs]
    started = _start_worker(_run_exhaustive, (ids, cities), mode="exhaustive", total=0, market_ids=ids,
                            current="Preparando captura amplia")
    return {**started, "note": "Captura amplia en segundo plano; consulta get_refresh_status."}


def refresh_status() -> dict[str, Any]:
    with _lock:
        snapshot = dict(_state, errors=list(_state["errors"]))
        if "source_counts" in _state:
            snapshot["source_counts"] = {source: counts.copy() for source, counts in _state["source_counts"].items()}
        return snapshot
