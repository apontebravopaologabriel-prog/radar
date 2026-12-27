import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from radar.api import app
from radar.db.database import connection
from radar.db.queries import list_jobs
from radar.db.repository import ingest_jobs, track_application
from radar.domain.models import RawJob
from radar.freshness import visible_date_bounds

client = TestClient(app)
BASE = {"market_id": "sistemas_software", "geo_scope": "lima_callao", "max_age_days": 7, "relevance_tier": "market"}


@pytest.fixture
def offers(monkeypatch):
    monkeypatch.delenv("RADAR_ACCESS_TOKEN", raising=False)
    ingest_jobs([RawJob("indeed", f"Analista de datos Python {i}", f"Empresa {i}", f"https://indeed.com/{i}",
                       location=location, description="Desarrollo de software. Python SQL. Híbrido.",
                       published_at=datetime.now(UTC))
                 for i, location in enumerate(["San Isidro, Lima", "Miraflores, Lima", "Ate, Lima", "Arequipa", "San Isidro, Lima", "San Isidro, Lima", "San Isidro, Lima"])])
    rows = list_jobs(limit=None, market_id="sistemas_software", max_age_days=7)
    return {int(row["title"].rsplit(" ", 1)[-1]): row["id"] for row in rows}


def overview(params=None):
    response = client.get("/api/analytics/overview", params={**BASE, **(params or {})})
    assert response.status_code == 200, response.text
    return response.json()


def test_map_preview_serves_saved_rows_before_reclassification(offers):
    with connection() as conn:
        conn.execute("UPDATE job_market_classifications SET rules_hash='old' WHERE market_id='sistemas_software'")
    params = {**BASE, "slim": 1, "preview": 1}
    preview = client.get("/api/jobs", params=params).json()
    assert preview["provisional"] and preview["total"] == 6
    with connection() as conn:
        assert conn.execute("SELECT count(*) FROM job_market_classifications WHERE rules_hash='old'").fetchone()[0] == 7
    current = client.get("/api/jobs", params={**params, "preview": 0}).json()
    assert not current["provisional"] and current["total"] == 6
    assert client.get("/api/jobs", params=params).json() == current


def test_overview_matches_map_and_every_breakdown_drills_into_exact_offers(offers):
    result = overview()
    mapped = client.get("/api/jobs", params={**BASE, "include_applied": "false", "slim": 1}).json()
    assert result["total"] == mapped["total"] == 6
    assert result["employers"] == 6
    dimensions = {"areas": "area", "skills": "skill", "companies": "company", "districts": "district", "sources": "source", "seniorities": "seniority", "work_modes": "work_mode", "publications": "publication", "departments": "department", "roles": "role", "months": "month"}
    for field, dimension in dimensions.items():
        for bucket in result[field]:
            detail = client.get("/api/analytics/offers", params={**BASE, "dimension": dimension, "value": bucket["value"], "limit": 1}).json()
            assert detail["total"] == bucket["count"], (field, bucket, detail)
            assert len(detail["jobs"]) == min(1, bucket["count"])
            if detail["jobs"]:
                assert "has_description" in detail["jobs"][0]
                assert "description" not in detail["jobs"][0]
    all_ids = {job["id"] for offset in range(6) for job in client.get("/api/analytics/offers", params={**BASE, "limit": 1, "offset": offset}).json()["jobs"]}
    assert all_ids == {job for index, job in offers.items() if index != 3}


def test_work_condition_bars_drill_into_the_same_visible_offers_with_quotes(offers):
    description = ("L-S 8am - 4.45pm. Horario rotativo. Modalidad híbrida: 2 días presenciales. "
                   "Ingreso a planilla bajo Régimen General, almuerzo al 50%.")
    with connection() as conn:
        conn.execute("UPDATE jobs SET description_clean=%s WHERE id=%s", (description, offers[0]))
    data = overview()
    for field, dimension, label, quote in (
        ("work_days", "work_days", "Lunes a sábado", "4.45pm"),
        ("shifts", "shift", "Rotativo", "Horario rotativo"),
        ("labor_regimes", "labor_regime", "Régimen General explícito", "Régimen General"),
        ("work_modes", "work_mode", "hybrid", "2 días presenciales"),
    ):
        bucket = next(row for row in data[field] if row["value"] == label)
        page = client.get("/api/analytics/offers", params={**BASE, "dimension": dimension, "value": label}).json()
        assert page["total"] == bucket["count"]
        selected = next(job for job in page["jobs"] if job["id"] == offers[0])
        assert quote in selected["condition_evidence"]
    detailed = client.get("/api/analytics/offers", params={**BASE, "dimension": "work_days", "value": "Incluye sábado"}).json()
    assert [job["id"] for job in detailed["jobs"]] == [offers[0]]


def test_tracking_actions_are_shared_but_do_not_change_the_market_sample(offers):
    job_id = offers[0]
    filters = {**BASE, "dimension": "work_mode", "value": "hybrid"}
    assert client.put(f"/api/jobs/{job_id}/favorite").status_code == 200
    breakdown = client.get("/api/analytics/offers", params=filters).json()
    assert next(job for job in breakdown["jobs"] if job["id"] == job_id)["is_favorite"] is True

    assert client.patch(f"/api/jobs/{job_id}/status", json={"status": "hidden", "reason": "not_interested"}).status_code == 200
    assert client.get("/api/analytics/offers", params=filters).json()["total"] == breakdown["total"]
    assert client.patch(f"/api/jobs/{job_id}/status", json={"status": "visible"}).status_code == 200
    assert client.get("/api/analytics/offers", params=filters).json()["total"] == breakdown["total"]

    result = client.put(f"/api/applications/{job_id}", json={"status": "applied"})
    assert result.status_code == 200
    assert client.get(f"/api/jobs/{job_id}").json()["job"]["user_application"] == "applied"
    process = client.post("/api/processes", json={"company": "Empresa 6", "title": "Analista", "job_id": offers[6], "stage": "closed"})
    assert process.status_code == 201
    track_application(offers[4], "ignored")
    assert client.get("/api/analytics/offers", params=filters).json()["total"] == breakdown["total"]
    assert overview()["total"] == 6
    mapped = client.get("/api/jobs", params={**BASE, "include_applied": "false"}).json()["jobs"]
    assert not {job_id, offers[6]} & {job["id"] for job in mapped}


def test_education_and_experience_breakdowns_match_explore(offers):
    with connection() as conn:
        conn.execute("UPDATE jobs SET description_clean=%s, required_years_min=24 WHERE id=%s",
                     ("Requisitos: Bachiller en Ingeniería Industrial.", offers[0]))
        conn.execute("UPDATE jobs SET description_clean=%s, required_years_min=0 WHERE id=%s",
                     ("Requisitos: Egresado en Ingeniería Industrial.", offers[1]))
        conn.execute("UPDATE jobs SET description_clean=%s WHERE id=%s",
                     ("Requisitos: Técnico o bachiller en Administración.", offers[2]))
    result = overview()
    assert [(row["value"], row["count"]) for row in result["educations"]] == [("Técnico", 1), ("Egresado o bachiller", 2), ("No indicada", 3)]
    assert [row["value"] for row in result["experience_years"]] == ["0–1 años", "2 años", "No indicada"]
    for dimension, value, ids in (("education", "Egresado o bachiller", {offers[0], offers[1]}),
                                  ("education", "Técnico", {offers[2]}), ("experience_years", "2 años", {offers[0]})):
        detail = client.get("/api/analytics/offers", params={**BASE, "dimension": dimension, "value": value}).json()
        assert detail["total"] == len(ids) and {job["id"] for job in detail["jobs"]} == ids


def test_enrollment_bucket_requires_university_evidence():
    from radar.analysis import _education_label

    assert _education_label({"description": "Estudiante universitario en curso."}) == "Estudiante / en curso"
    assert _education_label({"description": "Estudios superiores en curso."}) == "No indicada"


def test_scope_filters_and_projected_skills_match_selected_market(offers):
    with connection() as conn:
        conn.execute("UPDATE job_market_classifications SET skills=%s WHERE job_id=%s AND market_id=%s", (json.dumps([{"name": "Selected market only"}]), offers[0], "sistemas_software"))
    for filters in ({"search": "Empresa 1"}, {"area": overview()["areas"][0]["value"]}, {"source": "indeed"}, {"skill": "Selected market only"}, {"seniority": "junior"}, {"work_mode": "hybrid"}, {"min_salary": 1500, "max_salary": 2500}):
        expected = client.get("/api/jobs", params={**BASE, **filters, "include_applied": "false"}).json()["total"]
        assert overview(filters)["total"] == expected
    assert overview({"skill": "Selected market only"})["total"] == 1
    assert "Selected market only" in {s["value"] for s in overview()["skills"]}
    assert "Selected market only" not in {s["value"] for s in overview({"market_id": "industrial_engineering"})["skills"]}


def test_district_radius_and_unselected_radar(offers):
    assert overview({"district": "san isidro"})["total"] == 4
    assert overview({"district": "not-a-district"})["total"] == 0
    assert overview({"empty": "true"})["total"] == 0
    map_rows = client.get("/api/jobs", params={**BASE, "include_applied": "false"}).json()["jobs"]
    center = next(j for j in map_rows if j["id"] == offers[0])
    params = {"latitude": center["latitude"], "longitude": center["longitude"], "radius_km": 2}
    assert overview(params)["total"] == 4
    assert {job["id"] for job in client.get("/api/analytics/offers", params={**BASE, **params}).json()["jobs"]} == {offers[i] for i in (0, 4, 5, 6)}


def test_salary_groups_separate_currency_and_period_and_drill_down(offers):
    with connection() as conn:
        for i, low, high, currency, period in [(0, 1500, 2500, "PEN", "month"), (1, 2000, None, "USD", "month"), (2, None, 24000, "PEN", "year")]:
            conn.execute("UPDATE jobs SET salary_min=%s,salary_max=%s,salary_currency=%s,salary_period=%s WHERE id=%s", (low, high, currency, period, offers[i]))
    result = overview()
    assert result["salary_count"] == 3 and result["salary_share"] == 0.5
    assert {(g["currency"], g["period"], g["median"]) for g in result["salaries"]} == {("PEN", "month", 2000), ("USD", "month", 2000), ("PEN", "year", 24000)}
    for group in result["salaries"]:
        assert sum(b["count"] for b in group["bins"]) == group["count"]
        for bucket in group["bins"]:
            value = json.dumps([group["currency"], group["period"], bucket["value"]], ensure_ascii=False, separators=(",", ":"))
            detail = client.get("/api/analytics/offers", params={**BASE, "dimension": "salary", "value": value}).json()
            assert detail["total"] == bucket["count"]
    with connection() as conn:
        conn.execute("UPDATE jobs SET salary_period=NULL WHERE id=%s", (offers[0],))
    assert any(g["period"] == "unknown" for g in overview()["salaries"])


def test_historical_ranges_and_segments_match_drilldown(offers):
    with connection() as conn:
        for i in range(3):
            conn.execute("UPDATE jobs SET published_at=%s, salary_min=%s, salary_max=NULL, salary_currency='PEN', "
                         "salary_period='month', is_active=0 WHERE id=%s",
                         (['2024-03-01T04:59:00Z', '2024-03-01T05:00:00Z', '2024-03-09'][i], 1000 + 500 * i, offers[i]))
        conn.execute("INSERT INTO ingestion_runs(started_at, status) VALUES ('2024-03-01T04:00:00Z', 'success'), "
                     "('2024-03-01T05:00:00Z', 'failed')")
    params = {'published_from': '2024-02-29', 'published_to': '2024-03-08'}
    assert overview(params)['total'] == 0
    params['include_inactive'] = True
    result = overview(params)
    assert result['total'] == 2
    assert result['coverage']['successful_days'] == 1 and result['coverage']['failures'] == 1
    assert len(result['publications']) == 9
    assert [p['offers'] for p in result['timeline']['month']] == [1, 1]
    assert [p['offers'] for p in result['timeline']['week']] == [2, 0]
    assert result['timeline']['week'][0]['median_pen'] == 1250
    assert result['timeline']['week'][0]['employers'] == 2
    assert result['timeline']['week'][0]['skills']['Python'] == 2
    assert (result['salaries'][0]['p25'], result['salaries'][0]['p75']) == (1125, 1375)
    area = result['areas'][0]['value']
    assert result['matrix'][area]['Python'] == 2
    params['segments'] = json.dumps({'area': area, 'skill': 'Python', 'district': 'San Isidro'})
    assert overview(params)['total'] == 1
    page = client.get('/api/analytics/offers', params={**BASE, **params}).json()
    assert [job['id'] for job in page['jobs']] == [offers[0]]


@pytest.mark.parametrize('params', [
    {'published_from': '2024-01-01'}, {'published_to': '2024-01-01'},
    {'published_from': '2024-02-01', 'published_to': '2024-01-01'},
    {'published_from': '2024-01-01', 'published_to': '2025-01-01'},
    {'segments': 'bad'}, {'segments': '{"unknown":"x"}'}, {'segments': '{"area":[]}'},
])
def test_invalid_history_scope(params):
    for route in ('offers', 'overview'):
        assert client.get(f'/api/analytics/{route}', params={**BASE, **params}).status_code == 422


def test_local_calendar_and_zero_days_are_not_capture_growth(offers):
    start, end = visible_date_bounds(7)
    last = (datetime.fromisoformat(end) - timedelta(days=1)).date().isoformat()
    with connection() as conn:
        conn.execute("UPDATE jobs SET published_at=%s WHERE id=%s", (f"{start}T04:30:00+00:00", offers[0]))  # Previous day in Lima: excluded.
        conn.execute("UPDATE jobs SET published_at=%s WHERE id=%s", (f"{start}T05:30:00+00:00", offers[1]))
        conn.execute("UPDATE jobs SET published_at=%s WHERE id=%s", (f"{last}T23:59:59.999999-05:00", offers[2]))
        conn.execute("UPDATE jobs SET is_active=0 WHERE id IN (%s,%s,%s)", [offers[i] for i in (4, 5, 6)])
    result = overview()
    assert result["total"] == 2
    assert len(result["publications"]) == 7
    assert result["publications"][0] == {"value": start, "count": 1}
    assert result["publications"][-1] == {"value": last, "count": 1}
    assert sum(b["count"] for b in result["publications"]) == 2
    assert any(b["count"] == 0 for b in result["publications"])


@pytest.mark.parametrize("bad", [{"radius_km": 5}, {"latitude": 91}, {"min_salary": 3000, "max_salary": 1000}, {"max_age_days": 0}, {"market_id": "missing"}, {"geo_scope": "other"}])
def test_invalid_scopes_are_rejected(bad):
    assert client.get("/api/analytics/overview", params={**BASE, **bad}).status_code == 422


def test_salary_period_aliases_share_one_group_without_assuming_missing_units(offers):
    with connection() as conn:
        for i, period in [(0, "mensual"), (1, "month"), (2, "mensuales")]:
            conn.execute("UPDATE jobs SET salary_min=2000,salary_max=NULL,salary_currency='PEN',salary_period=%s WHERE id=%s", (period, offers[i]))
    result = overview()
    assert len(result["salaries"]) == 1
    assert result["salaries"][0]["period"] == "month"
    assert result["salaries"][0]["count"] == 3


def test_company_metrics_skip_generic_labels_without_losing_offers(offers):
    with connection() as conn:
        conn.execute("UPDATE companies SET name='Importante empresa del sector industrial' WHERE name='Empresa 0'")
        conn.execute("UPDATE companies SET name='CONFIDENCIAL.' WHERE name='Empresa 1'")
    result = overview()
    assert result["total"] == 6
    assert result["employers"] == 4
    assert {row["value"] for row in result["companies"]} == {"Empresa 2", "Empresa 4", "Empresa 5", "Empresa 6"}
    response = client.get("/api/analytics/offers", params=BASE)
    assert response.json()["total"] == 6


def test_company_metrics_group_verified_aliases_by_ruc_but_keep_advertiser_names(offers, monkeypatch):
    from radar.company_registry import company_key

    # Even the same legal label can identify two companies if their RUCs differ.
    registry = {company_key(f'Empresa {i}'): {'ruc': ruc, 'legal_name': 'Razón social común'}
                for i, ruc in enumerate(['20000000001', '20000000001', '20000000002'])}
    monkeypatch.setattr('radar.company_registry.company_records', lambda: registry)
    result = overview()
    label = 'Razón social común · RUC 20000000001'
    assert result['employers'] == 5
    companies = {row['value']: row['count'] for row in result['companies']}
    assert companies[label] == 2 and companies['Razón social común · RUC 20000000002'] == 1
    response = client.get('/api/analytics/offers', params={**BASE, 'dimension': 'company', 'value': label})
    assert response.json()['total'] == 2
    assert {job['company'] for job in response.json()['jobs']} == {'Empresa 0', 'Empresa 1'}


def test_skill_groups_preserve_names_for_drilldown(offers):
    skills = [
        {"name": "Excel", "skill_type": "technical"},
        {"name": "Lean", "skill_type": "methodology"},
        {"name": "Comunicación"},
        {"name": "English"},
        {"name": "Python"},
        {"name": "ETL", "skill_type": "technical"},
        {"name": "Histórica"},
    ]
    with connection() as conn:
        conn.execute("UPDATE job_market_classifications SET skills=%s WHERE job_id=%s AND market_id=%s",
                     (json.dumps(skills), offers[0], BASE["market_id"]))
    result = overview({"search": "Empresa 0"})
    assert {group: [item["value"] for item in rows] for group, rows in result["skill_groups"].items()} == {
        "technical": ["Excel", "Python"], "knowledge": ["ETL", "Lean"], "soft": ["Comunicación"], "language": ["English"], "other": ["Histórica"],
    }
    response = client.get("/api/analytics/offers", params={**BASE, "dimension": "skill", "value": "English"})
    assert response.json()["total"] == 1


def test_classification_and_local_radius_filters():
    from radar.classify import classify
    from radar.domain.models import RawJob
    from radar.geolocation import infer_location
    from radar.taxonomy import infer_relevance

    # Aliases Chosica and Salamanca resolve to districts
    assert infer_location("Chosica, Peru").label == "Lurigancho-Chosica"
    assert infer_location("Salamanca, LIM, Peru").label == "Ate"

    # False positives (RRHH / Conductores) -> out_of_focus
    for title in ("Analista de RRHH - 100% remoto", "Conductores Profesionales AIIIA - Chorrillos"):
        job = RawJob("t", title, "Corp", "https://e.com/fp", description="Excel y procesos operativos.")
        cls = classify(job)
        assert infer_relevance(job, cls.primary_area.value).tier == "out_of_focus"

    # False negatives (Analista de datos / compras + comercial) -> rescued into core
    for title, desc in [
        ("Analista de datos BI / Inteligencia comercial", "SQL, Power BI y dashboards de gestión."),
        ("Analista de compras / Analista Comercial", "Compras industriales, proveedores y SAP."),
    ]:
        job = RawJob("t", title, "Corp", "https://e.com/fn", description=desc)
        cls = classify(job)
        assert infer_relevance(job, cls.primary_area.value).tier == "core"

    # Generic "Lima, Peru" is excluded from local district-scale radius queries
    now = datetime.now(UTC)
    ingest_jobs([
        RawJob("t", "Analista de Operaciones", "DistCorp", "https://e.com/dist", location="La Victoria, Lima",
               description="Excel y operaciones.", published_at=now),
        RawJob("t", "Analista de Operaciones", "GenCorp", "https://e.com/gen", location="Lima, Peru",
               description="Excel y operaciones.", published_at=now),
    ])
    center = infer_location("La Victoria")
    res = overview({"market_id": "industrial_engineering", "latitude": center.latitude, "longitude": center.longitude, "radius_km": 5})
    assert res["total"] == 1
    assert res["companies"] == [{"value": "DistCorp", "count": 1}]


def test_annotated_base_cache_reused_for_segments_and_offers(offers, monkeypatch):
    import radar.analysis as analysis_mod

    analysis_mod._OVERVIEW_CACHE.clear()
    analysis_mod._ANNOTATED_CACHE.clear()
    calls = 0
    real_scoped_jobs = analysis_mod.scoped_jobs

    def counting_scoped_jobs(scope):
        nonlocal calls
        calls += 1
        return real_scoped_jobs(scope)

    monkeypatch.setattr(analysis_mod, "scoped_jobs", counting_scoped_jobs)
    base = overview()
    assert calls == 1
    segmented = overview({"segments": json.dumps({"district": "San Isidro"})})
    assert segmented["total"] == 4
    assert calls == 1
    drill = client.get("/api/analytics/offers", params={**BASE, "dimension": "district", "value": "San Isidro"}).json()
    assert drill["total"] == 4
    assert calls == 1
    assert base["total"] == 6
