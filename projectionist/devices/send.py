"""Send-targets, throw consent, and intent lifetime.

Knowing a device id is not permission to use it. ``GET /api/devices`` stays
own-only for members. Play in… reads this list instead: shared screens, the
caller's own devices, and a personal device whose member opted in.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Dict, Optional

from projectionist.library.db._shared import begin_immediate

INTENT_TTL_SECONDS = 600
SEND_KINDS = frozenset({"tv", "mac", "iphone", "ipad"})
HOST_KINDS = frozenset({"tv", "mac", "ipad"})
STARTS_NOW = frozenset({"tv"})

THROW_DENIED_DETAIL = "That screen cannot take this send."
THROW_CROSS_ACCOUNT_DETAIL = "This device cannot send to someone else's screen."
INTENT_EXPIRED_DETAIL = "That send ran out. Send it again."
INTENT_WAITING_DETAIL = "Asked. Waiting for a yes."
RECEIVE_OFF_DETAIL = "That screen is not taking sends."
SCREEN_GONE_DETAIL = "That screen is not signed in."
SCREEN_REMOVED_DETAIL = "That screen was removed."
ABOVE_LIMIT_DETAIL = "That title cannot play on that screen."
YOUTH_HOLD_DETAIL = "Asked. Waiting for a yes."


def _now() -> float:
    return time.time()


def _kind(row: Any) -> str:
    raw = ""
    if row is None:
        return "tv"
    if isinstance(row, dict):
        raw = str(row.get("kind") or "")
    else:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        raw = str(row["kind"] or "") if "kind" in keys else ""
    return raw.strip().lower() or "tv"


def starts_now(kind: str) -> bool:
    return str(kind or "").strip().lower() in STARTS_NOW


def is_host_kind(kind: str) -> bool:
    return str(kind or "").strip().lower() in HOST_KINDS


def device_row(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    device = str(device_id or "").strip().lower()
    if not device:
        return None
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT d.id, d.user_id, d.label, d.kind, d.revoked_at, d.receive_sends,
                   d.shared_screen, u.display_name, u.is_youth
            FROM paired_devices d
            LEFT JOIN users u ON u.id = d.user_id
            WHERE d.id = ?
            """,
            (device,),
        ).fetchone()
    if row is None:
        return None
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    receive = 0
    if "receive_sends" in keys and row["receive_sends"] is not None:
        try:
            receive = int(row["receive_sends"] or 0)
        except (TypeError, ValueError):
            receive = 0
    youth = False
    if "is_youth" in keys and row["is_youth"] is not None:
        try:
            youth = bool(int(row["is_youth"] or 0))
        except (TypeError, ValueError):
            youth = bool(row["is_youth"])
    kind = _kind(row)
    shared = False
    if "shared_screen" in keys and row["shared_screen"] is not None:
        try:
            shared = bool(int(row["shared_screen"] or 0))
        except (TypeError, ValueError):
            shared = bool(row["shared_screen"])
    return {
        "id": str(row["id"]),
        "user_id": str(row["user_id"] or ""),
        "label": str(row["label"] or "Screen"),
        "kind": kind,
        "revoked": row["revoked_at"] is not None,
        "receive_sends": bool(receive),
        "display_name": str(row["display_name"] or "") if "display_name" in keys else "",
        "is_youth": youth,
        "shared_screen": shared,
        "starts_now": shared,
    }


def list_send_targets(
    db: Any,
    *,
    user_id: str,
    rating_key: str = "",
    settings: Any = None,
) -> list[Dict[str, Any]]:
    """Shared screens, the caller's own devices, and opted-in personal devices."""
    caller = str(user_id or "")
    title_row = None
    wanted = str(rating_key or "").strip()
    if wanted:
        try:
            title_row = db.library_item_by_rating_key(wanted)
        except Exception:  # noqa: BLE001
            title_row = None
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT d.id, d.user_id, d.label, d.kind, d.receive_sends, d.shared_screen,
                   u.display_name, u.is_youth
            FROM paired_devices d
            LEFT JOIN users u ON u.id = d.user_id
            WHERE d.revoked_at IS NULL
            ORDER BY d.label COLLATE NOCASE, d.id
            """
        ).fetchall()
    targets: list[Dict[str, Any]] = []
    for row in rows:
        kind = _kind(row)
        if kind not in SEND_KINDS:
            continue
        owner = str(row["user_id"] or "")
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        receive = False
        if "receive_sends" in keys and row["receive_sends"] is not None:
            try:
                receive = bool(int(row["receive_sends"] or 0))
            except (TypeError, ValueError):
                receive = bool(row["receive_sends"])
        shared = False
        if "shared_screen" in keys and row["shared_screen"] is not None:
            try:
                shared = bool(int(row["shared_screen"] or 0))
            except (TypeError, ValueError):
                shared = bool(row["shared_screen"])
        own = owner == caller
        if not (shared or own or receive):
            continue
        youth = False
        if "is_youth" in keys and row["is_youth"] is not None:
            try:
                youth = bool(int(row["is_youth"] or 0))
            except (TypeError, ValueError):
                youth = bool(row["is_youth"])
        group = "house" if shared else ("yours" if own else "house")
        above_limit = False
        if youth and title_row is not None and settings is not None:
            from projectionist.youth.apply import title_allowed_for_user

            rating = ""
            title_keys = set(title_row.keys()) if hasattr(title_row, "keys") else set()
            if "content_rating" in title_keys:
                rating = str(title_row["content_rating"] or "")
            receiver = db.get_user(owner) if owner else None
            if receiver is not None:
                above_limit = not title_allowed_for_user(
                    {"content_rating": rating, "rating_key": wanted},
                    user=receiver,
                    settings=settings,
                    db=db,
                )
        targets.append(
            {
                "id": str(row["id"]),
                "label": str(row["label"] or "Screen"),
                "kind": kind,
                "shared_screen": shared,
                "own": own,
                "group": group,
                "starts_now": shared,
                "waits_for_play": not shared,
                "is_youth": youth,
                "above_limit": above_limit,
                "needs_accept": (not own) and (not shared),
                "display_name": str(row["display_name"] or "") if "display_name" in keys else "",
            }
        )
    return targets


def set_receive_sends(db: Any, device_id: str, *, user_id: str, allowed: bool) -> Dict[str, Any]:
    device = device_row(db, device_id)
    if device is None or device["revoked"]:
        raise ValueError(SCREEN_GONE_DETAIL)
    if device["user_id"] != str(user_id or ""):
        raise PermissionError(THROW_DENIED_DETAIL)
    if device["shared_screen"]:
        return device

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute(
                "UPDATE paired_devices SET receive_sends = ? WHERE id = ? AND revoked_at IS NULL",
                (1 if allowed else 0, device["id"]),
            )

    db.run_write(_write, label="device_receive_sends")
    device["receive_sends"] = bool(allowed)
    return device


def authorize_throw(
    *,
    sender_id: str,
    sender_is_bearer: bool,
    target: Dict[str, Any],
) -> Dict[str, Any]:
    """Who may send to this screen. Kind is a label, not a privilege."""
    if target.get("revoked"):
        raise PermissionError(SCREEN_REMOVED_DETAIL)
    kind = str(target.get("kind") or "")
    if kind not in SEND_KINDS:
        raise PermissionError(SCREEN_GONE_DETAIL)
    own = str(target.get("user_id") or "") == str(sender_id or "")
    shared = bool(target.get("shared_screen"))
    if own or shared:
        return {"needs_accept": False, "own": own, "shared": shared}
    if sender_is_bearer:
        raise PermissionError(THROW_CROSS_ACCOUNT_DETAIL)
    if not target.get("receive_sends"):
        raise PermissionError(RECEIVE_OFF_DETAIL)
    return {"needs_accept": True, "own": False, "shared": False}


def store_intent(
    db: Any,
    device_id: str,
    *,
    kind: str,
    payload: Dict[str, Any],
    sender_id: str,
    needs_accept: bool = False,
    held_for_youth: bool = False,
) -> str:
    intent_id = str(uuid.uuid4())
    now = _now()
    expires = now + INTENT_TTL_SECONDS
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute(
                """
                INSERT INTO device_throw_intents (
                    device_id, intent_id, kind, payload_json, created_at,
                    expires_at, sender_id, needs_accept, accepted_at, held_for_youth
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    intent_id = excluded.intent_id,
                    kind = excluded.kind,
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at,
                    sender_id = excluded.sender_id,
                    needs_accept = excluded.needs_accept,
                    accepted_at = NULL,
                    held_for_youth = excluded.held_for_youth
                """,
                (
                    device_id,
                    intent_id,
                    kind,
                    body,
                    now,
                    expires,
                    sender_id,
                    1 if needs_accept else 0,
                    1 if held_for_youth else 0,
                ),
            )

    db.run_write(_write, label="device_throw")
    return intent_id


def _intent_from_row(row: Any, *, hide_title: bool) -> Dict[str, Any]:
    try:
        payload = json.loads(str(row["payload_json"] or "{}"))
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    intent: Dict[str, Any] = {"id": str(row["intent_id"]), "kind": str(row["kind"])}
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    expires = float(row["expires_at"] or 0) if "expires_at" in keys and row["expires_at"] else 0
    intent["expires_at"] = int(expires) if expires else 0
    intent["needs_accept"] = bool(int(row["needs_accept"] or 0)) if "needs_accept" in keys else False
    intent["held_for_youth"] = (
        bool(int(row["held_for_youth"] or 0)) if "held_for_youth" in keys else False
    )
    intent["sender_id"] = str(row["sender_id"] or "") if "sender_id" in keys else ""
    if hide_title:
        intent["waiting"] = True
        return intent
    intent.update(payload)
    return intent


def _load_intent_row(conn: Any, device_id: str) -> Any:
    return conn.execute(
        """
        SELECT intent_id, kind, payload_json, created_at, expires_at,
               sender_id, needs_accept, accepted_at, held_for_youth
        FROM device_throw_intents
        WHERE device_id = ?
        """,
        (device_id,),
    ).fetchone()


def _expired(row: Any, now: float) -> bool:
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    if "expires_at" in keys and row["expires_at"]:
        return float(row["expires_at"]) <= now
    created = float(row["created_at"] or 0) if "created_at" in keys else 0
    return bool(created) and created + INTENT_TTL_SECONDS <= now


def peek_intent(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    """Read the current intent without consuming it. Expired rows are dropped."""

    def _write() -> Optional[Dict[str, Any]]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _load_intent_row(conn, device_id)
            if row is None:
                return None
            if _expired(row, _now()):
                conn.execute("DELETE FROM device_throw_intents WHERE device_id = ?", (device_id,))
                return None
            hide = bool(int(row["needs_accept"] or 0)) and not row["accepted_at"]
            if bool(int(row["held_for_youth"] or 0)):
                hide = True
            return _intent_from_row(row, hide_title=hide)

    return db.run_write(_write, label="device_intent_peek")


def take_intent(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    """Return the current intent and remove it so a TV navigates once."""

    def _write() -> Optional[Dict[str, Any]]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _load_intent_row(conn, device_id)
            if row is None:
                return None
            conn.execute("DELETE FROM device_throw_intents WHERE device_id = ?", (device_id,))
            if _expired(row, _now()):
                return None
            hide = bool(int(row["needs_accept"] or 0)) and not row["accepted_at"]
            if hide or bool(int(row["held_for_youth"] or 0)):
                # Put it back: the TV asked too soon, or Youth still holds it.
                conn.execute(
                    """
                    INSERT INTO device_throw_intents (
                        device_id, intent_id, kind, payload_json, created_at,
                        expires_at, sender_id, needs_accept, accepted_at, held_for_youth
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        device_id,
                        row["intent_id"],
                        row["kind"],
                        row["payload_json"],
                        row["created_at"],
                        row["expires_at"],
                        row["sender_id"],
                        row["needs_accept"],
                        row["accepted_at"],
                        row["held_for_youth"],
                    ),
                )
                return _intent_from_row(row, hide_title=True)
            return _intent_from_row(row, hide_title=False)

    return db.run_write(_write, label="device_intent_take")


def accept_intent(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    def _write() -> Optional[Dict[str, Any]]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _load_intent_row(conn, device_id)
            if row is None or _expired(row, _now()):
                if row is not None:
                    conn.execute(
                        "DELETE FROM device_throw_intents WHERE device_id = ?", (device_id,)
                    )
                return None
            conn.execute(
                """
                UPDATE device_throw_intents
                SET accepted_at = ?, needs_accept = 0
                WHERE device_id = ?
                """,
                (_now(), device_id),
            )
            row = _load_intent_row(conn, device_id)
            hide = bool(int(row["held_for_youth"] or 0))
            return _intent_from_row(row, hide_title=hide)

    return db.run_write(_write, label="device_intent_accept")


def decline_intent(db: Any, device_id: str) -> None:
    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute("DELETE FROM device_throw_intents WHERE device_id = ?", (device_id,))

    db.run_write(_write, label="device_intent_decline")


def clear_youth_hold(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    def _write() -> Optional[Dict[str, Any]]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _load_intent_row(conn, device_id)
            if row is None or _expired(row, _now()):
                return None
            conn.execute(
                "UPDATE device_throw_intents SET held_for_youth = 0 WHERE device_id = ?",
                (device_id,),
            )
            row = _load_intent_row(conn, device_id)
            hide = bool(int(row["needs_accept"] or 0)) and not row["accepted_at"]
            return _intent_from_row(row, hide_title=hide)

    return db.run_write(_write, label="device_intent_youth_clear")
