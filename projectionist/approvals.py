"""One approvals object: single-use, expires, re-checks the actor, audited.

Session joins (SES-009) use this table. Later briefs add Youth asks and held
requests as other ``kind`` values. The session-approvals routes keep their
old response shape.
"""

from __future__ import annotations

import json
import secrets
import time
from typing import Any, Mapping, Optional

KIND_YOUTH_JOIN = "youth_join"
KIND_YOUTH_ASK = "youth_ask"
DEFAULT_TTL_SECONDS = 600.0


def _clean(raw: str, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit]


def _payload(row: Any) -> dict[str, Any]:
    raw = row["payload_json"] if row is not None else "{}"
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def as_session_row(row: Any) -> dict[str, Any]:
    """The columns the youth-join routes already read, from the one table."""
    payload = _payload(row)
    return {
        "id": str(row["id"]),
        "kind": str(row["kind"]),
        "session_id": str(payload.get("session_id") or ""),
        "requester_id": str(row["requester_id"]),
        "requester_name": str(payload.get("requester_name") or "Someone"),
        "owner_id": str(row["actor_id"]),
        "ceiling": str(payload.get("ceiling") or ""),
        "title": str(payload.get("title") or ""),
        "content_rating": str(payload.get("content_rating") or ""),
        "title_above": 1 if payload.get("title_above") else 0,
        "status": str(row["status"]),
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "acted_at": row["acted_at"],
        "acted_by": str(row["acted_by"] or ""),
    }


def _expire(conn: Any, now: float) -> None:
    conn.execute(
        """
        UPDATE approvals
        SET status = 'expired', acted_at = ?
        WHERE status = 'pending' AND expires_at <= ?
        """,
        (now, now),
    )


def create_approval(
    db: Any,
    *,
    kind: str,
    requester_id: str,
    actor_id: str,
    payload: Mapping[str, Any],
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
    match: Optional[Mapping[str, Any]] = None,
) -> str:
    """Open one pending row, or return the live one that already matches."""
    approval_id, _created = create_approval_ex(
        db,
        kind=kind,
        requester_id=requester_id,
        actor_id=actor_id,
        payload=payload,
        ttl_seconds=ttl_seconds,
        match=match,
    )
    return approval_id


def create_approval_ex(
    db: Any,
    *,
    kind: str,
    requester_id: str,
    actor_id: str,
    payload: Mapping[str, Any],
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
    match: Optional[Mapping[str, Any]] = None,
) -> tuple[str, bool]:
    """Like ``create_approval``, and whether this call inserted a new row."""
    now = time.time()
    cleaned_kind = str(kind or "").strip()
    requester = str(requester_id or "").strip()
    actor = str(actor_id or "").strip()
    body = dict(payload or {})

    def _write() -> tuple[str, bool]:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            _expire(conn, now)
            if match:
                rows = conn.execute(
                    """
                    SELECT id, payload_json FROM approvals
                    WHERE kind = ? AND requester_id = ? AND actor_id = ?
                      AND status = 'pending' AND expires_at > ?
                    """,
                    (cleaned_kind, requester, actor, now),
                ).fetchall()
                for row in rows:
                    stored = _payload(row)
                    if all(stored.get(key) == match[key] for key in match):
                        return str(row["id"]), False
            approval_id = secrets.token_hex(16)
            conn.execute(
                """
                INSERT INTO approvals (
                    id, kind, requester_id, actor_id, payload_json, status,
                    created_at, expires_at, acted_by
                ) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, '')
                """,
                (
                    approval_id,
                    cleaned_kind,
                    requester,
                    actor,
                    json.dumps(body, sort_keys=True),
                    now,
                    now + float(ttl_seconds),
                ),
            )
            return approval_id, True

    approval_id, created = db.run_write(_write, label="create_approval")
    if created:
        try:
            from projectionist import security_audit as sa

            sa.audit(
                db,
                "approval.created",
                actor_id=requester,
                target_id=actor,
                kind=cleaned_kind,
                approval_id=approval_id,
            )
        except Exception:  # noqa: BLE001
            pass
    return str(approval_id), bool(created)


def list_for_viewer(db: Any, *, viewer_id: str, kind: Optional[str] = None) -> list[dict[str, Any]]:
    now = time.time()
    viewer = str(viewer_id or "").strip()

    def _read() -> list[Any]:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            _expire(conn, now)
            if kind:
                return conn.execute(
                    """
                    SELECT * FROM approvals
                    WHERE (actor_id = ? OR requester_id = ?) AND kind = ?
                    ORDER BY created_at DESC
                    LIMIT 40
                    """,
                    (viewer, viewer, kind),
                ).fetchall()
            return conn.execute(
                """
                SELECT * FROM approvals
                WHERE actor_id = ? OR requester_id = ?
                ORDER BY created_at DESC
                LIMIT 40
                """,
                (viewer, viewer),
            ).fetchall()

    return [dict(row) for row in db.run_write(_read, label="list_approvals")]


def open_for_actor(db: Any, approval_id: str, *, actor_id: str) -> dict[str, Any] | None:
    """The pending row for this actor, or None. Does not consume it."""
    now = time.time()
    wanted = str(approval_id or "").strip().lower()
    actor = str(actor_id or "").strip()

    def _read() -> dict[str, Any] | None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            _expire(conn, now)
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (wanted,)).fetchone()
            if row is None or str(row["status"]) != "pending":
                return None
            if str(row["actor_id"]) != actor:
                return None
            return dict(row)

    return db.run_write(_read, label="read_approval")


def finish(
    db: Any,
    approval_id: str,
    *,
    actor_id: str,
    decision: str,
    allowed: tuple[str, ...] = ("approve", "not_now"),
) -> bool:
    choice = str(decision or "").strip().lower()
    if choice not in allowed:
        raise ValueError(choice)
    status = "approved" if choice == "approve" else "declined"
    now = time.time()
    wanted = str(approval_id or "").strip().lower()
    actor = str(actor_id or "").strip()

    def _write() -> bool:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            _expire(conn, now)
            row = conn.execute("SELECT * FROM approvals WHERE id = ?", (wanted,)).fetchone()
            if row is None or str(row["status"]) != "pending":
                return False
            if str(row["actor_id"]) != actor:
                return False
            if float(row["expires_at"] or 0) <= now:
                return False
            updated = conn.execute(
                """
                UPDATE approvals
                SET status = ?, acted_at = ?, acted_by = ?
                WHERE id = ? AND actor_id = ? AND status = 'pending'
                """,
                (status, now, actor, wanted, actor),
            )
            return updated.rowcount == 1

    ok = bool(db.run_write(_write, label="finish_approval"))
    if ok:
        try:
            from projectionist import security_audit as sa

            sa.audit(
                db,
                "approval.answered",
                actor_id=actor,
                approval_id=wanted,
                decision=choice,
            )
        except Exception:  # noqa: BLE001
            pass
    return ok
