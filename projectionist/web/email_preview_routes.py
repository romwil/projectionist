"""Previews and test sends for the email kit (design/specs/email.md).

- Settings → Notifications: a member sees this week's letter as it would
  arrive, and can send it to themselves.
- Admin → Letters: the owner sees each of the five layouts with sample data, and
  can send any of them to themselves.

Previews show posters as ``data:`` URLs (browser only). The real send attaches
them inline. Nothing here is delivered to anyone but the signed-in person.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from projectionist.web.auth import require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["email-preview"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("email preview routes not registered")
    return _db_factory()


def _settings():
    if _settings_factory is None:
        raise RuntimeError("email preview routes not registered")
    return _settings_factory()


class SendTestPayload(BaseModel):
    layout: str = ""
    to_email: Optional[str] = None


def _user_row(user: Any) -> Dict[str, Any]:
    db = _db()
    row = db.get_user(user.id)
    return dict(db._row_to_user(row)) if row is not None else user.to_dict()


def _recipient(member: Dict[str, Any], explicit: Optional[str] = None) -> str:
    from projectionist.notifications.service import resolve_notification_email

    to_email = str(explicit or "").strip() or resolve_notification_email(member) or ""
    if not to_email or "@" not in to_email:
        raise HTTPException(status_code=400, detail="Set a notification email on your account first.")
    return to_email


def _member_letter(member: Dict[str, Any], *, fetch_posters: bool):
    from projectionist.mail.kit.build import member_letter_email
    from projectionist.notifications.newsletters import build_member_newsletter

    db = _db()
    settings = _settings()
    content = build_member_newsletter(db, settings, user=member)
    return member_letter_email(
        db,
        settings,
        member,
        linked=content.get("linked") or [],
        new_titles=content.get("new_titles") or [],
        new_count=int(content.get("new_count") or 0),
        fetch_posters=fetch_posters,
    )


def _send(email: Any, to_email: str) -> Dict[str, Any]:
    from projectionist.mail import MailSendError, mail_configured, send_mail

    settings = _settings()
    if not mail_configured(settings):
        raise HTTPException(
            status_code=400,
            detail="Email isn't set up on this server yet. The owner can turn it on under Admin → Letters & alerts → Email & push.",
        )
    try:
        result = send_mail(settings, to_email=to_email, rendered=email)
    except MailSendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, "provider": result.provider, "to_email": to_email}


@router.get("/api/me/email/letter-preview")
@router.get("/api/me/weekly-letter/preview")
def member_letter_preview(user=Depends(require_role("member"))) -> Dict[str, Any]:
    """This week's letter for the signed-in member, as it would arrive."""
    from projectionist.mail.kit.samples import preview_payload

    member = _user_row(user)
    email = _member_letter(member, fetch_posters=True)
    if email is None:
        return {"empty": True, "message": "Nothing to put in this week's letter yet."}
    return {"empty": False, **preview_payload(email)}


@router.post("/api/me/email/letter-test")
def member_letter_test(user=Depends(require_role("member"))) -> Dict[str, Any]:
    """Send this week's letter to the signed-in member only."""
    member = _user_row(user)
    to_email = _recipient(member)
    email = _member_letter(member, fetch_posters=True)
    if email is None:
        raise HTTPException(status_code=409, detail="Nothing to put in this week's letter yet.")
    return _send(email, to_email)


@router.get("/api/admin/mail/previews")
def admin_mail_previews(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Each layout rendered with sample data."""
    del user
    from projectionist.mail.kit.samples import LAYOUT_LABELS, LAYOUTS, preview_payload, sample_email

    return {
        "layouts": [
            {"layout": name, "label": LAYOUT_LABELS[name], **preview_payload(sample_email(name))}
            for name in LAYOUTS
        ]
    }


@router.post("/api/admin/mail/previews/send-test")
def admin_mail_preview_send_test(
    payload: SendTestPayload, user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    """Send one sample layout to the owner (or an address they give)."""
    from projectionist.mail.kit.samples import LAYOUTS, sample_email

    if payload.layout not in LAYOUTS:
        raise HTTPException(status_code=400, detail=f"Unknown layout. Choose one of: {', '.join(LAYOUTS)}.")
    member = _user_row(user)
    to_email = _recipient(member, payload.to_email)
    return _send(sample_email(payload.layout), to_email)


def register_email_preview_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Callable[[], Any],
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
