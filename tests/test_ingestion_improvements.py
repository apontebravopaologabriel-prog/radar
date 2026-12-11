"""Mejoras de cosecha: JobSpy hours_old/offset, paginación y liveness por API."""

from radar import capture
from radar.liveness import empleos_api_closed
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


def test_plan_rotates_jobspy_pages_and_env_limits(monkeypatch):
    monkeypatch.delenv("RADAR_EXTRA_SOURCES", raising=False)
    monkeypatch.setenv("RADAR_LIMA_LIMIT", "70")
    steps = capture.plan_steps([], True, ("analista",), ())
    by_source = {s["source"]: s for s in steps}
    assert by_source["indeed"]["limit"] == 70
    assert by_source["linkedin"]["limit"] == 35
    assert by_source["indeed"]["offset"] in {0, 70, 140}
    assert by_source["indeed"]["offset"] % 70 == 0
    assert by_source["computrabajo"]["offset"] == 0


def test_empleos_api_closed_rules():
    assert empleos_api_closed({"active": False}) is True
    assert empleos_api_closed({"active": True, "expiration": "2999-01-01"}) is False
    assert empleos_api_closed({"active": True, "expiration": "2000-01-01"}) is True
    assert empleos_api_closed({"expiration": None}) is False
    assert empleos_api_closed("no-es-dict") is False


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
