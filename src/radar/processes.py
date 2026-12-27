"""Optional follow-up for opportunities that have received a human response."""
from __future__ import annotations

import asyncio
import re
import sqlite3
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from radar.db.database import connection, readonly_connection
from radar.db.queries import APPLICATION_ARCHIVED_AT
from radar.db.repository import record_application
from radar.freshness import visible_date_bounds
from radar.normalize import normalize_text

ActiveStage = Literal["contact", "assessment", "interview", "offer"]
Stage = Literal[ActiveStage, "closed"]


class ProcessInput(BaseModel):
    company: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=500)
    job_id: str | None = None
    url: str | None = Field(default=None, max_length=2000)
    stage: Stage = "contact"
    next_step: str | None = Field(default=None, max_length=500)
    due_date: date | None = None
    due_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    meeting_mode: str | None = Field(default=None, max_length=150)
    recruiter: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("company", "title")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("El campo no puede estar vacío")
        return value.strip()

    @field_validator("url")
    @classmethod
    def safe_url(cls, value: str | None) -> str | None:
        from urllib.parse import urlsplit
        if not value:
            return None
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Usa un enlace http o https")
        return value


class ProcessItem(ProcessInput):
    id: str
    source_application_id: str | None = None
    offer_url: str | None = None
    created_at: str
    updated_at: str
    archived_at: str | None = None
    rejected_at: str | None = None


class ProcessList(BaseModel):
    processes: list[ProcessItem]


router = APIRouter(prefix="/api/processes", tags=["processes"])


_OFFER_URL = "(SELECT source_url FROM job_sources WHERE job_id=p.job_id ORDER BY last_seen_at DESC LIMIT 1)"
_ORDER = "ORDER BY NULLIF(p.due_date, '') IS NULL, p.due_date, p.due_time IS NULL, p.due_time, p.updated_at DESC, p.id"


def _read(conn, process_id: str) -> dict:
    cursor = conn.execute(f"SELECT p.*, {_OFFER_URL} AS offer_url FROM processes p WHERE p.id=%s", (process_id,))
    row = cursor.fetchone()
    if not row:
        raise HTTPException(404, "Proceso no encontrado")
    return dict(zip([c[0] for c in cursor.description], row, strict=True))


@router.get("", response_model=ProcessList)
def list_processes() -> dict:
    with connection() as conn:
        cursor = conn.execute(f"SELECT p.*, {_OFFER_URL} AS offer_url FROM processes p {_ORDER}")
        names = [c[0] for c in cursor.description]
        return {"processes": [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]}


@router.get("/events", response_class=StreamingResponse)
def tracking_events() -> StreamingResponse:
    # Initialize/migrate off the event loop before opening a short-read WAL observer.
    with connection():
        pass

    async def events():
        with readonly_connection() as conn:
            conn.execute("PRAGMA busy_timeout=0")
            previous = None
            idle = 0
            while True:
                revision = conn.execute("SELECT revision FROM tracking_revision WHERE id=1").fetchone()[0]
                current = (revision, visible_date_bounds(1)[0])
                if current != previous:
                    previous = current
                    idle = 0
                    yield f"data: {revision}\n\n"
                elif idle >= 60:
                    idle = 0
                    yield ": keep-alive\n\n"
                await asyncio.sleep(0.25)
                idle += 1

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


def active_processes(limit: int, offset: int) -> list[dict]:
    """Do not expose private meeting links, recruiter data or notes to list tools."""
    with connection() as conn:
        cursor = conn.execute(f"""SELECT p.id, p.job_id, p.company, p.title, {_OFFER_URL} AS url,
                p.stage, p.next_step, p.due_date, p.due_time, p.meeting_mode
            FROM processes p LEFT JOIN applications a ON a.job_id=p.job_id
            WHERE p.stage<>'closed' AND p.archived_at IS NULL AND a.personal_archived_at IS NULL
              AND (a.status IS NULL OR a.status NOT IN ('applied','ignored','rejected'))
            {_ORDER} LIMIT %s OFFSET %s""", (limit, offset))
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


class ArchiveEntry(BaseModel):
    id: str
    job_id: str | None
    company: str | None
    title: str
    url: str | None
    notes: str | None
    archived_at: str
    rejected_at: str | None


class ArchivePage(BaseModel):
    entries: list[ArchiveEntry]
    has_more: bool


@router.get("/archive", response_model=ArchivePage)
def archive_history(q: str = Query("", max_length=300), page: int = Query(1, ge=1, le=1_000_000)) -> dict:
    size = 20
    with connection() as conn:
        conn.create_function("tracking_search", 1, normalize_text, deterministic=True)
        cursor = conn.execute(f"""
            WITH archived AS (
                SELECT 'p:' || p.id AS id, p.job_id, p.company, p.title, p.url, p.notes,
                    COALESCE(p.archived_at, {APPLICATION_ARCHIVED_AT}, p.updated_at) AS archived_at,
                    COALESCE(p.rejected_at, CASE WHEN a.status='rejected' THEN a.rejected_at END) AS rejected_at
                FROM processes p LEFT JOIN applications a ON a.job_id=p.job_id
                WHERE p.stage='closed' OR p.archived_at IS NOT NULL OR a.status IN ('rejected', 'ignored')
                   OR (a.personal_archived_at IS NOT NULL AND a.status<>'applied')
                UNION ALL
                SELECT 'a:' || a.id, a.job_id, c.name, j.title,
                    (SELECT source_url FROM job_sources WHERE job_id=j.id ORDER BY last_seen_at DESC LIMIT 1),
                    a.notes, {APPLICATION_ARCHIVED_AT}, CASE WHEN a.status='rejected' THEN a.rejected_at END
                FROM applications a JOIN jobs j ON j.id=a.job_id
                LEFT JOIN companies c ON c.id=j.company_id
                WHERE (a.personal_archived_at IS NOT NULL OR a.status='rejected' OR (a.status='ignored' AND a.applied_at IS NOT NULL))
                    AND NOT EXISTS (SELECT 1 FROM processes p WHERE p.job_id=a.job_id
                        AND (a.status<>'applied' OR p.stage='closed' OR p.archived_at IS NOT NULL))
            )
            SELECT * FROM archived
            WHERE instr(tracking_search(title || ' ' || COALESCE(company, '')), %s) > 0
            ORDER BY julianday(archived_at) DESC, id LIMIT %s OFFSET %s
        """, (normalize_text(q), size + 1, (page - 1) * size))
        names = [column[0] for column in cursor.description]
        rows = cursor.fetchall()
    return {"entries": [dict(zip(names, row, strict=True)) for row in rows[:size]], "has_more": len(rows) > size}


class ProcessArchive(BaseModel):
    archived: bool
    rejected: bool = False


@router.patch("/{process_id}/archive", response_model=ProcessArchive)
def archive_process(process_id: str, payload: ProcessArchive) -> ProcessArchive:
    if payload.rejected and not payload.archived:
        raise HTTPException(422, "Un rechazo se registra en el archivo")
    with connection() as conn:
        changed = conn.execute(
            """UPDATE processes SET archived_at=CASE WHEN %s THEN COALESCE(archived_at,now()) END,
                   rejected_at=CASE WHEN %s THEN COALESCE(rejected_at,now()) WHEN %s THEN rejected_at END
               WHERE id=%s AND stage<>'closed' AND (NOT %s OR job_id IS NULL)""",
            (payload.archived, payload.rejected, payload.archived, process_id, payload.rejected),
        ).rowcount
    if not changed:
        raise HTTPException(404, "No hay un proceso activo con ese identificador")
    return payload


_APPLICATION_STATUS = {
    "contact": "responded",
    "assessment": "responded",
    "interview": "interview",
    "offer": "offer",
    "closed": "rejected",
}


def _targets(conn, target: str, *, exact: bool) -> list[dict]:
    """Each tracked job occurs once. Match both edited process and original offer names."""
    target = target.strip()
    if not target or len(target) > 500:
        raise ValueError("Indica un puesto, empresa o ID de hasta 500 caracteres.")
    process_filter = "(p.id=%s OR p.job_id=%s)"
    app_filter = "a.job_id=%s"
    args = (target, target, target)
    if not exact:
        tokens = re.findall(r"\w+", normalize_text(target))
        if not tokens:
            return []

        def matches(*fields):
            text = normalize_text(" ".join(field for field in fields if field))
            return all(token in text for token in tokens)

        conn.create_function("matches_tracking", -1, matches, deterministic=True)
        process_filter = "matches_tracking(p.company,p.title,c.name,j.title)"
        app_filter = "matches_tracking(c.name,j.title)"
        args = ()
    cursor = conn.execute(f"""
        SELECT p.id, p.job_id, p.title, p.company, CASE WHEN a.status='applied' THEN 'applied' ELSE p.stage END AS stage
        FROM processes p LEFT JOIN applications a ON a.job_id=p.job_id
        LEFT JOIN jobs j ON j.id=p.job_id LEFT JOIN companies c ON c.id=j.company_id
        WHERE {process_filter} AND p.archived_at IS NULL AND p.stage<>'closed'
          AND a.personal_archived_at IS NULL AND (a.status IS NULL OR a.status NOT IN ('ignored','rejected'))
        UNION ALL
        SELECT NULL, a.job_id, j.title, COALESCE(NULLIF(c.name,''),'Empresa no indicada'), 'applied'
        FROM applications a JOIN jobs j ON j.id=a.job_id LEFT JOIN companies c ON c.id=j.company_id
        WHERE {app_filter} AND a.status='applied' AND a.personal_archived_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM processes WHERE job_id=a.job_id)
        LIMIT 8""", args)
    return [dict(zip(("id", "job_id", "title", "company", "stage"), row, strict=True)) for row in cursor]


def change_process(target: str, stage: ActiveStage | None, *, exact: bool = False, **details) -> dict:
    """Resolve and patch under the same lock. Omitted fields survive stage changes."""
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if exact:
            previous_revision = conn.execute("SELECT revision FROM tracking_revision").fetchone()[0]
        matches = _targets(conn, target, exact=True)
        if not matches and not exact:
            matches = _targets(conn, target, exact=False)
        if len(matches) != 1:
            return {"updated": 0, "ambiguous": len(matches) > 1, "matches": matches}
        item = matches[0]
        if not stage and item["stage"] == "applied":
            raise ValueError("Elige la etapa para pasar la postulación a seguimiento.")
        old = _read(conn, item["id"]) if item["id"] else item
        changes = {key: value.strip() for key, value in details.items() if value and value.strip()}
        if not changes and not stage:
            raise ValueError("Indica una etapa o algún detalle.")
        if changes.get("notes") and old.get("notes"):
            changes["notes"] = f"{old['notes']}\n{changes['notes']}"
        payload = ProcessInput.model_validate({**old, **changes, "stage": stage or old["stage"]})
        values = payload.model_dump(mode="json")
        job_id = payload.job_id
        application_id = None
        if job_id and item["stage"] != payload.stage:
            application_id = record_application(conn, job_id, _APPLICATION_STATUS[payload.stage])
        if item["id"]:
            changed = {key: value for key, value in values.items() if old[key] != value}
            if changed:
                conn.execute(f"UPDATE processes SET {','.join(f'{key}=%s' for key in changed)}, updated_at=now() WHERE id=%s",
                             [*changed.values(), item["id"]])
        else:
            item["id"] = conn.execute(
                f"INSERT INTO processes ({','.join(values)},source_application_id) "
                f"VALUES ({','.join(['%s'] * len(values))},%s) RETURNING id", [*values.values(), application_id],
            ).fetchone()[0]
        result = {**item, "updated": 1, "stage": payload.stage, "due_date": values["due_date"],
                  "due_time": payload.due_time, "changed_fields": list(changes)}
        if exact:
            # The desktop can skip its own stream echo only if no external write intervened.
            revision, updated_at = conn.execute(
                "SELECT revision, updated_at FROM tracking_revision CROSS JOIN processes WHERE processes.id=%s",
                (item["id"],),
            ).fetchone()
            result.update(previous_revision=previous_revision, revision=revision, updated_at=updated_at)
        return result


class StageChange(BaseModel):
    stage: ActiveStage


@router.patch("/{target}/stage")
def move_process(target: str, payload: StageChange) -> dict:
    result = change_process(target, payload.stage, exact=True)
    if not result["updated"]:
        raise HTTPException(409, "La postulación o el proceso ya no está activo.")
    return result


@router.post("", response_model=ProcessItem, status_code=201)
def create_process(payload: ProcessInput, sync_application: bool = False) -> dict:
    values = payload.model_dump(mode="json")
    with connection() as conn:
        try:
            cursor = conn.execute(
                f"INSERT INTO processes ({','.join(values)},archived_at) "
                f"VALUES ({','.join(['%s'] * len(values))}, CASE WHEN %s='closed' THEN now() END) RETURNING id",
                [*values.values(), payload.stage],
            )
            process_id = cursor.fetchone()[0]
        except sqlite3.IntegrityError as exc:
            if payload.job_id and not conn.execute("SELECT 1 FROM jobs WHERE id=%s", (payload.job_id,)).fetchone():
                raise HTTPException(404, "Oferta no encontrada") from exc
            raise HTTPException(409, "Esta oferta ya tiene un proceso; ábrelo desde Procesos") from exc
        if sync_application and payload.job_id:
            record_application(conn, payload.job_id, _APPLICATION_STATUS[payload.stage])
        return _read(conn, process_id)


@router.put("/{process_id}", response_model=ProcessItem)
def update_process(process_id: str, payload: ProcessInput, sync_application: bool = False,
                   expected_updated_at: str | None = None) -> dict:
    values = payload.model_dump(mode="json")
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = _read(conn, process_id)
        if expected_updated_at and (old["updated_at"] != expected_updated_at or old["archived_at"]):
            raise HTTPException(409, "El proceso cambió. Cancela la edición y revisa los datos antes de guardar.")
        if values["job_id"] != old["job_id"]:
            raise HTTPException(422, "La oferta vinculada no se puede cambiar")
        conn.execute(
            f"UPDATE processes SET {','.join(f'{key}=%s' for key in values)}, updated_at=now(), "
            "archived_at=CASE WHEN %s='closed' THEN "
            "COALESCE(archived_at, CASE WHEN stage='closed' THEN updated_at ELSE now() END) "
            "WHEN stage<>'closed' THEN archived_at END WHERE id=%s",
            [*values.values(), payload.stage, process_id],
        )
        if sync_application and payload.job_id:
            record_application(conn, payload.job_id, _APPLICATION_STATUS[payload.stage])
        return _read(conn, process_id)
