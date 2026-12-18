import pytest


@pytest.fixture
def both_jobspy_sites(monkeypatch):
    """Test full capture plans even in CI without the optional JobSpy package."""
    monkeypatch.setattr('radar.capture.jobspy_sites', lambda: ['indeed', 'linkedin'])


@pytest.fixture(autouse=True)
def _never_touch_real_local_data(tmp_path, monkeypatch):
    """Las pruebas guardan claves en el archivo temporal, nunca en el almacén de credenciales del sistema."""
    monkeypatch.setenv("RADAR_SECRETS_BACKEND", "file")
    monkeypatch.setenv("RADAR_DB_PATH", str(tmp_path / "radar.db"))
    monkeypatch.setenv("RADAR_STATE_DIR", str(tmp_path / "state"))
