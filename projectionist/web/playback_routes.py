"""Household library Play — auth’d Plex HLS session proxy."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field

from projectionist.config_store import Settings
from projectionist.library.playback import (
    PlaybackError,
    YouthBlockedError,
    change_playback_quality,
    get_session,
    session_for_media_token,
    iter_chunked,
    ping_plex_session,
    proxy_session_asset,
    report_progress,
    seek_playback,
    start_playback,
    stop_playback,
    switch_playback_audio,
    validate_rating_key,
    validate_session_id,
)
from projectionist.web.auth import get_current_user_dep

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library-playback"])

_settings_factory: Optional[Callable[[], Settings]] = None
_db_factory: Optional[Callable[[], Any]] = None
_safe_error_detail_fn: Optional[Callable[..., str]] = None
_data_dir: Optional[Path] = None


def _dir() -> Path:
    if _data_dir is not None:
        return Path(_data_dir)
    from projectionist.logging_config import resolve_data_dir

    return Path(resolve_data_dir())


def _settings() -> Settings:
    if _settings_factory is None:
        raise RuntimeError("playback routes not registered")
    return _settings_factory()


def _db():
    if _db_factory is None:
        raise RuntimeError("playback routes not registered")
    return _db_factory()


def _safe_error_detail(error: Exception, context: str = "") -> str:
    if _safe_error_detail_fn is None:
        raise RuntimeError("playback routes not registered")
    return _safe_error_detail_fn(error, context)


def _user_id(user: Any) -> str:
    return str(getattr(user, "id", "") or "")


def _raise_playback(error: Exception, context: str) -> None:
    if isinstance(error, PlaybackError):
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    raise HTTPException(status_code=502, detail=_safe_error_detail(error, context)) from error


class PlaybackStartPayload(BaseModel):
    rating_key: str = ""
    start_over: bool = False
    # ``chat:<assistant message id>`` or ``share:<recommendation id>``; verified server-side.
    rec: Optional[str] = Field(default=None, max_length=160)
    # The same browser profile an engine session accepts. When it can play the
    # picture, the library path asks Plex for a direct stream.
    profile: Any = None
    # The engine session this play replaces (the web's fallback), so one play is counted.
    parent_session_id: Optional[str] = Field(default=None, max_length=128)


def _record_play_start(rating_key: str, rec: Optional[str], user: Any) -> None:
    from projectionist.telemetry.attribution import record_play

    record_play(_db, _settings, rating_key=rating_key, rec=rec, user_id=_user_id(user) or None)


def _owned_engine_parent(db: Any, user, parent_session_id: Optional[str]) -> Optional[str]:
    """The parent id only if it names one of the caller's engine sessions; else None, silently.

    The web stops the engine session before it starts the library one, so a live engine
    session is not required: an engine session the server logged for this caller counts.
    """
    parent = str(parent_session_id or "").strip()
    user_id = str(getattr(user, "id", "") or "")
    if not parent or not user_id:
        return None
    try:
        from projectionist.engine.session import get_engine_session

        get_engine_session(parent, user_id=user_id)
        return parent
    except PlaybackError:
        pass
    except Exception:  # noqa: BLE001
        return None
    try:
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT user_id FROM play_events WHERE session_id = ? AND path = 'engine'",
                (parent,),
            ).fetchall()
        owners = {str(row["user_id"]) for row in rows}
        return parent if owners == {user_id} else None
    except Exception:  # noqa: BLE001
        logger.debug("parent session check skipped", exc_info=True)
        return None


class PlaybackSeekPayload(BaseModel):
    offset_ms: int = Field(default=0, ge=0)


class PlaybackSubtitlesPayload(BaseModel):
    subtitle_stream_id: Optional[str] = None
    offset_ms: int = Field(default=0, ge=0)


class PlaybackQualityPayload(BaseModel):
    quality: str = "original"
    offset_ms: int = Field(default=0, ge=0)


class PlaybackAudioPayload(BaseModel):
    audio_stream_id: str = Field(default="", min_length=1, max_length=64)
    offset_ms: int = Field(default=0, ge=0)


class PlaybackProgressPayload(BaseModel):
    state: str = "playing"
    time_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)


class PlaybackStopPayload(BaseModel):
    time_ms: Optional[int] = Field(default=None, ge=0)
    duration_ms: Optional[int] = Field(default=None, ge=0)


def _native_on() -> bool:
    from projectionist.playback.routes import native_play_on

    return native_play_on(_settings())


def _native(session_id: str, user) -> Optional[tuple[Any, Any]]:
    """Native Play shim: ``(service, session)`` when ``session_id`` is a native session."""
    from projectionist.playback.routes import get_service, native_session_id

    if not native_session_id(session_id):
        return None
    service = get_service()
    return service, service.load_owned(session_id, user)


@router.post("/api/library/playback/start")
def library_playback_start(
    payload: PlaybackStartPayload,
    request: Request,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Start a Plex universal HLS session for a movie or episode (show keys resolve).

    With ``features.native_play`` on, this opens a native session instead (the
    shim for clients that still call the library path). ``stream_url`` is its master.
    """
    if _native_on():
        from types import SimpleNamespace

        from projectionist.playback.routes import get_service
        from projectionist.web import visitor

        try:
            key = validate_rating_key(payload.rating_key)
        except PlaybackError as error:
            _raise_playback(error, "Could not start playback")
            raise
        body = get_service().open(
            SimpleNamespace(
                rating_key=key,
                start_over=bool(payload.start_over),
                offset_ms=None,
                profile=payload.profile if isinstance(payload.profile, dict) else None,
                client="web",
                preroll=False,
            ),
            user,
            at_home=visitor.at_home(request, _settings().live_ota.lan_cidrs),
        )
        _record_play_start(key, payload.rec, user)
        return body
    try:
        key = validate_rating_key(payload.rating_key)
        session = start_playback(
            _db(),
            _settings(),
            rating_key=key,
            user=user,
            start_over=bool(payload.start_over),
            profile=payload.profile,
            parent_session_id=_owned_engine_parent(_db(), user, payload.parent_session_id),
        )
        _record_play_start(key, payload.rec, user)
        try:
            from projectionist.engine.trickplay import note_trickplay_titles

            played_key = str(session.get("rating_key") or key)
            enabled = bool(getattr(getattr(_settings(), "engine", None), "trickplay_enabled", True))
            note_trickplay_titles([played_key], data_dir=_dir(), reason="play", enabled=enabled)
        except Exception:  # noqa: BLE001
            logger.debug("trickplay enqueue on library play skipped", exc_info=True)
        return session
    except (PlaybackError, YouthBlockedError) as error:
        _raise_playback(error, "Could not start playback")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not start playback")
        raise


@router.post("/api/library/playback/{session_id}/seek")
def library_playback_seek(
    session_id: str,
    payload: PlaybackSeekPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Restart the Plex transcode at ``offset_ms`` (large VOD jumps)."""
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.seek(owned, int(payload.offset_ms or 0))
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        return seek_playback(session, int(payload.offset_ms or 0), db=_db())
    except PlaybackError as error:
        _raise_playback(error, "Could not seek")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not seek")
        raise


@router.post("/api/library/playback/{session_id}/subtitles")
def library_playback_subtitles(
    session_id: str,
    payload: PlaybackSubtitlesPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Restart the transcode with a last-resort Plex burn-in stream, or Off."""
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.set_subtitles(owned, payload.subtitle_stream_id)
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        return seek_playback(
            session,
            int(payload.offset_ms or 0),
            db=_db(),
            subtitle_stream_id=payload.subtitle_stream_id,
        )
    except PlaybackError as error:
        _raise_playback(error, "Could not change captions")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not change captions")
        raise


@router.post("/api/library/playback/{session_id}/quality")
def library_playback_quality(
    session_id: str,
    payload: PlaybackQualityPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Restart the Plex transcode at ``offset_ms`` with a chosen quality ceiling."""
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.set_quality(owned, payload.quality, int(payload.offset_ms or 0))
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        return change_playback_quality(
            session,
            payload.quality,
            int(payload.offset_ms or 0),
            db=_db(),
        )
    except PlaybackError as error:
        _raise_playback(error, "Could not change quality")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not change quality")
        raise


@router.post("/api/library/playback/{session_id}/audio")
def library_playback_audio(
    session_id: str,
    payload: PlaybackAudioPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Switch the Plex audio track and restart the universal session at ``offset_ms``."""
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.set_audio(owned, payload.audio_stream_id, int(payload.offset_ms or 0))
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        return switch_playback_audio(
            session,
            payload.audio_stream_id,
            int(payload.offset_ms or 0),
            db=_db(),
        )
    except PlaybackError as error:
        _raise_playback(error, "Could not change audio track")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not change audio track")
        raise


@router.post("/api/library/playback/{session_id}/progress")
def library_playback_progress(
    session_id: str,
    payload: PlaybackProgressPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Throttled Plex timeline + local ``view_offset_ms``. No now-watching feed."""
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.progress(owned, time_ms=int(payload.time_ms or 0), duration_ms=int(payload.duration_ms or 0), state=str(payload.state or "playing"), background=None)
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        return report_progress(
            _db(),
            session,
            state=str(payload.state or "playing"),
            time_ms=int(payload.time_ms or 0),
            duration_ms=int(payload.duration_ms or 0),
        )
    except PlaybackError as error:
        _raise_playback(error, "Could not record progress")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not record progress")
        raise


@router.post("/api/library/playback/{session_id}/stop")
def library_playback_stop(
    session_id: str,
    payload: Optional[PlaybackStopPayload] = None,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Stop the Plex transcode and write a final timeline."""
    body = payload or PlaybackStopPayload()
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.stop(owned, time_ms=body.time_ms)
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        return stop_playback(
            _db(),
            session,
            time_ms=body.time_ms,
            duration_ms=body.duration_ms,
        )
    except PlaybackError as error:
        _raise_playback(error, "Could not stop playback")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Could not stop playback")
        raise


@router.post("/api/library/playback/{session_id}/ping")
def library_playback_ping(session_id: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    native = _native(session_id, user)
    if native is not None:
        service, owned = native
        return service.ping(owned)
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
    except PlaybackError as error:
        _raise_playback(error, "Could not keep playback alive")
        raise
    ping_plex_session(session)
    return {"ok": True}


@router.get("/api/library/playback/{session_id}/index.m3u8")
@router.get("/api/library/playback/{session_id}/master.m3u8")
def library_playback_master(
    session_id: str,
    user=Depends(get_current_user_dep),
):
    """Auth’d HLS master playlist (session cookie; no PMS leak)."""
    native = _native(session_id, user)
    if native is not None:
        return RedirectResponse(native[1].master_url(), status_code=307)
    return _playback_stream_response(session_id, "index.m3u8", user=user)


@router.get("/api/library/playback/{session_id}/t/{token}/{path:path}")
def library_playback_token_path(session_id: str, token: str, path: str):
    """HLS playlist or segment. The path token is the credential."""
    try:
        from projectionist.library.playback import token_media_path_allowed

        if not token_media_path_allowed(path):
            raise PlaybackError("That playback session has ended.", status_code=404)
        session = session_for_media_token(session_id, token)
        asset = proxy_session_asset(session, path, media_token=token)
    except PlaybackError as error:
        _raise_playback(error, "Library stream unavailable")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Library stream unavailable")
        raise
    return StreamingResponse(
        asset["stream"] if asset.get("stream") is not None else iter_chunked(asset["body"]),
        media_type=str(asset.get("media_type") or "application/octet-stream"),
        status_code=int(asset.get("status") or 200),
        headers={
            "Cache-Control": "no-store",
            "Access-Control-Expose-Headers": "Content-Type",
        },
    )


@router.get("/api/library/playback/{session_id}/{path:path}")
def library_playback_path(
    session_id: str,
    path: str,
    user=Depends(get_current_user_dep),
):
    """Auth’d HLS media playlist / segment proxy."""
    native = _native(session_id, user)
    if native is not None:
        # The master redirect moves the player to the native URLs; nothing else lives here.
        raise HTTPException(status_code=404, detail="Not Found")
    return _playback_stream_response(session_id, path, user=user)


def _playback_stream_response(session_id: str, relative_path: str, *, user):
    try:
        session = get_session(validate_session_id(session_id), user_id=_user_id(user))
        asset = proxy_session_asset(session, relative_path)
    except PlaybackError as error:
        _raise_playback(error, "Library stream unavailable")
        raise
    except Exception as error:  # noqa: BLE001
        _raise_playback(error, "Library stream unavailable")
        raise
    return StreamingResponse(
        asset["stream"] if asset.get("stream") is not None else iter_chunked(asset["body"]),
        media_type=str(asset.get("media_type") or "application/octet-stream"),
        status_code=int(asset.get("status") or 200),
        headers={
            "Cache-Control": "no-store",
            "Access-Control-Expose-Headers": "Content-Type",
        },
    )


def register_playback_routes(
    app,
    *,
    settings_factory: Callable[[], Settings],
    db_factory: Callable[[], Any],
    safe_error_detail: Callable[..., str],
    data_dir: Optional[Path] = None,
) -> None:
    """Attach library playback routes to the FastAPI app."""
    global _settings_factory, _db_factory, _safe_error_detail_fn, _data_dir
    _settings_factory = settings_factory
    _db_factory = db_factory
    _safe_error_detail_fn = safe_error_detail
    _data_dir = Path(data_dir) if data_dir is not None else None
    app.include_router(router)
