"""Perfil editable desde Ajustes: mismas reglas que la herramienta ``update_profile_fields`` del agente."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from radar.company_registry import exclude_company, list_excluded_companies, unexclude_company
from radar.cv import import_cv as cv_import
from radar.cv import profile as cv_profile
from radar.cv import profile_edit

router = APIRouter(prefix="/api/me")
_PHOTO_FIELD = File(...)


@router.get("")
def my_profile() -> dict[str, Any]:
    return {"profile": profile_edit.get_full()}


@router.patch("")
def patch_my_profile(fields: dict[str, Any]) -> dict[str, Any]:
    """Cambio parcial: solo se tocan los campos enviados. Devuelve el antes/después y un ``undo`` reenviable."""
    try:
        return profile_edit.patch(fields)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/setup")
def setup_state() -> dict:
    return cv_import.status()


@router.put("/setup/draft")
def setup_draft(draft: dict) -> dict:
    try:
        return cv_import.save_draft(draft)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/cv/preview")
async def preview_cv(file: UploadFile = _PHOTO_FIELD, career_id: str = Form("industrial_engineering")) -> dict:
    data = await file.read(cv_import.MAX_BYTES + 1)
    try:
        return await run_in_threadpool(cv_import.preview, data, file.filename or "", career_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/setup/confirm")
def confirm_setup(draft: dict) -> dict:
    try:
        return cv_import.apply(draft)
    except cv_profile.ProfileConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/cv/changes")
def cv_import_changes(draft: dict) -> dict:
    try:
        return cv_import.changes(draft)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/cv")
def factual_cv() -> dict:
    try:
        original = cv_import.original()
        return {**cv_profile.read(), "original_name": original[1] if original else None}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch("/cv")
def edit_factual_cv(payload: dict) -> dict:
    try:
        return cv_profile.save(payload.get("sections"), payload.get("revision", ""))
    except cv_profile.ProfileConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/cv/original")
def original_cv() -> FileResponse:
    found = cv_import.original()
    if found is None:
        raise HTTPException(status_code=404, detail="Adjunta y confirma tu CV para conservar el archivo original.")
    return FileResponse(found[0], filename=found[1], headers={"Cache-Control": "no-store"})


@router.post("/cv/undo-import")
def undo_cv_import(payload: dict) -> dict:
    try:
        return cv_import.undo_import(payload.get("backup"), payload.get("revision", ""))
    except cv_profile.ProfileConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ExcludedCompanyCreate(BaseModel):
    name: str
    reason: str | None = None


class ExcludedCompany(BaseModel):
    key: str
    name: str
    ruc: str | None = None
    reason: str | None = None
    created_at: str


@router.get("/excluded-companies", response_model=list[ExcludedCompany])
def get_excluded_companies() -> list[dict[str, Any]]:
    return list_excluded_companies()


@router.post("/excluded-companies", response_model=ExcludedCompany)
def add_excluded_company(payload: ExcludedCompanyCreate) -> dict[str, Any]:
    try:
        return exclude_company(payload.name, payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/excluded-companies/{key}")
def remove_excluded_company(key: str) -> dict[str, Any]:
    if not unexclude_company(key):
        raise HTTPException(status_code=404, detail="Empresa no encontrada en la lista de vetos.")
    return {"removed": True, "key": key}
