import json
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from radar import pipeline
from radar.api import app
from radar.capture_plan import Checkpoint, district_location, prepare_steps
from radar.careers import load_pack
from radar.db.database import connection
from radar.db.repository import ingest_jobs
from radar.domain.models import RawJob
from radar.geolocation import LIMA_PLACES, infer_location, job_department
from radar.sources import computrabajo_native as native
from radar.sources.bumeran import BumeranSource
from radar.sources.empleos_peru import EmpleosPeruSource

IDS = ['industrial_engineering', 'sistemas_software']


def test_district_plan_covers_both_packs_and_rotates_after_observations():
    packs = [load_pack(key) for key in IDS]
    first = prepare_steps([], packs, ['computrabajo'], 'regular')
    deep = prepare_steps([], packs, ['computrabajo'], 'districts')
    assert len({step['district'] for step in first}) == 8
    for market in IDS:
        assert {step['district'] for step in deep if market in step['market_ids']} == {p['name'] for p in LIMA_PLACES}
    assert len(deep) == len({(s['location'], s['query']) for s in deep})
    assert district_location('Ate') == 'Lima-en-Ate'
    assert district_location('Ventanilla') == 'Callao-en-Ventanilla'
    with connection() as conn:
        for step in first:
            ctx = dict(step, requested_market_ids=step['market_ids'], stop='budget', district_matches=3)
            conn.execute("INSERT INTO ingestion_runs(query,context,status,finished_at) VALUES (%s,%s,'success',now())",
                         (step['query'], json.dumps(ctx)))
    second = prepare_steps([], packs, ['computrabajo'], 'regular')
    assert {step['district'] for step in second}.isdisjoint(step['district'] for step in first)
    assert prepare_steps([], packs, ['bumeran'], 'regular') == []
    report = TestClient(app).get('/api/analytics/capture-audit').json()
    assert len(report['districts']) == 50
    assert sum(row['saturated'] for row in report['districts']) == 8
    assert sum(row['matched'] for row in report['districts']) == 24


def test_checkpoint_resumes_only_unfinished_steps_and_never_changes_configuration():
    packs = [load_pack(key) for key in IDS]
    steps = prepare_steps([], packs, ['computrabajo'], 'districts')
    args = {'mode': 'districts', 'manual': True, 'max_age_days': 7, 'market_ids': IDS}
    first = Checkpoint(steps, **args)
    first.advance()
    resumed = Checkpoint(steps, **args)
    assert resumed.steps == steps[1:]
    resumed.finish()
    assert Checkpoint(steps, **args).steps == steps
    single = Checkpoint(steps, **{**args, 'market_ids': IDS[:1]})
    assert single.steps == steps
    single.finish()


def test_bounded_expansion_and_recent_window(monkeypatch):
    from radar import capture

    step = {'source': 'computrabajo', 'query': 'analista de operaciones', 'location': 'Lima', 'limit': 100, 'offset': 0}
    with connection() as conn:
        conn.execute("INSERT INTO ingestion_runs(query,context,status,finished_at) VALUES (%s,%s,'success',now())",
                     (step['query'], json.dumps(dict(step, stop='budget'))))
    assert prepare_steps([step], [], [], 'regular')[0]['limit'] == 200
    assert prepare_steps([step], [], [], 'incremental')[0]['limit'] == 20
    calls = []
    monkeypatch.setattr(pipeline, 'run_ingestion', lambda *a, **kw: calls.append(a) or {'created': 0})
    capture.run_capture(mode='incremental', log=lambda _: None)
    assert calls and all(call[3] <= 20 and call[4] == 2 for call in calls)


def test_sparse_variant_page_provenance_and_reuse_expiry(monkeypatch):
    downloaded = []
    monkeypatch.setenv('RADAR_COMPUTRABAJO_DETAILS', '1')
    monkeypatch.setattr(native, 'fetch', lambda client, url: url)
    salary = ['S/. 6.500,00 (Mensual)']

    def cards(url):
        if '?p=' in url:
            return []
        keys = 'a' if 'java-spring' in url else 'abc'
        return [{'offerId': key * 32, 'url': f'https://pe.computrabajo.com/{key}', 'location': 'Ate, Lima',
                 'company': 'Test', 'title': f'Desarrollador Backend {key}', 'salary': salary[0],
                 'publishedDate': 'Hace 45 días' if key == 'c' else 'Hace 1 día'} for key in keys]

    def enrich(items):
        downloaded.extend(item['offerId'] for item in items)
        return [dict(item, description='Desarrollo de software con Java y Python.') for item in items]

    monkeypatch.setattr(native, 'cards', cards)
    monkeypatch.setattr(native, 'enrich_cards', enrich)
    args = ('computrabajo', 'desarrollador backend Java Spring', 'Lima-en-Ate', 10, 7)
    result = pipeline.run_ingestion(*args, district='Ate', market_ids=IDS)
    assert result['created'] == 2 and len(downloaded) == 2
    assert pipeline.run_ingestion(*args, district='Ate', market_ids=IDS)['updated'] == 2 and len(downloaded) == 2
    coverage = TestClient(app).get('/api/refresh/coverage').json()[0]
    assert coverage['relevant'] == 4 and coverage['updated'] == coverage['created'] == 2
    with connection() as conn:
        metadata = conn.execute('SELECT DISTINCT effective_query,page FROM job_discoveries').fetchall()
        assert set(metadata) == {('desarrollador backend', 1), ('desarrollador backend Java Spring', 1)}
        assert conn.execute('SELECT count(*) FROM job_observations').fetchone()[0] == 4
        context = json.loads(conn.execute('SELECT context FROM ingestion_runs ORDER BY rowid DESC LIMIT 1').fetchone()[0])
        assert context['details_reused'] == 2 and context['discarded'] == 1
        conn.execute("UPDATE job_discoveries SET detail_checked_at=datetime('now','-4 days')")
    pipeline.run_ingestion(*args)
    assert len(downloaded) == 4
    salary[0] = 'S/. 7.000,00 (Mensual)'
    pipeline.run_ingestion(*args)
    assert len(downloaded) == 6
    with connection() as conn:
        assert conn.execute('SELECT DISTINCT salary_min FROM jobs').fetchall() == [(7000.0,)]


def test_restricted_detail_keeps_cards_and_stops_new_requests(monkeypatch):
    from radar.source_fetch import SourceFetchError

    requests = []

    def fetch(client, url):
        if url.startswith(native.DETAIL):
            requests.append(url)
            raise SourceFetchError('rate limited', 429)
        return url

    monkeypatch.setenv('RADAR_COMPUTRABAJO_DETAILS', '1')
    monkeypatch.setattr(native, 'fetch', fetch)
    monkeypatch.setattr(native, 'cards', lambda _: [{'offerId': str(i) * 32, 'title': f'Devops {i}', 'publishedDate': 'Hace 1 día',
                                                   'url': f'https://pe.computrabajo.com/{i}'} for i in range(8)])
    result = pipeline.run_ingestion('computrabajo', 'devops', 'Lima', 8, 7)
    assert result['stop'] == 'restricted' and result['created'] == 8
    assert 1 <= len(requests) <= 4


def test_repeated_and_stale_pages_are_different_stops(monkeypatch):
    monkeypatch.setattr(native, 'fetch', lambda client, url: url)
    monkeypatch.setattr(native, 'cards', lambda _: [{'offerId': 'A'}, {'offerId': 'A'}])
    trace = {}
    assert len(native.search('devops', 'Lima', 20, enrich=False, trace=trace)) == 1
    assert trace == {'pages': 2, 'stop': 'repeated'}
    source = BumeranSource()
    old = datetime.now(UTC) - timedelta(days=14)
    monkeypatch.setattr(source, '_fetch_api_page', lambda *_: [{'id': 1, 'titulo': 'DevOps', 'fechaPublicacion': old.isoformat()}])
    batch = source.search('devops', 'Lima', 10, hours_old=48)
    assert batch.stop == 'stale' and batch[0].discovery_page == 1


def test_location_ambiguity_and_unknown_ubigeo():
    assert job_department('Chilca, Lima', None, None) == 'Lima'
    assert job_department('Chilca, Junín', None, None) == 'Junín'
    assert infer_location('Chilca') is None
    assert infer_location('Lima Cercado').label == 'Cercado de Lima'
    assert job_department('Carmen de la Legua Reynoso, Callao', None, None) == 'Callao'


def test_province_resolution_covers_peru_without_breaking_lima():
    from radar.analysis import AnalysisScope, scoped_jobs
    from radar.db.repository import ingest_jobs
    from radar.geolocation import in_lima_metro, infer_job_province, with_location

    assert infer_job_province('Chimbote, Áncash')['name'] == 'Santa'
    assert infer_job_province('Espinar, Cusco')['name'] == 'Espinar'
    assert infer_job_province('Yauli, Junín')['name'] == 'Yauli'
    assert infer_job_province('Ilo, Moquegua')['name'] == 'Ilo'
    assert infer_job_province('Independencia, Áncash')['name'] == 'Huaraz'
    assert infer_job_province('San Marcos, Áncash')['name'] == 'Huari'
    assert infer_job_province('San Marcos, Cajamarca')['name'] == 'San Marcos'
    assert infer_job_province('Chilca, LIM, Peru')['name'] == 'Cañete'
    assert infer_job_province('San Martín de Porres, Lima')['name'] == 'Lima'
    assert in_lima_metro('San Martín de Porres, Lima') is True
    assert in_lima_metro('Chilca, LIM, Peru') is False
    assert in_lima_metro('Espinar, Cusco') is False
    assert with_location({'location': 'Áncash', 'title': 'Analista Planta Chimbote', 'description': ''})['province_key'] == 'santa'

    now = datetime.now(UTC)
    ingest_jobs([
        RawJob('t', 'Analista de Operaciones', 'Minera Sur', 'https://example.com/p1', location='Espinar, Cusco', description='Excel y KPIs', published_at=now),
        RawJob('t', 'Analista de Operaciones', 'Planta Norte', 'https://example.com/p2', location='Chimbote, Áncash', description='Excel y KPIs', published_at=now),
    ])
    espinar = scoped_jobs(AnalysisScope(province='espinar', max_age_days=14))
    assert [job['company'] for job in espinar] == ['Minera Sur']
    santa = scoped_jobs(AnalysisScope(province='santa', max_age_days=14))
    assert [job['company'] for job in santa] == ['Planta Norte']


def test_international_country_isolation_and_resolution():
    from radar.db.queries import list_jobs
    from radar.db.repository import ingest_jobs
    from radar.geolocation import infer_country_code, with_location

    assert infer_country_code('USA, Canada, Europe, LATAM', fallback='WW') == 'WW'
    assert infer_country_code('Mexico', fallback='WW') == 'MX'
    assert infer_country_code('United States', fallback='WW') == 'US'
    assert infer_country_code('España', fallback='WW') == 'ES'
    assert infer_country_code('Worldwide', fallback='WW') == 'WW'

    now = datetime.now(UTC)
    ingest_jobs([
        RawJob('Remotive', 'Operations Analyst', 'US Corp', 'https://remotive.com/us1', location='USA', country='US', work_mode='remote', description='SQL and KPIs', published_at=now),
        RawJob('GetOnBoard', 'Analista de Operaciones', 'Peru Corp', 'https://getonbrd.com/pe1', location='Lima, Peru', country='PE', work_mode='remote', description='SQL and KPIs', published_at=now),
    ])
    peru = list_jobs(geo_scope='peru', max_age_days=14)
    assert [j['company'] for j in peru] == ['Peru Corp']
    us = list_jobs(geo_scope='world', country='US', max_age_days=14)
    assert [j['company'] for j in us] == ['US Corp']
    us_loc = with_location(us[0])
    assert us_loc['country_code'] == 'US' and us_loc['department'] is None and us_loc['district'] is None
    assert EmpleosPeruSource()._to_job({'id': 'missing'}).location is None
    assert EmpleosPeruSource()._to_job({'ubicacion': {'DEPARTMENT': '99'}}).location is None


def test_comparison_uses_independent_offers_shared_scope_and_explicit_minimums():
    from radar.careers import list_packs

    now = datetime.now(UTC)
    ingest_jobs([RawJob('test', title, 'Test', f'https://example.com/{i}', location=place,
                        published_at=now, description='Desarrollo de software. Python. Requisitos: 1 año de experiencia. Sueldo S/ 5500 mensual.')
                 for i, (title, place) in enumerate([('Arquitecto de software', 'Ate, Lima'),
                                                     ('Ingeniero de datos', 'Arequipa'), ('Analista de operaciones', 'Ate, Lima')])])
    client = TestClient(app)
    with connection() as conn:
        conn.execute(
            "UPDATE job_market_classifications SET relevance_tier='core' "
            "WHERE market_id IN ('industrial_engineering','sistemas_software') "
            "AND job_id IN (SELECT id FROM jobs WHERE title LIKE 'Analista%')"
        )
    result = client.get('/api/analytics/paths', params={'geo_scope': 'lima_callao', 'area': 'No existe'}).json()
    assert result['unique'] == 2 and result['shared'] >= 1
    totals = [row for row in result['paths'] if not row['area']]
    assert len(totals) == len(list_packs()) + 1
    assert sum(t['count'] for t in totals[:2]) == result['unique'] + result['shared']
    assert totals[-1]['count'] == result['shared'] and totals[-1]['skills']['Python'] <= result['shared']
    assert totals[1]['monthly_median'] == 5500 and totals[1]['entry_count'] == totals[1]['count']
    assert totals[1]['skills']['Python'] >= 1
    assert client.get('/api/analytics/paths').json()['unique'] == 3
    assert client.get('/api/analytics/capture-audit?market_id=missing').status_code == 422
