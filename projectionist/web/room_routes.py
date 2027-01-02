"""Room list, rename, and remote command routes (SES-002 / 11j)."""

from __future__ import annotations

from typing import Any, NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from projectionist.sessions.live import apply_command, server_time_ms, sync_session_playhead
from projectionist.sessions.rooms import (
    RoomError,
    build_now_playing,
    find_next_episode,
    list_rooms,
    rename_room,
    screen_signed_in_user,
)
from projectionist.sessions.shared import (
    SharedSession,
    SharedSessionError,
    change_title,
    get_shared_session_for_screen,
    update_shared_session,
)
from projectionist.web.auth import get_current_user_dep

router = APIRouter(tags=["rooms"])

_NAV_COMMANDS = frozenset({"up", "down", "left", "right", "ok", "back"})
_VOLUME_COMMANDS = frozenset({"volume_up", "volume_down", "mute", "volume"})
_SUPPORTED_COMMANDS = (
    frozenset(
        {
            "play",
            "pause",
            "toggle",
            "seek",
            "seek_delta",
            "seek-10",
            "seek+10",
            "skip",
            "subtitles",
            "next",
            "stop",
        }
    )
    | _NAV_COMMANDS
    | _VOLUME_COMMANDS
)


class RoomNamePayload(BaseModel):
    name: str = Field(default="", max_length=80)


class RoomCommandPayload(BaseModel):
    command: str = Field(default="", max_length=40)
    ms: Optional[int] = None
    position_ms: Optional[int] = None
    s: Optional[int] = None
    seconds: Optional[int] = None
    delta_ms: Optional[int] = None
    level: Optional[int] = None
    value: Optional[int] = None
    id: Optional[str] = Field(default=None, max_length=40)
    enabled: Optional[bool] = None
    muted: Optional[bool] = None


def _db():
    from projectionist.web.jobs import get_job_manager

    return get_job_manager().db


def _settings():
    from projectionist.web.app import _settings as load

    return load()


def _raise(error: RoomError) -> NoReturn:
    raise HTTPException(status_code=error.status_code, detail=error.detail) from error


def _error_response(
    detail: str, *, status_code: int, code: str, command: str = ""
) -> JSONResponse:
    body: dict[str, Any] = {"detail": detail, "code": code}
    if command:
        body["command"] = command
    return JSONResponse(body, status_code=status_code)


def _caller_role(session: SharedSession, *, user_id: str, screen_user_id: str) -> Optional[str]:
    if session.owner_id == user_id:
        return "owner"
    if screen_user_id and screen_user_id == user_id:
        return "screen"
    if user_id in session.guest_ids:
        return "guest"
    return None


@router.get("/api/rooms")
def rooms_list(user=Depends(get_current_user_dep)) -> dict:
    """Named screens in this household with viewer-scoped remote playback status."""
    return {"rooms": list_rooms(_db(), user=user, settings=_settings())}


class QueuedSendPayload(BaseModel):
    decision: str = Field(default="", max_length=20)
    send_id: str = Field(default="", max_length=80)


@router.get("/api/sessions/{session_id}/queued-sends")
def queued_sends(session_id: str, user=Depends(get_current_user_dep)) -> dict:
    from projectionist.sessions.shared import get_shared_session

    session = get_shared_session(session_id)
    if session is None or session.owner_id != str(user.id):
        raise HTTPException(status_code=404, detail="That session is not available.")
    return {
        "sends": [
            {
                "id": item.get("id"),
                "kind": item.get("kind"),
                "sender_name": item.get("sender_name") or "Someone",
            }
            for item in session.queued_sends
        ]
    }


@router.post("/api/sessions/{session_id}/queued-sends")
def decide_queued_send(
    session_id: str,
    payload: QueuedSendPayload,
    user=Depends(get_current_user_dep),
) -> dict:
    from projectionist.sessions.shared import change_title, get_shared_session

    session = get_shared_session(session_id)
    if session is None or session.owner_id != str(user.id):
        raise HTTPException(status_code=404, detail="That session is not available.")
    choice = str(payload.decision or "").strip().lower()
    send_id = str(payload.send_id or "").strip()
    match = next((item for item in session.queued_sends if str(item.get("id")) == send_id), None)
    if match is None and session.queued_sends:
        match = session.queued_sends[0]
    if match is None:
        raise HTTPException(status_code=404, detail="Nothing is waiting.")
    if choice == "remove":
        session.queued_sends = [item for item in session.queued_sends if item is not match]
        return {"status": "removed"}
    if choice == "keep":
        return {"status": "kept"}
    if choice == "switch":
        rating_key = str(match.get("item_id") or match.get("id") or "")
        session.queued_sends = [item for item in session.queued_sends if item is not match]
        if rating_key:
            change_title(session, rating_key, "")
        return {"status": "switched", "rating_key": rating_key}
    raise HTTPException(status_code=400, detail="Keep it for after, switch now, or remove it.")


@router.patch("/api/rooms/{room_id}")
def rooms_rename(
    room_id: str,
    payload: RoomNamePayload,
    user=Depends(get_current_user_dep),
) -> dict:
    owner = str(getattr(user, "role", "") or "") == "owner"
    try:
        return rename_room(
            _db(),
            room_id,
            payload.name,
            user_id=str(getattr(user, "id", "") or ""),
            is_owner=owner,
        )
    except RoomError as error:
        _raise(error)


@router.post("/api/rooms/{room_id}/command")
def rooms_command(
    room_id: str,
    payload: RoomCommandPayload,
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    """Send a remote-control command to a household room's active session."""
    db = _db()
    screen_user = screen_signed_in_user(db, room_id)
    if screen_user is None:
        return _error_response(
            "That room is not in this household.",
            status_code=404,
            code="room_not_found",
        )

    cmd = str(payload.command or "").strip().lower()
    if not cmd or cmd not in _SUPPORTED_COMMANDS:
        return _error_response(
            "This room doesn't support that command.",
            status_code=400,
            code="unsupported_command",
            command=cmd,
        )

    session = get_shared_session_for_screen(room_id)
    user_id = str(getattr(user, "id", "") or "")
    role = (
        _caller_role(session, user_id=user_id, screen_user_id=screen_user)
        if session is not None and session.state != "ended"
        else None
    )
    if session is None or session.state == "ended" or role is None:
        return _error_response(
            "Nothing is playing in this room right now.",
            status_code=409,
            code="room_idle",
            command=cmd,
        )

    if role == "guest" and not session.guests_may_remote:
        return _error_response(
            "The remote stays off until the person who started this session allows it.",
            status_code=403,
            code="remote_locked",
            command=cmd,
        )

    settings = _settings()

    def _ok_body(
        *,
        effective_command: str,
        event: Optional[dict[str, Any]] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> JSONResponse:
        ended = (
            session.state == "ended"
            or getattr(session, "ended_at", None) is not None
            or (event or {}).get("state") == "ended"
        )
        status = (
            "idle"
            if ended
            else ("paused" if session.state == "paused" else "playing")
        )
        now_playing = (
            None
            if ended
            else build_now_playing(db, session, user=user, settings=settings)
        )
        body: dict[str, Any] = {
            "ok": True,
            "room_id": str(room_id).strip().lower(),
            "session_id": None if ended else session.id,
            "command": effective_command,
            "status": status,
            "state": "ended" if ended else session.state,
            "position_ms": now_playing["position_ms"] if now_playing else session.position_ms,
            "server_time_ms": server_time_ms(),
            "subtitles_on": str(session.captions_track or "off").lower() != "off",
            "volume": int(session.volume),
            "muted": bool(session.muted),
            "now_playing": now_playing,
        }
        if event:
            body["event"] = event
        if extra:
            body.update(extra)
        return JSONResponse(body, status_code=200)

    try:
        if cmd in {"play", "pause", "toggle"}:
            if session.state == "playing":
                sync_session_playhead(session)
            action = (
                "pause"
                if (cmd == "pause" or (cmd == "toggle" and session.state == "playing"))
                else "play"
            )
            event = apply_command(session, role, {"command": action})
            return _ok_body(effective_command=action, event=event)

        if cmd == "seek":
            target = payload.ms if payload.ms is not None else payload.position_ms
            if target is None or isinstance(target, bool) or target < 0:
                return _error_response(
                    "Seek needs a non-negative position in milliseconds.",
                    status_code=400,
                    code="invalid_argument",
                    command=cmd,
                )
            event = apply_command(session, role, {"command": "seek", "ms": int(target)})
            return _ok_body(effective_command="seek", event=event)

        if cmd in {"seek-10", "seek+10", "seek_delta", "skip"}:
            sync_session_playhead(session)
            if cmd == "seek-10":
                delta_s = -10
            elif cmd == "seek+10":
                delta_s = 10
            elif payload.s is not None:
                delta_s = int(payload.s)
            elif payload.seconds is not None:
                delta_s = int(payload.seconds)
            elif payload.delta_ms is not None:
                delta_s = int(round(int(payload.delta_ms) / 1000))
            else:
                return _error_response(
                    "Seek delta needs a number of seconds or milliseconds.",
                    status_code=400,
                    code="invalid_argument",
                    command=cmd,
                )
            event = apply_command(session, role, {"command": "skip", "s": delta_s})
            return _ok_body(effective_command=cmd, event=event)

        if cmd == "stop":
            event = apply_command(session, role, {"command": "end"})
            return _ok_body(effective_command="stop", event=event)

        if cmd == "subtitles":
            if role == "guest":
                return _error_response(
                    "Only the person who started this session can change subtitles.",
                    status_code=403,
                    code="forbidden_command",
                    command=cmd,
                )
            if payload.id is not None and str(payload.id).strip():
                choice = str(payload.id).strip()
            elif payload.enabled is not None:
                choice = "en" if payload.enabled else "off"
            else:
                currently_on = str(session.captions_track or "off").lower() != "off"
                choice = "off" if currently_on else "en"
            # Screen role may also toggle captions from its own remote; owner goes through apply_command.
            if role == "owner":
                event = apply_command(session, role, {"command": "captions", "id": choice})
            else:
                session.captions_track = choice
                event = {
                    "type": "track",
                    "server_time_ms": server_time_ms(),
                    "position_ms": session.position_ms,
                    "state": session.state,
                    "captions": choice,
                }
            return _ok_body(effective_command="subtitles", event=event)

        if cmd in _NAV_COMMANDS:
            session.last_nav_command = cmd
            event = {
                "type": "navigation",
                "command": cmd,
                "server_time_ms": server_time_ms(),
                "position_ms": session.position_ms,
                "state": session.state,
            }
            return _ok_body(effective_command=cmd, event=event)

        if cmd in _VOLUME_COMMANDS:
            if cmd == "volume_up":
                session.volume = min(100, int(session.volume) + 10)
                session.muted = False
            elif cmd == "volume_down":
                session.volume = max(0, int(session.volume) - 10)
            elif cmd == "mute":
                session.muted = (
                    bool(payload.muted) if payload.muted is not None else not bool(session.muted)
                )
            else:
                vol = payload.level if payload.level is not None else payload.value
                if vol is None or isinstance(vol, bool) or not 0 <= int(vol) <= 100:
                    return _error_response(
                        "Volume needs a number between 0 and 100.",
                        status_code=400,
                        code="invalid_argument",
                        command=cmd,
                    )
                session.volume = int(vol)
                if session.volume > 0:
                    session.muted = False
            event = {
                "type": "volume",
                "volume": session.volume,
                "muted": session.muted,
                "server_time_ms": server_time_ms(),
                "position_ms": session.position_ms,
                "state": session.state,
            }
            return _ok_body(effective_command=cmd, event=event)

        if cmd == "next":
            if role == "guest":
                return _error_response(
                    "Only the person who started this session can skip to the next title.",
                    status_code=403,
                    code="forbidden_command",
                    command=cmd,
                )
            nxt = find_next_episode(db, session.rating_key)
            if nxt is None:
                return _error_response(
                    "Nothing else is queued next in this room.",
                    status_code=422,
                    code="no_next_item",
                    command=cmd,
                )
            next_key, next_rating = nxt
            change_title(session, next_key, next_rating)
            if not session.held_for_ceiling:
                update_shared_session(session, state="playing")
            event = {
                "type": "title",
                "rating_key": next_key,
                "server_time_ms": server_time_ms(),
                "position_ms": session.position_ms,
                "state": session.state,
            }
            return _ok_body(effective_command="next", event=event)

    except SharedSessionError as error:
        return _error_response(
            error.detail,
            status_code=error.status_code,
            code="session_error",
            command=cmd,
        )

    return _error_response(
        "This room doesn't support that command.",
        status_code=400,
        code="unsupported_command",
        command=cmd,
    )


def register_room_routes(app) -> None:
    app.include_router(router)
