"""Browser Web Push subscription routes."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from projectionist.web.auth import require_role
from projectionist.web.rate_limit import enforce_rate_limit

router = APIRouter(tags=["web-push"])

_db_factory: Optional[Callable[[], Any]] = None
_data_dir_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("push routes not registered")
    return _db_factory()


def _data_dir():
    if _data_dir_factory is None:
        raise RuntimeError("push routes not registered")
    return _data_dir_factory()


@router.get("/api/me/push-key")
def get_push_key(user=Depends(require_role("member"))) -> Dict[str, Any]:
    """The household VAPID public key. The private key never leaves the server."""
    del user
    from projectionist.notifications.web_push import public_vapid_key

    return {"public_key": public_vapid_key(_data_dir())}


@router.post("/api/me/push-subscriptions")
def post_push_subscription(
    request: Request,
    payload: Dict[str, Any] = Body(...),
    user=Depends(require_role("member")),
) -> Dict[str, Any]:
    """Keep this browser's Web Push subscription for the signed-in member."""
    from projectionist.notifications.push_subscriptions import save_subscription

    enforce_rate_limit(request, bucket="me_push_subscribe", limit=20, window_seconds=60)
    endpoint = str(payload.get("endpoint") or "").strip()
    raw_keys = payload.get("keys")
    keys = raw_keys if isinstance(raw_keys, dict) else {}
    p256dh = str(payload.get("p256dh") or keys.get("p256dh") or "").strip()
    auth = str(payload.get("auth") or keys.get("auth") or "").strip()
    from projectionist.notifications.web_push import endpoint_allowed

    if not endpoint_allowed(endpoint):
        raise HTTPException(status_code=422, detail="That subscription is not valid.")
    if not p256dh or not auth:
        raise HTTPException(status_code=422, detail="That subscription is not valid.")
    try:
        saved = save_subscription(
            _db(),
            user_id=str(user.id),
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True, "id": saved["id"]}


@router.delete("/api/me/push-subscriptions")
def delete_push_subscription(
    payload: Dict[str, Any] = Body(default={}),
    user=Depends(require_role("member")),
) -> Dict[str, Any]:
    """Drop this browser's Web Push subscription."""
    from projectionist.notifications.push_subscriptions import delete_subscription

    endpoint = str((payload or {}).get("endpoint") or "").strip()
    if not endpoint:
        raise HTTPException(status_code=422, detail="Name the subscription to drop.")
    removed = delete_subscription(_db(), user_id=str(user.id), endpoint=endpoint)
    return {"ok": True, "removed": removed}


def register_push_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    data_dir_factory: Callable[[], Any],
) -> None:
    global _db_factory, _data_dir_factory
    _db_factory = db_factory
    _data_dir_factory = data_dir_factory
    app.include_router(router)
