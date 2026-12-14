"""ATSC A/65 PSIP: the guide stations carry in their own signal.

``PsipCollector`` is fed the raw MPEG-TS the stream hub is already reading for a
viewer (passive collection: no extra tuner time). It reassembles sections from
the base PID ``0x1FFB`` and the EIT/ETT PIDs the MGT points to, and keeps:

- **TVCT** (0xC8): virtual channels, ``source_id`` → major.minor and short name.
- **EIT-k** (0xCB): events per ``source_id``: start (GPS seconds), length, title,
  and the content advisory (TV rating).
- **ETT** (0xCC): extended text, used as the programme description.
- **STT** (0xCD): the GPS → UTC offset (leap seconds).

``programs()`` returns plain dicts keyed by broadcast number (``"6.1"``).
Text segments with A/65 Huffman compression (types 1 and 2) are skipped; the
event still appears if it has another uncompressed title string.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

TS_PACKET = 188
BASE_PID = 0x1FFB
TABLE_MGT = 0xC7
TABLE_TVCT = 0xC8
TABLE_CVCT = 0xC9
TABLE_EIT = 0xCB
TABLE_ETT = 0xCC
TABLE_STT = 0xCD
DESC_CONTENT_ADVISORY = 0x87
GPS_UNIX_OFFSET = 315_964_800  # 1980-01-06 00:00:00 UTC
DEFAULT_GPS_UTC_OFFSET = 18  # leap seconds since 1980, until an STT says otherwise
MAX_EVENTS = 20_000
MAX_SECTION = 4096

_RATING_TEXT = re.compile(r"\bTV-(Y7|Y|G|PG|14|MA)\b", re.IGNORECASE)
# Region 1 (US): dimension 0 "Entire audience", dimension 5 "Children".
_US_DIM0 = {2: "TV-G", 3: "TV-PG", 4: "TV-14", 5: "TV-MA"}
_US_DIM5 = {1: "TV-Y", 2: "TV-Y7"}


def _crc_table() -> List[int]:
    table = []
    for i in range(256):
        crc = i << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if crc & 0x80000000 else (crc << 1)
        table.append(crc & 0xFFFFFFFF)
    return table


_CRC_TABLE = _crc_table()


def crc32_mpeg2(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC_TABLE[((crc >> 24) ^ byte) & 0xFF]
    return crc


# ── text ─────────────────────────────────────────────────────────────────────


def decode_mss(data: bytes, offset: int = 0) -> Tuple[str, int]:
    """Multiple string structure → (first decodable string, bytes consumed).

    Prefers English (``eng``) when several languages are sent.
    """
    if offset >= len(data):
        return "", 0
    pos = offset
    count = data[pos]
    pos += 1
    best = ""
    for _ in range(count):
        if pos + 4 > len(data):
            break
        lang = data[pos : pos + 3].decode("latin-1", errors="replace")
        segments = data[pos + 3]
        pos += 4
        text = ""
        decodable = True
        for _ in range(segments):
            if pos + 3 > len(data):
                break
            compression, mode, size = data[pos], data[pos + 1], data[pos + 2]
            raw = data[pos + 3 : pos + 3 + size]
            pos += 3 + size
            if compression != 0:
                decodable = False
                continue
            if mode == 0x3F:
                text += raw.decode("utf-16-be", errors="replace")
            elif mode <= 0x06 or 0x09 <= mode <= 0x10 or 0x20 <= mode <= 0x27 or 0x30 <= mode <= 0x33:
                # Unicode page ``mode``: each byte is the low byte of a code point.
                text += "".join(chr((mode << 8) | b) for b in raw)
            else:
                decodable = False
        text = text.replace("\x00", "").strip()
        if decodable and text and (not best or lang.lower() == "eng"):
            best = text
            if lang.lower() == "eng":
                # Still walk the rest to report the full length.
                pass
    return best, pos - offset


def rating_from_advisory(desc: bytes) -> Optional[str]:
    """Content advisory descriptor body → ``TV-PG`` style rating, if US region 1."""
    if not desc:
        return None
    regions = desc[0] & 0x3F
    pos = 1
    for _ in range(regions):
        if pos + 2 > len(desc):
            return None
        region = desc[pos]
        dims = desc[pos + 1]
        pos += 2
        values: Dict[int, int] = {}
        for _ in range(dims):
            if pos + 2 > len(desc):
                return None
            values[desc[pos]] = desc[pos + 1] & 0x0F
            pos += 2
        if pos >= len(desc):
            return None
        text_len = desc[pos]
        text, _used = decode_mss(desc[pos + 1 : pos + 1 + text_len]) if text_len else ("", 0)
        pos += 1 + text_len
        if region != 1:
            continue
        found = _RATING_TEXT.search(text or "")
        if found:
            return "TV-" + found.group(1).upper()
        if values.get(5) in _US_DIM5:
            return _US_DIM5[values[5]]
        if values.get(0) in _US_DIM0:
            return _US_DIM0[values[0]]
    return None


def _descriptors(data: bytes) -> Iterable[Tuple[int, bytes]]:
    pos = 0
    while pos + 2 <= len(data):
        tag, size = data[pos], data[pos + 1]
        yield tag, data[pos + 2 : pos + 2 + size]
        pos += 2 + size


# ── tables ───────────────────────────────────────────────────────────────────


@dataclass
class VirtualChannel:
    source_id: int
    major: int
    minor: int
    short_name: str
    program_number: int

    @property
    def number(self) -> str:
        return f"{self.major}.{self.minor}" if self.minor else str(self.major)


@dataclass
class Event:
    source_id: int
    event_id: int
    start_gps: int
    length: int
    title: str
    rating: Optional[str] = None


@dataclass
class PsipCollector:
    """Feed whole TS packets; read ``channels`` and ``programs()``."""

    gps_utc_offset: int = DEFAULT_GPS_UTC_OFFSET
    channels: Dict[int, VirtualChannel] = field(default_factory=dict)
    events: Dict[Tuple[int, int], Event] = field(default_factory=dict)
    texts: Dict[Tuple[int, int], str] = field(default_factory=dict)
    pids: Set[int] = field(default_factory=lambda: {BASE_PID})
    sections_seen: int = 0
    crc_errors: int = 0
    _buffers: Dict[int, bytearray] = field(default_factory=dict)
    _done: Set[Tuple[int, int, int, int, int]] = field(default_factory=set)
    changed: bool = False

    # TS → sections

    def feed(self, data: bytes) -> None:
        pids = self.pids
        for i in range(0, len(data) - TS_PACKET + 1, TS_PACKET):
            if data[i] != 0x47:
                continue
            pid = ((data[i + 1] & 0x1F) << 8) | data[i + 2]
            if pid not in pids:
                continue
            self._packet(pid, data[i : i + TS_PACKET])

    def _packet(self, pid: int, pkt: bytes) -> None:
        if pkt[1] & 0x80:  # transport error
            self._buffers.pop(pid, None)
            return
        start = bool(pkt[1] & 0x40)
        afc = (pkt[3] >> 4) & 0x3
        if not afc & 0x1:
            return
        pos = 4
        if afc & 0x2:
            pos += 1 + pkt[4]
        if pos >= TS_PACKET:
            return
        payload = pkt[pos:]
        buf = self._buffers.get(pid)
        if start:
            pointer = payload[0]
            if buf is not None and pointer:
                buf.extend(payload[1 : 1 + pointer])
                self._drain(pid, buf)
            buf = bytearray(payload[1 + pointer :])
            self._buffers[pid] = buf
        elif buf is not None:
            buf.extend(payload)
        else:
            return
        self._drain(pid, buf)

    def _drain(self, pid: int, buf: bytearray) -> None:
        while len(buf) >= 3:
            if buf[0] == 0xFF:
                buf.clear()
                return
            length = ((buf[1] & 0x0F) << 8) | buf[2]
            total = 3 + length
            if length > MAX_SECTION:
                buf.clear()
                return
            if len(buf) < total:
                return
            section = bytes(buf[:total])
            del buf[:total]
            self._section(section)

    # sections → tables

    def _section(self, sec: bytes) -> None:
        if len(sec) < 12 or not sec[1] & 0x80:
            return
        if crc32_mpeg2(sec) != 0:
            self.crc_errors += 1
            return
        table_id = sec[0]
        ext = (sec[3] << 8) | sec[4]
        version = (sec[5] >> 1) & 0x1F
        key = (table_id, ext, version, sec[6], len(sec))
        if table_id != TABLE_STT and key in self._done:
            return
        self._done.add(key)
        self.sections_seen += 1
        body = sec[9:-4]  # after protocol_version, before CRC
        try:
            if table_id == TABLE_MGT:
                self._mgt(body)
            elif table_id in (TABLE_TVCT, TABLE_CVCT):
                self._vct(body)
            elif table_id == TABLE_EIT:
                self._eit(ext, body)
            elif table_id == TABLE_ETT:
                self._ett(body)
            elif table_id == TABLE_STT:
                self._stt(body)
        except (IndexError, struct.error, ValueError):
            return  # a malformed section never stops collection

    def _mgt(self, body: bytes) -> None:
        count = struct.unpack_from(">H", body, 0)[0]
        pos = 2
        for _ in range(count):
            table_type, pid_raw = struct.unpack_from(">HH", body, pos)
            desc_len = struct.unpack_from(">H", body, pos + 9)[0] & 0x0FFF
            pid = pid_raw & 0x1FFF
            if 0x0100 <= table_type <= 0x017F or 0x0200 <= table_type <= 0x027F:
                self.pids.add(pid)
            pos += 11 + desc_len

    def _vct(self, body: bytes) -> None:
        count = body[0]
        pos = 1
        for _ in range(count):
            name = body[pos : pos + 14].decode("utf-16-be", errors="replace").replace("\x00", "").strip()
            word = struct.unpack_from(">I", body, pos + 14)[0]
            major = (word >> 18) & 0x3FF
            minor = (word >> 8) & 0x3FF
            program_number = struct.unpack_from(">H", body, pos + 24)[0]
            flags = struct.unpack_from(">H", body, pos + 26)[0]
            source_id = struct.unpack_from(">H", body, pos + 28)[0]
            desc_len = struct.unpack_from(">H", body, pos + 30)[0] & 0x03FF
            hidden = bool(flags & 0x1000)
            if not hidden and major:
                self.channels[source_id] = VirtualChannel(source_id, major, minor, name, program_number)
                self.changed = True
            pos += 32 + desc_len

    def _eit(self, source_id: int, body: bytes) -> None:
        count = body[0]
        pos = 1
        for _ in range(count):
            event_id = struct.unpack_from(">H", body, pos)[0] & 0x3FFF
            start = struct.unpack_from(">I", body, pos + 2)[0]
            length = (struct.unpack_from(">I", body, pos + 6)[0] >> 8) & 0xFFFFF
            title_len = body[pos + 9]
            title, _used = decode_mss(body[pos + 10 : pos + 10 + title_len])
            pos += 10 + title_len
            desc_len = struct.unpack_from(">H", body, pos)[0] & 0x0FFF
            descriptors = body[pos + 2 : pos + 2 + desc_len]
            pos += 2 + desc_len
            rating = None
            for tag, desc in _descriptors(descriptors):
                if tag == DESC_CONTENT_ADVISORY:
                    rating = rating_from_advisory(desc)
            if not title or length <= 0 or len(self.events) >= MAX_EVENTS:
                continue
            self.events[(source_id, event_id)] = Event(source_id, event_id, start, length, title, rating)
            self.changed = True

    def _ett(self, body: bytes) -> None:
        etm_id = struct.unpack_from(">I", body, 0)[0]
        if etm_id & 0x3 != 0x2:
            return  # channel ETT, not an event's
        source_id = etm_id >> 16
        event_id = (etm_id >> 2) & 0x3FFF
        text, _used = decode_mss(body, 4)
        if text:
            self.texts[(source_id, event_id)] = text
            self.changed = True

    def _stt(self, body: bytes) -> None:
        offset = body[4]
        if 0 <= offset < 60:
            self.gps_utc_offset = offset

    # output

    def unix_time(self, gps_seconds: int) -> float:
        return float(gps_seconds + GPS_UNIX_OFFSET - self.gps_utc_offset)

    def programs(self) -> List[Dict[str, object]]:
        out: List[Dict[str, object]] = []
        for (source_id, event_id), event in self.events.items():
            channel = self.channels.get(source_id)
            if channel is None:
                continue
            start = self.unix_time(event.start_gps)
            out.append(
                {
                    "number": channel.number,
                    "channel_name": channel.short_name,
                    "start": start,
                    "stop": start + event.length,
                    "title": event.title,
                    "description": self.texts.get((source_id, event_id)),
                    "rating": event.rating,
                }
            )
        out.sort(key=lambda p: (str(p["number"]), float(p["start"])))  # type: ignore[arg-type]
        return out
