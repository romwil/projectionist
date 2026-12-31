"""Allow-once Youth grants: one member, one title, then the gate closes again.

A missing row, a missing database, an expired clock, a watched title, or a
revoked row all fail closed. Grants never open a title for anyone else.
"""

from __future__ import annotations

import secrets
import time
from typing import Any, Iterable, List, Mapping, Optional, Sequence

UNTIL_WATCHED = "until_watched"


def _clean_key(raw: Any) -> str:
    return str(raw or "").strip()


def _member_id(user: Any) -> str:
    if user is None:
        return ""
    if isinstance(user, Mapping):
        return str(user.get("id") or "").strip()
    return str(getattr(user, "id", "") or "").strip()


def exception_seconds(settings: Any) -> Optional[float]:
    """Seconds a new grant lasts, or None when it lasts until watched."""
    youth = getattr(settings, "youth", None)
    raw = str(getattr(youth, "exception_hours", "24") or "24").strip().lower()
    if raw == UNTIL_WATCHED:
        return None
    if raw == "48":
        return 48 * 3600.0
    return 24 * 3600.0


def above_limit_locked(settings: Any) -> bool:
    youth = getattr(settings, "youth", None)
    return str(getattr(youth, "above_limit", "hidden") or "hidden").strip().lower() == "locked"


def _row_live(row: Any, *, now: float, watched: bool) -> bool:
    if row is None:
        return False
    if row["revoked_at"] is not None:
        return False
    if int(row["until_watched"] or 0):
        return not watched and row["watched_at"] is None
    expires = row["expires_at"]
    if expires is None:
        return False
    return float(expires) > now


def _completed(conn: Any, member_id: str, rating_key: str) -> bool:
    try:
        from projectionist.library.member_progress import ensure_table

        ensure_table(conn)
        row = conn.execute(
            """
            SELECT completed FROM user_title_progress
            WHERE user_id = ? AND rating_key = ?
            """,
            (member_id, rating_key),
        ).fetchone()
    except Exception:  # noqa: BLE001 — missing progress table fails closed for until_watched
        return True
    return bool(row is not None and int(row["completed"] or 0))


def grant_allows(
    db: Any,
    user: Any,
    item: Mapping[str, Any] | Any,
    *,
    now: Optional[float] = None,
) -> bool:
    """True only when this member has a live grant for this title (or its show)."""
    if db is None:
        return False
    member = _member_id(user)
    if not member:
        return False
    keys = _item_keys(item)
    if not keys:
        return False
    stamp = time.time() if now is None else float(now)
    try:
        with db.connect() as conn:
            for key in keys:
                rows = conn.execute(
                    """
                    SELECT * FROM youth_grants
                    WHERE member_id = ? AND rating_key = ? AND revoked_at IS NULL
                    ORDER BY created_at DESC
                    """,
                    (member, key),
                ).fetchall()
                watched = _completed(conn, member, key)
                for row in rows:
                    if _row_live(row, now=stamp, watched=watched):
                        return True
    except Exception:  # noqa: BLE001 — missing table fails closed
        return False
    return False


def _item_keys(item: Mapping[str, Any] | Any) -> List[str]:
    if item is None:
        return []
    getter = item.get if isinstance(item, Mapping) else lambda k, d=None: getattr(item, k, d)
    keys: List[str] = []
    for field in ("rating_key", "show_rating_key", "plex_rating_key"):
        key = _clean_key(getter(field, ""))
        if key and key not in keys:
            keys.append(key)
    return keys


def active_grant_keys(db: Any, member_id: str, *, now: Optional[float] = None) -> List[str]:
    """Rating keys this member may still open. Empty when anything is missing."""
    member = str(member_id or "").strip()
    if db is None or not member:
        return []
    stamp = time.time() if now is None else float(now)
    keys: List[str] = []
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM youth_grants
                WHERE member_id = ? AND revoked_at IS NULL
                """,
                (member,),
            ).fetchall()
            for row in rows:
                key = _clean_key(row["rating_key"])
                if not key:
                    continue
                watched = _completed(conn, member, key)
                if _row_live(row, now=stamp, watched=watched) and key not in keys:
                    keys.append(key)
    except Exception:  # noqa: BLE001
        return []
    return keys


def youth_rating_sql(
    db: Any,
    *,
    max_rating: str,
    member_id: str = "",
    locked_discovery: bool = False,
    column: str = "content_rating",
    key_column: str = "rating_key",
) -> tuple[str, List[Any]]:
    """SQL for the Youth ceiling, plus live grants. Locked discovery skips the ceiling."""
    from projectionist.youth.rating_gate import youth_content_rating_sql

    if locked_discovery:
        return "1 = 1", []
    sql, params = youth_content_rating_sql(max_rating, column=column)
    keys = active_grant_keys(db, member_id)
    if not keys:
        return sql, list(params)
    placeholders = ", ".join("?" for _ in keys)
    return f"(({sql}) OR {key_column} IN ({placeholders}))", [*params, *keys]


def create_grant(
    db: Any,
    *,
    member_id: str,
    rating_key: str,
    granted_by: str,
    settings: Any,
    now: Optional[float] = None,
) -> dict[str, Any]:
    """Write one grant. The caller must already be an owner."""
    member = str(member_id or "").strip()
    key = _clean_key(rating_key)
    owner = str(granted_by or "").strip()
    if not member or not key or not owner:
        raise ValueError("grant needs a member, a title, and an owner")
    if owner == member:
        raise ValueError("a member cannot grant themselves a title")
    stamp = time.time() if now is None else float(now)
    seconds = exception_seconds(settings)
    grant_id = secrets.token_hex(16)
    until = 1 if seconds is None else 0
    expires = None if seconds is None else stamp + seconds

    def _write() -> None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            conn.execute(
                """
                UPDATE youth_grants
                SET revoked_at = ?, revoked_by = ?
                WHERE member_id = ? AND rating_key = ? AND revoked_at IS NULL
                """,
                (stamp, owner, member, key),
            )
            conn.execute(
                """
                INSERT INTO youth_grants (
                    id, member_id, rating_key, granted_by, created_at,
                    expires_at, until_watched, watched_at, revoked_at, revoked_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, '')
                """,
                (grant_id, member, key, owner, stamp, expires, until),
            )

    db.run_write(_write, label="create_youth_grant")
    try:
        from projectionist import security_audit as sa

        sa.audit(
            db,
            "youth.grant",
            actor_id=owner,
            target_id=member,
            rating_key=key,
            grant_id=grant_id,
        )
    except Exception:  # noqa: BLE001
        pass
    return {
        "id": grant_id,
        "member_id": member,
        "rating_key": key,
        "granted_by": owner,
        "created_at": stamp,
        "expires_at": expires,
        "until_watched": bool(until),
    }


def revoke_grant(db: Any, grant_id: str, *, actor_id: str, now: Optional[float] = None) -> bool:
    wanted = str(grant_id or "").strip().lower()
    actor = str(actor_id or "").strip()
    stamp = time.time() if now is None else float(now)
    if not wanted or not actor:
        return False

    def _write() -> bool:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            updated = conn.execute(
                """
                UPDATE youth_grants
                SET revoked_at = ?, revoked_by = ?
                WHERE id = ? AND revoked_at IS NULL
                """,
                (stamp, actor, wanted),
            )
            return updated.rowcount == 1

    ok = bool(db.run_write(_write, label="revoke_youth_grant"))
    if ok:
        try:
            from projectionist import security_audit as sa

            sa.audit(db, "youth.grant_revoked", actor_id=actor, grant_id=wanted)
        except Exception:  # noqa: BLE001
            pass
    return ok


def close_until_watched_on(
    conn: Any,
    member_id: str,
    rating_keys: Sequence[str],
    *,
    now: Optional[float] = None,
) -> None:
    """Close until-watched grants on the caller's open progress write."""
    member = str(member_id or "").strip()
    keys = [_clean_key(key) for key in rating_keys if _clean_key(key)]
    if conn is None or not member or not keys:
        return
    stamp = time.time() if now is None else float(now)
    marks = ", ".join("?" for _ in keys)
    try:
        conn.execute(
            f"""
            UPDATE youth_grants
            SET watched_at = ?
            WHERE member_id = ? AND rating_key IN ({marks})
              AND until_watched = 1 AND revoked_at IS NULL AND watched_at IS NULL
            """,
            (stamp, member, *keys),
        )
    except Exception:  # noqa: BLE001 — missing table: progress still saved
        return


def close_until_watched(db: Any, member_id: str, rating_key: str, *, now: Optional[float] = None) -> None:
    """A finished play closes an until-watched grant for that member and title."""
    member = str(member_id or "").strip()
    key = _clean_key(rating_key)
    if db is None or not member or not key:
        return
    stamp = time.time() if now is None else float(now)

    def _write() -> None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            close_until_watched_on(conn, member, [key], now=stamp)

    try:
        db.run_write(_write, label="close_youth_grant")
    except Exception:  # noqa: BLE001
        return


def list_grants(db: Any, *, now: Optional[float] = None) -> List[dict[str, Any]]:
    stamp = time.time() if now is None else float(now)
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT g.*, u.display_name AS member_name, li.title AS title,
                       li.content_rating AS content_rating, li.year AS year
                FROM youth_grants g
                LEFT JOIN users u ON u.id = g.member_id
                LEFT JOIN library_items li ON li.rating_key = g.rating_key
                ORDER BY g.created_at DESC
                LIMIT 80
                """
            ).fetchall()
            completed = {
                (str(row["member_id"]), str(row["rating_key"])): _completed(
                    conn, str(row["member_id"]), str(row["rating_key"])
                )
                for row in rows
                if int(row["until_watched"] or 0)
            }
    except Exception:  # noqa: BLE001
        return []
    out: List[dict[str, Any]] = []
    for row in rows:
        watched = bool(row["watched_at"]) or completed.get(
            (str(row["member_id"]), str(row["rating_key"])), False
        )
        live = _row_live(row, now=stamp, watched=watched)
        out.append(
            {
                "id": str(row["id"]),
                "member_id": str(row["member_id"]),
                "member_name": str(row["member_name"] or ""),
                "rating_key": str(row["rating_key"]),
                "title": str(row["title"] or ""),
                "content_rating": str(row["content_rating"] or ""),
                "year": row["year"],
                "granted_by": str(row["granted_by"]),
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
                "until_watched": bool(int(row["until_watched"] or 0)),
                "revoked_at": row["revoked_at"],
                "live": live,
            }
        )
    return out


def locked_stub(item: Mapping[str, Any], *, ceiling: str) -> dict[str, Any]:
    """Title, year, rating, art, and the ask key. Nothing else."""
    rating = str(item.get("content_rating") or "").strip()
    return {
        "title": str(item.get("title") or ""),
        "year": item.get("year"),
        "content_rating": rating,
        "media_type": str(item.get("media_type") or "movie"),
        "rating_key": _clean_key(item.get("rating_key")),
        "poster_url": str(item.get("poster_url") or ""),
        "backdrop_url": str(item.get("backdrop_url") or item.get("art") or ""),
        "locked": True,
        "youth_ask": True,
        "above_limit_label": f"above your limit ({ceiling})" if ceiling else "above your limit",
    }


def item_rating_keys(items: Sequence[Mapping[str, Any]] | Iterable[Mapping[str, Any]]) -> List[str]:
    keys: List[str] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        for key in _item_keys(item):
            if key not in keys:
                keys.append(key)
    return keys
