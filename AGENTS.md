# Radar: guide for coding agents

## Context

Radar is a local Career Intelligence app for exploring job offers in Peru (Lima is the main market, plus other cities). SQLite (a local file, no server) is the source of truth; FastAPI exposes the API; Next.js builds the static frontend that FastAPI serves at `/radar`. UI strings, help text and the agent persona are in Spanish; code, comments for new code and docs are in English.

Read before changing behavior, in this order:

1. `README.md` (install and use)
2. `docs/architecture.md` (boundaries and responsibilities)
3. `docs/operations.md` (launcher, ingestion, verification)
4. `docs/troubleshooting.md` (when the problem is at runtime)

## Code map

Backend (`src/radar/`):

- `api.py`: HTTP endpoints and static frontend mount. `routers/`: domain routers (`agent.py`, `market.py`, `tracking.py`, `cv.py`, `me.py`, `mcp.py`). `auth.py`: access token. `feed.py`: Today feed. `settings.py`: settings and `secrets.json`.
- `db/`: connection, repository, queries, read-only analytics. Schema: `db/schema_sqlite.sql`.
- `careers/`: career packs (`packs/*.json`) plus the loader (cached by file `mtime_ns`). `classify.py`, `classification_text.py`, `taxonomy.py`, and `markets.py` (per-market projections in `job_market_classifications`) are engines that read the active or requested pack; no career-specific rules in Python.
- `classify.py`, `normalize.py`, `scoring.py`, `enrichment.py`, `salary.py`, `freshness.py`, `liveness.py`: the deterministic pipeline.
- `sources/`: portal adapters (`jobspy.py` for Indeed/LinkedIn, `computrabajo.py` + `computrabajo_native.py`, `bumeran.py`, `empleos_peru.py`). `pipeline.py` and `importers.py` run them; `refresh.py` is the in-app market refresh.
- `geolocation.py`: Lima/Callao districts, cities, departments. Resolution order: city (whole word) → Lima district → department → Lima. A bare "Perú" does not locate. Add cities in `_CITIES`.
- `tools/`: single tool registry (MCP and chat), split by domain (`registry.py`, `market.py`, `profile.py`, `cv.py`, `system.py`) and re-exported through `tools/__init__.py`. Each tool declares `write` and `chat`. `TOOL_GROUPS` defines on-demand groups (`cv`, `perfil`, `sistema`).
- `agent/`: OpenAI-compatible provider, agent loop, memory (`memory.py`), conversation search (`history.py`), persona (`soul.md`, ISE BoK framework). Reference: `docs/agent.md`.
- `mcp/server.py`: stdio MCP server over the registry. `mcp_config.py` + `routers/mcp.py`: "Connect an AI client" (snippets and confirmed install for Claude Desktop, Cursor, Gemini CLI).
- `capture.py` (`radar refresh`), `capture_plan.py` (modes `regular`/`incremental`/`districts`/`deep`, district rotation, resumable checkpoints), `discovery.py` (staged card discovery and detail reuse), `scheduled_capture.py`, `source_fetch.py`: the scheduled market capture, cross-platform and driven by the active pack. `scheduler.py`: in-process scheduler used where there is no systemd timer. `refresh.py`: the in-app "update now" run (same ingestion, in-process).
- `app.py` (`radar-app`): desktop entry (API + window + scheduler, `--smoke`). `paths.py`: OS-specific data/state/frontend folders. `security.py`: Host/Origin guard, headers, file permissions. `settings.py`: settings and secrets (OS credential store on Windows).
- `analysis.py`: deterministic scoped overview and bucket drill-down, reusing `list_jobs` and shared approximate location inference. `market_study.py`: cross-market career path comparison (`/api/analytics/paths`) and district/classification capture audit (`/api/analytics/capture-audit`). `insights.py`: read-only queries behind open questions (job card, fit, demand, breakdowns, salaries, SQL). `skill_export.py` generates `docs/skills/radar/SKILL.md`.
- `cv/`: factual CV, profile and matching (`store.py`, `baseline.py`, `edit.py`, `import_cv.py`, `profile.py`, `profile_edit.py`). `processes.py`: recruitment process logic. See `docs/cv.md`.
- `maintenance.py`, `system.py`: classification audit/reclassification, system status, systemd timer. Closed action lists, confirmation, backup first; they never delete offers.
- `help.md` + `help.py`: curated product help; the agent explains the product only from it (`get_help`). Update it when a visible feature changes.

Frontend (`frontend/`):

- `components/RadarClient.tsx` (+ `components/radar/JobCards.tsx`, `components/radar/JobDetailViews.tsx`, `lib/radar-format.tsx`): state, filters, offers, popups, map tools. `MapView.tsx` (MapLibre), `LeafletMapView.tsx` (fallback without WebGL2), `AnalysisView.tsx` (scoped overview, + `CareerPaths.tsx`, `components/analysis.css`, `lib/analysis-api.ts`, `lib/analysis-scope.ts`), `AnalysisSqlView.tsx` (optional global read-only SQL), and `MyCvProfile.tsx` and `CvHistoryEditor.tsx` for factual CV editing.
- `components/ApplicationsView.tsx` (+ `applications.css`): the secondary application history; `ProcessesView.tsx` and `ProcessForm.tsx` implement response-driven follow-up. `scripts/copy-maplibre-worker.mjs` (npm `prebuild`) copies the MapLibre 6 worker to `public/maplibre/`, served at `/maplibre`; without it the map is blank. Chat links `radar:job:<id>` open an offer through the `radar:open-job` event (`agent/Markdown.tsx`).
- `components/agent/`: shared chat (`useAgentChat`, `AgentChatPanel`) and the desktop window (`AgentDock`, mounted in `app/radar/page.tsx`). Two modes: floating window and panel pinned right (`--agent-dock-w`, container `.radar-stage`). It exists only when the agent is enabled; do not reintroduce a permanent button when it is off (only the link to `/ajustes` remains). `commands.ts` holds the `/` commands (`local` ones use the API and spend no tokens; add one = one entry in `COMMANDS`). `Markdown.tsx` is the safe renderer (no raw HTML, only http/https/mailto links). `RadarMark.tsx` is the agent symbol.
- `components/settings/`: first-run, settings (`/ajustes`), onboarding, MCP connect and profile editor, with the shared terminal styles (`terminal.css`).
- `app/globals.css` (layout, graphite theme, popups, scrolls), `lib/api.ts` (HTTP client).
- `frontend/out/`: static export served by FastAPI. Built by `npm run build`, **not versioned** (gitignored); the launcher builds it if missing. Never edit it by hand.

## Desktop interface contracts

- The main screen is `/radar`, centered on Lima/Callao and the `Districts` view by default.
- The map fills the background. Controls are floating tools: Filters, Radar and Analysis. My CV is optional through Settings. Do not reintroduce a top bar, a bottom bar, map zoom controls or map attribution badges.
- Monochrome design: black, graphite, grays. No green accents without an explicit product decision.
- Auto-refresh queries Computrabajo (native HTTP adapter), Bumeran, Empleos Perú, and Indeed/LinkedIn (through JobSpy) by default. Each portal runs isolated so one failure does not stop the refresh.
- Districts shows compact labels `District · count` with collision handling and a selector listing every district/count; avoid overlapping circles and a permanent ranking panel.
- Radar requires a selected district and offers 2, 5 and 10 km radii. Its district selector may open upward; the radius uses a compact select and the panel floats bottom-right. Salary uses optional From/To inputs without preset buttons.
- Mi búsqueda (`ProcessesView.tsx`, ✓ in the rail) puts response-driven processes above a compact 20-row submission history from `ApplicationsView.tsx`. Company and role suffice for processes; job linkage is optional. “Me contactaron” opens a confirmation form. Row details hold the actions; a single page scroll adapts to the agent panel. Legacy endpoints keep their meaning. Application automation is allowed when explicitly triggered, marking `applied` only after real portal confirmation.
- Analysis replaces the map with a full-screen view, leaving room for the toolbar. It starts with the shared map scope; national, department, sector and title-rank filters affect Analysis only. Personal inbox actions do not change market counts. SQL is explicitly global. Análisis has no offer comparison tab; keep matching evidence available through the agent tools. Saved views store relative filters. Mi CV is reached from Settings (`/ajustes#perfil`), without a primary rail button, and edits factual trajectory data (`cv_master.json`). Historical target CVs remain hypothetical and must never be exported as real CVs. Do not create another target-selection mechanism.
- Offers appear in a floating tray, resizable from the top handle, with internal scroll. Cards keep a compact height even with few offers. The tray also exposes compact icons to toggle favorites and hidden offers. Cards expose only favorite and archive actions; no application checkbox or p shortcut.
- In the map and Analysis details, Nivel and Portal appear in the facts grid, not next to the area. The map card title remains a direct link to the original offer.
- The company may show a discreet `⌖` icon that opens an external Google Maps search (company + location). Do not turn it into an API integration or auto-draw sites on the map.
- The filter panel has portal and competency selectors; both reuse the API filters and stay in sync with the map.
- In the map detail popover (`MapJobPopover`), `✓` (Postulé) and hide (eye icon) sit next to the close `X` at the top-right; there is no bottom action bar (`Me contactaron` lives in Mi búsqueda).
- Maintenance (`system.py` `run_maintenance`): closed `TASKS` include `repair_data`, `expire_stale`, `check_applications`, `market_snapshot`, `backup`, `deduplicate_jobs` (cross-portal/district merge within 30 days, same geo bucket), and `compact_db` (prunes redundant `job_observations`, clears old `job_sources.raw_payload`, deletes orphaned `job_market_classifications`, and runs `VACUUM` after automatic backup).
- Descriptions render with the local Markdown renderer. Never use `dangerouslySetInnerHTML` with external content.

## Product focus

Radar prioritizes market analysis: demand by role and location, skills, published salaries and capture coverage. Core actions (filtering, refreshing, tracking, importing a CV, and managing company exclusions) must work without AI. Keep offer comparisons and interview synthesis available to clients through existing tools rather than adding permanent controls or dedicated tabs. Prioritize changes that make market figures easier to interpret: scope, denominator, missing data and sample coverage.

## Connect an external agent via MCP

When the user asks you to connect to Radar, check whether the current client already exposes the `radar` MCP server. If available, call `health` first. If not configured, follow [the client setup guide](docs/mcp.md#connect-a-client): use **Ajustes → Clientes MCP** or run `radar mcp config` to obtain the local stdio command. Install only with the user's approval, or give them the snippet and ask them to restart the client. This file is a guide, not a connection; the client must support local stdio MCP. The internal agent can stay off.

Default to read-only. Confirm the market, geography and date range for market questions; use `analyze_market` for totals and `search_saved_jobs` for examples. Report counts as Radar's captured sample, not all vacancies. Do not enable writes or disclose full CV data without explicit authorization. See [MCP permissions](docs/mcp.md#independent-permissions) and [the client skill](docs/skills/radar/SKILL.md).

## Tools and agent contracts

- Register new tools in their domain module with the decorator from `tools/registry.py`; if it writes, `write=True` (it appears as a confirmation card). Add it to the table in `docs/agent.md`, regenerate the skill (`radar skill export --out docs/skills`) and cover it in `tests/test_tools.py`.
- Each chat tool costs tokens on every message: set `chat=False` for MCP-only tools, keep descriptions short, and put heavy rarely-used tools in a `TOOL_GROUPS` group.
- Do not expose free-form SQL against writable data to the chat; any tool that triggers job applications or external portal actions must declare `write=True` (explicit user confirmation).

## Change workflow

1. Check `git status`; keep existing changes that are not part of the task.
2. Edit source; never edit `frontend/out`.
3. For visual changes run `cd frontend && npm run build`.
4. Run `git diff --check`, `pytest`, `ruff check` (and `npm test`, `npm run lint` for the frontend).
5. Review the diff.
6. Document behavior changes in the matching doc (`README.md` or `docs/`), and in `help.md` if user-visible.

## Verification commands

```bash
# From repository root
.venv/bin/pytest
.venv/bin/ruff check
git diff --check

cd frontend
npm run lint && npm test && npm run build
```

The build must exit 0 without new warnings. If Autoprefixer flags alignment values, prefer `flex-start`/`flex-end`.
CI (`.github/workflows/ci.yml`) runs Python 3.11, 3.12 and 3.14 on Linux, the frontend job and an informational dependency audit. Do not use POSIX-only APIs without an `os.name` guard: the code must run on Windows.

## Limits and safety

- Application automation is allowed when triggered by the user, subject to safety boundaries: never bypass CAPTCHAs or anti-bot challenges, never auto-submit unconfirmed sensitive fields (e.g. DNI) or credentials, never store portal secrets in the repo, and only mark `applied` after real portal confirmation.
- Never delete historical offers or modify `jobs` to hide personal state; use the status/favorites tables and endpoints.
- Keep coordinate inference approximate and never present it as an exact location.
- Target CVs are hypothetical: never present or export them as a real CV. The real profile, target CVs and photo live outside the repo (`~/.local/share/radar/`); never version them.
- Never use an LLM to silently decide scores, competency levels or offer validity.
- Schema changes go in `src/radar/db/schema_sqlite.sql` (and in `_ensure_runtime_schema()` if they must apply to existing databases); never delete the `.db` file. See `docs/database.md`.
