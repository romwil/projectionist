"""Tell Plex where an engine play is, so Plex keeps the resume point and marks it watched.

The Plex path reports through its universal-transcode session (``report_progress``).
An engine play has no Plex session, so it sends the same ``/:/timeline`` calls on its
own, with the member's Plex token. Plex then records the offset and marks the item
watched at its usual threshold, exactly as for a Plex client playing the file directly.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Optional

from projectionist.circuit_breaker import CircuitOpenError, host_circuits
from projectionist.library.playback import (
    FetchFn,
    PlaybackError,
    _timeline_state,
    fetch_plex_bytes,
    plex_identity_headers,
    plex_timeline_url,
    should_send_progress,
)

logger = logging.getLogger(__name__)
_REPORT_LOCK = threading.Lock()
_PLEX_TIMELINE_TIMEOUT_S = 3


def report_engine_progress_to_plex(
    session: Any,
    *,
    db: Any,
    settings: Any,
    state: str,
    time_ms: int,
    duration_ms: int,
    now: Optional[float] = None,
    fetch: Optional[FetchFn] = None,
) -> bool:
    """Send one Plex timeline for an engine session. Returns whether a call went out.

    Playing reports are throttled like the Plex path; pause and stop always go out.
    A session that fell back to a Plex transcode reports through that session instead.
    """
    if getattr(session, "library_fallback", False):
        return False
    rating_key = str(getattr(session, "rating_key", "") or "").strip()
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    if not rating_key or not plex_url:
        return False
    mapped = _timeline_state(state)
    stamp = time.time() if now is None else float(now)

    url = plex_timeline_url(
        plex_url,
        rating_key,
        state=mapped,
        time_ms=max(0, int(time_ms or 0)),
        duration_ms=max(0, int(duration_ms or 0)),
    )
    if fetch is None:
        try:
            host_circuits.before_request(url)
        except CircuitOpenError:
            return False

    with _REPORT_LOCK:
        if mapped not in {"stopped", "paused"} and not should_send_progress(
            getattr(session, "plex_reported_at", 0.0), stamp
        ):
            return False
        session.plex_reported_at = stamp

    from projectionist.library.watch_state import resolve_plex_watch_token

    token = str(
        resolve_plex_watch_token(db, settings, user_id=str(getattr(session, "user_id", "") or "") or None).get("token")
        or ""
    ).strip()
    if not token:
        return False
    try:
        (fetch or fetch_plex_bytes)(url, headers=plex_identity_headers(token), timeout=_PLEX_TIMELINE_TIMEOUT_S)
    except PlaybackError:
        logger.debug("Plex timeline for engine session failed for %s", rating_key, exc_info=True)
        return False
    return True
