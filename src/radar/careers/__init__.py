"""Paquetes de carrera: la taxonomía y el scoring como datos, no como código.

Cada paquete (`packs/*.json`) define áreas, señales, competencias y pesos de una carrera.
Añadir una carrera nueva es añadir un JSON; el motor de clasificación es el mismo.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from radar.normalize import normalize_text

PACKS_DIR = Path(__file__).resolve().parent / "packs"
DEFAULT_CAREER = "industrial_engineering"
WEIGHT_KEYS = ("area", "skills", "seniority", "education", "location", "preference")


class CareerPackError(ValueError):
    """El paquete no existe o no cumple el formato mínimo."""


@dataclass(frozen=True, slots=True)
class SkillDef:
    name: str
    aliases: tuple[str, ...]
    category: str | None
    type: str
    analysis_group: str | None = None


@dataclass(frozen=True, slots=True)
class CareerPack:
    id: str
    name: str
    country: str
    language: str
    core_areas: frozenset[str]
    adjacent_areas: frozenset[str]
    out_of_focus_areas: frozenset[str]
    area_slugs: dict[str, str]
    area_rules: dict[str, tuple[str, ...]]
    out_of_focus_rules: dict[str, tuple[str, ...]]
    skills: dict[str, SkillDef]
    excluded_title_signals: tuple[str, ...]
    education_only: tuple[str, ...]
    context_terms: tuple[str, ...]
    weights: dict[str, float]
    queries: tuple[str, ...] = field(default_factory=tuple)
    market_queries: tuple[str, ...] = field(default_factory=tuple)
    national_queries: tuple[str, ...] = field(default_factory=tuple)
    regional_queries: tuple[str, ...] = field(default_factory=tuple)
    global_queries: tuple[str, ...] = field(default_factory=tuple)
    district_queries: tuple[str, ...] = field(default_factory=tuple)
    weak_terms: frozenset[str] = frozenset()  # genéricas: solo puntúan fuertes en el título
    target_titles: tuple[str, ...] = ()  # cargos objetivo: el título los vuelve núcleo sin depender del área
    target_secondary_titles: tuple[str, ...] = ()  # cargos objetivo de prioridad 2
    operational_titles: tuple[str, ...] = ()  # puestos operativos: fuera de foco salvo que sean cargo objetivo
    adjacent_title_signals: tuple[str, ...] = ()  # el título garantiza al menos adyacente
    area_evidence_rules: dict[str, dict] = field(default_factory=dict)
    excluded_role_signals: tuple[str, ...] = ()
    domain_qualifiers: tuple[str, ...] = ()
    legacy_area_aliases: dict[str, str] = field(default_factory=dict)
    require_context: bool = False

    @property
    def skill_aliases(self) -> dict[str, tuple[str, ...]]:
        return {n: s.aliases for n, s in self.skills.items() if s.aliases}

    @property
    def all_areas(self) -> list[str]:
        return sorted(self.core_areas | self.adjacent_areas | self.out_of_focus_areas)


def _validate(raw: dict, source: str) -> None:
    for key in ("id", "name", "areas", "area_rules", "skills", "scoring"):
        if key not in raw:
            raise CareerPackError(f"{source}: falta '{key}'")
    for key in ("queries", "market_queries", "national_queries", "regional_queries", "global_queries", "district_queries"):
        if key in raw and (not isinstance(raw[key], list) or any(not isinstance(q, str) or not q.strip() for q in raw[key])):
            raise CareerPackError(f"{source}: {key} debe contener frases")
    weights = raw["scoring"]
    if set(weights) != set(WEIGHT_KEYS):
        raise CareerPackError(f"{source}: scoring debe tener exactamente {WEIGHT_KEYS}")
    if abs(sum(weights.values()) - 1.0) > 1e-6:
        raise CareerPackError(f"{source}: los pesos deben sumar 1")
    known = set(raw["areas"].get("core", [])) | set(raw["areas"].get("adjacent", [])) | set(
        raw["areas"].get("out_of_focus", [])
    )
    unknown = (set(raw["area_rules"]) | set(raw.get("out_of_focus_rules", {}))
               | set(raw.get("area_evidence_rules", {}))) - known
    if unknown:
        raise CareerPackError(f"{source}: reglas para áreas no declaradas: {sorted(unknown)}")
    qualifiers = raw.get('domain_qualifiers', [])
    if not isinstance(qualifiers, list) or any(not isinstance(q, str) or q not in raw.get('excluded_title_signals', []) for q in qualifiers):
        raise CareerPackError(f'{source}: domain_qualifiers debe ser un subconjunto de excluded_title_signals')
    for rule in raw.get("area_evidence_rules", {}).values():
        if (not isinstance(rule, dict) or set(rule) - {"title_any", "title_none", "duty_groups", "allow_keywords"}
                or not isinstance(rule.get("allow_keywords", False), bool)):
            raise CareerPackError(f"{source}: regla contextual inválida")
        for key in ("title_any", "title_none"):
            if key in rule and (not isinstance(rule[key], list)
                                or any(not isinstance(x, str) or not x.strip() for x in rule[key])):
                raise CareerPackError(f"{source}: {key} debe contener frases")
        groups = rule.get("duty_groups", [])
        if not isinstance(groups, list):
            raise CareerPackError(f"{source}: duty_groups debe ser una lista")
        for group in groups:
            if (not isinstance(group, dict) or not {"actions", "objects"} <= set(group)
                    or set(group) - {"actions", "objects", "gap_excludes"}):
                raise CareerPackError(f"{source}: grupo contextual inválido")
            if any(not isinstance(group[k], list) or not group[k]
                   or any(not isinstance(x, str) or not x.strip() for x in group[k])
                   for k in ("actions", "objects")):
                raise CareerPackError(f"{source}: actions y objects deben contener frases")
            if "gap_excludes" in group and (not isinstance(group["gap_excludes"], list)
                    or any(not isinstance(x, str) or not x.strip() for x in group["gap_excludes"])):
                raise CareerPackError(f"{source}: gap_excludes debe contener frases")
    if set(raw.get("legacy_area_aliases", {}).values()) - known:
        raise CareerPackError(f"{source}: alias para áreas no declaradas")


def parse_pack(raw: dict, source: str = "pack") -> CareerPack:
    _validate(raw, source)
    areas = raw["areas"]
    return CareerPack(
        id=raw["id"],
        name=raw["name"],
        country=raw.get("country", "PE"),
        language=raw.get("language", "es"),
        core_areas=frozenset(areas.get("core", [])),
        adjacent_areas=frozenset(areas.get("adjacent", [])),
        out_of_focus_areas=frozenset(areas.get("out_of_focus", [])),
        area_slugs=dict(raw.get("area_slugs", {})),
        area_rules={k: tuple(v) for k, v in raw["area_rules"].items()},
        out_of_focus_rules={k: tuple(v) for k, v in raw.get("out_of_focus_rules", {}).items()},
        skills={
            n: SkillDef(n, tuple(s.get("aliases", [])), s.get("category"), s.get("type", "technical"), s.get("analysis_group"))
            for n, s in raw["skills"].items()
        },
        excluded_title_signals=tuple(raw.get("excluded_title_signals", [])),
        education_only=tuple(raw.get("education_only", [])),
        context_terms=tuple(raw.get("context_terms", [])),
        weights=dict(raw["scoring"]),
        queries=tuple(raw.get("queries", [])),
        market_queries=tuple(raw.get("market_queries") or raw.get("queries", [])),
        national_queries=tuple(raw.get("national_queries", [])),
        regional_queries=tuple(raw.get("regional_queries", [])),
        global_queries=tuple(raw.get("global_queries", [])),
        district_queries=tuple(raw.get("district_queries", [])),
        weak_terms=frozenset(normalize_text(t) for t in raw.get("weak_terms", [])),
        target_titles=tuple(normalize_text(t) for t in raw.get("target_titles", [])),
        target_secondary_titles=tuple(normalize_text(t) for t in raw.get("target_secondary_titles", [])),
        operational_titles=tuple(normalize_text(t) for t in raw.get("operational_titles", [])),
        adjacent_title_signals=tuple(normalize_text(t) for t in raw.get("adjacent_title_signals", [])),
        area_evidence_rules=raw.get("area_evidence_rules", {}),
        domain_qualifiers=tuple(normalize_text(t) for t in raw.get('domain_qualifiers', [])),
        excluded_role_signals=tuple(normalize_text(t) for t in raw.get("excluded_role_signals", [])),
        legacy_area_aliases=dict(raw.get("legacy_area_aliases", {})),
        require_context=bool(raw.get("require_context", False)),
    )


def validate_pack_file(path: Path) -> dict:
    """Revisa un paquete sin cargarlo en la app. Devuelve `errors` (impiden usarlo) y `warnings` (conviene corregir)."""
    errors: list[str] = []
    warnings: list[str] = []
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"path": str(path), "errors": [f"No se puede leer el JSON: {exc}"], "warnings": []}
    try:
        pack = parse_pack(raw, Path(path).name)
    except (CareerPackError, KeyError, TypeError, AttributeError) as exc:
        return {"path": str(path), "errors": [str(exc)], "warnings": []}
    if Path(path).stem != pack.id:
        warnings.append(f"el archivo se llama {Path(path).stem}.json pero el id es '{pack.id}'")
    if "Otras" not in pack.out_of_focus_areas:
        warnings.append("falta el área 'Otras' en out_of_focus (recibe lo que no encaja)")
    for area in pack.all_areas:
        if area not in pack.area_slugs:
            warnings.append(f"el área '{area}' no tiene slug")
        if area not in pack.area_rules and area not in pack.out_of_focus_rules and area != "Otras":
            warnings.append(f"el área '{area}' no tiene reglas: nunca se asignará")
    if not pack.queries:
        warnings.append("sin 'queries': 'Actualizar mercado' no sabrá qué buscar")
    if not pack.core_areas:
        warnings.append("sin áreas core: ninguna oferta será de núcleo")
    for name, skill in pack.skills.items():
        if not skill.aliases:
            warnings.append(f"la skill '{name}' no tiene aliases: no se detectará")
    return {"path": str(path), "id": pack.id, "areas": len(pack.all_areas), "skills": len(pack.skills), "errors": errors, "warnings": warnings}


def user_packs_dir() -> Path:
    """Carreras creadas por el usuario: viven junto a su base de datos (cada persona, su equipo)."""
    from radar.db.database import database_path

    return database_path().parent / "careers"


@cache
def _load(career_id: str, path_str: str, mtime_ns: int) -> CareerPack:
    path = Path(path_str)
    return parse_pack(json.loads(path.read_text(encoding="utf-8")), path.name)


def load_pack(career_id: str) -> CareerPack:
    for directory in (PACKS_DIR, user_packs_dir()):
        path = directory / f"{career_id}.json"
        if path.is_file() and path.resolve().parent == directory.resolve():
            return _load(career_id, str(path), path.stat().st_mtime_ns)
    raise CareerPackError(f"Carrera desconocida: {career_id}")


def list_packs() -> list[CareerPack]:
    ids = {p.stem for p in PACKS_DIR.glob("*.json")}
    user_dir = user_packs_dir()
    if user_dir.is_dir():
        ids |= {p.stem for p in user_dir.glob("*.json")}
    packs = []
    for career_id in sorted(ids):
        try:
            packs.append(load_pack(career_id))
        except (CareerPackError, ValueError):  # un JSON de usuario dañado no debe romper la app
            continue
    return packs


MAX_AREAS = 20
MAX_SKILLS = 60
MAX_KEYWORDS = 12
DEFAULT_WEIGHTS = {"area": 0.30, "skills": 0.25, "seniority": 0.15, "education": 0.10, "location": 0.10, "preference": 0.10}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalize_text(value)).strip("-")


def _clean(value: str, limit: int = 60) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()[:limit]


def save_custom_pack(
    name: str,
    areas: dict[str, list[str]],
    skills: list[str] | None = None,
    queries: list[str] | None = None,
) -> CareerPack:
    """Crea (o reemplaza) una carrera propia a partir de áreas con palabras clave y una lista de skills.

    Es determinista: sin modelo de lenguaje. Cada área se reconoce por sus palabras clave y cada skill
    por su nombre. Devuelve el paquete ya validado y guardado junto a la base del usuario.
    """
    name = _clean(name, 80)
    if not name:
        raise CareerPackError("La carrera necesita un nombre")
    areas = {_clean(k): v for k, v in areas.items() if _clean(k)}
    if not areas or len(areas) > MAX_AREAS:
        raise CareerPackError(f"Indica entre 1 y {MAX_AREAS} áreas")
    skill_names = list(dict.fromkeys(_clean(x) for x in (skills or []) if _clean(x)))
    if len(skill_names) > MAX_SKILLS:
        raise CareerPackError(f"Máximo {MAX_SKILLS} skills")
    slug = _slug(name)
    if not slug:
        raise CareerPackError("Nombre de carrera inválido")
    area_rules = {}
    for area, keywords in areas.items():
        terms = [normalize_text(t) for t in [area, *keywords] if normalize_text(_clean(t))]
        area_rules[area] = list(dict.fromkeys(terms))[: MAX_KEYWORDS + 1]
    raw = {
        "id": f"custom_{slug}"[:48],
        "name": name,
        "country": "PE",
        "language": "es",
        "areas": {"core": list(areas), "adjacent": [], "out_of_focus": ["Otras"]},
        "area_slugs": {**{a: _slug(a) or "area" for a in areas}, "Otras": "otras"},
        "area_rules": area_rules,
        "out_of_focus_rules": {},
        "skills": {
            n: {"aliases": [normalize_text(n)], "category": None, "type": "technical"}
            for n in skill_names
        },
        "excluded_title_signals": [],
        "education_only": [],
        "context_terms": sorted({t for terms in area_rules.values() for t in terms}),
        "scoring": dict(DEFAULT_WEIGHTS),
        "queries": [q for q in (_clean(x, 80) for x in (queries or [])) if q and not q.startswith("-")]
        or [name, *list(areas)][:6],
    }
    pack = parse_pack(raw, "custom")
    directory = user_packs_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{pack.id}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    _load.cache_clear()
    return pack


def active_career_id() -> str:
    """Carrera activa: ajuste guardado en la base, luego RADAR_CAREER, luego el valor por defecto."""
    try:
        from radar.settings import get_setting

        stored = get_setting("career")
    except sqlite3.Error:  # base aún inexistente
        stored = None
    return stored or os.getenv("RADAR_CAREER") or DEFAULT_CAREER


def default_pack() -> CareerPack:
    """Carrera por defecto sin tocar la base: RADAR_CAREER o Ingeniería Industrial."""
    try:
        return load_pack(os.getenv("RADAR_CAREER") or DEFAULT_CAREER)
    except CareerPackError:
        return load_pack(DEFAULT_CAREER)


def active_pack() -> CareerPack:
    try:
        return load_pack(active_career_id())
    except CareerPackError:
        return load_pack(DEFAULT_CAREER)


def normalized(names: list[str]) -> set[str]:
    return {normalize_text(n) for n in names}


def effective_weights(pack: CareerPack | None = None) -> dict[str, float]:
    """Pesos del score: los del paquete, ajustados por el usuario (`score_weights`) y normalizados."""
    pack = pack or active_pack()
    weights = dict(pack.weights)
    try:
        from radar.settings import get_json_setting

        override = get_json_setting("score_weights", {}) or {}
    except (sqlite3.Error, ValueError):
        override = {}
    for key in WEIGHT_KEYS:
        if key in override and isinstance(override[key], (int, float)) and override[key] >= 0:
            weights[key] = float(override[key])
    total = sum(weights.values())
    if total <= 0:
        return dict(pack.weights)
    return {k: v / total for k, v in weights.items()}
