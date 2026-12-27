"""Explain personal trade-offs without changing the evidence-based CV score."""

from __future__ import annotations

import re

from radar.company_registry import company_key, company_records
from radar.cv import store
from radar.geolocation import infer_job_location, infer_location
from radar.markets import search_profile
from radar.normalize import normalize_text
from radar.preferences import Priorities, selected_market
from radar.requirements import optional
from radar.salary import monthly_pen
from radar.work_conditions import advertises_mype, work_conditions

_TEMP_TITLE = re.compile(r'\b(?:temporal|temp|por proyecto|obra determinada|servicio especifico|reemplazo|suplencia|campana)\b')
_LICENSE = re.compile(r'\b(?:licencia\s+de\s+conducir|brevete|licencia\s+a\s*[-]?\s*[i123])\b')
_HOURS = re.compile(r'(?<!\d)(\d{1,2})(?::[0-5]\d)?\s*(am|pm)?\s*(?:a|-|–)\s*'
                    r'(\d{1,2})(?::([0-5]\d))?\s*(am|pm)?(?!\d)')


def temporary(title: str, contract: str) -> bool:
    return contract == 'Temporal / Obra / Suplencia' or bool(_TEMP_TITLE.search(normalize_text(title)))


def _requires_license(text: str) -> bool:
    for part in re.split(r'[\n;]+|(?<=[.!?])\s+', text):
        line = normalize_text(part)
        if _LICENSE.search(line) and not optional(line) and not re.search(
            r'\b(?:opcional|no obligatori[ao]|no (?:se )?(?:requiere|necesita|exige)|sin licencia)\b', line
        ):
            return True
    return False


def shortlist_hours(text: str, work_days: str, prefs: Priorities) -> bool | None:
    """False means an explicit conflict; None means insufficient evidence."""
    if work_days not in {'Lunes a viernes', 'Incluye sábado'}:
        return None
    text = re.sub(r'(?<![a-z])([ap])\.?\s*m\.?', r'\1m', normalize_text(text))
    text = re.sub(r'(?<=\d):\s*(\d)\s*(\d)', r':\1\2', text)
    text = re.sub(r'(?<!\d)(\d) (\d):(?=\d\d)', r'\1\2:', text)
    text = re.sub(r'(?<=m)\s+(?=\d{1,2}:\d{2}\s*[ap]m)', ' a ', text)
    weekday, _, saturday = text.partition('sabado')
    blocks = [(weekday, prefs.weekday_end)]
    if work_days == 'Incluye sábado':
        if re.search(r'lunes\s+(?:a|[-–])\s*$', weekday):
            weekday, _, saturday = saturday.partition('sabado')
            blocks = [(weekday, prefs.weekday_end)]
            if not saturday and len(_HOURS.findall(weekday)) == 1:
                saturday = weekday
        blocks.append((saturday, prefs.saturday_end))
    confirmed = True
    for block, cutoff in blocks:
        if not cutoff:
            continue
        ranges = _HOURS.findall(block)
        if not ranges:
            confirmed = False
        for start, start_period, end, minute, period in ranges:
            if (not 1 <= int(start) <= (12 if start_period else 23)
                    or not 1 <= int(end) <= (12 if period else 23) or (not period and int(end) < 12)):
                confirmed = False
                continue
            opening = int(start) % 12 + 12 * (start_period == 'pm') if start_period else int(start)
            hour = int(end) % 12 + 12 * (period == 'pm') if period else int(end)
            if hour <= opening and not (period and start_period):
                confirmed = False
            elif hour <= opening or f'{hour:02}:{minute or "00"}' > cutoff:
                return False
    return True if confirmed else None


class Evaluator:
    """Load the profile, origin and registry once per batch."""

    def __init__(self, account: dict, market_id: str | None = None, min_salary: float | None = None):
        self.filters = search_profile(market_id or selected_market())['preferences']
        criteria = dict(self.filters.get('priority', {}))
        if min_salary is not None:
            criteria['min_salary'] = min_salary
        self.priority = Priorities.model_validate(criteria)
        self.cv = store.load_profile() or {}
        self.registry = company_records()
        self.origin = infer_location(self.cv.get('home_district') or next(iter(account.get('locations') or []), None))

    def _check_profile(self, job, issues, verify):
        title = job.get('title') or ''
        for key, field, label in [('work_modes', 'work_mode', 'Modalidad'), ('seniority', 'seniority', 'Nivel'),
                                  ('areas', 'primary_area', 'Área')]:
            value = job.get(field)
            if key == 'seniority':
                value = {'trainee': 'intern', 'senior_or_lead': 'senior'}.get(value, value)
            if self.filters.get(key) and value not in self.filters[key]:
                if value in (None, '', 'unknown'):
                    verify.append(f'{label} sin confirmar')
                else:
                    issues.append(f'{label} fuera del perfil')
        for key, value, label in [('roles', title, 'Puesto'), ('locations', job.get('location'), 'Ubicación')]:
            if self.filters.get(key) and not any(normalize_text(x) in normalize_text(value or '') for x in self.filters[key]):
                (issues if value else verify).append(f'{label} fuera del perfil' if value else f'{label} sin confirmar')
        if any(normalize_text(x) in normalize_text(title) for x in self.filters.get('excluded_titles', [])):
            issues.append('Título excluido en tu perfil')

    def _distance(self, job, issues, verify):
        if job.get('work_mode') == 'remote':
            return None
        km = None
        if self.origin and self.origin.precision == 'district':
            point = infer_job_location(job.get('location'), job.get('title') or '', job.get('description') or '')
            if point and point.precision == 'district':
                km = store.distance_km(self.origin, point)
        limit = self.priority.max_km
        if limit is not None:
            if km is None:
                verify.append('Distancia sin confirmar')
            elif km > limit:
                issues.append(f'Fuera de tu radio de {limit:g} km')
        return km

    def _check_conditions(self, job, conditions, issues, verify):
        prefs = self.priority
        title = job.get('title') or ''
        text = job.get('description') or ''
        regime = conditions['labor_regime'][0]
        contract = conditions['contract_type'][0]
        days, schedule = conditions['work_days']
        if prefs.regime != 'any':
            registered = self.registry.get(company_key(job.get('company')), {}).get('remype')
            if registered or regime == 'MYPE/REMYPE explícito' or advertises_mype(text, regime == 'Por confirmar'):
                issues.append('Empresa en REMYPE' if registered else 'MYPE/REMYPE')
            elif regime not in {'Régimen General explícito', 'Honorarios explícitos'}:
                verify.append('Régimen sin confirmar')
            elif prefs.regime == 'general' and regime != 'Régimen General explícito':
                issues.append('No es régimen general')
        if prefs.avoid_license and _requires_license(f'{title}\n{text}'):
            issues.append('Pide licencia de conducir')
        if prefs.avoid_temporary and temporary(f"{title} {job.get('employment_type') or ''}", contract):
            issues.append('Contrato temporal')
        if prefs.schedule == 'weekdays' and days != 'Lunes a viernes':
            if days in {'No indicado', 'Por confirmar', 'Fin de semana opcional'}:
                verify.append('Días sin confirmar')
            else:
                issues.append(days)
        if prefs.schedule == 'daytime':
            hours = shortlist_hours(schedule or job.get('schedule_text') or '', days, prefs)
            shift = normalize_text(f'{title} {text}')
            if (conditions['shift'][0] == 'Rotativo' or hours is False
                    or days in {'Incluye domingo o fin de semana', 'Sábado alterno o rotativo'}
                    or re.search(r'\b(?:turnos?|horarios?|jornadas?)\s+(?:de )?(?:noche|nocturn\w*|madrugada|tarde)\b'
                                 r'|\bdescansos? rotativos?\b', shift)):
                issues.append('Jornada fuera de tu horario')
            elif hours is None:
                verify.append('Horario solicitado no acreditado')

    def _salary(self, job, regime, issues, verify, flags):
        prefs = self.priority
        salary = monthly_pen(job)
        percent = {'MYPE/REMYPE explícito': prefs.mype_percent, 'Honorarios explícitos': prefs.fees_percent}.get(regime, 100)
        adjusted = round(salary * percent / 100, 2) if salary is not None else None
        if salary is None:
            missing = job.get('salary_min') is None and job.get('salary_max') is None
            (verify if prefs.min_salary else flags).append('Sin sueldo publicado' if missing else 'Sin mínimo mensual PEN comparable')
        else:
            if percent != 100:
                flags.append(f'Estimación personal al {percent}%: S/ {adjusted:,.0f}')
            if prefs.min_salary and adjusted < prefs.min_salary:
                ceiling = job.get('salary_max')
                if ceiling is not None and ceiling * percent / 100 >= prefs.min_salary:
                    verify.append('La banda cruza tu mínimo; confirmar sueldo')
                else:
                    issues.append(f'Bajo tu mínimo de S/ {prefs.min_salary:,.0f}')
        return adjusted, percent

    def evaluate(self, job: dict) -> dict:
        conditions = work_conditions(job.get('description') or job.get('schedule_text') or '')
        regime = conditions['labor_regime'][0]
        issues: list[str] = []
        verify: list[str] = []
        flags: list[str] = []
        self._check_profile(job, issues, verify)
        km = self._distance(job, issues, verify)
        self._check_conditions(job, conditions, issues, verify)
        adjusted, percent = self._salary(job, regime, issues, verify, flags)
        score = job.get('score')
        if issues or (score is not None and score < 55):
            tier = 'C'
        elif verify or score is None or score < 65 or (adjusted is not None and percent < 100):
            tier = 'B'
        else:
            tier = 'A'
        return {'labor_regime': regime, 'work_days': conditions['work_days'][0], 'contract_type': conditions['contract_type'][0],
                'distance_km': round(km, 1) if km is not None else None, 'effective_salary': adjusted,
                'priority_tier': tier, 'priority_flags': issues + verify + flags,
                'preference_status': 'conflict' if issues else 'verify' if verify else 'compatible',
                'conflicts': issues, 'unconfirmed': verify}
