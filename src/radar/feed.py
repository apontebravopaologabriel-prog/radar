"""Feed "Hoy" y simulador de impacto de skills: consultas deterministas sobre el score guardado."""

from __future__ import annotations

from typing import Any

from radar.careers import effective_weights
from radar.db.database import connection
from radar.db.queries import get_profile, list_jobs, recommendations
from radar.freshness import DEFAULT_MAX_AGE_DAYS

HIGH_FIT = 70.0
DEFAULT_MIN_SALARY_PEN = 2000.0
INTERN_MIN_SALARY_PEN = 1130.0
MYPE_EQUIVALENT_FACTOR = 0.85
FEES_EQUIVALENT_FACTOR = 0.80
TIER_ORDER = {"A": 0, "B": 1, "C": 2}


def _home_origin():
    from radar.cv import store as cv_store
    from radar.geolocation import infer_location

    cv = cv_store.load_profile() or {}
    place = cv.get("home_district") or default_place()
    return infer_location(place) if place else None


def _descriptions_by_id(job_ids: list[str]) -> dict[str, str]:
    if not job_ids:
        return {}
    import json

    with connection() as conn:
        rows = conn.execute(
            "SELECT id, COALESCE(description_clean, description_raw, '') FROM jobs "
            "WHERE id IN (SELECT value FROM json_each(%s))",
            (json.dumps(job_ids),),
        ).fetchall()
    return {str(r[0]): r[1] or "" for r in rows}


def prioritize_recommendations(
    jobs: list[dict[str, Any]],
    *,
    min_salary: float = DEFAULT_MIN_SALARY_PEN,
) -> list[dict[str, Any]]:
    """Enriquece ofertas ya puntuadas con régimen, días, km y prioridad A/B/C sin leer descripciones vía IA."""
    if not jobs:
        return []
    from radar.cv.store import distance_km
    from radar.geolocation import infer_location
    from radar.work_conditions import work_conditions

    descs = _descriptions_by_id([j["id"] for j in jobs])
    origin = _home_origin()
    enriched: list[dict[str, Any]] = []

    for job in jobs:
        desc = descs.get(job["id"], "")
        cond = work_conditions(desc) if desc else {}
        regime = (cond.get("labor_regime") or ("No indicado", ""))[0]
        work_days = (cond.get("work_days") or ("No indicado", ""))[0]

        km: float | None = None
        if origin and job.get("location") and job.get("work_mode") != "remote":
            point = infer_location(job["location"])
            if point and point.precision == "district":
                km = round(distance_km(origin, point), 1)

        raw_sal = job.get("salary_min") or job.get("salary_max")
        currency = (job.get("salary_currency") or "PEN").upper()
        plausible_pen = raw_sal is not None and currency == "PEN" and raw_sal >= 500
        factor = MYPE_EQUIVALENT_FACTOR if regime == "MYPE/REMYPE explícito" else (
            FEES_EQUIVALENT_FACTOR if regime == "Honorarios explícitos" else 1.0
        )
        eff_sal = round(raw_sal * factor) if plausible_pen else None

        is_intern = "practicante" in (job.get("title") or "").lower()
        floor = min(min_salary, INTERN_MIN_SALARY_PEN) if is_intern else min_salary
        score = job.get("score") or 0.0

        flags: list[str] = []
        if not plausible_pen:
            flags.append("Sin sueldo publicado")
        elif eff_sal is not None and eff_sal < floor:
            flags.append(f"Bajo piso (equiv. S/ {eff_sal:,})")
        if regime == "MYPE/REMYPE explícito":
            flags.append(f"MYPE (equiv. S/ {eff_sal:,})" if eff_sal else "MYPE/REMYPE")
        elif regime == "Honorarios explícitos":
            flags.append("Honorarios (RxH)")
        if work_days not in {"Lunes a viernes", "No indicado"}:
            flags.append(work_days)
        if km is not None and km > 10.0 and job.get("work_mode") != "remote":
            flags.append(f"{km} km")

        if (
            score < 55.0
            or (eff_sal is not None and eff_sal < floor)
            or (regime == "Honorarios explícitos" and (eff_sal is None or eff_sal < floor * 1.12))
        ):
            tier = "C"
        elif (
            score >= 65.0
            and regime not in {"MYPE/REMYPE explícito", "Honorarios explícitos"}
            and work_days in {"Lunes a viernes", "No indicado"}
            and (km is None or km <= 10.0 or job.get("work_mode") == "remote")
        ):
            tier = "A"
        else:
            tier = "B"

        item = dict(job)
        item["labor_regime"] = regime
        item["work_days"] = work_days
        item["distance_km"] = km
        item["effective_salary"] = eff_sal
        item["priority_tier"] = tier
        item["priority_flags"] = flags
        enriched.append(item)

    enriched.sort(
        key=lambda j: (
            TIER_ORDER[j["priority_tier"]],
            -(j.get("score") or 0.0),
            -(1 if (j.get("effective_salary") or 0) >= min_salary else 0),
        )
    )
    return enriched


def _excluded_job_ids() -> set[str]:
    """Ofertas ocultas o que el usuario ya movió en su seguimiento (postuladas, descartadas...)."""
    with connection() as conn:
        hidden = conn.execute("SELECT job_id FROM job_user_status WHERE status='hidden'").fetchall()
        tracked = conn.execute(
            "SELECT job_id FROM applications WHERE status IN ('applied','responded','interview','offer','rejected','ignored','expired') UNION SELECT job_id FROM processes WHERE job_id IS NOT NULL"
        ).fetchall()
    return {r[0] for r in hidden} | {r[0] for r in tracked}


def _favorite_ids() -> set[str]:
    with connection() as conn:
        return {r[0] for r in conn.execute("SELECT job_id FROM job_user_favorites").fetchall()}


def _why(job: dict[str, Any]) -> str:
    strong = job.get("strong_matches") or []
    missing = job.get("missing_skills") or []
    parts = []
    if strong:
        parts.append("Coincide en " + ", ".join(strong[:3]))
    if missing:
        parts.append("por acreditar o reforzar: " + ", ".join(missing[:2]))
    evidence = job.get("fit_assessment") or {}
    if evidence:
        parts.append(f"cobertura {evidence['coverage']:g}%")
        if evidence.get("unaccredited_requirements"):
            parts.append("requisitos no acreditados")
    tier = job.get("priority_tier")
    if tier:
        parts.append(f"Prioridad {tier}")
    if job.get("labor_regime") and job["labor_regime"] != "No indicado":
        parts.append(job["labor_regime"])
    if job.get("distance_km") is not None:
        parts.append(f"~{job['distance_km']} km")
    return " · ".join(parts) or job.get("reason") or "Sin señales suficientes"


def today_feed(
    limit: int = 5,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    min_salary: float = DEFAULT_MIN_SALARY_PEN,
) -> dict[str, Any]:
    """Pocas ofertas frescas que encajan, priorizadas (A/B/C) con régimen, km y sueldo equivalente."""
    limit = min(max(limit, 1), 20)
    excluded = _excluded_job_ids()
    favorites = _favorite_ids()
    rec = recommendations(50, max_age_days)
    if rec.get("profile_configured"):
        candidates = [j for j in rec["jobs"] if j["id"] not in excluded]
        picks = prioritize_recommendations(candidates, min_salary=min_salary)[:limit]
        for job in picks:
            job["why"] = _why(job)
            job["is_favorite"] = job["id"] in favorites
        return {"profile_configured": True, "jobs": picks}
    # Sin perfil no hay score: se muestran las más recientes del foco de la carrera.
    rows = [
        r
        for r in list_jobs(limit=50, max_age_days=max_age_days, relevance_tier="core")
        if r["id"] not in excluded
    ][:limit]
    jobs = [
        {
            "id": r["id"],
            "title": r["title"],
            "company": r.get("company"),
            "location": r.get("location"),
            "url": r.get("url"),
            "published_at": r.get("published_at"),
            "work_mode": r.get("work_mode"),
            "score": None,
            "strong_matches": [],
            "missing_skills": [],
            "why": "Configura tu perfil para ver por qué encaja",
            "is_favorite": r["id"] in favorites,
        }
        for r in rows
    ]
    return {"profile_configured": False, "jobs": jobs}


def skill_impact(limit: int = 8, max_age_days: int = DEFAULT_MAX_AGE_DAYS) -> dict[str, Any]:
    """Qué skill faltante sube más el encaje si la aprendes (nivel básico).

    Reuses saved requirement levels and weights. Basic proficiency does not satisfy advanced
    requirements; this simulates supported points, not the likelihood of being hired.
    """
    profile = get_profile()
    from radar.careers import active_pack
    from radar.query_context import CURRENT_QUERY

    scope = CURRENT_QUERY.get()
    if scope and scope.values()["market_id"] != active_pack().id:
        return {"profile_configured": bool(profile), "available": False, "skills": [],
                "threshold": HIGH_FIT,
                "message": "El simulador de puntaje usa la carrera de referencia; no calcula impacto para este mercado."}
    if not profile:
        return {"profile_configured": False, "skills": []}
    weight = effective_weights()["skills"]
    jobs = recommendations(50, max_age_days)["jobs"]
    impact: dict[str, dict[str, Any]] = {}
    for job in jobs:
        from radar.scoring import LEVELS

        skills = job.get("fit_assessment", {}).get("skills", [])
        denominator = sum(1 if item["required"] else 0.5 for item in skills)
        for item in skills:
            if item["declared_level"] not in {None, "none"}:
                continue
            expected = item["required_level"]
            lower = min(1, LEVELS["basic"]/LEVELS[expected])*100 if expected else 50
            gain = round(weight * (lower-item["lower"]) * (1 if item["required"] else 0.5) / denominator, 2)
            if gain <= 0:
                continue
            skill = item["name"]
            entry = impact.setdefault(skill, {"skill": skill, "jobs": 0, "total_gain": 0.0, "crossing": 0})
            entry["jobs"] += 1
            entry["total_gain"] += gain
            if job["score"] < HIGH_FIT <= job["score"] + gain:
                entry["crossing"] += 1
    ranked = sorted(impact.values(), key=lambda e: (-e["crossing"], -e["total_gain"], e["skill"]))
    for entry in ranked:
        entry["avg_gain"] = round(entry["total_gain"] / entry["jobs"], 1)
        entry["total_gain"] = round(entry["total_gain"], 1)
    return {
        "profile_configured": True,
        "threshold": HIGH_FIT,
        "jobs_considered": len(jobs),
        "skills": ranked[: min(max(limit, 1), 30)],
    }


def setup_status() -> dict[str, Any]:
    """Lista de pasos de configuración con su estado, para guiar la primera conversación."""
    from radar.agent.provider import load_config
    from radar.careers import active_pack

    profile = get_profile()
    skills = len((profile or {}).get("skills", {}))
    with connection() as conn:
        fresh = conn.execute(
            "SELECT count(*) FROM jobs WHERE is_active=1 AND duplicate_status='canonical' "
            "AND published_at IS NOT NULL AND date(published_at) >= date('now', '-14 days')"
        ).fetchone()[0]
        tracked = conn.execute("SELECT count(*) FROM applications").fetchone()[0]
    pack = active_pack()
    steps = [
        {"id": "career", "done": True, "detail": f"Carrera activa: {pack.name}",
         "next_action": "Cámbiala en Ajustes o con set_career_track si no es la tuya."},
        {"id": "profile", "done": profile is not None,
         "detail": "Sin perfil" if profile is None else f"Perfil de {profile['name']}",
         "next_action": "Pregunta nombre, formación, áreas, ubicaciones y modalidad; luego propón update_profile."},
        {"id": "skills", "done": skills > 0, "detail": f"{skills} skills declaradas",
         "next_action": "Pregunta qué skills domina y con qué nivel; solo lo que afirme; propón update_profile."},
        {"id": "market", "done": fresh > 0, "detail": f"{fresh} ofertas de los últimos 14 días",
         "next_action": "Explica (get_help actualizar) que el mercado se actualiza desde la PC."},
        {"id": "tracking", "done": tracked > 0, "detail": f"{tracked} ofertas en seguimiento",
         "next_action": "Muestra get_today_feed y ofrece guardar las que le interesen."},
        {"id": "ai", "done": load_config().ready, "detail": "Clave de IA configurada",
         "next_action": "Ya estás hablando con el agente."},
    ]
    pending = [s for s in steps if not s["done"]]
    return {"complete": not pending, "steps": steps, "next": pending[0] if pending else None}


def default_place() -> str | None:
    """Primer lugar del perfil que se resuelve a un distrito o ciudad conocidos."""
    from radar.geolocation import infer_location

    for place in (get_profile() or {}).get("locations", []):
        point = infer_location(place)
        if point and point.precision in ("district", "city") and point.label != "Lima":
            return point.label
    return None


def _open_jobs(include_applied: bool = False, include_hidden: bool = False) -> list[dict[str, Any]]:
    return [
        row
        for row in list_jobs(
            limit=None,
            max_age_days=DEFAULT_MAX_AGE_DAYS,
            include_applied=include_applied,
            include_hidden=include_hidden,
        )
        if row["relevance_tier"] != "out_of_focus"
    ]


def nearby(
    place: str,
    radius_km: float = 5.0,
    limit: int = 30,
    include_applied: bool = False,
    include_hidden: bool = False,
) -> dict[str, Any]:
    """Ofertas a `radius_km` de un distrito o ciudad, de la más cercana a la más lejana.

    La distancia es entre centroides (distrito o ciudad). Las ofertas que solo indican el
    departamento se ubican en su capital y se marcan con precisión "department".
    """
    from radar.cv.store import distance_km
    from radar.geolocation import infer_location

    origin = infer_location(place)
    if origin is None or origin.precision == "department" and origin.label == "Lima":
        raise ValueError(f"Lugar desconocido: {place}")
    radius_km = min(max(radius_km, 0.5), 2500.0)
    found: list[dict[str, Any]] = []
    for row in _open_jobs(include_applied=include_applied, include_hidden=include_hidden):
        point = infer_location(row["location"])
        if point is None:
            continue
        km = distance_km(origin, point)
        if km <= radius_km:
            found.append({
                "id": row["id"], "title": row["title"], "company": row["company"],
                "location": row["location"], "place": point.label, "precision": point.precision,
                "km": km, "url": row["url"], "published_at": row["published_at"],
                "work_mode": row["work_mode"], "area": row["primary_area"],
                "is_favorite": row["is_favorite"],
            })
    found.sort(key=lambda j: (j["km"], j["published_at"] or ""))
    # `precision` distingue un distrito real ("district") de una etiqueta genérica sin distrito preciso
    # ("city"/"department", p.ej. "Lima" cuando la oferta solo dice la ciudad): sin esto, "Lima" se veía
    # como un distrito más en la tabla, cuando en realidad es la bolsa de lo que no se pudo ubicar mejor.
    by_place: dict[str, dict[str, Any]] = {}
    for job in found:
        entry = by_place.setdefault(job["place"], {"place": job["place"], "count": 0, "precision": job["precision"]})
        entry["count"] += 1
    return {
        "origin": origin.label, "radius_km": radius_km, "total": len(found),
        "jobs": found[: min(max(limit, 1), 60)],
        "by_place": sorted(by_place.values(), key=lambda x: -x["count"]),
        "precision": "centroides de distrito o ciudad (aproximado)",
    }
