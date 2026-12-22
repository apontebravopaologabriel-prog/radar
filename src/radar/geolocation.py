from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from radar.normalize import normalize_text


@dataclass(frozen=True, slots=True)
class LocationPoint:
    latitude: float
    longitude: float
    label: str
    precision: str
    confidence: float
    source: str
    place_id: str | None = None


# Approximate district centroids. They are deliberately marked as district-level
# coordinates until an address geocoder is added to the ingestion pipeline.
LIMA_PLACES = json.loads((Path(__file__).parent / "places_lima.json").read_text(encoding="utf-8"))
LIMA_DISTRICTS = {alias: (place["name"], place["latitude"], place["longitude"])
                  for place in LIMA_PLACES for alias in place["aliases"]}
PERU_PROVINCES = json.loads((Path(__file__).parent / "places_peru.json").read_text(encoding="utf-8"))
PERU_DEPARTMENTS = json.loads((Path(__file__).parent / "places_peru_departments.json").read_text(encoding="utf-8"))
WORLD_COUNTRIES = json.loads((Path(__file__).parent / "places_countries.json").read_text(encoding="utf-8"))
_COUNTRIES_BY_CODE = {item["code"]: item for item in WORLD_COUNTRIES}
_PROVINCE_BY_KEY = {place["key"]: place for place in PERU_PROVINCES}
_PROVINCE_BY_NAME = {place["name"]: place for place in PERU_PROVINCES}
_PROVINCES_BY_DEPARTMENT: dict[str, list[dict]] = {}
for _prov in PERU_PROVINCES:
    _PROVINCES_BY_DEPARTMENT.setdefault(_prov["department"], []).append(_prov)
_DEPARTMENT_CAPITAL = {place["department"]: place for place in PERU_PROVINCES if place.get("is_capital")}

LIMA_CENTER = LocationPoint(-12.046, -77.043, "Lima", "city", 0.55, "city-centroid")

# Ciudades del Perú (fuera de Lima Metropolitana): etiqueta, latitud, longitud, departamento y
# alias (distritos o nombres alternativos que se resuelven a la misma ciudad). Coordenadas de
# referencia del centro urbano, con precisión de ciudad (aproximada).
_CITIES: tuple[tuple[str, float, float, str, tuple[str, ...]], ...] = (
    ("Arequipa", -16.409, -71.537, "Arequipa", ("cercado de arequipa", "yanahuara", "cayma", "cerro colorado", "paucarpata", "sachaca", "jose luis bustamante")),
    ("Cusco", -13.532, -71.967, "Cusco", ("cuzco", "wanchaq", "san sebastian cusco")),
    ("Trujillo", -8.112, -79.029, "La Libertad", ("victor larco", "huanchaco", "la esperanza", "el porvenir")),
    ("Chiclayo", -6.771, -79.841, "Lambayeque", ("jose leonardo ortiz",)),
    ("Piura", -5.194, -80.633, "Piura", ("castilla", "catacaos")),
    ("Iquitos", -3.749, -73.253, "Loreto", ()),
    ("Huancayo", -12.065, -75.205, "Junín", ("el tambo", "chilca junin")),
    ("Chilca, Cañete", -12.519, -76.737, "Lima", ("chilca lima",)),
    ("Tacna", -18.006, -70.246, "Tacna", ("alto de la alianza", "ciudad nueva")),
    ("Puno", -15.840, -70.022, "Puno", ()),
    ("Ica", -14.068, -75.729, "Ica", ()),
    ("Cajamarca", -7.157, -78.512, "Cajamarca", ("yanacocha",)),
    ("Pucallpa", -8.379, -74.554, "Ucayali", ("callería",)),
    ("Chimbote", -9.085, -78.578, "Áncash", ("nuevo chimbote",)),
    ("Ayacucho", -13.158, -74.224, "Ayacucho", ("huamanga",)),
    ("Huánuco", -9.930, -76.242, "Huánuco", ()),
    ("Tarapoto", -6.489, -76.365, "San Martín", ()),
    ("Juliaca", -15.500, -70.133, "Puno", ()),
    ("Talara", -4.577, -81.272, "Piura", ()),
    ("Sullana", -4.904, -80.685, "Piura", ()),
    ("Huaraz", -9.527, -77.528, "Áncash", ()),
    ("Tumbes", -3.567, -80.451, "Tumbes", ()),
    ("Moquegua", -17.194, -70.935, "Moquegua", ()),
    ("Ilo", -17.639, -71.338, "Moquegua", ()),
    ("Puerto Maldonado", -12.593, -69.189, "Madre de Dios", ()),
    ("Abancay", -13.637, -72.881, "Apurímac", ()),
    ("Cerro de Pasco", -10.687, -76.263, "Pasco", ("pasco",)),
    ("Huancavelica", -12.787, -74.977, "Huancavelica", ()),
    ("Chachapoyas", -6.229, -77.870, "Amazonas", ()),
    ("Moyobamba", -6.034, -76.972, "San Martín", ()),
    ("Jaén", -5.709, -78.807, "Cajamarca", ()),
    ("Paita", -5.089, -81.114, "Piura", ()),
    ("Sechura", -5.557, -80.822, "Piura", ()),
    ("Pisco", -13.710, -76.203, "Ica", ()),
    ("Chincha", -13.410, -76.132, "Ica", ("chincha alta",)),
    ("Nazca", -14.830, -74.939, "Ica", ("nasca",)),
    ("Marcona", -15.350, -75.160, "Ica", ("san juan de marcona",)),
    ("Cañete", -13.077, -76.386, "Lima", ("san vicente de canete", "imperial")),
    ("Huacho", -11.107, -77.605, "Lima", ("huaura",)),
    ("Huaral", -11.495, -77.208, "Lima", ()),
    ("Chancay", -11.564, -77.269, "Lima", ()),
    ("Barranca", -10.752, -77.761, "Lima", ()),
    ("Tingo María", -9.296, -75.994, "Huánuco", ()),
    ("Satipo", -11.253, -74.638, "Junín", ()),
    ("La Merced", -11.055, -75.327, "Junín", ("chanchamayo",)),
    ("Jauja", -11.776, -75.497, "Junín", ()),
    ("Tarma", -11.419, -75.690, "Junín", ()),
    ("La Oroya", -11.519, -75.900, "Junín", ()),
    ("Andahuaylas", -13.656, -73.387, "Apurímac", ()),
    ("Challhuahuacho", -14.119, -72.247, "Apurímac", ()),
    ("Sicuani", -14.270, -71.226, "Cusco", ()),
    ("Quillabamba", -12.865, -72.694, "Cusco", ()),
    ("Mollendo", -17.023, -72.014, "Arequipa", ()),
    ("Camaná", -16.624, -72.711, "Arequipa", ()),
    ("Chepén", -7.225, -79.430, "La Libertad", ()),
    ("Pacasmayo", -7.401, -79.571, "La Libertad", ()),
    ("Casma", -9.474, -78.305, "Áncash", ()),
    ("Huarmey", -10.068, -78.153, "Áncash", ()),
    ("Lambayeque", -6.702, -79.906, "Lambayeque", ()),
    ("Ferreñafe", -6.638, -79.789, "Lambayeque", ()),
    ("Bagua Grande", -5.757, -78.442, "Amazonas", ("bagua",)),
    ("Yurimaguas", -5.900, -76.115, "Loreto", ()),
    ("Tocache", -8.185, -76.512, "San Martín", ()),
    ("Juanjuí", -7.179, -76.728, "San Martín", ()),
    ("Ilave", -16.083, -69.638, "Puno", ()),
)

# Departamentos (excepto Lima y Callao, que se resuelven aparte): capital como punto de referencia.
_DEPARTMENTS: tuple[tuple[str, float, float], ...] = (
    ("Amazonas", -6.229, -77.870), ("Áncash", -9.527, -77.528), ("Apurímac", -13.637, -72.881),
    ("Arequipa", -16.409, -71.537), ("Ayacucho", -13.158, -74.224), ("Cajamarca", -7.157, -78.512),
    ("Cusco", -13.532, -71.967), ("Huancavelica", -12.787, -74.977), ("Huánuco", -9.930, -76.242),
    ("Ica", -14.068, -75.729), ("Junín", -12.065, -75.205), ("La Libertad", -8.112, -79.029),
    ("Lambayeque", -6.771, -79.841), ("Loreto", -3.749, -73.253), ("Madre de Dios", -12.593, -69.189),
    ("Moquegua", -17.194, -70.935), ("Pasco", -10.687, -76.263), ("Piura", -5.194, -80.633),
    ("Puno", -15.840, -70.022), ("San Martín", -6.034, -76.972), ("Tacna", -18.006, -70.246),
    ("Tumbes", -3.567, -80.451), ("Ucayali", -8.379, -74.554),
)


# Outside the metro area, Lima shares the portal's Lima department slug. Use coastal hubs there.
REGIONAL_SEARCHES = tuple(name for name, _, _ in _DEPARTMENTS) + (
    'Lima-en-Huacho', 'Lima-en-Huaral', 'Lima-en-Canete', 'Lima-en-Barranca', 'Lima-en-Chancay',
)


_CITY_PROVINCE_OVERRIDES = {
    "Chilca, Cañete": "canete",
    "Puerto Maldonado": "tambopata",
    "Tingo María": "leoncio prado",
    "Quillabamba": "la convencion",
}

# Province names that collide with Lima districts or common Spanish words require department context.
_AMBIGUOUS_PROVINCES = {
    "asuncion", "bolivar", "callao", "castilla", "concepcion", "grau",
    "la mar", "la union", "lima", "san marcos", "san martin", "san miguel",
    "san pablo", "santa", "santa cruz", "sucre",
}


def _resolve_city_provinces() -> dict[str, dict]:
    mapping: dict[str, dict] = {}
    for label, _lat, _lon, department, aliases in _CITIES:
        if label in _CITY_PROVINCE_OVERRIDES:
            mapping[label] = _PROVINCE_BY_KEY[_CITY_PROVINCE_OVERRIDES[label]]
            continue
        candidates = _PROVINCES_BY_DEPARTMENT.get(department, ())
        norm_label = normalize_text(label)
        hit = next((p for p in candidates if p["key"] == norm_label), None)
        if hit is None:
            hit = next((p for p in candidates if norm_label in p["districts"]), None)
        if hit is None:
            for alias in aliases:
                norm_alias = normalize_text(alias)
                hit = next((p for p in candidates if p["key"] == norm_alias or norm_alias in p["districts"]), None)
                if hit is not None:
                    break
        if hit is not None:
            mapping[label] = hit
    return mapping


_CITY_PROVINCES = _resolve_city_provinces()
_CITY_DEPARTMENTS = {label: department for label, _, _, department, _ in _CITIES}
CALLAO_DISTRICTS = {"Callao", "Bellavista", "Carmen De La Legua Reynoso", "La Perla", "La Punta", "Mi Perú", "Ventanilla"}


class _LookupIndex:
    """Single-pass compiled alternation regex for fast longest-alias lookup."""

    __slots__ = ("_points", "_regex", "patterns")

    def __init__(self, entries: list[tuple[str, LocationPoint]]):
        # Deduplicate longest-first; longest match wins across the string.
        ordered: dict[str, LocationPoint] = {}
        for key, point in sorted(entries, key=lambda item: -len(item[0])):
            ordered.setdefault(key, point)
        self._points = ordered
        self._regex = (
            re.compile(r"(?<!\w)(?:" + "|".join(re.escape(k) for k in ordered) + r")(?!\w)")
            if ordered
            else None
        )
        self.patterns = ordered

    def search(self, normalized: str, *, skip_key: str | None = None) -> LocationPoint | None:
        if self._regex is None:
            return None
        best_key: str | None = None
        for match in self._regex.finditer(normalized):
            key = match.group(0)
            if skip_key is not None and key == skip_key:
                continue
            if best_key is None or len(key) > len(best_key):
                best_key = key
        return self._points[best_key] if best_key is not None else None


def _build_index() -> tuple[
    _LookupIndex,
    _LookupIndex,
    _LookupIndex,
    _LookupIndex,
    dict[str, _LookupIndex],
    dict[str, tuple[_LookupIndex, _LookupIndex]],
    list[tuple[re.Pattern[str], LocationPoint]],
]:
    def pattern(key: str) -> re.Pattern[str]:
        return re.compile(rf"(?<!\w){re.escape(normalize_text(key))}(?!\w)")

    cities: list[tuple[str, LocationPoint]] = []
    cities_by_dep: dict[str, list[tuple[str, LocationPoint]]] = {}
    for label, lat, lon, department, aliases in _CITIES:
        point = LocationPoint(lat, lon, label, "city", 0.6, "city-centroid")
        for key in (label, *aliases):
            norm_key = normalize_text(key)
            cities.append((norm_key, point))
            cities_by_dep.setdefault(department, []).append((norm_key, point))
    districts = [
        (normalize_text(district), LocationPoint(lat, lon, label, "district", 0.72, "district-centroid",
                               next(p["id"] for p in LIMA_PLACES if p["name"] == label)))
        for district, (label, lat, lon) in LIMA_DISTRICTS.items()
    ]
    departments = [
        (normalize_text(name), LocationPoint(lat, lon, name, "department", 0.35, "department-capital"))
        for name, lat, lon in _DEPARTMENTS
    ]
    provinces: list[tuple[str, LocationPoint]] = []
    by_dep_provs: dict[str, list[tuple[str, LocationPoint]]] = {}
    by_dep_dists: dict[str, list[tuple[str, LocationPoint]]] = {}
    for place in PERU_PROVINCES:
        point = LocationPoint(place["latitude"], place["longitude"], place["name"], "province", 0.55, "province-centroid")
        key = place["key"]
        if key not in _AMBIGUOUS_PROVINCES:
            provinces.append((key, point))
        by_dep_provs.setdefault(place["department"], []).append((key, point))
        if place["key"] not in {"lima", "callao"}:
            dep_dists = by_dep_dists.setdefault(place["department"], [])
            for dist in place["districts"]:
                if dist != key and len(dist) >= 4:
                    dep_dists.append((dist, point))
    by_length = lambda item: -len(item[0])
    # Put provinces before districts in the per-department index so e.g. "Yauli, Junín"
    # maps to province Yauli rather than Jauja's district named Yauli.
    dep_combined = {
        dep: (_LookupIndex(by_dep_provs.get(dep, [])), _LookupIndex(by_dep_dists.get(dep, [])))
        for dep in set(by_dep_provs) | set(by_dep_dists)
    }
    return (
        _LookupIndex(cities),
        _LookupIndex(districts),
        _LookupIndex(departments),
        _LookupIndex(provinces),
        {dep: _LookupIndex(entries) for dep, entries in cities_by_dep.items()},
        dep_combined,
        [(pattern(k), p) for k, p in sorted(districts, key=by_length)],
    )


_CITY_INDEX, _DISTRICT_INDEX, _DEPARTMENT_INDEX, _PROVINCE_INDEX, _DEP_CITY_INDEX, _DEP_SUBPLACE_INDEX, _DISTRICT_PATTERNS = _build_index()
_DESC_LOCATION_CLAUSE = re.compile(
    r"(?:lugar\s+de\s+trabajo|sede(?:\s+de\s+trabajo)?|ubicaci[oó]n|distrito|provincia|planta\s+en|almac[eé]n\s+en|oficinas?\s+en|laborar\s+en)\s*[:\-*]?\s*([^\n.;]{3,55})",
    re.IGNORECASE,
)
_PROVINCE_DESC_CLAUSE = re.compile(
    r"(?:lugar\s+de\s+trabajo\s*[:\-*]?|sedes?(?:\s+de\s+trabajo)?\s*[:\-]|ubicaci[oó]n(?:\s+del\s+puesto)?\s*[:\-]|campamento(?:\s+minero)?(?:\s+en)?|unidad\s+minera\s+(?:en|ubicada\s+en)|proyecto\s+en|operaci[oó]n(?:\s+ubicada)?\s+en|residir\s+en\s*[:\-]?|disponibilidad\s+para\s+laborar\s+en|r[eé]gimen\s+\d{1,2}\s*[x×]\s*\d{1,2}\s+(?:en|para))\s*([^\n.;]{3,75})",
    re.IGNORECASE,
)
# Exclude Lima streets/landmarks, beverage "pisco", and ambiguous free-text words when overriding Lima HQ postings.
_NON_PLACE_PREFIX = re.compile(
    r"\b(?:av|avenida|jr|jiron|calle|prol|prolongacion|psje|pasaje|urb|urbanizacion|parque|ovalo|wong|vivanda|hiraoka|casino|universidad|banco|cerveceria|radio)\s+(?:de\s+)?[a-z0-9]+"
)
_FALSE_PROVINCE_TERMS = re.compile(
    r"\b(?:plaza\s+san\s+martin|san\s+martin\s+de\s+porres|vinos?\s+y\s+piscos?|pisco\s+sour|bodega\s+de\s+pisco|licores\s+y\s+piscos?|castilla|imperial)\b"
)
_LIMA_BASE_HINT = re.compile(r"\b(?:lima|cajamarquilla|sede\s+corporativa|oficina\s+central|modalidad\s+remot[ao]|remoto|remota|viaj)\b")


def _non_lima_place(text: str | None, *, context: str | None = None) -> LocationPoint | None:
    """Resolve an unambiguous non-Lima-Metro city/department from a title or worksite clause."""
    norm = normalize_text(text)
    if not norm:
        return None
    if context and _LIMA_BASE_HINT.search(normalize_text(context)):
        return None
    cleaned = _FALSE_PROVINCE_TERMS.sub(" ", norm)
    cleaned = _NON_PLACE_PREFIX.sub(" ", cleaned)
    if _LIMA_BASE_HINT.search(cleaned) or _DISTRICT_INDEX.search(cleaned):
        return None
    dep = _DEPARTMENT_INDEX.search(cleaned)
    if dep is not None:
        return _resolve_in_department(cleaned, dep.label) or dep
    if re.search(r"\bchilca\b", cleaned) and re.search(r"\bcanete\b", cleaned):
        return _resolve("chilca, canete")
    return _CITY_INDEX.search(cleaned)


def _has_lima_in_title(title: str | None) -> bool:
    norm = normalize_text(title)
    return bool(norm and (re.search(r"\blima\b", norm) or _DISTRICT_INDEX.search(norm)))


def mentioned_district_spans(text: str) -> list[tuple[int, int, str]]:
    """Catalog district mentions as spans in normalized text, longest aliases first."""
    normalized = normalize_text(text)
    matches: list[tuple[int, int, str]] = []
    for pattern, point in _DISTRICT_PATTERNS:
        for match in pattern.finditer(normalized):
            start, end = match.span()
            if any(start < right and end > left for left, right, _ in matches):
                continue
            matches.append((start, end, point.label))
    return sorted(matches)


def place_catalog() -> dict[str, list[dict[str, object]]]:
    """Lugares elegibles como referencia: distritos de Lima/Callao y ciudades del resto del Perú."""
    districts = sorted({label for label, _, _ in LIMA_DISTRICTS.values()})
    return {
        "lima": [{"name": name, "kind": "district"} for name in districts],
        "peru": [
            {"name": label, "kind": "city", "department": department}
            for label, _lat, _lon, department, _aliases in sorted(_CITIES, key=lambda c: normalize_text(c[0]))
        ],
    }


def _point_department(point: LocationPoint | None) -> str | None:
    if point is None:
        return None
    if point.precision == "district":
        return "Callao" if point.label in CALLAO_DISTRICTS else "Lima"
    if point.precision == "province":
        prov = _PROVINCE_BY_NAME.get(point.label)
        return prov["department"] if prov else None
    return _CITY_DEPARTMENTS.get(point.label, point.label)


def _point_province(point: LocationPoint | None) -> dict | None:
    if point is None:
        return None
    if point.precision == "district":
        return _PROVINCE_BY_KEY["callao" if point.label in CALLAO_DISTRICTS else "lima"]
    if point.precision == "province":
        return _PROVINCE_BY_NAME.get(point.label)
    if point.precision == "city":
        return _PROVINCE_BY_KEY["lima"] if point.label == "Lima" else _CITY_PROVINCES.get(point.label)
    if point.precision == "department":
        return _DEPARTMENT_CAPITAL.get(point.label)
    return None


def _resolve_in_department(normalized: str, department: str) -> LocationPoint | None:
    dep_norm = normalize_text(department)
    # Prefer specific sub-cities/aliases/provinces/districts over the homonymous department name
    # (e.g. "Ilo, Moquegua" -> Ilo, "Yanahuara, Arequipa" -> Arequipa city, "Espinar, Cusco" -> Espinar).
    dep_cities = _DEP_CITY_INDEX.get(department)
    if dep_cities is not None:
        hit = dep_cities.search(normalized, skip_key=dep_norm)
        if hit is not None:
            return hit
    dep_subplaces = _DEP_SUBPLACE_INDEX.get(department)
    if dep_subplaces is not None:
        prov_idx, dist_idx = dep_subplaces
        hit = prov_idx.search(normalized, skip_key=dep_norm)
        if hit is not None:
            return hit
        hit = dist_idx.search(normalized, skip_key=dep_norm)
        if hit is not None:
            return hit
    if dep_cities is not None:
        return dep_cities.search(normalized)
    return None


def _mentioned_department(normalized: str) -> LocationPoint | None:
    cleaned = re.sub(r"\bsan martin de porres\b", "", normalized)
    return _DEPARTMENT_INDEX.search(cleaned)


@lru_cache(maxsize=8192)
def _resolve(normalized: str) -> LocationPoint | None:
    if re.search(r"\bchilca\b", normalized):
        if re.search(r"\b(?:lima|lim|canete)\b", normalized):
            return LocationPoint(-12.519, -76.737, "Chilca, Cañete", "city", 0.6, "city-centroid")
        if re.search(r"\b(?:junin|huancayo)\b", normalized):
            return _resolve('huancayo')
        return None
    if re.fullmatch(r"san martin(?:,? peru)?", normalized):
        return LocationPoint(-6.034, -76.972, "San Martín", "department", 0.35, "department-capital")
    # If an explicit non-Lima department is present, resolve cities/provinces/districts in that
    # department before Lima districts so e.g. "Independencia, Áncash" stays in Huaraz, not Lima.
    dep_point = _mentioned_department(normalized)
    if dep_point is not None:
        in_dep = _resolve_in_department(normalized, dep_point.label)
        if in_dep is not None:
            return in_dep
        return dep_point
    # 1) Ciudades fuera de Lima Metropolitana, por palabra completa: "Miraflores, Arequipa" es
    #    Arequipa, no el distrito limeño.
    hit = _CITY_INDEX.search(normalized)
    if hit is not None:
        return hit
    if re.fullmatch(r"(?:lima cercado|distrito de lima)(?:,? (?:lima|peru))?", normalized):
        return _resolve('cercado de lima')
    # 2) Distritos de Lima y Callao, también por palabra completa ("estrategica" no es "Ate").
    hit = _DISTRICT_INDEX.search(normalized)
    if hit is not None:
        return hit
    # 3) Provincias del Perú sin colisión con distritos limeños ni palabras comunes.
    hit = _PROVINCE_INDEX.search(normalized)
    if hit is not None:
        return hit
    # 4) Solo el departamento: se ubica en su capital con precisión "department".
    hit = _DEPARTMENT_INDEX.search(normalized)
    if hit is not None:
        return hit
    if re.search(r"(?<!\w)lima(?!\w)", normalized):
        return LIMA_CENTER
    return None  # "Perú" a secas no ubica la oferta en ningún punto


@lru_cache(maxsize=4096)
def infer_location(location: str | None) -> LocationPoint | None:
    """Resuelve una ubicación del Perú a distrito (Lima/Callao), ciudad, provincia o departamento."""
    normalized = normalize_text(location)
    return _resolve(normalized) if normalized else None


@lru_cache(maxsize=4096)
def infer_job_location(
    location: str | None,
    title: str | None = None,
    description: str | None = None,
) -> LocationPoint | None:
    """Resuelve la ubicación de una oferta; si el campo `location` es genérico ('Lima' o solo departamento), busca detalle en título/descripción."""
    base = infer_location(location)
    if base is not None and base.precision == "department":
        for text in (title, *(m.group(1) for m in _DESC_LOCATION_CLAUSE.finditer(description or ""))):
            norm = normalize_text(text)
            if not norm:
                continue
            refined = _resolve_in_department(norm, base.label)
            if refined is not None:
                return refined
        return base
    if base is not None and base.precision != "district" and base.label != "Lima":
        return base
    # Corporate accounts often post provincial worksites under their Lima HQ district ("San Isidro", "Lima").
    if base is not None and (base.precision == "district" or base.label == "Lima"):
        from_title_prov = _non_lima_place(title)
        if from_title_prov is not None:
            return from_title_prov
        if description and not _has_lima_in_title(title):
            for match in _PROVINCE_DESC_CLAUSE.finditer(description):
                window = description[max(0, match.start() - 32):match.end()]
                from_desc_prov = _non_lima_place(match.group(1), context=window)
                if from_desc_prov is not None:
                    return from_desc_prov
    if base is not None and base.precision == "district":
        return base
    if title:
        from_title = infer_location(title)
        if from_title is not None and from_title.precision == "district":
            return from_title
    if description:
        for match in _DESC_LOCATION_CLAUSE.finditer(description):
            from_desc = infer_location(match.group(1))
            if from_desc is not None and from_desc.precision == "district":
                return from_desc
    return base


@lru_cache(maxsize=4096)
def in_lima_metro(location, title=None, description=None):
    return point_in_lima_metro(infer_job_location(location, title, description))


def point_in_lima_metro(point: LocationPoint | None) -> bool:
    return bool(point and (point.precision == "district" or point.label == "Lima"))


LOCATION_CACHE_VERSION = 1


def encode_location_cache(
    location: str | None,
    title: str | None,
    description: str | None,
    content_hash: str | None,
) -> str | None:
    """Serialize approximate inferred location keyed by inputs so list queries skip description regexes."""
    if not content_hash:
        return None
    point = infer_job_location(location, title, description)
    payload = {
        "v": LOCATION_CACHE_VERSION,
        "loc": location or "",
        "t": title or "",
        "ch": content_hash,
        "p": (
            [point.latitude, point.longitude, point.label, point.precision, point.confidence, point.source, point.place_id]
            if point is not None
            else None
        ),
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def decode_location_cache(
    raw: str | None,
    location: str | None,
    title: str | None,
    content_hash: str | None,
) -> tuple[bool, LocationPoint | None]:
    if not raw or not content_hash:
        return False, None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return False, None
    if (
        not isinstance(parsed, dict)
        or parsed.get("v") != LOCATION_CACHE_VERSION
        or parsed.get("ch") != content_hash
        or parsed.get("loc") != (location or "")
        or parsed.get("t") != (title or "")
    ):
        return False, None
    point_data = parsed.get("p")
    if point_data is None:
        return True, None
    if isinstance(point_data, list) and len(point_data) == 7:
        return True, LocationPoint(*point_data)
    return False, None


@lru_cache(maxsize=4096)
def job_department(location: str | None, title: str | None, description: str | None) -> str | None:
    return _point_department(infer_job_location(location, title, description))


@lru_cache(maxsize=4096)
def infer_job_province(location: str | None, title: str | None = None, description: str | None = None) -> dict | None:
    return _point_province(infer_job_location(location, title, description))


def province_key(value: str | None) -> str | None:
    norm = normalize_text(value)
    if not norm:
        return None
    if norm in _PROVINCE_BY_KEY:
        return norm
    point = _resolve(norm)
    prov = _point_province(point)
    return prov["key"] if prov else None


def _build_country_index() -> _LookupIndex:
    entries: list[tuple[str, LocationPoint]] = []
    # Skip 2-letter tokens that collide with common Spanish/English words ("in", "de", "la", "es", "no", "do", "us", etc.)
    skip_short = {"in", "de", "la", "es", "no", "do", "al", "am", "as", "at", "be", "by", "en", "et", "id", "ir", "is", "it", "me", "my", "na", "ni", "om", "pa", "pe", "re", "se", "si", "so", "to", "us", "ve"}
    for item in WORLD_COUNTRIES:
        point = LocationPoint(item["latitude"], item["longitude"], item["code"], "country", 0.4, "country-centroid")
        for alias in item.get("aliases", []):
            if len(alias) <= 2 and alias in skip_short:
                continue
            entries.append((alias, point))
    return _LookupIndex(entries)


_COUNTRY_INDEX = _build_country_index()
_GLOBAL_LOCATION_RE = re.compile(
    r"\b(?:worldwide|anywhere|global|remote only|latam|latin america|latinoamerica|americas|europe|emea|apac|international)\b"
)


def country_name(code: str | None) -> str | None:
    if not code:
        return None
    upper = code.strip().upper()
    if upper == "WW":
        return "Global (sin país)"
    item = _COUNTRIES_BY_CODE.get(upper)
    return item["name"] if item else upper


@lru_cache(maxsize=4096)
def infer_country_code(location: str | None, fallback: str = "PE") -> str:
    """Resolve an ISO-2 country code (or 'WW' for multi-region/worldwide remote listings)."""
    norm = normalize_text(location)
    if not norm:
        return fallback
    # Multi-country strings like "USA, Canada, Europe, LATAM" map to Global ('WW').
    if _GLOBAL_LOCATION_RE.search(norm) and ("," in (location or "") or "/" in (location or "") or not _COUNTRY_INDEX.search(norm)):
        return "WW"
    hit = _COUNTRY_INDEX.search(norm)
    if hit is not None:
        return hit.label
    if _GLOBAL_LOCATION_RE.search(norm):
        return "WW"
    if fallback == "PE" or _resolve(norm) is not None:
        return "PE" if _resolve(norm) is not None else fallback
    return fallback


def with_location(job: dict) -> dict:
    """Decorate a listing with the same approximate point used by map and analysis."""
    cc = (job.get("country") or "PE").strip().upper() or "PE"
    cleaned = {k: v for k, v in job.items() if k not in {"_location_point", "location_cache", "content_hash"}}
    if cc != "PE":
        meta = _COUNTRIES_BY_CODE.get(cc)
        return {**cleaned,
                "country_code": cc,
                "country_name": country_name(cc),
                "latitude": meta["latitude"] if meta else None,
                "longitude": meta["longitude"] if meta else None,
                "district": None,
                "province": None,
                "province_key": None,
                "department": None,
                "department_key": None,
                "place_id": None,
                "location_precision": "country" if meta else "unknown",
                "location_confidence": 0.4 if meta else 0,
                "geocoding_source": "country-centroid" if meta else None}
    if "_location_point" in job:
        point = job["_location_point"]
    else:
        hit, cached_point = decode_location_cache(
            job.get("location_cache"), job.get("location"), job.get("title"), job.get("content_hash")
        )
        point = cached_point if hit else infer_job_location(job.get("location"), job.get("title"), job.get("description"))
    prov = _point_province(point)
    dep = _point_department(point)
    return {**cleaned,
            "country_code": "PE",
            "country_name": "Perú",
            "latitude": point.latitude if point else None,
            "longitude": point.longitude if point else None,
            "district": point.label if point and point.precision == "district" else None,
            "province": prov["name"] if prov else None,
            "province_key": prov["key"] if prov else None,
            "department": dep,
            "department_key": normalize_text(dep) if dep else None,
            "place_id": point.place_id if point else None,
            "location_precision": point.precision if point else "unknown",
            "location_confidence": point.confidence if point else 0,
            "geocoding_source": point.source if point else None}
