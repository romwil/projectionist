"""The one session route family when ``features.native_play`` is on.

``POST /api/playback/sessions`` and its children (engine routes) hand native
work to ``NativePlayService``; this router adds the session-only children
(seek, subtitles, ping, stats) and the owner's session list. The legacy
``/api/library/playback/*`` routes become a thin shim onto the same service
(``web/playback_routes.py``) for clients that have not moved yet.

With the switch off, nothing here is reached: the engine and library routes
answer exactly as before, and the new children answer 404.

Every session route refuses a session that is not the caller's (403). Media
URLs carry the session's media token instead of a bearer header (AirPlay and
PiP need that); a wrong token is a 404.
"""

from __future__ import annotations

import hmac
import logging
import re
import threading
import weakref
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from projectionist.engine.late_sound import first_audio_index, sound_is_late
from projectionist.engine.prepared_file import read_pieces
from projectionist.library.cached_art import player_art
from projectionist.playback.backends.base import content_type_for, safe_child
from projectionist.playback.backends.prepared import PreparedBackend, audio_number, prepared_choice, prepared_segment
from projectionist.playback.folders import remove_session_folder, sessions_root
from projectionist.playback.opus_header import with_playable_opus
from projectionist.playback.playlist import (
    compose_master,
    compose_media,
    caption_track_id,
    epoch_captions,
    epoch_origin_ms,
    find_run,
    measured_peak_bps,
    renditions_for,
)
from projectionist.playback.session import (
    END_OF_CHAIN_MESSAGE,
    EndOfChain,
    PlanStep,
    PlaybackSession,
    SessionEnded,
    SessionRuntime,
    new_session,
    playlist_segment_count,
    read_run_playlist,
)
from projectionist.playback.store import SessionNotFound, SessionStore
from projectionist.playback.wake import DiskWaker
from projectionist.privacy.schema import strip_plex_token_from_url
from projectionist.web.auth import get_current_user_dep, require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["playback-session"])

# Subtitle tracks kept in memory per session: the one in use, and the one before a seek.
KEPT_CAPTION_TRACKS = 2
# How long a media playlist request waits for the first segment of a run.
FIRST_SEGMENT_WAIT_S = 30.0
# A player often asks for the next segment a moment before the packer writes it.
# Waiting turns that race into a play; a 404 is what the player records as fragLoadError.
SEGMENT_WAIT_S = 8.0
# How long a play waits for a sleeping disk before it starts anyway.
DISK_WAIT_S = 20.0
# The next episode is made ready only once this one has played this long: making a
# copy at the same moment slows the start, and a play given up on needs no next one.
SETTLED_AFTER_S = 60.0
# A player's report and its stop give the save this long, then answer. The save goes on.
REPORT_WAIT_S = 0.25
STOP_WAIT_S = 1.0
CLIENTS = ("web", "appletv", "iphone", "ipad", "mac")
_EPOCH = re.compile(r"^e(\d+)$")
_RUN = re.compile(r"^r(\d+)$")
NOT_YOURS = "This playback session belongs to someone else."
NOT_FOUND = "Playback session is not valid."


def native_play_on(settings: Any) -> bool:
    return bool(getattr(getattr(settings, "features", None), "native_play", False))


def _convert_quality(session: PlaybackSession) -> str:
    """The step this play converts to when nobody chose one. Set when it was opened."""
    from projectionist.engine.quality import DEFAULT_CONVERT_QUALITY, quality_step_by_id

    wanted = str((session.info or {}).get("convert_quality") or "")
    return wanted if quality_step_by_id(wanted) else DEFAULT_CONVERT_QUALITY


def normalize_client(raw: Any) -> str:
    value = str(raw or "").strip().lower()
    return value if value in CLIENTS else "web"


@dataclass
class _Context:
    """What a session's backends and playlists need that is not worth saving."""

    asset: Any
    profile: Any
    ready_copy: Any = None
    captions: list[Any] = field(default_factory=list)
    user: Any = None
    item: dict[str, Any] = field(default_factory=dict)
    reporter: Any = field(default_factory=lambda: SimpleNamespace(plex_reported_at=0.0))


class NativePlayService:
    def __init__(
        self,
        *,
        db_factory: Callable[[], Any],
        settings_factory: Callable[[], Any],
        data_dir: Path,
        backend_factory: Optional[Callable[[PlaybackSession, PlanStep, "_Context"], Any]] = None,
        context_loader: Optional[Callable[[PlaybackSession], "_Context"]] = None,
        clock: Callable[[], float] = time.time,
        first_segment_wait_s: float = FIRST_SEGMENT_WAIT_S,
        segment_wait_s: Optional[float] = None,
        prewarmer: Any = None,
    ) -> None:
        self._db = db_factory
        self._settings = settings_factory
        self.data_dir = Path(data_dir)
        self._make_backend = backend_factory or self._default_backend
        self._load_context = context_loader or self._default_context
        self.clock = clock
        self.first_segment_wait_s = float(first_segment_wait_s)
        self.segment_wait_s = (
            float(segment_wait_s)
            if segment_wait_s is not None
            else (0.0 if self.first_segment_wait_s <= 0 else SEGMENT_WAIT_S)
        )
        self.store = SessionStore(self._db())
        self.runtime = SessionRuntime(
            self.store,
            self._factory,
            emit=self._emit,
            on_end_of_chain=self._queue_copy,
            clock=clock,
        )
        self._contexts: dict[str, _Context] = {}
        self._captions: dict[str, OrderedDict[tuple[int, str, Optional[int]], dict[str, str]]] = {}
        self._pause_copies: set[str] = set()
        self._lock = threading.RLock()
        # Saving a position: a progress report never writes after its session's stop.
        self._position_lock = threading.Lock()
        # Plex reports by session id. An entry goes once nobody is reporting.
        self._report_locks: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()
        if prewarmer is None:
            from projectionist.playback.prewarm import Prewarmer

            prewarmer = Prewarmer(data_dir=self.data_dir, settings_factory=settings_factory, db_factory=db_factory)
        self.prewarmer = prewarmer
        self.waker: Any = DiskWaker()
        self._preparing: set[str] = set()
        # Session id -> when it was first seen playing; None once the next episode was asked for.
        self._playing_since: dict[str, Optional[float]] = {}
        # Session id -> when its start began, until its first segment is there.
        self._starting_since: dict[str, float] = {}

    # --- folders ----------------------------------------------------------
    def session_root(self, session_id: str) -> Path:
        return sessions_root(self.data_dir) / session_id

    # --- backends ---------------------------------------------------------
    def _factory(self, session: PlaybackSession, step: PlanStep) -> Any:
        context = self.context(session)
        backend = self._make_backend(session, step, context)
        configure = getattr(backend, "configure", None)
        if callable(configure):
            configure(quality=session.quality, audio_id=session.audio_id)
        return backend

    def _default_backend(self, session: PlaybackSession, step: PlanStep, context: _Context) -> Any:
        from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg
        from projectionist.playback.backends.file import CopyBackend, FileBackend
        from projectionist.playback.backends.plex import PlexBackend

        workdir = self.session_root(session.id) / "runs"
        if step.kind == "copy" and prepared_choice(context.ready_copy) is not None:
            return PreparedBackend(context.ready_copy, workdir=workdir, holder=session.id)
        ffmpeg = resolve_ffmpeg() or ""
        if step.kind == "plex":
            return PlexBackend(
                context.item or {"rating_key": session.rating_key},
                context.user,
                context.profile.as_public() if hasattr(context.profile, "as_public") else context.profile,
                quality=session.quality,
                db=self._db(),
                settings=self._settings(),
                workdir=workdir,
                ffmpeg=ffmpeg or "ffmpeg",
                parent_session_id=session.id,
            )
        if not ffmpeg:
            raise FileNotFoundError("ffmpeg is not available")
        if step.kind == "copy":
            return CopyBackend(
                context.ready_copy, context.profile, workdir=workdir, ffmpeg=ffmpeg, plan=step.plan, holder=session.id
            )
        return FileBackend(
            context.asset,
            context.profile,
            step.plan,
            ffmpeg=ffmpeg,
            workdir=workdir,
            convert_quality=_convert_quality(session),
        )

    def context(self, session: PlaybackSession) -> _Context:
        with self._lock:
            context = self._contexts.get(session.id)
            if context is None:
                context = self._load_context(session)
                self._contexts[session.id] = context
            return context

    def _default_context(self, session: PlaybackSession) -> _Context:
        """After a restart: locate the title again for this member and profile."""
        from projectionist.engine.captions import prepare_webvtt_renditions
        from projectionist.engine.profiles import profile_from_mapping
        from projectionist.engine.routes import _ready_copy, describe_title, household_media_source
        from projectionist.library.subtitle_cache import title_subtitle_context

        settings, db = self._settings(), self._db()
        row = db.get_user(session.user_id) if hasattr(db, "get_user") else None
        user = SimpleNamespace(
            id=session.user_id,
            is_youth=bool(row["is_youth"]) if row is not None and "is_youth" in row.keys() else False,
            role=str(row["role"]) if row is not None and "role" in row.keys() else "member",
        )
        source = household_media_source(settings, db)
        asset = describe_title(settings, db, self.data_dir, session.rating_key, source=source)
        language = str(title_subtitle_context(db, asset.rating_key).get("original_language") or "")
        captions = prepare_webvtt_renditions(asset, title_language=language, settings=settings, data_dir=self.data_dir)
        return _Context(
            asset=asset,
            profile=profile_from_mapping(session.profile) if session.profile else None,
            ready_copy=_ready_copy(session.rating_key),
            captions=list(captions or []),
            user=user,
            item={"rating_key": session.rating_key},
        )

    # --- events -----------------------------------------------------------
    def _emit(self, session: PlaybackSession, kind: str, **detail: Any) -> None:
        try:
            from projectionist.playback_log.events import emit_server_event

            path = str(detail.pop("path", "") or "")
            position = detail.pop("position_ms", None)
            value_ms = detail.pop("value_ms", None)
            emit_server_event(
                self._db(),
                session.id,
                session.user_id,
                kind,
                path=path,
                rating_key=session.rating_key,
                profile_id=session.profile_id,
                value_ms=value_ms,
                **({"position_ms": position} if position is not None else {}),
                **detail,
            )
        except Exception:  # noqa: BLE001
            logger.warning("could not record native play event %s", kind, exc_info=True)

    def _queue_copy(self, session: PlaybackSession) -> None:
        try:
            from projectionist.engine.copies import remember_copy_request

            remember_copy_request(self.data_dir, session.rating_key, first=True)
        except (OSError, ValueError):
            logger.info("could not queue %s for a copy", session.rating_key, exc_info=True)

    # --- reading ------------------------------------------------------------
    def load_owned(self, session_id: str, user: Any) -> PlaybackSession:
        try:
            session = self.store.load(str(session_id or ""))
        except SessionNotFound as error:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from error
        if str(getattr(user, "id", "") or "") != session.user_id:
            raise HTTPException(status_code=403, detail=NOT_YOURS)
        return session

    def owns(self, session_id: str) -> bool:
        """True when ``session_id`` is a native session (open or closed)."""
        try:
            self.store.load(str(session_id or ""))
        except SessionNotFound:
            return False
        return True

    def body(self, session: PlaybackSession) -> dict[str, Any]:
        from projectionist.engine.quality import build_quality_metadata
        from projectionist.library.playback import should_resume_from_offset

        step = session.step
        info = dict(session.info or {})
        context = self._contexts.get(session.id)
        probe = getattr(getattr(context, "asset", None), "probe", None)
        streams = list(getattr(probe, "streams", []) or [])
        video = next((s for s in streams if s.codec_type == "video"), None)
        audio_tracks = [
            {
                "id": str(s.index),
                "language": str(s.language or ""),
                "channels": int(s.channels or 0),
                "codec": str(s.codec or ""),
                "title": str(s.title or ""),
                "default": bool(s.default),
                "selected": str(s.index) == str(session.audio_id or "")
                or (not session.audio_id and s is next((a for a in streams if a.codec_type == "audio"), None)),
            }
            for s in streams
            if s.codec_type == "audio"
        ]
        subtitle_tracks = [
            caption.to_public_dict() for caption in (context.captions if context else []) if hasattr(caption, "to_public_dict")
        ] or list(info.get("subtitle_tracks") or [])
        delivery = "transcode" if (step and step.plan == "transcode") or session.quality != "original" else (
            "direct" if step and step.plan == "direct" else "remux"
        )
        opened_at_ms = int(info.get("opened_position_ms") or 0)
        master = session.master_url() if session.state != "stopped" else ""
        return {
            "session_id": session.id,
            "native": True,
            "rating_key": session.rating_key,
            "client": session.client,
            "state": self.public_state(session),
            "playable": session.state != "stopped",
            "position_ms": int(session.position_ms),
            "start_offset_ms": int(session.epoch_origin_ms()),
            "version": int(session.epoch),
            "master_url": master,
            "playlist_url": master,
            "stream_url": master,
            "backend": step.kind if step else "",
            "plan": step.plan if step else "",
            "reason": step.reason if step else session.error or END_OF_CHAIN_MESSAGE,
            "error": session.error,
            "swaps": list(session.swaps),
            "quality": build_quality_metadata(
                current=session.quality,
                source_width=int(getattr(video, "width", 0) or 0),
                source_height=int(getattr(video, "height", 0) or 0),
                source_hdr=str(getattr(video, "hdr", "") or ""),
                delivery=delivery,
                source_bitrate_kbps=int((getattr(probe, "bitrate", 0) or 0) / 1000),
            ),
            "title": str(info.get("title") or ""),
            # A play opened before 1.59.7 may still hold Plex's own address, token and all.
            "poster_url": strip_plex_token_from_url(info.get("poster_url") or ""),
            "backdrop_url": strip_plex_token_from_url(info.get("backdrop_url") or ""),
            "duration_ms": int(session.duration_ms or 0),
            "view_offset_ms": opened_at_ms,
            "can_resume": bool(info.get("can_resume", should_resume_from_offset(opened_at_ms))),
            "media_type": str(info.get("media_type") or ""),
            "show_title": str(info.get("show_title") or ""),
            "season": info.get("season"),
            "episode": info.get("episode"),
            "next_episode": info.get("next_episode"),
            "markers": info.get("markers") or {"intro": None, "credits": None},
            "show_rating_key": str(info.get("show_rating_key") or ""),
            "profile": session.profile_id,
            "audio_tracks": audio_tracks,
            "selected_audio_stream_id": str(session.audio_id or ""),
            "subtitle_tracks": subtitle_tracks,
            "selected_subtitle_id": session.subtitle_id,
        }

    @staticmethod
    def public_state(session: PlaybackSession) -> str:
        """The engine contract clients already know: ``starting`` until the current run
        has a segment, then ``ready``; ``stopped`` at the end. Failovers stay ``ready``
        once the epoch has played (the frozen run's segments are still in the playlist)."""
        if session.state == "stopped":
            return "stopped"
        for run in session.epoch_runs():
            if playlist_segment_count(read_run_playlist(run)):
                return "ready"
        return "starting"

    def stats(self, session: PlaybackSession) -> dict[str, Any]:
        step = session.step
        backend = self.runtime.backend(session)
        return {
            "session_id": session.id,
            "backend": step.kind if step else "",
            "plan": step.plan if step else "",
            "reason": step.reason if step else session.error,
            "quality": session.quality,
            "swaps": list(session.swaps),
            "chain": [s.as_public() for s in session.chain],
            "step_index": session.step_index,
            "epoch": session.epoch,
            "runs": len(session.runs),
            "position_ms": session.position_ms,
            "state": session.state,
            "health": backend.health() if backend is not None else "dead",
            "processes": len(backend.pids()) if backend is not None else 0,
        }

    # --- lifecycle --------------------------------------------------------
    def open(self, payload: Any, user: Any, *, at_home: bool = False) -> dict[str, Any]:
        """Open a native session. Raises HTTPException on a refusal."""
        from projectionist.engine.captions import caption_fallback_reason, prepare_webvtt_renditions
        from projectionist.engine.planner import canonical_codec
        from projectionist.engine.quality import convert_quality, source_bitrate_kbps_from, title_is_replaced
        from projectionist.engine.routes import _ready_copy, describe_title, household_media_source
        from projectionist.engine.session import assert_session_allowed
        from projectionist.engine.tries import failed_try_keys
        from projectionist.library.playback import (
            PlaybackError,
            YouthBlockedError,
            effective_start_offset_ms,
            resolve_episode_markers,
            resolve_playable_item,
            should_resume_from_offset,
            validate_rating_key,
        )
        from projectionist.library.subtitle_cache import title_subtitle_context
        from projectionist.playback.chain import build_chain

        began = time.monotonic()
        settings, db = self._settings(), self._db()
        client = normalize_client(getattr(payload, "client", ""))
        profile = client_profile(getattr(payload, "profile", None), client=client)
        try:
            key = validate_rating_key(getattr(payload, "rating_key", ""))
            playable = player_art(
                resolve_playable_item(db, key, user_id=str(getattr(user, "id", "") or "") or None), settings
            )
            assert_session_allowed(user, settings, playable, db=db)
        except (YouthBlockedError, PlaybackError) as error:
            raise HTTPException(status_code=error.status_code, detail=error.message) from error
        rating_key = str(playable.get("rating_key") or key)
        offset_ms = getattr(payload, "offset_ms", None)
        start_over = bool(getattr(payload, "start_over", False))
        if offset_ms is not None and not start_over:
            offset = max(0, int(offset_ms))
        else:
            newer = self._waiting_position(db, str(getattr(user, "id", "") or ""), rating_key)
            saved = playable.get("view_offset_ms") if newer is None else newer
            offset = effective_start_offset_ms(saved, start_over=start_over)
        source = household_media_source(settings, db)
        asset = describe_title(settings, db, self.data_dir, rating_key, source=source)
        language = str(title_subtitle_context(db, asset.rating_key).get("original_language") or "")
        captions = prepare_webvtt_renditions(asset, title_language=language, settings=settings, data_dir=self.data_dir)
        force_reason = caption_fallback_reason(
            asset, title_language=language, settings=settings, data_dir=self.data_dir, renditions=captions
        )
        ready_copy = _ready_copy(rating_key)
        chain = build_chain(
            asset,
            profile,
            ready_copy=ready_copy,
            failed_tries=failed_try_keys(self.data_dir),
            replaced=title_is_replaced(self.data_dir, rating_key),
            force_reason=force_reason,
            source=source,
        )
        markers = resolve_episode_markers(db, settings, playable)
        duration_ms = int(playable.get("duration_ms") or 0)
        if duration_ms <= 0 and asset.probe is not None and asset.probe.duration_s > 0:
            duration_ms = int(round(asset.probe.duration_s * 1000))
        probe = asset.probe
        source_kbps = source_bitrate_kbps_from(
            file_size=int(getattr(probe, "size", 0) or 0),
            duration_ms=duration_ms,
            bitrate_bps=int(getattr(probe, "bitrate", 0) or 0),
        )
        picture = next((s for s in getattr(probe, "streams", None) or [] if s.codec_type == "video"), None)
        session = new_session(
            user_id=str(getattr(user, "id", "") or ""),
            client=client,
            profile_id=profile.id,
            rating_key=rating_key,
            position_ms=offset,
            chain=chain,
            duration_ms=duration_ms,
            profile=profile.as_public(),
            info={
                "title": str(playable.get("title") or ""),
                "poster_url": str(playable.get("poster_url") or ""),
                "backdrop_url": str(playable.get("backdrop_url") or ""),
                "media_type": str(playable.get("media_type") or ""),
                "show_title": str(playable.get("show_title") or ""),
                "season": playable.get("season"),
                "episode": playable.get("episode"),
                "next_episode": playable.get("next_episode"),
                "markers": markers,
                "show_rating_key": str(playable.get("show_rating_key") or ""),
                "opened_position_ms": offset,
                "convert_quality": convert_quality(
                    source_kbps,
                    canonical_codec(getattr(picture, "codec", "") or ""),
                    at_home=at_home,
                    limit_kbps=int(profile.max_bitrate_kbps or 0),
                ),
                "can_resume": should_resume_from_offset(offset) and not start_over,
            },
            now=self.clock(),
        )
        with self._lock:
            self._contexts[session.id] = _Context(
                asset=asset,
                profile=profile,
                ready_copy=ready_copy,
                captions=[] if force_reason else list(captions or []),
                user=user,
                item=dict(playable),
            )
        self._note_trickplay(rating_key, settings)
        plan_ms = int((time.monotonic() - began) * 1000)
        disk_ms = self._wait_for_disk(session)
        launched = time.monotonic()
        with self._lock:
            self._starting_since[session.id] = launched
        try:
            self.runtime.open(session)
        except EndOfChain as error:
            raise HTTPException(status_code=503, detail=error.message) from error
        step = session.step
        self._emit(
            session,
            "open",
            path=step.kind if step else "",
            plan=step.plan if step else "",
            client_kind=client,
            plan_ms=plan_ms,
            disk_ms=disk_ms,
            launch_ms=int((time.monotonic() - launched) * 1000),
        )
        return self.body(session)

    def _wait_for_disk(self, session: PlaybackSession) -> int:
        """Wait for the disk that holds what this step plays, before anything opens the file."""
        step, context = session.step, self._contexts.get(session.id)
        if step is None or context is None or step.kind not in {"file", "copy"}:
            return 0
        asset = context.ready_copy if step.kind == "copy" else context.asset
        return self.waker.wait(getattr(asset, "local_path", None), DISK_WAIT_S)

    def prepare(self, rating_key: str, user: Any) -> dict[str, Any]:
        """Someone is looking at a title: wake the disk it is on. Refuses what a play refuses."""
        from projectionist.engine.session import assert_session_allowed
        from projectionist.library.playback import (
            PlaybackError,
            YouthBlockedError,
            resolve_playable_item,
            validate_rating_key,
        )

        settings, db = self._settings(), self._db()
        try:
            key = validate_rating_key(rating_key)
            playable = resolve_playable_item(db, key, user_id=str(getattr(user, "id", "") or "") or None)
            assert_session_allowed(user, settings, playable, db=db)
        except (YouthBlockedError, PlaybackError) as error:
            raise HTTPException(status_code=error.status_code, detail=error.message) from error
        found = str(playable.get("rating_key") or key)
        answer = {"ok": True, "resume": self._resume_place(db, user, found, playable)}
        with self._lock:
            if found in self._preparing or len(self._preparing) >= 4:
                return answer
            self._preparing.add(found)
        threading.Thread(target=self._prepare, args=(found, settings, db), name="native-play-prepare", daemon=True).start()
        return answer

    def _resume_place(self, db: Any, user: Any, rating_key: str, playable: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Where a play would go on for this member, or ``None`` when it would start at the beginning."""
        from projectionist.library.playback import effective_start_offset_ms, should_resume_from_offset

        newer = self._waiting_position(db, str(getattr(user, "id", "") or ""), rating_key)
        saved = playable.get("view_offset_ms") if newer is None else newer
        offset = effective_start_offset_ms(saved, start_over=False)
        if not should_resume_from_offset(offset):
            return None
        return {
            "rating_key": rating_key,
            "offset_ms": offset,
            "duration_ms": int(playable.get("duration_ms") or 0),
            "title": str(playable.get("title") or ""),
            "media_type": str(playable.get("media_type") or ""),
            "show_title": str(playable.get("show_title") or ""),
            "season": playable.get("season"),
            "episode": playable.get("episode"),
        }

    def _prepare(self, rating_key: str, settings: Any, db: Any) -> None:
        from projectionist.engine.routes import _ready_copy, describe_title, household_media_source

        try:
            source = household_media_source(settings, db)
            asset = _ready_copy(rating_key) or describe_title(settings, db, self.data_dir, rating_key, source=source)
            self.waker.wake(asset.local_path)
            if prepared_choice(asset) is None:
                # Read where the sound starts now, so Play does not have to.
                sound_is_late(asset.local_path, first_audio_index(asset.probe))
        except Exception:  # noqa: BLE001 - only a head start; the play does its own work
            logger.info("could not get a title ready", exc_info=True)
        finally:
            with self._lock:
                self._preparing.discard(rating_key)

    def _note_settled(self, session: PlaybackSession) -> None:
        """Ask for the next episode once, after this one has been playing for a while."""
        with self._lock:
            since = self._playing_since.setdefault(session.id, self.clock())
            if since is None or self.clock() - since < SETTLED_AFTER_S:
                return
            self._playing_since[session.id] = None
        self._prewarm_next(session, self.context(session).profile)

    def _note_first_segment(self, session: PlaybackSession) -> None:
        with self._lock:
            since = self._starting_since.pop(session.id, None)
        if since is None:
            return
        step = session.step
        self._emit(
            session,
            "first_segment",
            path=step.kind if step else "",
            value_ms=int((time.monotonic() - since) * 1000),
            plan=step.plan if step else "",
        )

    def _prewarm_next(self, session: PlaybackSession, profile: Any) -> None:
        """An episode is playing: get the next one in order ready for this device."""
        info = session.info or {}
        following = info.get("next_episode")
        if str(info.get("media_type") or "") != "episode" or not isinstance(following, dict):
            return
        try:
            self.prewarmer.request(str(following.get("rating_key") or ""), profile)
        except Exception:  # noqa: BLE001 - pre-warm never disturbs playback
            logger.info("prewarm request failed", exc_info=True)

    def _note_trickplay(self, rating_key: str, settings: Any) -> None:
        try:
            from projectionist.engine.trickplay import note_trickplay_titles

            enabled = bool(getattr(getattr(settings, "engine", None), "trickplay_enabled", True))
            note_trickplay_titles([rating_key], data_dir=self.data_dir, reason="play", enabled=enabled)
        except Exception:  # noqa: BLE001
            logger.debug("trickplay enqueue on native play skipped", exc_info=True)

    def _caption(self, session: PlaybackSession, epoch: int, name: str) -> Optional[str]:
        """One subtitle playlist or piece, built from memory. A track is kept while it is in use."""
        captions = self.context(session).captions
        key = (epoch, caption_track_id(name), epoch_origin_ms(session, epoch))
        with self._lock:
            kept = self._captions.setdefault(session.id, OrderedDict())
            files = kept.get(key)
        if files is None:
            files = epoch_captions(session, captions, epoch, name)
            if not files:
                return None
        with self._lock:
            kept[key] = files
            kept.move_to_end(key)
            while len(kept) > KEPT_CAPTION_TRACKS:
                kept.popitem(last=False)
        return files.get(name)

    def read(self, session: PlaybackSession) -> dict[str, Any]:
        """The session as a player polls it. While it is starting the player fetches no
        playlist, so the read is where a run that never makes a segment fails over."""
        if session.state != "stopped" and self.public_state(session) == "starting":
            self.context(session)
            self._ensure_live(session)
            try:
                self.runtime.watch_backend(session)
            except (EndOfChain, SessionEnded) as error:
                raise HTTPException(status_code=error.status_code, detail=error.message) from error
            self.store.save(session)
        if session.id in self._starting_since and self.public_state(session) == "ready":
            self._note_first_segment(session)
        return self.body(session)

    def _ensure_live(self, session: PlaybackSession) -> None:
        """A session the runtime does not hold (restart): start it again at its saved position."""
        if session.state == "stopped" or self.runtime.backend(session) is not None:
            return
        self._wait_for_disk(session)
        try:
            self.runtime.respawn(session)
        except (EndOfChain, SessionEnded) as error:
            raise HTTPException(status_code=error.status_code, detail=error.message) from error

    def _restartable(self, action: Callable[[], Any], session: PlaybackSession) -> dict[str, Any]:
        # After a long pause the disk may be asleep again.
        self._wait_for_disk(session)
        try:
            action()
        except (EndOfChain, SessionEnded) as error:
            raise HTTPException(status_code=error.status_code, detail=error.message) from error
        self.runtime.touch(session)
        self.store.save(session)
        return self.body(session)

    def seek(self, session: PlaybackSession, position_ms: int) -> dict[str, Any]:
        self.context(session)
        return self._restartable(lambda: self.runtime.seek(session, position_ms), session)

    def player_failed(self, session: PlaybackSession, position_ms: int, reason: str) -> dict[str, Any]:
        """The player reports media it cannot play; the session moves down its chain."""
        step = session.step
        if step is not None and step.plan == "try":
            from projectionist.engine.tries import record_first_frame

            record_first_frame(self.data_dir, rating_key=session.rating_key, profile_id=session.profile_id, arrived=False)
        why = "player_" + re.sub(r"[^A-Za-z0-9_]+", "_", str(reason or "error"))[:40]
        self.context(session)
        return self._restartable(lambda: self.runtime.player_failed(session, position_ms, why), session)

    def set_quality(self, session: PlaybackSession, quality: str, position_ms: Optional[int]) -> dict[str, Any]:
        from projectionist.engine.quality import parse_playback_quality

        try:
            wanted = parse_playback_quality(quality)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        self.context(session)
        return self._restartable(lambda: self.runtime.set_quality(session, wanted, position_ms), session)

    def set_audio(self, session: PlaybackSession, audio_id: str, position_ms: Optional[int]) -> dict[str, Any]:
        context = self.context(session)
        streams = list(getattr(getattr(context.asset, "probe", None), "streams", []) or [])
        if not any(s.codec_type == "audio" and str(s.index) == str(audio_id) for s in streams):
            raise HTTPException(status_code=400, detail="Unknown audio track.")
        from projectionist.library.playback import PlaybackError

        try:
            return self._restartable(lambda: self.runtime.set_audio(session, audio_id, position_ms), session)
        except PlaybackError as error:
            raise HTTPException(status_code=error.status_code, detail=str(error)) from error

    def set_subtitles(self, session: PlaybackSession, subtitle_id: Optional[str]) -> dict[str, Any]:
        context = self.context(session)
        wanted = str(subtitle_id or "").strip() or None
        if wanted is not None and not any(getattr(c, "track_id", "") == wanted for c in context.captions):
            raise HTTPException(status_code=400, detail="Unknown subtitle track.")
        session.subtitle_id = wanted
        self.runtime.touch(session)
        self.store.save(session)
        return self.body(session)

    def progress(
        self, session: PlaybackSession, *, time_ms: int, duration_ms: int, state: str, background: Optional[BackgroundTasks]
    ) -> dict[str, Any]:
        session.position_ms = max(0, int(time_ms))
        if state in {"playing", "paused"} and session.state != "stopped":
            session.state = state
        self.runtime.touch(session)
        reported = session.version()
        with self._position_lock:
            if not self.store.save(session):
                # The session is over; its stop had the last position.
                return {"ok": True, "session_id": session.id, "plan": "", "reason": ""}
            if session.version() != reported:
                # A seek or a new track landed first: this place belongs to the stream it replaced.
                step = session.step
                return {"ok": True, "session_id": session.id, "plan": step.plan if step else "", "reason": step.reason if step else ""}
            backend = self.runtime.backend(session)
            note = getattr(backend, "note_position", None)
            if callable(note):
                note(session.position_ms)
            saving = self._save_position(session, int(duration_ms or session.duration_ms or 0))
        self._db().later.wait(saving, REPORT_WAIT_S)
        if background is not None:
            background.add_task(self._report_to_plex, session, state, session.position_ms, int(duration_ms or 0))
        if state == "playing":
            self._note_settled(session)
        step = session.step
        return {"ok": True, "session_id": session.id, "plan": step.plan if step else "", "reason": step.reason if step else ""}

    def _save_position(self, session: PlaybackSession, duration_ms: int) -> Any:
        """Have this member's place in the title saved. Returns the save's key."""
        from projectionist.library.member_progress import is_finished

        db, user_id, rating_key, at_ms = self._db(), session.user_id, session.rating_key, session.position_ms
        key = ("position", user_id, rating_key)
        resume = 0 if is_finished(at_ms, duration_ms) else at_ms
        reported_at = time.time()

        def write() -> None:
            from projectionist.library.playback import update_local_view_offset

            update_local_view_offset(db, rating_key, at_ms, duration_ms, user_id=user_id, reported_at=reported_at)

        def done() -> None:
            with db.later.lock:
                if waiting.get(key) is mine:
                    del waiting[key]

        mine = [resume]
        with db.later.lock:
            waiting = db.later.state.setdefault("positions", {})
            waiting[key] = mine
            db.later.put(key, write, done=done, owner=user_id, group="memory")
        return key

    @staticmethod
    def _waiting_position(db: Any, user_id: str, rating_key: str) -> Optional[int]:
        """The member's place in a title when it is newer than the database's."""
        with db.later.lock:
            found = db.later.state.get("positions", {}).get(("position", user_id, rating_key))
        return found[0] if found else None

    def _report_to_plex(self, session: PlaybackSession, state: str, time_ms: int, duration_ms: int) -> None:
        """Plex keeps watched state: a Plex run reports through its own session, others as the engine does."""
        try:
            # One at a time for a session, so a report under way never lands after the stop's.
            with self._lock:
                lock = self._report_locks.setdefault(session.id, threading.RLock())
            with lock:
                if state != "stopped" and self.store.is_stopped(session.id):
                    return
                self._send_to_plex(session, state, time_ms, duration_ms)
        except Exception:  # noqa: BLE001 - Plex reporting never breaks playback
            logger.debug("native Plex timeline skipped", exc_info=True)

    def _send_to_plex(self, session: PlaybackSession, state: str, time_ms: int, duration_ms: int) -> None:
        backend = self.runtime.backend(session)
        library = getattr(backend, "library", None)
        if library is not None:
            from projectionist.library.playback import report_progress

            report_progress(self._db(), library, state=state, time_ms=time_ms, duration_ms=duration_ms)
            return
        from projectionist.engine.plex_report import report_engine_progress_to_plex

        context = self._contexts.get(session.id)
        reporter = context.reporter if context else SimpleNamespace(plex_reported_at=0.0)
        reporter.rating_key = session.rating_key
        reporter.user_id = session.user_id
        reporter.library_fallback = False
        report_engine_progress_to_plex(
            reporter,
            db=self._db(),
            settings=self._settings(),
            state=state,
            time_ms=time_ms,
            duration_ms=int(session.duration_ms or duration_ms or 0),
        )

    def ping(self, session: PlaybackSession) -> dict[str, Any]:
        self.runtime.touch(session)
        if not self.store.save(session):
            return {"ok": True, "state": "stopped"}
        backend = self.runtime.backend(session)
        ping = getattr(backend, "ping", None)
        if callable(ping):
            try:
                ping()
            except Exception:  # noqa: BLE001
                logger.debug("backend ping failed", exc_info=True)
        self._copy_while_paused(session)
        return {"ok": True, "state": session.state}

    def _copy_while_paused(self, session: PlaybackSession) -> None:
        """A paused movie that is being repackaged live gets its copy made now, so the
        resume and the next play are a direct play. A paused player pings about every
        25 s, so a quick pause never gets here. Asked once per session."""
        step = session.step
        if (
            session.state != "paused"
            or step is None
            or step.kind != "file"
            or step.plan not in {"remux", "audio", "try"}
            or session.quality != "original"
            or str((session.info or {}).get("media_type") or "") != "movie"
        ):
            return
        with self._lock:
            if session.id in self._pause_copies:
                return
            self._pause_copies.add(session.id)
        try:
            self.prewarmer.request(session.rating_key, self.context(session).profile)
        except Exception:  # noqa: BLE001 - a copy never disturbs playback
            logger.info("copy while paused failed", exc_info=True)

    def first_frame(self, session: PlaybackSession, arrived: bool) -> dict[str, Any]:
        from projectionist.engine.tries import record_first_frame

        step = session.step
        stored = bool(step and step.plan == "try")
        if stored:
            record_first_frame(self.data_dir, rating_key=session.rating_key, profile_id=session.profile_id, arrived=bool(arrived))
        return {"ok": True, "stored": stored, "arrived": bool(arrived), "rating_key": session.rating_key, "profile": session.profile_id}

    def stop(self, session: PlaybackSession, *, time_ms: Optional[int] = None, background: Optional[BackgroundTasks] = None) -> dict[str, Any]:
        if time_ms is not None:
            session.position_ms = max(0, int(time_ms))
        if session.state == "stopped" and self.runtime.backend(session) is None:
            return {"ok": True, "stopped": False}
        backend = self.runtime.backend(session)
        library = getattr(backend, "library", None)
        if library is not None:
            library.view_offset_ms = session.position_ms
        step = session.step
        self.runtime.stop(session)
        with self._position_lock:
            saving = self._save_position(session, int(session.duration_ms or 0))
        # The page behind the player asks for the new position next.
        self._db().later.wait(saving, STOP_WAIT_S)
        self._emit(session, "stop", path=step.kind if step else "", position_ms=session.position_ms)
        if library is None and background is not None:
            background.add_task(self._report_to_plex, session, "stopped", session.position_ms, 0)
        self._forget(session.id)
        return {"ok": True, "stopped": True}

    def _forget(self, session_id: str) -> None:
        """A closed session: drop what it holds in memory and delete its segments."""
        with self._lock:
            self._contexts.pop(session_id, None)
            self._captions.pop(session_id, None)
            self._pause_copies.discard(session_id)
            self._playing_since.pop(session_id, None)
            self._starting_since.pop(session_id, None)
        remove_session_folder(self.data_dir, session_id)

    # --- media --------------------------------------------------------------
    def _link_expired(self, session: PlaybackSession) -> bool:
        """The path token needs no sign-in, so it rests after the same six quiet hours as
        an engine link (SEC-045). The paused session itself is kept longer: its signed-in
        player reports in when it wakes, and that brings the link back."""
        from projectionist.engine.session import MEDIA_TOKEN_TTL_SECONDS

        quiet_s = float(self.runtime.clock()) - float(session.last_seen_at or 0.0)
        return quiet_s >= MEDIA_TOKEN_TTL_SECONDS

    def media(self, session_id: str, token: str, path: str) -> Response:
        try:
            session = self.store.load(session_id)
        except SessionNotFound as error:
            raise HTTPException(status_code=404, detail=NOT_FOUND) from error
        if not hmac.compare_digest(str(token or ""), session.media_token) or session.state == "stopped":
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        if self._link_expired(session):
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        parts = [p for p in str(path or "").split("/") if p]
        if not parts or any(p in {".", ".."} for p in parts):
            raise HTTPException(status_code=400, detail="Invalid stream path")
        self.context(session)
        self._ensure_live(session)
        if parts == ["master.m3u8"]:
            return self._playlist_response(self._master(session))
        epoch = _EPOCH.match(parts[0])
        if epoch and parts[1:] == ["media.m3u8"]:
            return self._playlist_response(self._media_playlist(session, int(epoch.group(1))))
        if epoch and len(parts) == 3 and parts[1] == "subs":
            text = self._caption(session, int(epoch.group(1)), parts[2])
            if text is None:
                raise HTTPException(status_code=404, detail="Stream segment is not ready.")
            kept = "no-store" if parts[2].endswith(".m3u8") else "private, max-age=3600"
            return Response(content=text, media_type=content_type_for(parts[2]), headers={"Cache-Control": kept})
        if epoch and len(parts) == 3 and _RUN.match(parts[1]):
            # A player resolves e{N}/media.m3u8's "r{M}/seg" as e{N}/r{M}/seg.
            parts = parts[1:]
        if _RUN.match(parts[0]) and len(parts) == 2:
            run = find_run(session, parts[0])
            if run is None:
                raise HTTPException(status_code=404, detail="Stream segment is not ready.")
            try:
                target = safe_child(run.path(), parts[1])
            except ValueError as error:
                raise HTTPException(status_code=400, detail="Invalid stream path") from error
            if target.suffix not in {".m4s", ".mp4"}:
                # ffmpeg's log lies in the same folder and names the server Plex runs on.
                raise HTTPException(status_code=404, detail="Stream segment is not ready.")
            if not target.is_file() and (found := prepared_segment(run.path(), parts[1])) is not None:
                self.runtime.touch(session)
                return _segment_from(*found)
            current = session.current_run()
            backend = self.runtime.backend(session)
            being_made = current is not None and current.index == run.index and backend is not None
            if not target.is_file() or (being_made and not self._is_finished(run, target)):
                if being_made and backend is not None and not target.is_file():
                    try:
                        backend.segment(parts[1])  # counts the miss toward health
                    except (FileNotFoundError, ValueError):
                        pass
                if not being_made or not self._wait_for_segment(run, target):
                    self.runtime.touch(session)
                    raise HTTPException(status_code=404, detail="Stream segment is not ready.")
            self.runtime.touch(session)
            headers = {"Cache-Control": "private, max-age=3600, immutable"}
            if target.name == "init.mp4":
                return Response(
                    content=with_playable_opus(target.read_bytes()),
                    media_type=content_type_for(target.name),
                    headers=headers,
                )
            return FileResponse(
                target,
                media_type="video/iso.segment" if target.suffix == ".m4s" else content_type_for(target.name),
                headers=headers,
            )
        raise HTTPException(status_code=404, detail="Stream segment is not ready.")

    def _master(self, session: PlaybackSession) -> str:
        from projectionist.engine.quality import quality_step_by_id

        context = self.context(session)
        self._watch(session)  # a player that starts over must not be sent to a dead stream
        step = session.step
        run = session.current_run()
        probe = getattr(context.asset, "probe", None)
        if step is not None and step.kind == "copy" and context.ready_copy is not None:
            probe = getattr(context.ready_copy, "probe", None) or probe
        audio_stream = None
        if step is not None and step.kind == "copy" and prepared_choice(context.ready_copy) is not None:
            tracks = [s for s in getattr(probe, "streams", []) or [] if s.codec_type == "audio"]
            number = audio_number(context.ready_copy, session.audio_id)
            audio_stream = tracks[number] if number < len(tracks) else None
        elif session.audio_id:
            audio_stream = next(
                (s for s in getattr(probe, "streams", []) or [] if s.codec_type == "audio" and str(s.index) == str(session.audio_id)),
                None,
            )
        plan = step.plan if step else "remux"
        if step is not None and step.kind == "plex":
            plan = "transcode" if session.quality != "original" else "remux"
        quality_step = quality_step_by_id(session.quality) if session.quality != "original" else None
        if plan == "transcode" and quality_step is None:
            quality_step = quality_step_by_id(_convert_quality(session))
        audio_codec = ""
        if step is not None and step.kind != "plex":
            from projectionist.playback.backends.file import delivered_audio, delivered_plan

            playing = context.ready_copy if step.kind == "copy" and context.ready_copy is not None else context.asset
            prepared = step.kind == "copy" and prepared_choice(context.ready_copy) is not None
            plan = delivered_plan(
                plan,
                audio_stream or delivered_audio(probe, None),
                context.profile,
                # A prepared file has each track's real start in it already.
                None if prepared else getattr(playing, "local_path", None),
            )
        if plan == "audio":
            from projectionist.engine.audio import audio_encode_codec

            audio_codec = audio_encode_codec(context.profile) if context.profile is not None else "aac"
        renditions = renditions_for(
            probe,
            plan=plan,
            quality_step=quality_step,
            audio_stream=audio_stream,
            audio_codec=audio_codec,
            captions=context.captions,
            measured_peak_bps=measured_peak_bps(run) if run is not None else 0,
        )
        if step is not None and step.kind == "plex":
            # Plex decides what it sends; the file's own codecs may be wrong, so name none.
            renditions.video_codec = ""
        self.runtime.touch(session)
        self.store.save(session)
        return compose_master(session, renditions)

    def _watch(self, session: PlaybackSession) -> None:
        """Move on from a dead or stalled backend."""
        try:
            self.runtime.watch_backend(session)
        except (EndOfChain, SessionEnded) as error:
            raise HTTPException(status_code=error.status_code, detail=error.message) from error

    @staticmethod
    def _is_finished(run: Any, target: Path) -> bool:
        """The packer opens a segment's file before it has written all of it, and
        lists the segment once it is complete. Only a listed one may be sent."""
        return target.is_file() and target.name in (read_run_playlist(run) or "")

    def _wait_for_segment(self, run: Any, target: Path) -> bool:
        """True when ``target`` is finished before the segment wait runs out."""
        deadline = time.monotonic() + max(0.0, float(self.segment_wait_s))
        while not self._is_finished(run, target):
            if time.monotonic() >= deadline or not target.parent.is_dir():
                return False
            time.sleep(0.05)
        return True

    def _media_playlist(self, session: PlaybackSession, epoch: int) -> str:
        replaced = HTTPException(status_code=404, detail="This playlist was replaced by a seek.")
        if epoch != session.epoch:
            # An old epoch's playlist after a seek: the player is about to reload the master.
            raise replaced
        deadline = time.monotonic() + self.first_segment_wait_s
        while True:
            self._watch(session)
            if epoch != session.epoch:
                raise replaced
            text = compose_media(session)
            if text is not None:
                self.runtime.touch(session)
                self.store.save(session)
                return text
            if time.monotonic() >= deadline:
                raise HTTPException(status_code=503, detail="The media playlist was not ready in time.")
            time.sleep(0.2)

    @staticmethod
    def _playlist_response(text: str) -> Response:
        return Response(content=text, media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})

    # --- owner ----------------------------------------------------------------
    def admin_sessions(self) -> list[dict[str, Any]]:
        live = self.runtime.live_pids()
        rows = []
        for session in self.store.active():
            step = session.step
            rows.append(
                {
                    "session_id": session.id,
                    "kind": "native",
                    "user_id": session.user_id,
                    "client": session.client,
                    "rating_key": session.rating_key,
                    "backend": step.kind if step else "",
                    "plan": step.plan if step else "",
                    "state": session.state,
                    "position_ms": session.position_ms,
                    "last_seen_at": session.last_seen_at,
                    "pids": live.get(session.id, []),
                }
            )
        return rows

    def startup(self) -> tuple[list[str], list[str]]:
        """After a restart: close idle sessions, mark the rest to re-spawn on their next request."""
        closed, respawn = self.store.recover_after_restart(now=self.clock())
        for session_id in closed:
            self._forget(session_id)
        return closed, respawn

    def close_idle(self) -> list[str]:
        closed = []
        for session in self.store.idle(self.clock()):
            if self.runtime.backend(session) is not None:
                self.runtime.stop(session)
                closed.append(session.id)
        closed += self.store.close_idle(now=self.clock())
        for session_id in closed:
            self._forget(session_id)
        return closed


def _segment_from(file: Path, pieces: list[tuple[int, int]]) -> Response:
    """One segment read straight out of a prepared file."""
    # Opened here, so a file that has gone is a 404 and not a broken answer.
    try:
        body = read_pieces(open(file, "rb"), pieces)
    except OSError as error:
        raise HTTPException(status_code=404, detail="Stream segment is not ready.") from error
    return StreamingResponse(
        body,
        media_type="video/iso.segment",
        headers={
            "Cache-Control": "private, max-age=3600, immutable",
            "Content-Length": str(sum(length for _offset, length in pieces)),
        },
    )


def client_profile(raw: Any, *, client: str) -> Any:
    """The device profile for a native open: a reported object (validated) or a named profile."""
    from projectionist.engine.profiles import known_profile_ids, named_profile, profile_from_mapping

    if raw is None or raw == "":
        return named_profile("safari" if client in {"iphone", "ipad", "mac"} else ("apple-tv-4k-3" if client == "appletv" else "chrome"))
    if isinstance(raw, str):
        chosen = named_profile(raw)
        if chosen is None:
            raise HTTPException(status_code=400, detail=f"Unknown device profile. Use one of: {', '.join(known_profile_ids())}.")
        return chosen
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail="Device profile must be a name or an object.")
    try:
        return profile_from_mapping(raw, client=client)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


# --- service wiring ------------------------------------------------------------
_SERVICE: Optional[NativePlayService] = None
_SERVICE_LOCK = threading.Lock()
_settings_factory: Optional[Callable[[], Any]] = None


def get_service() -> NativePlayService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            from projectionist.engine.routes import _db, _dir, _settings

            _SERVICE = NativePlayService(db_factory=_db, settings_factory=_settings, data_dir=_dir())
        return _SERVICE


def open_native_sessions() -> list[PlaybackSession]:
    """Sessions not stopped yet. Never starts the service just to answer."""
    return _SERVICE.store.active() if _SERVICE is not None else []


def set_service(service: Optional[NativePlayService]) -> None:
    """Tests and fixtures install their own service (fake backends)."""
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is not None and service is not _SERVICE:
            _SERVICE.runtime.stop_all()
        _SERVICE = service


def _current_settings() -> Any:
    from projectionist.engine.routes import _settings

    return _settings()


def require_native(session_id: str = "") -> NativePlayService:
    """The service when the switch is on, or for a session opened while it was on.

    With the switch off and no native session, the new routes do not exist (404).
    """
    on = native_play_on(_current_settings())
    if not on and _SERVICE is None:
        raise HTTPException(status_code=404, detail="Not Found")
    service = get_service()
    if not on and not (session_id and service.owns(session_id)):
        raise HTTPException(status_code=404, detail="Not Found")
    return service


def native_session_id(session_id: str) -> bool:
    """True when an engine-route call for ``session_id`` belongs to the native service."""
    if _SERVICE is None and not native_play_on(_current_settings()):
        return False
    return get_service().owns(session_id)


class PrepareBody(BaseModel):
    rating_key: str = Field(min_length=1, max_length=64)


@router.post("/api/playback/prepare")
def prepare_playback(payload: PrepareBody, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    """A client shows a title someone may play next. Opens nothing; a play starts sooner after it."""
    if not native_play_on(_current_settings()):
        return {"ok": True}
    return get_service().prepare(payload.rating_key, user)


class SeekBody(BaseModel):
    position_ms: int = Field(default=0, ge=0)


class SubtitlesBody(BaseModel):
    subtitle_id: Optional[str] = Field(default=None, max_length=64)


@router.post("/api/playback/sessions/{session_id}/seek")
def native_seek(session_id: str, payload: SeekBody, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    service = require_native(session_id)
    session = service.load_owned(session_id, user)
    return service.seek(session, int(payload.position_ms))


class FailedBody(BaseModel):
    position_ms: int = Field(default=0, ge=0)
    reason: str = Field(default="error", max_length=64)


@router.post("/api/playback/sessions/{session_id}/failed")
def native_failed(session_id: str, payload: FailedBody, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    """The player cannot play this media (decode or parse error). The session
    moves to its next step at ``position_ms`` in a new epoch; reload the master."""
    service = require_native(session_id)
    session = service.load_owned(session_id, user)
    return service.player_failed(session, int(payload.position_ms), payload.reason)


@router.post("/api/playback/sessions/{session_id}/subtitles")
def native_subtitles(session_id: str, payload: SubtitlesBody, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    service = require_native(session_id)
    session = service.load_owned(session_id, user)
    return service.set_subtitles(session, payload.subtitle_id)


@router.post("/api/playback/sessions/{session_id}/ping")
def native_ping(session_id: str, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    service = require_native(session_id)
    session = service.load_owned(session_id, user)
    return service.ping(session)


@router.get("/api/playback/sessions/{session_id}/stats")
def native_stats(session_id: str, user=Depends(get_current_user_dep)) -> dict[str, Any]:
    service = require_native(session_id)
    session = service.load_owned(session_id, user)
    return service.stats(session)


@router.get("/api/admin/playback/sessions")
def admin_playback_sessions(user=Depends(require_role("owner"))) -> dict[str, Any]:
    """Every open play with its processes, for Admin and ``pj doctor``'s orphan check."""
    del user
    from projectionist.engine.session import active_engine_sessions

    rows: list[dict[str, Any]] = []
    for legacy in active_engine_sessions(window_s=24 * 3600):
        pids = []
        process = getattr(legacy, "process", None)
        if process is not None and getattr(process, "poll", lambda: 0)() is None:
            pids.append(int(process.pid))
        for proc in (getattr(legacy, "audio_processes", {}) or {}).values():
            if proc is not None and proc.poll() is None:
                pids.append(int(proc.pid))
        rows.append(
            {
                "session_id": legacy.session_id,
                "kind": "engine",
                "user_id": legacy.user_id,
                "rating_key": legacy.rating_key,
                "plan": legacy.plan,
                "pids": pids,
            }
        )
    if native_play_on(_current_settings()) or _SERVICE is not None:
        rows.extend(get_service().admin_sessions())
    return {"sessions": rows, "native_play": native_play_on(_current_settings())}


_REAPER: Optional[threading.Thread] = None


def boot_native_play(*, interval_s: float = 30.0) -> None:
    """At startup: recover sessions from before a restart, then close idle ones every ``interval_s``.

    With the switch off and no native session open, both do nothing.
    """
    global _REAPER
    try:
        if native_play_on(_current_settings()):
            closed, respawn = get_service().startup()
            if closed or respawn:
                logger.info("native play: closed %d idle sessions, %d re-spawn on request", len(closed), len(respawn))
    except Exception:  # noqa: BLE001 - never block startup on this
        logger.warning("native play startup recovery failed", exc_info=True)
    if _REAPER is not None:
        return

    def _loop() -> None:
        while True:
            time.sleep(interval_s)
            try:
                if native_play_on(_current_settings()) or _SERVICE is not None:
                    get_service().close_idle()
            except Exception:  # noqa: BLE001
                logger.warning("native play idle check failed", exc_info=True)

    _REAPER = threading.Thread(target=_loop, name="native-play-reaper", daemon=True)
    _REAPER.start()


def media_response(session_id: str, token: str, asset_path: str) -> Response:
    return get_service().media(session_id, token, asset_path)


def end_of_chain_response(message: str = END_OF_CHAIN_MESSAGE) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": message})
