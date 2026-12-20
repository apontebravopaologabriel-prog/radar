# Radar

Radar is a local-first job search app for Peru, focused on Lima and Callao. It collects public offers, explains their fit against your factual profile, and keeps your applications and next steps in one place. Your data lives in local SQLite. Neither an AI account nor an external agent is required.

## Get started

From a checkout, create a virtual environment and start Radar:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
(cd frontend && npm ci && npm run build)
radar-api
```

Open [Radar](http://127.0.0.1:8100/radar). Choose a market, optionally import your PDF or Word CV, then run **Ajustes → Búsqueda → Actualizar mercado ahora**. Industrial Engineering and Systems/Software are the main markets. Add `jobspy` to the install extras for Indeed and LinkedIn; see [Operations](docs/operations.md) for desktop launchers, Windows and scheduled capture.

## Local by design

Radar is an open-source, single-user desktop application. The browser is a local interface, not a hosted service. Keep the API on loopback. Search preferences live in the local database, never in the source tree. Do not include your data directory, screenshots with personal details or real CVs in contributions. See [network disclosures](docs/data-sources.md).

## Daily use

- **Mapa:** use **Distritos** for coverage or **Radar** for approximate distance. The offer tray opens in **Ofertas**, sorted by fit points by default (globally and per district). Configure optional criteria under **Ajustes → Búsqueda**. Open a result for **Encaje**, **Descripción** and **Avisos**. Star or archive offers without leaving the map.
- **Análisis:** compare title rank, required experience, published pay and skills in the map selection or across Peru. Include closed offers and use a period of 30 days or more to compare monthly publications. Favorites, hiding and tracking never change the market counts.
- **Mi búsqueda:** register a submission or next step, or use **Pegar enlace** to bring in an offer you found elsewhere. Radar never submits applications or sends messages.

## Settings

| Section | Start here |
| --- | --- |
| **Mi CV** | Edit or import factual experience, education and skills. |
| **Búsqueda** | Choose a reference career, edit preferences and refresh offers. |
| **IA** | Enable the [optional chat](docs/agent.md) to work with the current screen, or copy the [MCP configuration](docs/mcp.md) for an external client. MCP is read-only by default and does not require chat or a Radar API key. |
| **Datos** | Inspect search coverage by portal, location and query, or back up the local database. See [what else to back up](docs/operations.md#what-to-back-up-and-where) for CV files and custom careers. |

## Reference

- [Operations](docs/operations.md) · [Troubleshooting](docs/troubleshooting.md) · [Data sources](docs/data-sources.md) · [Security](docs/security.md)
- [Career packs](docs/careers.md) · [Mi CV](docs/cv.md) · [Agent](docs/agent.md) · [MCP](docs/mcp.md)
- [Contributing and checks](AGENTS.md) · [Architecture](docs/architecture.md) · [SQLite schema](docs/database.md)

## License

[MIT](LICENSE). Radar is an independent project, not affiliated with the portals it reads. Use public connectors in line with the portals' terms, robots.txt and rate limits. Radar does not automate personal portal sessions, bypass authentication, or use a model to decide scores, competency levels or listing validity.
