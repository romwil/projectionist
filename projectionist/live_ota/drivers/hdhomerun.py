"""SiliconDust HDHomeRun HTTP API, and servers that emulate it (Threadfin, xTeVe, Dispatcharr…).

Endpoints: ``/discover.json``, ``/lineup.json``, ``/lineup_status.json``,
``/lineup.post?scan=start``, ``/status.json`` and ``http://<ip>:5004/auto/v<n>``.
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional
from urllib.parse import urlsplit

import httpx

from projectionist.live_ota.drivers.base import (
    DEFAULT_TIMEOUT,
    DeviceInfo,
    DriverError,
    ScanStatus,
    TunerChannel,
    TunerSlot,
    json_get,
)

ClientFactory = Callable[[], httpx.Client]

# libhdhomerun hdhomerun_discover_validate_device_id
_CHECK = (0xA, 0x5, 0xF, 0x6, 0x7, 0xC, 0x1, 0xB, 0x9, 0x2, 0x8, 0xD, 0x4, 0x3, 0xE, 0x0)


def valid_silicondust_id(device_id: object) -> bool:
    try:
        value = int(str(device_id or ""), 16)
    except ValueError:
        return False
    if value <= 0 or value > 0xFFFFFFFF:
        return False
    checksum = 0
    for shift in (28, 20, 12, 4):
        checksum ^= _CHECK[(value >> shift) & 0xF]
    for shift in (24, 16, 8, 0):
        checksum ^= (value >> shift) & 0xF
    return checksum == 0


def is_silicondust(discover: dict) -> bool:
    firmware = str(discover.get("FirmwareName") or "").lower()
    return valid_silicondust_id(discover.get("DeviceID")) and firmware.startswith("hdhomerun")


def _default_client() -> httpx.Client:
    return httpx.Client(timeout=DEFAULT_TIMEOUT, follow_redirects=False)


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class HdHomeRunDriver:
    kind = "hdhomerun"
    supports_scan = True
    supports_signal = True

    def __init__(self, client_factory: ClientFactory = _default_client) -> None:
        self._client_factory = client_factory

    def _matches(self, discover: dict) -> bool:
        return is_silicondust(discover)

    def probe(self, base_url: str) -> Optional[DeviceInfo]:
        with self._client_factory() as client:
            try:
                discover = json_get(client, f"{base_url}/discover.json")
            except (httpx.HTTPError, DriverError):
                return None
        if not isinstance(discover, dict) or not discover.get("DeviceID"):
            return None
        if not self._matches(discover):
            return None
        model = str(discover.get("ModelNumber") or "")
        firmware_name = str(discover.get("FirmwareName") or "")
        device_id = str(discover.get("DeviceID") or "").upper()
        return DeviceInfo(
            driver=self.kind,
            device_id=device_id,
            name=str(discover.get("FriendlyName") or model or "HDHomeRun"),
            model=model,
            firmware=str(discover.get("FirmwareVersion") or ""),
            base_url=base_url,
            lineup_url=str(discover.get("LineupURL") or f"{base_url}/lineup.json"),
            tuner_count=max(1, _int(discover.get("TunerCount")) or 1),
            source_type="cable" if "cablecard" in firmware_name.lower() else "antenna",
            atsc3="atsc3" in firmware_name.lower() or model.upper().endswith("-4K"),
            upgrade_available=str(discover.get("UpgradeAvailable") or ""),
            secret=str(discover.get("DeviceAuth") or ""),
        )

    def _lineup_url(self, device: DeviceInfo) -> str:
        """Only ever read the lineup from the adopted device's own host."""
        url = device.lineup_url or f"{device.base_url}/lineup.json"
        if urlsplit(url).hostname != urlsplit(device.base_url).hostname:
            url = f"{device.base_url}/lineup.json"
        return url

    def lineup(self, device: DeviceInfo) -> List[TunerChannel]:
        with self._client_factory() as client:
            rows = json_get(client, self._lineup_url(device))
        if not isinstance(rows, list):
            raise DriverError("lineup.json is not a list")
        out: List[TunerChannel] = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("GuideNumber") or not row.get("URL"):
                continue
            out.append(
                TunerChannel(
                    guide_number=str(row["GuideNumber"]).strip(),
                    guide_name=str(row.get("GuideName") or "").strip(),
                    stream_path=self._stream_path(device, str(row["URL"])),
                    video_codec=str(row.get("VideoCodec") or "").upper(),
                    audio_codec=str(row.get("AudioCodec") or "").upper(),
                    is_hd=bool(row.get("HD")),
                    encrypted=bool(row.get("DRM")),
                )
            )
        return out

    @staticmethod
    def _stream_path(device: DeviceInfo, url: str) -> str:
        """Keep only port + path so the stored value can't point at another host."""
        parts = urlsplit(url)
        if parts.hostname and parts.hostname != urlsplit(device.base_url).hostname:
            raise DriverError("lineup entry points at a different host")
        port = f":{parts.port}" if parts.port else ""
        query = f"?{parts.query}" if parts.query else ""
        return f"{port}{parts.path}{query}"

    def stream_url(self, device: DeviceInfo, channel: TunerChannel) -> str:
        host = urlsplit(device.base_url)
        path = channel.stream_path
        if path.startswith(":"):
            return f"{host.scheme}://{host.hostname}{path}"
        return f"{device.base_url}{path}"

    def start_scan(self, device: DeviceInfo, *, source: str = "Antenna") -> None:
        if not self.supports_scan:
            raise DriverError("This device doesn't support a channel scan.")
        with self._client_factory() as client:
            response = client.post(
                f"{device.base_url}/lineup.post", params={"scan": "start", "source": source}
            )
            response.raise_for_status()

    def scan_status(self, device: DeviceInfo) -> ScanStatus:
        if not self.supports_scan:
            return ScanStatus(supported=False)
        with self._client_factory() as client:
            data = json_get(client, f"{device.base_url}/lineup_status.json")
        if not isinstance(data, dict):
            raise DriverError("lineup_status.json is not an object")
        return ScanStatus(
            supported=True,
            in_progress=bool(data.get("ScanInProgress")),
            progress=_int(data.get("Progress")) or 0,
            found=_int(data.get("Found")) or 0,
        )

    def tuner_status(self, device: DeviceInfo) -> List[TunerSlot]:
        if not self.supports_signal:
            return []
        with self._client_factory() as client:
            try:
                data = json_get(client, f"{device.base_url}/status.json")
            except httpx.HTTPStatusError:
                return []  # older firmware has no status.json
        slots: List[TunerSlot] = []
        for row in data if isinstance(data, list) else []:
            if not isinstance(row, dict):
                continue
            resource = str(row.get("Resource") or "")
            if not resource.startswith("tuner"):
                continue
            channel = str(row.get("VctNumber") or "")
            slots.append(
                TunerSlot(
                    resource=resource,
                    channel=channel,
                    in_use=bool(channel or row.get("TargetIP")),
                    signal_strength=_int(row.get("SignalStrengthPercent")),
                    signal_quality=_int(row.get("SignalQualityPercent")),
                    symbol_quality=_int(row.get("SymbolQualityPercent")),
                    target_ip=str(row.get("TargetIP") or ""),
                )
            )
        return slots


class HdhrCompatibleDriver(HdHomeRunDriver):
    """Servers that answer the HDHomeRun HTTP API but aren't SiliconDust hardware."""

    kind = "hdhr_compatible"
    supports_scan = False
    supports_signal = False

    def _matches(self, discover: dict) -> bool:
        return not is_silicondust(discover)

    def probe(self, base_url: str) -> Optional[DeviceInfo]:
        info = super().probe(base_url)
        if info is not None:
            info.secret = ""  # emulators have no SiliconDust guide entitlement
            info.atsc3 = False
        return info
