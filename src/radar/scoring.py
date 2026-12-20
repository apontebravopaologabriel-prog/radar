from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from functools import cache

from radar.domain.models import RawJob
from radar.normalize import normalize_text
from radar.requirements import assessment, education_assessment, experience_assessment, skill_level

SCORING_VERSION = "v2.1-evidence"

DEFAULT_WEIGHTS = {
    "area": 0.30,
    "skills": 0.25,
    "seniority": 0.15,
    "education": 0.10,
    "location": 0.10,
    "preference": 0.10,
}
LEVELS = {"none": 0, "basic": 0.35, "intermediate": 0.7, "advanced": 1}


def scoring_profile(account: dict, cv: dict | None = None) -> dict:
    cv = cv or {}
    return {"areas": account.get("target_roles", account.get("areas", [])),
            "locations": account.get("locations", []), "work_modes": account.get("work_modes", []),
            "home_district": cv.get("home_district") or account.get("home_district"),
            "skills": account.get("skills", {}), "education": cv.get("education") or account.get("education") or [],
            "experience": cv.get("experience") or []}


def profile_fingerprint(profile, weights, market_id):
    values = {k: profile.get(k) for k in ("areas", "locations", "work_modes", "skills", "education", "experience")}
    return hashlib.sha256(json.dumps([SCORING_VERSION, values, weights, market_id], sort_keys=True, default=str).encode()).hexdigest()


def current_profile_fingerprint(market_id: str | None = None):
    from radar.careers import active_pack, effective_weights, load_pack
    from radar.cv import store as cv_store
    from radar.db.queries import get_profile

    pack = load_pack(market_id) if market_id else active_pack()
    return profile_fingerprint(scoring_profile(get_profile() or {}, cv_store.load_profile()),
                               effective_weights(pack), pack.id)


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"\w+", text) if len(t) > 2 or t == "bi"}


@cache
def _legacy_area_map() -> dict[str, set[str]]:
    from radar.careers import list_packs

    mapping: dict[str, set[str]] = {}
    for pack in list_packs():
        for old_name, new_name in pack.legacy_area_aliases.items():
            mapping.setdefault(normalize_text(old_name), set()).add(normalize_text(new_name))
    return mapping


def area_matches(job_area: str | None, desired_areas: set[str]) -> bool:
    """El área de la oferta coincide con lo que la persona escribió, aunque sea texto libre.

    "Procesos y mejora continua" cubre las áreas Procesos y Mejora continua; "Data/BI y reporting"
    cubre Data / BI; y nombres cortos como "Operaciones", "Logística" o "Compras" cubren las áreas
    compuestas del paquete ("Operaciones y productividad", "Supply Chain, logística y compras") y
    sus `legacy_area_aliases`.
    """
    if not job_area:
        return False
    area = normalize_text(job_area)
    area_tokens = _tokens(area)
    legacy_map = _legacy_area_map()
    for raw_phrase in desired_areas:
        phrase = normalize_text(raw_phrase)
        if not phrase:
            continue
        phrase_tokens = _tokens(phrase)
        if (
            area == phrase
            or area in phrase
            or phrase in area
            or (area_tokens and area_tokens <= phrase_tokens)
            or (phrase_tokens and phrase_tokens <= area_tokens)
            or area in legacy_map.get(phrase, set())
        ):
            return True
        for alias_key, targets in legacy_map.items():
            if area in targets and _tokens(alias_key) and _tokens(alias_key) <= phrase_tokens:
                return True
    return False


@dataclass(slots=True)
class Score:
    total: float
    area: float
    skills: float
    seniority: float
    education: float
    location: float
    preference: float
    strong_matches: list[str]
    missing_skills: list[str]
    reason: str
    assessment: dict = field(default_factory=dict)


def _location_assessment(job: RawJob, profile: dict) -> dict:
    locations = profile.get("locations") or []
    if not locations or not job.location:
        return assessment("unknown", "No hay ubicación o preferencia suficiente.")
    norm_loc = normalize_text(job.location)
    if job.work_mode == "remote" and ("remote" in (profile.get("work_modes") or []) or any(normalize_text(x) == "remoto" for x in locations)):
        return assessment("met", "Modalidad remota coincide con tus preferencias.")
    if any(normalize_text(x) in norm_loc for x in locations):
        return assessment("met", "Coincidencia geográfica aproximada; no mide tiempo de viaje.")
    # Fallback por radio aproximado (centroides de distrito) cuando el distrito vecino no figura literal.
    from radar.cv.store import distance_km
    from radar.geolocation import infer_location

    target = infer_location(job.location)
    if target and target.precision == "district":
        home = profile.get("home_district")
        home_point = infer_location(home) if home else None
        origins = [home_point] if (home_point and home_point.precision == "district") else [
            p for x in locations if (p := infer_location(x)) and p.precision == "district"
        ]
        if origins:
            nearest = min(distance_km(o, target) for o in origins)
            if nearest <= 5.0:
                return assessment("met", f"Distrito cercano (~{nearest:.1f} km).")
            if nearest <= 10.0:
                return assessment("partial", f"Distrito a distancia media (~{nearest:.1f} km).", lower=70, upper=70)
    return assessment("missing", "Coincidencia geográfica aproximada; no mide tiempo de viaje.")


def score_job(
    job: RawJob,
    profile: dict,
    job_skills: set[str],
    job_area: str | None,
    weights: dict[str, float] | None = None,
) -> Score:
    w = weights or DEFAULT_WEIGHTS
    profile_skills: dict[str, str] = profile.get("skills", {})
    desired_areas = {normalize_text(x) for x in profile.get("areas", [])}
    dimensions = {}
    dimensions["area"] = assessment("unknown", "No hay área o preferencias suficientes.") if not desired_areas or not job_area else assessment(
        "met" if area_matches(job_area, desired_areas) else "missing", "Comparación con tus áreas preferidas.")
    aliases = profile.get("skill_aliases", {})
    skill_items, strong, missing = [], [], []
    for name in sorted(job_skills):
        level, quote, required = skill_level(job.description, name, aliases.get(name, ()))
        requirement = profile.get("skill_requirement_types", {}).get(name)
        if requirement in {"preferred", "desirable"}:
            required = False
        own = profile_skills.get(name)
        if own in LEVELS and own != "none":
            strong.append(name)
        if own not in LEVELS:
            item = assessment("unknown", "No declaraste un nivel; no se asume que no sepas.", quote, required)
            missing.append(name)
        elif own == "none":
            item = assessment("missing", "Declaraste no tener esta habilidad.", quote, required)
            missing.append(name)
        elif level is None:
            item = assessment("partial", "La herramienta coincide; la oferta no concreta el nivel.", quote, required)
        else:
            ratio = min(1.0, LEVELS[own] / LEVELS[level])
            item = assessment("met" if ratio == 1 else "partial", "Compara tu nivel autodeclarado con el nivel solicitado; no certifica competencia.", quote, required,
                              lower=round(ratio*100, 2), upper=round(ratio*100, 2))
            if ratio < 1:
                missing.append(name)
        skill_items.append({"name": name, "required_level": level, "declared_level": own, **item})
    if skill_items:
        denominator = sum(1 if i["required"] else 0.5 for i in skill_items)
        lower = sum(i["lower"]*(1 if i["required"] else 0.5) for i in skill_items)/denominator
        upper = sum(i["upper"]*(1 if i["required"] else 0.5) for i in skill_items)/denominator
        dimensions["skills"] = assessment("met" if lower == 100 else "unknown" if not strong else "partial",
                                          "Coincidencias de herramientas y niveles declarados.", lower=lower, upper=upper)
    else:
        dimensions["skills"] = assessment("unknown", "No hay habilidades suficientes para comparar.")
    dimensions["seniority"] = experience_assessment(job.description, profile, job_skills)
    dimensions["education"] = education_assessment(job.description, profile)
    dimensions["location"] = _location_assessment(job, profile)
    dimensions["preference"] = assessment("unknown", "Modalidad o preferencia sin especificar.") if not profile.get("work_modes") or job.work_mode in {None, "unknown"} else assessment(
        "met" if job.work_mode in profile["work_modes"] else "missing", "Comparación de modalidad.")
    total = round(sum(dimensions[k]["lower"]*w[k] for k in w), 2)
    upper = round(sum(dimensions[k]["upper"]*w[k] for k in w), 2)
    coverage = round(sum(w[k]*(1-(dimensions[k]["upper"]-dimensions[k]["lower"])/100) for k in w)*100, 1)
    blockers = [k for k in ("education", "seniority") if dimensions[k]["required"] and dimensions[k]["status"] == "missing"]
    skill_gaps = [i["name"] for i in skill_items if i["required"] and
                  (i["status"] == "missing" or (i["required_level"] and i["status"] == "partial"))]
    reason = (f"Coincidencia respaldada {total:g}–{upper:g}/100; cobertura {coverage:g}%. "
              f"{len(strong)} herramientas declaradas; {len(missing)} por acreditar o reforzar. "
              + ("Requisitos no acreditados: " + ", ".join(blockers) + ". " if blockers else "")
              + "No es una probabilidad de contratación.")
    values = [dimensions[k]["lower"] for k in ("area", "skills", "seniority", "education", "location", "preference")]
    return Score(total, *values, strong, missing, reason,
                 {"version": SCORING_VERSION, "coverage": coverage, "lower_bound": total, "upper_bound": upper,
                  "dimensions": dimensions, "skills": skill_items, "unaccredited_requirements": blockers,
                  "declared_skill_gaps": skill_gaps, "academic_acceptance": dimensions["education"]["status"],
                  "eligibility": "unaccredited" if blockers else "requires_review" if any(dimensions[k]["status"] != "met" for k in ("education", "seniority")) else "declared_evidence_matches"})
