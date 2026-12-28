"""Signed session cookies for optional multi-user auth."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Optional

SESSION_COOKIE_NAME = "curatorx_session"
DEFAULT_TTL_SECONDS = 30 * 86400
# A browser nobody uses signs out by itself (SEC-055). Using it moves the end.
OWNER_IDLE_SECONDS = 7 * 86400
RENEW_AFTER_SECONDS = 3600
DEV_SESSION_SECRET = "curatorx-dev-session-secret"
SESSION_SECRET_FILENAME = "session_secret"
_ENV_SESSION_SECRET = "PROJECTIONIST_SESSION_SECRET"

logger = logging.getLogger(__name__)

_cached_secret: Optional[str] = None


def _data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/config"))


def session_secret_path(data_dir: Optional[Path] = None) -> Path:
    return (data_dir or _data_dir()) / SESSION_SECRET_FILENAME


def _env_secret() -> str:
    from projectionist.envcompat import resolve_env

    return (resolve_env(_ENV_SESSION_SECRET) or "").strip()


def is_dev_session_secret(value: str) -> bool:
    return (value or "").strip() == DEV_SESSION_SECRET


def has_usable_session_secret(data_dir: Optional[Path] = None) -> bool:
    """True when a non-default secret is available via env or persisted file.

    An environment value equal to the public development default is never usable,
    even if a stronger file exists — set a real env secret or unset the env var.
    """
    env = _env_secret()
    if env:
        return not is_dev_session_secret(env)
    path = session_secret_path(data_dir)
    if not path.is_file():
        return False
    try:
        stored = path.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return bool(stored) and not is_dev_session_secret(stored)


def resolve_session_secret(data_dir: Optional[Path] = None, *, persist: bool = True) -> str:
    """Return a cryptographically strong session secret.

    Prefer ``PROJECTIONIST_SESSION_SECRET`` (or legacy ``CURATORX_SESSION_SECRET``)
    when set to a non-default value, else a persisted ``session_secret`` file under
    DATA_DIR, else generate and persist one. Never returns the public development
    default.
    """
    global _cached_secret
    if _cached_secret and not is_dev_session_secret(_cached_secret):
        env = _env_secret()
        if not env or env == _cached_secret:
            return _cached_secret

    root = data_dir or _data_dir()
    env = _env_secret()
    if env and not is_dev_session_secret(env):
        _cached_secret = env
        return env

    path = session_secret_path(root)
    if path.is_file():
        try:
            stored = path.read_text(encoding="utf-8").strip()
        except OSError:
            stored = ""
        if stored and not is_dev_session_secret(stored):
            _cached_secret = stored
            return stored

    if not persist:
        raise RuntimeError("No usable CuratorX session secret configured")

    secret = secrets.token_urlsafe(48)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(secret + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    logger.info("Generated session secret at %s", path)
    _cached_secret = secret
    return secret


def ensure_session_secret(data_dir: Optional[Path] = None) -> str:
    """Bootstrap a persisted session secret on first boot / startup."""
    return resolve_session_secret(data_dir, persist=True)


def clear_session_secret_cache() -> None:
    """Test helper: drop in-process secret cache."""
    global _cached_secret
    _cached_secret = None


def _secret() -> bytes:
    return resolve_session_secret().encode("utf-8")


def idle_seconds(role: str) -> int:
    """How long a browser stays signed in without being used."""
    return OWNER_IDLE_SECONDS if str(role or "") == "owner" else DEFAULT_TTL_SECONDS


def session_is_idle(claims: dict, role: str) -> bool:
    """True when this account's browser has gone unused too long.

    Read from when the token was made and not only from its own end, so someone
    who becomes an owner gets the shorter limit too. A token from before this
    rule has no such time; it keeps its own end until it is used once.
    """
    issued = claims.get("iat")
    return issued is not None and time.time() - float(issued) >= idle_seconds(role)


def session_wants_renewal(claims: dict) -> bool:
    issued = claims.get("iat")
    return issued is None or time.time() - float(issued) >= RENEW_AFTER_SECONDS


def create_session_token(
    user_id: str,
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    session_epoch: int = 0,
    jti: Optional[str] = None,
) -> str:
    now = time.time()
    payload = {
        "uid": user_id,
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": jti or secrets.token_urlsafe(16),
        "sv": int(session_epoch),
    }
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    sig = hmac.new(_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def hash_session_jti(jti: str) -> str:
    """SHA-256 hex of a session jti for the revocation table (never store raw jti)."""
    return hashlib.sha256(str(jti).encode("utf-8")).hexdigest()


def parse_session_claims(token: str) -> Optional[dict]:
    """Return ``{uid, jti, sv, exp, iat}`` when HMAC and expiry are valid."""
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    expected = hmac.new(_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(body.encode("utf-8")).decode("utf-8"))
    except (json.JSONDecodeError, ValueError):
        return None
    user_id = payload.get("uid")
    exp = payload.get("exp")
    if not user_id or not isinstance(exp, (int, float)) or float(exp) < time.time():
        return None
    jti = payload.get("jti")
    issued = payload.get("iat")
    try:
        session_epoch = int(payload.get("sv") or 0)
    except (TypeError, ValueError):
        session_epoch = 0
    return {
        "uid": str(user_id),
        "jti": str(jti) if jti else "",
        "sv": session_epoch,
        "exp": float(exp),
        "iat": float(issued) if isinstance(issued, (int, float)) else None,
    }


def parse_session_token(token: str) -> Optional[str]:
    claims = parse_session_claims(token)
    if not claims:
        return None
    return str(claims["uid"])
