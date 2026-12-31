"""Red Needs-attention rows sent to owners by email and Apprise (OPS-035).

Admin → Overview lists what needs a look; nobody sees it unless they open the page.
Each red (``high``) row kind is sent at most once a day, through the household's
mail settings and Apprise destinations, never to the inbox (the row is already in
Admin). Owner alerts has a switch per kind.

This runs inside Projectionist: when the server is down, nothing is sent. Watching
for a server that is down is up to the installer.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.config_store import Settings
from projectionist.mail import mail_configured
from projectionist.mail.kit.layouts import plain_message
from projectionist.mail.links import front_door, kit_footer
from projectionist.notifications.apprise_transport import apprise_install_configured

logger = logging.getLogger(__name__)

STATE_NAME = "owner-alerts-state.json"
NOTIFY_KIND = "owner-alert"
# The task runs hourly; a little slack keeps "once a day" from drifting an hour later each day.
RESEND_SECONDS = 23 * 3600
ALERT_KINDS: Dict[str, str] = {
    "backup": "Backups",
    "secrets": "Saved keys",
    "people": "People waiting to join",
    "recovery": "Owner sign-in",
}
SETTINGS_PATH = "/admin/letters/owner-alerts"


def _times(raw: Any) -> Dict[str, float]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float))}


def read_state(data_dir: Path) -> Dict[str, Any]:
    """``sent``: when each kind last reached anyone. ``delivered``: per kind, when each
    destination (``email:<owner id>``, ``push``) last got it."""
    try:
        raw = json.loads((Path(data_dir) / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    delivered = raw.get("delivered")
    return {
        "sent": _times(raw.get("sent")),
        "delivered": {str(k): _times(v) for k, v in delivered.items()} if isinstance(delivered, dict) else {},
    }


def _write_state(data_dir: Path, state: Mapping[str, Any]) -> None:
    path = Path(data_dir) / STATE_NAME
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def red_rows(items: Sequence[Mapping[str, Any]]) -> Dict[str, List[Mapping[str, Any]]]:
    """The ``high`` rows grouped by kind, for kinds that can be sent."""
    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    for item in items:
        kind = str(item.get("kind") or "")
        if item.get("severity") == "high" and kind in ALERT_KINDS:
            grouped.setdefault(kind, []).append(item)
    return grouped


def alert_owners(db: Any) -> List[Dict[str, Any]]:
    return [u for u in db.list_users_with_role("owner") if not u.get("disabled")]


def _email_owners(settings: Settings, owners: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    from projectionist.notifications.service import resolve_notification_email

    if not mail_configured(settings):
        return []
    return [o for o in owners if resolve_notification_email(dict(o))]


def channel_status(settings: Settings, owners: Sequence[Mapping[str, Any]]) -> Dict[str, bool]:
    """Whether an owner can be reached by email, and by Apprise (household or their own)."""
    targets, config_body = _push_targets(settings, owners)
    return {"email": bool(_email_owners(settings, owners)), "apprise": bool(targets or config_body)}


def channels_ready(settings: Settings, owners: Sequence[Mapping[str, Any]], db: Any = None) -> bool:
    """True when at least one owner can be reached by email, Apprise, or Web Push."""
    if any(channel_status(settings, owners).values()):
        return True
    if db is None:
        return False
    from projectionist.notifications.push_subscriptions import subscription_count

    return any(subscription_count(db, str(owner.get("id") or "")) > 0 for owner in owners)


def _message(settings: Settings, kind: str, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    first = rows[0]
    title = str(first.get("title") or ALERT_KINDS[kind])
    if len(rows) > 1:
        title = f"{title} (and {len(rows) - 1} more)"
    lines = [
        f"{str(row.get('title') or '').rstrip('.')}. {str(row.get('detail') or '')}".strip() for row in rows
    ]
    path = str(first.get("to") or "/admin/overview")
    link = front_door(settings, path)
    text = "\n\n".join(
        lines
        + [
            "Open Admin → Home to see what needs a look"
            + (f": {link}" if link else ".")
            + " This is sent at most once a day while it stays red."
        ]
    )
    footer = kit_footer(
        settings,
        why=f"You're an owner of this Projectionist. Turn off {ALERT_KINDS[kind]} alerts in Admin → Letters & alerts → Owner alerts.",
        allow_unsubscribe=False,
        settings_path=SETTINGS_PATH,
        settings_label="Alert settings",
        open_path="/admin/overview",
    )
    rendered = plain_message(
        subject=f"Needs attention: {title}",
        text=text,
        eyebrow_label="Needs attention",
        links=footer.links,
        why=footer.why,
    )
    rendered = replace(
        rendered,
        push_title=f"Projectionist needs attention: {title}",
        push_lines=lines[:3],
        push_link=link,
    )
    return {"title": title, "body": "\n".join(lines), "rendered": rendered}


def _push_targets(settings: Settings, owners: Sequence[Mapping[str, Any]]) -> tuple[List[str], str]:
    from projectionist.notifications.apprise_transport import resolve_apprise_targets

    include_install = apprise_install_configured(settings)
    targets = resolve_apprise_targets(
        settings,
        user_urls="\n".join(str(o.get("apprise_urls") or "") for o in owners),
        include_install=include_install,
    )
    config_body = str(settings.apprise.config or "").strip() if include_install else ""
    return targets, config_body


def _push_once(
    settings: Settings, owners: Sequence[Mapping[str, Any]], message: Mapping[str, Any]
) -> tuple[bool, str]:
    """One push to the household destinations and every owner's own, never one per owner."""
    from projectionist.notifications.apprise_transport import AppriseSendError, send_apprise
    from projectionist.notifications.service import apprise_message

    targets, config_body = _push_targets(settings, owners)
    if not targets and not config_body:
        return False, ""
    title, body, _ = apprise_message(
        settings, rendered=message["rendered"], title=message["title"], message=message["body"]
    )
    try:
        send_apprise(settings, title=title, body=body, urls=targets, config_body=config_body or None)
    except AppriseSendError as exc:
        logger.warning("Owner alert push failed: %s", exc)
        return False, str(exc)
    return True, ""


def send_owner_alerts(
    db: Any,
    settings: Settings,
    data_dir: Path,
    items: Sequence[Mapping[str, Any]],
    *,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Send each red kind to every destination that hasn't had it in the last day.

    A destination that failed is tried again on the next run; the ones that got it
    wait a day. Returns what happened.
    """
    from projectionist.notifications.service import deliver_notification

    now = time.time() if now is None else float(now)
    grouped = red_rows(items)
    result: Dict[str, Any] = {"status": "completed", "sent": [], "muted": [], "recent": [], "failed": []}
    if not grouped:
        return result
    owners = alert_owners(db)
    if not owners or not channels_ready(settings, owners, db):
        result["status"] = "no_channel"
        return result
    email_owners = _email_owners(settings, owners)
    can_push = channel_status(settings, owners)["apprise"]
    state = read_state(data_dir)
    changed = False
    for kind, rows in grouped.items():
        if not getattr(settings.owner_alerts, kind, True):
            result["muted"].append(kind)
            continue
        done = state["delivered"].setdefault(kind, {})
        mail_due = [o for o in email_owners if now - done.get(f"email:{o['id']}", 0.0) >= RESEND_SECONDS]
        push_due = can_push and now - done.get("push", 0.0) >= RESEND_SECONDS
        from projectionist.notifications.push_subscriptions import subscription_count

        web_ready = any(subscription_count(db, str(owner.get("id") or "")) > 0 for owner in owners)
        web_due = web_ready and now - done.get("webpush", 0.0) >= RESEND_SECONDS
        if not mail_due and not push_due and not web_due:
            result["recent"].append(kind)
            continue
        message = _message(settings, kind, rows)
        delivered: List[str] = []
        errors: List[str] = []
        for owner in mail_due:
            try:
                outcome = deliver_notification(
                    db,
                    settings,
                    user_id=str(owner["id"]),
                    kind=NOTIFY_KIND,
                    title=message["title"],
                    body=message["body"],
                    rendered=message["rendered"],
                    force_email=True,
                    allow_apprise=False,
                    skip_web_push=True,
                )
            except Exception as exc:  # noqa: BLE001 - one owner's failure never stops the rest
                logger.warning("Owner alert %s failed for %s", kind, owner.get("id"), exc_info=True)
                errors.append(str(exc))
                continue
            if outcome.get("emailed"):
                delivered.append(f"email:{owner['id']}")
            elif outcome.get("email_error"):
                errors.append(str(outcome["email_error"]))
        if push_due:
            pushed, push_error = _push_once(settings, owners, message)
            if pushed:
                delivered.append("push")
            elif push_error:
                errors.append(push_error)
        if web_due:
            from projectionist.notifications.events import EVENT_HREF, fan_out_web_push

            web_sent = False
            for owner in owners:
                if fan_out_web_push(
                    db,
                    settings,
                    user_id=str(owner["id"]),
                    event="owner_alert",
                    opaque_id=kind,
                    href=EVENT_HREF["owner_alert"],
                    delivery_kind="owner-alert",
                ):
                    web_sent = True
            if web_sent:
                delivered.append("webpush")
        if delivered:
            for target in delivered:
                done[target] = now
            state["sent"][kind] = now
            changed = True
            result["sent"].append(kind)
            logger.info("Owner alert sent: %s (%s) to %d destination(s)", kind, message["title"], len(delivered))
        if errors:
            result["failed"].append({"kind": kind, "errors": errors[:3]})
    if changed:
        try:
            _write_state(data_dir, state)
        except OSError:
            logger.warning("Owner alert state could not be saved", exc_info=True)
    return result
