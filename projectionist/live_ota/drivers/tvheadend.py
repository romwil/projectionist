"""Tvheadend's native HTTP API.

Tvheadend reaches tuners Projectionist can't see on the network (USB, PCIe and
DVB cards, SAT>IP), so this driver reads its channels, runs its network scans
and reports its inputs' signal. Endpoints:

- ``/api/serverinfo``: identity and version (the probe);
- ``/api/channel/grid``: the channel list (Tvheadend channels, not raw services);
- ``/api/mpegts/network/grid`` and ``/api/mpegts/network/scan``: the scan;
- ``/api/status/inputs``: what each input is tuned to, signal and SNR;
- ``/stream/channel/<uuid>?profile=pass``: the MPEG-TS stream;
- ``/xmltv/channels``: its guide, as XMLTV (channel ids are the channel uuids).

Tvheadend usually asks for a user name and password (digest by default, plain
if the server is set that way). They are stored encrypted as the tuner's secret,
and the stream URL that carries them never leaves the server.
"""

from __future__ import annotations

import hashlib
from typing import Any, Callable, List, Optional, Tuple
from urllib.parse import quote, urlsplit

import httpx

from projectionist.live_ota.drivers.base import (
    DEFAULT_TIMEOUT,
    ChallengeAuth,
    DeviceInfo,
    DriverError,
    ScanStatus,
    TunerChannel,
    TunerSlot,
    json_get,
)

ClientFactory = Callable[[], httpx.Client]
DEFAULT_PORT = 9981
STREAM_PROFILE = "pass"
MAX_CHANNELS = 5000


def _default_client() -> httpx.Client:
    return httpx.Client(timeout=DEFAULT_TIMEOUT, follow_redirects=False)


def pack_secret(username: str, password: str) -> str:
    """``user\\npassword``; empty when there's no user name."""
    username = (username or "").strip()
    return f"{username}\n{password or ''}" if username else ""


def unpack_secret(secret: str) -> Tuple[str, str]:
    if not secret or "\n" not in secret:
        return "", ""
    username, password = secret.split("\n", 1)
    return username, password


def with_default_port(base_url: str) -> str:
    """``http://host`` → ``http://host:9981``; an explicit port is kept."""
    parts = urlsplit(base_url)
    if parts.port:
        return f"{parts.scheme}://{parts.netloc}"
    return f"{parts.scheme}://{parts.hostname}:{DEFAULT_PORT}"


def guide_number(value: Any) -> str:
    """Tvheadend numbers come as ``6``, ``6.1`` (a float) or a string. ``0`` means none."""
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        text = f"{value:.3f}".rstrip("0").rstrip(".")
    else:
        text = str(value).strip()
    return "" if text in {"0", "0.0"} else text


def signal_percent(value: Any, scale: Any) -> Optional[int]:
    """``signal_scale`` 1 is relative (0–65535); 2 is dBm × 1000, which has no percent."""
    try:
        number, kind = int(value), int(scale)
    except (TypeError, ValueError):
        return None
    if kind != 1:
        return None
    return max(0, min(100, round(number * 100 / 65535)))


class TvheadendDriver:
    kind = "tvheadend"
    supports_scan = True
    supports_signal = True

    def __init__(self, client_factory: ClientFactory = _default_client) -> None:
        self._client_factory = client_factory

    def _client(self, secret: str = "") -> httpx.Client:
        username, password = unpack_secret(secret)
        client = self._client_factory()
        if username:
            client.auth = ChallengeAuth(username, password)
        return client

    @staticmethod
    def _get(client: httpx.Client, url: str) -> object:
        try:
            return json_get(client, url)
        except httpx.HTTPStatusError as error:
            if error.response.status_code in {401, 403}:
                raise DriverError(
                    "Tvheadend refused the user name or password (or that user can't use the API)."
                ) from error
            raise

    def probe(self, base_url: str, *, secret: str = "") -> Optional[DeviceInfo]:
        """``None`` when nothing Tvheadend-like answers. A refused login raises ``DriverError``."""
        base_url = with_default_port(base_url)
        with self._client(secret) as client:
            try:
                info = self._get(client, f"{base_url}/api/serverinfo")
            except httpx.HTTPError:
                return None
            if not isinstance(info, dict) or not info.get("sw_version"):
                return None
            try:
                inputs = self._get(client, f"{base_url}/api/status/inputs")
            except (httpx.HTTPError, DriverError):
                inputs = {}
        entries = inputs.get("entries") if isinstance(inputs, dict) else None
        parts = urlsplit(base_url)
        return DeviceInfo(
            driver=self.kind,
            # Tvheadend has no hardware id; its address is the identity.
            device_id=hashlib.sha1(f"{parts.hostname}:{parts.port}".encode()).hexdigest()[:12],
            name=str(info.get("name") or "Tvheadend"),
            model="Tvheadend",
            firmware=str(info.get("sw_version") or ""),
            base_url=base_url,
            lineup_url=f"{base_url}/api/channel/grid",
            epg_url=f"{base_url}/xmltv/channels",
            tuner_count=max(1, len(entries) if isinstance(entries, list) else 1),
            source_type="antenna",
            secret=secret,
        )

    def lineup(self, device: DeviceInfo) -> List[TunerChannel]:
        url = f"{device.base_url}/api/channel/grid?start=0&limit={MAX_CHANNELS}&sort=number&dir=ASC"
        with self._client(device.secret) as client:
            data = self._get(client, url)
        rows = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise DriverError("Tvheadend's channel list isn't a list.")
        out: List[TunerChannel] = []
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, dict) or not row.get("uuid") or row.get("enabled") is False:
                continue
            uuid = str(row["uuid"])
            if not uuid.isalnum():
                continue
            name = str(row.get("name") or "").strip()
            number = guide_number(row.get("number")) or f"T{len(out) + 1}"
            if number in seen:
                number = f"{number}~{uuid[:6]}"
            seen.add(number)
            icon = str(row.get("icon_public_url") or "").strip()
            if icon and not icon.startswith(("http://", "https://")):
                icon = f"{device.base_url}/{icon.lstrip('/')}"
            out.append(
                TunerChannel(
                    guide_number=number,
                    guide_name=name or number,
                    stream_path=f"/stream/channel/{uuid}?profile={STREAM_PROFILE}",
                    is_hd="hd" in name.lower(),
                    logo_url=icon,
                    epg_id=uuid,
                )
            )
        return out

    def stream_url(self, device: DeviceInfo, channel: TunerChannel) -> str:
        """Server side only: may carry the login, which the hub's reader turns into auth."""
        path = channel.stream_path
        if not path.startswith("/"):
            raise DriverError("A Tvheadend stream path must be on the server itself.")
        parts = urlsplit(device.base_url)
        username, password = unpack_secret(device.secret)
        login = f"{quote(username, safe='')}:{quote(password, safe='')}@" if username else ""
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://{login}{parts.hostname}{port}{path}"

    def _networks(self, client: httpx.Client, device: DeviceInfo) -> List[dict]:
        data = self._get(client, f"{device.base_url}/api/mpegts/network/grid?start=0&limit=200")
        rows = data.get("entries") if isinstance(data, dict) else None
        return [row for row in rows or [] if isinstance(row, dict) and row.get("uuid")]

    def start_scan(self, device: DeviceInfo, *, source: str = "Antenna") -> None:
        del source  # Tvheadend scans its own networks, whatever they are.
        with self._client(device.secret) as client:
            networks = self._networks(client, device)
            if not networks:
                raise DriverError("Tvheadend has no networks to scan. Add one in Tvheadend first.")
            for network in networks:
                response = client.post(
                    f"{device.base_url}/api/mpegts/network/scan", data={"uuid": str(network["uuid"])}
                )
                response.raise_for_status()

    def scan_status(self, device: DeviceInfo) -> ScanStatus:
        with self._client(device.secret) as client:
            networks = self._networks(client, device)
        queued = sum(int(n.get("scanq_length") or 0) for n in networks)
        muxes = sum(int(n.get("num_mux") or 0) for n in networks)
        found = sum(int(n.get("num_chn") or n.get("num_svc") or 0) for n in networks)
        progress = 100 if not muxes else max(0, min(100, round((muxes - queued) * 100 / muxes)))
        return ScanStatus(supported=True, in_progress=queued > 0, progress=progress, found=found)

    def tuner_status(self, device: DeviceInfo) -> List[TunerSlot]:
        with self._client(device.secret) as client:
            try:
                data = self._get(client, f"{device.base_url}/api/status/inputs")
            except httpx.HTTPError:
                return []
        slots: List[TunerSlot] = []
        for row in data.get("entries", []) if isinstance(data, dict) else []:
            if not isinstance(row, dict):
                continue
            stream = str(row.get("stream") or "").strip()
            subs = int(row.get("subs") or 0)
            slots.append(
                TunerSlot(
                    resource=str(row.get("input") or row.get("uuid") or "input"),
                    channel=stream,
                    in_use=bool(stream or subs),
                    signal_strength=signal_percent(row.get("signal"), row.get("signal_scale")),
                    signal_quality=signal_percent(row.get("snr"), row.get("snr_scale")),
                    extra={"errors": int(row.get("unc") or 0) + int(row.get("cc") or 0)},
                )
            )
        return slots
