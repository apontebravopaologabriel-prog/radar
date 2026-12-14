"""Evidence of an extra worksite; does not change the map location."""

import re

from radar.geolocation import infer_location, mentioned_lima_districts

TRANSFER = re.compile(r"\b(?:trasladarse|movilizarse|desplazarse)\s+a\s+|\brotaci[oó]n\s+entre\s+(?:las\s+)?(?:sedes|tiendas)\s+(?:de\s+)?", re.IGNORECASE)
ON_SITE_DAYS = re.compile(r"\b(?:[1-7]|un|uno|dos|tres|cuatro|cinco|seis|siete)\s+d[ií]as?\s+(?:presenciales?\s+)?en\s+", re.IGNORECASE)
END_OF_SITE = re.compile(r"[.;•\n]|\b(?:funciones|requisitos|beneficios|horario|sueldo|salario)\s*[: ]", re.IGNORECASE)
NOT_WORK_SITE = re.compile(r"\b(?:aledañ\w*|residir|vivir|puntos? de recojo|movilidad desde|a elegir|sede actual|a partir del pr[oó]ximo|capacitaci[oó]n|inducci[oó]n|entrevista)\b", re.IGNORECASE)
WORK_LOCATION = re.compile(r"\b(?:laborar|trabajar|sede\s+principal)\s+en\s+", re.IGNORECASE)


def additional_worksite(description: str | None, location: str | None) -> str | None:
    """Quote an explicit transfer or on-site cadence tied to a second recognized Lima/Callao place."""
    text = " ".join((description or "").split())
    primary = infer_location(location)
    primary_names = {primary.label} if primary and primary.precision == "district" else set()
    for pattern in (TRANSFER, ON_SITE_DAYS):
        for match in pattern.finditer(text):
            context = re.split(r"[.;•]", text[max(0, match.start() - 120):match.start()])[-1]
            destination = END_OF_SITE.split(text[match.end():match.end() + 115], maxsplit=1)[0].strip()
            if (NOT_WORK_SITE.search(context + destination) or re.search(r"\b(?:no\s+(?:es necesario\s+)?|sin\s+necesidad\s+de\s+)$", context, re.IGNORECASE)
                    or re.search(r"\b(?:o|seg[uú]n disponibilidad)\b", destination, re.IGNORECASE)):
                continue
            target = mentioned_lima_districts(destination)
            work_match = list(WORK_LOCATION.finditer(context))
            origin = primary_names | (mentioned_lima_districts(context[work_match[-1].end():]) if work_match else set())
            if (target - origin and origin) or (pattern is TRANSFER and len(target) > 1):
                if work_match:
                    return f"{context[work_match[-1].start():].strip()} {match[0]}{destination}"
                return f"{match[0]}{destination}"
    return None
