"""Tuner driver interface. Every driver passes ``tests/live_ota/test_driver_contract.py``.

Drivers only talk to the device. They never decide what viewers see (the lineup
merge does) and their stream URLs never leave the server.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generator, List, Optional, Protocol, Tuple
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx

DEFAULT_TIMEOUT = httpx.Timeout(4.0, connect=2.0)


class DriverError(RuntimeError):
    """The device answered with something a driver can't use."""


@dataclass
class DeviceInfo:
    driver: str
    device_id: Optional[str]
    name: str
    model: str = ""
    firmware: str = ""
    base_url: str = ""
    lineup_url: str = ""
    epg_url: str = ""
    tuner_count: int = 1
    source_type: str = "antenna"
    atsc3: bool = False
    upgrade_available: str = ""
    # DeviceAuth for the HDHomeRun guide. Encrypted before it's stored; never returned by the API.
    secret: str = ""


@dataclass
class TunerChannel:
    guide_number: str
    guide_name: str
    stream_path: str
    video_codec: str = ""
    audio_codec: str = ""
    is_hd: bool = False
    encrypted: bool = False
    logo_url: str = ""
    epg_id: str = ""

    @property
    def unavailable(self) -> bool:
        """Encrypted, or a codec ffmpeg can't decode (ATSC 3.0 AC-4)."""
        return self.encrypted or self.audio_codec.upper() == "AC4"


@dataclass
class ScanStatus:
    supported: bool
    in_progress: bool = False
    progress: int = 0
    found: int = 0


@dataclass
class TunerSlot:
    resource: str
    channel: str = ""
    in_use: bool = False
    signal_strength: Optional[int] = None
    signal_quality: Optional[int] = None
    symbol_quality: Optional[int] = None
    target_ip: str = ""
    extra: dict = field(default_factory=dict)


class TunerDriver(Protocol):
    kind: str
    supports_scan: bool
    supports_signal: bool

    def probe(self, base_url: str) -> Optional[DeviceInfo]: ...

    def lineup(self, device: DeviceInfo) -> List[TunerChannel]: ...

    def start_scan(self, device: DeviceInfo, *, source: str = "Antenna") -> None: ...

    def scan_status(self, device: DeviceInfo) -> ScanStatus: ...

    def tuner_status(self, device: DeviceInfo) -> List[TunerSlot]: ...

    def stream_url(self, device: DeviceInfo, channel: TunerChannel) -> str: ...


def json_get(client: httpx.Client, url: str) -> object:
    response = client.get(url)
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as error:
        raise DriverError(f"{url} did not return JSON") from error


class ChallengeAuth(httpx.Auth):
    """Answer whichever challenge the server sends: Digest or Basic.

    Tvheadend defaults to digest and can be set to plain; the first request goes
    without credentials so neither is sent where it isn't asked for.
    """

    def __init__(self, username: str, password: str) -> None:
        self._basic = httpx.BasicAuth(username, password)
        self._digest = httpx.DigestAuth(username, password)

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        response = yield request
        if response.status_code != 401:
            return
        challenge = response.headers.get("www-authenticate", "").strip().lower()
        if challenge.startswith("digest"):
            yield from self._digest.auth_flow(request)
        elif challenge.startswith("basic"):
            yield from self._basic.auth_flow(request)


def split_url_auth(url: str) -> Tuple[str, Optional[httpx.Auth]]:
    """``http://user:pw@host/x`` → (``http://host/x``, auth). Stream URLs only; never logged."""
    parts = urlsplit(url)
    if not parts.username:
        return url, None
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host
    clean = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    return clean, ChallengeAuth(unquote(parts.username), unquote(parts.password or ""))
