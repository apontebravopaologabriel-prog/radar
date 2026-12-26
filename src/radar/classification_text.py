"""Section-aware, deterministic evidence shared by all career packs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache, lru_cache

from radar.normalize import normalize_text

CLASSIFIER_VERSION = "2026-12-20.1"


@cache
def phrase_pattern(phrase: str, stem: bool = False) -> re.Pattern[str]:
    suffix = r"\w{0,8}" if stem else ""
    return re.compile(rf"(?<!\w){re.escape(normalize_text(phrase))}{suffix}(?!\w)")


def contains(text: str, phrase: str, *, stem: bool = False) -> bool:
    norm = normalize_text(phrase)
    return norm in text and bool(phrase_pattern(phrase, stem).search(text))


@cache
def _alternatives(phrases: tuple[str, ...], stem: bool = False) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(normalize_text(p)) for p in sorted(phrases, key=len, reverse=True))
    suffix = r"\w{0,8}" if stem else ""
    return re.compile(rf"(?<!\w)(?:{alternatives or '(?!)'}){suffix}(?!\w)")


@dataclass(frozen=True)
class JobText:
    role: str
    duties: tuple[str, ...]
    requirements: str


_HEADINGS = {
    "duties": (
        "funciones", "funciones principales", "principales funciones", "responsabilidades",
        "responsabilidades principales", "principales responsabilidades", "responsibilities",
        "cuales seran tus principales responsabilidades", "que lograras", "como lo lograras",
        "cual sera tu desafio", "objetivo del puesto", "mision del puesto", "mision", "tu mision",
        "funciones principales del puesto", "funciones a realizar", "tus funciones", "objetivo del cargo",
        "proposito del puesto", "cual es el reto", "que haras", "como impactaras en grande",
        "la persona responsable estara a cargo de",
        "tus responsabilidades", "tus principales responsabilidades", "the role", "about the role",
        "what you'll do", "what you will do", "your responsibilities", "your role", "job description",
        "descripcion del puesto", "cuales seran tus principales funciones", "funciones del puesto",
        "principales funciones del cargo",
    ),
    "requirements": (
        "requisitos", "requerimientos", "requisitos principales", "perfil", "qualifications",
        "requirements", "que buscamos", "que necesitamos de ti", "que te hara destacar",
        "conocimientos y herramientas", "deseables", "que esperamos de ti", "requisitos del puesto",
        "perfil del puesto", "habilidades requeridas",
        "requisitos candidato/a", "que perfil buscamos", "what you bring", "what we're looking for",
        "que perfil estamos buscando", "que necesitas para postular", "a quien buscamos",
        "que buscamos en ti", "que necesitamos", "que buscamos de ti", "requisitos de la posicion",
        "que es lo que se requiere de mi", "que necesitas para destacar en este rol",
        "que requisitos necesitas", "cual es el perfil que buscamos", "cuales son los requisitos",
        "requisitos minimos", "perfil solicitado", "nuestro candidato ideal", "requisitos generales",
        "la persona que triunfara en este puesto requiere", "que necesitas para formar parte de nuestro equipo",
        "que estamos buscando",
    ),
    "ignore": (
        "empresa", "sobre nosotros", "acerca de nosotros", "about us", "beneficios",
        "que ofrecemos", "que te ofrecemos", "condiciones laborales", "ofrecemos",
        "quienes somos", "our benefits", "what we offer",
    ),
}


def _clean_heading(line: str) -> str:
    return normalize_text(re.sub(r"[*_#>¿?¡!📌✔️]", "", line)).strip(" .:-•\t")


_SECTION = {name: key for key, names in _HEADINGS.items() for name in names}
_INLINE = re.compile(r"(?<!\w)(" + '|'.join(re.escape(name) for name in sorted(
    _SECTION.keys() - {'empresa'}, key=len, reverse=True)) + r")\s*:")
_REQUIREMENT = re.compile(
    r"^(?:experiencia|conocimientos?|manejo de|dominio de|bachiller|egresad[oa]|formacion|requerimos|"
    r"se requiere|requisito|deseable|indispensable|experience|knowledge|proficiency|bachelor|required)\b"
)


def _blocks(description: str):
    text = re.sub(r"<\s*(?:br\s*/?|/?(?:p|li|div|h[1-6])\b[^>]*)\s*>", "\n", description, flags=re.IGNORECASE)
    for line in re.sub(r"<[^>]+>", " ", text).replace('•', '\n').splitlines():
        clean = _clean_heading(line)
        # Recover inline labels when a portal puts multiple sections on one line.
        if ':' in clean:
            clean = _INLINE.sub(r'\n\1:', clean).strip()
        yield from (part.strip() for part in clean.split('\n'))


@lru_cache(maxsize=128)
def job_text(description: str | None) -> JobText:
    """Retain job sections and discard explicit employer/benefits blocks.

    Unheaded text stays usable, but recognised requirements never count as duties.
    Blank lines are retained as clause boundaries even when a portal sends Markdown.
    """
    mode = "unknown"
    role, duties, requirements = [], [], []
    for clean in _blocks(description or ''):
        if not clean:
            if mode == "intro":
                mode = "unknown"
            continue
        heading_key = re.sub(r"^\d+[.)]\s*", "", clean.partition(':')[0].strip())
        heading_mode = _SECTION.get(heading_key)
        if heading_mode:
            mode = heading_mode
            if ":" not in clean:
                continue
            clean = clean.split(":", 1)[1].strip()
            if not clean:
                continue
        if clean.startswith("about ") and heading_mode is None:
            mode = "ignore"
        # Company introductions without a heading cannot supply occupational evidence.
        if clean.startswith(("somos ", "nuestra empresa ", "empresa:", "about the company")):
            mode = "intro" if heading_mode is None else "ignore"
        elif mode == "intro" and _REQUIREMENT.match(clean):
            mode = "unknown"
        if mode in {"ignore", "intro"}:
            continue
        role.append(clean)
        for clause in re.split(r'[;.!?]\s+', clean):
            if mode == 'requirements' or _REQUIREMENT.match(clause):
                requirements.append(clause)
            elif clause:
                duties.append(clause)
    return JobText("\n".join(role), tuple(duties), "\n".join(requirements))


def matches_any(text: str, phrases) -> bool:
    return bool(phrases and _alternatives(tuple(phrases)).search(text))


def context_evidence(title: str, text: JobText, rule: dict) -> str | None:
    """Require a role title or an action and object in the same duty clause."""
    if matches_any(title, rule.get('title_none')):
        return None
    if matches_any(title, rule.get('title_any')):
        return title
    return next(duty_matches(text.duties, rule), None)


def duty_matches(duties: tuple[str, ...], rule: dict):
    """At most one witness per distinct duty; bare tool lists are not responsibilities."""
    for group in rule.get('duty_groups', []):
        actions = _alternatives(tuple(group['actions']), True)
        objects = _alternatives(tuple(group['objects']))
        for clause in dict.fromkeys(duties):
            if not objects.search(clause) or re.search(
                r'\b(?:no (?:se )?(?:realiz|desarroll|implement|requier|gestion|administr|constru|disen)\w*|sin funciones de)\b', clause
            ):
                continue
            for match in actions.finditer(clause):
                obj = objects.search(clause, match.end(), min(len(clause), match.end() + 100))
                if obj and not matches_any(clause[match.end():obj.start()], group.get('gap_excludes')):
                    yield clause[match.start():obj.end() + 55]
                    break
