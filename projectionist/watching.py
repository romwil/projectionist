"""Is anyone watching? The one place that answers it (ENG-018).

Heavy background work steps aside for playback, so every task, the library sync
and Admin → Health ask here. Don't build a second check from the parts below:
each one alone misses somebody. ``tests/test_watching.py`` fails if new code does.

What counts:

- Native Play films, whichever way they are played;
- plays on the older engine path, and an ffmpeg a play is waiting for;
- plays through Plex, started here or in any Plex app on any device;
- antenna channels.

A film paused for ``PAUSED_AFTER_S`` no longer counts. Browsing and chat are not
watching. When Plex is set up but doesn't answer, we assume someone is watching.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)

# A player that has not asked for anything in this long is gone.
SEEN_WITHIN_S = 120.0
PAUSED_AFTER_S = 600.0
# The gap between two episodes is not the end of the evening.
QUIET_AFTER_S = 300.0
_PLEX_LISTS_WITHIN_S = 60.0
_FRESH_S = 10.0
_REFRESH_S = 30.0

_LOCK = threading.Lock()
_paused_since: Dict[str, float] = {}
_last: Optional[tuple[float, "Watching"]] = None
_last_watched_at = 0.0
_refreshing = False


@dataclass(frozen=True)
class Watching:
    """Plays under way now. ``plex`` is None when Plex is set up but didn't answer."""

    here: int = 0
    plex: Optional[int] = 0
    antenna: int = 0
    converting: bool = False
    plex_set_up: bool = True

    @property
    def anyone(self) -> bool:
        return self.plex is None or self.converting or (self.here + self.plex + self.antenna) > 0


def who_is_watching(settings: Any, *, now: Optional[float] = None) -> Watching:
    """Ask every source now. Plex is asked over the network, so not on the event loop."""
    moment = time.time() if now is None else float(now)
    seen: set[str] = set()
    plex = _plex_plays(settings, moment, seen)
    # Plex's list has the plays we started through it, so ours count only until it does.
    ours = _count(lambda: _native_plays(moment, seen, through_plex=not plex))
    ours += _count(lambda: _engine_plays(moment))
    if not plex:
        ours += _count(lambda: _library_plays(moment, plex_answered=plex is not None and _plex_is_set_up(settings)))
    with _LOCK:
        for key in [key for key in _paused_since if key not in seen]:
            # No answer from Plex says nothing about the films it had paused.
            if plex is not None or not key.startswith("plex:"):
                _paused_since.pop(key, None)
    from projectionist.engine.media_slot import is_play_active

    return Watching(
        here=ours,
        plex=plex,
        antenna=_count(_antenna_plays),
        converting=is_play_active(),
        plex_set_up=_plex_is_set_up(settings),
    )


def anyone_watching(settings: Any) -> bool:
    """True when someone is watching now, or when Plex can't tell us."""
    return _sample(settings).anyone


def hold_heavy_work(settings: Any, *, wait: bool = False) -> bool:
    """True while heavy work should stand aside: someone is watching, or was a moment ago.

    Without ``wait`` this never blocks: it answers from the last look and starts
    a new one in the background when that is old. Safe to call between small steps.
    """
    now = time.time()
    with _LOCK:
        last = _last
    if last is None or now - last[0] > (_FRESH_S if wait else _REFRESH_S):
        if wait or last is None and not _on_event_loop():
            _sample(settings)
        else:
            _refresh_later(settings)
    with _LOCK:
        last = _last
        watched_at = _last_watched_at
    if last is None:
        return True
    return last[1].anyone or time.time() - watched_at < QUIET_AFTER_S


def reset_watching() -> None:
    """Tests start from a house where nobody has watched anything."""
    global _last, _last_watched_at, _refreshing
    with _LOCK:
        _paused_since.clear()
        _last = None
        _last_watched_at = 0.0
        _refreshing = False


def _on_event_loop() -> bool:
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _sample(settings: Any) -> Watching:
    global _last, _last_watched_at
    found = who_is_watching(settings)
    with _LOCK:
        _last = (time.time(), found)
        if found.anyone:
            _last_watched_at = _last[0]
    return found


def _refresh_later(settings: Any) -> None:
    global _refreshing
    with _LOCK:
        if _refreshing:
            return
        _refreshing = True

    def work() -> None:
        global _refreshing
        try:
            _sample(settings)
        finally:
            with _LOCK:
                _refreshing = False

    threading.Thread(target=work, name="projectionist-watching", daemon=True).start()


def _still_playing(key: str, paused: bool, now: float, seen: set[str]) -> bool:
    seen.add(key)
    with _LOCK:
        if not paused:
            _paused_since.pop(key, None)
            return True
        return now - _paused_since.setdefault(key, now) < PAUSED_AFTER_S


def _count(source: Callable[[], int]) -> int:
    try:
        return source()
    except Exception:  # noqa: BLE001 - when in doubt, someone is watching
        logger.warning("watching check: one source failed", exc_info=True)
        return 1


def _native_plays(now: float, seen: set[str], *, through_plex: bool) -> int:
    from projectionist.playback.routes import open_native_sessions

    count = 0
    for session in open_native_sessions():
        step = session.step
        if step is not None and step.kind == "plex" and not through_plex:
            continue
        if now - float(session.last_seen_at or 0.0) > SEEN_WITHIN_S:
            continue
        count += _still_playing(f"native:{session.id}", session.state == "paused", now, seen)
    return count


def _engine_plays(now: float) -> int:
    from projectionist.engine.session import active_engine_sessions

    return len(active_engine_sessions(now=now, window_s=SEEN_WITHIN_S))


def _library_plays(now: float, *, plex_answered: bool) -> int:
    """Our record of a play through Plex outlives a closed tab, so Plex's answer wins once it has had time to list it."""
    from projectionist.library.playback import active_library_sessions

    sessions = active_library_sessions()
    if plex_answered:
        sessions = [row for row in sessions if now - row.created_at < _PLEX_LISTS_WITHIN_S]
    return len(sessions)


def _antenna_plays() -> int:
    from projectionist.live_ota.hub import peek_hub

    hub = peek_hub()
    return sum(hub.watching_counts().values()) if hub is not None else 0


def _plex_is_set_up(settings: Any) -> bool:
    return bool(
        str(getattr(settings, "plex_url", "") or "").strip() and str(getattr(settings, "plex_token", "") or "").strip()
    )


def _plex_plays(settings: Any, now: float, seen: set[str]) -> Optional[int]:
    """Plays in Plex's own list, 0 when Plex isn't set up, None when it doesn't answer."""
    if not _plex_is_set_up(settings):
        return 0
    plex_url, token = str(settings.plex_url).strip(), str(settings.plex_token).strip()
    from projectionist.circuit_breaker import is_host_circuit_open
    from projectionist.connectors.plex import PlexClient

    if is_host_circuit_open(plex_url):
        return None
    try:
        sessions = PlexClient(plex_url, token, timeout=5).active_sessions()
    except Exception:  # noqa: BLE001
        logger.debug("watching check: Plex sessions unavailable", exc_info=True)
        return None
    return sum(
        _still_playing(
            f"plex:{row.session_key or (row.source_user_key + ':' + row.rating_key)}",
            row.state == "paused",
            now,
            seen,
        )
        for row in sessions
    )
