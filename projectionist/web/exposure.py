"""Owner exposure card for Admin · System · Network."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from projectionist.engine.session import MEDIA_TOKEN_TTL_SECONDS
from projectionist.web.addresses import addresses_payload, stored_public_base_url
from projectionist.web.app_door import app_door_enabled, resolve_app_door_port
from projectionist.web.bonjour import bonjour_status


def app_door_reachable() -> bool:
    if not app_door_enabled():
        return False
    import socket

    port = resolve_app_door_port()
    import os

    host = (os.environ.get("HOST") or os.environ.get("PROJECTIONIST_HOST") or "").strip()
    targets = ["127.0.0.1"]
    if host and host not in {"0.0.0.0", "::", "127.0.0.1", "localhost", "::1"}:
        targets.insert(0, host)
    for target in targets:
        try:
            with socket.create_connection((target, port), timeout=0.2):
                return True
        except OSError:
            continue
    return False


def exposure_payload(request: Any, settings: Any) -> dict[str, Any]:
    features = getattr(settings, "features", None)
    auth = getattr(settings, "auth", None)
    public = stored_public_base_url(settings)
    addresses = addresses_payload(request, settings)
    socket_path = Path("/var/run/docker.sock")
    https_outside = public.startswith("https://")
    sign_in_on = bool(getattr(features, "multi_user_enabled", False))
    owner_second = bool(getattr(auth, "require_totp", False)) or str(
        getattr(auth, "owner_code_mode", "off") or "off"
    ) in {"ask", "require"}
    mcp_lan = not bool(getattr(settings, "mcp_remote_enabled", False))
    no_socket = not socket_path.exists()
    from projectionist.web.visitor import proxy_kind

    gated = proxy_kind() not in {"", "none"}
    door_on = app_door_reachable()
    return {
        "checked": True,
        "https_from_outside": https_outside,
        "sign_in_on": sign_in_on,
        "owner_second_step": owner_second,
        "mcp_home_network_only": mcp_lan,
        "no_docker_socket": no_socket,
        "film_links_expire": True,
        "film_link_ttl_seconds": MEDIA_TOKEN_TTL_SECONDS,
        "web_sign_in_gated": gated,
        "libraries_writable": True,
        "app_door": {
            "on": door_on,
            "enabled": app_door_enabled(),
            "port": resolve_app_door_port(),
            "tunnel": False,
        },
        "addresses": {
            "home": addresses.get("home") or "",
            "away": addresses.get("away") or "",
            "app_away": addresses.get("app_away") or "",
        },
        "bonjour": bonjour_status(),
    }
