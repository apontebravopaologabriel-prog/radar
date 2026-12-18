"""Daily selection, evidence breakdown and deterministic skill simulations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from statistics import median
from typing import Any

from radar.careers import active_pack, effective_weights, load_pack
from radar.db.database import connection
from radar.db.queries import (
    attach_job_scores,
    current_scores,
    get_job,
    get_profile,
    list_jobs,
    recommendations,
)
from radar.evaluation import Evaluator
from radar.freshness import DEFAULT_MAX_AGE_DAYS
from radar.preferences import selected_market
from radar.scoring import LEVELS, scoring_profile

HIGH_FIT = 70.0


def preferred_favorites(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strict shortlist: require evidence for the chosen preferences, not an arbitrary score."""
    from radar.requirements import education_assessment

    account = get_profile() or {}
    evaluator = Evaluator(account)
    profile = scoring_profile(account, evaluator.cv)
    selected = []
    for job in jobs:
        if evaluator.evaluate(job)['preference_status'] != 'compatible':
            continue
        education = education_assessment(job.get('description') or '', profile)
        if education['required'] and education['status'] != 'met':
            continue
        selected.append(job)
    return selected


def _freshness_bucket(published_at: str | None) -> int:
    try:
        dt = datetime.fromisoformat(str(published_at))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - dt).total_seconds() / 86400
    except ValueError:
        return 3
    return 0 if age <= 3 else 1 if age <= 7 else 2 if age <= 14 else 3


def prioritize_recommendations(jobs: list[dict[str, Any]], *, min_salary: float | None = None) -> list[dict[str, Any]]:
    if not jobs:
        return []
    evaluator = Evaluator(get_profile() or {}, min_salary=min_salary)
    ids = [job['id'] for job in jobs if 'description' not in job]
    descriptions = {}
    if ids:
        with connection() as conn:
            descriptions = dict(conn.execute(
                "SELECT id, COALESCE(description_clean, description_raw, '') FROM jobs "
                "WHERE id IN (SELECT value FROM json_each(%s))", (json.dumps(ids),),
            ).fetchall())
    ranked = []
    for job in jobs:
        evidence = {**job, 'description': job.get('description') or descriptions.get(job['id'], '')}
        ranked.append({**job, **evaluator.evaluate(evidence)})
    ranked.sort(key=lambda j: (j['priority_tier'], j['preference_status'] == 'conflict',
                               j['score'] is None, -(j['score'] or 0),
                               _freshness_bucket(j.get('published_at'))))
    return ranked


def build_fit_breakdown(job_id: str, *, market_id: str | None = None, min_salary: float | None = None) -> dict | None:
    """The card and daily feed share revision checks and preference evaluation."""
    market_id = market_id or selected_market()
    row = current_scores([job_id], market_id).get(job_id)
    if not row:
        return None
    job = get_job(job_id)
    if not job:
        return None
    score, strong, missing, _, assessment = row
    evidence = json.loads(assessment)
    dims = evidence['dimensions']
    weights = evidence.get('weights') or effective_weights()
    evaluation = Evaluator(get_profile() or {}, market_id, min_salary).evaluate({**job, 'score': score})
    items = []
    for key, label in [('area', 'Área'), ('skills', 'Herramientas'), ('seniority', 'Experiencia'),
                       ('education', 'Formación'), ('location', 'Ubicación'), ('preference', 'Modalidad')]:
        dim = dims[key]
        value = dim.get('quote') or dim['reason']
        if key == 'skills':
            parts = []
            if known := json.loads(strong or '[]'):
                parts.append('Declaradas: ' + ', '.join(known[:3]))
            if gaps := json.loads(missing or '[]'):
                parts.append('Por acreditar o reforzar: ' + ', '.join(gaps[:3]))
            value = ' · '.join(parts) or value
        if key == 'location' and evaluation['distance_km'] is not None:
            value = f"~{evaluation['distance_km']} km entre distritos · {value}"
        weight = weights[key]
        items.append({'label': f"{label} ({round(dim['lower'] * weight)}/{round(100 * weight)})",
                      'value': value[:180], 'tone': {'met': 'ok', 'missing': 'bad'}.get(dim['status'], 'warn')})
    flags = evaluation['priority_flags']
    items.append({'label': 'Condiciones', 'value': ' · '.join([evaluation['labor_regime'], evaluation['work_days'],
                                                               evaluation['contract_type']]),
                  'tone': 'bad' if evaluation['conflicts'] else 'warn' if flags else 'neutral'})
    return {'score': round(score, 1), 'alerts': flags, 'items': items,
            'lower_bound': evidence['lower_bound'], 'upper_bound': evidence['upper_bound'],
            'coverage': evidence['coverage'],
            'summary': f"{evidence['lower_bound']:g}–{evidence['upper_bound']:g} pts · cobertura {evidence['coverage']:g}% · prioridad {evaluation['priority_tier']}"}


def _excluded_job_ids() -> set[str]:
    with connection() as conn:
        rows = conn.execute("""SELECT job_id FROM job_user_status WHERE status='hidden'
            UNION SELECT job_id FROM applications WHERE status IN ('applied','responded','interview','offer','rejected','ignored','expired')
            UNION SELECT job_id FROM processes WHERE job_id IS NOT NULL""").fetchall()
    return {row[0] for row in rows}


def _why(job: dict) -> str:
    parts = []
    if strong := job.get('strong_matches'):
        parts.append('Coincide en ' + ', '.join(strong[:3]))
    if missing := job.get('missing_skills'):
        parts.append('Por acreditar o reforzar: ' + ', '.join(missing[:2]))
    if (job.get('fit_assessment') or {}).get('unaccredited_requirements'):
        parts.append('Requisitos no acreditados')
    if job.get('distance_km') is not None:
        parts.append(f"~{job['distance_km']} km entre distritos")
    return ' · '.join(parts) or job.get('reason') or 'Sin señales suficientes'


def _salary_context(picks: list[dict], rows: list[dict]) -> None:
    """Compare advertised monthly floors, never impute pay into an offer."""
    from radar.geolocation import in_lima_metro
    from radar.salary import monthly_pen

    def cohort(job):
        key = (job.get('primary_area'), job.get('seniority'), job.get('work_mode'))
        if all(v and v != 'unknown' for v in key) and in_lima_metro(job.get('location'), job.get('title')):
            return key
        return None

    groups: dict[tuple, list[float]] = {}
    for job in rows:
        pay = monthly_pen(job)
        if pay and pay > 0 and (key := cohort(job)):
            groups.setdefault(key, []).append(pay)
    for job in picks:
        if job.get('salary_min') is not None or job.get('salary_max') is not None:
            continue
        values = groups.get(cohort(job), [])
        if len(values) >= 10:
            job['salary_context'] = {'median': median(values), 'count': len(values)}


def _recommendation_rows(market_id: str, configured: bool, max_age_days: int) -> list[dict]:
    excluded = _excluded_job_ids()
    rows = list_jobs(limit=None, market_id=market_id, max_age_days=max_age_days,
                     relevance_tier='market', include_applied=False)
    rows = [job for job in rows if job['id'] not in excluded]
    if configured and market_id == active_pack().id:
        return attach_job_scores(rows, market_id)
    for job in rows:
        job['score'] = None
    return rows


def today_feed(limit: int = 5, max_age_days: int = DEFAULT_MAX_AGE_DAYS, min_salary: float | None = None) -> dict[str, Any]:
    """Rank before limiting: a relevant match may be below the first 50 CV scores."""
    limit = min(max(limit, 1), 20)
    market_id = selected_market()
    configured = bool(get_profile())
    rows = _recommendation_rows(market_id, configured, max_age_days)
    needs_current_score = configured and market_id == active_pack().id
    if needs_current_score:
        rows = [job for job in rows if job['score'] is not None]
    elif not configured:
        rows = [job for job in rows if job['relevance_tier'] == 'core']
    picks = prioritize_recommendations(rows, min_salary=min_salary)[:limit]
    _salary_context(picks, rows)
    details = current_scores([job['id'] for job in picks], market_id) if needs_current_score else {}
    for job in picks:
        job.pop('description', None)
        job.pop('user_reason', None)
        job.update(score=None, strong_matches=[], missing_skills=[])
        if row := details.get(job['id']):
            job.update(score=round(row[0], 1), strong_matches=json.loads(row[1] or '[]'), missing_skills=json.loads(row[2] or '[]'),
                       reason=row[3], fit_assessment=json.loads(row[4]))
        job['why'] = _why(job) if configured else 'Configura tu perfil para ver por qué encaja'

    return {'profile_configured': configured, 'jobs': picks, 'market_id': market_id,
            'market_name': load_pack(market_id).name, 'considered': len(rows)}


def skill_impact(limit: int = 8, max_age_days: int = DEFAULT_MAX_AGE_DAYS, level: str = 'basic') -> dict[str, Any]:
    """Estimate point gains, never hiring probabilities or changes to factual skills."""
    if level not in {'basic', 'intermediate', 'advanced'}:
        raise ValueError('Nivel inválido')
    profile = get_profile()
    if selected_market() != active_pack().id:
        return {'profile_configured': bool(profile), 'available': False, 'skills': [], 'threshold': HIGH_FIT,
                'message': 'El simulador de puntaje usa la carrera de referencia; no calcula impacto para este mercado.'}
    if not profile:
        return {'profile_configured': False, 'skills': []}
    weight = effective_weights()['skills']
    jobs = recommendations(None, max_age_days)['jobs']
    impact: dict[str, dict[str, Any]] = {}
    for job in jobs:
        skills = job.get('fit_assessment', {}).get('skills', [])
        denominator = sum(1 if item['required'] else 0.5 for item in skills)
        for item in skills:
            if LEVELS.get(item['declared_level'], 0) >= LEVELS[level]:
                continue
            expected = item['required_level']
            lower = min(1, LEVELS[level] / LEVELS[expected]) * 100 if expected else 50
            gain = round(weight * (lower - item['lower']) * (1 if item['required'] else 0.5) / denominator, 2)
            if gain <= 0:
                continue
            skill = item['name']
            entry = impact.setdefault(skill, {'skill': skill, 'jobs': 0, 'total_gain': 0.0, 'crossing': 0})
            entry['jobs'] += 1
            entry['total_gain'] += gain
            if job['score'] < HIGH_FIT <= job['score'] + gain:
                entry['crossing'] += 1
    ranked = sorted(impact.values(), key=lambda e: (-e['crossing'], -e['total_gain'], e['skill']))
    for entry in ranked:
        entry['avg_gain'] = round(entry['total_gain'] / entry['jobs'], 1)
        entry['total_gain'] = round(entry['total_gain'], 1)
    return {'profile_configured': True, 'threshold': HIGH_FIT, 'jobs_considered': len(jobs),
            'skills': ranked[:min(max(limit, 1), 30)], 'level': level}


def setup_status() -> dict[str, Any]:
    profile = get_profile()
    skills = len((profile or {}).get('skills', {}))
    with connection() as conn:
        fresh = conn.execute(
            "SELECT count(*) FROM jobs WHERE is_active=1 AND duplicate_status='canonical' "
            "AND published_at IS NOT NULL AND date(published_at) >= date('now', '-14 days')"
        ).fetchone()[0]
        tracked = conn.execute('SELECT count(*) FROM applications').fetchone()[0]
    pack = active_pack()
    steps = [
        {'id': 'career', 'done': True, 'detail': f'Carrera activa: {pack.name}',
         'next_action': 'Cámbiala en Ajustes o con set_career_track si no es la tuya.'},
        {'id': 'profile', 'done': profile is not None,
         'detail': 'Sin perfil' if profile is None else f"Perfil de {profile['name']}",
         'next_action': 'Pregunta nombre, formación, áreas, ubicaciones y modalidad; luego propón update_profile.'},
        {'id': 'skills', 'done': skills > 0, 'detail': f'{skills} skills declaradas',
         'next_action': 'Pregunta qué skills domina y con qué nivel; solo lo que afirme; propón update_profile.'},
        {'id': 'market', 'done': fresh > 0, 'detail': f'{fresh} ofertas de los últimos 14 días',
         'next_action': 'Explica (get_help actualizar) que el mercado se actualiza desde la PC.'},
        {'id': 'tracking', 'done': tracked > 0, 'detail': f'{tracked} ofertas en seguimiento',
         'next_action': 'Muestra get_today_feed y ofrece guardar las que le interesen.'},
    ]
    # Tracking is informational, not a setup requirement.
    pending = [s for s in steps if not s['done'] and s['id'] != 'tracking']
    return {'complete': not pending, 'steps': steps, 'next': pending[0] if pending else None}


def default_place() -> str | None:
    from radar.geolocation import infer_location

    for place in (get_profile() or {}).get('locations', []):
        point = infer_location(place)
        if point and point.precision in ('district', 'city') and point.label != 'Lima':
            return point.label
    return None


def nearby(place: str, radius_km: float = 5.0, limit: int = 30,
           include_applied: bool = False, include_hidden: bool = False) -> dict[str, Any]:
    from radar.cv.store import distance_km
    from radar.geolocation import infer_job_location, infer_location

    origin = infer_location(place)
    if origin is None or origin.precision == 'department' and origin.label == 'Lima':
        raise ValueError(f'Lugar desconocido: {place}')
    radius_km = min(max(radius_km, 0.5), 2500.0)
    found: list[dict[str, Any]] = []
    for row in list_jobs(limit=None, max_age_days=DEFAULT_MAX_AGE_DAYS, include_applied=include_applied,
                         include_hidden=include_hidden):
        if row['relevance_tier'] == 'out_of_focus':
            continue
        point = infer_job_location(row['location'], row['title'], row.get('description'))
        if not point or (origin.precision == 'district' and radius_km <= 25 and point.precision != 'district'):
            continue
        km = distance_km(origin, point)
        if km <= radius_km:
            found.append({
                'id': row['id'], 'title': row['title'], 'company': row['company'],
                'location': row['location'], 'place': point.label, 'precision': point.precision,
                'km': km, 'url': row['url'], 'published_at': row['published_at'],
                'work_mode': row['work_mode'], 'area': row['primary_area'], 'is_favorite': row['is_favorite'],
            })
    found.sort(key=lambda j: (j['km'], j['published_at'] or ''))
    by_place: dict[str, dict[str, Any]] = {}
    for job in found:
        entry = by_place.setdefault(job['place'], {'place': job['place'], 'count': 0, 'precision': job['precision']})
        entry['count'] += 1
    return {'origin': origin.label, 'radius_km': radius_km, 'total': len(found),
            'jobs': found[:min(max(limit, 1), 60)],
            'by_place': sorted(by_place.values(), key=lambda x: -x['count']),
            'precision': 'centroides de distrito o ciudad (aproximado)'}
