"""Per-member viewing progress: Continue Watching, resume and next episode.

Progress belongs to the signed-in member only. Nothing one member watched may
show up for another (docs/roadmap/accepted/2026-12-02-continue-watching-per-member.md).

``user_title_progress`` holds one row per (member, title). It is written from
every in-app progress report (engine and Plex paths) and from Plex watch
sessions that map to a member. The household-wide ``view_offset_ms`` /
``last_viewed_at`` columns on ``library_items`` / ``library_episodes`` are
never read for a member-facing feature.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Sequence

# Matches playback's "finished" rule: 90% of a title at least 30 seconds long.
FINISHED_RATIO = 0.9
MIN_DURATION_FOR_FINISH_MS = 30_000

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS user_title_progress (
    user_id TEXT NOT NULL,
    rating_key TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'movie',
    show_item_id INTEGER,
    show_rating_key TEXT,
    season_number INTEGER,
    episode_number INTEGER,
    offset_ms INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    last_viewed_at INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, rating_key)
);
CREATE INDEX IF NOT EXISTS idx_user_title_progress_recent
    ON user_title_progress (user_id, completed, last_viewed_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_title_progress_show
    ON user_title_progress (user_id, show_item_id);
"""


def ensure_table(conn: Any) -> None:
    conn.executescript(CREATE_SQL)


def _clean(user_id: Any) -> str:
    return str(user_id or "").strip()


def _title_shape(conn: Any, rating_key: str) -> Dict[str, Any]:
    """Media type and, for an episode, its show and number."""
    episode = conn.execute(
        """
        SELECT e.show_item_id, e.season_number, e.episode_number, s.rating_key AS show_rating_key
        FROM library_episodes e LEFT JOIN library_items s ON s.id = e.show_item_id
        WHERE e.rating_key = ?
        """,
        (rating_key,),
    ).fetchone()
    if episode is not None:
        return {
            "media_type": "episode",
            "show_item_id": episode["show_item_id"],
            "show_rating_key": episode["show_rating_key"],
            "season_number": episode["season_number"],
            "episode_number": episode["episode_number"],
        }
    item = conn.execute("SELECT media_type FROM library_items WHERE rating_key = ?", (rating_key,)).fetchone()
    media = str(item["media_type"] or "movie") if item is not None else "movie"
    return {"media_type": media, "show_item_id": None, "show_rating_key": None, "season_number": None, "episode_number": None}


def _upsert(
    conn: Any,
    *,
    user_id: str,
    rating_key: str,
    offset_ms: int,
    duration_ms: int,
    viewed_at: int,
    completed: bool,
    only_if_newer: bool,
    reported_at: Optional[float] = None,
) -> bool:
    """False when the row is newer than this and was left alone."""
    ensure_table(conn)
    shape = _title_shape(conn, rating_key)
    if only_if_newer:
        existing = conn.execute(
            "SELECT last_viewed_at FROM user_title_progress WHERE user_id = ? AND rating_key = ?",
            (user_id, rating_key),
        ).fetchone()
        if existing is not None and int(existing["last_viewed_at"] or 0) >= viewed_at:
            return False
    if reported_at is not None:
        # Saved after the fact: a later "mark watched" or another player's place wins.
        existing = conn.execute(
            "SELECT last_viewed_at, updated_at FROM user_title_progress WHERE user_id = ? AND rating_key = ?",
            (user_id, rating_key),
        ).fetchone()
        if (
            existing is not None
            and float(existing["updated_at"] or 0) > reported_at
            and int(existing["last_viewed_at"] or 0) >= int(reported_at)
        ):
            return False
    conn.execute(
        """
        INSERT INTO user_title_progress (
            user_id, rating_key, media_type, show_item_id, show_rating_key, season_number,
            episode_number, offset_ms, duration_ms, last_viewed_at, completed, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, rating_key) DO UPDATE SET
            media_type = excluded.media_type,
            show_item_id = excluded.show_item_id,
            show_rating_key = excluded.show_rating_key,
            season_number = excluded.season_number,
            episode_number = excluded.episode_number,
            offset_ms = excluded.offset_ms,
            duration_ms = CASE WHEN excluded.duration_ms > 0 THEN excluded.duration_ms ELSE user_title_progress.duration_ms END,
            last_viewed_at = excluded.last_viewed_at,
            completed = CASE WHEN excluded.completed = 1 THEN 1
                             WHEN excluded.offset_ms > 0 THEN 0
                             ELSE user_title_progress.completed END,
            updated_at = excluded.updated_at
        """,
        (
            user_id,
            rating_key,
            shape["media_type"],
            shape["show_item_id"],
            shape["show_rating_key"],
            shape["season_number"],
            shape["episode_number"],
            0 if completed else max(0, int(offset_ms)),
            max(0, int(duration_ms)),
            int(viewed_at),
            1 if completed else 0,
            time.time() if reported_at is None else reported_at,
        ),
    )
    return True


def _forget_waiting(db: Any, user_id: str, rating_keys: Sequence[str]) -> None:
    """A place still waiting to be saved is older than what was just written: don't resume there."""
    later = getattr(db, "later", None)
    if later is None:
        return
    with later.lock:
        waiting = later.state.get("positions", {})
        for key in rating_keys:
            waiting.pop(("position", user_id, key), None)


def _close_until_watched(conn: Any, user_id: str, rating_keys: Sequence[str], *, now: Optional[float] = None) -> None:
    """A finished title closes any until-watched Youth grant on this same write."""
    try:
        from projectionist.youth.grants import close_until_watched_on

        close_until_watched_on(conn, user_id, rating_keys, now=now)
    except Exception:  # noqa: BLE001
        return


def is_finished(offset_ms: int, duration_ms: int) -> bool:
    return duration_ms >= MIN_DURATION_FOR_FINISH_MS and offset_ms >= duration_ms * FINISHED_RATIO


def record_progress(
    db: Any,
    user_id: Any,
    rating_key: Any,
    offset_ms: Any,
    duration_ms: Any = 0,
    *,
    now: Optional[float] = None,
    reported_at: Optional[float] = None,
) -> bool:
    """One in-app progress report for this member (no member: nothing is stored).

    ``reported_at`` is for a report saved later than it came in. The answer is False
    when something newer was saved in between."""
    uid = _clean(user_id)
    key = str(rating_key or "").strip()
    if not uid or not key:
        return True
    offset = max(0, int(offset_ms or 0))
    duration = max(0, int(duration_ms or 0))
    if now is None:
        now = time.time() if reported_at is None else reported_at
    finished = is_finished(offset, duration)
    with db.connect() as conn:
        stored = _upsert(
            conn,
            user_id=uid,
            rating_key=key,
            offset_ms=offset,
            duration_ms=duration,
            viewed_at=int(now),
            completed=finished,
            only_if_newer=False,
            reported_at=reported_at,
        )
        if stored and finished:
            _close_until_watched(conn, uid, [key], now=now)
    if reported_at is None:
        _forget_waiting(db, uid, [key])
    return stored


def mark_watched(db: Any, user_id: Any, rating_key: Any, *, watched: bool, now: Optional[float] = None) -> None:
    """This member marked a title watched (finished) or unwatched (no progress)."""
    uid = _clean(user_id)
    key = str(rating_key or "").strip()
    if not uid or not key:
        return
    with db.connect() as conn:
        ensure_table(conn)
        if watched:
            _upsert(
                conn,
                user_id=uid,
                rating_key=key,
                offset_ms=0,
                duration_ms=0,
                viewed_at=int(time.time() if now is None else now),
                completed=True,
                only_if_newer=False,
            )
            _close_until_watched(conn, uid, [key], now=now)
        else:
            # Keep a fresh row with no progress rather than deleting it: an older
            # Plex session must not bring the progress back on the next sync.
            _upsert(
                conn,
                user_id=uid,
                rating_key=key,
                offset_ms=0,
                duration_ms=0,
                viewed_at=int(time.time() if now is None else now),
                completed=False,
                only_if_newer=False,
            )
            conn.execute(
                "UPDATE user_title_progress SET completed = 0, offset_ms = 0 WHERE user_id = ? AND rating_key = ?",
                (uid, key),
            )
    _forget_waiting(db, uid, [key])


def mark_watched_bulk(
    db: Any,
    user_id: Any,
    rating_keys: Sequence[Any],
    *,
    watched: bool,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Mark many titles watched or unwatched for one member in a single transaction.

    Returns ``updated_rating_keys`` (deduplicated non-empty keys processed) and
    ``changed_rating_keys`` (the subset whose ``completed`` flag actually flipped,
    so callers can offer an exact Undo).
    """
    uid = _clean(user_id)
    ordered_keys: List[str] = []
    seen: set = set()
    for raw in rating_keys:
        key = str(raw or "").strip()
        if key and key not in seen:
            seen.add(key)
            ordered_keys.append(key)
    if not uid or not ordered_keys:
        return {"updated_rating_keys": [], "changed_rating_keys": []}

    stamp = int(time.time() if now is None else now)
    updated_at = time.time()
    target_completed = 1 if watched else 0
    changed_keys: List[str] = []

    with db.connect() as conn:
        ensure_table(conn)
        marks = ",".join("?" for _ in ordered_keys)
        existing_rows = conn.execute(
            f"SELECT rating_key, completed FROM user_title_progress WHERE user_id = ? AND rating_key IN ({marks})",
            (uid, *ordered_keys),
        ).fetchall()
        existing_completed = {
            str(r["rating_key"]): int(r["completed"] or 0) for r in existing_rows
        }
        episode_rows = conn.execute(
            f"""
            SELECT e.rating_key, e.show_item_id, e.season_number, e.episode_number,
                   s.rating_key AS show_rating_key
            FROM library_episodes e
            LEFT JOIN library_items s ON s.id = e.show_item_id
            WHERE e.rating_key IN ({marks})
            """,
            ordered_keys,
        ).fetchall()
        shapes: Dict[str, Dict[str, Any]] = {
            str(r["rating_key"]): {
                "media_type": "episode",
                "show_item_id": r["show_item_id"],
                "show_rating_key": r["show_rating_key"],
                "season_number": r["season_number"],
                "episode_number": r["episode_number"],
            }
            for r in episode_rows
        }
        remaining = [k for k in ordered_keys if k not in shapes]
        if remaining:
            rem_marks = ",".join("?" for _ in remaining)
            item_rows = conn.execute(
                f"SELECT rating_key, media_type FROM library_items WHERE rating_key IN ({rem_marks})",
                remaining,
            ).fetchall()
            for r in item_rows:
                shapes[str(r["rating_key"])] = {
                    "media_type": str(r["media_type"] or "movie"),
                    "show_item_id": None,
                    "show_rating_key": None,
                    "season_number": None,
                    "episode_number": None,
                }

        params = []
        for key in ordered_keys:
            prev_completed = existing_completed.get(key, 0)
            if prev_completed != target_completed:
                changed_keys.append(key)
            shape = shapes.get(
                key,
                {
                    "media_type": "movie",
                    "show_item_id": None,
                    "show_rating_key": None,
                    "season_number": None,
                    "episode_number": None,
                },
            )
            params.append(
                (
                    uid,
                    key,
                    shape["media_type"],
                    shape["show_item_id"],
                    shape["show_rating_key"],
                    shape["season_number"],
                    shape["episode_number"],
                    0,
                    0,
                    stamp,
                    target_completed,
                    updated_at,
                )
            )

        conn.executemany(
            """
            INSERT INTO user_title_progress (
                user_id, rating_key, media_type, show_item_id, show_rating_key, season_number,
                episode_number, offset_ms, duration_ms, last_viewed_at, completed, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, rating_key) DO UPDATE SET
                media_type = excluded.media_type,
                show_item_id = excluded.show_item_id,
                show_rating_key = excluded.show_rating_key,
                season_number = excluded.season_number,
                episode_number = excluded.episode_number,
                offset_ms = 0,
                last_viewed_at = excluded.last_viewed_at,
                completed = excluded.completed,
                updated_at = excluded.updated_at
            """,
            params,
        )
        if watched:
            _close_until_watched(conn, uid, ordered_keys, now=now)

    _forget_waiting(db, uid, ordered_keys)
    return {
        "updated_rating_keys": ordered_keys,
        "changed_rating_keys": changed_keys,
    }


def known_keys(db: Any, user_id: Any) -> set:
    """Every title this member has a progress row for (in progress, finished or reset)."""
    uid = _clean(user_id)
    if not uid:
        return set()
    with db.connect() as conn:
        ensure_table(conn)
        rows = conn.execute("SELECT rating_key FROM user_title_progress WHERE user_id = ?", (uid,)).fetchall()
    return {str(row["rating_key"]) for row in rows}


def progress_for_keys(db: Any, user_id: Any, rating_keys: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    """This member's progress rows for ``rating_keys``, keyed by rating key."""
    uid = _clean(user_id)
    keys = sorted({str(key).strip() for key in rating_keys if str(key or "").strip()})
    if not uid or not keys:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    with db.connect() as conn:
        ensure_table(conn)
        for start in range(0, len(keys), 500):
            chunk = keys[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT * FROM user_title_progress WHERE user_id = ? AND rating_key IN ({placeholders})",
                (uid, *chunk),
            ).fetchall()
            for row in rows:
                out[str(row["rating_key"])] = dict(row)
    return out


def watch_state_for(row: Optional[Dict[str, Any]]) -> str:
    """``watched`` / ``in_progress`` / ``unwatched`` from a progress row."""
    if not row:
        return "unwatched"
    if int(row.get("completed") or 0):
        return "watched"
    if int(row.get("offset_ms") or 0) > 0:
        return "in_progress"
    return "unwatched"


def get_progress(db: Any, user_id: Any, rating_key: Any) -> Optional[Dict[str, Any]]:
    uid = _clean(user_id)
    key = str(rating_key or "").strip()
    if not uid or not key:
        return None
    with db.connect() as conn:
        ensure_table(conn)
        row = conn.execute(
            "SELECT * FROM user_title_progress WHERE user_id = ? AND rating_key = ?",
            (uid, key),
        ).fetchone()
    return dict(row) if row is not None else None


def resume_offset_ms(db: Any, user_id: Any, rating_key: Any) -> int:
    """This member's saved position in a title (0 when none, or when finished)."""
    row = get_progress(db, user_id, rating_key)
    if not row or int(row.get("completed") or 0):
        return 0
    return max(0, int(row.get("offset_ms") or 0))


def in_progress(db: Any, user_id: Any, *, limit: int = 20) -> List[Dict[str, Any]]:
    """This member's unfinished titles, newest first, one row per show."""
    uid = _clean(user_id)
    if not uid:
        return []
    with db.connect() as conn:
        ensure_table(conn)
        rows = conn.execute(
            """
            SELECT * FROM user_title_progress
            WHERE user_id = ? AND completed = 0 AND offset_ms > 0
            ORDER BY last_viewed_at DESC, rating_key ASC
            LIMIT ?
            """,
            (uid, max(1, int(limit)) * 4),
        ).fetchall()
    seen_shows: set = set()
    out: List[Dict[str, Any]] = []
    for row in rows:
        data = dict(row)
        show = data.get("show_item_id")
        if show is not None:
            if show in seen_shows:
                continue
            seen_shows.add(show)
        out.append(data)
        if len(out) >= limit:
            break
    return out


def show_episode_for_member(db: Any, user_id: Any, show_item_id: int) -> Optional[Any]:
    """The episode this member should play for a show.

    Their unfinished episode, else the one after their last finished episode,
    else the first episode they haven't finished, else the first episode.
    """
    uid = _clean(user_id)
    with db.connect() as conn:
        ensure_table(conn)
        if uid:
            open_row = conn.execute(
                """
                SELECT e.* FROM user_title_progress p
                JOIN library_episodes e ON e.rating_key = p.rating_key
                WHERE p.user_id = ? AND COALESCE(p.show_item_id, e.show_item_id) = ?
                  AND p.completed = 0 AND p.offset_ms > 0
                ORDER BY p.last_viewed_at DESC LIMIT 1
                """,
                (uid, int(show_item_id)),
            ).fetchone()
            if open_row is not None:
                return open_row
            last_done = conn.execute(
                """
                SELECT COALESCE(p.season_number, e.season_number) AS season_number,
                       COALESCE(p.episode_number, e.episode_number) AS episode_number
                FROM user_title_progress p
                LEFT JOIN library_episodes e ON e.rating_key = p.rating_key
                WHERE p.user_id = ? AND COALESCE(p.show_item_id, e.show_item_id) = ?
                  AND p.completed = 1
                ORDER BY p.last_viewed_at DESC,
                         COALESCE(p.season_number, e.season_number) DESC,
                         COALESCE(p.episode_number, e.episode_number) DESC
                LIMIT 1
                """,
                (uid, int(show_item_id)),
            ).fetchone()
            if last_done is not None and last_done["season_number"] is not None:
                after = conn.execute(
                    """
                    SELECT e.* FROM library_episodes e
                    WHERE e.show_item_id = ?
                      AND (e.season_number > ? OR (e.season_number = ? AND e.episode_number > ?))
                      AND NOT EXISTS (
                          SELECT 1 FROM user_title_progress p
                          WHERE p.user_id = ? AND p.rating_key = e.rating_key AND p.completed = 1
                      )
                    ORDER BY CASE WHEN e.season_number IS NULL OR e.season_number <= 0 THEN 1 ELSE 0 END,
                             e.season_number ASC, e.episode_number ASC
                    LIMIT 1
                    """,
                    (
                        int(show_item_id),
                        int(last_done["season_number"]),
                        int(last_done["season_number"]),
                        int(last_done["episode_number"] or 0),
                        uid,
                    ),
                ).fetchone()
                if after is not None:
                    return after
            unseen = conn.execute(
                """
                SELECT e.* FROM library_episodes e
                WHERE e.show_item_id = ?
                  AND NOT EXISTS (
                      SELECT 1 FROM user_title_progress p
                      WHERE p.user_id = ? AND p.rating_key = e.rating_key AND p.completed = 1
                  )
                ORDER BY CASE WHEN e.season_number IS NULL OR e.season_number <= 0 THEN 1 ELSE 0 END,
                         e.season_number ASC, e.episode_number ASC
                LIMIT 1
                """,
                (int(show_item_id), uid),
            ).fetchone()
            if unseen is not None:
                return unseen
        return conn.execute(
            """
            SELECT * FROM library_episodes
            WHERE show_item_id = ?
            ORDER BY CASE WHEN season_number IS NULL OR season_number <= 0 THEN 1 ELSE 0 END,
                     season_number ASC, episode_number ASC
            LIMIT 1
            """,
            (int(show_item_id),),
        ).fetchone()


def sync_from_watch_sessions(db: Any, *, user_ids: Optional[Sequence[str]] = None) -> int:
    """Copy each member's latest Plex session per title into their progress.

    Only sessions with a ``user_id`` count: a session that can't be attributed
    to a member is never assigned to anyone. Newer in-app progress wins.
    Idempotent; also the one-time backfill.
    """
    scoped = [str(u) for u in (user_ids or []) if str(u or "").strip()]
    with db.connect() as conn:
        return sync_with_connection(conn, scoped)


def sync_with_connection(conn: Any, scoped: Sequence[str] = ()) -> int:
    """``sync_from_watch_sessions`` on an open connection (used by the migration)."""
    written = 0
    if conn is not None:
        ensure_table(conn)
        query = """
            SELECT s.id, s.user_id, s.rating_key, s.max_progress_ms, s.duration_ms,
                   COALESCE(s.ended_at_ms, s.started_at_ms) AS seen_ms,
                   EXISTS (SELECT 1 FROM watch_completions c WHERE c.session_id = s.id
                           AND c.superseded_by_completion_id IS NULL) AS done
            FROM watch_sessions s
            WHERE s.user_id IS NOT NULL AND s.user_id != ''
        """
        params: List[Any] = []
        if scoped:
            query += f" AND s.user_id IN ({','.join('?' for _ in scoped)})"
            params.extend(scoped)
        query += " ORDER BY seen_ms ASC"
        scoped = list(scoped)
        try:
            rows = conn.execute(query, params).fetchall()
        except Exception:  # noqa: BLE001 — no watch tracker tables yet
            return 0
        latest: Dict[tuple, Any] = {}
        for row in rows:
            latest[(str(row["user_id"]), str(row["rating_key"]))] = row
        for (uid, key), row in latest.items():
            offset = int(row["max_progress_ms"] or 0)
            duration = int(row["duration_ms"] or 0)
            done = bool(row["done"]) or is_finished(offset, duration)
            _upsert(
                conn,
                user_id=uid,
                rating_key=key,
                offset_ms=offset,
                duration_ms=duration,
                viewed_at=int(int(row["seen_ms"] or 0) / 1000),
                completed=done,
                only_if_newer=True,
            )
            written += 1
    return written
