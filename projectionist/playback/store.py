"""``playback_sessions`` and ``playback_processes``: sessions that survive a restart.

A session row holds everything needed to pick the play up again: position,
the plan chain, the step in use, quality, audio and subtitle choice, and the
runs made so far. Processes are recorded against their session so a leaked
ffmpeg can be found (``orphans``) and killed.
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


# The saved row's stream (epoch, then runs) is the one being written, or an older one.
_NOT_NEWER = (
    "(COALESCE(json_extract(playback_sessions.data_json, '$.epoch'), 0), "
    "COALESCE(json_array_length(playback_sessions.data_json, '$.runs'), 0)) <= "
    "(json_extract(excluded.data_json, '$.epoch'), json_array_length(excluded.data_json, '$.runs'))"
)


class SessionNotFound(KeyError):
    pass


class SessionStore:
    def __init__(self, db: Any) -> None:
        self._db = db

    def save(self, session: PlaybackSession, *, reopen: bool = False) -> bool:
        """Write the session. A stopped row stays as it is, and the answer is False.
        Only the runtime passes ``reopen``, when it starts a session's stream.

        A copy loaded before another request started a new stream never overwrites it:
        only "still here" (or the stop) is written, and ``session`` catches up."""
        row = session.to_row()
        with self._db.connect() as conn:
            written = conn.execute(
                "INSERT INTO playback_sessions (id, user_id, client, profile_id, rating_key, "
                "position_ms, state, data_json, opened_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET position_ms=excluded.position_ms, "
                "state=excluded.state, data_json=excluded.data_json, "
                "last_seen_at=excluded.last_seen_at, profile_id=excluded.profile_id"
                + ("" if reopen else f" WHERE playback_sessions.state != 'stopped' AND {_NOT_NEWER}"),
                (
                    row["id"],
                    row["user_id"],
                    row["client"],
                    row["profile_id"],
                    row["rating_key"],
                    row["position_ms"],
                    row["state"],
                    row["data_json"],
                    row["opened_at"],
                    row["last_seen_at"],
                ),
            )
            if written.rowcount > 0:
                conn.commit()
                return True
            stopping = session.state == "stopped"
            seen = conn.execute(
                "UPDATE playback_sessions SET last_seen_at = MAX(last_seen_at, ?), "
                "state = CASE WHEN ? THEN 'stopped' ELSE state END, "
                "position_ms = CASE WHEN ? THEN ? ELSE position_ms END "
                "WHERE id = ? AND state != 'stopped'",
                (row["last_seen_at"], stopping, stopping, row["position_ms"], row["id"]),
            )
            conn.commit()
        if seen.rowcount <= 0:
            return False
        session.adopt(self.load(session.id))
        return True

    def newer(self, session: PlaybackSession) -> Optional[PlaybackSession]:
        """The saved session when another request has started a new stream since this copy was loaded."""
        try:
            saved = self.load(session.id)
        except SessionNotFound:
            return None
        return saved if saved.version() > session.version() else None

    def is_stopped(self, session_id: str) -> bool:
        with self._db.connect() as conn:
            row = conn.execute("SELECT state FROM playback_sessions WHERE id = ?", (session_id,)).fetchone()
        return row is not None and row[0] == "stopped"

    def load(self, session_id: str) -> PlaybackSession:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT id, user_id, client, profile_id, rating_key, position_ms, state, "
                "data_json, opened_at, last_seen_at FROM playback_sessions WHERE id = ?",
                (str(session_id or ""),),
            ).fetchone()
        if row is None:
            raise SessionNotFound(session_id)
        return PlaybackSession.from_row(_row_dict(row))

    def active(self, now: Optional[float] = None) -> list[PlaybackSession]:
        del now
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT id, user_id, client, profile_id, rating_key, position_ms, state, "
                "data_json, opened_at, last_seen_at FROM playback_sessions "
                "WHERE state != 'stopped' ORDER BY opened_at"
            ).fetchall()
        return [PlaybackSession.from_row(_row_dict(row)) for row in rows]

    def record_pids(self, session_id: str, pids: Iterable[int]) -> None:
        """Replace the processes recorded for ``session_id`` with ``pids``."""
        now = time.time()
        with self._db.connect() as conn:
            conn.execute("DELETE FROM playback_processes WHERE session_id = ?", (session_id,))
            for pid in sorted({int(p) for p in pids if int(p) > 0}):
                conn.execute(
                    "INSERT OR REPLACE INTO playback_processes (pid, session_id, started_at) "
                    "VALUES (?, ?, ?)",
                    (pid, session_id, now),
                )
            conn.commit()

    def pids_for(self, session_id: str) -> list[int]:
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
    keys = (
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
    return {key: row[i] for i, key in enumerate(keys)}


def dumps(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)
