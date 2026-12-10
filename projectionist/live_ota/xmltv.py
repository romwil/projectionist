"""Streaming XMLTV reader for antenna guide providers.

Every guide source ends up here: XMLTV by URL or file, the HDHomeRun guide, an
M3U source's own guide. The reader walks the document with expat and yields one
event per ``<channel>`` and ``<programme>``, so a large file never sits in
memory whole.

Safety: a document that declares a DTD entity is refused (no XXE, no entity
expansion), external entities are never fetched, and the input is capped by
uncompressed size and by wall time. ``.xml.gz`` is detected by its magic bytes.
"""

from __future__ import annotations

import gzip
import io
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import BinaryIO, Callable, Dict, Iterator, List, Optional, Union
from xml.parsers import expat

MAX_BYTES = 200 * 1024 * 1024
MAX_SECONDS = 60.0
READ_CHUNK = 64 * 1024


class XmltvError(ValueError):
    """The document isn't XMLTV we can read, or broke a size, time or safety cap."""


@dataclass
class GuideChannel:
    id: str
    display_names: List[str] = field(default_factory=list)
    icon_url: str = ""


@dataclass
class GuideProgramme:
    channel: str
    start: float
    stop: float
    title: str
    subtitle: str = ""
    description: str = ""
    episode_ns: str = ""
    episode_onscreen: str = ""
    categories: List[str] = field(default_factory=list)
    rating_system: str = ""
    rating: str = ""
    icon_url: str = ""
    is_new: bool = False
    is_premiere: bool = False
    previously_shown: bool = False


Event = Union[GuideChannel, GuideProgramme]

_DATE_RE = re.compile(r"^\s*(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?\s*([+-]\d{4}|Z|UTC|GMT)?\s*$")


def parse_xmltv_time(raw: object) -> Optional[float]:
    """``20261210180000 -0500`` → epoch seconds. A missing offset means UTC. Bad → None."""
    match = _DATE_RE.match(str(raw or ""))
    if not match:
        return None
    year, month, day, hour, minute, second, offset = match.groups()
    try:
        moment = datetime(
            int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0), tzinfo=timezone.utc
        )
    except ValueError:
        return None
    if offset and offset[0] in "+-":
        sign = 1 if offset[0] == "+" else -1
        delta = timedelta(hours=int(offset[1:3]), minutes=int(offset[3:5]))
        moment = moment - sign * delta
    return moment.timestamp()


class _CappedReader:
    """Counts bytes read (after gunzip) and enforces the size and time caps."""

    def __init__(self, raw: BinaryIO, *, max_bytes: int, deadline: float, clock: Callable[[], float]) -> None:
        self._raw = raw
        self._max = max_bytes
        self._deadline = deadline
        self._clock = clock
        self.total = 0

    def read(self, size: int = READ_CHUNK) -> bytes:
        if self._clock() > self._deadline:
            raise XmltvError("The guide took too long to read.")
        chunk = self._raw.read(size)
        self.total += len(chunk)
        if self.total > self._max:
            raise XmltvError("The guide is larger than 200 MB.")
        return chunk


def _maybe_gunzip(stream: BinaryIO) -> BinaryIO:
    head = stream.read(2)
    rest = io.BufferedReader(_Prefixed(head, stream))  # type: ignore[arg-type]
    if head == b"\x1f\x8b":
        return gzip.GzipFile(fileobj=rest, mode="rb")  # type: ignore[return-value]
    return rest  # type: ignore[return-value]


class _Prefixed(io.RawIOBase):
    """Puts back the bytes read to sniff gzip."""

    def __init__(self, prefix: bytes, stream: BinaryIO) -> None:
        self._prefix = prefix
        self._stream = stream

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:  # type: ignore[override]
        if self._prefix:
            n = min(len(buffer), len(self._prefix))
            buffer[:n] = self._prefix[:n]
            self._prefix = self._prefix[n:]
            return n
        data = self._stream.read(len(buffer))
        n = len(data)
        buffer[:n] = data
        return n


def iter_xmltv(
    stream: BinaryIO,
    *,
    max_bytes: int = MAX_BYTES,
    max_seconds: float = MAX_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[Event]:
    """Yield channels and programmes as they close. Raises :class:`XmltvError`."""
    try:
        source = _maybe_gunzip(stream)
    except OSError as error:
        raise XmltvError("The guide couldn't be read.") from error
    reader = _CappedReader(source, max_bytes=max_bytes, deadline=clock() + max_seconds, clock=clock)
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

    def refuse_entity(*_args) -> None:
        raise XmltvError("The guide declares XML entities, which aren't allowed.")

    parser.EntityDeclHandler = refuse_entity
    parser.UnparsedEntityDeclHandler = refuse_entity
    parser.ExternalEntityRefHandler = lambda *_a: 0  # never fetch

    pending: List[Event] = []
    state: Dict[str, object] = {"channel": None, "programme": None, "text": [], "tag": ""}
    path: List[str] = []

    def start(name: str, attrs: Dict[str, str]) -> None:
        path.append(name)
        state["text"] = []
        if name == "channel" and len(path) == 2:
            state["channel"] = GuideChannel(id=str(attrs.get("id") or "").strip())
        elif name == "programme" and len(path) == 2:
            start_at = parse_xmltv_time(attrs.get("start"))
            stop_at = parse_xmltv_time(attrs.get("stop"))
            state["programme"] = (
                GuideProgramme(
                    channel=str(attrs.get("channel") or "").strip(),
                    start=start_at,
                    stop=stop_at if stop_at is not None else 0.0,
                    title="",
                )
                if start_at is not None
                else False  # a programme with a bad start date is skipped
            )
        elif name == "episode-num":
            state["system"] = str(attrs.get("system") or "")
        elif name == "rating" and isinstance(state.get("programme"), GuideProgramme):
            state["rating_system"] = str(attrs.get("system") or "")
        elif name == "icon":
            src = str(attrs.get("src") or "").strip()
            channel = state.get("channel")
            programme = state.get("programme")
            if isinstance(programme, GuideProgramme) and not programme.icon_url and len(path) == 3:
                programme.icon_url = src
            elif isinstance(channel, GuideChannel) and not channel.icon_url and len(path) == 3:
                channel.icon_url = src
        elif name == "new":
            if isinstance(state.get("programme"), GuideProgramme):
                state["programme"].is_new = True  # type: ignore[union-attr]
        elif name == "premiere":
            if isinstance(state.get("programme"), GuideProgramme):
                state["programme"].is_premiere = True  # type: ignore[union-attr]
        elif name == "previously-shown":
            if isinstance(state.get("programme"), GuideProgramme):
                state["programme"].previously_shown = True  # type: ignore[union-attr]

    def chars(data: str) -> None:
        text = state["text"]
        if isinstance(text, list) and sum(len(t) for t in text) < 8000:
            text.append(data)

    def end(name: str) -> None:
        text = "".join(state["text"]).strip() if isinstance(state["text"], list) else ""  # type: ignore[arg-type]
        depth = len(path)
        path.pop()
        state["text"] = []
        channel = state.get("channel")
        programme = state.get("programme")
        if name == "channel" and depth == 2 and isinstance(channel, GuideChannel):
            if channel.id:
                pending.append(channel)
            state["channel"] = None
            return
        if name == "programme" and depth == 2:
            if isinstance(programme, GuideProgramme) and programme.channel and programme.title:
                if programme.stop <= programme.start:
                    programme.stop = 0.0  # the writer fills it from the next programme
                pending.append(programme)
            state["programme"] = None
            return
        if isinstance(channel, GuideChannel) and name == "display-name" and depth == 3 and text:
            channel.display_names.append(text[:120])
        elif isinstance(programme, GuideProgramme):
            if name == "title" and depth == 3 and not programme.title:
                programme.title = text[:300]
            elif name == "sub-title" and depth == 3 and not programme.subtitle:
                programme.subtitle = text[:300]
            elif name == "desc" and depth == 3 and not programme.description:
                programme.description = text[:4000]
            elif name == "category" and depth == 3 and text and len(programme.categories) < 8:
                programme.categories.append(text[:60])
            elif name == "episode-num" and depth == 3:
                system = str(state.get("system") or "")
                if system == "xmltv_ns" and not programme.episode_ns:
                    programme.episode_ns = text[:40]
                elif system == "onscreen" and not programme.episode_onscreen:
                    programme.episode_onscreen = text[:40]
            elif name == "value" and depth == 4 and path and path[-1] == "rating" and not programme.rating:
                programme.rating = text[:20]
                programme.rating_system = str(state.get("rating_system") or "")[:40]

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars

    try:
        while True:
            chunk = reader.read(READ_CHUNK)
            if not chunk:
                parser.Parse(b"", True)
                yield from pending
                pending.clear()
                return
            parser.Parse(chunk, False)
            if pending:
                yield from pending
                pending.clear()
    except expat.ExpatError as error:
        raise XmltvError(f"The guide isn't valid XML ({expat.ErrorString(error.code)}).") from error
    except (OSError, EOFError, gzip.BadGzipFile) as error:
        raise XmltvError("The guide couldn't be read.") from error


def channel_number(names: List[str]) -> str:
    """The first display name that looks like a broadcast number (``6.1``, ``6-1``, ``106``)."""
    for name in names:
        text = name.strip()
        match = re.fullmatch(r"(\d{1,4})(?:[.\-](\d{1,3}))?", text)
        if match:
            return f"{int(match.group(1))}.{int(match.group(2))}" if match.group(2) else str(int(match.group(1)))
        match = re.match(r"^(\d{1,4})[.\-](\d{1,3})\s", text)
        if match:
            return f"{int(match.group(1))}.{int(match.group(2))}"
    return ""
