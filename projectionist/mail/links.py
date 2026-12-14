"""Absolute links back into the app for outbound mail (GRO-008).

Links are plain app URLs that need a normal sign-in. The one exception is the
unsubscribe link: its signed token can only turn one program off for one
person (see ``projectionist.mail.unsubscribe``), so replaying it does no harm.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Any, Optional

NOTIFICATION_SETTINGS_PATH = "/settings/notifications"
INBOX_PATH = "/inbox"


def app_base_url(settings: Any) -> str:
    """Public origin from ``household_domain`` (``https://`` unless a scheme is given), else ``""``."""
    domain = str(getattr(settings, "household_domain", "") or "").strip().rstrip("/")
    if not domain:
        return ""
    return domain if domain.startswith(("http://", "https://")) else f"https://{domain}"


@dataclass(frozen=True)
class MailFooter:
    text: str
    html: str
    list_unsubscribe: Optional[str]
    one_click: bool = False


def lifecycle_footer(
    settings: Any,
    *,
    manage_path: str = NOTIFICATION_SETTINGS_PATH,
    manage_label: str = "Settings → Notifications",
    noun: str = "emails",
    unsubscribe_url: Optional[str] = None,
) -> MailFooter:
    """Footer for recurring mail: a way back in and a way to stop these emails.

    With ``unsubscribe_url`` the stop link is the one-click unsubscribe for this
    person and program, and the mail carries RFC 8058 one-click headers.
    """
    base = app_base_url(settings)
    if not base:
        text = f"To stop these {noun}, turn them off in {manage_label}."
        return MailFooter(text=text, html=_paragraph(text), list_unsubscribe=None)
    inbox_url = f"{base}{INBOX_PATH}"
    one_click = bool(unsubscribe_url and str(unsubscribe_url).startswith(base))
    manage_url = str(unsubscribe_url) if one_click else f"{base}{manage_path}"
    text = f"See these in your inbox: {inbox_url}\nStop these {noun}: {manage_url}"
    markup = (
        '<p style="margin:1.5rem 0 0;font-size:0.9rem;color:#555">'
        f'<a href="{html.escape(inbox_url, quote=True)}">See these in your inbox</a>'
        " · "
        f'<a href="{html.escape(manage_url, quote=True)}">Stop these {html.escape(noun)}</a>'
        "</p>"
    )
    return MailFooter(text=text, html=markup, list_unsubscribe=manage_url, one_click=one_click)


def _paragraph(text: str) -> str:
    escaped = html.escape(text).replace("\n", "<br>\n")
    return f'<p style="margin:0 0 1rem;line-height:1.5">{escaped}</p>'


def text_to_html(text: str) -> str:
    """Escape plain text into paragraphs (blank line = new paragraph)."""
    blocks = [block for block in str(text or "").strip().split("\n\n") if block.strip()]
    return "".join(_paragraph(block) for block in blocks)


def front_door(settings: Any, path: str = "/") -> str:
    """An absolute link through the household's front door, or ``""`` when none is set."""
    base = app_base_url(settings)
    if not base:
        return ""
    cleaned = "/" + str(path or "/").lstrip("/")
    return f"{base}{cleaned}"


def kit_footer(
    settings: Any,
    *,
    why: str,
    unsubscribe_url: Optional[str] = None,
    security: bool = False,
    allow_unsubscribe: bool = True,
    settings_path: str = NOTIFICATION_SETTINGS_PATH,
    open_label: str = "Open Projectionist",
    open_path: str = "/",
    settings_label: str = "Email settings",
) -> "Any":
    """The kit footer: why you got it, then Open Projectionist · Email settings · Unsubscribe.

    Security emails and one-time invites (``allow_unsubscribe=False``) carry no
    settings or unsubscribe link; only ``security=True`` adds the security notice.
    """
    from projectionist.mail.kit.model import Footer

    base = app_base_url(settings)
    no_opt_out = bool(security or not allow_unsubscribe)
    links = []
    if base:
        links.append((open_label, front_door(settings, open_path)))
        if not no_opt_out and settings_label:
            links.append((settings_label, front_door(settings, settings_path)))
    one_click = bool(not no_opt_out and unsubscribe_url and base and str(unsubscribe_url).startswith(base))
    unsubscribe = ""
    if not no_opt_out:
        unsubscribe = str(unsubscribe_url) if one_click else (front_door(settings, settings_path) if base else "")
    why_text = why.strip()
    if not base and not no_opt_out:
        why_text = (why_text + " " if why_text else "") + "Turn these off in Settings → Notifications."
    return Footer(why=why_text, links=tuple(links), unsubscribe_url=unsubscribe, one_click=one_click, security=security)


def notification_footer(db: Any, settings: Any, *, user_id: str, kind: str, why: str) -> "Any":
    """A kit footer with this person's one-click unsubscribe for ``kind``."""
    try:
        from projectionist.mail.unsubscribe import unsubscribe_url

        url = unsubscribe_url(app_base_url(settings), db, user_id, kind)
    except Exception:  # noqa: BLE001
        url = None
    return kit_footer(settings, why=why, unsubscribe_url=url)
