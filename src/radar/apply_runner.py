"""Orchestrates sequential job-application runs via worker-assistant and records attempts."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from radar.db.database import connection
from radar.db.queries import list_favorite_jobs

logger = logging.getLogger(__name__)

NATIVE_HOSTS = {
    "pe.computrabajo.com",
    "candidato.pe.computrabajo.com",
    "www.bumeran.com.pe",
    "bumeran.com.pe",
    "pe.indeed.com",
    "smartapply.indeed.com",
}
EASY_APPLY_HOSTS = {"www.linkedin.com", "linkedin.com"}
EXTERNAL_ATS_HINTS = (
    "successfactors",
    "sapsf.com",
    "sapsf.eu",
    "myworkdayjobs.com",
    "jobs.scotiabank.com",
    "oportunidadesalicorp.com",
    "breezy.hr",
    "greenhouse.io",
    "lever.co",
    "bamboohr.com",
    "workable.com",
    "smartrecruiters.com",
    "airavirtual.com",
    "evaluar.com",
)
VALID_APPLY_TYPES = {"native", "easy_apply", "external_ats", "unknown"}


def classify_apply_type(url: str | None) -> str:
    """Classify a job URL into native, easy_apply, external_ats, or unknown."""
    if not url:
        return "unknown"
    host = (urlsplit(url).hostname or "").lower()
    if not host:
        return "unknown"
    if host in NATIVE_HOSTS:
        return "native"
    if host in EASY_APPLY_HOSTS:
        return "easy_apply"
    if any(hint in host for hint in EXTERNAL_ATS_HINTS):
        return "external_ats"
    return "unknown"


def find_worker_assistant() -> Path | None:
    """Locate the companion worker-assistant executable."""
    configured = os.environ.get("RADAR_APPLY_RUNNER", "").strip()
    candidates = [Path(configured).expanduser()] if configured else []
    candidates.extend([
        Path.home() / "Projects" / "worker-assistant" / "worker-assistant",
        Path(__file__).resolve().parents[3].parent / "worker-assistant" / "worker-assistant",
    ])
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def record_apply_attempt(
    job_id: str,
    status: str,
    *,
    portal: str | None = None,
    apply_type: str | None = None,
    detail: str | None = None,
    filled: list[dict[str, Any]] | None = None,
    pending: list[dict[str, Any]] | None = None,
    screenshot_path: str | None = None,
    target_url: str | None = None,
) -> dict[str, Any]:
    """Persist one application attempt and refine `jobs.apply_type` when learned."""
    resolved_type = apply_type if apply_type in VALID_APPLY_TYPES else None
    if resolved_type is None:
        if status == "external_ats":
            resolved_type = "external_ats"
        else:
            resolved_type = classify_apply_type(target_url)
    with connection() as conn:
        row = conn.execute(
            """INSERT INTO apply_attempts
               (job_id, portal, apply_type, status, detail, filled_json, pending_json, screenshot_path, target_url)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, created_at""",
            (
                job_id,
                portal,
                resolved_type,
                status,
                (detail or "").strip() or None,
                json.dumps(filled or [], ensure_ascii=False),
                json.dumps(pending or [], ensure_ascii=False),
                screenshot_path or None,
                target_url or None,
            ),
        ).fetchone()
        if resolved_type != "unknown":
            conn.execute("UPDATE jobs SET apply_type=%s WHERE id=%s", (resolved_type, job_id))
    return {
        "id": row[0],
        "job_id": job_id,
        "portal": portal,
        "apply_type": resolved_type,
        "status": status,
        "detail": (detail or "").strip() or None,
        "filled": filled or [],
        "pending": pending or [],
        "screenshot_path": screenshot_path or None,
        "target_url": target_url or None,
        "created_at": row[1],
    }


def list_apply_attempts(job_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    """Return recent automated application attempts joined with offer metadata."""
    capped = min(max(int(limit), 1), 100)
    where = "WHERE a.job_id = %s" if job_id else ""
    params: tuple[Any, ...] = (job_id, capped) if job_id else (capped,)
    with connection() as conn:
        rows = conn.execute(
            f"""SELECT a.id, a.job_id, j.title, c.name, a.portal, a.apply_type, a.status,
                       a.detail, a.filled_json, a.pending_json, a.screenshot_path, a.target_url, a.created_at
                FROM apply_attempts a
                JOIN jobs j ON j.id = a.job_id
                LEFT JOIN companies c ON c.id = j.company_id
                {where}
                ORDER BY a.created_at DESC
                LIMIT %s""",
            params,
        ).fetchall()
    items: list[dict[str, Any]] = []
    for r in rows:
        try:
            filled = json.loads(r[8] or "[]")
        except ValueError:
            filled = []
        try:
            pending = json.loads(r[9] or "[]")
        except ValueError:
            pending = []
        items.append({
            "id": r[0],
            "job_id": r[1],
            "title": r[2],
            "company": r[3],
            "portal": r[4],
            "apply_type": r[5],
            "status": r[6],
            "detail": r[7],
            "filled": filled,
            "pending": pending,
            "screenshot_path": r[10],
            "target_url": r[11],
            "created_at": r[12],
        })
    return items


def _resolve_target_jobs(
    job_ids: list[str] | None,
    portal: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    rows = list_favorite_jobs(max_age_days=None)
    if job_ids is not None:
        by_id = {job['id']: job for job in rows}
        rows = [by_id[jid] for jid in dict.fromkeys(job_ids) if jid in by_id]
    ready: list[dict[str, Any]] = []
    for job in rows:
        if job.get("user_application") or job.get("application_status") in ("closed", "expired"):
            continue
        if job.get("apply_type") == "external_ats":
            continue
        url = str(job.get("url") or "")
        if classify_apply_type(url) not in ("native", "easy_apply"):
            continue
        host = (urlsplit(url).hostname or "").lower()
        detected = (
            "computrabajo" if "computrabajo.com" in host
            else "bumeran" if "bumeran.com.pe" in host
            else "indeed" if "indeed.com" in host
            else "linkedin" if "linkedin.com" in host
            else None
        )
        if not detected:
            continue
        if portal and detected != portal:
            continue
        ready.append(job)
        if len(ready) >= limit:
            break
    return ready


class ApplyRunManager:
    """Single-worker sequential runner so two browser sessions never hit the same portal in parallel."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state: dict[str, Any] = {
            "running": False,
            "started_at": None,
            "finished_at": None,
            "total": 0,
            "completed": 0,
            "current_job_id": None,
            "current_title": None,
            "submit": False,
            "counts": {},
            "results": [],
            "error": None,
        }

    def get_status(self) -> dict[str, Any]:
        runner = find_worker_assistant()
        with self._lock:
            snap = dict(self._state)
            snap["counts"] = dict(self._state["counts"])
            snap["results"] = list(self._state["results"])
        snap["runner_available"] = runner is not None
        snap["runner_path"] = str(runner) if runner else None
        return snap

    def start_run(
        self,
        *,
        job_ids: list[str] | None = None,
        portal: str | None = None,
        limit: int = 5,
        submit: bool = False,
        auto_answer: bool = True,
        model: str = "deepseek-flash",
        thinking: str = "low",
        delay_seconds: float = 6.0,
    ) -> dict[str, Any]:
        if submit and not job_ids:
            raise ValueError("Confirma los IDs exactos antes de enviar.")
        capped = min(max(int(limit), 1), 30)
        targets = _resolve_target_jobs(job_ids, portal, capped)
        if not submit:
            return {
                "running": False, "submit": False, "runner_available": find_worker_assistant() is not None,
                "total": len(targets), "completed": 0, "counts": {},
                "results": [{"job_id": job["id"], "title": job.get("title"), "company": job.get("company"),
                             "status": "dry_run_ready", "url": job.get("url")} for job in targets],
            }
        if [job["id"] for job in targets] != job_ids:
            raise ValueError("El lote cambió o hay IDs duplicados o no disponibles. Vuelve a revisarlo.")
        runner = find_worker_assistant()
        if runner is None:
            raise FileNotFoundError("worker-assistant no encontrado (configura RADAR_APPLY_RUNNER)")
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Ya hay una corrida de auto-postulación en curso")
            now_iso = datetime.now(UTC).isoformat()
            self._state = {
                "running": bool(targets),
                "started_at": now_iso,
                "finished_at": None if targets else now_iso,
                "total": len(targets),
                "completed": 0,
                "current_job_id": targets[0]["id"] if targets else None,
                "current_title": targets[0].get("title") if targets else None,
                "submit": submit,
                "counts": {},
                "results": [],
                "error": None,
            }
        if targets:
            thread = threading.Thread(
                target=self._worker,
                args=(runner, targets, submit, auto_answer, model, thinking, max(0.0, float(delay_seconds))),
                daemon=True,
                name="radar-apply-runner",
            )
            thread.start()
        return self.get_status()

    def _run_one(
        self,
        runner: Path,
        job: dict[str, Any],
        *,
        submit: bool,
        auto_answer: bool,
        model: str,
        thinking: str,
    ) -> dict[str, Any]:
        cmd = [str(runner), "apply", job["id"], "--model", model, "--thinking", thinking]
        if auto_answer:
            cmd.append("--auto-answer")
        if submit:
            cmd.extend(["--submit", "--track"])
        env = os.environ.copy()
        env["RADAR_SKIP_BRIDGE_ATTEMPT_LOG"] = "1"
        proc = subprocess.run(cmd, text=True, capture_output=True, check=False, timeout=240, env=env)
        if proc.returncode != 0 and not proc.stdout.strip():
            return {
                "id": job["id"],
                "title": job.get("title"),
                "company": job.get("company"),
                "url": job.get("url"),
                "status": "error",
                "detail": (proc.stderr or f"exit {proc.returncode}").strip()[:400],
            }
        try:
            payload = json.loads(proc.stdout)
        except ValueError:
            return {
                "id": job["id"],
                "title": job.get("title"),
                "company": job.get("company"),
                "url": job.get("url"),
                "status": "error",
                "detail": (proc.stderr or proc.stdout or "Respuesta inválida del runner").strip()[:400],
            }
        payload.setdefault("id", job["id"])
        payload.setdefault("title", job.get("title"))
        payload.setdefault("company", job.get("company"))
        return payload

    def _worker(
        self,
        runner: Path,
        targets: list[dict[str, Any]],
        submit: bool,
        auto_answer: bool,
        model: str,
        thinking: str,
        delay_seconds: float,
    ) -> None:
        counts: Counter[str] = Counter()
        try:
            for idx, job in enumerate(targets):
                with self._lock:
                    self._state["current_job_id"] = job["id"]
                    self._state["current_title"] = job.get("title")
                try:
                    res = self._run_one(
                        runner,
                        job,
                        submit=submit,
                        auto_answer=auto_answer,
                        model=model,
                        thinking=thinking,
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    res = {
                        "id": job["id"],
                        "title": job.get("title"),
                        "company": job.get("company"),
                        "url": job.get("url"),
                        "status": "error",
                        "detail": str(exc)[:400],
                    }
                status = str(res.get("status") or "error")
                counts[status] += 1
                try:
                    record_apply_attempt(
                        job["id"],
                        status,
                        portal=res.get("portal"),
                        detail=res.get("detail"),
                        filled=res.get("filled"),
                        pending=res.get("pending"),
                        screenshot_path=res.get("screenshot"),
                        target_url=res.get("url") or job.get("url"),
                    )
                except Exception:
                    logger.warning("No se pudo registrar apply_attempt para %s", job["id"], exc_info=True)
                with self._lock:
                    self._state["completed"] = idx + 1
                    self._state["counts"] = dict(counts)
                    self._state["results"].append({
                        "job_id": job["id"],
                        "title": job.get("title"),
                        "company": job.get("company"),
                        "portal": res.get("portal"),
                        "status": status,
                        "detail": res.get("detail"),
                        "url": res.get("url") or job.get("url"),
                        "pending_count": len(res.get("pending") or []),
                    })
                if status == "needs_login":
                    break
                if idx + 1 < len(targets) and delay_seconds > 0:
                    time.sleep(delay_seconds)
        finally:
            with self._lock:
                self._state["running"] = False
                self._state["current_job_id"] = None
                self._state["current_title"] = None
                self._state["finished_at"] = datetime.now(UTC).isoformat()


apply_manager = ApplyRunManager()
