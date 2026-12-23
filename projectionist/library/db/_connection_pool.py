"""Idle SQLite connections, kept open for the next caller.

Opening a connection makes SQLite open the file, map the WAL index and read the
whole schema. On a network or FUSE-backed ``/config`` that took about 11 ms and
the whole process managed roughly 70 opens a second, however many threads were
waiting, so one page that made a thousand small reads froze everything else.
A query on an open connection takes under 0.1 ms.

A connection is lent to one caller at a time and only returns here clean:
committed, no open cursors (a half-read SELECT would pin an old snapshot), and
default ``row_factory`` and ``isolation_level``. Anything else is closed.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import weakref
from pathlib import Path
from typing import Any, List, Optional, Tuple

MAX_IDLE_CONNECTIONS = 24

FileId = Tuple[int, int]


class PooledConnection(sqlite3.Connection):
    """Remembers its live cursors so they can be closed when it is handed back."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._live_cursors: "weakref.WeakSet[sqlite3.Cursor]" = weakref.WeakSet()
        self.file_id: Optional[FileId] = None

    def cursor(self, *args: Any, **kwargs: Any) -> sqlite3.Cursor:
        cursor = super().cursor(*args, **kwargs)
        self._live_cursors.add(cursor)
        return cursor

    # The built-in shortcuts make their cursor in C and skip ``cursor()``.
    def execute(self, *args: Any) -> sqlite3.Cursor:  # type: ignore[override]
        return self.cursor().execute(*args)

    def executemany(self, *args: Any) -> sqlite3.Cursor:  # type: ignore[override]
        return self.cursor().executemany(*args)

    def executescript(self, *args: Any) -> sqlite3.Cursor:  # type: ignore[override]
        return self.cursor().executescript(*args)

    def close_cursors(self) -> None:
        for cursor in list(self._live_cursors):
            cursor.close()
        self._live_cursors.clear()


def file_id(path: Path) -> Optional[FileId]:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return (found.st_dev, found.st_ino)


class ConnectionPool:
    """Last in, first out, so a quiet server settles on a few warm connections."""

    def __init__(self, path: Path, *, max_idle: int = MAX_IDLE_CONNECTIONS) -> None:
        self._path = Path(path)
        self._max_idle = max(0, int(max_idle))
        self._idle: List[PooledConnection] = []
        self._lock = threading.Lock()
        self._closed = False

    def take(self) -> Optional[PooledConnection]:
        """An idle connection to the file that is at ``path`` now, or None."""
        with self._lock:
            if not self._idle:
                return None
        current = file_id(self._path)
        while True:
            with self._lock:
                if not self._idle:
                    return None
                conn = self._idle.pop()
            # A restored backup is a new file: never answer from the old one.
            if current is not None and conn.file_id == current:
                return conn
            conn.close()

    def give_back(self, conn: sqlite3.Connection) -> None:
        """Keep ``conn`` for the next caller, or close it if it isn't clean."""
        keep = False
        try:
            if isinstance(conn, PooledConnection) and conn.file_id is not None:
                conn.close_cursors()
                keep = not conn.in_transaction and conn.isolation_level == ""
                conn.row_factory = sqlite3.Row
        except sqlite3.Error:
            keep = False
        if keep:
            with self._lock:
                if not self._closed and len(self._idle) < self._max_idle:
                    self._idle.append(conn)  # type: ignore[arg-type]
                    return
        conn.close()

    def idle_count(self) -> int:
        with self._lock:
            return len(self._idle)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()
