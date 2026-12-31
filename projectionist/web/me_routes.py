"""Signed-in member routes: title prefs, profile, and browsers signed in."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from projectionist.library.playback import hidden_from_youth
from projectionist.web.auth import clear_session_cookie, get_current_user_dep
from projectionist.web.rate_limit import enforce_rate_limit
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, hash_session_jti, parse_session_claims

logger = logging.getLogger(__name__)

router = APIRouter(tags=["me"])


def _db():
    import projectionist.web.app as app_mod

    return app_mod._db()


def _settings():
    import projectionist.web.app as app_mod

    return app_mod._settings()


class TitlePrefsPayload(BaseModel):
    audio_track: Optional[str] = Field(default=None, max_length=64)
    subtitle_delay_s: Optional[float] = None


def _refuse_over_youth_limit(rating_key: str, user: Any) -> None:
    """A title above a youth member's limit does not exist for them (SEC-044)."""
    if hidden_from_youth(user, _settings(), _db(), rating_key):
        raise HTTPException(status_code=404, detail="Title not found")


def _current_jti_hash(request: Request) -> str:
    token = request.cookies.get(SESSION_COOKIE_NAME) or ""
    claims = parse_session_claims(token) if token else None
    jti = str((claims or {}).get("jti") or "")
    return hash_session_jti(jti) if jti else ""


@router.get("/api/me/title-prefs/{rating_key}")
def get_my_title_prefs(rating_key: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.title_prefs import clean_rating_key, get_title_prefs

    key = clean_rating_key(rating_key)
    if not key:
        raise HTTPException(status_code=400, detail="A title is required.")
    _refuse_over_youth_limit(key, user)
    return get_title_prefs(_db(), user_id=str(user.id), rating_key=key)


@router.put("/api/me/title-prefs/{rating_key}")
def put_my_title_prefs(
    rating_key: str,
    payload: TitlePrefsPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.title_prefs import clean_rating_key, put_title_prefs

    key = clean_rating_key(rating_key)
    if not key:
        raise HTTPException(status_code=400, detail="A title is required.")
    _refuse_over_youth_limit(key, user)
    fields = payload.model_fields_set
    kwargs: Dict[str, Any] = {}
    if "audio_track" in fields:
        kwargs["audio_track"] = payload.audio_track
    if "subtitle_delay_s" in fields:
        kwargs["subtitle_delay_s"] = payload.subtitle_delay_s
    try:
        return put_title_prefs(_db(), user_id=str(user.id), rating_key=key, **kwargs)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/api/me/profile")
def get_my_profile(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.profile_summary import build_profile_summary

    return build_profile_summary(_db(), _settings(), user=user)


@router.get("/api/me/sign-ins")
def list_my_sign_ins(request: Request, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.web.sign_in_notice import list_my_sign_in_clients

    return {
        "sign_ins": list_my_sign_in_clients(
            _db(),
            user_id=str(user.id),
            current_jti_hash=_current_jti_hash(request),
        )
    }


@router.post("/api/me/sign-ins/{sign_in_id}/sign-out")
def sign_out_one_browser(
    sign_in_id: str,
    request: Request,
    response: Response,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Refuse this browser's later requests by retiring its session ids."""
    from projectionist.web.sign_in_notice import get_sign_in_client, revoke_sign_in_client

    enforce_rate_limit(request, bucket="me_sign_out_one", limit=20, window_seconds=60)
    found = get_sign_in_client(_db(), sign_in_id)
    if found is None or found.get("user_id") != str(user.id):
        raise HTTPException(status_code=404, detail="That browser is not signed in.")
    if found.get("revoked"):
        raise HTTPException(status_code=409, detail="That browser is already signed out.")
    current = _current_jti_hash(request)
    this_one = False
    if current:
        from projectionist.web.sign_in_notice import sign_in_holds_jti

        this_one = sign_in_holds_jti(_db(), sign_in_id, current)
    revoke_sign_in_client(_db(), found["id"])
    if this_one:
        clear_session_cookie(response, request)
    logger.info("Browser sign-in signed out for the account holder")
    return {"status": "signed_out", "id": found["id"], "this_one": this_one}


def register_me_routes(app) -> None:
    app.include_router(router)
