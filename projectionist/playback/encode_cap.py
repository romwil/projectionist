"""How many software transcodes may run at once (PERF-018).

A household box that is already encoding should hand the next transcode to
Plex rather than start a second ffmpeg that starves the first. Direct play,
remux, and audio-only copies do not take a slot.
"""

from __future__ import annotations

import os
import threading

_LOCK = threading.Lock()
_HELD = 0


def encode_limit() -> int:
    """One software transcode on a small box, two when there are more cores."""
    cores = os.cpu_count() or 2
    return 1 if cores <= 4 else 2


def held_encodes() -> int:
    with _LOCK:
        return _HELD


def acquire_encode_slot() -> None:
    """Take a slot or raise so the session can move to the next step."""
    global _HELD
    with _LOCK:
        if _HELD >= encode_limit():
            raise RuntimeError("the household is already converting as many films as this box allows")
        _HELD += 1


def release_encode_slot() -> None:
    global _HELD
    with _LOCK:
        if _HELD > 0:
            _HELD -= 1


def reset_encode_slots() -> None:
    """Tests start from an empty count."""
    global _HELD
    with _LOCK:
        _HELD = 0
