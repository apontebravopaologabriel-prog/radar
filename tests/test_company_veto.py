"""Tests for personal company veto: excludes inbox/favorites without altering market analysis."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from radar.api import app
from radar.db.queries import list_favorite_jobs, list_jobs, set_job_favorite
from radar.db.repository import ingest_jobs
from radar.domain.models import RawJob

client = TestClient(app)


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_DB_PATH", str(tmp_path / "veto.db"))
    now = datetime.now(UTC)
    ingest_jobs(
        [
            RawJob(source="Computrabajo", title="Analista de Procesos", company="Mala Empresa S.A.C.", url="https://example.com/1", location="Lima", description="Mejora continua y procesos", published_at=now),
            RawJob(source="Computrabajo", title="Ingeniero de Procesos", company="MALA EMPRESA", url="https://example.com/2", location="Lima", description="Mejora continua y operaciones", published_at=now),
            RawJob(source="Computrabajo", title="Analista de Operaciones", company="Buena Empresa S.A.", url="https://example.com/3", location="Lima", description="Operaciones y logística", published_at=now),
        ],
        query="analista procesos",
    )
    return tmp_path / "veto.db"


def test_company_veto_filters_inbox_and_favorites_but_keeps_market_sample(isolated_db):
    all_jobs = list_jobs(limit=50, market_id="industrial_engineering")
    assert len(all_jobs) == 3
    for job in all_jobs:
        set_job_favorite(job["id"])

    assert client.post("/api/me/excluded-companies", json={"name": "Confidencial"}).status_code == 422

    res = client.post("/api/me/excluded-companies", json={"name": "Mala Empresa S.A.C.", "reason": "Malas reseñas"})
    assert res.status_code == 200
    entry = res.json()
    assert entry["name"] == "Mala Empresa S.A.C."
    assert entry["reason"] == "Malas reseñas"

    # Both legal-suffix variants are excluded from personal inbox and favorites.
    inbox = list_jobs(limit=50, market_id="industrial_engineering")
    assert [j["company"] for j in inbox] == ["Buena Empresa S.A."]
    favs = list_favorite_jobs()
    assert [j["company"] for j in favs] == ["Buena Empresa S.A."]

    # Market analysis sample remains untouched.
    sample = list_jobs(limit=50, market_id="industrial_engineering", market_sample=True)
    assert len(sample) == 3

    # Removing the veto restores visibility.
    listed = client.get("/api/me/excluded-companies").json()
    assert len(listed) == 1 and listed[0]["key"] == entry["key"]
    assert client.delete(f"/api/me/excluded-companies/{entry['key']}").status_code == 200
    assert client.delete(f"/api/me/excluded-companies/{entry['key']}").status_code == 404
    assert len(list_jobs(limit=50, market_id="industrial_engineering")) == 3
    assert len(list_favorite_jobs()) == 3
