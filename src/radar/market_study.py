"""Descriptive statistics for career paths and the coverage of each sampled market."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from statistics import median

from pydantic import BaseModel

from radar.careers import list_packs, load_pack
from radar.db.database import connection
from radar.geolocation import LIMA_PLACES
from radar.normalize import normalize_text
from radar.salary import monthly_pen


class PathRow(BaseModel):
    market: str
    area: str | None
    count: int
    employers: int
    experience_count: int
    entry_count: int
    experience_median_months: float | None
    leadership: int
    monthly_salary_count: int
    monthly_median: float | None
    skills: dict[str, int]
    months: dict[str, int]


class Study(BaseModel):
    unique: int
    shared: int
    paths: list[PathRow]


def _path(market, area, jobs, employers, skills):
    pay = [value for row in jobs if (value := monthly_pen(row)) is not None and value > 0]
    months = [row['required_years_min'] for row in jobs if row['required_years_min'] is not None]
    counts = Counter(name for row in jobs for name in skills.get(row['id'], []))
    leaders = {'Supervisión', 'Jefatura', 'Gerencia', 'Subgerencia', 'Superintendencia', 'Dirección', 'Liderazgo técnico'}
    return PathRow(market=market, area=area, count=len(jobs),
                   employers=len({employers[row['id']] for row in jobs if row['id'] in employers}),
                   experience_count=len(months), entry_count=sum(m <= 12 for m in months),
                   experience_median_months=median(months) if months else None,
                   leadership=sum(row['role'] in leaders for row in jobs),
                   monthly_salary_count=len(pay), monthly_median=median(pay) if pay else None,
                   skills=dict(sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:10]),
                   months=dict(sorted(Counter(row['month'] for row in jobs).items())))


def compare_paths(scope):
    from radar.analysis import _company_labels, publication_day, scoped_jobs

    order = {
        "industrial_engineering": 0,
        "sistemas_software": 1,
        "economia_finanzas": 2,
        "mineria_energia": 3,
    }
    packs = sorted(list_packs(), key=lambda pack: (order.get(pack.id, 99), pack.id))
    paths = []
    by_id: dict[str, dict] = {}
    all_employers: dict[str, str] = {}
    combined_skills = defaultdict(set)
    membership: Counter[str] = Counter()
    for pack in packs:
        key = pack.id
        market = pack.name
        rows = scoped_jobs(scope.model_copy(update={'market_id': key}))
        employers = _company_labels(rows)
        all_employers.update(employers)
        ids = [row['id'] for row in rows]
        membership.update(set(ids))
        with connection() as conn:
            skills = {job_id: sorted({skill['name'] for skill in json.loads(payload)}) for job_id, payload in conn.execute(
                '''SELECT job_id,skills FROM job_market_classifications
                   WHERE market_id=%s AND job_id IN (SELECT value FROM json_each(%s))''', (key, json.dumps(ids)))}
        areas = defaultdict(list)
        for row in rows:
            by_id.setdefault(row['id'], row)
            combined_skills[row['id']].update(skills.get(row['id'], []))
            row['month'] = publication_day(row['published_at'])[:7]
            areas[row.get('primary_area') or 'No indicada'].append(row)
        paths.append(_path(market, None, rows, employers, skills))
        for area, group in sorted(areas.items(), key=lambda pair: (-len(pair[1]), pair[0])):
            paths.append(_path(market, area, group, employers, skills))
    shared = {job_id for job_id, count in membership.items() if count >= 2}
    paths.append(_path('Compartidos (2+ mercados)', None, [by_id[job_id] for job_id in shared], all_employers, combined_skills))
    return Study(unique=len(membership), shared=len(shared), paths=paths)


class DistrictCoverage(BaseModel):
    name: str
    offers: int
    searches: int
    completed: int
    saturated: int
    matched: int


class ReviewCandidate(BaseModel):
    job_id: str
    title: str
    area: str | None
    reason: str
    evidence: str


class MarketAudit(BaseModel):
    market: str
    districts: list[DistrictCoverage]
    generic: int
    ambiguous: list[ReviewCandidate]
    review: list[ReviewCandidate]


def audit_sample(scope):
    from radar.analysis import scoped_jobs

    jobs = scoped_jobs(scope.model_copy(update={'relevance_tier': None}))
    pack = load_pack(scope.market_id)
    counts = Counter(job['district'] for job in jobs if job['relevance_tier'] != 'out_of_focus')
    with connection() as conn:
        attempts = {district: (total, success, capped, matched) for district, total, success, capped, matched in conn.execute(
            """SELECT json_extract(context,'$.district'),count(*),sum(status='success'),
                      sum(coalesce(json_extract(context,'$.stop')='budget',0)),
                      sum(CASE WHEN status='success' THEN coalesce(json_extract(context,'$.district_matches'),0) ELSE 0 END)
               FROM ingestion_runs WHERE datetime(started_at) >= datetime('now','-30 days')
                 AND finished_at IS NOT NULL AND json_extract(context,'$.district') IS NOT NULL
                 AND %s IN (SELECT value FROM json_each(ingestion_runs.context,'$.requested_market_ids')) GROUP BY 1""",
            (scope.market_id,))}
    districts = []
    for name in sorted(place['name'] for place in LIMA_PLACES):
        total, success, capped, matched = attempts.get(name, (0, 0, 0, 0))
        districts.append(DistrictCoverage(name=name, offers=counts[name], searches=total,
                                          completed=success, saturated=capped, matched=matched))
    # Deliberately review candidates, not inferred labels: title-only matches can be misleading.
    phrases = {normalize_text(q) for q in (*pack.market_queries, *pack.district_queries, *pack.target_titles)}
    included, excluded = [], []
    for row in jobs:
        if len(included) >= 8 and len(excluded) >= 8:
            break
        outside = row['relevance_tier'] == 'out_of_focus'
        bucket = excluded if outside else included
        if len(bucket) >= 8:
            continue
        title = f" {normalize_text(row['title'])} "
        if outside and not any(f' {q} ' in title for q in phrases):
            continue
        if not outside and row['relevance_score'] > 0.7:
            continue
        bucket.append(ReviewCandidate(job_id=row['id'], title=row['title'], area=row.get('primary_area'),
                                      reason='Excluida con título afín' if outside else 'Incluida con evidencia limitada',
                                      evidence=row.get('relevance_evidence') or 'Sin evidencia'))
    ambiguous = [ReviewCandidate(job_id=row['id'], title=row['title'], area=row.get('primary_area'),
                                 reason='Sin distrito', evidence=row['location'] or 'Sin ubicación declarada')
                 for row in jobs if row['relevance_tier'] != 'out_of_focus' and not row['district']][:8]
    return MarketAudit(market=pack.name, districts=districts, generic=counts[None], ambiguous=ambiguous, review=excluded + included)
