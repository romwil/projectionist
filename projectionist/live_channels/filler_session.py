"""Play one pool clip through the engine (fMP4 remux, no Plex, no Tunarr).

The tune route calls :func:`start_filler_clip` during a flex pad. At most one
filler session stays open per viewer and station: starting the next clip, or
tuning the programme, stops the one before it.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from projectionist.engine.profiles import DeviceProfile, VideoCapability
from projectionist.live_channels.filler_pool import (
    FillerClip,
    clips_for_channel,
    get_filler_pool,
    note_played,
    pick_clips,
    resolve_clip,
)

logger = logging.getLogger(__name__)

# Chrome, Safari and the Apple clients all take H.264 in fMP4 HLS. A clip in any
# other picture format is skipped (the next one plays) instead of asking Plex.
# Audio the browsers cannot play is re-encoded to AAC by the engine.
FILLER_PROFILE = DeviceProfile(
    id="live-filler",
    containers=["mp4", "hls-fmp4"],
    video=[VideoCapability("h264", "5.2")],
    audio=["aac", "mp3"],
    captions=[],
    max_channels=2,
)

_LOCK = threading.Lock()
# (user, station) -> (session id, started at, scratch directory)
_OPEN: Dict[tuple[str, str], tuple[str, float, Optional[Path]]] = {}
_KEY_LOCKS: Dict[tuple[str, str], threading.Lock] = {}
# Clips this process found it cannot play, so it does not open them again. Keyed
# by the file as it is now (size and mtime) and forgotten after an hour, so a
# clip replaced in place, or one that failed on a passing error, is tried again.
_UNPLAYABLE: Dict[tuple[str, int, int], float] = {}
UNPLAYABLE_RETRY_SECONDS = 3600


def _unplayable_key(clip: FillerClip) -> tuple[str, int, int]:
    return (clip.pool_id, int(clip.size), int(clip.mtime_ns))


def _mark_unplayable(clip: FillerClip, now: float) -> None:
    _UNPLAYABLE[_unplayable_key(clip)] = now


def _is_unplayable(clip: FillerClip, now: float) -> bool:
    key = _unplayable_key(clip)
    failed_at = _UNPLAYABLE.get(key)
    if failed_at is None:
        return False
    if now - failed_at >= UNPLAYABLE_RETRY_SECONDS:
        _UNPLAYABLE.pop(key, None)
        return False
    return True
# A viewer who closes the tab never asks for the next clip. Their last session is
# swept the next time anyone's pad needs a clip, once it is this old.
_STALE_SECONDS = 20 * 60


class _NoSource:
    """A plan that needs a transcode is not playable here. Never call Plex."""

    def source_transcode(self, *, reason: str, source_reason: str) -> Dict[str, Any]:
        return {"provider": "none", "reason": reason, "source_reason": source_reason}


def _key_lock(key: tuple[str, str]) -> threading.Lock:
    with _LOCK:
        return _KEY_LOCKS.setdefault(key, threading.Lock())


def _stop_session_id(session_id: str, directory: Optional[Path] = None) -> bool:
    """Stop an engine session and remove its scratch segments.

    The player may already have stopped the session through the engine route, which
    also deletes the folder; ffmpeg can still write a last segment after that, so
    the directory is removed here either way.
    """
    from projectionist.engine.session import get_engine_session, stop_engine_session
    from projectionist.library.playback import PlaybackError

    stopped = False
    try:
        session = get_engine_session(session_id)
    except PlaybackError:
        session = None
    if session is not None:
        directory = directory or session.directory
        stop_engine_session(session)
        stopped = True
    # The clip's segments are scratch space. Nothing replays a pad clip.
    if directory is not None:
        shutil.rmtree(directory, ignore_errors=True)
    return stopped


def stop_filler_sessions(user_id: str, channel_id: str) -> int:
    """Stop this viewer's open filler session on this station. Returns how many."""
    with _LOCK:
        held = _OPEN.pop((str(user_id or ""), str(channel_id or "")), None)
    if held is None:
        return 0
    return 1 if _stop_session_id(held[0], held[2]) else 0


def sweep_stale_filler_sessions(now: float) -> int:
    with _LOCK:
        stale = [k for k, (_sid, at, _dir) in _OPEN.items() if now - at > _STALE_SECONDS]
        held = [_OPEN.pop(k) for k in stale]
    return sum(1 for sid, _at, directory in held if _stop_session_id(sid, directory))


def reset_filler_sessions() -> None:
    with _LOCK:
        _OPEN.clear()
        _KEY_LOCKS.clear()
        _UNPLAYABLE.clear()


def _open_clip(
    clip: FillerClip,
    *,
    user_id: str,
    data_dir: Path,
    runner: Any = None,
    ffmpeg: Optional[str] = None,
):
    from projectionist.engine.probe import ProbeError, probe_file
    from projectionist.engine.session import open_engine_session
    from projectionist.engine.source import MediaAsset

    try:
        probe = probe_file(
            str(clip.path),
            cache_dir=Path(data_dir) / "engine" / "probes",
            runner=runner or subprocess.run,
        )
    except ProbeError:
        return None
    asset = MediaAsset(
        rating_key=f"filler:{clip.pool_id}",
        source_path=str(clip.path),
        local_path=str(clip.path),
        readable=True,
        probe=probe,
    )
    return open_engine_session(
        asset,
        FILLER_PROFILE,
        user_id=user_id,
        title="",
        duration_ms=clip.duration_ms,
        view_offset_ms=0,
        data_dir=Path(data_dir),
        runner=runner,
        ffmpeg=ffmpeg,
        source=_NoSource(),
    )


def start_filler_clip(
    settings: Any,
    user: Any,
    channel_id: str,
    *,
    pad_seed: float,
    remaining_ms: Optional[int],
    now: float,
    data_dir: Path,
    runner: Any = None,
    ffmpeg: Optional[str] = None,
    tried: Sequence[str] = (),
    folders: Optional[Sequence[str]] = None,
    trailers: bool = False,
) -> Optional[Dict[str, Any]]:
    """Open the next clip of this pad's rotation. None when nothing is playable.

    ``remaining_ms`` is the time left in the pad. Clips that fit inside it are
    preferred; the client cuts at the programme start either way.
    """
    clips = clips_for_channel(get_filler_pool(settings, data_dir), settings, folders=folders, trailers=trailers)
    if not clips:
        return None
    user_id = str(getattr(user, "id", "") or "")
    order: List[FillerClip] = pick_clips(
        clips,
        channel_id=channel_id,
        pad_seed=pad_seed,
        now=now,
        max_duration_ms=remaining_ms if remaining_ms and remaining_ms > 0 else None,
    )
    skip = set(tried)
    clock = time.time()
    key = (user_id, str(channel_id))
    # One start per viewer and station at a time: two overlapping tunes must not
    # both pass the stop and leave an untracked session running.
    with _key_lock(key):
        stop_filler_sessions(user_id, channel_id)
        sweep_stale_filler_sessions(time.time())
        for clip in order:
            if clip.pool_id in skip or _is_unplayable(clip, clock):
                continue
            if resolve_clip(clip.pool_id, settings, data_dir) is None:
                continue
            try:
                session = _open_clip(
                    clip, user_id=user_id, data_dir=data_dir, runner=runner, ffmpeg=ffmpeg
                )
            except OSError as error:
                logger.warning("live filler clip could not start: %s", error)
                continue
            if session is None:
                _mark_unplayable(clip, clock)
                continue
            if not session.playable:
                # open_engine_session registers every session. Drop the one that
                # cannot play so it does not stay in the table.
                _stop_session_id(session.session_id, session.directory)
                _mark_unplayable(clip, clock)
                continue
            with _LOCK:
                _OPEN[key] = (session.session_id, time.time(), session.directory)
            note_played(channel_id, clip.pool_id, now=now)
            return {
                "stream_url": session.master_url(),
                "session_id": session.session_id,
                "rating_key": session.rating_key,
                "duration_ms": clip.duration_ms,
                "playback_kind": "hls",
                "engine_session": True,
            }
    return None


__all__ = [
    "FILLER_PROFILE",
    "reset_filler_sessions",
    "resolve_clip",
    "start_filler_clip",
    "stop_filler_sessions",
]
