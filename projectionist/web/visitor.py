"""Who is visiting: the one place that turns a request into an address.

Behind a proxy the socket peer is the proxy, and the visitor is only named in a
header anyone can write. A header is believed when the peer is on the trusted
list, and only the header that kind of proxy controls:

- ``cloudflare``: ``CF-Connecting-IP``.
- ``forwarded`` (Caddy, nginx, Traefik): ``X-Forwarded-For`` read from the right,
  past trusted proxies. Everything further left was written by the visitor.
- ``none``: nothing.

A header from any other peer never chooses the address. It can still take rights
away: a request that says it comes from outside is treated as outside.
"""

from __future__ import annotations

import ipaddress
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Union

from starlette.requests import HTTPConnection, Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

IpAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

PROXY_KINDS = ("none", "cloudflare", "forwarded")
PEER_SCOPE_KEY = "projectionist.peer"
FORWARDING_HEADERS = (
    "x-forwarded-for",
    "forwarded",
    "x-real-ip",
    "cf-connecting-ip",
    "cf-ray",
)
# RFC 6598 shared space (Tailscale). ``is_private`` disagrees across Python versions.
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
_DOCKER = ipaddress.ip_network("172.16.0.0/12")

UNRECOGNISED_WINDOW_S = 24 * 3600
_NOTE_EVERY_S = 60.0
_NOTE_MAX = 16
_noted: Dict[str, tuple[float, str]] = {}
_noted_lock = threading.Lock()


@dataclass(frozen=True)
class Visitor:
    """``address`` is the rate-limit key. ``known`` is False when a proxy stood in
    between and nothing trustworthy says who was behind it."""

    address: str
    known: bool
    outside: bool


def normalize_proxy_kind(value: object) -> str:
    """One of ``PROXY_KINDS``, or empty when it was never chosen."""
    text = str(value or "").strip().lower()
    if not text:
        return ""
    return text if text in PROXY_KINDS else "none"


def proxy_kind() -> str:
    """The kind of proxy in front. ``PROJECTIONIST_PROXY_KIND`` wins over settings.

    An install that only has a trusted list predates this setting, and that list
    meant Cloudflare.
    """
    from projectionist.envcompat import branded_env
    from projectionist.web.rate_limit import configured_trusted_proxies

    chosen = normalize_proxy_kind(branded_env("PROXY_KIND"))
    if not chosen:
        try:
            from pathlib import Path

            from projectionist.config_store import load_merged_settings

            data_dir = Path(os.environ.get("DATA_DIR", "/config"))
            chosen = normalize_proxy_kind(load_merged_settings(data_dir).network.proxy_kind)
        except Exception:  # noqa: BLE001
            chosen = ""
    if chosen:
        return chosen
    return "cloudflare" if configured_trusted_proxies() else "none"


def parse_address(value: object) -> Optional[IpAddress]:
    """An address from a header or a socket: ports and brackets dropped, mapped IPv4 unwrapped."""
    text = str(value or "").strip().strip('"')
    if text.startswith("["):
        text = text[1:].split("]", 1)[0]
    elif text.count(":") == 1:
        text = text.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def is_outside_address(ip: Optional[IpAddress]) -> bool:
    """True for an address on the public internet (not LAN, loopback, link-local or Tailscale)."""
    if ip is None or (ip.version == 4 and ip in _CGNAT):
        return False
    return not (ip.is_private or ip.is_loopback or ip.is_link_local)


def is_shared_gateway(ip: Optional[IpAddress]) -> bool:
    """Docker's bridge gateway. Everything that reaches a published port from the
    host's side connects from it: a proxy on the host, and any device at home."""
    return ip is not None and ip.version == 4 and ip in _DOCKER and int(ip) & 0xFF == 1


def socket_peer(request: HTTPConnection) -> str:
    """The address that really connected, before any header was applied."""
    raw = request.scope.get(PEER_SCOPE_KEY)
    if raw is None:
        raw = request.scope.get("client")
    return str(raw[0]).strip() if raw else ""


def _values(request: HTTPConnection, name: str) -> List[str]:
    getlist = getattr(request.headers, "getlist", None)
    raw = getlist(name) if getlist is not None else [request.headers.get(name) or ""]
    return [part.strip() for value in raw for part in str(value).split(",") if part.strip()]


def forwarding_headers(request: HTTPConnection) -> List[str]:
    return [name for name in FORWARDING_HEADERS if str(request.headers.get(name) or "").strip()]


def _names_outside(request: HTTPConnection) -> bool:
    named = [
        v for n in ("x-forwarded-for", "x-real-ip", "cf-connecting-ip") for v in _values(request, n)
    ]
    for hop in _values(request, "forwarded"):
        for pair in hop.split(";"):
            key, _, value = pair.partition("=")
            if key.strip().lower() == "for":
                named.append(value)
    return any(is_outside_address(parse_address(value)) for value in named)


def _last_untrusted_hop(request: HTTPConnection) -> Optional[IpAddress]:
    from projectionist.web.rate_limit import peer_is_trusted_proxy

    for hop in reversed(_values(request, "x-forwarded-for")):
        ip = parse_address(hop)
        if ip is None:
            return None
        if not peer_is_trusted_proxy(str(ip)):
            return ip
    return None


def identify(request: HTTPConnection) -> Visitor:
    """The visitor behind this request."""
    from projectionist.web.rate_limit import peer_is_trusted_proxy

    peer = socket_peer(request)
    named = forwarding_headers(request)
    kind = proxy_kind() if named and peer and peer_is_trusted_proxy(peer) else "none"

    if kind == "cloudflare":
        values = _values(request, "cf-connecting-ip")
        ip = parse_address(values[0]) if len(values) == 1 else None
        if ip is not None:
            return Visitor(str(ip), known=True, outside=True)
        outside = "cf-ray" in named or _names_outside(request)
        return Visitor(peer, known=False, outside=outside)

    if kind == "forwarded":
        ip = _last_untrusted_hop(request)
        if ip is not None:
            return Visitor(str(ip), known=True, outside=is_outside_address(ip))
        return Visitor(peer, known=False, outside=True)

    client = request.scope.get("client")
    address = str(client[0]).strip() if client else ""
    # A proxy on this machine was already read by PeerMiddleware.
    known = not named or (bool(peer) and address != peer)
    outside = is_outside_address(parse_address(address)) or (
        bool(named) and _names_outside(request)
    )
    return Visitor(address or "unknown", known=known, outside=outside)


def at_home(request: HTTPConnection, lan_cidrs: Iterable[str] = ()) -> bool:
    """Whether this visitor is on the home network. A VPN such as Tailscale, and
    anyone we can't place, count as away."""
    from projectionist.live_ota.antenna import is_home_address

    visitor = identify(request)
    if not visitor.known:
        return False
    if visitor.outside:  # only the household's own listed ranges
        return not is_home_address(visitor.address) and is_home_address(visitor.address, lan_cidrs)
    return is_home_address(visitor.address, lan_cidrs)


def asked_from(request: HTTPConnection) -> str:
    """``home``, ``outside``, or ``unknown`` when nothing says who is behind a proxy."""
    visitor = identify(request)
    if visitor.outside:
        return "outside"
    return "home" if visitor.known else "unknown"


def _note_unrecognised(request: HTTPConnection) -> None:
    peer = socket_peer(request)
    named = forwarding_headers(request)
    if not named or is_outside_address(parse_address(peer)) or parse_address(peer) is None:
        return
    now = time.time()
    seen = _noted.get(peer)
    if seen is not None and now - seen[0] < _NOTE_EVERY_S:
        return
    if identify(request).known:
        return
    cloudflare = "cf-ray" in named or "cf-connecting-ip" in named
    with _noted_lock:
        if len(_noted) >= _NOTE_MAX and peer not in _noted:
            _noted.pop(min(_noted, key=lambda key: _noted[key][0]), None)
        _noted[peer] = (now, "cloudflare" if cloudflare else "forwarded")


def unrecognised_proxy() -> Optional[Dict[str, Any]]:
    """The latest proxy that passed visitors on in the last day and isn't trusted yet."""
    from projectionist.web.rate_limit import peer_is_trusted_proxy

    since = time.time() - UNRECOGNISED_WINDOW_S
    with _noted_lock:
        recent = sorted(
            ((at, peer, kind) for peer, (at, kind) in _noted.items() if at >= since), reverse=True
        )
    for _at, peer, kind in recent:
        if not peer_is_trusted_proxy(peer) or proxy_kind() == "none":
            return {"address": peer, "kind": kind, "shared": is_shared_gateway(parse_address(peer))}
    return None


def clear_unrecognised_proxies() -> None:
    with _noted_lock:
        _noted.clear()


def proxy_in_front(request: Request) -> Optional[Dict[str, str]]:
    """The proxy this very request came through, for the setup wizard. None when direct,
    or when the address is shared: the owner decides about that one in Admin."""
    named = forwarding_headers(request)
    peer = parse_address(socket_peer(request))
    if not named or peer is None or is_outside_address(peer) or is_shared_gateway(peer):
        return None
    cloudflare = "cf-ray" in named or "cf-connecting-ip" in named
    return {"address": str(peer), "kind": "cloudflare" if cloudflare else "forwarded"}


class PeerMiddleware:
    """Outermost: keep the real socket peer, then apply uvicorn's own proxy rule.

    Uvicorn replaces the client with ``X-Forwarded-For`` when the peer is on this
    machine (``FORWARDED_ALLOW_IPS``). It does that before the app runs, so the
    peer is lost. The entrypoint turns it off there and it runs here instead.
    """

    def __init__(self, app) -> None:
        self._app = app
        self._headers = ProxyHeadersMiddleware(
            self._inner, trusted_hosts=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1,::1")
        )

    async def _inner(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            try:
                _note_unrecognised(HTTPConnection(scope))
            except Exception:  # noqa: BLE001 - a warning for the owner never fails a request
                pass
        await self._app(scope, receive, send)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in {"http", "websocket"}:
            scope[PEER_SCOPE_KEY] = scope.get("client")
        await self._headers(scope, receive, send)
