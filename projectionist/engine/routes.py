"""Playback-engine HTTP routes (ENG-001+).

File paths stay off playback plans and the saved playability report. The
owner quality-target list names the file for that title. Owners store path
mappings; members can ask what the engine can read for a title.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from projectionist.config_store import Settings, save_settings
from projectionist.engine.pathmap import PathMapError, normalize_mappings
from projectionist.engine.source import PlexMediaSource, public_media
from projectionist.library.playback import (
    PlaybackError,
    effective_start_offset_ms,
    validate_rating_key,
)
from projectionist.web.auth import get_current_user_dep, require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["playback-engine"])

_settings_factory: Optional[Callable[[], Settings]] = None
_db_factory: Optional[Callable[[], Any]] = None
_data_dir: Optional[Path] = None


class PathMappingsPayload(BaseModel):
    mappings: list[dict[str, str]] = Field(default_factory=list)


def _settings() -> Settings:
    if _settings_factory is None:
        raise RuntimeError("engine routes not registered")
    return _settings_factory()


def _db():
    if _db_factory is None:
        raise RuntimeError("engine routes not registered")
    return _db_factory()


def _dir() -> Path:
    if _data_dir is None:
        raise RuntimeError("engine routes not registered")
    return Path(_data_dir)


def plex_part_paths(settings: Settings, rating_key: str) -> list[str]:
    url = str(getattr(settings, "plex_url", "") or "").strip()
    token = str(getattr(settings, "plex_token", "") or "").strip()
    if not url or not token:
        return []
    from projectionist.connectors.plex import PlexClient

    client = PlexClient(url, token, timeout=10)
    return list(client.media_file_paths(rating_key, include_leaves=True))


def identity_from_db(db: Any, rating_key: str) -> dict[str, Any]:
    if db is None:
        return {}
    try:
        item = db.library_item_by_rating_key(rating_key)
    except Exception:  # noqa: BLE001 — identity is optional
        return {}
    if item is None:
        return {}
    keys = set(item.keys()) if hasattr(item, "keys") else set()
    tmdb = item["tmdb_id"] if "tmdb_id" in keys else None
    imdb = item["imdb_id"] if "imdb_id" in keys else ""
    return {"tmdb_id": tmdb, "imdb_id": str(imdb or "")}


def household_media_source(settings: Settings, db: Any):
    """The source for this process.

    A fixture directory is the automated playback test. It never calls Plex.
    Every other process uses the household Plex source.
    """
    from projectionist.engine.fixture_source import try_fixture_media_source

    fixture = try_fixture_media_source()
    if fixture is not None:
        return fixture
    return plex_media_source(settings, db)


def plex_media_source(settings: Settings, db: Any) -> PlexMediaSource:
    """The household media source. Plex is the first one that can transcode."""
    from projectionist.library.episode_investigate.path_map import resolve_engine_media_path

    engine = getattr(settings, "engine", None)
    mappings = list(getattr(engine, "path_mappings", []) or [])
    return PlexMediaSource(
        mappings=mappings,
        path_lookup=lambda key: plex_part_paths(settings, key),
        identity_lookup=lambda key: identity_from_db(db, key),
        resolve_local=lambda path: resolve_engine_media_path(path, settings),
    )


def describe_title(
    settings: Settings,
    db: Any,
    data_dir: Path,
    rating_key: str,
    *,
    background: bool = False,
    source: Any = None,
    on_step: Optional[Callable[[str], None]] = None,
    timeout: Optional[float] = None,
):
    """Locate a title and probe it.

    Play uses the default: normal priority, and it does not wait on caption
    extraction. The library walk and caption prep pass ``background`` so their
    ffprobe shares the low-priority slot with extraction. Pass ``source`` when
    the same object should also answer a source-transcode plan. ``on_step``
    hears ``waking_disk`` before the file is opened and ``probing`` around the
    probe itself. ``timeout`` is the ffprobe limit in seconds.
    """
    chosen = source if source is not None else household_media_source(settings, db)
    if on_step is not None:
        on_step("waking_disk")
        on_step("probing")
    locate_kwargs: dict[str, Any] = {
        "cache_dir": Path(data_dir) / "engine" / "probes",
        "runner": subprocess.run,
        "background": background,
    }
    if timeout is not None:
        locate_kwargs["timeout"] = timeout
    return chosen.locate(rating_key, **locate_kwargs)


def _replace_mappings(settings: Settings, mappings: list[dict[str, str]]) -> Settings:
    from dataclasses import asdict

    current = asdict(settings.engine)
    current["path_mappings"] = mappings
    updated = Settings.from_mapping({**asdict(settings), "engine": current})
    save_settings(_dir(), updated)
    return updated


@router.get("/api/playback/path-mappings")
def get_path_mappings(user=Depends(require_role("owner"))) -> dict[str, Any]:
    del user
    return {"mappings": list(_settings().engine.path_mappings)}


@router.put("/api/playback/path-mappings")
def put_path_mappings(
    payload: PathMappingsPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    del user
    try:
        mappings = normalize_mappings(payload.mappings)
    except PathMapError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    updated = _replace_mappings(_settings(), mappings)
    logger.info("engine path mappings updated count=%s", len(updated.engine.path_mappings))
    return {"mappings": list(updated.engine.path_mappings)}


@router.get("/api/playback/media/{rating_key}")
def playback_media(rating_key: str, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    from projectionist.library.playback import hidden_from_youth

    try:
        key = validate_rating_key(rating_key)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    if hidden_from_youth(user, _settings(), _db(), key):
        raise HTTPException(status_code=404, detail="Title not found")
    asset = describe_title(_settings(), _db(), _dir(), key)
    return public_media(asset)


@router.get("/api/playback/media/{rating_key}/details")
def playback_media_details(
    rating_key: str, user=Depends(require_role("owner"))
) -> dict[str, Any]:
    """Owner's Media info: everything in ``/media`` plus the file itself."""
    del user
    try:
        key = validate_rating_key(rating_key)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    asset = describe_title(_settings(), _db(), _dir(), key)
    payload = public_media(asset)
    probe = asset.probe
    source = str(asset.source_path or "")
    payload["file"] = {
        "name": Path(source).name if source else "",
        # Owners manage the library; members never get this route.
        "path": source,
        "size_bytes": int(probe.size) if probe else 0,
        "bitrate_bps": int(probe.bitrate) if probe else 0,
        "format_name": probe.format_name if probe else "",
    }
    return payload


@router.get("/api/playback/plan")
def playback_plan(
    rating_key: str = "",
    profile: str = "apple-tv-4k-3",
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Dry-run the planner. The response records the plan and why. No file paths."""
    del user
    from projectionist.engine.planner import plan_playback
    from projectionist.engine.profiles import known_profile_ids, named_profile

    try:
        key = validate_rating_key(rating_key)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    chosen = named_profile(profile)
    if chosen is None:
        names = ", ".join(known_profile_ids())
        raise HTTPException(
            status_code=400,
            detail=f"Unknown device profile. Use one of: {names}.",
        )
    from projectionist.engine.quality import title_is_replaced
    from projectionist.engine.tries import failed_try_keys

    source = household_media_source(_settings(), _db())
    asset = describe_title(_settings(), _db(), _dir(), key, source=source)
    body = plan_playback(
        asset,
        chosen,
        source=source,
        failed_tries=failed_try_keys(_dir()),
        ready_copy=_ready_copy(key),
        replaced=title_is_replaced(_dir(), key),
    )
    body["rating_key"] = key
    return body


class PlaybackSessionPayload(BaseModel):
    rating_key: str = ""
    profile: Any = "apple-tv-4k-3"
    start_over: bool = False
    offset_ms: Optional[int] = None
    # Clients that can play an engine playlist set this. Everyone else gets
    # the library path, including when the household switch is on.
    engine_opt_in: bool = False
    # The client is about to play a preroll. Preparation starts with this post.
    preroll: bool = False
    # Native Play: which client opened the session (web, appletv, iphone, ipad, mac).
    # Read only while features.native_play is on.
    client: str = ""
    # ``chat:<assistant message id>`` or ``share:<recommendation id>``; verified server-side.
    rec: Optional[str] = Field(default=None, max_length=160)


class PlaybackProgressBody(BaseModel):
    time_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    # playing | paused | stopped | buffering; anything else counts as playing.
    state: str = Field(default="playing", max_length=16)


class FirstFrameBody(BaseModel):
    """Whether the try showed a picture. Clients that cannot say yet may omit the call."""

    arrived: bool = False


def _profile_from_body(raw: Any):
    from projectionist.engine.profiles import known_profile_ids, named_profile, profile_from_mapping

    if isinstance(raw, str) or raw is None:
        chosen = named_profile(str(raw or "apple-tv-4k-3"))
        if chosen is None:
            names = ", ".join(known_profile_ids())
            raise HTTPException(
                status_code=400, detail=f"Unknown device profile. Use one of: {names}."
            )
        return chosen
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail="Device profile must be a name or an object.")
    return profile_from_mapping(raw)


@router.post("/api/playback/sessions")
def open_playback_session(
    payload: PlaybackSessionPayload,
    request: Request,
    background: BackgroundTasks,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Open an engine session. Remux, direct, and audio-only plans get a token URL.

    A client that does not set ``engine_opt_in`` gets the library path. No probe,
    no remux, and no playlist URL.
    """
    from projectionist.engine.session import (
        assert_session_allowed,
        declined_engine_session,
        open_engine_session,
    )
    from projectionist.library.playback import YouthBlockedError, resolve_playable_item

    try:
        key = validate_rating_key(payload.rating_key)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    from projectionist.playback.routes import get_service, native_play_on
    from projectionist.web import visitor

    if native_play_on(_settings()):
        # Native Play: one session for every client; engine_opt_in no longer decides.
        opened = get_service().open(
            payload, user, at_home=visitor.at_home(request, _settings().live_ota.lan_cidrs)
        )
        if payload.offset_ms is None:  # a chosen join point (Live) is not a play someone picked
            from projectionist.telemetry.attribution import record_play

            # After the answer: a start never waits for the database.
            background.add_task(
                record_play,
                _db,
                _settings,
                rating_key=key,
                rec=payload.rec,
                user_id=str(getattr(user, "id", "") or "") or None,
            )
        return opened
    if not payload.engine_opt_in:
        return declined_engine_session(key)
    household_on = bool(
        getattr(getattr(_settings(), "engine", None), "play_through_projectionist", False)
    )
    just_for_me = bool(getattr(user, "play_through_just_for_me", False))
    if not household_on and not just_for_me:
        return declined_engine_session(key)
    profile = _profile_from_body(payload.profile)
    try:
        from projectionist.library.cached_art import player_art

        playable = player_art(
            resolve_playable_item(_db(), key, user_id=str(getattr(user, "id", "") or "") or None), _settings()
        )
        assert_session_allowed(user, _settings(), playable, db=_db())
    except YouthBlockedError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    source = household_media_source(_settings(), _db())
    asset = describe_title(
        _settings(),
        _db(),
        _dir(),
        str(playable.get("rating_key") or key),
        source=source,
    )
    if payload.offset_ms is not None and not payload.start_over:
        # Explicit join point (e.g. Live) — not Continue Watching resume.
        offset = max(0, int(payload.offset_ms))
    else:
        offset = effective_start_offset_ms(
            playable.get("view_offset_ms"),
            start_over=bool(payload.start_over),
        )
    from projectionist.engine.caption_prep import has_unprepared_text, note_caption_titles
    from projectionist.engine.captions import caption_fallback_reason, prepare_webvtt_renditions
    from projectionist.library.subtitle_cache import title_subtitle_context

    language = str(title_subtitle_context(_db(), asset.rating_key).get("original_language") or "")
    renditions = prepare_webvtt_renditions(
        asset,
        title_language=language,
        settings=_settings(),
        data_dir=_dir(),
    )
    force_reason = caption_fallback_reason(
        asset,
        title_language=language,
        settings=_settings(),
        data_dir=_dir(),
        renditions=renditions,
    )
    # Without ``force`` this still queues a film whose own track hasn't been weighed against a download.
    note_caption_titles(
        [asset.rating_key], data_dir=_dir(), reason="play", force=has_unprepared_text(asset, data_dir=_dir())
    )
    try:
        from projectionist.engine.trickplay import note_trickplay_titles

        trickplay_on = bool(
            getattr(getattr(_settings(), "engine", None), "trickplay_enabled", True)
        )
        note_trickplay_titles(
            [asset.rating_key],
            data_dir=_dir(),
            reason="play",
            enabled=trickplay_on,
        )
    except Exception:  # noqa: BLE001
        logger.debug("trickplay enqueue on engine play skipped", exc_info=True)
    from projectionist.library.playback import resolve_episode_markers

    markers = resolve_episode_markers(_db(), _settings(), playable)
    session = open_engine_session(
        asset,
        profile,
        user_id=str(getattr(user, "id", "") or ""),
        title=str(playable.get("title") or ""),
        poster_url=str(playable.get("poster_url") or ""),
        backdrop_url=str(playable.get("backdrop_url") or ""),
        duration_ms=int(playable.get("duration_ms") or 0),
        view_offset_ms=offset,
        data_dir=_dir(),
        force_reason=force_reason,
        captions=[] if force_reason else renditions,
        source=source,
        ready_copy=_ready_copy(str(playable.get("rating_key") or key)),
        warm=bool(payload.preroll),
        media_type=str(playable.get("media_type") or ""),
        show_title=str(playable.get("show_title") or ""),
        season=playable.get("season"),
        episode=playable.get("episode"),
        next_episode=playable.get("next_episode"),
        markers=markers,
        show_rating_key=str(playable.get("show_rating_key") or ""),
    )
    _emit_open_events(session, user)
    return _session_body(session, user)


def _emit_open_events(session: Any, user: Any) -> None:
    """Record the open (or the hand-off to Plex). Never lets a logging error reach the play."""
    try:
        from projectionist.playback_log.events import emit_server_event, fallback_reason_code

        user_id = str(getattr(user, "id", "") or "")
        common = {"rating_key": session.rating_key, "profile_id": str(session.profile_id or "")}
        if session.playable:
            emit_server_event(
                _db(), session.session_id, user_id, "open", path="engine", plan=session.plan, **common
            )
        else:
            emit_server_event(
                _db(),
                session.session_id,
                user_id,
                "fallback",
                path="plex",
                reason=fallback_reason_code(str(session.reason or "")),
                message=str(session.reason or "")[:200],
                plan=session.plan,
                **common,
            )
    except Exception:  # noqa: BLE001
        logger.warning("could not record engine open event", exc_info=True)


def _emit_stop_event(session: Any, user: Any, position_ms: int) -> None:
    try:
        from projectionist.playback_log.events import emit_server_event

        emit_server_event(
            _db(),
            session.session_id,
            str(getattr(user, "id", "") or ""),
            "stop",
            path="engine" if session.playable else "plex",
            rating_key=session.rating_key,
            profile_id=str(session.profile_id or ""),
            position_ms=position_ms,
        )
    except Exception:  # noqa: BLE001
        logger.warning("could not record engine stop event", exc_info=True)


def _session_body(session: Any, user: Any, *, handoff: bool = False) -> dict[str, Any]:
    """Session read, including a preroll hand-off sample and a library switch."""
    from projectionist.engine.session import note_handoff

    if handoff:
        note_handoff(session)
    body = session.public()
    if session.library_fallback and not session.library_session_id:
        started = _start_library_fallback(session, user)
        if started:
            body = session.public()
            body["stream_url"] = started.get("stream_url") or ""
            body["library_session_id"] = session.library_session_id
    elif session.library_session_id:
        body["stream_url"] = (
            f"/api/library/playback/{session.library_session_id}/index.m3u8"
        )
    return body


def _start_library_fallback(session: Any, user: Any) -> Optional[dict[str, Any]]:
    """Start the library transcode at the resume point once the engine has given up."""
    from projectionist.library.playback import PlaybackError as LibraryPlaybackError
    from projectionist.library.playback import start_playback

    try:
        if int(session.view_offset_ms or 0) <= 0:
            started = start_playback(
                _db(),
                _settings(),
                rating_key=session.rating_key,
                user=user,
                start_over=True,
                parent_session_id=session.session_id,
            )
        else:
            started = start_playback(
                _db(),
                _settings(),
                rating_key=session.rating_key,
                user=user,
                offset_ms=int(session.view_offset_ms),
                parent_session_id=session.session_id,
            )
    except (LibraryPlaybackError, OSError) as error:
        logger.info(
            "warm start library fallback did not start for %s: %s",
            session.rating_key,
            error,
        )
        return None
    from projectionist.engine.warmup import set_step

    session.library_session_id = str(started.get("session_id") or "")
    set_step(session, "waiting_on_plex")
    return started


def _stop_library_fallback(session: Any, user: Any) -> None:
    if not session.library_session_id:
        return
    from projectionist.library.playback import PlaybackError as LibraryPlaybackError
    from projectionist.library.playback import get_session, stop_playback

    try:
        library = get_session(
            session.library_session_id,
            user_id=str(getattr(user, "id", "") or ""),
        )
        stop_playback(_db(), library)
    except (LibraryPlaybackError, OSError) as error:
        logger.info(
            "warm start library fallback did not stop for %s: %s",
            session.library_session_id,
            error,
        )


@router.get("/api/playback/warmup-lines")
def playback_warmup_lines(user=Depends(get_current_user_dep)) -> dict[str, Any]:
    """Versioned joke lines, one pool per playback step. Clients cache this."""
    del user
    from projectionist.engine.warmup import load_warmup_lines

    return load_warmup_lines()


@router.get("/api/playback/sessions/{session_id}")
def read_playback_session(
    session_id: str,
    handoff: bool = False,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    from projectionist.engine.session import get_engine_session

    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(session_id):
        native = get_service()
        owned = native.load_owned(session_id, user)
        return native.read(owned)
    try:
        session = get_engine_session(session_id, user_id=str(getattr(user, "id", "") or ""))
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    return _session_body(session, user, handoff=handoff)


# Saving a position: a progress report never writes after its session's stop.
_POSITION_LOCK = threading.Lock()


def _report_to_plex(session: Any, *, state: str, time_ms: int, duration_ms: int) -> None:
    """Engine plays have no Plex session: send Plex the timeline so it keeps watch state."""
    from projectionist.engine.plex_report import report_engine_progress_to_plex

    try:
        with session.report_lock:
            if session.closed and state != "stopped":
                return
            report_engine_progress_to_plex(
                session,
                db=_db(),
                settings=_settings(),
                state=state,
                time_ms=time_ms,
                # The title's real length: a remux in progress can report only what is encoded so far.
                duration_ms=int(getattr(session, "duration_ms", 0) or duration_ms or 0),
            )
    except Exception:  # noqa: BLE001 - Plex reporting must never break playback
        logger.debug("engine Plex timeline skipped", exc_info=True)


@router.post("/api/playback/sessions/{session_id}/progress")
def playback_session_progress(
    session_id: str,
    payload: PlaybackProgressBody,
    background_tasks: BackgroundTasks,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Write Continue Watching for an engine session. Does not touch a Plex transcode."""
    from projectionist.engine.session import get_engine_session, note_playback_progress
    from projectionist.library.playback import update_local_view_offset

    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(session_id):
        native = get_service()
        owned = native.load_owned(session_id, user)
        return native.progress(
            owned,
            time_ms=int(payload.time_ms),
            duration_ms=int(payload.duration_ms),
            state=payload.state,
            background=background_tasks,
        )
    try:
        session = get_engine_session(session_id, user_id=str(getattr(user, "id", "") or ""))
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    with _POSITION_LOCK:
        if not session.closed:
            note_playback_progress(session, int(payload.time_ms))
            update_local_view_offset(
                _db(),
                session.rating_key,
                int(payload.time_ms),
                int(payload.duration_ms),
                user_id=str(getattr(user, "id", "") or "") or session.user_id,
            )
            background_tasks.add_task(
                _report_to_plex,
                session,
                state=payload.state,
                time_ms=int(payload.time_ms),
                duration_ms=int(payload.duration_ms),
            )
    return {
        "ok": True,
        "session_id": session.session_id,
        "plan": session.plan,
        "reason": session.reason,
    }


@router.post("/api/playback/sessions/{session_id}/first-frame")
def record_playback_first_frame(
    session_id: str,
    payload: FirstFrameBody,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Remember whether a try showed a picture. Other plans are not stored.

    The title and profile come from the session, so a client cannot write a
    different pair. A client that cannot report yet may omit the call.
    """
    from projectionist.engine.session import get_engine_session
    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(session_id):
        native = get_service()
        owned = native.load_owned(session_id, user)
        return native.first_frame(owned, bool(payload.arrived))
    from projectionist.engine.tries import record_first_frame

    try:
        session = get_engine_session(session_id, user_id=str(getattr(user, "id", "") or ""))
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    stored = session.plan == "try"
    if stored:
        record_first_frame(
            _dir(),
            rating_key=session.rating_key,
            profile_id=session.profile_id,
            arrived=bool(payload.arrived),
        )
    return {
        "ok": True,
        "stored": stored,
        "arrived": bool(payload.arrived),
        "rating_key": session.rating_key,
        "profile": session.profile_id,
    }


class StopSessionBody(BaseModel):
    # Why the player left the engine (its first-frame fallback). Logged only.
    reason: str = Field(default="", max_length=500)
    # The last position, saved before the session closes. Leave out to keep the saved one.
    time_ms: Optional[int] = Field(default=None, ge=0)
    duration_ms: int = Field(default=0, ge=0)


class PlaybackQualityBody(BaseModel):
    quality: str = "original"
    offset_ms: Optional[int] = Field(default=None, ge=0)
    offset_sec: Optional[float] = Field(default=None, ge=0)


class EngineAudioPayload(BaseModel):
    audio_stream_id: str = Field(default="", min_length=1, max_length=64)
    # Where the player is. Without it a native session restarts at the last saved place.
    offset_ms: Optional[int] = Field(default=None, ge=0)


@router.post("/api/playback/sessions/{session_id}/audio")
def select_playback_session_audio(
    session_id: str,
    payload: EngineAudioPayload,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Select an engine audio track and start on-demand transcoding when needed."""
    from projectionist.engine.session import get_engine_session, select_engine_audio

    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(session_id):
        native = get_service()
        owned = native.load_owned(session_id, user)
        return native.set_audio(owned, payload.audio_stream_id, payload.offset_ms)
    try:
        session = get_engine_session(session_id, user_id=str(getattr(user, "id", "") or ""))
        return select_engine_audio(session, payload.audio_stream_id)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error


def _log_line(text: str, *, limit: int = 200) -> str:
    """One printable line: no newlines or control characters in the log."""
    cleaned = "".join(ch if ch.isprintable() else " " for ch in str(text or ""))
    return " ".join(cleaned.split())[:limit]


@router.post("/api/playback/sessions/{session_id}/stop")
def close_playback_session(
    session_id: str,
    background_tasks: BackgroundTasks,
    body: Optional[StopSessionBody] = None,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    from projectionist.engine.session import get_engine_session, note_playback_progress, stop_engine_session
    from projectionist.library.playback import update_local_view_offset

    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(session_id):
        native = get_service()
        owned = native.load_owned(session_id, user)
        return native.stop(owned, time_ms=body.time_ms if body else None, background=background_tasks)
    try:
        session = get_engine_session(session_id, user_id=str(getattr(user, "id", "") or ""))
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    reason = _log_line(body.reason if body else "")
    if reason:
        logger.info(
            "engine session %s (title %s, plan %s) left by the player: %s",
            session.session_id,
            session.rating_key,
            getattr(session, "plan", ""),
            reason,
        )
    with _POSITION_LOCK:
        session.closed = True
        if body and body.time_ms is not None:
            note_playback_progress(session, body.time_ms)
            update_local_view_offset(
                _db(),
                session.rating_key,
                body.time_ms,
                body.duration_ms or int(getattr(session, "duration_ms", 0) or 0),
                user_id=str(getattr(user, "id", "") or "") or session.user_id,
            )
    _stop_library_fallback(session, user)
    stopped_offset_ms = int(session.view_offset_ms or 0)
    # Tear down ffmpeg and drop session ownership BEFORE contacting Plex so a slow
    # Plex timeline call never delays teardown or opens a duplicate-stop race.
    result = stop_engine_session(session)
    _emit_stop_event(session, user, stopped_offset_ms)
    background_tasks.add_task(
        _report_to_plex,
        session,
        state="stopped",
        time_ms=stopped_offset_ms,
        duration_ms=0,
    )
    return result


@router.post("/api/playback/sessions/{session_id}/quality")
def switch_playback_session_quality(
    session_id: str,
    payload: PlaybackQualityBody,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Switch an engine session's quality ceiling (or back to Original) at the current offset."""
    from projectionist.engine.session import (
        get_engine_session,
        switch_engine_session_quality,
    )

    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(session_id):
        native = get_service()
        owned = native.load_owned(session_id, user)
        if payload.offset_ms is not None:
            native_offset: Optional[int] = int(payload.offset_ms)
        elif payload.offset_sec is not None:
            native_offset = max(0, int(round(float(payload.offset_sec) * 1000)))
        else:
            native_offset = None
        return native.set_quality(owned, payload.quality, native_offset)
    try:
        session = get_engine_session(session_id, user_id=str(getattr(user, "id", "") or ""))
        if payload.offset_ms is not None:
            offset_ms: Optional[int] = int(payload.offset_ms)
        elif payload.offset_sec is not None:
            offset_ms = max(0, int(round(float(payload.offset_sec) * 1000)))
        else:
            offset_ms = None
        switch_engine_session_quality(
            session,
            quality=payload.quality,
            offset_ms=offset_ms,
        )
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    return _session_body(session, user)


@router.get("/api/playback/sessions/{session_id}/{token}/{asset_path:path}")
def playback_session_media(session_id: str, token: str, asset_path: str):
    """Playlist and segments. The token in the path is the credential."""
    from fastapi.responses import FileResponse, Response

    from projectionist.engine.remux import kept_caption
    from projectionist.engine.session import (
        note_session_media,
        resolve_session_file,
        session_for_token,
    )
    from projectionist.playback.routes import media_response, native_session_id

    if native_session_id(session_id):
        return media_response(session_id, token, asset_path)
    try:
        session = session_for_token(session_id, token)
        note_session_media(session, asset_path)
        caption = kept_caption(session.directory, asset_path) if session.directory is not None else None
        path = resolve_session_file(session, asset_path) if caption is None else Path(asset_path)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    media_type = "application/octet-stream"
    headers: dict[str, str] = {}
    if path.suffix == ".m3u8":
        media_type = "application/vnd.apple.mpegurl"
        headers["Cache-Control"] = "no-store"
    elif path.suffix == ".m4s":
        media_type = "video/iso.segment"
        headers["Cache-Control"] = "private, max-age=3600, immutable"
    elif path.suffix == ".mp4":
        media_type = "video/mp4"
        headers["Cache-Control"] = "private, max-age=3600, immutable"
    elif path.suffix == ".vtt":
        media_type = "text/vtt"
        headers["Cache-Control"] = "private, max-age=3600, immutable"
    if caption is not None:
        return Response(content=caption, media_type=media_type, headers=headers)
    return FileResponse(path, media_type=media_type, filename=path.name, headers=headers)


class PlayabilityPayload(BaseModel):
    """Optional browser profile. The same object a session already accepts."""

    profile: Any = None


class EngineSettingPayload(BaseModel):
    play_through_projectionist: bool = False


class QualityCeilingPayload(BaseModel):
    quality_ceiling: str = ""


class QualityTargetPayload(BaseModel):
    rating_key: str = ""


class CopyRequestPayload(BaseModel):
    rating_key: str = ""


class CopiesPayload(BaseModel):
    """The overnight switch (unchanged when left out) and the disk budget for copies."""

    overnight: Optional[bool] = None
    budget_gib: float = 200


@router.get("/api/playback/playability")
def get_playability_report(
    view: str = "",
    profile: str = "",
    tier: str = "",
    limit: int = 40,
    offset: int = 0,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """The last library playability report. Owner only.

    ``view=progress`` is what Settings polls while a walk is running: shares
    and counts, without the per-profile title rows. ``above_target`` is the
    list of titles above the quality ceiling, including each file path.
    ``profile`` and ``tier`` together return one page of tier rows. The saved
    report still holds every title and does not store file paths.
    """
    del user
    from projectionist.engine.playability import (
        load_playability_report,
        playability_progress,
        playability_title_page,
    )

    report = load_playability_report(_dir())
    if str(profile or "") and str(tier or ""):
        return playability_title_page(
            report,
            profile=profile,
            tier=tier,
            limit=limit,
            offset=offset,
        )
    if str(view or "") == "progress":
        body = playability_progress(report)
    else:
        body = dict(report)
    body["quality_ceiling"] = _quality_ceiling()
    body["above_target"] = _above_target(report)
    return body


@router.post("/api/playback/playability")
def refresh_playability_report(
    payload: PlayabilityPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """Dry-run the planner across the library and store the report.

    A profile name limits the run to that named profile. A profile object is
    this browser, kept beside the named profiles. Nothing is transcoded.
    """
    del user
    from projectionist.engine.playability import (
        PlayabilityProfileError,
        profiles_for_report,
        request_owner_report,
    )

    try:
        profiles = profiles_for_report(payload.profile)
    except PlayabilityProfileError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return request_owner_report(
        _db(),
        _settings(),
        _dir(),
        profiles=profiles,
        locate=lambda key: describe_title(_settings(), _db(), _dir(), key, background=True),
    )


@router.get("/api/playback/engine-setting")
def get_engine_setting(user=Depends(require_role("owner"))) -> dict[str, Any]:
    del user
    return {
        "play_through_projectionist": bool(_settings().engine.play_through_projectionist),
    }


@router.put("/api/playback/engine-setting")
def put_engine_setting(
    payload: EngineSettingPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """Household switch for the web player. The next play picks it up. No restart."""
    del user
    from dataclasses import asdict

    existing = _settings()
    current = asdict(existing.engine)
    current["play_through_projectionist"] = bool(payload.play_through_projectionist)
    updated = Settings.from_mapping({**asdict(existing), "engine": current})
    save_settings(_dir(), updated)
    return {
        "play_through_projectionist": bool(updated.engine.play_through_projectionist),
    }


def _quality_ceiling() -> str:
    from projectionist.engine.quality import normalize_quality_ceiling

    return normalize_quality_ceiling(getattr(_settings().engine, "quality_ceiling", ""))


def _title_path(rating_key: str) -> str:
    from projectionist.engine.source import read_location

    saved = read_location(_dir() / "engine" / "probes", rating_key)
    if not isinstance(saved, dict):
        return ""
    return str(saved.get("local_path") or saved.get("source_path") or "")


def _above_target(report: dict[str, Any]) -> dict[str, Any]:
    from projectionist.engine.quality import above_quality_target, load_replaced_titles

    return above_quality_target(
        report,
        ceiling=_quality_ceiling(),
        replaced=load_replaced_titles(_dir()),
        paths={
            str(row.get("rating_key") or ""): _title_path(str(row.get("rating_key") or ""))
            for block in report.get("profiles") or []
            if isinstance(block, dict)
            for row in block.get("titles") or []
            if isinstance(row, dict) and str(row.get("rating_key") or "")
        },
    )


def _save_quality_ceiling(ceiling: str) -> str:
    from dataclasses import asdict

    existing = _settings()
    current = asdict(existing.engine)
    current["quality_ceiling"] = ceiling
    updated = Settings.from_mapping({**asdict(existing), "engine": current})
    save_settings(_dir(), updated)
    return str(updated.engine.quality_ceiling)


@router.get("/api/playback/quality-ceiling")
def get_quality_ceiling(user=Depends(require_role("owner"))) -> dict[str, Any]:
    """The household quality ceiling. Owner only. Default 1080p."""
    del user
    return {"quality_ceiling": _quality_ceiling()}


@router.put("/api/playback/quality-ceiling")
def put_quality_ceiling(
    payload: QualityCeilingPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """Save the ceiling. The next playability read uses it. No restart."""
    del user
    from projectionist.engine.quality import parse_quality_ceiling

    try:
        ceiling = parse_quality_ceiling(payload.quality_ceiling)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"quality_ceiling": _save_quality_ceiling(ceiling)}


@router.post("/api/playback/quality-target/copy")
def copy_for_quality_target(
    payload: QualityTargetPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """Queue one 1080p copy on the existing overnight path. Does not encode the library."""
    del user
    from projectionist.engine.copies import remember_copy_request
    from projectionist.engine.playability import load_playability_report

    try:
        key = validate_rating_key(payload.rating_key)
        remember_copy_request(_dir(), key)
    except (PlaybackError, ValueError) as error:
        detail = getattr(error, "message", None) or str(error)
        status = int(getattr(error, "status_code", 400) or 400)
        raise HTTPException(status_code=status, detail=detail) from error
    message = "Queued a 1080p copy for the overnight pass."
    if not bool(getattr(_settings().engine, "overnight_copies", False)):
        message = "Queued a 1080p copy. Turn on Make copies overnight for it to be made."
    return {
        "rating_key": key,
        "requested": True,
        "message": message,
        "above_target": _above_target(load_playability_report(_dir())),
    }


@router.post("/api/playback/quality-target/replaced")
def mark_quality_target_replaced(
    payload: QualityTargetPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """The title is replaced, so it is no longer above the quality target."""
    del user
    from projectionist.engine.playability import load_playability_report
    from projectionist.engine.quality import mark_title_replaced

    try:
        key = validate_rating_key(payload.rating_key)
        mark_title_replaced(_dir(), key)
    except (PlaybackError, ValueError) as error:
        detail = getattr(error, "message", None) or str(error)
        status = int(getattr(error, "status_code", 400) or 400)
        raise HTTPException(status_code=status, detail=detail) from error
    return {
        "rating_key": key,
        "replaced": True,
        "above_target": _above_target(load_playability_report(_dir())),
    }


def _ready_copy(rating_key: str):
    """A finished copy kept beside the original."""
    from projectionist.engine.beside_copies import ready_asset

    return ready_asset(_dir(), rating_key)


def _library_write_problem() -> str:
    """One sentence when every library folder this server can see is read-only."""
    settings = _settings()
    roots = [getattr(settings, "movies_root", ""), getattr(settings, "tv_root", "")]
    for row in list(getattr(settings.engine, "path_mappings", []) or []):
        if isinstance(row, dict):
            roots.append(row.get("container_prefix") or row.get("to"))
    seen = [Path(str(raw).strip()) for raw in roots if str(raw or "").strip()]
    seen = [path for path in seen if path.is_dir()]
    if seen and not any(os.access(path, os.W_OK) for path in seen):
        return "Projectionist can only read your library folders. Give it write access to save copies there."
    return ""


def _copy_titles() -> list[dict[str, Any]]:
    from projectionist.engine.playability import load_playability_report

    report = load_playability_report(_dir())
    ahead = report.get("copy_ahead") if isinstance(report, dict) else None
    rows = ahead.get("titles") if isinstance(ahead, dict) else None
    return [row for row in rows or [] if isinstance(row, dict)]


@router.post("/api/playback/copies/requests")
def request_copy(payload: CopyRequestPayload, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    """Remember a title for the overnight copy pass. Does not start an encode."""
    del user
    from projectionist.engine.copies import remember_copy_request
    from projectionist.library.playback import PREPARE_FOR_SCREEN

    try:
        key = validate_rating_key(payload.rating_key)
        saved = remember_copy_request(_dir(), key)
    except (PlaybackError, ValueError) as error:
        detail = getattr(error, "message", None) or str(error)
        status = int(getattr(error, "status_code", 400) or 400)
        raise HTTPException(status_code=status, detail=detail) from error
    return {"rating_key": key, "requested": True, "rating_keys": saved, "message": PREPARE_FOR_SCREEN}


@router.get("/api/playback/copies")
def get_copies(user=Depends(require_role("owner"))) -> dict[str, Any]:
    """The overnight switch, the queue, the space used, and each copy. No source paths."""
    del user
    from projectionist.engine.copies import describe_copies

    engine = _settings().engine
    view = describe_copies(_copy_titles(), _dir(), budget_bytes=int(engine.copy_budget_bytes))
    view["overnight"] = bool(engine.overnight_copies)
    from projectionist.engine.beside_copies import list_copies

    beside = list_copies(_dir())
    view["beside"] = {
        "used_bytes": sum(int(row["size_bytes"]) for row in beside),
        "copies": beside,
    }
    return view


@router.put("/api/playback/copies")
def put_copies(payload: CopiesPayload, user=Depends(require_role("owner"))) -> dict[str, Any]:
    """Save the overnight switch and the disk budget."""
    del user
    from dataclasses import asdict

    from projectionist.engine.copies import DEFAULT_BUDGET_BYTES

    if payload.overnight:
        problem = _library_write_problem()
        if problem:
            raise HTTPException(status_code=400, detail=problem)
    try:
        gib = float(payload.budget_gib)
    except (TypeError, ValueError):
        gib = 0
    if gib <= 0:
        raise HTTPException(status_code=400, detail="The disk budget has to be greater than zero.")
    budget = int(gib * 1024 * 1024 * 1024)
    if budget <= 0:
        budget = DEFAULT_BUDGET_BYTES
    existing = _settings()
    current = asdict(existing.engine)
    if payload.overnight is not None:
        current["overnight_copies"] = payload.overnight
    current["copy_budget_bytes"] = budget
    updated = Settings.from_mapping({**asdict(existing), "engine": current})
    save_settings(_dir(), updated)
    return get_copies(user=None)


@router.delete("/api/playback/copies/{rating_key}")
def delete_copy(rating_key: str, user=Depends(require_role("owner"))) -> dict[str, Any]:
    """Remove one ready copy. The source file stays where it is."""
    del user
    from projectionist.engine.beside_copies import remove as remove_beside

    try:
        key = validate_rating_key(rating_key)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    try:
        remove_beside(_dir(), key, even_in_use=True)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return get_copies(user=None)


_STRICT_INDEX_RE = None


def _parse_nonneg_index(raw: str) -> int:
    global _STRICT_INDEX_RE
    if _STRICT_INDEX_RE is None:
        import re

        _STRICT_INDEX_RE = re.compile(r"^\d{1,6}$")
    text = str(raw or "").strip()
    if not _STRICT_INDEX_RE.fullmatch(text):
        raise HTTPException(status_code=400, detail="Thumbnail index is not valid.")
    return int(text)


def _resolve_thumbs_session(session_id: str, user: Any) -> tuple[str, str, str]:
    """Resolve either a Plex library playback session or an Engine session.

    Returns ``(rating_key, part_id, plex_indexes)`` after verifying session
    existence and user ownership.
    """
    from projectionist.engine.session import get_engine_session
    from projectionist.library.playback import get_session, validate_session_id

    try:
        sid = validate_session_id(session_id)
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error

    from projectionist.playback.routes import get_service, native_session_id

    if native_session_id(sid):
        native = get_service().load_owned(sid, user)
        return (str(native.rating_key), "", "")
    uid = str(getattr(user, "id", "") or "")
    try:
        plex_session = get_session(sid, user_id=uid)
        return (
            str(plex_session.rating_key),
            str(getattr(plex_session, "part_id", "") or ""),
            str(getattr(plex_session, "plex_indexes", "") or ""),
        )
    except PlaybackError as error:
        if error.status_code == 403:
            raise HTTPException(status_code=403, detail=error.message) from error

    try:
        engine_session = get_engine_session(sid, user_id=uid)
        return (str(engine_session.rating_key), "", "")
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error


@router.get("/api/playback/{session_id}/thumbs")
@router.get("/api/playback/{session_id}/thumbs/index.json")
def get_playback_thumbs_index(
    session_id: str,
    user=Depends(get_current_user_dep),
) -> dict[str, Any]:
    """Scrubber thumbnail index for an active Plex or Engine playback session."""
    from projectionist.engine.trickplay import (
        ensure_plex_bif,
        load_trickplay_manifest,
        note_trickplay_titles,
        public_thumbs_index,
    )

    rating_key, part_id, plex_indexes = _resolve_thumbs_session(session_id, user)
    data_dir = _dir()
    settings = _settings()
    manifest = load_trickplay_manifest(data_dir, rating_key)
    if manifest is None:
        manifest = ensure_plex_bif(
            settings,
            data_dir,
            rating_key,
            part_id=part_id,
            plex_indexes=plex_indexes,
        )
    if manifest is None:
        trickplay_on = bool(getattr(getattr(settings, "engine", None), "trickplay_enabled", True))
        note_trickplay_titles([rating_key], data_dir=data_dir, reason="play", enabled=trickplay_on)
    return public_thumbs_index(manifest, session_id)


@router.get("/api/playback/{session_id}/thumbs/sheet/{sheet_index}.jpg")
def get_playback_thumbs_sheet(
    session_id: str,
    sheet_index: str,
    user=Depends(get_current_user_dep),
):
    """Serve one cached 10×10 JPEG sprite sheet for an active playback session."""
    from fastapi.responses import FileResponse

    from projectionist.engine.trickplay import read_sprite_sheet

    rating_key, _part_id, _indexes = _resolve_thumbs_session(session_id, user)
    idx = _parse_nonneg_index(sheet_index)
    sheet_path = read_sprite_sheet(_dir(), rating_key, idx)
    if sheet_path is None:
        raise HTTPException(status_code=404, detail="Thumbnail sheet not available.")
    return FileResponse(
        sheet_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/api/playback/{session_id}/thumbs/{frame_index}.jpg")
def get_playback_thumbs_frame(
    session_id: str,
    frame_index: str,
    user=Depends(get_current_user_dep),
):
    """Serve one JPEG frame from a cached Plex BIF archive for an active session."""
    from fastapi.responses import Response

    from projectionist.engine.trickplay import read_bif_frame

    rating_key, _part_id, _indexes = _resolve_thumbs_session(session_id, user)
    idx = _parse_nonneg_index(frame_index)
    chunk = read_bif_frame(_dir(), rating_key, idx)
    if chunk is None:
        raise HTTPException(status_code=404, detail="Thumbnail frame not available.")
    return Response(
        content=chunk,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


def register_engine_routes(
    app,
    *,
    settings_factory: Callable[[], Settings],
    db_factory: Callable[[], Any],
    data_dir: Path,
) -> None:
    """Attach the playback-engine router. Call once from the app factory."""
    global _settings_factory, _db_factory, _data_dir
    _settings_factory = settings_factory
    _db_factory = db_factory
    _data_dir = Path(data_dir)
    app.include_router(router)
    from projectionist.playback.routes import router as native_router

    app.include_router(native_router)
