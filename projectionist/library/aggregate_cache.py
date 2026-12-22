"""Remembered answers for the Library page's filter lists (genres, decades, languages).

Counting genres reads every title, which is slow while background tasks are busy, and
the answer only changes when the library does. An answer is reused while the title count
and newest title are unchanged. After ``REFRESH_AFTER_S`` it is still served at once and
refreshed behind the request, which picks up edited genres.
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from typing import Any, Dict, Tuple

from projectionist.library.query import LibraryFilters, aggregate_library

logger = logging.getLogger(__name__)

REFRESH_AFTER_S = 300.0
_MAX_ENTRIES = 128

_LOCK = threading.Lock()
_CACHE: Dict[Tuple[str, ...], Tuple[Any, float, Dict[str, Any]]] = {}
_REFRESHING: set[Tuple[str, ...]] = set()


def reset_for_tests() -> None:
    with _LOCK:
        _CACHE.clear()
        _REFRESHING.clear()


def _library_token(db: Any) -> Tuple[int, int]:
    with db.connect() as conn:
        row = conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM library_items").fetchone()
    return int(row[0]), int(row[1])


def _compute(key: Tuple[str, ...], token: Any, db: Any, group_by: str, filters: LibraryFilters, top: int) -> Dict[str, Any]:
    payload = aggregate_library(db, group_by, filters, top_examples=top)  # type: ignore[arg-type]
    with _LOCK:
        if key not in _CACHE and len(_CACHE) >= _MAX_ENTRIES:
            _CACHE.pop(min(_CACHE, key=lambda k: _CACHE[k][1]))
        _CACHE[key] = (token, time.monotonic(), payload)
    return payload


def cached_aggregate(db: Any, group_by: str, filters: LibraryFilters, *, top_examples: int = 3) -> Dict[str, Any]:
    """``aggregate_library`` with a cache. The caller owns the returned copy."""
    key = (str(getattr(db, "path", "") or id(db)), group_by, repr(filters), str(top_examples))
    token = _library_token(db)
    with _LOCK:
        hit = _CACHE.get(key)
    if hit is None or hit[0] != token:
        return copy.deepcopy(_compute(key, token, db, group_by, filters, top_examples))
    if time.monotonic() - hit[1] > REFRESH_AFTER_S:
        with _LOCK:
            start = key not in _REFRESHING
            _REFRESHING.add(key)
        if start:

            def _refresh() -> None:
                try:
                    _compute(key, token, db, group_by, filters, top_examples)
                except Exception:  # noqa: BLE001 - the older answer keeps being served
                    logger.debug("library filter list refresh failed", exc_info=True)
                finally:
                    with _LOCK:
                        _REFRESHING.discard(key)

            threading.Thread(target=_refresh, name="library-filter-lists", daemon=True).start()
    return copy.deepcopy(hit[2])
