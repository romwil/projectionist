"""One place that raises household events and fans them out.

Kinds: approval_needed, something_ready, security_notice, owner_alert.
Channels: inbox, email, Apprise, Web Push. Payloads that leave the server
for Web Push stay content-free.
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path
from typing import Any, Optional

from projectionist.notifications.web_push import PUSH_COPY, payload_for, send_web_push

logger = logging.getLogger(__name__)

EVENT_KINDS = ("approval_needed", "something_ready", "security_notice", "owner_alert")

DELIVERY_TO_EVENT = {
    "arrival": "something_ready",
    "new-episode": "something_ready",
    "year-in-review": "something_ready",
    "account": "security_notice",
    "owner-alert": "owner_alert",
    "approval": "approval_needed",
}

EVENT_HREF = {
    "approval_needed": "/settings/room-approvals",
    "something_ready": "/inbox",
    "security_notice": "/settings/apple-tv",
    "owner_alert": "/admin",
}


def event_for_delivery(kind: str, *, security: bool = False) -> Optional[str]:
    if security:
        return "security_notice"
    return DELIVERY_TO_EVENT.get(str(kind or "").strip().lower())


def raise_event(
    db: Any,
    settings: Any,
    *,
    user_id: str,
    event: str,
    opaque_id: str = "",
    href: str = "",
    inbox_kind: str = "",
    title: str = "",
    body: str = "",
    payload: Optional[dict[str, Any]] = None,
    security: bool = False,
    force_inbox: bool = False,
) -> dict[str, Any]:
    """Fan one event out to the member's chosen channels."""
    from projectionist.notifications.service import deliver_notification

    cleaned = str(event or "").strip()
    if cleaned not in EVENT_KINDS:
        raise ValueError(cleaned)
    kind = inbox_kind or (
        "account"
        if cleaned == "security_notice"
        else "arrival"
        if cleaned == "something_ready"
        else "owner-alert"
        if cleaned == "owner_alert"
        else "approval"
    )
    # Owner alerts stay off the inbox: the red row is already on Home.
    if cleaned == "owner_alert":
        result = {"notification": None, "emailed": False, "apprised": False, "pushed": False}
    else:
        result = deliver_notification(
            db,
            settings,
            user_id=user_id,
            kind=kind,
            title=title or PUSH_COPY[cleaned],
            body=body,
            payload=payload,
            security=security or cleaned == "security_notice",
            force_inbox=force_inbox or cleaned == "approval_needed",
            related_id=opaque_id or None,
            allow_email=cleaned != "approval_needed",
            allow_apprise=cleaned != "approval_needed",
            skip_web_push=True,
        )
    result["pushed"] = fan_out_web_push(
        db,
        settings,
        user_id=user_id,
        event=cleaned,
        opaque_id=opaque_id or str(uuid.uuid4()),
        href=href or EVENT_HREF[cleaned],
        security=security or cleaned == "security_notice",
        delivery_kind=kind,
    )
    return result


def fan_out_web_push(
    db: Any,
    settings: Any,
    *,
    user_id: str,
    event: str,
    opaque_id: str,
    href: str,
    security: bool = False,
    delivery_kind: str = "",
) -> bool:
    """Send a content-free Web Push when this member asked for Push."""
    from projectionist.notifications.prefs import get_notification_prefs
    from projectionist.notifications.push_subscriptions import (
        drop_endpoint,
        list_subscriptions,
        mark_missed,
        mark_ok,
    )
    from projectionist.notifications.service import _user_dict, user_wants_channel

    cleaned = str(event or "").strip()
    if cleaned not in EVENT_KINDS:
        return False
    user = _user_dict(db, user_id)
    if user is None:
        return False
    prefs = get_notification_prefs(db, user_id)
    kind = delivery_kind or "account"
    if security:
        channel = str(getattr(getattr(settings, "apprise", None), "security_notices_channel", "") or "")
        if not channel:
            channel = "both" if getattr(getattr(settings, "apprise", None), "security_notices", False) else "email"
        if channel == "email":
            return False
        wants = True
    elif kind == "owner-alert":
        wants = True
    else:
        wants = user_wants_channel(
            user,
            kind=kind,
            channel="push",
            prefs=prefs,
            security=False,
        )
    if not wants:
        return False
    subscriptions = list_subscriptions(db, user_id)
    if not subscriptions:
        mark_missed(db, user_id)
        return False
    body = payload_for(cleaned, opaque_id, href)
    sent = False
    for sub in subscriptions:
        status = send_web_push(sub, body, root=Path(os.environ.get("DATA_DIR", "/config")))
        if status in {404, 410}:
            drop_endpoint(db, sub["endpoint"])
            continue
        if 200 <= status < 300:
            mark_ok(db, sub["endpoint"])
            sent = True
        elif status:
            logger.warning("Web Push returned %s", status)
    if not sent:
        mark_missed(db, user_id)
    return sent
