import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from radar.api import app
from radar.capture import national_steps
from radar.careers import load_pack
from radar.classify import classify
from radar.db.database import connection
from radar.db.repository import ingest_jobs
from radar.domain.models import RawJob
from radar.sources import computrabajo_native
from radar.sources.computrabajo import ComputrabajoSource


def test_national_capture_rotates_bounded_batches_without_lima(monkeypatch):
    from radar import capture

    pack = load_pack('industrial_engineering')
    sources = ['computrabajo', 'indeed', 'bumeran', 'linkedin', 'empleos']

    class Clock:
        @staticmethod
        def now(_tz):
            return datetime(2026, 12, 20, tzinfo=UTC)

    monkeypatch.setattr(capture, 'datetime', Clock)
    normal = national_steps(pack.national_queries, sources, 25)
    assert len(normal) == 8
    assert {step['source'] for step in normal} == {'computrabajo', 'bumeran'}
    assert all(step['location'] is None and step['offset'] == 0 for step in normal)
    Clock.now = staticmethod(lambda _tz: datetime(2026, 12, 27, tzinfo=UTC))
    following = national_steps(pack.national_queries, sources, 25)
    assert {s['query'] for s in normal}.isdisjoint(s['query'] for s in following)
    exhaustive = national_steps(pack.national_queries, sources, 50, exhaustive=True)
    assert {step['query'] for step in exhaustive} == set(pack.national_queries)


def test_card_salary_survives_detail_placeholder_and_reaches_regional_analysis(monkeypatch):
    monkeypatch.setattr(computrabajo_native, 'fetch', lambda *_: json.dumps({'o': {
        'lss': 'S/. 1,00 (Mensual)', 'ld': 'Requisitos: mínimo 3 años de experiencia. Excel.'}}))
    card = {'offerId': 'a' * 32, 'title': 'Repsol: Supervisor de Operaciones Las Bambas',
            'location': 'Challhuahuacho, Apurimac', 'company': 'Repsol', 'publishedDate': 'Hace 2 días',
            'salary': 'S/. 6.500,00 (Mensual)', 'url': 'https://pe.computrabajo.com/repsol'}
    raw = ComputrabajoSource()._to_job(computrabajo_native._enrich_item(None, card))
    ingest_jobs([raw, RawJob('computrabajo', 'Jefe de Logística', 'Empresa', 'https://example.com/jefe',
                             location='Challhuahuacho, Apurimac', description='Remuneración S/ 8000. Excel.',
                             published_at=datetime.now(UTC))])
    api = TestClient(app)
    filters = {'market_id': 'industrial_engineering', 'department': 'Apurímac'}
    response = api.get('/api/analytics/overview', params=filters)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['total'] == 2
    assert result['departments'] == [{'value': 'Apurímac', 'count': 2}]
    assert api.get('/api/analytics/overview', params={**filters, 'geo_scope': 'lima_callao'}).json()['total'] == 0
    assert api.get('/api/analytics/overview', params={**filters, 'min_salary': 6500}).json()['total'] == 1
    role = next(row for row in result['roles'] if row['value'] == 'Supervisión')
    assert role['monthly_median'] == 6500 and role['monthly_salary_count'] == 1
    assert role['experience_median_months'] == 36
    assert role['skills'][0]['value'] == 'Excel'
    assert api.get('/api/analytics/offers', params={**filters, 'role': 'Supervisión'}).json()['total'] == 1
    with connection() as conn:
        conn.execute("UPDATE jobs SET is_active=0, application_status='closed' WHERE title LIKE 'Repsol:%'")
    assert api.get('/api/analytics/overview', params=filters).json()['total'] == 1
    history = api.get('/api/analytics/overview', params={**filters, 'include_inactive': True}).json()
    assert history['total'] == 2 and sum(month['count'] for month in history['months']) == 2


def test_data_warehouse_does_not_count_as_physical_logistics():
    pack = load_pack('industrial_engineering')
    logistics = 'Supply Chain, logística y compras'
    cloud = RawJob('indeed', 'Arquitecto de Datos Senior', 'Empresa', 'https://example.com/data',
                   description='Diseñar data warehouse y migrar el data warehouse. Operar el data warehouse.')
    physical = RawJob('indeed', 'Warehouse Manager', 'Empresa', 'https://example.com/stock',
                      description='Operar el almacén y gestionar los inventarios.')
    assert classify(cloud, pack).primary_area.value != logistics
    assert classify(physical, pack).primary_area.value == logistics


def test_coverage_distinguishes_national_success_timeouts_and_cooldowns():
    def context(location):
        return json.dumps({'source': 'computrabajo', 'location': location})

    with connection() as conn:
        conn.executemany('''INSERT INTO ingestion_runs(query, status, context, finished_at, jobs_found, jobs_created)
                            VALUES (%s,%s,%s,now(),%s,%s)''', [
            ('jefe de planta', 'success', context(None), 8, 3),
            ('jefe de planta', 'timeout', context(None), 0, 0),
            ('jefe de planta', 'skipped', context(None), 0, 0),
            ('jefe de planta', 'success', context('Lima'), 2, 1),
        ])
    response = TestClient(app).get('/api/refresh/coverage')
    assert response.status_code == 200, response.text
    nationwide, lima = response.json()
    assert nationwide == {'source': 'computrabajo', 'query': 'jefe de planta', 'location': None,
                          'succeeded': 1, 'failed': 1, 'skipped': 1, 'found': 8, 'created': 3,
                          'pages': None, 'reused': 0, 'discarded': 0, 'last_stop': 'restricted', 'saturated': 0, 'updated': 0, 'relevant': None}
    assert lima['location'] == 'Lima' and lima['created'] == 1
