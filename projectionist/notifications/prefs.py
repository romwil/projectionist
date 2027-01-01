"""Per-member notification preferences matrix (design/specs/settings-admin.md).

Stores one row per ``(user_id, kind)`` in ``user_notification_prefs`` with three
boolean channel flags: ``app`` (in the app), ``email``, and ``push``.

Sign-in and security notices (``security``) stay locked on for ``app`` and
``email`` regardless of what a client submits.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, Mapping, Tuple

NOTIFICATION_PREF_KINDS: Tuple[str, ...] = (
    "curator_note",
    "weekly_letter",
    "arrival",
    "new_in_collection",
    "household_message",
    "security",
)

NOTIFICATION_PREF_CHANNELS: Tuple[str, ...] = ("app", "email", "push")

LOCKED_NOTIFICATION_PREFS: Dict[str, Tuple[str, ...]] = {
    "security": ("app", "email"),
}

# Defaults matching design/boards/settings-admin/settings-notifications.html.
DEFAULT_NOTIFICATION_PREFS: Dict[str, Dict[str, bool]] = {
    "curator_note": {"app": True, "email": False, "push": True},
    "weekly_letter": {"app": False, "email": True, "push": False},
    "arrival": {"app": True, "email": True, "push": True},
    "new_in_collection": {"app": True, "email": False, "push": False},
    "household_message": {"app": True, "email": True, "push": True},
    "security": {"app": True, "email": True, "push": False},
}

# Map internal notification delivery kinds to matrix rows.
DELIVERY_KIND_TO_PREF_KIND: Dict[str, str] = {
    "nudge": "curator_note",
    "recommendation": "curator_note",
    "digest": "weekly_letter",
    "arrival": "arrival",
    "new-episode": "arrival",
    "library-share": "new_in_collection",
    "household-message": "household_message",
    "account": "security",
    "live-studio": "curator_note",
    "live-antenna": "household_message",
    "approval": "household_message",
    "year-in-review": "arrival",
}

PREF_KIND_TO_DELIVERY_KINDS: Dict[str, Tuple[str, ...]] = {
    "curator_note": ("nudge", "recommendation", "live-studio"),
    "weekly_letter": ("digest",),
    "arrival": ("arrival", "new-episode"),
    "new_in_collection": ("library-share",),
    "household_message": ("household-message",),
    "security": ("account",),
}


class NotificationPrefsError(ValueError):
    """Invalid notification preferences update payload."""


def _enforce_locks(kind: str, entry: Dict[str, bool]) -> Dict[str, bool]:
    out = {
        "app": bool(entry["app"]),
        "email": bool(entry["email"]),
        "push": bool(entry["push"]),
    }
    for locked_channel in LOCKED_NOTIFICATION_PREFS.get(kind, ()):
        out[locked_channel] = True
    return out


def validate_prefs_update(raw: Any) -> Dict[str, Dict[str, bool]]:
    """Validate a partial or full matrix update payload.

    Accepts either ``{"prefs": {kind: {...}}}`` or a flat ``{kind: {...}}`` map.
    Rejects unknown kinds, unknown channels, empty payloads, and non-boolean values.
    """
    if not isinstance(raw, Mapping):
        raise NotificationPrefsError("Preferences payload must be a JSON object.")
    body: Mapping[str, Any] = raw
    if "prefs" in raw:
        extra = set(raw.keys()) - {"prefs"}
        if extra:
            raise NotificationPrefsError(f"Unknown top-level field(s): {', '.join(sorted(extra))}.")
        inner = raw["prefs"]
        if not isinstance(inner, Mapping):
            raise NotificationPrefsError("prefs must be an object keyed by notification kind.")
        body = inner
    if not body:
        raise NotificationPrefsError("Provide at least one notification kind to update.")

    cleaned: Dict[str, Dict[str, bool]] = {}
    allowed_kinds = set(NOTIFICATION_PREF_KINDS)
    allowed_channels = set(NOTIFICATION_PREF_CHANNELS)

    for kind_key, channels_raw in body.items():
        if not isinstance(kind_key, str) or kind_key not in allowed_kinds:
            raise NotificationPrefsError(f"Unknown notification kind: {kind_key!r}.")
        if not isinstance(channels_raw, Mapping) or not channels_raw:
            raise NotificationPrefsError(
                f"Notification kind {kind_key!r} must be an object with channel flags."
            )
        channel_patch: Dict[str, bool] = {}
        for channel_key, flag in channels_raw.items():
            if not isinstance(channel_key, str) or channel_key not in allowed_channels:
                raise NotificationPrefsError(
                    f"Unknown channel {channel_key!r} for {kind_key!r}."
                )
            if not isinstance(flag, bool):
                raise NotificationPrefsError(
                    f"Channel {kind_key}.{channel_key} must be a boolean."
                )
            channel_patch[channel_key] = flag
        cleaned[kind_key] = channel_patch
    return cleaned


def get_saved_notification_prefs(db: Any, user_id: str) -> Dict[str, Dict[str, bool]]:
    """Return only explicitly persisted matrix rows for ``user_id``."""
    uid = str(user_id or "").strip()
    if not uid:
        return {}
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT kind, app, email, push
                FROM user_notification_prefs
                WHERE user_id = ?
                """,
                (uid,),
            ).fetchall()
    except Exception:  # noqa: BLE001
        return {}
    saved: Dict[str, Dict[str, bool]] = {}
    allowed = set(NOTIFICATION_PREF_KINDS)
    for row in rows:
        kind = str(row["kind"] or "").strip()
        if kind not in allowed:
            continue
        saved[kind] = _enforce_locks(
            kind,
            {
                "app": bool(row["app"]),
                "email": bool(row["email"]),
                "push": bool(row["push"]),
            },
        )
    return saved


def get_notification_prefs(db: Any, user_id: str) -> Dict[str, Dict[str, bool]]:
    """Return the full 6-kind matrix for ``user_id`` (saved overrides + defaults)."""
    saved = get_saved_notification_prefs(db, user_id)
    out: Dict[str, Dict[str, bool]] = {}
    for kind in NOTIFICATION_PREF_KINDS:
        base = saved.get(kind) or DEFAULT_NOTIFICATION_PREFS[kind]
        out[kind] = _enforce_locks(kind, base)
    return out


def save_notification_prefs(
    db: Any,
    user_id: str,
    updates: Mapping[str, Mapping[str, bool]],
    *,
    now: float | None = None,
) -> Dict[str, Dict[str, bool]]:
    """Persist validated partial or full matrix updates for ``user_id``."""
    uid = str(user_id or "").strip()
    if not uid:
        raise NotificationPrefsError("User id is required.")
    current = get_notification_prefs(db, uid)
    timestamp = float(now if now is not None else time.time())

    rows_to_write: Dict[str, Dict[str, bool]] = {}
    unmute_delivery_kinds: set[str] = set()
    for kind, patch in updates.items():
        merged = dict(current[kind])
        merged.update(patch)
        enforced = _enforce_locks(kind, merged)
        rows_to_write[kind] = enforced
        if patch.get("email") is True:
            unmute_delivery_kinds.update(PREF_KIND_TO_DELIVERY_KINDS.get(kind, ()))

    def _write() -> None:
        with db.connect() as conn:
            for kind, entry in rows_to_write.items():
                conn.execute(
                    """
                    INSERT INTO user_notification_prefs (user_id, kind, app, email, push, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, kind) DO UPDATE SET
                        app = excluded.app,
                        email = excluded.email,
                        push = excluded.push,
                        updated_at = excluded.updated_at
                    """,
                    (
                        uid,
                        kind,
                        int(entry["app"]),
                        int(entry["email"]),
                        int(entry["push"]),
                        timestamp,
                    ),
                )
            if unmute_delivery_kinds:
                row = conn.execute(
                    "SELECT email_muted_kinds FROM users WHERE id = ?",
                    (uid,),
                ).fetchone()
                if row is not None and row["email_muted_kinds"]:
                    try:
                        muted = json.loads(str(row["email_muted_kinds"]))
                    except (TypeError, ValueError):
                        muted = []
                    if isinstance(muted, list):
                        remaining = [m for m in muted if str(m) not in unmute_delivery_kinds]
                        if len(remaining) != len(muted):
                            conn.execute(
                                "UPDATE users SET email_muted_kinds = ? WHERE id = ?",
                                (json.dumps(sorted({str(m) for m in remaining})), uid),
                            )

    db.run_write(_write, label="save_notification_prefs")
    return get_notification_prefs(db, uid)
