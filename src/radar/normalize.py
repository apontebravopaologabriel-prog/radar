from __future__ import annotations

import hashlib
import re
import unicodedata

from radar.domain.models import RawJob

_SPACE_RE = re.compile(r"\s+")
_COMBINING_RE = re.compile(r"[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]+")


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    if not value.isascii():
        value = _COMBINING_RE.sub("", unicodedata.normalize("NFKD", value))
    return _SPACE_RE.sub(" ", value.lower()).strip()


def normalize_company_key(value: str | None) -> str:
    """Normalize company name stripping common Peruvian legal entity suffixes for deduplication."""
    norm = normalize_text(value)
    if not norm:
        return ""
    norm = re.sub(r"[.,]+", " ", norm)
    norm = re.sub(r"\b(?:s\s*a\s*c|s\s*a\s*a|s\s*r\s*l|e\s*i\s*r\s*l|s\s*a|ltda)\b", " ", norm)
    return re.sub(r"\s+", " ", norm).strip()


def clean_description(value: str | None) -> str:
    text = value or ""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fingerprint(job: RawJob) -> str:
    company = normalize_text(job.company)
    title = normalize_text(job.title)
    location = normalize_text(job.location)
    payload = f"{company}|{title}|{location}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def content_hash(job: RawJob) -> str:
    payload = "|".join((normalize_text(job.title), clean_description(job.description)))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
