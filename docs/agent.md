# Chat agent

Reference for the in-app agent: identity, tools, modes, interface, memory and limits. The agent shares its
tool registry (`src/radar/tools/registry.py`) with the MCP server, but the two expose different subsets and permissions (see
[mcp.md](mcp.md)). It is optional and off by default; when off the server rejects `/api/chat*` with 403
`agent_disabled`, no code is loaded and no provider is contacted.

## Start here

1. Open **Ajustes → IA → Agente interno**. Enable it, choose the provider and model, and enter your API key if required.
2. Save and reopen the map. Press `Ctrl+J` and ask a question about the current selection or an open offer.
3. Use **Opciones avanzadas** for reasoning, limits and read-only mode. To use your own external agent instead, see [MCP](mcp.md).

## Identity

The system prompt has two parts: operational rules (`SYSTEM_PROMPT` in `src/radar/agent/loop.py`) and the
persona (`src/radar/agent/soul.md`, packaged with the `radar` package). The persona sets the voice and judgment style.
Market packs determine classification; operational rules tell the agent how to use and report it.

Use the selected pack's areas (ISEBoK is specific to Industrial). Distinguish tool evidence from inference. When classification rules change, audit before proposing reclassification.

Change personality in `soul.md`; update `help.md` when something visible changes.

## Market-scoped reads

Market read tools accept an optional `market_id`. Chat resolves an immutable per-turn context from the
UI's market, period, filters, selected skill, district or radius. Each parallel worker receives it
explicitly and resets its context on exit. An explicit alternate market clears incompatible area/skill/
profile filters; comparisons can query both markets with the same dates. MCP without UI uses the
reference career, with resolved scope returned as `query_context`. Existing signatures remain callable.

Search, breakdowns, sources, skills, salaries, nearby and details use market projections. Source totals
count unique offers even when source rows overlap. Details remain available for historical offers.
Reference-career scores are labelled; another market receives recent offers without fabricated scores,
and its unavailable score simulator says so. Raw SQL is explicitly unscoped, historical snapshots are
labelled legacy, and classification audits inspect all saved offers in the selected projection.

With screen context enabled, `get_screen_analysis` reads the same deterministic overview as the
Analysis panel, including a selected district, radius, portal, date window or an empty radar. The tool
is offered only when the Analysis scope is available. It returns a compact summary or the requested
chart. An open Analysis offer also provides its ID. Ctrl+K Off suppresses the screen context.
Chat comparisons send the score bounds, coverage and relevant gaps, and omit stale assessments.
For one offer, the chat variant of `get_job_details` includes the vacancy quote, matched CV excerpts
and declared or requested levels. The optional `requirement` argument focuses the evidence on one
requirement. Results prioritize mandatory gaps and omit unrelated CV content.

Ordinary opportunities exclude closed/expired publications and retain unknown status. This is separate
from user-hidden or applied state. The view uses seven calendar dates in Lima; capture overlap is unchanged.
No historical offers or personal state are deleted. Source-level verification and versioned history
are planned for later phases.

## Tool catalog

`@tool(write=..., chat=...)` in the tool modules declares each tool. Write tools require confirmation in chat.
`chat=False` excludes the tool from chat. MCP exposure uses its own allowlist and opt-ins. **On-demand loading:** `load_tools` adds a group for the current user turn and its confirmation continuation, not for the whole conversation. Analysis may prime `analitica` and Mi CV may prime `cv`. Keep heavy, rarely used tools grouped.

Search returns up to eight offers by default; the agent can request more with `limit`. Offer evidence uses the same classification market as the offer detail.

| Group | Tools |
| --- | --- |
| Market and offers | `get_screen_analysis` (desktop chat with Analysis context), `search_saved_jobs`, `get_today_feed`, `find_jobs_near`, `get_job_details`, `compare_jobs`, `get_skill_demand`, `get_market_breakdown` (by area, place, company, work mode, seniority, sector or portal), `get_place_profile`, `compare_places`, `get_salary_stats`, `plan_learning`, `get_market_history`. MCP: `analyze_market` (market sample independent of inbox status; title rank, departments, dated `monthly` cohorts and area × tool `matrix`), `health`; `run_readonly_sql` (opt-in). Older discovery and analytics names remain available in chat but require MCP legacy opt-in. Internal helpers: `get_market_summary`, `list_recommended_jobs`, `get_skill_impact`, `get_job_history` |
| Profile, CV, memory | `get_my_profile`, `update_profile_fields`\*, `get_my_cv`, `get_user_memory`, `remember_user`\*, `search_past_conversations`, `get_career_timeline`, `record_career_event`\*, `list_career_tracks`, `set_career_track`\* |
| Tracking | `change_inbox`\* (on-demand `bandeja` group and opt-in MCP write; exact IDs, never submits), `favorite_job`\* (`job_id` or batch `job_ids`), `track_job_application`\* (`job_id` accepts an ID or unique title/company query, or batch `job_ids`; `responded`, `interview` and `offer` synchronize linked processes, `rejected` archives, `archived`/`unarchived` toggle archive keeping stage), `list_job_applications` (optional `compact=true`, SQL `query` and `status` filters). `list_favorites` (★ inbox; chat group `bandeja`, also MCP). MCP only: `list_company_vetoes` (reasons opt-in), `manage_company_veto`\* (exclude or restore one named employer), `update_process`\* (one active process/submission by title, company or ID; stage and partial details), `list_active_processes` and opt-in `propose_inbox_action` (desktop approval required) |
| Capture and system | `refresh_market`\*, `exhaustive_market_capture`\*, `get_refresh_status`, `get_system_status`, `set_refresh_schedule`\*, `run_maintenance`\*, `audit_classification`, `reclassify_jobs`\*, `get_setup_status`, `get_help`. Not exposed to chat or MCP (CLI/onboarding only): `ingest_jobs`, `capture_market_history` |
| MCP only | `get_interview_dossier`; `update_cv` and `import_job_url`\* (opt-in writes) |

Neither chat nor MCP exposes `list_apply_attempts` or `start_auto_apply`. The optional desktop automation integration is separate from MCP and is not required for search, triage or tracking.

\* writes: the chat shows a card and runs it only after approval. `update_profile` (full replacement) exists
only for onboarding and the CLI; neither the chat nor the MCP server exposes it (the app agent uses `update_profile_fields`).

With DeepSeek Flash, Auto uses low reasoning for chat. Settings and `/effort` can override it. Pro
remains a manual model choice. DeepSeek compaction defaults to Flash with thinking disabled, unless
an explicit summary model is configured. Interactive tool requests preserve DeepSeek reasoning in the
active conversation across turns. The UI stores a shorter transcript without reasoning. On resume, old turns without reasoning are sent as reference text. If an incomplete reasoning history ends with an active tool continuation, Flash or Pro finishes that continuation without thinking rather than inventing reasoning or dropping the tool pairing. The same HTTP client is reused across calls within a turn. `/cost` reports the number and mean duration of measured model requests, mean time to first visible text, and uncached input when the provider reports cache usage. These are local metrics, not a bill.

Design decisions:

- **Shortest path:** direct, typed tools first. SQL stays in the Analysis editor and in explicitly configured MCP clients. The fixed system prompt is separate from navigation and personal context; mutable data is attached to the current user request, not to system instructions.
- **No limits that break the answer:** at most 8 steps per turn; the last step removes the tools. An identical
  repeated query is cut. Large results are trimmed per item (always valid JSON); older turns keep an excerpt.
- **Turn execution:** `run_turn` handles limits, context and retries. `_stream_step` forwards provider events and usage. `_dispatch_calls` validates requests, queues writes for confirmation and runs independent reads in parallel, preserving result order.
- **Offer links:** `radar:job:<id>` opens the map detail via `radar:open-job`, fetching missing offers by ID. The portal URL remains separate.
- **Tracking:** External clients should use `update_process` directly for explicit follow-up changes; it includes unlinked processes, resolves both edited and original names and returns candidates without writing on ambiguity. `favorite_job` and `track_job_application` accept exact IDs. For text, search existing applications first, then canonical historical titles and companies, including inactive postings. Multiple matches return candidates without writing. Prefer IDs for batches.
- **Light tools:** `search_saved_jobs` returns an excerpt; use `get_job_details` for the full card. Follow `next_offset` with unchanged filters. For personal discovery use `triage='eligible'` (compatible + verify); `all` includes conflicts, or request one status. These use the selected market's saved conditions, not an application approval. Generic searches and capture stay independent. `get_my_cv(preferences_only=true, market_id=...)` reads the same criteria and preferred locations/modes without CV content. Without an explicit market, this CV tool uses the active career.
- **Not changeable by the agent:** API key, read-only mode and token cap (the person changes them in Settings).
  It never applies to jobs or sends messages.

## Modes

Every chat write needs one explicit confirmation of a matching, unexpired proposal. There is no automatic or session-wide approval. `/plan [goal]` is an advanced command that disables writes until `/plan off` or approval of the plan; the individual writes still require confirmation. The persistent **read-only** setting (`/readonly`, Settings) removes chat write tools independently of MCP permissions.

## Interface

Open the floating window with `Ctrl+J` or pin it to the right on desktop.

| Key | Action |
| --- | --- |
| `Enter` / `Shift+Enter` | Send / newline (also `\` + Enter) |
| `/` · `Tab` · `↑↓` | Commands, autocomplete, choose |
| `@` | Mention a district, city or offer; the message carries the explicit list |
| `↑` (empty) / `Ctrl+R` | Recall / search earlier messages |
| `Esc` / `Esc Esc` | Stop the answer / go back to edit your last message |
| `Ctrl+K` | Screen context: off → selection → full |
| `Ctrl+O` | Show or hide full tool output |
| `Ctrl+C` | Stop; with an empty field, twice closes |
| `PgUp` / `PgDn` | Scroll the conversation |
| `1` `3` | Approve this proposal / reject (`y`, `n` also work) |
| `#` text | Save to memory |
| `?` (empty) | Shortcuts window |

### Commands

Use `/help` for the current command list and `/keys` for shortcuts. Names, aliases and execution modes live in [COMMANDS](../frontend/components/agent/commands.ts). Local commands such as `/refresh estado` use the API without model tokens.

### Screen context

The agent receives view (`map`, `analysis`, `applications`), map mode, district and radius (with the district's own
count `districtJobs`), filters, open offer and result counters; Analysis adds a summary of its windows.
`Ctrl+K` chooses how much is sent: **off**, **selection** (default; no SQL or analysis rows) or **full**. It is
treated as navigation data, used silently and never quoted. `@` mentions always travel and take priority.

## Automatic context summarization

When the last prompt reported by the provider exceeds `agent_autocompact_pct` (default 65 %, 0 = off) of the context
window, the server summarizes everything except the last 4 user turns and emits a `compacted` event with the
new history; the UI shows the summary and any preference candidates to save with `#`. Old tool results are also
cut to 700 characters. Manual `/compact [focus]` uses the same code.

## Memory and conversations

- **Durable memory** (`agent_memories`, text search): confirmed preferences, goals and decisions. Saved with
  `remember_user` (confirmation card) or `# text`. Up to five recent notes go in the turn context; the rest are
  found with `get_user_memory`. No secrets or full conversations.
- **Conversations** (`conversations`): stored in the local database, resumed with `/resume`. The agent searches
  them with `search_past_conversations` (accent-insensitive, returns fragments) only when the person alludes to
  something discussed before.

## CV and profile editing

Edit the factual CV in Settings → Mi CV. The optional MCP write tool `update_cv(section, action, item, match)` edits the same `cv_master.json` file. Sections:
`certifications`, `experience`, `education`, `languages`, `projects`, `contact`, `gaps`, `summary`, `headline`.
Actions: `add`, `update`, `remove`. It validates allowed fields and `YYYY-MM` dates, rejects duplicates and
ambiguous matches, keeps untouched keys, writes atomically and saves `cv_master.json.bak-<date>` (last 5). Only
with what the person dictates. Users can also import and edit all factual sections without chat.
Details: [cv.md](cv.md).

## System and maintenance tools

`get_system_status`, `run_maintenance`, `set_refresh_schedule`, `audit_classification`,
`reclassify_jobs`, `refresh_market`, `get_refresh_status`: behavior in
[operations.md](operations.md#data-maintenance-commands). Everything that writes asks for confirmation, never
deletes offers and leaves a reversible copy when applicable.

## Extending

- **New tool:** a function in the matching `src/radar/tools/` module with `@tool(write=..., chat=...)`. Add it to `MCP_TOOLS` when external clients need it.
  Add it to the table above, regenerate the skill (`radar skill export --out docs/skills`) and add a test in
  `tests/test_tools.py`.
- **New command:** an entry in `COMMANDS` in `commands.ts` (and in `VIEWS` if it opens a window or notice).
- **Personality or rules:** `soul.md` and `SYSTEM_PROMPT`.

### Evidence-aware fit

`get_today_feed` and `list_recommended_jobs` use market-specific search preferences. An explicit `min_salary` overrides the ranking floor for that call, not the saved profile. The local `/skills` command reads the typed skill impact response at basic level. The skill-impact API also supports intermediate and advanced levels.

The `fit` field in `get_job_details` includes the `v2.1-evidence` assessment: supported point range,
coverage, description quotes, academic/experience status and declared skill-level gaps. These do not
establish hiring probability, verified proficiency or employer acceptance. Ignore stale scores for
current comparisons. Personal scores remain scoped to the reference career even when querying another
market; never invent a second factual profile. Unknown and unmet requirements must remain distinct.
