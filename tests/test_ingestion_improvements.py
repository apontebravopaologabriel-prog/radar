"""Mejoras de cosecha: JobSpy hours_old/offset, paginación y liveness por API."""

from datetime import UTC, datetime

import pytest

from radar import capture
from radar.liveness import computrabajo_offer_id, empleos_api_closed
from radar.sources import computrabajo_native
from radar.sources.bumeran import BumeranSource
from radar.sources.jobspy import JobSpySource


class _Frame:
    def to_dict(self, orient="records"):  # imita pandas
        return []


def test_jobspy_passes_hours_old_and_offset_without_conflicting_filters():
    captured = {}

    def fake_scrape_jobs(**kwargs):
        captured.update(kwargs)
        return _Frame()

    source = JobSpySource(sites=["indeed"])
    assert source._search(fake_scrape_jobs, ["indeed"], "analista", "Lima", 50, hours_old=240, offset=100) == []
    assert captured["hours_old"] == 240
    assert captured["offset"] == 100
    assert captured["results_wanted"] == 50
    # JobSpy declara hours_old excluyente con job_type/is_remote/easy_apply.
    assert not {"job_type", "is_remote", "easy_apply"} & captured.keys()


def test_jobspy_omits_hours_old_and_offset_when_unset():
    captured = {}

    def fake_scrape_jobs(**kwargs):
        captured.update(kwargs)
        return _Frame()

    JobSpySource(sites=["indeed"])._search(fake_scrape_jobs, ["indeed"], "analista", "Lima", 10)
    assert "hours_old" not in captured and "offset" not in captured


def test_plan_rotates_jobspy_pages_and_env_limits(monkeypatch, both_jobspy_sites):
    monkeypatch.delenv("RADAR_EXTRA_SOURCES", raising=False)
    monkeypatch.setenv("RADAR_LIMA_LIMIT", "70")
    steps = capture.plan_steps([], True, ("analista",), ())
    by_source = {s["source"]: s for s in steps}
    # Computrabajo e Indeed fuerzan el doble (rinden y no se bloquean); LinkedIn a la mitad.
    assert by_source["indeed"]["limit"] == 140
    assert by_source["linkedin"]["limit"] == 35
    assert by_source["computrabajo"]["limit"] == 140
    assert by_source["bumeran"]["limit"] == 140
    assert by_source["empleos"]["limit"] == 70
    assert by_source["indeed"]["offset"] in {0, 140, 280}
    assert by_source["indeed"]["offset"] % 140 == 0
    assert by_source["computrabajo"]["offset"] == 0


def test_empleos_api_closed_rules():
    assert empleos_api_closed({"active": False}) is True
    assert empleos_api_closed({"active": True, "expiration": "2999-01-01"}) is False
    assert empleos_api_closed({"active": True, "expiration": "2000-01-01"}) is True
    assert empleos_api_closed({"expiration": None}) is False
    assert empleos_api_closed("no-es-dict") is False


def test_computrabajo_offer_id_extraction():
    oid = "BA1C7CBB32A7283361373E686DCF3405"
    assert computrabajo_offer_id(oid, None) == oid
    assert computrabajo_offer_id(None, f"https://pe.computrabajo.com/ofertas-de-trabajo/oferta-{oid}") == oid
    assert computrabajo_offer_id("not-hex", "https://pe.indeed.com/viewjob?jk=12345") is None


def test_liveness_computrabajo_native_204_and_favorite_priority(monkeypatch):
    import httpx

    from radar.db.database import connection
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob
    from radar.liveness import check_application_status

    ct_closed = "BA1C7CBB32A7283361373E686DCF3405"
    ct_open = "508BB282B1B8DF9F61373E686DCF3405"
    ingest_jobs([
        RawJob("Computrabajo", "Open Job", "ACME A", f"https://pe.computrabajo.com/ofertas-de-trabajo/a-{ct_open}",
               external_id=ct_open, location="Lima", description="x"),
        RawJob("Computrabajo", "Closed Fav", "ACME B", f"https://pe.computrabajo.com/ofertas-de-trabajo/b-{ct_closed}",
               external_id=ct_closed, location="Lima", description="x"),
    ])
    with connection() as conn:
        open_id = conn.execute("SELECT id FROM jobs WHERE title='Open Job'").fetchone()[0]
        closed_id = conn.execute("SELECT id FROM jobs WHERE title='Closed Fav'").fetchone()[0]
        conn.execute("UPDATE jobs SET is_active=1, published_at='2026-12-18 10:00:00' WHERE id=%s", (open_id,))
        conn.execute("UPDATE jobs SET is_active=1, published_at='2026-12-10 10:00:00' WHERE id=%s", (closed_id,))
        conn.execute("INSERT INTO job_user_favorites (job_id) VALUES (%s)", (closed_id,))
        conn.commit()

    called_urls: list[str] = []

    class FakeTransport(httpx.BaseTransport):
        def handle_request(self, request):
            called_urls.append(str(request.url))
            if ct_closed in str(request.url):
                return httpx.Response(204)
            return httpx.Response(200, json={"o": {"t": "Open Job"}})

    real_client = httpx.Client
    monkeypatch.setattr("radar.liveness.httpx.Client", lambda **kw: real_client(transport=FakeTransport(), **kw))

    # limit=1 must pick the favorite first even though it is older.
    stats = check_application_status(limit=1)
    assert stats["closed"] == 1
    assert ct_closed in called_urls[0]
    with connection() as conn:
        row = conn.execute(
            "SELECT application_status, is_active, application_status_source FROM jobs WHERE id=%s",
            (closed_id,),
        ).fetchone()
    assert row == ("closed", 0, "source_payload")

    # Next run checks the open offer.
    stats2 = check_application_status(limit=5)
    assert stats2["open"] == 1
    assert ct_open in called_urls[1]


def test_liveness_bumeran_and_indeed_closed_signals(monkeypatch):
    import httpx

    from radar.db.database import connection
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob
    from radar.liveness import check_application_status

    ingest_jobs([
        RawJob("Bumeran", "Aviso Finalizado", "Adecco", "https://www.bumeran.com.pe/empleos/a-1.html",
               external_id="bum-1", location="Lima", description="x"),
        RawJob("Bumeran", "Aviso 404", "Buenaventura", "https://www.bumeran.com.pe/empleos/b-2.html",
               external_id="bum-2", location="Lima", description="x"),
        RawJob("JobSpy/Indeed", "Caducado Indeed", "BBVA", "https://pe.indeed.com/viewjob?jk=abc123",
               external_id="ind-1", location="Lima", description="x"),
    ])

    class FakeTransport(httpx.BaseTransport):
        def handle_request(self, request):
            url = str(request.url)
            if url.endswith("a-1.html"):
                return httpx.Response(200, text="<html><body><h2>Este aviso finalizó</h2></body></html>", request=request)
            if url.endswith("b-2.html"):
                return httpx.Response(
                    200,
                    text="<html><body>No encontramos la página que buscas</body></html>",
                    request=httpx.Request("GET", "https://www.bumeran.com.pe/404"),
                )
            return httpx.Response(200, text="<html><body>Este empleo caducó en Indeed</body></html>", request=request)

    real_client = httpx.Client
    monkeypatch.setattr("radar.liveness.httpx.Client", lambda **kw: real_client(transport=FakeTransport(), **kw))

    stats = check_application_status(limit=10)
    assert stats["closed"] == 3
    with connection() as conn:
        rows = conn.execute(
            "SELECT application_status, is_active FROM jobs WHERE title IN ('Aviso Finalizado', 'Aviso 404', 'Caducado Indeed')"
        ).fetchall()
    assert rows == [("closed", 0), ("closed", 0), ("closed", 0)]


def test_bumeran_paginates_until_limit(monkeypatch):
    source = BumeranSource()
    pages: list[int] = []

    def fake_page(query, location, page, page_size):
        pages.append(page)
        if page == 0:
            return [{"id": str(i)} for i in range(50)]
        if page == 1:
            return [{"id": "0"}] + [{"id": str(i)} for i in range(50, 99)]
        return []

    monkeypatch.setattr(source, "_fetch_api_page", fake_page)
    items = source._search_api("analista", "Lima", 100)
    assert pages == [0, 1, 2]
    assert len(items) == 99  # 50 + 49 nuevos (el id repetido se descarta)
    assert len({item["id"] for item in items}) == 99


class _FakeClient:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_computrabajo_paginates_with_p_param(monkeypatch):
    pages_data = {
        1: [{"offerId": "A"}, {"offerId": "B"}],
        2: [{"offerId": "C"}],
        3: [],
    }
    requested: list[str] = []
    monkeypatch.setattr(computrabajo_native.httpx, "Client", lambda *a, **kw: _FakeClient())
    monkeypatch.setattr(computrabajo_native, "fetch", lambda client, url: (requested.append(url), url)[1])

    def fake_cards(html):
        page = 2 if "?p=2" in html else 3 if "?p=3" in html else 1
        return [dict(item) for item in pages_data[page]]

    monkeypatch.setattr(computrabajo_native, "cards", fake_cards)
    items = computrabajo_native.search("analista", "Lima", 3, enrich=False)
    assert [item["offerId"] for item in items] == ["A", "B", "C"]
    assert any("?p=2" in url for url in requested)

    requested.clear()
    sliced = computrabajo_native.search("analista", "Lima", 2, enrich=False, offset=1)
    assert [item["offerId"] for item in sliced] == ["B", "C"]


class _RowsFrame:
    def __init__(self, rows):
        self._rows = rows
        self.attrs = {}

    def to_dict(self, orient="records"):
        return [dict(row) for row in self._rows]


def test_computrabajo_shortens_query_when_full_phrase_is_empty(monkeypatch):
    monkeypatch.setattr(computrabajo_native.httpx, "Client", lambda *a, **kw: _FakeClient())
    monkeypatch.setattr(computrabajo_native, "fetch", lambda client, url: url)

    def fake_cards(html):
        if "analista-de-business-intelligence" in html:
            return []
        return [{"offerId": "A"}]

    monkeypatch.setattr(computrabajo_native, "cards", fake_cards)
    items = computrabajo_native.search("analista de business intelligence BI SQL Power BI", "Lima", 1, enrich=False)
    assert [item["offerId"] for item in items] == ["A"]


def test_indeed_retries_with_shorter_query_when_full_is_empty():
    terms = []
    row = {"site": "indeed", "title": "Analista", "company": "ACME", "job_url": "https://example.com/1",
           "date_posted": "2026-12-10", "location": "Lima, Peru"}

    def fake_scrape_jobs(**kwargs):
        terms.append(kwargs["search_term"])
        return _RowsFrame([row] if len(terms) > 1 else [])

    jobs = JobSpySource(sites=["indeed"])._search(
        fake_scrape_jobs, ["indeed"], "analista de datos reportes Excel Power BI", "Lima", 10)
    assert terms[1] == "analista de datos reportes"
    assert [job.title for job in jobs] == ["Analista"]


def test_linkedin_details_only_second_phase_for_fresh_local_cards(monkeypatch):
    captured = {}
    detail_calls = []

    def fake_scrape_jobs(**kwargs):
        captured.update(kwargs)
        base = {"site": "linkedin", "company": "ACME", "location": "Lima, Peru",
                "date_posted": datetime.now(UTC).date().isoformat()}
        return _RowsFrame([
            {**base, "title": "Analista A", "job_url": "https://www.linkedin.com/jobs/view/111", "id": "li-111"},
            {**base, "title": "Analista B", "job_url": "https://www.linkedin.com/jobs/view/222", "id": "li-222"},
            {**base, "title": "Viejo", "date_posted": "2000-01-01",
             "job_url": "https://www.linkedin.com/jobs/view/333", "id": "li-333"},
        ])

    def fake_detail(job_id):
        detail_calls.append(job_id)
        return {"description": f"Detalle {job_id}", "employment_type": "fulltime",
                "job_level": "entry level", "job_function": None, "work_from_home_type": "Hybrid"}

    monkeypatch.setattr(JobSpySource, "_fetch_linkedin_detail", staticmethod(fake_detail))
    jobs = JobSpySource(sites=["linkedin"])._search(fake_scrape_jobs, ["linkedin"], "analista", "Lima", 10, hours_old=240)
    assert captured["fetch_description"] is False
    assert "linkedin_fetch_description" not in captured
    assert detail_calls == ["111", "222"]  # la tarjeta vieja no gasta un request de detalle
    fresh = [job for job in jobs if job.title.startswith("Analista")]
    assert all(job.description and job.description.startswith("Detalle") for job in fresh)
    assert all(job.work_mode == "hybrid" and job.raw_payload["job_level"] == "entry level" for job in fresh)


def test_linkedin_cooldown_is_skipped_not_empty_success(tmp_path, monkeypatch):
    from radar import pipeline
    from radar.db.database import connection
    from radar.sources import jobspy as module

    monkeypatch.setenv("RADAR_STATE_DIR", str(tmp_path / "state"))
    module._mark_linkedin_blocked()
    with pytest.raises(module.SourceSkipped):
        module.JobSpySource(sites=["linkedin"]).search("analista")
    result = pipeline.run_ingestion("linkedin", "analista", "Lima", 25)
    assert result["skipped"] is True
    assert result["created"] == 0
    with connection() as conn:
        status = conn.execute("SELECT status FROM ingestion_runs ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert status == "skipped"


def test_linkedin_429_frame_is_skipped_on_first_hit(monkeypatch):
    from radar.sources.jobspy import SourceSkipped

    def fake_scrape_jobs(**kwargs):
        frame = _RowsFrame([])
        frame.attrs = {"errors": {"linkedin": "response status code 429 (blocked: use a proxy)"}}
        return frame

    with pytest.raises(SourceSkipped):
        JobSpySource(sites=["linkedin"])._search(fake_scrape_jobs, ["linkedin"], "analista", "Lima", 5)


def test_cli_rejects_malformed_skill_before_saving(monkeypatch, capsys):
    import sys

    from radar import cli

    monkeypatch.setattr(sys, "argv", ["radar", "profile", "--name", "Test", "--skill", "SQL"])
    monkeypatch.setattr(cli, "save_profile", lambda *_: pytest.fail("unexpected profile update"))
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2
    assert "--skill nombre=nivel" in capsys.readouterr().err


def test_ingest_radar_entrypoint_inserts_ingest_subcommand(monkeypatch, capsys):
    import sys

    from radar.cli import ingest_main

    monkeypatch.setattr(sys, "argv", ["ingest-radar", "--help"])
    with pytest.raises(SystemExit) as excinfo:
        ingest_main()
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "--source" in out and "--query" in out  # ayuda del subcomando ingest, no del radar general
