"""Films whose sound starts after their picture.

A fragmented MP4 notes a track's late start in an edit list, and players of
fragments ignore those: the first sound is heard with the first picture, and the
whole film is out of step. A copied track can lose its header too, because the
packer has seen no sound when it writes one. So the wait is filled with silence,
which means converting the sound. The picture is still copied.

The file's own header can't be trusted for this (one disc said 0 and started at
11 seconds), so the first packet of the track is read.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from pathlib import Path
from subprocess import SubprocessError, run
from typing import Any, Callable, Optional, Union

# People start to notice sound that is early by about this much.
LATE_FROM_S = 0.1
_TIMEOUT_S = 3.0
_RETRY_S = 60.0
_KEEP = 512
_RATE = 48000

_LOCK = threading.Lock()
# (file, size, mtime, stream) -> (seconds or None when it could not be read, when)
_SEEN: "OrderedDict[tuple[str, int, int, int], tuple[Optional[float], float]]" = OrderedDict()


def _read_gap(path: Path, stream_index: int) -> Optional[float]:
    """Seconds from the start of the file to the first packet of one stream."""
    from projectionist.library.episode_investigate.capabilities import resolve_ffprobe

    ffprobe = resolve_ffprobe()
    if not ffprobe:
        return None
    try:
        done = run(
            [ffprobe, "-v", "error", "-select_streams", str(int(stream_index)), "-read_intervals", "%+#1",
             "-show_entries", "packet=pts_time:format=start_time", "-of", "default=noprint_wrappers=1", str(path)],
            capture_output=True, text=True, timeout=_TIMEOUT_S, check=False,
        )
    except (OSError, SubprocessError):
        return None
    found: dict[str, float] = {}
    for line in done.stdout.splitlines():
        name, _, value = line.partition("=")
        try:
            found.setdefault(name, float(value))
        except ValueError:
            continue
    if "pts_time" not in found:
        return None
    return found["pts_time"] - found.get("start_time", 0.0)


def sound_is_late(
    path: Union[str, Path, None],
    stream_index: Optional[int],
    *,
    reader: Callable[[Path, int], Optional[float]] = _read_gap,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Whether this track starts noticeably after the film does. False when that can't be read.

    The answer is remembered for the file as it is now: a play and its playlist must agree.
    """
    if not path or stream_index is None:
        return False
    try:
        stat = Path(path).stat()
    except OSError:
        return False
    key = (str(path), int(stat.st_size), int(stat.st_mtime_ns), int(stream_index))
    with _LOCK:
        seen = _SEEN.get(key)
    if seen is None or (seen[0] is None and clock() - seen[1] >= _RETRY_S):
        seen = (reader(Path(path), int(stream_index)), clock())
        with _LOCK:
            _SEEN[key] = seen
            while len(_SEEN) > _KEEP:
                _SEEN.popitem(last=False)
    return seen[0] is not None and seen[0] >= LATE_FROM_S


def first_audio_index(probe: Any) -> Optional[int]:
    return next((int(s.index) for s in (getattr(probe, "streams", None) or []) if s.codec_type == "audio"), None)


def silence_until_sound(from_s: float = 0.0) -> list[str]:
    """ffmpeg output options that fill the wait before the first sound with silence.

    ``from_s`` is where the picture starts on ffmpeg's own clock. A copied picture
    starts on the keyframe before the place asked for, so it is below zero then.
    """
    return ["-af", f"aresample={_RATE},aresample=async=1:first_pts={round(from_s * _RATE)}"]
