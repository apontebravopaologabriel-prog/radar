from datetime import UTC, datetime, timedelta

import pytest

from radar import scheduler, system
from radar.settings import get_setting, set_setting


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_DB_PATH", str(tmp_path / "radar.db"))
    monkeypatch.setenv("RADAR_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(scheduler, "systemd_timer_installed", lambda: False)
    monkeypatch.setattr(scheduler, "_running", False)


NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)


def test_due_when_never_captured_overdue_or_off():
    assert scheduler.is_due(NOW)  # nunca capturó: toca ya
    set_setting("refresh_last_at", (NOW - timedelta(days=3)).isoformat())
    assert not scheduler.is_due(NOW)
    set_setting("refresh_last_at", (NOW - timedelta(days=7, minutes=1)).isoformat())
    assert scheduler.is_due(NOW)
    set_setting("refresh_every_days", "0")
    assert not scheduler.is_due(NOW) and scheduler.next_run(NOW) is None


def test_schedule_is_managed_without_systemd(monkeypatch):
    out = system.set_schedule(3)
    assert out["changed"] == "cada 3 día(s)" and out["backend"] == "internal" and out["every"] == "3d"
    assert get_setting("refresh_every_days") == "3"
    assert system.set_schedule(0)["every"] is None
    with pytest.raises(ValueError):
        system.set_schedule(45)
    assert system.schedule_status()["available"] is True


def test_schedule_api_persists_only_valid_intervals(monkeypatch):
    from fastapi.testclient import TestClient

    from radar.api import app

    monkeypatch.setenv("RADAR_INTERNAL_SCHEDULER", "0")
    path = "/api/refresh/schedule"
    with TestClient(app) as client:
        assert client.get(path).json()["days"] == 7
        for days in (1, 30, 0):
            assert client.put(path, json={"days": days}).json()["days"] == days
            assert client.get(path).json()["days"] == days
        for invalid in (-1, 31, True, 1.5, "0"):
            assert client.put(path, json={"days": invalid}).status_code == 422
        assert client.get(path).json()["next_run"] is None
        assert get_setting("refresh_every_days") == "0"


def test_schedule_api_does_not_mistake_disabled_timer_for_active(tmp_path, monkeypatch):
    from subprocess import CompletedProcess

    from fastapi.testclient import TestClient

    from radar.api import app

    timer = tmp_path / "radar-refresh.timer"
    timer.write_text("[Timer]\nOnUnitActiveSec=2d\n")
    monkeypatch.setattr(scheduler, "systemd_timer_installed", lambda: True)
    monkeypatch.setattr(system, "timer_path", lambda: timer)
    monkeypatch.setattr(system.shutil, "which", lambda name: "systemctl")
    monkeypatch.setattr(system, "_systemctl", lambda *args: CompletedProcess(args, 3, stdout="inactive"))
    path = "/api/refresh/schedule"
    with TestClient(app) as client:
        status = client.get(path).json()
        assert status["backend"] == "systemd" and status["days"] == 0 and status["next_run"] is None
        assert client.put(path, json={"days": 0}).status_code == 503
        monkeypatch.setattr(system, "_systemctl", lambda *args: CompletedProcess(args, 0, stdout="active"))
        assert client.get(path).json()["days"] == 2
        assert client.put(path, json={"days": 3}).json()["days"] == 3


def test_tick_runs_one_capture_at_a_time_and_records_the_time(monkeypatch):
    done = []
    def successful_capture(log=print, **_):
        done.append(1)
        log("ok")
        return {"status": "success"}
    monkeypatch.setattr("radar.capture.run_capture", successful_capture)
    started = []
    real = scheduler.threading.Thread

    class Inline:  # ejecuta el hilo en línea para que la prueba sea determinista
        def __init__(self, target, **kwargs):
            self.target = target

        def start(self):
            started.append(1)
            self.target()

    monkeypatch.setattr(scheduler.threading, "Thread", Inline)
    assert scheduler.tick(NOW) is True and done == [1] and get_setting("refresh_last_at")
    assert not scheduler.tick(datetime.now(UTC)) and done == [1]  # recién capturó: no toca
    scheduler._running = True
    set_setting("refresh_last_at", (NOW - timedelta(days=30)).isoformat())
    assert scheduler.tick(NOW) is False  # ya hay una en curso
    scheduler.threading.Thread = real
    assert (scheduler.state_dir() / "refresh.log").read_text(encoding="utf-8").strip() == "ok"


def test_internal_scheduler_does_not_start_when_systemd_timer_exists(monkeypatch):
    monkeypatch.setattr(scheduler, "systemd_timer_installed", lambda: True)
    assert scheduler.should_start() is False
    monkeypatch.setattr(scheduler, "systemd_timer_installed", lambda: False)
    monkeypatch.setenv("RADAR_INTERNAL_SCHEDULER", "0")
    assert scheduler.should_start() is False


@pytest.mark.parametrize("outcome", ["failed", "exception"])
def test_failed_capture_preserves_last_success_and_has_retry_backoff(monkeypatch, outcome):
    previous = (datetime.now(UTC)-timedelta(days=10)).isoformat()
    set_setting("refresh_last_at", previous)
    def run(**kwargs):
        if outcome == "exception":
            raise RuntimeError("portal failed")
        return {"status": outcome}
    monkeypatch.setattr("radar.capture.run_capture", run)
    scheduler._capture()
    assert get_setting("refresh_last_at") == previous
    assert get_setting("refresh_last_status") == ("failed" if outcome == "exception" else outcome)
    assert get_setting("refresh_last_attempt_at")
    assert not scheduler.is_due(datetime.now(UTC))
    assert scheduler.is_due(datetime.now(UTC)+timedelta(minutes=16))
    assert scheduler._running is False


def test_scheduled_capture_reports_progress_through_refresh_status(monkeypatch):
    from radar import refresh

    observed = []

    def fake_capture(log=print, progress=None, **_):
        observed.append(refresh.refresh_status()["running"])
        if progress:
            progress({"event": "started", "total": 2, "market_ids": ["industrial_engineering"]})
            progress({"event": "step", "current": "computrabajo · analista", "created": 3})
            observed.append((refresh.refresh_status()["done"], refresh.refresh_status()["created"]))
            progress({"event": "finished", "status": "success", "source_counts": {}})
        return {"status": "success"}

    monkeypatch.setattr("radar.capture.run_capture", fake_capture)
    scheduler._capture()
    assert observed == [True, (1, 3)]
    final = refresh.refresh_status()
    assert final["running"] is False and final["mode"] == "scheduled" and final["created"] == 3
