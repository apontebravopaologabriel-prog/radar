# MCP server (optional)

Radar works without either agent. The optional internal chat understands the current screen and can propose operations in Radar. The MCP server gives an external client access to Radar's data so that it can combine it with its own notes, documents or calendar. MCP does not need the app window, the internal agent or Radar's LLM key. The external client controls the model and what it sends onward.

## Connect a client

1. Open **Ajustes → IA → Integración externa (MCP)** and choose your client.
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

## Independent permissions

Default connections expose 13 read tools. The client's MCP permissions are independent of the chat setting in Radar. Read-only here means the client cannot invoke Radar's write tools; it does **not** mean the data is public or safe to send onward.

- To expose the five write tools, add `"env": {"RADAR_MCP_ALLOW_WRITES": "1"}` to that client's `radar` entry and restart. This enables `favorite_job`, `track_job_application`, `import_job_url`, `update_profile_fields` and `update_cv`. Calls execute directly; only enable them in clients that ask before each write. Existing connections that used writes also need this opt-in after upgrading.
- `run_readonly_sql` is not exposed by default. Advanced clients can add `RADAR_MCP_ALLOW_SQL=1` to their `env`. Queries are global (not scoped to the map) and return at most 50 rows. Prefer typed market tools.
- `get_interview_dossier` returns the offer, relevant evidence and gaps, without private tracking notes or the full CV. Use `include_full_cv=true` or `get_my_cv` only when the task needs full trajectory data and the user consents.

## Workflows

- **Offer triage:** `get_today_feed`, `search_saved_jobs`, `find_jobs_near`, `get_job_details` and `compare_jobs`. Pass a `market_id` explicitly when comparing markets: MCP has no screen context and otherwise defaults to the reference career.
- **Interview prep:** call `get_interview_dossier` with a known offer ID, title or company (including historical offers). Ask the external agent to combine it with relevant documents only as needed. Radar does not choose an output folder for that client.
- **Tracking with opt-in writes:** use `track_job_application(job_id, status="interview")` to update a known application. `responded`, `offer` and `rejected` also synchronize the linked process. To disambiguate an offer, use `list_job_applications(compact=true)`. Mi búsqueda reflects committed changes on its next refresh.
- **Market analysis:** use `get_market_breakdown`, `get_skill_demand`, `get_salary_stats` and `get_place_profile`. Report filters and distinguish missing data from confirmed results.

The server also provides `health`, help and schema resources, and prompts for setup, market analysis and learning. Neither interface sends messages or submits applications. Capture and maintenance remain internal app/CLI operations.
