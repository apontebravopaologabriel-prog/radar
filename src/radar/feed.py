"""Feed "Hoy" y simulador de impacto de skills: consultas deterministas sobre el score guardado."""

from __future__ import annotations

import re
from typing import Any

from radar.careers import effective_weights
from radar.db.database import connection
from radar.db.queries import get_profile, list_jobs, recommendations
from radar.freshness import DEFAULT_MAX_AGE_DAYS
from radar.normalize import normalize_text

HIGH_FIT = 70.0
DEFAULT_MIN_SALARY_PEN = 2000.0
INTERN_MIN_SALARY_PEN = 1130.0
MYPE_EQUIVALENT_FACTOR = 0.85
FEES_EQUIVALENT_FACTOR = 0.80
TIER_ORDER = {"A": 0, "B": 1, "C": 2}

_INTERN_RE = re.compile(r"\b(?:practicante|intern|trainee|pasante)\b")
_SENIOR_TITLE_RE = re.compile(r"\b(?:senior|sr|jefe|jefatura|gerente|subgerente|director)\b")
_TEMP_TITLE_RE = re.compile(r"\b(?:temporal|temp|por proyecto|obra determinada|servicio especifico|reemplazo|suplencia|campana)\b")
_TEMP_DESC_RE = re.compile(r"\b(?:contrato\s+(?:temporal|por\s+proyecto|por\s+obra)|modalidad\s+por\s+proyecto|obra\s+determinada)\b")
_CALL_CENTER_RE = re.compile(r"\b(?:contact\s+center|call\s+center|teleoperador\w*)\b")
_MANUAL_OPS_RE = re.compile(r"\b(?:auxiliar\s+de\s+almacen|operario\s+de\s+almacen|operario\s+logistico|estibador\w*|almacenero\w*)\b")
_HR_PAYROLL_RE = re.compile(r"\b(?:nomina|planillas|administracion\s+de\s+personal|compensaciones\s+y\s+beneficios)\b")
_ASISTENTE_SR_RE = re.compile(r"\basistente\s+(?:senior|sr)\b")
_LICENSE_RE = re.compile(r"\b(?:licencia\s+de\s+conducir|brevete|licencia\s+a\s*[-]?\s*[i123])\b")
_FAR_ZONE_TITLE_RE = re.compile(r"\b(?:huachipa|lurin|villa\s+el\s+salvador|punta\s+hermosa|ancon|pucusana|ventanilla|chorrillos)\b")
_BAD_SHIFT_RE = re.compile(r"\b(?:turno\s+(?:noche|nocturno|tarde)|(?:2|3)(?:\s*:\s*00)?\s*p\.?m\.?\s*(?:a|-|–)\s*(?:10|11)(?:\s*:\s*00)?\s*(?:p\.?m\.?)?|24\s*[x/]\s*7|madrugada)\b")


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
        shift = (cond.get("shift") or ("No indicado", ""))[0]
        contract_type = (cond.get("contract_type") or ("No indicado", ""))[0]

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

        norm_title = normalize_text(job.get("title") or "")
        norm_desc = normalize_text(desc)
        norm_both = f"{norm_title} {norm_desc}"
        is_intern = bool(_INTERN_RE.search(norm_title))
        is_asistente_sr = bool(_ASISTENTE_SR_RE.search(norm_title))
        is_senior = (bool(_SENIOR_TITLE_RE.search(norm_title)) or job.get("seniority") in {"senior", "senior_or_lead"}) and not is_asistente_sr
        is_temp = (
            contract_type == "Temporal / Obra / Suplencia"
            or bool(_TEMP_TITLE_RE.search(norm_title) or _TEMP_DESC_RE.search(norm_desc))
        )
        is_call_center = bool(_CALL_CENTER_RE.search(norm_title))
        is_manual_ops = bool(_MANUAL_OPS_RE.search(norm_title))
        is_hr_payroll = bool(_HR_PAYROLL_RE.search(norm_title))
        needs_license = bool(_LICENSE_RE.search(norm_both))
        is_far_zone = job.get("work_mode") != "remote" and (
            bool(_FAR_ZONE_TITLE_RE.search(norm_title))
            or "huachipa" in norm_desc
            or (km is not None and km > 12.0)
        )
        is_bad_shift = shift == "Rotativo" or bool(_BAD_SHIFT_RE.search(norm_both))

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
        if is_intern:
            flags.append("Practicante")
        if is_senior:
            flags.append("Senior/Jefatura")
        if is_temp:
            flags.append("Temporal/Obra/Suplencia")
        if is_call_center:
            flags.append("Contact Center")
        if is_manual_ops:
            flags.append("Operativo/Almacén")
        if is_hr_payroll:
            flags.append("RR.HH./Nómina")
        if needs_license:
            flags.append("Pide licencia")
        if is_far_zone:
            flags.append("Zona lejana en título")
        if is_bad_shift:
            flags.append("Turno rotativo/tarde/noche")

        hard_demote = (
            is_intern
            or is_senior
            or is_temp
            or is_call_center
            or is_manual_ops
            or is_hr_payroll
            or needs_license
            or is_far_zone
            or is_bad_shift
        )
        if (
            score < 55.0
            or hard_demote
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
        item["contract_type"] = contract_type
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


def build_fit_breakdown(job_id: str, *, min_salary: float = DEFAULT_MIN_SALARY_PEN) -> dict[str, Any] | None:
    """Desglose compacto y determinista del encaje de una oferta para decidir rápido en el card."""
    import json

    from radar.cv.store import distance_km
    from radar.geolocation import infer_location
    from radar.work_conditions import work_conditions

    with connection() as conn:
        row = conn.execute(
            "SELECT title, location, work_mode, seniority, salary_min, salary_max, salary_currency, "
            "COALESCE(description_clean, description_raw, '') FROM jobs WHERE id=%s",
            (job_id,),
        ).fetchone()
        if not row:
            return None
        profile = get_profile()
        if not profile:
            return None
        score_row = conn.execute(
            "SELECT total_score, strong_matches, missing_skills, assessment "
            "FROM job_scores WHERE job_id=%s AND profile_id=%s",
            (job_id, profile["id"]),
        ).fetchone()

    title, location, work_mode, seniority, sal_min, sal_max, sal_curr, desc = row
    cond = work_conditions(desc) if desc else {}
    regime = (cond.get("labor_regime") or ("No indicado", ""))[0]
    work_days, work_days_quote = cond.get("work_days") or ("No indicado", "")
    shift = (cond.get("shift") or ("No indicado", ""))[0]
    contract_type, contract_quote = cond.get("contract_type") or ("No indicado", "")

    origin = _home_origin()
    km: float | None = None
    if origin and location and work_mode != "remote":
        point = infer_location(location)
        if point and point.precision == "district":
            km = round(distance_km(origin, point), 1)

    norm_title = normalize_text(title or "")
    norm_desc = normalize_text(desc or "")
    norm_both = f"{norm_title} {norm_desc}"
    alerts: list[str] = []
    if regime == "MYPE/REMYPE explícito":
        alerts.append("MYPE/REMYPE")
    elif regime == "Honorarios explícitos":
        alerts.append("Honorarios (RxH)")
    if _INTERN_RE.search(norm_title):
        alerts.append("Practicante")
    if (_SENIOR_TITLE_RE.search(norm_title) or seniority in {"senior", "senior_or_lead"}) and not _ASISTENTE_SR_RE.search(norm_title):
        alerts.append("Senior/Jefatura")
    if contract_type == "Temporal / Obra / Suplencia" or _TEMP_TITLE_RE.search(norm_title) or _TEMP_DESC_RE.search(norm_desc):
        alerts.append("Temporal/Obra/Suplencia")
    if _CALL_CENTER_RE.search(norm_title):
        alerts.append("Contact Center")
    if _MANUAL_OPS_RE.search(norm_title):
        alerts.append("Operativo/Almacén")
    if _HR_PAYROLL_RE.search(norm_title):
        alerts.append("RR.HH./Nómina")
    if _LICENSE_RE.search(norm_both):
        alerts.append("Pide licencia")
    if shift == "Rotativo" or _BAD_SHIFT_RE.search(norm_both):
        alerts.append("Turno rotativo/tarde/noche")
    if work_mode != "remote" and (_FAR_ZONE_TITLE_RE.search(norm_title) or "huachipa" in norm_desc or (km is not None and km > 10.0)):
        alerts.append(f"Lejos ({km} km)" if km is not None else "Zona lejana")

    raw_sal = sal_min or sal_max
    currency = (sal_curr or "PEN").upper()
    plausible_pen = raw_sal is not None and currency == "PEN" and raw_sal >= 500
    if plausible_pen and raw_sal < min_salary:
        alerts.append(f"Bajo piso (S/ {round(raw_sal):,})")

    score = round(float(score_row[0]), 1) if score_row and score_row[0] is not None else None
    strong = json.loads(score_row[1]) if score_row and score_row[1] else []
    missing = json.loads(score_row[2]) if score_row and score_row[2] else []
    assess = json.loads(score_row[3]) if score_row and score_row[3] else {}
    dims = assess.get("dimensions") or {}
    weights = assess.get("weights") or {"area": 0.30, "skills": 0.25, "seniority": 0.15, "education": 0.10, "location": 0.10, "preference": 0.10}

    def _pts(keys: tuple[str, ...]) -> tuple[int, int] | None:
        if not dims:
            return None
        earned = sum(float((dims.get(k) or {}).get("lower", 0.0)) * float(weights.get(k, 0.0)) for k in keys)
        max_pts = sum(100.0 * float(weights.get(k, 0.0)) for k in keys)
        return round(earned), round(max_pts)

    def _lbl(base: str, keys: tuple[str, ...]) -> str:
        p = _pts(keys)
        return f"{base} ({p[0]}/{p[1]})" if p else base

    items: list[dict[str, str]] = []
    area_status = (dims.get("area") or {}).get("status")
    if area_status == "met":
        items.append({"label": _lbl("Área", ("area",)), "value": "En tus áreas objetivo", "tone": "ok"})
    elif area_status == "missing":
        items.append({"label": _lbl("Área", ("area",)), "value": "Fuera de tus áreas objetivo", "tone": "bad"})

    skill_parts: list[str] = []
    if strong:
        skill_parts.append(f"Cumples: {', '.join(strong[:3])}")
    if missing:
        skill_parts.append(f"Falta/reforzar: {', '.join(missing[:2])}")
    sen_dim = dims.get("seniority") or {}
    if sen_dim.get("quote"):
        skill_parts.append(f"Exp.: {sen_dim['quote'][:65]}")
    edu_status = (dims.get("education") or {}).get("status")
    if edu_status == "met":
        skill_parts.append("Educación OK")
    elif edu_status == "missing":
        skill_parts.append("Educación no acreditada")
    perfil_pts = _pts(("skills", "seniority", "education"))
    if skill_parts or perfil_pts:
        s_tone = "ok" if strong and not missing and edu_status != "missing" else "warn"
        items.append({
            "label": _lbl("Perfil", ("skills", "seniority", "education")),
            "value": " · ".join(skill_parts) if skill_parts else "Sin skills/exp explícitos en el texto",
            "tone": s_tone,
        })

    if work_mode == "remote":
        items.append({"label": _lbl("Ubicación", ("location", "preference")), "value": "Remoto", "tone": "ok"})
    elif km is not None:
        tone = "ok" if km <= 6.0 else "warn" if km <= 10.0 else "bad"
        mode_txt = " · Presencial" if work_mode == "onsite" else " · Híbrido" if work_mode == "hybrid" else ""
        items.append({"label": _lbl("Ubicación", ("location", "preference")), "value": f"{location} (~{km} km){mode_txt}", "tone": tone})
    elif location:
        items.append({"label": _lbl("Ubicación", ("location", "preference")), "value": location, "tone": "neutral"})

    cond_parts: list[str] = []
    if plausible_pen:
        cond_parts.append(f"S/ {round(raw_sal):,}" + (f"–{round(sal_max):,}" if sal_min and sal_max and sal_max != sal_min else ""))
    else:
        cond_parts.append("Sin sueldo publicado (verificar)")
    if regime == "No indicado":
        cond_parts.append("Régimen no indicado (verificar)")
    elif regime == "Planilla o beneficios sin régimen indicado":
        cond_parts.append("Planilla sin régimen (verificar)")
    else:
        cond_parts.append(regime)
    if work_days != "No indicado":
        snippet = " ".join(work_days_quote.split())[:55]
        cond_parts.append(f"{work_days} ({snippet})" if snippet and snippet.lower() != work_days.lower() else work_days)
    if contract_type != "No indicado":
        c_snip = " ".join(contract_quote.split())[:55]
        cond_parts.append(f"{contract_type} ({c_snip})" if contract_type == "Temporal / Obra / Suplencia" and c_snip else f"Contrato: {contract_type}")
    c_tone = "bad" if contract_type == "Temporal / Obra / Suplencia" or regime in {"MYPE/REMYPE explícito", "Honorarios explícitos"} or (plausible_pen and raw_sal < min_salary) else "ok" if regime == "Régimen General explícito" and plausible_pen else "warn"
    items.append({"label": "Condiciones", "value": " · ".join(cond_parts), "tone": c_tone})

    summary_parts: list[str] = []
    if alerts:
        summary_parts.append(" · ".join(alerts[:2]))
    elif area_status == "missing":
        summary_parts.append("Área fuera de foco")
    else:
        summary_parts.append("Buen encaje base")
    if not plausible_pen:
        summary_parts.append("Sin sueldo")
    if regime in {"No indicado", "Planilla o beneficios sin régimen indicado"}:
        summary_parts.append("Verificar régimen")
    return {
        "score": score,
        "summary": " · ".join(summary_parts),
        "alerts": alerts,
        "items": items,
    }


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
