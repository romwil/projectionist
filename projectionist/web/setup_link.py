"""One-time setup token that only fills in household addresses.

The token is not a bearer and cannot mint a cookie. It lasts about ten
minutes, works once, and dies after use or expiry.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

SETUP_TOKEN_TTL_SECONDS = 10 * 60

_lock = threading.Lock()
# token_hash -> expires_at
_issued: dict[str, float] = {}


def reset_setup_tokens() -> None:
    with _lock:
        _issued.clear()


def _hash_token(token: str) -> str:
    from projectionist.web.session_tokens import resolve_session_secret

    return hmac.new(
        resolve_session_secret().encode("utf-8"),
        f"setup:{token}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def issue_setup_token() -> dict[str, Any]:
    token = secrets.token_urlsafe(24)
    expires_at = time.time() + SETUP_TOKEN_TTL_SECONDS
    with _lock:
        _issued[_hash_token(token)] = expires_at
    return {
        "token": token,
        "expires_at": int(expires_at),
        "expires_in": SETUP_TOKEN_TTL_SECONDS,
    }


def consume_setup_token(token: str) -> bool:
    cleaned = str(token or "").strip()
    if not cleaned:
        return False
    digest = _hash_token(cleaned)
    now = time.time()
    with _lock:
        expires_at = _issued.pop(digest, None)
    return expires_at is not None and expires_at >= now


def setup_link(origin: str, token: str) -> str:
    base = str(origin or "").strip().rstrip("/")
    if not base:
        return f"#setup={token}"
    return f"{base}/#setup={token}"
