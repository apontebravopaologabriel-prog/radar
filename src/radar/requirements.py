"""Conservative requirement evidence shared by map scoring and CV gaps."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from functools import cache, lru_cache
from pathlib import Path

from radar.classification_text import contains, job_text
from radar.normalize import normalize_text


@cache
def qualification_aliases():
    return json.loads((Path(__file__).parent / "careers/qualifications.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=16)
def clauses(description):
    text = job_text(description).role.replace("ing.", "ing")
    return tuple(c.strip() for c in re.split(r"\n|;|(?<=[.!?])\s+|\s+-\s+(?=[a-z])", text) if c.strip())


def assessment(status, reason, quote="", required=True, **extra):
    return {"status": status, "reason": reason, "quote": quote[:350], "required": required,
            "lower": {"met": 100.0, "partial": 50.0}.get(status, 0.0),
            "upper": 100.0 if status in {"unknown", "partial"} else (100.0 if status == "met" else 0.0),
            **extra}


def optional(text):
    return any(contains(text, t) for t in ("deseable", "preferible", "preferentemente", "preferred", "plus", "no indispensable", "no excluyente", "valorara", "valorable"))


_DEGREE = re.compile(
    r"\b(estudiant\w*|cursand\w*|en curso|ultimos? ciclos?|egresad\w*|graduad\w*|"
    r"universitari[oa]s?\s+(?:complet[oa]s?|concluid[oa]s?|culminad[oa]s?)|"
    r"bachiller\w*|bachelor|titul\w*|licenciad\w*|maestri\w*|maestro|magister|doctorad\w*|phd|mba)\b"
)


def degree_level(text):
    found = []
    for m in _DEGREE.finditer(normalize_text(text)):
        word = m.group()
        level = (0 if word.startswith(("estudiant", "cursand", "ultimo")) or word == "en curso"
                 else 1 if word.startswith(("egresad", "graduad", "universitari"))
                 else 2 if word.startswith("bachiller") or word == "bachelor" else 3)
        found.append((m.start(), level))
    return found


def _families(text):
    return {family for family, aliases in qualification_aliases().items()
            if any(contains(text, alias) for alias in aliases)}


_TECH_PATH = re.compile(
    r"\b(?:tecnic[oa]s?(?:\s+o\s+|,\s*)(?:egresad|bachiller|licenciad|universitari|profesional)"
    r"|tecnic[oa]s?\s+(?:titulad|egresad|en\s)"
    r"|(?:egresad|titulad|concluid|trunc)[oa]s?(?:\(a\))?\s+tecnic"
    r"|(?:formacion|estudios|carrera|educacion)\s+tecnic"
    r"|tecnic[oa]s?\s*(?:/|y/o|y)\s*(?:universitari|profesional|bachiller)"
    r"|estudios\b[^.;]{0,60}\btecnic[oa]s?\b)"
)
_IN_PROGRESS_PATH = re.compile(
    r"\b(?:estudiantes?\s+(?:de|en|universitari[oa]s?|tecnic[oa]s?)|cursando|ultimos?\s+(?:ciclos?|semestres?)"
    r"|(?:estudios|estudiante|universitari[oa]s?|carrera|formacion)\b[^.;]{0,55}\ben\s+curso"
    r"|(?:estudios|universitari[oa]s?|carrera)\b[^.;]{0,45}\b(?:trunc[oa]s?|inconclus[oa]s?)"
    r"|(?:en\s+curso|cursan?do)\s+(?:de\s+)?(?:ingenieria|administracion|contabilidad|una\s+carrera))\b"
)


def education_paths(description: str) -> frozenset[str]:
    """Return explicitly advertised credentials, not a guess based on the job title."""
    paths = set()
    for clause in clauses(description):
        if any(not re.search(r"\b(?:soporte|equipo|personal|conocimiento|servicio|apoyo|asistente)\s*$", clause[:match.start()])
               for match in _TECH_PATH.finditer(clause)):
            paths.add("technical")
        if _IN_PROGRESS_PATH.search(clause):
            paths.add("in_progress")
    return frozenset(paths)


def education_assessment(description, profile):
    candidates = [c for c in clauses(description) if
                  _TECH_PATH.search(c) or re.search(r"\bestudios (?:superiores )?(?:o )?en curso\b", c) or
                  (_families(c) and (degree_level(c) or re.search(r"\b(carrera|formacion|profesional|degree|requisito)", c)))]
    if not candidates:
        return assessment("unknown", "La oferta no precisa formación suficiente para comparar.")
    education = profile.get("education", [])
    if isinstance(education, str):
        education = [{"program": education, "status": education}]
    if not education:
        return assessment("unknown", "Tu perfil no declara formación comparable.", " | ".join(candidates))
    records = []
    for item in education:
        text = normalize_text(item.get("program", ""))
        status = normalize_text(item.get("status", ""))
        levels = degree_level(status or text)
        credential = normalize_text(f"{item.get('degree', '')} {status} {text}")
        technical = bool(re.search(r"\btecnic[oa]\b", credential))
        records.append((_families(text), max((level for _, level in levels), default=None), status, text, technical))
    results = []
    for clause in candidates:
        alternatives = []
        families = _families(clause)
        levels = degree_level(clause)
        matched = False
        for own, own_level, own_status, own_program, technical in records:
            tech_path = _TECH_PATH.search(clause)
            shared = families & own
            if not families and re.search(r"\bestudios (?:tecnicos o universitarios concluidos o |(?:superiores )?(?:o )?)en curso\b", clause) and own_level is not None:
                matched = True
                alternatives.append(assessment("met", "El aviso admite estudios en curso sin precisar carrera.", clause, not optional(clause)))
                continue
            if technical:
                generic_admin = "industrial_administration" in own and bool(re.search(r"\badministracion\b", clause))
                generic_path = not re.search(r"\b(?:en|carreras? de)\s+(?!curso\b)", clause)
                if tech_path and (shared or generic_admin or (not families and generic_path)) and (
                    own_level == 3 or (own_level is not None and "en curso" in clause)
                ):
                    matched = True
                    alternatives.append(assessment("met", "El aviso admite la formación técnica declarada.", clause, not optional(clause)))
                    continue
                if shared and levels and min(level for _, level in levels) >= 1:
                    matched = True
                    alternatives.append(assessment("missing", "El título técnico no acredita el grado solicitado.", clause, not optional(clause)))
                    continue
            if not shared:
                continue
            matched = True
            # Degrees preceding each program belong to that alternative. A shared prefix applies
            # to the subsequent list; “egresado o bachiller” uses the less restrictive alternative.
            for family in shared:
                positions = [clause.find(alias) for alias in qualification_aliases()[family] if contains(clause, alias)]
                pos = min(positions)
                prefix = clause[:pos]
                other_programs = [alias for f, aliases in qualification_aliases().items() if f != family
                                  for alias in aliases if contains(prefix, alias)]
                if other_programs:
                    previous_end = max(prefix.rfind(alias)+len(alias) for alias in other_programs)
                    local_levels = [(p, level) for p, level in levels if previous_end <= p < pos]
                else:
                    local_levels = [(p, level) for p, level in levels if p < pos]
                required_level = min((level for _, level in local_levels or levels), default=None)
                if own_level is None or required_level is None:
                    alternatives.append(assessment("unknown", "La carrera coincide, pero el grado no está suficientemente definido.", clause, not optional(clause)))
                elif own_level < required_level:
                    alternatives.append(assessment("missing", "Tu perfil no acredita el grado solicitado para esa carrera.", clause, not optional(clause)))
                elif (required_level == 2 or contains(clause, "universitario")) and own_level == 3 and not any(
                    contains(own_program + " " + own_status, t)
                    for t in ("ingenieria", "universitario", "bachiller", "bachelor")
                ):
                    alternatives.append(assessment("unknown", "El título declarado no confirma el grado universitario exigido.", clause, not optional(clause)))
                elif any(contains(clause, term) and not contains(own_status, term) for term in ("colegiado", "habilitado")):
                    alternatives.append(assessment("partial", "Carrera y grado coinciden; falta acreditar colegiatura o habilitación.", clause, not optional(clause)))
                else:
                    alternatives.append(assessment("met", "Carrera y grado coinciden con la formación declarada.", clause, not optional(clause)))
        if not matched:
            related = any(contains(clause, term) for term in ("afines", "related", "similar"))
            alternatives.append(assessment("unknown" if related else "missing",
                                      "Solo indica carreras afines; no confirma aceptación de tu carrera." if related else "Tu perfil no acredita una de las carreras indicadas.",
                                      clause, not optional(clause)))
        results.append(max(alternatives, key=lambda r: {"met": 3, "partial": 2, "unknown": 1, "missing": 0}[r["status"]]))
    mandatory = [item for item in results if item["required"]]
    return min(mandatory or results, key=lambda r: {"met": 3, "partial": 2, "unknown": 1, "missing": 0}[r["status"]])


def month_set(entries, now=None):
    today = now or datetime.now(UTC)
    current = today.year*12+today.month-1
    months = set()
    for item in entries:
        first, last = str(item.get("from") or ""), str(item.get("to") or "")
        if not re.match(r"^\d{4}-\d{2}", first):
            continue
        if not 1 <= int(first[5:7]) <= 12:
            continue
        start = int(first[:4])*12+int(first[5:7])-1
        if re.match(r"^\d{4}-\d{2}", last):
            if not 1 <= int(last[5:7]) <= 12:
                continue
            end = min(current, int(last[:4])*12+int(last[5:7])-1)
        elif last and normalize_text(last) not in {"actualidad", "presente", "present", "actual"}:
            continue
        else:
            end = current
        if 1900*12 <= start <= end:
            months.update(range(start, end+1))
    return months


_WORD_YEARS = {"uno": 1, "un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
               "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12,
               "medio": 0.5}
_NUM = r"(?:\d+(?:[.,]\d+)?|uno|una|un|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|medio)"
_UNIT = r"(?:anos?|years?|mes(?:es)?|months?)"
_SEP = r"(?:a|o|y|-|–|—|/|al|hasta)"
_YEARS = re.compile(
    rf"(?<!\w)(?P<n1>{_NUM})\s*\+?\s*"
    rf"(?:(?P<u1>{_UNIT})(?!\w)(?:\s*(?P<sep1>{_SEP})\s*(?:(?P<n2a>{_NUM})\s*\+?\s*(?P<u2a>{_UNIT})(?!\w)|(?P<half>medio)(?!\w)))?"
    rf"|(?P<sep2>{_SEP})\s*(?P<n2b>{_NUM})\s*\+?\s*(?P<u2b>{_UNIT})(?!\w))"
    r"(?:\s*(?:de\s+)?(?:experiencia|experience))?"
)
_OPTIONAL_CUES = re.compile(
    r"\b(?:deseable|preferible|preferentemente|preferred|plus|no indispensable|no excluyente|valorara|valorable)\b"
)
_MAX_EXPERIENCE_MONTHS = 180
_COMPANY_EXP = re.compile(
    r"\b(?:empresa|compania|organizacion|somos|contamos con|cuenta con|llevamos|corporacion|institucion|clinica|cadena|trayectoria|en el mercado|creando experiencias|backed by)\b"
)
_CANDIDATE_EXP_CUE = re.compile(
    r"\b(?:buscamos|busqueda|requisitos?|requerimos|requiere|candidato|postulante|perfil|minimo|minima|al menos|comprobada|certificada)\b"
)
_EXP_CEILING_BEFORE = re.compile(r"(?<!\bno\s)(?<!\blo\s)(?<!\bal\s)\b(?:menor\s+a|menos\s+de|maximo(?:\s+de)?|hasta)\s*$")
_AGE_BEFORE = re.compile(r"\bedad(?:\s+minima)?\s*:?\s*$")
_EXP_HEADING_ONLY = re.compile(r"^experiencia(?:\s+(?:minima|laboral|previa|requerida|comprobada|profesional))?$")
_IMPLICIT_EXP_ROLE = re.compile(
    r"\b(?:en\s+(?:el\s+)?(?:puesto|cargo)|en\s+(?:puestos?|posiciones?|funciones?|roles?|cargos?)\s+(?:similares|afines))\b"
)
_WORD_PAREN_NUM = re.compile(
    r"\b(?:un[oa]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce)\s*\(\s*(\d{1,2})\s*\)"
)
_WRAPPED_NUM = re.compile(
    r"(?:\(\s*(\d{1,2}(?:\s*(?:a|o|-|–)\s*\d{1,2})?)\s*\)|\[\s*(\d(?:\s*(?:a|o|-|–)\s*\d)?|10)\s*\])\s*(?=(?:anos?|years?|mes(?:es)?|months?)\b)"
)


def _normalize_exp_numbers(clause: str) -> str:
    """Unwrap legal-style counts like 'dos (02) años', '(03) meses' or '[2] años'."""
    text = _WORD_PAREN_NUM.sub(r"\1", clause)
    return _WRAPPED_NUM.sub(lambda m: f"{m.group(1) or m.group(2)} ", text)


def _num_value(raw: str) -> float:
    return _WORD_YEARS[raw] if raw in _WORD_YEARS else float(raw.replace(",", "."))


def _unit_months(unit: str) -> int:
    return 12 if unit.startswith(("ano", "year")) else 1


def _match_months(match: re.Match[str]) -> float | None:
    v1 = _num_value(match.group("n1"))
    u1 = match.group("u1")
    sep = match.group("sep1") or match.group("sep2")
    if match.group("half"):
        months = (v1 + 0.5) * _unit_months(u1) if sep == "y" else v1 * _unit_months(u1)
    elif sep:
        n2 = match.group("n2a") or match.group("n2b")
        u2 = match.group("u2a") or match.group("u2b")
        v2 = _num_value(n2)
        if u1 and sep == "y" and _unit_months(u1) == 12 and _unit_months(u2) == 1:
            months = v1 * 12 + v2
        elif u1 and sep == "y" and _unit_months(u1) == _unit_months(u2):
            months = v1 * _unit_months(u1)
        elif not u1 and _unit_months(u2) == 12 and sep in {"a", "-", "–", "—", "hasta", "al"} and v2 == 1 and 3 <= v1 <= 11:
            months = v1
        else:
            months = min(v1 * _unit_months(u1 or u2), v2 * _unit_months(u2))
    else:
        months = v1 * _unit_months(u1)
    return months if 0 <= months <= _MAX_EXPERIENCE_MONTHS else None


def _is_valid_experience_match(clause: str, match: re.Match[str]) -> bool:
    prefix = clause[:match.start()]
    suffix = clause[match.end():]
    if _EXP_CEILING_BEFORE.search(prefix) or _AGE_BEFORE.search(prefix) or re.match(r"^\s*de\s+edad\b", suffix):
        return False
    if _COMPANY_EXP.search(prefix) and not _CANDIDATE_EXP_CUE.search(prefix):
        return False
    return not re.match(r"^\s*(?:en el mercado|creando experiencias|acompanando a|al servicio de la comunidad)\b", suffix)


def _is_requirement_optional(clause: str, start: int, end: int) -> bool:
    # Strip completed parentheticals from earlier items so "(deseable)" on one item does not taint the next.
    before = re.sub(r"\([^)]*\)", " ", clause[:start])
    if optional(before):
        return True
    after = clause[end:]
    cue = _OPTIONAL_CUES.search(after)
    if not cue:
        return False
    if not after[:cue.start()].strip(" ,:-"):
        return True
    if re.search(r"\b(?:indispensable|excluyente|obligatori[oa])\b", after[:cue.start()]):
        return False
    # Trailing "(deseable)" / "(no indispensable)" marks the whole requirement optional;
    # "preferentemente en el sector X" or "(deseable 3 años o más)" only qualifies a preference.
    rem = after[cue.end():].strip(" .,:;)-")
    return not rem or bool(re.fullmatch(r"(?:pero\s+)?(?:no\s+(?:excluyente|indispensable)|deseable)", rem))


def _is_experience_optional(clause: str, match: re.Match[str]) -> bool:
    return _is_requirement_optional(clause, match.start(), match.end())


def experience_assessment(description, profile, skill_names=()):
    found = []
    for clause in clauses(description):
        if not (_EXPERIENCE_WORD.search(clause) or _IMPLICIT_EXP_ROLE.search(clause)):
            continue
        if re.search(r"\b(?:no se requiere|sin necesidad de|no requiere)\b", clause):
            continue
        norm_clause = _normalize_exp_numbers(clause)
        for match in _YEARS.finditer(norm_clause):
            if not _is_valid_experience_match(norm_clause, match):
                continue
            required = _match_months(match)
            if required is None:
                continue
            scope = norm_clause[match.end():].strip(" .,:-")
            # Match an explicit specialization conservatively; generic experience uses all dated work.
            scope = re.sub(r"^(?:de experiencia|experience|en|in)\s*", "", scope)
            tokens = [t for t in re.findall(r"\w+", scope) if len(t)>2 and t not in {"experiencia", "puestos", "similares", "posiciones", "minimo", "minima", "para", "como", "con", "del", "los", "las", "una", "anos", "meses"}]
            comparable_unknown = not tokens and any(contains(scope, t) for t in ("similares", "similar", "afines"))
            entries = profile.get("experience") or []
            total = len(month_set(entries))
            related_entries = []
            for entry in entries:
                text = normalize_text(" ".join([entry.get("role") or "", *entry.get("bullets", []), *entry.get("skills", [])]))
                if tokens:
                    related = all(re.search(rf"\b{re.escape(t[:5])}\w*", text) for t in tokens)
                else:
                    related = True
                if related:
                    related_entries.append(entry)
            related = len(month_set(related_entries))
            if not entries or not total:
                status, reason = "unknown", "Tu perfil no aporta fechas de experiencia suficientes."
            elif total < required:
                status, reason = "missing", f"Suman ~{total/12:.1f} años entre experiencias sin duplicar meses simultáneos."
            elif comparable_unknown:
                status, reason = "unknown", "Las fechas cubren el mínimo total, pero ‘puestos similares’ no concreta una especialidad comparable."
            elif related < required:
                status, reason = "partial", f"Sumas ~{total/12:.1f} años; solo ~{related/12:.1f} coinciden con la especialidad indicada."
            else:
                status, reason = "met", f"~{related/12:.1f} años declarados con fechas y ámbito comparables."
            found.append(assessment(status, reason, clause, not _is_experience_optional(norm_clause, match),
                                    required_months=required, total_months=total, related_months=related))
            break
    if not found:
        return assessment("unknown", "La oferta no concreta meses o años de experiencia.")
    mandatory = [item for item in found if item["required"]]
    return min(mandatory or found, key=lambda r: {"missing": 0, "unknown": 1, "partial": 2, "met": 3}[r["status"]])


_EDUCATION_CONTEXT = re.compile(
    r"requisit\w*|formaci\w*|educaci\w*|estudios|secundaria|carrera|profesional|universitari\w*|grado|titulo|licenciatura|bachiller|titul\w*|licenciad\w*|bachelor|maestri\w*|maestro|magister|doctorad\w*|ciclos?|aceptan|se requiere|busc\w*|necesit\w*|considerar\w*|perfil|candidato")
_BULLET_DEGREE = re.compile(r"^\s*[-•*·]?\s*(?:minimo\s+)?(tecnic[oa]s?|bachiller|egresad\w*|titul\w*|licenciad\w*|estudiant\w*|profesional)\b")
_EXPERIENCE_WORD = re.compile(r"experienci\w*|experience|\bexp\.?(?=\s|$|,|\))")
_NO_DEGREE = re.compile(r"\b(?:no se requiere|no requiere|sin necesidad de|no indispensable)\b.{0,40}\b(titulo|grado|bachiller|licenciatura)\b")
_NO_EXPERIENCE = re.compile(
    r"\b(?:sin experiencia|sin o con experiencia|no se requiere experiencia|no requiere experiencia|"
    r"no es necesaria experiencia|experiencia no requerida|experiencia no necesaria|recien egresad\w*)\b"
)


def required_degree(description):
    """Strict minimum degree stated in the role text: 0 student, 1 graduate, 2 bachelor, 3 titled/licensed."""
    candidates = []
    for clause in clauses(description):
        if _NO_DEGREE.search(clause):
            continue
        levels = degree_level(clause)
        if not levels:
            continue
        if not (_EDUCATION_CONTEXT.search(clause) or _families(clause) or _BULLET_DEGREE.search(clause)):
            continue
        # Company self-description ("somos bachilleres") is not a candidate requirement.
        if re.search(r"\b(?:empresa|compania|organizacion|somos|nuestro equipo)\b", clause) and not re.search(r"requisit|formaci|busc\w*|necesit\w*|perfil|candidato", clause):
            continue
        # Employer benefits before the degree ("descuentos en maestrías") are not requirements.
        first_degree = min(pos for pos, _ in levels)
        prefix = clause[:first_degree]
        if re.search(r"\b(?:descuentos|beneficios|convenios)\b", prefix) and not re.search(r"requisit|formaci|educacion minima|estudios minimos", prefix):
            continue
        first_match = _DEGREE.search(clause, first_degree)
        deg_end = first_match.end() if first_match else first_degree
        candidates.append((min(level for _, level in levels), _is_requirement_optional(clause, first_degree, deg_end), clause))
    mandatory = [c for c in candidates if not c[1]]
    if not mandatory:
        return None, ""
    level, _, quote = min(mandatory, key=lambda c: c[0])
    return level, quote


def required_years(description, title=None):
    """Strict minimum experience stated in months, with its clause as evidence."""
    candidates = []
    clause_list = clauses(description)
    prev_exp_heading = False
    for clause in clause_list:
        if _NO_EXPERIENCE.search(clause):
            candidates.append((0, False, clause))
            prev_exp_heading = False
            continue
        has_exp = bool(_EXPERIENCE_WORD.search(clause) or _IMPLICIT_EXP_ROLE.search(clause))
        if not has_exp and not prev_exp_heading:
            prev_exp_heading = False
            continue
        matched_any = False
        norm_clause = _normalize_exp_numbers(clause)
        for match in _YEARS.finditer(norm_clause):
            if not _is_valid_experience_match(norm_clause, match):
                continue
            months = _match_months(match)
            if months is None:
                continue
            candidates.append((round(months), _is_experience_optional(norm_clause, match), clause))
            matched_any = True
            # First valid duration in a clause is its primary minimum; later ones are usually nested subsets ("de los cuales 2 años...").
            break
        prev_exp_heading = bool(not matched_any and _EXP_HEADING_ONLY.match(clause.strip(" :.-")))
    mandatory = [c for c in candidates if not c[1]]
    if not mandatory:
        if title:
            norm_title = normalize_text(title)
            if _NO_EXPERIENCE.search(norm_title):
                return 0, norm_title
        return None, ""
    # A shorter specialty requirement cannot reduce the explicit total career minimum.
    general = [c for c in mandatory if re.search(r'\bexperiencia (?:laboral )?(?:general|total)\b', c[2])]
    months, _, quote = min(general or mandatory, key=lambda c: c[0])
    return months, quote


_LEVEL_CUES = re.compile(
    r"basic\w*|intermedi\w*|avanzad\w*|advanced|dominio|expert\w*|alto nivel|solidos conocimientos|manejo fluido|nociones|elemental"
)
_LEVEL_GROUPS = (
    ("advanced", ("avanzado", "avanzada", "avanzados", "advanced", "dominio", "experto", "experta", "expert", "alto nivel")),
    ("intermediate", ("intermedio", "intermedia", "intermedios", "intermediate", "nivel medio", "solidos conocimientos", "manejo fluido")),
    ("basic", ("basico", "basica", "basicos", "basic", "nociones", "conocimientos generales", "elemental", "nivel inicial")),
)


@cache
def _alias_re(alias: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(normalize_text(alias))}(?!\w)")


def skill_level(description, name, aliases=()):
    if not description:
        return (None, "", True)
    cue_clauses = [c for c in clauses(description) if _LEVEL_CUES.search(c)]
    if not cue_clauses:
        return (None, "", True)
    matches = []
    for clause in cue_clauses:
        for alias in (name, *aliases):
            match = _alias_re(alias).search(clause)
            if not match:
                continue
            # Stop at a list separator so “SQL, Excel avanzado” does not raise SQL's level.
            after = re.split(r",|\s+y\s+|\s+and\s+|\s+o\s+|\s+or\s+|/|\|", clause[match.end():match.end()+65])[0]
            before = re.split(r",|\s+y\s+|\s+and\s+|\s+o\s+|\s+or\s+|/|\|", clause[max(0, match.start()-45):match.start()])[-1]
            local = after if _LEVEL_CUES.search(after) else before if before.rstrip().endswith(("de", "en", "con", "in", "of", ":")) else ""
            level = next((key for key, phrases in _LEVEL_GROUPS if any(contains(local, phrase) for phrase in phrases)), None)
            if level:
                matches.append((level, clause, not optional(clause)))
    order = {"basic": 1, "intermediate": 2, "advanced": 3}
    return max(matches, key=lambda x: order[x[0]]) if matches else (None, "", True)
