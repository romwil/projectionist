"""Apple TV pairing, revoke, and throw.

Unsigned issue / rotate / pending poll. Claim, list, revoke, and throw use
the signed-in household session. The TV reads its intent with the device bearer.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from projectionist.devices.pairing import (
    DEVICE_REVOKED_DETAIL,
    INTENT_NOT_TV_DETAIL,
    REVOKE_FORBIDDEN_DETAIL,
    THROW_REVOKED_DETAIL,
    THROW_UNPAIRED_DETAIL,
    TITLE_HIDDEN_DETAIL,
    TITLE_MISSING_DETAIL,
    YOUTH_STATION_DETAIL,
    DevicePairError,
    cancel_approval,
    claim_pair,
    device_for_credential,
    get_approval,
    get_device,
    issue_pair,
    list_devices,
    look_up_code,
    poll_pending,
    revoke_device,
    rotate_pair,
)
from projectionist.devices.send import (
    ABOVE_LIMIT_DETAIL,
    INTENT_WAITING_DETAIL,
    SCREEN_GONE_DETAIL,
    SCREEN_REMOVED_DETAIL,
    accept_intent,
    authorize_throw,
    decline_intent,
    device_row,
    list_send_targets,
    peek_intent,
    set_receive_sends,
    store_intent as store_send_intent,
    take_intent as take_send_intent,
)
from projectionist.web.auth import (
    _bearer_token,
    get_current_user_dep,
    require_cookie_session,
    row_to_current_user,
)
from projectionist.web.owner_code import check_approval
from projectionist.web.rate_limit import enforce_household_limit, enforce_rate_limit
from projectionist.web.visitor import asked_from

logger = logging.getLogger(__name__)

router = APIRouter(tags=["devices"])

_STATION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_NO_STORE = {"Cache-Control": "no-store"}
_THROWER_STATION_DETAIL = "That station cannot play on that screen."


class PairIssuePayload(BaseModel):
    label: Optional[str] = None
    kind: Optional[str] = None


class PairRotatePayload(BaseModel):
    pending_id: str = ""


class PairClaimPayload(BaseModel):
    code: str = ""
    owner_code: Optional[str] = Field(default=None, max_length=64)


class ThrowPayload(BaseModel):
    kind: str = ""
    media_type: str = ""
    item_id: str = ""
    id_type: str = "rating_key"
    station_id: str = ""


class ReceiveSendsPayload(BaseModel):
    allowed: bool = False


def _db():
    from projectionist.web.jobs import get_job_manager

    return get_job_manager().db


def _settings():
    from pathlib import Path

    from projectionist.config_store import load_merged_settings
    from projectionist.web.jobs import get_job_manager

    return load_merged_settings(Path(get_job_manager().data_dir))


def _json(payload: Dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=_NO_STORE)


def _raise_pair(error: DevicePairError) -> None:
    raise HTTPException(status_code=error.status_code, detail=error.detail) from error


def _viewer(row: Any) -> Dict[str, Any]:
    if row is None:
        return {"is_youth": False}
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    flag = row["is_youth"] if "is_youth" in keys else 0
    try:
        youth = bool(int(flag or 0))
    except (TypeError, ValueError):
        youth = bool(flag)
    return {"is_youth": youth}


def _member_brief(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    row = db.get_user(user_id)
    if row is None:
        return None
    user = row_to_current_user(row)
    return {
        "id": user.id,
        "display_name": user.display_name,
        "role": user.role,
        "is_youth": user.is_youth,
    }


@router.post("/api/devices/pair/issue")
def pair_issue(request: Request, payload: Optional[PairIssuePayload] = None) -> JSONResponse:
    """Unsigned TV. Short code, expiry in minutes, and a pending id. No credential."""
    enforce_rate_limit(request, bucket="device_pair_issue", limit=30, window_seconds=60)
    enforce_household_limit(request, bucket="device_pair_issue", limit=60, window_seconds=60)
    body = payload or PairIssuePayload()
    try:
        issued = issue_pair(
            _db(), label=body.label, asked_from=asked_from(request), kind=body.kind
        )
    except DevicePairError as error:
        _raise_pair(error)
        raise
    return _json(issued)


@router.post("/api/devices/pair/rotate")
def pair_rotate(request: Request, payload: PairRotatePayload) -> JSONResponse:
    """New code for this pending TV. The previous code is dead."""
    enforce_rate_limit(request, bucket="device_pair_rotate", limit=30, window_seconds=60)
    try:
        result = rotate_pair(_db(), payload.pending_id, asked_from=asked_from(request))
    except DevicePairError as error:
        _raise_pair(error)
        raise
    return _json(result["body"], int(result["http"]))


@router.get("/api/devices/pair/pending/{pending_id}")
def pair_pending(pending_id: str, request: Request) -> JSONResponse:
    """Pending, the credential once after claim, or issue-again."""
    # A waiting TV asks every two seconds. Leave room for several behind one address (SEC-065).
    enforce_rate_limit(request, bucket="device_pair_pending", limit=240, window_seconds=60)
    from projectionist.web.sign_in_notice import notice_new_sign_in

    result = poll_pending(_db(), pending_id)
    body = dict(result["body"])
    if body.get("status") == "claimed":
        user_id = str(body.pop("user_id", "") or "")
        member = _member_brief(_db(), user_id)
        if member is not None:
            body["member"] = member
        logger.info("Apple TV %s signed in as user %s", body.get("device_id"), user_id)
        response = _json(body, int(result["http"]))
        # After the answer: the TV gets its credential once and must not wait for an email.
        response.background = BackgroundTask(
            notice_new_sign_in,
            _db(),
            request,
            user_id=user_id,
            label=str(result.get("label") or "Apple TV"),
            kind="tv",
        )
        return response
    return _json(body, int(result["http"]))


@router.post("/api/devices/pair/claim")
def pair_claim(
    request: Request,
    payload: PairClaimPayload,
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    """Logged-in web session consumes the code once and binds that member."""
    from projectionist.devices.pairing import COOKIE_ONLY_DETAIL, note_claim_failure
    from projectionist.web.auth import request_has_bearer

    if request_has_bearer(request):
        raise HTTPException(status_code=403, detail=COOKIE_ONLY_DETAIL)
    enforce_rate_limit(request, bucket="device_pair_claim", limit=20, window_seconds=60)
    enforce_household_limit(request, bucket="device_pair_claim", limit=40, window_seconds=60)
    try:
        # The TV's code first, so a mistyped one doesn't use up the owner's.
        look_up_code(_db(), payload.code)
        try:
            check_approval(_db(), _settings(), user, payload.owner_code, request)
        except HTTPException:
            note_claim_failure(_db(), payload.code)
            raise
        claimed = claim_pair(_db(), code=payload.code, user_id=str(user.id))
    except DevicePairError as error:
        _raise_pair(error)
        raise
    logger.info("Apple TV %s approved by user %s", claimed.get("device_id"), user.id)
    return _json(claimed)


@router.get("/api/devices")
def devices_list(user=Depends(get_current_user_dep)) -> JSONResponse:
    """A member sees only their own devices. An owner sees the household (SEC-064)."""
    from projectionist.web.sign_in_notice import list_sign_in_clients

    owner = str(getattr(user, "role", "") or "") == "owner"
    devices = []
    for device in list_devices(_db()) + list_sign_in_clients(_db()):
        if not owner and device["user_id"] != str(user.id):
            continue
        device["can_revoke"] = owner or device["user_id"] == str(user.id)
        devices.append(device)
    return _json({"devices": devices})


@router.get("/api/devices/send-targets")
def devices_send_targets(
    rating_key: str = "",
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    """Screens this member may send to. Not the own-only device list."""
    return _json(
        {
            "targets": list_send_targets(
                _db(),
                user_id=str(user.id),
                rating_key=rating_key,
                settings=_settings(),
            )
        }
    )


@router.post("/api/devices/me/receive-sends")
def devices_receive_sends(
    request: Request,
    payload: ReceiveSendsPayload,
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    """A personal device opts in to receive sends from another member."""
    token = _bearer_token(request)
    if not token:
        raise HTTPException(status_code=400, detail="Sign in from this device to change this.")
    device = device_for_credential(_db(), token)
    if device is None:
        raise HTTPException(status_code=401, detail=DEVICE_REVOKED_DETAIL)
    if device["user_id"] != str(user.id):
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        updated = set_receive_sends(
            _db(), device["id"], user_id=str(user.id), allowed=bool(payload.allowed)
        )
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return _json({"id": updated["id"], "receive_sends": bool(updated["receive_sends"])})


@router.post("/api/devices/{device_id}/revoke")
def devices_revoke(device_id: str, user=Depends(get_current_user_dep)) -> JSONResponse:
    """Drop a lost screen, or take back an approval the TV has not used yet."""
    from projectionist.web.sign_in_notice import get_sign_in_client, revoke_sign_in_client

    device = get_device(_db(), device_id)
    browser = None if device is not None else get_sign_in_client(_db(), device_id)
    approval = None if device or browser else get_approval(_db(), device_id)
    subject = device or browser or approval
    if subject is None:
        raise HTTPException(status_code=404, detail=THROW_UNPAIRED_DETAIL)
    owner = str(getattr(user, "role", "") or "") == "owner"
    if not owner and subject["user_id"] != str(user.id):
        raise HTTPException(status_code=403, detail=REVOKE_FORBIDDEN_DETAIL)
    if browser is not None:
        if browser.get("revoked"):
            raise HTTPException(status_code=409, detail="That device is already removed.")
        revoke_sign_in_client(_db(), browser["id"])
        logger.info("Sign-in %s revoked by user %s", browser["id"], user.id)
        return _json({"status": "revoked", "device_id": browser["id"]})
    try:
        if approval is not None:
            cancel_approval(_db(), approval["id"])
        else:
            revoke_device(_db(), device["id"])
    except DevicePairError as error:
        _raise_pair(error)
        raise
    logger.info("Apple TV %s revoked by user %s", subject["id"], user.id)
    return _json({"status": "revoked", "device_id": subject["id"]})


def _require_title(payload: ThrowPayload, thrower: Any, paired_row: Any) -> Dict[str, str]:
    media_type = str(payload.media_type or "").strip().lower()
    item_id = str(payload.item_id or "").strip()
    id_type = str(payload.id_type or "rating_key").strip().lower() or "rating_key"
    if id_type != "rating_key":
        raise HTTPException(status_code=400, detail="Apple TV throw uses a library rating key.")
    if media_type not in {"movie", "show"}:
        raise HTTPException(status_code=400, detail="Say whether this is a movie or a show.")
    if not item_id or ".." in item_id or len(item_id) > 128:
        raise HTTPException(status_code=400, detail="A library title is required.")
    settings = _settings()
    row = _db().library_item_by_rating_key(item_id)
    thrower_youth = bool(getattr(thrower, "is_youth", False))
    if row is None or str(row["media_type"] or "").lower() != media_type:
        raise HTTPException(
            status_code=404,
            detail=TITLE_HIDDEN_DETAIL if thrower_youth else TITLE_MISSING_DETAIL,
        )
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    rating = str(row["content_rating"] or "") if "content_rating" in keys else ""
    detail = {"content_rating": rating, "rating_key": item_id}
    from projectionist.youth.apply import title_allowed_for_user

    if not title_allowed_for_user(detail, user=thrower, settings=settings, db=_db()):
        raise HTTPException(status_code=404, detail=TITLE_HIDDEN_DETAIL)
    if not title_allowed_for_user(detail, user=_viewer(paired_row), settings=settings, db=_db()):
        raise HTTPException(status_code=403, detail=ABOVE_LIMIT_DETAIL)
    return {"media_type": media_type, "item_id": item_id, "id_type": "rating_key"}


def _require_station(payload: ThrowPayload, thrower: Any, paired_row: Any) -> Dict[str, str]:
    station_id = str(payload.station_id or "").strip()
    if not _STATION_ID.match(station_id):
        raise HTTPException(status_code=400, detail="A live station is required.")
    paired_youth = bool(_viewer(paired_row).get("is_youth"))
    thrower_youth = bool(getattr(thrower, "is_youth", False))
    if not paired_youth and not thrower_youth:
        return {"station_id": station_id}
    settings = _settings()
    if not bool(getattr(settings.features, "live_channels_enabled", False)):
        raise HTTPException(status_code=400, detail="Live TV is not on.")
    from projectionist.live_channels.guide import build_on_now_snapshot, youth_allows_channel_now
    from projectionist.youth.rating_gate import resolve_youth_max_rating

    try:
        snap = build_on_now_snapshot(settings, youth_max_rating=None)
    except Exception as error:  # noqa: BLE001
        logger.info("Apple TV station throw could not read the lineup: %s", error)
        raise HTTPException(
            status_code=400, detail="The lineup isn't available right now."
        ) from error
    channels = snap.get("channels") if isinstance(snap, dict) else None
    target = next(
        (channel for channel in channels or [] if str(channel.get("id")) == station_id),
        None,
    )
    if target is None:
        raise HTTPException(status_code=404, detail="That station is not in the lineup.")
    if not youth_allows_channel_now(target, max_rating=resolve_youth_max_rating(settings)):
        detail = YOUTH_STATION_DETAIL if paired_youth else _THROWER_STATION_DETAIL
        raise HTTPException(status_code=403, detail=detail)
    return {"station_id": station_id}


def _sender_is_bearer(request: Request) -> bool:
    from projectionist.web.auth import request_has_bearer

    return bool(request_has_bearer(request))


def _queue_on_room(device_id: str, stored: Dict[str, str], *, sender_id: str, sender_name: str) -> Optional[Dict[str, Any]]:
    from projectionist.sessions.shared import get_shared_session_for_screen

    session = get_shared_session_for_screen(device_id)
    if session is None or session.state == "ended":
        return None
    import uuid

    item = {
        "id": str(uuid.uuid4()),
        "kind": "title" if stored.get("item_id") else "station",
        "sender_id": sender_id,
        "sender_name": sender_name,
        **stored,
    }
    session.queued_sends.append(item)
    return {
        "status": "queued_for_room",
        "device_id": device_id,
        "session_id": session.id,
        "detail": "Sent to the room. It's up next; the host decides when.",
    }


@router.post("/api/devices/{device_id}/throw")
def devices_throw(
    device_id: str,
    payload: ThrowPayload,
    request: Request,
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    """Queue one title or station. Consent, Youth, and an active room are checked first."""
    target = device_row(_db(), device_id)
    if target is None:
        raise HTTPException(status_code=404, detail=THROW_UNPAIRED_DETAIL)
    if target["revoked"]:
        raise HTTPException(status_code=409, detail=THROW_REVOKED_DETAIL)
    try:
        consent = authorize_throw(
            sender_id=str(user.id),
            sender_is_bearer=_sender_is_bearer(request),
            target=target,
        )
    except PermissionError as error:
        detail = str(error)
        code = 403
        if detail in {SCREEN_GONE_DETAIL, THROW_UNPAIRED_DETAIL}:
            code = 404
        if detail == SCREEN_REMOVED_DETAIL:
            code = 409
        raise HTTPException(status_code=code, detail=detail) from error
    kind = str(payload.kind or "").strip().lower()
    paired_row = _db().get_user(target["user_id"])
    held_for_youth = False
    if kind == "title":
        try:
            stored = _require_title(payload, user, paired_row)
        except HTTPException as error:
            item_id = str(payload.item_id or "").strip()
            row = _db().library_item_by_rating_key(item_id) if item_id else None
            if (
                bool(getattr(user, "is_youth", False))
                and error.status_code == 404
                and row is not None
            ):
                from projectionist.youth.asks import create_ask

                try:
                    create_ask(_db(), _settings(), user=user, rating_key=item_id)
                except Exception:  # noqa: BLE001
                    raise error
                return _json(
                    {
                        "status": "waiting",
                        "device_id": target["id"],
                        "detail": INTENT_WAITING_DETAIL,
                    },
                    202,
                )
            raise
    elif kind == "station":
        stored = _require_station(payload, user, paired_row)
    else:
        raise HTTPException(status_code=400, detail="Send a library title or a live station.")
    queued = _queue_on_room(
        target["id"],
        stored,
        sender_id=str(user.id),
        sender_name=str(getattr(user, "display_name", "") or ""),
    )
    if queued is not None:
        return _json(queued)
    try:
        intent_id = store_send_intent(
            _db(),
            target["id"],
            kind=kind,
            payload=stored,
            sender_id=str(user.id),
            needs_accept=bool(consent.get("needs_accept")),
            held_for_youth=held_for_youth,
        )
    except DevicePairError as error:
        _raise_pair(error)
        raise
    status = "queued"
    detail = ""
    starts = bool(target.get("shared_screen"))
    if starts:
        detail = f"Starting in the {target['label']}."
    else:
        detail = f"Sent. Open Projectionist on {target['label']} within 10 minutes."
    return _json(
        {
            "status": status,
            "device_id": target["id"],
            "intent_id": intent_id,
            "starts_now": starts,
            "detail": detail,
        }
    )


class SetupLookPayload(BaseModel):
    token: str = Field(min_length=8, max_length=200)


@router.post("/api/devices/setup")
def devices_setup_issue(request: Request, user=Depends(require_cookie_session)) -> JSONResponse:
    """Signed-in member. One-time token that only fills in the household addresses."""
    del user
    from projectionist.web.addresses import addresses_payload, request_origin
    from projectionist.web.setup_link import issue_setup_token, setup_link

    enforce_rate_limit(request, bucket="device_setup_issue", limit=20, window_seconds=60)
    issued = issue_setup_token()
    from projectionist.config_store import load_merged_settings
    from pathlib import Path
    import os

    settings = load_merged_settings(Path(os.environ.get("DATA_DIR", "/config")))
    addresses = addresses_payload(request, settings)
    from projectionist.web.addresses import host_is_reachable_lan

    home = str(addresses.get("home") or "")
    away = str(addresses.get("away") or "")
    origin = home if host_is_reachable_lan(home) else (away or home or request_origin(request))
    return _json(
        {
            **issued,
            "link": setup_link(origin, issued["token"]),
            "addresses": addresses,
        }
    )


@router.post("/api/devices/setup/look")
def devices_setup_look(request: Request, payload: SetupLookPayload) -> JSONResponse:
    """A new device reads the addresses once. The token is not a bearer."""
    from projectionist.web.addresses import addresses_payload
    from projectionist.web.setup_link import consume_setup_token

    enforce_rate_limit(request, bucket="device_setup_look", limit=30, window_seconds=60)
    if not consume_setup_token(payload.token):
        raise HTTPException(status_code=410, detail="That setup link has already been used or has run out.")
    from projectionist.config_store import load_merged_settings
    from pathlib import Path
    import os

    settings = load_merged_settings(Path(os.environ.get("DATA_DIR", "/config")))
    return _json({"addresses": addresses_payload(request, settings, observe=False)})


def _recheck_intent(device: Dict[str, Any], intent: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Recheck the screen, the sender, and both Youth policies before disclosure."""
    if not intent or intent.get("waiting"):
        return intent
    row = device_row(_db(), device["id"])
    if row is None or row.get("revoked"):
        decline_intent(_db(), device["id"])
        return None
    item_id = str(intent.get("item_id") or "").strip()
    if not item_id:
        return intent
    from projectionist.youth.apply import title_allowed_for_user

    title = _db().library_item_by_rating_key(item_id)
    if title is None:
        decline_intent(_db(), device["id"])
        return None
    keys = set(title.keys()) if hasattr(title, "keys") else set()
    rating = str(title["content_rating"] or "") if "content_rating" in keys else ""
    detail = {"content_rating": rating, "rating_key": item_id}
    settings = _settings()
    receiver = _db().get_user(row["user_id"])
    sender_id = str(intent.get("sender_id") or "")
    sender = _db().get_user(sender_id) if sender_id else None
    if receiver is not None and not title_allowed_for_user(
        detail, user=receiver, settings=settings, db=_db()
    ):
        decline_intent(_db(), device["id"])
        return None
    if sender is not None and not title_allowed_for_user(
        detail, user=sender, settings=settings, db=_db()
    ):
        decline_intent(_db(), device["id"])
        return None
    return intent


def _intent_device(request: Request, user: Any):
    token = _bearer_token(request)
    if not token:
        raise HTTPException(status_code=400, detail=INTENT_NOT_TV_DETAIL)
    device = device_for_credential(_db(), token)
    if device is None:
        raise HTTPException(status_code=401, detail=DEVICE_REVOKED_DETAIL)
    if device["user_id"] != str(user.id):
        raise HTTPException(status_code=401, detail="Authentication required")
    return device


@router.get("/api/devices/me/intent")
def devices_my_intent(request: Request, user=Depends(get_current_user_dep)) -> JSONResponse:
    """The paired device's bearer. A TV takes once; other screens peek until Play."""
    device = _intent_device(request, user)
    row = device_row(_db(), device["id"]) or {}
    if row.get("shared_screen"):
        intent = _recheck_intent(device, take_send_intent(_db(), device["id"]))
        if intent and intent.get("waiting"):
            return _json({"intent": {"id": intent.get("id"), "waiting": True}})
        if intent:
            for key in ("sender_id", "expires_at", "needs_accept", "held_for_youth", "waiting"):
                intent.pop(key, None)
        return _json({"intent": intent})
    intent = _recheck_intent(device, peek_intent(_db(), device["id"]))
    if intent:
        sender_id = str(intent.pop("sender_id", "") or "")
        if sender_id and not intent.get("waiting"):
            brief = _member_brief(_db(), sender_id)
            if brief:
                intent["from"] = brief["display_name"]
    return _json({"intent": intent})


@router.post("/api/devices/me/intent/accept")
def devices_intent_accept(request: Request, user=Depends(get_current_user_dep)) -> JSONResponse:
    device = _intent_device(request, user)
    intent = _recheck_intent(device, accept_intent(_db(), device["id"]))
    if intent is None:
        raise HTTPException(status_code=404, detail="That send ran out. Send it again.")
    intent.pop("sender_id", None)
    return _json({"intent": intent})


@router.post("/api/devices/me/intent/play")
def devices_intent_play(request: Request, user=Depends(get_current_user_dep)) -> JSONResponse:
    """First Play wins. The intent is consumed so another of your screens cannot start it."""
    device = _intent_device(request, user)
    intent = _recheck_intent(device, take_send_intent(_db(), device["id"]))
    if intent is None:
        raise HTTPException(status_code=404, detail="That send ran out. Send it again.")
    if intent.get("waiting"):
        raise HTTPException(status_code=409, detail=INTENT_WAITING_DETAIL)
    intent.pop("sender_id", None)
    return _json({"intent": intent, "status": "play"})


@router.post("/api/devices/me/intent/later")
def devices_intent_later(request: Request, user=Depends(get_current_user_dep)) -> JSONResponse:
    device = _intent_device(request, user)
    intent = peek_intent(_db(), device["id"])
    decline_intent(_db(), device["id"])
    return _json({"status": "later", "intent": intent})


@router.post("/api/devices/me/intent/decline")
def devices_intent_decline(request: Request, user=Depends(get_current_user_dep)) -> JSONResponse:
    device = _intent_device(request, user)
    decline_intent(_db(), device["id"])
    return _json({"status": "declined"})


def register_device_routes(app) -> None:
    """Attach Apple TV pairing and throw routes."""
    app.include_router(router)
