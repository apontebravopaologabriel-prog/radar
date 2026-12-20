"""Himalayas public JSON API adapter for global remote jobs."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from radar import __version__
from radar.domain.models import RawJob
from radar.geolocation import infer_country_code

API_URL = "https://himalayas.app/jobs/api/search"
HEADERS = {"User-Agent": f"Mozilla/5.0 (compatible; Radar/{__version__})", "Accept": "application/json"}


class HimalayasSource:
    name = "Himalayas"
    defer_details = False

    def search(
        self, query: str, location: str | None = None, limit: int = 25,
        hours_old: int | None = None, offset: int = 0,
    ) -> list[RawJob]:
        wanted = max(1, int(limit))
        page = (max(0, int(offset)) // 20) + 1
        params = {"q": query, "page": page}
        with httpx.Client(timeout=25, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get(API_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
        rows = payload.get("jobs") or []
        return [self._to_job(item) for item in rows[:wanted] if item.get("guid") or item.get("applicationLink")]

    @staticmethod
    def _to_job(item: dict[str, Any]) -> RawJob:
        raw_desc = str(item.get("description") or item.get("excerpt") or "")
        desc = BeautifulSoup(raw_desc, "html.parser").get_text("\n", strip=True) if raw_desc else None
        pub = item.get("pubDate")
        published_at = datetime.fromtimestamp(pub, tz=UTC) if isinstance(pub, (int, float)) else None
        restrictions = [str(r).strip() for r in (item.get("locationRestrictions") or []) if r]
        if len(restrictions) == 1:
            loc = restrictions[0]
            cc = infer_country_code(restrictions[0], fallback="WW")
        elif restrictions:
            loc = ", ".join(restrictions[:4])
            cc = "WW"
        else:
            loc = "Worldwide"
            cc = "WW"
        sal_min = item.get("minSalary")
        sal_max = item.get("maxSalary")
        url = str(item.get("guid") or item.get("applicationLink") or "").split("?")[0]
        return RawJob(
            source="Himalayas",
            title=str(item.get("title") or "Sin título").strip(),
            company=str(item.get("companyName") or "").strip() or None,
            url=url,
            external_id=url.rsplit("/", 1)[-1] or None,
            location=loc,
            country=cc,
            description=desc,
            published_at=published_at,
            salary_min=float(sal_min) if isinstance(sal_min, (int, float)) else None,
            salary_max=float(sal_max) if isinstance(sal_max, (int, float)) else None,
            salary_currency=str(item.get("currency") or "").strip().upper() or None,
            salary_period=str(item.get("salaryPeriod") or "").strip().lower() or None,
            employment_type=str(item.get("employmentType") or "") or None,
            work_mode="remote",
            raw_payload={k: item.get(k) for k in ("categories", "locationRestrictions", "timezoneRestrictions")},
            detail_fetched=bool(desc),
        )
