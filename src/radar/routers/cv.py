"""Factual CV profile endpoint."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from radar.cv import store as cv_store

router = APIRouter(prefix="/api/cv")


@router.get("/profile")
def cv_profile() -> dict[str, Any]:
    return {"profile": cv_store.load_profile()}
