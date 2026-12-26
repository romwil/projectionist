"""Saves that nobody waits for.

Playing a film must not depend on how fast the disk under the database is. What
a player reports, and the state of its session, go to one background thread per
database file. A job has a key: a newer save under the same key takes the older
one's place, so a slow disk never builds up a backlog of old positions.

Whoever saves keeps the newest value in ``state`` until its job is over, so a read
in between never sees an older one. ``done`` takes the value out again, also when
the save was given up, so memory never disagrees with the database for good.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
import weakref
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

logger = logging.getLogger("projectionist.library.db")

# Play events have a key each. Past this many, new ones are dropped and logged.
MAX_WAITING = 5000
IDLE_EXIT_S = 5.0
RETRY_S = 0.5
MAX_TRIES = 20


@dataclass(frozen=True, eq=False)
class _Job:
    save: Callable[[], Any]
    done: Callable[[], Any] | None
    owner: str
    group: str


class LaterWriter:
    """Runs saves in the order their keys first came, on its own thread."""

    def __init__(self, path: Any) -> None:
        self.path = path
        # Newest values not written yet, kept by the callers under ``lock``.
        self.state: dict[str, Any] = {}
        self.lock = threading.RLock()
        self._jobs: OrderedDict[tuple, _Job] = OrderedDict()
        self._changed = threading.Condition()
        # Held while a save runs, and by whoever needs that none does.
        self._writing = threading.Lock()
        self._thread: threading.Thread | None = None

    def put(
        self,
        key: tuple,
        save: Callable[[], Any],
        *,
        done: Callable[[], Any] | None = None,
        owner: str = "",
        group: str = "activity",
    ) -> None:
        """``done`` runs once the save is over, written or not. ``owner`` is the member it is
        about, and ``group`` what it is erased with (``privacy/registry.py``)."""
        with self._changed:
            if done is None and key not in self._jobs and len(self._jobs) >= MAX_WAITING:
                logger.warning("too many saves are waiting; dropping %s", key[0])
                return
            self._jobs[key] = _Job(save, done, owner, group)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="db-later-writer", daemon=True)
                self._thread.start()
            self._changed.notify_all()

    def wait(self, key: tuple, timeout: float) -> bool:
        """True once nothing is waiting under ``key``."""
        with self._changed:
            return self._changed.wait_for(lambda: key not in self._jobs, timeout)

    def flush(self, timeout: float) -> bool:
        """True once everything is written."""
        if threading.current_thread() is self._thread:
            return False
        with self._changed:
            return self._changed.wait_for(lambda: not self._jobs, timeout)

    @contextmanager
    def held(self, timeout: float) -> Iterator[None]:
        """No save runs inside this block. New ones wait."""
        if not self._writing.acquire(timeout=timeout):
            raise RuntimeError("The database is busy. Try again in a moment.")
        try:
            yield
        finally:
            self._writing.release()

    def discard(self, owner: str, groups: tuple[str, ...]) -> None:
        """Drop what is waiting about this member in these groups. Call it inside ``held``."""
        with self._changed:
            dropped = [(key, job) for key, job in self._jobs.items() if job.owner == owner and job.group in groups]
            for key, _job in dropped:
                del self._jobs[key]
            self._changed.notify_all()
        for _key, job in dropped:
            if job.done is not None:
                job.done()

    def _run(self) -> None:
        tries = 0
        while True:
            with self._changed:
                if not self._changed.wait_for(lambda: bool(self._jobs), IDLE_EXIT_S):
                    self._thread = None
                    return
            with self._writing:
                again = self._save_first(last_try=tries + 1 >= MAX_TRIES)
            tries = tries + 1 if again else 0
            if again:
                time.sleep(RETRY_S)

    def _save_first(self, *, last_try: bool) -> bool:
        """Run the oldest job. True when the database was busy and it should be tried again."""
        with self._changed:
            if not self._jobs:
                return False
            key, job = next(iter(self._jobs.items()))
        try:
            job.save()
        except sqlite3.OperationalError as error:
            if not last_try and Path(self.path).exists():
                logger.warning("a save is waiting for the database (%s): %s", key[0], error)
                return True
            logger.error("gave up on a save (%s)", key[0], exc_info=True)
        except Exception:  # noqa: BLE001 - one bad save never stops the others
            logger.error("a save failed (%s)", key[0], exc_info=True)
        if job.done is not None:
            job.done()
        with self._changed:
            if self._jobs.get(key) is job:
                del self._jobs[key]
            self._changed.notify_all()
        return False


_WRITERS: weakref.WeakValueDictionary[str, LaterWriter] = weakref.WeakValueDictionary()
_WRITERS_LOCK = threading.Lock()


def later_writer(path: Any) -> LaterWriter:
    """The one writer for a database file, however many ``Database`` objects open it."""
    name = str(Path(path).absolute())
    with _WRITERS_LOCK:
        writer = _WRITERS.get(name)
        if writer is None:
            writer = _WRITERS[name] = LaterWriter(path)
        return writer
