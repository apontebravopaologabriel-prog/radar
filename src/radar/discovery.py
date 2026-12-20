"""Join fresh cards to prior source observations before downloading detail pages."""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace

from radar.db.database import connection
from radar.domain.models import RawJob
from radar.sources.base import fetch_details, http_status
from radar.sources.computrabajo import ComputrabajoSource
from radar.sources.empleos_peru import EmpleosPeruSource
from radar.sources.jobspy import JobSpySource


def _signature(job: RawJob) -> str:
    # Relative time labels change every minute; compare the card's actual fields instead.
    fields = [job.title, job.company, job.location, job.description, job.salary_min, job.salary_max,
              job.salary_currency, job.salary_period, job.employment_type, job.work_mode,
              job.published_at.date().isoformat() if job.published_at else None]
    return hashlib.sha256(json.dumps(fields, default=str).encode()).hexdigest()


def _with_evidence(card: RawJob, enriched: RawJob, *, fetched: bool) -> RawJob:
    return replace(enriched, discovery_query=card.discovery_query, discovery_page=card.discovery_page,
                   card_hash=card.card_hash, detail_fetched=fetched, url=card.url, external_id=card.external_id,
                   published_at=card.published_at or enriched.published_at)


def _download(cards: list[RawJob], hours_old: int | None) -> list[RawJob]:
    """Network only. This runs in a disposable worker during scheduled/manual refresh."""
    from radar.sources.computrabajo_native import enrich_cards

    if not cards:
        return []
    if cards[0].source == ComputrabajoSource.name:
        source = ComputrabajoSource()
        items = enrich_cards([dict(card.raw_payload) for card in cards])
        return [_with_evidence(card, source._to_job(item), fetched=bool(item.get('description')))
                for card, item in zip(cards, items, strict=True)]
    if cards[0].source == EmpleosPeruSource.name:
        mtpe = EmpleosPeruSource()
        items = fetch_details([card.raw_payload for card in cards], mtpe._enrich_detail)
        return [_with_evidence(card, mtpe._to_job(item), fetched=bool(item.get('jobDescription') or item.get('descripcion') or item.get('description')))
                for card, item in zip(cards, items, strict=True)]
    return JobSpySource(sites=['linkedin'])._enrich_linkedin_jobs(cards, hours_old)


def enrich_fresh(jobs: list[RawJob], hours_old: int | None, timeout: float | None) -> dict:
    from radar.source_fetch import run_in_process

    pending = []
    previous = {}
    reused = 0
    with connection() as conn:
        for index, job in enumerate(jobs):
            if job.source not in {ComputrabajoSource.name, EmpleosPeruSource.name, 'JobSpy/LinkedIn'} or not job.url:
                continue
            if job.source == EmpleosPeruSource.name and any(job.raw_payload.get(key) for key in ('jobDescription', 'descripcion', 'description')):
                continue
            job.card_hash = _signature(job)
            row = conn.execute('''SELECT j.description_raw, j.employment_type, j.work_mode, js.raw_payload,
                    d.card_hash, datetime(d.detail_checked_at) >= datetime('now','-3 days'),
                    (SELECT latest.card_hash FROM job_discoveries latest WHERE latest.source_id=js.source_id
                       AND latest.source_url=js.source_url ORDER BY latest.rowid DESC LIMIT 1)
                FROM job_sources js JOIN sources s ON s.id=js.source_id JOIN jobs j ON j.id=js.job_id
                LEFT JOIN job_discoveries d ON d.source_id=js.source_id AND d.source_url=js.source_url
                    AND d.job_id=js.job_id AND d.detail_checked_at IS NOT NULL
                WHERE s.name=%s AND ((js.source_url=%s AND js.external_id IS NULL) OR js.external_id=%s)
                ORDER BY js.last_seen_at DESC, d.detail_checked_at DESC LIMIT 1''', (job.source, job.url, job.external_id or None)).fetchone()
            if row and row[0]:
                previous[index] = row[0]
                if row[4] == row[6] == job.card_hash and row[5] and row[3] and row[3] != '{}':
                    payload = json.loads(row[3])
                    if job.source != 'JobSpy/LinkedIn' and not any(payload.get(k) for k in ('jobDescription', 'descripcion', 'description')):
                        pending.append(index)
                        continue
                    if job.source == ComputrabajoSource.name:
                        cached = ComputrabajoSource()._to_job(payload)
                    elif job.source == EmpleosPeruSource.name:
                        cached = EmpleosPeruSource()._to_job(payload)
                    else:
                        cached = replace(job, description=row[0], employment_type=row[1], work_mode=row[2], raw_payload=payload)
                    jobs[index] = _with_evidence(job, cached, fetched=False)
                    reused += 1
                    continue
            pending.append(index)
    interruption = None
    if pending:
        args = ([jobs[index] for index in pending], hours_old)
        try:
            result = run_in_process(_download, args, timeout) if timeout is not None else _download(*args)
        except Exception as exc:
            if http_status(exc) not in (403, 429):
                raise
            # Preserve already discovered cards without retrying restricted detail endpoints.
            interruption = http_status(exc)
            result = args[0]
        for index, job in zip(pending, result, strict=True):
            # An incomplete card (e.g. only a salary line) must not overwrite a rich description.
            if not job.detail_fetched and index in previous:
                job.description = previous[index]
            jobs[index] = job
    return {'details_reused': reused, 'details_fetched': sum(job.detail_fetched for job in jobs),
            'detail_restriction': interruption}
