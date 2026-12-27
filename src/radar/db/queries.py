from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from radar.db.database import connection
from radar.freshness import DEFAULT_MAX_AGE_DAYS, PERU_UTC_OFFSET_HOURS, visible_date_bounds
from radar.normalize import normalize_text
from radar.salary import MONTHLY_SALARY_PERIODS

# Date-only and zone-less publications retain their calendar day. For zoned timestamps,
# drop fractional seconds before conversion to avoid rounding across midnight in SQLite.
_VISIBLE_PUBLICATION_WINDOW = f"""(CASE
    WHEN substr(j.published_at, -6) GLOB '[+-][0-9][0-9]:[0-9][0-9]'
        THEN date(substr(j.published_at, 1, min(length(j.published_at) - 6, 19)) || substr(j.published_at, -6),
                  '{PERU_UTC_OFFSET_HOURS} hours')
    WHEN upper(substr(j.published_at, -1)) = 'Z'
        THEN date(substr(j.published_at, 1, min(length(j.published_at) - 1, 19)), '{PERU_UTC_OFFSET_HOURS} hours')
    ELSE date(substr(j.published_at, 1, 19))
    END) BETWEEN %s AND date(%s, '-1 day')"""


def _publication_window_clause(start: str, end: str) -> tuple[str, list[str]]:
    """Index-friendly ISO prefix pre-filter (+/-1 day for any timezone offset) plus exact Peru calendar-day check."""
    prefilter_start = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    prefilter_end = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    return (
        f"j.published_at >= %s AND j.published_at < %s AND {_VISIBLE_PUBLICATION_WINDOW}",
        [prefilter_start, prefilter_end, start, end],
    )


def list_jobs(
    limit: int | None = 20,
    seniority: str | None = None,
    area: str | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    search: str | None = None,
    work_mode: str | None = None,
    min_salary: float | None = None,
    max_salary: float | None = None,
    include_unlisted_salary: bool = False,
    include_hidden: bool = False,
    include_applied: bool = True,
    source: str | None = None,
    work_days: str | None = None,
    labor_regime: str | None = None,
    contract_type: str | None = None,
    education_path: str | None = None,
    exclude_terms: list[str] | None = None,
    skill: str | None = None,
    relevance_tier: str | None = None,
    market_id: str | None = None,
    geo_scope: str | None = None,
    country: str | None = None,
    profile_mode: str = "market",
    sector: str | None = None,
    exclude_sectors: list[str] | None = None,
    include_inactive: bool = False,
    strict_salary_period: bool = False,
    market_sample: bool = False,
    include_secondary: bool = False,
    include_description: bool = True,
    preview_market: bool = False,
    publication_bounds: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    from radar.query_context import CURRENT_QUERY

    # Resolve agent overrides once. SQL and post-filters never read ambient state.
    scope = CURRENT_QUERY.get()
    values = scope.values() if scope else {}
    place, near = values.get("place"), values.get("near")
    if values:
        geo_scope = values.get("geo_scope", geo_scope)
        market_id = values.get("market_id", market_id)
        max_age_days = values.get("max_age_days", max_age_days)
        area = values.get("area", area) or None
        seniority = values.get("seniority", seniority) or None
        work_mode = values.get("work_mode", work_mode) or None
        min_salary = values.get("min_salary", min_salary)
        min_salary = None if min_salary == "" else min_salary
        max_salary = values.get("max_salary", max_salary)
        max_salary = None if max_salary == "" else max_salary
        source = values.get("source", source) or None
        work_days = values.get("work_days", work_days) or None
        skill = values.get("skill", skill) or None
        search = values.get("search", search) or None
        sector = values.get("sector", sector) or None
        if "exclude_sector" in values:
            exclude_sectors = [x.strip() for x in str(values["exclude_sector"]).split(",") if x.strip()]
        relevance_tier = values.get("relevance_tier", relevance_tier) or None
        profile_mode = values.get("profile_mode", profile_mode)
        include_applied = values.get("include_applied", include_applied)
        include_hidden = values.get("include_hidden", include_hidden)
    _validate_job_filters(work_days, labor_regime, contract_type, geo_scope)
    excluded_companies: list[dict[str, Any]] = []
    if not market_sample:
        from radar.company_registry import list_excluded_companies

        excluded_companies = list_excluded_companies()
    if market_id and not preview_market:
        from radar.markets import backfill_market

        backfill_market(market_id)
    needs_text = bool(work_days or labor_regime or contract_type or education_path or exclude_terms or place or near)
    need_desc = include_description or needs_text
    post_filter = needs_text or geo_scope == "lima_callao" or bool(excluded_companies)
    sql_limit = None if post_filter else limit
    relevance = "m" if market_id else "j"
    area_column = "json_extract(m.areas, '$[0].name')" if market_id else "ia.name"
    market_join = (
        "JOIN job_market_classifications m ON m.job_id=j.id AND m.market_id=%s"
        if market_id
        else "LEFT JOIN job_areas ja ON ja.job_id=j.id AND ja.is_primary=1 LEFT JOIN industrial_areas ia ON ia.id=ja.area_id"
    )
    start, end = publication_bounds or visible_date_bounds(max_age_days)
    pub_clause, pub_params = _publication_window_clause(start, end)
    clauses = ["j.duplicate_status = 'canonical'", "j.published_at IS NOT NULL", pub_clause]
    if not include_inactive:
        clauses.extend(["j.is_active = 1", "COALESCE(j.application_status, 'unknown') NOT IN ('closed', 'expired')"])
    params: list[Any] = [market_id, *pub_params] if market_id else list(pub_params)
    _profile_clauses(clauses, params, profile_mode, market_id, area_column)
    _role_clauses(clauses, params, seniority, area, market_id, area_column, include_secondary)
    _search_clauses(clauses, params, search, geo_scope, country, work_mode, sector, exclude_sectors)
    _salary_clauses(clauses, params, min_salary, max_salary, strict_salary_period, include_unlisted_salary)
    _market_clauses(clauses, params, source, skill, relevance, relevance_tier)
    if not market_sample:
        _inbox_clauses(clauses, include_hidden, include_applied)
    result = _fetch_jobs(clauses, params, market_join, area_column, relevance, need_desc, sql_limit)
    result = _filter_locations(result, geo_scope, need_desc, place, near, values.get("radius_km", 5))
    result = _filter_conditions(result, work_days, labor_regime, contract_type, exclude_terms, education_path)
    if excluded_companies:
        from radar.company_registry import company_records, is_company_excluded

        records = company_records()
        result = [job for job in result if not is_company_excluded(job.get("company"), excluded=excluded_companies, records=records)]
    if post_filter and limit is not None:
        return result[:max(limit, 1)]
    return result


def _validate_job_filters(work_days, labor_regime, contract_type, geo_scope):
    if work_days:
        from radar.work_conditions import WORK_DAYS_BUCKETS, WORK_DAYS_GROUPS

        if work_days not in WORK_DAYS_BUCKETS and work_days not in WORK_DAYS_GROUPS:
            raise ValueError("Días de trabajo inválidos")
    if labor_regime and labor_regime not in {"sin_mype", "general", "general_sin_mype", "mype", "honorarios"}:
        raise ValueError("Régimen laboral inválido")
    if contract_type and contract_type not in {"sin_temporal", "temporal", "renovable", "indeterminado"}:
        raise ValueError("Tipo de contrato inválido")
    if geo_scope not in {None, "", "lima_callao", "peru", "world"}:
        raise ValueError("Ámbito geográfico inválido")


def _profile_clauses(clauses, params, profile_mode, market_id, area_column):
    if profile_mode not in {"market", "saved"}:
        raise ValueError("Perfil de búsqueda inválido")
    if profile_mode == "saved":
        if not market_id:
            raise ValueError("El perfil necesita un mercado")
        from radar.markets import search_profile

        preferences = search_profile(market_id)["preferences"]
        if not preferences:
            clauses.append("0=1")
        for key, column in (("areas", area_column), ("seniority", "j.seniority"), ("work_modes", "j.work_mode")):
            values = preferences.get(key, [])
            if values:
                clauses.append(f"{column} IN ({','.join('%s' for _ in values)})")
                params.extend(values)
        for key, column in (("roles", "j.title_normalized"), ("locations", "j.location_normalized")):
            values = [normalize_text(value) for value in preferences.get(key, []) if value.strip()]
            if values:
                clauses.append("(" + " OR ".join(f"instr(COALESCE({column},''),%s)>0" for _ in values) + ")")
                params.extend(values)
        for value in preferences.get("excluded_titles", []):
            if value.strip():
                clauses.append("instr(j.title_normalized,%s)=0")
                params.append(normalize_text(value))


def _seniority_clause(clauses, params, seniority):
    if seniority == "senior":
        clauses.append("j.seniority IN ('senior', 'senior_or_lead')")
    elif seniority == "intern":
        clauses.append("j.seniority IN ('intern', 'trainee')")
    elif seniority:
        clauses.append("j.seniority = %s")
        params.append(seniority)


def _role_clauses(clauses, params, seniority, area, market_id, area_column, include_secondary):
    _seniority_clause(clauses, params, seniority)
    if area in {'@focus', '@other'}:
        from radar.careers import active_pack, load_pack

        pack = load_pack(market_id) if market_id else active_pack()
        catalog = pack.core_areas | pack.adjacent_areas
        focus = catalog.intersection((get_profile() or {}).get('target_roles', []))
        selected = focus if area == '@focus' else catalog - focus
        if selected:
            params.append(json.dumps(sorted(selected)))
            if area == '@focus' and include_secondary and market_id:
                clauses.append("EXISTS (SELECT 1 FROM json_each(m.areas) a WHERE json_extract(a.value,'$.name') IN (SELECT value FROM json_each(%s)))")
            elif area == '@focus' and include_secondary:
                clauses.append('EXISTS (SELECT 1 FROM job_areas a JOIN industrial_areas i ON i.id=a.area_id WHERE a.job_id=j.id AND i.name IN (SELECT value FROM json_each(%s)))')
            else:
                clauses.append(f'{area_column} IN (SELECT value FROM json_each(%s))')
        elif area == '@other':
            clauses.append('0=1')
    elif area and area != '@all':
        if include_secondary and market_id:
            clauses.append("EXISTS (SELECT 1 FROM json_each(m.areas) a WHERE json_extract(a.value,'$.name')=%s)")
        elif include_secondary:
            clauses.append('EXISTS (SELECT 1 FROM job_areas a JOIN industrial_areas i ON i.id=a.area_id WHERE a.job_id=j.id AND i.name=%s)')
        else:
            clauses.append(f"{area_column} = %s")
        params.append(area)


def _search_clauses(clauses, params, search, geo_scope, country, work_mode, sector, exclude_sectors):
    if search:
        clauses.append("(j.title LIKE %s OR c.name LIKE %s OR j.description_clean LIKE %s OR j.location LIKE %s)")
        search_value = f"%{search}%"
        params.extend([search_value] * 4)
    if geo_scope in {"lima_callao", "peru"}:
        clauses.append("j.country = 'PE'")
    if country:
        clauses.append("upper(j.country) = %s")
        params.append(country.strip().upper())
    if work_mode:
        clauses.append("j.work_mode = %s")
        params.append(work_mode)
    if sector:
        clauses.append("j.sector = %s")
        params.append(sector)
    if exclude_sectors:
        clauses.append(f"COALESCE(j.sector, '') NOT IN ({','.join(['%s'] * len(exclude_sectors))})")
        params.extend(exclude_sectors)


def _salary_clauses(clauses, params, min_salary, max_salary, strict_salary_period, include_unlisted_salary):
    if min_salary is not None and min_salary < 0 or max_salary is not None and max_salary < 0:
        raise ValueError("El sueldo debe ser positivo")
    if min_salary is not None and max_salary is not None and min_salary > max_salary:
        raise ValueError("El mínimo no puede superar el máximo")
    if min_salary is not None or max_salary is not None:
        periods = ",".join(["%s"] * len(MONTHLY_SALARY_PERIODS))
        unknown_period = "" if strict_salary_period else "j.salary_period IS NULL OR trim(j.salary_period)='' OR "
        salary_checks = [f"upper(trim(j.salary_currency))='PEN' AND ({unknown_period}lower(trim(j.salary_period)) IN ({periods}))"]
        params.extend(MONTHLY_SALARY_PERIODS)
        if max_salary is not None:
            salary_checks.append("COALESCE(j.salary_min, j.salary_max) <= %s")
            params.append(max_salary)
        if min_salary is not None:
            salary_checks.append("COALESCE(j.salary_max, j.salary_min) >= %s")
            params.append(min_salary)
        combined = " AND ".join(salary_checks)
        if include_unlisted_salary:
            clauses.append(f"((j.salary_min IS NULL AND j.salary_max IS NULL) OR ({combined}))")
        else:
            clauses.append(f"({combined})")


def _market_clauses(clauses, params, source, skill, relevance, relevance_tier):
    projected = relevance == "m"
    tier_col = "+m.relevance_tier" if projected else "j.relevance_tier"
    if source:
        clauses.append(
            "EXISTS (SELECT 1 FROM job_sources jsource JOIN sources src ON src.id=jsource.source_id "
            "WHERE jsource.job_id=j.id AND (lower(src.name) LIKE lower(%s) OR lower(jsource.source_url) LIKE lower(%s)))"
        )
        params.extend([f"%{source}%", f"%{source}%"])
    if skill:
        clauses.append("EXISTS (SELECT 1 FROM json_each(m.skills) ms WHERE json_extract(ms.value, '$.name')=%s)"
                       if projected else "EXISTS (SELECT 1 FROM job_skills jskill JOIN skills skill ON skill.id=jskill.skill_id WHERE jskill.job_id=j.id AND skill.name=%s)")
        params.append(skill)
    if relevance_tier == "market":
        clauses.append(f"{tier_col} IN ('core', 'adjacent')")
    elif relevance_tier == "target":  # cargos objetivo del paquete (prioridad 1 y 2)
        clauses.append(f"{tier_col} = 'core' AND {relevance}.relevance_evidence LIKE 'Cargo objetivo%'")
    elif relevance_tier:
        if relevance_tier not in {"core", "adjacent", "out_of_focus"}:
            raise ValueError("relevance_tier inválido")
        clauses.append(f"{tier_col} = %s")
        params.append(relevance_tier)


def _inbox_clauses(clauses, include_hidden, include_applied):
    if not include_hidden:
        clauses.append("NOT EXISTS (SELECT 1 FROM job_user_status jus WHERE jus.job_id=j.id AND jus.status='hidden')")
    if not include_applied:
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id=j.id AND a.status IN ('applied','responded','interview','offer','rejected')) AND NOT EXISTS (SELECT 1 FROM processes p WHERE p.job_id=j.id)"
        )


def _fetch_jobs(clauses, params, market_join, area_column, relevance, need_desc, limit):
    desc_col = (
        "j.description_clean"
        if need_desc
        else "CASE WHEN j.location_cache IS NOT NULL THEN '' ELSE j.description_clean END"
    )
    has_desc_col = "NULL" if need_desc else "(substr(COALESCE(j.description_clean, ''), 1, 1) <> '')"
    limit_clause = ""
    if limit is not None:
        params.append(max(limit, 1))
        limit_clause = " LIMIT %s"
    sql = f"""SELECT j.id, j.title, c.name AS company, j.location, j.seniority,
        j.required_degree_min, j.required_years_min,
        j.work_mode, j.salary_min, j.salary_max, j.salary_currency,
        (SELECT source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1) AS source_url,
        j.published_at, {area_column} AS primary_area, j.sector, {relevance}.relevance_tier, {relevance}.relevance_score,
        {relevance}.relevance_evidence, {desc_col},
        j.hours_per_week, j.schedule_text, j.application_status, j.application_checked_at,
        COALESCE(jus.status, 'visible') AS user_status, jus.reason AS user_reason,
        EXISTS (SELECT 1 FROM job_user_favorites juf WHERE juf.job_id=j.id) AS is_favorite,
        (SELECT a.status FROM applications a WHERE a.job_id=j.id) AS user_application, j.salary_period, j.country, j.apply_type, j.employment_type, j.analysis_facts,
        j.location_cache, j.content_hash, {has_desc_col}
        FROM jobs j {market_join} LEFT JOIN companies c ON c.id=j.company_id
        LEFT JOIN job_user_status jus ON jus.job_id=j.id
        WHERE {" AND ".join(clauses)} ORDER BY j.published_at DESC NULLS LAST, j.detected_at DESC, j.id{limit_clause}"""
    with connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [
        dict(
            _row_to_dict(row[:-5]),
            employment_type=row[-5],
            analysis_facts=row[-4],
            location_cache=row[-3],
            content_hash=row[-2],
            **({"has_description": bool(row[-1])} if row[-1] is not None else {}),
        )
        for row in rows
    ]


def _attach_locations(result, need_desc):
    from radar.geolocation import decode_location_cache, infer_job_location

    stale: list[dict[str, Any]] = []
    for job in result:
        if (job.get("country") or "PE").strip().upper() != "PE":
            continue
        hit, point = decode_location_cache(
            job.get("location_cache"), job.get("location"), job.get("title"), job.get("content_hash")
        )
        if hit:
            job["_location_point"] = point
        elif not need_desc and job.get("location_cache") is not None:
            stale.append(job)
        else:
            job["_location_point"] = infer_job_location(job.get("location"), job.get("title"), job.get("description"))
    if stale:
        with connection() as conn:
            desc_map = dict(
                conn.execute(
                    "SELECT id, description_clean FROM jobs WHERE id IN (SELECT value FROM json_each(%s))",
                    (json.dumps([job["id"] for job in stale]),),
                ).fetchall()
            )
        for job in stale:
            job["_location_point"] = infer_job_location(
                job.get("location"), job.get("title"), desc_map.get(job["id"])
            )


def _filter_locations(result, geo_scope, need_desc, place, near, radius_km):
    if not need_desc or geo_scope == "lima_callao":
        _attach_locations(result, need_desc)
    if geo_scope == "lima_callao":
        from radar.geolocation import point_in_lima_metro

        result = [j for j in result if point_in_lima_metro(j.get("_location_point"))]
    if place or near:
        from radar.geolocation import infer_job_location, infer_location

        target = infer_location(near or place)
        if target is None:
            return []
        def matches(job):
            point = infer_job_location(job.get("location"), job.get("title"), job.get("description"))
            if near:
                from radar.cv.store import distance_km

                radius = float(radius_km)
                if target.precision == 'district' and radius <= 25 and point and point.precision != 'district':
                    return False
                return point and distance_km(target, point) <= radius
            return point and (point.label == target.label or
                             (target.label == "Lima" and point.precision == "district"))
        result = [job for job in result if matches(job)]
    return result


def _filter_regime(result, labor_regime):
    from radar.company_registry import company_key, company_records
    from radar.work_conditions import advertises_mype, work_conditions

    registry = company_records() if labor_regime in {"sin_mype", "general_sin_mype"} else {}

    def matches_regime(job):
        description = job.get("description") or ""
        label = work_conditions(description)["labor_regime"][0]
        if labor_regime in {"sin_mype", "general_sin_mype"}:
            record = registry.get(company_key(job.get("company")))
            mype = (label == "MYPE/REMYPE explícito" or bool(record and record["remype"])
                    or advertises_mype(description, conflicting_regimes=label == "Por confirmar"))
            return not mype and (labor_regime == "sin_mype" or label == "Régimen General explícito")
        if labor_regime == "general":
            return label == "Régimen General explícito"
        if labor_regime == "mype":
            return label == "MYPE/REMYPE explícito"
        return label == "Honorarios explícitos"

    result = [job for job in result if matches_regime(job)]
    if labor_regime == "general_sin_mype":
        result.sort(key=lambda job: not registry.get(company_key(job.get("company")), {}).get("large"))
    return result


def _filter_conditions(result, work_days, labor_regime, contract_type, exclude_terms, education_path):
    if work_days:
        from radar.work_conditions import work_conditions, work_days_bucket

        def matches_work_days(job):
            label = work_conditions(job.get("description") or job.get("schedule_text") or "")["work_days"][0]
            return work_days_bucket(label) == work_days or label == work_days

        result = [job for job in result if matches_work_days(job)]
    if labor_regime:
        result = _filter_regime(result, labor_regime)
    if contract_type:
        from radar.evaluation import temporary
        from radar.work_conditions import work_conditions

        def matches_contract(job):
            label = work_conditions(job.get("description") or "")["contract_type"][0]
            is_temp = temporary(f"{job.get('title') or ''} {job.get('employment_type') or ''}", label)
            if contract_type == "sin_temporal":
                return not is_temp
            if contract_type == "temporal":
                return is_temp
            if contract_type == "renovable":
                return label == "Renovable"
            return label == "Indeterminado"

        result = [job for job in result if matches_contract(job)]
    if exclude_terms:
        norm_terms = [normalize_text(term) for term in exclude_terms if term and term.strip()]
        if norm_terms:
            result = [
                job
                for job in result
                if not any(
                    term in normalize_text(f"{job.get('title') or ''} {job.get('description') or ''}")
                    for term in norm_terms
                )
            ]
    if education_path:
        from radar.requirements import education_paths

        allowed = {"technical", "in_progress"} if education_path == "either" else {education_path}
        result = [job for job in result if education_paths(job.get("description") or "") & allowed]
    return result


def current_scores(ids: list[str], market_id: str | None = None, *, details: bool = True) -> dict:
    """Read only scores for this market, current profile and offer revision."""
    from radar.careers import active_pack
    from radar.scoring import current_profile_fingerprint

    if not ids:
        return {}
    profile = get_profile()
    if not profile:
        return {}
    active_id = active_pack().id
    target = market_id or active_id
    extra = ', js.strong_matches, js.missing_skills, js.reason, js.assessment' if details else ''
    revision = current_profile_fingerprint(target)
    with connection() as conn:
        if target == active_id:
            rows = conn.execute(
                f"""SELECT js.job_id, js.total_score{extra} FROM job_scores js JOIN jobs j ON j.id=js.job_id
                WHERE js.profile_id=%s AND j.is_active=1 AND js.job_id IN (SELECT value FROM json_each(%s))
                  AND json_extract(js.assessment,'$.profile_hash')=%s
                  AND json_extract(js.assessment,'$.content_hash') IS j.content_hash""",
                (profile['id'], json.dumps(ids), revision),
            ).fetchall()
        else:
            rows = conn.execute(
                f"""SELECT js.job_id, js.total_score{extra} FROM job_market_scores js JOIN jobs j ON j.id=js.job_id
                WHERE js.profile_id=%s AND js.market_id=%s AND j.is_active=1 AND js.job_id IN (SELECT value FROM json_each(%s))
                  AND json_extract(js.assessment,'$.profile_hash')=%s
                  AND json_extract(js.assessment,'$.content_hash') IS j.content_hash""",
                (profile['id'], target, json.dumps(ids), revision),
            ).fetchall()
    return {str(row[0]): row[1:] for row in rows if row[1] is not None}


def attach_job_scores(jobs: list[dict[str, Any]], market_id: str | None = None) -> list[dict[str, Any]]:
    scores = current_scores([job['id'] for job in jobs], market_id, details=False)
    for job in jobs:
        row = scores.get(job['id'])
        job['score'] = round(float(row[0]), 1) if row else None
    return jobs


def list_hidden_jobs() -> list[dict[str, Any]]:
    """Show hides from the last seven Lima calendar days without expiring them."""
    start, end = visible_date_bounds(7)
    sql = """SELECT j.id, j.title, c.name AS company, j.location, j.seniority,
        j.required_degree_min, j.required_years_min,
        j.work_mode, j.salary_min, j.salary_max, j.salary_currency,
        (SELECT source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1) AS source_url,
        j.published_at, ia.name AS primary_area, j.sector, j.relevance_tier, j.relevance_score,
        j.relevance_evidence, j.description_clean,
        j.hours_per_week, j.schedule_text, j.application_status, j.application_checked_at,
        jus.status AS user_status, jus.reason AS user_reason,
        EXISTS (SELECT 1 FROM job_user_favorites f WHERE f.job_id=j.id) AS is_favorite,
        (SELECT a.status FROM applications a WHERE a.job_id=j.id) AS user_application, j.salary_period, j.country, j.apply_type
        FROM jobs j
        LEFT JOIN companies c ON c.id=j.company_id
        LEFT JOIN job_areas ja ON ja.job_id=j.id AND ja.is_primary=1
        LEFT JOIN industrial_areas ia ON ia.id=ja.area_id
        LEFT JOIN job_user_status jus ON jus.job_id=j.id
        WHERE jus.status='hidden' AND date(jus.updated_at, '-5 hours') >= %s AND date(jus.updated_at, '-5 hours') < %s
        ORDER BY jus.updated_at DESC, j.published_at DESC NULLS LAST, j.id"""
    with connection() as conn:
        rows = conn.execute(sql, (start, end)).fetchall()
    return [_row_to_dict(row) for row in rows]


def record_job_user_status(conn, job_id: str, status: str, reason: str | None, note: str | None) -> None:
    conn.execute(
        """INSERT INTO job_user_status(job_id, status, reason, note)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (job_id) DO UPDATE SET status=EXCLUDED.status, reason=EXCLUDED.reason, note=EXCLUDED.note,
            updated_at=CASE WHEN job_user_status.status<>EXCLUDED.status THEN now() ELSE job_user_status.updated_at END""",
        (job_id, status, reason, note),
    )


def set_job_user_status(job_id: str, status: str, reason: str | None = None, note: str | None = None) -> None:
    with connection() as conn:
        record_job_user_status(conn, job_id, status, reason, note)


_USER_LIST_SQL = """SELECT j.id, j.title, c.name AS company, j.location, j.seniority,
        j.required_degree_min, j.required_years_min,
        j.work_mode, j.salary_min, j.salary_max, j.salary_currency,
        (SELECT source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1) AS source_url,
        j.published_at, ia.name AS primary_area, j.sector, j.relevance_tier, j.relevance_score,
        j.relevance_evidence, j.description_clean,
        j.hours_per_week, j.schedule_text, j.application_status, j.application_checked_at,
        COALESCE(jus.status, 'visible') AS user_status, jus.reason AS user_reason,
        EXISTS (SELECT 1 FROM job_user_favorites f WHERE f.job_id=j.id) AS is_favorite,
        (SELECT a.status FROM applications a WHERE a.job_id=j.id) AS user_application, j.salary_period, j.country, j.apply_type{extra}
        FROM jobs j
        {join}
        LEFT JOIN companies c ON c.id=j.company_id
        LEFT JOIN job_areas ja ON ja.job_id=j.id AND ja.is_primary=1
        LEFT JOIN industrial_areas ia ON ia.id=ja.area_id
        LEFT JOIN job_user_status jus ON jus.job_id=j.id
        WHERE {where}
        ORDER BY {order}"""


def list_favorite_jobs(
    *, limit: int | None = None, offset: int = 0, max_age_days: int | None = None, preferred: bool = False,
) -> list[dict[str, Any]]:
    """Ofertas guardadas por el usuario, más recientes primero; una oferta oculta sigue oculta."""
    where_clauses = [
        "COALESCE(jus.status, 'visible') <> 'hidden'",
        """NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id=j.id AND
            (a.applied_at IS NOT NULL OR a.status IN ('applied','responded','interview','offer','rejected')))""",
        "NOT EXISTS (SELECT 1 FROM processes p WHERE p.job_id=j.id)",
    ]
    params: list[Any] = []
    if max_age_days is not None and max_age_days > 0:
        pub_clause, pub_params = _publication_window_clause(*visible_date_bounds(max_age_days))
        where_clauses.extend([
            "j.is_active = 1",
            "j.published_at IS NOT NULL",
            pub_clause,
        ])
        params.extend(pub_params)
    if preferred:
        where_clauses.extend(["j.is_active = 1", "COALESCE(j.application_status, 'unknown') NOT IN ('closed', 'expired')"])
    sql = _USER_LIST_SQL.format(
        extra=", j.employment_type" if preferred else "",
        join="JOIN job_user_favorites juf ON juf.job_id=j.id",
        where=" AND ".join(where_clauses),
        order="juf.created_at DESC, j.published_at DESC NULLS LAST, j.id")
    from radar.company_registry import company_records, is_company_excluded, list_excluded_companies

    excluded = list_excluded_companies()
    records = company_records() if excluded else {}
    if preferred:
        from radar.feed import preferred_favorites

        with connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        raw_jobs = [dict(_row_to_dict(row[:-1]), employment_type=row[-1]) for row in rows]
        if excluded:
            raw_jobs = [job for job in raw_jobs if not is_company_excluded(job.get("company"), excluded=excluded, records=records)]
        jobs = preferred_favorites(raw_jobs)
        return jobs[offset:offset + limit] if limit is not None else jobs[offset:]
    if excluded:
        with connection() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        jobs = [job for job in (_row_to_dict(row) for row in rows) if not is_company_excluded(job.get("company"), excluded=excluded, records=records)]
        return jobs[offset:offset + limit] if limit is not None else jobs[offset:]
    params.extend([limit if limit is not None else -1, offset])
    with connection() as conn:
        rows = conn.execute(f"{sql} LIMIT %s OFFSET %s", tuple(params)).fetchall()
    return [_row_to_dict(row) for row in rows]


def get_job(job_id: str) -> dict[str, Any] | None:
    """Una oferta por id (también si está oculta o fuera de los filtros de la vista), o None."""
    sql = _USER_LIST_SQL.format(extra=', j.employment_type', join='', where='j.id=%s', order='j.id')
    with connection() as conn:
        row = conn.execute(sql, (job_id,)).fetchone()
    return dict(_row_to_dict(row[:-1]), employment_type=row[-1]) if row else None


def list_applied_jobs() -> list[dict[str, Any]]:
    """Ofertas postuladas, con respuesta, en entrevista u oferta; la postulación más reciente primero."""
    sql = _USER_LIST_SQL.format(
        extra="", join="JOIN applications ap ON ap.job_id=j.id AND ap.status IN ('applied','responded','interview','offer')", where="1=1",
        order="COALESCE(ap.applied_at, ap.updated_at) DESC")
    with connection() as conn:
        rows = conn.execute(sql).fetchall()
    return [_row_to_dict(row) for row in rows]


def skill_overview(
    max_age_days: int = 30,
    area: str | None = None,
    seniority: str | None = None,
    work_mode: str | None = None,
    include_applied: bool = True,
) -> dict[str, Any]:
    """Resume demanda de skills y la cruza con el último perfil local."""
    pub_clause, pub_params = _publication_window_clause(*visible_date_bounds(max_age_days))
    clauses = [
        "j.is_active = 1",
        "COALESCE(j.application_status, 'unknown') NOT IN ('closed', 'expired')",
        "j.duplicate_status = 'canonical'",
        "j.published_at IS NOT NULL",
        pub_clause,
        "j.relevance_tier IN ('core', 'adjacent')",
        "NOT EXISTS (SELECT 1 FROM job_user_status jus2 WHERE jus2.job_id=j.id AND jus2.status='hidden')",
    ]
    params: list[Any] = list(pub_params)
    if not include_applied:
        clauses.append("NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id=j.id AND a.status IN ('applied','responded','interview','offer','rejected')) AND NOT EXISTS (SELECT 1 FROM processes p WHERE p.job_id=j.id)")
    if area:
        clauses.append("EXISTS (SELECT 1 FROM job_areas ja2 JOIN industrial_areas ia2 ON ia2.id=ja2.area_id WHERE ja2.job_id=j.id AND ja2.is_primary=1 AND ia2.name=%s)")
        params.append(area)
    _seniority_clause(clauses, params, seniority)
    if work_mode:
        clauses.append("j.work_mode=%s")
        params.append(work_mode)
    where = " AND ".join(clauses)
    sql = f"""WITH eligible_jobs AS (
        SELECT DISTINCT j.id FROM jobs j WHERE {where}
    )
    SELECT s.name, COALESCE(s.category, 'other') AS category,
        CASE
            WHEN s.name IN ('Comunicación', 'Trabajo en equipo', 'Pensamiento analítico', 'Resolución de problemas', 'Liderazgo', 'Adaptabilidad') THEN 'soft'
            WHEN s.name = 'English' OR s.category = 'idioma' THEN 'language'
            WHEN s.name IN ('Lean', 'Six Sigma', 'Kaizen', 'VSM', '5S', 'BPMN', 'Scrum', 'Project Management') THEN 'methodology'
            WHEN s.name IN ('Supply Chain', 'Inventory Management', 'Demand Planning', 'Forecasting', 'Optimization') OR s.category IN ('supply-chain', 'planeamiento', 'mejora', 'calidad', 'procesos', 'proyectos') THEN 'domain'
            ELSE COALESCE(s.skill_type, 'technical')
        END AS skill_type,
        count(DISTINCT js.job_id) AS job_count,
        count(DISTINCT CASE WHEN js.requirement_type='required' THEN js.job_id END) AS required_count,
        round(avg(js.confidence), 3) AS confidence,
        COALESCE(us.level, 'none') AS user_level,
        us.interest, us.evidence
    FROM job_skills js
    JOIN eligible_jobs ej ON ej.id=js.job_id
    JOIN skills s ON s.id=js.skill_id
    LEFT JOIN user_skills us ON us.skill_id=s.id
        AND us.profile_id=(SELECT id FROM user_profile ORDER BY updated_at DESC LIMIT 1)
    GROUP BY s.name, s.category, s.skill_type, us.level, us.interest, us.evidence
    ORDER BY job_count DESC, s.name"""
    with connection() as conn:
        total = conn.execute(f"SELECT count(*) FROM jobs j WHERE {where}", params).fetchone()[0]
        rows = conn.execute(sql, params).fetchall()
    skills = []
    for row in rows:
        skills.append({
            "name": row[0],
            "category": row[1],
            "skill_type": row[2],
            "job_count": int(row[3]),
            "required_count": int(row[4]),
            "confidence": float(row[5]) if row[5] is not None else 0,
            "user_level": row[6],
            "interest": row[7],
            "evidence": row[8],
            "share": round(row[3] / total, 4) if total else 0,
        })
    return {"total_jobs": total, "max_age_days": max_age_days, "skills": skills}


def change_favorites(job_ids: list[str], favorite: bool) -> None:
    statement = ("INSERT INTO job_user_favorites(job_id) VALUES (%s) ON CONFLICT (job_id) DO NOTHING"
                 if favorite else "DELETE FROM job_user_favorites WHERE job_id=%s")
    with connection() as conn:
        conn.executemany(statement, [(job_id,) for job_id in job_ids])


def set_job_favorite(job_id: str) -> None:
    change_favorites([job_id], True)


def remove_job_favorite(job_id: str) -> None:
    change_favorites([job_id], False)


def market_summary() -> dict[str, Any]:
    with connection() as conn:
        areas = conn.execute("""SELECT ia.name, count(*) AS job_count
            FROM job_areas ja JOIN industrial_areas ia ON ia.id=ja.area_id
            JOIN jobs j ON j.id=ja.job_id WHERE j.is_active=1 AND j.duplicate_status='canonical' AND ja.is_primary=1
            GROUP BY ia.name ORDER BY job_count DESC, ia.name""").fetchall()
        skills = conn.execute("""SELECT s.name, count(*) AS job_count
            FROM job_skills js JOIN skills s ON s.id=js.skill_id JOIN jobs j ON j.id=js.job_id
            WHERE j.is_active=1 AND j.duplicate_status='canonical' GROUP BY s.name ORDER BY job_count DESC, s.name LIMIT 30""").fetchall()
        total = conn.execute("SELECT count(*) FROM jobs WHERE is_active=1 AND duplicate_status='canonical'").fetchone()[0]
    return {
        "total_active_jobs": total,
        "by_area": [{"area": x[0], "job_count": int(x[1])} for x in areas],
        "top_skills": [{"skill": x[0], "job_count": int(x[1])} for x in skills],
    }


def get_profile() -> dict[str, Any] | None:
    with connection() as conn:
        row = conn.execute(
            "SELECT id, name, education, target_roles, preferred_locations, preferred_work_modes FROM user_profile ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None
        skills = conn.execute(
            """SELECT s.name, us.level, us.evidence, us.interest
            FROM user_skills us JOIN skills s ON s.id=us.skill_id WHERE us.profile_id=%s ORDER BY s.name""",
            (row[0],),
        ).fetchall()

    target_roles = json.loads(row[3]) if isinstance(row[3], str) else row[3]
    locations = json.loads(row[4]) if isinstance(row[4], str) else row[4]
    work_modes = json.loads(row[5]) if isinstance(row[5], str) else row[5]

    return {
        "id": str(row[0]),
        "name": row[1],
        "education": row[2],
        "target_roles": target_roles or [],
        "locations": locations or [],
        "work_modes": work_modes or [],
        "skills": {x[0]: x[1] for x in skills},
        "skill_details": [
            {"skill": x[0], "level": x[1], "evidence": x[2], "interest": x[3]} for x in skills
        ],
    }


def recommendations(
    limit: int | None = 10,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    include_applied: bool = False,
    include_hidden: bool = False,
    *,
    candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    from radar.careers import active_pack
    from radar.markets import backfill_market
    from radar.query_context import CURRENT_QUERY
    from radar.scoring import current_profile_fingerprint

    if CURRENT_QUERY.get():
        profile = get_profile()
        jobs = candidates if candidates is not None else list_jobs(
            limit=None, max_age_days=max_age_days, include_applied=include_applied, include_hidden=include_hidden,
            relevance_tier="market")
        scores = current_scores([job['id'] for job in jobs], CURRENT_QUERY.get().values()['market_id'])
        for job in jobs:
            score = scores.get(job["id"])
            job.update(score=score[0] if score else None,
                       strong_matches=json.loads(score[1]) if score else [],
                       missing_skills=json.loads(score[2]) if score else [],
                       reason="Oferta del mercado seleccionado; encaje específico aún no calculado.")
            if score:
                job["reason"] = score[3]
                job["fit_assessment"] = json.loads(score[4])
        jobs.sort(key=lambda j: j["score"] if j["score"] is not None else -1, reverse=True)
        return {"profile_configured": bool(profile), "jobs": jobs if limit is None else jobs[:min(max(limit, 1), 50)],
                "ranking": "reference_score" if scores else "recent",
                "score_scope": "reference_career" if scores else "not_computed_for_selected_market"}
    profile = get_profile()
    if not profile:
        return {
            "profile_configured": False,
            "jobs": [],
            "message": "Configura user_profile y user_skills antes de pedir recomendaciones.",
        }
    revision = current_profile_fingerprint()
    backfill_market(active_pack().id)
    extra_filters: list[str] = []
    if not include_hidden:
        extra_filters.append("AND NOT EXISTS (SELECT 1 FROM job_user_status jus WHERE jus.job_id=j.id AND jus.status='hidden')")
    if not include_applied:
        extra_filters.append("AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.job_id=j.id AND a.status IN ('applied','responded','interview','offer','rejected')) AND NOT EXISTS (SELECT 1 FROM processes p WHERE p.job_id=j.id)")
    extra_filter_sql = ("\n            " + "\n            ".join(extra_filters)) if extra_filters else ""

    pub_clause, pub_params = _publication_window_clause(*visible_date_bounds(max_age_days))
    with connection() as conn:
        rows = conn.execute(
            f"""SELECT j.id, j.title, c.name, j.location,
            (SELECT source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1) AS source_url,
            j.published_at, j.work_mode, j.salary_min, j.salary_max, j.salary_currency,
            j.sector, j.hours_per_week, j.schedule_text,
            j.application_status, j.application_checked_at,
            js.total_score, js.strong_matches, js.missing_skills, js.reason,
            (SELECT a.status FROM applications a WHERE a.job_id=j.id) AS user_application,js.assessment,j.salary_period,j.seniority,json_extract(m.areas, '$[0].name'),j.employment_type
            FROM job_scores js JOIN jobs j ON j.id=js.job_id LEFT JOIN companies c ON c.id=j.company_id
            JOIN job_market_classifications m ON m.job_id=j.id AND m.market_id=%s
            WHERE js.profile_id=%s AND j.is_active=1 AND j.duplicate_status='canonical'
            AND json_extract(js.assessment,'$.profile_hash')=%s
            AND json_extract(js.assessment,'$.content_hash') IS j.content_hash
            AND m.relevance_tier IN ('core','adjacent')
            AND COALESCE(j.application_status, 'unknown') NOT IN ('closed', 'expired')
            AND j.published_at IS NOT NULL
            AND {pub_clause}{extra_filter_sql}
            ORDER BY js.total_score DESC, j.published_at DESC, j.relevance_score DESC LIMIT %s""",
            (active_pack().id, profile["id"], revision, *pub_params, -1 if limit is None else min(max(limit, 1), 50)),
        ).fetchall()
    jobs = []
    for x in rows:
        strong_matches = json.loads(x[16]) if isinstance(x[16], str) else x[16]
        missing_skills = json.loads(x[17]) if isinstance(x[17], str) else x[17]
        pub_at = x[5].isoformat() if hasattr(x[5], "isoformat") else (str(x[5]) if x[5] is not None else None)
        checked_at = x[14].isoformat() if hasattr(x[14], "isoformat") else (str(x[14]) if x[14] is not None else None)
        jobs.append({
            "id": str(x[0]),
            "title": x[1],
            "company": x[2],
            "location": x[3],
            "url": x[4],
            "published_at": pub_at,
            "work_mode": x[6],
            "salary_min": float(x[7]) if x[7] is not None else None,
            "salary_max": float(x[8]) if x[8] is not None else None,
            "salary_currency": x[9],
            "sector": x[10],
            "hours_per_week": float(x[11]) if x[11] is not None else None,
            "schedule_text": x[12],
            "application_status": x[13],
            "application_checked_at": checked_at,
            "score": float(x[15]),
            "strong_matches": strong_matches or [],
            "missing_skills": missing_skills or [],
            "reason": x[18], "fit_assessment": json.loads(x[20] or '{}'),
            "salary_period": x[21], "seniority": x[22], "primary_area": x[23], "employment_type": x[24],
            "user_application": x[19] if len(x) > 19 else None,
        })
    return {
        "profile_configured": True,
        "jobs": jobs,
    }


def career_timeline(limit: int = 50) -> list[dict[str, Any]]:
    """Devuelve eventos profesionales y versiones del perfil sin perder historia."""
    with connection() as conn:
        rows = conn.execute(
            """SELECT 'career_event' AS kind, id, event_type AS subtype, title,
            description, started_on, created_at FROM career_events
            UNION ALL
            SELECT 'profile_version', id, 'profile_update',
            'Perfil actualizado a v' || version_number, change_reason,
            NULL, created_at FROM profile_versions
            ORDER BY created_at DESC LIMIT %s""",
            (min(max(limit, 1), 200),),
        ).fetchall()
    return [{"kind": x[0], "id": str(x[1]), "subtype": x[2], "title": x[3],
             "description": x[4], "date": str(x[5] or x[6]) if (x[5] or x[6]) else None}
            for x in rows]


def job_history(job_id: str, limit: int = 20) -> list[dict[str, Any]]:
    """Muestra cómo cambió una oferta y cuándo fue observada."""
    with connection() as conn:
        rows = conn.execute(
            """SELECT observed_at, content_hash, is_active, snapshot
            FROM job_observations WHERE job_id=%s ORDER BY observed_at DESC LIMIT %s""",
            (job_id, min(max(limit, 1), 100)),
        ).fetchall()
    return [{"observed_at": str(x[0]), "content_hash": x[1],
             "is_active": bool(x[2]), "snapshot": json.loads(x[3]) if isinstance(x[3], str) else x[3]} for x in rows]


def market_history(limit: int = 90) -> list[dict[str, Any]]:
    with connection() as conn:
        rows = conn.execute(
            """SELECT snapshot_date, metric_name, dimensions, metric_value
            FROM market_snapshots ORDER BY snapshot_date DESC, metric_name LIMIT %s""",
            (min(max(limit, 1), 500),),
        ).fetchall()
    return [{"date": str(x[0]), "metric": x[1], "dimensions": json.loads(x[2]) if isinstance(x[2], str) else x[2], "value": float(x[3])} for x in rows]


def skill_history(limit: int = 180) -> list[dict[str, Any]]:
    """Snapshots históricos de demanda por skill, para comparar periodos."""
    with connection() as conn:
        rows = conn.execute(
            """SELECT snapshot_date, json_extract(dimensions, '$.skill') AS skill, metric_value
            FROM market_snapshots
            WHERE metric_name='skill_jobs' AND json_extract(dimensions, '$.skill') IS NOT NULL
            ORDER BY snapshot_date ASC, skill ASC LIMIT %s""",
            (min(max(limit, 1), 2000),),
        ).fetchall()
    return [{"date": str(x[0]), "skill": x[1], "value": int(x[2])} for x in rows]


APPLICATION_ARCHIVED_AT = """COALESCE(a.personal_archived_at, CASE WHEN a.status='rejected' THEN a.rejected_at END,
    CASE WHEN a.status IN ('ignored', 'rejected') THEN COALESCE(
                (SELECT MIN(e.occurred_at) FROM application_events e
                 WHERE e.application_id=a.id AND e.to_status IN ('ignored', 'rejected')
                 AND e.occurred_at > COALESCE(
                    (SELECT MAX(previous.occurred_at) FROM application_events previous
                     WHERE previous.application_id=a.id AND previous.to_status NOT IN ('ignored', 'rejected')), '')
                ), a.updated_at) END)"""


def _title_company_filter(query: str | None) -> tuple[list[str], list[str]]:
    tokens = normalize_text(query).split()
    clause = "(instr(j.title_normalized, %s) > 0 OR instr(c.normalized_name, %s) > 0)"
    return [clause] * len(tokens), [token for token in tokens for _ in range(2)]


def tracking_candidates(query: str) -> list[dict[str, Any]]:
    """Find historical offers by literal title/company tokens, independent of the current map."""
    conditions, params = _title_company_filter(query)
    if not conditions:
        return []
    with connection() as conn:
        rows = conn.execute(
            f"""SELECT j.id, j.title, c.name, COALESCE(s.status, 'visible')
                FROM jobs j LEFT JOIN companies c ON c.id=j.company_id
                LEFT JOIN job_user_status s ON s.job_id=j.id
                WHERE j.duplicate_status='canonical' AND {' AND '.join(conditions)}
                ORDER BY j.published_at DESC, j.id LIMIT 8""",
            params,
        ).fetchall()
    return [{"job_id": row[0], "title": row[1], "company": row[2], "status": row[3]} for row in rows]


def applications(
    limit: int = 50,
    *,
    include_tracking_details: bool = False,
    tracking_since: str | None = None,
    query: str | None = None,
    status: str | None = None,
    include_archived: bool = True,
    compact: bool = False,
) -> list[dict[str, Any]]:
    archive_expression = APPLICATION_ARCHIVED_AT if include_tracking_details else "NULL"
    archive_origin = "0"
    conditions: list[str] = []
    params: list[Any] = []
    order = "ORDER BY a.updated_at DESC LIMIT %s"
    if tracking_since is not None:
        archive_origin = """CASE WHEN a.status IN ('rejected', 'ignored') THEN COALESCE((
            SELECT e.to_status='applied' FROM application_events e
            WHERE e.application_id=a.id AND e.to_status NOT IN ('rejected', 'ignored')
            ORDER BY e.occurred_at DESC LIMIT 1), 0) ELSE 0 END"""
        conditions.append(
            f"""((a.status='applied' AND a.personal_archived_at IS NULL) OR (
                (a.personal_archived_at IS NOT NULL OR a.status IN ('rejected', 'ignored')) AND (
                    EXISTS (SELECT 1 FROM processes p WHERE p.job_id=a.job_id)
                    OR julianday({APPLICATION_ARCHIVED_AT}) >= julianday(%s)
                )
            ))"""
        )
        params.append(tracking_since)
        order = "ORDER BY a.updated_at DESC, a.id"
    if status == "archived":
        conditions.append("(a.personal_archived_at IS NOT NULL OR a.status IN ('rejected', 'ignored'))")
    elif status:
        conditions.append("a.status = %s")
        params.append(status)
        if not include_archived:
            conditions.append("a.personal_archived_at IS NULL")
    elif not include_archived:
        conditions.append("a.personal_archived_at IS NULL AND a.status NOT IN ('rejected', 'ignored')")
    process_join = ""
    if query:
        process_join = "LEFT JOIN processes p ON p.job_id=a.job_id"
        for token in normalize_text(query).split():
            conditions.append("(instr(j.title_normalized, %s)>0 OR instr(c.normalized_name, %s)>0 "
                              "OR (p.id IS NOT NULL AND instr(tracking_search(p.company || ' ' || p.title), %s)>0))")
            params.extend([token] * 3)
    scope = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    if tracking_since is None:
        params.append(min(max(limit, 1), 200))
    parameters = tuple(params)
    with connection() as conn:
        if query:
            conn.create_function("tracking_search", 1, normalize_text, deterministic=True)
        if compact:
            rows = conn.execute(f"""SELECT a.job_id, j.title, c.name, a.status, a.applied_at,
                (SELECT source_url FROM job_sources WHERE job_id=j.id ORDER BY last_seen_at DESC LIMIT 1)
                FROM applications a JOIN jobs j ON j.id=a.job_id LEFT JOIN companies c ON c.id=j.company_id
                {process_join} {scope} {order}""", parameters)
            fields = ("job_id", "title", "company", "status", "applied_at", "url")
            return [dict(zip(fields, row, strict=True)) for row in rows]
        rows = conn.execute(
            f"""SELECT a.id, a.job_id, j.title, c.name, a.status, a.notes, a.applied_at, a.updated_at,
            (SELECT source_url FROM job_sources js WHERE js.job_id=j.id ORDER BY js.last_seen_at DESC LIMIT 1) AS source_url,
            j.location, j.work_mode, j.salary_min, j.salary_max, j.salary_currency, ia.name AS primary_area,
            {archive_expression} AS archived_at, j.published_at, {archive_origin},
            CASE WHEN a.status='rejected' THEN a.rejected_at END
            FROM applications a JOIN jobs j ON j.id=a.job_id
            LEFT JOIN companies c ON c.id=j.company_id
            LEFT JOIN job_areas ja ON ja.job_id=j.id AND ja.is_primary=1
            LEFT JOIN industrial_areas ia ON ia.id=ja.area_id
            {process_join} {scope} {order}""",
            parameters,
        ).fetchall()
    return [
        {
            "id": str(x[0]),
            "job_id": str(x[1]),
            "title": x[2],
            "company": x[3],
            "status": x[4],
            "notes": x[5],
            "applied_at": str(x[6]) if x[6] else None,
            "updated_at": str(x[7]),
            "url": x[8],
            "location": x[9],
            "work_mode": x[10],
            "salary_min": float(x[11]) if x[11] is not None else None,
            "salary_max": float(x[12]) if x[12] is not None else None,
            "salary_currency": x[13],
            "primary_area": x[14],
            **({"archived_at": x[15], "published_at": x[16], "rejected_at": x[18]} if include_tracking_details else {}),
            **({"archived_from_applied": bool(x[17])} if tracking_since is not None else {}),
        }
        for x in rows
    ]


def _row_to_dict(row: tuple[Any, ...]) -> dict[str, Any]:
    keys = (
        "id",
        "title",
        "company",
        "location",
        "seniority",
        "required_degree_min",
        "required_years_min",
        "work_mode",
        "salary_min",
        "salary_max",
        "salary_currency",
        "url",
        "published_at",
        "primary_area",
        "sector",
        "relevance_tier",
        "relevance_score",
        "relevance_evidence",
        "description",
        "hours_per_week",
        "schedule_text",
        "application_status",
        "application_checked_at",
        "user_status",
        "user_reason",
        "is_favorite",
        "user_application",
        "salary_period",
        "country",
        "apply_type",
    )
    result = dict(zip(keys, row, strict=True))
    result["id"] = str(result["id"])
    for key in ("salary_min", "salary_max"):
        if result[key] is not None:
            result[key] = float(result[key])
    if result["published_at"] is not None:
        if hasattr(result["published_at"], "isoformat"):
            result["published_at"] = result["published_at"].isoformat()
        else:
            result["published_at"] = str(result["published_at"])
    result["is_favorite"] = bool(result["is_favorite"])
    return result
