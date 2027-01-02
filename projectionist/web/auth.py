"""Optional multi-user auth (inactive when features.multi_user_enabled=false).

Supports three authentication methods:
  - **Plex** — PIN-based OAuth flow via plex.tv (original, default).
  - **Local password** — simple username/password stored with salted HMAC hash.
  - **OIDC** — redirect-based OpenID Connect flow for identity providers
    common in homelabs (Authelia, Authentik, Keycloak, etc.).

All three methods produce the same signed session cookie; downstream
middleware is method-agnostic.
"""

from __future__ import annotations

import base64
import hashlib
import hmac as _hmac
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from projectionist.web.playback_prefs import default_playback_prefs, resolve_playback_prefs
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

import httpx
from fastapi import Depends, HTTPException, Request, Response
from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, JSONResponse

from projectionist.config_store import Settings, SettingsCorruptError, load_merged_settings
from projectionist.connectors.plex_account import (
    PLEX_PIN_CONFIRM_TIMEOUT_SECONDS,
    PLEX_PIN_POLL_TIMEOUT_SECONDS,
    create_plex_pin,
    fetch_plex_account,
    fetch_plex_pin,
    get_or_create_client_id,
)
from projectionist.connectors.seerr import SeerrClient
from projectionist.config_store import seerr_configuration_error
from projectionist.library.db import BOOTSTRAP_OWNER_ID, Database
from projectionist.web.rate_limit import enforce_household_limit, enforce_rate_limit
from projectionist.web.session_tokens import (
    DEFAULT_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    create_session_token,
    hash_session_jti,
    idle_seconds,
    parse_session_claims,
    session_is_idle,
    session_wants_renewal,
)

# Exhaustive unauthenticated handshake (ACTIVE_MODE). No /api/auth/ prefix.
# Keep docs/SECURITY.md, tests/test_api_authz.py, and the pentest allowlist in lockstep.
PUBLIC_HANDSHAKE_EXACT = frozenset(
    {
        ("GET", "/api/health"),
        ("GET", "/api/features"),
        ("GET", "/api/curators"),
        ("POST", "/api/access-requests"),
        ("GET", "/api/invites/validate"),
        ("POST", "/api/invites/redeem/local"),
        ("POST", "/api/auth/local/login"),
        ("POST", "/api/auth/passkey/login/begin"),
        ("POST", "/api/auth/passkey/login/finish"),
        ("POST", "/api/auth/plex/pin"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/auth/oidc/authorize"),
        ("POST", "/api/auth/oidc/authorize"),
        ("GET", "/api/auth/oidc/callback"),
        ("POST", "/api/auth/oidc/exchange"),
        ("POST", "/api/auth/native/exchange"),
        ("GET", "/api/mail/unsubscribe"),
        ("POST", "/api/mail/unsubscribe"),
        ("POST", "/api/devices/pair/issue"),
        ("POST", "/api/devices/pair/rotate"),
        ("POST", "/api/devices/setup/look"),
        ("POST", "/api/auth/device-code"),
        ("GET", "/api/auth/owner-code/step"),
        ("POST", "/api/auth/owner-code/step"),
        ("DELETE", "/api/auth/owner-code/step"),
    }
)
# Pending poll is a capability URL (unguessable id), same shape as the Plex PIN poll.
DEVICE_PAIR_PENDING_PATH = re.compile(r"^/api/devices/pair/pending/[A-Za-z0-9_-]+$")
# Browser code sign-in poll uses a 192-bit poll token in the path (never the 6-char code).
DEVICE_CODE_POLL_PATH = re.compile(r"^/api/auth/device-code/[A-Za-z0-9_-]+$")
# Playlist and segment URLs carry the session token in the path. Opening a
# session still needs a member credential. A missing or wrong token is 404
# from the route, not an anonymous library read.
ENGINE_SESSION_MEDIA_PATH = re.compile(r"^/api/playback/sessions/[^/]+/[^/]+/.+")
# Live Antenna playlists and segments: the per-viewer path token is the credential
# (same rule as the engine). Leave (POST) and tune still need a member session.
LIVE_OTA_STREAM_MEDIA_PATH = re.compile(r"^/api/live-ota/streams/[^/]+/[^/]+/[^/]+$")
LIBRARY_PLAYBACK_TOKEN_PATH = re.compile(
    r"^/api/library/playback/[^/]+/t/[^/]+/.+"
)
LIVE_CHANNELS_TOKEN_PATH = re.compile(
    r"^/api/live-channels/stream/[^/]+/t/[^/]+/.+"
)
WEATHER_TOKEN_PATH = re.compile(
    r"^/api/live/weather/t/[^/]+/(audio|image)/[^/]+$"
)
PLEX_PIN_POLL_PATH = re.compile(r"^/api/auth/plex/pin/\d+$")
PLEX_PIN_NONCE_COOKIE = "plex_pin_nonce"
PLEX_PIN_NONCE_HEADER = "x-projectionist-pin-nonce"
PLEX_PIN_NONCE_TTL_SECONDS = 1800
OIDC_EXCHANGE_TTL_SECONDS = 120
NATIVE_OIDC_APP_REDIRECT = "projectionist://auth/callback"
_PKCE_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43,128}$")
_PKCE_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
JOIN_LINK_DETAIL = (
    "An invite is required to join this household. Ask the household admin for a join link."
)

_pin_bindings_lock = threading.Lock()
_pin_bindings: Dict[str, Dict[str, Any]] = {}
_oidc_exchange_lock = threading.Lock()
_oidc_exchanges: Dict[str, Dict[str, Any]] = {}

logger = logging.getLogger(__name__)

UserRole = Literal["owner", "member"]

SETTINGS_CORRUPT_DETAIL = "Settings unreadable; restore settings.json from a backup"


def _data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/config"))


def _settings() -> Settings:
    return load_merged_settings(_data_dir())


@dataclass(frozen=True)
class CurrentUser:
    id: str
    display_name: str
    role: UserRole
    email: Optional[str] = None
    plex_user_id: Optional[str] = None
    seerr_user_id: Optional[int] = None
    avatar_url: Optional[str] = None
    preferred_name: Optional[str] = None
    ui_font_size: str = "medium"
    ui_theme: str = "system"
    is_youth: bool = False
    autoconfirm_adds: bool = False
    notification_email: Optional[str] = None
    notify_channel_inbox: bool = True
    notify_channel_email: bool = False
    newsletter_opt_in: bool = False
    nudge_opt_in: bool = False
    notify_channel_apprise: bool = False
    apprise_urls: Optional[str] = None
    weather_place: Optional[str] = None
    weather_lat: Optional[float] = None
    weather_lon: Optional[float] = None
    auth_method: str = "plex"
    has_password: bool = False
    default_page: str = "explore"
    play_through_just_for_me: bool = False
    playback: Optional[Dict[str, Any]] = None
    default_persona_id: Optional[str] = None

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "display_name": self.display_name,
            "preferred_name": self.preferred_name,
            "default_persona_id": self.default_persona_id,
            "curator_id": self.default_persona_id,
            "role": self.role,
            "email": self.email,
            "plex_user_id": self.plex_user_id,
            "seerr_user_id": self.seerr_user_id,
            "avatar_url": self.avatar_url,
            "ui_font_size": self.ui_font_size or "medium",
            "ui_theme": self.ui_theme or "system",
            "is_youth": self.is_youth,
            "autoconfirm_adds": self.autoconfirm_adds,
            "notification_email": self.notification_email,
            "notify_channel_inbox": self.notify_channel_inbox,
            "notify_channel_email": self.notify_channel_email,
            "newsletter_opt_in": self.newsletter_opt_in,
            "nudge_opt_in": self.nudge_opt_in,
            "notify_channel_apprise": self.notify_channel_apprise,
            "apprise_urls": self.apprise_urls,
            "weather_place": self.weather_place,
            "weather_lat": self.weather_lat,
            "weather_lon": self.weather_lon,
            "auth_method": self.auth_method,
            "has_password": bool(self.has_password),
            "default_page": self.default_page,
            "play_through_just_for_me": self.play_through_just_for_me,
            "playback": (
                dict(self.playback)
                if self.playback is not None
                else default_playback_prefs(is_youth=self.is_youth)
            ),
        }


_ROLE_RANK = {"member": 1, "owner": 2}


def row_to_current_user(row) -> CurrentUser:
    from projectionist.web.avatars import resolve_avatar_url

    keys = set(row.keys()) if hasattr(row, "keys") else set()
    avatar_url = None
    if "avatar_url" in keys and row["avatar_url"] is not None:
        avatar_url = str(row["avatar_url"])
    preferred_name = None
    if "preferred_name" in keys and row["preferred_name"] is not None:
        preferred_name = str(row["preferred_name"]).strip() or None
    ui_font_size = "medium"
    if "ui_font_size" in keys and row["ui_font_size"] is not None:
        cleaned = str(row["ui_font_size"]).strip().lower()
        if cleaned in {"small", "medium", "large"}:
            ui_font_size = cleaned
    ui_theme = "system"
    if "ui_theme" in keys and row["ui_theme"] is not None:
        cleaned_theme = str(row["ui_theme"]).strip().lower()
        if cleaned_theme in {"lights_up", "lights_down", "system"}:
            ui_theme = cleaned_theme
    is_youth = (
        bool(int(row["is_youth"])) if "is_youth" in keys and row["is_youth"] is not None else False
    )
    autoconfirm_adds = (
        not is_youth and "autoconfirm_adds" in keys and bool(int(row["autoconfirm_adds"] or 0))
    )
    notification_email = None
    if "notification_email" in keys and row["notification_email"] is not None:
        notification_email = str(row["notification_email"]).strip() or None
    notify_channel_inbox = True
    if "notify_channel_inbox" in keys and row["notify_channel_inbox"] is not None:
        notify_channel_inbox = bool(int(row["notify_channel_inbox"]))
    notify_channel_email = False
    if "notify_channel_email" in keys and row["notify_channel_email"] is not None:
        notify_channel_email = bool(int(row["notify_channel_email"]))
    newsletter_opt_in = False
    if "newsletter_opt_in" in keys and row["newsletter_opt_in"] is not None:
        newsletter_opt_in = bool(int(row["newsletter_opt_in"]))
    nudge_opt_in = False
    if "nudge_opt_in" in keys and row["nudge_opt_in"] is not None:
        nudge_opt_in = bool(int(row["nudge_opt_in"]))
    notify_channel_apprise = False
    if "notify_channel_apprise" in keys and row["notify_channel_apprise"] is not None:
        notify_channel_apprise = bool(int(row["notify_channel_apprise"]))
    apprise_urls = None
    if "apprise_urls" in keys and row["apprise_urls"] is not None:
        apprise_urls = str(row["apprise_urls"]).strip() or None
    weather_place = None
    weather_lat = None
    weather_lon = None
    if "weather_place" in keys and row["weather_place"] is not None:
        weather_place = str(row["weather_place"]).strip() or None
    if "weather_lat" in keys and row["weather_lat"] is not None:
        weather_lat = float(row["weather_lat"])
    if "weather_lon" in keys and row["weather_lon"] is not None:
        weather_lon = float(row["weather_lon"])
    auth_method = "plex"
    if "auth_method" in keys and row["auth_method"] is not None:
        auth_method = str(row["auth_method"])
    has_password = bool(str(row["password_hash"] or "")) if "password_hash" in keys else False
    # EXP-013: Explore is home; legacy "auto" surfaces as explore.
    default_page = "explore"
    if "default_page" in keys and row["default_page"] is not None:
        cleaned_default_page = str(row["default_page"]).strip().lower()
        if cleaned_default_page == "chat":
            default_page = "chat"
        elif cleaned_default_page in {"auto", "explore"}:
            default_page = "explore"
    play_through_just_for_me = (
        "play_through_just_for_me" in keys and bool(int(row["play_through_just_for_me"] or 0))
    )
    playback = resolve_playback_prefs(
        row["playback_prefs_json"] if "playback_prefs_json" in keys else None,
        is_youth=is_youth,
    )
    default_persona_id = None
    if "default_persona_id" in keys and row["default_persona_id"] is not None:
        default_persona_id = str(row["default_persona_id"]).strip() or None
    user_id = str(row["id"])
    return CurrentUser(
        id=user_id,
        display_name=str(row["display_name"] or "User"),
        role=str(row["role"]),  # type: ignore[arg-type]
        email=str(row["email"]) if row["email"] is not None else None,
        plex_user_id=str(row["plex_user_id"]) if row["plex_user_id"] is not None else None,
        auth_method=auth_method,
        has_password=has_password,
        default_page=default_page,
        seerr_user_id=int(row["seerr_user_id"]) if row["seerr_user_id"] is not None else None,
        avatar_url=resolve_avatar_url(user_id, avatar_url),
        preferred_name=preferred_name,
        ui_font_size=ui_font_size,
        ui_theme=ui_theme,
        is_youth=is_youth,
        autoconfirm_adds=autoconfirm_adds,
        notification_email=notification_email,
        notify_channel_inbox=notify_channel_inbox,
        notify_channel_email=notify_channel_email,
        newsletter_opt_in=newsletter_opt_in,
        nudge_opt_in=nudge_opt_in,
        notify_channel_apprise=notify_channel_apprise,
        apprise_urls=apprise_urls,
        weather_place=weather_place,
        weather_lat=weather_lat,
        weather_lon=weather_lon,
        play_through_just_for_me=play_through_just_for_me,
        playback=playback,
        default_persona_id=default_persona_id,
    )


def bootstrap_owner(db: Optional[Database] = None) -> CurrentUser:
    if db is not None:
        # Read first — avoid a write on every /api/features hit once owner exists.
        row = db.get_user(BOOTSTRAP_OWNER_ID)
        if row is None:
            db.ensure_bootstrap_owner()
            row = db.get_user(BOOTSTRAP_OWNER_ID)
        if row is not None:
            return row_to_current_user(row)
    return CurrentUser(id=BOOTSTRAP_OWNER_ID, display_name="Owner", role="owner")


# --- First-owner setup (review finding H2) ------------------------------------------
#
# When multi-user auth is enabled there is a window where the *first* account to
# log in claims the owner role. On a shared LAN a neighbor could race it. Rather
# than a claim code (which risks locking the operator out), Projectionist lets
# the owner credential be injected into the container via environment variables —
# a natural fit for an Unraid CA template field. When set, the owner account is
# seeded up front, so ownership is never up for grabs and the operator always
# holds the credential (no lockout). When unset, the first sign-in becomes owner
# only with the one-time claim in ``projectionist.web.owner_claim`` (SEC-008).
# A fresh install never reaches that path: the setup passcode lock serves only
# GET /api/health, GET /api/ready, and the lock page until
# PROJECTIONIST_OWNER_PASSWORD is entered, and the wizard creates the owner.
# Login cannot take the role by arriving first. If the owner is later gone,
# that same passcode reopens setup.

DEFAULT_OWNER_USERNAME = "owner"
MIN_OWNER_PASSWORD_LENGTH = 8


def resolve_owner_credentials() -> tuple[str, str]:
    """Return (username, password) for the env-injected owner.

    ``password`` is empty when ``PROJECTIONIST_OWNER_PASSWORD`` /
    ``CURATORX_OWNER_PASSWORD`` is not set. The password is never persisted in
    plaintext — only its salted hash lands in the users table when seeded.
    """
    from projectionist.envcompat import branded_env

    username = (branded_env("OWNER_USERNAME") or "").strip() or DEFAULT_OWNER_USERNAME
    password = branded_env("OWNER_PASSWORD") or ""
    return username, password


def env_owner_password_configured() -> bool:
    from projectionist.envcompat import branded_env

    return bool((branded_env("OWNER_PASSWORD") or "").strip())


def has_real_owner(db: Database) -> bool:
    """True when a non-bootstrap account already holds the owner role."""
    return _has_real_owner(db)


def seed_env_owner(db: Database) -> Optional[str]:
    """Ensure the env-injected owner account exists; return its user id or None.

    Idempotent and safe to call on every startup and whenever multi-user is
    enabled. Keeps the injected credential authoritative for the owner account
    (so rotating ``PROJECTIONIST_OWNER_PASSWORD`` and restarting resets the
    password — a recovery path that avoids lockout). Never clobbers a different
    existing owner.
    """
    username, password = resolve_owner_credentials()
    if not password:
        return None
    if len(password) < MIN_OWNER_PASSWORD_LENGTH:
        logger.warning(
            "PROJECTIONIST_OWNER_PASSWORD is set but shorter than %d characters; "
            "refusing to seed a weak owner.",
            MIN_OWNER_PASSWORD_LENGTH,
        )
        _record_env_owner_status(db, ENV_OWNER_STATUS_WEAK)
        return None
    from projectionist.web.passwords import is_common_password

    if is_common_password(password):
        logger.warning(
            "PROJECTIONIST_OWNER_PASSWORD is on the common-password list; refusing to seed it."
        )
        _record_env_owner_status(db, ENV_OWNER_STATUS_WEAK)
        return None

    existing = db.get_user_by_display_name(username)
    if existing is not None:
        user_id = str(existing["id"])
        is_owner = str(existing["role"]) == "owner"
        # Never promote a matching local user into a second owner — has_real_owner
        # must gate the promote path the same way it gates create.
        if not is_owner and has_real_owner(db):
            logger.warning(
                "PROJECTIONIST_OWNER_PASSWORD is set but a different owner already exists; "
                "skipping promote of '%s'.",
                username,
            )
            _record_env_owner_status(db, ENV_OWNER_STATUS_SKIPPED)
            return None
        changed = False
        if not is_owner:
            db.update_user_role(user_id, "owner")
            changed = True
        stored_hash = existing["password_hash"] if "password_hash" in existing.keys() else None
        if not _verify_password(password, str(stored_hash or "")):
            db.update_user_password(user_id, _hash_password(password))
            changed = True
            from projectionist import security_audit as sa

            sa.audit(db, sa.PASSWORD_RESET, actor_id=user_id, target_id=user_id, method="env")
        if changed:
            logger.info("Owner account '%s' updated from PROJECTIONIST_OWNER_PASSWORD.", username)
        _record_env_owner_status(db, "")
        return user_id

    if has_real_owner(db):
        logger.warning(
            "PROJECTIONIST_OWNER_PASSWORD is set but a different owner already exists; "
            "skipping seed of '%s'.",
            username,
        )
        _record_env_owner_status(db, ENV_OWNER_STATUS_SKIPPED)
        return None

    user_id = f"local-{secrets.token_hex(12)}"
    db.create_local_user(
        user_id=user_id,
        display_name=username,
        password_hash=_hash_password(password),
        role="owner",
    )
    logger.info("Seeded owner account '%s' from PROJECTIONIST_OWNER_PASSWORD.", username)
    _record_env_owner_status(db, "")
    return user_id


ENV_OWNER_STATUS_KEY = "env_owner_status"
ENV_OWNER_STATUS_SKIPPED = "skipped"
ENV_OWNER_STATUS_WEAK = "weak"


def _record_env_owner_status(db: Database, status: str) -> None:
    """Remember why the env owner was not applied, for Admin → Needs attention."""
    try:
        if str(db.get_config(ENV_OWNER_STATUS_KEY) or "") != status:
            db.set_config(ENV_OWNER_STATUS_KEY, status)
    except Exception:  # noqa: BLE001
        logger.debug("Could not record env owner status", exc_info=True)


def env_owner_status(db: Database) -> str:
    """``skipped`` / ``weak`` when the env owner password was set but not applied, else ""."""
    if not env_owner_password_configured():
        return ""
    try:
        return str(db.get_config(ENV_OWNER_STATUS_KEY) or "")
    except Exception:  # noqa: BLE001
        return ""


def _cookie_should_be_secure(request: Optional[Request]) -> bool:
    from projectionist.web.ingress import request_is_trusted_https

    return request_is_trusted_https(request)


def set_session_cookie(
    response: Response,
    user_id: str,
    request: Optional[Request] = None,
    db: Optional[Database] = None,
) -> None:
    session_epoch = 0
    ttl = DEFAULT_TTL_SECONDS
    if db is not None:
        row = db.get_user(user_id)
        if row is not None:
            session_epoch = _session_epoch_from_row(row)
            ttl = idle_seconds(str(row["role"] or ""))
    token = create_session_token(user_id, ttl_seconds=ttl, session_epoch=session_epoch)
    _write_session_cookie(response, token, ttl, request)
    if request is not None and db is not None:
        from projectionist.web.sign_in_notice import remember_browser_sign_in

        remember_browser_sign_in(db, request, user_id=user_id, token=token)


def _write_session_cookie(
    response: Response, token: str, ttl: int, request: Optional[Request]
) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=ttl,
        path="/",
        secure=_cookie_should_be_secure(request),
    )


_RENEWAL_SCOPE_KEY = "projectionist.session_renewal"


def _renewed_cookie_header(scope: Any, message: Any) -> Optional[bytes]:
    """The Set-Cookie that moves a used session's end, or None when there is nothing to move.

    It keeps the session's id, so signing out or removing the browser still ends every
    copy of it. A response that writes the session cookie itself (sign-in, sign-out,
    a password change) has the last word.
    """
    renewal = scope.get(_RENEWAL_SCOPE_KEY)
    if not renewal or int(message.get("status") or 0) == 401:
        return None
    own = f"{SESSION_COOKIE_NAME}=".encode()
    is_json = False
    for name, value in message.get("headers") or ():
        lowered = name.lower()
        if lowered == b"set-cookie" and value.startswith(own):
            return None
        if lowered == b"content-type":
            is_json = value.startswith(b"application/json")
        elif lowered == b"cache-control" and b"public" in value.lower():
            return None
    if not is_json:
        # Pictures and media can sit in a shared cache. A sign-in never may.
        return None
    carrier = Response()
    token = create_session_token(
        renewal["uid"],
        ttl_seconds=renewal["ttl"],
        session_epoch=renewal["sv"],
        jti=renewal["jti"] or None,
    )
    _write_session_cookie(carrier, token, renewal["ttl"], Request(scope))
    return carrier.headers["set-cookie"].encode("latin-1")


def clear_session_cookie(response: Response, request: Optional[Request] = None) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        secure=_cookie_should_be_secure(request),
    )


def is_public_handshake(method: str, path: str) -> bool:
    """Explicit method+path pairs reachable without a session (ACTIVE_MODE)."""
    cleaned = (path or "").split("?", 1)[0]
    key = (str(method or "GET").upper(), cleaned)
    if key in PUBLIC_HANDSHAKE_EXACT:
        return True
    if key[0] == "GET" and PLEX_PIN_POLL_PATH.match(cleaned):
        return True
    if key[0] == "GET" and DEVICE_PAIR_PENDING_PATH.match(cleaned):
        return True
    if key[0] == "GET" and DEVICE_CODE_POLL_PATH.match(cleaned):
        return True
    if key[0] == "GET" and ENGINE_SESSION_MEDIA_PATH.match(cleaned):
        return True
    if key[0] == "GET" and LIVE_OTA_STREAM_MEDIA_PATH.match(cleaned):
        return True
    if key[0] == "GET" and LIBRARY_PLAYBACK_TOKEN_PATH.match(cleaned):
        return True
    if key[0] == "GET" and LIVE_CHANNELS_TOKEN_PATH.match(cleaned):
        return True
    if key[0] == "GET" and WEATHER_TOKEN_PATH.match(cleaned):
        return True
    if cleaned.startswith("/api/webhooks/"):
        return True
    if cleaned.startswith("/mcp"):
        return True
    return False


def is_public_api_path(path: str, method: str = "GET") -> bool:
    """Back-compat wrapper; prefer ``is_public_handshake(method, path)``."""
    return is_public_handshake(method, path)


def _user_is_disabled(row) -> bool:
    keys = set(row.keys()) if hasattr(row, "keys") else set()
    if "disabled" not in keys or row["disabled"] is None:
        return False
    return bool(int(row["disabled"]))


def _session_epoch_from_row(row: Any) -> int:
    try:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        if "session_epoch" in keys and row["session_epoch"] is not None:
            return int(row["session_epoch"])
    except (TypeError, ValueError):
        return 0
    return 0


def _user_from_session(request: HTTPConnection, db: Database) -> Optional[CurrentUser]:
    return user_from_session_token(db, request.cookies.get(SESSION_COOKIE_NAME), request.scope)


def user_from_session_token(
    db: Database, token: Optional[str], scope: Optional[Any] = None
) -> Optional[CurrentUser]:
    """The member a session token stands for, or None. Every way in asks here, so a
    signed-out, disabled or unused session is refused everywhere alike."""
    if not token:
        return None
    claims = parse_session_claims(token)
    if not claims:
        return None
    user_id = str(claims["uid"])
    row = db.get_user(user_id)
    if row is None:
        return None
    if _user_is_disabled(row):
        return None
    if int(claims.get("sv") or 0) != _session_epoch_from_row(row):
        return None
    jti = str(claims.get("jti") or "")
    if jti and db.is_session_jti_revoked(hash_session_jti(jti)):
        return None
    role = str(row["role"] or "")
    if session_is_idle(claims, role):
        return None
    if scope is not None and session_wants_renewal(claims):
        scope[_RENEWAL_SCOPE_KEY] = {
            "uid": user_id, "jti": jti, "sv": int(claims.get("sv") or 0), "ttl": idle_seconds(role),
        }
    return row_to_current_user(row)


def _bearer_token(request: Request) -> Optional[str]:
    """Return the bearer credential, or an empty string when the scheme has no token."""
    raw = request.headers.get("authorization")
    if not raw:
        return None
    scheme, _, rest = raw.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return rest.strip()


def _user_from_device_bearer(db: Database, token: str) -> tuple[Optional[CurrentUser], Optional[str]]:
    """Map a device credential to the member who claimed that Apple TV.

    A revoked credential fails closed with plain language. An unknown bearer
    does not fall through to the session cookie.
    """
    from projectionist.devices.pairing import DEVICE_REVOKED_DETAIL, credential_status

    status, user_id = credential_status(db, token)
    if status == "revoked":
        return None, DEVICE_REVOKED_DETAIL
    if status != "active" or not user_id:
        return None, "Authentication required"
    row = db.get_user(user_id)
    if row is None or _user_is_disabled(row):
        return None, "Authentication required"
    return row_to_current_user(row), None


def resolve_request_user(
    request: Request, db: Database
) -> tuple[Optional[CurrentUser], Optional[str]]:
    """Cookie session, or the device bearer as that same member.

    Returns ``(user, failure_detail)``. ``failure_detail`` is set when a bearer
    was presented and rejected. No bearer falls through to ``curatorx_session``.
    """
    token = _bearer_token(request)
    if token is not None:
        if not token:
            return None, "Authentication required"
        user, failure = _user_from_device_bearer(db, token)
        if user is not None:
            from projectionist.devices.pairing import touch_device_seen
            from projectionist.web.visitor import asked_from

            touch_device_seen(db, token, asked_from=asked_from(request))
        return user, failure
    return _user_from_session(request, db), None


async def _perimeter_rejection_response(request: Request) -> Optional[Response]:
    """Return an early rejection/lock Response if the perimeter blocks ``request``, else None."""
    path = request.url.path
    method = request.method
    if path.startswith("/mcp"):
        return None

    # Health and ready never open the perimeter database. A contended library
    # file waits up to SQLITE_BUSY_TIMEOUT_MS (30s); health stays a liveness
    # answer, and ready does its own 100 ms probe in the handler. The setup
    # lock must not 404 ready: a fresh container still has to report whether
    # the database answers (CI smoke, PERF-007). Neither body is household data.
    if method == "GET" and path in {"/api/health", "/api/ready"}:
        return None

    from starlette.concurrency import run_in_threadpool

    from projectionist.web.setup_lock import (
        install_known_active,
        is_setup_lock_document,
        lock_page_html,
        passcode_configured,
        request_passes_setup_lock,
    )

    if not install_known_active():
        try:
            passed = await run_in_threadpool(request_passes_setup_lock, request)
        except Exception:
            logger.exception("auth middleware: database unavailable")
            if path == "/api/features":
                return None
            return JSONResponse({"detail": "Service unavailable"}, status_code=503)
        if not passed:
            if method == "POST" and path == "/api/setup/unlock":
                return None
            if is_setup_lock_document(method, path):
                return HTMLResponse(
                    lock_page_html(configured=passcode_configured()),
                    status_code=200,
                    headers={"Cache-Control": "no-store"},
                )
            return JSONResponse({"detail": "Not found"}, status_code=404)

    # Documents, assets, and the ready probe do not take the perimeter's
    # database connection once the install is past the setup lock. Ready does
    # its own 100 ms read-only probe in the handler.
    if (method == "GET" and path == "/api/ready") or not path.startswith("/api/"):
        return None

    from projectionist.web.ingress import (
        PROXY_UNKNOWN_DETAIL,
        WAN_INTERLOCK_DETAIL,
        proxy_unknown_blocks,
        wan_interlock_blocks,
    )
    from projectionist.web.jobs import get_job_manager
    from projectionist.web.setup_mode import (
        is_setup_mode,
        is_setup_public_path,
        setup_endpoint_locked,
    )

    def _open_perimeter():
        db = get_job_manager().db
        return db, is_setup_mode(db, request)

    try:
        db, setup = await run_in_threadpool(_open_perimeter)
    except Exception:
        logger.exception("auth middleware: database unavailable")
        if path == "/api/features":
            return None
        return JSONResponse({"detail": "Service unavailable"}, status_code=503)

    if setup:
        if not path.startswith("/api/"):
            return None
        if wan_interlock_blocks(request, multi_user_enabled=False):
            if path in {"/api/health", "/api/ready", "/api/features"}:
                return None
            return JSONResponse({"detail": WAN_INTERLOCK_DETAIL}, status_code=403)
        if is_setup_public_path(method, path, request):
            return None
        return JSONResponse({"detail": "Not found"}, status_code=404)

    if setup_endpoint_locked(path):
        return JSONResponse({"detail": "Not found"}, status_code=404)

    if path == "/api/guest/tour":
        return JSONResponse({"detail": "Not found"}, status_code=404)

    if not path.startswith("/api/"):
        return None

    try:
        settings = await run_in_threadpool(_settings)
    except SettingsCorruptError:
        return JSONResponse({"detail": SETTINGS_CORRUPT_DETAIL}, status_code=503)
    if not settings.features.multi_user_enabled:
        if wan_interlock_blocks(request, multi_user_enabled=False):
            if path in {"/api/health", "/api/ready", "/api/features"}:
                return None
            return JSONResponse({"detail": WAN_INTERLOCK_DETAIL}, status_code=403)
        if proxy_unknown_blocks(request) and path not in {"/api/health", "/api/ready", "/api/features"}:
            return JSONResponse({"detail": PROXY_UNKNOWN_DETAIL}, status_code=403)
        return None

    if is_public_handshake(method, path):
        return None

    user, failure = await run_in_threadpool(resolve_request_user, request, db)
    if user is None:
        if method == "POST" and path == "/api/auth/local/register":
            return JSONResponse({"detail": JOIN_LINK_DETAIL}, status_code=403)
        return JSONResponse(
            {"detail": failure or "Authentication required"},
            status_code=401,
        )
    return None


class MultiUserApiAuthMiddleware:
    """Pure ASGI household perimeter middleware (avoids BaseHTTPMiddleware disconnect crashes)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        rejected = await _perimeter_rejection_response(request)
        if rejected is not None:
            await rejected(scope, receive, send)
            return

        async def send_renewed(message) -> None:
            if message["type"] == "http.response.start":
                header = _renewed_cookie_header(scope, message)
                if header is not None:
                    message = {
                        **message,
                        "headers": [*(message.get("headers") or ()), (b"set-cookie", header)],
                    }
            await send(message)

        await self.app(scope, receive, send_renewed)


async def multi_user_api_auth_middleware(request: Request, call_next):
    """Household perimeter: setup passcode, SETUP_MODE, WAN, then session gate."""
    rejected = await _perimeter_rejection_response(request)
    if rejected is not None:
        return rejected
    return await call_next(request)


def get_current_user(request: Request, db: Optional[Database] = None) -> CurrentUser:
    settings = _settings()
    app_door = bool(getattr(request.state, "app_door", False))
    if not settings.features.multi_user_enabled and not app_door:
        return bootstrap_owner(db)
    if db is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    user, failure = resolve_request_user(request, db)
    if user is None:
        raise HTTPException(status_code=401, detail=failure or "Authentication required")
    return user


def try_get_current_user(request: Request, db: Optional[Database] = None) -> Optional[CurrentUser]:
    settings = _settings()
    app_door = bool(getattr(request.state, "app_door", False))
    if not settings.features.multi_user_enabled and not app_door:
        return bootstrap_owner(db)
    if db is None:
        return None
    user, _failure = resolve_request_user(request, db)
    return user


def get_current_user_dep(request: Request) -> CurrentUser:
    from projectionist.web.jobs import get_job_manager

    return get_current_user(request, get_job_manager().db)


COOKIE_ONLY_DETAIL = "Approving needs a browser sign-in. Open this on the web."
OWNER_COOKIE_DETAIL = "This needs a browser sign-in. Open this on the web."


def request_has_bearer(request: Request) -> bool:
    return _bearer_token(request) is not None


def require_cookie_session(request: Request) -> CurrentUser:
    """Owner settings, secret reveal, and device approval stay a browser session (SEC-052)."""
    if request_has_bearer(request):
        raise HTTPException(status_code=403, detail=COOKIE_ONLY_DETAIL)
    return get_current_user_dep(request)


def require_role(minimum_role: UserRole) -> Callable[..., CurrentUser]:
    def dependency(
        request: Request, user: CurrentUser = Depends(get_current_user_dep)
    ) -> CurrentUser:
        settings = _settings()
        if not settings.features.multi_user_enabled:
            return user
        if minimum_role == "owner" and request_has_bearer(request):
            raise HTTPException(status_code=403, detail=OWNER_COOKIE_DETAIL)
        if _ROLE_RANK.get(user.role, 0) < _ROLE_RANK.get(minimum_role, 99):
            raise HTTPException(status_code=403, detail=f"Requires {minimum_role} role")
        return user

    return dependency


def _plex_profile_fields(
    profile: dict[str, object],
) -> tuple[str, str, Optional[str], Optional[str]]:
    plex_user_id = str(profile.get("id") or profile.get("uuid") or "").strip()
    if not plex_user_id:
        raise HTTPException(status_code=400, detail="Plex account response missing user id")
    display_name = str(profile.get("title") or profile.get("username") or "Plex User").strip()
    email_raw = profile.get("email")
    email = str(email_raw).strip() if email_raw else None
    thumb_raw = profile.get("thumb")
    avatar_url = str(thumb_raw).strip() if thumb_raw else None
    return plex_user_id, display_name, email, avatar_url


def _bridge_seerr_on_login(
    settings: Settings,
    auth_token: str,
) -> tuple[Optional[int], Optional[int]]:
    if not settings.features.seerr_enabled or not settings.seerr.link_on_login:
        return None, None
    if seerr_configuration_error(settings):
        return None, None
    client = SeerrClient(settings.seerr.url, settings.seerr.api_key)
    payload = client.link_plex_user(auth_token)
    seerr_user_id = payload.get("id")
    permissions = payload.get("permissions")
    return (
        int(seerr_user_id) if seerr_user_id is not None else None,
        int(permissions) if permissions is not None else None,
    )


def _ensure_plex_login_enabled() -> Settings:
    settings = _settings()
    if not settings.features.multi_user_enabled:
        raise HTTPException(status_code=400, detail="Multi-user auth is not enabled")
    if not settings.auth.plex_login_enabled:
        raise HTTPException(status_code=400, detail="Plex login is not enabled")
    return settings


def _purge_expired_pin_bindings() -> None:
    now = time.time()
    with _pin_bindings_lock:
        expired = [
            key for key, value in _pin_bindings.items() if float(value.get("expires_at", 0)) < now
        ]
        for key in expired:
            _pin_bindings.pop(key, None)


def _presented_pin_nonce(request: Request) -> str:
    """Cookie for the browser, header for a native client. They must agree if both are sent."""
    header = (request.headers.get(PLEX_PIN_NONCE_HEADER) or "").strip()
    cookie = (request.cookies.get(PLEX_PIN_NONCE_COOKIE) or "").strip()
    if header and cookie and not _hmac.compare_digest(header, cookie):
        raise HTTPException(status_code=401, detail="Plex PIN session does not match")
    return header or cookie


def _clean_join_prefs(
    *,
    preferred_name: Optional[str] = None,
    curator_id: Optional[str] = None,
    ui_theme: Optional[str] = None,
) -> Dict[str, str]:
    prefs: Dict[str, str] = {}
    pref = str(preferred_name or "").strip()[:80]
    if pref:
        prefs["preferred_name"] = pref
    cur = str(curator_id or "").strip()[:64]
    if cur:
        prefs["curator_id"] = cur
    theme = str(ui_theme or "").strip().lower()
    if theme in {"lights_up", "lights_down", "system"}:
        prefs["ui_theme"] = theme
    return prefs


def _bind_pin_nonce(
    pin_id: int,
    response: Response,
    request: Request,
    *,
    invite_token: Optional[str] = None,
    native: Optional[Dict[str, str]] = None,
    join_prefs: Optional[Dict[str, str]] = None,
) -> str:
    """Bind a server-generated nonce. Native callers get it back in the body, not a cookie."""
    _purge_expired_pin_bindings()
    nonce = secrets.token_urlsafe(32)
    binding: Dict[str, Any] = {
        "pin_id": int(pin_id),
        "expires_at": time.time() + PLEX_PIN_NONCE_TTL_SECONDS,
        "consumed": False,
    }
    cleaned_invite = str(invite_token or "").strip()
    if cleaned_invite:
        binding["invite_token"] = cleaned_invite
    if join_prefs:
        binding["join_prefs"] = dict(join_prefs)
    if native is not None:
        binding["native"] = {"kind": native["kind"], "label": native["label"]}
    with _pin_bindings_lock:
        _pin_bindings[nonce] = binding
    if native is not None:
        return nonce
    response.set_cookie(
        key=PLEX_PIN_NONCE_COOKIE,
        value=nonce,
        httponly=True,
        samesite="lax",
        max_age=PLEX_PIN_NONCE_TTL_SECONDS,
        path="/",
        secure=_cookie_should_be_secure(request),
    )
    return nonce


def _require_pin_binding(
    pin_id: int, request: Request, *, consume: bool = False
) -> Tuple[Optional[str], Dict[str, str]]:
    """Validate PIN nonce; return optional (invite_token, join_prefs) stored on the binding."""
    nonce = _presented_pin_nonce(request)
    if not nonce:
        raise HTTPException(status_code=401, detail="Plex PIN session cookie missing")
    _purge_expired_pin_bindings()
    with _pin_bindings_lock:
        binding = _pin_bindings.get(nonce)
        if binding is None:
            raise HTTPException(status_code=401, detail="Plex PIN session expired")
        if int(binding.get("pin_id") or -1) != int(pin_id):
            raise HTTPException(status_code=403, detail="Plex PIN does not match login session")
        if binding.get("consumed"):
            raise HTTPException(status_code=409, detail="Plex PIN already consumed")
        invite_token = str(binding.get("invite_token") or "").strip() or None
        raw_prefs = binding.get("join_prefs")
        join_prefs = dict(raw_prefs) if isinstance(raw_prefs, dict) else {}
        if consume:
            binding["consumed"] = True
    return invite_token, join_prefs


def _require_pin_nonce(pin_id: int, request: Request, *, consume: bool = False) -> Optional[str]:
    """Validate PIN nonce; return optional invite_token stored on the binding."""
    invite_token, _prefs = _require_pin_binding(pin_id, request, consume=consume)
    return invite_token


def clear_pin_nonce_cookie(response: Response, request: Optional[Request] = None) -> None:
    response.delete_cookie(
        key=PLEX_PIN_NONCE_COOKIE,
        path="/",
        secure=_cookie_should_be_secure(request),
    )


def clear_pin_bindings() -> None:
    """Test helper."""
    with _pin_bindings_lock:
        _pin_bindings.clear()


def native_client_for_pin(pin_id: int, request: Request) -> Optional[Dict[str, str]]:
    """The native client bound to this PIN, if the caller is holding that nonce."""
    nonce = _presented_pin_nonce(request)
    if not nonce:
        return None
    with _pin_bindings_lock:
        binding = _pin_bindings.get(nonce)
        if binding is None or int(binding.get("pin_id") or -1) != int(pin_id):
            return None
        native = binding.get("native")
    if not isinstance(native, dict):
        return None
    kind = str(native.get("kind") or "")
    label = str(native.get("label") or "")
    if not kind:
        return None
    return {"kind": kind, "label": label}


def start_plex_pin_login(
    request: Request,
    response: Response,
    *,
    invite_token: Optional[str] = None,
    native: Optional[Dict[str, str]] = None,
    preferred_name: Optional[str] = None,
    curator_id: Optional[str] = None,
    ui_theme: Optional[str] = None,
) -> dict[str, object]:
    """Create a plex.tv PIN and auth URL for Overseerr-style sign-in."""
    enforce_rate_limit(request, bucket="auth_plex_pin_start", limit=10, window_seconds=60)
    enforce_household_limit(request, bucket="auth_plex_pin_start", limit=60, window_seconds=60)
    _ensure_plex_login_enabled()
    try:
        pin = create_plex_pin(get_or_create_client_id(_data_dir()))
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=502, detail=f"Could not start Plex login: {error}"
        ) from error
    join_prefs = _clean_join_prefs(
        preferred_name=preferred_name,
        curator_id=curator_id,
        ui_theme=ui_theme,
    )
    nonce = _bind_pin_nonce(
        int(pin["id"]),
        response,
        request,
        invite_token=invite_token,
        native=native,
        join_prefs=join_prefs or None,
    )
    payload: Dict[str, object] = {
        "id": pin["id"],
        "code": pin["code"],
        "auth_url": pin["auth_url"],
        "expires_in": pin.get("expires_in"),
        "expires_at": pin.get("expires_at"),
    }
    if native is not None:
        payload["pin_nonce"] = nonce
    return payload


def _plex_pin_check_still_pending(error: BaseException) -> bool:
    """A hung plex.tv status read is not a failed login. Keep polling.

    The message comes from our HTTP helper (sanitized URL, no auth token).
    """
    text = str(error).lower()
    return "timeout" in text or "timed out" in text


def _load_plex_pin_status(pin_id: int, client_id: str) -> Optional[Dict[str, Any]]:
    """One PIN status read. None means still waiting (including a short timeout)."""
    try:
        pin = fetch_plex_pin(
            int(pin_id),
            client_id,
            timeout=PLEX_PIN_POLL_TIMEOUT_SECONDS,
        )
    except Exception as error:  # noqa: BLE001
        if _plex_pin_check_still_pending(error):
            logger.debug("Plex PIN status check still waiting pin_id=%s", int(pin_id))
            return None
        raise HTTPException(
            status_code=502, detail=f"Could not check Plex login: {error}"
        ) from error
    if not isinstance(pin, dict):
        return None
    return pin


def _pin_auth_token(pin: Dict[str, Any]) -> str:
    return str(pin.get("authToken") or pin.get("auth_token") or "").strip()


_followup_threads_lock = threading.Lock()
_followup_threads: List[threading.Thread] = []


def finish_plex_login_followups(db: Database, user_id: str) -> None:
    """Avatar cache and watchlist pull after the household session is already issued."""
    settings = _settings()
    try:
        row = db.get_user(user_id)
        if row is not None:
            keys = set(row.keys()) if hasattr(row, "keys") else set()
            remote = str(row["avatar_url"] or "").strip() if "avatar_url" in keys else ""
            if remote.startswith(("http://", "https://")):
                from projectionist.web.avatars import cache_remote_avatar

                cached = cache_remote_avatar(user_id, remote)
                if cached:
                    db.update_user_profile(user_id, avatar_url=cached)
    except Exception:
        logger.debug("Could not cache Plex avatar after login", exc_info=True)
    try:
        from projectionist.watchlist.plex_sync import maybe_pull_on_login

        maybe_pull_on_login(db, settings, user_id=user_id)
    except Exception:
        logger.debug("Could not sync Plex watchlist after login", exc_info=True)


def schedule_plex_login_followups(db: Database, user_id: str) -> None:
    """Run login side effects off the PIN poll response."""
    thread = threading.Thread(
        target=finish_plex_login_followups,
        args=(db, str(user_id)),
        name="plex-login-followup",
        daemon=True,
    )
    with _followup_threads_lock:
        _followup_threads.append(thread)
    thread.start()


def join_plex_login_followups(timeout: float = 2.0) -> None:
    """Test helper: wait briefly so a follow-up thread is not still using the DB."""
    with _followup_threads_lock:
        threads = list(_followup_threads)
        _followup_threads.clear()
    for thread in threads:
        thread.join(timeout=timeout)


def poll_plex_pin_login(pin_id: int, request: Request, db: Database) -> Optional[CurrentUser]:
    """Poll plex.tv PIN once. Returns CurrentUser when authorized, else None.

    Login/join only. Does not bind Plex onto an existing local-password user —
    that is ``link_plex_identity``.

    A linked PIN returns as soon as plex.tv reports the auth token. Watchlist
    sync and avatar caching run after that, not inside this response.
    """
    enforce_rate_limit(request, bucket="auth_plex_pin_poll", limit=60, window_seconds=60)
    _ensure_plex_login_enabled()
    invite_token = _require_pin_nonce(pin_id, request, consume=False)
    client_id = get_or_create_client_id(_data_dir())
    pin = _load_plex_pin_status(int(pin_id), client_id)
    if pin is None:
        return None

    auth_token = _pin_auth_token(pin)
    if not auth_token:
        return None
    invite_token, join_prefs = _require_pin_binding(pin_id, request, consume=True)
    user = authenticate_plex_user(
        auth_token,
        db,
        invite_token=invite_token,
        defer_followups=True,
        request=request,
        preferred_name=join_prefs.get("preferred_name"),
        curator_id=join_prefs.get("curator_id"),
        ui_theme=join_prefs.get("ui_theme"),
    )
    schedule_plex_login_followups(db, user.id)
    return user


def peek_plex_pin_authorized(pin_id: int, request: Request) -> bool:
    """True when plex.tv has authorized this PIN. Never binds identity."""
    enforce_rate_limit(request, bucket="auth_plex_pin_status", limit=60, window_seconds=60)
    _ensure_plex_login_enabled()
    _require_pin_nonce(pin_id, request, consume=False)
    client_id = get_or_create_client_id(_data_dir())
    pin = _load_plex_pin_status(int(pin_id), client_id)
    if pin is None:
        return False
    return bool(_pin_auth_token(pin))


def link_plex_identity(
    *,
    pin_id: int,
    password: str,
    request: Request,
    db: Database,
    user: CurrentUser,
) -> CurrentUser:
    """Bind Plex onto the signed-in account. A password account confirms with its password."""
    enforce_rate_limit(request, bucket="auth_plex_link", limit=10, window_seconds=60)
    _ensure_plex_login_enabled()
    existing_token = db.get_user_plex_token_enc(user.id)
    if user.plex_user_id and existing_token:
        raise HTTPException(status_code=400, detail="This account is already linked to Plex")
    row = db.get_user(user.id)
    if row is None:
        raise HTTPException(status_code=404, detail="User not found")
    stored_hash = row["password_hash"] if "password_hash" in row.keys() else None
    if stored_hash:
        if not _verify_password(password, str(stored_hash)):
            raise HTTPException(status_code=401, detail="Invalid password")
    else:
        method = "plex"
        if "auth_method" in row.keys() and row["auth_method"]:
            method = str(row["auth_method"])
        if method not in {"oidc", "plex"}:
            raise HTTPException(
                status_code=400,
                detail="Link Plex needs the password for this account.",
            )

    _require_pin_nonce(pin_id, request, consume=False)
    client_id = get_or_create_client_id(_data_dir())
    try:
        pin = fetch_plex_pin(
            int(pin_id),
            client_id,
            timeout=PLEX_PIN_CONFIRM_TIMEOUT_SECONDS,
        )
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=502, detail=f"Could not check Plex login: {error}"
        ) from error
    auth_token = pin.get("authToken") or pin.get("auth_token")
    if not auth_token:
        raise HTTPException(status_code=409, detail="Plex PIN is not authorized yet")
    _require_pin_nonce(pin_id, request, consume=True)

    try:
        profile = fetch_plex_account(str(auth_token))
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=401, detail="Invalid Plex token") from error
    plex_user_id, _display_name, email, avatar_url = _plex_profile_fields(profile)
    picked = str(user.plex_user_id or db.linked_plex_user_id(user.id) or "").strip()
    if picked and picked != str(plex_user_id):
        from projectionist.linked_accounts import OWNER_PICK_DETAIL

        raise HTTPException(status_code=409, detail=OWNER_PICK_DETAIL)

    try:
        updated = db.bind_plex_user_id(
            user.id,
            plex_user_id=plex_user_id,
            email=email,
            avatar_url=avatar_url,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    try:
        from projectionist.watchlist.crypto import encrypt_plex_token
        from projectionist.watchlist.plex_sync import maybe_pull_on_login

        db.set_user_plex_token_enc(str(updated["id"]), encrypt_plex_token(str(auth_token)))
        maybe_pull_on_login(db, _settings(), user_id=str(updated["id"]))
    except Exception:
        logger.debug("Could not persist/sync Plex watchlist token after link", exc_info=True)
    try:
        from projectionist.watch_tracker.identity import sync_plex_watch_identities

        settings = _settings()
        sync_plex_watch_identities(
            db,
            plex_url=settings.plex_url,
            plex_token=settings.plex_token,
        )
    except Exception:
        logger.debug("Could not repair watch identities after Plex link", exc_info=True)
    return row_to_current_user_from_dict(updated)


def _has_real_owner(db: Database) -> bool:
    """True when a non-bootstrap owner exists (Plex / local / OIDC household owner)."""
    for user in db.list_users(limit=200):
        if user.get("role") != "owner":
            continue
        if str(user.get("id") or "") == BOOTSTRAP_OWNER_ID:
            continue
        return True
    return False


def _require_owner_claim(
    db: Database, request: Optional[Request], *, bound_claim_digest: Optional[str] = None
) -> None:
    """Fail closed unless ``request`` holds the one-time owner claim; consume it.

    ``bound_claim_digest`` is set for flows that arrive by a cross-site GET (the
    OIDC callback): the claim must also have been presented when that login
    started, so another person's IdP login can't spend this browser's claim.
    """
    from projectionist.web.owner_claim import (
        NO_OWNER_DETAIL,
        consume_owner_claim,
        presented_claim_digest,
        request_holds_owner_claim,
    )

    if not request_holds_owner_claim(db, request):
        logger.warning("First sign-in refused: no owner exists and no owner claim was presented.")
        raise HTTPException(status_code=403, detail=NO_OWNER_DETAIL)
    if bound_claim_digest is not None and not (
        bound_claim_digest
        and _hmac.compare_digest(bound_claim_digest, presented_claim_digest(request))
    ):
        logger.warning("First sign-in refused: the owner claim was not bound to this login.")
        raise HTTPException(status_code=403, detail=NO_OWNER_DETAIL)
    consume_owner_claim(db)


def authenticate_plex_user(
    auth_token: str,
    db: Database,
    *,
    invite_token: Optional[str] = None,
    defer_followups: bool = False,
    request: Optional[Request] = None,
    preferred_name: Optional[str] = None,
    curator_id: Optional[str] = None,
    ui_theme: Optional[str] = None,
) -> CurrentUser:
    settings = _ensure_plex_login_enabled()

    cleaned = str(auth_token or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="auth_token is required")

    try:
        profile = fetch_plex_account(cleaned)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=401, detail="Invalid Plex token") from error

    plex_user_id, display_name, email, avatar_url = _plex_profile_fields(profile)
    existing = db.get_user_by_plex_id(plex_user_id)
    invite_for_new = None
    if existing is not None:
        if _user_is_disabled(existing):
            raise HTTPException(status_code=403, detail="This account has been disabled")
        # Linked Plex says what they can play. A password or SSO account is not
        # opened by a Plex PIN, even when the owner matched that Plex user.
        method = "plex"
        if "auth_method" in existing.keys() and existing["auth_method"]:
            method = str(existing["auth_method"])
        if method in {"local", "oidc"}:
            raise HTTPException(
                status_code=403,
                detail="This account signs in with a password or household sign-in. Plex is linked for watch history.",
            )
        user_id = str(existing["id"])
        role = str(existing["role"])
    else:
        user_id = f"plex-{plex_user_id}"
        # No real owner yet (bootstrap-owner alone does not count): only a
        # holder of the one-time owner claim may take the role (SEC-008).
        if not _has_real_owner(db):
            _require_owner_claim(db, request)
            role = "owner"
            invite_for_new = None
        else:
            from projectionist.invites import assert_identity_not_denied, require_invite_or_open

            try:
                assert_identity_not_denied(db, email=email, plex_user_id=plex_user_id)
            except ValueError as error:
                raise HTTPException(status_code=403, detail=str(error)) from error

            try:
                invite_for_new = require_invite_or_open(
                    settings, db, raw_token=invite_token, method="plex"
                )
            except ValueError as error:
                detail = str(error) or JOIN_LINK_DETAIL
                if "invite" in detail.lower() or not invite_token:
                    detail = JOIN_LINK_DETAIL
                raise HTTPException(status_code=403, detail=detail) from error

            if invite_for_new is not None:
                role = str(invite_for_new["role"])
            else:
                role = "member"

    seerr_user_id: Optional[int] = None
    seerr_permissions: Optional[int] = None
    try:
        seerr_user_id, seerr_permissions = _bridge_seerr_on_login(settings, cleaned)
    except Exception:
        seerr_user_id = None
        seerr_permissions = None

    if existing is not None and seerr_user_id is None:
        if existing["seerr_user_id"] is not None:
            seerr_user_id = int(existing["seerr_user_id"])
        if existing["seerr_permissions"] is not None:
            seerr_permissions = int(existing["seerr_permissions"])

    # Prefer an existing local upload over re-pointing at a brittle Plex CDN URL.
    from projectionist.web.avatars import (
        cache_remote_avatar,
        find_local_avatar_file,
        local_avatar_api_path,
        resolve_avatar_url,
    )

    stored_avatar = avatar_url
    if find_local_avatar_file(user_id):
        stored_avatar = local_avatar_api_path(user_id)
    elif avatar_url and not defer_followups:
        cached = cache_remote_avatar(user_id, avatar_url)
        if cached:
            stored_avatar = cached

    if existing is None and invite_for_new is not None and role != "owner":
        from projectionist.invites import provision_from_invite

        try:
            provisioned = provision_from_invite(
                db,
                settings,
                invite=invite_for_new,
                method="plex",
                user_id=user_id,
                display_name=display_name,
                email=email,
                plex_user_id=plex_user_id,
                avatar_url=stored_avatar,
                seerr_user_id=seerr_user_id,
                seerr_permissions=seerr_permissions,
                preferred_name=preferred_name,
                curator_id=curator_id,
                ui_theme=ui_theme,
            )
            user_row = provisioned["user"]
        except ValueError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
    else:
        user_row = db.upsert_plex_user(
            user_id=user_id,
            display_name=display_name,
            email=email,
            plex_user_id=plex_user_id,
            role=role,
            avatar_url=stored_avatar,
            seerr_user_id=seerr_user_id,
            seerr_permissions=seerr_permissions,
        )
    try:
        from projectionist.watchlist.crypto import encrypt_plex_token
        from projectionist.watchlist.plex_sync import maybe_pull_on_login

        db.set_user_plex_token_enc(str(user_row["id"]), encrypt_plex_token(cleaned))
        # PIN login returns the session first; the poll schedules this itself.
        if not defer_followups:
            maybe_pull_on_login(db, settings, user_id=str(user_row["id"]))
    except Exception:
        logger.debug("Could not persist/sync Plex watchlist token", exc_info=True)
    resolved_avatar = resolve_avatar_url(str(user_row["id"]), user_row.get("avatar_url"))
    return CurrentUser(
        id=str(user_row["id"]),
        display_name=str(user_row["display_name"]),
        role=str(user_row["role"]),  # type: ignore[arg-type]
        email=user_row.get("email"),
        plex_user_id=user_row.get("plex_user_id"),
        seerr_user_id=user_row.get("seerr_user_id"),
        avatar_url=resolved_avatar,
        is_youth=bool(user_row.get("is_youth", False)),
        default_persona_id=user_row.get("default_persona_id"),
        auth_method=str(user_row.get("auth_method") or "plex"),
        has_password=bool(str(user_row.get("password_hash") or "")),
    )


def sync_user_seerr_from_token(user_id: str, auth_token: str, db: Database) -> dict[str, object]:
    settings = _settings()
    config_error = seerr_configuration_error(settings)
    if config_error:
        raise HTTPException(status_code=400, detail=config_error)
    row = db.get_user(user_id)
    if row is None:
        raise HTTPException(status_code=404, detail="User not found")
    client = SeerrClient(settings.seerr.url, settings.seerr.api_key)
    try:
        payload = client.link_plex_user(auth_token)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(error)) from error
    seerr_user_id = payload.get("id")
    if seerr_user_id is None:
        raise HTTPException(status_code=400, detail="Seerr did not return a user id")
    permissions = payload.get("permissions")
    return db.update_user_seerr(
        user_id,
        seerr_user_id=int(seerr_user_id),
        seerr_permissions=int(permissions) if permissions is not None else None,
    )


# ---------------------------------------------------------------------------
# Local password auth
# ---------------------------------------------------------------------------

_PASSWORD_HASH_ITERATIONS = 600_000
_PASSWORD_SALT_BYTES = 32


def _hash_password(password: str, salt: Optional[bytes] = None) -> str:
    """Derive a salted password hash using PBKDF2-HMAC-SHA256.

    Returns ``<hex-salt>$<hex-hash>`` — constant-time comparison is used on
    verification so timing attacks against the hash are not practical.
    """
    if salt is None:
        salt = secrets.token_bytes(_PASSWORD_SALT_BYTES)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PASSWORD_HASH_ITERATIONS,
    )
    return f"{salt.hex()}${derived.hex()}"


# Precomputed at import so unknown-user logins pay exactly one PBKDF2 (same as a
# known username with a bad password). Never used as a real credential.
_DUMMY_PASSWORD_HASH = _hash_password("!", salt=b"\x00" * _PASSWORD_SALT_BYTES)


def _verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of a password against a stored hash."""
    if "$" not in stored_hash:
        return False
    salt_hex, expected_hex = stored_hash.split("$", 1)
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PASSWORD_HASH_ITERATIONS,
    )
    return _hmac.compare_digest(derived.hex(), expected_hex)


def _ensure_local_login_enabled() -> Settings:
    settings = _settings()
    if not settings.features.multi_user_enabled:
        raise HTTPException(status_code=400, detail="Multi-user auth is not enabled")
    # An env-injected owner credential implies local login for that account, so
    # a bare Unraid CA setup (owner password only) works without also toggling
    # the local-login flag.
    if not settings.auth.local_login_enabled and not env_owner_password_configured():
        raise HTTPException(status_code=400, detail="Local password login is not enabled")
    return settings


def _count_local_users(db: Database) -> int:
    """Count users created via local-password auth (excludes bootstrap owner)."""
    users = db.list_users(limit=200)
    return sum(1 for u in users if u.get("auth_method") == "local")


def register_local_user(
    *,
    username: str,
    password: str,
    db: Database,
    requesting_user: Optional[CurrentUser] = None,
) -> CurrentUser:
    """Create a local-password account.

    Anonymous self-serve registration is closed. The owner account is created
    by the setup wizard (or ``PROJECTIONIST_OWNER_PASSWORD``). Further members
    join via invite. An authenticated owner may still mint a local account.
    """
    _ensure_local_login_enabled()

    username = username.strip()
    if not username or len(username) < 2:
        raise HTTPException(status_code=400, detail="Username must be at least 2 characters")
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    if requesting_user is None or requesting_user.role != "owner":
        raise HTTPException(
            status_code=403,
            detail="Local registration is disabled. Ask the household admin for a join link.",
        )

    from projectionist.web.passwords import password_rejection

    rejection = password_rejection(password)
    if rejection:
        raise HTTPException(status_code=400, detail=rejection)

    existing = db.get_user_by_display_name(username)
    if existing is not None:
        raise HTTPException(status_code=409, detail="Username already taken")

    role = "member"
    user_id = f"local-{secrets.token_hex(12)}"
    password_hash = _hash_password(password)

    user_row = db.create_local_user(
        user_id=user_id,
        display_name=username,
        password_hash=password_hash,
        role=role,
    )
    return row_to_current_user_from_dict(user_row)


def _note_login_failure(db: Database, *, username: str, address: str) -> None:
    """Count a failed local sign-in. A new lock is written for the owner."""
    import logging

    from projectionist import security_audit as sa
    from projectionist.web.account_throttle import account_throttle

    started = account_throttle.sign_in_failed(username, address=address)
    if started is None:
        return
    subject = " ".join(str(username or "").split())[:64]
    minutes = max(1, int(started / 60))
    sa.audit(
        db,
        sa.SIGN_IN_LOCKED,
        outcome="locked",
        kind="username",
        subject=subject,
        lock_minutes=minutes,
    )
    logging.getLogger(__name__).warning(
        "sign-in locked kind=username subject=%s minutes=%s",
        subject or "(blank)",
        minutes,
    )


def _row_text(row: Any, key: str) -> str:
    if key not in row.keys() or row[key] is None:
        return ""
    return str(row[key])


def _row_flag(row: Any, key: str) -> bool:
    if key not in row.keys() or row[key] is None:
        return False
    return bool(int(row[key]))


def _local_password_needs_code(row: Any) -> bool:
    """Owner passwords always need a sign-in code. A confirmed code stays required.

    Members need one when the owner turns that on for every local password.
    """
    if _row_flag(row, "totp_confirmed"):
        return True
    if str(row["role"] or "") == "owner":
        return True
    return bool(getattr(_settings().auth, "require_totp", False))


def _take_sign_in_code_reset(db: Database, user_id: str, code: str) -> bool:
    """The one-time code someone at the server made for this account (OPS-032)."""
    from projectionist import security_audit as sa
    from projectionist.sign_in_code import take_note

    if not take_note(_data_dir(), user_id, code):
        return False
    db.reset_user_totp(user_id)
    sa.audit(db, sa.SIGN_IN_CODE_RESET, target_id=user_id)
    return True


def authenticate_local_user(
    *,
    username: str,
    password: str,
    db: Database,
    request: Request,
    code: Optional[str] = None,
    reset_sign_in_code: bool = False,
) -> CurrentUser:
    """Validate credentials and return the authenticated user."""
    enforce_rate_limit(request, bucket="auth_local_login", limit=10, window_seconds=60)
    _ensure_local_login_enabled()

    from projectionist.web.account_throttle import (
        GENERIC_LOGIN_DETAIL,
        account_throttle,
    )
    from projectionist.web.owner_code import CODE_USED, seal, unseal
    from projectionist.web.rate_limit import limit_key
    from projectionist.web.visitor import identify
    from projectionist.web.totp import (
        SIGN_IN_CODE_INVALID,
        SignInCodeEnrollment,
        SignInCodeRequired,
        new_recovery_codes,
        new_secret,
        otpauth_uri,
        take_recovery_code,
        totp_step,
    )

    visitor = identify(request)
    address = limit_key(visitor.address)
    if account_throttle.sign_in_locked(username, address=address, outside=visitor.outside):
        _verify_password(password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(status_code=401, detail=GENERIC_LOGIN_DETAIL)

    row = db.get_user_by_display_name(username.strip())
    stored_hash = ""
    if row is not None:
        raw = row["password_hash"] if "password_hash" in row.keys() else None
        stored_hash = str(raw or "")
    dummy_or_missing = (
        row is None or _user_is_disabled(row) or not stored_hash or "$" not in stored_hash
    )
    if dummy_or_missing or not _verify_password(password, stored_hash):
        _note_login_failure(db, username=username, address=address)
        if dummy_or_missing:
            _verify_password(password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(status_code=401, detail=GENERIC_LOGIN_DETAIL)

    if row is None or not _local_password_needs_code(row):
        account_throttle.sign_in_worked(username, address=address)
        return row_to_current_user(row)

    user_id = str(row["id"])
    display_name = str(row["display_name"])
    confirmed = _row_flag(row, "totp_confirmed")
    active_secret = unseal(_row_text(row, "totp_secret"))
    pending = unseal(_row_text(row, "totp_pending_secret"))
    recovery = _row_text(row, "totp_recovery_hashes")
    submitted = str(code or "").strip()

    if confirmed and submitted and _take_sign_in_code_reset(db, user_id, submitted):
        confirmed, pending, submitted = False, "", ""

    if not confirmed:
        first = totp_step(pending, submitted) if pending and not reset_sign_in_code else None
        if first is not None:
            db.confirm_user_totp(user_id, step=first)
            account_throttle.sign_in_worked(username, address=address)
            return row_to_current_user(row)
        codes: List[str] = []
        if reset_sign_in_code or not pending:
            pending = new_secret()
            codes, hashes = new_recovery_codes()
            db.set_user_totp_pending(
                user_id,
                secret=seal(pending),
                recovery_hashes_json=hashes,
            )
        raise SignInCodeEnrollment(
            secret=pending,
            otpauth_uri=otpauth_uri(pending, display_name),
            recovery_codes=codes,
        )

    if not submitted:
        raise SignInCodeRequired()
    step = totp_step(active_secret, submitted)
    if step is not None:
        # Each code works once, here and for approving a device or finishing a sign-in.
        if not db.use_user_totp_step(user_id, step):
            raise HTTPException(status_code=401, detail=CODE_USED)
        account_throttle.sign_in_worked(username, address=address)
        return row_to_current_user(row)
    remaining = take_recovery_code(recovery, submitted)
    if remaining is not None and db.swap_user_recovery_hashes(user_id, old=recovery, new=remaining):
        account_throttle.sign_in_worked(username, address=address)
        return row_to_current_user(row)
    _note_login_failure(db, username=username, address=address)
    raise HTTPException(status_code=401, detail=SIGN_IN_CODE_INVALID)


def row_to_current_user_from_dict(d: dict) -> CurrentUser:
    """Build CurrentUser from a dict (as returned by db._row_to_user)."""
    font = str(d.get("ui_font_size") or "medium").strip().lower()
    if font not in {"small", "medium", "large"}:
        font = "medium"
    theme = str(d.get("ui_theme") or "system").strip().lower()
    if theme not in {"lights_up", "lights_down", "system"}:
        theme = "system"
    return CurrentUser(
        id=str(d["id"]),
        display_name=str(d.get("display_name") or "User"),
        role=str(d.get("role", "member")),  # type: ignore[arg-type]
        email=d.get("email"),
        plex_user_id=d.get("plex_user_id"),
        seerr_user_id=d.get("seerr_user_id"),
        avatar_url=d.get("avatar_url"),
        preferred_name=d.get("preferred_name"),
        ui_font_size=font,
        ui_theme=theme,
        is_youth=bool(d.get("is_youth", False)),
        autoconfirm_adds=bool(d.get("autoconfirm_adds", False))
        and not bool(d.get("is_youth", False)),
        weather_place=d.get("weather_place"),
        weather_lat=d.get("weather_lat"),
        weather_lon=d.get("weather_lon"),
        auth_method=str(d.get("auth_method") or "plex"),
        has_password=bool(str(d.get("password_hash") or "") or d.get("has_password")),
        default_page=(
            "chat"
            if str(d.get("default_page") or "").strip().lower() == "chat"
            else "explore"
        ),
        default_persona_id=(
            str(d.get("default_persona_id") or d.get("curator_id") or "").strip() or None
        ),
    )


# ---------------------------------------------------------------------------
# OIDC auth
# ---------------------------------------------------------------------------

_oidc_state_lock = threading.Lock()
_oidc_states: Dict[str, Dict[str, Any]] = {}
OIDC_STATE_TTL_SECONDS = 600


def _ensure_oidc_enabled() -> Settings:
    settings = _settings()
    if not settings.features.multi_user_enabled:
        raise HTTPException(status_code=400, detail="Multi-user auth is not enabled")
    if not settings.auth.oidc_enabled:
        raise HTTPException(status_code=400, detail="OIDC login is not enabled")
    if not settings.auth.oidc_issuer_url or not settings.auth.oidc_client_id:
        raise HTTPException(status_code=400, detail="OIDC is not fully configured")
    return settings


def _oidc_discovery_url(issuer: str) -> str:
    return issuer.rstrip("/") + "/.well-known/openid-configuration"


def _purge_expired_oidc_states() -> None:
    now = time.time()
    with _oidc_state_lock:
        expired = [k for k, v in _oidc_states.items() if float(v.get("expires_at", 0)) < now]
        for k in expired:
            _oidc_states.pop(k, None)


def clear_oidc_states() -> None:
    """Test helper."""
    with _oidc_state_lock:
        _oidc_states.clear()
    with _oidc_exchange_lock:
        _oidc_exchanges.clear()


@dataclass(frozen=True)
class NativeOidcRedirect:
    """Browser handoff to the allowlisted app scheme. The credential is not in the URL."""

    location: str


def _pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _purge_expired_oidc_exchanges() -> None:
    now = time.time()
    with _oidc_exchange_lock:
        expired = [
            key
            for key, value in _oidc_exchanges.items()
            if float(value.get("expires_at", 0)) < now
        ]
        for key in expired:
            _oidc_exchanges.pop(key, None)


def _begin_native_oidc_exchange(*, state: str, idp_code: str, state_data: Dict[str, Any]) -> NativeOidcRedirect:
    """Hold the IdP code and hand the app a single-use code on the allowlisted scheme."""
    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    native_raw = state_data.get("native")
    native = native_raw if isinstance(native_raw, dict) else {}
    record = {
        "expires_at": time.time() + OIDC_EXCHANGE_TTL_SECONDS,
        "idp_code": str(idp_code),
        "code_challenge": str(state_data.get("code_challenge") or ""),
        "native": {"kind": str(native.get("kind") or ""), "label": str(native.get("label") or "")},
        "invite_token": state_data.get("invite_token"),
        "owner_claim_digest": str(state_data.get("owner_claim_digest") or ""),
        "token_endpoint": state_data.get("token_endpoint", ""),
        "userinfo_endpoint": state_data.get("userinfo_endpoint", ""),
    }
    _purge_expired_oidc_exchanges()
    with _oidc_exchange_lock:
        _oidc_exchanges[digest] = record
    location = NATIVE_OIDC_APP_REDIRECT + "?" + urlencode({"code": raw, "state": state})
    return NativeOidcRedirect(location)


def start_oidc_authorize(
    request: Request,
    *,
    invite_token: Optional[str] = None,
    native: Optional[Dict[str, str]] = None,
    code_challenge: Optional[str] = None,
    code_challenge_method: Optional[str] = None,
    preferred_name: Optional[str] = None,
    curator_id: Optional[str] = None,
    ui_theme: Optional[str] = None,
) -> dict[str, str]:
    """Build the OIDC authorization redirect URL with a CSRF state parameter."""
    enforce_rate_limit(request, bucket="auth_oidc_start", limit=10, window_seconds=60)
    enforce_household_limit(request, bucket="auth_oidc_start", limit=60, window_seconds=60)
    settings = _ensure_oidc_enabled()

    discovery_url = _oidc_discovery_url(settings.auth.oidc_issuer_url)
    try:
        disc = httpx.get(discovery_url, timeout=10).json()
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=502,
            detail=f"Could not fetch OIDC discovery document: {error}",
        ) from error

    authorization_endpoint = disc.get("authorization_endpoint", "")
    if not authorization_endpoint:
        raise HTTPException(status_code=502, detail="OIDC discovery missing authorization_endpoint")

    state = secrets.token_urlsafe(32)
    _purge_expired_oidc_states()
    state_payload: Dict[str, Any] = {
        "expires_at": time.time() + OIDC_STATE_TTL_SECONDS,
        "token_endpoint": disc.get("token_endpoint", ""),
        "userinfo_endpoint": disc.get("userinfo_endpoint", ""),
    }
    cleaned_invite = str(invite_token or "").strip()
    if cleaned_invite:
        state_payload["invite_token"] = cleaned_invite
    join_prefs = _clean_join_prefs(
        preferred_name=preferred_name,
        curator_id=curator_id,
        ui_theme=ui_theme,
    )
    if join_prefs:
        state_payload["join_prefs"] = join_prefs
    if native is not None:
        method = str(code_challenge_method or "").strip() or "S256"
        challenge = str(code_challenge or "").strip()
        if method != "S256" or _PKCE_CHALLENGE_RE.fullmatch(challenge) is None:
            raise HTTPException(
                status_code=400,
                detail="Native sign-in requires PKCE S256 (code_challenge)",
            )
        state_payload["native"] = {"kind": native["kind"], "label": native["label"]}
        state_payload["code_challenge"] = challenge
    from projectionist.web.owner_claim import presented_claim_digest

    state_payload["owner_claim_digest"] = presented_claim_digest(request)
    with _oidc_state_lock:
        _oidc_states[state] = state_payload

    redirect_uri = settings.auth.oidc_redirect_uri or ""
    params = (
        f"?response_type=code"
        f"&client_id={quote(str(settings.auth.oidc_client_id), safe='')}"
        f"&redirect_uri={quote(redirect_uri, safe='')}"
        f"&scope=openid%20profile%20email"
        f"&state={quote(state, safe='')}"
    )
    if native is not None:
        params += (
            f"&code_challenge={quote(str(state_payload['code_challenge']), safe='')}"
            f"&code_challenge_method=S256"
        )
    return {"authorize_url": authorization_endpoint + params, "state": state}


def handle_oidc_callback(
    *,
    code: str,
    state: str,
    db: Database,
    request: Request,
) -> CurrentUser | NativeOidcRedirect:
    """Exchange the authorization code for tokens, or hand a native client a one-time code."""
    enforce_rate_limit(request, bucket="auth_oidc_callback", limit=10, window_seconds=60)
    _ensure_oidc_enabled()

    _purge_expired_oidc_states()
    with _oidc_state_lock:
        state_data = _oidc_states.pop(state, None)

    if state_data is None:
        raise HTTPException(status_code=401, detail="Invalid or expired OIDC state")

    if state_data.get("native"):
        if not str(state_data.get("token_endpoint") or "").strip():
            raise HTTPException(status_code=502, detail="OIDC token endpoint unknown")
        if not str(code or "").strip():
            raise HTTPException(status_code=400, detail="OIDC callback is missing a code")
        return _begin_native_oidc_exchange(state=state, idp_code=code, state_data=state_data)

    return _complete_oidc_login(code=code, state_data=state_data, db=db, request=request)


def exchange_native_oidc(
    *,
    code: str,
    code_verifier: str,
    client: Dict[str, str],
    db: Database,
    request: Request,
) -> CurrentUser:
    """Turn a single-use app code plus PKCE verifier into a household user.

    The caller mints the device credential. This function does not set a cookie.
    """
    enforce_rate_limit(request, bucket="auth_oidc_exchange", limit=10, window_seconds=60)
    _ensure_oidc_enabled()
    verifier = str(code_verifier or "")
    if _PKCE_VERIFIER_RE.fullmatch(verifier) is None:
        raise HTTPException(status_code=401, detail="That sign-in code is no longer valid")
    digest = hashlib.sha256(str(code or "").encode("utf-8")).hexdigest()
    _purge_expired_oidc_exchanges()
    with _oidc_exchange_lock:
        record = _oidc_exchanges.pop(digest, None)
    if record is None or float(record.get("expires_at") or 0) < time.time():
        raise HTTPException(status_code=401, detail="That sign-in code is no longer valid")
    expected = str(record.get("code_challenge") or "")
    if not _hmac.compare_digest(_pkce_s256(verifier), expected):
        raise HTTPException(status_code=401, detail="That sign-in code is no longer valid")
    native_raw = record.get("native")
    native = native_raw if isinstance(native_raw, dict) else {}
    if str(native.get("kind") or "") != client["kind"]:
        raise HTTPException(status_code=401, detail="That sign-in code is no longer valid")
    return _complete_oidc_login(
        code=str(record.get("idp_code") or ""),
        state_data=record,
        db=db,
        request=request,
        code_verifier=verifier,
    )


def _complete_oidc_login(
    *,
    code: str,
    state_data: Dict[str, Any],
    db: Database,
    request: Request,
    code_verifier: Optional[str] = None,
) -> CurrentUser:
    """Exchange an IdP code and resolve the household user. No session cookie."""
    settings = _ensure_oidc_enabled()
    token_endpoint = state_data.get("token_endpoint", "")
    userinfo_endpoint = state_data.get("userinfo_endpoint", "")
    invite_token = str(state_data.get("invite_token") or "").strip() or None

    if not token_endpoint:
        raise HTTPException(status_code=502, detail="OIDC token endpoint unknown")

    redirect_uri = settings.auth.oidc_redirect_uri or ""
    token_form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": settings.auth.oidc_client_id,
        "client_secret": settings.auth.oidc_client_secret,
    }
    if code_verifier:
        token_form["code_verifier"] = code_verifier
    try:
        token_resp = httpx.post(
            token_endpoint,
            data=token_form,
            timeout=10,
        )
        token_resp.raise_for_status()
        token_data = token_resp.json()
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="OIDC token exchange failed") from error

    access_token = token_data.get("access_token", "")
    if not access_token:
        raise HTTPException(status_code=502, detail="OIDC token response missing access_token")

    if not userinfo_endpoint:
        raise HTTPException(status_code=502, detail="OIDC userinfo endpoint unknown")

    try:
        userinfo_resp = httpx.get(
            userinfo_endpoint,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
        userinfo_resp.raise_for_status()
        userinfo = userinfo_resp.json()
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Failed to fetch OIDC user info") from error

    sub = str(userinfo.get("sub") or "").strip()
    if not sub:
        raise HTTPException(status_code=502, detail="OIDC user info missing sub claim")

    display_name = str(
        userinfo.get("preferred_username") or userinfo.get("name") or userinfo.get("email") or sub
    ).strip()
    email = userinfo.get("email")
    email_str = str(email) if email else None

    existing = db.get_user_by_oidc_sub(sub)
    if existing is not None:
        if _user_is_disabled(existing):
            raise HTTPException(status_code=403, detail="This account has been disabled")
        return row_to_current_user(existing)

    from projectionist.invites import (
        assert_identity_not_denied,
        provision_from_invite,
        require_invite_or_open,
    )

    if db.count_users_with_role("owner") == 0 or not _has_real_owner(db):
        _require_owner_claim(
            db, request, bound_claim_digest=str(state_data.get("owner_claim_digest") or "")
        )
        user_row = db.upsert_oidc_user(
            oidc_sub=sub,
            display_name=display_name,
            email=email_str,
            role="owner",
        )
        return row_to_current_user_from_dict(user_row)

    try:
        assert_identity_not_denied(db, email=email_str, oidc_sub=sub)
    except ValueError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error

    try:
        invite_for_new = require_invite_or_open(settings, db, raw_token=invite_token, method="oidc")
    except ValueError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error

    if invite_for_new is not None:
        raw_prefs = state_data.get("join_prefs")
        join_prefs = raw_prefs if isinstance(raw_prefs, dict) else {}
        try:
            provisioned = provision_from_invite(
                db,
                settings,
                invite=invite_for_new,
                method="oidc",
                user_id=f"oidc-{sub}",
                display_name=display_name,
                email=email_str,
                oidc_sub=sub,
                preferred_name=join_prefs.get("preferred_name"),
                curator_id=join_prefs.get("curator_id"),
                ui_theme=join_prefs.get("ui_theme"),
            )
            return row_to_current_user_from_dict(provisioned["user"])
        except ValueError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error

    user_row = db.upsert_oidc_user(
        oidc_sub=sub,
        display_name=display_name,
        email=email_str,
        role="member",
    )
    return row_to_current_user_from_dict(user_row)


def sign_in_public(settings: Settings, request: Optional[Request] = None) -> Dict[str, Any]:
    """Methods a sign-in screen may offer before anyone is signed in."""
    return {
        "methods": available_auth_methods(settings, request),
        "access_requests_open": bool(
            getattr(settings.features, "access_requests_enabled", True)
        ),
    }


def available_auth_methods(settings: Settings, request: Optional[Request] = None) -> List[str]:
    """Return the list of configured auth methods for the features endpoint."""
    methods: List[str] = []
    from projectionist.identity.passkeys import passkeys_available

    if passkeys_available(settings):
        host = ""
        if request is not None:
            host = str(getattr(request.url, "hostname", "") or "")
        offer = True
        if host:
            import ipaddress

            try:
                ipaddress.ip_address(host)
                offer = False
            except ValueError:
                offer = True
        if offer:
            methods.append("passkey")
    if settings.auth.plex_login_enabled:
        methods.append("plex")
    if settings.auth.local_login_enabled:
        methods.append("local")
    if (
        settings.auth.oidc_enabled
        and settings.auth.oidc_issuer_url
        and settings.auth.oidc_client_id
    ):
        methods.append("oidc")
    return methods
