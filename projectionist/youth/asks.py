"""Youth asks for one title above their limit.

The ask is an approvals row. Only a Youth member can open one, and only when
the owner set titles above the limit to locked. Unrated library titles cannot
be asked for. Allow once writes a grant; the other answers do not.
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping

from projectionist.approvals import (
    KIND_YOUTH_ASK,
    create_approval_ex,
    finish,
    list_for_viewer,
    open_for_actor,
)
from projectionist.youth.grants import above_limit_locked, create_grant, grant_allows
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    rating_rank,
    resolve_youth_max_rating,
    youth_gate_active,
)

ASK_TTL_SECONDS = 7 * 24 * 3600.0
_ANSWERS = ("allow_once", "not_this_one", "later")


def why_rated_line(*, title: str, content_rating: str, ceiling: str) -> str:
    """One line from the stored rating. No model call."""
    name = " ".join(str(title or "").split())[:120] or "This title"
    rating = str(content_rating or "").strip() or "unrated"
    cap = str(ceiling or "").strip() or "the Youth limit"
    return f"{name} is rated {rating}, above {cap}."


def _owners(db: Any) -> list[dict[str, Any]]:
    from projectionist.notifications.weekly_letter import _owners as owners

    rows = [row for row in owners(db) if str(row.get("role") or "") == "owner"]
    real = [row for row in rows if str(row.get("id") or "") != "bootstrap-owner"]
    return real or rows


def owner_display_name(db: Any) -> str:
    rows = _owners(db)
    if not rows:
        return "the owner"
    name = str(rows[0].get("display_name") or rows[0].get("preferred_name") or "").strip()
    return name or "the owner"


def _payload(row: Mapping[str, Any]) -> dict[str, Any]:
    raw = row.get("payload_json") if row is not None else "{}"
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        parsed = {}
    return parsed if isinstance(parsed, dict) else {}


def _library_row(db: Any, rating_key: str) -> Any:
    key = str(rating_key or "").strip()
    if not key:
        return None
    row = db.library_item_by_rating_key(key)
    if row is not None:
        return row
    try:
        with db.connect() as conn:
            return conn.execute(
                "SELECT * FROM library_episodes WHERE rating_key = ?",
                (key,),
            ).fetchone()
    except Exception:  # noqa: BLE001
        return None


def create_ask(
    db: Any,
    settings: Any,
    *,
    user: Any,
    rating_key: str,
) -> dict[str, Any]:
    """Open one pending ask per owner, or return the live one. Youth only."""
    if not youth_gate_active(user):
        raise PermissionError("youth")
    if not above_limit_locked(settings):
        raise LookupError("hidden")
    key = str(rating_key or "").strip()
    if not key or len(key) > 64:
        raise ValueError("rating_key")
    row = _library_row(db, key)
    if row is None:
        raise LookupError("missing")
    rating = str(row["content_rating"] or "") if "content_rating" in row.keys() else ""
    ceiling = resolve_youth_max_rating(settings)
    if rating_rank(rating) is None:
        raise LookupError("unrated")
    if content_rating_allowed(rating, max_rating=ceiling):
        raise ValueError("within")
    if grant_allows(db, user, {"rating_key": key, "content_rating": rating}):
        raise ValueError("granted")
    member_id = str(getattr(user, "id", "") or "")
    title = str(row["title"] or "") if "title" in row.keys() else ""
    why = why_rated_line(title=title, content_rating=rating, ceiling=ceiling)
    payload = {
        "rating_key": key,
        "title": " ".join(title.split())[:120],
        "content_rating": " ".join(rating.split())[:20],
        "ceiling": ceiling,
        "why": why,
        "requester_name": str(getattr(user, "display_name", "") or "Someone")[:40],
    }
    owners = _owners(db)
    if not owners:
        raise LookupError("no owner")
    first_id = ""
    created_any = False
    for owner in owners:
        owner_id = str(owner.get("id") or "")
        if not owner_id:
            continue
        approval_id, created = create_approval_ex(
            db,
            kind=KIND_YOUTH_ASK,
            requester_id=member_id,
            actor_id=owner_id,
            payload=payload,
            ttl_seconds=ASK_TTL_SECONDS,
            match={"rating_key": key},
        )
        if not first_id:
            first_id = approval_id
        if created:
            created_any = True
            _notify_owner(db, settings, owner_id=owner_id, approval_id=approval_id)
    return {
        "id": first_id,
        "status": "pending",
        "created": created_any,
        "why": why,
        "owner_name": owner_display_name(db),
    }


def _notify_owner(db: Any, settings: Any, *, owner_id: str, approval_id: str) -> None:
    try:
        from projectionist.notifications.events import raise_event

        raise_event(
            db,
            settings,
            user_id=owner_id,
            event="approval_needed",
            opaque_id=approval_id,
            href="/admin/people/youth",
            title="Someone needs your OK",
            body="Someone needs your OK",
            force_inbox=True,
        )
    except Exception:  # noqa: BLE001
        pass


def list_asks(db: Any, *, viewer_id: str, owner: bool) -> dict[str, Any]:
    rows = list_for_viewer(db, viewer_id=viewer_id, kind=KIND_YOUTH_ASK)
    out = []
    for row in rows:
        if str(row.get("status") or "") != "pending":
            continue
        body = _payload(row)
        item = {
            "id": str(row["id"]),
            "status": str(row["status"]),
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "rating_key": str(body.get("rating_key") or ""),
            "title": str(body.get("title") or ""),
            "content_rating": str(body.get("content_rating") or ""),
            "why": str(body.get("why") or ""),
        }
        if owner:
            item["requester_id"] = str(row["requester_id"])
            item["requester_name"] = str(body.get("requester_name") or "Someone")
            item["ceiling"] = str(body.get("ceiling") or "")
        out.append(item)
    return {"asks": out}


def answer_ask(
    db: Any,
    settings: Any,
    *,
    approval_id: str,
    actor_id: str,
    decision: str,
) -> dict[str, Any]:
    choice = str(decision or "").strip().lower()
    if choice not in _ANSWERS:
        raise ValueError(choice)
    row = open_for_actor(db, approval_id, actor_id=actor_id)
    if row is None or str(row.get("kind") or "") != KIND_YOUTH_ASK:
        raise LookupError("missing")
    mapped = "approve" if choice == "allow_once" else "not_now"
    if not finish(
        db,
        approval_id,
        actor_id=actor_id,
        decision=mapped,
        allowed=("approve", "not_now"),
    ):
        raise LookupError("gone")
    body = _payload(row)
    member_id = str(row["requester_id"])
    rating_key = str(body.get("rating_key") or "")
    grant = None
    if choice == "allow_once":
        grant = create_grant(
            db,
            member_id=member_id,
            rating_key=rating_key,
            granted_by=actor_id,
            settings=settings,
        )
    _close_siblings(db, requester_id=member_id, rating_key=rating_key, actor_id=actor_id)
    return {"ok": True, "decision": choice, "grant": grant}


def _close_siblings(db: Any, *, requester_id: str, rating_key: str, actor_id: str) -> None:
    now = time.time()

    def _write() -> None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            rows = conn.execute(
                """
                SELECT id, payload_json FROM approvals
                WHERE kind = ? AND requester_id = ? AND status = 'pending'
                """,
                (KIND_YOUTH_ASK, requester_id),
            ).fetchall()
            for row in rows:
                body = _payload(row)
                if str(body.get("rating_key") or "") != rating_key:
                    continue
                conn.execute(
                    """
                    UPDATE approvals
                    SET status = 'declined', acted_at = ?, acted_by = ?
                    WHERE id = ? AND status = 'pending'
                    """,
                    (now, actor_id, str(row["id"])),
                )

    try:
        db.run_write(_write, label="close_youth_ask_siblings")
    except Exception:  # noqa: BLE001
        return


def pending_ask_count(db: Any) -> int:
    try:
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS n FROM approvals
                WHERE kind = ? AND status = 'pending' AND expires_at > ?
                """,
                (KIND_YOUTH_ASK, time.time()),
            ).fetchone()
        return int(row["n"] or 0) if row is not None else 0
    except Exception:  # noqa: BLE001
        return 0
