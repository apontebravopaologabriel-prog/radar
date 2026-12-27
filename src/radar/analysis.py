"""Deterministic market questions over captured offers, independent of inbox state."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, OrderedDict, defaultdict
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from statistics import median, quantiles
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from radar.analysis_history import CaptureCoverage, Cohort, capture_coverage, cohorts, skill_matrix
from radar.careers import CareerPackError, load_pack
from radar.db.database import connection
from radar.db.queries import list_jobs
from radar.freshness import PERU_UTC_OFFSET_HOURS, visible_date_bounds
from radar.geolocation import infer_location, job_department, province_key, with_location
from radar.market_study import MarketAudit, Study, audit_sample, compare_paths
from radar.normalize import normalize_text
from radar.requirements import education_paths, required_degree
from radar.salary import monthly_pen
from radar.salary import salary_period as _salary_period
from radar.work_conditions import WORK_DAYS_GROUPS
from radar.work_conditions import work_days_bucket as _work_days_bucket

router = APIRouter(prefix="/api/analytics", tags=["analysis"])
Dimension = Literal["area", "skill", "seniority", "work_mode", "district", "company", "source", "publication", "salary",
                     "education", "experience_years", "work_days", "shift", "labor_regime", "role", "department", "month"]

_ROLE_PATTERNS = {
    "Prácticas": r"practicantes?|intern(?:ship)?|pasantes?",
    "Asistencia": r"asistentes?|assistants?|auxiliar(?:es)?",
    "Analista": r"analistas?|analysts?",
    "Especialista": r"especialistas?|specialists?",
    "Coordinación": r"coordinador(?:es|as?)?|coordinator",
    "Liderazgo técnico": r"tech lead|technical lead|lider tecnico|engineering lead",
    "Supervisión": r"supervisor(?:es|as?)?",
    "Jefatura": r"jef[ea]s?|head of",
    "Superintendencia": r"superintendent[ea]s?|superintendent",
    "Subgerencia": r"sub[ -]?gerent[ea]s?|deputy manager",
    "Gerencia": r"gerent[ea]s?|managers?",
    "Dirección": r"director(?:es|as?)?",
}
_ROLE_REGEX = {label: re.compile(rf"\b(?:{pattern})\b") for label, pattern in _ROLE_PATTERNS.items()}
_UNKNOWN_ROLE = "Otra / no indicada"
_UNKNOWN_DEPARTMENT = "No indicado"


def title_role(title: str) -> str:
    title = normalize_text(title)
    # Use the first role in the title, not a manager the advertised role assists.
    hits = [(match.start(), label) for label, pattern in _ROLE_REGEX.items() if (match := pattern.search(title))]
    return min(hits, key=lambda item: item[0])[1] if hits else _UNKNOWN_ROLE

EDUCATION_LABELS = {0: "Estudiante / en curso", 1: "Egresado o bachiller", 2: "Egresado o bachiller", 3: "Titulado o superior"}
EDUCATION_ORDER = ["Técnico", *dict.fromkeys(EDUCATION_LABELS.values()), "No indicada"]


@lru_cache(maxsize=16384)
def _education_label_text(description: str) -> str:
    if "technical" in education_paths(description):
        return "Técnico"
    level, evidence = required_degree(description)
    if level == 0 and not re.search(r"\b(?:universitari\w*|universidad|ingenieria)\b", evidence):
        return "No indicada"
    return EDUCATION_LABELS.get(level, "No indicada")


def _desc_digest(text: str) -> str:
    return hashlib.blake2b(text.encode("utf-8", errors="ignore"), digest_size=6).hexdigest()


def _parsed_facts(job: dict) -> dict | None:
    cached = job.get("_facts")
    if cached is not None:
        return cached
    raw = job.get("analysis_facts")
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if isinstance(parsed, dict) and parsed.get("h") == _desc_digest(job.get("description") or ""):
        job["_facts"] = parsed
        return parsed
    return None


def compute_analysis_facts(
    description: str | None,
    schedule_text: str | None = None,
    company: str | None = None,
) -> str:
    """Precompute regex-heavy analysis facets at ingestion/repair time."""
    from radar.company_identity import analyze_company_identity
    from radar.normalize import clean_description

    clean = clean_description(description)
    cond = _offer_conditions_text(clean or schedule_text or "")
    identity = analyze_company_identity(company, clean)
    payload: dict[str, Any] = {
        "h": _desc_digest(clean),
        "edu": _education_label_text(description or ''),
        "wd": cond["work_days"][0],
        "sh": cond["shift"][0],
        "lr": cond["labor_regime"][0],
        "im": identity.is_intermediary,
    }
    if identity.client_company:
        payload["cl"] = identity.client_company
        payload["cs"] = identity.client_source
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def job_company_identity(
    job: dict,
) -> tuple[bool, str | None, Literal["client_mention", "description_intro"] | None]:
    """Return (is_intermediary, client_company, client_source) from cache or on-the-fly parsing."""
    from radar.company_identity import analyze_company_identity, is_intermediary_company

    desc = job.get("description") or ""
    facts = _parsed_facts(job) if desc else None
    if facts is None and not desc and job.get("analysis_facts"):
        try:
            parsed = json.loads(job["analysis_facts"])
            if isinstance(parsed, dict) and "im" in parsed:
                facts = parsed
        except (TypeError, ValueError):
            facts = None
    if facts is not None and "im" in facts:
        source = facts.get("cs")
        if source not in {"client_mention", "description_intro"}:
            source = None
        return bool(facts["im"]), facts.get("cl") or None, source
    if desc:
        identity = analyze_company_identity(job.get("company"), desc, job.get("title"))
        return identity.is_intermediary, identity.client_company, identity.client_source
    return is_intermediary_company(job.get("company")), None, None


def _education_label(job: dict) -> str:
    facts = _parsed_facts(job)
    if facts and "edu" in facts:
        return facts["edu"]
    return _education_label_text(job.get("description") or "")
EXPERIENCE_YEARS_ORDER = ["0–1 años", "2 años", "3–4 años", "5+ años", "No indicada"]


def _ordered_breakdown(values, order: list[str]) -> list[Breakdown]:
    rows = _breakdown(values)
    rank = {label: index for index, label in enumerate(order)}
    return sorted(rows, key=lambda row: (rank.get(row.value, len(order)), row.value))


def _experience_years_label(months) -> str:
    if months is None:
        return "No indicada"
    if months <= 12:
        return "0–1 años"
    if months <= 24:
        return "2 años"
    if months <= 48:
        return "3–4 años"
    return "5+ años"


class AnalysisScope(BaseModel):
    market_id: str = "industrial_engineering"
    geo_scope: Literal["lima_callao", "peru", "world"] | None = None
    country: str | None = None
    profile_mode: Literal["market", "saved"] = "market"
    max_age_days: int = Field(default=7, ge=1, le=365)
    published_from: date | None = None
    published_to: date | None = None
    segments: str | None = Field(default=None, max_length=4096)
    search: str | None = None
    area: str | None = None
    include_secondary: bool = False
    skill: str | None = None
    work_days: Literal["Lunes a viernes", "Lunes a sábado", "Otros", "No indicado"] | None = None
    labor_regime: Literal['sin_mype', 'general', 'general_sin_mype', 'mype', 'honorarios'] | None = None
    contract_type: Literal['sin_temporal', 'temporal', 'renovable', 'indeterminado'] | None = None
    education_path: Literal['technical', 'in_progress', 'either'] | None = None
    include_unlisted_salary: bool = False
    source: str | None = None
    seniority: str | None = None
    work_mode: str | None = None
    relevance_tier: str | None = "market"
    min_salary: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_salary: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    district: str | None = None
    province: str | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    radius_km: float | None = Field(default=None, gt=0, le=100, allow_inf_nan=False)
    empty: bool = False
    include_inactive: bool = False
    department: str | None = None
    sector: str | None = None
    role: str | None = None

    def bounds(self) -> tuple[str, str]:
        if self.published_from and self.published_to:
            return self.published_from.isoformat(), (self.published_to + timedelta(days=1)).isoformat()
        return visible_date_bounds(self.max_age_days)

    @model_validator(mode="after")
    def validate_scope(self):
        if (self.published_from or self.published_to) and (
            not self.published_from or not self.published_to or self.published_from.year < 1900
            or not 0 <= (self.published_to - self.published_from).days < 366
            or self.published_to.isoformat() >= visible_date_bounds(1)[1]
        ):
            raise ValueError('Indica ambas fechas en orden, hasta hoy en Lima (máximo 366 días).')
        if self.segments is not None:
            segments = json.loads(self.segments)
            allowed = {'area', 'skill', 'work_mode', 'district', 'department', 'company', 'source', 'salary',
                       'education', 'experience_years', 'work_days', 'labor_regime', 'role', 'seniority'}
            if not isinstance(segments, dict) or not segments.keys() <= allowed or not all(
                isinstance(value, str) and value for value in segments.values()
            ):
                raise ValueError('Segmentos de análisis inválidos')
        if self.min_salary is not None and self.max_salary is not None and self.min_salary > self.max_salary:
            raise ValueError("El mínimo no puede superar el máximo")
        geo = (self.latitude, self.longitude, self.radius_km)
        if any(v is not None for v in geo) and not all(v is not None for v in geo):
            raise ValueError("El radio necesita latitud y longitud")
        if sum(bool(v) for v in (self.district, self.province, self.radius_km is not None)) > 1:
            raise ValueError("Elige distrito, provincia o radio")
        return self


class Breakdown(BaseModel):
    value: str
    count: int
    levels: dict[str, int] | None = None
    required_count: int | None = None
    preferred_count: int | None = None
    is_intermediary: bool | None = None


class SalaryGroup(BaseModel):
    currency: str
    period: str
    count: int
    median: float
    p25: float
    p75: float
    bins: list[Breakdown]


class RoleSummary(BaseModel):
    value: str
    count: int
    monthly_salary_count: int
    monthly_median: float | None = None
    experience_count: int
    experience_median_months: float | None = None
    skills: list[Breakdown]


class MonthSummary(BaseModel):
    value: str
    count: int
    skills: list[Breakdown]


class Overview(BaseModel):
    scope: AnalysisScope
    start_date: str
    end_date: str
    total: int
    employers: int
    intermediary_count: int = 0
    client_detected_count: int = 0
    salary_count: int
    salary_share: float
    areas: list[Breakdown]
    skills: list[Breakdown]
    skill_groups: dict[str, list[Breakdown]]
    seniorities: list[Breakdown]
    educations: list[Breakdown]
    experience_years: list[Breakdown]
    work_modes: list[Breakdown]
    work_days: list[Breakdown]
    shifts: list[Breakdown]
    labor_regimes: list[Breakdown]
    districts: list[Breakdown]
    companies: list[Breakdown]
    sources: list[Breakdown]
    publications: list[Breakdown]
    salaries: list[SalaryGroup]
    roles: list[RoleSummary]
    departments: list[Breakdown]
    sectors: list[Breakdown]
    months: list[MonthSummary]
    coverage: CaptureCoverage
    timeline: dict[str, list[Cohort]]
    matrix: dict[str, dict[str, int]]


def publication_day(value: str) -> str:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo:
        stamp = stamp.astimezone(timezone(timedelta(hours=PERU_UTC_OFFSET_HOURS)))
    return stamp.date().isoformat()


def _distance(latitude: float, longitude: float, job: dict) -> float:
    delta_lat = math.radians(job["latitude"] - latitude)
    delta_lon = math.radians(job["longitude"] - longitude)
    h = math.sin(delta_lat / 2) ** 2 + math.cos(math.radians(latitude)) * math.cos(math.radians(job["latitude"])) * math.sin(delta_lon / 2) ** 2
    return 2 * 6371 * math.atan2(math.sqrt(h), math.sqrt(max(0, 1 - h)))


def scoped_jobs(scope: AnalysisScope) -> list[dict[str, Any]]:
    filters = scope.model_dump(exclude={"district", "province", "latitude", "longitude", "radius_km", "empty", "department",
                                        "role", "published_from", "published_to", "segments"})
    if scope.published_from:
        filters['publication_bounds'] = scope.bounds()
    try:
        rows = list_jobs(limit=None, market_sample=True, strict_salary_period=True, **filters)
    except (CareerPackError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    if scope.empty:
        return []
    target = infer_location(scope.district) if scope.district else None
    if scope.district and (not target or target.precision != "district"):
        return []
    target_province = province_key(scope.province) if scope.province else None
    if scope.province and not target_province:
        return []
    result = []
    for row in rows:
        job = with_location(row)
        job["department"] = job.get("department") or job_department(job["location"], job["title"], job["description"]) or _UNKNOWN_DEPARTMENT
        job["role"] = title_role(job["title"])
        if scope.department and job["department"] != scope.department:
            continue
        if scope.role and job["role"] != scope.role:
            continue
        if target and job["district"] != target.label:
            continue
        if target_province and job.get("province_key") != target_province:
            continue
        if scope.radius_km is not None:
            if job["latitude"] is None or job["longitude"] is None:
                continue
            # Generic "Lima, Peru" shares Cercado's centroid; exclude it on local district-scale radius filters.
            if scope.radius_km <= 25 and job.get("location_precision") != "district":
                continue
            if _distance(scope.latitude, scope.longitude, job) > scope.radius_km:
                continue
        result.append(job)
    return result


_ANNOTATED_CACHE: OrderedDict[tuple, list[dict[str, Any]]] = OrderedDict()


def _base_annotated_jobs(scope: AnalysisScope) -> list[dict[str, Any]]:
    from radar.db.database import database_path
    from radar.markets import _db_stamp, pack_hash

    base_scope = scope.model_copy(update={"segments": None}) if scope.segments else scope
    try:
        version = pack_hash(load_pack(base_scope.market_id))
    except CareerPackError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db_file = database_path().resolve()
    key = (str(db_file), _db_stamp(db_file), version, base_scope.bounds(), base_scope.model_dump_json())
    cached = _ANNOTATED_CACHE.get(key)
    if cached is not None:
        _ANNOTATED_CACHE.move_to_end(key)
        return cached
    rows = scoped_jobs(base_scope)
    # Keep SQLite's variable limit safe on all supported platforms.
    with connection() as conn:
        for start in range(0, len(rows), 400):
            batch = rows[start:start + 400]
            ids = [job["id"] for job in batch]
            placeholders = ",".join("%s" for _ in ids)
            metadata = {
                str(row[0]): (row[1], json.loads(row[2]))
                for row in conn.execute(
                    f"SELECT j.id,j.salary_period,m.skills FROM jobs j JOIN job_market_classifications m "
                    f"ON m.job_id=j.id AND m.market_id=%s WHERE j.id IN ({placeholders})",
                    [base_scope.market_id, *ids],
                ).fetchall()
            }
            sources: dict[str, set[str]] = defaultdict(set)
            for job_id, name in conn.execute(
                f"SELECT js.job_id,s.name FROM job_sources js JOIN sources s ON s.id=js.source_id "
                f"WHERE js.job_id IN ({placeholders})", ids,
            ).fetchall():
                sources[str(job_id)].add(name)
            for job in batch:
                period, skills = metadata.get(job["id"], (None, []))
                job["skill_meta"] = {
                    item["name"]: (item.get("skill_type"), item.get("level"), item.get("requirement_type"))
                    for item in skills
                }
                job["skill_types"] = {name: meta[0] for name, meta in job["skill_meta"].items()}
                job["skills"] = sorted(job["skill_types"])
                job["sources"] = sorted(sources[job["id"]])
                job["publication"] = publication_day(job["published_at"])
                job["salary_period"] = _salary_period(period)
                job["salary_currency"] = job["salary_currency"] or "unknown"
                job["education"] = _education_label(job)
                job["experience_years"] = _experience_years_label(job.get("required_years_min"))
    _ANNOTATED_CACHE[key] = rows
    if len(_ANNOTATED_CACHE) > 8:
        _ANNOTATED_CACHE.popitem(last=False)
    return rows


def _annotated_jobs(scope: AnalysisScope) -> list[dict[str, Any]]:
    rows = _base_annotated_jobs(scope)
    if scope.segments:
        for dimension, value in json.loads(scope.segments).items():
            rows = _matching_rows(rows, dimension, value)
    return rows


def _breakdown(values) -> list[Breakdown]:
    counts = Counter(value for value in values if value)
    return [Breakdown(value=value, count=count) for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def _skill_breakdown(entries: list[tuple[str, str | None, str | None]]) -> list[Breakdown]:
    counts: Counter[str] = Counter()
    levels: dict[str, Counter[str]] = defaultdict(Counter)
    reqs: dict[str, Counter[str]] = defaultdict(Counter)
    for name, level, req_type in entries:
        if not name:
            continue
        counts[name] += 1
        levels[name][level if level in {"basic", "intermediate", "advanced"} else "unspecified"] += 1
        if req_type in {"required", "preferred"}:
            reqs[name][req_type] += 1
    return [
        Breakdown(
            value=name,
            count=count,
            levels={k: levels[name][k] for k in ("advanced", "intermediate", "basic", "unspecified") if levels[name][k]},
            required_count=reqs[name]["required"],
            preferred_count=reqs[name]["preferred"],
        )
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def _salary_midpoint(job: dict) -> float | None:
    low, high = job["salary_min"], job["salary_max"]
    values = [v for v in (low, high) if v is not None]
    if not values or any(not math.isfinite(v) or v <= 0 for v in values) or (low is not None and high is not None and low > high):
        return None
    return sum(values) / len(values)


def salary_samples(rows: list[dict], *, minimums: dict[str, float] | None = None) -> tuple[dict[tuple[str, str], list[float]], int]:
    """Group declared pay without converting or assuming a missing period."""
    groups: dict[tuple[str, str], list[float]] = defaultdict(list)
    discarded = 0
    for job in rows:
        midpoint = _salary_midpoint(job)
        if midpoint is None:
            continue
        currency = (job["salary_currency"] or "unknown").strip().upper()
        period = _salary_period(job["salary_period"])
        if minimums and period in {"month", "unknown"} and midpoint < minimums.get(currency, 1):
            discarded += 1
            continue
        groups[(currency if currency != "UNKNOWN" else "unknown", period)].append(midpoint)
    return groups, discarded


def _salary_bin(value: float) -> str:
    if value < 1500:
        return "< 1,500"
    if value < 2500:
        return "1,500–2,499"
    if value < 4000:
        return "2,500–3,999"
    if value < 6000:
        return "4,000–5,999"
    return "6,000+"


def _company_labels(rows: list[dict]) -> dict[str, str]:
    from radar.company_identity import is_generic_company
    from radar.company_registry import company_key, company_records

    registry = company_records()
    legal_names: dict[str, str] = {}
    for record in registry.values():
        if record['ruc'] and record['legal_name']:
            legal_names.setdefault(record['ruc'], ' '.join(record['legal_name'].split()))
    labels = {}
    for job in rows:
        _, client, _ = job_company_identity(job)
        name = client or job.get('company')
        if is_generic_company(name):
            continue
        record = registry.get(company_key(name))
        if record and record['ruc'] in legal_names:
            ruc = record['ruc']
            labels[job['id']] = f'{legal_names[ruc]} · RUC {ruc}'
        else:
            labels[job['id']] = name
    return labels


def _company_breakdown(rows: list[dict], labels: dict[str, str] | None = None) -> tuple[list[Breakdown], int, int]:
    from radar.company_identity import is_intermediary_company

    if labels is None:
        labels = _company_labels(rows)
    counts: Counter[str] = Counter()
    inter_hits: Counter[str] = Counter()
    intermediary_count = 0
    client_detected_count = 0
    for job in rows:
        is_inter, client, _ = job_company_identity(job)
        if is_inter:
            intermediary_count += 1
        if client:
            client_detected_count += 1
        label = labels.get(job["id"])
        if not label:
            continue
        counts[label] += 1
        # Only attribute intermediary status to the label when the job stayed under the publisher.
        if is_inter and not client:
            inter_hits[label] += 1
    result = []
    for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        is_agency = is_intermediary_company(value.split(" · RUC ", 1)[0]) or (inter_hits[value] * 2 >= count and inter_hits[value] > 0)
        result.append(Breakdown(value=value, count=count, is_intermediary=True if is_agency else None))
    return result, intermediary_count, client_detected_count


_SKILL_GROUPS = {"technical": "technical", "methodology": "knowledge", "domain": "knowledge",
                 "soft": "soft", "language": "language"}


def _skill_groups(scope: AnalysisScope, rows: list[dict]) -> dict[str, list[Breakdown]]:
    # Older projections contain the detected name but omit its type.
    catalog = {normalize_text(name): skill for name, skill in load_pack(scope.market_id).skills.items()}
    names: dict[str, list[tuple[str, str | None, str | None]]] = defaultdict(list)
    for job in rows:
        for name, (kind, level, req_type) in job.get("skill_meta", {}).items():
            skill = catalog.get(normalize_text(name))
            catalog_kind = skill.type if skill else None
            group = (skill.analysis_group if skill and skill.analysis_group in {"technical", "knowledge"} else None)
            group = group or _SKILL_GROUPS.get(catalog_kind) or _SKILL_GROUPS.get(kind, "other")
            names[group].append((name, level, req_type))
    return {group: _skill_breakdown(values) for group, values in names.items()}


@lru_cache(maxsize=16384)
def _offer_conditions_text(text: str) -> dict:
    from radar.work_conditions import work_conditions

    return work_conditions(text)


def offer_conditions(job: dict) -> dict:
    return _offer_conditions_text(job.get("description") or job.get("schedule_text") or "")


def _top_skills(rows: list[dict]) -> list[Breakdown]:
    return _breakdown(skill for row in rows for skill in row["skills"])[:3]


def role_summary(rows: list[dict]) -> list[RoleSummary]:
    groups = defaultdict(list)
    for row in rows:
        groups[row["role"]].append(row)
    result = []
    for name in [*_ROLE_PATTERNS, _UNKNOWN_ROLE]:
        if not (group := groups.get(name)):
            continue
        pay = [value for row in group if (value := monthly_pen(row)) is not None and value > 0]
        months = [row["required_years_min"] for row in group if row["required_years_min"] is not None]
        result.append(RoleSummary(value=name, count=len(group), monthly_salary_count=len(pay),
                                  monthly_median=median(pay) if pay else None, experience_count=len(months),
                                  experience_median_months=median(months) if months else None, skills=_top_skills(group)))
    return result


def _overview(scope: AnalysisScope, rows: list[dict]) -> Overview:
    start, end = scope.bounds()
    first = date.fromisoformat(start)
    length = (date.fromisoformat(end) - first).days
    last = (datetime.fromisoformat(end) - timedelta(days=1)).date().isoformat()
    days = Counter(job["publication"] for job in rows)
    publications = [Breakdown(value=day, count=days[day])
                    for i in range(length) for day in [(first + timedelta(days=i)).isoformat()]]
    salaries, _ = salary_samples(rows)
    groups = []
    for (currency, period), values in sorted(salaries.items()):
        values.sort()
        n = len(values)
        median = (values[(n - 1) // 2] + values[n // 2]) / 2
        counts = Counter(_salary_bin(v) for v in values)
        p25, _, p75 = quantiles(values, n=4, method='inclusive') if n > 1 else values * 3
        groups.append(SalaryGroup(currency=currency, period=period, count=n, median=median, p25=p25, p75=p75,
                                  bins=[Breakdown(value=label, count=counts[label]) for label in ("< 1,500", "1,500–2,499", "2,500–3,999", "4,000–5,999", "6,000+")]))
    groups.sort(key=lambda g: (-g.count, g.currency, g.period))
    salary_count = sum(g.count for g in groups)
    labels = _company_labels(rows)
    companies, intermediary_count, client_detected_count = _company_breakdown(rows, labels)
    skill_groups = _skill_groups(scope, rows)
    work_days_vals, shift_vals, regime_vals = [], [], []
    for job in rows:
        facts = _parsed_facts(job)
        if facts and "wd" in facts and "sh" in facts and "lr" in facts:
            work_days_vals.append(_work_days_bucket(facts["wd"]))
            shift_vals.append(facts["sh"])
            regime_vals.append(facts["lr"])
        else:
            cond = offer_conditions(job)
            work_days_vals.append(_work_days_bucket(cond["work_days"][0]))
            shift_vals.append(cond["shift"][0])
            regime_vals.append(cond["labor_regime"][0])
    months: dict[str, list[dict]] = {day.value[:7]: [] for day in publications}
    for job in rows:
        months[job["publication"][:7]].append(job)
    return Overview(
        scope=scope, start_date=start, end_date=last, total=len(rows),
        employers=len(companies), intermediary_count=intermediary_count,
        client_detected_count=client_detected_count, salary_count=salary_count,
        salary_share=salary_count / len(rows) if rows else 0,
        areas=_breakdown(job["primary_area"] or "No indicada" for job in rows),
        skills=_skill_breakdown([
            (name, level, req_type)
            for job in rows
            for name, (_, level, req_type) in job.get("skill_meta", {}).items()
        ]),
        skill_groups=skill_groups, coverage=capture_coverage(start, end),
        timeline={unit: cohorts(rows, labels, start, end, unit) for unit in ('day', 'week', 'month')},
        matrix=skill_matrix(rows, [item.value for item in skill_groups.get('technical', [])[:8]]),
        seniorities=_breakdown(job["seniority"] or "unknown" for job in rows),
        educations=_ordered_breakdown((job["education"] for job in rows), EDUCATION_ORDER),
        experience_years=_ordered_breakdown((job["experience_years"] for job in rows), EXPERIENCE_YEARS_ORDER),
        work_modes=_breakdown(job["work_mode"] or "unknown" for job in rows),
        work_days=_breakdown(work_days_vals),
        shifts=_breakdown(shift_vals),
        labor_regimes=_breakdown(regime_vals),
        districts=_breakdown(job["district"] or "Sin distrito" for job in rows),
        companies=companies,
        sources=_breakdown(source for job in rows for source in job["sources"]),
        publications=publications, salaries=groups,
        roles=role_summary(rows), departments=_breakdown(job["department"] for job in rows),
        sectors=_breakdown(job["sector"] for job in rows),
        months=[MonthSummary(value=month, count=len(group), skills=_top_skills(group)) for month, group in months.items()],
    )


@router.get('/paths', response_model=Study)
def career_paths(scope: Annotated[AnalysisScope, Query()]):
    # Local profile/area filters are market-specific and would skew a two-market comparison.
    shared = scope.model_dump(include={'geo_scope', 'country', 'department', 'district', 'province', 'latitude', 'longitude',
                                       'radius_km', 'empty', 'max_age_days', 'include_inactive', 'published_from', 'published_to'})
    return compare_paths(AnalysisScope(**shared))


@router.get('/capture-audit', response_model=MarketAudit)
def capture_audit(market_id: str = 'industrial_engineering'):
    return audit_sample(AnalysisScope(market_id=market_id, geo_scope='lima_callao', max_age_days=30, include_inactive=True))


_OVERVIEW_CACHE: OrderedDict[tuple, Overview] = OrderedDict()


@router.get("/overview", response_model=Overview, response_model_exclude_none=True)
def overview(scope: Annotated[AnalysisScope, Query()]):
    from radar.db.database import database_path
    from radar.markets import _db_stamp, pack_hash

    try:
        version = pack_hash(load_pack(scope.market_id))
    except CareerPackError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db_file = database_path().resolve()
    key = (str(db_file), _db_stamp(db_file), version, scope.bounds(), scope.model_dump_json())
    cached = _OVERVIEW_CACHE.get(key)
    if cached is not None:
        _OVERVIEW_CACHE.move_to_end(key)
        return cached
    result = _overview(scope, _annotated_jobs(scope))
    _OVERVIEW_CACHE[key] = result
    if len(_OVERVIEW_CACHE) > 64:
        _OVERVIEW_CACHE.popitem(last=False)
    return result


def market_report(scope: AnalysisScope, sections: list[str], limit: int) -> dict:
    """Compute requested facets from one visible market sample."""
    rows = _annotated_jobs(scope) if scope.segments or {"skills", "sources", "roles", "monthly", "matrix"}.intersection(sections) else scoped_jobs(scope)
    start, end = scope.bounds()
    limit = min(max(limit, 1), 30)
    report = {"offers_in_scope": len(rows), "published_from": start, "published_before": end,
              "scope_type": "historical_market_sample" if scope.include_inactive else "visible_market_sample"}
    if scope.published_from or 'monthly' in sections:
        report['global_capture'] = capture_coverage(start, end).model_dump()
    columns = {"areas": "primary_area", "districts": "district", "work_modes": "work_mode",
               "seniorities": "seniority", "sectors": "sector", "departments": "department"}
    for name in sections:
        if name == 'monthly':
            report[name] = []
            for point in cohorts(rows, _company_labels(rows), start, end, 'month'):
                item = point.model_dump()
                for key in ('areas', 'skills'):
                    item[key] = dict(Counter(item[key]).most_common(limit))
                report[name].append(item)
            continue
        if name == 'matrix':
            tools = _skill_groups(scope, rows).get('technical', [])[:limit]
            matrix = skill_matrix(rows, [tool.value for tool in tools])
            report[name] = [{'area': area, 'offers': n, 'mentions': matrix[area]} for area, n in
                            Counter(j['primary_area'] or 'No indicada' for j in rows).most_common(limit)]
            continue
        if name == "salaries":
            salaries, _ = salary_samples(rows)
            declared = sum(map(len, salaries.values()))
            report[name] = {"offers_with_usable_pay": declared,
                            "share_pct": round(100 * declared / len(rows), 1) if rows else None,
                            "groups": [{"currency": c, "period": p, "count": len(v), "min": min(v),
                                        "median": median(v), "max": max(v)} for (c, p), v in sorted(salaries.items())]}
            continue
        if name == "roles":
            report[name] = [item.model_dump(exclude_none=True) for item in role_summary(rows)[:limit]]
            continue
        if name == "skills":
            from radar.db.queries import get_profile

            levels = (get_profile() or {}).get("skills", {})
            skills = _skill_breakdown((skill, level, requirement) for job in rows
                                      for skill, (_, level, requirement) in job["skill_meta"].items())
            report[name] = [{**item.model_dump(exclude_none=True, exclude={"levels"}), "your_level": levels.get(item.value)}
                            for item in skills[:limit]]
            continue
        if name == "sources":
            items = _breakdown(source for job in rows for source in job["sources"])
        elif name == "education":
            items = _ordered_breakdown((_education_label(job) for job in rows), EDUCATION_ORDER)
        elif name == "experience":
            items = _ordered_breakdown((_experience_years_label(job["required_years_min"]) for job in rows), EXPERIENCE_YEARS_ORDER)
        elif name == "companies":
            items, _, _ = _company_breakdown(rows)
        else:
            items = _breakdown(job[columns[name]] or "No indicado" for job in rows)
        report[name] = [item.model_dump(exclude_none=True) for item in items[:limit]]
    return report


def matching_jobs(scope: AnalysisScope, dimension: Dimension | None, value: str | None) -> list[dict]:
    return _matching_rows(_annotated_jobs(scope), dimension, value)


def _matching_rows(rows: list[dict], dimension: Dimension | None, value: str | None) -> list[dict]:
    if dimension is None:
        return rows
    if dimension == "company":
        labels = _company_labels(rows)
        return [job for job in rows if labels.get(job['id']) == value] if value is not None else []
    def matches(job):
        if dimension == "work_days":
            label = offer_conditions(job)[dimension][0]
            return _work_days_bucket(label) == value or (value not in WORK_DAYS_GROUPS.values() and label == value)
        if dimension in {"shift", "labor_regime"}:
            return offer_conditions(job)[dimension][0] == value
        if dimension in {"skill", "source"}:
            return value in job["skills" if dimension == "skill" else "sources"]
        if dimension == "salary":
            midpoint = _salary_midpoint(job)
            return midpoint is not None and value == json.dumps([job["salary_currency"], job["salary_period"], _salary_bin(midpoint)], ensure_ascii=False, separators=(",", ":"))
        if dimension == "month":
            return job["publication"][:7] == value
        column, fallback = {"role": ("role", _UNKNOWN_ROLE), "department": ("department", _UNKNOWN_DEPARTMENT), "area": ("primary_area", "No indicada"),
                            "district": ("district", "Sin distrito"), "publication": ("publication", ""),
                            "seniority": ("seniority", "unknown"), "work_mode": ("work_mode", "unknown"),
                            "education": ("education", "No indicada"), "experience_years": ("experience_years", "No indicada")}[dimension]
        return (job[column] or fallback) == value
    return [job for job in rows if matches(job)]
