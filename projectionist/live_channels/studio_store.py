"""Live Studio storage: channels, sources, blocks, cursors, airings and specials (SQLite).

Tables come from migration 91. Everything here is plain row access; the
programme logic lives in :mod:`projectionist.live_channels.programme`.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence

DAYS_ALL = "1111111"
PATTERNS = ("mix", "marathon", "pairs", "feature")
SOURCE_KINDS = ("list", "collection", "show", "filter", "items", "holiday", "recently_added")
WEIGHTS = {"low": 1, "normal": 2, "high": 4}
AIRING_KINDS = ("content", "flex", "special")
SPECIAL_KINDS = ("airing", "takeover")


def new_id() -> str:
    return uuid.uuid4().hex


def loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _rows(conn: sqlite3.Connection, sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, tuple(params))
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def tables_ready(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'live_airings'"
    ).fetchone()
    return row is not None


def _db_path(settings: Any) -> Path:
    from projectionist.live_channels.native_schedule import resolve_data_dir

    return resolve_data_dir(settings) / "projectionist.db"


@contextmanager
def connect(settings: Any = None, *, db: Any = None) -> Iterator[Optional[sqlite3.Connection]]:
    """Read-write connection: the app's Database when given, else DATA_DIR's file."""
    if db is not None and hasattr(db, "connect"):
        with db.connect() as conn:
            yield conn
        return
    path = _db_path(settings)
    if not path.is_file():
        yield None
        return
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def connect_ro(settings: Any = None) -> Iterator[Optional[sqlite3.Connection]]:
    """Read-only connection for the guide and tune paths."""
    path = _db_path(settings)
    if not path.is_file():
        yield None
        return
    try:
        conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=10.0)
    except sqlite3.Error:
        yield None
        return
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ── Channels ───────────────────────────────────────────────────────────────


def _channel_out(row: Mapping[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    out["enabled"] = bool(out.get("enabled"))
    out["youth_safe"] = bool(out.get("youth_safe"))
    out["rules"] = loads(out.pop("rules_json", None), {})
    out["look"] = loads(out.pop("look_json", None), {})
    return out


def list_channels(conn: sqlite3.Connection, *, enabled_only: bool = False) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM live_channels"
    if enabled_only:
        sql += " WHERE enabled = 1"
    sql += " ORDER BY sort_order, number, name"
    return [_channel_out(r) for r in _rows(conn, sql)]


def count_channels(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) FROM live_channels").fetchone()
    return int(row[0] or 0) if row else 0


def get_channel(conn: sqlite3.Connection, channel_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows(conn, "SELECT * FROM live_channels WHERE id = ?", (channel_id,))
    return _channel_out(rows[0]) if rows else None


def number_taken(conn: sqlite3.Connection, number: int, *, except_id: str = "") -> bool:
    row = conn.execute(
        "SELECT 1 FROM live_channels WHERE number = ? AND id != ?", (int(number), except_id)
    ).fetchone()
    return row is not None


def next_free_number(conn: sqlite3.Connection, base: int = 100) -> int:
    taken = {int(r[0]) for r in conn.execute("SELECT number FROM live_channels WHERE number IS NOT NULL")}
    candidate = max(1, int(base or 100))
    while candidate in taken:
        candidate += 1
    return candidate


def insert_channel(
    conn: sqlite3.Connection,
    *,
    channel_id: Optional[str] = None,
    number: int,
    name: str,
    icon_url: str = "",
    enabled: bool = True,
    sort_order: Optional[int] = None,
    youth_safe: bool = False,
    rules: Optional[Mapping[str, Any]] = None,
    look: Optional[Mapping[str, Any]] = None,
) -> str:
    cid = channel_id or new_id()
    now = time.time()
    if sort_order is None:
        row = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 FROM live_channels").fetchone()
        sort_order = int(row[0] or 0) if row else 0
    conn.execute(
        """
        INSERT INTO live_channels
            (id, number, name, icon_url, enabled, sort_order, youth_safe, rules_json, look_json,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            cid,
            int(number),
            str(name or "Channel"),
            str(icon_url or ""),
            1 if enabled else 0,
            int(sort_order),
            1 if youth_safe else 0,
            dumps(dict(rules or {})),
            dumps(dict(look or {})),
            now,
            now,
        ),
    )
    return cid


_CHANNEL_COLUMNS = ("number", "name", "icon_url", "enabled", "sort_order", "youth_safe")


def update_channel(conn: sqlite3.Connection, channel_id: str, fields: Mapping[str, Any]) -> None:
    sets: List[str] = []
    params: List[Any] = []
    for key in _CHANNEL_COLUMNS:
        if key in fields:
            value = fields[key]
            if key in {"enabled", "youth_safe"}:
                value = 1 if value else 0
            sets.append(f"{key} = ?")
            params.append(value)
    if "rules" in fields:
        sets.append("rules_json = ?")
        params.append(dumps(dict(fields["rules"] or {})))
    if "look" in fields:
        sets.append("look_json = ?")
        params.append(dumps(dict(fields["look"] or {})))
    if "programme_built_at" in fields:
        sets.append("programme_built_at = ?")
        params.append(fields["programme_built_at"])
    if not sets:
        return
    sets.append("updated_at = ?")
    params.append(time.time())
    params.append(channel_id)
    conn.execute(f"UPDATE live_channels SET {', '.join(sets)} WHERE id = ?", params)


def delete_channel(conn: sqlite3.Connection, channel_id: str) -> None:
    for table in ("live_airings", "live_specials", "live_cursors", "live_blocks", "live_sources"):
        conn.execute(f"DELETE FROM {table} WHERE channel_id = ?", (channel_id,))
    conn.execute("DELETE FROM live_channels WHERE id = ?", (channel_id,))


# ── Sources ────────────────────────────────────────────────────────────────


def _source_out(row: Mapping[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    out["rules"] = loads(out.pop("rules_json", None), {})
    return out


def list_sources(conn: sqlite3.Connection, channel_id: str) -> List[Dict[str, Any]]:
    return [
        _source_out(r)
        for r in _rows(
            conn,
            "SELECT * FROM live_sources WHERE channel_id = ? ORDER BY position, id",
            (channel_id,),
        )
    ]


def get_source(conn: sqlite3.Connection, channel_id: str, source_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows(
        conn, "SELECT * FROM live_sources WHERE channel_id = ? AND id = ?", (channel_id, source_id)
    )
    return _source_out(rows[0]) if rows else None


def insert_source(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    kind: str,
    ref: str = "",
    label: str = "",
    weight: int = 2,
    rules: Optional[Mapping[str, Any]] = None,
    position: Optional[int] = None,
    source_id: Optional[str] = None,
) -> str:
    sid = source_id or new_id()
    if position is None:
        row = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM live_sources WHERE channel_id = ?",
            (channel_id,),
        ).fetchone()
        position = int(row[0] or 0) if row else 0
    conn.execute(
        """
        INSERT INTO live_sources (id, channel_id, kind, ref, label, weight, rules_json, position)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (sid, channel_id, kind, str(ref or ""), str(label or ""), int(weight), dumps(dict(rules or {})), int(position)),
    )
    return sid


def update_source(conn: sqlite3.Connection, channel_id: str, source_id: str, fields: Mapping[str, Any]) -> None:
    sets: List[str] = []
    params: List[Any] = []
    for key in ("kind", "ref", "label", "weight", "position"):
        if key in fields:
            sets.append(f"{key} = ?")
            params.append(fields[key])
    if "rules" in fields:
        sets.append("rules_json = ?")
        params.append(dumps(dict(fields["rules"] or {})))
    if not sets:
        return
    params.extend([channel_id, source_id])
    conn.execute(f"UPDATE live_sources SET {', '.join(sets)} WHERE channel_id = ? AND id = ?", params)


def delete_source(conn: sqlite3.Connection, channel_id: str, source_id: str) -> None:
    conn.execute("DELETE FROM live_sources WHERE channel_id = ? AND id = ?", (channel_id, source_id))
    conn.execute("DELETE FROM live_cursors WHERE channel_id = ? AND source_id = ?", (channel_id, source_id))


# ── Blocks ─────────────────────────────────────────────────────────────────


def _block_out(row: Mapping[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    out["source_ids"] = [str(s) for s in loads(out.pop("source_ids_json", None), [])]
    return out


def list_blocks(conn: sqlite3.Connection, channel_id: str) -> List[Dict[str, Any]]:
    return [
        _block_out(r)
        for r in _rows(
            conn,
            "SELECT * FROM live_blocks WHERE channel_id = ? ORDER BY position, id",
            (channel_id,),
        )
    ]


def insert_block(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    days: str,
    start_min: int,
    end_min: int,
    pattern: str = "mix",
    source_ids: Sequence[str] = (),
    position: Optional[int] = None,
    block_id: Optional[str] = None,
    label: str = "",
    feature_source_id: str = "",
) -> str:
    bid = block_id or new_id()
    if position is None:
        row = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM live_blocks WHERE channel_id = ?",
            (channel_id,),
        ).fetchone()
        position = int(row[0] or 0) if row else 0
    conn.execute(
        """
        INSERT INTO live_blocks (
            id, channel_id, days, start_min, end_min, pattern, source_ids_json, position, label, feature_source_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            bid, channel_id, days, int(start_min), int(end_min), pattern, dumps(list(source_ids)), int(position),
            label, feature_source_id or "",
        ),
    )
    return bid


def update_block(conn: sqlite3.Connection, channel_id: str, block_id: str, fields: Mapping[str, Any]) -> None:
    sets: List[str] = []
    params: List[Any] = []
    for key in ("days", "start_min", "end_min", "pattern", "position", "label", "feature_source_id"):
        if key in fields:
            sets.append(f"{key} = ?")
            params.append(fields[key])
    if "source_ids" in fields:
        sets.append("source_ids_json = ?")
        params.append(dumps([str(s) for s in fields["source_ids"] or []]))
    if not sets:
        return
    params.extend([channel_id, block_id])
    conn.execute(f"UPDATE live_blocks SET {', '.join(sets)} WHERE channel_id = ? AND id = ?", params)


def delete_block(conn: sqlite3.Connection, channel_id: str, block_id: str) -> None:
    conn.execute("DELETE FROM live_blocks WHERE channel_id = ? AND id = ?", (channel_id, block_id))


# ── Cursors ────────────────────────────────────────────────────────────────


def load_cursors(conn: sqlite3.Connection, channel_id: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """``{source_id: {show_key: state}}``; a state carries next_season/next_episode when set."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for row in _rows(conn, "SELECT * FROM live_cursors WHERE channel_id = ?", (channel_id,)):
        state = loads(row.get("state_json"), {})
        if row.get("next_season") is not None:
            state["next_season"] = row["next_season"]
        if row.get("next_episode") is not None:
            state["next_episode"] = row["next_episode"]
        out.setdefault(str(row["source_id"]), {})[str(row["show_key"] or "")] = state
    return out


def save_cursors(
    conn: sqlite3.Connection, channel_id: str, cursors: Mapping[str, Mapping[str, Mapping[str, Any]]]
) -> None:
    now = time.time()
    conn.execute("DELETE FROM live_cursors WHERE channel_id = ?", (channel_id,))
    for source_id, shows in cursors.items():
        for show_key, state in shows.items():
            extra = {k: v for k, v in state.items() if k not in {"next_season", "next_episode"}}
            conn.execute(
                """
                INSERT INTO live_cursors
                    (channel_id, source_id, show_key, next_season, next_episode, state_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    channel_id,
                    source_id,
                    show_key,
                    state.get("next_season"),
                    state.get("next_episode"),
                    dumps(extra),
                    now,
                ),
            )


# ── Airings ────────────────────────────────────────────────────────────────

AIRING_FIELDS = (
    "id",
    "channel_id",
    "starts_at_ms",
    "ends_at_ms",
    "kind",
    "rating_key",
    "title",
    "show_title",
    "season",
    "episode",
    "media_type",
    "content_rating",
    "year",
    "summary",
    "source_id",
    "block_id",
    "pinned",
    "why",
    "show_key",
    "cursor_json",
    "layout_json",
)


def airings_between(
    conn: sqlite3.Connection, channel_id: str, start_ms: int, end_ms: int
) -> List[Dict[str, Any]]:
    """Airings overlapping ``[start_ms, end_ms)``, in time order."""
    return _rows(
        conn,
        """
        SELECT * FROM live_airings
        WHERE channel_id = ? AND starts_at_ms < ? AND ends_at_ms > ?
        ORDER BY starts_at_ms, pinned DESC
        """,
        (channel_id, int(end_ms), int(start_ms)),
    )


def all_airings(conn: sqlite3.Connection, channel_id: str) -> List[Dict[str, Any]]:
    return _rows(
        conn,
        "SELECT * FROM live_airings WHERE channel_id = ? ORDER BY starts_at_ms",
        (channel_id,),
    )


def get_airing(conn: sqlite3.Connection, channel_id: str, airing_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows(
        conn, "SELECT * FROM live_airings WHERE channel_id = ? AND id = ?", (channel_id, airing_id)
    )
    return rows[0] if rows else None


def airing_at(conn: sqlite3.Connection, channel_id: str, at_ms: int) -> Optional[Dict[str, Any]]:
    rows = _rows(
        conn,
        """
        SELECT * FROM live_airings
        WHERE channel_id = ? AND starts_at_ms <= ? AND ends_at_ms > ?
        ORDER BY pinned DESC, starts_at_ms DESC LIMIT 1
        """,
        (channel_id, int(at_ms), int(at_ms)),
    )
    return rows[0] if rows else None


def insert_airings(conn: sqlite3.Connection, airings: Sequence[Mapping[str, Any]]) -> None:
    cols = ", ".join(AIRING_FIELDS)
    marks = ", ".join("?" for _ in AIRING_FIELDS)
    for airing in airings:
        values = []
        for key in AIRING_FIELDS:
            value = airing.get(key)
            if key == "id" and not value:
                value = new_id()
            if key in {"cursor_json", "layout_json"} and not isinstance(value, str):
                value = dumps(value or {})
            if key == "pinned":
                value = 1 if value else 0
            if key in {"rating_key", "title", "show_title", "media_type", "content_rating", "summary", "why", "show_key"}:
                value = "" if value is None else str(value)
            values.append(value)
        conn.execute(f"INSERT INTO live_airings ({cols}) VALUES ({marks})", values)


def delete_airings(conn: sqlite3.Connection, ids: Sequence[str]) -> None:
    for start in range(0, len(ids), 400):
        chunk = list(ids[start : start + 400])
        marks = ", ".join("?" for _ in chunk)
        conn.execute(f"DELETE FROM live_airings WHERE id IN ({marks})", chunk)


def prune_airings_before(conn: sqlite3.Connection, channel_id: str, before_ms: int) -> None:
    conn.execute(
        "DELETE FROM live_airings WHERE channel_id = ? AND ends_at_ms < ? AND pinned = 0",
        (channel_id, int(before_ms)),
    )


# ── Specials ───────────────────────────────────────────────────────────────


def _special_out(row: Mapping[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    out["payload"] = loads(out.pop("payload_json", None), {})
    out["notify"] = bool(out.get("notify"))
    return out


def list_specials(conn: sqlite3.Connection, channel_id: str) -> List[Dict[str, Any]]:
    return [
        _special_out(r)
        for r in _rows(
            conn,
            "SELECT * FROM live_specials WHERE channel_id = ? ORDER BY starts_at_ms",
            (channel_id,),
        )
    ]


def get_special(conn: sqlite3.Connection, channel_id: str, special_id: str) -> Optional[Dict[str, Any]]:
    rows = _rows(
        conn, "SELECT * FROM live_specials WHERE channel_id = ? AND id = ?", (channel_id, special_id)
    )
    return _special_out(rows[0]) if rows else None


def insert_special(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    starts_at_ms: int,
    ends_at_ms: int,
    kind: str,
    payload: Mapping[str, Any],
    notify: bool = False,
) -> str:
    sid = new_id()
    conn.execute(
        """
        INSERT INTO live_specials (id, channel_id, starts_at_ms, ends_at_ms, kind, payload_json, notify, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (sid, channel_id, int(starts_at_ms), int(ends_at_ms), kind, dumps(dict(payload)), 1 if notify else 0, time.time()),
    )
    return sid


def update_special(conn: sqlite3.Connection, channel_id: str, special_id: str, fields: Mapping[str, Any]) -> None:
    sets: List[str] = []
    params: List[Any] = []
    for key in ("starts_at_ms", "ends_at_ms", "kind"):
        if key in fields:
            sets.append(f"{key} = ?")
            params.append(fields[key])
    if "notify" in fields:
        sets.append("notify = ?")
        params.append(1 if fields["notify"] else 0)
    if "payload" in fields:
        sets.append("payload_json = ?")
        params.append(dumps(dict(fields["payload"] or {})))
    if not sets:
        return
    params.extend([channel_id, special_id])
    conn.execute(f"UPDATE live_specials SET {', '.join(sets)} WHERE channel_id = ? AND id = ?", params)


def delete_special(conn: sqlite3.Connection, channel_id: str, special_id: str) -> None:
    conn.execute("DELETE FROM live_specials WHERE channel_id = ? AND id = ?", (channel_id, special_id))
    conn.execute(
        "DELETE FROM live_airings WHERE channel_id = ? AND kind = 'special' AND source_id = ?",
        (channel_id, f"special:{special_id}"),
    )
