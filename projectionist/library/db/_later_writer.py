"""Saves that nobody waits for.

Playing a film must not depend on how fast the disk under the database is. What
a player reports, and the state of its session, go to one background thread per
database file. A job has a key: a newer save under the same key takes the older
one's place, so a slow disk never builds up a backlog of old positions.

Whoever saves keeps the newest value in ``state`` until it is written, so a read
in between never sees an older one.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
import weakref
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Hashable

logger = logging.getLogger("projectionist.library.db")

# Play events have a key each. Past this many, new ones are dropped and logged.
MAX_WAITING = 5000
IDLE_EXIT_S = 5.0
RETRY_S = 0.5
MAX_TRIES = 20


class LaterWriter:
    """Runs saves in the order their keys first came, on its own thread."""

    def __init__(self, path: Any) -> None:
        self.path = path
        # Newest values not written yet, kept by the callers under ``lock``.
        self.state: dict[str, Any] = {}
        self.lock = threading.RLock()
        self._jobs: OrderedDict[Hashable, Callable[[], Any]] = OrderedDict()
        self._changed = threading.Condition()
        self._thread: threading.Thread | None = None

    def put(self, key: Hashable, save: Callable[[], Any]) -> None:
        with self._changed:
            if key not in self._jobs and len(self._jobs) >= MAX_WAITING:
                logger.warning("too many saves are waiting; dropping %s", key)
                return
            self._jobs[key] = save
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="db-later-writer", daemon=True)
                self._thread.start()
            self._changed.notify_all()

    def wait(self, key: Hashable, timeout: float) -> bool:
        """True once nothing is waiting under ``key``."""
        with self._changed:
            return self._changed.wait_for(lambda: key not in self._jobs, timeout)

    def flush(self, timeout: float) -> bool:
        """True once everything is written."""
        if threading.current_thread() is self._thread:
            return False
        with self._changed:
            return self._changed.wait_for(lambda: not self._jobs, timeout)

    def _run(self) -> None:
        tries = 0
        while True:
            with self._changed:
                if not self._changed.wait_for(lambda: bool(self._jobs), IDLE_EXIT_S):
                    self._thread = None
                    return
                key, save = next(iter(self._jobs.items()))
            try:
                save()
            except sqlite3.OperationalError as error:
                tries += 1
                if tries < MAX_TRIES and Path(self.path).exists():
                    logger.warning("a save is waiting for the database (%s): %s", key, error)
                    time.sleep(RETRY_S)
                    continue
                logger.error("gave up on a save (%s)", key, exc_info=True)
            except Exception:  # noqa: BLE001 - one bad save never stops the others
                logger.error("a save failed (%s)", key, exc_info=True)
            tries = 0
            with self._changed:
                if self._jobs.get(key) is save:
                    del self._jobs[key]
                self._changed.notify_all()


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
