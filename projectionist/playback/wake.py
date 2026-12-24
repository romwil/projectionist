"""Waking a sleeping disk before a play needs it.

A media array often lets its disks sleep. The first read of a file on a sleeping
disk then waits about ten seconds, and everything that opens the file (the seek
check, ffmpeg, the stall limit) pays for it. A ``DiskWaker`` makes that first
read in the background as early as someone shows interest in a title, and a play
waits for it before anything else opens the file.

It reads a random spot: the start of a file is often still in memory, and
reading that would wake nothing. A file read in the last few minutes is left
alone, so nothing here keeps a disk from going back to sleep.
"""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

logger = logging.getLogger(__name__)

READ_BYTES = 64 * 1024
# Shorter than the spin-down delay people use (15 minutes and up).
RECENT_S = 5 * 60.0
# A dead disk can hold a read for minutes. This many may hang, no more.
MAX_THREADS = 8
_KEEP = 256


def read_random_spot(path: Path) -> None:
    """Read a little of ``path`` from somewhere past its start."""
    handle = os.open(path, os.O_RDONLY)
    try:
        last = max(0, os.fstat(handle).st_size - READ_BYTES)
        os.pread(handle, READ_BYTES, random.randint(min(last, 1024 * 1024), last))  # nosec B311 - not a secret
    finally:
        os.close(handle)


class DiskWaker:
    def __init__(
        self,
        *,
        reader: Callable[[Path], None] = read_random_spot,
        clock: Callable[[], float] = time.monotonic,
        recent_s: float = RECENT_S,
        max_threads: int = MAX_THREADS,
    ) -> None:
        self._reader = reader
        self._clock = clock
        self._recent_s = float(recent_s)
        self._max_threads = int(max_threads)
        self._lock = threading.Lock()
        self._reading: dict[str, threading.Event] = {}
        self._awake: dict[str, float] = {}

    def wake(self, path: Union[str, Path, None]) -> Optional[Any]:
        """Start the read unless one is under way or just happened. Returns what to wait on, or None."""
        name = str(path or "")
        if not name:
            return None
        with self._lock:
            under_way = self._reading.get(name)
            if under_way is not None:
                return under_way
            seen = self._awake.get(name)
            if seen is not None and self._clock() - seen < self._recent_s:
                return None
            if len(self._reading) >= self._max_threads:
                return None
            done = threading.Event()
            self._reading[name] = done
        threading.Thread(target=self._read, args=(name, done), name="disk-wake", daemon=True).start()
        return done

    def wait(self, path: Union[str, Path, None], timeout_s: float) -> int:
        """Wake the disk and wait for it, at most ``timeout_s``. Returns the milliseconds waited."""
        started = time.monotonic()
        done = self.wake(path)
        if done is not None and not done.wait(max(0.0, float(timeout_s))):
            logger.warning("a media disk did not answer in %.0f s", timeout_s)
        return int((time.monotonic() - started) * 1000)

    def _read(self, name: str, done: threading.Event) -> None:
        ok = False
        try:
            self._reader(Path(name))
            ok = True
        except OSError:
            logger.info("could not read a file to wake its disk", exc_info=True)
        finally:
            with self._lock:
                self._reading.pop(name, None)
                if ok:
                    self._awake[name] = self._clock()
                    while len(self._awake) > _KEEP:
                        self._awake.pop(next(iter(self._awake)))
            done.set()
