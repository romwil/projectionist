"""Home and away addresses for signed-in clients.

Away is the owner's public base URL. Home is the origin of a request that
arrived from the home network. Both are published on ``GET /api/features``.
Neither is written into an engine playlist.
"""

from __future__ import annotations

import threading
from typing import Any
from urllib.parse import urlsplit

from fastapi import Request

from projectionist.public_url import sanitize_stored_public_base_url
from projectionist.web.ingress import (
    is_docker_nat_peer,
    is_tailscale_or_cgnat,
    parse_ip,
    request_is_external,
)
from projectionist.web.rate_limit import trust_proxy_headers

_HOME_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")
_LOCK = threading.Lock()
_OBSERVED_HOME = ""


def reset_observed_home() -> None:
    """Test helper. A restart also forgets the home address."""
    global _OBSERVED_HOME
    with _LOCK:
        _OBSERVED_HOME = ""


def observed_home() -> str:
    with _LOCK:
        return _OBSERVED_HOME


def remember_home(origin: str) -> None:
    global _OBSERVED_HOME
    cleaned = str(origin or "").strip().rstrip("/")
    if not cleaned:
        return
    with _LOCK:
        _OBSERVED_HOME = cleaned


def public_address_configured(settings: Any = None) -> bool:
    """True when the household has stored an away address."""
    if settings is None:
        import os
        from pathlib import Path

        from projectionist.config_store import load_merged_settings

        data_dir = Path(os.environ.get("DATA_DIR", "/config"))
        try:
            settings = load_merged_settings(data_dir)
        except Exception:
            return False
    return bool(stored_public_base_url(settings))


def stored_public_base_url(settings: Any) -> str:
    network = getattr(settings, "network", None)
    raw = str(getattr(network, "public_base_url", "") or "")
    return sanitize_stored_public_base_url(raw)


def _hostname(netloc: str) -> str:
    host = str(netloc or "").strip()
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end > 1 else ""
    return host.split(":")[0]


def host_is_home(netloc: str) -> bool:
    """True for a private, loopback, link-local, tailnet, or local name.

    ``testserver`` is the API test client. It is not a home address, so the
    recorded features example stays empty until a real home request arrives.
    """
    name = _hostname(netloc).lower().rstrip(".")
    if not name or name == "testserver":
        return False
    if name in {"localhost", "ip6-localhost"}:
        return True
    if any(name.endswith(suffix) for suffix in _HOME_SUFFIXES):
        return True
    parsed = parse_ip(name)
    if parsed is None:
        return False
    if is_tailscale_or_cgnat(parsed):
        return True
    return bool(parsed.is_private or parsed.is_loopback or parsed.is_link_local)


def is_loopback_host(netloc: str) -> bool:
    """True for localhost, loopback IPs, unspecified IPs, or the test client host."""
    name = _hostname(netloc).lower().rstrip(".")
    if not name or name in {"localhost", "ip6-localhost", "testserver", "testclient"}:
        return True
    parsed = parse_ip(name)
    if parsed is None:
        return False
    return bool(parsed.is_loopback or parsed.is_unspecified)


def host_is_reachable_lan(netloc: str) -> bool:
    """True for a home/LAN host that another machine on the LAN (like Plex) can reach.

    Excludes loopback (localhost, 127.0.0.1, ::1), unspecified addresses, and
    default Docker bridge ranges (172.16.0.0/12).
    """
    if not host_is_home(netloc) or is_loopback_host(netloc):
        return False
    name = _hostname(netloc).lower().rstrip(".")
    parsed = parse_ip(name)
    if parsed is not None and is_docker_nat_peer(parsed):
        return False
    return True


def normalize_webhook_base_url(raw: str) -> str:
    """Validate and normalize a webhook base URL (scheme + host[:port], no creds/path)."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("Webhook base URL is required.")
    if len(text) > 200:
        raise ValueError("Webhook base URL is too long.")
    if any(ch.isspace() for ch in text):
        raise ValueError("Webhook base URL cannot contain spaces.")
    parts = urlsplit(text)
    if parts.scheme.lower() not in {"http", "https"}:
        raise ValueError("Webhook base URL must start with http:// or https://.")
    if parts.username or parts.password:
        raise ValueError("Webhook base URL cannot include credentials.")
    if parts.query or parts.fragment:
        raise ValueError("Webhook base URL cannot include a query string or fragment.")
    host = parts.hostname
    if not host:
        raise ValueError("Webhook base URL needs a valid host.")
    if parts.path.rstrip("/") != "":
        raise ValueError("Use the base Projectionist address only, without a path.")
    try:
        port = parts.port
    except ValueError as err:
        raise ValueError("Webhook base URL has an invalid port.") from err
    display_host = f"[{host}]" if ":" in host else host
    port_suffix = f":{port}" if port else ""
    return f"{parts.scheme.lower()}://{display_host}{port_suffix}"


def sanitize_stored_webhook_base_url(raw: str) -> str:
    """Return a normalized stored webhook base URL, or empty string if invalid."""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        return normalize_webhook_base_url(text)
    except ValueError:
        return ""


def request_lan_origin(request: Request | None) -> str:
    """Verified non-loopback LAN origin from the current request, or empty string."""
    if request is None or not peer_may_publish_home(request):
        return ""
    origin = request_origin(request)
    if not origin or "://" not in origin:
        return ""
    host = origin.split("://", 1)[1]
    if not host_is_reachable_lan(host):
        return ""
    remember_home(origin)
    return origin


def suggested_webhook_base_url(settings: Any, request: Request | None = None) -> str:
    """Best known reachable base URL for Plex webhooks.

    Priority: saved ``webhook_base_url`` > verified LAN origin of this request >
    previously observed non-loopback LAN origin. Never silently falls back to
    ``network.public_base_url`` (which may sit behind reverse-proxy auth).
    """
    saved = sanitize_stored_webhook_base_url(getattr(settings, "webhook_base_url", ""))
    if saved:
        return saved
    lan = request_lan_origin(request)
    if lan:
        return lan
    home = observed_home()
    if home and "://" in home and host_is_reachable_lan(home.split("://", 1)[1]):
        return home
    return ""


def peer_may_publish_home(request: Request) -> bool:
    """A tunnel arrival or a public peer cannot teach the server a home address.

    ``X-Forwarded-For`` is not the client. A Cloudflare header counts only
    when the socket peer is a trusted connector (SEC-020).
    """
    return not request_is_external(request)


def request_origin(request: Request) -> str:
    """Scheme and host for this request. No path, query, or userinfo."""
    scheme = str(getattr(request.url, "scheme", "") or "http").lower()
    netloc = str(request.headers.get("host") or getattr(request.url, "netloc", "") or "").strip()
    if trust_proxy_headers():
        forwarded_proto = (
            (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        )
        if forwarded_proto in {"http", "https"}:
            scheme = forwarded_proto
        forwarded_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
        if forwarded_host:
            netloc = forwarded_host
    if not netloc or scheme not in {"http", "https"}:
        return ""
    # Reject a host header that smuggles userinfo or a path.
    if urlsplit(f"{scheme}://{netloc}").hostname is None:
        return ""
    if "@" in netloc or "/" in netloc:
        return ""
    return f"{scheme}://{netloc}".rstrip("/")


def _origin_with_port(origin: str, port: int) -> str:
    parts = urlsplit(origin)
    host = parts.hostname or ""
    if not host or parts.scheme not in {"http", "https"}:
        return ""
    display = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{display}:{port}"


def app_away_address(home: str) -> str:
    """App-door address for API and media, only when that listener is reachable."""
    from projectionist.web.app_door import resolve_app_door_port
    from projectionist.web.exposure import app_door_reachable

    if not home or not app_door_reachable():
        return ""
    parts = urlsplit(home)
    host = parts.hostname or ""
    if not host:
        return ""
    if is_loopback_host(host):
        return ""
    display = f"[{host}]" if ":" in host else host
    # The app door listens in plain HTTP on the LAN. Do not keep a user-door HTTPS scheme.
    return f"http://{display}:{resolve_app_door_port()}"


def addresses_payload(
    request: Request | None,
    settings: Any,
    *,
    observe: bool = True,
) -> dict[str, str]:
    """``home``, ``away``, and ``app_away`` for a signed-in features response."""
    away = stored_public_base_url(settings)
    home = observed_home()
    if observe and request is not None and peer_may_publish_home(request):
        origin = request_origin(request)
        host = origin.split("://", 1)[1] if "://" in origin else ""
        if origin and host_is_home(host):
            remember_home(origin)
            home = origin
    return {"home": home, "away": away, "app_away": app_away_address(home)}
