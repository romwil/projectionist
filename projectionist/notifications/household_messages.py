"""Household messages (design/specs/system.md §3).

The owner writes a short note to everyone, the adults, or chosen members. Each
recipient gets a ``household-message`` inbox item (the bell pins it while it is
live), an optional banner under the top bar that they can close, and, if the
owner ticks them, an email and a push. Messages expire (7 days by default) and
can be withdrawn. Youth members only get messages sent to them by name.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

KIND = "household-message"
AUDIENCES = ("everyone", "adults", "members")
DEFAULT_DAYS = 7
MAX_DAYS = 30
MAX_BODY = 500
DAY = 24 * 60 * 60


class HouseholdMessageError(ValueError):
    """The message can't be sent as asked (empty, no one to send it to, …)."""


def _clean_body(body: str) -> str:
    text = " ".join(str(body or "").split())
    if not text:
        raise HouseholdMessageError("Write a message first.")
    if len(text) > MAX_BODY:
        raise HouseholdMessageError(f"Keep it under {MAX_BODY} characters.")
    return text


def _sender_name(db: Any, user_id: Optional[str]) -> str:
    if not user_id:
        return "the house"
    with db.connect() as conn:
        row = conn.execute("SELECT display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    name = str(row["display_name"] or "").strip() if row else ""
    return name or "the house"


def resolve_recipients(
    db: Any,
    *,
    audience: str,
    member_ids: Sequence[str] = (),
    sender_id: Optional[str] = None,
) -> List[str]:
    """Who gets it. Disabled accounts never do; the sender doesn't get their own note.

    ``everyone`` and ``adults`` skip Youth members: they only get messages sent
    to them by name (``members``).
    """
    cleaned = str(audience or "").strip().lower()
    if cleaned not in AUDIENCES:
        raise HouseholdMessageError("Choose who it's for.")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, COALESCE(is_youth, 0) AS is_youth, COALESCE(disabled, 0) AS disabled "
            "FROM users ORDER BY created_at ASC"
        ).fetchall()
    chosen = {str(m).strip() for m in member_ids if str(m).strip()}
    out: List[str] = []
    for row in rows:
        uid = str(row["id"])
        if int(row["disabled"] or 0) or uid == sender_id:
            continue
        if cleaned == "members":
            if uid in chosen:
                out.append(uid)
        elif not int(row["is_youth"] or 0):
            out.append(uid)
    if not out:
        raise HouseholdMessageError("There's no one to send it to.")
    return out


def _row_to_message(row: Any) -> Dict[str, Any]:
    try:
        member_ids = json.loads(row["member_ids_json"] or "[]")
    except (TypeError, ValueError):
        member_ids = []
    return {
        "id": str(row["id"]),
        "body": str(row["body"] or ""),
        "from_user_id": row["from_user_id"],
        "audience": str(row["audience"] or "everyone"),
        "member_ids": [str(m) for m in member_ids],
        "banner": bool(row["banner"]),
        "email": bool(row["via_mail"]),
        "push": bool(row["via_push"]),
        "created_at": float(row["created_at"]),
        "expires_at": float(row["expires_at"]),
        "withdrawn_at": row["withdrawn_at"],
    }


def _status(message: Dict[str, Any], now: float) -> str:
    if message.get("withdrawn_at"):
        return "withdrawn"
    if message["expires_at"] <= now:
        return "expired"
    return "live"


def send_household_message(
    db: Any,
    settings: Any,
    *,
    sender_id: Optional[str],
    body: str,
    audience: str = "everyone",
    member_ids: Sequence[str] = (),
    banner: bool = True,
    email: bool = False,
    push: bool = False,
    days: int = DEFAULT_DAYS,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Store the message and drop it in each recipient's inbox (email / push if ticked)."""
    from projectionist.notifications.service import deliver_notification

    text = _clean_body(body)
    recipients = resolve_recipients(db, audience=audience, member_ids=member_ids, sender_id=sender_id)
    span = max(1, min(MAX_DAYS, int(days or DEFAULT_DAYS)))
    created = float(now if now is not None else time.time())
    message_id = str(uuid.uuid4())
    cleaned_audience = str(audience).strip().lower()
    chosen = sorted({str(m) for m in member_ids}) if cleaned_audience == "members" else []
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO household_messages (
                id, body, from_user_id, audience, member_ids_json,
                banner, via_mail, via_push, created_at, expires_at, withdrawn_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                message_id,
                text,
                sender_id,
                cleaned_audience,
                json.dumps(chosen),
                int(bool(banner)),
                int(bool(email)),
                int(bool(push)),
                created,
                created + span * DAY,
            ),
        )
    sender = _sender_name(db, sender_id)
    title = f"From {sender}"
    payload = {"message_id": message_id, "expires_at": created + span * DAY, "from_name": sender}

    def render_for(uid: str):
        def build():
            from projectionist.mail.kit.build import notice_email
            from projectionist.mail.links import front_door

            with db.connect() as conn:
                user = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return notice_email(
                db,
                settings,
                dict(user) if user is not None else None,
                kind=KIND,
                subject=f"A note from {sender}",
                eyebrow="From the house",
                headline=f"A note from {sender}",
                sentence=text,
                button_label="Open Projectionist",
                button_url=front_door(settings, "/"),
                why="Your household's owner sent this to the house.",
            )

        return build

    delivered = 0
    for uid in recipients:
        try:
            result = deliver_notification(
                db,
                settings,
                user_id=uid,
                kind=KIND,
                title=title,
                body=text,
                payload=payload,
                from_user_id=sender_id,
                related_id=message_id,
                email_subject=f"A note from {sender}",
                render=render_for(uid),
                force_inbox=True,
                force_email=bool(email),
                allow_email=bool(email),
                allow_apprise=bool(push),
            )
            if result.get("notification"):
                delivered += 1
        except Exception:  # noqa: BLE001
            logger.exception("Household message %s could not reach %s", message_id, uid)
    message = get_household_message(db, message_id) or {"id": message_id}
    return {**message, "recipients": len(recipients), "delivered": delivered}


def get_household_message(db: Any, message_id: str) -> Optional[Dict[str, Any]]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM household_messages WHERE id = ?", (message_id,)).fetchone()
    return _row_to_message(row) if row is not None else None


def list_household_messages(db: Any, *, limit: int = 20, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """The owner's "Sent before" list, newest first, with how many have read it."""
    at = float(now if now is not None else time.time())
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT m.*,
                   (SELECT COUNT(*) FROM user_notifications n
                     WHERE n.kind = ? AND n.related_id = m.id) AS recipients,
                   (SELECT COUNT(*) FROM user_notifications n
                     WHERE n.kind = ? AND n.related_id = m.id
                       AND (n.read_at IS NOT NULL OR n.seen_at IS NOT NULL)) AS read_count
            FROM household_messages m
            ORDER BY m.created_at DESC
            LIMIT ?
            """,
            (KIND, KIND, max(1, min(100, int(limit)))),
        ).fetchall()
    out = []
    for row in rows:
        message = _row_to_message(row)
        message["recipients"] = int(row["recipients"] or 0)
        message["read_count"] = int(row["read_count"] or 0)
        message["status"] = _status(message, at)
        out.append(message)
    return out


def withdraw_household_message(db: Any, message_id: str, *, now: Optional[float] = None) -> bool:
    """Take it back: it leaves every inbox, bell and banner. False when unknown."""
    at = float(now if now is not None else time.time())
    with db.connect() as conn:
        cursor = conn.execute(
            "UPDATE household_messages SET withdrawn_at = COALESCE(withdrawn_at, ?) WHERE id = ?",
            (at, message_id),
        )
        found = bool(cursor.rowcount)
    if found:
        db.delete_notifications_by_related(kind=KIND, related_id=message_id)
    return found


def live_messages_for_user(db: Any, user_id: str, *, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """What this member should see pinned in the bell (and, if ``banner``, under the bar).

    Live = sent to them, not withdrawn, not expired, still in their inbox.
    ``banner`` is False once they've closed it.
    """
    at = float(now if now is not None else time.time())
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT m.*, n.id AS notification_id, n.read_at AS read_at,
                   u.display_name AS from_name,
                   d.dismissed_at AS dismissed_at
            FROM user_notifications n
            JOIN household_messages m ON m.id = n.related_id
            LEFT JOIN users u ON u.id = m.from_user_id
            LEFT JOIN household_message_dismissals d
                   ON d.message_id = m.id AND d.user_id = n.user_id
            WHERE n.user_id = ? AND n.kind = ? AND n.seen_at IS NULL
              AND m.withdrawn_at IS NULL AND m.expires_at > ?
            ORDER BY m.created_at DESC
            """,
            (user_id, KIND, at),
        ).fetchall()
    out = []
    for row in rows:
        message = _row_to_message(row)
        out.append(
            {
                "id": message["id"],
                "notification_id": str(row["notification_id"]),
                "body": message["body"],
                "from_name": str(row["from_name"] or "").strip() or "the house",
                "created_at": message["created_at"],
                "expires_at": message["expires_at"],
                "read": row["read_at"] is not None,
                "banner": bool(message["banner"]) and row["dismissed_at"] is None,
            }
        )
    return out


def dismiss_banner(db: Any, user_id: str, message_id: str, *, now: Optional[float] = None) -> bool:
    """Close the banner for this member only. The bell keeps the note."""
    at = float(now if now is not None else time.time())
    live = {m["id"] for m in live_messages_for_user(db, user_id, now=at)}
    if message_id not in live:
        return False
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO household_message_dismissals (message_id, user_id, dismissed_at) "
            "VALUES (?, ?, ?)",
            (message_id, user_id, at),
        )
    return True
