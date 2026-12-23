"""M3U playlist sources (Tvheadend, Channels DVR, Jellyfin/Emby exports, Dispatcharr…).

The playlist is the lineup. ``url-tvg`` on the ``#EXTM3U`` line, or the URL the
owner gives, is the XMLTV guide. No scan and no signal.
"""

from __future__ import annotations

import hashlib
import re
from typing import Callable, Dict, List, Optional
from urllib.parse import urljoin, urlsplit

import httpx

from projectionist.live_ota.drivers.base import (
    DeviceInfo,
    DriverError,
    ScanStatus,
    TunerChannel,
    TunerSlot,
)

ClientFactory = Callable[[], httpx.Client]
MAX_PLAYLIST_BYTES = 5 * 1024 * 1024
_ATTR = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')


def _default_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False)


def parse_m3u(text: str, *, base_url: str = "") -> tuple[Dict[str, str], List[TunerChannel]]:
    """Return (header attributes, channels). Lines without a URL are skipped."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    if not lines or not lines[0].upper().startswith("#EXTM3U"):
        raise DriverError("Not an M3U playlist (no #EXTM3U header).")
    header = {k.lower(): v for k, v in _ATTR.findall(lines[0])}
    channels: List[TunerChannel] = []
    pending: Optional[Dict[str, str]] = None
    seen: set[str] = set()
    for line in lines[1:]:
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            attrs = {k.lower(): v for k, v in _ATTR.findall(line)}
            attrs["_title"] = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            pending = attrs
            continue
        if line.startswith("#"):
            continue
        if pending is None:
            continue
        url = urljoin(base_url, line) if base_url else line
        if urlsplit(url).scheme not in {"http", "https", "udp", "rtp"}:
            pending = None
            continue
        number = (pending.get("tvg-chno") or pending.get("channel-number") or "").strip()
        name = (pending.get("tvg-name") or pending.get("_title") or "").strip()
        if not number:
            number = str(len(channels) + 1)
        key = number
        if key in seen:
            # Two entries with one number: keep both, the second gets a stable suffix.
            key = f"{number}~{hashlib.sha1(url.encode()).hexdigest()[:6]}"
        seen.add(key)
        channels.append(
            TunerChannel(
                guide_number=key,
                guide_name=name or number,
                stream_path=url,
                logo_url=(pending.get("tvg-logo") or "").strip(),
                epg_id=(pending.get("tvg-id") or "").strip(),
                is_hd="hd" in name.lower(),
            )
        )
        pending = None
    return header, channels


class M3uDriver:
    kind = "m3u"
    supports_scan = False
    supports_signal = False

    def __init__(self, client_factory: ClientFactory = _default_client) -> None:
        self._client_factory = client_factory

    def _fetch(self, url: str) -> str:
        with self._client_factory() as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                chunks: List[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_PLAYLIST_BYTES:
                        raise DriverError("The playlist is larger than 5 MB.")
                    chunks.append(chunk)
        return b"".join(chunks).decode("utf-8", errors="replace")

    def probe(self, base_url: str, *, lineup_url: str = "", epg_url: str = "") -> Optional[DeviceInfo]:
        url = lineup_url or base_url
        try:
            header, channels = parse_m3u(self._fetch(url), base_url=url)
        except (httpx.HTTPError, DriverError):
            return None
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        return DeviceInfo(
            driver=self.kind,
            device_id=hashlib.sha1(url.encode()).hexdigest()[:12],
            name=parts.hostname or "M3U source",
            model="M3U playlist",
            base_url=origin,
            lineup_url=url,
            epg_url=epg_url or header.get("url-tvg") or header.get("x-tvg-url") or "",
            tuner_count=2,
        )

    def lineup(self, device: DeviceInfo) -> List[TunerChannel]:
        if not device.lineup_url:
            raise DriverError("This M3U source has no playlist URL.")
        _, channels = parse_m3u(self._fetch(device.lineup_url), base_url=device.lineup_url)
        return channels

    def stream_url(self, device: DeviceInfo, channel: TunerChannel) -> str:
        return channel.stream_path

    def start_scan(self, device: DeviceInfo, *, source: str = "Antenna") -> None:
        raise DriverError("M3U sources don't scan; refresh the lineup instead.")

    def scan_status(self, device: DeviceInfo) -> ScanStatus:
        return ScanStatus(supported=False)

    def tuner_status(self, device: DeviceInfo) -> List[TunerSlot]:
        return []
