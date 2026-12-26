"""``playback_sessions`` and ``playback_processes``: sessions that survive a restart.

A session row holds everything needed to pick the play up again: position,
the plan chain, the step in use, quality, audio and subtitle choice, and the
runs made so far. Processes are recorded against their session so a leaked
ffmpeg can be found (``orphans``) and killed.

Nothing here waits for a save: a player must start however slow the disk under the
database is. The newest rows are held in memory and written behind the caller
(``library/db/_later_writer.py``), and every read looks there first.
"""

from __future__ import annotations

import json
import time
from typing import Any, Iterable, Optional

from projectionist.playback.session import PlaybackSession

# A session whose client has not been heard from in this long is closed.
IDLE_CLOSE_S = 120.0
# A paused player may go quiet (a sleeping laptop, a background tab). It keeps its
# place for a day; its media is on disk, so waiting costs no work.
PAUSED_IDLE_CLOSE_S = 24 * 3600.0
# Upkeep that reads the tables directly lets the waiting saves land first.
FLUSH_S = 30.0

_KEYS = (
    "id",
    "user_id",
    "client",
    "profile_id",
    "rating_key",
    "position_ms",
    "state",
    "data_json",
    "opened_at",
    "last_seen_at",
)
_COLUMNS = ", ".join(_KEYS)


class _Waiting:
    """What is not in the database yet. Shared by every store of the same database file."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.pids: dict[str, list[int]] = {}


class SessionNotFound(KeyError):
    pass


class SessionStore:
    def __init__(self, db: Any) -> None:
        self._db = db
        self._later = db.later
        with self._later.lock:
            self._waiting: _Waiting = self._later.state.setdefault("playback_sessions", _Waiting())

    def save(self, session: PlaybackSession, *, reopen: bool = False) -> bool:
        """Keep the session. A stopped one stays as it is, and the answer is False.
        Only the runtime passes ``reopen``, when it starts a session's stream.

        A copy loaded before another request started a new stream never overwrites it:
        only "still here" (or the stop) is kept, and ``session`` catches up."""
        row = session.to_row()
        with self._later.lock:
            saved = self._row(session.id)
            if saved is None:
                self._keep(row)
                return True
            if reopen or (
                saved["state"] != "stopped" and PlaybackSession.from_row(saved).version() <= session.version()
            ):
                self._keep({**row, **{name: saved[name] for name in ("user_id", "client", "rating_key", "opened_at")}})
                return True
            if saved["state"] == "stopped":
                return False
            merged = {**saved, "last_seen_at": max(saved["last_seen_at"], row["last_seen_at"])}
            if session.state == "stopped":
                merged.update(state="stopped", position_ms=row["position_ms"])
            self._keep(merged)
        session.adopt(PlaybackSession.from_row(merged))
        return True

    def _keep(self, row: dict[str, Any]) -> None:
        """Hold the row and have it written. Called with the lock."""
        self._waiting.rows[row["id"]] = row
        self._later.put(
            ("session", row["id"]), lambda: self._write(row), done=lambda: self._written(row), owner=str(row["user_id"] or "")
        )

    def _write(self, row: dict[str, Any]) -> None:
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO playback_sessions (id, user_id, client, profile_id, rating_key, "
                "position_ms, state, data_json, opened_at, last_seen_at) "
                "VALUES (:id, :user_id, :client, :profile_id, :rating_key, "
                ":position_ms, :state, :data_json, :opened_at, :last_seen_at) "
                "ON CONFLICT(id) DO UPDATE SET position_ms=excluded.position_ms, "
                "state=excluded.state, data_json=excluded.data_json, "
                "last_seen_at=excluded.last_seen_at, profile_id=excluded.profile_id",
                row,
            )
            conn.commit()

    def _written(self, row: dict[str, Any]) -> None:
        with self._later.lock:
            if self._waiting.rows.get(row["id"]) is row:
                del self._waiting.rows[row["id"]]

    def _row(self, session_id: str) -> Optional[dict[str, Any]]:
        """The newest row, written or not. Called with the lock."""
        waiting = self._waiting.rows.get(session_id)
        if waiting is not None:
            return waiting
        with self._db.connect() as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM playback_sessions WHERE id = ?", (session_id,)).fetchone()
        return None if row is None else _row_dict(row)

    def newer(self, session: PlaybackSession) -> Optional[PlaybackSession]:
        """The saved session when another request has started a new stream since this copy was loaded."""
        try:
            saved = self.load(session.id)
        except SessionNotFound:
            return None
        return saved if saved.version() > session.version() else None

    def is_stopped(self, session_id: str) -> bool:
        with self._later.lock:
            row = self._row(session_id)
        return row is not None and row["state"] == "stopped"

    def load(self, session_id: str) -> PlaybackSession:
        with self._later.lock:
            row = self._row(str(session_id or ""))
        if row is None:
            raise SessionNotFound(session_id)
        return PlaybackSession.from_row(row)

    def active(self, now: Optional[float] = None) -> list[PlaybackSession]:
        del now
        with self._later.lock:
            with self._db.connect() as conn:
                saved = conn.execute(f"SELECT {_COLUMNS} FROM playback_sessions WHERE state != 'stopped'").fetchall()
            rows = {row["id"]: row for row in map(_row_dict, saved)}
            rows.update(self._waiting.rows)
        ordered = sorted(rows.values(), key=lambda row: row["opened_at"])
        return [PlaybackSession.from_row(row) for row in ordered if row["state"] != "stopped"]

    def record_pids(self, session_id: str, pids: Iterable[int]) -> None:
        """Replace the processes recorded for ``session_id`` with ``pids``."""
        now = time.time()
        found = sorted({int(p) for p in pids if int(p) > 0})

        def write() -> None:
            with self._db.connect() as conn:
                conn.execute("DELETE FROM playback_processes WHERE session_id = ?", (session_id,))
                conn.executemany(
                    "INSERT OR REPLACE INTO playback_processes (pid, session_id, started_at) VALUES (?, ?, ?)",
                    [(pid, session_id, now) for pid in found],
                )
                conn.commit()

        def done() -> None:
            with self._later.lock:
                if self._waiting.pids.get(session_id) is found:
                    del self._waiting.pids[session_id]

        # No owner: a process that outlives its session, erased or not, is found by this row.
        with self._later.lock:
            self._waiting.pids[session_id] = found
            self._later.put(("pids", session_id), write, done=done)

    def pids_for(self, session_id: str) -> list[int]:
        with self._later.lock:
            waiting = self._waiting.pids.get(session_id)
            if waiting is not None:
                return list(waiting)
            with self._db.connect() as conn:
                rows = conn.execute(
                    "SELECT pid FROM playback_processes WHERE session_id = ? ORDER BY pid",
                    (session_id,),
                ).fetchall()
        return [int(row[0]) for row in rows]

    def orphans(self, live_pids: set[int]) -> list[int]:
        """Running pids recorded for a session that is stopped or gone."""
        live = {int(pid) for pid in live_pids}
        if not live:
            return []
        self._later.flush(FLUSH_S)
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT p.pid FROM playback_processes p "
                "LEFT JOIN playback_sessions s ON s.id = p.session_id "
                "WHERE s.id IS NULL OR s.state = 'stopped'"
            ).fetchall()
        return sorted(int(row[0]) for row in rows if int(row[0]) in live)

    def close_idle(self, now: Optional[float] = None, idle_s: float = IDLE_CLOSE_S) -> list[str]:
        """Stop sessions not heard from in ``idle_s`` (a day when paused). Returns their ids."""
        moment = time.time() if now is None else float(now)
        closed: list[str] = []
        for session in self.idle(moment, idle_s):
            session.state = "stopped"
            self.save(session)
            closed.append(session.id)
        return closed

    def idle(self, now: float, idle_s: float = IDLE_CLOSE_S) -> list[PlaybackSession]:
        """Open sessions quiet for longer than their limit."""
        return [
            session
            for session in self.active()
            if float(now) - float(session.last_seen_at or 0.0)
            > (max(float(idle_s), PAUSED_IDLE_CLOSE_S) if session.state == "paused" else float(idle_s))
        ]

    def recover_after_restart(
        self, now: Optional[float] = None, idle_s: float = IDLE_CLOSE_S
    ) -> tuple[list[str], list[str]]:
        """On startup: close idle sessions, mark the rest to re-spawn at their saved position.

        The processes of the previous worker are gone, so every remaining
        session's backend starts again on the next playlist request.
        """
        closed = self.close_idle(now, idle_s)
        respawn: list[str] = []
        for session in self.active():
            session.needs_respawn = True
            self.save(session)
            respawn.append(session.id)
        self._later.flush(FLUSH_S)
        with self._db.connect() as conn:
            conn.execute("DELETE FROM playback_processes")
            conn.commit()
        return closed, respawn

    def forget_closed(self, older_than_s: float = 7 * 24 * 3600, now: Optional[float] = None) -> int:
        moment = time.time() if now is None else float(now)
        with self._db.connect() as conn:
            cursor = conn.execute(
                "DELETE FROM playback_sessions WHERE state = 'stopped' AND last_seen_at < ?",
                (moment - older_than_s,),
            )
            conn.commit()
            return int(cursor.rowcount or 0)


def _row_dict(row: Any) -> dict[str, Any]:
    return {key: row[i] for i, key in enumerate(_KEYS)}


def dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)
