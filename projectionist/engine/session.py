"""Engine playback sessions.

Opening a session records the plan. A remux, direct, or audio-only plan
starts fMP4 HLS only when the client sets ``engine_opt_in``. Audio-only
copies the video and encodes the audio. A source-transcode plan names the
media source and the reason, and stays on that source's playback path.
Playlist and segment URLs carry the session token; they do not require an
Authorization header. The household gate allows those URLs through and the
route checks the token.
"""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

from projectionist.connectors.plex import empty_markers, parse_plex_markers
from projectionist.engine.captions import CaptionRendition
from projectionist.engine.planner import plan_playback
from projectionist.engine.probe import ProbeResult
from projectionist.engine.profiles import DeviceProfile, transcode_profile_for_quality
from projectionist.engine.quality import (
    ORIGINAL_QUALITY,
    build_quality_metadata,
    effective_quality_step,
    parse_playback_quality,
    source_bitrate_kbps_from,
    title_is_replaced,
)
from projectionist.engine.remux import drop_captions, start_quality_transcode, start_remux
from projectionist.engine.tries import failed_try_keys
from projectionist.engine.source import MediaAsset
from projectionist.library.playback import (
    PlaybackError,
    YouthBlockedError,
    should_resume_from_offset,
)

_LOCK = threading.Lock()
_SESSIONS: dict[str, "EngineSession"] = {}
# A live session publishes the media playlist after ffmpeg starts, which can
# be after the request. Unraid disks may still be spinning up, and an audio
# transcode may still be waiting for the shared slot, so the process is not
# attached yet. Wait for the file. 404 is an unknown or expired session.
_PLAYLIST_WAIT_S = 30.0
_FFMPEG_FAILED = "ffmpeg exited before the media playlist was published."
_PLAYLIST_NOT_READY = "The media playlist was not ready in time."

# The path token dies with the session, and also after this long without the
# playhead or the media playlist actually moving. A fetch renews the same token.
MEDIA_TOKEN_TTL_SECONDS = 6 * 60 * 60
# Session scratch folders (``<data>/engine/sessions/<id>``). A play still for
# the token TTL can no longer fetch media, so a registered session idle this
# long is over; its folder goes with it. A folder no live session owns (a
# restart, or files ffmpeg wrote after the stop) goes once it is this old,
# which covers the gap between creating the folder and registering the session.
SESSION_FOLDER_IDLE_SECONDS = 24 * 60 * 60
ORPHAN_SESSION_FOLDER_GRACE_SECONDS = 15 * 60

_log = logging.getLogger(__name__)

# A client that did not ask for an engine session stays on the library path.
# The capability means this server can open one. It does not mean the client must.
OPT_IN_REASON = (
    "This client did not opt in to an engine session, so playback stays on the library path."
)


def _probe_source_kbps(probe: Any) -> int:
    """Average source bitrate (kbps) from an ffprobe result, or 0."""
    if probe is None:
        return 0
    return source_bitrate_kbps_from(
        bitrate_bps=int(getattr(probe, "bitrate", 0) or 0),
        file_size=int(getattr(probe, "size", 0) or 0),
        duration_ms=int(float(getattr(probe, "duration_s", 0) or 0) * 1000),
    )


def declined_engine_session(rating_key: str) -> dict[str, Any]:
    """Library-path answer. No remux, no playlist URL, no session to resume."""
    return {
        "session_id": "",
        "rating_key": rating_key,
        "plan": "library",
        "reason": OPT_IN_REASON,
        "playable": False,
        "master_url": "",
        "title": "",
        "duration_ms": 0,
        "view_offset_ms": 0,
        "profile": "",
        "source_reason": "",
        "provider": "",
        "subtitle_tracks": [],
    }


@dataclass
class EngineSession:
    session_id: str
    token: str
    rating_key: str
    user_id: str
    plan: str
    reason: str
    playable: bool
    title: str
    duration_ms: int
    view_offset_ms: int
    profile_id: str
    poster_url: str = ""
    backdrop_url: str = ""
    media_type: str = ""
    show_title: str = ""
    season: Optional[int] = None
    episode: Optional[int] = None
    next_episode: Optional[dict[str, Any]] = None
    markers: dict[str, Optional[dict[str, int]]] = field(default_factory=empty_markers)
    show_rating_key: str = ""
    source_reason: str = ""
    provider: str = ""
    directory: Optional[Path] = None
    data_dir: Optional[Path] = None
    process: Any = None
    cancelled: bool = False
    master_seen: bool = False
    media_playlist_seen: bool = False
    created_at: float = field(default_factory=time.time)
    token_ttl_s: float = MEDIA_TOKEN_TTL_SECONDS
    token_expires_at: float = 0.0
    token_progress_ms: int = -1
    # Play asked for a preroll. Preparation runs during that bumper.
    warm: bool = False
    step: str = ""
    ready_at: Optional[float] = None
    handoff_at: Optional[float] = None
    ready_at_handoff: Optional[bool] = None
    library_fallback: bool = False
    library_session_id: str = ""
    prepare_frozen_ms: Optional[int] = None
    # Last playlist, segment or progress request: the Health page counts a
    # play as "playing now" while this is recent.
    last_activity_at: float = 0.0
    # When the last Plex timeline went out (engine plays report to Plex themselves).
    plex_reported_at: float = 0.0
    # Set by the stop route: a progress report still on its way changes nothing.
    closed: bool = False
    # Plex reports, one at a time, so the stop's is always the last.
    report_lock: Any = field(default_factory=threading.RLock, repr=False, compare=False)
    # Internal state for in-session quality switching and multi-audio (never emitted in public()).
    probe: Optional[ProbeResult] = field(default=None, repr=False)
    profile: Optional[DeviceProfile] = field(default=None, repr=False)
    captions: list[CaptionRendition] = field(default_factory=list, repr=False)
    original_plan: str = ""
    original_reason: str = ""
    original_needs_audio: bool = False
    original_audio_codec: str = ""
    quality: str = ORIGINAL_QUALITY
    version: int = 1
    stream_subdir: str = ""
    stream_start_offset_ms: int = 0
    # Raw -ss offset passed to ffmpeg on seeks; kept separately from
    # stream_start_offset_ms (the true video keyframe PTS) so late on-demand
    # audio renditions land on the exact same keyframe cluster as video.
    seek_input_offset_ms: int = 0
    subtitle_tracks: list[dict[str, Any]] = field(default_factory=list)
    clock: Any = field(default=time.time, repr=False, compare=False)
    # Multi-audio alternate renditions (on-demand copy or audio-only transcode).
    source_path: Optional[Path] = field(default=None, repr=False, compare=False)
    max_channels: int = 0
    audio_renditions: list[Any] = field(default_factory=list)
    selected_audio_stream_id: str = ""
    audio_processes: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    audio_started: set[str] = field(default_factory=set, repr=False, compare=False)
    audio_errors: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    audio_runner: Any = field(default=None, repr=False, compare=False)
    audio_ffmpeg: Optional[str] = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self.token_expires_at <= 0:
            self.token_expires_at = float(self.created_at) + float(self.token_ttl_s)
        if self.token_progress_ms < 0:
            self.token_progress_ms = int(self.view_offset_ms or 0)

    def active_directory(self) -> Optional[Path]:
        if self.directory is None:
            return None
        if self.stream_subdir:
            return self.directory / self.stream_subdir
        return self.directory

    def master_url(self) -> str:
        if not self.playable:
            return ""
        if self.stream_subdir:
            return (
                f"/api/playback/sessions/{self.session_id}/{self.token}"
                f"/{self.stream_subdir}/master.m3u8"
            )
        return f"/api/playback/sessions/{self.session_id}/{self.token}/master.m3u8"

    def quality_payload(self) -> dict[str, Any]:
        width = 0
        height = 0
        hdr = ""
        if self.probe is not None:
            for stream in self.probe.streams:
                if stream.codec_type == "video":
                    width = int(stream.width or 0)
                    height = int(stream.height or 0)
                    hdr = str(stream.hdr or "")
                    break
        if self.quality != ORIGINAL_QUALITY or self.plan == "transcode":
            delivery = "transcode"
        elif self.plan == "direct":
            delivery = "direct"
        elif self.plan in {"remux", "audio", "try"}:
            delivery = "remux"
        else:
            delivery = "transcode"
        return build_quality_metadata(
            current=self.quality,
            source_width=width,
            source_height=height,
            source_hdr=hdr,
            delivery=delivery,
            source_bitrate_kbps=_probe_source_kbps(self.probe),
        )

    def public(self) -> dict[str, Any]:
        refresh_warm_start(self)
        offset = int(self.view_offset_ms or 0)
        playlist_url = self.master_url()
        audio_tracks = []
        for rendition in self.audio_renditions:
            status = audio_rendition_status(self, rendition)
            audio_tracks.append(
                {
                    "id": rendition.track_id,
                    "index": int(rendition.index),
                    "language": rendition.language,
                    "language_code": rendition.language_code,
                    "channels": int(rendition.channels or 0),
                    "channel_layout": rendition.channel_layout,
                    "codec": rendition.codec,
                    "title": rendition.title,
                    "default": bool(rendition.default),
                    "selected": rendition.track_id == self.selected_audio_stream_id,
                    "needs_transcode": bool(rendition.needs_transcode),
                    "status": status,
                    "ready": status == "ready",
                }
            )
        body = {
            "session_id": self.session_id,
            "rating_key": self.rating_key,
            "plan": self.plan,
            "reason": self.reason,
            "playable": self.playable,
            "state": session_playback_state(self),
            "prepare_ms": prepare_milliseconds(self),
            "ready_at_handoff": self.ready_at_handoff,
            "step": self.step,
            "master_url": playlist_url,
            "playlist_url": playlist_url,
            "version": int(self.version or 1),
            "start_offset_ms": int(self.stream_start_offset_ms or 0),
            "quality": self.quality_payload(),
            "title": self.title,
            "poster_url": self.poster_url,
            "backdrop_url": self.backdrop_url,
            "duration_ms": self.duration_ms,
            "view_offset_ms": offset,
            "can_resume": should_resume_from_offset(offset),
            "media_type": self.media_type or "",
            "show_title": self.show_title or "",
            "season": self.season,
            "episode": self.episode,
            "next_episode": self.next_episode,
            "markers": self.markers,
            "show_rating_key": self.show_rating_key or "",
            "profile": self.profile_id,
            "source_reason": self.source_reason,
            "provider": self.provider,
            "audio_tracks": audio_tracks,
            "selected_audio_stream_id": self.selected_audio_stream_id or "",
            "subtitle_tracks": list(self.subtitle_tracks),
        }
        if self.library_session_id:
            body["library_session_id"] = self.library_session_id
        return body


def reset_engine_sessions() -> None:
    with _LOCK:
        for session in _SESSIONS.values():
            _stop_process(session)
        _SESSIONS.clear()


def active_engine_sessions(*, now: Optional[float] = None, window_s: float = 120.0) -> list[EngineSession]:
    """Engine plays that fetched media or reported progress in the last ``window_s``."""
    now = time.time() if now is None else float(now)
    with _LOCK:
        sessions = list(_SESSIONS.values())
    return [
        session
        for session in sessions
        if session.playable
        and not session.cancelled
        and max(float(session.last_activity_at or 0.0), float(session.created_at or 0.0)) >= now - window_s
    ]


def get_engine_session(session_id: str, *, user_id: str = "") -> EngineSession:
    with _LOCK:
        session = _SESSIONS.get(str(session_id or "").strip())
    if session is None:
        raise PlaybackError("Playback session is not valid.", status_code=404)
    if user_id and session.user_id and session.user_id != user_id:
        raise PlaybackError("Playback session is not valid.", status_code=404)
    return session


def media_token_expired(session: EngineSession) -> bool:
    """True once the session has ended, or the play has been still for the TTL."""
    if session.cancelled:
        return True
    return float(session.clock()) >= float(session.token_expires_at)


def renew_media_token(session: EngineSession) -> None:
    """Keep the same path token alive while this play is still moving."""
    if session.cancelled:
        return
    now = float(session.clock())
    session.token_expires_at = now + float(session.token_ttl_s)
    session.last_activity_at = now


def session_for_token(session_id: str, token: str) -> EngineSession:
    session = get_engine_session(session_id)
    if not secrets.compare_digest(session.token, str(token or "")):
        raise PlaybackError("Playback session is not valid.", status_code=404)
    if media_token_expired(session):
        raise PlaybackError("Playback session is not valid.", status_code=404)
    return session


def _playlist_ready(session: EngineSession) -> bool:
    active = session.active_directory()
    if active is None:
        return False
    playlist = active / "av" / "stream.m3u8"
    try:
        return playlist.is_file()
    except OSError:
        return False


def prepare_milliseconds(session: EngineSession) -> int:
    """How long preparation has taken, frozen once the film is ready or has moved on."""
    if session.prepare_frozen_ms is not None:
        return session.prepare_frozen_ms
    end = session.ready_at if session.ready_at is not None else float(session.clock())
    return max(0, int(round((end - session.created_at) * 1000)))


def refresh_warm_start(session: EngineSession) -> None:
    """Stamp readiness. A preroll whose engine died moves to the library plan.

    The member is still watching the bumper, so this is not a failed play.
    A session that was not opened for a preroll keeps today's failed state.
    """
    if session.ready_at is None and _playlist_ready(session):
        session.ready_at = float(session.clock())
    if (
        not session.warm
        or session.cancelled
        or session.handoff_at is not None
        or session.library_fallback
    ):
        return
    if session.ready_at is not None or not session.playable:
        return
    if not _process_exited(session.process):
        return
    session.library_fallback = True
    session.plan = "library"
    from projectionist.engine.warmup import set_step

    set_step(session, "falling_back")
    session.playable = False
    session.reason = (
        "The film was not ready during the preroll, so playback continues on the library path."
    )
    session.source_reason = ""
    session.provider = ""
    session.prepare_frozen_ms = max(
        0, int(round((float(session.clock()) - session.created_at) * 1000))
    )


def note_handoff(session: EngineSession) -> None:
    """Record whether the film was ready when the preroll handed off. The first call wins."""
    refresh_warm_start(session)
    if session.handoff_at is not None:
        return
    session.handoff_at = float(session.clock())
    session.ready_at_handoff = session_playback_state(session) == "ready"


def session_playback_state(session: EngineSession) -> str:
    """``preparing`` until the media playlist exists, then ``ready`` or ``failed``.

    A session that is not an engine playlist has no state. ffmpeg exiting
    before the file exists is failed, so the client can leave immediately.
    A process that has not started yet is still preparing.
    """
    active = session.active_directory()
    if not session.playable or active is None:
        return ""
    playlist = active / "av" / "stream.m3u8"
    try:
        ready = playlist.is_file()
    except OSError:
        ready = False
    if ready:
        return "ready"
    if session.cancelled or _process_exited(session.process):
        return "failed"
    return "preparing"


def _media_playlist(relative: str) -> bool:
    return relative.rsplit("/", 1)[-1] == "stream.m3u8"


def _process_exited(process: Any) -> bool:
    """True once ffmpeg has a return code. A process that has not started is still live."""
    if process is None:
        return False
    try:
        return process.poll() is not None
    except OSError:
        return False


def _audio_playlist_track_id(relative: str) -> str:
    parts = [p for p in str(relative or "").strip().strip("/").split("/") if p]
    if len(parts) == 3 and parts[0] == "audio" and parts[2] == "stream.m3u8":
        return parts[1]
    if len(parts) == 4 and parts[1] == "audio" and parts[3] == "stream.m3u8":
        return parts[2]
    return ""


def _find_audio_rendition(session: EngineSession, track_id: str) -> Any:
    wanted = str(track_id or "").strip()
    for item in session.audio_renditions:
        if str(getattr(item, "track_id", "") or "") == wanted:
            return item
    return None


def audio_rendition_status(session: EngineSession, rendition: Any) -> str:
    """Status of one audio track: ``ready``, ``preparing``, ``error``, or ``idle``."""
    if len(session.audio_renditions) <= 1:
        if not session.playable:
            return "idle"
        state = session_playback_state(session)
        if state == "ready":
            return "ready"
        if state == "failed":
            return "error"
        return "preparing"
    active_dir = session.active_directory()
    if active_dir is None:
        return "idle"
    track_id = str(getattr(rendition, "track_id", "") or "")
    playlist = active_dir / "audio" / track_id / "stream.m3u8"
    try:
        if playlist.is_file():
            return "ready"
    except OSError:
        pass
    if track_id in session.audio_errors:
        return "error"
    if track_id in session.audio_started:
        process = session.audio_processes.get(track_id)
        if session.cancelled or _process_exited(process):
            return "error"
        return "preparing"
    return "idle"


def ensure_audio_rendition(
    session: EngineSession,
    track_id: str,
    *,
    runner: Any = None,
    ffmpeg: Optional[str] = None,
) -> None:
    """Start at most one ffmpeg process for ``track_id`` on demand."""
    rendition = _find_audio_rendition(session, track_id)
    if rendition is None or len(session.audio_renditions) <= 1:
        return
    with _LOCK:
        active_dir = session.active_directory()
        if session.cancelled or active_dir is None or session.source_path is None:
            return
        playlist = active_dir / "audio" / rendition.track_id / "stream.m3u8"
        try:
            if playlist.is_file():
                return
        except OSError:
            pass
        if rendition.track_id in session.audio_started:
            return
        session.audio_started.add(rendition.track_id)
        session.audio_errors.pop(rendition.track_id, None)
        directory = active_dir
        source_path = Path(session.source_path)
        chosen_runner = runner if runner is not None else session.audio_runner
        chosen_ffmpeg = ffmpeg or session.audio_ffmpeg
        max_channels = int(session.max_channels or 0)
        raw_seek_ms = int(session.seek_input_offset_ms or session.stream_start_offset_ms or 0)
        offset_s = max(0.0, raw_seek_ms / 1000.0)
        accurate_seek = session.plan == "transcode"
        video_start_s = max(0, int(session.stream_start_offset_ms or 0)) / 1000.0
        expected_version = session.version

    from projectionist.engine.audio import start_audio_rendition

    def _still_wanted() -> bool:
        return not session.cancelled and session.version == expected_version

    def _attach(process: Any) -> bool:
        with _LOCK:
            if session.cancelled or session.version != expected_version:
                return False
            session.audio_processes[rendition.track_id] = process
            return True

    try:
        start_audio_rendition(
            source_path,
            directory,
            rendition,
            runner=chosen_runner,
            ffmpeg=chosen_ffmpeg,
            still_wanted=_still_wanted,
            attach=_attach,
            max_channels=max_channels,
            offset_s=offset_s,
            accurate_seek=accurate_seek,
            video_start_s=video_start_s,
        )
    except Exception as error:  # noqa: BLE001
        with _LOCK:
            session.audio_started.discard(rendition.track_id)
            session.audio_errors[rendition.track_id] = str(error) or "Could not prepare audio track."


def select_engine_audio(session: EngineSession, audio_stream_id: str) -> dict[str, Any]:
    """Select an engine audio track, starting on-demand transcoding if needed."""
    track_id = str(audio_stream_id or "").strip()
    rendition = _find_audio_rendition(session, track_id)
    if rendition is None:
        raise PlaybackError("That audio track is not available for this title.", status_code=400)
    if len(session.audio_renditions) > 1:
        ensure_audio_rendition(session, rendition.track_id)
        err = session.audio_errors.get(rendition.track_id)
        if err:
            raise PlaybackError(err, status_code=502)
    session.selected_audio_stream_id = rendition.track_id
    return session.public()


def _audio_playlist_failure(session: EngineSession, track_id: str) -> Optional[PlaybackError]:
    if session.cancelled:
        return PlaybackError("Playback session is not valid.", status_code=404)
    err = session.audio_errors.get(track_id)
    if err:
        return PlaybackError(err, status_code=502)
    process = session.audio_processes.get(track_id)
    if _process_exited(process):
        return PlaybackError(_FFMPEG_FAILED, status_code=502)
    return None


def _playlist_failure(session: EngineSession) -> Optional[PlaybackError]:
    """Why a live session still has no media playlist. None means keep waiting.

    An unknown or stopped session is a 404 from the lookup, before this runs.
    ffmpeg leaving without the file is its own error. A segment that is not
    the media playlist stays a 404 so the player can retry that one file.
    """
    if session.cancelled:
        return PlaybackError("Playback session is not valid.", status_code=404)
    if _process_exited(session.process):
        return PlaybackError(_FFMPEG_FAILED, status_code=502)
    return None


def resolve_session_file(
    session: EngineSession,
    relative: str,
    *,
    wait_s: Optional[float] = None,
    sleep: Any = time.sleep,
    clock: Any = time.monotonic,
) -> Path:
    if session.directory is None:
        raise PlaybackError("This session has no stream.", status_code=404)
    raw = str(relative or "").strip().lstrip("/")
    if not raw or ".." in raw.split("/") or raw.startswith(("http:", "https:", "//")):
        raise PlaybackError("Invalid stream path", status_code=400)
    root = session.directory.resolve()
    candidate = (root / raw).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise PlaybackError("Invalid stream path", status_code=400) from error
    if candidate.is_file():
        return candidate
    audio_track_id = _audio_playlist_track_id(raw)
    if audio_track_id and _find_audio_rendition(session, audio_track_id) is not None:
        ensure_audio_rendition(session, audio_track_id)
        if candidate.is_file():
            return candidate
        failure = _audio_playlist_failure(session, audio_track_id)
        if failure is not None:
            raise failure
        limit = float(_PLAYLIST_WAIT_S if wait_s is None else wait_s)
        if limit > 0:
            deadline = clock() + limit
            while clock() < deadline:
                if candidate.is_file():
                    return candidate
                failure = _audio_playlist_failure(session, audio_track_id)
                if failure is not None:
                    raise failure
                remaining = deadline - clock()
                if remaining <= 0:
                    break
                sleep(min(0.2, remaining))
            if candidate.is_file():
                return candidate
            failure = _audio_playlist_failure(session, audio_track_id)
            if failure is not None:
                raise failure
        raise PlaybackError(_PLAYLIST_NOT_READY, status_code=503)
    if not _media_playlist(raw):
        raise PlaybackError("Stream segment is not ready.", status_code=404)
    failure = _playlist_failure(session)
    if failure is not None:
        raise failure
    limit = float(_PLAYLIST_WAIT_S if wait_s is None else wait_s)
    if limit > 0:
        deadline = clock() + limit
        while clock() < deadline:
            if candidate.is_file():
                return candidate
            failure = _playlist_failure(session)
            if failure is not None:
                raise failure
            remaining = deadline - clock()
            if remaining <= 0:
                break
            sleep(min(0.2, remaining))
        if candidate.is_file():
            return candidate
        failure = _playlist_failure(session)
        if failure is not None:
            raise failure
    raise PlaybackError(_PLAYLIST_NOT_READY, status_code=503)


def _terminate_process(session: EngineSession) -> None:
    """Stop any running ffmpeg process for ``session`` without cancelling the session."""
    process = session.process
    session.process = None
    if process is not None:
        try:
            if process.poll() is None:
                process.terminate()
        except OSError:
            pass
    for proc in list(session.audio_processes.values()):
        if proc is None:
            continue
        try:
            if proc.poll() is None:
                proc.terminate()
        except OSError:
            pass
    session.audio_processes.clear()
    session.audio_started.clear()
    session.audio_errors.clear()


def _stop_process(session: EngineSession) -> None:
    session.cancelled = True
    _terminate_process(session)


def open_engine_session(
    asset: MediaAsset,
    profile: DeviceProfile,
    *,
    user_id: str,
    title: str,
    poster_url: str = "",
    backdrop_url: str = "",
    duration_ms: int,
    view_offset_ms: int,
    data_dir: Path,
    runner: Any = None,
    ffmpeg: Optional[str] = None,
    force_reason: str = "",
    captions: Optional[Sequence[CaptionRendition]] = None,
    source: Any = None,
    ready_copy: Any = None,
    warm: bool = False,
    media_type: str = "",
    show_title: str = "",
    season: Optional[int] = None,
    episode: Optional[int] = None,
    next_episode: Optional[dict[str, Any]] = None,
    markers: Optional[dict[str, Optional[dict[str, int]]]] = None,
    show_rating_key: str = "",
) -> EngineSession:
    from projectionist.engine.audio import audio_encode_codec
    from projectionist.engine.late_sound import first_audio_index, sound_is_late

    planned = plan_playback(
        asset,
        profile,
        source=source,
        failed_tries=failed_try_keys(data_dir),
        ready_copy=ready_copy,
        replaced=title_is_replaced(data_dir, str(asset.rating_key or "")),
    )
    play_asset = ready_copy if planned.get("from_copy") and ready_copy is not None else asset
    plan = str(planned["plan"])
    reason = str(planned["reason"])
    source_reason = str(planned.get("source_reason") or "")
    provider = str(planned.get("provider") or "")
    audio_codec = ""
    needs_audio = plan == "audio" or (plan == "try" and bool(planned.get("audio_transcode")))
    if (
        plan in {"remux", "direct", "try"}
        and not needs_audio
        and audio_encode_codec(profile)
        and sound_is_late(play_asset.local_path, first_audio_index(play_asset.probe))
    ):
        needs_audio = True  # a copied track would lose its wait
    if needs_audio:
        audio_codec = audio_encode_codec(profile)
        if not audio_codec:
            plan = "plex-fallback"
            reason = (
                f"{profile.id} has no audio codec this server can encode, "
                "so this title stays on the Plex path"
            )
            source_reason = ""
            provider = ""
    if force_reason:
        plan = "plex-fallback"
        reason = force_reason
        source_reason = ""
        provider = ""
    playable = (
        not force_reason
        and plan in {"remux", "direct", "audio", "try"}
        and bool(play_asset.local_path)
        and play_asset.probe is not None
    )
    from projectionist.engine.audio import build_audio_renditions, convert_late_tracks, pick_initial_audio_rendition

    audio_renditions = build_audio_renditions(play_asset.probe, profile)
    initial_audio = pick_initial_audio_rendition(audio_renditions)
    multi_audio = len(audio_renditions) > 1
    if multi_audio and playable:
        # After the first choice is made, so a late track is not passed over for another language.
        audio_renditions = convert_late_tracks(audio_renditions, play_asset.local_path, profile)
        initial_audio = next((r for r in audio_renditions if initial_audio and r.track_id == initial_audio.track_id), None)
    resolved_duration_ms = max(0, int(duration_ms or 0))
    if (
        resolved_duration_ms <= 0
        and play_asset.probe is not None
        and play_asset.probe.duration_s > 0
    ):
        resolved_duration_ms = int(round(play_asset.probe.duration_s * 1000))
    session = EngineSession(
        session_id=str(uuid.uuid4()),
        token=secrets.token_urlsafe(24),
        rating_key=asset.rating_key,
        user_id=str(user_id or ""),
        plan=plan,
        reason=reason,
        playable=False,
        title=title,
        poster_url=str(poster_url or ""),
        backdrop_url=str(backdrop_url or ""),
        duration_ms=resolved_duration_ms,
        view_offset_ms=max(0, int(view_offset_ms or 0)),
        profile_id=profile.id,
        media_type=str(media_type or ""),
        show_title=str(show_title or ""),
        season=season,
        episode=episode,
        next_episode=next_episode,
        markers=parse_plex_markers(markers) if markers is not None else empty_markers(),
        show_rating_key=str(show_rating_key or ""),
        source_reason=source_reason if plan == "source-transcode" else "",
        provider=provider if plan == "source-transcode" else "",
        data_dir=Path(data_dir),
        warm=bool(warm),
        source_path=Path(str(play_asset.local_path)) if play_asset.local_path else None,
        probe=play_asset.probe,
        profile=profile,
        captions=list(captions or []),
        original_plan=plan,
        original_reason=reason,
        original_needs_audio=bool(needs_audio),
        original_audio_codec=str(audio_codec or ""),
        max_channels=int(getattr(profile, "max_channels", 0) or 0),
        audio_renditions=audio_renditions,
        selected_audio_stream_id=initial_audio.track_id if initial_audio else "",
        audio_runner=runner,
        audio_ffmpeg=ffmpeg,
        subtitle_tracks=[
            caption.to_public_dict()
            for caption in (captions or [])
            if hasattr(caption, "to_public_dict")
        ],
    )
    if playable:
        directory = Path(data_dir) / "engine" / "sessions" / session.session_id
        media_duration_ms = session.duration_ms
        if (
            media_duration_ms <= 0
            and play_asset.probe is not None
            and play_asset.probe.duration_s > 0
        ):
            media_duration_ms = int(round(play_asset.probe.duration_s * 1000))
            session.duration_ms = media_duration_ms
        # Start HLS remux / audio-transcode directly at the resume offset so
        # resuming near the end of a movie plays immediately instead of
        # remuxing 0:00..offset while holding playback paused.
        resume_ms = (
            session.view_offset_ms
            if plan != "direct" and session.view_offset_ms >= 1500
            else 0
        )
        resume_offset_s = resume_ms / 1000.0
        actual_start_ms = resume_ms
        if resume_offset_s > 0 and runner is None:
            from projectionist.engine.remux import probe_copy_seek_anchor
            from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

            probe_bin = ffmpeg or resolve_ffmpeg()
            if probe_bin:
                anchor_s = probe_copy_seek_anchor(
                    Path(str(play_asset.local_path)),
                    resume_offset_s,
                    ffmpeg=probe_bin,
                )
                if anchor_s is not None:
                    actual_start_ms = max(0, int(round(anchor_s * 1000)))
        if resume_ms > 0:
            session.stream_start_offset_ms = actual_start_ms
            session.seek_input_offset_ms = resume_ms
        caption_offset_s = actual_start_ms / 1000.0
        try:
            if multi_audio and initial_audio is not None:
                from projectionist.engine.warmup import set_step

                set_step(session, "encoding_audio" if initial_audio.needs_transcode else "remuxing")
                session.directory = directory
                session.process = start_remux(
                    Path(str(play_asset.local_path)),
                    directory,
                    probe=play_asset.probe,
                    file_size=int(play_asset.probe.size if play_asset.probe else 0),
                    duration_ms=media_duration_ms,
                    runner=runner,
                    ffmpeg=ffmpeg,
                    captions=list(captions or []),
                    offset_s=resume_offset_s,
                    caption_offset_s=caption_offset_s,
                    audio_codec=initial_audio.output_codec,
                    audio_channels=initial_audio.output_channels if initial_audio.needs_transcode else 0,
                    audio_renditions=audio_renditions,
                    default_audio_id=initial_audio.track_id,
                )
                ensure_audio_rendition(session, initial_audio.track_id)
            elif needs_audio:
                from projectionist.engine.audio import start_audio_transcode

                expected_version = session.version

                def _still_wanted() -> bool:
                    return not session.cancelled and session.version == expected_version

                def _attach(process: Any) -> bool:
                    with _LOCK:
                        if session.cancelled or session.version != expected_version:
                            return False
                        session.process = process
                        return True

                from projectionist.engine.warmup import set_step

                set_step(session, "encoding_audio")
                start_audio_transcode(
                    Path(str(play_asset.local_path)),
                    directory,
                    probe=play_asset.probe,
                    file_size=int(play_asset.probe.size if play_asset.probe else 0),
                    duration_ms=media_duration_ms,
                    audio_codec=audio_codec,
                    runner=runner,
                    ffmpeg=ffmpeg,
                    captions=list(captions or []),
                    still_wanted=_still_wanted,
                    attach=_attach,
                    max_channels=int(getattr(profile, "max_channels", 0) or 0),
                    offset_s=resume_offset_s,
                    caption_offset_s=caption_offset_s,
                )
            else:
                from projectionist.engine.warmup import set_step

                set_step(session, "remuxing")
                session.process = start_remux(
                    Path(str(play_asset.local_path)),
                    directory,
                    probe=play_asset.probe,
                    file_size=int(play_asset.probe.size if play_asset.probe else 0),
                    duration_ms=media_duration_ms,
                    runner=runner,
                    ffmpeg=ffmpeg,
                    captions=list(captions or []),
                    offset_s=resume_offset_s,
                    caption_offset_s=caption_offset_s,
                )
        except FileNotFoundError:
            from projectionist.engine.warmup import set_step

            session.plan = "plex-fallback"
            session.reason = "ffmpeg is not available, so this title stays on the Plex path"
            session.playable = False
            set_step(session, "falling_back")
            session.source_reason = ""
            session.provider = ""
        else:
            session.directory = directory
            session.playable = True
            session.plan = plan
            session.reason = reason
    with _LOCK:
        _SESSIONS[session.session_id] = session
    return session


def _media_request_is_playback(name: str) -> bool:
    """A media playlist or a segment means the player is still playing.

    The master playlist is the index. Fetching it alone does not move the film.
    """
    if name == "stream.m3u8":
        return True
    return name.endswith((".m4s", ".mp4", ".vtt"))


def note_session_media(session: EngineSession, relative: str) -> None:
    """Remember which playlist this client actually asked for."""
    name = str(relative or "").strip().lstrip("/").rsplit("/", 1)[-1]
    if name == "master.m3u8":
        session.master_seen = True
    elif name == "stream.m3u8":
        session.media_playlist_seen = True
    if _media_request_is_playback(name):
        renew_media_token(session)


def note_playback_progress(session: EngineSession, time_ms: int) -> bool:
    """Renew the path token when the playhead has moved. The same position does not."""
    current = max(0, int(time_ms or 0))
    if current == int(session.token_progress_ms):
        return False
    session.token_progress_ms = current
    session.view_offset_ms = current
    renew_media_token(session)
    return True


def _remember_fast_failed_try(session: EngineSession) -> None:
    """A try whose master was fetched and whose media playlist was not.

    Safari can reject the master and never ask for ``av/stream.m3u8``. That
    is a failed try, so the next play does not open another one. A play that
    did ask for the media playlist is left to the first-frame report.
    """
    if session.plan != "try" or session.data_dir is None:
        return
    if not session.master_seen or session.media_playlist_seen:
        return
    from projectionist.engine.tries import record_first_frame

    record_first_frame(
        session.data_dir,
        rating_key=session.rating_key,
        profile_id=session.profile_id,
        arrived=False,
    )


def switch_engine_session_quality(
    session: EngineSession,
    *,
    quality: str,
    offset_ms: Optional[int] = None,
    runner: Any = None,
    ffmpeg: Optional[str] = None,
) -> EngineSession:
    """Switch an active engine session to a quality step (or back to Original) at ``offset_ms``.

    Stops the prior ffmpeg process cleanly before spawning the new one so only
    one ffmpeg process remains open for the session.
    """
    try:
        parsed_quality = parse_playback_quality(quality)
    except ValueError as err:
        raise PlaybackError(str(err), status_code=400) from err
    if session.cancelled or not session.playable or session.directory is None or not session.source_path:
        raise PlaybackError("This playback session cannot switch quality.", status_code=400)

    source_width = 0
    source_height = 0
    if session.probe is not None:
        for stream in session.probe.streams:
            if stream.codec_type == "video":
                source_width = int(stream.width or 0)
                source_height = int(stream.height or 0)
                break

    step = effective_quality_step(
        parsed_quality,
        source_width=source_width,
        source_height=source_height,
        source_bitrate_kbps=_probe_source_kbps(session.probe),
    )
    target_quality = step.id if step is not None else ORIGINAL_QUALITY
    offset = max(0, int(session.view_offset_ms if offset_ms is None else offset_ms))
    offset_s = offset / 1000.0

    binary = ffmpeg
    if not binary and runner is None:
        from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

        binary = resolve_ffmpeg()
        if not binary:
            raise PlaybackError("ffmpeg is not available for quality switching.", status_code=503)

    media_duration_ms = int(session.duration_ms or 0)
    if (
        media_duration_ms <= 0
        and session.probe is not None
        and session.probe.duration_s > 0
    ):
        media_duration_ms = int(round(session.probe.duration_s * 1000))
        session.duration_ms = media_duration_ms
    file_size = int(session.probe.size if session.probe is not None else 0)
    source = Path(session.source_path)

    next_version = int(session.version or 1) + 1
    next_subdir = f"v{next_version}"
    next_dir = session.directory / next_subdir

    # Keep previous state so a spawn failure does not corrupt metadata.
    prev_version = session.version
    prev_subdir = session.stream_subdir
    prev_quality = session.quality
    prev_plan = session.plan
    prev_reason = session.reason
    prev_offset = session.view_offset_ms
    prev_start_offset = session.stream_start_offset_ms
    prev_seek_input_offset = session.seek_input_offset_ms

    multi_audio = len(session.audio_renditions) > 1
    selected_rendition = (
        _find_audio_rendition(session, session.selected_audio_stream_id)
        or (session.audio_renditions[0] if session.audio_renditions else None)
    )

    # Stop the previous ffmpeg process first so only one ffmpeg stays open.
    with _LOCK:
        session.version = next_version
        _terminate_process(session)

    try:
        if step is not None:
            tprof = transcode_profile_for_quality(session.profile, step)
            proc = start_quality_transcode(
                source,
                next_dir,
                probe=session.probe,
                file_size=file_size,
                duration_ms=media_duration_ms,
                max_width=tprof.max_width,
                max_height=tprof.max_height,
                max_bitrate_kbps=tprof.max_bitrate_kbps,
                audio_codec=(
                    selected_rendition.output_codec
                    if (multi_audio and selected_rendition is not None and selected_rendition.output_codec)
                    else tprof.audio_codec
                ),
                max_channels=tprof.max_channels,
                offset_s=offset_s,
                runner=runner,
                ffmpeg=binary,
                captions=session.captions,
                audio_renditions=session.audio_renditions if multi_audio else None,
                default_audio_id=selected_rendition.track_id if (multi_audio and selected_rendition is not None) else "",
            )
            with _LOCK:
                session.process = proc
                session.plan = "transcode"
                session.reason = f"Transcoding to {step.label} for {session.profile_id}"
                session.quality = target_quality
                session.stream_subdir = next_subdir
                session.view_offset_ms = offset
                session.token_progress_ms = offset
                session.stream_start_offset_ms = offset
                session.seek_input_offset_ms = offset
                session.ready_at = None
            if multi_audio and selected_rendition is not None:
                ensure_audio_rendition(
                    session,
                    selected_rendition.track_id,
                    runner=runner,
                    ffmpeg=binary,
                )
        else:
            actual_start_ms = offset
            if offset_s > 0 and runner is None and binary:
                from projectionist.engine.remux import probe_copy_seek_anchor

                anchor_s = probe_copy_seek_anchor(source, offset_s, ffmpeg=binary)
                if anchor_s is not None:
                    actual_start_ms = max(0, int(round(anchor_s * 1000)))
            if multi_audio and selected_rendition is not None:
                proc = start_remux(
                    source,
                    next_dir,
                    probe=session.probe,
                    file_size=file_size,
                    duration_ms=media_duration_ms,
                    runner=runner,
                    ffmpeg=binary,
                    captions=session.captions,
                    offset_s=offset_s,
                    caption_offset_s=actual_start_ms / 1000.0,
                    audio_codec=selected_rendition.output_codec,
                    audio_channels=(
                        selected_rendition.output_channels
                        if selected_rendition.needs_transcode
                        else 0
                    ),
                    audio_renditions=session.audio_renditions,
                    default_audio_id=selected_rendition.track_id,
                )
                with _LOCK:
                    session.process = proc
            elif session.original_needs_audio and session.original_audio_codec:
                from projectionist.engine.audio import start_audio_transcode

                expected_version = next_version

                def _still_wanted() -> bool:
                    return not session.cancelled and session.version == expected_version

                def _attach(process: Any) -> bool:
                    with _LOCK:
                        if session.cancelled or session.version != expected_version:
                            return False
                        session.process = process
                        return True

                start_audio_transcode(
                    source,
                    next_dir,
                    probe=session.probe,
                    file_size=file_size,
                    duration_ms=media_duration_ms,
                    audio_codec=session.original_audio_codec,
                    runner=runner,
                    ffmpeg=binary,
                    captions=session.captions,
                    still_wanted=_still_wanted,
                    attach=_attach,
                    max_channels=int(getattr(session.profile, "max_channels", 0) or 0),
                    offset_s=offset_s,
                    caption_offset_s=actual_start_ms / 1000.0,
                )
            else:
                proc = start_remux(
                    source,
                    next_dir,
                    probe=session.probe,
                    file_size=file_size,
                    duration_ms=media_duration_ms,
                    runner=runner,
                    ffmpeg=binary,
                    captions=session.captions,
                    offset_s=offset_s,
                    caption_offset_s=actual_start_ms / 1000.0,
                )
                with _LOCK:
                    session.process = proc
            with _LOCK:
                session.plan = session.original_plan or "remux"
                session.reason = session.original_reason or session.reason
                session.quality = ORIGINAL_QUALITY
                session.stream_subdir = next_subdir
                session.view_offset_ms = actual_start_ms
                session.token_progress_ms = actual_start_ms
                session.stream_start_offset_ms = actual_start_ms
                session.seek_input_offset_ms = offset
                session.ready_at = None
            if multi_audio and selected_rendition is not None:
                ensure_audio_rendition(
                    session,
                    selected_rendition.track_id,
                    runner=runner,
                    ffmpeg=binary,
                )
    except Exception as err:
        with _LOCK:
            session.version = prev_version
            session.stream_subdir = prev_subdir
            session.quality = prev_quality
            session.plan = prev_plan
            session.reason = prev_reason
            session.view_offset_ms = prev_offset
            session.stream_start_offset_ms = prev_start_offset
            session.seek_input_offset_ms = prev_seek_input_offset
        if isinstance(err, PlaybackError):
            raise
        raise PlaybackError("Could not switch playback quality.", status_code=502) from err

    renew_media_token(session)
    return session


def _sessions_root(data_dir: Path) -> Path:
    return Path(data_dir) / "engine" / "sessions"


def _remove_session_folder(session: EngineSession) -> None:
    """Delete this session's scratch folder. Only ever a direct child of the sessions root."""
    if session.directory is None:
        return
    drop_captions(session.directory)
    if session.data_dir is None:
        return
    try:
        root = _sessions_root(session.data_dir).resolve()
        target = Path(session.directory).resolve()
    except OSError:
        return
    if target.parent != root or target.name != session.session_id:
        return
    # ffmpeg was just told to stop and may still write a segment; the prune
    # task removes whatever is left.
    shutil.rmtree(target, ignore_errors=True)


def stop_engine_session(session: EngineSession) -> dict[str, Any]:
    _remember_fast_failed_try(session)
    _stop_process(session)
    with _LOCK:
        _SESSIONS.pop(session.session_id, None)
    _remove_session_folder(session)
    return {
        "ok": True,
        "session_id": session.session_id,
        "plan": session.plan,
        "reason": session.reason,
    }


def assert_session_allowed(user: Any, settings: Any, item: dict[str, Any], *, db: Any = None) -> None:
    """Youth ceiling matches library playback. Re-raised for the route."""
    from projectionist.library.playback import assert_youth_allowed as _allow

    try:
        _allow(user, settings, item, db=db)
    except YouthBlockedError:
        raise


def prune_engine_session_folders(
    data_dir: Path,
    *,
    now: Optional[float] = None,
    idle_s: float = SESSION_FOLDER_IDLE_SECONDS,
    grace_s: float = ORPHAN_SESSION_FOLDER_GRACE_SECONDS,
) -> dict[str, int]:
    """Stop sessions idle past ``idle_s`` and delete folders no live session owns.

    Players often leave without calling stop (a closed tab), so their sessions
    and folders stayed until the next restart, and the folders stayed for good.
    """
    now = time.time() if now is None else float(now)
    with _LOCK:
        registered = list(_SESSIONS.values())
    stopped = 0
    for session in registered:
        last = max(float(session.last_activity_at or 0.0), float(session.created_at or 0.0))
        if last < now - idle_s:
            stop_engine_session(session)
            stopped += 1
    root = _sessions_root(data_dir)
    removed = 0
    if root.is_dir():
        with _LOCK:
            live_ids = set(_SESSIONS)
        for child in root.iterdir():
            if child.name in live_ids or child.is_symlink() or not child.is_dir():
                continue
            try:
                if child.stat().st_mtime > now - grace_s:
                    continue
            except OSError:
                continue
            shutil.rmtree(child, ignore_errors=True)
            if not child.exists():
                removed += 1
    if stopped or removed:
        _log.info("Engine session folders: stopped %d idle sessions, removed %d folders", stopped, removed)
    return {"stopped": stopped, "removed": removed}
