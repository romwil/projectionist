"""Find tuners on the LAN. Every method that can work runs; results merge by device id.

| Method    | Works in Docker bridge mode | Leaves the LAN |
|-----------|-----------------------------|----------------|
| broadcast | no (host / macvlan only)    | no             |
| ssdp      | no (host / macvlan only)    | no             |
| sweep     | yes                         | no             |
| cloud     | yes                         | yes, one call; off unless the owner allows it |

The sweep sends only ``GET /discover.json``, is capped at a /22 and runs one job
at a time, at most once a minute.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import logging
import socket
import struct
import threading
import time
import uuid
import zlib
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional

import httpx

from projectionist.live_ota.addresses import (
    AddressNotAllowed,
    default_sweep_network,
    is_private_address,
    sweep_networks,
)
from projectionist.live_ota.drivers.hdhomerun import is_silicondust

logger = logging.getLogger(__name__)

METHODS = ("broadcast", "ssdp", "sweep", "cloud")
SWEEP_PARALLEL = 64
SWEEP_TIMEOUT_S = 0.4
MIN_INTERVAL_S = 60.0
CLOUD_DISCOVER_URL = "https://api.hdhomerun.com/discover"


class DiscoveryBusy(RuntimeError):
    """Another discovery is running, or one ran less than a minute ago."""


@dataclass
class FoundDevice:
    ip: str
    device_id: str = ""
    model: str = ""
    name: str = ""
    firmware: str = ""
    tuner_count: int = 0
    kind: str = ""  # hdhomerun | hdhr_compatible
    methods: List[str] = field(default_factory=list)


@dataclass
class DiscoveryJob:
    id: str
    methods: List[str]
    cidrs: List[str]
    started_at: float
    finished_at: Optional[float] = None
    done: int = 0
    total: int = 0
    devices: Dict[str, FoundDevice] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)
    error: str = ""

    def as_dict(self) -> dict:
        return {
            "job_id": self.id,
            "methods": self.methods,
            "cidrs": self.cidrs,
            "running": self.finished_at is None,
            "progress": {"done": self.done, "total": self.total},
            "devices": [vars(d) for d in sorted(self.devices.values(), key=lambda d: d.ip)],
            "notes": self.notes,
            "error": self.error,
        }


# ── Raw methods (pure, injectable for tests) ─────────────────────────────────


def _hdhr_discover_packet() -> bytes:
    payload = bytes([0x01, 0x04]) + struct.pack(">I", 0xFFFFFFFF)  # any device type
    payload += bytes([0x02, 0x04]) + struct.pack(">I", 0xFFFFFFFF)  # any device id
    packet = struct.pack(">HH", 0x0002, len(payload)) + payload
    return packet + struct.pack("<I", zlib.crc32(packet) & 0xFFFFFFFF)


def parse_hdhr_reply(data: bytes) -> Optional[str]:
    """Device id from a discover reply, or None when the packet isn't one."""
    if len(data) < 8 or struct.unpack(">H", data[:2])[0] != 0x0003:
        return None
    body, crc = data[4:-4], data[-4:]
    if struct.pack("<I", zlib.crc32(data[:-4]) & 0xFFFFFFFF) != crc:
        return None
    i = 0
    while i + 2 <= len(body):
        tag, length = body[i], body[i + 1]
        value = body[i + 2 : i + 2 + length]
        if tag == 0x02 and length == 4:
            return "%08X" % struct.unpack(">I", value)[0]
        i += 2 + length
    return None


def udp_broadcast(timeout: float = 2.0) -> Dict[str, str]:
    """``{ip: device_id}`` from HDHomeRun's UDP discover (port 65001)."""
    found: Dict[str, str] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.25)
        try:
            sock.sendto(_hdhr_discover_packet(), ("255.255.255.255", 65001))
        except OSError as error:
            logger.debug("live_ota broadcast send failed: %s", error)
            return found
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            device_id = parse_hdhr_reply(data)
            if device_id and is_private_address(addr[0]):
                found[addr[0]] = device_id
    return found


def ssdp_search(timeout: float = 3.0) -> List[str]:
    """IPs that answer a MediaServer M-SEARCH. Callers confirm them with ``discover.json``."""
    message = (
        "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
        "MX: 2\r\nST: urn:schemas-upnp-org:device:MediaServer:1\r\n\r\n"
    ).encode()
    hits: set[str] = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(0.25)
        try:
            sock.sendto(message, ("239.255.255.250", 1900))
        except OSError:
            return []
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                _, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if is_private_address(addr[0]):
                hits.add(addr[0])
    return sorted(hits)


def probe_discover_json(client: httpx.Client, ip: str) -> Optional[dict]:
    try:
        response = client.get(f"http://{ip}/discover.json")
        if response.status_code != 200:
            return None
        data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("DeviceID") else None


def local_interface_cidrs() -> List[str]:
    """Best guess at this container's LAN address (the source of the default route)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
        except OSError:
            return []
    return [f"{ip}/24"]


# ── Jobs ─────────────────────────────────────────────────────────────────────


class Discovery:
    """One discovery job at a time, at most one start per minute."""

    def __init__(
        self,
        *,
        client_factory: Callable[[], httpx.Client] = lambda: httpx.Client(
            timeout=httpx.Timeout(SWEEP_TIMEOUT_S), follow_redirects=False
        ),
        broadcast: Callable[[], Dict[str, str]] = udp_broadcast,
        ssdp: Callable[[], List[str]] = ssdp_search,
        interfaces: Callable[[], List[str]] = local_interface_cidrs,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client_factory = client_factory
        self._broadcast = broadcast
        self._ssdp = ssdp
        self._interfaces = interfaces
        self._clock = clock
        self._lock = threading.Lock()
        self._jobs: Dict[str, DiscoveryJob] = {}
        self._last_start = -MIN_INTERVAL_S

    def plan(self, methods: Iterable[str], cidrs: Iterable[str], *, cloud_allowed: bool) -> tuple[List[str], List[str]]:
        wanted = [m for m in (methods or METHODS) if m in METHODS]
        if "cloud" in wanted and not cloud_allowed:
            wanted.remove("cloud")
        ranges = [str(n) for n in sweep_networks(cidrs)]
        if "sweep" in wanted and not ranges:
            guess = default_sweep_network(self._interfaces())
            if guess is not None:
                ranges = [str(guess)]
        return wanted, ranges

    def start(self, methods: Iterable[str], cidrs: Iterable[str], *, cloud_allowed: bool = False, run_async: bool = True) -> DiscoveryJob:
        wanted, ranges = self.plan(methods, cidrs, cloud_allowed=cloud_allowed)
        with self._lock:
            if any(job.finished_at is None for job in self._jobs.values()):
                raise DiscoveryBusy("A tuner search is already running.")
            now = self._clock()
            if now - self._last_start < MIN_INTERVAL_S:
                raise DiscoveryBusy("Wait a minute before searching again.")
            self._last_start = now
            job = DiscoveryJob(id=uuid.uuid4().hex[:12], methods=wanted, cidrs=ranges, started_at=time.time())
            if "sweep" in wanted and not ranges:
                job.notes.append(
                    "Couldn't tell which network to sweep (Docker bridge mode). Enter your home network range, "
                    "for example 192.168.1.0/24."
                )
            job.total = sum(ipaddress.ip_network(r).num_addresses for r in ranges) if "sweep" in wanted else 0
            self._jobs = {job.id: job}
        if run_async:
            threading.Thread(target=self._run, args=(job,), name="live-ota-discovery", daemon=True).start()
        else:
            self._run(job)
        return job

    def get(self, job_id: str) -> Optional[DiscoveryJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def _add(self, job: DiscoveryJob, ip: str, discover: Optional[dict], method: str, device_id: str = "") -> None:
        key = str((discover or {}).get("DeviceID") or device_id or ip).upper()
        with self._lock:
            device = job.devices.get(key) or FoundDevice(ip=ip)
            if discover:
                device.device_id = str(discover.get("DeviceID") or "").upper()
                device.model = str(discover.get("ModelNumber") or "")
                device.name = str(discover.get("FriendlyName") or "")
                device.firmware = str(discover.get("FirmwareVersion") or "")
                try:
                    device.tuner_count = int(discover.get("TunerCount") or 0)
                except (TypeError, ValueError):
                    device.tuner_count = 0
                device.kind = "hdhomerun" if is_silicondust(discover) else "hdhr_compatible"
            elif device_id and not device.device_id:
                device.device_id = device_id
            device.ip = ip
            if method not in device.methods:
                device.methods.append(method)
            job.devices[key] = device

    def _run(self, job: DiscoveryJob) -> None:
        try:
            with self._client_factory() as client:
                if "broadcast" in job.methods:
                    for ip, device_id in self._broadcast().items():
                        self._add(job, ip, probe_discover_json(client, ip), "broadcast", device_id)
                if "ssdp" in job.methods:
                    for ip in self._ssdp():
                        data = probe_discover_json(client, ip)
                        if data:
                            self._add(job, ip, data, "ssdp")
                if "cloud" in job.methods:
                    self._cloud(job, client)
                if "sweep" in job.methods:
                    self._sweep(job, client)
        except AddressNotAllowed as error:
            job.error = str(error)
        except Exception as error:  # noqa: BLE001 - a background job reports, never raises
            logger.warning("live_ota discovery failed: %s", type(error).__name__)
            job.error = "The search stopped unexpectedly. Try again, or add the tuner by address."
        finally:
            job.finished_at = time.time()
            logger.info(
                "live_ota discovery done: methods=%s devices=%d ms=%d",
                ",".join(job.methods),
                len(job.devices),
                int((job.finished_at - job.started_at) * 1000),
            )

    def _sweep(self, job: DiscoveryJob, client: httpx.Client) -> None:
        hosts = [str(ip) for r in job.cidrs for ip in ipaddress.ip_network(r).hosts()]
        job.total = len(hosts)

        def _one(ip: str) -> tuple[str, Optional[dict]]:
            return ip, probe_discover_json(client, ip)

        with concurrent.futures.ThreadPoolExecutor(max_workers=SWEEP_PARALLEL) as pool:
            for ip, data in pool.map(_one, hosts):
                job.done += 1
                if data:
                    self._add(job, ip, data, "sweep")

    def _cloud(self, job: DiscoveryJob, client: httpx.Client) -> None:
        try:
            response = client.get(CLOUD_DISCOVER_URL, timeout=5.0)
            rows = response.json() if response.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            job.notes.append("SiliconDust's discovery service didn't answer.")
            return
        for row in rows if isinstance(rows, list) else []:
            ip = str((row or {}).get("LocalIP") or "").split(":")[0]
            if ip and is_private_address(ip):
                data = probe_discover_json(client, ip)
                if data:
                    self._add(job, ip, data, "cloud")


_DISCOVERY: Optional[Discovery] = None


def get_discovery() -> Discovery:
    global _DISCOVERY
    if _DISCOVERY is None:
        _DISCOVERY = Discovery()
    return _DISCOVERY
