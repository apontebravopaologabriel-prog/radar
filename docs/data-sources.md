# Data sources and privacy

Radar stores job postings in local SQLite. See the network disclosures below. Installing JobSpy enables configured sites for local searches; use `RADAR_JOBSPY_SITES=` to disable both. Search profiles are local data, not bundled defaults.

## Sources

| Source | How it is read | Notes |
| --- | --- | --- |
| Indeed | JobSpy (scraper) | The portal's terms may prohibit automated access. Use at your own risk, at low frequency; keep it as an opt-in "advanced source". |
| LinkedIn | JobSpy (scraper) | Same warning; LinkedIn is the most restrictive. Radar never logs into your account or uses your session. |
| Computrabajo | Native public HTTP (`computrabajo_native.py`); optional legacy `mcp-computrabajo@1.0.0` via `npx` | Public search and detail pages only; no cookies. |
| Bumeran | Public JSON-LD / API connector | Direct public job posting queries and single URL import. |
| Empleos Perú | Public MTPE API connector | Public Peruvian Ministry of Labor job portal. |
| Single URL import | Direct fetch with SSRF guard | Any public offer URL from Computrabajo, LinkedIn, Indeed, Bumeran, or Empleos Perú. |
| CSV import | A file you provide | Your responsibility to have the right to use it. |

- Each portal runs isolated: one failure does not stop the others. Rate is low (weekly timer or a manual refresh).
- Every offer keeps its original link; attribution is the portal name shown next to it. Descriptions are shown for your
  own reading and are not redistributed.
- Radar never bypasses CAPTCHAs, never automates applications and never sends messages.

## Harvesting notes (2026-12-11)

- JobSpy steps run per site (`indeed`, then `linkedin` at half the Lima limit) with a server-side
  `hours_old` window matching the capture age: without it, Indeed mostly returns stale reposts that
  the freshness filter discards after the quota is spent (measured 2/10 fresh vs 10/10 with it).
  JobSpy declares `hours_old` mutually exclusive with `job_type`/`is_remote`/`easy_apply` on Indeed,
  so Radar never combines them. JobSpy page rotation (`offset`, 3 pages by day) covers the top-150
  recent per query over 3 days. python-jobspy 1.5.x is used (1.4.1 also accepted).
- Computrabajo follows slug redirects (`?p=N` pagination, 20/page) only within computrabajo.com and
  enriches details with a bounded thread pool. Bumeran paginates its `searchV2` API (`RECIENTES`).
  Empleos Perú merges all search-term candidates (deduped by id) instead of keeping the first hit.
- Liveness: Empleos Perú offers are verified against the MTPE detail API (`/api/jobs/{id}`:
  `active`/`expiration`, 404 = closed) because its public page is a generic SPA shell that always
  answers 200. Other portals keep the status/text heuristics (403/429 = unknown, anti-bot).
- `RADAR_LIMA_LIMIT` / `RADAR_CITY_LIMIT` override the base per-step limits (defaults 50/25); Computrabajo, Indeed and Bumeran request double
  the base, LinkedIn half, Empleos Perú the base (its adapter caps each MTPE endpoint at 50 and merges
  term variants; doubling it mostly harvests out-of-focus public-sector offers). All public and free: no API key, account or proxy anywhere.
- Long pack phrases match nothing on slug/AND portals, so Computrabajo and JobSpy retry with shorter prefixes
  (4, then 3, then 2 words) only when the full phrase answered empty — the same rule Bumeran already used.
- LinkedIn details are a second, capped phase (`RADAR_LINKEDIN_DETAIL_LIMIT`, default 10 per search): search
  cards first, then the public detail page only for fresh, plausibly-Peru cards. Asking JobSpy to fetch every
  card is what triggered the 429 burst. A 429 (JobSpy `attrs` errors or its log) starts a 1-hour cooldown
  (`RADAR_LINKEDIN_COOLDOWN_HOURS`); cooled-down searches are recorded as `skipped` in `ingestion_runs` and
  counted as skipped per source, never as an empty success.
  `/api/doctor` reports per-source freshness (`sources_freshness`).

## What leaves your machine
- **Portal requests** while capturing offers (the search terms of your career pack).
- **LLM provider**, only if you enable the agent: your messages, the tool results it reads (offers, market data) and,
  when a question needs it, your CV (`get_my_cv`). Use a provider you trust, or a local model (Ollama) to keep it local.
- **Map tiles** are requested from OpenFreeMap (`tiles.openfreemap.org`) in browsers with WebGL2. The provider sees your IP and the area you view. The Leaflet fallback draws bundled Lima/Callao district boundaries without external tile requests.
- Nothing else: no analytics, no telemetry, no crash reports.

## What stays local
Profile, CV, photo, applications, conversations, memory, API keys (OS credential store on Windows; `secrets.json` with
`0600` elsewhere) and the database. The data folder is outside the repository and must never be committed.

## Third-party notices
Radar uses open-source libraries (FastAPI, Next.js, MapLibre, Leaflet, pypdfium2, Pillow, JobSpy, among others) under their
own licenses; see each package. Map data © OpenStreetMap contributors, served by OpenFreeMap.

Radar is not affiliated with Indeed, LinkedIn, Computrabajo, Bumeran, or Empleos Perú.

## Computrabajo transport (2026-11-04)

The default is native Python HTTP for public search cards and public offer detail, with bounded downloads,
no portal cookies and no application/profile actions. `sources/computrabajo_native.py` documents the
parser. The public markup/field conventions were reviewed against `mcp-computrabajo` 1.0.0 (MIT); see
[upstream package](https://www.npmjs.com/package/mcp-computrabajo). The Node distribution is not bundled.
Legacy MCP is explicit opt-in and still requires the user's configured runtime. HTTP 403 or challenge
pages are isolated source failures; Radar does not bypass them or treat them as a successfully empty market.

## Computrabajo HTML request compatibility (2026-11-09)

The public listing opened normally in a browser, while the original native request received an awselb/2.0 403 before parsing. A standard HTML request with Spanish language negotiation and a compatible User-Agent that explicitly identifies Radar returned HTTP 200 and 20 dated, located cards. The native adapter now uses that request shape for public search/detail. No portal account, personal browser profile, proxy, CAPTCHA handling or new dependency is used. Future 403/challenge responses still fail explicitly and retain source isolation/backoff; this is not a guarantee of uninterrupted portal access.

## Bumeran query matching (2026-11-10)

Bumeran's public search (`/api/avisos/searchV2`) matches every term in the query, so the long phrases used by the
career packs ("analista de datos reportes Excel", "data scientist machine learning") returned zero offers while the
same market answered 9–10 offers for the two-word core. The adapter now retries the same step with progressively
shorter prefixes (4, 3 and 2 words, never ending in a stopword) and keeps the first variant that answers, so
`analista de datos reportes Excel` resolves as `analista de datos`. The full phrase is always tried first; the
shortened variants only run when the portal answered with no offers. Classification and relevance tiers still
filter what enters, so a broader query cannot by itself promote an offer.

The two transport calls no longer swallow errors: when neither the JSON API nor the public HTML page answers,
`BumeranSource.search` raises `BumeranUnavailable(status_code=…)`. Scheduled capture and the in-app refresh record
that as a source failure instead of a successful empty market (HTTP 403 also counts towards the source pause).
`source_fetch` forwards the status from `urllib`'s `HTTPError.code` as well.
