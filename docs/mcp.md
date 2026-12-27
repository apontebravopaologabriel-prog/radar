# MCP server (optional)

Radar works without either agent. The optional internal chat understands the current screen and can propose operations in Radar. The MCP server gives an external client access to Radar's data so that it can combine it with its own notes, documents or calendar. MCP does not need the app window, the internal agent or Radar's LLM key. The external client controls the model and what it sends onward.

## Connect a client

1. Open **Ajustes → Clientes MCP** (`/ajustes#mcp`) and choose your client.
2. Copy the snippet or command. For Claude Desktop, Cursor and Gemini CLI, you can also install after confirming. Choose **Otro cliente** for generic stdio JSON.
3. Restart the client and run `health` to check the connection.

Automatic installation preserves other servers and the existing Radar environment settings, saves a `.radar-bak`, and replaces the file atomically.

```bash
radar mcp config                     # show snippets and destinations
radar mcp install cursor             # also claude_desktop or gemini_cli
```

For other clients, use the portable stdio form (adjust the path; bundled Windows installs use `radar-mcp.exe`):

```json
{
  "mcpServers": {
    "radar": {
      "command": "/path/to/Radar/.venv/bin/radar-mcp"
    }
  }
}
```

If the app uses a custom database, pass the same `RADAR_DB_PATH` to the client process. Keep stdio local. Add the generated [Radar skill](skills/radar/SKILL.md) to teach the external agent what the tools return and how to interpret them.

## What the market numbers mean

Radar keeps historical listings. An offer stored in SQLite, or even marked active internally, is not necessarily in the current market view. The default external scope is **Industrial Engineering (`industrial_engineering`), the last seven Lima calendar days including today**, not all rows in the database. Search and analysis use published dates, eligible canonical offers, market relevance, and personal inbox exclusions. An offer whose portal status is unknown may still be visible; visible does not mean independently confirmed open.

`search_saved_jobs` returns up to 8 offers by default; pass `limit` to request up to 30. It reports rows returned, not a market total. Pass `next_offset` as `offset` with unchanged filters until it is null. For personal triage, `triage="eligible"` retains compatible and unresolved offers; `triage="all"` also includes conflicts and their reasons. Omit `triage` for normal market discovery. Read the saved conditions without contact details using `get_my_cv(preferences_only=true, market_id=...)`; specify the same market as the search because this tool otherwise uses the active career. `analyze_market` reports `offers_in_scope` independently of personal inbox status, with an inclusive `published_from` / exclusive `published_before`. Request `roles` for title rank, explicitly monthly PEN minimums, experience and skills, or `departments` for inferred geographic coverage. Salaries report coverage and group the midpoint of each published range by currency and stated period; an unknown period is not monthly. Sources can overlap for cross-postings. Do not use this sample as a count of all stored offers or all Peru vacancies.

Pass `market_id` (e.g. `sistemas_software`) or `max_age_days` on a query to change its scope without affecting the desktop or the next call. Set `RADAR_MCP_DEFAULT_MARKET` and `RADAR_MCP_MAX_AGE_DAYS` (1–365) in the client entry to change the server's defaults. `radar://markets` lists available IDs. Favorites, applications, processes and direct offer lookups are not restricted to the current market window.

## Independent permissions

Default connections expose 11 read tools. The client's MCP permissions are independent of the chat setting in Radar. Read-only here means the client cannot invoke Radar's write tools; it does **not** mean the data is public or safe to send onward.

- For inbox triage, prefer `RADAR_MCP_ALLOW_INBOX_PROPOSALS=1`. This exposes only `propose_inbox_action`: up to 12 exact offer IDs for `unstar`, `hide`, `restore` or `applied`. It does not execute the action. Open the one-hour approval link in Radar and review the offers; a changed inbox invalidates the proposal. `applied` means the user already sent the application, never a recommendation or an automated submission.
- To expose the direct write tools, add `"env": {"RADAR_MCP_ALLOW_WRITES": "1"}` to that client's `radar` entry and restart. This enables `favorite_job`, `change_inbox`, `track_job_application`, `update_process`, `manage_company_veto`, `import_job_url`, `update_profile_fields` and `update_cv`. Calls execute directly; only enable them in clients that ask before each write. Existing connections that used writes also need this opt-in after upgrading.
- `run_readonly_sql` is not exposed by default. Advanced clients can add `RADAR_MCP_ALLOW_SQL=1` to their `env`. Queries are global (not scoped to the map) and return at most 50 rows. Prefer typed market tools.
- `get_interview_dossier` returns the offer, relevant evidence and gaps, without private tracking notes or the full CV. Use `include_full_cv=true` or `get_my_cv` only when the task needs full trajectory data and the user consents.
- Older clients can temporarily enable `RADAR_MCP_ALLOW_LEGACY=1` to restore the six retired names (`get_today_feed`, `find_jobs_near`, `get_market_breakdown`, `get_skill_demand`, `get_salary_stats`, `get_place_profile`). This is independent of write and SQL permissions.

## Workflows

- **Favorites inbox (★):** `list_favorites` returns saved offers outside the archive from any market, with a seven-day default. Pass `max_age_days=null` to remove that limit. `preferred=true` («Condiciones verificadas») is an optional strict filter for saved Radar priorities and required education. It can omit jobs with missing pay or hours. It neither authorizes nor gates submissions. For discovery including unresolved conditions, use `search_saved_jobs(triage="eligible")`. Closed offers can still be starred; check `application_status`. Follow `next_offset` for more and call `get_job_details` only for offers you need to review.
- **Market discovery:** `search_saved_jobs` supports a place, approximate radius (`near`, `radius_km`) or fit sort (`sort="fit"`, falling back to recency when the reference score is unavailable). Fit sorting uses the reference-career score; the optional `/hoy` command uses personal priorities too. Use `get_job_details` by ID or exact saved URL, and `compare_jobs` for a compact shortlist of 2–4 offers.
- **Interview prep:** call `get_interview_dossier` with a known offer ID, exact saved URL, title or company (including historical offers). If there is more than one match, choose an ID before preparing. Radar does not choose an output folder for the client.
- **Next steps:** `list_active_processes` lists open processes by date, including those without a linked offer, without their private notes. Use `list_job_applications` separately for application history.
- **Company exclusions:** `list_company_vetoes` omits private reasons unless explicitly requested (`include_reasons=true`). Only on explicit request, call `manage_company_veto(name, action="exclude", reason=...)` or use `action="restore"` with the listed name. A false `removed` means no matching veto was found. Refresh an already open map after external changes. Exclusions do not change market analysis.
- **Follow-up with opt-in writes:** for an explicit request call `update_process(target="Compras Acme", stage="interview", due_date="mañana", due_time="10:00", meeting_mode="Meet")` directly. No list or verification call is necessary. `target` accepts a process ID, job ID or words from the original or edited title/company, including unlinked processes. Only active processes and submitted applications qualify. Ambiguity returns up to eight candidates without writing; ask which one and retry by ID. No match never creates a job. Pass `contact`, `assessment`, `interview` or `offer` to move stages, or omit the stage to edit an existing process. Omitted fields are preserved; `notes` appends. Dates are YYYY-MM-DD, `hoy` or `mañana`, times are HH:MM in Lima. `url` is the process link, not the original listing. The desktop receives a revision after commit. Restart each client after updating Radar; keep the stdio connection open between requests.
- **Application history:** keep `track_job_application` for submission, rejection, archive, batch and legacy status writes. `responded` cannot distinguish contact from assessment; read `list_active_processes` or `get_job_details` → `your_tracking.stage` for the current stage. Use `list_job_applications(compact=true, query=...)` for an inexpensive history lookup.
- **Market analysis:** use `analyze_market` with only the requested sections, e.g. `sections=["skills", "salaries"]`. Report filters and distinguish missing data from confirmed results. The discovery inbox and the market sample can differ by personal tracking state. For history, call `analyze_market(sections=["monthly", "matrix", "sources"], geo_scope="lima_callao", published_from="2025-10-01", published_to="2025-10-31", include_inactive=true)` with the actual dates. Both dates are inclusive Lima calendar days, overriding `max_age_days` (up to 366 days per call). Repeat with identical filters for the reference period. `monthly` reports publication cohorts, distinct employers and midpoint medians for explicit monthly PEN pay. Area and skill lists are capped by `limit`; absence from a top list is not zero. Divide `matrix` mentions by each row's offers. `global_capture` describes all searches, not just the selected segment. Check sources and coverage before interpreting differences. No SQL or write permission is needed.

The server also provides `health`, help and schema resources, and prompts for setup, market analysis and learning. Neither interface sends messages or submits applications. Capture and maintenance remain internal app/CLI operations.
