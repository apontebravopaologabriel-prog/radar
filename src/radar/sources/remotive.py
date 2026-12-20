"""Remotive public JSON API adapter for global remote jobs."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from radar import __version__
from radar.domain.models import RawJob
from radar.geolocation import infer_country_code
from radar.salary import extract_salary

API_URL = "https://remotive.com/api/remote-jobs"
HEADERS = {"User-Agent": f"Mozilla/5.0 (compatible; Radar/{__version__})", "Accept": "application/json"}


class RemotiveSource:
    name = "Remotive"
    defer_details = False

    def search(
        self, query: str, location: str | None = None, limit: int = 25,
        hours_old: int | None = None, offset: int = 0,
    ) -> list[RawJob]:
        wanted = max(1, int(limit))
        params: dict[str, Any] = {"search": query, "limit": min(wanted + max(0, int(offset)), 100)}
        with httpx.Client(timeout=25, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get(API_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
        rows = payload.get("jobs") or []
        selected = rows[max(0, int(offset)):][:wanted]
        return [self._to_job(item) for item in selected if item.get("url")]

    @staticmethod
    def _to_job(item: dict[str, Any]) -> RawJob:
        raw_desc = str(item.get("description") or "")
        desc = BeautifulSoup(raw_desc, "html.parser").get_text("\n", strip=True) if raw_desc else None
        pub = item.get("publication_date")
        published_at = None
        if pub:
            try:
                parsed = datetime.fromisoformat(str(pub))
                published_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
            except ValueError:
                published_at = None
        loc = str(item.get("candidate_required_location") or "Worldwide").strip()
        salary_raw = str(item.get("salary") or "").strip()
        sal = extract_salary(salary_raw) if salary_raw else None
        return RawJob(
            source="Remotive",
            title=str(item.get("title") or "Sin título").strip(),
            company=str(item.get("company_name") or "").strip() or None,
            url=str(item["url"]),
            external_id=str(item.get("id") or "") or None,
            location=loc,
            country=infer_country_code(loc, fallback="WW"),
            description=desc,
            published_at=published_at,
            salary_min=sal.minimum if sal else None,
            salary_max=sal.maximum if sal else None,
            salary_currency=sal.currency if sal else None,
            salary_period=sal.period if sal else None,
            employment_type=str(item.get("job_type") or "") or None,
            work_mode="remote",
            raw_payload={k: item.get(k) for k in ("id", "category", "tags", "salary", "candidate_required_location")},
            detail_fetched=bool(desc),
        )
