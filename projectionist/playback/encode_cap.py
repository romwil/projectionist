"""How many software transcodes may run at once (PERF-018).

A household box that is already encoding should hand the next transcode to
Plex rather than start a second ffmpeg that starves the first. Direct play,
remux, and audio-only copies do not take a slot.

A slot counts only while its ffmpeg runs. A film that is paused for the night
after its conversion finished must not keep the next one waiting.
"""

from __future__ import annotations

import os
import threading
from typing import Callable

_LOCK = threading.Lock()
_HOLDERS: dict[object, Callable[[], bool]] = {}


def encode_limit() -> int:
    """One software transcode on a small box, two when there are more cores."""
    cores = os.cpu_count() or 2
    return 1 if cores <= 4 else 2


def _drop_finished() -> None:
    for holder, running in list(_HOLDERS.items()):
        if not running():
            _HOLDERS.pop(holder, None)


def held_encodes() -> int:
    with _LOCK:
        _drop_finished()
        return len(_HOLDERS)


def acquire_encode_slot(holder: object, running: Callable[[], bool]) -> None:
    """Take a slot for ``holder`` or raise so the session can move to the next step.

    ``running`` says whether the holder's encoder is still at work. It must
    answer True from the moment the slot is taken.
    """
    with _LOCK:
        _drop_finished()
        if holder not in _HOLDERS and len(_HOLDERS) >= encode_limit():
            raise RuntimeError("the household is already converting as many films as this box allows")
        _HOLDERS[holder] = running


def release_encode_slot(holder: object) -> None:
    with _LOCK:
        _HOLDERS.pop(holder, None)


def reset_encode_slots() -> None:
    """Tests start from an empty count."""
    with _LOCK:
        _HOLDERS.clear()
