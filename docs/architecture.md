# Architecture

Radar turns captured job postings into market signals and compares stated requirements with personal evidence. It is not a census, a personal knowledge base or a replacement for a project tracker.

## Components

```text
Desktop / browser → Next.js static export → FastAPI → Python domain services → SQLite
                                              │                 ↑
                                    optional chat → tool registry
                                                        ↑
External client ──────────────────────────────── MCP stdio
```

FastAPI serves `/radar` and `/ajustes` and guards HTTP access with Host/Origin checks and [security controls](security.md). The browser never accesses SQLite or MCP directly. The optional [chat agent](agent.md) and [MCP server](mcp.md) share implementations but have separate exposure and permission policies. Neither is required for normal use.

SQLite owns offers, companies, observations, classifications, skills, preferences and tracking. Factual CV files, imported originals and custom career packs live outside Git beside the database. See [storage](database.md), [CV](cv.md) and [backups](operations.md#what-to-back-up-and-where).

## Pipeline

1. Scheduled capture (`capture.py`), interactive refresh (`refresh.py`) and the CLI share a capture lock. Plans rotate queries and support resumption. Network work is bounded and failures are isolated per source. See [operations](operations.md#scheduled-refresh).
2. [Adapters](data-sources.md) and file importers produce raw offers. Where supported, `discovery.py` filters cards before requesting details, reuses unchanged details and records query provenance. Incomplete cards must not erase descriptions.
3. `freshness.py` rejects undated, future and out-of-window search results. Capture overlap is independent of visible Lima calendar days. Zoned timestamps convert to Lima; unzoned values retain their recorded day.
4. Portal ID/URL takes precedence over a normalized company/title/location fingerprint. Distinct publications can share a fingerprint. Deduplication preserves history and personal state; stale offers become inactive, not deleted. Maintenance may compact redundant observations and old raw payloads after backup.
5. `classify.py`, `requirements.py` and `taxonomy.py` extract areas, stated requirements, skills, seniority and relevance. [Career packs](careers.md) define market rules. `markets.py` projects the same posting into multiple markets without duplicating the offer. `enrichment.py` and `salary.py` preserve evidence and leave unreliable values unknown.
6. `scoring.py` computes deterministic evidence-based fit. Computation happens outside write transactions; bounded writes check offer and profile revisions. Readers suppress stale assessments. Reference and other market scores stay separate. The LLM never determines fit or validity.

## Query boundaries

`db/queries.py:list_jobs` resolves agent context once at entry. SQL applies publication, market, profile and visibility filters. Location, employment conditions and company exclusions can require Python checks. When those checks affect membership or ordering, apply the limit **after** filtering. A slim listing can reuse cached approximate locations; stale entries fetch descriptions in a batch.

- **Personal listings** respect exclusions, hidden state and tracking. The map defaults to primary area; secondary areas can be included without multiplying results. Saved search criteria are hard filters only in saved searches.
- **Analysis** (`analysis.py`) uses a market sample independent of inbox state. Overview and drill-down share a scope, including approximate district or unrounded Haversine radius, or an independent national/department scope. Analysis starts with 30 Lima days including inactive canonical postings. Map filters can be imported without changing the map. Inclusive `published_from`/`published_to` (1–366 days) override the rolling window. `segments` intersects validated chart dimensions using the offer drill-down predicates. Saved views retain relative filters or explicit date pairs, not snapshots. Title rank does not redefine stated experience.
- **Publication history** (`analysis_history.py`) groups by calendar day, consecutive seven-day blocks or calendar month. Each cohort recomputes distinct identified employers, monthly PEN midpoint medians and mention counts. Missing pay is not zero. The matrix denominator is all postings in each primary area. Coverage uses installation-wide search runs by Lima start date, not days with matching publications. The panel flags changes in sources, searches/day (>50%) or day coverage (>20 pp); missing runs at either edge (>7 days) suppress deltas. These checks do not certify comparability.
- **Salary** bounds match overlapping PEN ranges. The map accepts monthly or missing periods; Analysis requires explicit monthly pay. Both may include missing amounts explicitly. Group other currencies and periods separately. Reject reversed or negative bounds.
- **Cross-market studies** (`market_study.py`) count shared postings once and expose capture coverage separately from demand. Read-only SQL covers the full database and deliberately ignores the map scope.
- **Agent reads** inherit a per-call [query context](agent.md#market-scoped-reads). Direct ID lookups and personal history stay available outside the current window.

## Personal priorities and recommendations

`preferences.Priorities` validates optional per-market conditions in `market_search_profiles.preferences.priority`. Unset constraints stay neutral. `evaluation.Evaluator` treats preferences as soft criteria for recommendations, including weekday/Saturday hours, contract, regime, licence, distance and monthly PEN pay. Personal pay adjustments are valuations, not statutory net salary. Only stated monthly PEN lower bounds enter ranking.

Fit is an evidence interval with coverage and source quotes, not a hiring probability. Unknown information is not a failed requirement. A conflict or score below 55 gives C; uncertainty in an active condition, no score, a personal pay discount or a score below 65 gives B; otherwise A. The optional salary reference requires at least ten comparable monthly PEN minima and is never assigned to the posting. Skill simulations do not update personal levels.

## Frontend

`RadarClient.tsx` coordinates views and shared filters. `components/radar/` separates map selection (`useMapSelection`), fetching and tray state (`useJobListings`), and personal actions with optimistic updates and rollback (`useJobActions`). Analysis and map reuse offer details and personal actions. While Mi búsqueda is visible, an authenticated same-origin EventSource at `/api/processes/events` sends the tracking revision on connect and on change. A read-only SQLite observer samples one row every 250 ms, without holding a transaction. This catches writes by separate MCP processes. Active stage changes use a per-row optimistic overlay; failure drops only that overlay. The PATCH response includes the before/after revisions under the writer lock. Only a contiguous local change can suppress a redundant event reload. Other revisions refresh both lists, with a five-second fallback when disconnected.

- `MapView.tsx` loads MapLibre on demand. The npm prebuild copies its worker, served at `/maplibre`. Without WebGL2, `LeafletMapView.tsx` uses bundled district geometry. `places_lima.json` shares polygon keys, aliases and approximate centroids. Coordinates are never exact worksites.
- Analysis uses one header filter entry and keeps the time series, leading rankings, matrix and one currency/period histogram visible. Secondary charts and definitions open on demand; no data is removed from the analysis API.
- The map requests slim previews. If projections are stale, provisional rows render while a second request waits for current classifications. Analysis waits for current data. Load descriptions on open, window the offer tray and send only IDs to the map worker. HTTP compression excludes chat and tracking event streams.
- FastAPI defines the generated frontend contract. Regenerate from `frontend/` with `npm run api:generate` after contract changes. [Verification](operations.md#verification) checks for drift.

### Performance budget

| Metric | Target |
| --- | --- |
| API listings and feed | < 150 ms with 5 000 offers |
| `/radar` initial transfer | < 1 MB compressed |
| `/radar` DOM nodes | < 8 000 |
| Window drag/resize | ≤ 1 relayout per gesture, no long tasks |

## Response-driven processes

Applications record submissions. `processes.py` tracks contact, assessment, interview, offer and closure; company and title suffice without a job link. Linked changes can commit together via `sync_application=true`. Independent saves remain supported. Archiving preserves the stage; closing does not delete the row. Linked processes exclude offers from the main inbox and Today feed, not historical reads or market analysis.

Opening an offer, exporting a file or preparing a package never records submission. The [optional external runner](operations.md#optional-application-runner) is separate from tracking, MCP and chat. Tracking is not authorization to submit.

## Boundaries with other systems

`job_observations`, `profile_versions`, `career_events` and `application_events` preserve separate timelines. CV import previews and setup drafts do not update factual history until confirmed. A skill mentioned in a posting is not a demonstrated human competency. Neither frequency, course completion nor AI output raises a level automatically. Other knowledge bases, task systems and workspaces own their own records.
