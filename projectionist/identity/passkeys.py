"""Passkey ceremonies (SEC-031, SEC-042).

RP ID and origin come from configured household addresses, never from the
request Host. Challenges are single-use. A rolled-back counter is refused.
"""

from __future__ import annotations

import ipaddress
import secrets
import threading
import time
from typing import Any, Optional
from urllib.parse import urlsplit

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from projectionist.web.addresses import observed_home, stored_public_base_url

CHALLENGE_TTL_SECONDS = 120
RP_NAME = "Projectionist"

_LOCK = threading.Lock()
_CHALLENGES: dict[str, dict[str, Any]] = {}


class PasskeyError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def reset_passkey_challenges() -> None:
    with _LOCK:
        _CHALLENGES.clear()


def _origin_ok(origin: str) -> Optional[str]:
    cleaned = str(origin or "").strip().rstrip("/")
    if not cleaned:
        return None
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return cleaned
    return None


def configured_origins(settings: Any) -> list[str]:
    found: list[str] = []
    for raw in (stored_public_base_url(settings), observed_home()):
        origin = _origin_ok(raw)
        if origin and origin not in found:
            found.append(origin)
    return found


def rp_id_for_origin(origin: str) -> str:
    parsed = urlsplit(origin)
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise PasskeyError("Passkeys need a household address that is a name, not a number.")
    return host


def resolve_ceremony_origin(request_origin: str, settings: Any) -> tuple[str, str]:
    """Return (origin, rp_id) when the browser origin is a configured address."""
    origin = _origin_ok(request_origin)
    allowed = configured_origins(settings)
    if not origin or origin not in allowed:
        raise PasskeyError("Passkeys only work on this household's configured address.")
    return origin, rp_id_for_origin(origin)


def passkeys_available(settings: Any) -> bool:
    if not bool(getattr(getattr(settings, "auth", None), "passkeys_enabled", True)):
        return False
    return bool(configured_origins(settings))


def _store_challenge(*, kind: str, challenge: bytes, origin: str, rp_id: str, user_id: str = "") -> str:
    token = secrets.token_urlsafe(24)
    now = time.time()
    with _LOCK:
        expired = [key for key, row in _CHALLENGES.items() if float(row["expires"]) < now]
        for key in expired:
            _CHALLENGES.pop(key, None)
        _CHALLENGES[token] = {
            "kind": kind,
            "challenge": challenge,
            "origin": origin,
            "rp_id": rp_id,
            "user_id": user_id,
            "expires": time.time() + CHALLENGE_TTL_SECONDS,
        }
    return token


def _take_challenge(token: str, *, kind: str) -> dict[str, Any]:
    with _LOCK:
        row = _CHALLENGES.pop(str(token or ""), None)
    if row is None or row["kind"] != kind or float(row["expires"]) < time.time():
        raise PasskeyError("That passkey request ran out. Try again.", 410)
    return row


def begin_registration(*, user_id: str, user_name: str, origin: str, rp_id: str, existing: list[bytes]) -> dict[str, Any]:
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=RP_NAME,
        user_name=user_name,
        user_id=user_id.encode("utf-8"),
        user_display_name=user_name,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            require_resident_key=True,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=cred_id) for cred_id in existing
        ],
    )
    token = _store_challenge(
        kind="register",
        challenge=options.challenge,
        origin=origin,
        rp_id=rp_id,
        user_id=user_id,
    )
    return {"challenge_id": token, "publicKey": options_to_json(options)}


def finish_registration(*, challenge_id: str, credential: dict[str, Any], user_id: str) -> dict[str, Any]:
    row = _take_challenge(challenge_id, kind="register")
    if row["user_id"] != user_id:
        raise PasskeyError("That passkey request is not for this account.", 403)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=row["challenge"],
            expected_rp_id=row["rp_id"],
            expected_origin=row["origin"],
        )
    except Exception as error:
        raise PasskeyError("That didn't finish. Nothing was saved; try again.") from error
    return {
        "credential_id": verified.credential_id,
        "public_key": verified.credential_public_key,
        "sign_count": int(verified.sign_count),
        "rp_id": row["rp_id"],
        "origin": row["origin"],
    }


def begin_login(*, origin: str, rp_id: str) -> dict[str, Any]:
    options = generate_authentication_options(
        rp_id=rp_id,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    token = _store_challenge(
        kind="login",
        challenge=options.challenge,
        origin=origin,
        rp_id=rp_id,
    )
    return {"challenge_id": token, "publicKey": options_to_json(options)}


def finish_login(
    *,
    challenge_id: str,
    credential: dict[str, Any],
    public_key: bytes,
    sign_count: int,
) -> dict[str, Any]:
    row = _take_challenge(challenge_id, kind="login")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=row["challenge"],
            expected_rp_id=row["rp_id"],
            expected_origin=row["origin"],
            credential_public_key=public_key,
            credential_current_sign_count=sign_count,
        )
    except Exception as error:
        raise PasskeyError("That passkey didn't match. Try again.", 401) from error
    new_count = int(verified.new_sign_count)
    if new_count < int(sign_count):
        raise PasskeyError("That passkey didn't match. Try again.", 401)
    return {"sign_count": new_count, "rp_id": row["rp_id"]}
