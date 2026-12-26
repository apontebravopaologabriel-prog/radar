"""Tests for Radar apply automation orchestration (`/api/apply*`, `apply_attempts`, `apply_type`)."""

from __future__ import annotations

import sys
import time
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from radar.api import app
from radar.apply_runner import (
    apply_manager,
    classify_apply_type,
    list_apply_attempts,
    record_apply_attempt,
)
from radar.db.database import connection
from radar.db.queries import set_job_favorite
from radar.db.repository import ingest_jobs
from radar.domain.models import RawJob


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_DB_PATH", str(tmp_path / "radar.db"))
    monkeypatch.setenv("RADAR_ACCESS_TOKEN", "")
    yield


def test_classify_apply_type():
    assert classify_apply_type("https://pe.computrabajo.com/ofertas-de-trabajo/x") == "native"
    assert classify_apply_type("https://www.bumeran.com.pe/empleos/x.html") == "native"
    assert classify_apply_type("https://pe.indeed.com/viewjob?jk=123") == "native"
    assert classify_apply_type("https://www.linkedin.com/jobs/view/123") == "easy_apply"
    assert classify_apply_type("https://jobs.scotiabank.com/job/Lima/1") == "external_ats"
    assert classify_apply_type("https://oportunidadesalicorp.com/job/Lima/1") == "external_ats"
    assert classify_apply_type("https://example.org/careers") == "unknown"


def test_record_and_list_apply_attempts_updates_job_apply_type():
    ingest_jobs([
        RawJob("JobSpy/Indeed", "Analista", "Scotiabank", "https://pe.indeed.com/viewjob?jk=abc",
               external_id="abc", location="Lima", description="x", published_at=datetime.now(UTC)),
    ])
    with connection() as conn:
        job_id, initial_type = conn.execute("SELECT id, apply_type FROM jobs WHERE title='Analista'").fetchone()
    assert initial_type == "native"

    rec = record_apply_attempt(
        job_id,
        "external_ats",
        portal="indeed",
        detail="Redirige a SuccessFactors",
        target_url="https://jobs.scotiabank.com/job/Lima/1",
    )
    assert rec["apply_type"] == "external_ats"
    with connection() as conn:
        updated_type = conn.execute("SELECT apply_type FROM jobs WHERE id=%s", (job_id,)).fetchone()[0]
    assert updated_type == "external_ats"

    attempts = list_apply_attempts(job_id=job_id)
    assert len(attempts) == 1
    assert attempts[0]["status"] == "external_ats"
    assert attempts[0]["company"] == "Scotiabank"


def test_apply_api_endpoints_and_background_run(tmp_path, monkeypatch):
    ingest_jobs([
        RawJob("Bumeran", "Analista Compras", "Tambo", "https://www.bumeran.com.pe/empleos/tambo-1.html",
               external_id="t1", location="Lima", description="x", published_at=datetime.now(UTC)),
    ])
    with connection() as conn:
        job_id = conn.execute("SELECT id FROM jobs WHERE title='Analista Compras'").fetchone()[0]
    set_job_favorite(job_id)

    # Create a tiny cross-platform stub runner script
    stub = tmp_path / "worker-assistant"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "jid = sys.argv[2]\n"
        "print(json.dumps({'id': jid, 'portal': 'bumeran', 'status': 'submitted', "
        "'url': 'https://www.bumeran.com.pe/empleos/tambo-1.html', "
        "'filled': [{'index': 0, 'question': 'Sueldo', 'answer': '2000'}]}))\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv("RADAR_APPLY_RUNNER", str(stub))

    client = TestClient(app)
    status0 = client.get("/api/apply/status")
    assert status0.status_code == 200
    assert status0.json()["runner_available"] is True

    preview = client.post("/api/apply/run", json={"portal": "bumeran"}).json()
    assert not preview["running"] and not preview["submit"]
    assert [r["job_id"] for r in preview["results"]] == [job_id]
    for ids in (None, [], [job_id, "missing"], [job_id, job_id]):
        assert client.post("/api/apply/run", json={"submit": True, "job_ids": ids}).status_code == 422
    assert not client.get("/api/apply/attempts").json()["attempts"]
    resp = client.post("/api/apply/run", json={"job_ids": [job_id], "portal": "bumeran", "limit": 2, "submit": True})
    assert resp.status_code == 200
    assert resp.json()["total"] == 1

    # Wait up to 5s for the tiny stub thread to finish
    for _ in range(50):
        st = apply_manager.get_status()
        if not st["running"]:
            break
        time.sleep(0.1)

    st = client.get("/api/apply/status").json()
    assert st["running"] is False
    assert st["completed"] == 1
    assert st["counts"].get("submitted") == 1

    attempts = client.get("/api/apply/attempts").json()["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["status"] == "submitted"
    assert attempts[0]["filled"] == [{"index": 0, "question": "Sueldo", "answer": "2000"}]

    # Direct POST /api/apply/attempts (used by CLI bridge)
    posted = client.post("/api/apply/attempts", json={
        "job_id": job_id,
        "status": "needs_review",
        "portal": "bumeran",
        "pending": [{"index": 1, "question": "DNI", "reason": "Dato sensible"}],
    })
    assert posted.status_code == 200
    assert posted.json()["status"] == "needs_review"
    assert len(client.get(f"/api/apply/attempts?job_id={job_id}").json()["attempts"]) == 2


def test_linkedin_apply_type_detection_and_external_ats_skipped():
    from radar.apply_runner import _resolve_target_jobs
    from radar.sources.jobspy import JobSpySource

    assert JobSpySource._linkedin_apply_type('<button data-tracking-control-name="public_jobs_apply-link-onsite"></button>') == "easy_apply"
    assert JobSpySource._linkedin_apply_type('<a data-tracking-control-name="public_jobs_apply-link-offsite"></a>') == "external_ats"
    assert JobSpySource._linkedin_apply_type("<html></html>") is None

    ingest_jobs([
        RawJob(
            "JobSpy/LinkedIn", "Analista Easy", "Empresa A", "https://www.linkedin.com/jobs/view/1001",
            external_id="li-1001", location="Lima", description="x", published_at=datetime.now(UTC),
            raw_payload={"apply_type": "easy_apply"},
        ),
        RawJob(
            "JobSpy/LinkedIn", "Analista Externo", "Empresa B", "https://www.linkedin.com/jobs/view/1002",
            external_id="li-1002", location="Lima", description="x", published_at=datetime.now(UTC),
            raw_payload={"apply_type": "external_ats"},
        ),
    ])
    with connection() as conn:
        rows = conn.execute("SELECT id, title, apply_type FROM jobs ORDER BY title").fetchall()
    by_title = {r[1]: (r[0], r[2]) for r in rows}
    assert by_title["Analista Easy"][1] == "easy_apply"
    assert by_title["Analista Externo"][1] == "external_ats"
    for job_id, _ in by_title.values():
        set_job_favorite(job_id)

    targets = _resolve_target_jobs(None, "linkedin", 10)
    assert [t["title"] for t in targets] == ["Analista Easy"]
