"""GetOnBoard public JSON API adapter for LATAM and global remote jobs."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from radar import __version__
from radar.domain.models import RawJob
from radar.geolocation import infer_country_code

API_URL = "https://www.getonbrd.com/api/v0/search/jobs"
HEADERS = {"User-Agent": f"Mozilla/5.0 (compatible; Radar/{__version__})", "Accept": "application/json"}


class GetOnBoardSource:
    name = "GetOnBoard"
    defer_details = False

    def search(
        self, query: str, location: str | None = None, limit: int = 25,
        hours_old: int | None = None, offset: int = 0,
    ) -> list[RawJob]:
        wanted = max(1, int(limit))
        page = (max(0, int(offset)) // wanted) + 1
        params = {"query": query, "per_page": min(wanted, 50), "page": page, "expand": '["company"]'}
        with httpx.Client(timeout=25, headers=HEADERS, follow_redirects=True) as client:
            resp = client.get(API_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
        rows = payload.get("data") or []
        return [self._to_job(item) for item in rows[:wanted] if (item.get("links") or {}).get("public_url")]

    @staticmethod
    def _to_job(item: dict[str, Any]) -> RawJob:
        attrs = item.get("attributes") or {}
        links = item.get("links") or {}
        parts = [attrs.get(k) for k in ("description", "functions", "desirable", "benefits") if attrs.get(k)]
        desc = "\n\n".join(BeautifulSoup(str(p), "html.parser").get_text("\n", strip=True) for p in parts) or None
        pub = attrs.get("published_at")
        published_at = None
        if isinstance(pub, (int, float)):
            published_at = datetime.fromtimestamp(pub, tz=UTC)
        company_data = ((attrs.get("company") or {}).get("data") or {}).get("attributes") or {}
        countries = [str(c).strip() for c in (attrs.get("countries") or []) if c]
        remote_zone = str(attrs.get("remote_zone") or "").strip()
        is_remote = bool(attrs.get("remote")) or any(c.lower() == "remote" for c in countries)
        specific = [c for c in countries if c.lower() != "remote"]
        if len(specific) == 1:
            loc = specific[0]
            cc = infer_country_code(specific[0], fallback="WW")
        elif specific:
            loc = ", ".join(specific[:4])
            cc = "WW"
        else:
            loc = remote_zone or ("Remote" if is_remote else "LATAM")
            cc = infer_country_code(loc, fallback="WW")
        sal_min = attrs.get("min_salary")
        sal_max = attrs.get("max_salary")
        has_sal = sal_min is not None or sal_max is not None
        return RawJob(
            source="GetOnBoard",
            title=str(attrs.get("title") or "Sin título").strip(),
            company=str(company_data.get("name") or "").strip() or None,
            url=str(links["public_url"]),
            external_id=str(item.get("id") or "") or None,
            location=loc,
            country=cc,
            description=desc,
            published_at=published_at,
            salary_min=float(sal_min) if sal_min is not None else None,
            salary_max=float(sal_max) if sal_max is not None else None,
            salary_currency="USD" if has_sal else None,
            salary_period="month" if has_sal else None,
            work_mode="remote" if is_remote else "onsite",
            raw_payload={"id": item.get("id"), "countries": countries, "remote": is_remote, "remote_zone": remote_zone},
            detail_fetched=bool(desc),
        )
