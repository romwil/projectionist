"""``POST /api/playback/events``: clients report what their player saw."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from projectionist.playback_log.store import PlayEvent, play_summary, record_play_events_later
from projectionist.web.auth import get_current_user_dep, require_role

logger = logging.getLogger(__name__)

MAX_EVENTS_PER_CALL = 50
MAX_DETAIL_KEYS = 32
MAX_DETAIL_STRING = 500
MAX_FUTURE_SKEW_S = 300.0  # an `at` later than now plus this is stored as now

router = APIRouter(tags=["playback-log"])
_db_factory: Optional[Callable[[], Any]] = None


def _db() -> Any:
    if _db_factory is None:
        raise RuntimeError("play events routes are not registered")
    return _db_factory()


class PlayEventBody(BaseModel):
    event_id: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=128)
    client: Literal["web", "appletv", "iphone", "ipad", "mac"]
    profile_id: str = Field(default="", max_length=64)
    rating_key: str = Field(default="", max_length=64)
    path: Literal["engine", "plex", "copy", "file", "live"]
    kind: Literal[
        "open",
        "first_frame",
        "seek",
        "stall",
        "fallback",
        "quality",
        "error",
        "stop",
        "preroll_asked",
        "preroll_played",
        "preroll_skipped",
        "preroll_not_asked",
    ]
    at: float = Field(allow_inf_nan=False)
    value_ms: Optional[int] = Field(default=None, ge=0)
    detail: Dict[str, Union[str, int, float, bool]] = Field(default_factory=dict)

    @field_validator("detail")
    @classmethod
    def _detail_is_small(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        if len(value) > MAX_DETAIL_KEYS:
            raise ValueError(f"detail has more than {MAX_DETAIL_KEYS} keys")
        for key, item in value.items():
            if len(key) > 64:
                raise ValueError("detail key is too long")
            if isinstance(item, str) and len(item) > MAX_DETAIL_STRING:
                raise ValueError("detail value is too long")
        return value


class PlayEventsPayload(BaseModel):
    events: List[PlayEventBody]


def _session_owner(session_id: str) -> Optional[str]:
    """Owner of a session the server still remembers (engine or Plex); None if unknown."""
    from projectionist.engine.session import get_engine_session
    from projectionist.library.playback import PlaybackError, get_session

    try:
        return str(get_engine_session(session_id).user_id or "")
    except PlaybackError:
        pass
    try:
        return str(get_session(session_id, user_id="").user_id or "")
    except PlaybackError:
        return None


def _history_owners(db: Any, session_id: str) -> set:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT DISTINCT user_id FROM play_events WHERE session_id = ?", (session_id,)
        ).fetchall()
    return {str(row["user_id"]) for row in rows}


def _may_report(db: Any, user_id: str, item: PlayEventBody) -> bool:
    owner = _session_owner(item.session_id)
    if owner is not None:
        return not owner or owner == user_id
    # The server forgot this session: judge by who it saw on it before, if anyone.
    owners = _history_owners(db, item.session_id)
    if owners:
        return owners == {user_id}
    # Live pre-roll events have no library session the web player can name.
    if item.path == "live" and str(item.kind).startswith("preroll_"):
        return True
    # Apple sessions may outlive the server's memory; the web's cannot.
    return item.client != "web"


@router.post("/api/playback/events")
def post_play_events(
    payload: PlayEventsPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, int]:
    if len(payload.events) > MAX_EVENTS_PER_CALL:
        raise HTTPException(
            status_code=413, detail=f"At most {MAX_EVENTS_PER_CALL} events per call."
        )
    user_id = str(getattr(user, "id", "") or "")
    db = _db()
    for item in payload.events:
        if not _may_report(db, user_id, item):
            raise HTTPException(status_code=403, detail="That playback session is not yours.")
    now = time.time()
    events = [
        PlayEvent(
            event_id=item.event_id,
            session_id=item.session_id,
            user_id=user_id,
            client=item.client,
            profile_id=item.profile_id,
            rating_key=item.rating_key,
            path=item.path,
            kind=item.kind,
            at=now if float(item.at) > now + MAX_FUTURE_SKEW_S else float(item.at),
            value_ms=item.value_ms,
            detail=dict(item.detail),
        )
        for item in payload.events
    ]
    return {"accepted": record_play_events_later(db, events)}


REPORT_MAX_DAYS = 90


def _title_for(db: Any, rating_key: str) -> str:
    """Library title for a rating key; the bare key when the library has no such item."""
    try:
        row = db.library_item_by_rating_key(rating_key)
    except Exception:  # noqa: BLE001 - a report must not fail on a title lookup
        row = None
    title = str(row["title"] or "").strip() if row is not None else ""
    return title or rating_key


@router.get("/api/admin/playback/report")
def get_playback_report(
    days: int = Query(default=7),
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner only: how playback is going per client, and the titles that fell back most."""
    days = max(1, min(REPORT_MAX_DAYS, int(days)))
    db = _db()
    until = time.time()
    summary = play_summary(db, until - days * 86400.0, until)
    return {
        "days": days,
        "clients": {
            name: {
                "plays": item.plays,
                "ttff_p50_ms": item.ttff_p50_ms,
                "ttff_p95_ms": item.ttff_p95_ms,
                "seek_p50_ms": item.seek_p50_ms,
                "seek_p95_ms": item.seek_p95_ms,
                "stalls_per_hour": item.stalls_per_hour,
                "plex_share": item.plex_share,
                "wrong_start_count": item.wrong_start_count,
                "disk_wait_p95_ms": item.disk_wait_p95_ms,
                "first_segment_p50_ms": item.first_segment_p50_ms,
                "preroll_asked": item.preroll_asked,
                "preroll_played": item.preroll_played,
                "preroll_skipped": item.preroll_skipped,
                "preroll_not_asked": item.preroll_not_asked,
            }
            for name, item in summary.clients.items()
        },
        "top_fallback_titles": [
            {
                "rating_key": rating_key,
                "title": _title_for(db, rating_key),
                "count": count,
                "reason": reason,
            }
            for rating_key, count, reason in summary.top_fallback_titles
        ],
    }


def register_play_events_routes(app: Any, *, db_factory: Callable[[], Any]) -> None:
    global _db_factory
    _db_factory = db_factory
    app.include_router(router)
