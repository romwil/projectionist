"""Notification fan-out: inbox rows + optional email / Apprise."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence

from projectionist import authz
from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.db._notifications import NOTIFICATION_KINDS
from projectionist.mail import MailSendError, mail_configured, send_mail
from projectionist.mail.links import app_base_url, front_door, kit_footer
from projectionist.mail.kit.layouts import plain_message
from projectionist.mail.kit.model import RenderedEmail
from projectionist.mail.unsubscribe import unsubscribe_url
from projectionist.notifications.apprise_transport import (
    AppriseSendError,
    apprise_install_configured,
    resolve_apprise_targets,
    send_apprise,
)

logger = logging.getLogger(__name__)


def _user_dict(db: Database, user_id: str) -> Optional[Dict[str, Any]]:
    row = db.get_user(user_id)
    if row is None:
        return None
    return db._row_to_user(row)


def resolve_notification_email(user: Dict[str, Any]) -> Optional[str]:
    """Prefer dedicated notification email, then account email."""
    for key in ("notification_email", "email"):
        value = str(user.get(key) or "").strip()
        if value and "@" in value:
            return value
    return None


def user_wants_channel(
    user: Dict[str, Any],
    *,
    kind: str,
    channel: str,
    prefs: Optional[Dict[str, Dict[str, bool]]] = None,
    security: bool = False,
) -> bool:
    from projectionist.notifications.prefs import DELIVERY_KIND_TO_PREF_KIND

    cleaned_kind = str(kind or "").strip().lower()
    cleaned_channel = str(channel or "").strip().lower()
    if cleaned_kind not in NOTIFICATION_KINDS:
        return False

    pref_kind = "security" if security else DELIVERY_KIND_TO_PREF_KIND.get(cleaned_kind)
    if prefs and pref_kind and pref_kind in prefs:
        entry = prefs[pref_kind]
        if pref_kind == "security" and cleaned_channel in ("inbox", "email"):
            return True
        if cleaned_channel == "inbox":
            return bool(entry.get("app"))
        if cleaned_channel == "email":
            if cleaned_kind in set(user.get("email_muted_kinds") or ()):
                return False
            return bool(entry.get("email"))
        if cleaned_channel in ("apprise", "push"):
            return bool(entry.get("push"))
        return False

    # Enthusiast nudges are opt-in even when inbox/email channels are otherwise on.
    if cleaned_kind == "nudge" and not user.get("nudge_opt_in"):
        return False
    if cleaned_kind == "year-in-review":
        # Adults find it in the Inbox without asking; Youth, and email or push for anyone, opt in.
        # The opt-in is the email choice itself: no other switch in Settings covers this email.
        opted_in = bool(user.get("year_in_review_opt_in"))
        if cleaned_channel == "inbox":
            return user.get("notify_channel_inbox") is not False and (opted_in or not user.get("is_youth"))
        if cleaned_channel == "email":
            return opted_in and cleaned_kind not in set(user.get("email_muted_kinds") or ())
        if not opted_in:
            return False
    if cleaned_channel == "inbox":
        if user.get("notify_channel_inbox") is False:
            return False
        return True
    if cleaned_channel == "email":
        if not user.get("notify_channel_email"):
            return False
        if cleaned_kind in set(user.get("email_muted_kinds") or ()):
            return False
        # Digests / newsletters also require newsletter opt-in.
        if cleaned_kind == "digest" and not user.get("newsletter_opt_in"):
            return False
        return True
    if cleaned_channel == "apprise":
        if not user.get("notify_channel_apprise"):
            return False
        if cleaned_kind == "digest" and not user.get("newsletter_opt_in"):
            return False
        return True
    if cleaned_channel == "push":
        from projectionist.notifications.prefs import DEFAULT_NOTIFICATION_PREFS

        pref_kind = "security" if security else DELIVERY_KIND_TO_PREF_KIND.get(cleaned_kind)
        if not pref_kind:
            return False
        entry = DEFAULT_NOTIFICATION_PREFS.get(pref_kind) or {}
        return bool(entry.get("push"))
    return False


def deliver_notification(
    db: Database,
    settings: Settings,
    *,
    user_id: str,
    kind: str,
    title: str,
    body: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    media_type: Optional[str] = None,
    tmdb_id: Optional[int] = None,
    tvdb_id: Optional[int] = None,
    rating_key: Optional[str] = None,
    year: Optional[int] = None,
    poster_url: Optional[str] = None,
    from_user_id: Optional[str] = None,
    related_id: Optional[str] = None,
    email_subject: Optional[str] = None,
    outbound_body: Optional[str] = None,
    rendered: Optional[RenderedEmail] = None,
    render: Optional[Callable[[], Optional[RenderedEmail]]] = None,
    security: bool = False,
    force_email: bool = False,
    force_apprise: bool = False,
    force_inbox: bool = False,
    allow_email: bool = True,
    allow_apprise: bool = True,
    skip_web_push: bool = False,
) -> Dict[str, Any]:
    """Create an inbox notification and optionally email / Apprise the member.

    ``allow_email`` / ``allow_apprise`` False keep that channel off whatever the
    member's settings say (the sender chose not to use it).

    With ``rendered`` (a kit email) the email is that email, and Apprise uses its
    title, lines and front-door link. ``render`` builds that email lazily, only
    when the member is actually emailed or pushed (posters are not fetched for
    an inbox-only delivery). Without either, ``outbound_body`` (else
    ``body``) goes out in the kit's plain message layout with a footer that
    links back in and lets the reader stop these messages. In-app inbox items
    are the same either way.
    """
    user = _user_dict(db, user_id)
    if user is None:
        raise ValueError(f"User not found: {user_id}")

    from projectionist.notifications.prefs import get_saved_notification_prefs

    saved_prefs = get_saved_notification_prefs(db, user_id)
    is_security = bool(security or (rendered is not None and rendered.security))

    result: Dict[str, Any] = {
        "notification": None,
        "emailed": False,
        "email_error": None,
        "apprised": False,
        "apprise_error": None,
        "pushed": False,
    }
    if force_inbox or user_wants_channel(
        user, kind=kind, channel="inbox", prefs=saved_prefs, security=is_security
    ):
        result["notification"] = db.create_notification(
            notification_id=str(uuid.uuid4()),
            user_id=user_id,
            kind=kind,
            title=title,
            body=body,
            payload=payload,
            media_type=media_type,
            tmdb_id=tmdb_id,
            tvdb_id=tvdb_id,
            rating_key=rating_key,
            year=year,
            poster_url=poster_url,
            from_user_id=from_user_id,
            related_id=related_id,
        )

    message = str(outbound_body or body or title).strip()

    built: Dict[str, Optional[RenderedEmail]] = {}

    def kit_email() -> Optional[RenderedEmail]:
        if rendered is not None:
            return rendered
        if render is None:
            return None
        if "email" not in built:
            try:
                built["email"] = render()
            except Exception:  # noqa: BLE001
                logger.warning("Kit email could not be built for %s; sending the plain message", kind, exc_info=True)
                built["email"] = None
        return built["email"]

    security_channel = "email"
    if is_security:
        security_channel = str(getattr(settings.apprise, "security_notices_channel", "") or "")
        if security_channel not in {"email", "push", "both"}:
            security_channel = (
                "both" if bool(getattr(settings.apprise, "security_notices", False)) else "email"
            )
    should_email = allow_email and (
        force_email
        or user_wants_channel(
            user, kind=kind, channel="email", prefs=saved_prefs, security=is_security
        )
    )
    if is_security and security_channel == "push" and not force_email:
        should_email = False
    if should_email and mail_configured(settings):
        to_email = resolve_notification_email(user)
        if to_email:
            email = kit_email()
            if email is None:
                if is_security:
                    footer = kit_footer(
                        settings,
                        why="Security notices can't be turned off.",
                        security=True,
                    )
                    email = plain_message(
                        subject=email_subject or title,
                        text=message,
                        links=footer.links,
                        why=footer.why,
                        security=True,
                    )
                else:
                    try:
                        one_click_url = unsubscribe_url(app_base_url(settings), db, user_id, kind)
                    except Exception:  # noqa: BLE001
                        logger.warning("One-click unsubscribe link unavailable; using the settings link", exc_info=True)
                        one_click_url = None
                    footer = kit_footer(settings, why="Sent by your household's Projectionist.", unsubscribe_url=one_click_url)
                    email = plain_message(
                        subject=email_subject or title,
                        text=message,
                        links=footer.links,
                        why=footer.why,
                        unsubscribe_url=footer.unsubscribe_url,
                        one_click=footer.one_click,
                    )
            try:
                send_mail(settings, to_email=to_email, rendered=email)
                result["emailed"] = True
            except MailSendError as exc:
                logger.warning("Notification email failed for %s: %s", user_id, exc)
                result["email_error"] = str(exc)

    should_apprise = allow_apprise and (
        force_apprise
        or user_wants_channel(
            user, kind=kind, channel="apprise", prefs=saved_prefs, security=is_security
        )
    )
    rendered_for_push: Optional[RenderedEmail] = None
    if should_apprise:
        rendered_for_push = kit_email()
        push_is_security = bool(is_security or (rendered_for_push is not None and rendered_for_push.security))
        if push_is_security and security_channel == "email":
            # Security notices go by email only unless the owner chose Push or Both.
            should_apprise = False
    if should_apprise:
        user_urls = str(user.get("apprise_urls") or "").strip()
        if not authz.acts_as_owner(settings, user.get("role")):
            # Raw Apprise URLs make the server connect anywhere; members never pick them (SEC-007).
            user_urls = ""
        include_install = apprise_install_configured(settings)
        targets = resolve_apprise_targets(
            settings,
            user_urls=user_urls,
            include_install=include_install,
        )
        install_config = ""
        if include_install:
            install_config = str(getattr(settings.apprise, "config", "") or "").strip()
        if targets or install_config:
            push_title, push_body, attachments = apprise_message(
                settings, rendered=rendered_for_push, title=email_subject or title, message=message
            )
            try:
                send_apprise(
                    settings,
                    title=push_title,
                    body=push_body,
                    urls=targets,
                    config_body=install_config or None,
                    attachments=attachments,
                )
                result["apprised"] = True
            except AppriseSendError as exc:
                logger.warning("Notification Apprise failed for %s: %s", user_id, exc)
                result["apprise_error"] = str(exc)
    if not skip_web_push:
        from projectionist.notifications.events import event_for_delivery, fan_out_web_push, EVENT_HREF

        event = event_for_delivery(kind, security=is_security)
        if event:
            result["pushed"] = fan_out_web_push(
                db,
                settings,
                user_id=user_id,
                event=event,
                opaque_id=str(related_id or (result.get("notification") or {}).get("id") or ""),
                href=EVENT_HREF[event],
                security=is_security,
                delivery_kind=kind,
            )
    return result


def apprise_message(
    settings: Settings,
    *,
    rendered: Optional[RenderedEmail],
    title: str,
    message: str,
) -> tuple[str, str, list[tuple[bytes, str]]]:
    """Apprise title, body (at most three short lines, then the front-door link) and poster.

    The only link is the household's front door.
    """
    if rendered is not None and rendered.push_title:
        lines = [line.strip() for line in rendered.push_lines if line and line.strip()][:3]
        link = rendered.push_link if rendered.push_link.startswith(app_base_url(settings) or "\0") else ""
        link = link or front_door(settings, "/inbox")
        body = "\n".join(lines + ([link] if link else []))
        attachments = [(image.data, image.content_type) for image in rendered.images if image.cid.startswith("poster-")][:1]
        return rendered.push_title, body, attachments
    lines = [line.strip() for line in message.splitlines() if line.strip()][:3]
    link = front_door(settings, "/inbox")
    return f"Projectionist: {title}", "\n".join(lines + ([link] if link else [])), []


def fan_out_notifications(
    db: Database,
    settings: Settings,
    *,
    user_ids: Sequence[str],
    kind: str,
    title: str,
    body: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    email_subject: Optional[str] = None,
    **media_fields: Any,
) -> List[Dict[str, Any]]:
    delivered: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for raw_id in user_ids:
        uid = str(raw_id or "").strip()
        if not uid or uid in seen:
            continue
        seen.add(uid)
        try:
            delivered.append(
                deliver_notification(
                    db,
                    settings,
                    user_id=uid,
                    kind=kind,
                    title=title,
                    body=body,
                    payload=payload,
                    email_subject=email_subject,
                    **media_fields,
                )
            )
        except Exception:  # noqa: BLE001
            logger.exception("Failed to deliver %s notification to %s", kind, uid)
    return delivered


def notification_channel_offerings(settings: Settings) -> List[Dict[str, Any]]:
    """Describe channels for Settings → Notifications (self-serve vs owner-required)."""
    from projectionist.notifications.apprise_transport import apprise_available

    mail_ok = mail_configured(settings)
    install_apprise = apprise_install_configured(settings)
    return [
        {
            "id": "inbox",
            "label": "In-app inbox",
            "requires_owner": False,
            "available": True,
            "help": "Always available inside Projectionist.",
        },
        {
            "id": "email",
            "label": "Email alerts",
            "requires_owner": True,
            "available": mail_ok,
            "help": "Requires the owner to configure Admin → Letters & alerts → Email & push (SMTP or Resend).",
        },
        {
            "id": "apprise",
            "label": "Apprise (Discord, Telegram, push, …)",
            "requires_owner": False,
            "available": apprise_available(),
            "owner_configured": install_apprise,
            "help": (
                "Members receive the household destinations the owner sets up under Admin → Letters & alerts → Email & push. "
                "Only the owner can add Apprise URLs."
            ),
        },
    ]
