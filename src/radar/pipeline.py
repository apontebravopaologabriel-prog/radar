from __future__ import annotations

import json
import time

from radar.careers import active_pack, list_packs, load_pack
from radar.db.database import connection
from radar.db.repository import ingest_jobs
from radar.freshness import DEFAULT_MAX_AGE_DAYS, filter_recent_jobs
from radar.sources.base import JobSource, http_status
from radar.sources.bumeran import BumeranSource
from radar.sources.computrabajo import ComputrabajoSource
from radar.sources.empleos_peru import EmpleosPeruSource
from radar.sources.getonboard import GetOnBoardSource
from radar.sources.himalayas import HimalayasSource
from radar.sources.jobspy import JobSpySource
from radar.sources.remotive import RemotiveSource


def resolve_source(source_name: str) -> JobSource:
    key = source_name.strip().lower()
    if key == "computrabajo":
        return ComputrabajoSource()
    if key in {"bumeran", "laborum"}:
        return BumeranSource()
    if key in {"empleos", "empleos_peru", "empleosperu"}:
        return EmpleosPeruSource()
    if key == "remotive":
        return RemotiveSource()
    if key == "getonboard":
        return GetOnBoardSource()
    if key == "himalayas":
        return HimalayasSource()
    if key.startswith("indeed:"):
        parts = key.split(":")
        if len(parts) in {2, 3} and len(parts[1]) == 2:
            return JobSpySource(sites=["indeed"], country=parts[1].upper(), remote_only=len(parts) == 3 and parts[2] == "remote")
    if key in {"indeed", "linkedin", "google", "glassdoor"}:
        return JobSpySource(sites=[key])
    return JobSpySource()


def record_paused(step: dict, mode: str, max_age_days: int) -> None:
    context = {key: step.get(key) for key in ('location', 'district', 'source', 'limit', 'offset')}
    context.update(mode=mode, requested_market_ids=step.get('market_ids', []), stop='restricted', max_age_days=max_age_days)
    with connection() as conn:
        conn.execute("""INSERT INTO ingestion_runs(query,context,status,finished_at,errors)
                        VALUES (%s,%s,'skipped',now(),%s)""",
                     (step['query'], json.dumps(context), json.dumps(['source_paused'])))


def run_ingestion(
    source_name: str,
    query: str,
    location: str | None,
    limit: int = 25,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    *, search_timeout: float | None = None, market_ids: list[str] | None = None, offset: int = 0,
    district: str | None = None, mode: str = 'single',
) -> dict:
    pack = active_pack()
    hours_old = max_age_days * 24 if max_age_days and max_age_days > 0 else None
    context = {"source": source_name, "location": location, "limit": limit, "offset": offset,
               "district": district, "mode": mode,
               "hours_old": hours_old,
               "max_age_days": max_age_days, "reference_market_id": pack.id,
               "requested_market_ids": [load_pack(key).id for key in market_ids] if market_ids else [pack.id]}
    from radar.classification_text import CLASSIFIER_VERSION
    from radar.markets import pack_hash

    context["classifier_version"] = CLASSIFIER_VERSION
    context["classification_rules_hashes"] = {p.id: pack_hash(p) for p in list_packs()}
    with connection() as conn:
        run = conn.execute("INSERT INTO ingestion_runs(query,context) VALUES (%s,%s) RETURNING id",
                           (query, json.dumps(context))).fetchone()[0]
    if source_name.strip().lower() == "linkedin":
        from radar.sources.jobspy import linkedin_blocked

        if linkedin_blocked():
            # Cooldown tras un 429: omitida a proposito, no un mercado vacio.
            with connection() as conn:
                conn.execute("UPDATE ingestion_runs SET status='skipped',finished_at=now(),jobs_found=0,errors=%s WHERE id=%s",
                             (json.dumps(["linkedin_cooldown"]), run))
            return {"created": 0, "updated": 0, "duplicates": 0, "discarded_stale_or_undated": 0,
                    "max_age_days": max_age_days, "skipped": True, "skip_reason": "linkedin_cooldown"}  # type: ignore[return-value]
    try:
        from radar.source_fetch import discover, fetch_jobs

        started = time.monotonic()
        if search_timeout is not None:
            jobs = fetch_jobs(source_name, query, location, limit, search_timeout,
                              hours_old=hours_old, offset=offset)
        else:
            jobs = discover(resolve_source(source_name), query, location, limit, hours_old, offset)
        context['pages'] = getattr(jobs, 'pages', None)
        context['stop'] = getattr(jobs, 'stop', None) or ('empty' if not jobs else 'budget' if len(jobs) >= limit else 'unverified')
        recent_jobs, discarded = filter_recent_jobs(jobs, max_age_days)
        if getattr(jobs, 'deferred', False):
            from radar.discovery import enrich_fresh

            remaining = None if search_timeout is None else max(0, search_timeout - (time.monotonic() - started))
            context.update(enrich_fresh(recent_jobs, hours_old, remaining))
            if context.get('detail_restriction'):
                context['stop'] = 'restricted'
        context['discarded'] = discarded
        if district:
            from radar.geolocation import infer_location

            target = infer_location(district)
            context['district_matches'] = sum(infer_location(job.location) == target for job in recent_jobs) if target else 0
        with connection() as conn:
            conn.execute("UPDATE ingestion_runs SET jobs_found=%s,context=%s WHERE id=%s", (len(jobs), json.dumps(context), run))
        stats = ingest_jobs(recent_jobs, pack, run_id=run, query=query)
    except Exception as exc:
        from radar.sources.jobspy import SourceSkipped

        if isinstance(exc, SourceSkipped) or str(exc) == 'linkedin_cooldown':
            with connection() as conn:
                conn.execute("UPDATE ingestion_runs SET status='skipped',finished_at=now(),jobs_found=0,errors=%s WHERE id=%s",
                             (json.dumps([str(exc)]), run))
            return {"created": 0, "updated": 0, "duplicates": 0, "discarded_stale_or_undated": 0,
                    "max_age_days": max_age_days, "skipped": True, "skip_reason": str(exc)}  # type: ignore[return-value]
        code = http_status(exc)
        context['stop'] = 'restricted' if code in (403, 429) else 'failed'
        with connection() as conn:
            conn.execute("UPDATE ingestion_runs SET status=%s,finished_at=now(),errors=%s,context=%s WHERE id=%s",
                         ("timeout" if isinstance(exc, TimeoutError) else "failed", json.dumps([str(exc)]), json.dumps(context), run))
        raise
    stats["discarded_stale_or_undated"] = discarded
    stats["max_age_days"] = max_age_days
    stats['stop'] = context['stop']
    return stats
