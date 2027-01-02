"""Ask a Plex-only member to add a passkey or a password (SEC-033)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any


def _today() -> date:
    return datetime.now(timezone.utc).date()


def parse_deadline(raw: str) -> date | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def member_has_another_method(db: Any, user_id: str) -> bool:
    row = db.get_user(user_id)
    if row is None:
        return True
    password = bool(str(row["password_hash"] or ""))
    method = str(row["auth_method"] or "") if "auth_method" in row.keys() else ""
    return bool(db.user_has_passkey(user_id) or password or method == "oidc")


def reminder_payload(db: Any, settings: Any, user_id: str) -> dict[str, Any] | None:
    features = getattr(settings, "features", None)
    auth = getattr(settings, "auth", None)
    if not bool(getattr(features, "multi_user_enabled", False)):
        return None
    if not bool(getattr(auth, "plex_login_enabled", True)):
        return None
    row = db.get_user(user_id)
    method = str(row["auth_method"] or "") if row is not None and "auth_method" in row.keys() else ""
    if method and method != "plex":
        return None
    if member_has_another_method(db, user_id):
        return None
    deadline = parse_deadline(getattr(settings.auth, "plex_method_deadline", "") or "")
    skipped = db.method_reminder_skipped(user_id)
    overdue = bool(deadline and _today() > deadline)
    if skipped and not overdue:
        return None
    return {
        "needed": True,
        "skippable": not overdue,
        "deadline": deadline.isoformat() if deadline else "",
        "sentence": (
            "Add a passkey or a password so you can still sign in if Plex is turned off."
            if not overdue
            else "Add a passkey or a password now. The household asked for this by the date the owner set."
        ),
    }
