"""Member notice when an owner turns Youth mode on for an existing account.

The notice describes the change only. It never includes memory contents.
"""

from __future__ import annotations

import logging
from typing import Any

from projectionist.youth.chat_route import CHAT_ROUTE_LOCAL, resolve_youth_chat_route
from projectionist.youth.memory_policy import youth_memory_enabled
from projectionist.youth.rating_gate import resolve_youth_max_rating

logger = logging.getLogger(__name__)

YOUTH_ON_TITLE = "Youth mode is on for your account"


def youth_on_notice_parts(settings: Any, *, owner_name: str) -> list:
    rating = resolve_youth_max_rating(settings)
    who = owner_name.strip() or "The household owner"
    parts = [
        f"{who} turned on Youth mode for your account.",
        f"You'll now see titles rated {rating} or lower, and titles without a rating are hidden.",
        "What the curator remembered about you before this change stays private. "
        "Youth mode doesn't show it to anyone.",
    ]
    if youth_memory_enabled(settings):
        parts.append(
            "From now on the curator may remember things from your chats, and the "
            "household owner can read those new notes."
        )
    else:
        parts.append("Curator memory is off for Youth accounts here, so nothing new is remembered.")
    route = resolve_youth_chat_route(settings)
    if route.settings is not None and route.route == CHAT_ROUTE_LOCAL:
        parts.append("Chat uses a model that runs at home, not a cloud service.")
    else:
        parts.append("Chat with the curator is off for Youth accounts, so nothing is sent to an AI model.")
    parts.append("If this looks wrong, talk to the person who runs this server.")
    return parts


def youth_on_notice_body(settings: Any, *, owner_name: str) -> str:
    return " ".join(youth_on_notice_parts(settings, owner_name=owner_name))


def notify_youth_mode_on(db: Any, settings: Any, *, target_id: str, actor_id: str) -> bool:
    """Deliver the inbox notice (and email/Apprise if the member opted in). Never raises."""
    from projectionist.notifications.service import deliver_notification

    try:
        owner = db.get_user(actor_id)
        owner_name = ""
        if owner is not None:
            keys = set(owner.keys()) if hasattr(owner, "keys") else set()
            if "preferred_name" in keys and owner["preferred_name"]:
                owner_name = str(owner["preferred_name"])
            else:
                owner_name = str(owner["display_name"] or "")
        result = deliver_notification(
            db,
            settings,
            user_id=target_id,
            kind="account",
            title=YOUTH_ON_TITLE,
            body=youth_on_notice_body(settings, owner_name=owner_name),
            payload={"event": "youth_mode_on", "path": "/settings/profile"},
            from_user_id=actor_id,
            force_inbox=True,
            render=lambda: _youth_email(db, settings, target_id=target_id, owner_name=owner_name),
        )
    except Exception:  # noqa: BLE001
        logger.warning("Youth mode notice could not be delivered", exc_info=True)
        return False
    return bool(result.get("notification"))


def _youth_email(db: Any, settings: Any, *, target_id: str, owner_name: str) -> Any:
    from projectionist.mail.kit.build import notice_email, user_for
    from projectionist.mail.links import front_door

    parts = youth_on_notice_parts(settings, owner_name=owner_name)
    return notice_email(
        db,
        settings,
        user_for(db, target_id),
        kind="account",
        subject=YOUTH_ON_TITLE,
        eyebrow="Your account",
        headline=YOUTH_ON_TITLE,
        sentence=parts[0],
        body_lines=parts[1:],
        button_label="See your profile",
        button_url=front_door(settings, "/settings/profile"),
        why="This is a change to your own account.",
    )
