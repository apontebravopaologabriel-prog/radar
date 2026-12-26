"""Endpoints de automatización de postulaciones (`/api/apply*`)."""

from __future__ import annotations

import sqlite3
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from radar.apply_runner import apply_manager, list_apply_attempts, record_apply_attempt

router = APIRouter(prefix="/api")


class ApplyAttemptRecord(BaseModel):
    id: str
    job_id: str
    title: str | None = None
    company: str | None = None
    portal: str | None = None
    apply_type: str
    status: str
    detail: str | None = None
    filled: list[dict[str, Any]] = Field(default_factory=list)
    pending: list[dict[str, Any]] = Field(default_factory=list)
    screenshot_path: str | None = None
    target_url: str | None = None
    created_at: str


class ApplyAttemptsResponse(BaseModel):
    attempts: list[ApplyAttemptRecord]


class ApplyRunResultItem(BaseModel):
    job_id: str
    title: str | None = None
    company: str | None = None
    portal: str | None = None
    status: str
    detail: str | None = None
    url: str | None = None
    pending_count: int = 0


class ApplyRunStatus(BaseModel):
    running: bool
    started_at: str | None = None
    finished_at: str | None = None
    total: int = 0
    completed: int = 0
    current_job_id: str | None = None
    current_title: str | None = None
    submit: bool = False
    counts: dict[str, int] = Field(default_factory=dict)
    results: list[ApplyRunResultItem] = Field(default_factory=list)
    error: str | None = None
    runner_available: bool = False
    runner_path: str | None = None


class ApplyRunRequest(BaseModel):
    job_ids: list[str] | None = None
    portal: Literal["computrabajo", "bumeran", "indeed", "linkedin"] | None = None
    limit: int = Field(default=5, ge=1, le=30)
    submit: bool = False
    auto_answer: bool = True
    model: str = Field(default="deepseek-flash", max_length=80)
    thinking: Literal["off", "minimal", "low", "medium", "high"] = "low"


class ApplyAttemptCreate(BaseModel):
    job_id: str
    status: str = Field(min_length=1, max_length=40)
    portal: str | None = Field(default=None, max_length=40)
    apply_type: Literal["native", "easy_apply", "external_ats", "unknown"] | None = None
    detail: str | None = Field(default=None, max_length=1000)
    filled: list[dict[str, Any]] = Field(default_factory=list)
    pending: list[dict[str, Any]] = Field(default_factory=list)
    screenshot_path: str | None = Field(default=None, max_length=500)
    target_url: str | None = Field(default=None, max_length=2048)


@router.get("/apply/status", response_model=ApplyRunStatus)
def get_apply_status() -> dict[str, Any]:
    return apply_manager.get_status()


@router.get("/apply/attempts", response_model=ApplyAttemptsResponse)
def get_apply_attempts(
    job_id: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    return {"attempts": list_apply_attempts(job_id=job_id, limit=limit)}


@router.post("/apply/attempts", response_model=ApplyAttemptRecord)
def create_apply_attempt(payload: ApplyAttemptCreate) -> dict[str, Any]:
    try:
        return record_apply_attempt(
            payload.job_id,
            payload.status,
            portal=payload.portal,
            apply_type=payload.apply_type,
            detail=payload.detail,
            filled=payload.filled,
            pending=payload.pending,
            screenshot_path=payload.screenshot_path,
            target_url=payload.target_url,
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=404, detail="Oferta no encontrada") from exc


@router.post("/apply/run", response_model=ApplyRunStatus)
def start_apply_run(payload: ApplyRunRequest) -> dict[str, Any]:
    try:
        return apply_manager.start_run(
            job_ids=payload.job_ids,
            portal=payload.portal,
            limit=payload.limit,
            submit=payload.submit,
            auto_answer=payload.auto_answer,
            model=payload.model,
            thinking=payload.thinking,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
