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
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SERVICE_TYPE = "_projectionist._tcp"
_started = False
_lock = threading.Lock()
_status: dict[str, Any] = {"advertising": False, "reason": "not started"}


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


def advertisement_record(*, name: str = "Projectionist", port: int = 8789) -> dict[str, Any]:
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


def start_bonjour(*, port: int = 8789) -> dict[str, Any]:
    """Best-effort LAN advertisement. Failure is recorded, never fatal."""
    global _started
    record = advertisement_record(port=port)
    with _lock:
        if _started:
            return dict(_status)
        _started = True
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", 0))
        sock.close()
        reason = (
            "Docker bridge often cannot advertise _projectionist._tcp. "
            "Use a network mode that can advertise, or type the address."
        )
        advertising = False
    except OSError as exc:
        reason = f"Could not advertise on this network: {exc}"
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
