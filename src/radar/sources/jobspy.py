from __future__ import annotations

import json
import logging
import math
import os
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from radar.domain.models import RawJob
from radar.paths import state_dir
from radar.sources.base import query_variants

# LinkedIn rate-limits (HTTP 429) aggressive scrapers. Radar does not use proxies or evasion:
# after a 429 it stops querying LinkedIn for a cooldown, so the other portals are unaffected
# and the block is not made worse. Each search runs in its own process, so the cooldown lives on disk.
_COOLDOWN_FILE = "linkedin-cooldown.json"


class SourceSkipped(RuntimeError):
    """Source deliberately skipped (e.g. LinkedIn cooldown): not an empty success."""


def _cooldown_seconds() -> float:
    # JobSpy notes a LinkedIn 429 usually clears in about a minute; 1h bounds the
    # burst without losing a whole day of capture. Override with the env var.
    return float(os.getenv("RADAR_LINKEDIN_COOLDOWN_HOURS", "1")) * 3600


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


def _text(node: Any) -> str:
    return node.get_text(" ", strip=True) if node else ""


def _norm_job_type(value: Any) -> str | None:
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return None
    text = str(value).rsplit(".", 1)[-1].lower().replace("-", "").replace(" ", "").strip()
    return text or None


def _work_mode(value: Any, fallback: str | None = None) -> str | None:
    text = str(value or "").lower()
    if "remote" in text or "remoto" in text:
        return "remote"
    if "hybrid" in text or "híbrido" in text or "hibrido" in text:
        return "hybrid"
    if "on-site" in text or "onsite" in text or "presencial" in text:
        return "onsite"
    return fallback


_INDEED_COUNTRIES = {
    "PE": "Peru", "US": "USA", "MX": "Mexico", "CO": "Colombia", "CL": "Chile",
    "ES": "Spain", "AR": "Argentina", "CA": "Canada", "GB": "UK", "DE": "Germany", "BR": "Brazil",
}


class JobSpySource:
    defer_details = False
    name = "JobSpy/Indeed"

    def __init__(self, sites: list[str] | None = None, country: str = "PE", *, remote_only: bool = False):
        configured = os.getenv("RADAR_JOBSPY_SITES", "indeed,linkedin")
        self.sites = sites or [item.strip() for item in configured.split(",") if item.strip()]
        code = (country or "PE").strip().upper()
        self.country_code = code if code in _INDEED_COUNTRIES else "PE"
        self.country_indeed = _INDEED_COUNTRIES[self.country_code]
        self.remote_only = remote_only

    def _active_sites(self) -> list[str]:
        if "linkedin" in self.sites and linkedin_blocked():
            return [site for site in self.sites if site != "linkedin"]
        return self.sites

    def search(
        self, query: str, location: str | None = None, limit: int = 25,
        hours_old: int | None = None, offset: int = 0,
    ) -> list[RawJob]:
        sites = self._active_sites()
        if not sites:
            raise SourceSkipped("linkedin_cooldown")
        try:
            from jobspy import scrape_jobs
        except ImportError as exc:
            raise RuntimeError("Instala python-jobspy para habilitar el adaptador JobSpy") from exc
        place = (location or "") if self.remote_only else (location or "Lima")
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
        effective = query
        rows = self._scrape_rows(scrape_jobs, sites, query, place, limit, hours_old, offset)
        if not rows:
            # Long pack phrases can match nothing even when the market has offers.
            # Indeed tolerates the extra tries; LinkedIn gets one shorter retry.
            sizes = (4, 3, 2) if "indeed" in sites else (3,)
            for variant in query_variants(query, sizes)[1:]:
                rows = self._scrape_rows(scrape_jobs, sites, variant, place, limit, hours_old, offset)
                if rows:
                    effective = variant
                    break
        from radar.sources.base import SearchBatch

        jobs = SearchBatch((self._row_to_job(row) for row in rows), deferred=self.defer_details and 'linkedin' in sites)
        for job in jobs:
            job.discovery_query = effective
        if "linkedin" in sites and not self.defer_details:
            self._enrich_linkedin_jobs(jobs, hours_old)
        return jobs

    def _scrape_rows(self, scrape_jobs, sites: list[str], query: str, place: str, limit: int,
                     hours_old: int | None, offset: int) -> list[dict[str, Any]]:
        kwargs: dict[str, Any] = {
            "search_term": query,
            "location": place,
            "results_wanted": limit,
            "country_indeed": self.country_indeed,
            "description_format": "markdown",
            # LinkedIn details are fetched in a second, capped phase below; asking
            # JobSpy for every card is what triggers the 429 burst.
            "fetch_description": False,
            "verbose": 0,
        }
        # Sin hours_old, Indeed devuelve sobre todo reposteos viejos que el filtro de
        # frescura descarta tras gastar la cuota (medido: 2/10 útiles frente a 10/10).
        # Nunca combinarlo con job_type/is_remote/easy_apply: JobSpy los declara excluyentes.
        if self.remote_only:
            kwargs["is_remote"] = True
        elif hours_old:
            kwargs["hours_old"] = int(hours_old)
        if offset:
            kwargs["offset"] = int(offset)
        if "google" in sites:
            kwargs["google_search_term"] = f"{query} empleos en {place}, Perú"
        rate_limited = False
        try:
            frame = scrape_jobs(site_name=sites, **kwargs)
            rate_limited = self._note_frame_errors(frame)
            rows = frame.to_dict(orient="records")
            if rate_limited and not rows and sites == ["linkedin"]:
                raise SourceSkipped("linkedin_cooldown")
            return rows
        except SourceSkipped:
            raise
        except Exception:
            if len(sites) <= 1:
                raise
            collected: list[dict[str, Any]] = []
            for site in sites:
                try:
                    frame = scrape_jobs(site_name=[site], **kwargs)
                    self._note_frame_errors(frame)
                    collected.extend(frame.to_dict(orient="records"))
                except Exception:  # noqa: BLE001, S112 - un portal aislado con fallo no aborta los demás
                    continue
            return collected

    @staticmethod
    def _note_frame_errors(frame: Any) -> bool:
        errors = (getattr(frame, "attrs", None) or {}).get("errors") or {}
        if "429" in str(errors.get("linkedin") or ""):
            _mark_linkedin_blocked()
            return True
        return False

    def _enrich_linkedin_jobs(self, jobs: list[RawJob], hours_old: int | None) -> list[RawJob]:
        """Second phase: detail page only for fresh, plausibly-local cards, capped."""
        try:
            cap = max(0, int(os.getenv("RADAR_LINKEDIN_DETAIL_LIMIT", "10") or 10))
        except ValueError:
            cap = 10
        today = datetime.now(UTC).date()
        done = 0
        for job in jobs:
            if done >= cap:
                break
            if job.source != "JobSpy/LinkedIn" or not job.external_id:
                continue
            if hours_old and job.published_at and (today - job.published_at.date()).days > hours_old // 24 + 1:
                continue
            place = (job.location or "").lower()
            if place and not any(t in place for t in ("lima", "callao", "peru", "perú", "remote", "remoto")):
                continue
            job_id = str(job.external_id).removeprefix("li-")
            if not job_id.isdigit():
                continue
            detail = self._fetch_linkedin_detail(job_id)
            done += 1
            if detail.get("description"):
                job.description = detail["description"]
                job.detail_fetched = True
            for key in ("job_level", "job_function", "work_from_home_type", "apply_type"):
                if detail.get(key):
                    job.raw_payload[key] = detail[key]
            if detail.get("employment_type"):
                job.employment_type = detail["employment_type"]
            mode = _work_mode(detail.get("work_from_home_type"), job.work_mode)
            job.work_mode = mode
        return jobs

    @staticmethod
    def _linkedin_apply_type(html_text: str) -> str | None:
        if "apply-link-onsite" in html_text:
            return "easy_apply"
        if "apply-link-offsite" in html_text:
            return "external_ats"
        return None

    @staticmethod
    def _fetch_linkedin_detail(job_id: str) -> dict[str, Any]:
        try:
            response = httpx.get(f"https://www.linkedin.com/jobs/view/{job_id}",
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; Radar)"},
                                 timeout=15, follow_redirects=True)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (403, 429):
                _mark_linkedin_blocked()
                raise
            return {}
        except Exception:  # noqa: BLE001 - a failed detail keeps the search card
            return {}
        if not urlparse(str(response.url)).path.startswith("/jobs/view/"):
            return {}
        soup = BeautifulSoup(response.text, "html.parser")
        div = soup.select_one("div.show-more-less-html__markup")
        criteria = {_text(item.select_one("h3")): _text(item.select_one("span"))
                    for item in soup.select("li.description__job-criteria-item")}
        criteria = {k: v for k, v in criteria.items() if k and v}
        employment = criteria.get("Employment type", "")
        return {
            "description": div.get_text("\n", strip=True) if div else None,
            "employment_type": _norm_job_type(employment) if employment else None,
            "job_level": criteria.get("Seniority level", "").lower() or None,
            "job_function": criteria.get("Job function") or None,
            "work_from_home_type": criteria.get("Workplace type") or None,
            "apply_type": JobSpySource._linkedin_apply_type(response.text),
        }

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
        location_text = (
            self._clean(row.get("location"))
            or ", ".join(filter(None, (self._clean(row.get("city")), self._clean(row.get("state")))))
        )
        return RawJob(
            source=source_name,
            title=str(self._clean(row.get("title")) or "Sin título"),
            company=self._clean(row.get("company")),
            url=str(self._clean(row.get("job_url")) or self._clean(row.get("job_url_direct")) or ""),
            external_id=self._clean(row.get("id")) or self._clean(row.get("job_id")),
            location=location_text,
            country=self.country_code,
            description=self._clean(row.get("description")),
            published_at=published,
            salary_min=self._clean(row.get("min_amount")),
            salary_max=self._clean(row.get("max_amount")),
            salary_currency=self._clean(row.get("currency")),
            salary_period=self._clean(row.get("interval")),
            employment_type=_norm_job_type(self._clean(row.get("job_type"))),
            work_mode=_work_mode(row.get("work_from_home_type"), "remote" if (is_remote or self.remote_only) else "unknown"),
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
