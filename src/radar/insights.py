"""Consultas de solo lectura para responder preguntas abiertas sobre el mercado y las ofertas.

Todo se calcula por código sobre SQLite; el agente y el MCP solo lo leen y lo explican.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter
from typing import Any

from radar.careers import WEIGHT_KEYS, effective_weights
from radar.db.analytics import QueryError, QueryTimeout, describe_schema, run_readonly_query
from radar.db.database import connection
from radar.db.queries import get_profile, list_jobs, skill_overview
from radar.feed import skill_impact
from radar.freshness import DEFAULT_MAX_AGE_DAYS
from radar.geolocation import infer_job_location, infer_location
from radar.links import google_maps_search_url
from radar.query_context import CURRENT_QUERY

BREAKDOWNS = ("area", "place", "company", "work_mode", "seniority", "source", "sector")
DESCRIPTION_LIMIT = 3000


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else (value or [])


def resolve_job_id(value: str) -> str:
    """Resolve an exact saved portal URL locally without fetching it."""
    value = value.strip()
    if not value.startswith(("https://", "http://")):
        return value
    with connection() as conn:
        rows = conn.execute("SELECT DISTINCT job_id FROM job_sources WHERE source_url=%s LIMIT 2", (value,)).fetchall()
    if len(rows) != 1:
        raise ValueError("El enlace no identifica una única oferta guardada en Radar.")
    return str(rows[0][0])


def job_details(job_id: str, *, compact: bool = False) -> dict[str, Any]:
    """Ficha completa de una oferta: datos, skills exigidas, puntaje personal y seguimiento."""
    job_id = resolve_job_id(job_id)
    with connection() as conn:
        row = conn.execute(
            """SELECT j.id, j.title, c.name, j.location, j.seniority, j.work_mode, j.employment_type,
            j.salary_min, j.salary_max, j.salary_currency, j.salary_period, j.published_at, j.sector,
            j.hours_per_week, j.schedule_text, j.application_status, j.relevance_tier,
            COALESCE(j.description_clean, j.description_raw),
            (SELECT ia.name FROM job_areas ja JOIN industrial_areas ia ON ia.id=ja.area_id
             WHERE ja.job_id=j.id AND ja.is_primary=1),
            (SELECT source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1),
            EXISTS(SELECT 1 FROM job_user_favorites f WHERE f.job_id=j.id)
            FROM jobs j LEFT JOIN companies c ON c.id=j.company_id WHERE j.id=%s""",
            (job_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Oferta no encontrada: {job_id}")
        skills = conn.execute(
            "SELECT s.name, js.requirement_type FROM job_skills js JOIN skills s ON s.id=js.skill_id WHERE js.job_id=%s ORDER BY s.name",
            (job_id,),
        ).fetchall()
        application = conn.execute("""SELECT a.status, a.notes, p.stage FROM applications a
            LEFT JOIN processes p ON p.job_id=a.job_id AND p.archived_at IS NULL AND p.stage<>'closed'
                AND a.personal_archived_at IS NULL AND a.status IN ('responded','interview','offer')
            WHERE a.job_id=%s""", (job_id,)).fetchone()
    profile = get_profile()
    fit = _fit(job_id, profile["id"], compact=compact) if profile else None
    if fit:
        from radar.careers import active_pack

        fit["scope"] = {"type": "reference_career", "market_id": active_pack().id}
    scope = CURRENT_QUERY.get()
    projection = None
    if scope:
        from radar.markets import backfill_market

        market_id = scope.values()["market_id"]
        backfill_market(market_id)
        with connection() as conn:
            projection = conn.execute("SELECT areas,skills,relevance_tier FROM job_market_classifications WHERE job_id=%s AND market_id=%s",
                                      (job_id, market_id)).fetchone()
        if projection:
            skills = [(s["name"], s["requirement_type"]) for s in _json(projection[1])]
    place = infer_job_location(row[3], row[1], row[17])
    return {
        "id": row[0], "title": row[1], "company": row[2], "location": row[3],
        "place": place.label if place else None, "seniority": row[4], "work_mode": row[5],
        "employment_type": row[6], "salary": {"min": row[7], "max": row[8], "currency": row[9], "period": row[10]},
        "published_at": str(row[11]) if row[11] else None, "sector": row[12],
        "hours_per_week": row[13], "schedule": row[14], "application_status": row[15],
        "relevance": projection[2] if projection else row[16],
        "area": _json(projection[0])[0]["name"] if projection else row[18], "url": row[19], "is_favorite": bool(row[20]),
        "google_maps_url": google_maps_search_url(row[2], place.label if place else row[3]),
        "skills": [{"name": s[0], "requirement": s[1]} for s in skills],
        "description": (row[17] or "")[:DESCRIPTION_LIMIT],
        "description_truncated": len(row[17] or "") > DESCRIPTION_LIMIT,
        "your_tracking": ({"status": application[0], "notes": application[1],
                           **({"stage": application[2]} if application[2] else {})} if application else None),
        "fit": fit,
    }


def _fit(job_id: str, profile_id: str, *, compact: bool = False) -> dict[str, Any] | None:
    with connection() as conn:
        row = conn.execute(
            """SELECT total_score, area_score, skills_score, seniority_score, education_score,
            location_score, preference_score, strong_matches, missing_skills, reason, assessment, algorithm_version,
            (SELECT content_hash FROM jobs WHERE id=job_scores.job_id)
            FROM job_scores WHERE job_id=%s AND profile_id=%s""",
            (job_id, profile_id),
        ).fetchone()
    if row is None:
        return None
    evidence = _json(row[10]) or {}
    from radar.scoring import current_profile_fingerprint

    stale = (not evidence or evidence.get("profile_hash") != current_profile_fingerprint()
             or evidence.get("content_hash") != row[12])
    if compact:
        if stale:
            return {"stale": True}
        return {"total": round(row[0], 1), "stale": False,
                "assessment": {key: evidence[key] for key in ("lower_bound", "upper_bound", "coverage") if key in evidence},
                "missing_skills": _json(row[8])}
    weights = evidence.get("weights") or effective_weights()
    parts = dict(zip(WEIGHT_KEYS, row[1:7], strict=True))
    return {
        "total": round(row[0], 1),
        "assessment": evidence, "algorithm_version": row[11], "stale": stale,
        "dimensions": [
            {"name": k, "score": round(v, 1), "weight": round(weights[k], 3), "contribution": round(v * weights[k], 1),
             "evidence": evidence.get("dimensions", {}).get(k)}
            for k, v in parts.items()
        ],
        "strong_matches": _json(row[7]), "missing_skills": _json(row[8]), "reason": row[9],
    }


def compare(job_ids: list[str]) -> dict[str, Any]:
    if not 2 <= len(job_ids) <= 4:
        raise ValueError("Compara entre 2 y 4 ofertas.")
    jobs = [job_details(j, compact=True) for j in job_ids]
    skill_sets = [{s["name"] for s in j["skills"]} for j in jobs]
    rows = []
    for index, job in enumerate(jobs):
        others = set().union(*(s for i, s in enumerate(skill_sets) if i != index))
        fit = job["fit"] if job["fit"] and not job["fit"].get("stale") else {}
        rows.append({
            **{k: job[k] for k in ("id", "title", "company", "place", "seniority", "work_mode", "salary", "area", "url",
                                     "hours_per_week", "schedule", "application_status")},
            "fit_total": fit.get("total"),
            "fit_assessment": fit.get("assessment"),
            "fit_scope": fit.get("scope"),
            "missing_skills": fit.get("missing_skills", []),
            "only_here": sorted(skill_sets[index] - others),
        })
    return {"jobs": rows, "common_skills": sorted(set.intersection(*skill_sets))}


def skill_demand(area: str | None = None, max_age_days: int = 30, limit: int = 15) -> dict[str, Any]:
    scope = CURRENT_QUERY.get()
    if scope:
        from radar.markets import market_skills

        filters = {k: v for k, v in scope.values().items() if k not in {"place", "near", "radius_km"}}
        data = market_skills(**filters)
    else:
        data = skill_overview(max_age_days=max_age_days, area=area)
    rows = [
        {"skill": s["name"], "type": s["skill_type"], "jobs": s["job_count"], "required_in": s["required_count"],
         "share_pct": round(s["share"] * 100, 1), "your_level": s["user_level"]}
        for s in data["skills"][: min(max(limit, 1), 40)]
    ]
    return {"total_jobs": data["total_jobs"], "max_age_days": max_age_days, "area": area, "skills": rows}


def market_breakdown(by: str, max_age_days: int = DEFAULT_MAX_AGE_DAYS, limit: int = 10, area: str | None = None,
                     place: str | None = None, sector: str | None = None, exclude_sector: str | None = None,
                     search: str | None = None) -> dict[str, Any]:
    """Cuenta ofertas vigentes agrupadas por área, lugar, empresa, modalidad, nivel, sector o portal, con filtros
    opcionales (`exclude_sector` acepta varios separados por coma)."""
    if by not in BREAKDOWNS:
        raise ValueError(f"`by` debe ser uno de {', '.join(BREAKDOWNS)}")
    excluded = [x.strip() for x in (exclude_sector or "").split(",") if x.strip()]
    counter: Counter[str] = Counter()
    if by == "source" and (area or place or sector or excluded or search):
        raise ValueError("`by=source` no admite filtros")
    if by == "source":
        eligible = list_jobs(limit=None, max_age_days=max_age_days, relevance_tier="market")
        with connection() as conn:
            rows = conn.execute(
                """SELECT s.name, count(DISTINCT j.id) FROM jobs j JOIN job_sources js ON js.job_id=j.id
                JOIN sources s ON s.id=js.source_id
                WHERE j.id IN (SELECT value FROM json_each(%s)) GROUP BY s.name""",
                (json.dumps([j["id"] for j in eligible]),),
            ).fetchall()
        counter.update({r[0]: r[1] for r in rows})
        total = len(eligible)
    else:
        kwargs = {"limit": None, "max_age_days": max_age_days, "area": area, "search": search, "sector": sector,
                  "exclude_sectors": excluded or None}
        jobs = list_jobs(relevance_tier="market", **kwargs)
        if place:
            wanted = " ".join(place.lower().split())

            def in_place(job: dict[str, Any]) -> bool:
                point = infer_job_location(job["location"], job["title"], job.get("description_clean"))
                return wanted in " ".join((job["location"] or "").lower().split()) or bool(point and point.label.lower() == wanted)
            jobs = [job for job in jobs if in_place(job)]
        total = len(jobs)
        place_precision: dict[str, str] = {}
        for job in jobs:
            if by == "place":
                point = infer_location(job["location"])
                key = point.label if point else None
                if point and key:
                    place_precision[key] = point.precision
            else:
                key = {"area": job["primary_area"], "company": job["company"], "work_mode": job["work_mode"],
                       "seniority": job["seniority"], "sector": job["sector"], "source": job.get("source")}[by]
            counter[key or "sin dato"] += 1
    rows = []
    for k, n in counter.most_common(min(max(limit, 1), 30)):
        row = {"value": k, "jobs": n}
        # "district" es un distrito real; "city"/"department" (p.ej. "Lima" sin distrito) es una oferta
        # sin ubicación precisa, no un distrito más — se marca para que no se compare como si lo fuera.
        if by == "place" and place_precision.get(k) not in (None, "district"):
            row["precision"] = place_precision[k]
        rows.append(row)
    return {"by": by, "max_age_days": max_age_days, "total": total,
            "filters": {k: v for k, v in {"area": area, "place": place, "sector": sector, "exclude_sector": exclude_sector,
                                          "search": search}.items() if v},
            "rows": rows}


PRODUCTION_TERMS = ("producción", "produccion", "manufactura", "planta", "operario", "operaria",
                    "maquinista", "ensamble", "control de calidad")


def _place_summarizer(max_age_days: int):
    """Devuelve `summarize(place)`: resumen de las ofertas vigentes de un distrito o ciudad."""
    jobs = list_jobs(limit=None, max_age_days=max_age_days, relevance_tier="market")

    def normalize(value: str) -> str:
        return " ".join(value.lower().replace(",", " ").split())

    def belongs(job: dict[str, Any], place: str) -> bool:
        location = normalize(job.get("location") or "")
        target = normalize(place)
        point = infer_job_location(job.get("location"), job.get("title"), job.get("description_clean"))
        return target in location or bool(point and target == normalize(point.label))

    def top(counter: Counter, n: int = 4) -> list[dict[str, Any]]:
        return [{"name": name, "jobs": count} for name, count in counter.most_common(n)]

    from radar.analysis import salary_samples

    def summarize(place: str) -> dict[str, Any]:
        selected = [job for job in jobs if belongs(job, place)]
        production = [job for job in selected if any(
            term in " ".join(str(job.get(key) or "") for key in ("title", "primary_area", "location")).lower()
            for term in PRODUCTION_TERMS)]
        groups, _ = salary_samples(selected, minimums=SALARY_FLOOR)
        salaries = groups.get(("PEN", "month"), [])
        return {"place": place, "jobs": len(selected),
                "top_areas": top(Counter(j.get("primary_area") or "sin área" for j in selected)),
                "top_companies": top(Counter(j.get("company") or "sin empresa" for j in selected), 5),
                "work_mode": top(Counter(j.get("work_mode") or "no indicado" for j in selected)),
                "seniority": top(Counter(j.get("seniority") or "no indicado" for j in selected)),
                "salary_pen": {"count": len(salaries), "median": round(statistics.median(salaries))} if salaries else None,
                "production": {"jobs": len(production),
                               "share_pct": round(len(production) / len(selected) * 100, 1) if selected else 0,
                               "titles": [j.get("title") for j in production[:5]]}}

    return summarize


def place_profile(place: str, max_age_days: int = 30) -> dict[str, Any]:
    """Radiografía de un solo distrito o ciudad: conteo de ofertas y su mezcla."""
    return {"max_age_days": max_age_days, **_place_summarizer(max_age_days)(place)}


def compare_places(place_a: str, place_b: str, max_age_days: int = 30, focus: str | None = None) -> dict[str, Any]:
    """Compara dos distritos en varias dimensiones: volumen, áreas, modalidad, seniority, salario mediano y
    señales de producción. `focus` (opcional, texto libre como «producción») solo resalta ese tramo."""
    summarize = _place_summarizer(max_age_days)
    return {"max_age_days": max_age_days, "focus": focus, "places": [summarize(place_a), summarize(place_b)],
            "note": "Compara todas las dimensiones; «production» es solo una señal por palabras clave en título, área y ubicación."}


# Pisos de plausibilidad para un sueldo mensual: por debajo suele ser un dato mal cargado ("S/ 1").
SALARY_FLOOR = {"PEN": 500.0, "USD": 150.0}


def salary_stats(area: str | None = None, place: str | None = None, max_age_days: int = 60) -> dict[str, Any]:
    """Salarios declarados (no todas las ofertas los publican). Se resume por moneda y periodo."""
    from radar.analysis import salary_samples

    focused_jobs = list_jobs(limit=None, max_age_days=max_age_days, area=area, relevance_tier="market")
    if place and not CURRENT_QUERY.get():
        focused_jobs = [job for job in focused_jobs if
                        (point := infer_location(job["location"])) and point.label.casefold() == place.casefold()]
    groups, discarded = salary_samples(focused_jobs, minimums=SALARY_FLOOR)
    declared = sum(map(len, groups.values()))
    return {
        "jobs_considered": len(focused_jobs), "jobs_with_usable_salary": declared,
        "salary_share": declared / len(focused_jobs) if focused_jobs else 0, "area": area, "place": place,
        "discarded_implausible": discarded,
        "note": "Solo ofertas que publican salario (suele ser una minoría); se descartan montos implausibles.",
        "groups": [
            {"currency": c, "period": p, "count": len(v), "min": round(min(v)), "median": round(statistics.median(v)),
             "max": round(max(v))}
            for (c, p), v in sorted(groups.items())
        ],
    }


def learning_plan(limit: int = 5) -> dict[str, Any]:
    """Skills que conviene aprender: impacto en tu encaje combinado con la demanda del mercado."""
    impact = skill_impact(30)
    if impact.get("available") is False:
        return impact
    if not impact.get("profile_configured"):
        return {"profile_configured": False, "skills": []}
    demand = {s["skill"]: s for s in skill_demand(limit=40)["skills"]}
    ranked = []
    for item in impact["skills"][: min(max(limit, 1), 10)]:
        d = demand.get(item["skill"], {})
        ranked.append({**item, "market_share_pct": d.get("share_pct"), "required_in": d.get("required_in")})
    return {"profile_configured": True, "skills": ranked, "threshold": impact["threshold"]}


def readonly_sql(sql: str, max_rows: int = 50) -> dict[str, Any]:
    """SQL de solo lectura (SELECT/WITH) con tope de filas y tiempo. Los errores incluyen el esquema."""
    try:
        return run_readonly_query(sql, max_rows=min(max_rows, 50))
    except (QueryError, QueryTimeout) as exc:
        raise ValueError(f"{exc}. Tablas y columnas: {_schema_names()}") from exc


def _schema_names() -> str:
    """Esquema compacto (solo nombres) para que un error de SQL se corrija en el siguiente intento."""
    tables = data_schema()["tables"]
    return "; ".join(f"{t['table']}({','.join(c['name'] for c in t['columns'] if c['name'] not in ('description_raw',))})" for t in tables)[:1100]


def data_schema() -> dict[str, Any]:
    return describe_schema()
