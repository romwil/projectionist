"""Browser Web Push subscriptions, one row per endpoint."""

from __future__ import annotations

import secrets
import time
from typing import Any, Optional


def save_subscription(
    db: Any,
    *,
    user_id: str,
    endpoint: str,
    p256dh: str,
    auth: str,
) -> dict[str, Any]:
    uid = str(user_id or "").strip()
    url = str(endpoint or "").strip()
    key = str(p256dh or "").strip()
    secret = str(auth or "").strip()
    if not uid or not url or not key or not secret:
        raise ValueError("A subscription needs an endpoint and keys.")
    now = time.time()
    sub_id = secrets.token_hex(16)

    def _write() -> str:
        with db.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM web_push_subscriptions WHERE endpoint = ?",
                (url,),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE web_push_subscriptions
                    SET user_id = ?, p256dh = ?, auth = ?, last_ok_at = ?
                    WHERE endpoint = ?
                    """,
                    (uid, key, secret, now, url),
                )
                return str(existing["id"])
            conn.execute(
                """
                INSERT INTO web_push_subscriptions (
                    id, user_id, endpoint, p256dh, auth, created_at, last_ok_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sub_id, uid, url, key, secret, now, now),
            )
            return sub_id

    stored = str(db.run_write(_write, label="save_push_subscription"))
    return {"id": stored, "ok": True}


def delete_subscription(db: Any, *, user_id: str, endpoint: str) -> bool:
    uid = str(user_id or "").strip()
    url = str(endpoint or "").strip()
    if not uid or not url:
        return False

    def _write() -> bool:
        with db.connect() as conn:
            updated = conn.execute(
                "DELETE FROM web_push_subscriptions WHERE user_id = ? AND endpoint = ?",
                (uid, url),
            )
            return updated.rowcount == 1

    return bool(db.run_write(_write, label="delete_push_subscription"))


def list_subscriptions(db: Any, user_id: str) -> list[dict[str, Any]]:
    uid = str(user_id or "").strip()
    if not uid:
        return []
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, endpoint, p256dh, auth
            FROM web_push_subscriptions
            WHERE user_id = ?
            """,
            (uid,),
        ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "endpoint": str(row["endpoint"]),
            "p256dh": str(row["p256dh"]),
            "auth": str(row["auth"]),
        }
        for row in rows
    ]


def drop_endpoint(db: Any, endpoint: str) -> None:
    url = str(endpoint or "").strip()
    if not url:
        return

    def _write() -> None:
        with db.connect() as conn:
            conn.execute("DELETE FROM web_push_subscriptions WHERE endpoint = ?", (url,))

    db.run_write(_write, label="drop_push_subscription")


def mark_ok(db: Any, endpoint: str) -> None:
    url = str(endpoint or "").strip()
    if not url:
        return

    def _write() -> None:
        with db.connect() as conn:
            conn.execute(
                "UPDATE web_push_subscriptions SET last_ok_at = ? WHERE endpoint = ?",
                (time.time(), url),
            )

    db.run_write(_write, label="push_subscription_ok")


def mark_missed(db: Any, user_id: str) -> None:
    uid = str(user_id or "").strip()
    if not uid:
        return
    now = time.time()

    def _write() -> None:
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_push_state (user_id, missed_at)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET missed_at = excluded.missed_at
                """,
                (uid, now),
            )

    db.run_write(_write, label="push_missed")


def push_state(db: Any, user_id: str) -> dict[str, Any]:
    uid = str(user_id or "").strip()
    missed = False
    subscribed = False
    if uid:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT missed_at FROM user_push_state WHERE user_id = ?",
                (uid,),
            ).fetchone()
            missed = bool(row and row["missed_at"])
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM web_push_subscriptions WHERE user_id = ?",
                (uid,),
            ).fetchone()
            subscribed = bool(count and int(count["n"] or 0) > 0)
    return {"missed": missed, "subscribed": subscribed}


def subscription_count(db: Any, user_id: Optional[str] = None) -> int:
    with db.connect() as conn:
        if user_id:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM web_push_subscriptions WHERE user_id = ?",
                (str(user_id),),
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) AS n FROM web_push_subscriptions").fetchone()
    return int(row["n"] or 0) if row is not None else 0
