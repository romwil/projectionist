"""One-time PKCE codes for the native sign-in sheet.

The system browser sheet returns only a callback URL. The page finishes with a
single-use code. The app redeems that code. The device credential is never in
a URL.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from typing import Any, Dict
from urllib.parse import urlencode

from projectionist.devices.native_login import NATIVE_OIDC_REDIRECT, parse_native_client
from projectionist.web.auth import _PKCE_CHALLENGE_RE, _PKCE_VERIFIER_RE, _pkce_s256

SHEET_TTL_SECONDS = 120

_LOCK = threading.Lock()
_CODES: dict[str, dict[str, Any]] = {}


class NativeSheetError(Exception):
    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def reset_native_sheet_codes() -> None:
    with _LOCK:
        _CODES.clear()


def _purge() -> None:
    now = time.time()
    expired = [key for key, row in _CODES.items() if float(row.get("expires_at") or 0) < now]
    for key in expired:
        _CODES.pop(key, None)


def issue_sheet_code(
    *,
    user_id: str,
    client: Dict[str, str],
    code_challenge: str,
    state: str = "",
) -> Dict[str, str]:
    challenge = str(code_challenge or "").strip()
    if _PKCE_CHALLENGE_RE.fullmatch(challenge) is None:
        raise NativeSheetError("That sign-in request is not valid.")
    parsed = parse_native_client(client)
    if parsed is None:
        raise NativeSheetError("client must be an object with kind and label")
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    with _LOCK:
        _purge()
        _CODES[digest] = {
            "expires_at": time.time() + SHEET_TTL_SECONDS,
            "user_id": user_id,
            "kind": parsed["kind"],
            "label": parsed["label"],
            "code_challenge": challenge,
        }
    query = {"code": raw}
    if state:
        query["state"] = str(state)[:128]
    return {
        "code": raw,
        "redirect": NATIVE_OIDC_REDIRECT + "?" + urlencode(query),
        "expires_in": str(SHEET_TTL_SECONDS),
    }


def redeem_sheet_code(*, code: str, code_verifier: str, client: Dict[str, str]) -> Dict[str, str]:
    verifier = str(code_verifier or "")
    if _PKCE_VERIFIER_RE.fullmatch(verifier) is None:
        raise NativeSheetError("That sign-in code is no longer valid.", 401)
    parsed = parse_native_client(client)
    if parsed is None:
        raise NativeSheetError("client must be an object with kind and label")
    digest = hashlib.sha256(str(code or "").encode("utf-8")).hexdigest()
    with _LOCK:
        _purge()
        row = _CODES.pop(digest, None)
    if row is None or float(row.get("expires_at") or 0) < time.time():
        raise NativeSheetError("That sign-in code is no longer valid.", 401)
    if not hmac.compare_digest(_pkce_s256(verifier), str(row.get("code_challenge") or "")):
        raise NativeSheetError("That sign-in code is no longer valid.", 401)
    if str(row.get("kind") or "") != parsed["kind"]:
        raise NativeSheetError("That sign-in code is no longer valid.", 401)
    return {
        "user_id": str(row["user_id"]),
        "kind": parsed["kind"],
        "label": parsed["label"],
    }
