import pytest

from radar import tools
from radar.mcp import server


@pytest.fixture(autouse=True)
def _db(tmp_path, monkeypatch):
    monkeypatch.setenv("RADAR_DB_PATH", str(tmp_path / "radar.db"))


def _mcp_instance():
    mcp = server.FastMCP("radar-test")
    server._register_tools(mcp)
    return mcp


def test_mcp_default_is_curated_read_only_and_sql_is_opt_in(monkeypatch):
    import asyncio

    monkeypatch.delenv("RADAR_MCP_ALLOW_WRITES", raising=False)
    monkeypatch.delenv("RADAR_MCP_ALLOW_SQL", raising=False)
    monkeypatch.delenv("RADAR_MCP_ALLOW_LEGACY", raising=False)
    exposed = {t.name for t in asyncio.run(_mcp_instance().list_tools())}
    assert exposed == {"health", "search_saved_jobs", "list_favorites", "get_job_details", "compare_jobs",
                       "get_interview_dossier", "get_my_cv", "list_job_applications", "list_active_processes", "analyze_market", "list_company_vetoes"}
    monkeypatch.setenv("RADAR_MCP_ALLOW_SQL", "1")
    assert {t.name for t in asyncio.run(_mcp_instance().list_tools())} == exposed | {"run_readonly_sql"}
    monkeypatch.setenv("RADAR_MCP_ALLOW_LEGACY", "1")
    assert {t.name for t in asyncio.run(_mcp_instance().list_tools())} == exposed | {"run_readonly_sql"} | server.MCP_LEGACY_TOOLS


def test_mcp_window_market_overrides_and_salary_period_share_the_same_sample(monkeypatch):
    from datetime import UTC, datetime

    from radar.db.database import connection
    from radar.db.queries import set_job_user_status
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob
    from radar.freshness import visible_date_bounds
    from radar.settings import set_setting

    monkeypatch.delenv("RADAR_MCP_DEFAULT_MARKET", raising=False)
    monkeypatch.delenv("RADAR_MCP_MAX_AGE_DAYS", raising=False)
    jobs = _seed_market()
    old = next(row for row in jobs if row["title"] == "Practicante de Calidad")
    annual = next(row for row in jobs if row["title"] == "Practicante de Procesos")
    ingest_jobs([RawJob("t", "Desarrollador Java", "Demo", "https://e.com/java", location="Ate",
                        description="Desarrollo de software en Java", published_at=datetime.now(UTC))])
    with connection() as conn:
        conn.execute("UPDATE jobs SET published_at=%s WHERE id=%s", (visible_date_bounds(8)[0], old["id"]))
        conn.execute("UPDATE jobs SET salary_min=24000, salary_max=24000, salary_period='year' WHERE id=%s", (annual["id"],))
    set_setting("career", "sistemas_software")
    registry = _mcp_instance()._tool_manager._tools
    search = registry["search_saved_jobs"].fn
    props = registry["search_saved_jobs"].parameters["properties"]
    assert props["max_age_days"]["default"] == 7
    assert props["limit"]["default"] == 8
    assert search(limit=1)["returned"] == 1
    report = registry["analyze_market"].fn(sections=["salaries", "skills"])
    assert report["query_context"]["market_id"] == "industrial_engineering"
    assert report["query_context"]["max_age_days"] == 7
    assert report["offers_in_scope"] == search()["returned"] == 2
    assert report["salaries"]["share_pct"] == 50
    assert report["salaries"]["groups"] == [{"currency": "PEN", "period": "year", "count": 1,
                                             "min": 24000, "median": 24000, "max": 24000}]
    assert tools.get_salary_stats(market_id="industrial_engineering")["groups"][0]["period"] == "year"
    assert search(max_age_days=8)["returned"] == 3
    day = visible_date_bounds(8)[0]
    history = registry['analyze_market'].fn(sections=['monthly', 'matrix'], published_from=day, published_to=day,
                                            include_inactive=True, geo_scope='peru')
    assert history['offers_in_scope'] == history['monthly'][0]['offers'] == history['matrix'][0]['offers'] == 1
    assert history['monthly'][0]['start'] == day and 'global_capture' in history
    set_job_user_status(annual["id"], "hidden")
    leadership = registry["analyze_market"].fn(sections=["roles", "departments"])
    assert leadership["offers_in_scope"] == 2
    assert {row["value"] for row in leadership["roles"]} == {"Prácticas", "Analista"}
    assert {row["value"] for row in leadership["departments"]} == {"Lima", "Arequipa"}
    set_job_user_status(annual["id"], "visible")
    assert [j["title"] for j in search(market_id="sistemas_software")["jobs"]] == ["Desarrollador Java"]
    nearby = search(market_id="sistemas_software", near="Ate", radius_km=5, sort="distance")["jobs"]
    assert len(nearby) == 1 and nearby[0]["distance_km"] == 0
    assert search(sort="fit")["ranking"] == "recent"
    set_setting("career", "industrial_engineering")
    tools.update_profile("Demo", ["Procesos"], ["Lima"], {"Excel": "advanced"})
    ranked = search(sort="fit", limit=1)
    assert ranked["ranking"] == "reference_score" and ranked["jobs"][0]["reference_fit"] is not None
    detail = registry["get_job_details"].fn(job_id=old["url"])
    assert detail["id"] == old["id"] and "query_context" not in detail
    monkeypatch.setenv("RADAR_MCP_DEFAULT_MARKET", "sistemas_software")
    monkeypatch.setenv("RADAR_MCP_MAX_AGE_DAYS", "30")
    configured = _mcp_instance()._tool_manager._tools["search_saved_jobs"]
    assert configured.fn()["query_context"]["max_age_days"] == 30
    assert configured.fn()["query_context"]["market_id"] == "sistemas_software"


def test_internal_search_limit_and_offer_evidence_use_the_selected_market(monkeypatch):
    from inspect import signature

    from radar.agent.loop import _call_tool_safely
    from radar.cv import baseline as cv_baseline

    seen = []
    monkeypatch.setattr(cv_baseline, "baseline", lambda *args, market_id, **kwargs: seen.append(market_id) or [])
    job = _seed_market()[0]
    detail = _call_tool_safely(tools.REGISTRY["get_job_details"],
                               {"job_id": job["id"], "market_id": "sistemas_software"})
    assert "requirement_evidence" in detail and seen == ["sistemas_software"]
    assert signature(tools.search_saved_jobs).parameters["limit"].default == 8


def test_mcp_write_tools_require_their_own_permission(monkeypatch):
    from radar.settings import set_setting

    monkeypatch.setenv("RADAR_MCP_ALLOW_WRITES", "1")
    mcp = _mcp_instance()
    assert "update_cv" in mcp._tool_manager._tools
    assert "change_inbox" in mcp._tool_manager._tools  # direct inbox action, no proposal approval
    assert "change_inbox" in tools.MCP_TOOLS
    job_id = _seed_market()[0]["id"]
    fn = mcp._tool_manager._tools["favorite_job"].fn
    set_setting("agent_read_only", "1")  # Internal chat settings don't control this MCP process.
    fn(job_id=job_id, favorite=True)
    monkeypatch.delenv("RADAR_MCP_ALLOW_WRITES")
    with pytest.raises(ValueError, match="solo lectura"):
        fn(job_id=job_id, favorite=False)


def test_track_archived_keeps_application_stage():
    from radar.db.repository import track_application

    job_id = _seed_market()[0]["id"]
    track_application(job_id, "applied")
    fn = tools.REGISTRY["track_job_application"].fn
    assert fn(job_id=job_id, status="archived") == {"job_id": job_id, "status": "archived", "archived": True}
    rows = tools.REGISTRY["list_job_applications"].fn(limit=5, compact=True)
    assert rows["applications"][0]["status"] == "applied"  # archiving does not change stage
    assert fn(job_id=job_id, status="unarchived")["archived"] is True


def test_write_tools_are_classified_and_chat_excludes_risky_ones():
    writes = {n for n, t in tools.REGISTRY.items() if t.write}
    assert {"update_profile", "track_job_application", "favorite_job", "set_career_track"} <= writes
    assert "get_today_feed" not in writes
    chat = {t.name for t in tools.chat_tools()}
    removed = {"get_user_profile", "get_data_schema", "create_career_pack", "set_score_weights"}
    assert removed <= tools.REGISTRY.keys()
    assert not (chat & (removed | {"ingest_jobs"}))
    assert not (removed & tools.MCP_TOOLS)
    assert not (removed & {name for _, names in tools.TOOL_GROUPS.values() for name in names})
    assert {"get_my_profile", "get_screen_analysis"} <= chat
    assert not ({"run_readonly_sql", "update_cv", "import_job_url"} & chat)


def test_schemas_derive_from_signatures():
    schema = tools.REGISTRY["track_job_application"].json_schema()
    assert schema["required"] == ["job_id"]
    assert "skills" in tools.REGISTRY["update_profile"].json_schema()["properties"]


def test_schemas_omit_default_values_the_model_never_needs():
    # El esquema que ve el modelo no necesita el valor por defecto (la opcionalidad ya la marca `required`);
    # Tool.call() lo sigue aplicando al ejecutar, sin cambios. Quitarlo del esquema ahorra bytes en cada mensaje.
    for t in tools.chat_tools():
        for prop in t.json_schema().get("properties", {}).values():
            assert "default" not in prop, f"{t.name} todavía manda un default al modelo"
    import inspect

    status_default = inspect.signature(tools.REGISTRY["track_job_application"].fn).parameters["status"].default
    assert status_default == "saved"


def test_profile_feed_and_skill_impact_roundtrip():
    from datetime import UTC, datetime

    from radar.db.repository import ingest_jobs as store
    from radar.domain.models import RawJob

    store([RawJob("t", "Practicante de Procesos", "ACME", "https://e.com/1", location="Lima",
                  description="Excel, Power BI y SQL", published_at=datetime.now(UTC))])
    fallback = tools.get_today_feed()
    assert fallback["profile_configured"] is False and fallback["jobs"][0]["url"] == "https://e.com/1"
    tools.update_profile("Ana", ["Procesos"], ["Lima"], {"Excel": "advanced"})
    feed = tools.get_today_feed()
    assert feed["profile_configured"] and feed["jobs"][0]["why"].startswith("Coincide en Excel")
    impact = tools.get_skill_impact()
    assert {e["skill"] for e in impact["skills"]} == {"Power BI", "SQL"}
    job_id = feed["jobs"][0]["id"]
    tools.favorite_job(job_id)
    tools.track_job_application(job_id, "applied")
    assert tools.get_today_feed()["jobs"] == []  # ya gestionada
    with pytest.raises(ValueError):
        tools.update_profile("Ana", [], [], {"Excel": "guru"})


def test_setup_status_guides_and_help_is_grounded():
    status = tools.get_setup_status()
    assert status["complete"] is False and status["next"]["id"] == "profile"
    tools.update_profile("Ana", ["Procesos"], ["Lima"], {"Excel": "basic"})
    ids_done = {s["id"] for s in tools.get_setup_status()["steps"] if s["done"]}
    assert {"career", "profile", "skills"} <= ids_done
    topics = tools.get_help()["available_topics"]
    assert {"inicio", "hoy", "agente", "privacidad"} <= set(topics)
    assert "Mi búsqueda" in tools.get_help("inicio")["text"]
    with pytest.raises(ValueError):
        tools.get_help("no-existe")
    assert "get_help" in {t.name for t in tools.chat_tools()}


def test_find_jobs_near_works_across_peru():
    from datetime import UTC, datetime

    from radar.db.repository import ingest_jobs as store
    from radar.domain.models import RawJob

    now = datetime.now(UTC)
    store([
        RawJob("t", "Practicante de Procesos", "A", "https://e.com/a", location="Miraflores, Lima",
               description="Excel", published_at=now),
        RawJob("t", "Practicante de Logística", "B", "https://e.com/b", location="San Isidro, Peru",
               description="Excel", published_at=now),
        RawJob("t", "Practicante de Calidad", "C", "https://e.com/c", location="Ate, Lima",
               description="Excel", published_at=now),
        RawJob("t", "Analista de Compras", "D", "https://e.com/d", location="Yanahuara, Arequipa",
               description="Excel, SAP", published_at=now),
        RawJob("t", "Practicante de Control de Gestión", "E", "https://e.com/e", location="Áncash",
               description="Excel", published_at=now),
    ])
    lima = tools.find_jobs_near("Miraflores", 5)
    assert [j["place"] for j in lima["jobs"]] == ["Miraflores", "San Isidro"]
    assert lima["jobs"][0]["km"] == 0
    assert tools.find_jobs_near("Miraflores", 30)["total"] == 3  # Arequipa queda a ~1000 km
    south = tools.find_jobs_near("Arequipa", 10)
    assert [j["place"] for j in south["jobs"]] == ["Arequipa"]
    nationwide = tools.find_jobs_near("Lima", 2000)
    assert nationwide["total"] == 5
    assert {j["precision"] for j in nationwide["jobs"]} == {"district", "city", "department"}
    with pytest.raises(ValueError):
        tools.find_jobs_near("Narnia")


def _seed_market():
    from datetime import UTC, datetime

    from radar.db.repository import ingest_jobs as store
    from radar.domain.models import RawJob

    now = datetime.now(UTC)
    store([
        RawJob("t", "Practicante de Procesos", "ACME", "https://e.com/1", location="Miraflores, Lima",
               description="Requisito: Excel y Power BI. Salario S/ 1500 mensual.", published_at=now),
        RawJob("t", "Analista de Logística", "Beta", "https://e.com/2", location="Arequipa",
               description="Excel, SAP y SQL.", published_at=now),
        RawJob("t", "Practicante de Calidad", "ACME", "https://e.com/3", location="Ate, Lima",
               description="Excel y Lean.", published_at=now),
    ])
    return tools.search_saved_jobs(limit=10)["jobs"]


def test_mcp_triage_paginates_after_filtering_and_tracks_live_preferences():
    from radar.db.database import connection
    from radar.markets import save_search_profile

    jobs = _seed_market()
    market = 'industrial_engineering'
    registry = _mcp_instance()._tool_manager._tools
    search = registry['search_saved_jobs'].fn
    preferences = registry['get_my_cv'].fn
    with connection() as conn:
        conn.execute("UPDATE jobs SET salary_min=1400, salary_max=1400, salary_currency='PEN', salary_period='month' WHERE id=%s",
                     (jobs[0]['id'],))
    save_search_profile(market, {'priority': {'min_salary': 1800}})
    compact = preferences(preferences_only=True, market_id=market)
    assert 'cv' not in compact and 'skills' not in compact['profile']
    assert compact['search_profile']['preferences']['priority']['min_salary'] == 1800
    assert search()['returned'] == 3
    conflicts = search(triage='conflict')['jobs']
    assert {j['id'] for j in conflicts} >= {jobs[0]['id']}
    assert all(j['conflicts'] for j in conflicts)
    all_jobs = search(triage='all', sort='fit')['jobs']
    wanted = [j['id'] for j in all_jobs if j['preference_status'] != 'conflict']
    seen = []
    for i in range(len(wanted)):
        page = search(triage='eligible', sort='fit', limit=1, offset=i)
        seen.extend(j['id'] for j in page['jobs'])
        assert page['next_offset'] == (i + 1 if i + 1 < len(wanted) else None)
    assert seen == wanted and seen
    save_search_profile(market, {'priority': {'min_salary': 1200}})
    assert search(triage='eligible')['returned'] == 3
    assert preferences()['search_profile']['preferences']['priority']['min_salary'] == 1200


def test_agent_can_answer_open_questions_about_the_market():
    jobs = _seed_market()
    assert {j["title"]: j["url"] for j in jobs}["Practicante de Procesos"] == "https://e.com/1"  # el agente enlaza el puesto sin abrir cada ficha
    ids = {j["title"]: j["id"] for j in jobs}
    tools.update_profile("Ana", ["Procesos"], ["Lima"], {"Excel": "advanced"})

    detail = tools.get_job_details(ids["Practicante de Procesos"])
    assert detail["company"] == "ACME" and {s["name"] for s in detail["skills"]} >= {"Excel", "Power BI"}
    assert detail["fit"]["strong_matches"] == ["Excel"] and "Power BI" in detail["fit"]["missing_skills"]
    assert "Requisito" in detail["description"]

    fit = detail["fit"]
    assert abs(sum(d["contribution"] for d in fit["dimensions"]) - fit["total"]) < 1

    demand = tools.get_skill_demand()
    assert demand["skills"][0]["skill"] == "Excel" and demand["skills"][0]["jobs"] == 3

    by_place = {r["value"]: r["jobs"] for r in tools.get_market_breakdown("place")["rows"]}
    assert by_place["Arequipa"] == 1 and by_place["Miraflores"] == 1
    assert tools.get_market_breakdown("company")["rows"][0] == {"value": "ACME", "jobs": 2}
    with pytest.raises(ValueError):
        tools.get_market_breakdown("color")

    cmp = tools.compare_jobs([ids["Practicante de Procesos"], ids["Analista de Logística"]])
    assert cmp["common_skills"] == ["Excel"]
    assert "Power BI" in cmp["jobs"][0]["only_here"]
    assert {"lower_bound", "upper_bound", "coverage"} == set(cmp["jobs"][0]["fit_assessment"])
    assert {"salary", "schedule", "hours_per_week"} <= cmp["jobs"][0].keys()
    assert "description" not in cmp["jobs"][0]
    with pytest.raises(ValueError):
        tools.compare_jobs([ids["Practicante de Procesos"]])

    assert tools.plan_learning()["skills"][0]["skill"] in {"Power BI", "SQL", "SAP", "Lean"}
    stats = tools.get_salary_stats()
    assert stats["groups"] == [] or stats["groups"][0]["count"] >= 1


def test_readonly_sql_is_bounded_and_rejects_writes():
    _seed_market()
    schema = tools.get_data_schema()
    assert "jobs" in {t["table"] for t in schema["tables"]}
    rows = tools.run_readonly_sql("SELECT count(*) AS n FROM jobs")
    assert rows["rows"][0][0] == 3
    with pytest.raises(ValueError):
        tools.run_readonly_sql("DELETE FROM jobs")
    with pytest.raises(ValueError):
        tools.run_readonly_sql("SELECT 1; DROP TABLE jobs")
    assert not tools.REGISTRY["run_readonly_sql"].chat and not tools.REGISTRY["run_readonly_sql"].write


def test_mcp_exposes_resources_prompts_and_skill_export(tmp_path):
    import asyncio

    from radar.mcp import server
    from radar.skill_export import export, render

    prompts = {p.name for p in asyncio.run(server.mcp.list_prompts())}
    assert {"configurar_radar", "analizar_mercado", "plan_de_aprendizaje"} <= prompts
    resources = {str(r.uri) for r in asyncio.run(server.mcp.list_resources())}
    templates = {t.uriTemplate for t in asyncio.run(server.mcp.list_resource_templates())}
    assert "radar://topics" in resources and "radar://help/{topic}" in templates
    text = render()
    assert text.startswith("---\nname: radar") and "`run_readonly_sql`" in text and "`favorite_job` | escribe" in text
    assert "Radar nunca postula" in text
    assert export(tmp_path).read_text(encoding="utf-8") == text


def test_salary_stats_drops_implausible_amounts_and_feed_breaks_ties_by_recency():
    from datetime import UTC, datetime, timedelta

    from radar.db.repository import ingest_jobs as store
    from radar.domain.models import RawJob

    now = datetime.now(UTC)
    store([
        RawJob("t", "Practicante de Procesos A", "A", "https://e.com/a", location="Lima", description="Excel",
               published_at=now - timedelta(days=5), salary_min=1, salary_max=1, salary_currency="PEN"),
        RawJob("t", "Practicante de Procesos B", "B", "https://e.com/b", location="Lima", description="Excel",
               published_at=now, salary_min=1500, salary_max=1500, salary_currency="PEN"),
    ])
    stats = tools.get_salary_stats()
    assert stats["discarded_implausible"] >= 0
    assert all(g["min"] >= 500 for g in stats["groups"] if g["currency"] == "PEN")
    tools.update_profile("Ana", ["Procesos"], ["Lima"], {"Excel": "advanced"})
    titles = [j["title"] for j in tools.get_today_feed(5)["jobs"]]
    assert titles.index("Practicante de Procesos B") < titles.index("Practicante de Procesos A")


def test_hot_query_indexes_exist_and_are_used():
    from radar.db.database import connection

    with connection() as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        plan = " ".join(
            str(r) for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT (SELECT source_url FROM job_sources js WHERE js.job_id=j.id "
                "ORDER BY js.last_seen_at DESC LIMIT 1) FROM jobs j"
            ).fetchall()
        )
    assert {"job_sources_job_seen_idx", "job_scores_profile_idx", "applications_job_idx"} <= names
    assert "job_sources_job_seen_idx" in plan  # sin el índice era un SCAN por oferta


def test_large_lists_are_gzipped_but_chat_stream_is_not():
    from fastapi.testclient import TestClient

    from radar.api import app

    _seed_market()
    api = TestClient(app)
    res = api.get("/api/jobs", headers={"Accept-Encoding": "gzip"})
    assert res.status_code == 200 and res.json()["total"] >= 1
    small = api.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers  # bajo el umbral no se comprime


def test_slim_lists_drop_descriptions_and_detail_endpoint_returns_them():
    from fastapi.testclient import TestClient

    from radar.api import app
    from radar.db.database import connection

    _seed_market()
    api = TestClient(app)
    full = api.get("/api/jobs").json()["jobs"][0]
    job_id = full["id"]
    assert full["description"] and "has_description" not in full
    expected_slim = {key: value for key, value in full.items() if key != "description"}
    expected_slim["has_description"] = True
    assert api.get("/api/jobs?slim=1").json()["jobs"][0] == expected_slim
    assert api.get(f"/api/jobs/{job_id}").json() == {"job": expected_slim}

    feature = api.get("/api/map/jobs?slim=1").json()["features"][0]
    assert feature["properties"] == expected_slim
    assert feature["geometry"] == {"type": "Point", "coordinates": [full["longitude"], full["latitude"]]}
    assert api.get(f"/api/jobs/{job_id}/description").json() == {"id": job_id, "description": full["description"]}
    assert api.get("/api/jobs/no-existe/description").status_code == 404

    # Older records can have nullable fields. Full responses must keep those keys.
    with connection() as conn:
        conn.execute("UPDATE jobs SET description_clean=NULL, work_mode=NULL WHERE id=?", (job_id,))
        conn.commit()
    assert api.get(f"/api/jobs/{job_id}/description").json() == {"id": job_id, "description": None}
    assert api.get(f"/api/jobs/{job_id}").json()["job"]["has_description"] is False
    tools.favorite_job(job_id)
    [favorite] = api.get("/api/jobs/favorites").json()["jobs"]
    assert favorite["description"] is None and favorite["work_mode"] is None


def test_jobs_endpoint_paginates_without_changing_the_default():
    from fastapi.testclient import TestClient

    from radar.api import app

    _seed_market()
    api = TestClient(app)
    everything = api.get("/api/jobs").json()
    total = everything["total"]
    assert total >= 1 and len(everything["jobs"]) == total
    first = api.get("/api/jobs?limit=1").json()
    assert len(first["jobs"]) == 1 and first["total"] == total and first["offset"] == 0
    rest = api.get("/api/jobs?limit=1&offset=1").json()
    assert rest["total"] == total and [j["id"] for j in rest["jobs"]] == [j["id"] for j in everything["jobs"][1:2]]
    assert api.get(f"/api/jobs?offset={total}").json()["jobs"] == []
    assert api.get("/api/jobs?limit=0").status_code == 422


def test_compare_places_is_multidimensional_and_hidden_duplicates_stay_out_of_chat():
    result = tools.compare_places("Ate", "Miraflores")
    assert {"top_areas", "work_mode", "seniority", "salary_pen", "production"} <= set(result["places"][0])
    assert "stronger_for_production" not in result
    chat = {t.name for t in tools.chat_tools()}
    assert not {"get_market_summary", "list_recommended_jobs", "get_skill_impact", "get_job_history"} & chat


def test_place_profile_counts_only_that_place_and_prompt_does_not_autorun_setup():
    from radar.agent import loop

    profile = tools.get_place_profile("Ate")
    assert profile["place"] == "Ate" and {"jobs", "top_companies", "salary_pen"} <= set(profile)
    assert "get_place_profile" in {t.name for t in tools.chat_tools()}
    assert "llama primero a get_setup_status" not in loop.SYSTEM_PROMPT
    assert "SIN llamar herramientas" in loop.SYSTEM_PROMPT


def test_classification_audit_is_read_only_and_reclassify_needs_confirmation():
    assert tools.REGISTRY["audit_classification"].write is False
    assert tools.REGISTRY["reclassify_jobs"].write is True
    report = tools.audit_classification(3)
    assert {"jobs", "drifted", "drift_pct", "top_transitions", "sample"} <= set(report)


def test_market_breakdown_supports_sector_and_filters():
    from radar import insights

    assert "sector" in insights.BREAKDOWNS
    result = tools.get_market_breakdown("company", 60, 5, search="asistente", exclude_sector="Finanzas y banca,Tecnología y servicios TI")
    assert result["filters"]["search"] == "asistente" and "rows" in result
    with pytest.raises(ValueError):
        tools.get_market_breakdown("source", 30, 5, sector="Educación")
    with pytest.raises(ValueError) as exc:
        tools.run_readonly_sql("select nope from jobs")
    assert "Tablas y columnas" in str(exc.value)


def test_refresh_market_is_a_confirmed_write_and_builds_place_focused_steps(monkeypatch):
    from radar import refresh

    assert tools.REGISTRY["refresh_market"].write is True and tools.REGISTRY["get_refresh_status"].write is False
    monkeypatch.setattr(refresh, "_sources", lambda: ["computrabajo", "jobspy"])
    captured = []
    monkeypatch.setattr(refresh, "_work", lambda steps: captured.extend(steps))
    monkeypatch.setattr(refresh.threading, "Thread", lambda target, args, **k: type("T", (), {"start": lambda self: target(*args)})())
    state = refresh.start_place_refresh("Miraflores")
    assert state["place"] == "Miraflores" and captured
    assert any(step["source"] == "jobspy" and step["location"] == "Miraflores, Lima" for step in captured)
    assert any(step["source"] == "computrabajo" and step["location"] == "Lima-en-Miraflores" and step["district"] == "Miraflores" for step in captured)
    refresh._state["running"] = False
    with pytest.raises(ValueError):
        refresh.start_place_refresh("Marte")


def test_exhaustive_capture_is_a_confirmed_background_action_using_configured_markets(monkeypatch):
    from radar import refresh
    from radar.settings import set_json_setting

    assert tools.REGISTRY["exhaustive_market_capture"].write is True
    set_json_setting("capture_market_ids", ["industrial_engineering", "sistemas_software"])
    captured = []
    monkeypatch.setattr(refresh, "_run_exhaustive", lambda markets, cities: captured.append((markets, cities)))
    monkeypatch.setenv("RADAR_CITIES", "Arequipa, Trujillo")
    monkeypatch.setattr(refresh.threading, "Thread", lambda target, args, **k: type("T", (), {"start": lambda self: target(*args)})())
    status = refresh.start_exhaustive_refresh()
    assert captured == [(["industrial_engineering", "sistemas_software"], ["Arequipa", "Trujillo"])]
    assert status["mode"] == "exhaustive" and status["market_ids"] == captured[0][0]
    refresh._state["running"] = False


def test_system_tools_are_confirmed_writes_and_schedule_edits_only_the_timer(tmp_path, monkeypatch):
    from radar import system

    assert tools.REGISTRY["get_system_status"].write is False
    assert all(tools.REGISTRY[n].write for n in ("set_refresh_schedule", "run_maintenance", "set_score_weights"))
    unit = tmp_path / "radar-refresh.timer"
    unit.write_text("[Unit]\nDescription=x\n\n[Timer]\nOnBootSec=5min\nOnUnitActiveSec=24h\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(system, "timer_path", lambda: unit)
    monkeypatch.setattr(system.shutil, "which", lambda name: "/usr/bin/systemctl")
    monkeypatch.setattr(system, "_systemctl", lambda *a: calls.append(a) or type("R", (), {"stdout": "[]", "returncode": 0})())
    system.set_schedule(7, on_boot=False)
    text = unit.read_text(encoding="utf-8")
    assert "OnUnitActiveSec=7d" in text and "OnBootSec" not in text
    assert ("daemon-reload",) in calls and ("restart", "radar-refresh.timer") in calls
    with pytest.raises(ValueError):
        system.set_schedule(99)
    with pytest.raises(ValueError):
        system.run_maintenance("rm -rf")
    system.set_schedule(0)
    assert ("disable", "--now", "radar-refresh.timer") in calls


def test_backup_and_status_work_on_a_real_database():
    from radar import system

    result = system.backup_database()
    assert result["size_mb"] >= 0 and system.system_status()["database"]["integrity"] == "ok"


def test_get_my_cv_reads_the_master_cv_without_private_paths(tmp_path, monkeypatch):
    import json

    from radar.cv import store as cv_store

    monkeypatch.setattr(cv_store, "data_dir", lambda: tmp_path)
    assert tools.get_my_cv()["cv"] is None
    (tmp_path / "cv_master.json").write_text(json.dumps({"_nota": "x", "name": "Ana", "headline": "Ing. industrial",
                                                        "experience": [{"role": "Auxiliar"}], "photo_path": "/home/x.jpg"}), encoding="utf-8")
    cv = tools.get_my_cv()["cv"]
    assert cv["experience"] and "photo_path" not in cv and "_nota" not in cv


def test_update_cv_edits_the_master_cv_safely(tmp_path, monkeypatch):
    import json

    from radar.cv import edit as cv_edit
    from radar.cv import store as cv_store

    monkeypatch.setattr(cv_store, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(cv_edit, "data_dir", lambda: tmp_path)
    cv_file = tmp_path / "cv_master.json"
    cv_file.write_text(json.dumps({"name": "Ana", "photo_path": "/x.jpg", "certifications": [{"name": "SQL", "date": "2025-06"}],
                                   "gaps_of_evidence": ["Python sin certificación"]}), encoding="utf-8")
    assert tools.REGISTRY["update_cv"].write is True
    tools.update_cv("certifications", "add", {"name": "Lean Six Sigma Green Belt", "issuer": "ASQ", "date": "2026-08"})
    data = json.loads(cv_file.read_text(encoding="utf-8"))
    assert [c["name"] for c in data["certifications"]] == ["SQL", "Lean Six Sigma Green Belt"] and data["photo_path"] == "/x.jpg"
    assert list(tmp_path.glob("cv_master.json.bak-*"))
    tools.update_cv("certifications", "update", {"date": "2026-09"}, match="green belt")
    assert json.loads(cv_file.read_text(encoding="utf-8"))["certifications"][1]["date"] == "2026-09"
    for bad in (("certifications", "add", {"name": "SQL"}), ("certifications", "add", {"name": "X", "date": "ayer"}),
                ("certifications", "add", {"issuer": "solo emisor"}), ("certifications", "add", {"name": "Y", "color": "rojo"}),
                ("tools", "add", {"name": "Excel"}), ("certifications", "remove", None)):
        with pytest.raises(ValueError):
            tools.update_cv(*bad)
    tools.update_cv("gaps", "remove", match="python")
    tools.update_cv("certifications", "remove", match="sql")
    assert [c["name"] for c in json.loads(cv_file.read_text(encoding="utf-8"))["certifications"]] == ["Lean Six Sigma Green Belt"]


def test_job_by_id_endpoint_returns_one_job_and_does_not_shadow_lists():
    from fastapi.testclient import TestClient

    from radar.api import app

    jobs = _seed_market()
    api = TestClient(app)
    job = api.get(f"/api/jobs/{jobs[0]['id']}").json()["job"]
    assert job["id"] == jobs[0]["id"] and "latitude" in job
    assert api.get("/api/jobs/no-existe").status_code == 404
    assert "jobs" in api.get("/api/jobs/favorites").json()


def test_application_tracking_and_hidden_sync():
    from fastapi.testclient import TestClient

    from radar.api import app

    jobs = _seed_market()
    job_id = jobs[0]["id"]
    api = TestClient(app)

    # Hiding via API with reason="applied" also records the application in Postulaciones
    res = api.patch(f"/api/jobs/{job_id}/status", json={"status": "hidden", "reason": "applied", "note": "Enviado por portal"})
    assert res.status_code == 200
    apps = tools.list_job_applications()["applications"]
    assert any(a["job_id"] == job_id and a["status"] == "applied" and a["notes"] == "Enviado por portal" for a in apps)
    assert apps[0]["location"] is not None

    # Agent tool can restore a job to visible (untracks and unhides)
    out = tools.track_job_application(job_id, "visible")
    assert out["status"] == "visible"
    assert tools.list_job_applications()["applications"] == []

    # Agent tool with status="ignored" also hides the job in desktop archive
    tools.track_job_application(job_id, "ignored", "No calza con mi horario")
    hidden = api.get("/api/jobs/hidden").json()["jobs"]
    assert any(h["id"] == job_id and h["user_reason"] == "not_interested" for h in hidden)


def test_inbox_lifecycle_and_recent_hidden_window():
    from fastapi.testclient import TestClient

    from radar.api import app
    from radar.db.database import connection

    api = TestClient(app)
    job, old_hide, _ = [row["id"] for row in _seed_market()]
    for job_id in (job, old_hide):
        tools.favorite_job(job_id)
    def action(name, job_id=job):
        return api.post("/api/inbox/action", json={"action": name, "job_ids": [job_id]}).json()

    action("hide", old_hide)
    with connection() as conn:
        conn.execute("UPDATE job_user_status SET updated_at='2024-01-01T12:00:00Z' WHERE job_id=%s", (old_hide,))
    assert action("hide", old_hide)["updated"] == 0
    assert api.get("/api/jobs/hidden").json()["jobs"] == []
    assert old_hide not in {row["id"] for row in tools.search_saved_jobs()["jobs"]}
    assert action("applied")["updated"] == 1
    assert not api.get(f"/api/jobs/{job}").json()["job"]["is_favorite"]
    tools.favorite_job(job)  # Legacy stale star must never show in the inbox.
    assert tools.list_favorites()["jobs"] == []
    tools.track_job_application(job, "interview")
    assert action("applied")["updated"] == 0
    action("hide")
    action("restore")
    assert tools.list_job_applications()["applications"][0]["status"] == "interview"


def test_mcp_inbox_proposal_only_changes_state_after_one_matching_desktop_approval(monkeypatch):
    from fastapi.testclient import TestClient

    from radar.api import app

    monkeypatch.setenv("RADAR_MCP_ALLOW_INBOX_PROPOSALS", "1")
    monkeypatch.delenv("RADAR_MCP_ALLOW_WRITES", raising=False)
    job = _seed_market()[0]["id"]
    tools.favorite_job(job)
    registry = _mcp_instance()._tool_manager._tools
    assert "propose_inbox_action" in registry and "favorite_job" not in registry
    fn = registry["propose_inbox_action"].fn
    api = TestClient(app)
    def propose():
        proposal = fn(action="unstar", job_ids=[job])
        return "/api/inbox/proposals/" + proposal["approval_url"].split("=")[-1]
    stale = propose()
    assert len(tools.list_favorites()["jobs"]) == 1 and api.get(stale).json()["offers"][0]["id"] == job
    api.patch(f"/api/jobs/{job}/status", json={"status": "hidden"})
    assert api.post(stale, json={"approve": True}).status_code == 409
    api.patch(f"/api/jobs/{job}/status", json={"status": "visible"})
    path = propose()
    assert api.post(path, json={"approve": True}).json()["updated"] == 1
    assert api.post(path, json={"approve": True}).status_code == 404
    assert tools.list_favorites()["jobs"] == []


def test_personal_tracking_archive_does_not_record_a_rejection_or_reset_a_stage():
    from fastapi.testclient import TestClient

    from radar.api import app

    api = TestClient(app)
    job = _seed_market()[0]["id"]
    tools.track_job_application(job, "applied")
    path = f"/api/applications/{job}/archive"
    api.patch(path, json={"archived": True}).raise_for_status()
    [row] = api.get("/api/applications/tracking").json()["applications"]
    assert row["status"] == "applied" and row["archived_at"] and row["rejected_at"] is None
    api.patch(path, json={"archived": False}).raise_for_status()
    assert api.get("/api/applications/tracking").json()["applications"][0]["archived_at"] is None
    tools.track_job_application(job, "interview")
    [process] = api.get("/api/processes").json()["processes"]
    process_path = f"/api/processes/{process['id']}/archive"
    api.patch(process_path, json={"archived": True}).raise_for_status()
    assert tools.list_active_processes()["processes"] == []
    api.patch(process_path, json={"archived": False}).raise_for_status()
    assert tools.list_active_processes()["processes"][0]["stage"] == "interview"
    api.patch(path, json={"archived": True, "rejected": True}).raise_for_status()
    [row] = api.get("/api/applications/tracking").json()["applications"]
    assert row["status"] == "rejected" and row["rejected_at"]
    assert api.get("/api/processes/archive").json()["entries"][0]["rejected_at"] == row["rejected_at"]


def test_hidden_offer_leaves_favorites_list():
    from fastapi.testclient import TestClient

    from radar.api import app

    job_id = _seed_market()[0]["id"]
    api = TestClient(app)
    assert api.put(f"/api/jobs/{job_id}/favorite").status_code == 200
    assert [j["id"] for j in api.get("/api/jobs/favorites").json()["jobs"]] == [job_id]

    api.patch(f"/api/jobs/{job_id}/status", json={"status": "hidden"})
    assert api.get("/api/jobs/favorites").json()["jobs"] == []
    assert tools.list_favorites() == {"jobs": [], "next_offset": None}
    [hidden] = api.get("/api/jobs/hidden").json()["jobs"]
    assert hidden["id"] == job_id and hidden["is_favorite"] is True

    api.patch(f"/api/jobs/{job_id}/status", json={"status": "visible"})
    assert [j["id"] for j in api.get("/api/jobs/favorites").json()["jobs"]] == [job_id]


def test_list_active_processes_includes_unlinked_and_omits_closed_or_private_data():
    from fastapi.testclient import TestClient

    from radar.api import app

    client = TestClient(app)
    job = _seed_market()[0]
    for item in ({"title": "Sin fecha"}, {"title": "Entrevista", "due_date": "2026-12-31", "stage": "interview"},
                 {"title": "Cerrada", "stage": "closed"}, {"title": "Volvió a postuladas", "job_id": job["id"]}):
        assert client.post("/api/processes", json={"company": "ACME", "notes": "Private", **item}).status_code == 201
    tools.track_job_application(job["id"], "applied")
    first = tools.list_active_processes(limit=1)
    last = tools.list_active_processes(limit=1, offset=first["next_offset"])
    assert [row["title"] for row in first["processes"] + last["processes"]] == ["Entrevista", "Sin fecha"]
    assert first["processes"][0]["job_id"] is None and "notes" not in first["processes"][0]
    assert last["next_offset"] is None


def test_list_favorites_pages_the_desktop_inbox_without_freshness_filters():
    from fastapi.testclient import TestClient

    from radar.api import app
    from radar.db.database import connection

    old, recent, _ = _seed_market()
    with connection() as conn:
        conn.execute("UPDATE jobs SET published_at='2024-01-01', application_status='closed' WHERE id=%s", (old["id"],))
    for job in (old, recent):
        tools.favorite_job(job["id"])

    desktop = TestClient(app).get("/api/jobs/favorites").json()["jobs"]
    default_rows = tools.list_favorites()["jobs"]
    assert [r["id"] for r in default_rows] == [recent["id"]]

    first = tools.list_favorites(limit=1, max_age_days=None)
    second = tools.list_favorites(limit=1, offset=first["next_offset"], max_age_days=None)
    rows = first["jobs"] + second["jobs"]
    assert [r["id"] for r in rows] == [r["id"] for r in desktop]
    assert next(r for r in rows if r["id"] == old["id"])["application_status"] == "closed"
    assert all("description" not in r for r in rows)
    assert second["next_offset"] is None


def test_import_job_url_extracts_json_ld_and_tracks_application(monkeypatch):
    import httpx
    from fastapi.testclient import TestClient

    from radar.api import app

    html_page = """
    <html><head>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "JobPosting",
      "title": "Ingeniero de Mejora Continua",
      "description": "<p>Dominio de Excel, Power BI, Lean y SQL. Sueldo: S/ 3,200 a S/ 3,800 mensuales.</p>",
      "datePosted": "2026-10-15",
      "hiringOrganization": {"@type": "Organization", "name": " Alicorp SAA "},
      "jobLocation": {"@type": "Place", "address": {"addressLocality": "Ate", "addressRegion": "Lima"}}
    }
    </script>
    </head><body></body></html>
    """

    class _FakeResp:
        status_code = 200
        text = html_page

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    monkeypatch.setattr("radar.single_import.ensure_public_http_url", lambda u: None)
    monkeypatch.setattr("radar.single_import._try_portal_native", lambda *a, **kw: None)

    tools.update_profile("Ana", ["Procesos"], ["Lima"], {"Excel": "advanced", "Power BI": "intermediate"})
    res = tools.import_job_url(
        "https://pe.computrabajo.com/ofertas-de-trabajo/oferta-de-trabajo-de-ingeniero-en-lima-F80A7C8E2B149A0561373E686DCF3405",
        favorite=True,
        application_status="applied",
    )
    assert res["status"] == "created"
    assert res["source"] == "Computrabajo"
    assert res["title"] == "Ingeniero de Mejora Continua"
    assert res["company"] == "Alicorp SAA"
    assert res["district"] == "Ate"
    assert (res["salary_min"], res["salary_max"]) == (3200.0, 3800.0)
    assert res["is_favorite"] is True
    assert res["application_status"] == "applied"
    assert res["radar_link"] == f"radar:job:{res['job_id']}"

    # Computrabajo split-view URL (#HEX_ID fragment on search page) resolves existing job by external_id without re-scraping listing page
    frag_res = tools.import_job_url(
        "https://pe.computrabajo.com/trabajo-de-practicante-pre-de#F80A7C8E2B149A0561373E686DCF3405",
        application_status="interview",
    )
    assert frag_res["job_id"] == res["job_id"]
    assert frag_res["title"] == "Ingeniero de Mejora Continua"
    assert frag_res["company"] == "Alicorp SAA"
    assert frag_res["application_status"] == "interview"

    # Confirmation card previews resolve human-readable job title and company
    preview_track = tools.PREVIEWS["track_job_application"]({"job_id": res["job_id"], "status": "applied"})
    assert preview_track and any("Ingeniero de Mejora Continua" in line for line in preview_track)
    preview_import = tools.PREVIEWS["import_job_url"](
        {"url": "https://pe.computrabajo.com/trabajo-de-practicante-pre-de#F80A7C8E2B149A0561373E686DCF3405", "application_status": "applied"},
    )
    assert preview_import and any("Computrabajo" in line for line in preview_import)

    # API endpoint also works and updates existing job + fallback from URL slug when HTML is empty
    api = TestClient(app)
    api_res = api.post(
        "/api/jobs/import-url",
        json={
            "url": "https://www.bumeran.com.pe/empleos/analista-de-operaciones-1118480000.html",
            "title": "Analista de Operaciones",
            "company": "Ransa",
            "location": "Callao",
            "description": "Gestión de almacenes con SAP y Excel. Modalidad presencial.",
            "application_status": "saved",
        },
    )
    assert api_res.status_code == 200
    payload = api_res.json()
    assert payload["source"] == "Bumeran"
    assert payload["company"] == "Ransa"
    assert payload["application_status"] == "saved"

    # The link form can save a favorite without tracking it, then record a submission.
    other_url = "https://example.com/jobs/unique-offer"
    saved = api.post("/api/jobs/import-url", json={"url": other_url, "title": "Analista de Inventarios", "favorite": True})
    assert saved.status_code == 200
    assert saved.json()["is_favorite"] is True
    assert saved.json()["application_status"] is None
    applied = api.post("/api/jobs/import-url", json={"url": other_url, "application_status": "applied"})
    assert applied.status_code == 200
    assert applied.json()["job_id"] == saved.json()["job_id"]
    assert applied.json()["application_status"] == "applied"

    repeated = api.post("/api/jobs/import-url", json={
        "url": "https://pe.computrabajo.com/trabajo-de-practicante-pre-de#F80A7C8E2B149A0561373E686DCF3405",
        "application_status": "applied",
    })
    assert repeated.status_code == 200
    assert repeated.json()["application_status"] == "interview"


def test_search_saved_jobs_and_recommendations_exclude_applied_and_hidden_by_default():
    jobs = _seed_market()
    p_id = next(j["id"] for j in jobs if j["title"] == "Practicante de Procesos")
    l_id = next(j["id"] for j in jobs if j["title"] == "Analista de Logística")
    c_id = next(j["id"] for j in jobs if j["title"] == "Practicante de Calidad")

    # Por defecto, se listan las 3 ofertas
    listed = tools.search_saved_jobs(limit=10)["jobs"]
    assert len(listed) == 3

    # Postulamos a una oferta (status='applied')
    tools.track_job_application(p_id, status="applied")
    # Ocultamos otra oferta (status='ignored' o vía set_job_user_status)
    tools.track_job_application(l_id, status="ignored")

    # search_saved_jobs ahora EXCLUYE la postulada y la oculta por defecto
    fresh = tools.search_saved_jobs(limit=10)["jobs"]
    fresh_ids = {j["id"] for j in fresh}
    assert fresh_ids == {c_id}

    # Si se pide explícitamente ver las postuladas
    with_applied = tools.search_saved_jobs(limit=10, include_applied=True)["jobs"]
    with_applied_ids = {j["id"] for j in with_applied}
    assert p_id in with_applied_ids
    assert l_id not in with_applied_ids  # sigue oculta

    # Si se pide explícitamente ver las ocultas
    with_hidden = tools.search_saved_jobs(limit=10, include_hidden=True)["jobs"]
    with_hidden_ids = {j["id"] for j in with_hidden}
    assert l_id in with_hidden_ids
    assert p_id not in with_hidden_ids  # sigue excluida por postulación

    # find_jobs_near también excluye postuladas y ocultas por defecto
    near = tools.find_jobs_near("Lima", radius_km=50)["jobs"]
    near_ids = {j["id"] for j in near}
    assert p_id not in near_ids
    assert l_id not in near_ids
    assert c_id in near_ids

    # find_jobs_near con include_applied=True incluye la postulada
    near_app = tools.find_jobs_near("Lima", radius_km=50, include_applied=True)["jobs"]
    assert p_id in {j["id"] for j in near_app}


def test_get_interview_dossier_finds_applied_offers_in_one_call(tmp_path, monkeypatch):
    import json

    from radar.cv import store as cv_store

    monkeypatch.setattr(cv_store, "data_dir", lambda: tmp_path)
    (tmp_path / "cv_master.json").write_text(
        json.dumps(
            {
                "name": "Persona de prueba",
                "summary": "Perfil ficticio de análisis.",
                "experience": [{"role": "Analista", "company": "Ejemplo SAC", "from": "2021-01", "to": "2021-12", "bullets": ["Reportes en Excel"]}],
            }
        ),
        encoding="utf-8",
    )
    jobs = _seed_market()
    p_id = next(j["id"] for j in jobs if j["title"] == "Practicante de Procesos")
    tools.update_profile("Persona de prueba", ["Procesos"], ["Lima"], {"Excel": "advanced"})
    tools.track_job_application(p_id, status="applied", notes="CV enviado el lunes")

    # A company name does not implicitly pick one of several saved offers.
    options = tools.get_interview_dossier("ACME")
    assert options["ambiguous"] and not options["found"] and len(options["matches"]) == 2
    dossier = tools.get_interview_dossier("Practicante de Procesos")
    assert dossier["found"] is True
    assert dossier["job"]["id"] == p_id
    assert dossier["job"]["your_tracking"]["status"] == "applied"
    assert "real_cv" not in dossier and dossier["job"]["your_tracking"]["notes"] == "CV enviado el lunes"
    assert dossier["baseline"] is not None

    # También funciona pasando el job_id exacto
    by_id = tools.get_interview_dossier(p_id, include_full_cv=True)
    assert by_id["found"] is True and by_id["job"]["id"] == p_id
    assert by_id["real_cv"]["summary"] == "Perfil ficticio de análisis."


def test_work_days_filter_uses_the_dashboard_groups():
    from datetime import UTC, datetime

    from radar.db.queries import list_jobs
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob

    ingest_jobs([
        RawJob('fixture', 'Analista de Logística Lunes Viernes', 'Demo', 'https://e.com/lv', location='Ate, Lima',
               description='Logística, procesos e inventarios. Horario: lunes a viernes de 8:00 a.m. a 6:00 p. m. Excel.', published_at=datetime.now(UTC)),
        RawJob('fixture', 'Analista de Logística Sabado', 'Demo', 'https://e.com/sab', location='Ate, Lima',
               description='Logística, procesos e inventarios. Horario: lunes a sábado de 8:00 a.m. a 6:00 p. m. Excel.', published_at=datetime.now(UTC)),
        RawJob('fixture', 'Analista de Logística Otro Esquema', 'Demo', 'https://e.com/otro', location='Ate, Lima',
               description='Logística, procesos e inventarios. Modalidad 5x2 con horarios rotativos. Excel.', published_at=datetime.now(UTC)),
    ])
    titles = lambda value: {job['title'] for job in list_jobs(limit=None, market_id='industrial_engineering', work_days=value, max_age_days=7)}
    assert 'Analista de Logística Lunes Viernes' in titles('Lunes a viernes')
    assert 'Analista de Logística Sabado' not in titles('Lunes a viernes')
    assert 'Analista de Logística Sabado' in titles('Lunes a sábado')
    assert 'Analista de Logística Otro Esquema' in titles('Otros')
    assert tools.search_saved_jobs(work_days='Lunes a sábado')['jobs']


def test_labor_regime_and_exclude_terms_filters():
    from datetime import UTC, datetime

    from radar.db.queries import list_jobs
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob

    ingest_jobs([
        RawJob('fixture', 'Analista de Operaciones General', 'Demo', 'https://e.com/gen', location='San Isidro, Lima',
               description='Procesos, logística y Excel. Ingreso a planilla bajo régimen general desde el primer día.', published_at=datetime.now(UTC)),
        RawJob('fixture', 'Analista de Operaciones Mype', 'Demo', 'https://e.com/mype', location='San Isidro, Lima',
               description='Procesos, logística y Excel. Ingreso a planilla MYPE desde el primer día.', published_at=datetime.now(UTC)),
        RawJob('fixture', 'Supervisor de Operaciones Contact Center', 'Demo', 'https://e.com/cc', location='San Isidro, Lima',
               description='Operaciones, KPIs y Excel. Planilla completa desde el primer día.', published_at=datetime.now(UTC)),
    ])
    sin_mype = {job['title'] for job in list_jobs(limit=None, market_id='industrial_engineering', labor_regime='sin_mype', max_age_days=7)}
    assert 'Analista de Operaciones General' in sin_mype
    assert 'Analista de Operaciones Mype' not in sin_mype
    general_only = {job['title'] for job in list_jobs(limit=None, market_id='industrial_engineering', labor_regime='general', max_age_days=7)}
    assert 'Analista de Operaciones General' in general_only
    assert 'Analista de Operaciones Mype' not in general_only
    clean = {job['title'] for job in tools.search_saved_jobs(limit=30, labor_regime='sin_mype', exclude_terms='contact center')['jobs']}
    assert 'Analista de Operaciones General' in clean
    assert 'Analista de Operaciones Mype' not in clean
    assert 'Supervisor de Operaciones Contact Center' not in clean


def test_general_without_mype_prioritizes_large_companies(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from radar.company_registry import company_key
    from radar.db.queries import list_jobs
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob

    now = datetime.now(UTC)
    ingest_jobs([
        RawJob('fixture', f'Analista de Operaciones {company}', company, f'https://e.com/{company}',
               location='San Isidro, Lima', description=description, published_at=now - timedelta(days=age))
        for company, age, description in [
            ('Grande', 2, 'Ingreso a planilla en Régimen General desde el primer día.'),
            ('Diferida', 2, 'Primero 3 meses sin planilla, luego ingreso a planilla en Régimen General.'),
            ('Desconocida', 0, 'Ingreso a planilla bajo Régimen General.'),
            ('Acreditada', 0, 'Ingreso a planilla bajo Régimen General.'),
            ('Negada', 0, 'No ofrecemos planilla en Régimen General.'),
            ('Contradictoria', 0, 'Planilla MYPE. Planilla en Régimen General.'),
            ('Autodeclarada', 0, 'Somos una PYME. Ofrecemos Régimen General.'),
        ]
    ])
    monkeypatch.setattr('radar.company_registry.company_records', lambda: {
        company_key('Grande'): {'large': True, 'remype': False},
        company_key('Acreditada'): {'large': False, 'remype': True},
    })
    result = list_jobs(limit=None, labor_regime='general_sin_mype', max_age_days=14)
    assert [job['company'] for job in result if job['url'].startswith('https://e.com/')] == ['Grande', 'Desconocida']
    result = list_jobs(limit=None, labor_regime='sin_mype', max_age_days=14)
    assert {'Acreditada', 'Contradictoria', 'Autodeclarada'}.isdisjoint({job['company'] for job in result})


def test_soft_salary_floor_keeps_unlisted_salaries():
    from datetime import UTC, datetime

    from radar.db.queries import list_jobs
    from radar.db.repository import ingest_jobs
    from radar.domain.models import RawJob

    ingest_jobs([
        RawJob('fixture', 'Analista Bajo Sueldo', 'Demo', 'https://e.com/low', location='San Isidro, Lima',
               salary_min=1500, salary_max=1500, salary_currency='PEN',
               description='Procesos y Excel.', published_at=datetime.now(UTC)),
        RawJob('fixture', 'Analista Sin Sueldo', 'Demo', 'https://e.com/none', location='San Isidro, Lima',
               description='Procesos y Excel.', published_at=datetime.now(UTC)),
        RawJob('fixture', 'Analista Buen Sueldo', 'Demo', 'https://e.com/high', location='San Isidro, Lima',
               salary_min=2800, salary_max=2800, salary_currency='PEN',
               description='Procesos y Excel.', published_at=datetime.now(UTC)),
    ])
    soft = {job['title'] for job in list_jobs(limit=None, min_salary=2000, include_unlisted_salary=True, max_age_days=7)}
    assert 'Analista Buen Sueldo' in soft
    assert 'Analista Sin Sueldo' in soft
    assert 'Analista Bajo Sueldo' not in soft
    strict = {job['title'] for job in list_jobs(limit=None, min_salary=2000, include_unlisted_salary=False, max_age_days=7)}
    assert 'Analista Buen Sueldo' in strict
    assert 'Analista Sin Sueldo' not in strict


def test_search_saved_jobs_centers_snippet_on_search_match():
    from datetime import UTC, datetime

    from radar.db.repository import ingest_jobs as store
    from radar.domain.models import RawJob

    long_desc = (
        "Importante empresa industrial líder en manufactura se encuentra en búsqueda del mejor talento. "
        * 3
        + "Beneficios: almuerzo cubierto al 72% en comedor de planta y utilidades."
    )
    store([RawJob("t", "Asistente de Planta", "Plastisur", "https://e.com/p1", location="Lima",
                  description=long_desc, published_at=datetime.now(UTC))])
    hits = tools.search_saved_jobs(search="almuerzo")["jobs"]
    assert len(hits) == 1
    assert "almuerzo cubierto al 72%" in hits[0]["snippet"]


def test_mcp_application_interview_and_archive_share_tracking(monkeypatch):
    from radar.processes import list_processes

    job_id = _seed_market()[0]["id"]
    applied = tools.track_job_application(job_id, "applied", "CV enviado")
    monkeypatch.setenv("RADAR_MCP_ALLOW_WRITES", "1")
    track = _mcp_instance()._tool_manager._tools["track_job_application"].fn
    track(job_id=job_id, status="responded")
    contact, = list_processes()["processes"]
    assert contact["stage"] == "contact"
    track(job_id=job_id, status="interview")
    track(job_id=job_id, status="offer")
    track(job_id=job_id, status="responded")
    process, = list_processes()["processes"]
    assert process["stage"] == "offer" and process["id"] == contact["id"]
    assert process["source_application_id"] == applied["application_id"]
    track(job_id=job_id, status="offer")
    assert list_processes()["processes"] == [process]

    track(job_id=job_id, status="rejected")
    full, = tools.list_job_applications()["applications"]
    compact, = tools.list_job_applications(compact=True)["applications"]
    assert full["status"] == compact["status"] == "rejected"
    assert full["notes"] == "CV enviado"
    assert compact == {key: full[key] for key in ("job_id", "title", "company", "status", "applied_at", "url")}
    assert list_processes()["processes"] == [process]


def test_mcp_veto_is_reversible_and_reasons_are_opt_in(monkeypatch):
    _seed_market()
    monkeypatch.setenv("RADAR_MCP_ALLOW_WRITES", "1")
    registry = _mcp_instance()._tool_manager._tools
    change = registry["manage_company_veto"].fn
    listing = registry["list_company_vetoes"].fn
    with pytest.raises(ValueError):
        change(name="Confidencial", action="exclude")
    change(name="Beta", action="exclude", reason="Privado")
    assert "reason" not in listing()["companies"][0]
    assert listing(include_reasons=True)["companies"][0]["reason"] == "Privado"
    assert not tools.search_saved_jobs(search="Beta")["jobs"]
    assert not change(name="Bet", action="restore")["removed"]
    assert change(name="Beta", action="restore")["removed"]
    assert listing()["companies"] == [] and tools.search_saved_jobs(search="Beta")["jobs"]
    monkeypatch.delenv("RADAR_MCP_ALLOW_WRITES")
    with pytest.raises(ValueError, match="solo lectura"):
        change(name="Beta", action="exclude")


def test_mcp_favorite_batch_rolls_back_on_unknown_job():
    import sqlite3

    first = _seed_market()[0]["id"]
    with pytest.raises(sqlite3.IntegrityError):
        tools.favorite_job("", job_ids=[first, "invalid-job"])
    assert tools.list_favorites()["jobs"] == []


def test_mcp_update_process_one_call_preserves_details_and_protects_private_fields(monkeypatch):
    from radar.freshness import visible_date_bounds
    from radar.processes import list_processes

    jobs = _seed_market()
    tools.track_job_application("", "applied", job_ids=[job["id"] for job in jobs])
    monkeypatch.setenv("RADAR_MCP_ALLOW_WRITES", "1")
    change = _mcp_instance()._tool_manager._tools["update_process"].fn
    ambiguous = change(target="acme", stage="interview")
    assert ambiguous["updated"] == 0 and len(ambiguous["matches"]) == 2
    assert not list_processes()["processes"]
    assert not change(target="nonexistent", stage="contact")["updated"]
    result = change(target="logistica, beta", stage="assessment", due_time="10:30", due_date="mañana",
                    next_step="Prueba", url="https://example.org/private", notes="Nota 1", recruiter="Persona")
    assert result["updated"] == 1 and result["due_date"] == visible_date_bounds(1)[1]
    assert "private" not in str(result) and "Nota 1" not in str(result)
    assert tools.list_job_applications(status="responded", compact=True)["applications"][0]["job_id"] == result["job_id"]
    assert tools.get_job_details(result["job_id"])["your_tracking"] == {"status": "responded", "stage": "assessment"}
    listed, = tools.list_active_processes()["processes"]
    assert listed["stage"] == "assessment" and listed["due_time"] == "10:30"
    assert "private" not in str(listed) and "recruiter" not in listed and "notes" not in listed
    change(target=result["id"], stage="interview", meeting_mode="Meet")
    change(target=result["job_id"], notes="Nota 2")
    process, = list_processes()["processes"]
    assert process["notes"] == "Nota 1\nNota 2" and process["recruiter"] == "Persona"
    assert process["stage"] == "interview" and process["meeting_mode"] == "Meet"
    assert process["url"] != process["offer_url"] and process["due_time"] == "10:30"
    with pytest.raises(ValueError):
        change(target=result["id"], stage="offer", due_time="25:30")
    assert list_processes()["processes"] == [process]
    monkeypatch.delenv("RADAR_MCP_ALLOW_WRITES")
    with pytest.raises(ValueError, match="solo lectura"):
        change(target=result["job_id"], stage="contact")


def test_update_process_matches_edited_names_and_unlinked_records_but_not_archives():
    from radar.processes import ProcessArchive, ProcessInput, archive_process, create_process

    job = _seed_market()[0]
    linked = create_process(ProcessInput(company="Empresa Perú", title="Operaciones", job_id=job["id"]), True)
    other = create_process(ProcessInput(company="Empresa Perú", title="Compras"))
    assert tools.update_process("empresa peru", "assessment")["ambiguous"]
    assert tools.update_process("peru compras", "interview")["id"] == other["id"]
    assert tools.update_process("operaciones peru", "assessment")["id"] == linked["id"]
    assert tools.list_job_applications(query="empresa peru", compact=True)["applications"][0]["job_id"] == job["id"]
    archive_process(other["id"], ProcessArchive(archived=True))
    assert tools.update_process(other["id"], "offer")["updated"] == 0
    assert tools.update_process("empresa peru", "contact")["id"] == linked["id"]
    assert len(tools.list_job_applications()["applications"]) == 1


def test_tracking_by_title_before_first_application(monkeypatch):
    from radar.db.database import connection

    jobs = _seed_market()
    monkeypatch.setenv("RADAR_MCP_ALLOW_WRITES", "1")
    track = _mcp_instance()._tool_manager._tools["track_job_application"].fn
    ambiguous = track(job_id="ACME", status="applied")
    assert ambiguous["updated"] == 0 and len(ambiguous["matches"]) == 2
    assert not tools.list_job_applications()["applications"]
    target = next(job for job in jobs if job["company"] == "Beta")
    with connection() as conn:
        conn.execute("UPDATE jobs SET is_active=0, published_at='2020-01-01' WHERE id=%s", (target["id"],))
    assert track(job_id="logistica beta", status="applied")["job_id"] == target["id"]
    with pytest.raises(ValueError, match="No se encontró"):
        track(job_id="%", status="applied")


def test_mcp_track_application_by_query_batch_and_sql_filters():
    jobs = _seed_market()
    first, second = jobs[0]["id"], jobs[1]["id"]
    tools.track_job_application(first, status="applied", notes="Lote", job_ids=[first, second])
    filtered = tools.list_job_applications(compact=True, query=jobs[0]["title"][:12], status="applied")["applications"]
    assert len(filtered) == 1 and filtered[0]["job_id"] == first

    moved = tools.track_job_application(jobs[0]["title"][:12], status="interview")
    assert moved["job_id"] == first and moved["status"] == "interview"

    archived = tools.track_job_application(first, status="rejected", job_ids=[first, second])
    assert archived["updated"] == 2 and archived["status"] == "rejected"
    assert tools.list_job_applications(status="applied")["applications"] == []

    third = jobs[2]["id"]
    tools.track_job_application(first, status="applied")
    tools.track_job_application(third, status="applied")
    tools.track_job_application(third, status="archived")
    assert [row["job_id"] for row in tools.list_job_applications(status="applied")["applications"]] == [first]
    assert third in {row["job_id"] for row in tools.list_job_applications(status="archived")["applications"]}
    by_id = {row["job_id"]: row for row in tools.list_job_applications()["applications"]}
    assert by_id[first]["archived_at"] is None and by_id[third]["archived_at"] is not None

    fav_batch = tools.favorite_job("", favorite=True, job_ids=[first, second])
    assert fav_batch == {"updated": 2, "is_favorite": True, "job_ids": [first, second]}
    assert tools.favorite_job(first, favorite=False) == {"job_id": first, "is_favorite": False}


def test_recommendations_prioritize_regime_salary_and_nearby_district():
    from datetime import UTC, datetime

    from radar.db.repository import ingest_jobs as store
    from radar.domain.models import RawJob

    now = datetime.now(UTC)
    store([
        RawJob("t", "Analista de Procesos General", "CorpA", "https://e.com/g", location="San Luis, Lima",
               work_mode="onsite",
               description="Excel avanzado y Power BI avanzado. Planilla régimen general. Horario lunes a viernes.",
               published_at=now, salary_min=2200, salary_currency="PEN"),
        RawJob("t", "Analista de Procesos Sin Sueldo", "CorpB", "https://e.com/ns", location="San Luis, Lima",
               work_mode="onsite",
               description="Excel avanzado y Power BI avanzado. Planilla completa. Horario lunes a viernes.",
               published_at=now),
        RawJob("t", "Analista de Procesos MYPE Alta", "PymeA", "https://e.com/ma", location="San Luis, Lima",
               work_mode="onsite",
               description="Excel avanzado y Power BI avanzado. Planilla régimen MYPE. Horario lunes a viernes.",
               published_at=now, salary_min=2500, salary_currency="PEN"),
        RawJob("t", "Analista de Procesos MYPE Baja", "PymeB", "https://e.com/mb", location="San Luis, Lima",
               work_mode="onsite",
               description="Excel avanzado y Power BI avanzado. Planilla régimen MYPE. Horario lunes a viernes.",
               published_at=now, salary_min=2000, salary_currency="PEN"),
    ])
    from radar.db.database import connection
    from radar.markets import save_search_profile

    with connection() as conn:
        conn.execute("UPDATE jobs SET salary_period='month' WHERE salary_min IS NOT NULL")
    save_search_profile('industrial_engineering', {'priority': {'mype_percent': 90}})
    tools.update_profile("Demo", ["Procesos"], ["San Luis"], {"Excel": "advanced", "Power BI": "advanced"})
    feed = tools.get_today_feed(limit=10, min_salary=2100)["jobs"]
    by_title = {j["title"]: j for j in feed}

    assert by_title["Analista de Procesos General"]["priority_tier"] == "A"
    assert by_title["Analista de Procesos General"]["distance_km"] is not None
    assert by_title["Analista de Procesos General"]["distance_km"] < 5.0
    assert by_title["Analista de Procesos Sin Sueldo"]["priority_tier"] == "B"
    assert "Sin sueldo publicado" in by_title["Analista de Procesos Sin Sueldo"]["priority_flags"]
    assert by_title["Analista de Procesos MYPE Alta"]["priority_tier"] == "B"
    assert by_title["Analista de Procesos MYPE Alta"]["effective_salary"] == 2250
    assert by_title["Analista de Procesos MYPE Baja"]["priority_tier"] == "C"
    assert by_title["Analista de Procesos MYPE Baja"]["effective_salary"] == 1800
    titles = [j["title"] for j in feed]
    assert titles.index("Analista de Procesos General") < titles.index("Analista de Procesos MYPE Alta") < titles.index("Analista de Procesos MYPE Baja")
