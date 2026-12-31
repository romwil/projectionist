"""Held requests sit between a member's confirm and Seerr.

Owners are never limited. A held row is also an approvals object so Needs you
can Send to Seerr or Decline. The monthly count is held and sent rows this
calendar month; declined rows do not count.
"""

from __future__ import annotations

import json
import secrets
import time
from datetime import datetime
from typing import Any, Mapping, Optional

from projectionist.approvals import create_approval_ex, finish, list_for_viewer, open_for_actor
from projectionist.connectors.seerr import SeerrClient
from projectionist.youth.asks import _owners, owner_display_name
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    resolve_youth_max_rating,
)

KIND_HELD_REQUEST = "held_request"
HOLD_TTL_SECONDS = 7 * 24 * 3600.0
_LIMITS = {0, 5, 10, 20}


def month_start(now: Optional[float] = None) -> float:
    stamp = datetime.fromtimestamp(now if now is not None else time.time())
    start = stamp.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp()


def _rules(settings: Any) -> Any:
    return getattr(settings, "requests", None)


def monthly_limit(settings: Any) -> int:
    raw = getattr(_rules(settings), "monthly_limit", 0)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 0
    return value if value in _LIMITS else 0


def adults_mode(settings: Any) -> str:
    mode = str(getattr(_rules(settings), "adults", "direct") or "direct").strip().lower()
    return mode if mode in {"direct", "hold"} else "direct"


def youth_mode(settings: Any) -> str:
    mode = str(getattr(_rules(settings), "youth", "hold") or "hold").strip().lower()
    return mode if mode in {"hold", "within_limit"} else "hold"


def _user_row(db: Any, user_id: Optional[str]) -> dict[str, Any]:
    if not user_id:
        return {}
    try:
        row = db.get_user(user_id)
    except Exception:  # noqa: BLE001
        return {}
    if row is None:
        return {}
    try:
        return dict(row)
    except Exception:  # noqa: BLE001
        return dict(row) if isinstance(row, dict) else {}


def is_owner_user(user: Mapping[str, Any], *, actor_is_owner: bool) -> bool:
    if actor_is_owner:
        return True
    return str(user.get("role") or "").strip().lower() == "owner"


def used_this_month(db: Any, member_id: str, *, now: Optional[float] = None) -> int:
    member = str(member_id or "").strip()
    if not member:
        return 0
    start = month_start(now)
    try:
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS n FROM held_requests
                WHERE member_id = ? AND created_at >= ?
                  AND status IN ('held', 'sent')
                """,
                (member, start),
            ).fetchone()
        return int(row["n"] or 0) if row is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def allowance_for(
    db: Any,
    settings: Any,
    *,
    user_id: Optional[str],
    is_owner: bool,
    is_youth: bool,
) -> dict[str, Any]:
    owner_name = owner_display_name(db)
    limit = monthly_limit(settings)
    used = 0 if is_owner else used_this_month(db, str(user_id or ""))
    remaining = None if is_owner or limit <= 0 else max(0, limit - used)
    held = list_member_held(db, str(user_id or "")) if user_id and not is_owner else []
    return {
        "owner": bool(is_owner),
        "youth": bool(is_youth),
        "limit": 0 if is_owner else limit,
        "used": used,
        "remaining": remaining,
        "owner_name": owner_name,
        "held": held,
        "adults": adults_mode(settings),
        "youth_rule": youth_mode(settings),
    }


def remaining_copy(allowance: Mapping[str, Any]) -> str:
    if allowance.get("owner"):
        return ""
    limit = int(allowance.get("limit") or 0)
    remaining = allowance.get("remaining")
    if limit <= 0 or remaining is None:
        return ""
    return f"{int(remaining)} of {limit} left this month"


def _title_rating(db: Any, settings: Any, payload: Mapping[str, Any]) -> str:
    """Library rating first, then TMDB, then the confirm payload. Empty fails closed."""
    media_type = str(payload.get("media_type") or "movie")
    try:
        tmdb_id = int(payload["tmdb_id"])
    except (KeyError, TypeError, ValueError):
        tmdb_id = 0
    if tmdb_id:
        try:
            row = db.library_item_by_tmdb(tmdb_id, media_type)
        except Exception:  # noqa: BLE001
            row = None
        if row is not None:
            try:
                library_rating = str(row["content_rating"] or "").strip()
            except (KeyError, IndexError, TypeError):
                library_rating = ""
            if library_rating:
                return library_rating
        api_key = str(getattr(settings, "tmdb_api_key", "") or "").strip()
        if api_key:
            try:
                from projectionist.connectors.tmdb import TMDBClient

                client = TMDBClient(api_key)
                details = (
                    client.tv_details(tmdb_id)
                    if media_type == "show"
                    else client.movie_details(tmdb_id)
                )
                tmdb_rating = str(TMDBClient.us_content_rating(details) or "").strip()
                if tmdb_rating:
                    return tmdb_rating
            except Exception:  # noqa: BLE001
                pass
    return str(payload.get("content_rating") or "").strip()


def _should_hold(settings: Any, *, is_youth: bool) -> bool:
    if is_youth:
        return youth_mode(settings) == "hold"
    return adults_mode(settings) == "hold"


def _refuse_limit(limit: int) -> RuntimeError:
    return RuntimeError(
        f"You've used this month's {limit} requests. The count starts again on the 1st."
    )


def _refuse_youth_rating() -> RuntimeError:
    return RuntimeError("That title is above your limit.")


def _insert_row(
    db: Any,
    *,
    member_id: str,
    payload: Mapping[str, Any],
    status: str,
    approval_id: str = "",
) -> str:
    held_id = secrets.token_hex(16)
    now = time.time()
    media_type = str(payload.get("media_type") or "movie")
    tmdb_id = int(payload["tmdb_id"])
    tvdb_id = payload.get("tvdb_id")
    seerr_uid = payload.get("seerr_user_id")

    def _write() -> None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            conn.execute(
                """
                INSERT INTO held_requests (
                    id, member_id, media_type, tmdb_id, tvdb_id, title,
                    content_rating, seerr_user_id, status, approval_id,
                    created_at, acted_at, acted_by, seerr_request_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '', NULL)
                """,
                (
                    held_id,
                    member_id,
                    media_type,
                    tmdb_id,
                    int(tvdb_id) if tvdb_id is not None else None,
                    " ".join(str(payload.get("title") or "").split())[:160],
                    str(payload.get("content_rating") or "")[:20],
                    int(seerr_uid) if seerr_uid is not None else None,
                    status,
                    approval_id,
                    now,
                ),
            )

    db.run_write(_write, label="insert_held_request")
    return held_id


def _set_status(
    db: Any,
    held_id: str,
    *,
    status: str,
    actor_id: str,
    seerr_request_id: Optional[int] = None,
) -> None:
    now = time.time()

    def _write() -> None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            conn.execute(
                """
                UPDATE held_requests
                SET status = ?, acted_at = ?, acted_by = ?, seerr_request_id = ?
                WHERE id = ?
                """,
                (status, now, actor_id, seerr_request_id, held_id),
            )

    db.run_write(_write, label="update_held_request")


def _row(db: Any, held_id: str) -> Optional[dict[str, Any]]:
    wanted = str(held_id or "").strip()
    if not wanted:
        return None
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM held_requests WHERE id = ?", (wanted,)).fetchone()
    return dict(row) if row is not None else None


def _send_to_seerr(db: Any, settings: Any, payload: Mapping[str, Any]) -> Mapping[str, Any]:
    from projectionist.config_store import seerr_configuration_error

    config_error = seerr_configuration_error(settings)
    if config_error:
        raise RuntimeError(config_error)
    client = SeerrClient(settings.seerr.url, settings.seerr.api_key)
    media_type = str(payload.get("media_type") or "movie")
    tmdb_id = int(payload["tmdb_id"])
    tvdb_id = payload.get("tvdb_id")
    title = str(payload.get("title") or "")
    excluded = False
    if media_type == "movie":
        excluded = db.is_acquisition_excluded(media_type="movie", tmdb_id=tmdb_id)
    elif tvdb_id is not None and db.is_acquisition_excluded(
        media_type="show", tvdb_id=int(tvdb_id)
    ):
        excluded = True
    elif db.is_acquisition_excluded(media_type="show", tmdb_id=tmdb_id):
        excluded = True
    if excluded:
        raise RuntimeError(
            f"{title or 'This title'} was removed with an acquisition exclusion "
            "and will not be re-requested. Clear the exclusion first if you want it back."
        )
    seerr_uid = payload.get("seerr_user_id")
    result = client.create_request(
        media_type,
        tmdb_id,
        tvdb_id=int(tvdb_id) if tvdb_id is not None else None,
        user_id=int(seerr_uid) if seerr_uid is not None else None,
    )
    db.record_arr_queue(
        media_type=media_type,
        source="seerr",
        tmdb_id=tmdb_id,
        tvdb_id=int(tvdb_id) if tvdb_id is not None else None,
        title=title,
    )
    return result


def apply_confirmed_request(
    db: Any,
    settings: Any,
    payload: Mapping[str, Any],
    *,
    user_id: Optional[str],
    actor_is_owner: bool,
    actor_is_youth: bool,
) -> dict[str, Any]:
    """Hold or send a confirmed member request. Owners skip the rules."""
    user = _user_row(db, user_id)
    owner = is_owner_user(user, actor_is_owner=actor_is_owner)
    youth = bool(actor_is_youth or user.get("is_youth"))
    member_id = str(user_id or user.get("id") or "")
    title = str(payload.get("title") or "")
    rating = _title_rating(db, settings, payload)
    body = dict(payload)
    if rating:
        body["content_rating"] = rating

    if owner:
        result = _send_to_seerr(db, settings, body)
        return {
            "action": "request_seerr",
            "result": {
                "id": result.get("id"),
                "status": result.get("status"),
                "title": title,
            },
        }

    if youth:
        ceiling = resolve_youth_max_rating(settings)
        if not content_rating_allowed(rating, max_rating=ceiling):
            raise _refuse_youth_rating()

    limit = monthly_limit(settings)
    if limit > 0 and used_this_month(db, member_id) >= limit:
        raise _refuse_limit(limit)

    if _should_hold(settings, is_youth=youth):
        return _hold_request(db, settings, body, member_id=member_id, user=user)

    result = _send_to_seerr(db, settings, body)
    _insert_row(db, member_id=member_id, payload=body, status="sent")
    return {
        "action": "request_seerr",
        "result": {
            "id": result.get("id"),
            "status": result.get("status"),
            "title": title,
        },
        "held": False,
    }


def _hold_request(
    db: Any,
    settings: Any,
    payload: Mapping[str, Any],
    *,
    member_id: str,
    user: Mapping[str, Any],
) -> dict[str, Any]:
    owners = _owners(db)
    if not owners:
        raise RuntimeError("No owner can answer this request.")
    title = str(payload.get("title") or "") or "a title"
    requester_name = str(user.get("display_name") or user.get("preferred_name") or "Someone")[:40]
    used = used_this_month(db, member_id) + 1
    limit = monthly_limit(settings)
    count_line = f"{used} of {limit} requests this month" if limit > 0 else ""
    held_id = _insert_row(db, member_id=member_id, payload=payload, status="held")
    first_approval = ""
    for owner in owners:
        owner_id = str(owner.get("id") or "")
        if not owner_id:
            continue
        approval_id, created = create_approval_ex(
            db,
            kind=KIND_HELD_REQUEST,
            requester_id=member_id,
            actor_id=owner_id,
            payload={
                "held_id": held_id,
                "title": title[:120],
                "requester_name": requester_name,
                "count_line": count_line,
                "media_type": str(payload.get("media_type") or "movie"),
                "tmdb_id": int(payload["tmdb_id"]),
            },
            ttl_seconds=HOLD_TTL_SECONDS,
            match={"held_id": held_id},
        )
        if not first_approval:
            first_approval = approval_id
        if created:
            _notify_owner(
                db,
                settings,
                owner_id=owner_id,
                approval_id=approval_id,
                held_id=held_id,
                title=title,
                requester_name=requester_name,
                count_line=count_line,
            )
    if first_approval:
        def _stamp() -> None:
            with db.connect() as conn:
                conn.execute(
                    "UPDATE held_requests SET approval_id = ? WHERE id = ?",
                    (first_approval, held_id),
                )

        db.run_write(_stamp, label="stamp_held_approval")
    owner_name = owner_display_name(db)
    return {
        "action": "request_seerr",
        "held": True,
        "held_id": held_id,
        "waiting_for": owner_name,
        "result": {
            "title": title,
            "status": "held",
            "held": True,
            "waiting_for": owner_name,
        },
    }


def _notify_owner(
    db: Any,
    settings: Any,
    *,
    owner_id: str,
    approval_id: str,
    held_id: str,
    title: str,
    requester_name: str,
    count_line: str,
) -> None:
    try:
        from projectionist.notifications.events import raise_event

        body = f"{requester_name} asked for {title}."
        if count_line:
            body = f"{body} {count_line}."
        raise_event(
            db,
            settings,
            user_id=owner_id,
            event="approval_needed",
            opaque_id=approval_id,
            href="/admin/library/requests",
            title="A request is waiting",
            body=body,
            payload={
                "path": "/admin/library/requests",
                "approval_kind": KIND_HELD_REQUEST,
                "held_id": held_id,
            },
            force_inbox=True,
        )
    except Exception:  # noqa: BLE001
        pass


def _notify_decline(db: Any, settings: Any, *, member_id: str, title: str) -> None:
    try:
        from projectionist.notifications.service import deliver_notification

        name = title or "that title"
        deliver_notification(
            db,
            settings,
            user_id=member_id,
            kind="recommendation",
            title="Not this time",
            body=f"The owner passed on requesting {name} for now.",
            force_inbox=True,
        )
    except Exception:  # noqa: BLE001
        pass


def list_member_held(db: Any, member_id: str) -> list[dict[str, Any]]:
    member = str(member_id or "").strip()
    if not member:
        return []
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, status, created_at FROM held_requests
                WHERE member_id = ? AND status = 'held'
                ORDER BY created_at DESC
                """,
                (member,),
            ).fetchall()
    except Exception:  # noqa: BLE001
        return []
    owner_name = owner_display_name(db)
    return [
        {
            "id": str(row["id"]),
            "title": str(row["title"] or ""),
            "status": str(row["status"]),
            "waiting_for": owner_name,
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def list_owner_held(db: Any, settings: Any) -> dict[str, Any]:
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM held_requests
                WHERE status = 'held'
                ORDER BY created_at DESC
                """
            ).fetchall()
    except Exception:  # noqa: BLE001
        rows = []
    limit = monthly_limit(settings)
    items = []
    for row in rows:
        member_id = str(row["member_id"])
        used = used_this_month(db, member_id)
        user = _user_row(db, member_id)
        name = str(user.get("display_name") or user.get("preferred_name") or "Someone")
        items.append(
            {
                "id": str(row["id"]),
                "approval_id": str(row["approval_id"] or ""),
                "title": str(row["title"] or ""),
                "requester_id": member_id,
                "requester_name": name,
                "used": used,
                "limit": limit,
                "count_line": f"{used} of {limit} requests this month" if limit > 0 else "",
                "created_at": row["created_at"],
            }
        )
    return {"held": items, "count": len(items)}


def pending_held_count(db: Any) -> int:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM held_requests WHERE status = 'held'"
            ).fetchone()
        return int(row["n"] or 0) if row is not None else 0
    except Exception:  # noqa: BLE001
        return 0


def answer_held(
    db: Any,
    settings: Any,
    *,
    held_id: str,
    actor_id: str,
    decision: str,
) -> dict[str, Any]:
    choice = str(decision or "").strip().lower()
    if choice not in {"send", "decline"}:
        raise ValueError(choice)
    row = _row(db, held_id)
    if row is None or str(row.get("status") or "") != "held":
        raise LookupError("missing")
    approval_id = str(row.get("approval_id") or "")
    if approval_id:
        opened = open_for_actor(db, approval_id, actor_id=actor_id)
        if opened is None:
            # Another owner may hold the live approval; still allow this owner.
            pending = [
                item
                for item in list_for_viewer(db, viewer_id=actor_id, kind=KIND_HELD_REQUEST)
                if str(item.get("status") or "") == "pending"
                and _payload_held_id(item) == held_id
            ]
            if pending:
                approval_id = str(pending[0]["id"])
            else:
                approval_id = ""
    title = str(row.get("title") or "")
    member_id = str(row.get("member_id") or "")
    if choice == "decline":
        _set_status(db, held_id, status="declined", actor_id=actor_id)
        if approval_id:
            finish(db, approval_id, actor_id=actor_id, decision="not_now")
        _close_held_siblings(db, held_id=held_id, actor_id=actor_id)
        _notify_decline(db, settings, member_id=member_id, title=title)
        return {"ok": True, "decision": "decline", "title": title}

    payload = {
        "media_type": str(row.get("media_type") or "movie"),
        "tmdb_id": int(row["tmdb_id"]),
        "tvdb_id": row.get("tvdb_id"),
        "title": title,
        "seerr_user_id": row.get("seerr_user_id"),
        "content_rating": str(row.get("content_rating") or ""),
    }
    result = _send_to_seerr(db, settings, payload)
    seerr_id = result.get("id")
    _set_status(
        db,
        held_id,
        status="sent",
        actor_id=actor_id,
        seerr_request_id=int(seerr_id) if seerr_id is not None else None,
    )
    if approval_id:
        finish(db, approval_id, actor_id=actor_id, decision="approve")
    _close_held_siblings(db, held_id=held_id, actor_id=actor_id, approved=True)
    return {"ok": True, "decision": "send", "title": title, "result": dict(result)}


def _payload_held_id(row: Mapping[str, Any]) -> str:
    raw = row.get("payload_json") if row is not None else "{}"
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        parsed = {}
    if not isinstance(parsed, dict):
        return ""
    return str(parsed.get("held_id") or "")


def _close_held_siblings(
    db: Any, *, held_id: str, actor_id: str, approved: bool = False
) -> None:
    now = time.time()
    status = "approved" if approved else "declined"

    def _write() -> None:
        with db.connect() as conn:
            from projectionist.library.db._shared import begin_immediate

            begin_immediate(conn)
            rows = conn.execute(
                """
                SELECT id, payload_json FROM approvals
                WHERE kind = ? AND status = 'pending'
                """,
                (KIND_HELD_REQUEST,),
            ).fetchall()
            for row in rows:
                if _payload_held_id(dict(row)) != held_id:
                    continue
                conn.execute(
                    """
                    UPDATE approvals
                    SET status = ?, acted_at = ?, acted_by = ?
                    WHERE id = ? AND status = 'pending'
                    """,
                    (status, now, actor_id, str(row["id"])),
                )

    try:
        db.run_write(_write, label="close_held_siblings")
    except Exception:  # noqa: BLE001
        return
