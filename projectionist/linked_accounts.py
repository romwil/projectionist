"""Public views of linked media accounts (SEC-029, SEC-030)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from projectionist.library.db import Database

OWNER_PICK_DETAIL = (
    "Your household already matched you to a Plex user. Ask the owner to change it."
)
UNLINK_DETAIL = "Unlinking removes the saved token from this server."


def public_linked_accounts(db: Database, user_id: str) -> List[Dict[str, Any]]:
    """What You · Linked accounts may show. Tokens never leave the server."""
    items: List[Dict[str, Any]] = []
    for row in db.list_linked_accounts(user_id):
        provider = str(row["provider"])
        label = "Plex" if provider == "plex" else ("Seerr" if provider == "seerr" else provider)
        items.append(
            {
                "provider": provider,
                "label": label,
                "server_user_id": row["server_user_id"],
                "linked_as": row["server_user_id"],
                "has_token": bool(row.get("has_token")),
                "purpose": (
                    "Watch history and watchlist sync."
                    if provider == "plex"
                    else "Requests you make here show as yours."
                ),
            }
        )
    return items


def unlink_provider(db: Database, user_id: str, provider: str) -> None:
    """Drop the stored token. The owner-picked identity stays on the person."""
    cleaned = str(provider or "").strip().lower()
    if cleaned not in {"plex", "seerr"}:
        raise ValueError("Unknown linked account")
    db.clear_linked_account_token(user_id, cleaned)
    if cleaned == "plex":
        with db.connect() as conn:
            conn.execute(
                "UPDATE users SET plex_token_enc = NULL WHERE id = ?",
                (user_id,),
            )


def plex_users_for_invite(db: Database, settings: Any) -> List[Dict[str, Any]]:
    """Owner invite picker: household Plex users, with who already holds each one."""
    from projectionist.connectors.plex_account import fetch_plex_household_users

    token = str(getattr(settings, "plex_token", "") or "").strip()
    rows = fetch_plex_household_users(token) if token else []
    items: List[Dict[str, Any]] = []
    for row in rows:
        plex_id = str(row.get("id") or "").strip()
        if not plex_id:
            continue
        holder = db.get_user_by_plex_id(plex_id)
        pending = None if holder is not None else db.pending_invite_for_plex_user(plex_id)
        linked_to = None
        if holder is not None:
            linked_to = str(holder["display_name"] or holder["id"])
        elif pending is not None:
            linked_to = "a pending invite"
        items.append(
            {
                "id": plex_id,
                "name": str(row.get("name") or plex_id),
                "source": str(row.get("source") or "shared"),
                "linked_to": linked_to,
                "available": holder is None and pending is None,
            }
        )
    items.sort(key=lambda item: (not item["available"], str(item["name"]).lower()))
    return items


def assert_plex_user_available(
    db: Database,
    plex_user_id: Optional[str],
    *,
    except_user_id: Optional[str] = None,
    except_invite_id: Optional[str] = None,
) -> None:
    cleaned = str(plex_user_id or "").strip()
    if not cleaned:
        return
    holder = db.get_user_by_plex_id(cleaned)
    if holder is not None:
        if except_user_id and str(holder["id"]) == str(except_user_id):
            return
        raise ValueError("This Plex account is already linked to another member")
    pending = db.pending_invite_for_plex_user(cleaned)
    if pending is None:
        return
    if except_invite_id and str(pending["id"]) == str(except_invite_id):
        return
    raise ValueError("This Plex account is already named on another invite")
