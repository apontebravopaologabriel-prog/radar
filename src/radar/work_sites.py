"""Evidence of additional work locations; does not change the map location."""

import re

from radar.geolocation import infer_location, mentioned_district_spans
from radar.normalize import normalize_text

TRIGGER = re.compile(
    r"\b(?:trasladarse|movilizarse|desplazarse|desplazamientos?|acudir|asistir|visitar|visitas?|rotar|rotacion|volante)\b"
)
CADENCE = re.compile(
    r"\b(?:[1-7]|un|uno|una|dos|tres|cuatro|cinco|seis|siete)(?:\s*(?:a|-|–)\s*[1-7])?\s+(?:veces|vez|dias?)\b"
    r"|\bquincenalmente\b|\bmensualmente\b"
)
WORK_BEFORE = re.compile(
    r"\b(?:trabajar|laborar|presencial\w*|asistir|acudir|visitar|trasladarse|movilizarse|desplazarse|desplazamientos?|rotar|rotacion|volante|sede principal|sedes disponibles|lugar de trabajo|ubicacion\w*|base|entre sedes)\b"
)
WORK_CONTEXT = re.compile(
    r"\b(?:trabajar|laborar|presencial\w*|asistir|acudir|visitar|visitas?|traslad\w*|moviliz\w*|desplaz\w*|rotar|rotacion|volante|sede\w*|oficina\w*|almacen|planta|tienda\w*|base|modalidad|asistencia|lugar de trabajo|ubicacion\w*)\b"
)
EXCLUDED_ROLE = re.compile(
    r"\b(?:residir|vivir|residencia|aledan\w*|zonas cercanas|cerca de|limite con|referencia|punto de recojo|movilidad desde)\b"
)
PICKUP = re.compile(r"\b(?:movilidad (?:de acercamiento|desde)|punto de recojo|ruta de recojo|bus de acercamiento)\b")
FUTURE = re.compile(r"\b(?:proyeccion|a partir del proximo|proximo ano|en el futuro)\b")
SALARY_QUESTION = re.compile(r"\b(?:expectativa|pretension\w*|cuantos esperas)\b")
TRAINING = re.compile(r"\b(?:capacitacion|induccion|entrenamiento)\b")
REPORT_SCOPE = re.compile(r"\b(?:reportes?|informes?)\b[^.;•*]{0,45}\bsedes\b|\bde todas las sedes\b")
NEGATED_TRIGGER = re.compile(r"\b(?:no es necesario|no se requiere|sin necesidad de)\b[^.;•*]{0,35}$")
STRONG_TRIGGER = re.compile(r"\b(?:trasladarse|movilizarse|desplazarse|desplazamientos?|visitar|visitas?|rotar|rotacion|volante)\b")
EXPLICIT_LOCATION = re.compile(
    r"\b(?:lugar de trabajo|ubicacion|sede(?: principal| de trabajo)?|trabajar(?: presencial\w*)? en|laborar(?: presencial\w*)? en|presencial\w* en|planta|almacen|oficina\w*)\b"
)


def _segments(text: str) -> list[str]:
    segments, start = [], 0
    for index, char in enumerate(text):
        if char not in '.;•*':
            continue
        if char == '.':
            before = text[max(0, index - 12):index]
            if re.search(r"\b[a-z]{1,2}$", before, re.IGNORECASE) or re.match(r"\s*m\b", text[index + 1:index + 4], re.IGNORECASE):
                continue
        segments.append(text[start:index].strip())
        start = index + 1
    segments.append(text[start:].strip())
    return [segment for segment in segments if segment]


def _active_spans(norm: str, spans: list[tuple[int, int, str]], *, is_title: bool = False):
    active = []
    inherited = False
    previous_end = 0
    for start, end, label in spans:
        before = norm[previous_end:start]
        after = norm[end:end + 45]
        excluded = bool(EXCLUDED_ROLE.search(before))
        connector = bool(inherited and (len(before.strip()) <= 25 or re.search(r"(?:,|\by\b|\bo\b|/|entre)", before)))
        assignment = bool(re.search(r"\b(?:segun asignacion|de acuerdo a (?:necesidad|asignacion))\b", norm))
        is_active = not excluded and bool(
            is_title or assignment or TRIGGER.search(before) or CADENCE.search(before) or CADENCE.search(after) or WORK_CONTEXT.search(before) or connector
        )
        if is_active:
            active.append((start, end, label))
            inherited = True
        else:
            inherited = False
        previous_end = end
    return active


def _quote(segment: str, anchor: int, spans) -> str:
    start = max(0, min(anchor, spans[0][0] - 55))
    end = min(len(segment), max(anchor, spans[-1][1] + 75))
    if start and not segment[start - 1].isspace() and not segment[start].isspace():
        nxt = next((i for i in range(start, len(segment)) if segment[i].isspace()), len(segment))
        start = nxt + 1 if nxt < len(segment) else start
    if end < len(segment) and not segment[end - 1].isspace() and not segment[end].isspace():
        prev = segment.rfind(" ", start, end)
        if prev > start:
            end = prev
    quote = re.sub(r"(?i)\b([ap]):m:", r"\1. m.", segment[start:end].strip(" -:"))
    return ("…" if start else "") + quote + ("…" if end < len(segment) else "")


def _is_alternative(norm: str, spans) -> bool:
    connectors = " ".join(norm[spans[i][1]:spans[i + 1][0]] for i in range(len(spans) - 1))
    assignment = bool(re.search(r"\bseg(?:un)? (?:asignacion|disponibilidad|necesidad|requerimiento|operacion)\b|\bde acuerdo a (?:necesidad|asignacion)\b", norm))
    slash = "/" in connectors and bool(re.search(r"\b(?:sedes|base|lugar de trabajo)\b", norm))
    return bool(re.search(r"\bo\b", connectors) or assignment or slash)


def _result(segment: str, norm: str, spans, anchor: int, *, primary: set[str]) -> str | None:
    labels = {label for _, _, label in spans}
    if not labels:
        return None
    if labels <= primary:
        return None
    quote = _quote(segment, anchor, spans)
    return f"Sedes alternativas: {quote}" if _is_alternative(norm, spans) else quote


def additional_worksite(description: str | None, location: str | None = None, title: str | None = None) -> str | None:
    """Quote explicit evidence of another worksite, visits/rotation, or alternative sites."""
    text = " ".join((description or "").split())
    primary_point = infer_location(location)
    primary = {primary_point.label} if primary_point and primary_point.precision == "district" else set()

    segments = ([(title.strip(), True)] if title and title.strip() else []) + [(segment, False) for segment in _segments(text)]
    if title and title.strip() and segments:
        # Some listings split alternatives across the title and the final description segment.
        segments.append((f"{segments[-1][0]} {title.strip()}", False))
    for segment, is_title in segments:
        norm = normalize_text(segment)
        spans = mentioned_district_spans(segment)
        if not spans:
            continue
        if SALARY_QUESTION.search(norm) or FUTURE.search(norm):
            continue
        if PICKUP.search(norm) and not re.search(r"\b(?:trabajar|laborar)\b[^.;•*]{0,80}\b(?:y|o)\b", norm):
            continue
        if REPORT_SCOPE.search(norm) and not TRIGGER.search(norm):
            continue

        active = _active_spans(norm, spans, is_title=is_title)
        if not active:
            continue

        # 1) Explicit movement, visits or rotation.
        for trigger in TRIGGER.finditer(norm):
            if NEGATED_TRIGGER.search(norm[:trigger.start()]):
                continue
            word = trigger.group()
            if word in {"asistir", "acudir"} and not re.search(r"\b(?:a|en)\b", norm[trigger.end():trigger.end() + 25]):
                continue
            if word in {"asistir", "acudir"} and not (STRONG_TRIGGER.search(norm[:trigger.start()]) or WORK_BEFORE.search(norm[:trigger.start()]) or CADENCE.search(norm) or re.search(r"\b(?:sede|oficina|almacen|planta)\b", norm)):
                continue
            if re.search(r"\b(?:gestionar|responsable de|encargado de)\b[^.;•*]{0,45}$", norm[:trigger.start()]) and word not in {"visitar", "visitas"}:
                continue
            candidates = [span for span in active if trigger.start() <= span[0] <= trigger.end() + 90]
            result = _result(segment, norm, candidates, trigger.start(), primary=primary)
            if result:
                return result

        # 2) Attendance cadence, in either order: place + frequency or frequency + place.
        for cadence in CADENCE.finditer(norm):
            if re.search(r"\b(?:descanso|libre|off)\b[^.;•*]{0,30}$", norm[:cadence.start()]):
                continue
            if not WORK_CONTEXT.search(norm) and not is_title:
                continue
            candidates = active
            labels = {label for _, _, label in candidates}
            if len(candidates) == 1 and TRAINING.search(norm[candidates[0][1]:candidates[0][1] + 50]):
                continue
            has_attendance = bool(re.search(r"\b(?:trabajar|laborar|asistir|acudir|presencial\w*|oficina\w*|sede\w*|modalidad|asistencia)\b", norm))
            if len(labels) < 2 and labels and labels <= primary:
                continue
            if len(labels) == 1 and primary and labels == primary:
                continue
            if len(labels) == 1 and not primary and not has_attendance:
                continue
            result = _result(segment, norm, candidates, cadence.start(), primary=primary)
            if result:
                return result

        # 3) Two work locations in one clause, including alternatives.
        labels = {label for _, _, label in active}
        if len(labels) >= 2:
            first_start = active[0][0]
            before_first = norm[:first_start]
            explicit_work = bool(WORK_BEFORE.search(before_first) or WORK_CONTEXT.search(before_first) or is_title or re.search(r"\bde acuerdo a (?:necesidad|asignacion)\b|\bsegun (?:asignacion|disponibilidad|necesidad|requerimiento|operacion)\b", norm))
            connectors = [norm[active[i][1]:active[i + 1][0]] for i in range(len(active) - 1)]
            list_connector = any(re.search(r"(?:,|\by\b|\bo\b)", connector) for connector in connectors)
            slash_connector = any("/" in connector for connector in connectors) and bool(re.search(r"\b(?:sedes|base|lugar de trabajo|asignacion)\b", norm))
            between_sites = bool(re.search(r"\b(?:entre sedes|ambas sedes|dos sedes|otra sede|otros almacenes)\b", norm))
            repeated_sede, previous_end = 0, 0
            for span in active:
                if re.search(r"\bsede\b", norm[previous_end:span[0]]):
                    repeated_sede += 1
                previous_end = span[1]
            repeated_sede = repeated_sede >= 2
            comma_only = bool(connectors) and all("," in connector and not re.search(r"\b(?:y|o)\b", connector) for connector in connectors)
            if (not comma_only or between_sites or repeated_sede or re.search(r"\bsedes\b", norm)) and explicit_work and (list_connector or slash_connector or between_sites or repeated_sede):
                result = _result(segment, norm, active, first_start, primary=primary)
                if result:
                    return result

        # 4) The portal district differs from the explicit work location in the posting.
        if primary and not is_title:
            for match in EXPLICIT_LOCATION.finditer(norm):
                for span in active:
                    if not (match.start() <= span[0] <= match.end() + 55) or span[2] in primary:
                        continue
                    primary_before = [other for other in spans if other[2] in primary and other[1] <= span[0] and span[0] - other[1] <= 45]
                    primary_after = [other for other in spans if other[2] in primary and span[1] <= other[0] <= span[1] + 40]
                    callao_districts = {label.casefold() for label in primary if label.casefold() in {"bellavista", "callao", "carmen de la legua reynoso", "la perla", "la punta", "mi perú", "ventanilla"}}
                    if primary_before or primary_after or (span[2] == "Callao" and callao_districts):
                        continue
                    return f"Ubicación distinta en el aviso: {_quote(segment, match.start(), [span])}"
    return None
