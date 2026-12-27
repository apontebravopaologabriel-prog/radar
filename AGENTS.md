# Radar: guide for coding agents

Radar is a local career intelligence app for Peru. Prioritize interpretable market figures: scope, denominator, missing data and sample coverage. Filtering, refresh, tracking, CV import and company exclusions must work without AI. Use Spanish for UI, help and agent voice; English for code, new comments and technical docs.

Before changing behavior read [README](README.md), [architecture](docs/architecture.md), [operations](docs/operations.md), then [troubleshooting](docs/troubleshooting.md) for runtime issues.

## Code map

- `src/radar/`: `api.py` and `routers/` expose FastAPI; `app.py` starts the desktop. `db/` owns SQLite. Keep career rules in [packs](docs/careers.md), never in Python. Add cities to `_CITIES` in `geolocation.py`; a bare country is not a city.
- `capture.py` and `refresh.py` coordinate scheduled and interactive capture. Keep failures isolated by [source](docs/data-sources.md); default sources include Computrabajo (native HTTP), Bumeran, Empleos Perú and configured JobSpy sites. Keep maintenance tasks closed, confirmed and backed up.
- `frontend/components/RadarClient.tsx` coordinates views; `radar/` owns selection, listings, actions, cards and details. `AnalysisView.tsx`, `ProcessesView.tsx`, `settings/` and `agent/` own their screens. Never edit `frontend/out/`; the static export and MapLibre worker are built by npm.

## Desktop interface contracts

- `/radar` opens on Lima/Callao Districts. Keep a full-bleed map, floating tools and monochrome graphite. No green accents, permanent top/bottom bars, zoom controls, attribution badges or ranking panel. Use compact collision-managed `District · count` labels and a complete selector.
- Radar floats bottom-right. Require a district, allow the selector to open upward and use a compact 2/5/10 km select. Salary uses optional From/To inputs without presets. Portal and competency selectors share API filters with the map.
- The offer tray resizes from the top, scrolls internally and toggles favorites/hidden. Keep cards compact: linked original title, favorite and archive only, no application checkbox or `p` shortcut. In `MapJobPopover`, Postulé and hide sit by the top-right close button, not in a bottom bar.
- Map and Analysis details put Nivel and Portal in the facts grid. `⌖` may open a Google Maps company/location search, not an API or exact worksite. Render external descriptions with safe Markdown, never `dangerouslySetInnerHTML`.
- Analysis replaces the map, leaving toolbar space. Share map filters; national, department, sector and title rank are Analysis-only. Save relative filters. Keep comparisons and interview synthesis in tools, not extra tabs. Access factual Mi CV only through `/ajustes#perfil`; no second target selector.
- Mi búsqueda (✓) shows response-driven processes above 20 recent submissions with one page scroll. Company and role suffice; linkage is optional. Actions live in row details; “Me contactaron” opens a confirmation form. Preserve legacy endpoints.
- Chat exists only when enabled (otherwise only Settings). Preserve floating and pinned modes and `radar:open-job` links. Register commands once in `commands.ts`; local commands spend no tokens.

## MCP and chat

When asked to connect, check for the `radar` MCP server and call `health` first. If absent, follow [client setup](docs/mcp.md#connect-a-client) via Ajustes → Clientes MCP or `radar mcp config`. Install only with approval or share the snippet and request a client restart. The client must support local stdio; internal chat can stay off.

Default to read-only. Confirm market, geography and dates. Use `analyze_market` for totals and `search_saved_jobs` for examples. Report Radar's sample, not all vacancies. Never enable writes or disclose the full CV without authorization. See [permissions](docs/mcp.md#independent-permissions) and the [client skill](docs/skills/radar/SKILL.md).

Register tools in the domain module via `tools/registry.py`. Declare `write=True` for mutations and external actions (explicit confirmation), `chat=False` for MCP-only tools. Keep descriptions short; group heavy tools in `TOOL_GROUPS`. Never offer writable SQL to chat. Update the [tool catalog](docs/agent.md#tool-catalog), regenerate `radar skill export --out docs/skills` and cover changes in `tests/test_tools.py`.

## Change workflow

1. Check `git status`; preserve unrelated edits. Edit source, not generated output.
2. Update the matching doc and `src/radar/help.md` for visible behavior. The agent explains Radar only from `get_help`.
3. Run the [verification commands](docs/operations.md#verification) and review the diff. Build visual changes without new warnings; prefer `flex-start`/`flex-end` for Autoprefixer. Keep Windows support; guard POSIX-only APIs with `os.name`.

## Limits and safety

- Application automation requires an explicit trigger. Never bypass CAPTCHAs or anti-bot challenges, auto-submit unconfirmed sensitive fields or credentials, or store portal secrets in Git. Mark `applied` only after real confirmation.
- Never delete historical offers or modify `jobs` for personal visibility. Use status/favorites tables and endpoints. Personal actions must not change market counts. Locations are approximate. SQL analysis is read-only and global.
- Keep the [factual CV](docs/cv.md), photo and hypothetical target CVs outside Git. Never export targets as real history. Never let an LLM silently decide scores, competency levels or offer validity.
- Change `src/radar/db/schema_sqlite.sql` and `_ensure_runtime_schema()` for existing databases. Never delete the database. See [database](docs/database.md).
