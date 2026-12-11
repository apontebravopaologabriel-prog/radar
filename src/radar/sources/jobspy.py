from __future__ import annotations

import json
import logging
import math
import os
import time
from datetime import datetime
from typing import Any

from radar.domain.models import RawJob
from radar.paths import state_dir

# LinkedIn rate-limits (HTTP 429) aggressive scrapers. Radar does not use proxies or evasion:
# after a 429 it stops querying LinkedIn for a cooldown, so the other portals are unaffected
# and the block is not made worse. Each search runs in its own process, so the cooldown lives on disk.
_COOLDOWN_FILE = "linkedin-cooldown.json"


def _cooldown_seconds() -> float:
    return float(os.getenv("RADAR_LINKEDIN_COOLDOWN_HOURS", "12")) * 3600


def linkedin_blocked(now: float | None = None) -> bool:
    try:
        until = float(json.loads((state_dir() / _COOLDOWN_FILE).read_text()).get("until", 0))
    except (OSError, ValueError, AttributeError):
        return False
    return (now if now is not None else time.time()) < until


def _mark_linkedin_blocked() -> None:
    try:
        folder = state_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / _COOLDOWN_FILE).write_text(json.dumps({"until": time.time() + _cooldown_seconds()}))
    except OSError:
        pass


class _RateLimitWatcher(logging.Handler):
    """Detects the 429 that JobSpy logs instead of raising."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.hit = False

    def emit(self, record: logging.LogRecord) -> None:
        if "429" in record.getMessage() and "linkedin" in record.name.lower():
            self.hit = True


class JobSpySource:
    name = "JobSpy/Indeed"

    def __init__(self, sites: list[str] | None = None):
        configured = os.getenv("RADAR_JOBSPY_SITES", "indeed,linkedin")
        self.sites = sites or [item.strip() for item in configured.split(",") if item.strip()]

    def _active_sites(self) -> list[str]:
        if "linkedin" in self.sites and linkedin_blocked():
            return [site for site in self.sites if site != "linkedin"]
        return self.sites

    def search(
        self, query: str, location: str | None = None, limit: int = 25,
        hours_old: int | None = None, offset: int = 0,
    ) -> list[RawJob]:
        try:
            from jobspy import scrape_jobs
        except ImportError as exc:
            raise RuntimeError("Instala python-jobspy para habilitar el adaptador JobSpy") from exc
        place = location or "Lima"
        sites = self._active_sites()
        if not sites:
            return []
        watcher = _RateLimitWatcher()
        logging.getLogger("jobspy").addHandler(watcher)
        try:
            return self._search(scrape_jobs, sites, query, place, limit, hours_old=hours_old, offset=offset)
        finally:
            logging.getLogger("jobspy").removeHandler(watcher)
            if watcher.hit:
                _mark_linkedin_blocked()

    def _search(
        self, scrape_jobs, sites: list[str], query: str, place: str, limit: int,
        hours_old: int | None = None, offset: int = 0,
    ) -> list[RawJob]:
        kwargs: dict[str, Any] = {
            "search_term": query,
            "location": place,
            "results_wanted": limit,
            "country_indeed": "Peru",
            "description_format": "markdown",
            "linkedin_fetch_description": "linkedin" in sites,
            "verbose": 0,
        }
        # Sin hours_old, Indeed devuelve sobre todo reposteos viejos que el filtro de
        # frescura descarta tras gastar la cuota (medido: 2/10 útiles frente a 10/10).
        # Nunca combinarlo con job_type/is_remote/easy_apply: JobSpy los declara excluyentes.
        if hours_old:
            kwargs["hours_old"] = int(hours_old)
        if offset:
            kwargs["offset"] = int(offset)
        if "google" in sites:
            kwargs["google_search_term"] = f"{query} empleos en {place}, Perú"
        try:
            frame = scrape_jobs(site_name=sites, **kwargs)
            return [self._row_to_job(row) for row in frame.to_dict(orient="records")]
        except Exception:
            if len(sites) <= 1:
                raise
            collected: list[RawJob] = []
            for site in sites:
                try:
                    site_kwargs = {**kwargs, "linkedin_fetch_description": site == "linkedin"}
                    frame = scrape_jobs(site_name=[site], **site_kwargs)
                    collected.extend(self._row_to_job(row) for row in frame.to_dict(orient="records"))
                except Exception:  # noqa: BLE001, S112 - un portal aislado con fallo no aborta los demás
                    continue
            return collected

    def _row_to_job(self, row: dict[str, Any]) -> RawJob:
        published = self._clean(row.get("date_posted"))
        if published and not isinstance(published, datetime):
            published = datetime.fromisoformat(str(published))
        is_remote = self._clean(row.get("is_remote"))
        site = str(self._clean(row.get("site")) or "").strip().lower()
        source_map = {
            "indeed": "JobSpy/Indeed",
            "linkedin": "JobSpy/LinkedIn",
            "google": "JobSpy/Google",
            "glassdoor": "JobSpy/Glassdoor",
        }
        source_name = source_map.get(site, self.name)
        return RawJob(
            source=source_name,
            title=str(self._clean(row.get("title")) or "Sin título"),
            company=self._clean(row.get("company")),
            url=str(self._clean(row.get("job_url")) or self._clean(row.get("job_url_direct")) or ""),
            external_id=self._clean(row.get("id")) or self._clean(row.get("job_id")),
            location=self._clean(row.get("location"))
            or ", ".join(filter(None, (self._clean(row.get("city")), self._clean(row.get("state"))))),
            description=self._clean(row.get("description")),
            published_at=published,
            salary_min=self._clean(row.get("min_amount")),
            salary_max=self._clean(row.get("max_amount")),
            salary_currency=self._clean(row.get("currency")),
            salary_period=self._clean(row.get("interval")),
            employment_type=self._clean(row.get("job_type")),
            work_mode="remote" if is_remote else "unknown",
            raw_payload={key: self._clean(value) for key, value in row.items()},
        )

    @staticmethod
    def _clean(value: Any) -> Any:
        """JobSpy returns pandas NaN for missing optional values."""
        try:
            if math.isnan(value):
                return None
        except (TypeError, ValueError):
            pass
        return value
