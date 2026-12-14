# Troubleshooting

## Data

| Symptom | Cause and fix |
| --- | --- |
| Database missing or empty | SQLite is created on first connection at `~/.local/share/radar/radar.db` (or `RADAR_DB_PATH`) with the full schema. If tables or catalog entries are missing, reconnect: `_ensure_runtime_schema()` re-applies them. See [database.md](database.md) |
| No recommendations | Set a profile (`radar profile` or Settings). Recommendations use `job_scores`, recalculated when the profile is saved |
| Unexpected duplicates | The fingerprint is normalized company + title + location; two different posts can share it. Source appearances are kept and nothing is deleted automatically |
| Area or district counts look odd | Ask the agent to run `audit_classification`; if stale it proposes `reclassify_jobs` (confirmation + reversible copy) |
| JobSpy returns incomplete data | Each portal limits fields. Salary, date, description or URL may be missing; Radar keeps `raw_payload` and stores `NULL` |

## Ingestion

| Symptom | Cause and fix |
| --- | --- |
| Computrabajo returns nothing | Use a shorter query and confirm `location=Lima`. Default capture is native Python. Update the adapter if using the pre-2026-11-09 request headers: the public HTML request now uses compatible, explicitly Radar-identified headers and Spanish negotiation. Remaining HTTP 403/challenge pages are reported as source failures; other sources continue. Node/npm are needed only for explicitly configured legacy MCP |
| JobSpy does not install | `pip install -e '.[jobspy]'` in the main environment (imports verified on 3.14). If NumPy 1.26.3 fails to build on your Python, use a separate Python 3.12 environment |
| Refresh did not run | Linux with the timer: `systemctl --user status radar-refresh.timer`. Otherwise the in-process scheduler only runs while Radar is open: check Settings or `get_system_status` (next/last run) and `refresh.log` in the state folder (`~/.local/state/radar/refresh.log` on Linux); its final summary lists failed steps |

## Interface

| Symptom | Cause and fix |
| --- | --- |
| Map is blank but the offer list loads | Console says `Worker failed to load`: the MapLibre worker is missing. Rebuild (`cd frontend && npm run build` runs the `prebuild` copy to `public/maplibre/`), then restart the API (it mounts `/maplibre` at start) and check that `http://127.0.0.1:8100/maplibre/maplibre-gl-worker.mjs` answers 200 |
| Map shows a WebGL error | MapLibre needs WebGL2. The frontend switches to `LeafletMapView` automatically; reload `/radar`. If it persists, check the browser console and `http://127.0.0.1:8100/api/health` |
| Map shows `API KEY REQUIRED` across the background | A previous build of the Leaflet fallback requested unauthenticated CARTO tiles. Rebuild the frontend and reopen Radar. The current fallback uses bundled district boundaries. |
| Not opening as a Chromium app | The launcher must run Chromium with `--app`, not `xdg-open`. Validate with `desktop-file-validate ~/.local/share/applications/radar.desktop` and `gtk-launch radar`. Close a window left in another browser and relaunch. Logs: `~/.local/state/radar/` |
| Interface does not load | FastAPI serves `frontend/out` on port 8100 (the launcher no longer uses the Next.js server). Rebuild with `cd frontend && npm run build`, check `frontend.log`, confirm `/radar` answers after `/api/health` |
| Explorer bottom hidden | The sidebar has its own scroll. During `npm run dev`, hard-reload. On small screens the offer list also scrolls internally |
| New route returns 404, new tool missing | The API runs old code. The launcher restarts it when `.py` files changed; otherwise restart manually ([operations.md](operations.md#desktop-launcher)), reload the external MCP server, and reload the page |
| Everything returns 401 | `RADAR_ACCESS_TOKEN` is set: sign in on the login screen of `/radar` or `/ajustes` |
| Everything returns 403 `Host no permitido` | You reached the API through a name that is not allowed. Add it to `RADAR_ALLOWED_HOSTS` (or bind with `RADAR_API_HOST`) |

## My CV

| Symptom | Cause and fix |
| --- | --- |
| "La API respondió 404" on `/api/cv/*` | The API runs old code; restart it |
| No profile yet | Open Mi CV and drop a PDF/DOCX or complete your information manually; hypothetical target files are not required |
| HTTP 409 while saving/importing | Another view changed the factual CV; reload/review the new data before confirming. Pending local edits remain available |

## Agent

| Symptom | Cause and fix |
| --- | --- |
| "alcanzó el máximo de pasos" | A turn has 8 steps. The question probably needs SQL: try `get_market_breakdown` with filters (area, place, sector, `exclude_sector`, text) or `/plan` |
| Cannot save CV, timer or maintenance changes | Check the footer. `read-only` or `plan` mode offers no write tools: `/readonly off`, and leave plan with `Shift+Tab` or `/plan off` |
| `Shift+Tab` shows nothing | The footer shows the mode (`manual`, `auto`, `plan`) and, separately, `· read-only` |
| Chat refuses | The agent is off (Ajustes → IA) or the monthly token cap was reached |
| Provider errors | 401 bad key, 402 no credit, 429 rate limit; transient failures (network, 429, 5xx) are retried once; bad key or no credit show a clear message |
| LinkedIn returns HTTP 429 during refresh | LinkedIn rate-limits scrapers. Radar detects the 429 reported by JobSpy and skips LinkedIn for `RADAR_LINKEDIN_COOLDOWN_HOURS` (default 1; state in `linkedin-cooldown.json` under the state folder) while Indeed and the native portals continue. Skipped searches are recorded as `skipped`, not as empty successes. No proxy or evasion is used. Delete the file to retry sooner, or set `RADAR_JOBSPY_SITES=indeed` to drop LinkedIn |
