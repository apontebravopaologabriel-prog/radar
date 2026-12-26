from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from radar import capture, refresh
from radar.api import app
from radar.db.database import connection
from radar.db.repository import ingest_jobs, save_profile
from radar.domain.models import RawJob
from radar.evaluation import Evaluator
from radar.feed import _salary_context
from radar.markets import save_search_profile

IND = 'industrial_engineering'
SW = 'sistemas_software'
JOB = {'title': 'Practicante de procesos en Chorrillos', 'location': 'Chorrillos', 'seniority': 'intern',
       'work_mode': 'onsite', 'score': 90, 'salary_min': 1500, 'salary_currency': 'PEN', 'salary_period': 'mes'}


def test_neutral_defaults_and_market_specific_ranking():
    account = {'locations': ['Chorrillos']}
    save_search_profile(IND, {'seniority': ['intern'], 'priority': {'max_km': 1, 'avoid_license': True}})
    save_search_profile(SW, {'seniority': ['senior'], 'priority': {'min_salary': 1800}})
    for phrase in ['Licencia de conducir deseable, no indispensable.', 'Brevete opcional.', 'No se requiere licencia de conducir.']:
        offer = {**JOB, 'description': phrase}
        nearby = Evaluator(account, IND).evaluate(offer)
        assert nearby['priority_tier'] == 'A' and nearby['distance_km'] == 0
        assert Evaluator(account, SW).evaluate(offer)['priority_tier'] == 'C'
    assert Evaluator(account, IND).evaluate({**JOB, 'description': 'Brevete obligatorio.'})['conflicts']
    assert Evaluator(account, IND).evaluate({**JOB, 'description': 'Excel deseable\nBrevete obligatorio'})['conflicts']
    assert Evaluator({'locations': ['Ate']}, IND).evaluate(JOB)['conflicts']
    assert Evaluator({'locations': ['Ate']}, IND).evaluate({**JOB, 'work_mode': 'remote'})['distance_km'] is None
    save_search_profile(IND, {})
    neutral = Evaluator({}, IND).evaluate({**JOB, 'description': 'Planilla régimen MYPE. Brevete obligatorio.'})
    assert neutral['priority_tier'] == 'A' and neutral['effective_salary'] == 1500


@pytest.mark.parametrize('change', [{'salary_period': 'year'}, {'salary_period': None}, {'salary_currency': 'USD'},
                                    {'salary_min': None, 'salary_max': 5000}])
def test_non_comparable_salary_is_not_an_assumed_monthly_floor(change):
    save_search_profile(IND, {'priority': {'min_salary': 2000}})
    result = Evaluator({}, IND).evaluate({**JOB, 'salary_min': 5000, **change})
    assert result['effective_salary'] is None and result['preference_status'] == 'verify'


def test_schedule_conflict_is_not_missing_evidence():
    save_search_profile(IND, {'priority': {'schedule': 'daytime', 'weekday_end': '18:30', 'saturday_end': '13:00'}})
    evaluator = Evaluator({}, IND)
    for text, status in [
        ('Horario: lunes a viernes 8:00 a.m. a 6:30 p.m. y sábados 9 am a 1 pm', 'compatible'),
        ('Lunes a viernes de 9 am a 6:31 pm', 'conflict'),
        ('Lunes a viernes de 8: 0 0 a. m. a 6: 0 0 p. m./ Sábados de 8: 0 0 a. m. a 1 1: 0 0 a. m.', 'compatible'),
        ('Lunes a sábado de 9 am. a 6 pm.', 'conflict'),
        ('Lunes a viernes 11:00 a.m. 8:30 p.m. y sábados de 8:00 a.m. a 12:00 p.m.', 'conflict'),
        ('Disponibilidad para turno noche.', 'conflict'),
        ('Lunes a sábado, horario por definir', 'verify'),
        ('Lunes a viernes de 8 a 6', 'verify'),
    ]:
        assert evaluator.evaluate({**JOB, 'description': text})['preference_status'] == status, text


def test_salary_band_crossing_floor_needs_confirmation():
    save_search_profile(IND, {'priority': {'min_salary': 2000}})
    evaluator = Evaluator({}, IND)
    assert evaluator.evaluate({**JOB, 'salary_max': 2000})['preference_status'] == 'verify'
    assert evaluator.evaluate({**JOB, 'salary_max': 1999})['preference_status'] == 'conflict'


def test_context_is_aggregate_only_and_never_imputes_pay():
    job = {**JOB, 'primary_area': 'Procesos'}
    missing = {**job, 'salary_min': None}
    _salary_context([missing], [job] * 9 + [{**job, 'seniority': 'senior'}, {**job, 'salary_period': 'year'}])
    assert 'salary_context' not in missing
    _salary_context([missing], [job] * 10)
    assert missing['salary_context'] == {'count': 10, 'median': 1500} and missing['salary_min'] is None


def test_priorities_never_ship_a_personal_preset():
    from radar.preferences import Priorities

    assert Priorities().model_dump() == {
        'min_salary': None, 'max_km': None, 'regime': 'any', 'schedule': 'any',
        'weekday_end': None, 'saturday_end': None, 'avoid_temporary': False,
        'avoid_license': False, 'mype_percent': 100, 'fees_percent': 100,
    }


def test_profile_to_today_detail_simulation_and_stale_scores():
    api = TestClient(app)
    groups = api.get('/api/places').json()['groups']
    assert 'Chorrillos' in groups[0]['places'] and 'Arequipa' in groups[1]['places']
    ingest_jobs([RawJob('example', 'Analista de procesos', 'Demo', 'https://example.org/a',
                        location='Ate', description='Excel avanzado y Power BI. Planilla régimen general.',
                        salary_min=2500, salary_currency='PEN', salary_period='month', published_at=datetime.now(UTC))])
    assert api.get('/api/today').json()['jobs'][0]['score'] is None
    save_profile('Prueba', '', ['Procesos'], ['Ate'], ['onsite'], {'Excel': 'basic'})
    path = f'/api/markets/{IND}/profile'
    assert api.put(path, json={'priority': {'max_km': -1}}).status_code == 422
    assert api.put(path, json={'priority': {'weekday_end': '25:01'}}).status_code == 422
    assert api.put(path, json={'priority': {'min_salary': 3000}}).status_code == 200
    pick = api.get('/api/today').json()['jobs'][0]
    assert pick['preference_status'] == 'conflict' and pick['score'] is not None
    assert api.put(path, json={'priority': {'min_salary': 2200}}).status_code == 200
    updated = api.get('/api/today').json()['jobs'][0]
    assert updated['score'] == pick['score'] and updated['preference_status'] == 'compatible'
    detail = f"/api/jobs/{pick['id']}/description"
    fit = api.get(detail).json()['fit_breakdown']
    assert fit['score'] == round(pick['score'], 1)
    for key in ('lower_bound', 'upper_bound', 'coverage'):
        assert fit[key] == pick['fit_assessment'][key]
    assert 'fit_breakdown' not in api.get(detail, params={'market_id': SW}).json()
    impact = api.get('/api/skills/impact?level=advanced').json()
    assert impact['profile_configured'] and any(item['skill'] == 'Excel' for item in impact['skills'])
    assert api.get('/api/profile').json()['profile']['skills']['Excel'] == 'basic'
    with connection() as conn:
        conn.execute("UPDATE jobs SET content_hash='new-version'")
    assert api.get('/api/jobs?slim=1').json()['jobs'][0]['score'] is None
    assert 'fit_breakdown' not in api.get(detail).json()
    assert api.get('/api/today').json()['jobs'] == []


def test_jobs_endpoint_sorts_by_score_by_default():
    api = TestClient(app)
    now = datetime.now(UTC)
    ingest_jobs([
        RawJob('example', 'Auxiliar Administrativo', 'Demo', 'https://example.org/low',
               location='San Borja', description='Atención al cliente y archivo general.', published_at=now),
        RawJob('example', 'Analista de Procesos', 'Demo', 'https://example.org/high',
               location='Ate', description='Excel avanzado y mejora de procesos. Planilla régimen general.',
               published_at=now - timedelta(days=2)),
    ])
    save_profile('Prueba', '', ['Procesos'], ['Ate'], ['onsite'], {'Excel': 'advanced'})
    jobs = api.get(f'/api/jobs?market_id={IND}&slim=1').json()['jobs']
    assert len(jobs) == 2 and jobs[0]['title'] == 'Analista de Procesos'
    assert jobs[0]['score'] > (jobs[1]['score'] or 0)


def test_favorites_hidden_and_secondary_market_scores_and_sorting():
    from radar.db.queries import set_job_favorite, set_job_user_status
    from radar.db.repository import recompute_other_market_scores

    api = TestClient(app)
    now = datetime.now(UTC)
    ingest_jobs([
        RawJob('example', 'Auxiliar Administrativo', 'Demo', 'https://example.org/low2',
               location='San Borja', description='Atención al cliente y archivo general.', published_at=now),
        RawJob('example', 'Desarrollador Python', 'Demo', 'https://example.org/sw2',
               location='Ate', description='Python avanzado y SQL. Desarrollo de software.', published_at=now),
    ])
    profile_id = save_profile('Prueba', '', ['Procesos'], ['Ate'], ['onsite'], {'Python': 'advanced', 'SQL': 'advanced'})
    recompute_other_market_scores(profile_id)
    with connection() as conn:
        ids = {title: job_id for job_id, title in conn.execute("SELECT id, title FROM jobs").fetchall()}
    set_job_favorite(ids['Auxiliar Administrativo'])
    set_job_favorite(ids['Desarrollador Python'])
    for market in (IND, SW):
        favs = api.get(f'/api/jobs/favorites?market_id={market}').json()['jobs']
        assert len(favs) == 2 and favs[0]['title'] == 'Desarrollador Python'
        assert favs[0]['score'] is not None and favs[0]['score'] > (favs[1]['score'] or -1)
    sw_jobs = api.get(f'/api/jobs?market_id={SW}&slim=1').json()['jobs']
    assert sw_jobs[0]['title'] == 'Desarrollador Python' and sw_jobs[0]['score'] is not None
    ind_favs = api.get(f'/api/jobs/favorites?market_id={IND}').json()['jobs']
    sw_favs = api.get(f'/api/jobs/favorites?market_id={SW}').json()['jobs']
    assert ind_favs[0]['score'] != sw_favs[0]['score']

    set_job_user_status(ids['Auxiliar Administrativo'], 'hidden', 'not_interested')
    set_job_user_status(ids['Desarrollador Python'], 'hidden', 'not_interested')
    for market in (IND, SW):
        hidden = api.get(f'/api/jobs/hidden?market_id={market}').json()['jobs']
        assert len(hidden) == 2 and hidden[0]['title'] == 'Desarrollador Python'
        assert hidden[0]['score'] is not None and hidden[0]['score'] > (hidden[1]['score'] or -1)


def test_reference_change_recalculates_without_copying_preferences():
    api = TestClient(app)
    ingest_jobs([RawJob('example', 'Desarrollador Python', 'Demo', 'https://example.org/sw',
                        location='Ate', description='Python avanzado y SQL. Desarrollo de software.',
                        published_at=datetime.now(UTC))])
    save_profile('Prueba', '', ['Procesos'], ['Ate'], ['onsite'], {'Python': 'advanced'})
    save_search_profile(IND, {'excluded_titles': ['Python']})
    assert api.put('/api/career', json={'career_id': SW}).status_code == 200
    result = api.get('/api/today').json()
    assert result['market_id'] == SW and result['jobs'][0]['score'] is not None
    assert result['jobs'][0]['preference_status'] == 'compatible'
    assert api.get(f'/api/markets/{IND}/profile').json()['preferences']['excluded_titles'] == ['Python']


def test_scheduled_and_manual_sources_obey_install_and_configuration(monkeypatch):
    monkeypatch.setenv('RADAR_JOBSPY_SITES', 'indeed')
    monkeypatch.setattr(capture.importlib.util, 'find_spec', lambda _: object())
    for available in (True, False):
        if not available:
            monkeypatch.setattr(capture.importlib.util, 'find_spec', lambda _: None)
        sources = [step['source'] for step in capture.plan_steps([], True, ('test',), ())]
        assert refresh._sources() == sources
        assert ('indeed' in sources) == available and 'linkedin' not in sources
