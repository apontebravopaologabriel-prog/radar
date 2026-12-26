# Operations

All paths assume the repository root directory. Data lives in `~/.local/share/radar/` (or next to
`RADAR_DB_PATH`); logs live in `~/.local/state/radar/`.

## Install

For a source install, use `python3 instalar.py` on macOS/Linux or `py -3.12 instalar.py` on Windows 10/11 x64. It creates a local virtual environment, installs Radar (including desktop and JobSpy extras on Windows), runs `npm ci` and the static build, then starts `radar-app`. Use the virtual environment's `radar-app` directly for subsequent launches. Keep the project folder in place. No global Chromium or SQLite installation is needed. On macOS the default browser opens; the Windows installer uses WebView2 and needs neither Python nor Node installed separately.

Manual alternative: use Python 3.11+ and Node 22 with npm. The commands below include development tools. For a user-only install, `python -m pip install -e .` is sufficient. The environment file is optional.

On Windows, after extracting the source ZIP, run in PowerShell at the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[desktop,jobspy]"
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\radar-app.exe
```

On Linux or macOS:

```bash
cp .env.example .env
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest
cd frontend && npm ci && npm run build      # produces frontend/out (gitignored)
```

No external service is needed. SQLite is created on first use.

## Environment variables

| Variable | Default | Effect |
| --- | --- | --- |
| `RADAR_DB_PATH` | `~/.local/share/radar/radar.db` | Database path (also accepts `sqlite:///path`). All local files live next to it |
| `RADAR_API_HOST` / `RADAR_API_PORT` | `127.0.0.1` / `8100` | API bind address |
| `RADAR_API_ALLOW_ORIGINS` | localhost:3000, 127.0.0.1:3000 and :8100 | CORS origins |
| `RADAR_ALLOWED_HOSTS` | empty | Extra `Host` names the API accepts (besides localhost and `RADAR_API_HOST`), e.g. a Tailscale name. Other hosts get 403 (DNS-rebinding guard) |
| `RADAR_STATE_DIR` | OS state folder (`~/.local/state/radar`) | Logs (`refresh.log`) |
| `RADAR_SECRETS_BACKEND` | `auto` | `file` (0600 file), `keyring` (OS credential store) or `auto` (keyring on Windows only) |
| `RADAR_INTERNAL_SCHEDULER` | `1` | `0` disables the in-process scheduler (it is off anyway when the systemd timer exists) |
| `RADAR_FRONTEND_DIR` | `frontend/out` (or the bundled copy) | Static frontend folder |
| `RADAR_PDF_FONT` | unset | Folder with `regular.ttf`, `bold.ttf`, `italic.ttf` for the CV PDF |
| `RADAR_ACCESS_TOKEN` | unset | Enables the access key for `/api/*` (see Remote access) |
| `RADAR_CAREER` | `industrial_engineering` | Default career pack when none is stored |
| `RADAR_JOBSPY_SITES` | `indeed,linkedin` | Scheduled, exhaustive and in-app searches use only the listed supported sites when JobSpy is installed. An empty list disables both. |
| `RADAR_LINKEDIN_COOLDOWN_HOURS` / `RADAR_LINKEDIN_DETAIL_LIMIT` | `1` / `10` | LinkedIn 429 cooldown; LinkedIn detail pages fetched per search (second phase) |
| `RADAR_COMPUTRABAJO_COMMAND` / `_ARGS` | unset | Optional legacy MCP command/arguments; default capture uses native Python HTTP |
| `RADAR_COMPUTRABAJO_ENABLED` | `1` | `0` pauses Computrabajo in the refresh |
| `RADAR_COMPUTRABAJO_DETAILS` | on | `0` skips the per-offer detail call (fast tests) |
| `RADAR_MAX_AGE_DAYS` | `10` | Freshness window of the refresh script |
| `RADAR_STALE_AFTER_DAYS` | `45` | Days unseen before an offer is deactivated |
| `RADAR_LIVENESS_CHECK_LIMIT` | `150` | URLs visited per refresh to detect closed offers |
| `RADAR_LIMA_LIMIT` / `RADAR_CITY_LIMIT` | `50` / `25` | Base per-step result limits. Computrabajo, Indeed and Bumeran request double the base; LinkedIn uses half (guest endpoint, 429-prone) |
| `RADAR_CITIES` | empty | Comma list of extra cities for scheduled/exhaustive capture, e.g. `Arequipa,Trujillo`. Does not disable pack-defined national searches. |
| `RADAR_MCP_TRANSPORT` | `stdio` | MCP transport |
| `RADAR_MCP_DEFAULT_MARKET` | `industrial_engineering` | Default classification market for the external MCP |
| `RADAR_MCP_MAX_AGE_DAYS` | `7` | Default Lima calendar window for MCP market queries (1–365) |
| `RADAR_MCP_ALLOW_LEGACY` | off | Set to `1` to restore older MCP search and analysis tool names during migration |
| `RADAR_MCP_ALLOW_INBOX_PROPOSALS` | off | Set to `1` to let an external client prepare inbox batches for explicit approval in Radar |
| `RADAR_MCP_ALLOW_WRITES` | off | Set to `1` in a trusted MCP client's server environment to expose write tools |
| `RADAR_MCP_ALLOW_SQL` | off | Set to `1` to expose global read-only SQL to that MCP client |

## Ingestion

Search runs retain the actual query and a JSON `context` (requested source, location, limit,
freshness window, reference market and requested markets). Failed/timed-out downloads are recorded
even when no offer is stored. Legacy `batch` rows remain unchanged; missing context is not invented.
Network deadlines bound fetching only: a late download cannot call ingestion. Local classification and
writes finish in the foreground. A failed batch rolls back job/source writes while retaining diagnostics.

Portal URL and nonempty portal ID resolve identity before a title/location fingerprint. Changed titles,
locations and URL aliases retain job ID and personal state. Distinct IDs and URLs on the same source
are separate publications even when title/company/location match. Conflicting source identities fail
for review. Missing descriptions retain the previous text with an observation flag; absent title,
company and location fields do not erase known values. Historical orphan records are not auto-merged.

```bash
.venv/bin/radar ingest --source computrabajo --query "practicante de procesos" --location Lima --limit 10
# shorthand installed by the package (same arguments, no subcommand):
ingest-radar --source computrabajo --query "practicante de procesos" --location Lima --limit 10
# bounded capture modes (regular, incremental, districts, deep); interrupted runs resume within 24 h:
.venv/bin/radar refresh --mode districts
```

- `radar refresh --mode` (and ↻ or Settings → Search → Tipo de actualización) supports `regular` (market + 8 rotating Lima/Callao districts + rotating national queries), `incremental` (2-day window, smaller per-step budget), `districts` (all 50 Lima/Callao districts on Computrabajo, rotating families), `regions` (departments), `global` (international remote) and `deep` (all 50 districts and all pack national queries). Scheduled runs always use `regular`. Interrupted runs store a 24-hour checkpoint in `app_settings` and resume at search boundaries when repeated with the same mode and scope.
- Card discovery runs before detail downloads for Computrabajo, Empleos Perú and LinkedIn: cards outside the freshness window are discarded before fetching details, and unchanged cards checked within 3 days reuse stored details instead of re-downloading. HTTP 403/429 responses are recorded explicitly (`restricted`) without masking them as empty results.

- Computrabajo reads public result cards and detail pages over native HTTP by default. The optional legacy
  MCP transport calls `get-job-detail`. A failed detail request keeps the card and does not interrupt the batch. Relative dates ("Hace 2 días",
  "Hoy", "Ayer") are parsed so fresh offers are not dropped.
- JobSpy (Indeed, LinkedIn) installs in the main environment: `pip install -e '.[jobspy]'` (imports verified on Python 3.14
  with NumPy 1.26.3 and inside the packaged app). Use a separate environment only if that install fails on your Python.

  ```bash
  .venv/bin/radar ingest --source jobspy --query "practicante ingeniería industrial" --location Lima --limit 10
  ```

- `--max-age-days` defaults to 14 on the CLI; the web UI defaults to 7 and offers 14, 30 and 90. Search
  results without a date, in the future or out of range are discarded before ingestion and counted.
  Stored historical offers remain; direct file imports use their separate admission path.

### Assisted import (authorized files, independent of connector availability)

For LinkedIn, Bumeran, Laborum, Empleos Perú, Hiring Room or a corporate page, prepare a CSV/JSON:

```text
title,company,url,location,description,work_mode,salary_min,salary_max,salary_currency,salary_period,application_status,application_checked_at
```

Optional extra columns: `published_at`, `hours_per_week`, `schedule_text`.

```bash
.venv/bin/radar import-jobs --source linkedin --file offers.csv
```

Radar normalizes, classifies, deduplicates, extracts salary from text and keeps the original URL. No password,
cookie or account automation. Re-import a row to update it; history is kept.

### Company lookup for recent offers

Download the [SUNAT reduced RUC ZIP](https://www.sunat.gob.pe/descargaPRR/mrc137_padron_reducido.html), then run:

```bash
python -m radar.company_registry path/to/padron_reducido_ruc.zip
```

The command reads active, canonical offers from Radar's 14-day publication window, scans the ZIP without extracting it, and refreshes `<database>.companies.json` beside SQLite. Add `--all-history` to check every canonical offer, including closed and expired ones. Use it for a one-time backfill or after installing a new ZIP to refresh historical records. A default 14-day refresh keeps previously checked names outside that window. Anonymous labels are left alone. It links a unique exact corporate name first, then a unique match after normalizing a legal suffix if the types do not conflict. If SUNAT explicitly lists two legal names on the same row, both can match that RUC. Country variants, word matches, spelling similarity and ambiguous names can produce up to three candidates, but never assign an address, size or REMYPE status by themselves. The download is not needed by the running app. Refresh the snapshot after a new capture if you want coverage for new employers.

To keep a verified alias, add the exact posted company name and confirmed corporate RUC to `<database>.company-aliases.csv` beside SQLite (or pass `--aliases path/to/aliases.csv`). Use `name,ruc` columns (and optionally `source`), and confirm with a primary source before adding a row. The next import checks that the RUC is active in SUNAT, keeps the alias even when no offer with that name is visible, and reuses it for future offers.

To check new names automatically after focused and scheduled captures, keep the official ZIP beside the SQLite file as `<database>.sunat.zip`. Radar scans only when there are names not yet checked, records negative results too, and makes no network requests for this step. It adds matches and review candidates without loading the ZIP on search or in the frontend. Changing the ZIP or verified alias CSV requires rerunning the full command to recheck previously seen names. New large-company or REMYPE evidence comes from that full run, not the offline lookup.

Large-company evidence uses 2025 annual individual SMV income reported in PEN, above 2,300 UIT. Companies absent from the SMV data (or reporting in a different currency) remain unknown, not small. If the SMV endpoint is unavailable, `--skip-smv` builds a SUNAT-only snapshot. For current REMYPE accreditations verified in the [MTPE public checker](https://apps.trabajo.gob.pe/consultas-remype/app/), pass `--remype path/to/checked.csv` with a `ruc` header, one accredited RUC per row. No automated REMYPE lookup or inference from missing records. Pass the same reviewed file on refresh to retain those signals. A fiscal address is never used as the worksite or as map geometry.

## Profile and events

```bash
.venv/bin/radar profile --name "Name" --area "Procesos" --location Lima --skill Excel=advanced --skill SQL=intermediate
.venv/bin/radar career-event --type course --title "PostgreSQL course" --started-on 2026-09-11
```

Saving the profile recalculates scores of active offers. Events never delete earlier versions. Settings →
Profile and the agent edit the same data (see [cv.md](cv.md#profile-editing)).

## Data maintenance commands

| Command | Effect |
| --- | --- |
| `radar repair-data` | Recompute work mode, sector, salary, schedule for older rows |
| `radar audit-data` | Report duplicates, per-source links, area integrity, commercial titles |
| `radar expire-stale --days 45` | Deactivate offers no source has seen in N days (history stays) |
| `radar check-applications --limit 150 --recheck-after-days 3` | Visit active URLs; 404/410 → `closed`; 401/403 (anti-bot) → `unknown`, never assumed closed. Reliable mainly for LinkedIn |
| `radar market-snapshot` | Store dated market totals, areas and skills |
| `radar backup` | Consistent copy (SQLite backup API) in `backups/`, keeps the last 3 |
| `radar skill export --out docs/skills` | Regenerate the agent skill |

The agent offers the same through `run_maintenance(task)` (closed list: `backup`, `repair_data`, `expire_stale`,
`check_applications` up to 60 links, `market_snapshot`, `deduplicate_jobs`, `compact_db`). Run a backup before reclassifying or repairing (`deduplicate_jobs` and `compact_db` create one automatically).
`update_cv` keeps `cv_master.json.bak-<date>` (last 5). `get_system_status` summarizes database size,
integrity, offers by tier, last capture and timer.

## Run as a desktop app (any OS)

`radar-app` (or `python -m radar.app`) starts the API, opens the interface in its own window when `pywebview` is
installed (WebView2 on Windows) or in the default browser otherwise, and runs the in-process scheduler. If Radar is
already running on the port it only opens the window. `radar-app --smoke` starts on a free port, checks health, the
frontend and the MCP tools, and exits.

## Scheduled refresh

Open **Ajustes → Actualizaciones** (`/ajustes#actualizaciones`) to check the scheduler and change the interval. The UI uses `GET /api/refresh/schedule` and `PUT /api/refresh/schedule` with `{"days": 7}` (integer 1–30; 0 disables automatic runs). The backend selects the existing user timer or the internal scheduler. Only the explicit save action changes the interval. A manual refresh has its own market selection and does not change the schedule.

The optional JSON setting `capture_market_ids` selects scheduled markets, for example
`["industrial_engineering", "sistemas_software"]`. Without it, capture uses the reference career.
Multi-market plans interleave queries and deduplicate identical source/query/location steps while
retaining every originating market. Manual refresh records its requested markets separately.
The internal scheduler records `refresh_last_attempt_at` and `refresh_last_status`; only complete
success updates `refresh_last_at`. Successful and partial captures update `refresh_last_completed_at`,
which controls the next full-market capture. Partial captures keep their warning without repeating the
entire market every 15 minutes. Complete failures in the internal scheduler back off for 15 minutes.
The systemd path persists its result in `RADAR_STATE_DIR/scheduled-capture.json`, retries full failures
after one hour, and honors the configured interval after successful or partial completion.
A shared file lock in `RADAR_STATE_DIR` prevents overlap between the timer, internal scheduler, app refresh (including exhaustive capture) and `radar refresh`. Keep `RADAR_STATE_DIR` the same for those entry points. The scheduler defers if the lock is held, without recording a failed capture; a manual request reports that another capture is running.

The capture itself is `radar refresh [--cities A,B] [--max-age-days N] [--no-computrabajo]` (`src/radar/capture.py`):
cross-platform, driven by the active career pack (`market_queries` for Lima, `queries` for extra cities).
Who triggers it depends on the platform:

| Platform | Trigger |
| --- | --- |
| Linux with the systemd timer installed | `radar-refresh.timer` → `scripts/radar-refresh.sh` → `radar refresh --scheduled` (log in `refresh.log`) |
| Windows, macOS, packaged app, Linux without the timer | The in-process scheduler (`scheduler.py`): checks every minute, runs when `refresh_every_days` (default 7, 0 = off) has elapsed since `refresh_last_completed_at` (falling back to `refresh_last_at`), and 2 minutes after start if overdue. Only runs while Radar is open. `set_refresh_schedule` changes the interval |

The rest of this section describes the capture and the systemd flow.

`scripts/radar-refresh.sh` runs as the user service `radar-refresh.service`, fired by `radar-refresh.timer`
at the configured interval, five minutes after boot,
and hourly (`OnCalendar=hourly`, `Persistent=true`). These are lightweight due checks. An actual
capture starts only after the persisted interval has elapsed. The user service uses `Nice=10`,
`CPUWeight=20`, and `SuccessExitStatus=2`. CLI exit codes are 0 for success or a scheduled skip,
2 for partial source coverage, and 1 for total source failure or any maintenance/backup failure.
Partial coverage remains visible in the log. It:

1. Runs a small rotating national batch for packs that define `national_queries`, then the Lima market queries and optional extra cities. Industrial Engineering covers entry-level and leadership titles in operations, production, logistics, quality, maintenance and projects, as well as analysis, planning and improvement. Sources include Computrabajo, Bumeran, Empleos Perú and configured JobSpy sites (Indeed and LinkedIn, no login).
2. Downloads source data in spawned workers with a three-minute limit. A timed-out worker is terminated
   before starting the next search. Database writes and maintenance stay in the main process.
   Two consecutive HTTP 403 responses pause that source for the rest of the capture; other sources continue.
3. Uses a 10-day window so weekly runs overlap. It never filters by salary.
4. Runs `repair-data`, `expire-stale` and `check-applications`, saves the market snapshot and finishes with
   `radar backup`.

```bash
systemctl --user status radar-refresh.timer
systemctl --user list-timers radar-refresh.timer
tail -f ~/.local/state/radar/refresh.log
systemctl --user disable --now radar-refresh.timer     # pause
systemctl --user enable --now radar-refresh.timer      # resume
```

Change the frequency from the agent (`set_refresh_schedule(days, on_boot)`: 1–30 days, 0 disables, Linux with
systemd only) or edit `~/.config/systemd/user/radar-refresh.timer`, then `systemctl --user daemon-reload` and
`systemctl --user restart radar-refresh.timer`.

### Coverage beyond Lima

Manual and scheduled Industrial Engineering updates rotate four national queries per week on Computrabajo and Bumeran, without a location suffix. The exhaustive capture runs the entire national list. National jobs include operations, supervision, mining, plant management and logistics; the combined capture remains an uneven sample, not a census. Set `RADAR_CITIES="Arequipa,Trujillo"` for additional scheduled/exhaustive searches (Industrial uses the first four regional queries instead of internship queries). The Districts map stays Lima/Callao; select **Análisis → Todo el Perú** to explore the national data. City and department locations use approximate centroids.

### Focused refresh (agent and MCP)

`refresh_market(place, limit)` (asks confirmation) pulls offers biased to a district or city in the
background (several minutes); `get_refresh_status()` reports progress. JobSpy gets "District, Lima"; for
Computrabajo the district is appended to the keyword, so the result is biased, not limited, to the place.

### One-off exhaustive capture from chat

Ask the internal agent for an "ingesta exhaustiva". It proposes `exhaustive_market_capture` for confirmation,
then runs the normal capture pipeline in the background using all configured markets (or the active market if none
are configured), every pack query, a 10-day freshness window, and up to 200 results per Lima search on
Computrabajo/Indeed/Bumeran (LinkedIn uses 50, Empleos Perú 100; extra-city limits are half). JobSpy page rotation is disabled for that run.
It can take over an hour, depending on the number of queries
and source response times. `get_refresh_status` reports progress, new offers and errors. The final result splits successful, failed and skipped searches by portal; the same breakdown appears under **Settings → Search → Búsquedas por portal**. Empleos Perú treats an unsuccessful API and unusable HTML fallback as a failed search, not as a successful search with zero offers.
The capture also runs the usual quality checks, market snapshot and local backup. This one-off run does not change the timer,
configured markets, normal limits or future rotation. The chat uses tokens to understand the request and request
confirmation; downloading, parsing and storing offers happens locally and does not consume LLM tokens.

## Desktop launcher

`scripts/radar-launch.sh` (Linux only; on other systems use `radar-app` or the installer) (the `Radar` entry in the system menu): builds `frontend/out` if missing, starts the
API if it is not running (and restarts it when any `src/radar/**/*.py` is newer than the process), and opens
`http://127.0.0.1:8100/radar` as a standalone Chromium app (`--app`, separate profile in
`~/.local/state/radar/chromium`). The launcher runs the real Chromium binary directly
(`/usr/lib/chromium/chromium` when present) with GPU rasterization on, bypassing the Arch launcher's
`~/.config/chromium-flags.conf`: its `--disable-gpu` (common on NVIDIA setups) leaves no WebGL2, so
MapLibre never starts and the map renders blank — and forcing SwiftShader instead renders it on
the CPU at over 200 % of one core. Measured on an RTX 3050: real GPU ≈160 fps at idle, SwiftShader
≈60 fps. The API stays up when the window closes. Logs: `launcher.log`, `api.log`,
`frontend.log` in `~/.local/state/radar/`.

Manual API restart (new routes return 404 until then; also reload external MCP servers to see new tools):

```bash
pkill -f ".venv/bin/radar-api"
nohup .venv/bin/radar-api >>~/.local/state/radar/api.log 2>&1 &
```

## Optional application runner

Radar, its MCP server and manual tracking work without a browser automation runner. The desktop's **Mi búsqueda → Auto-postular** integration can use a separately installed, trusted `worker-assistant` executable. Set `RADAR_APPLY_RUNNER` to its absolute path. **Revisar lote** previews local favorites without calling the runner. **Confirmar y enviar** requests real submissions only for the reviewed IDs; if the batch is invalid, preview again. Never configure a runner you do not trust with personal application data.

## Saving application status and hiding offers

The offer tray has a local title and company search. The map's «Formación requerida o aceptada» filter reads saved descriptions at query time, so existing offers use the current parser without a backfill. The optional «Condiciones verificadas» filter is available through the favorites API or MCP with `preferred=true`. It checks the chosen reference-market conditions and required education, not permission to submit. The tray shows all saved favorites. Configure ranking from Settings → Search, choose the reference market and save. Fields are neutral until configured. Weekday and Saturday closing times are separate optional limits in the non-rotating schedule. Empty times impose no cut-off. AI and application tracking are optional and do not block setup. Reset conditions with «Sin condiciones» and save; role, area, location, level and modality fields remain independent.

Use the star for offers of interest that are not yet submitted. In **Mi búsqueda → Pegar enlace**, paste a public job URL to save it as a favorite or record an application you already sent. If the portal does not provide a title, add it manually. Recording a submission through import preserves any existing application progress and never applies on your behalf. The chat agent is not required.

Marking `✓ Postulé` records the application,
removes the offer from active map results and lists it in the personal progress view, without switching views.
Move it through
`Respondieron`, `Entrevista`, `Oferta` or `Cerradas` as events happen. If a recruiter responds, optional contact
and next-step details can be added under “Me contactaron”. Archiving is a separate, reversible
way to remove an offer from the map; it asks no reason. The map archive shows hides from the last seven Lima days; older offers stay hidden. Postulé removes the star in the same transaction. In Mi búsqueda, personal archive preserves the stage, while **Registrar rechazo recibido** records an explicit outcome. Hiding wins over the star:
an archived offer stays out of the active listings and ★ favorites until it is restored. `jobs` is never modified.

## Remote desktop access

To open the Radar interface from another computer, keep the Radar host on and reachable over a private network.

1. Install Tailscale on both computers (or use a Cloudflare tunnel).
2. Set a long unique key and bind the API only to the private interface:

   ```bash
   export RADAR_ACCESS_TOKEN='a-long-unique-key'
   RADAR_API_HOST=<tailscale-ip-of-the-pc> .venv/bin/radar-api
   ```

3. Open `http://<tailscale-ip>:8100/radar` in the remote desktop browser. The session cookie
   is `Secure` only over HTTPS; `tailscale serve` provides HTTPS.

Without `RADAR_ACCESS_TOKEN` there is no authentication: never expose the API beyond `127.0.0.1` that way, and
never bind `0.0.0.0` on a network you do not control. With the token set, both `/radar` and `/ajustes` show a login
screen. `RADAR_API_HOST` is added to the accepted `Host` names automatically; add other names (for example a
`tailscale serve` hostname) with `RADAR_ALLOWED_HOSTS`. See [security.md](security.md).

## Agent configuration

Open **Ajustes → IA** and enable **Agente interno** to set the provider, model and API key. Reasoning, spending limits, context and read-only mode are under **Opciones avanzadas**. Configure external clients separately in the MCP section.
The key is stored in `secrets.json` (`0600`), never in the database or the browser. Usage is counted in
`agent_usage` and the chat stops at the cap. DeepSeek model ids: `deepseek-flash` (V4.1 Flash) and
`deepseek-v4-pro`; `deepseek-v4-flash` is a legacy alias shown only if already stored. Flash uses low reasoning when set to Auto. Set the effort explicitly in Settings or with `/effort` for a different behavior. See [agent.md](agent.md).

## What to back up, and where

Everything personal lives outside the repository (and must stay out), in the data folder (`~/.local/share/radar/`,
`%LOCALAPPDATA%\radar` on Windows):

| Item | Back it up? |
| --- | --- |
| `radar.db` (offers, profile, applications, conversations, memory) | Yes, **as a snapshot from `radar backup`**, never the live file with its `-wal`/`-shm` |
| `cv_master.json`, `cv_imports/`, `careers/` | Yes (your real CV and custom career packs) |
| `secrets.json` (provider keys) | **No.** Keys are re-enterable; keeping them out of copies avoids leaking them |
| `backups/`, old `*.bak*` copies | These are the copies, not originals; prune the old manual ones |

Use **Ajustes → Datos → Crear respaldo** or `radar backup` to write a consistent copy to `backups/`. Radar keeps the last three copies. That
folder is on the **same disk**, so it protects against mistakes, not against losing the machine. For a real backup copy
`backups/` plus the CV files to another place: an external drive, or a cloud folder through an encrypted remote
(`rclone` with a `crypt` remote) because the data is personal. A mirror of `~/Documents` does not include this folder. The
installer's uninstaller never deletes the data folder. Restore and JSON/CSV export are not available from Settings.

## Verification

```bash
.venv/bin/ruff check && .venv/bin/pytest && git diff --check
cd frontend && npm run lint && npm test && npm run build
```

Manual logical backup: `sqlite3 ~/.local/share/radar/radar.db ".backup '/path/radar-$(date +%F).db'"`. Include
`cv_master.json`, `cv_imports/` and `careers/` in any backup. Do not edit the schema by hand; see
[database.md](database.md).

## First-run CV setup

Setup accepts local text PDF/DOCX drafts and requires review/confirmation before updating factual history.
Reopen import from Settings → Mi CV. Saving a CV never starts a search. The welcome screen saves the selected reference market independently of the profile. «Comenzar a buscar ofertas» starts one normal manual refresh for that market. «Explorar sin buscar ahora» skips that request; scheduled updates are independent. Use `/radar?inicio` to reopen setup, or Settings → Guía rápida (`/radar?guia`) to replay just the tour. WebView2 stores its browser profile under the state folder; do not share it. Imported originals are kept in `cv_imports/`; include them with the factual CV in backups. See [cv.md](cv.md).

## Default portal coverage

Scheduled capture now includes JobSpy (configured sites), Computrabajo, Bumeran and Empleos Perú, matching manual refresh. Bumeran and Empleos can be disabled with RADAR_BUMERAN_ENABLED=0 and RADAR_EMPLEOS_ENABLED=0. RADAR_EXTRA_SOURCES explicitly overrides the additional scheduled portal list; each query cycles through sources before advancing so one portal does not consume the entire beginning of the run. HTTP 403 is a source failure, never proof of zero offers, and is not bypassed.

## Capture coverage diagnostics

Manual refresh combines broad and short local queries and deduplicates shared steps across markets. The default request limit is 50 per local source/search and 25 for each national step; a portal can return fewer. In **Settings → Data → Consultar cobertura**, the last 30 days of completed, failed (including timeouts) and skipped searches are grouped by portal, requested place and query. Recovered totals can count a listing multiple times. New totals count creation, not demand. To check coverage among stored postings, use the department, title-rank and salary breakdowns in Analysis.
