"""Send email via SMTP or Resend using owner mail settings."""

from __future__ import annotations

import base64
import html as html_lib
import logging
import re
import smtplib
import ssl
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from email.message import EmailMessage
from typing import TYPE_CHECKING, Any, List, Optional, Tuple

import httpx

from projectionist.config_store import MailSettings, Settings
from projectionist.connectors.outbound_guard import (
    OutboundBlocked,
    check_public_destination,
    public_only_outbound,
)

if TYPE_CHECKING:
    from projectionist.mail.kit.model import InlineImage, RenderedEmail

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"
ONE_CLICK_POST = "List-Unsubscribe=One-Click"


class MailSendError(RuntimeError):
    """Raised when a mail send fails after configuration was present."""


@dataclass(frozen=True)
class MailSendResult:
    ok: bool
    provider: str
    message_id: str = ""
    detail: str = ""


def mail_configured(settings: Settings | MailSettings) -> bool:
    """Return True when outbound mail can be attempted."""
    mail = settings if isinstance(settings, MailSettings) else getattr(settings, "mail", MailSettings())
    if not mail.enabled:
        return False
    provider = str(mail.provider or "off").strip().lower()
    if provider == "smtp":
        return bool(str(mail.smtp_host or "").strip() and str(mail.from_email or "").strip())
    if provider == "resend":
        return bool(str(mail.resend_api_key or "").strip() and str(mail.from_email or "").strip())
    return False


def _from_header(mail: MailSettings) -> str:
    email = str(mail.from_email or "").strip()
    name = str(mail.from_name or "").strip()
    if name and email:
        return f"{name} <{email}>"
    return email


def _apply_subject_prefix(mail: MailSettings, subject: str) -> str:
    cleaned = str(subject or "").strip() or "Projectionist"
    prefix = str(mail.subject_prefix or "").strip()
    if not prefix:
        return cleaned
    if cleaned.lower().startswith(prefix.lower()):
        return cleaned
    return f"{prefix} {cleaned}".strip()


LOGO_CID = "logo@projectionist"
LOGO_MAX_BYTES = 60 * 1024
LOGO_CACHE_TTL_SECONDS = 3600.0
LOGO_CACHE_MAX = 32
_logo_cache: "OrderedDict[str, Tuple[float, Tuple[bytes, str]]]" = OrderedDict()
_logo_lock = threading.Lock()


def clear_logo_cache() -> None:
    with _logo_lock:
        _logo_cache.clear()


def _guard_logo_request(request: httpx.Request) -> None:
    url_str = str(request.url)
    if not url_str.startswith(("http://", "https://")):
        raise OutboundBlocked("Logo URL must use http or https")
    check_public_destination(url_str)


def _fetch_logo(url: str) -> Optional[Tuple[bytes, str]]:
    """The owner's ``mail.logo_url``, fetched over public destinations and attached inline."""
    cleaned = str(url or "").strip()
    if not cleaned.startswith(("http://", "https://")):
        return None
    now = time.monotonic()
    with _logo_lock:
        cached = _logo_cache.get(cleaned)
        if cached is not None:
            expires_at, value = cached
            if now < expires_at:
                _logo_cache.move_to_end(cleaned)
                return value
            _logo_cache.pop(cleaned, None)
    found: Optional[Tuple[bytes, str]] = None
    try:
        check_public_destination(cleaned)
        with public_only_outbound():
            with httpx.Client(
                timeout=10.0,
                follow_redirects=True,
                max_redirects=5,
                event_hooks={"request": [_guard_logo_request]},
            ) as client:
                response = client.get(cleaned)
        media = str(response.headers.get("content-type") or "").split(";", 1)[0].strip()
        if response.status_code < 400 and media.startswith("image/") and len(response.content) <= LOGO_MAX_BYTES:
            found = (response.content, media)
    except OutboundBlocked:
        logger.warning("Blocked non-public mail logo destination; using the drawn mark")
    except Exception:  # noqa: BLE001
        logger.info("Mail logo could not be fetched; using the drawn mark", exc_info=True)
    if found is not None:
        with _logo_lock:
            _logo_cache[cleaned] = (time.monotonic() + LOGO_CACHE_TTL_SECONDS, found)
            _logo_cache.move_to_end(cleaned)
            while len(_logo_cache) > LOGO_CACHE_MAX:
                _logo_cache.popitem(last=False)
    return found


def _brand_rendered(mail: MailSettings, rendered: "RenderedEmail") -> Tuple[str, str, List["InlineImage"]]:
    """Apply the owner's logo and footer line to a kit email."""
    from projectionist.mail.kit.model import InlineImage

    html = rendered.html
    text = rendered.text
    images = list(rendered.images)
    logo = _fetch_logo(str(mail.logo_url or ""))
    if logo is not None and "<!--pj-mark-->" in html:
        data, media = logo
        html = re.sub(
            r"<!--pj-mark-->.*?<!--/pj-mark-->",
            f'<img src="cid:{LOGO_CID}" alt="" height="28" style="height:28px;max-width:200px;border:0;vertical-align:middle">',
            html,
            count=1,
            flags=re.S,
        )
        images.append(InlineImage(cid=LOGO_CID, data=data, content_type=media, filename="logo", priority=9))
        # The owner's logo replaces the brand header picture: don't attach a picture nothing shows.
        images = [image for image in images if f"cid:{image.cid}" in html]
    footer_text = str(mail.footer_text or "").strip()
    if footer_text:
        escaped = html_lib.escape(footer_text).replace("\n", "<br>")
        html = html.replace("<!--pj-footer-extra-->", f"<br>{escaped}", 1)
        text = f"{text.rstrip()}\n{footer_text}\n"
    return html, text, images


def _list_unsubscribe_header(url: Optional[str]) -> str:
    cleaned = str(url or "").strip()
    if not cleaned.startswith(("http://", "https://")) or any(ch in cleaned for ch in "<>\r\n"):
        return ""
    return f"<{cleaned}>"


def _send_smtp(
    mail: MailSettings,
    *,
    to_email: str,
    subject: str,
    text: str,
    html: str,
    list_unsubscribe: str = "",
    one_click: bool = False,
    images: Optional[List["InlineImage"]] = None,
) -> MailSendResult:
    host = str(mail.smtp_host or "").strip()
    port = int(mail.smtp_port or 587)
    username = str(mail.smtp_username or "").strip()
    password = str(mail.smtp_password or "")
    use_tls = bool(mail.smtp_use_tls)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = _from_header(mail)
    msg["To"] = to_email
    if list_unsubscribe:
        msg["List-Unsubscribe"] = list_unsubscribe
        if one_click:
            msg["List-Unsubscribe-Post"] = ONE_CLICK_POST
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    if images:
        # multipart/alternative > [text/plain, multipart/related > [text/html, images]]
        html_part = msg.get_payload()[1]
        for image in images:
            maintype, _, subtype = (image.content_type or "image/jpeg").partition("/")
            html_part.add_related(
                image.data,
                maintype=maintype or "image",
                subtype=subtype or "jpeg",
                cid=f"<{image.cid}>",
                filename=image.filename or None,
                disposition="inline",
            )

    try:
        if use_tls:
            context = ssl.create_default_context()
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
    except Exception as exc:  # noqa: BLE001
        raise MailSendError(f"SMTP send failed: {exc}") from exc
    return MailSendResult(ok=True, provider="smtp", detail="sent")


def _send_resend(
    mail: MailSettings,
    *,
    to_email: str,
    subject: str,
    text: str,
    html: str,
    list_unsubscribe: str = "",
    one_click: bool = False,
    images: Optional[List["InlineImage"]] = None,
) -> MailSendResult:
    api_key = str(mail.resend_api_key or "").strip()
    payload: dict[str, Any] = {
        "from": _from_header(mail),
        "to": [to_email],
        "subject": subject,
        "text": text,
        "html": html,
    }
    if list_unsubscribe:
        payload["headers"] = {"List-Unsubscribe": list_unsubscribe}
        if one_click:
            payload["headers"]["List-Unsubscribe-Post"] = ONE_CLICK_POST
    if images:
        payload["attachments"] = [
            {
                "content": base64.b64encode(image.data).decode("ascii"),
                "filename": image.filename or image.cid.split("@", 1)[0],
                "content_type": image.content_type,
                "content_id": image.cid,
            }
            for image in images
        ]
    try:
        with httpx.Client(timeout=30.0) as client:
            response = client.post(
                RESEND_API_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
    except Exception as exc:  # noqa: BLE001
        raise MailSendError(f"Resend request failed: {exc}") from exc
    if response.status_code >= 400:
        detail = response.text[:400]
        raise MailSendError(f"Resend API error {response.status_code}: {detail}")
    message_id = ""
    try:
        data = response.json()
        if isinstance(data, dict):
            message_id = str(data.get("id") or "")
    except Exception:  # noqa: BLE001
        message_id = ""
    return MailSendResult(ok=True, provider="resend", message_id=message_id, detail="sent")


def send_mail(
    settings: Settings | MailSettings,
    *,
    to_email: str,
    subject: str = "",
    body_text: str = "",
    body_html: Optional[str] = None,
    list_unsubscribe: Optional[str] = None,
    one_click: bool = False,
    rendered: Optional["RenderedEmail"] = None,
) -> MailSendResult:
    """Send one email using the configured provider.

    Pass ``rendered`` (a kit email: HTML, plain text and inline images). Without
    it, ``body_text`` is wrapped in the kit's plain message layout; ``body_html``
    is ignored (every email uses the kit).

    ``list_unsubscribe`` is an http(s) URL where the reader turns the mail off,
    sent as ``List-Unsubscribe``. ``one_click`` adds ``List-Unsubscribe-Post``
    (RFC 8058); only set it when the URL is the signed one-click endpoint, not a
    page that needs a sign-in. A kit email carries its own unsubscribe, and a
    security email never has one.

    Raises ``MailSendError`` when configuration is incomplete or the provider fails.
    """
    del body_html
    mail = settings if isinstance(settings, MailSettings) else getattr(settings, "mail", MailSettings())
    recipient = str(to_email or "").strip()
    if not recipient or "@" not in recipient:
        raise MailSendError("A valid recipient email is required")
    if not mail_configured(mail):
        raise MailSendError("Mail is not configured (enable SMTP or Resend in Admin → Letters & alerts → Email & push)")

    if rendered is None:
        from projectionist.mail.kit.layouts import plain_message

        rendered = plain_message(subject=subject, text=str(body_text or ""), unsubscribe_url=list_unsubscribe or "", one_click=one_click)
    provider = str(mail.provider or "off").strip().lower()
    final_subject = _apply_subject_prefix(mail, rendered.subject or subject)
    html, text, images = _brand_rendered(mail, rendered)
    text = text.strip() or final_subject
    if rendered.security:
        unsubscribe, one_click = "", False
    else:
        unsubscribe = _list_unsubscribe_header(rendered.list_unsubscribe or list_unsubscribe)
        one_click = bool((rendered.one_click or one_click) and unsubscribe)

    if provider == "smtp":
        return _send_smtp(
            mail, to_email=recipient, subject=final_subject, text=text, html=html, list_unsubscribe=unsubscribe,
            one_click=one_click, images=images,
        )
    if provider == "resend":
        return _send_resend(
            mail, to_email=recipient, subject=final_subject, text=text, html=html, list_unsubscribe=unsubscribe,
            one_click=one_click, images=images,
        )
    raise MailSendError(f"Unsupported mail provider: {provider}")
