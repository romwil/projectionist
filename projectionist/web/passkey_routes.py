"""Passkey HTTP routes. Sign-in stays on the user door."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from projectionist.identity.passkeys import (
    PasskeyError,
    begin_login,
    begin_registration,
    finish_login,
    finish_registration,
    passkeys_available,
    resolve_ceremony_origin,
)
from projectionist.web.auth import get_current_user_dep, require_role, row_to_current_user
from projectionist.web.rate_limit import enforce_rate_limit
from projectionist.web.totp import recovery_code_matches


class PasskeyBeginPayload(BaseModel):
    origin: str = Field(default="", max_length=300)


class PasskeyFinishPayload(BaseModel):
    challenge_id: str = Field(min_length=8, max_length=128)
    credential: Dict[str, Any]
    name: str = Field(default="Passkey", max_length=80)
    client: Optional[Dict[str, Any]] = None


def _refuse_bootstrap_or_disabled(user_id: str, row: Any) -> None:
    from projectionist.library.db import BOOTSTRAP_OWNER_ID
    from projectionist.web.auth import _user_is_disabled

    if str(user_id or "") == BOOTSTRAP_OWNER_ID:
        raise HTTPException(status_code=403, detail="Sign in with a household account first.")
    if row is None or _user_is_disabled(row):
        raise HTTPException(status_code=403, detail="This account has been disabled")


class RecoveryCheckPayload(BaseModel):
    code: str = Field(min_length=4, max_length=32)


def _options_payload(raw: Any) -> Any:
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


def _request_origin(request: Request, fallback: str) -> str:
    header = str(request.headers.get("origin") or "").strip()
    return header or str(fallback or "").strip()


def register_passkey_routes(app) -> None:
    import projectionist.web.app as app_mod

    router = APIRouter(tags=["auth"])
    _db = app_mod._db
    _settings = app_mod._settings
    set_session_cookie = app_mod.set_session_cookie

    def _origin(request: Request, payload_origin: str) -> tuple[str, str]:
        try:
            return resolve_ceremony_origin(_request_origin(request, payload_origin), _settings())
        except PasskeyError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error

    @router.post("/api/auth/passkey/login/begin")
    def passkey_login_begin(payload: PasskeyBeginPayload, request: Request) -> Dict[str, Any]:
        enforce_rate_limit(request, bucket="auth_passkey", limit=20, window_seconds=60)
        if not passkeys_available(_settings()):
            raise HTTPException(status_code=400, detail="Passkeys are not available.")
        origin, rp_id = _origin(request, payload.origin)
        started = begin_login(origin=origin, rp_id=rp_id)
        return {
            "challenge_id": started["challenge_id"],
            "publicKey": _options_payload(started["publicKey"]),
        }

    @router.post("/api/auth/passkey/login/finish")
    def passkey_login_finish(
        payload: PasskeyFinishPayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        enforce_rate_limit(request, bucket="auth_passkey", limit=20, window_seconds=60)
        if not passkeys_available(_settings()):
            raise HTTPException(status_code=400, detail="Passkeys are not available.")
        raw_id = payload.credential.get("rawId") or payload.credential.get("id")
        from webauthn.helpers import base64url_to_bytes

        try:
            credential_id = base64url_to_bytes(str(raw_id or ""))
        except Exception as error:
            raise HTTPException(status_code=400, detail="That passkey didn't match. Try again.") from error
        stored = _db().get_passkey_by_credential(credential_id)
        if stored is None:
            raise HTTPException(status_code=401, detail="That passkey didn't match. Try again.")
        try:
            verified = finish_login(
                challenge_id=payload.challenge_id,
                credential=payload.credential,
                public_key=stored["public_key"],
                sign_count=int(stored["sign_count"]),
            )
        except PasskeyError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        _db().update_passkey_sign_count(stored["id"], verified["sign_count"])
        row = _db().get_user(stored["user_id"])
        if row is None:
            raise HTTPException(status_code=401, detail="That passkey didn't match. Try again.")
        _refuse_bootstrap_or_disabled(str(stored["user_id"]), row)
        user = row_to_current_user(row)
        body: Dict[str, Any] = {"user": user.to_dict(), "authenticated": True}
        native = None
        if payload.client is not None:
            from projectionist.devices.native_login import NativeClientError, parse_native_client

            try:
                native = parse_native_client(payload.client)
            except NativeClientError as error:
                raise HTTPException(status_code=400, detail=error.detail) from error
        if native is not None:
            from projectionist.devices.native_login import attach_device_credential, issue_device_credential

            issued = issue_device_credential(
                _db(), user_id=user.id, kind=native["kind"], label=native["label"]
            )
            return attach_device_credential(body, issued)
        set_session_cookie(response, user.id, request, db=_db())
        return body

    @router.post("/api/me/passkeys/begin")
    def passkey_register_begin(
        payload: PasskeyBeginPayload,
        request: Request,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        if not passkeys_available(_settings()):
            raise HTTPException(status_code=404, detail="Passkeys are not available.")
        _refuse_bootstrap_or_disabled(user.id, _db().get_user(user.id))
        origin, rp_id = _origin(request, payload.origin)
        with _db().connect() as conn:
            rows = conn.execute(
                "SELECT credential_id FROM passkeys WHERE user_id = ?",
                (user.id,),
            ).fetchall()
        existing = [bytes(row["credential_id"]) for row in rows]
        started = begin_registration(
            user_id=user.id,
            user_name=user.display_name,
            origin=origin,
            rp_id=rp_id,
            existing=existing,
        )
        return {
            "challenge_id": started["challenge_id"],
            "publicKey": _options_payload(started["publicKey"]),
        }

    @router.post("/api/me/passkeys/finish")
    def passkey_register_finish(
        payload: PasskeyFinishPayload,
        request: Request,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        _refuse_bootstrap_or_disabled(user.id, _db().get_user(user.id))
        try:
            verified = finish_registration(
                challenge_id=payload.challenge_id,
                credential=payload.credential,
                user_id=user.id,
            )
        except PasskeyError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        name = " ".join(str(payload.name or "Passkey").split())[:80] or "Passkey"
        saved = _db().insert_passkey(
            user_id=user.id,
            name=name,
            credential_id=verified["credential_id"],
            public_key=verified["public_key"],
            sign_count=verified["sign_count"],
            rp_id=verified["rp_id"],
        )
        return {"passkey": saved, "ok": True}

    @router.get("/api/me/passkeys")
    def passkey_list(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        return {"passkeys": _db().list_passkeys(user.id)}

    @router.delete("/api/me/passkeys/{passkey_id}")
    def passkey_delete(passkey_id: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        settings = _settings()
        remaining = [row for row in _db().list_passkeys(user.id) if str(row.get("id") or "") != str(passkey_id)]
        stored = _db().get_user(user.id)
        has_password = bool(stored and str(stored["password_hash"] or ""))
        has_totp = bool(stored and int(stored["totp_confirmed"] or 0))
        plex_off = not bool(getattr(settings.auth, "plex_login_enabled", True))
        if plex_off and not remaining and not (has_password and has_totp) and str(getattr(user, "auth_method", "") or "") != "oidc":
            raise HTTPException(
                status_code=400,
                detail="Keep a passkey, or a password with a sign-in code, so you can still get in.",
            )
        if not _db().delete_passkey(user.id, passkey_id):
            raise HTTPException(status_code=404, detail="That passkey is not on this account.")
        return {"ok": True}

    @router.get("/api/admin/sign-in/methods")
    def admin_sign_in_methods(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        settings = _settings()
        owner_row = _db().get_user(user.id)
        has_password = bool(owner_row and str(owner_row["password_hash"] or ""))
        has_totp = bool(owner_row and int(owner_row["totp_confirmed"] or 0))
        locked = not (_db().user_has_passkey(user.id) or (has_password and has_totp))
        members = []
        for row in _db().list_users(limit=500):
            user_id = str(row.get("id") or "")
            stored = _db().get_user(user_id)
            password = bool(stored and str(stored["password_hash"] or ""))
            method = str((stored["auth_method"] if stored and "auth_method" in stored.keys() else "") or "")
            if _db().user_has_passkey(user_id) or password or method == "oidc":
                continue
            if method and method != "plex":
                continue
            members.append(
                {
                    "id": user_id,
                    "display_name": str(row.get("display_name") or ""),
                    "reason": "Signs in with Plex only.",
                }
            )
        practised = None
        with _db().connect() as conn:
            found = conn.execute(
                "SELECT last_practised_at FROM recovery_practice WHERE user_id = ?",
                (user.id,),
            ).fetchone()
            if found is not None:
                practised = found["last_practised_at"]
        return {
            "passkeys_enabled": bool(settings.auth.passkeys_enabled),
            "plex_login_enabled": bool(settings.auth.plex_login_enabled),
            "plex_locked": locked,
            "plex_lock_reason": (
                "To turn this off, first add a passkey, or a password with a sign-in code, to your own account."
                if locked
                else ""
            ),
            "members_without_another_way": members,
            "plex_method_deadline": str(getattr(settings.auth, "plex_method_deadline", "") or ""),
            "recovery": {
                "last_practised_at": practised,
                "reset_command": 'python -m projectionist.sign_in_code reset "Your name"',
            },
        }

    @router.post("/api/admin/sign-in/recovery/check")
    def admin_recovery_check(
        payload: RecoveryCheckPayload,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        row = _db().get_user(user.id)
        hashes = ""
        if row is not None and "totp_recovery_hashes" in row.keys():
            hashes = str(row["totp_recovery_hashes"] or "")
        if not recovery_code_matches(hashes, payload.code):
            raise HTTPException(status_code=400, detail="That recovery code didn't match.")
        import time

        with _db().connect() as conn:
            conn.execute(
                """
                INSERT INTO recovery_practice (user_id, last_practised_at)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET last_practised_at = excluded.last_practised_at
                """,
                (user.id, time.time()),
            )
        return {"ok": True, "consumed": False}

    app.include_router(router)
