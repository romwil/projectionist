"""The library as one member has watched it.

``view_count``, ``last_viewed_at``, ``view_offset_ms`` and the episode counts on
``library_items`` / ``library_episodes`` mirror the Plex account behind the server
token: the owner's. Anything that tells a member about "their" watching must not
read them.

``member_library(db, user_id)`` is a read-only stand-in for the database. Every
SELECT sees the same tables, with two differences: the watch columns hold this
member's own plays, and the watch log holds only this member's rows. The owner
keeps their Plex marks, which are their own.

It refuses writes, so a member's view can never be saved into a shared cache.
"""

from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from types import FunctionType
from typing import Any, Dict, Generator, List, Mapping, Optional, Sequence

from projectionist.library.db._shared import BOOTSTRAP_OWNER_ID
from projectionist.library.watch_progress import watch_progress_state

_LOG_TABLES = ("watch_completions", "watch_sessions", "watch_events", "user_title_progress")
_READS = re.compile(r"\s*(SELECT|WITH|PRAGMA\s+table_info)\b", re.I)
_WITH = re.compile(r"\s*WITH\b(?!\s+RECURSIVE\b)", re.I)

# One row per title this member has touched. A title marked unwatched after its
# last finish counts as not watched; a rewatch in progress stays watched.
_MINE = """
_mine AS MATERIALIZED (
    SELECT k.rating_key,
           CASE WHEN p.rating_key IS NOT NULL AND p.completed = 0 AND p.offset_ms = 0
                     AND p.last_viewed_at >= COALESCE(d.done_at, 0) THEN 0
                ELSE MAX(COALESCE(d.plays, 0), COALESCE(p.completed, 0)) END AS plays,
           CASE WHEN COALESCE(p.completed, 0) = 0 THEN COALESCE(p.offset_ms, 0) ELSE 0 END AS offset_ms,
           CASE WHEN p.rating_key IS NOT NULL AND p.completed = 0 AND p.offset_ms = 0
                     AND p.last_viewed_at >= COALESCE(d.done_at, 0) THEN NULL
                ELSE NULLIF(MAX(COALESCE(d.done_at, 0),
                     CASE WHEN p.completed = 1 OR p.offset_ms > 0 THEN p.last_viewed_at ELSE 0 END), 0)
                END AS viewed_at
    FROM (SELECT rating_key FROM watch_completions UNION SELECT rating_key FROM user_title_progress) k
    LEFT JOIN user_title_progress p ON p.rating_key = k.rating_key
    LEFT JOIN (
        SELECT rating_key, COUNT(*) AS plays, MAX(completed_at_ms) / 1000 AS done_at
        FROM watch_completions WHERE superseded_by_completion_id IS NULL GROUP BY rating_key
    ) d ON d.rating_key = k.rating_key
),
_shows AS MATERIALIZED (
    SELECT e.show_item_id, SUM(m.plays) AS plays, SUM(m.plays > 0) AS seen, MAX(m.viewed_at) AS viewed_at
    FROM _mine m JOIN main.library_episodes e ON e.rating_key = m.rating_key
    GROUP BY e.show_item_id
)"""

_ITEM_COLUMNS = {
    "view_count": "CASE WHEN t.media_type = 'show' THEN COALESCE(s.plays, 0) ELSE COALESCE(m.plays, 0) END",
    "last_viewed_at": "CASE WHEN t.media_type = 'show' THEN s.viewed_at ELSE m.viewed_at END",
    "view_offset_ms": "CASE WHEN t.media_type = 'show' THEN 0 ELSE COALESCE(m.offset_ms, 0) END",
    "unwatched_episode_count": (
        "CASE WHEN COALESCE(t.total_episode_count, 0) > 0 "
        "THEN MAX(0, t.total_episode_count - COALESCE(s.seen, 0)) ELSE t.total_episode_count END"
    ),
    "viewed_leaf_count": "COALESCE(s.seen, 0)",
}
_EPISODE_COLUMNS = {
    "view_count": "COALESCE(m.plays, 0)",
    "last_viewed_at": "m.viewed_at",
    "view_offset_ms": "COALESCE(m.offset_ms, 0)",
}


def owns_library_marks(db: Any, user_id: Any) -> bool:
    """Whether the shared Plex marks are this account's own: only the one owner's.

    With two owners we can't tell whose Plex account the server uses, so neither
    is told the marks are theirs."""
    owners = {
        str(row["id"])
        for row in db.list_users_with_role("owner")
        # Every install has a built-in owner row; it counts once someone uses it.
        if row["id"] != BOOTSTRAP_OWNER_ID or row["last_login_at"] or row["plex_user_id"]
    }
    return owners == {str(user_id)}


def _columns(conn: sqlite3.Connection, table: str, replaced: Mapping[str, str]) -> str:
    names = [str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})")]
    return ", ".join(f'{replaced[n]} AS "{n}"' if n in replaced else f't."{n}"' for n in names)


def _scope_sql(conn: sqlite3.Connection, *, keep_marks: bool) -> str:
    parts = [f"{table} AS (SELECT * FROM main.{table} WHERE user_id = ?)" for table in _LOG_TABLES]
    if not keep_marks:
        parts += [
            _MINE.strip(),
            f"library_items AS (SELECT {_columns(conn, 'library_items', _ITEM_COLUMNS)} "
            "FROM main.library_items t LEFT JOIN _mine m ON m.rating_key = t.rating_key "
            "LEFT JOIN _shows s ON s.show_item_id = t.id)",
            f"library_episodes AS (SELECT {_columns(conn, 'library_episodes', _EPISODE_COLUMNS)} "
            "FROM main.library_episodes t LEFT JOIN _mine m ON m.rating_key = t.rating_key)",
        ]
    return ", ".join(parts)


class _MemberConnection:
    def __init__(self, conn: sqlite3.Connection, user_id: str, keep_marks: bool) -> None:
        self._conn = conn
        self._scope = _scope_sql(conn, keep_marks=keep_marks)
        self._params = [user_id] * len(_LOG_TABLES)

    def execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        if not _READS.match(sql):
            raise PermissionError("A member's view of the library is read-only")
        if sql.lstrip()[:6].upper() == "PRAGMA":
            return self._conn.execute(sql, params)
        if _WITH.match(sql):
            sql = f"WITH {self._scope}, {_WITH.sub('', sql, count=1)}"
        elif re.match(r"\s*WITH\b", sql, re.I):
            raise PermissionError("Recursive queries can't be answered from a member's view")
        else:
            sql = f"WITH {self._scope} {sql}"
        return self._conn.execute(sql, [*self._params, *params])


class MemberLibrary:
    """Reads like the ``Database`` it stands in for; see the module docstring."""

    def __init__(self, db: Any, user_id: str) -> None:
        self._db = db
        self.member_id = user_id
        self._keep_marks = owns_library_marks(db, user_id)

    @contextmanager
    def connect(self, **_: Any) -> Generator[_MemberConnection, None, None]:
        with self._db.connect() as conn:
            yield _MemberConnection(conn, self.member_id, self._keep_marks)

    def run_write(self, *_: Any, **__: Any) -> None:
        raise PermissionError("A member's view of the library is read-only")

    def __getattr__(self, name: str) -> Any:
        # Run the database's own methods against this view, so their queries are
        # scoped too, instead of handing out ones bound to the shared database.
        method = getattr(type(self._db), name, None)
        if isinstance(method, FunctionType):
            return method.__get__(self)
        return getattr(self._db, name)


def member_library(db: Any, user_id: Any) -> MemberLibrary:
    uid = str(user_id or "").strip()
    if not uid:
        raise ValueError("A member's view needs a member")
    return MemberLibrary(db, uid)


_MARKS = ("view_count", "view_offset_ms", "last_viewed_at", "unwatched_episode_count")


def own_marks(view: MemberLibrary, rating_keys: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    """This member's marks for library titles and episodes, by rating key."""
    keys = sorted({str(key) for key in rating_keys if str(key or "").strip()})
    out: Dict[str, Dict[str, Any]] = {}
    with view.connect() as conn:
        for start in range(0, len(keys), 400):
            chunk = keys[start : start + 400]
            marks = ",".join("?" for _ in chunk)
            for sql in (
                f"SELECT rating_key, media_type, duration_ms, total_episode_count, {', '.join(_MARKS)} "
                f"FROM library_items WHERE rating_key IN ({marks})",
                "SELECT rating_key, 'episode' AS media_type, duration_ms, NULL AS total_episode_count, "
                "view_count, view_offset_ms, last_viewed_at, NULL AS unwatched_episode_count "
                f"FROM library_episodes WHERE rating_key IN ({marks})",
            ):
                for row in conn.execute(sql, chunk):
                    out[str(row["rating_key"])] = dict(row)
    return out


def _collect(value: Any, found: List[Dict[str, Any]]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect(item, found)
    elif isinstance(value, dict):
        if str(value.get("rating_key") or "").strip():
            found.append(value)
        for item in value.values():
            _collect(item, found)


def put_own_marks(view: MemberLibrary, payload: Any, cards: Sequence[Any] = ()) -> Any:
    """Replace every watch mark in a lookup's answer, and on its cards, with this member's.

    The last check before an answer leaves: a lookup that read the shared marks
    still can't pass them on. Only marks already present are replaced."""
    found: List[Dict[str, Any]] = []
    _collect(payload, found)
    keys = [str(item["rating_key"]) for item in found]
    keys += [str(card.rating_key) for card in cards if getattr(card, "rating_key", None)]
    if not keys:
        return payload
    mine = own_marks(view, keys)
    for item in found:
        marks = mine.get(str(item["rating_key"]))
        if marks is not None:
            _replace(item, marks)
    for card in cards:
        marks = mine.get(str(getattr(card, "rating_key", "") or ""))
        if marks is None:
            continue
        card.view_count = int(marks["view_count"] or 0)
        card.view_offset_ms = int(marks["view_offset_ms"] or 0) or None
        if card.unwatched_episode_count is not None:
            card.unwatched_episode_count = marks["unwatched_episode_count"]
    return payload


def _replace(item: Dict[str, Any], marks: Mapping[str, Any]) -> None:
    from projectionist.library.play_counts import watch_activity_fields

    fresh = {**marks, **watch_activity_fields(marks)}
    # What the watch log says about sittings is already this member's.
    fresh.pop("play_sessions", None)
    total = int(marks["total_episode_count"] or 0)
    if total:
        fresh["watched_episode_count"] = max(0, total - int(marks["unwatched_episode_count"] or 0))
    fresh["unwatched"] = watch_progress_state(marks) == "unwatched"
    for key in (
        *_MARKS, "watched_episode_count", "watch_state", "partial", "unwatched",
        "plex_played_event_count", "completed_watches", "rewatch_count", "watch_progress_percent",
    ):
        if key in item and key in fresh:
            item[key] = fresh[key]


def overview_for(view: MemberLibrary, overview: Mapping[str, Any]) -> Dict[str, Any]:
    """The shared library overview, with its two watching counts made this member's."""
    with view.connect() as conn:
        row = conn.execute(
            """
            SELECT SUM(media_type = 'movie' AND COALESCE(view_count, 0) = 0) AS movies,
                   SUM(media_type = 'show' AND total_episode_count > 0
                       AND unwatched_episode_count > 0
                       AND unwatched_episode_count < total_episode_count) AS shows
            FROM library_items
            """
        ).fetchone()
    return {
        **overview,
        "unwatched_movies": int(row["movies"] or 0),
        "in_progress_shows": int(row["shows"] or 0),
    }


def reads_as_member(settings: Any, user_id: Optional[str]) -> bool:
    """A household of members answers each from their own watching; a single-user install doesn't."""
    return bool(user_id) and bool(settings.features.multi_user_enabled)
