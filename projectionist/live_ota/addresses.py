"""Which tuner addresses Projectionist may call (request-forgery guard), and sweep ranges."""

from __future__ import annotations

import ipaddress
import socket
from typing import Iterable, List, Optional
from urllib.parse import urlsplit

MAX_SWEEP_ADDRESSES = 1024  # a /22

_ALLOWED_V4 = [
    ipaddress.ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")
]
_ALLOWED_V6 = [ipaddress.ip_network(net) for net in ("fc00::/7", "fe80::/10", "::1/128")]


class AddressNotAllowed(ValueError):
    """The tuner address is outside the private ranges and public addresses are off."""


def is_private_address(ip: str) -> bool:
    try:
        parsed = ipaddress.ip_address(ip)
    except ValueError:
        return False
    nets = _ALLOWED_V4 if parsed.version == 4 else _ALLOWED_V6
    return any(parsed in net for net in nets)


def host_of(address: str) -> str:
    text = str(address or "").strip()
    if "://" not in text:
        text = f"http://{text}"
    return (urlsplit(text).hostname or "").strip()


def base_url_for(address: str) -> str:
    """``192.168.1.40`` / ``http://192.168.1.40/`` / ``hdhr.local:80`` → ``http://host[:port]``."""
    text = str(address or "").strip()
    if "://" not in text:
        text = f"http://{text}"
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise AddressNotAllowed("Enter an IP address or host name, for example 192.168.1.40.")
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}"


def check_address(
    address: str,
    *,
    allow_public: bool = False,
    resolve=socket.getaddrinfo,
) -> str:
    """Return ``base_url`` when every address the host resolves to is private.

    Host names are resolved here so a name pointing at a public address is
    refused the same way a public IP is.
    """
    base = base_url_for(address)
    if allow_public:
        return base
    host = host_of(base)
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            ips = sorted({info[4][0] for info in resolve(host, None)})
        except OSError as error:
            raise AddressNotAllowed(f"Couldn't find {host} on the network.") from error
    if not ips or not all(is_private_address(ip) for ip in ips):
        raise AddressNotAllowed(
            "That address isn't on your home network. Tuners must use a private address."
        )
    return base


def sweep_networks(cidrs: Iterable[str]) -> List[ipaddress.IPv4Network]:
    """Validated private IPv4 sweep ranges, each capped at a /22."""
    out: List[ipaddress.IPv4Network] = []
    for cidr in cidrs:
        try:
            net = ipaddress.ip_network(str(cidr).strip(), strict=False)
        except ValueError as error:
            raise AddressNotAllowed(f"{cidr} isn't a network range.") from error
        if net.version != 4:
            raise AddressNotAllowed("Network sweeps cover IPv4 ranges only.")
        if net.num_addresses > MAX_SWEEP_ADDRESSES:
            raise AddressNotAllowed(f"{cidr} is too large. Sweep a /22 (1,024 addresses) or smaller.")
        if not is_private_address(str(net.network_address)):
            raise AddressNotAllowed(f"{cidr} isn't a private range.")
        out.append(net)  # type: ignore[arg-type]
    return out


def default_sweep_network(interface_cidrs: Iterable[str]) -> Optional[ipaddress.IPv4Network]:
    """The LAN to sweep when the owner hasn't given one.

    Uses the first private, non-Docker interface address and widens it to a /22,
    because home networks are often larger than the /24 the host reports (the
    phase 0 spike found a tuner outside the host's /24 on the same LAN).
    """
    for text in interface_cidrs:
        try:
            iface = ipaddress.ip_interface(str(text))
        except ValueError:
            continue
        if iface.version != 4 or iface.ip.is_loopback:
            continue
        if not is_private_address(str(iface.ip)):
            continue
        if iface.ip in ipaddress.ip_network("172.16.0.0/12"):
            # Docker bridge / compose networks: not the household LAN.
            continue
        return ipaddress.ip_network(f"{iface.ip}/22", strict=False)  # type: ignore[return-value]
    return None
