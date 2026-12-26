"""Conservative work-condition signals from the advertised description."""

from __future__ import annotations

import re
from functools import lru_cache

UNKNOWN = "No indicado"
WORK_DAYS_GROUPS = {
    "Lunes a viernes": "Lunes a viernes",
    "Incluye sábado": "Lunes a sábado",
    "Sábado alterno o rotativo": "Lunes a sábado",
    "Incluye domingo o fin de semana": "Lunes a sábado",
    "Fin de semana opcional": "Lunes a sábado",
    "Otros días declarados": "Otros",
}
WORK_DAYS_BUCKETS = frozenset(WORK_DAYS_GROUPS.values()) | {UNKNOWN}


def work_days_bucket(label: str) -> str:
    return WORK_DAYS_GROUPS.get(label, label)
DAY_RANGE = re.compile(
    r"\blun(?:es)?\.?\s*(?:a|hasta|[-–/])\s*(?P<end>vier(?:nes|es)?|vie|s[áa]b(?:ados?)?|dom(?:ingos?)?|jue(?:ves)?)\b"
    r"|\bl(?:\s+a\s+|\s*[-–/]\s*)(?P<short>[vsd])\b|(?P<missing_link>\blunes\s+viernes\b)", re.IGNORECASE,
)
SATURDAY = re.compile(r"\bs[áa]b(?:ados?)?\b", re.IGNORECASE)
ALT_SATURDAY = re.compile(r"\bs[áa]b(?:ados?)?\s*\(?\s*(?:altern\w+|intercal\w+|rotativ\w+|al mes|cada\s+\d+\s+semanas?)", re.IGNORECASE)
WEEKEND = re.compile(r"\b(?:domingos?|fin(?:es)? de semana)\b", re.IGNORECASE)
WEEKEND_WORK = re.compile(r"\b(?:laborar|trabajar|turnos?|horarios?|incluye(?:ndo)?)\s*(?::|los|en)?\s+(?:s[áa]bados?|domingos?|fin(?:es)? de semana)\b", re.IGNORECASE)
NOT_WEEKEND = re.compile(
    r"\b(?:sin|no se (?:trabaja|labora)|descansos?(?:\s+fijos?)?(?:\s+los\s+d[ií]as?)?)\s*[:\-]?\s*"
    r"(?:(?:los|el|en)\s+)?(?:s[áa]bados?|domingos?|fin(?:es)? de semana)\b", re.IGNORECASE,
)
OPTIONAL_WEEKEND = re.compile(r"\b(s[áa]bados?|domingos?|fin(?:es)? de semana)\s*\(?\s*opcional(?:es)?\b", re.IGNORECASE)
RECRUITING = re.compile(r"\b(?:entrevistas?|postulaciones?|ac[ée]rcate|pres[eé]ntate|trae tu cv|cv actualizado y dni)\b", re.IGNORECASE)
WORK_SCHEDULE = re.compile(r"\b(?:jornada laboral|horarios? (?:de trabajo|laborales?)|laborar|trabajar)\b", re.IGNORECASE)
WEEK_SCHEME = re.compile(
    r"\b(?:jornada|r[ée]gimen|modalidad|sistema|turnos?|horarios?)"
    r"\s*(?:laboral|de trabajo|at[ií]pico|minero|rotativ[oa]s?)?\s*[:\-]?\s*(\d{1,2})\s*[x×]\s*(\d{1,2})\b",
    re.IGNORECASE,
)
WEEKEND_FREE = re.compile(
    r"\b(?:descans(?:a\w*|os?)(?:\s+fijos?)?(?:\s+los)?\s+s[áa]bados?\s+y\s+domingos?|fines?\s+de\s+semana\s+libres?)\b",
    re.IGNORECASE,
)
WEEKDAY_PAIR = re.compile(r"\blunes\s+y\s+viernes\b", re.IGNORECASE)
WEEKDAY_FRIDAY = re.compile(r"\bviernes\b", re.IGNORECASE)
DAY_SECTION = re.compile(r"\b(?:funciones|requisitos|beneficios|qu[ée] ofrecemos|lugar de trabajo|remuneraci[oó]n|salario)\b", re.IGNORECASE)


def _in_recruiting_context(text: str, start: int) -> bool:
    before = text[max(0, start - 140):start]
    # A later work-specific anchor can introduce the actual schedule after an invitation to apply.
    return max((m.start() for m in RECRUITING.finditer(before)), default=-1) > max(
        (m.start() for m in WORK_SCHEDULE.finditer(before)), default=-1,
    )
SHIFT = re.compile(
    r"\b(?:turnos?|horarios?|jornadas?)\s+(rotati(?:v|b)\w*|fij[oa]s?|flexibles?|a coordinar|"
    r"(?:de )?(?:noche|mañana|tarde|madrugada|d[ií]a\b)|nocturn\w*|diurn\w*|am\b|pm\b)",
    re.IGNORECASE,
)
PRESENCE = re.compile(r"\b(?:[1-7](?:\s*(?:a|[-–])\s*[1-7])?|un[oa]?|dos|tres|cuatro|cinco)\s+d[ií]as?\s+(?:de\s+)?(?:trabajo\s+)?(?:presencial\w*|remot\w*|en (?:oficina|sede|remoto)|teletrabajo)", re.IGNORECASE)
REGIME = re.compile(
    r"(?P<general>\br[ée]gimen\s+(?:laboral\s+)?(?:general\b|general(?=(?:horario|modalidad|beneficios|sueldo|salario|jornada|tipo)\b)))"
    r"|(?P<mype>\b(?:re\s*[-–]?\s*mype|mype|microempresa|pequeña\s+empresa|r[ée]gimen\s+(?:laboral\s+)?(?:de\s+)?(?:la\s+)?(?:micro|pequeña)\s*empresa)\b)"
    r"|(?P<fees>\b(?:recibos?\s+por\s+honorarios|locaci[oó]n\s+de\s+servicios|rxh)\b)", re.IGNORECASE,
)
TERMS = re.compile(
    # No leading boundary: listings often glue headings to the previous token (`3000Planilla`).
    r"(?:planilla|contrat(?:o|aci[oó]n)|ofrecemos|ofrece(?:mos)?|beneficios|ingreso|ingresar\w*|condiciones(?: laborales)?|pagos?|remuneraci[oó]n|modalidad)\b",
    re.IGNORECASE,
)
KNOWLEDGE_CUE = r"(?:conocimientos?|dominio|manejo|experiencia|validaci[oó]n|emisi[oó]n|gesti[oó]n|asesor\w*)"
# Knowledge only disqualifies when it syntactically governs the regime term; an unrelated
# salary/experience clause elsewhere in the same sentence must not hide an offer condition.
KNOWLEDGE_GOVERNING = re.compile(rf"\b{KNOWLEDGE_CUE}\s+(?:de|en|sobre|del)\b", re.IGNORECASE)
STRONG_ANCHOR = re.compile(r"\b(?:planilla|beneficios|r[ée]gimen|condiciones|ingreso)\b", re.IGNORECASE)
KNOWLEDGE_HEADING = re.compile(rf"^\W*{KNOWLEDGE_CUE}\b", re.IGNORECASE)
PAYROLL_DUTY = re.compile(r"\b(?:elabor\w*|proces\w*|calcul\w*|administr\w*|gestion\w*|gesti[oó]n)"
                          r"\s+(?:de\s+)?(?:(?:la|las)\s+)?planillas?\b", re.IGNORECASE)
OFFER_CUE = re.compile(r"\b(?:ofrecemos\b|beneficios\s*:|ingreso\s+a\s+planilla\b)", re.IGNORECASE)
NEGATION = re.compile(r"\bno\s+(?:estamos\s+en|es|aplica\s+en|en)\s*$", re.IGNORECASE)
NO_PLANILLA = re.compile(
    r"\b(?:sin\s+(?:ingreso\s+a\s+)?planilla|no\s+(?:se\s+)?(?:ofrece(?:mos)?|incluye|hay)\s+planilla)\b",
    re.IGNORECASE,
)
AFTER_TRIAL = re.compile(r"\b(?:luego|despu[eé]s|posteriormente|pasado\s+(?:el|ese)\s+periodo|"
                         r"a\s+partir\s+del|al\s+(?:cuarto|4(?:\.?[º°]|to)?)\s+mes)\b", re.IGNORECASE)
INITIAL_PERIOD = re.compile(r"\b(?:los\s+)?primeros?\s+(?:\d+|un[oa]?|dos|tres)\s+mes(?:es)?\b", re.IGNORECASE)
SELF_MYPE = re.compile(r"\b(?:somos\s+(?:una?\s+)?|nuestra\s+empresa\s+es\s+(?:una?\s+)?)"
                       r"(?:mipyme|pyme|mype|microempresa|(?:pequeña|mediana)\s+empresa)\b", re.IGNORECASE)
SALARY_QUESTION = re.compile(r"\b(?:expectativa|pretension\w*|cu[áa]l es tu|cu[áa]nto esperas)\b[^.;•*]{0,45}$", re.IGNORECASE)
BENEFIT_PERCENT = re.compile(r"\b(?:cts|gratificaci[oó]n(?:es)?)\b\s*[\s:*–-]*(?:al\s+)?50\s*%", re.IGNORECASE)
CONTRACT_INDET = re.compile(r"\b(?:contrato\s+(?:a\s+)?plazo\s+indeterminado|contrato\s+indefinido|plazo\s+indeterminado)\b", re.IGNORECASE)
CONTRACT_TEMP_STRICT = re.compile(
    r"\b(?:"
    r"obra\s+determinada"
    r"|servicio\s+espec[ií]fico"
    r"|(?:contrato|modalidad|puesto|posici[oó]n|vacante)?\s*(?:de|por)?\s*suplencia(?:\s+(?:por|de)\s+(?:licencia\s+de\s+)?maternidad)?"
    r"|(?:cubrir|reemplazo)\s+(?:una\s+)?(?:suplencia|licencia\s+de\s+maternidad|vacaciones|posici[oó]n\s+de\s+reemplazo)"
    r"|posici[oó]n\s+de\s+reemplazo"
    r"|de\s+manera\s+temporal"
    r"|(?:contrato|tipo\s+de\s+contrato|modalidad(?:\s+de\s+contrataci[oó]n)?|posici[oó]n|puesto|naturaleza)\s*[:\-]?\s*temporal\b"
    r"|contrato\s+temporal\s+(?:de|por)\s+\d+\s+mes(?:es)?"
    r"|(?:contrato|modalidad(?:\s+de\s+contrataci[oó]n)?|asignaci[oó]n|freelance\s*/)\s*[:\-]?\s*(?:temporal\s+)?por\s+(?:proyecto|campa[ñn]a|obra)\b"
    r"|(?:contrato|modalidad|tipo\s+de\s+contrato)\s*[:\-]?\s*por\s+necesidad(?:es)?\s+de\s+mercado\b"
    r"|por\s+necesidad(?:es)?\s+de\s+mercado\s*/\s*naturaleza\s+temporal"
    r")\b",
    re.IGNORECASE,
)
CONTRACT_SHORT_DURATION = re.compile(
    r"\b(?:(?:contrato(?:\s+inicial|\s+a\s+plazo\s+fijo|\s+fijo)?|duraci[oó]n(?:\s+estimada)?)\s*(?::|de|por)\s*0?(?P<months>[1-5])\s+mes(?:es)?"
    r"|solo\s+por\s+0?[1-5]\s+mes(?:es)?\s+de\s+contrato)\b",
    re.IGNORECASE,
)
CONTRACT_RENEWABLE = re.compile(
    r"\b(?:contrato\s+(?:inicial\s+)?(?:(?:de|por)\s+\d+\s+mes(?:es)?\s*,?\s*)?(?:renovable|prorrogable)"
    r"|(?:renovable|prorrogable)(?:\s+cada\s+\d+\s+mes(?:es)?)?"
    r"|posibilidad(?:es)?\s+de\s+renovaci[oó]n)\b",
    re.IGNORECASE,
)
ENERGY_RENEWABLE = re.compile(r"\benerg[ií]a\s+(?:\d+\s*%\s*)?renovable\b", re.IGNORECASE)


def _quote(text: str, match: re.Match, before: int = 20, after: int = 42) -> str:
    start, end = max(0, match.start() - before), min(len(text), match.end() + after)
    return ('…' if start else '') + text[start:end].strip() + ('…' if end < len(text) else '')


def _clause_around(text: str, start: int, end: int) -> tuple[str, int]:
    boundaries = [0, len(text)] + [m.end() for m in re.finditer(r'[.;•*]', text)]
    left = max(b for b in boundaries if b <= start)
    right = min(b for b in boundaries if b >= end)
    return text[left:right], start - left


def _regime_is_offered(text: str, hit: re.Match) -> bool:
    clause, offset = _clause_around(text, hit.start(), hit.end())
    before = clause[:offset].replace('*', ' ')
    duties = list(PAYROLL_DUTY.finditer(before))
    if duties and not OFFER_CUE.search(before[duties[-1].end():]):
        return False
    heading = KNOWLEDGE_HEADING.match(before)
    if heading and not STRONG_ANCHOR.search(before[heading.end():]):
        return False
    governing = list(KNOWLEDGE_GOVERNING.finditer(before))[-1] if KNOWLEDGE_GOVERNING.search(before) else None
    if governing and len(before) - governing.end() <= 70 and not STRONG_ANCHOR.search(before[governing.end():]):
        return False
    no_planilla = NO_PLANILLA.search(before)
    if NEGATION.search(before) or SALARY_QUESTION.search(before):
        return False
    if no_planilla and not AFTER_TRIAL.search(before[no_planilla.end():]):
        return False
    if hit.lastgroup == 'mype' and hit.group().casefold() in {'microempresa', 'pequeña empresa'}:
        local = clause[max(0, offset - 45):offset + len(hit.group()) + 45]
        return bool(STRONG_ANCHOR.search(local))
    return bool(TERMS.search(clause) or offset <= 2 or len(clause.strip()) <= 45)


def _work_days(text: str) -> tuple[str, str]:
    day = next((match for match in DAY_RANGE.finditer(text) if not _in_recruiting_context(text, match.start())), None)
    if day:
        # Preserve continuing clauses such as a separate Saturday shift, but not unrelated sections.
        quote = DAY_SECTION.split(text[day.start():day.end() + 160], maxsplit=1)[0].strip()
        quote = RECRUITING.split(quote, maxsplit=1)[0].strip()
        tail = NOT_WEEKEND.sub('', quote[day.end() - day.start():])
        optional = OPTIONAL_WEEKEND.search(tail)
        tail = OPTIONAL_WEEKEND.sub('', tail)
        end = (day['end'] or day['short'] or 'viernes').lower()
        if end.startswith('d') or WEEKEND.search(tail):
            return 'Incluye domingo o fin de semana', quote
        if ALT_SATURDAY.search(tail):
            return 'Sábado alterno o rotativo', quote
        if end.startswith(('s', 'sá')) or SATURDAY.search(tail):
            return 'Incluye sábado', quote
        if optional:
            return 'Fin de semana opcional', quote
        if end.startswith('jue') and not WEEKDAY_FRIDAY.search(tail):
            return 'Otros días declarados', quote
        return 'Lunes a viernes', quote
    weekend = next((m for m in WEEKEND_WORK.finditer(text) if not _in_recruiting_context(text, m.start())), None)
    if weekend:
        quote = _quote(text, weekend)
        if OPTIONAL_WEEKEND.search(text[weekend.start():weekend.end() + 20]):
            return 'Fin de semana opcional', quote
        return ('Incluye domingo o fin de semana' if WEEKEND.search(weekend[0]) else 'Incluye sábado'), quote
    other = next((m for pattern in (WEEK_SCHEME, WEEKDAY_PAIR) for m in pattern.finditer(text)
                  if not _in_recruiting_context(text, m.start())), None)
    if other:
        return 'Otros días declarados', _quote(text, other)
    free = next((m for m in WEEKEND_FREE.finditer(text) if not _in_recruiting_context(text, m.start())), None)
    return ('Lunes a viernes', _quote(text, free)) if free else (UNKNOWN, '')


def _contract_type(text: str) -> tuple[str, str]:
    strict = CONTRACT_TEMP_STRICT.search(text)
    if strict:
        return 'Temporal / Obra / Suplencia', _quote(text, strict)
    cleaned_energy = ENERGY_RENEWABLE.sub('', text)
    renewable = CONTRACT_RENEWABLE.search(cleaned_energy)
    short = CONTRACT_SHORT_DURATION.search(cleaned_energy)
    if short:
        clause, _ = _clause_around(cleaned_energy, short.start(), short.end())
        if CONTRACT_RENEWABLE.search(clause) or (renewable and abs(renewable.start() - short.end()) <= 60):
            return 'Renovable', _quote(cleaned_energy, short)
        return 'Temporal / Obra / Suplencia', _quote(cleaned_energy, short)
    if CONTRACT_INDET.search(text):
        hit = CONTRACT_INDET.search(text)
        return 'Indeterminado', _quote(text, hit)
    if renewable:
        return 'Renovable', _quote(cleaned_energy, renewable)
    return UNKNOWN, ''


def advertises_mype(description: str, conflicting_regimes: bool) -> bool:
    text = ' '.join(description.split())
    return bool(SELF_MYPE.search(text)) or (conflicting_regimes and any(
        hit.lastgroup == 'mype' and _regime_is_offered(text, hit) for hit in REGIME.finditer(text)
    ))


@lru_cache(maxsize=2048)
def work_conditions(description: str) -> dict[str, tuple[str, str]]:
    text = ' '.join(description.split())
    days_label, day_quote = _work_days(text)
    shift = SHIFT.search(text)
    shift_label = UNKNOWN
    if shift:
        value = shift[1].lower()
        shift_label = ('Rotativo' if value.startswith('rotati') else 'Fijo' if value.startswith('fij')
                       else 'Flexible o por coordinar' if value.startswith(('flex', 'a coord')) else 'Franja indicada')
    presence = PRESENCE.search(text)
    regimes: dict[str, str] = {}
    no_planilla = NO_PLANILLA.search(text)
    general = None
    for hit in REGIME.finditer(text):
        if _regime_is_offered(text, hit):
            regimes.setdefault(hit.lastgroup, _quote(text, hit))
            if hit.lastgroup == 'general' and general is None:
                general = hit
    signal = BENEFIT_PERCENT.search(text)
    generic = re.search(r'\b(?:planilla(?: completa)?|beneficios de ley)\b', text, re.IGNORECASE)
    fees = next((hit for hit in REGIME.finditer(text) if hit.lastgroup == 'fees' and _regime_is_offered(text, hit)), None)
    initial = no_planilla or fees
    later_general = bool(general and initial and (
        (initial.end() < general.start() and AFTER_TRIAL.search(text[initial.end():general.start()]))
        or (general.end() < initial.start()
            and INITIAL_PERIOD.search(_clause_around(text, initial.start(), initial.end())[0]))
    ))
    if general and (signal or (initial and not later_general)):
        regime = ('Por confirmar', ' · '.join((regimes['general'], _quote(text, signal or initial))))
    elif later_general and 'mype' not in regimes:
        # A future payroll promise is not the starting contract. Keep both quotes.
        entry = 'Sin planilla explícito' if no_planilla else 'Honorarios explícitos'
        regime = (entry, f'{_quote(text, initial)} · {regimes["general"]}')
    elif len(regimes) > 1:
        regime = ('Por confirmar', ' · '.join(regimes.values()))
    elif regimes:
        key, quote = next(iter(regimes.items()))
        regime = ({'general': 'Régimen General explícito', 'mype': 'MYPE/REMYPE explícito', 'fees': 'Honorarios explícitos'}[key], quote)
    elif no_planilla:
        regime = ('Sin planilla explícito', _quote(text, no_planilla))
    elif signal:
        regime = ('Por confirmar', _quote(text, signal))
    elif generic:
        regime = ('Planilla o beneficios sin régimen indicado', _quote(text, generic))
    else:
        regime = (UNKNOWN, '')
    return {'work_days': (days_label, day_quote), 'shift': (shift_label, _quote(text, shift) if shift else ''),
            'labor_regime': regime, 'contract_type': _contract_type(text),
            'work_mode': (UNKNOWN, _quote(text, presence) if presence else '')}
