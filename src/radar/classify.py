from __future__ import annotations

import re
from functools import cache

from radar.careers import CareerPack, default_pack
from radar.classification_text import contains, duty_matches, job_text, matches_any
from radar.domain.models import ClassifiedJob, Evidence, RawJob
from radar.normalize import normalize_text
from radar.requirements import required_years


@cache
def _word(phrase: str, suffix: str = "", flags: int = 0) -> re.Pattern[str]:
    """Patrón compilado «palabra completa». El paquete tiene cientos de frases: sin esta memoización la caché de `re`
    (512 entradas) se desborda y casi todo el tiempo de clasificar se iba en recompilar (103 ms por oferta)."""
    return re.compile(rf"(?<!\w){re.escape(phrase)}{suffix}(?!\w)", flags)


def _evidence(text: str, phrase: str) -> str:
    match = _word(phrase, "", re.IGNORECASE).search(text)
    if not match:
        return phrase
    start = max(0, match.start() - 70)
    end = min(len(text), match.end() + 100)
    return text[start:end].strip()


def _contains(text: str, phrase: str) -> bool:
    return phrase in text and _word(phrase).search(text) is not None


def _match(text: str, phrase: str) -> re.Match[str] | None:
    return _word(phrase).search(text) if phrase in text else None


def _requirement_type(text: str, start: int) -> str:
    context = text[max(0, start - 120):start]
    if any(token in context for token in ("requisito", "requerido", "indispensable", "obligatorio", "must", "debe contar")):
        return "required"
    if any(token in context for token in ("deseable", "preferible", "plus", "valorado", "seria ideal")):
        return "preferred"
    return "unknown"


MIN_AREA_SCORE = 1.5  # un solo término débil o una mención suelta en la descripción no basta para asignar un área


def _title_contains(title: str, phrase: str) -> bool:
    """En el título se admiten derivados cortos («almacenero», «almacenes») para no depender de cada variante."""
    if phrase not in title:
        return False
    suffix = r"\w{0,5}" if len(phrase) >= 6 else ""  # las siglas cortas («bi», «sig») deben coincidir exactas
    return _word(phrase, suffix).search(title) is not None


def _area_score(title: str, description: str, phrases: tuple[str, ...], weak: frozenset[str]) -> tuple[float, str | None, bool]:
    """Count the longest title anchor once; cap repeated and overlapping duty phrases."""
    score, best, anchor = 0.0, None, None
    for phrase in sorted(phrases, key=len, reverse=True):
        if _title_contains(title, phrase):
            anchor = anchor or phrase
            continue
        if phrase not in description:
            continue
        hits = len(_word(phrase).findall(description))
        if hits:
            score += (0.25 * min(hits, 2)) if phrase in weak else (0.8 * min(hits, 3))
            best = best or phrase
    return (min(score, 2.4) + (3.0 + len(anchor) / 100 if anchor else 0), anchor or best, bool(anchor))


# Listing the teams a role liaises with is not evidence that the role belongs to those teams.
_COUNTERPART = re.compile(r'\b(?:coordinar|coordinando|coordinacion|colaborar|colaboracion|comunicacion) con (?:las? )?(?:areas? de )?[^.;\n]{1,100}')


def classify(job: RawJob, pack: CareerPack | None = None) -> ClassifiedJob:
    pack = pack or default_pack()
    title = normalize_text(job.title).replace("_", " ")
    sections = job_text(job.description)
    description = normalize_text(sections.role).replace("_", " ")
    text = f"{title} {description}"
    duties = _COUNTERPART.sub(' ', '\n'.join(sections.duties)).replace('_', ' ')
    clauses = tuple(duties.splitlines())
    matched: list[tuple[float, int, Evidence]] = []
    commercial_title = None
    has_core_target = any(_contains(title, p) for p in (*pack.target_titles, *pack.target_secondary_titles))
    for area, phrases in pack.out_of_focus_rules.items():
        title_phrase = next((p for p in sorted(phrases, key=len, reverse=True) if _contains(title, p)), None)
        phrase = title_phrase or next((p for p in phrases if p in duties and len(_word(p).findall(duties)) >= 3), None)
        if phrase:
            commercial_title = commercial_title or title_phrase
            weight = (2.0 if has_core_target else 4.0) if title_phrase else 0.5
            matched.append((weight + len(phrase) / 100, -1, Evidence(area, 0.94 if title_phrase else 0.55, _evidence(text, phrase))))
    excluded_title = next((p for p in pack.excluded_title_signals if _contains(title, p)), None)
    any_title_hit = False
    for order, (area, phrases) in enumerate(pack.area_rules.items()):
        rule = pack.area_evidence_rules.get(area, {})
        if matches_any(title, rule.get('title_none')):
            continue
        explicit = matches_any(title, rule.get('title_any'))
        witnesses = list(dict.fromkeys(duty_matches(clauses, rule)))
        if rule and not rule.get('allow_keywords') and not (explicit or witnesses):
            continue
        score, phrase, in_title = _area_score(title, duties, phrases, pack.weak_terms)
        if explicit:
            score = max(score, 3.0) + 2.5
            in_title = True
        # An incidental budget or vendor mention cannot define an occupation. Multiple
        # independent duties can outweigh a hybrid title such as “Datos de Operaciones”.
        if witnesses and (not rule.get('allow_keywords') or score >= MIN_AREA_SCORE or len(witnesses) >= 2):
            score += 1.8 if len(witnesses) == 1 else 4.0
            phrase = phrase or witnesses[0]
        contextual = witnesses[0] if witnesses else title if explicit else None
        if explicit and not phrase:
            phrase = title
        if not phrase or score < MIN_AREA_SCORE:
            continue
        if commercial_title and not in_title:
            score -= 0.75
        any_title_hit = any_title_hit or in_title
        quote = contextual[:220] if contextual else _evidence(title if in_title else duties, phrase)
        matched.append((score, order, Evidence(area, min(0.92, 0.5 + score / 10), quote)))
    if excluded_title and not any_title_hit and not commercial_title:
        matched = [(0, 0, Evidence("Otras", 0.6, f"Título fuera del foco: {excluded_title}"))]
    excluded_role = next((p for p in pack.excluded_role_signals if contains(description, p)), None)
    if excluded_role:
        matched = [(0, 0, Evidence("Otras", 0.9, f"Funciones fuera del mercado: {excluded_role}"))]
    if not matched:
        evidence = Evidence("Otras", 0.35, "No se encontró una señal suficiente en el texto")
        matched = [(0, 0, evidence)]
    matched.sort(key=lambda item: (-item[0], item[1]))
    skills: list[tuple[str, Evidence]] = []
    for skill, aliases in pack.skill_aliases.items():
        match = next((candidate for candidate in (_match(text, phrase) for phrase in sorted(aliases, key=len, reverse=True)) if candidate), None)
        if match:
            phrase = match.group(0)
            skills.append((skill, Evidence(skill, 0.9, _evidence(text, phrase), _requirement_type(text, match.start()))))
    evidences = [item[2] for item in matched]
    # Una oferta puede cruzar varias áreas del ISEBoK, pero limitarla a tres
    # mantiene el resultado interpretable y evita que cada palabra clave cree
    # una falsa lista de competencias.
    return ClassifiedJob(evidences[0], evidences[1:3], skills)


_INTERN_WORDS = ("practicante", "intern", "internship", "pasante", "becario", "trainee")


def _has_any(text: str, words: tuple[str, ...]) -> bool:
    return any(_word(w).search(text) is not None for w in words)


def seniority_from_years(months: int | None, *, intern_title: bool = False) -> str:
    """Seniority comes only from stated years (plus an explicit intern title); never from job-title rank words."""
    if intern_title:
        return "intern"
    if months is None:
        return "unknown"
    if months <= 12:
        return "junior"
    if months <= 48:
        return "mid"
    return "senior"


def infer_seniority(job: RawJob) -> str:
    title = normalize_text(job.title).replace("_", " ")
    months, _ = required_years(job.description, job.title)
    return seniority_from_years(months, intern_title=_has_any(title, _INTERN_WORDS))
