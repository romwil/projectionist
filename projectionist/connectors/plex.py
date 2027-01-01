"""Plex API connector with rich library metadata."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from projectionist.connectors.http import (
    merge_plex_provider_ids,
    optional_int,
    request_empty,
    request_xml,
)

if TYPE_CHECKING:
    from projectionist.watch_tracker.plex_history import PlexHistoryPage

PLEX_LIBRARY_IDENTIFIER = "com.plexapp.plugins.library"

logger = logging.getLogger(__name__)


def normalize_stars(stars: float | int) -> float:
    """Normalize CuratorX star ratings to 0.5–5.0 in half-star steps (Plex-compatible)."""
    try:
        value = float(stars)
    except (TypeError, ValueError) as error:
        raise ValueError("stars must be a number between 0.5 and 5") from error
    half = round(value * 2) / 2.0
    if half < 0.5 or half > 5.0:
        raise ValueError("stars must be between 0.5 and 5 in 0.5 increments")
    return half


def stars_to_plex_rating(stars: float | int) -> int:
    """Map CuratorX stars (0.5–5) to Plex's 1–10 userRating scale (2× stars)."""
    return int(normalize_stars(stars) * 2)


def plex_rating_to_stars(plex_rating: Optional[float | int]) -> Optional[float]:
    """Map Plex userRating (1–10) back to CuratorX half-stars (0.5–5)."""
    if plex_rating is None:
        return None
    try:
        rating = float(plex_rating)
    except (TypeError, ValueError):
        return None
    if rating <= 0:
        return None
    return normalize_stars(rating / 2.0)


def runtime_minutes_from_ms(duration_ms: Optional[int]) -> Optional[int]:
    """Round millisecond duration to the nearest minute (half-up, matching JS Math.round)."""
    if duration_ms is None:
        return None
    try:
        ms = int(duration_ms)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    return max(1, (ms + 30_000) // 60_000)


def plex_watch_url(machine_id: str, rating_key: str) -> str:
    """Build an app.plex.tv deep link that opens a library item for playback."""
    server = str(machine_id or "").strip()
    key = str(rating_key or "").strip()
    if not server or not key:
        return ""
    metadata_key = urllib.parse.quote(f"/library/metadata/{key}", safe="")
    return f"https://app.plex.tv/desktop/#!/server/{urllib.parse.quote(server, safe='')}/details?key={metadata_key}"


_cached_plex_identity: Optional[tuple[str, str]] = None  # (machine_id, friendly_name)
# Failures are negative-cached: /api/library/stats (every app-shell load) and
# /api/plex/machine-id used to re-hit a slow/down Plex with a multi-second timeout
# on *every* request.
_PLEX_IDENTITY_RETRY_SECONDS = 60.0
_plex_identity_failed: Optional[tuple[str, float]] = None  # (base_url, monotonic failed_at)


def cached_plex_identity(base_url: str, token: str, *, timeout: int = 30) -> tuple[str, str]:
    """Return process-cached (machineIdentifier, friendlyName) when the server is reachable."""
    global _cached_plex_identity, _plex_identity_failed
    if _cached_plex_identity is not None:
        return _cached_plex_identity
    if not str(base_url or "").strip() or not str(token or "").strip():
        return ("", "")
    failed = _plex_identity_failed
    if (
        failed is not None
        and failed[0] == base_url
        and time.monotonic() - failed[1] < _PLEX_IDENTITY_RETRY_SECONDS
    ):
        return ("", "")
    try:
        identity = PlexClient(base_url, token, timeout=timeout).server_identity()
    except Exception:
        _plex_identity_failed = (base_url, time.monotonic())
        return ("", "")
    _plex_identity_failed = None
    _cached_plex_identity = identity
    return identity


def cached_machine_identifier(base_url: str, token: str, *, timeout: int = 30) -> str:
    """Return a process-cached Plex machineIdentifier when the server is reachable."""
    machine_id, _ = cached_plex_identity(base_url, token, timeout=timeout)
    return machine_id


def cached_plex_friendly_name(base_url: str, token: str, *, timeout: int = 30) -> str:
    """Return a process-cached Plex friendlyName when the server is reachable."""
    _, friendly_name = cached_plex_identity(base_url, token, timeout=timeout)
    return friendly_name


@dataclass
class PlexSection:
    key: str
    title: str
    type: str
    locations: List[str] = field(default_factory=list)


@dataclass
class PlexPerson:
    kind: str  # Role | Director | Writer | Producer
    name: str
    key: str = ""
    role: str = ""
    thumb: str = ""


@dataclass
class PlexLibraryItem:
    rating_key: str
    media_type: str  # movie | show
    title: str
    year: Optional[int]
    summary: str = ""
    thumb: str = ""
    art: str = ""
    guid: str = ""
    genres: List[str] = field(default_factory=list)
    directors: List[str] = field(default_factory=list)
    cast: List[str] = field(default_factory=list)
    content_rating: str = ""
    duration_ms: Optional[int] = None
    view_offset_ms: Optional[int] = None
    view_count: int = 0
    added_at: Optional[int] = None
    last_viewed_at: Optional[int] = None
    tmdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    imdb_id: Optional[str] = None
    file_size: int = 0
    season_count: Optional[int] = None
    leaf_count: Optional[int] = None
    viewed_leaf_count: Optional[int] = None
    user_rating_stars: Optional[float] = None
    tagline: str = ""
    studio: str = ""
    originally_available: str = ""
    audience_rating: Optional[float] = None
    audience_rating_image: str = ""
    countries: List[str] = field(default_factory=list)
    collections: List[str] = field(default_factory=list)
    people: List[PlexPerson] = field(default_factory=list)
    # A section listing leaves out most people and genres; a title's own page has them.
    complete: bool = False


@dataclass
class PlexSeason:
    rating_key: str
    season_number: Optional[int]
    title: str = ""
    leaf_count: int = 0
    viewed_leaf_count: int = 0


@dataclass
class PlexEpisode:
    rating_key: str
    title: str
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    runtime_minutes: Optional[int] = None
    view_offset_ms: Optional[int] = None
    duration_ms: Optional[int] = None
    view_count: int = 0
    last_viewed_at: Optional[int] = None
    added_at: Optional[int] = None
    file_size: int = 0
    aired_at: str = ""
    user_rating_stars: Optional[float] = None
    summary: str = ""
    thumb: str = ""
    markers: Optional[Dict[str, Optional[Dict[str, int]]]] = None
    season_rating_key: str = ""


_MARKER_TYPES = ("intro", "credits")


def empty_markers() -> Dict[str, Optional[Dict[str, int]]]:
    """Return a fresh empty marker map with stable ``intro`` and ``credits`` keys."""
    return {"intro": None, "credits": None}


def _marker_span(start_raw: Any, end_raw: Any) -> Optional[Dict[str, int]]:
    start = optional_int(start_raw)
    end = optional_int(end_raw)
    if start is None or end is None or start < 0 or end <= start:
        return None
    return {"start_ms": int(start), "end_ms": int(end)}


def _is_final_flag(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    return str(raw or "").strip().lower() in {"1", "true", "yes"}


def _record_marker(
    target: Dict[str, Optional[Dict[str, int]]],
    kind_raw: Any,
    start_raw: Any,
    end_raw: Any,
    *,
    is_final: bool = False,
    final_flags: Optional[Dict[str, bool]] = None,
) -> None:
    kind = str(kind_raw or "").strip().lower()
    if kind not in _MARKER_TYPES:
        return
    span = _marker_span(start_raw, end_raw)
    if span is None:
        return
    existing = target[kind]
    existing_final = bool(final_flags.get(kind)) if final_flags is not None else False
    if kind == "credits" and final_flags is not None:
        if is_final and not existing_final:
            target[kind] = span
            final_flags[kind] = True
            return
        if existing_final and not is_final:
            return
    if existing is None or span["start_ms"] < existing["start_ms"]:
        target[kind] = span
        if final_flags is not None:
            final_flags[kind] = is_final


def _extract_marker_list(
    target: Dict[str, Optional[Dict[str, int]]],
    items: Sequence[Any],
) -> None:
    final_flags: Dict[str, bool] = {}
    for item in items:
        if isinstance(item, Mapping):
            _record_marker(
                target,
                item.get("type"),
                item.get("startTimeOffset")
                if item.get("startTimeOffset") is not None
                else item.get("start_ms"),
                item.get("endTimeOffset")
                if item.get("endTimeOffset") is not None
                else item.get("end_ms"),
                is_final=_is_final_flag(item.get("final")),
                final_flags=final_flags,
            )
        elif hasattr(item, "attrib"):
            attrib = getattr(item, "attrib", {}) or {}
            _record_marker(
                target,
                attrib.get("type"),
                attrib.get("startTimeOffset"),
                attrib.get("endTimeOffset"),
                is_final=_is_final_flag(attrib.get("final")),
                final_flags=final_flags,
            )


def parse_plex_markers(source: Any) -> Dict[str, Optional[Dict[str, int]]]:
    """Extract normalized ``intro`` and ``credits`` markers from Plex XML or JSON.

    Accepts a Plex XML ``Element`` (``<Video>``, ``<MediaContainer>``, or ``<Marker>``),
    a Plex JSON dict (``{"Marker": [...]}`` or ``{"MediaContainer": {"Metadata": [...]}}``),
    a normalized ``{"intro": ..., "credits": ...}`` dict, or a list of marker dicts.
    """
    result = empty_markers()
    if source is None:
        return result

    if hasattr(source, "findall") and hasattr(source, "attrib") and not isinstance(source, Mapping):
        tag = str(getattr(source, "tag", "") or "")
        elements = [source] if tag == "Marker" else list(source.findall(".//Marker"))
        _extract_marker_list(result, elements)
        return result

    if isinstance(source, Mapping):
        for kind in _MARKER_TYPES:
            span = source.get(kind)
            if isinstance(span, Mapping):
                _record_marker(
                    result,
                    kind,
                    span.get("start_ms")
                    if span.get("start_ms") is not None
                    else span.get("startTimeOffset"),
                    span.get("end_ms")
                    if span.get("end_ms") is not None
                    else span.get("endTimeOffset"),
                )
        for list_key in ("Marker", "markers"):
            raw_list = source.get(list_key)
            if isinstance(raw_list, (list, tuple)):
                _extract_marker_list(result, raw_list)
        container = source.get("MediaContainer")
        if isinstance(container, Mapping):
            metadata = container.get("Metadata")
            if isinstance(metadata, (list, tuple)):
                for entry in metadata:
                    if isinstance(entry, Mapping) and isinstance(entry.get("Marker"), (list, tuple)):
                        _extract_marker_list(result, entry["Marker"])
            elif isinstance(container.get("Marker"), (list, tuple)):
                _extract_marker_list(result, container["Marker"])
        return result

    if isinstance(source, (list, tuple)):
        _extract_marker_list(result, source)
        return result

    return result


def serialize_markers_json(markers: Any) -> str:
    """Serialize normalized markers to compact JSON for SQLite caching."""
    return json.dumps(parse_plex_markers(markers), sort_keys=True, separators=(",", ":"))


def parse_markers_json(raw: Any) -> Dict[str, Optional[Dict[str, int]]]:
    """Decode cached ``markers_json`` (or a mapping) into normalized markers."""
    if isinstance(raw, Mapping):
        return parse_plex_markers(raw)
    text = str(raw or "").strip()
    if not text:
        return empty_markers()
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return empty_markers()
    return parse_plex_markers(parsed)


@dataclass
class PlexOnDeckItem:
    """In-progress / on-deck title from Plex (not a live playback session)."""

    rating_key: str
    media_type: str  # movie | episode
    title: str
    year: Optional[int] = None
    view_offset_ms: Optional[int] = None
    duration_ms: Optional[int] = None
    view_count: int = 0
    last_viewed_at: Optional[int] = None
    thumb: str = ""
    # Episode → show mapping for library resolve + Play deep-links.
    show_rating_key: Optional[str] = None
    show_title: str = ""
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    tmdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None


@dataclass(frozen=True)
class PlexServerAccount:
    """Local PMS ``/accounts`` row (id is often ≠ plex.tv user id for the owner)."""

    account_id: str
    name: str


@dataclass(frozen=True)
class PlexActiveSession:
    """Privacy-minimized playable row from Plex's active sessions endpoint."""

    source_user_key: str
    rating_key: str
    media_type: str  # movie | episode
    parent_rating_key: Optional[str] = None
    progress_ms: Optional[int] = None
    duration_ms: Optional[int] = None
    client_identifier: Optional[str] = None
    session_key: Optional[str] = None
    state: str = ""


def classify_plex_subtitle_source(
    *,
    source: str = "",
    provider_title: str = "",
    key: str = "",
    display_title: str = "",
    title: str = "",
    external: bool = False,
    searchable: bool = False,
    has_index: bool = False,
    cached: bool = False,
) -> str:
    """Classify where a Plex subtitle stream came from.

    Returns one of ``embedded``, ``sidecar``, ``opensubtitles``, or ``plex``.
    """
    from projectionist.library.subtitle_cache import normalize_subtitle_source

    explicit = str(source or "").strip()
    if explicit:
        return normalize_subtitle_source(explicit, default="plex")
    if cached:
        return "opensubtitles"
    provider = str(provider_title or "").strip().lower()
    stream_key = str(key or "").strip().lower()
    desc = f"{display_title} {title}".lower()
    if "opensubtitles" in provider or "opensubtitles" in stream_key:
        return "opensubtitles"
    if searchable:
        return "plex"
    if provider:
        if provider in {"local media assets", "local", "sidecar"}:
            return "sidecar"
        return "plex"
    if stream_key.startswith(("provider://", "com.plexapp.agents.", "plex://")):
        if "localmedia" in stream_key:
            return "sidecar"
        return "plex"
    if external:
        return "sidecar"
    if has_index:
        return "embedded"
    if stream_key:
        if "external" in desc:
            return "sidecar"
        return "plex"
    return "embedded"


@dataclass
class PlexAudioStream:
    """An audio track attached to a Plex movie/episode (streamType=2)."""

    id: str
    part_id: str = ""
    language: str = ""
    language_code: str = ""
    channels: int = 0
    channel_layout: str = ""
    codec: str = ""
    title: str = ""
    display_title: str = ""
    default: bool = False
    selected: bool = False
    # The track's position in the file, the number ffprobe gives it. Empty for a separate file.
    index: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "index": self.index,
            "language": self.language,
            "language_code": self.language_code,
            "channels": int(self.channels or 0),
            "channel_layout": self.channel_layout,
            "codec": self.codec,
            "title": self.title,
            "display_title": self.display_title,
            "default": bool(self.default),
            "selected": bool(self.selected),
        }


@dataclass
class PlexSubtitleStream:
    """A subtitle track attached to a Plex movie/episode (streamType=3)."""

    id: str
    language: str = ""
    language_code: str = ""
    title: str = ""
    display_title: str = ""
    format: str = ""
    key: str = ""
    forced: bool = False
    hearing_impaired: bool = False
    selected: bool = False
    default: bool = False
    external: bool = False
    # True when this row came from Plex on-demand subtitle search (not yet attached).
    searchable: bool = False
    provider_title: str = ""
    has_index: bool = False
    # Position in the video file (ffprobe's stream index). None for a separate file.
    file_index: Optional[int] = None
    source: str = ""
    hash_match: bool = False
    fps_adjusted: Optional[float] = None

    def resolved_source(self) -> str:
        return classify_plex_subtitle_source(
            source=self.source,
            provider_title=self.provider_title,
            key=self.key,
            display_title=self.display_title,
            title=self.title,
            external=self.external,
            searchable=self.searchable,
            has_index=self.has_index,
        )

    def to_dict(self) -> dict:
        from projectionist.library.subtitle_cache import normalize_fps_adjusted

        return {
            "id": self.id,
            "language": self.language,
            "language_code": self.language_code,
            "title": self.title,
            "display_title": self.display_title or self.title or self.language or "Subtitle",
            "format": self.format,
            "key": self.key,
            "file_index": self.file_index,
            "forced": self.forced,
            "hearing_impaired": self.hearing_impaired,
            "selected": self.selected,
            "default": self.default,
            "external": self.external,
            "searchable": self.searchable,
            "source": self.resolved_source(),
            "hash_match": bool(self.hash_match),
            "fps_adjusted": normalize_fps_adjusted(self.fps_adjusted),
            "label": self._label(),
        }

    def _label(self) -> str:
        base = (
            self.display_title or self.title or self.language or self.language_code or "Subtitle"
        ).strip()
        tags: List[str] = []
        if self.forced:
            tags.append("Forced")
        if self.hearing_impaired:
            tags.append("SDH")
        if self.external:
            tags.append("External")
        if tags:
            return f"{base} ({', '.join(tags)})"
        return base


def is_plex_not_found_error(error: BaseException) -> bool:
    """True when a Plex HTTP call failed with 404 (item already gone)."""
    return "HTTP 404" in str(error or "")


def _plex_part_size(raw: Any) -> int:
    try:
        return max(0, int(raw or 0))
    except (TypeError, ValueError):
        return 0


_PLEX_STREAM_TYPES = {"1": "video", "2": "audio", "3": "subtitle"}
_PLEX_SUBTITLE_CODECS = {
    "srt": "subrip",
    "subrip": "subrip",
    "ass": "ass",
    "ssa": "ssa",
    "pgs": "hdmv_pgs_subtitle",
    "pgssub": "hdmv_pgs_subtitle",
    "vobsub": "dvd_subtitle",
    "mov_text": "mov_text",
    "webvtt": "webvtt",
    "text": "text",
}


def _plex_int(raw: Any) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _plex_stream(element) -> Optional[Dict[str, Any]]:
    kind = _PLEX_STREAM_TYPES.get(str(element.attrib.get("streamType") or ""))
    if kind is None:
        return None
    codec = str(element.attrib.get("codec") or "").strip().lower()
    if kind == "subtitle":
        codec = _PLEX_SUBTITLE_CODECS.get(codec, codec)
    if not codec:
        return None
    profile = str(element.attrib.get("profile") or "")
    bit_depth = _plex_int(element.attrib.get("bitDepth"))
    if kind == "video" and bit_depth < 8 and "10" in profile.lower():
        bit_depth = 10
    language = (
        str(element.attrib.get("languageCode") or element.attrib.get("languageTag") or "")
        .strip()
        .lower()
    )
    width, height = _plex_frame_size(element)
    return {
        "index": _plex_int(element.attrib.get("index") or element.attrib.get("id")),
        "codec_type": kind,
        "codec": codec,
        "profile": profile,
        "level": str(element.attrib.get("level") or ""),
        "bit_depth": bit_depth,
        "channels": _plex_int(
            element.attrib.get("channels") or element.attrib.get("audioChannels")
        ),
        "language": language,
        "width": width,
        "height": height,
        "hdr": _plex_hdr(element) if kind == "video" else "",
        "hdr_known": _plex_hdr_known(element) if kind == "video" else False,
    }


def _plex_frame_size(element) -> tuple[int, int]:
    width = _plex_int(element.attrib.get("width"))
    height = _plex_int(element.attrib.get("height"))
    if width or height:
        return width, height
    label = str(element.attrib.get("videoResolution") or "").strip().lower()
    named = {
        "4k": (3840, 2160),
        "2160": (3840, 2160),
        "uhd": (3840, 2160),
        "1080": (1920, 1080),
        "1080p": (1920, 1080),
        "720": (1280, 720),
        "720p": (1280, 720),
        "480": (720, 480),
        "sd": (720, 480),
    }
    return named.get(label, (0, 0))


_PLEX_HDR_ATTRS = (
    "DOVIPresent",
    "colorTrc",
    "colorTransfer",
    "HDR10Present",
    "HDR10PlusPresent",
)


def _plex_hdr_known(element) -> bool:
    """True when this element carried an HDR attribute, including a negative one.

    The library listing's ``Media`` summary usually has none of these. An empty
    result there is "not on this listing", not "the file has no HDR".
    """
    return any(name in element.attrib for name in _PLEX_HDR_ATTRS)


def _plex_hdr(element) -> str:
    dovi = str(element.attrib.get("DOVIPresent") or "").strip().lower()
    if dovi in {"1", "true", "yes"}:
        return "dolby-vision"
    plus = str(
        element.attrib.get("HDR10PlusPresent") or element.attrib.get("HDR10Present") or ""
    ).strip().lower()
    if plus in {"1", "true", "yes"}:
        return "hdr10"
    transfer = (
        str(element.attrib.get("colorTrc") or element.attrib.get("colorTransfer") or "")
        .strip()
        .lower()
    )
    if transfer == "smpte2084":
        return "hdr10"
    if transfer == "arib-std-b67":
        return "hlg"
    return ""


def hdr_from_color_transfer(value: Any) -> tuple[str, bool]:
    """HDR label from one stored Plex media analysis transfer.

    ``smpte2084`` is HDR10. ``arib-std-b67`` is HLG. Any other recorded
    transfer is a picture whose HDR was checked and is neither of those.
    An empty transfer was not on the analysis row.
    """
    transfer = str(value or "").strip().lower()
    if not transfer:
        return "", False
    if transfer == "smpte2084":
        return "hdr10", True
    if transfer == "arib-std-b67":
        return "hlg", True
    return "", True


def title_streams_from_element(element) -> Optional[Dict[str, Any]]:
    """Container, codecs, profile, level, and bit depth already on a Plex Video.

    A per-title metadata document includes ``Stream`` children (level, bit depth,
    HDR). The section listing usually has only the ``Media`` summary: codec,
    profile name, and frame size, with no level and no HDR attribute. No ffprobe.
    """
    rating_key = str(element.attrib.get("ratingKey") or "").strip()
    if not rating_key:
        return None
    media = element.find("Media")
    if media is None:
        medias = element.findall(".//Media")
        media = medias[0] if medias else None
    if media is None:
        return None
    container = str(media.attrib.get("container") or "").strip().lower()
    media_id = str(media.attrib.get("id") or "").strip()
    streams: List[Dict[str, Any]] = []
    parts = media.findall("Part") or media.findall(".//Part")
    file_size = 0
    for part in parts:
        file_size += _plex_part_size(part.attrib.get("size"))
    for part in parts:
        if not container:
            container = str(part.attrib.get("container") or "").strip().lower()
        for stream in part.findall("Stream"):
            parsed = _plex_stream(stream)
            if parsed is not None:
                streams.append(parsed)
    if not streams:
        video = str(media.attrib.get("videoCodec") or "").strip().lower()
        audio = str(media.attrib.get("audioCodec") or "").strip().lower()
        profile = str(media.attrib.get("videoProfile") or "")
        if video:
            width, height = _plex_frame_size(media)
            streams.append(
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec": video,
                    "profile": profile,
                    "level": "",
                    "bit_depth": 10 if "10" in profile.lower() else 0,
                    "channels": 0,
                    "language": "",
                    "width": width,
                    "height": height,
                    "hdr": _plex_hdr(media),
                    "hdr_known": _plex_hdr_known(media),
                }
            )
        if audio:
            streams.append(
                {
                    "index": 1,
                    "codec_type": "audio",
                    "codec": audio,
                    "profile": "",
                    "level": "",
                    "bit_depth": 0,
                    "channels": _plex_int(media.attrib.get("audioChannels")),
                    "language": "",
                    "width": 0,
                    "height": 0,
                    "hdr": "",
                }
            )
    if not streams:
        return None
    frame_width, frame_height = _plex_frame_size(media)
    frame_hdr = _plex_hdr(media)
    for stream in streams:
        if stream.get("codec_type") != "video":
            continue
        if not stream.get("width") and frame_width:
            stream["width"] = frame_width
        if not stream.get("height") and frame_height:
            stream["height"] = frame_height
        if not stream.get("hdr") and frame_hdr:
            stream["hdr"] = frame_hdr
        if not stream.get("hdr_known") and _plex_hdr_known(media):
            stream["hdr_known"] = True
    return {
        "rating_key": rating_key,
        "title": str(element.attrib.get("title") or ""),
        "container": container or "mkv",
        "streams": streams,
        "view_count": _plex_int(element.attrib.get("viewCount")),
        "file_size": file_size,
        "media_id": media_id,
    }


def apply_plex_media_analysis(
    rows: Sequence[Mapping[str, Any]],
    analysis: Sequence[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Fill HDR from Plex media analysis rows.

    The section listing has no HDR attribute. Each analysis row is one stored
    media row: ``media_id``, ``rating_key`` (the metadata item id), and
    ``color_trc``. ``smpte2084`` becomes HDR10 and ``arib-std-b67`` becomes HLG.
    A listing that already named HDR is left as it is.
    """
    by_media: Dict[str, str] = {}
    by_rating: Dict[str, str] = {}
    for item in analysis:
        if not isinstance(item, Mapping):
            continue
        transfer = str(item.get("color_trc") or "")
        media_id = str(item.get("media_id") or "").strip()
        rating = str(item.get("rating_key") or item.get("metadata_item_id") or "").strip()
        if media_id:
            by_media[media_id] = transfer
        if rating and rating not in by_rating:
            by_rating[rating] = transfer
    applied: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        copied = dict(row)
        streams: List[Any] = []
        for stream in row.get("streams") or []:
            streams.append(dict(stream) if isinstance(stream, Mapping) else stream)
        copied["streams"] = streams
        media_id = str(copied.get("media_id") or "").strip()
        rating = str(copied.get("rating_key") or "").strip()
        if media_id and media_id in by_media:
            transfer = by_media[media_id]
        elif rating in by_rating:
            transfer = by_rating[rating]
        else:
            applied.append(copied)
            continue
        label, known = hdr_from_color_transfer(transfer)
        if not known:
            applied.append(copied)
            continue
        for stream in streams:
            if not isinstance(stream, dict) or stream.get("codec_type") != "video":
                continue
            if stream.get("hdr") or stream.get("hdr_known"):
                break
            stream["hdr"] = label
            stream["hdr_known"] = True
            break
        applied.append(copied)
    return applied


def read_plex_media_analysis(path: Path) -> List[Dict[str, Any]]:
    """Read color transfer from Plex's media rows. Read-only. No file paths.

    One row per metadata item: the lowest media id still present, which is the
    media the section listing plans. ``color_trc`` is the stored analysis.
    """
    database = Path(path)
    if not database.is_file():
        return []
    uri = f"{database.resolve().as_uri()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.Error:
        logger.warning("could not open Plex media analysis")
        return []
    try:
        try:
            cursor = connection.execute(
                """
                SELECT id, metadata_item_id, color_trc
                FROM media_items
                WHERE deleted_at IS NULL
                ORDER BY metadata_item_id, id
                """
            )
        except sqlite3.Error:
            logger.warning("could not read Plex media analysis")
            return []
        found: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for record in cursor:
            rating = str(record[1] or "").strip()
            if not rating or rating in seen:
                continue
            seen.add(rating)
            found.append(
                {
                    "media_id": str(record[0] or ""),
                    "rating_key": rating,
                    "color_trc": str(record[2] or ""),
                }
            )
        return found
    finally:
        connection.close()


def _plex_media_parts(root) -> List[Dict[str, Any]]:
    """Part file path + size + parent Media id from a metadata XML tree."""
    parts: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for media in root.findall(".//Media"):
        media_id = str(media.attrib.get("id") or "").strip()
        for part in media.findall("Part"):
            file_path = str(part.attrib.get("file") or "").strip()
            if not file_path or file_path in seen:
                continue
            seen.add(file_path)
            parts.append(
                {
                    "file": file_path,
                    "size": _plex_part_size(part.attrib.get("size")),
                    "media_id": media_id,
                }
            )
    for part in root.findall(".//Part"):
        file_path = str(part.attrib.get("file") or "").strip()
        if not file_path or file_path in seen:
            continue
        seen.add(file_path)
        parts.append(
            {
                "file": file_path,
                "size": _plex_part_size(part.attrib.get("size")),
                "media_id": "",
            }
        )
    return parts


class PlexClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        movie_section: Optional[str] = None,
        tv_section: Optional[str] = None,
        timeout: int = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.movie_section = movie_section
        self.tv_section = tv_section
        self.timeout = timeout
        self._machine_identifier: Optional[str] = None
        self._friendly_name: Optional[str] = None

    def list_sections(self) -> List[PlexSection]:
        root = self._request_xml("/library/sections")
        sections: List[PlexSection] = []
        for directory in root.findall(".//Directory"):
            key = directory.attrib.get("key")
            if not key:
                continue
            locations = [
                str(loc.attrib.get("path") or "").strip()
                for loc in directory.findall(".//Location")
                if str(loc.attrib.get("path") or "").strip()
            ]
            sections.append(
                PlexSection(
                    key=key,
                    title=str(directory.attrib.get("title") or ""),
                    type=str(directory.attrib.get("type") or ""),
                    locations=locations,
                )
            )
        return sections

    def movie_items(
        self,
        page_size: int = 500,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> List[PlexLibraryItem]:
        section_key = self.movie_section or self._find_section_key("movie")
        return self._fetch_items_paged(
            section_key,
            media_type="movie",
            plex_type=1,
            page_size=page_size,
            progress_callback=progress_callback,
        )

    def show_items(
        self,
        page_size: int = 500,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> List[PlexLibraryItem]:
        section_key = self.tv_section or self._find_section_key("show")
        return self._fetch_items_paged(
            section_key,
            media_type="show",
            plex_type=2,
            page_size=page_size,
            progress_callback=progress_callback,
        )

    def get_metadata(self, rating_key: str) -> PlexLibraryItem:
        root = self._request_xml(f"/library/metadata/{rating_key}?includeGuids=1&includeMarkers=1")
        # Elements with no children are falsy — never chain ``find() or find()``.
        video = root.find(".//Video")
        if video is None:
            video = root.find(".//Directory")
        if video is None:
            raise RuntimeError(f"No metadata for rating key {rating_key}")
        media_type = "show" if video.tag == "Directory" else "movie"
        return self._parse_video(video, media_type, complete=True)

    def full_details(self, rating_keys: Sequence[str]) -> Dict[str, PlexLibraryItem]:
        """Every detail of many titles, read fifty at a time. A failed group is left out."""
        found: Dict[str, PlexLibraryItem] = {}
        keys = [str(key) for key in rating_keys if str(key).isdigit()]
        for start in range(0, len(keys), 50):
            group = ",".join(keys[start : start + 50])
            try:
                root = self._request_xml(f"/library/metadata/{group}?includeGuids=1")
            except RuntimeError:
                logger.warning("Plex details: could not read a group of titles")
                continue
            for element in root:
                if element.tag in ("Video", "Directory"):
                    kind = "show" if element.tag == "Directory" else "movie"
                    item = self._parse_video(element, kind, complete=True)
                    found[item.rating_key] = item
        return found

    def show_seasons(self, show_rating_key: str) -> List[PlexSeason]:
        key = str(show_rating_key or "").strip()
        if not key:
            raise ValueError("show_rating_key is required")
        # excludeAllLeaves drops Plex's virtual "All episodes" folder (no ratingKey).
        root = self._request_xml(f"/library/metadata/{key}/children?excludeAllLeaves=1")
        seasons: List[PlexSeason] = []
        for element in self._container_children(root, "Directory"):
            season_key = str(element.attrib.get("ratingKey") or "").strip()
            if not season_key:
                continue
            seasons.append(
                PlexSeason(
                    rating_key=season_key,
                    season_number=optional_int(element.attrib.get("index")),
                    title=str(element.attrib.get("title") or ""),
                    leaf_count=int(element.attrib.get("leafCount") or 0),
                    viewed_leaf_count=int(element.attrib.get("viewedLeafCount") or 0),
                )
            )
        return seasons

    def show_all_episodes(self, show_rating_key: str) -> List[PlexEpisode]:
        """Return every episode under a show (works when Plex hides/flattens seasons)."""
        key = str(show_rating_key or "").strip()
        if not key:
            raise ValueError("show_rating_key is required")
        root = self._request_xml(f"/library/metadata/{key}/allLeaves?includeMarkers=1")
        return self._parse_episode_elements(self._container_children(root, "Video"))

    def season_episodes(self, season_rating_key: str) -> List[PlexEpisode]:
        key = str(season_rating_key or "").strip()
        if not key:
            raise ValueError("season_rating_key is required")
        root = self._request_xml(f"/library/metadata/{key}/children?includeMarkers=1")
        return self._parse_episode_elements(self._container_children(root, "Video"))

    def server_identity(self) -> tuple[str, str]:
        """Return (machineIdentifier, friendlyName) from the Plex root MediaContainer."""
        if self._machine_identifier:
            return (self._machine_identifier, self._friendly_name or "")
        root = self._request_xml("/")
        container = root if root.tag == "MediaContainer" else root.find("MediaContainer")
        if container is None:
            raise RuntimeError("Could not read Plex server identity")
        machine_id = str(container.attrib.get("machineIdentifier") or "").strip()
        if not machine_id:
            raise RuntimeError("Plex server did not return machineIdentifier")
        friendly_name = str(container.attrib.get("friendlyName") or "").strip()
        self._machine_identifier = machine_id
        self._friendly_name = friendly_name
        return (machine_id, friendly_name)

    def machine_identifier(self) -> str:
        machine_id, _ = self.server_identity()
        return machine_id

    def friendly_name(self) -> str:
        _, name = self.server_identity()
        return name

    def accounts(self) -> List[PlexServerAccount]:
        """Return local PMS accounts (``id`` + ``name``) used by history/session keys."""
        root = self._request_xml("/accounts")
        rows: List[PlexServerAccount] = []
        for element in self._container_children(root, "Account"):
            account_id = str(element.attrib.get("id") or "").strip()
            name = str(element.attrib.get("name") or "").strip()
            if not account_id:
                continue
            rows.append(PlexServerAccount(account_id=account_id, name=name))
        return rows

    def history_page(
        self,
        *,
        start: int = 0,
        size: int = 250,
        since_ms: Optional[int] = None,
        until_ms: Optional[int] = None,
        account_id: Optional[str] = None,
    ) -> "PlexHistoryPage":
        """Return one bounded page from Plex's played-history endpoint.

        Importing locally keeps the connector's core dataclasses independent of
        the watch-tracker adapter while exposing the plan's public client seam.
        """
        from projectionist.watch_tracker.plex_history import history_page

        page, _events = history_page(
            self,
            start=start,
            size=size,
            since_ms=since_ms,
            until_ms=until_ms,
            account_id=account_id,
        )
        return page

    def active_sessions(self) -> List[PlexActiveSession]:
        """Return privacy-minimized active movie/episode sessions."""
        root = self._request_xml("/status/sessions")
        sessions: List[PlexActiveSession] = []
        for element in self._container_children(root, "Video"):
            media_type = str(element.attrib.get("type") or "").strip().lower()
            if media_type not in {"movie", "episode"}:
                continue
            rating_key = str(element.attrib.get("ratingKey") or "").strip()
            user = element.find("User")
            source_user_key = str(user.attrib.get("id") or "").strip() if user is not None else ""
            if not rating_key or not source_user_key:
                continue
            player = element.find("Player")
            session = element.find("Session")
            sessions.append(
                PlexActiveSession(
                    source_user_key=source_user_key,
                    rating_key=rating_key,
                    media_type=media_type,
                    parent_rating_key=(
                        str(
                            element.attrib.get("grandparentRatingKey")
                            or element.attrib.get("parentRatingKey")
                            or ""
                        ).strip()
                        or None
                    ),
                    progress_ms=optional_int(element.attrib.get("viewOffset")),
                    duration_ms=optional_int(element.attrib.get("duration")),
                    client_identifier=(
                        str(
                            player.attrib.get("machineIdentifier")
                            or player.attrib.get("uuid")
                            or ""
                        ).strip()
                        or None
                        if player is not None
                        else None
                    ),
                    session_key=(
                        str(session.attrib.get("id") or "").strip() or None
                        if session is not None
                        else None
                    ),
                    state=(
                        str(player.attrib.get("state") or "").strip().lower()
                        if player is not None
                        else ""
                    ),
                )
            )
        return sessions

    def set_user_rating(self, rating_key: str, stars: float | int) -> None:
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        rating = stars_to_plex_rating(stars)
        query = urllib.parse.urlencode(
            {
                "identifier": PLEX_LIBRARY_IDENTIFIER,
                "key": key,
                "rating": str(rating),
            }
        )
        url = f"{self.base_url}/:/rate?{query}&X-Plex-Token={urllib.parse.quote(self.token)}"
        request_empty(url, method="PUT", timeout=self.timeout)

    def scrobble(self, rating_key: str) -> None:
        """Mark a library item watched on Plex (`/:/scrobble`)."""
        self._set_watched_state(rating_key, watched=True)

    def unscrobble(self, rating_key: str) -> None:
        """Mark a library item unwatched on Plex (`/:/unscrobble`)."""
        self._set_watched_state(rating_key, watched=False)

    def on_deck(self, *, limit: int = 20) -> List[PlexOnDeckItem]:
        """Return Plex Continue Watching / On Deck items (in-progress, not sessions).

        Uses ``GET /library/onDeck``. Episodes include ``show_rating_key``
        (grandparent) so callers can resolve the parent series in CuratorX.
        """
        capped = max(1, min(int(limit or 20), 50))
        root = self._request_xml(
            f"/library/onDeck?X-Plex-Container-Start=0&X-Plex-Container-Size={capped}"
        )
        items: List[PlexOnDeckItem] = []
        for element in self._container_children(root, "Video"):
            parsed = self._parse_on_deck_video(element)
            if parsed is not None:
                items.append(parsed)
            if len(items) >= capped:
                break
        return items

    def continue_watching(self, *, limit: int = 20) -> List[PlexOnDeckItem]:
        """Alias for :meth:`on_deck` — Explore Continue Watching rail."""
        return self.on_deck(limit=limit)

    def _set_watched_state(self, rating_key: str, *, watched: bool) -> None:
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        action = "scrobble" if watched else "unscrobble"
        query = urllib.parse.urlencode(
            {
                "identifier": PLEX_LIBRARY_IDENTIFIER,
                "key": key,
            }
        )
        # Short timeout: UI waits on this path; failures are surfaced to the client.
        timeout = min(int(self.timeout or 30), 10)
        url = f"{self.base_url}/:/{action}?{query}&X-Plex-Token={urllib.parse.quote(self.token)}"
        request_empty(url, method="GET", timeout=timeout)

    def thumb_url(self, path: str) -> str:
        if not path:
            return ""
        if path.startswith("http"):
            return path
        separator = "&" if "?" in path else "?"
        return f"{self.base_url}{path}{separator}X-Plex-Token={urllib.parse.quote(self.token)}"

    def _fetch_items(
        self, section_key: str, media_type: str, plex_type: int
    ) -> List[PlexLibraryItem]:
        root = self._request_xml(
            f"/library/sections/{section_key}/all?type={plex_type}&includeGuids=1"
        )
        items: List[PlexLibraryItem] = []
        tag = "Video" if media_type == "movie" else "Directory"
        for element in root.findall(f".//{tag}"):
            items.append(self._parse_video(element, media_type))
        return items

    def _fetch_items_paged(
        self,
        section_key: str,
        media_type: str,
        plex_type: int,
        page_size: int,
        progress_callback: Optional[Callable[[int, int, str], None]],
    ) -> List[PlexLibraryItem]:
        items: List[PlexLibraryItem] = []
        start = 0
        total_size: Optional[int] = None
        tag = "Video" if media_type == "movie" else "Directory"

        while True:
            root = self._request_xml(
                f"/library/sections/{section_key}/all"
                f"?type={plex_type}&includeGuids=1"
                f"&X-Plex-Container-Start={start}"
                f"&X-Plex-Container-Size={page_size}"
            )
            container = root.find(".//MediaContainer") or root
            if total_size is None:
                total_size = optional_int(container.attrib.get("totalSize"))
            elements = root.findall(f".//{tag}")
            if not elements:
                break
            for element in elements:
                items.append(self._parse_video(element, media_type))
            start += len(elements)
            if progress_callback:
                total = total_size if total_size is not None else start
                kind = "movies" if media_type == "movie" else "shows"
                if total_size and start < total_size:
                    message = f"Scanning {kind}… {start} of ~{total_size}"
                elif total_size and start >= total_size:
                    message = f"Found {start} {kind}"
                else:
                    message = f"Found {start} {kind} so far"
                progress_callback(start, max(total, 1), message)
            if len(elements) < page_size:
                break
        return items

    def _parse_video(self, element, media_type: str, *, complete: bool = False) -> PlexLibraryItem:
        guid = str(element.attrib.get("guid") or "")
        child_guids = [
            str(child.attrib.get("id") or "")
            for child in element.findall("Guid")
            if child.attrib.get("id")
        ]
        ids = merge_plex_provider_ids(guid, *child_guids)
        genres = [g.attrib.get("tag", "") for g in element.findall(".//Genre")]
        directors = [d.attrib.get("tag", "") for d in element.findall(".//Director")]
        cast = [r.attrib.get("tag", "") for r in element.findall(".//Role")][:8]
        people = [
            PlexPerson(
                kind=child.tag,
                name=str(child.attrib.get("tag") or "").strip(),
                key=str(child.attrib.get("tagKey") or ""),
                role=str(child.attrib.get("role") or ""),
                thumb=str(child.attrib.get("thumb") or ""),
            )
            for child in element
            if child.tag in ("Role", "Director", "Writer", "Producer")
        ]
        try:
            audience_rating = float(element.attrib.get("audienceRating") or 0) or None
        except ValueError:
            audience_rating = None
        file_size = 0
        for part in element.findall(".//Part"):
            file_size += int(part.attrib.get("size") or 0)
        return PlexLibraryItem(
            rating_key=str(element.attrib.get("ratingKey") or ""),
            media_type=media_type,
            title=str(element.attrib.get("title") or ""),
            year=optional_int(element.attrib.get("year")),
            summary=str(element.attrib.get("summary") or ""),
            thumb=str(element.attrib.get("thumb") or ""),
            art=str(element.attrib.get("art") or ""),
            guid=guid,
            genres=[g for g in genres if g],
            directors=[d for d in directors if d],
            cast=[c for c in cast if c],
            content_rating=str(element.attrib.get("contentRating") or ""),
            duration_ms=optional_int(element.attrib.get("duration")),
            view_offset_ms=optional_int(element.attrib.get("viewOffset")),
            view_count=int(element.attrib.get("viewCount") or 0),
            added_at=optional_int(element.attrib.get("addedAt")),
            last_viewed_at=optional_int(element.attrib.get("lastViewedAt")),
            tmdb_id=ids.get("tmdb_id"),
            tvdb_id=ids.get("tvdb_id"),
            imdb_id=ids.get("imdb_id"),
            file_size=file_size,
            season_count=optional_int(element.attrib.get("childCount"))
            if media_type == "show"
            else None,
            leaf_count=optional_int(element.attrib.get("leafCount"))
            if media_type == "show"
            else None,
            viewed_leaf_count=optional_int(element.attrib.get("viewedLeafCount"))
            if media_type == "show"
            else None,
            user_rating_stars=plex_rating_to_stars(optional_int(element.attrib.get("userRating"))),
            tagline=str(element.attrib.get("tagline") or ""),
            studio=str(element.attrib.get("studio") or ""),
            originally_available=str(element.attrib.get("originallyAvailableAt") or "")[:10],
            audience_rating=audience_rating,
            audience_rating_image=str(element.attrib.get("audienceRatingImage") or ""),
            countries=[c.attrib["tag"] for c in element.findall("Country") if c.attrib.get("tag")],
            collections=[c.attrib["tag"] for c in element.findall("Collection") if c.attrib.get("tag")],
            people=people,
            complete=complete,
        )

    def _container_children(self, root, tag: str):
        container = root if root.tag == "MediaContainer" else root.find("MediaContainer")
        if container is None:
            container = root
        return container.findall(tag)

    def _parse_episode_elements(self, elements) -> List[PlexEpisode]:
        episodes: List[PlexEpisode] = []
        for element in elements:
            duration_ms = optional_int(element.attrib.get("duration"))
            runtime_minutes = runtime_minutes_from_ms(duration_ms)
            file_size = 0
            for part in element.findall(".//Part"):
                file_size += int(part.attrib.get("size") or 0)
            aired = str(element.attrib.get("originallyAvailableAt") or "")
            episodes.append(
                PlexEpisode(
                    rating_key=str(element.attrib.get("ratingKey") or ""),
                    title=str(element.attrib.get("title") or ""),
                    season_number=optional_int(element.attrib.get("parentIndex")),
                    episode_number=optional_int(element.attrib.get("index")),
                    runtime_minutes=runtime_minutes,
                    view_offset_ms=optional_int(element.attrib.get("viewOffset")),
                    duration_ms=duration_ms,
                    view_count=int(element.attrib.get("viewCount") or 0),
                    last_viewed_at=optional_int(element.attrib.get("lastViewedAt")),
                    added_at=optional_int(element.attrib.get("addedAt")),
                    file_size=file_size,
                    aired_at=aired,
                    user_rating_stars=plex_rating_to_stars(
                        optional_int(element.attrib.get("userRating"))
                    ),
                    summary=str(element.attrib.get("summary") or ""),
                    thumb=str(element.attrib.get("thumb") or ""),
                    markers=parse_plex_markers(element),
                    season_rating_key=str(element.attrib.get("parentRatingKey") or "").strip(),
                )
            )
        return episodes

    def _parse_on_deck_video(self, element) -> Optional[PlexOnDeckItem]:
        rating_key = str(element.attrib.get("ratingKey") or "").strip()
        if not rating_key:
            return None
        plex_type = str(element.attrib.get("type") or "").strip().lower()
        if plex_type == "episode":
            media_type = "episode"
        elif plex_type in {"movie", "video", ""}:
            # On Deck movies often omit type; treat non-episode Video as movie.
            media_type = "movie"
        else:
            return None
        guid = str(element.attrib.get("guid") or "")
        child_guids = [
            str(child.attrib.get("id") or "")
            for child in element.findall("Guid")
            if child.attrib.get("id")
        ]
        ids = merge_plex_provider_ids(guid, *child_guids)
        show_rating_key = str(element.attrib.get("grandparentRatingKey") or "").strip() or None
        show_title = str(element.attrib.get("grandparentTitle") or "").strip()
        title = str(element.attrib.get("title") or "").strip()
        if media_type == "episode" and show_title and not title:
            title = show_title
        return PlexOnDeckItem(
            rating_key=rating_key,
            media_type=media_type,
            title=title or show_title or "Untitled",
            year=optional_int(element.attrib.get("year")),
            view_offset_ms=optional_int(element.attrib.get("viewOffset")),
            duration_ms=optional_int(element.attrib.get("duration")),
            view_count=int(element.attrib.get("viewCount") or 0),
            last_viewed_at=optional_int(element.attrib.get("lastViewedAt")),
            thumb=str(element.attrib.get("thumb") or element.attrib.get("grandparentThumb") or ""),
            show_rating_key=show_rating_key,
            show_title=show_title,
            season_number=optional_int(element.attrib.get("parentIndex")),
            episode_number=optional_int(element.attrib.get("index")),
            tmdb_id=ids.get("tmdb_id"),
            tvdb_id=ids.get("tvdb_id"),
        )

    def _find_section_key(self, section_type: str) -> str:
        for section in self.list_sections():
            if section.type == section_type:
                return section.key
        raise RuntimeError(f"No Plex {section_type} library section found")

    def media_file_parts(
        self, rating_key: str, *, include_leaves: bool = False
    ) -> List[Dict[str, Any]]:
        """Part file path, size, and Media id Plex already reports on this item.

        Show metadata often has no episode parts (or only a trailer). ``include_leaves``
        also reads ``allLeaves`` and merges those parts. A failed leaves request
        returns the parts already collected from the item itself.
        """
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        quoted = urllib.parse.quote(key)
        root = self._request_xml(f"/library/metadata/{quoted}")
        parts = _plex_media_parts(root)
        if not include_leaves:
            return parts
        try:
            leaves = self._request_xml(f"/library/metadata/{quoted}/allLeaves")
        except Exception:
            return parts
        seen = {str(part.get("file") or "") for part in parts}
        for extra in _plex_media_parts(leaves):
            file_path = str(extra.get("file") or "")
            if not file_path or file_path in seen:
                continue
            seen.add(file_path)
            parts.append(extra)
        return parts

    def media_file_paths(self, rating_key: str, *, include_leaves: bool = False) -> List[str]:
        """File paths Plex already reports on this item (Part ``file`` attributes)."""
        return [
            str(part["file"])
            for part in self.media_file_parts(rating_key, include_leaves=include_leaves)
            if part.get("file")
        ]

    def playback_stream_catalog(self, *, page_size: int = 500) -> List[Dict[str, Any]]:
        """Stream metadata for movies and episodes, from the library listing.

        One page is one Plex request. The caller plans from this before ffprobe.
        """
        found: List[Dict[str, Any]] = []
        seen: set[str] = set()
        sections: List[tuple[str, int]] = []
        if self.movie_section:
            sections.append((self.movie_section, 1))
        else:
            try:
                sections.append((self._find_section_key("movie"), 1))
            except Exception:
                pass
        if self.tv_section:
            sections.append((self.tv_section, 4))
        else:
            try:
                sections.append((self._find_section_key("show"), 4))
            except Exception:
                pass
        for section_key, plex_type in sections:
            found.extend(
                self._page_title_streams(
                    section_key, plex_type=plex_type, page_size=page_size, seen=seen
                )
            )
        return found

    def _page_title_streams(
        self,
        section_key: str,
        *,
        plex_type: int,
        page_size: int,
        seen: set[str],
    ) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        start = 0
        while True:
            root = self._request_xml(
                f"/library/sections/{urllib.parse.quote(str(section_key))}/all"
                f"?type={int(plex_type)}"
                f"&X-Plex-Container-Start={start}"
                f"&X-Plex-Container-Size={int(page_size)}"
            )
            elements = root.findall(".//Video")
            if not elements:
                break
            for element in elements:
                row = title_streams_from_element(element)
                if row is None:
                    continue
                key = str(row["rating_key"])
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
            start += len(elements)
            if len(elements) < page_size:
                break
        return rows

    def delete_metadata(self, rating_key: str) -> None:
        """Remove a library item from Plex (metadata only; does not delete disk files)."""
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        self._request_empty(f"/library/metadata/{urllib.parse.quote(key)}", method="DELETE")

    def delete_media(self, rating_key: str, *, delete_files: bool = True) -> None:
        """Remove a library item from Plex, optionally deleting on-disk media.

        When ``delete_files`` is true this matches Plex Web's "Delete the data file"
        checkbox: each Media id is DELETEd, then the item is DELETEd with
        ``saveFile=0``. Metadata-only delete keeps files on disk.
        """
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        if not delete_files:
            self.delete_metadata(key)
            return
        quoted = urllib.parse.quote(key)
        media_ids: List[str] = []
        try:
            for part in self.media_file_parts(key, include_leaves=True):
                media_id = str(part.get("media_id") or "").strip()
                if media_id and media_id not in media_ids:
                    media_ids.append(media_id)
        except Exception as error:
            if is_plex_not_found_error(error):
                raise
            media_ids = []
        deleted_media = 0
        for media_id in media_ids:
            try:
                self._request_empty(
                    f"/library/metadata/{quoted}/media/{urllib.parse.quote(media_id)}",
                    method="DELETE",
                )
                deleted_media += 1
            except Exception as error:
                if is_plex_not_found_error(error):
                    continue
                raise
        try:
            self._request_empty(
                f"/library/metadata/{quoted}?saveFile=0",
                method="DELETE",
            )
        except Exception as error:
            if is_plex_not_found_error(error) and deleted_media:
                return
            raise

    def refresh_section(self, section_key: str) -> None:
        """Ask Plex to rescan a library section after files change on disk."""
        key = str(section_key or "").strip()
        if not key:
            raise ValueError("section_key is required")
        self._request_empty(f"/library/sections/{urllib.parse.quote(key)}/refresh", method="GET")

    def playback_metadata(self, rating_key: str) -> Dict[str, Any]:
        """Video stream, markers, thumb path, active part id, indexes, and audio streams."""
        key = str(rating_key or "").strip()
        if not key:
            return {
                "video": {},
                "markers": empty_markers(),
                "thumb": "",
                "part_id": "",
                "indexes": "",
                "audio_tracks": [],
            }
        root = self._request_xml(
            f"/library/metadata/{urllib.parse.quote(key)}?includeMarkers=1"
        )
        element = root.find(".//Video")
        if element is None:
            return {
                "video": {},
                "markers": empty_markers(),
                "thumb": "",
                "part_id": "",
                "indexes": "",
                "audio_tracks": [],
            }
        video: Dict[str, Any] = {}
        info = title_streams_from_element(element) or {}
        for stream in info.get("streams") or []:
            if str(stream.get("codec_type") or "") == "video":
                video = dict(stream)
                break
        active_part = self._active_part_from_video(element)
        part_id, audio_streams = self._audio_streams_from_video(element)
        if not part_id and active_part is not None:
            part_id = str(active_part.attrib.get("id") or "").strip()
        indexes = (
            str(active_part.attrib.get("indexes") or "").strip().lower()
            if active_part is not None
            else ""
        )
        return {
            "video": video,
            "markers": parse_plex_markers(element),
            "thumb": str(element.attrib.get("thumb") or "").strip(),
            "part_id": part_id,
            "indexes": indexes,
            "audio_tracks": [track.to_dict() for track in audio_streams],
        }

    def part_index_info(self, rating_key: str) -> Optional[Dict[str, str]]:
        """Return primary part id and Plex ``indexes`` attribute (e.g. ``sd``) for a title."""
        key = str(rating_key or "").strip()
        if not key:
            return None
        root = self._request_xml(f"/library/metadata/{urllib.parse.quote(key)}")
        video_el = root.find(".//Video")
        part_el = (
            self._active_part_from_video(video_el)
            if video_el is not None
            else root.find(".//Part")
        )
        if part_el is None:
            return None
        part_id = str(part_el.attrib.get("id") or "").strip()
        if not part_id or not part_id.isdigit():
            return None
        return {
            "part_id": part_id,
            "indexes": str(part_el.attrib.get("indexes") or "").strip().lower(),
        }

    def fetch_part_bif(self, part_id: str) -> Optional[bytes]:
        """Download Plex's SD BIF preview thumbnail archive for a media part, or ``None``."""
        pid = str(part_id or "").strip()
        if not pid or not pid.isdigit():
            return None
        url = (
            f"{self.base_url}/library/parts/{pid}/indexes/sd"
            f"?X-Plex-Token={urllib.parse.quote(self.token)}"
        )
        request = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=min(int(self.timeout or 30), 20)) as response:
                if int(getattr(response, "status", 200) or 200) != 200:
                    return None
                data = response.read()
                return data if data else None
        except urllib.error.HTTPError as error:
            if error.code in (400, 404, 410):
                return None
            raise

    def get_markers(self, rating_key: str) -> Dict[str, Optional[Dict[str, int]]]:
        """Return normalized intro/credits markers for one rating key."""
        return dict(self.playback_metadata(rating_key).get("markers") or empty_markers())

    def video_stream(self, rating_key: str) -> Dict[str, Any]:
        """The video stream Plex already stored for one movie or episode.

        Used to decide how long a library transcode start may wait. An empty
        dict means the start uses the ordinary timeout.
        """
        return dict(self.playback_metadata(rating_key).get("video") or {})

    def playback_media_info(self, rating_key: str) -> Dict[str, Any]:
        """Video facts, active part id, and audio streams from one metadata fetch."""
        return self.playback_metadata(rating_key)

    def list_audio_streams(self, rating_key: str) -> List[PlexAudioStream]:
        """Return audio streams attached to the active media part (streamType=2)."""
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        root = self._request_xml(f"/library/metadata/{urllib.parse.quote(key)}")
        element = root.find(".//Video")
        if element is None:
            return []
        _part_id, streams = self._audio_streams_from_video(element)
        return streams

    def set_part_audio_stream(self, part_id: str, audio_stream_id: str) -> None:
        """Ask Plex to select ``audio_stream_id`` on ``part_id``."""
        pid = str(part_id or "").strip()
        sid = str(audio_stream_id or "").strip()
        if not pid or not sid:
            raise ValueError("part_id and audio_stream_id are required")
        query = urllib.parse.urlencode({"audioStreamID": sid, "allParts": "1"})
        self._request_empty(
            f"/library/parts/{urllib.parse.quote(pid, safe='')}?{query}",
            method="PUT",
        )

    @staticmethod
    def _active_part_from_video(element):
        media = element.find("Media")
        if media is None:
            medias = element.findall(".//Media")
            media = medias[0] if medias else None
        if media is None:
            return element.find(".//Part")
        parts = media.findall("Part") or media.findall(".//Part")
        if not parts:
            return None
        for candidate in parts:
            if any(str(s.attrib.get("streamType") or "") == "2" for s in candidate.findall("Stream")):
                return candidate
        return parts[0]

    @classmethod
    def _audio_streams_from_video(cls, element) -> Tuple[str, List[PlexAudioStream]]:
        active_part = cls._active_part_from_video(element)
        if active_part is None:
            return "", []
        part_id = str(active_part.attrib.get("id") or "").strip()
        streams: List[PlexAudioStream] = []
        for stream_el in active_part.findall("Stream"):
            if str(stream_el.attrib.get("streamType") or "") != "2":
                continue
            parsed = cls._parse_audio_stream(stream_el, part_id=part_id)
            if parsed is not None:
                streams.append(parsed)
        return part_id, streams

    @staticmethod
    def _parse_audio_stream(element, *, part_id: str = "") -> Optional[PlexAudioStream]:
        stream_id = str(element.attrib.get("id") or "").strip()
        if not stream_id:
            return None
        lang_code = (
            str(element.attrib.get("languageCode") or element.attrib.get("languageTag") or "")
            .strip()
            .lower()
        )
        language = str(element.attrib.get("language") or lang_code or "").strip()
        channels = _plex_int(element.attrib.get("channels") or element.attrib.get("audioChannels"))
        layout = str(element.attrib.get("audioChannelLayout") or "").strip()
        codec = str(element.attrib.get("codec") or "").strip().lower()
        title = str(element.attrib.get("title") or "").strip()
        display_title = str(element.attrib.get("displayTitle") or "").strip()
        default = str(element.attrib.get("default") or "0") in {"1", "true", "True"}
        selected = str(element.attrib.get("selected") or "0") in {"1", "true", "True"}
        return PlexAudioStream(
            id=stream_id,
            index=str(element.attrib.get("index") or "").strip(),
            part_id=part_id,
            language=language,
            language_code=lang_code,
            channels=channels,
            channel_layout=layout,
            codec=codec,
            title=title,
            display_title=display_title,
            default=default,
            selected=selected,
        )

    def list_subtitle_streams(self, rating_key: str) -> List[PlexSubtitleStream]:
        """Return subtitle streams already attached to a movie/episode (streamType=3).

        A downloaded file that is for another title is left out. So is a track
        inside another version of the title: only the first file is played.
        """
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        root = self._request_xml(f"/library/metadata/{urllib.parse.quote(key)}")
        other_versions = {stream for part in root.findall(".//Part")[1:] for stream in part.iter("Stream")}
        streams: List[PlexSubtitleStream] = []
        for element in root.findall(".//Stream"):
            if str(element.attrib.get("streamType") or "") != "3":
                continue
            parsed = self._parse_subtitle_stream(element, searchable=False)
            if parsed is None or (element in other_versions and not parsed.key):
                continue
            streams.append(parsed)
        return self._tracks_for_title(key, streams, root)

    def search_subtitles(
        self,
        rating_key: str,
        *,
        language: str = "en",
        hearing_impaired: int = 0,
        forced: int = 0,
    ) -> List[PlexSubtitleStream]:
        """Search Plex's on-demand subtitle agents for a language (movies + episodes)."""
        key = str(rating_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        lang = str(language or "en").strip() or "en"
        query = urllib.parse.urlencode(
            {
                "language": lang,
                "hearingImpaired": int(hearing_impaired),
                "forced": int(forced),
            }
        )
        root = self._request_xml(f"/library/metadata/{urllib.parse.quote(key)}/subtitles?{query}")
        streams: List[PlexSubtitleStream] = []
        for element in root.findall(".//Stream"):
            parsed = self._parse_subtitle_stream(element, searchable=True)
            if parsed:
                streams.append(parsed)
        if not streams:
            return streams
        # Plex answers with other titles when it has nothing for this one.
        item = self._request_xml(f"/library/metadata/{urllib.parse.quote(key)}")
        return self._tracks_for_title(key, streams, item)

    @staticmethod
    def _tracks_for_title(key: str, streams: List[PlexSubtitleStream], item: Any) -> List[PlexSubtitleStream]:
        """The tracks that are for the title in ``item`` (Plex's ``/library/metadata`` answer)."""
        from projectionist.library.subtitle_match import title_from_plex, track_is_for_title

        title = title_from_plex(item.find(".//Video"))
        kept = [stream for stream in streams if track_is_for_title(stream, title)]
        if len(kept) < len(streams):
            logger.info("Left out %s of %s Plex subtitle files for %s: another title", len(streams) - len(kept), len(streams), key)
        return kept

    def subtitle_title(self, rating_key: str) -> Any:
        """The film or episode a subtitle file's name is checked against. None when Plex doesn't say."""
        from projectionist.library.subtitle_match import title_from_plex

        item = self._request_xml(f"/library/metadata/{urllib.parse.quote(str(rating_key))}")
        return title_from_plex(item.find(".//Video"))

    def download_subtitle(self, rating_key: str, subtitle_key: str) -> None:
        """Ask Plex to download an on-demand subtitle (async on the PMS side)."""
        key = str(rating_key or "").strip()
        sub_key = str(subtitle_key or "").strip()
        if not key:
            raise ValueError("rating_key is required")
        if not sub_key:
            raise ValueError("subtitle_key is required")
        query = urllib.parse.urlencode({"key": sub_key})
        self._request_empty(
            f"/library/metadata/{urllib.parse.quote(key)}/subtitles?{query}",
            method="PUT",
        )

    def fetch_subtitle_bytes(self, stream_key: str) -> bytes:
        """Download raw subtitle file bytes for an attached stream ``key`` path."""
        path = str(stream_key or "").strip()
        if not path:
            raise ValueError("stream_key is required")
        if not path.startswith("/"):
            path = f"/{path}"
        separator = "&" if "?" in path else "?"
        url = f"{self.base_url}{path}{separator}X-Plex-Token={urllib.parse.quote(self.token)}"

        request = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return response.read()

    @staticmethod
    def _parse_subtitle_stream(
        element, *, searchable: bool = False
    ) -> Optional[PlexSubtitleStream]:
        stream_id = str(
            element.attrib.get("id")
            or element.attrib.get("streamKey")
            or element.attrib.get("key")
            or ""
        ).strip()
        key = str(element.attrib.get("key") or "").strip()
        if not stream_id and not key:
            return None
        lang_code = (
            str(element.attrib.get("languageCode") or element.attrib.get("languageTag") or "")
            .strip()
            .lower()
        )
        language = str(element.attrib.get("language") or lang_code or "").strip()
        from projectionist.library.subtitle_cache import normalize_fps_adjusted

        title = str(element.attrib.get("title") or "").strip()
        display_title = str(
            element.attrib.get("displayTitle") or element.attrib.get("extendedDisplayTitle") or ""
        ).strip()
        external = str(element.attrib.get("external") or "0") in {"1", "true", "True"}
        provider_title = str(
            element.attrib.get("providerTitle") or element.attrib.get("provider") or ""
        ).strip()
        has_index = str(element.attrib.get("index") or "").strip() != ""
        hash_flag = any(
            str(element.attrib.get(attr) or "0") in {"1", "true", "True"}
            for attr in ("hashMatch", "moviehashMatch", "hash_match", "moviehash_match")
        ) or str(element.attrib.get("matchType") or "").strip().lower() == "hash"
        fps_adjusted = normalize_fps_adjusted(
            element.attrib.get("fpsAdjusted") or element.attrib.get("fps_adjusted")
        )
        source = classify_plex_subtitle_source(
            source=str(element.attrib.get("source") or "").strip(),
            provider_title=provider_title,
            key=key,
            display_title=display_title,
            title=title,
            external=external,
            searchable=searchable,
            has_index=has_index,
        )
        return PlexSubtitleStream(
            id=stream_id or key,
            language=language,
            language_code=lang_code,
            title=title,
            display_title=display_title,
            format=str(element.attrib.get("format") or element.attrib.get("codec") or "")
            .strip()
            .lower(),
            key=key,
            forced=str(element.attrib.get("forced") or "0") in {"1", "true", "True"},
            hearing_impaired=str(element.attrib.get("hearingImpaired") or "0")
            in {"1", "true", "True"},
            selected=str(element.attrib.get("selected") or "0") in {"1", "true", "True"},
            default=str(element.attrib.get("default") or "0") in {"1", "true", "True"},
            external=external,
            searchable=searchable,
            provider_title=provider_title,
            has_index=has_index,
            file_index=_plex_int(element.attrib.get("index")) if has_index and not key else None,
            source=source,
            hash_match=hash_flag,
            fps_adjusted=fps_adjusted,
        )

    def _request_empty(self, path: str, *, method: str = "GET") -> None:
        separator = "&" if "?" in path else "?"
        url = f"{self.base_url}{path}{separator}X-Plex-Token={urllib.parse.quote(self.token)}"
        request_empty(url, method=method, timeout=self.timeout)

    def _request_xml(self, path: str):
        separator = "&" if "?" in path else "?"
        url = f"{self.base_url}{path}{separator}X-Plex-Token={urllib.parse.quote(self.token)}"
        return request_xml(url, headers={"Accept": "application/xml"}, timeout=self.timeout)
