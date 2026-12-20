
import pytest

from radar import capture
from radar.careers import load_pack


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch, both_jobspy_sites):
    monkeypatch.setenv("RADAR_DB_PATH", str(tmp_path / "radar.db"))
    monkeypatch.delenv("RADAR_CITIES", raising=False)
    for flag in ("RADAR_EXTRA_SOURCES", "RADAR_BUMERAN_ENABLED", "RADAR_EMPLEOS_ENABLED", "RADAR_LIMA_LIMIT", "RADAR_CITY_LIMIT"):
        monkeypatch.delenv(flag, raising=False)


def test_plan_uses_pack_queries_for_lima_and_short_queries_for_cities():
    pack = load_pack("industrial_engineering")
    steps = capture.plan_steps(["Arequipa"], True, pack.market_queries, pack.queries)
    lima = [s for s in steps if s["location"] == "Lima"]
    assert len(lima) == 5 * len(pack.market_queries) and {s["limit"] for s in lima} == {100, 50, 25}
    arequipa = [s for s in steps if s["location"] == "Arequipa"]
    assert len(arequipa) == 5 * len(pack.queries) and {s["limit"] for s in arequipa} == {50, 25, 12}
    no_ct = capture.plan_steps([], False, pack.market_queries, pack.queries)
    assert {s["source"] for s in no_ct} == {"indeed", "linkedin", "bumeran", "empleos"}


def test_cities_come_from_argument_or_environment(monkeypatch):
    assert capture._cities("Arequipa, Trujillo,") == ["Arequipa", "Trujillo"]
    monkeypatch.setenv("RADAR_CITIES", "Piura")
    assert capture._cities(None) == ["Piura"]
    assert capture._cities("") == []


def test_one_failing_or_hanging_step_does_not_stop_the_capture(monkeypatch):
    calls = []

    def fake_ingestion(source, query, location, limit, max_age, **kwargs):
        calls.append((source, query))
        if source == "computrabajo" and len(calls) % 2 == 0:
            raise RuntimeError("portal caído")
        if query == "analista de operaciones":
            raise TimeoutError("sin respuesta: tiempo de descarga agotado")
        return {"created": 2}

    monkeypatch.setattr("radar.pipeline.run_ingestion", fake_ingestion)
    logs: list[str] = []
    summary = capture.run_capture(log=logs.append, step_timeout=0.3)
    pack = load_pack("industrial_engineering")
    assert summary["steps"] == 5 * len(set(pack.market_queries + pack.queries)) + 8 + 8 + 8
    assert any("analista de operaciones" in item for item in summary["failed"])
    assert any("portal caído" in line for line in logs) and any("sin respuesta" in line for line in logs)
    assert summary["created"] > 0 and len(calls) == summary["steps"]
    assert logs[-2].startswith("SUMMARY:") and "failed" in logs[-2]
    assert any(line.startswith("[backup: sqlite]") for line in logs)  # los pasos de calidad corren siempre


def test_computrabajo_can_be_disabled_by_environment(monkeypatch):
    seen = set()
    monkeypatch.setattr("radar.pipeline.run_ingestion", lambda source, *a, **kw: seen.add(source) or {"created": 0})
    monkeypatch.setenv("RADAR_COMPUTRABAJO_ENABLED", "0")
    capture.run_capture(log=lambda _: None)
    assert seen == {"indeed", "linkedin", "bumeran", "empleos"}


def test_local_maintenance_is_never_abandoned_by_the_step_timeout(monkeypatch):
    """Regresión: repair-data tardó más que el límite, se abandonó y su hilo siguió bloqueando la base."""
    import time as _time

    monkeypatch.setattr("radar.pipeline.run_ingestion", lambda *a, **kw: {"created": 0})
    finished = []

    def slow_repair():
        _time.sleep(0.5)
        finished.append(True)
        return {}

    monkeypatch.setattr("radar.db.repository.repair_data_quality", slow_repair)
    logs: list[str] = []
    summary = capture.run_capture(log=logs.append, step_timeout=0.1, computrabajo=False)
    assert finished == [True] and not any("repair-data" in item for item in summary["failed"])


def test_configured_markets_are_interleaved_and_sent_to_ingestion(monkeypatch):
    from radar.settings import set_json_setting

    seen = []
    def ingest(source, query, location, limit, age, **kw):
        seen.append((query, kw["market_ids"]))
        return {"created": 0}
    monkeypatch.setattr("radar.pipeline.run_ingestion", ingest)
    set_json_setting("capture_market_ids", ["industrial_engineering", "sistemas_software"])
    result = capture.run_capture(computrabajo=False, log=lambda _: None)
    assert seen[0][1] == ["industrial_engineering"]
    assert seen[1][1] == ["sistemas_software"]
    assert result["status"] == "success"
    assert result["source_successes"] == len(seen)


def test_regions_mode_plans_departments_and_national_portals(monkeypatch):
    seen = []
    monkeypatch.setattr(
        "radar.pipeline.run_ingestion",
        lambda source, query, location, limit, age, **kw: seen.append((source, location, query)) or {"created": 0},
    )
    result = capture.run_capture(mode="regions", log=lambda _: None)
    assert result["status"] == "success"
    ct_places = {loc for src, loc, _ in seen if src == "computrabajo"}
    assert {"Arequipa", "Cusco", "Áncash", "Lima-en-Huacho"}.issubset(ct_places)
    assert sum(1 for src, loc, _ in seen if src == "computrabajo" and loc == "Arequipa") == 4
    assert sum(1 for src, loc, _ in seen if src == "computrabajo" and loc == "Tumbes") == 2
    assert any(src == "indeed" and loc == "Perú" for src, loc, _ in seen)
    assert any(src == "bumeran" and loc is None for src, loc, _ in seen)


def test_global_mode_plans_remote_apis_and_pilot_indeed_countries(monkeypatch):
    seen = []
    monkeypatch.setattr(
        "radar.pipeline.run_ingestion",
        lambda source, query, location, limit, age, **kw: seen.append((source, location, query)) or {"created": 0},
    )
    result = capture.run_capture(mode="global", log=lambda _: None)
    assert result["status"] == "success"
    sources = {src for src, _, _ in seen}
    assert {"remotive", "getonboard", "himalayas", "indeed:US:remote", "indeed:MX:remote", "indeed:AR:remote", "indeed:ES:remote"} <= sources


def test_districts_mode_stays_scoped_to_lima_and_callao(monkeypatch):
    seen = []
    monkeypatch.setattr(
        "radar.pipeline.run_ingestion",
        lambda source, query, location, limit, age, **kw: seen.append((source, location, kw.get("district"))) or {"created": 0},
    )
    result = capture.run_capture(mode="districts", log=lambda _: None)
    assert result["status"] == "success"
    assert any(district == "San Isidro" for _, _, district in seen)
    assert any(src == "indeed" and loc == "Lima" for src, loc, _ in seen)
    assert not any(loc is None or loc == "Perú" for _, loc, _ in seen)
