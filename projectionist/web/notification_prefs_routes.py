"""Per-member notification preferences matrix and test push routes."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from projectionist import authz
from projectionist.web.auth import require_role
from projectionist.web.rate_limit import enforce_rate_limit

router = APIRouter(tags=["notification-prefs"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("notification prefs routes not registered")
    return _db_factory()


def _settings():
    if _settings_factory is None:
        raise RuntimeError("notification prefs routes not registered")
    return _settings_factory()


def _user_row(db: Any, user: Any) -> Dict[str, Any]:
    row = db.get_user(user.id)
    return dict(db._row_to_user(row)) if row is not None else user.to_dict()


def _channel_status(settings: Any, user: Any, user_row: Dict[str, Any]) -> Dict[str, bool]:
    from projectionist.mail import mail_configured
    from projectionist.notifications.apprise_transport import (
        apprise_available,
        apprise_install_configured,
        split_apprise_urls,
    )

    install_push = apprise_install_configured(settings)
    owner_urls = (
        split_apprise_urls(user_row.get("apprise_urls"))
        if authz.acts_as_owner(settings, user.role)
        else []
    )
    return {
        "email_configured": bool(mail_configured(settings)),
        "push_configured": bool(apprise_available() and (install_push or owner_urls)),
    }


def _prefs_response(db: Any, settings: Any, user: Any, prefs: Dict[str, Dict[str, bool]]) -> Dict[str, Any]:
    from projectionist.notifications.prefs import LOCKED_NOTIFICATION_PREFS
    from projectionist.notifications.push_subscriptions import push_state
    from projectionist.notifications.web_push import public_vapid_key
    import os
    from pathlib import Path

    user_row = _user_row(db, user)
    state = push_state(db, user.id)
    channels = _channel_status(settings, user, user_row)
    channels["web_push"] = True
    return {
        "prefs": prefs,
        "locked": {kind: list(channels) for kind, channels in LOCKED_NOTIFICATION_PREFS.items()},
        "channels": channels,
        "push": {
            "public_key": public_vapid_key(Path(os.environ.get("DATA_DIR", "/config"))),
            "missed": bool(state["missed"]),
            "subscribed": bool(state["subscribed"]),
        },
    }


@router.get("/api/me/notification-prefs")
def get_my_notification_prefs(user=Depends(require_role("member"))) -> Dict[str, Any]:
    """Return this member's per-kind × channel notification preferences."""
    from projectionist.notifications.prefs import get_notification_prefs

    db = _db()
    settings = _settings()
    prefs = get_notification_prefs(db, user.id)
    return _prefs_response(db, settings, user, prefs)


@router.put("/api/me/notification-prefs")
def put_my_notification_prefs(
    payload: Dict[str, Any] = Body(...),
    user=Depends(require_role("member")),
) -> Dict[str, Any]:
    """Save partial or full notification matrix updates for the signed-in member."""
    from projectionist.notifications.prefs import (
        NotificationPrefsError,
        save_notification_prefs,
        validate_prefs_update,
    )

    try:
        updates = validate_prefs_update(payload)
    except NotificationPrefsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    db = _db()
    settings = _settings()
    prefs = save_notification_prefs(db, user.id, updates)
    return _prefs_response(db, settings, user, prefs)


@router.post("/api/me/test-push")
def send_my_test_push(
    request: Request,
    user=Depends(require_role("member")),
) -> Dict[str, Any]:
    """Send a test push to this member's configured push destination(s).

    When push isn't available or configured, returns a clean, honest JSON status
    rather than failing unexpectedly.
    """
    from projectionist.notifications.apprise_transport import (
        AppriseSendError,
        apprise_available,
        apprise_install_configured,
        resolve_apprise_targets,
        send_apprise,
    )

    enforce_rate_limit(request, bucket="me_test_push", limit=10, window_seconds=60)

    if not apprise_available():
        return {
            "ok": False,
            "configured": False,
            "status": "unavailable",
            "detail": "Push notifications aren't available on this server yet.",
        }

    db = _db()
    settings = _settings()
    user_row = _user_row(db, user)
    is_owner = authz.acts_as_owner(settings, user.role)
    user_urls = str(user_row.get("apprise_urls") or "").strip() if is_owner else ""
    include_install = apprise_install_configured(settings)
    targets = resolve_apprise_targets(
        settings,
        user_urls=user_urls,
        include_install=include_install,
    )
    install_config = str(getattr(settings.apprise, "config", "") or "").strip() if include_install else ""

    if not targets and not install_config:
        detail = (
            "Push isn't set up yet. Connect push under Admin → Letters & alerts → Email & push or add a destination below."
            if is_owner
            else "Push isn't set up yet. Ask the owner to connect push under Admin → Letters & alerts → Email & push."
        )
        return {
            "ok": False,
            "configured": False,
            "status": "unconfigured",
            "detail": detail,
        }

    try:
        result = send_apprise(
            settings,
            title="Projectionist test push",
            body=(
                "This is a test push from your Projectionist notification settings. "
                "If you received it, push notifications are working."
            ),
            urls=targets,
            config_body=install_config or None,
        )
    except AppriseSendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "ok": True,
        "configured": True,
        "status": "sent",
        "notified": result.notified,
        "detail": "Test push sent.",
    }


def register_notification_prefs_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Callable[[], Any],
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
