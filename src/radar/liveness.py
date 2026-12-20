"""Verifica si las ofertas activas siguen publicadas visitando su URL pública."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from radar.db.database import connection
from radar.security import UnsafeUrlError, ensure_public_http_url

# 404/410 son señales inequívocas de que la oferta ya no existe. 403/429 casi
# siempre son bloqueo anti-bot del portal, no que la oferta haya cerrado, así
# que se tratan como "unknown" en vez de marcar la oferta como cerrada.
CLOSED_STATUS_CODES = {404, 410}
COMPUTRABAJO_DETAIL_BASE = "https://oferta.computrabajo.com/offer/"
_CT_ID_RE = re.compile(r"([a-fA-F0-9]{32})(?:$|[?#])")


def computrabajo_offer_id(external_id: str | None, url: str | None) -> str | None:
    """Devuelve el ID hexadecimal de 32 caracteres de una oferta de Computrabajo."""
    raw = str(external_id or "").strip()
    if re.fullmatch(r"[a-fA-F0-9]{32}", raw):
        return raw
    match = _CT_ID_RE.search(str(url or ""))
    return match.group(1) if match else None


def empleos_api_closed(payload: Any) -> bool:
    """Empleos Perú (MTPE): la vigencia real vive en su API, no en la pagina SPA.

    La URL publica es un shell generico que siempre responde 200 aunque la vacante
    haya cerrado, asi que ni el status ni el texto del HTML distinguen el cierre.
    El detalle (/api/jobs/{id}) expone `active` y `expiration`.
    """
    if not isinstance(payload, dict):
        return False
    if payload.get("active") is False:
        return True
    expiration = str(payload.get("expiration") or "")[:10]
    try:
        return bool(expiration) and datetime.strptime(expiration, "%Y-%m-%d").replace(tzinfo=UTC).date() < datetime.now(UTC).date()
    except ValueError:
        return False


CLOSED_TEXT_SIGNALS = (
    "ya no se encuentra disponible",
    "ya no está disponible",
    "esta oferta ha finalizado",
    "este aviso finalizó",
    "la empresa finalizó este aviso",
    "no encontramos la página que buscas",
    "oferta cerrada",
    "posición cerrada",
    "este empleo caducó",
    "ya no acepta postulaciones",
    "ya no se aceptan solicitudes",
    "no se aceptan solicitudes",
    "ya no se aceptan postulaciones",
    "this job has expired",
    "job no longer available",
    "no longer accepting applications",
    "this job is no longer available",
)


def check_application_status(
    limit: int = 50, recheck_after_days: int = 3, timeout: float = 10.0
) -> dict[str, int]:
    """Visita un lote de ofertas activas (favoritos primero) y actualiza application_status."""
    stats = {"checked": 0, "closed": 0, "open": 0, "unknown": 0, "errors": 0}
    with connection() as conn:
        rows = conn.execute(
            """SELECT j.id,
            (SELECT js.source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1),
            (SELECT s.name FROM job_sources js JOIN sources s ON s.id=js.source_id WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1),
            (SELECT js.external_id FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1)
            FROM jobs j
            LEFT JOIN job_user_favorites f ON f.job_id = j.id
            WHERE j.is_active = 1
            AND (
                j.application_checked_at IS NULL
                OR (f.job_id IS NOT NULL AND date(j.application_checked_at) < date('now', '-1 days'))
                OR date(j.application_checked_at) < date('now', '-' || %s || ' days')
            )
            ORDER BY (f.job_id IS NOT NULL) DESC, j.application_checked_at IS NOT NULL, j.published_at DESC
            LIMIT %s""",
            (recheck_after_days, limit),
        ).fetchall()

    results: list[tuple[str, str, str]] = []
    def guard(request: httpx.Request) -> None:  # también se ejecuta en cada redirección
        ensure_public_http_url(str(request.url))

    with httpx.Client(
        timeout=timeout, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}, event_hooks={"request": [guard]}
    ) as client:
        for job_id, url, source_name, external_id in rows:
            if not url:
                continue
            stats["checked"] += 1
            label = "source_page"
            try:
                ct_id = computrabajo_offer_id(external_id, url) if (
                    source_name == "Computrabajo" or "computrabajo.com" in str(url).lower()
                ) else None
                if source_name == "Empleos Perú" and external_id:
                    parts = urlsplit(url)
                    response = client.get(f"{parts.scheme}://{parts.netloc}/api/jobs/{quote(str(external_id))}")
                    # The schema groups structured portal verification under source_payload.
                    label = "source_payload"
                    if response.status_code in CLOSED_STATUS_CODES:
                        status = "closed"
                    elif response.status_code >= 400:
                        status = "unknown"
                    else:
                        status = "closed" if empleos_api_closed(response.json()) else "open"
                elif ct_id:
                    # Computrabajo devuelve 204 (vacío) cuando el aviso cerró y 200 con {"o": {...}} cuando sigue abierto.
                    response = client.get(f"{COMPUTRABAJO_DETAIL_BASE}{ct_id}/d/j?ipo=3&iapo=1")
                    label = "source_payload"
                    if response.status_code in CLOSED_STATUS_CODES or response.status_code == 204:
                        status = "closed"
                    elif response.status_code >= 400:
                        status = "unknown"
                    else:
                        payload = response.json()
                        status = "open" if isinstance(payload, dict) and isinstance(payload.get("o"), dict) else "closed"
                else:
                    response = client.get(url)
                    if response.status_code in CLOSED_STATUS_CODES:
                        status = "closed"
                    elif response.status_code >= 400:
                        status = "unknown"
                    elif urlsplit(str(response.url)).path.rstrip("/") == "/404" or (
                        "/ofertas-de-trabajo/" in str(url) and "/ofertas-de-trabajo/" not in str(response.url)
                    ):
                        status = "closed"
                    else:
                        body = response.text.lower()
                        status = "closed" if any(signal in body for signal in CLOSED_TEXT_SIGNALS) else "open"
            except (httpx.HTTPError, UnsafeUrlError, ValueError):
                stats["errors"] += 1
                continue
            stats[status] += 1
            results.append((job_id, status, label))

    if results:
        with connection() as conn:
            conn.executemany(
                """UPDATE jobs SET application_status=%s, application_checked_at=now(),
                application_status_source=%s,
                is_active=CASE WHEN %s='closed' THEN 0 ELSE is_active END
                WHERE id=%s""",
                [(status, label, status, job_id) for job_id, status, label in results],
            )
            conn.commit()
    return stats
