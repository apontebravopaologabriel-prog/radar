"""Small, reversible offer-inbox actions shared by the UI and agents."""

from __future__ import annotations

import json
import os
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from radar.db.database import connection
from radar.db.queries import record_job_user_status
from radar.db.repository import record_application

InboxAction = Literal["unstar", "hide", "restore", "applied"]
INBOX_LABELS = {"unstar": "Quitar ★", "hide": "Ocultar del mapa", "restore": "Restaurar en el mapa",
                "applied": "Registrar que ya postulaste"}
PROPOSAL_KIND = "external_inbox"


class InboxBatch(BaseModel):
    action: InboxAction
    job_ids: list[str] = Field(min_length=1, max_length=12)


def _offers(conn, batch: InboxBatch) -> list[dict]:
    offers = []
    for job_id in dict.fromkeys(batch.job_ids):
        row = conn.execute(
            """SELECT j.id,j.title,c.name,a.status,COALESCE(u.status,'visible'),a.applied_at,
                      EXISTS(SELECT 1 FROM job_user_favorites f WHERE f.job_id=j.id),
                      EXISTS(SELECT 1 FROM processes p WHERE p.job_id=j.id)
               FROM jobs j LEFT JOIN companies c ON c.id=j.company_id
               LEFT JOIN applications a ON a.job_id=j.id LEFT JOIN job_user_status u ON u.job_id=j.id
               WHERE j.id=%s""", (job_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Una oferta no existe; revisa los IDs del lote.")
        offers.append(dict(zip(("id", "title", "company", "application", "visibility", "applied_at", "starred", "process"),
                               row, strict=True)))
    return offers


def preview_inbox(batch: InboxBatch) -> list[dict]:
    with connection() as conn:
        return _offers(conn, batch)


def _apply(conn, action: InboxAction, offers: list[dict]) -> dict:
    results = []
    for offer in offers:
        job_id = offer["id"]
        changed = True
        if action == "unstar":
            changed = bool(conn.execute("DELETE FROM job_user_favorites WHERE job_id=%s", (job_id,)).rowcount)
        elif action in {"hide", "restore"}:
            status = "hidden" if action == "hide" else "visible"
            changed = offer["visibility"] != status
            if changed:
                record_job_user_status(conn, job_id, status, "not_interested" if action == "hide" else None, None)
        elif offer["process"] or offer["applied_at"] or offer["application"] not in {None, "new", "reviewed", "saved"}:
            changed = False  # An existing submission or process must not be reset to applied.
        else:
            record_application(conn, job_id, "applied")
        results.append({"job_id": job_id, "changed": changed})
    return {"action": action, "updated": sum(item["changed"] for item in results), "results": results}


def apply_inbox(batch: InboxBatch) -> dict:
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _apply(conn, batch.action, _offers(conn, batch))


def propose_inbox(batch: InboxBatch) -> dict:
    proposal_id = str(uuid4())
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        offers = _offers(conn, batch)
        conn.execute("DELETE FROM agent_pending_proposals WHERE name=%s AND datetime(created_at)<datetime('now','-1 hour')",
                     (PROPOSAL_KIND,))
        active = conn.execute("SELECT count(*) FROM agent_pending_proposals WHERE name=%s", (PROPOSAL_KIND,)).fetchone()[0]
        if active >= 20:
            raise ValueError("Hay demasiadas propuestas pendientes; revisa primero las que ya tienes.")
        conn.execute("INSERT INTO agent_pending_proposals(tool_call_id,name,arguments) VALUES (%s,%s,%s)",
                     (proposal_id, PROPOSAL_KIND, json.dumps({"batch": batch.model_dump(), "offers": offers})))
    port = int(os.getenv("RADAR_API_PORT", "8100"))
    return {"approval_url": f"http://127.0.0.1:{port}/radar?inbox_proposal={proposal_id}",
            "action": batch.action, "offers": [{key: row[key] for key in ("id", "title", "company")} for row in offers],
            "expires_in_minutes": 60, "updated": 0}


def _load_proposal(conn, proposal_id: UUID) -> dict:
    row = conn.execute("""SELECT arguments FROM agent_pending_proposals WHERE tool_call_id=%s AND name=%s
                       AND datetime(created_at)>=datetime('now','-1 hour')""", (str(proposal_id), PROPOSAL_KIND)).fetchone()
    if row is None:
        raise HTTPException(404, "La propuesta caducó o ya se resolvió.")
    return json.loads(row[0])


router = APIRouter(prefix="/api/inbox", tags=["inbox"])


@router.post("/action")
def inbox_action(batch: InboxBatch) -> dict:
    try:
        return apply_inbox(batch)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/proposals/{proposal_id}")
def review_proposal(proposal_id: UUID) -> dict:
    with connection() as conn:
        proposal = _load_proposal(conn, proposal_id)
    return {"label": INBOX_LABELS[proposal["batch"]["action"]], "offers": proposal["offers"]}


class Decision(BaseModel):
    approve: bool


@router.post("/proposals/{proposal_id}")
def confirm_proposal(proposal_id: UUID, payload: Decision) -> dict:
    with connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        proposal = _load_proposal(conn, proposal_id)
        if payload.approve:
            batch = InboxBatch.model_validate(proposal["batch"])
            try:
                offers = _offers(conn, batch)
            except ValueError as exc:
                raise HTTPException(409, "La bandeja cambió; pide una nueva propuesta.") from exc
            if offers != proposal["offers"]:
                raise HTTPException(409, "La bandeja cambió; pide una nueva propuesta.")
            result = _apply(conn, batch.action, offers)
        else:
            result = {"cancelled": True, "updated": 0}
        conn.execute("DELETE FROM agent_pending_proposals WHERE tool_call_id=%s AND name=%s", (str(proposal_id), PROPOSAL_KIND))
        return result
