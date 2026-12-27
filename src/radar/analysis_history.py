"""Publication cohorts and separate, installation-wide capture diagnostics."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import median

from pydantic import BaseModel

from radar.db.database import connection
from radar.freshness import PERU_UTC_OFFSET_HOURS


class CaptureCoverage(BaseModel):
    successful_days: int
    searches: int
    failures: int
    first_day: str | None
    last_day: str | None


def capture_coverage(start: str, end: str) -> CaptureCoverage:
    with connection() as conn:
        result = conn.execute(
            """SELECT COUNT(DISTINCT success_day), COUNT(success_day),
                      COUNT(CASE WHEN status IN ('failed', 'timeout') THEN 1 END),
                      MIN(success_day), MAX(success_day)
               FROM (SELECT status, CASE WHEN status='success' THEN date(started_at, %s) END AS success_day
                     FROM ingestion_runs WHERE date(started_at, %s) >= %s AND date(started_at, %s) < %s)""",
            (f'{PERU_UTC_OFFSET_HOURS} hours', f'{PERU_UTC_OFFSET_HOURS} hours', start,
             f'{PERU_UTC_OFFSET_HOURS} hours', end),
        ).fetchone()
    return CaptureCoverage(successful_days=result[0], searches=result[1], failures=result[2],
                           first_day=result[3], last_day=result[4])


class Cohort(BaseModel):
    start: str
    end: str
    offers: int
    employers: int
    salary_count: int
    median_pen: float | None
    areas: dict[str, int]
    skills: dict[str, int]


def cohorts(rows: list[dict], labels: dict[str, str], start: str, end: str, unit: str) -> list[Cohort]:
    from radar.analysis import salary_samples

    days: dict[str, list[dict]] = defaultdict(list)
    for job in rows:
        days[job['publication']].append(job)
    cursor = date.fromisoformat(start)
    stop = date.fromisoformat(end)
    result = []
    while cursor < stop:
        first = cursor
        if unit == 'month':
            until = (first.replace(day=1) + timedelta(days=32)).replace(day=1)
        else:
            until = first + timedelta(days=7 if unit == 'week' else 1)
        group = []
        while cursor < min(until, stop):
            group.extend(days.get(cursor.isoformat(), []))
            cursor += timedelta(days=1)
        pay = salary_samples(group)[0].get(('PEN', 'month'), [])
        result.append(Cohort(
            start=first.isoformat(), end=(cursor - timedelta(days=1)).isoformat(), offers=len(group),
            employers=len({labels[j['id']] for j in group if j['id'] in labels}),
            salary_count=len(pay), median_pen=median(pay) if pay else None,
            areas=Counter(j['primary_area'] or 'No indicada' for j in group),
            skills=Counter(name for j in group for name in j['skills']),
        ))
    return result


def skill_matrix(rows: list[dict], tools: list[str]) -> dict[str, dict[str, int]]:
    matrix = defaultdict(Counter)
    for job in rows:
        area = job['primary_area'] or 'No indicada'
        matrix[area].update(name for name in tools if name in job['skill_meta'])
    return {area: {name: counts[name] for name in tools} for area, counts in matrix.items()}
