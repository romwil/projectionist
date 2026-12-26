"""Server-side play events. Recording one must never break playback.

Fallback reasons: every ``fallback`` event (server, web, Apple) carries a short
snake_case code in ``detail.reason`` so the owner report can group them across
clients; the human sentence, if any, goes in ``detail.message``. The one
vocabulary is ``FALLBACK_REASONS`` below. Add a code only when none fits.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Optional

from projectionist.playback_log.store import PlayEvent, record_play_events_later

logger = logging.getLogger(__name__)

FALLBACK_REASONS = (
    # The engine plan itself said Plex (server).
    "not_opted_in",  # the client did not ask for an engine session
    "unreadable_file",  # the server cannot read the file
    "no_video",  # no video stream to play
    "video_unsupported",  # the client's profile cannot play the video
    "container_unsupported",  # no fMP4 remux for this container on this profile
    "audio_unsupported",  # no audio codec this server can encode for the profile
    "captions_not_ready",  # captions are not ready as WebVTT
    "ffmpeg_unavailable",
    "not_ready",  # the film was not ready during the preroll
    "no_path_mapping",  # no path mapping turns Plex's file path into one the server can read
    "plex_no_file",  # Plex did not report a file for this title
    "plex_timeout",  # Plex timed out before it reported a file
    # The player left the engine after it opened (web, Apple).
    "engine_failed",  # the session or playlist failed before the first frame
    "engine_not_ready",  # the session was not ready within the warm-up cap
    "engine_no_progress",  # segments stopped flowing before the first frame
    # A Native Play session moved to its next backend by itself (server).
    "backend_dead",  # the backend's producer exited or two segment fetches failed
    "backend_stalled",  # the backend's playlist stopped growing while the player asked
    "start_failed",  # the step could not start, so the next one did
    "quality_unavailable",  # this backend cannot make that quality (a copy, or 4K/HDR)
    "end_of_chain",  # every backend failed; the member saw "can't play this right now"
    "other",
)


def fallback_reason_code(sentence: str) -> str:
    """The vocabulary code for a server plan reason sentence ("other" if none fits)."""
    text = str(sentence or "").lower()
    rules = (
        ("did not opt in", "not_opted_in"),
        ("no path mapping", "no_path_mapping"),
        ("timed out before it reported a file", "plex_timeout"),
        ("did not report a file", "plex_no_file"),
        ("cannot read this file", "unreadable_file"),
        ("no video stream", "no_video"),
        ("captions are not ready", "captions_not_ready"),
        ("ffmpeg is not available", "ffmpeg_unavailable"),
        ("not ready during the preroll", "not_ready"),
        ("no audio codec", "audio_unsupported"),
        ("fmp4 remux", "container_unsupported"),
        ("not playable on", "video_unsupported"),
        ("did not show a picture", "video_unsupported"),
    )
    for needle, code in rules:
        if needle in text:
            return code
    return "other"


def emit_server_event(
    db: Any,
    session_id: str,
    user_id: str,
    kind: str,
    *,
    client: str = "server",
    path: str = "",
    rating_key: str = "",
    profile_id: str = "",
    value_ms: Optional[int] = None,
    **detail: Any,
) -> None:
    """Record an event the server saw (open, fallback, stop). Any failure is logged and swallowed."""
    try:
        record_play_events_later(
            db,
            [
                PlayEvent(
                    event_id=uuid.uuid4().hex,
                    session_id=str(session_id or "") or uuid.uuid4().hex,
                    user_id=str(user_id or ""),
                    client=client,
                    profile_id=str(profile_id or ""),
                    rating_key=str(rating_key or ""),
                    path=path,
                    kind=kind,
                    at=time.time(),
                    value_ms=value_ms,
                    detail=dict(detail),
                )
            ],
            wait_s=0,
        )
    except Exception:  # noqa: BLE001
        logger.warning("could not record server play event %s", kind, exc_info=True)
