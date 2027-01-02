"""Advertise the household on the LAN as ``_projectionist._tcp``.

The advertisement carries a name and a public fingerprint. It never carries
a secret. Docker bridge often cannot advertise; the docs say so.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import socket
import struct
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SERVICE_TYPE = "_projectionist._tcp"
MDNS_GROUP = "224.0.0.251"
MDNS_PORT = 5353
_TTL = 120

_started = False
_lock = threading.Lock()
_status: dict[str, Any] = {"advertising": False, "reason": "not started"}
_stop = threading.Event()
_thread: threading.Thread | None = None
_sock: socket.socket | None = None


def public_server_id(data_dir: Path | None = None) -> str:
    root = Path(data_dir or os.environ.get("DATA_DIR", "/config"))
    path = root / "server-id"
    try:
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        value = secrets.token_hex(16)
        path.write_text(value + "\n", encoding="utf-8")
        return value
    except OSError:
        return secrets.token_hex(16)


def public_fingerprint(server_id: str | None = None) -> str:
    raw = server_id or public_server_id()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def advertisement_record(*, name: str = "Projectionist", port: int = 8788) -> dict[str, Any]:
    fingerprint = public_fingerprint()
    return {
        "name": name,
        "type": SERVICE_TYPE,
        "port": port,
        "txt": {"fingerprint": fingerprint},
    }


def bonjour_status() -> dict[str, Any]:
    with _lock:
        return dict(_status)


def _encode_name(name: str) -> bytes:
    out = bytearray()
    for label in name.strip(".").split("."):
        raw = label.encode("utf-8")
        if not raw or len(raw) > 63:
            raise ValueError("bad DNS label")
        out.append(len(raw))
        out.extend(raw)
    out.append(0)
    return bytes(out)


def _decode_name(packet: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumped = False
    cursor = offset
    end = offset
    hops = 0
    while True:
        if cursor >= len(packet) or hops > 10:
            raise ValueError("bad DNS name")
        length = packet[cursor]
        if length == 0:
            if not jumped:
                end = cursor + 1
            break
        if length & 0xC0 == 0xC0:
            if cursor + 1 >= len(packet):
                raise ValueError("bad DNS pointer")
            pointer = ((length & 0x3F) << 8) | packet[cursor + 1]
            if not jumped:
                end = cursor + 2
            cursor = pointer
            jumped = True
            hops += 1
            continue
        cursor += 1
        labels.append(packet[cursor : cursor + length].decode("utf-8", "replace"))
        cursor += length
        if not jumped:
            end = cursor
    return ".".join(labels), end


def _rr(name: str, rtype: int, rdata: bytes, *, cache_flush: bool = True) -> bytes:
    klass = 0x8001 if cache_flush else 0x0001
    return _encode_name(name) + struct.pack("!HHIH", rtype, klass, _TTL, len(rdata)) + rdata


def instance_name(record: dict[str, Any]) -> str:
    fingerprint = str((record.get("txt") or {}).get("fingerprint") or "host")
    label = f"{record.get('name') or 'Projectionist'}-{fingerprint[:8]}"
    return f"{label}.{SERVICE_TYPE}.local"


def announcement_packet(
    record: dict[str, Any],
    *,
    host: str,
    address: str,
    query_id: int = 0,
    question: bytes = b"",
    cache_flush: bool = True,
) -> bytes:
    instance = instance_name(record)
    service = f"{SERVICE_TYPE}.local"
    target = f"{host}.local"
    txt = b"".join(
        bytes([len(item)]) + item
        for item in (
            f"fingerprint={record['txt']['fingerprint']}".encode("utf-8"),
        )
    )
    srv = struct.pack("!HHH", 0, 0, int(record["port"])) + _encode_name(target)
    answers = b"".join(
        [
            _rr(service, 12, _encode_name(instance), cache_flush=False),
            _rr(instance, 33, srv, cache_flush=cache_flush),
            _rr(instance, 16, txt, cache_flush=cache_flush),
            _rr(target, 1, socket.inet_aton(address), cache_flush=cache_flush),
        ]
    )
    qdcount = 1 if question else 0
    header = struct.pack("!HHHHHH", int(query_id) & 0xFFFF, 0x8400, qdcount, 4, 0, 0)
    return header + question + answers


def _local_ipv4(bind_host: str = "") -> str:
    cleaned = str(bind_host or "").strip()
    if cleaned and cleaned not in {"0.0.0.0", "::", ""}:
        if cleaned in {"127.0.0.1", "::1", "localhost"}:
            return ""
        return cleaned
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("1.1.1.1", 80))
        address = probe.getsockname()[0]
    except OSError:
        address = ""
    finally:
        probe.close()
    if not address or address.startswith("127."):
        return ""
    return address


def _hostname() -> str:
    raw = socket.gethostname().split(".")[0] or "projectionist"
    cleaned = "".join(ch if ch.isalnum() or ch == "-" else "-" for ch in raw)
    return cleaned[:63] or "projectionist"


def _open_socket(address: str = "") -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    sock.bind(("", MDNS_PORT))
    iface = address if address and not address.startswith("127.") else "0.0.0.0"
    membership = struct.pack("=4s4s", socket.inet_aton(MDNS_GROUP), socket.inet_aton(iface))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
    if iface != "0.0.0.0":
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(iface))
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    sock.settimeout(1.0)
    return sock


def _question_wants_us(packet: bytes, record: dict[str, Any], host: str) -> tuple[bool, int, bytes, bool]:
    if len(packet) < 12:
        return False, 0, b"", False
    query_id, flags, qdcount, *_rest = struct.unpack("!HHHHHH", packet[:12])
    if flags & 0x8000:
        return False, 0, b"", False
    offset = 12
    instance = instance_name(record).lower()
    target = f"{host}.local".lower()
    wanted = {f"{SERVICE_TYPE}.local".lower(), SERVICE_TYPE.lower(), instance, target}
    try:
        for _ in range(qdcount):
            start = offset
            name, offset = _decode_name(packet, offset)
            if offset + 4 > len(packet):
                return False, 0, b"", False
            qtype, qclass = struct.unpack("!HH", packet[offset : offset + 4])
            offset += 4
            unicast = bool(qclass & 0x8000)
            if name.lower() in wanted and qtype in {1, 12, 16, 33, 255}:
                return True, query_id, packet[start:offset], unicast
    except (ValueError, struct.error):
        return False, 0, b"", False
    return False, 0, b"", False


def _serve(record: dict[str, Any], sock: socket.socket, bind_host: str) -> None:
    host = _hostname()
    address = _local_ipv4(bind_host)
    if not address:
        logger.info("Bonjour has no LAN address to advertise.")
        return
    packet = announcement_packet(record, host=host, address=address)
    try:
        sock.sendto(packet, (MDNS_GROUP, MDNS_PORT))
    except OSError as exc:
        logger.info("Bonjour announcement failed: %s", exc)
    while not _stop.is_set():
        try:
            data, addr = sock.recvfrom(2048)
        except socket.timeout:
            refreshed = _local_ipv4(bind_host)
            if refreshed and refreshed != address:
                address = refreshed
                packet = announcement_packet(record, host=host, address=address)
            continue
        except OSError:
            break
        wants, query_id, question, unicast = _question_wants_us(data, record, host)
        if not wants:
            continue
        try:
            if unicast or (addr and addr[1] != MDNS_PORT):
                reply = announcement_packet(
                    record,
                    host=host,
                    address=address,
                    query_id=query_id,
                    question=question,
                    cache_flush=False,
                )
                sock.sendto(reply, addr)
            else:
                sock.sendto(packet, (MDNS_GROUP, MDNS_PORT))
        except OSError:
            continue


def start_bonjour(*, port: int = 8788, bind_host: str = "") -> dict[str, Any]:
    """Best-effort LAN advertisement. Failure is recorded, never fatal."""
    global _started, _thread, _sock
    record = advertisement_record(port=port)
    with _lock:
        if _started:
            return dict(_status)
        _started = True
    advertising = False
    reason = (
        "Docker bridge often cannot advertise _projectionist._tcp. "
        "Use a network mode that can advertise, or type the address."
    )
    address = _local_ipv4(bind_host)
    if not address:
        advertising = False
        reason = "Bonjour has no LAN address to advertise."
        with _lock:
            _status.update({"advertising": advertising, "reason": reason, "record": record})
        return dict(_status)
    try:
        sock = _open_socket(address)
        _sock = sock
        _stop.clear()
        _thread = threading.Thread(
            target=_serve, args=(record, sock, bind_host), name="projectionist-bonjour", daemon=True
        )
        _thread.start()
        advertising = True
        reason = "Advertising _projectionist._tcp on this network."
    except OSError as exc:
        reason = (
            "Could not advertise _projectionist._tcp on this network. "
            "Docker bridge often cannot advertise; type the address. "
            f"({exc})"
        )
        advertising = False
    with _lock:
        _status.update(
            {
                "advertising": advertising,
                "reason": reason,
                "record": record,
            }
        )
        snapshot = dict(_status)
    logger.info("Bonjour advertisement: %s", reason)
    return snapshot


def stop_bonjour() -> None:
    """Stop the advertiser. Tests use this so the next start can bind again."""
    global _started, _thread, _sock
    _stop.set()
    sock = _sock
    _sock = None
    if sock is not None:
        try:
            sock.close()
        except OSError:
            pass
    thread = _thread
    _thread = None
    if thread is not None:
        thread.join(timeout=2)
    with _lock:
        _started = False
        _status.update({"advertising": False, "reason": "stopped"})
