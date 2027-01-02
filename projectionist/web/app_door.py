"""App door: a separate ASGI app for native clients (SEC-036b).

The user door stays ``projectionist.web.app:app``. This app serves only the
allow-list below. Cookies are ignored and none are set. Single-owner mode
does not open it. The listener stays off until the owner turns it on.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from collections.abc import MutableMapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from projectionist.web.auth import (
    DEVICE_PAIR_PENDING_PATH,
    ENGINE_SESSION_MEDIA_PATH,
    LIBRARY_PLAYBACK_TOKEN_PATH,
    LIVE_CHANNELS_TOKEN_PATH,
    LIVE_OTA_STREAM_MEDIA_PATH,
    WEATHER_TOKEN_PATH,
    _bearer_token,
    _user_from_device_bearer,
)
from projectionist.web.client_contract import CLIENT_ROUTES, iter_api_routes
from projectionist.web.visitor import PeerMiddleware, identify

DEFAULT_APP_DOOR_PORT = 8789

# Sign-in, invites, access requests, the owner-code step, and tokenless
# player URLs stay on the user door.
_USER_DOOR_ONLY: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/auth/plex/pin"),
        ("GET", "/api/auth/plex/pin/{pin_id}"),
        ("POST", "/api/auth/local/login"),
        ("POST", "/api/auth/local/register"),
        ("GET", "/api/auth/oidc/authorize"),
        ("POST", "/api/auth/oidc/authorize"),
        ("GET", "/api/auth/oidc/callback"),
        ("POST", "/api/auth/oidc/exchange"),
        ("POST", "/api/auth/native/exchange"),
        ("POST", "/api/auth/native/sheet/finish"),
        ("POST", "/api/auth/owner-code/step"),
        ("GET", "/api/invites/validate"),
        ("POST", "/api/invites/redeem/local"),
        ("POST", "/api/access-requests"),
        ("GET", "/api/library/playback/{session_id}/index.m3u8"),
        ("GET", "/api/library/playback/{session_id}/master.m3u8"),
        ("GET", "/api/library/playback/{session_id}/{path:path}"),
        ("GET", "/api/live/weather/audio/{name}"),
        ("GET", "/api/live/weather/image/{image_id}"),
    }
)

# Pairing issue/rotate/pending and path-token media need no bearer.
APP_DOOR_OPEN: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/devices/pair/issue"),
        ("POST", "/api/devices/pair/rotate"),
        ("GET", "/api/devices/pair/pending/{pending_id}"),
        ("POST", "/api/devices/setup/look"),
        ("GET", "/api/playback/sessions/{session_id}/{token}/{asset_path:path}"),
        ("GET", "/api/library/playback/{session_id}/t/{token}/{path:path}"),
        ("GET", "/api/live-channels/stream/{channel_id}/t/{token}/{path:path}"),
        ("GET", "/api/live/weather/t/{token}/audio/{name}"),
        ("GET", "/api/live/weather/t/{token}/image/{image_id}"),
        ("GET", "/api/live-ota/streams/{stream_id}/{token}/{name}"),
    }
)


def app_door_routes() -> frozenset[tuple[str, str]]:
    """Allow-list for the app door. Not a copy of ``CLIENT_ROUTES``."""
    kept = {pair for pair in CLIENT_ROUTES if pair not in _USER_DOOR_ONLY}
    kept.update(APP_DOOR_OPEN)
    return frozenset(kept)


APP_DOOR_ROUTES: frozenset[tuple[str, str]] = app_door_routes()


def _template_regex(path: str) -> re.Pattern[str]:
    parts: list[str] = []
    for chunk in path.split("/"):
        if chunk.startswith("{") and chunk.endswith(":path}"):
            parts.append(".+")
        elif chunk.startswith("{") and chunk.endswith("}"):
            parts.append("[^/]+")
        else:
            parts.append(re.escape(chunk))
    return re.compile("^" + "/".join(parts) + "$")


_ROUTE_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = tuple(
    (method, _template_regex(path), path) for method, path in sorted(APP_DOOR_ROUTES)
)


def match_app_door_route(method: str, path: str) -> str | None:
    cleaned = (path or "").split("?", 1)[0]
    verb = str(method or "GET").upper()
    for allowed_method, pattern, _template in _ROUTE_PATTERNS:
        if allowed_method == verb and pattern.match(cleaned):
            return _template
    return None


def app_door_open_without_bearer(method: str, path: str) -> bool:
    cleaned = (path or "").split("?", 1)[0]
    verb = str(method or "GET").upper()
    if (verb, cleaned) in {
        ("POST", "/api/devices/pair/issue"),
        ("POST", "/api/devices/pair/rotate"),
        ("POST", "/api/devices/setup/look"),
    }:
        return True
    if verb != "GET":
        return False
    return bool(
        DEVICE_PAIR_PENDING_PATH.match(cleaned)
        or ENGINE_SESSION_MEDIA_PATH.match(cleaned)
        or LIBRARY_PLAYBACK_TOKEN_PATH.match(cleaned)
        or LIVE_CHANNELS_TOKEN_PATH.match(cleaned)
        or WEATHER_TOKEN_PATH.match(cleaned)
        or LIVE_OTA_STREAM_MEDIA_PATH.match(cleaned)
    )


def resolve_app_door_port() -> int:
    raw = (os.environ.get("PROJECTIONIST_APP_DOOR_PORT") or "").strip()
    try:
        return int(raw) if raw else DEFAULT_APP_DOOR_PORT
    except ValueError:
        return DEFAULT_APP_DOOR_PORT


def _env_flag(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in {"1", "true", "yes"}


def app_door_enabled() -> bool:
    """True only when the owner turned the listener on. Fresh installs stay off."""
    if _env_flag("PROJECTIONIST_APP_DOOR_DISABLE"):
        return False
    try:
        from projectionist.config_store import load_merged_settings

        data_dir = Path(os.environ.get("DATA_DIR", "/config"))
        return bool(getattr(load_merged_settings(data_dir).features, "app_door_enabled", False))
    except Exception:  # pragma: no cover - a config problem keeps the door shut
        return False


def _https_allowed(request: Request) -> bool:
    visitor = identify(request)
    if not visitor.outside:
        return True
    if str(request.url.scheme or "").lower() == "https":
        return True
    from projectionist.web.rate_limit import peer_is_trusted_proxy, trust_proxy_headers
    from projectionist.web.visitor import socket_peer

    if not trust_proxy_headers():
        return False
    peer = socket_peer(request)
    if not peer or not peer_is_trusted_proxy(peer):
        return False
    forwarded = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return forwarded == "https"


def _strip_cookie_header(scope: Scope) -> None:
    headers = []
    for key, value in scope.get("headers") or ():
        if key.lower() == b"cookie":
            continue
        headers.append((key, value))
    scope["headers"] = headers


class AppDoorMiddleware:
    """Bearer-only gate. Cookies never authenticate and are never set."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        _strip_cookie_header(scope)
        request = Request(scope, receive)
        request.state.app_door = True
        path = request.url.path
        method = request.method.upper()

        if method == "OPTIONS" or match_app_door_route(method, path) is None:
            response = JSONResponse({"detail": "Not Found"}, status_code=404)
            await response(scope, receive, send)
            return
        if not _https_allowed(request):
            response = JSONResponse({"detail": "HTTPS is required."}, status_code=403)
            await response(scope, receive, send)
            return
        if not app_door_open_without_bearer(method, path):
            token = _bearer_token(request)
            if not token:
                response = JSONResponse({"detail": "Authentication required"}, status_code=401)
                await response(scope, receive, send)
                return
            from projectionist.web.jobs import get_job_manager

            user, failure = _user_from_device_bearer(get_job_manager().db, token)
            if user is None:
                response = JSONResponse(
                    {"detail": failure or "Authentication required"},
                    status_code=401,
                )
                await response(scope, receive, send)
                return
        from projectionist.web.auth import _perimeter_rejection_response

        rejected = await _perimeter_rejection_response(request)
        if rejected is not None:
            await rejected(scope, receive, send)
            return

        async def send_without_cookie(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (key, value)
                    for key, value in (message.get("headers") or ())
                    if key.lower() not in {b"set-cookie", b"cache-control"}
                ]
                headers.append((b"cache-control", b"private, no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_without_cookie)


def _copy_allowed_routes(source: FastAPI, target: FastAPI) -> None:
    wanted = APP_DOOR_ROUTES
    found: set[tuple[str, str]] = set()
    for route in iter_api_routes(source):
        methods = {method for method in (route.methods or set()) if method != "HEAD"}
        matched = {(method, route.path) for method in methods if (method, route.path) in wanted}
        if not matched:
            continue
        target.router.routes.append(route)
        found.update(matched)
    missing = wanted - found
    if missing:
        listed = ", ".join(f"{method} {path}" for method, path in sorted(missing))
        raise RuntimeError(f"App door routes are not mounted: {listed}")


def create_app_door(source: FastAPI | None = None) -> FastAPI:
    """Build the app-door ASGI app. It is not ``projectionist.web.app:app``."""
    if source is None:
        from projectionist.web.app import app as loaded

        mounted = loaded
    else:
        mounted = source

    assert_allow_list_is_not_client_routes()
    door = FastAPI(
        title="Projectionist app door",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    _copy_allowed_routes(mounted, door)
    from projectionist.web.public_body_limit import PublicBodyLimitMiddleware

    door.add_middleware(AppDoorMiddleware)
    door.add_middleware(PublicBodyLimitMiddleware)
    door.add_middleware(PeerMiddleware)
    door.state.app_door = True
    return door


def assert_allow_list_is_not_client_routes() -> None:
    if APP_DOOR_ROUTES == CLIENT_ROUTES:
        raise RuntimeError("The app door allow-list must not copy CLIENT_ROUTES")
    missing_open = APP_DOOR_OPEN - APP_DOOR_ROUTES
    if missing_open:
        listed = ", ".join(f"{method} {path}" for method, path in sorted(missing_open))
        raise RuntimeError(f"App door open routes missing from the allow-list: {listed}")
    leaked = _USER_DOOR_ONLY & APP_DOOR_ROUTES
    if leaked:
        listed = ", ".join(f"{method} {path}" for method, path in sorted(leaked))
        raise RuntimeError(f"User-door routes leaked onto the app door: {listed}")
