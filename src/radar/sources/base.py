from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from radar.domain.models import RawJob

_QUERY_WORD_LIMITS = (4, 3, 2)
_QUERY_STOPWORDS = frozenset({"de", "del", "la", "el", "los", "las", "y", "e", "en", "para", "con", "a", "al", "por"})


def query_variants(query: str, sizes: tuple[int, ...] = _QUERY_WORD_LIMITS) -> list[str]:
    """Full phrase first, then shorter prefixes with at least two content words."""
    words = query.split()
    variants = [query]
    for size in sizes:
        if size >= len(words):
            continue
        head = words[:size]
        while head and head[-1].lower() in _QUERY_STOPWORDS:
            head.pop()
        if len([w for w in head if w.lower() not in _QUERY_STOPWORDS]) < 2:
            continue
        candidate = " ".join(head)
        if candidate.lower() not in {v.lower() for v in variants}:
            variants.append(candidate)
    return variants


class JobSource(Protocol):
    name: str

    def search(
        self,
        query: str,
        location: str | None = None,
        limit: int = 25,
        hours_old: int | None = None,
        offset: int = 0,
    ) -> Iterable[RawJob]: ...
