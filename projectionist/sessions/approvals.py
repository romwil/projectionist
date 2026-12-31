"""Youth join approvals (SES-009).

The row lives on the shared approvals object. Push delivery is content-free
(``approval_needed``). Approvals expire, are single-use, and the server
checks the member and the session again when someone answers.
"""

from __future__ import annotations

from typing import Any

from projectionist.approvals import (
    KIND_YOUTH_JOIN,
    as_session_row,
    create_approval_ex,
    finish,
    list_for_viewer,
    open_for_actor,
)

_TTL_SECONDS = 600.0
_KIND = KIND_YOUTH_JOIN


def _clean(raw: str, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit]


def ensure_youth_approval(
    db: Any,
    *,
    session_id: str,
    requester_id: str,
    requester_name: str,
    owner_id: str,
    ceiling: str,
    title: str,
    content_rating: str,
    title_above: bool,
) -> str:
    """One open request per member and session. Returns its id."""
    payload = {
        "session_id": str(session_id),
        "requester_name": _clean(requester_name, 40) or "Someone",
        "ceiling": _clean(ceiling, 20),
        "title": _clean(title, 120),
        "content_rating": _clean(content_rating, 20),
        "title_above": bool(title_above),
    }
    approval_id, created = create_approval_ex(
        db,
        kind=_KIND,
        requester_id=requester_id,
        actor_id=owner_id,
        payload=payload,
        ttl_seconds=_TTL_SECONDS,
        match={"session_id": str(session_id)},
    )
    if created:
        try:
            from projectionist.config_store import load_merged_settings
            from projectionist.notifications.events import raise_event
            import os
            from pathlib import Path

            settings = load_merged_settings(Path(os.environ.get("DATA_DIR", "/config")))
            raise_event(
                db,
                settings,
                user_id=owner_id,
                event="approval_needed",
                opaque_id=approval_id,
                href="/settings/room-approvals",
                title="Someone needs your OK",
                body="Someone needs your OK",
                force_inbox=True,
            )
        except Exception:  # noqa: BLE001
            pass
    return approval_id


def list_approvals(db: Any, *, viewer_id: str) -> dict[str, Any]:
    rows = [as_session_row(row) for row in list_for_viewer(db, viewer_id=viewer_id, kind=_KIND)]
    return {"approvals": [_public(row, viewer_id) for row in rows]}


def _public(row: Any, viewer_id: str) -> dict[str, Any]:
    body = {
        "id": str(row["id"]),
        "kind": str(row["kind"]),
        "status": str(row["status"]),
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }
    if str(row["owner_id"]) == viewer_id:
        body.update(
            {
                "session_id": str(row["session_id"]),
                "requester_name": str(row["requester_name"]),
                "ceiling": str(row["ceiling"]),
                "title": str(row["title"]),
                "content_rating": str(row["content_rating"]),
                "title_above": bool(row["title_above"]),
            }
        )
    return body


def open_approval(db: Any, approval_id: str, *, actor_id: str) -> dict[str, Any] | None:
    """The pending row for this owner, or None. Does not consume it."""
    row = open_for_actor(db, approval_id, actor_id=actor_id)
    if row is None:
        return None
    if str(row.get("kind") or "") != _KIND:
        return None
    return as_session_row(row)


def finish_approval(db: Any, approval_id: str, *, actor_id: str, decision: str) -> bool:
    return finish(db, approval_id, actor_id=actor_id, decision=decision)
