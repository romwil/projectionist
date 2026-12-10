"""Build synthetic ATSC PSIP sections and TS packets for tests (A/65 layouts).

Every name, number and title here is a placeholder; no broadcast capture is used.
"""

from __future__ import annotations

import struct
from typing import Iterable, List, Optional, Tuple

from projectionist.live_ota.psip import BASE_PID, GPS_UNIX_OFFSET, crc32_mpeg2


def mss(text: str, lang: str = "eng", mode: int = 0x00, compression: int = 0) -> bytes:
    raw = text.encode("utf-16-be") if mode == 0x3F else text.encode("latin-1")
    return bytes([1]) + lang.encode() + bytes([1, compression, mode, len(raw)]) + raw


def section(table_id: int, ext: int, body: bytes, version: int = 1, number: int = 0) -> bytes:
    payload = struct.pack(">H", ext) + bytes([0xC1 | (version << 1), number, 0, 0]) + body
    length = len(payload) + 4
    head = bytes([table_id, 0xF0 | (length >> 8), length & 0xFF])
    data = head + payload
    return data + struct.pack(">I", crc32_mpeg2(data))


def mgt(eit_pid: int, ett_pid: int) -> bytes:
    def entry(table_type: int, pid: int) -> bytes:
        return struct.pack(">HHBIH", table_type, 0xE000 | pid, 0xE0, 100, 0xF000)

    body = struct.pack(">H", 3) + entry(0x0000, BASE_PID) + entry(0x0100, eit_pid) + entry(0x0200, ett_pid)
    return section(0xC7, 0, body + struct.pack(">H", 0xF000))


def tvct(channels: Iterable[Tuple[str, int, int, int]], hidden: Iterable[int] = ()) -> bytes:
    rows = list(channels)
    body = bytes([len(rows)])
    for name, major, minor, source_id in rows:
        word = (0xF << 28) | (major << 18) | (minor << 8) | 0x04
        flags = 0x0002 | (0x1000 if source_id in hidden else 0)
        body += name.ljust(7, "\x00")[:7].encode("utf-16-be")
        body += struct.pack(">IIHHHHH", word, 0, 1, minor or 1, flags, source_id, 0xFC00)
    body += struct.pack(">H", 0xFC00)
    return section(0xC8, 0x0101, body)


def advisory(text: str = "", dims: Optional[List[Tuple[int, int]]] = None) -> bytes:
    dims = dims or []
    region = bytes([1, len(dims)]) + b"".join(bytes([d, 0xF0 | v]) for d, v in dims)
    desc_text = mss(text) if text else b""
    body = bytes([0xC0 | 1]) + region + bytes([len(desc_text)]) + desc_text
    return bytes([0x87, len(body)]) + body


def eit(source_id: int, events: Iterable[Tuple[int, float, int, bytes, bytes]]) -> bytes:
    """events: (event_id, unix_start, length_s, title_mss, descriptors)."""
    rows = list(events)
    body = bytes([len(rows)])  # num_events_in_section
    for event_id, unix_start, length, title, descs in rows:
        gps = int(unix_start) - GPS_UNIX_OFFSET + 18
        body += struct.pack(">HI", 0xC000 | event_id, gps)
        body += struct.pack(">I", (0xC0 << 24) | (length << 8) | len(title))[:4]
        body += title + struct.pack(">H", 0xF000 | len(descs)) + descs
    return section(0xCB, source_id, body)


def ett(source_id: int, event_id: int, text: str) -> bytes:
    etm = (source_id << 16) | (event_id << 2) | 0x2
    return section(0xCC, 0, struct.pack(">I", etm) + mss(text))


def stt(offset: int = 18) -> bytes:
    return section(0xCD, 0, struct.pack(">IBH", 0, offset, 0))


def packets(pid: int, sections: Iterable[bytes], cc_start: int = 0) -> bytes:
    """Pack sections into 188-byte TS packets, splitting across packets."""
    stream = b"".join(sections)
    out = b""
    cc = cc_start
    first = True
    pos = 0
    while pos < len(stream) or first:
        if first:
            head = bytes([0x47, 0x40 | (pid >> 8), pid & 0xFF, 0x10 | (cc & 0xF), 0x00])
            room = 188 - len(head)
            first = False
        else:
            head = bytes([0x47, pid >> 8, pid & 0xFF, 0x10 | (cc & 0xF)])
            room = 188 - len(head)
        chunk = stream[pos : pos + room]
        pos += room
        out += head + chunk + b"\xff" * (room - len(chunk))
        cc += 1
    return out
