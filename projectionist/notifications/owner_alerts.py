"""Red Needs-attention rows sent to owners by email and Apprise (OPS-035).

Admin → Overview lists what needs a look; nobody sees it unless they open the page.
Each red (``high``) row kind is sent at most once a day, through the household's
mail settings and Apprise destinations, never to the inbox (the row is already in
Admin). Mail & alerts has a switch per kind.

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
SETTINGS_PATH = "/admin/mail"


def read_state(data_dir: Path) -> Dict[str, Any]:
    try:
        raw = json.loads((Path(data_dir) / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sent": {}}
    sent = raw.get("sent") if isinstance(raw, dict) else None
    return {"sent": {str(k): float(v) for k, v in (sent or {}).items() if isinstance(v, (int, float))}}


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


def channels_ready(settings: Settings, owners: Sequence[Mapping[str, Any]]) -> bool:
    """True when at least one owner can be reached by email or Apprise."""
    if mail_configured(settings) and any(
        "@" in str(o.get("notification_email") or o.get("email") or "") for o in owners
    ):
        return True
    if apprise_install_configured(settings):
        return True
    return any(str(o.get("apprise_urls") or "").strip() for o in owners)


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
            "Open Admin → Overview to see what needs a look"
            + (f": {link}" if link else ".")
            + " This is sent at most once a day while it stays red."
        ]
    )
    footer = kit_footer(
        settings,
        why=f"You're an owner of this Projectionist. Turn off {ALERT_KINDS[kind]} alerts in Admin → Mail & alerts.",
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


def _push_once(
    settings: Settings, owners: Sequence[Mapping[str, Any]], message: Mapping[str, Any]
) -> tuple[bool, str]:
    """One push to the household destinations and every owner's own, never one per owner."""
    from projectionist.notifications.apprise_transport import (
        AppriseSendError,
        resolve_apprise_targets,
        send_apprise,
    )
    from projectionist.notifications.service import apprise_message

    include_install = apprise_install_configured(settings)
    targets = resolve_apprise_targets(
        settings,
        user_urls="\n".join(str(o.get("apprise_urls") or "") for o in owners),
        include_install=include_install,
    )
    config_body = str(settings.apprise.config or "").strip() if include_install else ""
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
    """Send each red kind not sent in the last day to every owner. Returns what happened."""
    from projectionist.notifications.service import deliver_notification

    now = time.time() if now is None else float(now)
    grouped = red_rows(items)
    result: Dict[str, Any] = {"status": "completed", "sent": [], "muted": [], "recent": [], "failed": []}
    if not grouped:
        return result
    owners = [u for u in db.list_users(limit=100) if u.get("role") == "owner" and not u.get("disabled")]
    if not owners or not channels_ready(settings, owners):
        result["status"] = "no_channel"
        return result
    state = read_state(data_dir)
    changed = False
    for kind, rows in grouped.items():
        if not getattr(settings.owner_alerts, kind, True):
            result["muted"].append(kind)
            continue
        if now - state["sent"].get(kind, 0.0) < RESEND_SECONDS:
            result["recent"].append(kind)
            continue
        message = _message(settings, kind, rows)
        delivered = False
        errors: List[str] = []
        if mail_configured(settings):
            for owner in owners:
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
                    )
                except Exception as exc:  # noqa: BLE001 - one owner's failure never stops the rest
                    logger.warning("Owner alert %s failed for %s", kind, owner.get("id"), exc_info=True)
                    errors.append(str(exc))
                    continue
                delivered = delivered or bool(outcome.get("emailed"))
                if outcome.get("email_error"):
                    errors.append(str(outcome["email_error"]))
        pushed, push_error = _push_once(settings, owners, message)
        delivered = delivered or pushed
        if push_error:
            errors.append(push_error)
        if delivered:
            state["sent"][kind] = now
            changed = True
            result["sent"].append(kind)
            logger.info("Owner alert sent: %s (%s)", kind, message["title"])
        else:
            result["failed"].append({"kind": kind, "errors": errors[:3]})
    if changed:
        try:
            _write_state(data_dir, state)
        except OSError:
            logger.warning("Owner alert state could not be saved", exc_info=True)
    return result
