"""The shared session object (SES-003) and who may see it (SES-005).

One screen, one session. The member who starts it owns the intent: level,
whether guests may use the remote, and whether it is still going. The screen
reports position. A guest sees it only after joining. State is kept in memory
and is gone after a restart.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

LEVELS = ("off", "moments", "popups", "class")
STATES = ("playing", "paused", "buffering", "ended")


class SharedSessionError(Exception):
    def __init__(self, detail: str, *, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = int(status_code)


@dataclass
class JoinRequest:
    id: str
    user_id: str
    display_name: str
    created_at: float


@dataclass
class SharedSession:
    id: str
    owner_id: str
    screen_id: str
    rating_key: str
    position_ms: int
    state: str
    level: str
    engine_session_id: str
    youth: bool
    updated_at: float
    join_code: str = ""
    guest_ids: list[str] = field(default_factory=list)
    guests_may_remote: bool = False
    pending: list[JoinRequest] = field(default_factory=list)
    declined_ids: list[str] = field(default_factory=list)
    ceiling: str = ""
    content_rating: str = ""
    held_for_ceiling: bool = False
    youth_guest_ids: list[str] = field(default_factory=list)
    ceiling_holds_until_next_title: bool = False
    captions_track: str = "off"
    volume: int = 100
    muted: bool = False
    last_nav_command: str = ""
    queued_sends: list[dict[str, Any]] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        """What a participant may read. The join code stays off this object."""
        return {
            "id": self.id,
            "owner_id": self.owner_id,
            "screen_id": self.screen_id,
            "rating_key": self.rating_key,
            "position_ms": self.position_ms,
            "state": self.state,
            "level": self.level,
            "engine_session_id": self.engine_session_id,
            "youth": self.youth,
            "updated_at": self.updated_at,
            "guests": list(self.guest_ids),
            "guests_may_remote": self.guests_may_remote,
            "ceiling": self.ceiling,
            "held_for_ceiling": self.held_for_ceiling,
        }


_LOCK = threading.Lock()
_SESSIONS: dict[str, SharedSession] = {}
_BY_SCREEN: dict[str, str] = {}


def reset_shared_sessions() -> None:
    with _LOCK:
        _SESSIONS.clear()
        _BY_SCREEN.clear()
    from projectionist.sessions.join import reset_join_attempts

    reset_join_attempts()


def _rating_key(raw: str) -> str:
    text = str(raw or "").strip()
    if not text or len(text) > 80 or any(ch in text for ch in "/\\\n\r"):
        raise SharedSessionError("That title is not available.")
    return text


def _level(raw: str) -> str:
    text = str(raw or "off").strip().lower()
    if text not in LEVELS:
        raise SharedSessionError("Level must be off, moments, popups, or class.")
    return text


def _state(raw: str) -> str:
    text = str(raw or "").strip().lower()
    if text not in STATES:
        raise SharedSessionError("State must be playing, paused, buffering, or ended.")
    return text


def can_read(session: SharedSession, *, user_id: str, screen_user_id: str | None) -> bool:
    if session.owner_id == user_id:
        return True
    if user_id in session.guest_ids:
        return True
    return bool(screen_user_id) and screen_user_id == user_id


def open_shared_session(
    *,
    owner_id: str,
    screen_id: str,
    rating_key: str,
    level: str = "off",
    position_ms: int = 0,
    engine_session_id: str = "",
    youth: bool = False,
    content_rating: str = "",
    ceiling: str = "",
) -> SharedSession:
    screen = str(screen_id or "").strip().lower()
    key = _rating_key(rating_key)
    chosen = _level(level)
    if position_ms < 0:
        raise SharedSessionError("Position cannot be negative.")
    now = time.time()
    session = SharedSession(
        id=str(uuid.uuid4()),
        owner_id=str(owner_id or ""),
        screen_id=screen,
        rating_key=key,
        position_ms=int(position_ms),
        state="playing",
        level=chosen,
        engine_session_id=str(engine_session_id or "")[:80],
        youth=bool(youth),
        updated_at=now,
        join_code=secrets.token_hex(4),
        content_rating=str(content_rating or "")[:40],
        ceiling=str(ceiling or "")[:20],
    )
    with _LOCK:
        previous = _BY_SCREEN.get(screen)
        if previous:
            _SESSIONS.pop(previous, None)
        _SESSIONS[session.id] = session
        _BY_SCREEN[screen] = session.id
    return session


def get_shared_session(session_id: str) -> SharedSession | None:
    key = str(session_id or "").strip()
    with _LOCK:
        found = _SESSIONS.get(key)
        if found is not None:
            return found
        if not key:
            return None
        for session in _SESSIONS.values():
            if session.engine_session_id and session.engine_session_id == key:
                return session
        return None


def adopt_engine_playback(
    *,
    session_id: str,
    owner_id: str,
    rating_key: str,
    position_ms: int,
    state: str,
) -> SharedSession:
    """A playing engine session the remote can read. It is not tied to a room.

    The id is the engine session id, which is the id handoff already accepts.
    An empty screen is not registered, so this does not end a room's session.
    """
    key = str(session_id or "").strip()
    chosen = _state(state)
    with _LOCK:
        current = _SESSIONS.get(key)
        if current is not None:
            return current
        for existing in _SESSIONS.values():
            if existing.engine_session_id and existing.engine_session_id == key:
                return existing
        now = time.time()
        session = SharedSession(
            id=key,
            owner_id=str(owner_id or ""),
            screen_id="",
            rating_key=_rating_key(rating_key),
            position_ms=max(0, int(position_ms)),
            state=chosen,
            level="off",
            engine_session_id=key[:80],
            youth=False,
            updated_at=now,
            join_code=secrets.token_hex(4),
        )
        _SESSIONS[session.id] = session
        return session


def get_shared_session_for_screen(screen_id: str) -> SharedSession | None:
    screen = str(screen_id or "").strip().lower()
    with _LOCK:
        session_id = _BY_SCREEN.get(screen)
        if not session_id:
            return None
        return _SESSIONS.get(session_id)


def update_shared_session(
    session: SharedSession,
    *,
    position_ms: int | None = None,
    state: str | None = None,
    level: str | None = None,
    guests_may_remote: bool | None = None,
    allow_level: bool = False,
    allow_remote: bool = False,
) -> SharedSession:
    if level is not None and not allow_level:
        raise SharedSessionError("Only the person who started this session can change the level.", status_code=403)
    if guests_may_remote is not None and not allow_remote:
        raise SharedSessionError(
            "Only the person who started this session can change the remote.",
            status_code=403,
        )
    if position_ms is not None and position_ms < 0:
        raise SharedSessionError("Position cannot be negative.")
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        if position_ms is not None:
            current.position_ms = int(position_ms)
        if state is not None:
            current.state = _state(state)
        if level is not None:
            current.level = _level(level)
        if guests_may_remote is not None:
            current.guests_may_remote = bool(guests_may_remote)
        current.updated_at = time.time()
        return current


def add_guest(session: SharedSession, user_id: str, *, youth: bool = False) -> SharedSession:
    guest = str(user_id or "").strip()
    if not guest:
        raise SharedSessionError("That member is not available.")
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        if guest not in current.guest_ids and guest != current.owner_id:
            current.guest_ids.append(guest)
        if youth and guest not in current.youth_guest_ids and guest != current.owner_id:
            current.youth_guest_ids.append(guest)
        current.pending = [item for item in current.pending if item.user_id != guest]
        current.declined_ids = [item for item in current.declined_ids if item != guest]
        current.updated_at = time.time()
        return current


def remove_guest(session: SharedSession, user_id: str) -> SharedSession:
    guest = str(user_id or "").strip()
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None or guest not in current.guest_ids:
            raise SharedSessionError("You are not a guest of this session.", status_code=404)
        current.guest_ids = [item for item in current.guest_ids if item != guest]
        was_youth = guest in current.youth_guest_ids
        current.youth_guest_ids = [item for item in current.youth_guest_ids if item != guest]
        if was_youth and not current.youth_guest_ids and current.ceiling:
            current.ceiling_holds_until_next_title = True
        current.updated_at = time.time()
        return current


def tighten_ceiling(session: SharedSession, ceiling: str, *, title_above: bool) -> SharedSession:
    """Approval limits the room. A title above that limit stops."""
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        current.ceiling = str(ceiling or "")[:20]
        current.ceiling_holds_until_next_title = False
        if title_above:
            current.state = "paused"
            current.held_for_ceiling = True
        current.updated_at = time.time()
        return current


def change_title(session: SharedSession, rating_key: str, content_rating: str) -> SharedSession:
    """The next title. A ceiling left by a youth member relaxes here, not mid-title."""
    key = _rating_key(rating_key)
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        current.rating_key = key
        current.content_rating = str(content_rating or "")[:40]
        current.position_ms = 0
        if current.ceiling_holds_until_next_title and not current.youth_guest_ids:
            current.ceiling = ""
            current.held_for_ceiling = False
            current.ceiling_holds_until_next_title = False
        elif current.ceiling:
            from projectionist.youth.rating_gate import content_rating_allowed

            allowed = content_rating_allowed(current.content_rating, max_rating=current.ceiling)
            current.held_for_ceiling = not allowed
            if not allowed:
                current.state = "paused"
        current.updated_at = time.time()
        return current


def remember_pending(session: SharedSession, request: JoinRequest) -> JoinRequest:
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        for item in current.pending:
            if item.user_id == request.user_id:
                return item
        current.pending.append(request)
        current.updated_at = time.time()
        return request


def take_pending(session: SharedSession, request_id: str) -> JoinRequest:
    wanted = str(request_id or "").strip().lower()
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        match = next((item for item in current.pending if item.id == wanted), None)
        if match is None:
            raise SharedSessionError("That request is not available.", status_code=404)
        current.pending = [item for item in current.pending if item.id != wanted]
        current.updated_at = time.time()
        return match


def mark_declined(session: SharedSession, user_id: str) -> None:
    guest = str(user_id or "").strip()
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            return
        if guest and guest not in current.declined_ids:
            current.declined_ids.append(guest)


def end_shared_session(session: SharedSession) -> None:
    with _LOCK:
        current = _SESSIONS.pop(session.id, None)
        if current is not None and _BY_SCREEN.get(current.screen_id) == current.id:
            _BY_SCREEN.pop(current.screen_id, None)


def handoff_session(session: SharedSession, screen_id: str) -> SharedSession:
    """Keep the session. Move the screen. The old screen is no longer in it."""
    screen = str(screen_id or "").strip().lower()
    if not screen:
        raise SharedSessionError("That room is not in this household.", status_code=404)
    with _LOCK:
        current = _SESSIONS.get(session.id)
        if current is None:
            raise SharedSessionError("That session is not available.", status_code=404)
        previous = _BY_SCREEN.get(screen)
        if previous and previous != current.id:
            _SESSIONS.pop(previous, None)
        if _BY_SCREEN.get(current.screen_id) == current.id:
            _BY_SCREEN.pop(current.screen_id, None)
        current.screen_id = screen
        _BY_SCREEN[screen] = current.id
        current.updated_at = time.time()
        return current
