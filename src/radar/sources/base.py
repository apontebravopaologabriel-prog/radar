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


def http_status(exc: Exception) -> int | None:
    return (getattr(exc, 'status_code', None) or getattr(getattr(exc, 'response', None), 'status_code', None)
            or getattr(exc, 'code', None))


def fetch_details(items, fetch):
    """Bound in-flight requests; do not queue the rest of a batch after a restriction."""
    from concurrent.futures import ThreadPoolExecutor

    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(items), 4):
            results.extend(pool.map(fetch, items[start:start + 4]))
    return results


class SearchBatch(list[RawJob]):
    """Search evidence carried back by the isolated downloader; no database access."""

    def __init__(self, jobs=(), *, stop: str | None = None, pages: int | None = None, deferred: bool = False):
        super().__init__(jobs)
        self.stop = stop
        self.pages = pages
        self.deferred = deferred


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
