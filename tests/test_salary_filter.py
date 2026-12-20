from datetime import UTC, datetime

from fastapi.testclient import TestClient

from radar.api import app
from radar.db.queries import list_jobs
from radar.db.repository import ingest_jobs
from radar.domain.models import RawJob
from radar.query_context import ui_context, using_query


def test_salary_range_matches_overlapping_bands_and_excludes_unknown():
    ingest_jobs([RawJob("test", f"Analista logistica {i}", "Example", f"https://example.com/{i}",
                       location="San Isidro, Lima", description="Inventarios y compras",
                       published_at=datetime.now(UTC)) for i in range(10)])
    from radar.db.database import connection
    with connection() as c:
        for i, (low, high, currency, period) in enumerate([
            (1000, 1800, "PEN", "month"), (2500, 3500, "PEN", " Mensual "),
            (4000, 5000, "PEN", "month"), (None, None, None, None), (2000, None, "PEN", "monthly"),
            (2000, None, "USD", "month"), (2000, None, "PEN", "week"), (2000, None, "PEN", None),
            (2000, None, None, "month"), (4500, None, "PEN", "year"),
        ]):
            c.execute("UPDATE jobs SET salary_min=%s,salary_max=%s,salary_currency=%s,salary_period=%s WHERE title=%s",
                      (low, high, currency, period, f"Analista logistica {i}"))
    # PEN without a stated period counts as monthly; USD, weekly and yearly amounts stay out.
    expected = {"Analista logistica 0", "Analista logistica 1", "Analista logistica 4", "Analista logistica 7"}
    assert {j["title"] for j in list_jobs(limit=None, min_salary=1500, max_salary=2500)} == expected
    assert len(list_jobs(limit=None)) == 10
    assert len(list_jobs(limit=None, max_salary=1500)) == 1
    assert len(list_jobs(limit=None, min_salary=4000)) == 1
    with using_query(ui_context({"filters": {"market_id": "industrial_engineering", "min_salary": "1500", "max_salary": "2500"}})):
        assert {j["title"] for j in list_jobs(limit=None)} == expected
    client = TestClient(app)
    assert {j["title"] for j in client.get('/api/jobs?min_salary=1500&max_salary=2500').json()["jobs"]} == expected
    assert client.get('/api/jobs?min_salary=3000&max_salary=1000').status_code == 422
    assert client.get('/api/jobs?max_salary=-1').status_code == 422
    assert len(client.get('/api/map/jobs?max_salary=1500').json()["features"]) == 1
    params = {"market_id": "industrial_engineering", "min_salary": 1500, "max_salary": 2500}
    assert client.get('/api/analytics/overview', params=params).json()["total"] == len(expected) - 1
    assert {j['title'] for j in client.get('/api/analytics/offers', params=params).json()['jobs']} == expected - {'Analista logistica 7'}
