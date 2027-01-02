"""In-browser library Play — Plex universal HLS session (server-side only).

Household browsers never see ``X-Plex-Token`` or the PMS LAN URL. Playlists are
rewritten onto ``/api/library/playback/{session}/…`` the same way Live Channels
keeps Tunarr off the wire.
"""

from __future__ import annotations

import logging
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

from projectionist.circuit_breaker import CircuitOpenError, host_circuits, is_transcode_start_url
from projectionist.connectors.plex import (
    empty_markers,
    parse_markers_json,
    parse_plex_markers,
    serialize_markers_json,
)
from projectionist.engine.quality import (
    ORIGINAL_QUALITY,
    build_quality_metadata,
    effective_quality_step,
    parse_playback_quality,
    source_bitrate_kbps_from,
)
from projectionist.library.cached_art import art_route
from projectionist.library.watch_state import resolve_plex_watch_token
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    resolve_youth_max_rating,
    youth_gate_active,
)

logger = logging.getLogger(__name__)

PLEX_PRODUCT = "Projectionist"
PLEX_CLIENT_IDENTIFIER = "projectionist-library-play"
PROGRESS_THROTTLE_S = 10.0
RESUME_THRESHOLD_MS = 2 * 60 * 1000
SESSION_TTL_S = 6 * 60 * 60
MAX_RATING_KEY_LEN = 128
# Plex universal HLS masters live under this directory. Relative playlist lines
# like ``session/{id}/base/index.m3u8`` must resolve here — not at PMS root —
# or the proxy fetches ``/session/...`` and Plex returns 4xx → we surface 502.
UNIVERSAL_HLS_DIR = "video/:/transcode/universal"
UNIVERSAL_HLS_MASTER = f"{UNIVERSAL_HLS_DIR}/start.m3u8"
# A cold HEVC software transcode can sit longer than 30s before the first
# playlist. Cutting the urlopen off there is a 502 ("timed out") while Plex
# is still starting. Segments stay on the shorter limit.
PLEX_PLAYLIST_TIMEOUT = 120
# Plex answers a decision in well under a second.
PLEX_DECISION_TIMEOUT = 10
# "File is unplayable" in Plex's decision, for example Dolby Vision Profile 5.
PLEX_FILE_UNPLAYABLE = "2003"
# 4K is about four times the pixels of 1080p, and HEVC Main 10 asks Plex to
# decode 10-bit in software. The 120s wait was sized for a cold HEVC start
# that had already passed 30s. Example 4K Film is HEVC Main 10 at 3600×2160,
# and that start still outlives 120s when another transcode is already
# running. One more doubling covers that class and still ends a stuck start
# inside four minutes. Segments stay at 30s.
PLEX_HEAVY_START_TIMEOUT = 240

_SAFE_RATING_KEY = re.compile(r"^[A-Za-z0-9._:@/-]{1,128}$")
_SAFE_SESSION = re.compile(r"^[A-Za-z0-9._-]{8,80}$")
_SAFE_PATH = re.compile(r"^[A-Za-z0-9._~:@!$&'()*+,;=\-/%]+$")
_URI_LINE = re.compile(r'URI="([^"]+)"')
_TOKEN_QUERY_KEYS = frozenset(
    {
        "x-plex-token",
        "x_plex_token",
        "plex-token",
        "token",
    }
)
_YOUTH_BLOCKED = (
    "This title is above your youth rating limit, or it doesn’t have a rating "
    "we can allow."
)


class PlaybackError(Exception):
    """User-safe playback failure."""

    def __init__(self, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = int(status_code)
        self.message = str(message)


class PlexCannotPlayError(PlaybackError):
    """Plex called the file itself unplayable, so trying again can't help."""

    def __init__(self, plex_reason: str) -> None:
        self.dolby_vision = "dovi" in str(plex_reason).lower()
        super().__init__(self.explain("on this device"), status_code=502)

    def explain(self, where: str) -> str:
        why = ": Plex can't convert its kind of Dolby Vision" if self.dolby_vision else ""
        return f"This title can't play {where}{why}. Another device may be able to play it."


class YouthBlockedError(PlaybackError):
    def __init__(self, message: str = _YOUTH_BLOCKED) -> None:
        super().__init__(message, status_code=403)


FetchFn = Callable[..., Tuple[bytes, str, int, str]]


# Sentinel: regular seeks keep the current burn-in stream (or none).
_KEEP_SUBTITLES = object()
_KEEP_QUALITY = object()


def normalize_burn_in_stream_id(raw: Any) -> Optional[str]:
    """Plex stream id to burn into the transcode, or None for subtitles=none."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.lower() in {"none", "off"}:
        return None
    if not text.isdigit():
        raise PlaybackError("That subtitle track is not valid.")
    return text


def normalize_audio_stream_id(raw: Any) -> str:
    """Plex audio stream id for part selection."""
    text = str(raw if raw is not None else "").strip()
    if not text or not text.isdigit():
        raise PlaybackError("That audio track is not valid.")
    return text


def _normalize_audio_tracks(
    raw_tracks: Optional[Sequence[Mapping[str, Any]]],
) -> Tuple[List[Dict[str, Any]], str]:
    tracks: List[Dict[str, Any]] = []
    for raw in raw_tracks or ():
        if not isinstance(raw, Mapping):
            continue
        stream_id = str(raw.get("id") or "").strip()
        if not stream_id:
            continue
        try:
            channels = int(raw.get("channels") or 0)
        except (TypeError, ValueError):
            channels = 0
        tracks.append(
            {
                "id": stream_id,
                "language": str(raw.get("language") or "").strip(),
                "language_code": str(raw.get("language_code") or "").strip().lower(),
                "channels": max(0, channels),
                "channel_layout": str(raw.get("channel_layout") or "").strip(),
                "codec": str(raw.get("codec") or "").strip().lower(),
                "title": str(raw.get("title") or "").strip(),
                "display_title": str(raw.get("display_title") or "").strip(),
                "default": bool(raw.get("default")),
                "selected": bool(raw.get("selected")),
            }
        )
    selected_id = ""
    for track in tracks:
        if track["selected"]:
            selected_id = str(track["id"])
            break
    if not selected_id:
        for track in tracks:
            if track["default"]:
                selected_id = str(track["id"])
                break
    if not selected_id and tracks:
        selected_id = str(tracks[0]["id"])
    for track in tracks:
        track["selected"] = str(track["id"]) == selected_id
    return tracks, selected_id


def _audio_ids_by_file_index(raw_tracks: Optional[Sequence[Mapping[str, Any]]]) -> Dict[str, str]:
    return {
        str(track["index"]): str(track["id"])
        for track in raw_tracks or ()
        if isinstance(track, Mapping) and track.get("id") and str(track.get("index") or "")
    }


@dataclass
class PlaybackSession:
    session_id: str
    user_id: str
    rating_key: str
    plex_base: str
    token: str
    # Plex universal transcode id; may rotate on seek while session_id stays public.
    plex_session_id: str = ""
    token_source: Optional[str] = None
    duration_ms: int = 0
    view_offset_ms: int = 0
    title: str = ""
    show_title: str = ""
    season: Optional[int] = None
    episode: Optional[int] = None
    media_type: str = ""
    poster_url: str = ""
    content_rating: str = ""
    show_rating_key: str = ""
    next_episode: Optional[Dict[str, Any]] = None
    markers: Dict[str, Optional[Dict[str, int]]] = field(default_factory=empty_markers)
    plex_watch_url: str = ""
    last_progress_at: float = 0.0
    created_at: float = field(default_factory=time.time)
    last_offset_s: float = 0.0
    # Set when this Plex play is an engine session's fallback (play events link the two).
    parent_session_id: str = ""
    # Last-resort PGS/VobSub burn-in. Overlay text never shares this session.
    subtitle_stream_id: Optional[str] = None
    # Active media part, Plex BIF index state, and audio streams (streamType=2).
    part_id: str = ""
    plex_indexes: str = ""
    audio_tracks: List[Dict[str, Any]] = field(default_factory=list)
    selected_audio_stream_id: str = ""
    # Track position in the file (ffprobe's number) -> Plex's id for it.
    audio_ids_by_file_index: Dict[str, str] = field(default_factory=dict)
    # Container size of the file being played. With duration_ms this is the
    # real media bitrate used to advertise the master variant.
    file_size: int = 0
    # Picture facts for the start timeout. Empty when Plex did not say.
    video_codec: str = ""
    video_profile: str = ""
    video_level: str = ""
    video_bit_depth: int = 0
    video_width: int = 0
    video_height: int = 0
    video_hdr: str = ""
    # Codecs the browser said it can play, sent to Plex on the library path.
    # Empty keeps Plex's own profile. ``copy_video`` asks for a direct stream
    # of the picture instead of a video transcode.
    video_codecs: str = ""
    copy_video: bool = False
    # Current playback quality step for this session ("original", "1080p", "720p", "480p").
    quality: str = ORIGINAL_QUALITY
    # Cached master playlist fetched by start_plex_hls so the immediate browser
    # GET index.m3u8 does not send a duplicate universal/start.m3u8 to Plex.
    initial_master_body: bytes = b""
    initial_master_ct: str = ""
    initial_master_status: int = 0
    initial_master_url: str = ""
    # Cached measured peak bps for this session (measured once on initial open,
    # never re-probed with 48 HEADs on every seek/audio switch).
    measured_peak_bps_cache: Optional[int] = None
    peak_probed: bool = False
    # Set by stop_playback: a progress report still on its way changes nothing.
    closed: bool = False
    # Nonce for the path token a player fetches without a bearer (SEC-036a).
    media_nonce: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    media_token_seen_at: float = field(default_factory=time.time)
    # Plex reports, one at a time, so the stop's is always the last.
    report_lock: Any = field(default_factory=threading.RLock, repr=False, compare=False)


def plex_transcode_id(session: "PlaybackSession") -> str:
    return session.plex_session_id or session.session_id


_sessions: Dict[str, PlaybackSession] = {}
_lock = threading.Lock()
# Saving a position: a progress report never writes after its session's stop.
_position_lock = threading.Lock()


def validate_rating_key(raw: Any) -> str:
    """Reject empty, oversized, or path-traversal rating keys."""
    key = str(raw or "").strip()
    if not key:
        raise PlaybackError("A library title is required to play.")
    if len(key) > MAX_RATING_KEY_LEN:
        raise PlaybackError("That library key is not valid.")
    if ".." in key.split("/") or key.startswith(("http:", "https:", "//")):
        raise PlaybackError("That library key is not valid.")
    if not _SAFE_RATING_KEY.match(key):
        raise PlaybackError("That library key is not valid.")
    return key


def validate_session_id(raw: Any) -> str:
    sid = str(raw or "").strip()
    if not sid or not _SAFE_SESSION.match(sid):
        raise PlaybackError("Playback session is not valid.")
    return sid


def validate_playback_path(relative_path: str) -> str:
    """Normalize a proxied HLS path; reject traversal and odd schemes."""
    raw = str(relative_path or "").strip()
    if not raw:
        return "index.m3u8"
    if ".." in raw.split("/") or raw.startswith(("http:", "https:", "//")):
        raise PlaybackError("Invalid stream path")
    cleaned = raw.lstrip("/")
    if not _SAFE_PATH.match(cleaned):
        raise PlaybackError("Invalid stream path characters")
    return cleaned


_TOKEN_MEDIA_SUFFIXES = (".m3u8", ".ts", ".m4s", ".mp4", ".aac", ".vtt", ".key")


def token_media_path_allowed(relative_path: str) -> bool:
    """A leaked path token may fetch playlists and segments, not other Plex paths."""
    try:
        cleaned = validate_playback_path(relative_path)
    except PlaybackError:
        return False
    lower = cleaned.lower()
    if lower in {"index.m3u8", "master.m3u8"}:
        return True
    if not lower.endswith(_TOKEN_MEDIA_SUFFIXES):
        return False
    return lower.startswith("session/") or UNIVERSAL_HLS_DIR in lower


def playback_proxy_base(session_id: str, media_token: str = "") -> str:
    base = f"/api/library/playback/{quote(str(session_id), safe='')}"
    token = str(media_token or "").strip()
    if token:
        return f"{base}/t/{quote(token, safe='')}"
    return base


def _library_token_stream_url(session: PlaybackSession) -> str:
    from projectionist.web.path_tokens import library_token_url

    return library_token_url(session.session_id, session.media_nonce)


def session_for_media_token(session_id: str, token: str) -> PlaybackSession:
    """Load a library session by its path token. Wrong or expired is 404."""
    from projectionist.engine.session import MEDIA_TOKEN_TTL_SECONDS
    from projectionist.web.path_tokens import derive_path_token

    sid = validate_session_id(session_id)
    with _lock:
        _purge_expired_locked()
        session = _sessions.get(sid)
    if session is None or session.closed:
        raise PlaybackError("That playback session has ended.", status_code=404)
    expected = derive_path_token("library", sid, session.media_nonce)
    from projectionist.web.path_tokens import tokens_match

    given = str(token or "")
    if not given or not tokens_match(expected, given):
        raise PlaybackError("That playback session has ended.", status_code=404)
    seen = float(session.media_token_seen_at or session.created_at or 0)
    if time.time() - seen >= float(MEDIA_TOKEN_TTL_SECONDS):
        raise PlaybackError("That playback session has ended.", status_code=404)
    session.media_token_seen_at = time.time()
    return session


def playlist_resolution_path(playlist_path: str) -> str:
    """Path used as the urljoin base when rewriting relative HLS URIs.

    Browser-facing masters are advertised as ``index.m3u8``, but Plex emits
    relatives against ``/video/:/transcode/universal/``. Bare ``session/…``
    proxy paths (from older rewrites) get the same prefix.
    """
    path = str(playlist_path or "").strip().lstrip("/")
    if not path or path in {"index.m3u8", "master.m3u8"}:
        return UNIVERSAL_HLS_MASTER
    if path.startswith("session/") and UNIVERSAL_HLS_DIR not in path:
        return f"{UNIVERSAL_HLS_DIR}/{path}"
    return path


def plex_fetch_path(relative_path: str) -> str:
    """Map a proxied relative path onto the PMS path to GET."""
    path = validate_playback_path(relative_path)
    if path in {"index.m3u8", "master.m3u8"}:
        return UNIVERSAL_HLS_MASTER
    if path.startswith("session/") and UNIVERSAL_HLS_DIR not in path:
        return f"{UNIVERSAL_HLS_DIR}/{path}"
    return path


def should_resume_from_offset(view_offset_ms: Any) -> bool:
    try:
        offset = int(view_offset_ms or 0)
    except (TypeError, ValueError):
        return False
    return offset >= RESUME_THRESHOLD_MS


def effective_start_offset_ms(view_offset_ms: Any, *, start_over: bool = False) -> int:
    """Offset used when opening a title (not a live join or in-session seek).

    Progress below ``RESUME_THRESHOLD_MS`` does not open the resume gate, so it
    must not silently start the stream mid-title either — treat it as beginning.
    """
    if start_over:
        return 0
    try:
        offset = int(view_offset_ms or 0)
    except (TypeError, ValueError):
        return 0
    if offset <= 0:
        return 0
    return offset if should_resume_from_offset(offset) else 0


def should_send_progress(last_sent_at: Any, now: Optional[float] = None) -> bool:
    stamp = time.time() if now is None else float(now)
    if last_sent_at in (None, 0, 0.0):
        return True
    try:
        prior = float(last_sent_at)
    except (TypeError, ValueError):
        return True
    return stamp - prior >= PROGRESS_THROTTLE_S


def strip_secret_query(uri: str) -> str:
    """Drop Plex token query params so rewritten playlists never leak credentials."""
    text = str(uri or "")
    if "?" not in text:
        return text
    path, query = text.split("?", 1)
    kept = [
        (key, value)
        for key, value in parse_qsl(query, keep_blank_values=True)
        if key.lower() not in _TOKEN_QUERY_KEYS
    ]
    if not kept:
        return path
    return f"{path}?{urlencode(kept, doseq=True)}"


def _row_int(row: Any, key: str) -> Optional[int]:
    if row is None:
        return None
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return None
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _row_str(row: Any, key: str) -> str:
    if row is None:
        return ""
    try:
        return str(row[key] or "").strip()
    except (KeyError, IndexError, TypeError):
        return ""


def _episode_by_rating_key(db: Any, rating_key: str) -> Optional[Any]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT e.*, s.title AS show_title, s.rating_key AS show_rating_key,
                   s.content_rating AS show_content_rating, s.poster_url AS show_poster_url
            FROM library_episodes e
            LEFT JOIN library_items s ON s.id = e.show_item_id
            WHERE e.rating_key = ?
            """,
            (rating_key,),
        ).fetchone()


_SUMMARY_ABBREV = frozenset(
    {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "fig", "no", "inc", "ltd"}
)
_SENTENCE_END_RE = re.compile(r"[.!?]+(?=\s|$)")


def first_sentence_summary(raw: Any, *, max_len: int = 140) -> str:
    """Return the first sentence of a summary, truncated cleanly to ``<= max_len`` chars."""
    text = " ".join(str(raw or "").split())
    if not text:
        return ""
    limit = max(1, int(max_len))
    sentence = text
    for match in _SENTENCE_END_RE.finditer(text):
        end = match.end()
        punct = match.group(0)
        if punct == ".":
            prefix = text[: match.start()].rstrip()
            last_word = (
                prefix.rsplit(None, 1)[-1].lower().strip("\"'([{") if prefix else ""
            )
            if (
                last_word in _SUMMARY_ABBREV
                or (len(last_word) == 1 and last_word.isalpha())
                or "." in last_word
            ):
                continue
        sentence = text[:end].strip()
        break
    if len(sentence) <= limit:
        return sentence
    if limit == 1:
        return "…"
    cut = sentence[: limit - 1]
    if " " in cut:
        trimmed = cut.rsplit(" ", 1)[0].rstrip(" ,;:-—–")
        if trimmed:
            return f"{trimmed}…"
    return f"{cut.rstrip()}…"


def _next_episode(db: Any, show_item_id: int, season: Optional[int], episode: Optional[int]) -> Optional[Dict[str, Any]]:
    if show_item_id <= 0 or season is None or episode is None:
        return None
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT rating_key, title, season_number, episode_number,
                   duration_ms, runtime_minutes, summary
            FROM library_episodes
            WHERE show_item_id = ?
              AND (
                    season_number > ?
                    OR (season_number = ? AND episode_number > ?)
                  )
            ORDER BY season_number ASC, episode_number ASC
            LIMIT 1
            """,
            (int(show_item_id), int(season), int(season), int(episode)),
        ).fetchone()
    if row is None:
        return None
    next_key = str(row["rating_key"] or "").strip()
    duration_ms = _row_int(row, "duration_ms")
    if duration_ms is None or duration_ms <= 0:
        runtime = _row_int(row, "runtime_minutes")
        duration_ms = runtime * 60 * 1000 if runtime and runtime > 0 else None
    return {
        "rating_key": next_key,
        "title": str(row["title"] or ""),
        "season": _row_int(row, "season_number"),
        "episode": _row_int(row, "episode_number"),
        "thumb": art_route("episode", "rating_key", next_key, "thumb") if next_key else None,
        "duration_ms": duration_ms,
        "summary": first_sentence_summary(_row_str(row, "summary")),
    }


def _playable_from_episode(
    row: Any,
    *,
    show_title: str = "",
    show_rating: str = "",
    poster_url: str = "",
    show_rating_key: str = "",
) -> Dict[str, Any]:
    duration = _row_int(row, "duration_ms") or 0
    if duration <= 0:
        runtime = _row_int(row, "runtime_minutes") or 0
        duration = runtime * 60 * 1000
    markers_json = _row_str(row, "markers_json")
    return {
        "rating_key": _row_str(row, "rating_key"),
        "media_type": "episode",
        "title": _row_str(row, "title") or "Episode",
        "show_title": show_title or _row_str(row, "show_title"),
        "season": _row_int(row, "season_number"),
        "episode": _row_int(row, "episode_number"),
        "duration_ms": duration,
        "file_size": _row_int(row, "file_size") or 0,
        "view_offset_ms": _row_int(row, "view_offset_ms") or 0,
        "content_rating": _row_str(row, "content_rating") or show_rating or _row_str(row, "show_content_rating"),
        "poster_url": poster_url or _row_str(row, "show_poster_url"),
        "show_item_id": _row_int(row, "show_item_id") or 0,
        "show_rating_key": show_rating_key or _row_str(row, "show_rating_key"),
        "thumb_url": _row_str(row, "thumb_url"),
        "markers_json": markers_json,
        "markers": parse_markers_json(markers_json),
    }


def resolve_playable_item(db: Any, rating_key: str, *, user_id: Optional[str] = None) -> Dict[str, Any]:
    """Resolve a movie / episode / show key to a playable movie or episode.

    The resume offset and a show's episode are this member's own
    (``member_progress``); with no member, nothing resumes.
    """
    playable = _resolve_playable_item(db, rating_key, user_id=user_id)
    from projectionist.library.member_progress import resume_offset_ms

    playable["view_offset_ms"] = resume_offset_ms(db, user_id, playable.get("rating_key"))
    if playable.get("media_type") == "episode":
        show_item_id = int(playable.get("show_item_id") or 0)
        if show_item_id:
            playable["next_episode"] = _next_episode(
                db, show_item_id, playable.get("season"), playable.get("episode")
            )
        else:
            playable["next_episode"] = None
        if "markers" not in playable:
            playable["markers"] = parse_markers_json(playable.get("markers_json"))
    else:
        playable.setdefault("next_episode", None)
        playable.setdefault("markers", empty_markers())
    return playable


def _resolve_playable_item(db: Any, rating_key: str, *, user_id: Optional[str]) -> Dict[str, Any]:
    key = validate_rating_key(rating_key)
    item = db.library_item_by_rating_key(key)
    if item is not None:
        media_type = _row_str(item, "media_type").lower()
        if media_type == "movie":
            duration = _row_int(item, "duration_ms") or 0
            if duration <= 0:
                runtime = _row_int(item, "runtime_minutes") or 0
                duration = runtime * 60 * 1000
            return {
                "rating_key": key,
                "media_type": "movie",
                "title": _row_str(item, "title") or "Movie",
                "show_title": "",
                "season": None,
                "episode": None,
                "duration_ms": duration,
                "file_size": _row_int(item, "file_size") or 0,
                "view_offset_ms": _row_int(item, "view_offset_ms") or 0,
                "content_rating": _row_str(item, "content_rating"),
                "poster_url": _row_str(item, "poster_url"),
                "show_item_id": 0,
            }
        if media_type == "episode":
            return _playable_from_episode(item)
        if media_type == "show":
            from projectionist.library.member_progress import show_episode_for_member

            episode = show_episode_for_member(db, user_id, int(item["id"]))
            if episode is None:
                raise PlaybackError("This show doesn’t have a playable episode yet.")
            playable = _playable_from_episode(
                episode,
                show_title=_row_str(item, "title"),
                show_rating=_row_str(item, "content_rating"),
                poster_url=_row_str(item, "poster_url"),
                show_rating_key=key,
            )
            playable["show_item_id"] = int(item["id"])
            return playable
        raise PlaybackError("Only movies and TV episodes can play in Projectionist.")

    episode = _episode_by_rating_key(db, key)
    if episode is not None:
        return _playable_from_episode(episode)
    raise PlaybackError("Library item not found", status_code=404)


def assert_youth_allowed(
    user: Any,
    settings: Any,
    item: Mapping[str, Any],
    *,
    db: Any = None,
) -> None:
    if not youth_gate_active(user):
        return
    ceiling = resolve_youth_max_rating(settings)
    if content_rating_allowed(item.get("content_rating"), max_rating=ceiling):
        return
    from projectionist.youth.grants import grant_allows

    if grant_allows(db, user, item):
        return
    raise YouthBlockedError()


def hidden_from_youth(user: Any, settings: Any, db: Any, rating_key: str) -> bool:
    """True when this youth member may not see the title, or nobody knows its rating (SEC-044).

    Every route that answers about one title by rating key asks this. For anyone
    else it is False without a lookup. A live grant for this member and this
    title is the only other way through.
    """
    if not youth_gate_active(user):
        return False
    try:
        playable = resolve_playable_item(db, rating_key)
        assert_youth_allowed(user, settings, playable, db=db)
    except PlaybackError:
        return True
    return False


def plex_identity_headers(token: str) -> Dict[str, str]:
    return {
        "X-Plex-Token": str(token or "").strip(),
        "X-Plex-Client-Identifier": PLEX_CLIENT_IDENTIFIER,
        "X-Plex-Product": PLEX_PRODUCT,
        "X-Plex-Platform": "Chrome",
        "X-Plex-Device": "Web",
        "X-Plex-Device-Name": "Projectionist",
        "Accept": "*/*",
    }


def direct_stream_choice(
    profile: Any,
    video_codec: str,
    *,
    bit_depth: int = 0,
    level: str = "",
    video_profile: str = "",
) -> tuple[str, bool]:
    """Codecs to name on the Plex start, and whether the picture should be copied.

    A profile that can play the source video asks Plex for a direct stream.
    A profile that cannot, or that would only try a higher level, names the
    codecs it can play so Plex transcodes the picture. No profile leaves the
    decision to Plex.
    """
    codec = str(video_codec or "").strip().lower()
    if profile is None or not codec:
        return "", False
    from projectionist.engine.planner import _video_decision, canonical_codec
    from projectionist.engine.probe import MediaStream

    stream = MediaStream(
        index=0,
        codec_type="video",
        codec=codec,
        profile=str(video_profile or ""),
        level=str(level or ""),
        bit_depth=int(bit_depth or 0),
    )
    decision, _reason = _video_decision(stream, list(getattr(profile, "video", []) or []))
    names: list[str] = []
    for cap in getattr(profile, "video", []) or []:
        name = canonical_codec(getattr(cap, "codec", ""))
        if name and name not in names:
            names.append(name)
    source = canonical_codec(codec)
    if decision != "play":
        transcode = [name for name in names if name != source]
        return ",".join(transcode) or "h264", False
    if source and source not in names:
        names.insert(0, source)
    return ",".join(names), True


def universal_start_url(
    plex_base: str,
    rating_key: str,
    *,
    session_id: str,
    offset_seconds: float = 0,
    subtitle_stream_id: Optional[str] = None,
    video_codecs: str = "",
    copy_video: bool = False,
    max_video_bitrate: Optional[int] = None,
    video_resolution: str = "",
) -> str:
    base = str(plex_base or "").strip().rstrip("/")
    burn_id = normalize_burn_in_stream_id(subtitle_stream_id)
    params = {
        "path": f"/library/metadata/{rating_key}",
        "protocol": "hls",
        "fastSeek": "1",
        "directPlay": "0",
        "directStream": "1",
        "directStreamAudio": "1",
        # Default: overlay draws text. Never burn or sidecar-mux unless the
        # member picked a last-resort bitmap stream (PGS/VobSub).
        "subtitles": "burn" if burn_id else "none",
        "subtitleSize": "100",
        "audioBoost": "100",
        "location": "lan",
        "session": session_id,
        "offset": str(max(0, int(offset_seconds))),
        "copyts": "1",
        "hasMDE": "1",
        "mediaBufferSize": "102400",
        "X-Plex-Platform": "Chrome",
        "X-Plex-Product": PLEX_PRODUCT,
        "X-Plex-Client-Identifier": PLEX_CLIENT_IDENTIFIER,
        "X-Plex-Device": "Web",
        "X-Plex-Device-Name": "Projectionist",
    }
    codecs = str(video_codecs or "").strip()
    if codecs:
        params["videoCodec"] = codecs
    capped_bitrate = 0
    if max_video_bitrate is not None:
        try:
            capped_bitrate = int(max_video_bitrate)
        except (TypeError, ValueError):
            capped_bitrate = 0
    capped_resolution = str(video_resolution or "").strip()
    if capped_bitrate > 0:
        params["maxVideoBitrate"] = str(capped_bitrate)
        params["autoAdjustQuality"] = "0"
        if capped_resolution:
            params["videoResolution"] = capped_resolution
    elif copy_video:
        # A high ceiling keeps Plex from transcoding a 4K picture the browser
        # can already decode. Audio still transcodes when directStreamAudio
        # cannot copy it.
        params["maxVideoBitrate"] = "200000"
        params["autoAdjustQuality"] = "0"
    if burn_id:
        params["subtitleStreamID"] = burn_id
        params["advancedSubtitles"] = "burn"
    return f"{base}/video/:/transcode/universal/start.m3u8?{urlencode(params)}"


def heavy_transcode_start(session: PlaybackSession) -> bool:
    """4K, or HEVC 10-bit (including a Main 10 profile), needs a longer start."""
    codec = str(getattr(session, "video_codec", "") or "").strip().lower()
    profile = str(getattr(session, "video_profile", "") or "").strip().lower()
    try:
        bit_depth = int(getattr(session, "video_bit_depth", 0) or 0)
        width = int(getattr(session, "video_width", 0) or 0)
        height = int(getattr(session, "video_height", 0) or 0)
    except (TypeError, ValueError):
        bit_depth = 0
        width = 0
        height = 0
    four_k = height > 1080 or width >= 3200
    hevc = codec in {"hevc", "h265"}
    ten_bit = bit_depth >= 10 or "main 10" in profile or "main10" in profile
    return four_k or (hevc and ten_bit)


def start_timeout_seconds(session: PlaybackSession) -> int:
    """How long to wait for Plex to return the first playlist of this title."""
    if heavy_transcode_start(session):
        return PLEX_HEAVY_START_TIMEOUT
    return PLEX_PLAYLIST_TIMEOUT


PREPARE_FOR_SCREEN = "This title needs preparing for this screen"

_HDR_TONEMAP = {"hdr10", "hlg", "dolby-vision"}


def hardware_transcoder_present(device_root: Optional[Path] = None) -> bool:
    """True when this server can see a GPU render node.

    A display-only card does not count. Tone-mapping an HDR picture on the
    CPU is the case this refuses.
    """
    root = Path("/dev/dri") if device_root is None else Path(device_root)
    try:
        return any(path.name.startswith("renderD") for path in root.iterdir())
    except OSError:
        return False


def tone_map_transcode(facts: Mapping[str, Any], copy_video: bool) -> bool:
    """True when a Plex video transcode of this picture would tone-map HDR."""
    if copy_video:
        return False
    return str(facts.get("hdr") or "").strip().lower() in _HDR_TONEMAP


def _apply_video_facts(session: PlaybackSession, facts: Mapping[str, Any]) -> None:
    session.video_codec = str(facts.get("codec") or "")
    session.video_profile = str(facts.get("profile") or "")
    session.video_level = str(facts.get("level") or "")
    session.video_hdr = str(facts.get("hdr") or "")
    try:
        session.video_bit_depth = int(facts.get("bit_depth") or 0)
        session.video_width = int(facts.get("width") or 0)
        session.video_height = int(facts.get("height") or 0)
    except (TypeError, ValueError):
        session.video_bit_depth = 0
        session.video_width = 0
        session.video_height = 0


def read_playback_metadata(plex_url: str, token: str, rating_key: str) -> Dict[str, Any]:
    """Video stream, markers, thumb path, part id, indexes, and audio tracks Plex stored."""
    from projectionist.connectors.plex import PlexClient

    try:
        return PlexClient(plex_url, token, timeout=8).playback_metadata(rating_key)
    except Exception:
        logger.debug("Could not read playback metadata for %s", rating_key, exc_info=True)
        return {
            "video": {},
            "markers": None,
            "thumb": "",
            "part_id": "",
            "indexes": "",
            "audio_tracks": [],
        }


def read_playback_media_info(plex_url: str, token: str, rating_key: str) -> Dict[str, Any]:
    """Video facts, active part id, markers, and audio tracks Plex already analyzed.

    A failure here leaves the start on the ordinary timeout with no audio list.
    The caller holds the transcode-start scope so this lookup's timeout does
    not open the shared host circuit.
    """
    return read_playback_metadata(plex_url, token, rating_key)


def read_playback_video(plex_url: str, token: str, rating_key: str) -> Dict[str, Any]:
    """Video stream Plex already analyzed for this rating key, or empty.

    A failure here leaves the start on the ordinary timeout. The caller holds
    the transcode-start scope so this lookup's timeout does not open the
    shared host circuit.
    """
    return dict(read_playback_media_info(plex_url, token, rating_key).get("video") or {})


def cache_episode_playback_metadata(
    db: Any,
    rating_key: str,
    *,
    markers: Optional[Mapping[str, Any]] = None,
    thumb_url: str = "",
) -> None:
    """Best-effort write-through of markers / thumb onto ``library_episodes``."""
    updater = getattr(db, "update_episode_playback_metadata", None)
    if updater is None:
        return
    try:
        updater(
            rating_key,
            markers_json=serialize_markers_json(markers) if markers is not None else None,
            thumb_url=str(thumb_url or "").strip() or None,
        )
    except Exception:
        logger.debug("Could not cache episode markers for %s", rating_key, exc_info=True)


def resolve_episode_markers(
    db: Any,
    settings: Any,
    playable: Mapping[str, Any],
    *,
    fetch_metadata: Optional[Callable[[str, str, str], Dict[str, Any]]] = None,
) -> Dict[str, Optional[Dict[str, int]]]:
    """Return cached markers for an episode, lazily fetching from Plex once if missing."""
    if str(playable.get("media_type") or "").lower() != "episode":
        return parse_plex_markers(playable.get("markers"))
    cached_raw = str(playable.get("markers_json") or "").strip()
    if cached_raw:
        return parse_markers_json(cached_raw)
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    plex_token = str(getattr(settings, "plex_token", "") or "").strip()
    rating_key = str(playable.get("rating_key") or "").strip()
    if not plex_url or not plex_token or not rating_key:
        return parse_plex_markers(playable.get("markers"))
    reader = fetch_metadata or read_playback_metadata
    try:
        meta = reader(plex_url, plex_token, rating_key) or {}
    except Exception:
        logger.debug("Lazy marker lookup failed for %s", rating_key, exc_info=True)
        return empty_markers()
    raw_markers = meta.get("markers")
    if raw_markers is None:
        return empty_markers()
    markers = parse_plex_markers(raw_markers)
    cache_episode_playback_metadata(
        db,
        rating_key,
        markers=markers,
        thumb_url=str(meta.get("thumb") or ""),
    )
    return markers


def fetch_plex_bytes(
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    timeout: int = 30,
    method: str = "GET",
) -> Tuple[bytes, str, int, str]:
    """GET/HEAD upstream Plex bytes. Returns (body, content_type, status, final_url)."""
    if is_transcode_start_url(url):
        with host_circuits.hold_transcode_start(url):
            return _fetch_plex_bytes_once(url, headers=headers, timeout=timeout, method=method)
    return _fetch_plex_bytes_once(url, headers=headers, timeout=timeout, method=method)


def _fetch_plex_bytes_once(
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    timeout: int = 30,
    method: str = "GET",
) -> Tuple[bytes, str, int, str]:
    start = is_transcode_start_url(url)
    if start:
        try:
            host_circuits.before_request(url)
        except CircuitOpenError as error:
            if "transcode-start" in str(getattr(error, "host", "")):
                raise PlaybackError(
                    "Plex is still starting this title. Try again in a minute.",
                    status_code=503,
                ) from error
            raise PlaybackError("Plex is unreachable.", status_code=503) from error
    request = Request(url, method=method)
    for key, value in (headers or {}).items():
        if value:
            request.add_header(key, value)
    try:
        with urlopen(request, timeout=max(5, int(timeout or 30))) as response:
            content_type = str(response.headers.get("Content-Type") or "")
            status = int(getattr(response, "status", 200) or 200)
            final_url = str(getattr(response, "url", url) or url)
            body = response.read() if method != "HEAD" else b""
            if start:
                host_circuits.record_success(url)
            return body, content_type, status, final_url
    except HTTPError as error:
        if hasattr(error, "read"):
            error.read()
        logger.warning(
            "Plex playback HTTP %s on %s",
            error.code,
            strip_secret_query(url),
        )
        raise PlaybackError(
            f"Plex HTTP {error.code}",
            status_code=502,
        ) from error
    except TimeoutError as error:
        if start:
            host_circuits.record_failure(url, "timeout")
        logger.warning(
            "Plex playback timed out (%ss) on %s",
            timeout,
            strip_secret_query(url),
        )
        raise PlaybackError("Plex timed out before the playlist was ready.", status_code=502) from error
    except URLError as error:
        reason = getattr(error, "reason", error)
        if start:
            detail = "timed out" if isinstance(reason, TimeoutError) else str(reason or "unreachable")
            host_circuits.record_failure(url, detail)
        logger.warning(
            "Plex playback URL error (%s) on %s",
            reason,
            strip_secret_query(url),
        )
        raise PlaybackError("Plex is unreachable.", status_code=502) from error


def open_plex_stream(
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    timeout: int = 30,
    chunk_size: int = 64 * 1024,
) -> Tuple[Iterator[bytes], str, int]:
    """Open an upstream Plex media segment and stream it in chunks.

    Segments of high-bitrate remuxes run 30–40 MB; reading the whole body
    before replying held the first byte back until Plex finished sending.
    Errors opening the connection raise ``PlaybackError`` here, before the
    response starts, so the client still gets a proper status.
    """
    request = Request(url, method="GET")
    for key, value in (headers or {}).items():
        if value:
            request.add_header(key, value)
    try:
        response = urlopen(request, timeout=max(5, int(timeout or 30)))
    except HTTPError as error:
        if hasattr(error, "read"):
            error.read()
        logger.warning("Plex playback HTTP %s on %s", error.code, strip_secret_query(url))
        raise PlaybackError(f"Plex HTTP {error.code}", status_code=502) from error
    except TimeoutError as error:
        logger.warning("Plex playback timed out (%ss) on %s", timeout, strip_secret_query(url))
        raise PlaybackError("Plex timed out sending this segment.", status_code=502) from error
    except URLError as error:
        logger.warning(
            "Plex playback URL error (%s) on %s",
            getattr(error, "reason", error),
            strip_secret_query(url),
        )
        raise PlaybackError("Plex is unreachable.", status_code=502) from error
    content_type = str(response.headers.get("Content-Type") or "")
    status = int(getattr(response, "status", 200) or 200)

    def _chunks() -> Iterator[bytes]:
        try:
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        except (TimeoutError, OSError) as error:
            # Mid-body failures can't change the status any more; log and end
            # the body so the player retries the segment.
            logger.warning("Plex segment stream ended early on %s: %s", strip_secret_query(url), error)
        finally:
            response.close()

    return _chunks(), content_type, status


def fetch_plex_content_length(
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    timeout: int = 10,
) -> Optional[int]:
    """HEAD ``url`` and return Content-Length. Does not download the segment."""
    request = Request(url, method="HEAD")
    for key, value in (headers or {}).items():
        if value:
            request.add_header(key, value)
    try:
        with urlopen(request, timeout=max(5, int(timeout or 10))) as response:
            raw = response.headers.get("Content-Length")
    except (HTTPError, URLError, TimeoutError, OSError):
        return None
    try:
        size = int(str(raw or "").strip() or "0")
    except ValueError:
        return None
    return size if size > 0 else None


def _playlist_segments(body: str) -> List[Tuple[float, str]]:
    segments: List[Tuple[float, str]] = []
    duration: Optional[float] = None
    for raw in str(body or "").splitlines():
        line = raw.strip()
        match = _EXTINF_RE.match(line)
        if match:
            try:
                duration = float(match.group(1))
            except ValueError:
                duration = None
            continue
        if duration is None or not line or line.startswith("#"):
            continue
        segments.append((duration, line))
        duration = None
    return segments


def _segment_url(playlist_url: str, ref: str) -> str:
    text = str(ref or "").strip()
    if text.startswith(("http://", "https://")):
        return strip_secret_query(text)
    base = playlist_url.rsplit("/", 1)[0]
    return urljoin(f"{base}/", text)


# Plex has built only an opening slice of a VOD playlist when the master is
# requested. On Example Direct Film (567 segments) a HEAD of every segment took about
# 18 seconds, and about 520 of them were not on disk yet. The largest segment
# that did exist was index 38 (8,252,260 bytes). The first 48 cover that
# segment and return in about two seconds.
PEAK_PROBE_SEGMENTS = 48


def measured_peak_bps(
    playlist: str,
    playlist_url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    length_of: Optional[Callable[[str], Optional[int]]] = None,
    limit: int = PEAK_PROBE_SEGMENTS,
) -> Optional[int]:
    """HEAD the opening media segments and return the peak bitrate plus margin.

    Plex has not built the rest of a long VOD playlist at master time, and
    HEADing every segment blocks the master response. ``limit`` is how many
    opening segments to measure. ``length_of`` replaces the Plex HEAD in
    tests. A segment with no Content-Length is skipped. This does not change
    Plex's start parameters.
    """
    pairs = _playlist_segments(playlist)
    if limit > 0:
        pairs = pairs[: int(limit)]
    if not pairs:
        return None

    def _default_length(url: str) -> Optional[int]:
        return fetch_plex_content_length(url, headers=headers, timeout=10)

    reader = length_of or _default_length
    measured: List[Tuple[int, float]] = []
    workers = max(1, min(16, len(pairs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(reader, _segment_url(playlist_url, ref)): duration
            for duration, ref in pairs
        }
        for future in as_completed(futures):
            duration = futures[future]
            try:
                size = future.result()
            except Exception:  # noqa: BLE001 — one segment must not hide the rest
                logger.debug("segment size probe failed", exc_info=True)
                continue
            if size:
                measured.append((int(size), duration))
    return variant_peak_bps(measured)


def _proxy_uri_for_plex(
    uri: str,
    *,
    session_id: str,
    plex_base: str,
    playlist_path: str,
    media_token: str = "",
) -> str:
    text = str(uri or "").strip()
    if not text:
        return text
    proxy_root = playback_proxy_base(session_id, media_token)
    plex_root = str(plex_base or "").strip().rstrip("/")
    plex_host = urlparse(plex_root).netloc.lower()

    def _from_plex_path(path: str, query: str) -> str:
        rel = path.lstrip("/")
        suffix = ""
        if query:
            cleaned = strip_secret_query(f"placeholder{query}")
            if "?" in cleaned:
                suffix = "?" + cleaned.split("?", 1)[1]
        if not rel:
            return f"{proxy_root}/index.m3u8{suffix}"
        return f"{proxy_root}/{rel}{suffix}"

    if text.startswith(("http://", "https://")):
        parsed = urlparse(text)
        host = (parsed.hostname or "").lower()
        if plex_host and host and host != plex_host.split(":")[0] and parsed.netloc.lower() != plex_host:
            # Unknown host — drop it rather than leak a third-party absolute URL.
            return f"{proxy_root}/index.m3u8"
        query = f"?{parsed.query}" if parsed.query else ""
        return _from_plex_path(parsed.path or "", query)

    if text.startswith("/"):
        path = text
        query = ""
        if "?" in text:
            path, q = text.split("?", 1)
            query = f"?{q}"
        return _from_plex_path(path, query)

    resolved_playlist = playlist_resolution_path(playlist_path)
    playlist_dir = resolved_playlist.rsplit("/", 1)[0] if "/" in resolved_playlist else ""
    joined = urljoin(f"{playlist_dir}/" if playlist_dir else "", text)
    if joined.startswith(("http://", "https://", "/")):
        return _proxy_uri_for_plex(
            joined,
            session_id=session_id,
            plex_base=plex_root,
            playlist_path=resolved_playlist,
            media_token=media_token,
        )
    return f"{proxy_root}/{joined.lstrip('/')}"


# Safari stops requesting the next segment when a segment's bitrate is above
# the variant BANDWIDTH. Ten percent over the measured peak keeps a segment
# that lands just above the sample from tripping that check.
PEAK_BANDWIDTH_MARGIN = 1.1
_EXTINF_RE = re.compile(r"^#EXTINF:([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)


def variant_average_bps(file_size_bytes: int, duration_ms: int) -> Optional[int]:
    """Container average bitrate. This is HLS ``AVERAGE-BANDWIDTH``.

    ``file_size`` and ``duration_ms`` are the item's own numbers. Returns None
    when either is missing so the rewrite leaves Plex's tags unchanged.
    """
    size = int(file_size_bytes or 0)
    duration = int(duration_ms or 0)
    if size <= 0 or duration <= 0:
        return None
    seconds = duration / 1000.0
    if seconds <= 0:
        return None
    return max(1, int(round((size * 8) / seconds)))


def variant_bandwidth_bps(file_size_bytes: int, duration_ms: int) -> Optional[int]:
    """Average bitrate of the file. ``BANDWIDTH`` uses :func:`variant_peak_bps`."""
    return variant_average_bps(file_size_bytes, duration_ms)


def variant_peak_bps(
    segments: Sequence[Tuple[int, float]],
    *,
    margin: float = PEAK_BANDWIDTH_MARGIN,
) -> Optional[int]:
    """HLS ``BANDWIDTH``: the highest measured segment bitrate, plus ``margin``.

    Each pair is ``(size_bytes, duration_seconds)``. A missing or empty sample
    returns None so the caller does not invent a peak.
    """
    rates: List[float] = []
    for size, seconds in segments:
        try:
            nbytes = int(size)
            span = float(seconds)
        except (TypeError, ValueError):
            continue
        if nbytes <= 0 or span <= 0:
            continue
        rates.append((nbytes * 8) / span)
    if not rates:
        return None
    return max(1, int(round(max(rates) * float(margin))))


_STREAM_INF_BANDWIDTH = re.compile(r"(?<!AVERAGE-)BANDWIDTH=\d+", re.IGNORECASE)
_STREAM_INF_AVERAGE = re.compile(r"AVERAGE-BANDWIDTH=\d+", re.IGNORECASE)


def _with_variant_bandwidth(
    line: str,
    bandwidth: int,
    average: Optional[int] = None,
) -> str:
    """Set ``BANDWIDTH`` (peak) and ``AVERAGE-BANDWIDTH`` (average) on one variant."""
    if "EXT-X-STREAM-INF" not in line.upper():
        return line
    peak = str(int(bandwidth))
    mean = str(int(bandwidth if average is None else average))
    if _STREAM_INF_BANDWIDTH.search(line):
        line = _STREAM_INF_BANDWIDTH.sub(f"BANDWIDTH={peak}", line, count=1)
    else:
        line = re.sub(
            r"(#EXT-X-STREAM-INF:)",
            rf"\1BANDWIDTH={peak},",
            line,
            count=1,
            flags=re.IGNORECASE,
        )
    if _STREAM_INF_AVERAGE.search(line):
        line = _STREAM_INF_AVERAGE.sub(f"AVERAGE-BANDWIDTH={mean}", line, count=1)
    else:
        line = line.replace(
            f"BANDWIDTH={peak}",
            f"BANDWIDTH={peak},AVERAGE-BANDWIDTH={mean}",
            1,
        )
    return line


def rewrite_plex_hls_playlist(
    body: str,
    *,
    session_id: str,
    plex_base: str,
    playlist_path: str,
    variant_bandwidth: Optional[int] = None,
    variant_average: Optional[int] = None,
    media_token: str = "",
) -> str:
    """Rewrite playlist URIs onto the Projectionist proxy; strip PMS host + token.

    ``variant_bandwidth`` is the peak (HLS ``BANDWIDTH``) and ``variant_average``
    is the container average (``AVERAGE-BANDWIDTH``). Both apply only to
    ``#EXT-X-STREAM-INF`` lines. Media playlists are left alone.
    """
    source = str(body or "")
    out_lines = []
    for line in source.splitlines():
        stripped = line.strip()
        if not stripped:
            out_lines.append(line)
            continue
        if stripped.startswith("#"):
            if variant_bandwidth is not None:
                line = _with_variant_bandwidth(
                    line, variant_bandwidth, average=variant_average
                )
                stripped = line.strip()
            if "URI=" in stripped:

                def _repl(match: re.Match[str]) -> str:
                    original = match.group(1)
                    proxied = _proxy_uri_for_plex(
                        original,
                        session_id=session_id,
                        plex_base=plex_base,
                        playlist_path=playlist_path,
                        media_token=media_token,
                    )
                    return f'URI="{proxied}"'

                out_lines.append(_URI_LINE.sub(_repl, line))
            else:
                out_lines.append(line)
            continue
        proxied = _proxy_uri_for_plex(
            stripped,
            session_id=session_id,
            plex_base=plex_base,
            playlist_path=playlist_path,
            media_token=media_token,
        )
        out_lines.append(proxied)
    ending = "\n" if source.endswith("\n") else ""
    rewritten = "\n".join(out_lines) + ending
    if plex_base:
        host = urlparse(plex_base).netloc
        if host and host.lower() in rewritten.lower():
            rewritten = re.sub(re.escape(host), "", rewritten, flags=re.IGNORECASE)
    if re.search(r"x-plex-token=", rewritten, re.IGNORECASE):
        rewritten = re.sub(r"([?&])X-Plex-Token=[^&\s]+", r"\1", rewritten, flags=re.IGNORECASE)
        rewritten = re.sub(r"[?&]+$", "", rewritten)
    return rewritten


def content_type_for_path(path: str, upstream: str = "") -> str:
    if upstream and "mpegurl" in upstream.lower():
        return upstream.split(";")[0].strip() or "application/vnd.apple.mpegurl"
    lower = path.lower()
    if lower.endswith(".m3u8") or lower.endswith(".m3u"):
        return "application/vnd.apple.mpegurl"
    if lower.endswith(".ts"):
        return "video/mp2t"
    if lower.endswith(".m4s") or lower.endswith(".mp4"):
        return "video/mp4"
    if lower.endswith(".vtt"):
        return "text/vtt"
    return upstream.split(";")[0].strip() if upstream else "application/octet-stream"


def is_playlist_path(path: str) -> bool:
    lower = str(path or "").lower()
    return lower.endswith(".m3u8") or lower.endswith(".m3u")


def _purge_expired_locked(now: Optional[float] = None) -> None:
    stamp = time.time() if now is None else float(now)
    expired = [
        sid
        for sid, session in _sessions.items()
        if stamp - session.created_at > SESSION_TTL_S
    ]
    for sid in expired:
        _sessions.pop(sid, None)


def get_session(session_id: str, *, user_id: str) -> PlaybackSession:
    sid = validate_session_id(session_id)
    with _lock:
        _purge_expired_locked()
        session = _sessions.get(sid)
        if session is None:
            raise PlaybackError("That playback session has ended.", status_code=404)
        if session.user_id and user_id and session.user_id != user_id:
            raise PlaybackError("That playback session belongs to someone else.", status_code=403)
        return session


def active_library_sessions(*, now: Optional[float] = None) -> List[PlaybackSession]:
    """Non-expired library Plex playback sessions currently open in this process."""
    with _lock:
        _purge_expired_locked(now=now)
        return list(_sessions.values())


def forget_session(session_id: str) -> None:
    with _lock:
        _sessions.pop(str(session_id or "").strip(), None)


def reset_playback_sessions() -> None:
    """Test helper — drop in-memory sessions."""
    with _lock:
        _sessions.clear()


def _put_session(session: PlaybackSession) -> None:
    with _lock:
        _purge_expired_locked()
        _sessions[session.session_id] = session


def update_local_view_offset(
    db: Any,
    rating_key: str,
    offset_ms: int,
    duration_ms: int = 0,
    *,
    user_id: Optional[str] = None,
    reported_at: Optional[float] = None,
) -> None:
    """Record progress for this member (Continue Watching, resume, next episode).

    ``reported_at`` is when the player said so, for a report that is saved later.
    It never replaces something newer, and a busy database is the caller's to retry.

    The shared ``view_offset_ms`` columns are still written for household stats,
    but no member-facing feature reads them.
    """
    key = str(rating_key or "").strip()
    if not key:
        return
    try:
        from projectionist.library.member_progress import record_progress

        if not record_progress(db, user_id, key, offset_ms, duration_ms, reported_at=reported_at):
            return
    except sqlite3.OperationalError:
        if reported_at is not None:
            raise
        logger.warning("Member progress write failed for %s", key, exc_info=True)
    except Exception:  # noqa: BLE001 — playback must keep going
        logger.warning("Member progress write failed for %s", key, exc_info=True)
    now = time.time()
    offset = max(0, int(offset_ms or 0))
    duration = max(0, int(duration_ms or 0))
    finished = duration >= 30_000 and offset >= duration * 0.9
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE library_items
            SET view_offset_ms = ?, updated_at = ?
            WHERE rating_key = ?
            """,
            (offset, now, key),
        )
        conn.execute(
            """
            UPDATE library_episodes
            SET view_offset_ms = ?
            WHERE rating_key = ?
            """,
            (offset, key),
        )
        if duration_ms >= 30_000 and offset >= int(duration_ms) * 0.9:
            conn.execute(
                """
                UPDATE library_items
                SET view_count = CASE WHEN COALESCE(view_count, 0) < 1 THEN 1 ELSE view_count END,
                    last_viewed_at = ?,
                    view_offset_ms = 0,
                    updated_at = ?
                WHERE rating_key = ?
                """,
                (int(now), now, key),
            )
            conn.execute(
                """
                UPDATE library_episodes
                SET view_count = CASE WHEN COALESCE(view_count, 0) < 1 THEN 1 ELSE view_count END,
                    last_viewed_at = ?,
                    view_offset_ms = 0
                WHERE rating_key = ?
                """,
                (int(now), key),
            )
    try:
        from projectionist.library.continue_watching_progress import note_playback_progress

        note_playback_progress(
            db,
            key,
            0 if finished else offset,
            duration,
            finished=finished,
            user_id=user_id,
        )
    except Exception:  # noqa: BLE001 — playback progress must still persist
        logger.debug("continue watching progress note failed", exc_info=True)


def plex_timeline_url(
    plex_base: str,
    rating_key: str,
    *,
    state: str,
    time_ms: int,
    duration_ms: int,
) -> str:
    base = str(plex_base or "").strip().rstrip("/")
    duration = max(0, int(duration_ms))
    at = max(0, int(time_ms))
    if duration:
        # A film can end a moment past its listed length. Plex answers 400 to that,
        # and the title then never counts as finished.
        at = min(at, duration)
    params = {
        "ratingKey": rating_key,
        "key": f"/library/metadata/{rating_key}",
        "state": state,
        "time": str(at),
        "duration": str(duration),
        "X-Plex-Client-Identifier": PLEX_CLIENT_IDENTIFIER,
        "X-Plex-Product": PLEX_PRODUCT,
    }
    return f"{base}/:/timeline?{urlencode(params)}"


def _timeline_state(raw: str) -> str:
    state = str(raw or "playing").strip().lower()
    if state in {"playing", "paused", "stopped", "buffering"}:
        return state
    return "playing"


def send_plex_timeline(
    session: PlaybackSession,
    *,
    state: str,
    time_ms: int,
    duration_ms: int,
    fetch: Optional[FetchFn] = None,
) -> None:
    fetch = fetch or fetch_plex_bytes
    url = plex_timeline_url(
        session.plex_base,
        session.rating_key,
        state=_timeline_state(state),
        time_ms=time_ms,
        duration_ms=duration_ms,
    )
    try:
        fetch(url, headers=plex_identity_headers(session.token), timeout=10)
    except PlaybackError:
        logger.debug("Plex timeline failed for %s", session.rating_key, exc_info=True)


def stop_plex_session(
    session: PlaybackSession,
    *,
    fetch: Optional[FetchFn] = None,
) -> None:
    fetch = fetch or fetch_plex_bytes
    base = session.plex_base.rstrip("/")
    url = (
        f"{base}/video/:/transcode/universal/stop"
        f"?session={quote(plex_transcode_id(session))}"
    )
    try:
        fetch(url, headers=plex_identity_headers(session.token), timeout=10)
    except PlaybackError:
        logger.debug("Plex universal/stop failed for %s", session.session_id, exc_info=True)


def ping_plex_session(session: PlaybackSession, *, fetch: Optional[FetchFn] = None) -> None:
    fetch = fetch or fetch_plex_bytes
    base = session.plex_base.rstrip("/")
    url = f"{base}/video/:/transcode/universal/ping?session={quote(plex_transcode_id(session))}"
    try:
        fetch(url, headers=plex_identity_headers(session.token), timeout=10)
    except PlaybackError:
        logger.debug("Plex universal/ping failed for %s", session.session_id, exc_info=True)


def _session_source_kbps(session: PlaybackSession) -> int:
    return source_bitrate_kbps_from(
        file_size=int(session.file_size or 0), duration_ms=int(session.duration_ms or 0)
    )


def _session_quality_params(session: PlaybackSession) -> Tuple[Optional[int], str, bool]:
    """Return ``(max_video_bitrate, video_resolution, copy_video)`` for this session."""
    step = effective_quality_step(
        session.quality,
        source_width=session.video_width,
        source_height=session.video_height,
        source_bitrate_kbps=_session_source_kbps(session),
    )
    if step is not None:
        return step.bitrate_kbps, step.resolution, False
    return None, "", bool(session.copy_video)


def session_quality_payload(session: PlaybackSession) -> Dict[str, Any]:
    """Shared quality metadata for a Plex playback session."""
    step = effective_quality_step(
        session.quality,
        source_width=session.video_width,
        source_height=session.video_height,
        source_bitrate_kbps=_session_source_kbps(session),
    )
    delivery = "transcode" if step is not None else ("remux" if session.copy_video else "transcode")
    return build_quality_metadata(
        current=session.quality,
        source_width=session.video_width,
        source_height=session.video_height,
        source_bitrate_kbps=_session_source_kbps(session),
        source_hdr=session.video_hdr,
        delivery=delivery,
    )


def _ask_plex_to_decide(start_url: str, session: PlaybackSession, fetch: FetchFn) -> str:
    """Have Plex decide on this play before it starts. Returns its reason when it calls the
    file unplayable, else nothing.

    Plex takes the size and bitrate limits from the decision, not from the start. A start
    without one reuses the last decision made for this app, whoever's play that was for.
    """
    try:
        fetched = fetch(
            start_url.replace(f"{UNIVERSAL_HLS_DIR}/start.m3u8?", f"{UNIVERSAL_HLS_DIR}/decision?", 1),
            headers=plex_identity_headers(session.token),
            timeout=PLEX_DECISION_TIMEOUT,
        )
    except Exception as error:  # noqa: BLE001 - the start can still work, at Plex's own choice of quality
        logger.warning("Plex made no decision for session %s: %s", session.session_id, error)
        return ""
    body = fetched[0] if isinstance(fetched, tuple) and fetched else b""
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else ""
    code = re.search(r'\btranscodeDecisionCode="(\d+)"', text)
    if code is None or code.group(1) != PLEX_FILE_UNPLAYABLE:
        return ""
    reason = re.search(r'\btranscodeDecisionText="([^"]*)"', text)
    return (reason.group(1) if reason else "") or "File is unplayable."


def start_plex_hls(
    session: PlaybackSession,
    *,
    offset_seconds: float,
    fetch: Optional[FetchFn] = None,
) -> None:
    fetch = fetch or fetch_plex_bytes
    max_bitrate, resolution, copy_video = _session_quality_params(session)
    url = universal_start_url(
        session.plex_base,
        session.rating_key,
        session_id=plex_transcode_id(session),
        offset_seconds=offset_seconds,
        subtitle_stream_id=session.subtitle_stream_id,
        video_codecs=session.video_codecs,
        copy_video=copy_video,
        max_video_bitrate=max_bitrate,
        video_resolution=resolution,
    )
    unplayable = _ask_plex_to_decide(url, session, fetch)
    try:
        fetched = fetch(
            url,
            headers=plex_identity_headers(session.token),
            timeout=start_timeout_seconds(session),
        )
    except PlaybackError as error:
        if not unplayable:
            raise
        logger.info("Plex can't play %s: %s", session.rating_key, unplayable)
        raise PlexCannotPlayError(unplayable) from error
    session.last_offset_s = max(0.0, float(offset_seconds))
    if (
        isinstance(fetched, tuple)
        and len(fetched) == 4
        and isinstance(fetched[0], (bytes, bytearray))
    ):
        body, upstream_ct, status, final_url = fetched
        session.initial_master_body = bytes(body) if body else b""
        session.initial_master_ct = str(upstream_ct or "")
        session.initial_master_status = int(status or 200)
        session.initial_master_url = str(final_url or url)
    else:
        session.initial_master_body = b""
        session.initial_master_ct = ""
        session.initial_master_status = 0
        session.initial_master_url = ""


def session_public_payload(session: PlaybackSession, *, can_resume: Optional[bool] = None) -> Dict[str, Any]:
    offset = int(session.view_offset_ms or 0)
    resume = should_resume_from_offset(offset) if can_resume is None else bool(can_resume)
    return {
        "session_id": session.session_id,
        "stream_url": f"{playback_proxy_base(session.session_id)}/index.m3u8",
        "token_stream_url": _library_token_stream_url(session),
        "duration_ms": int(session.duration_ms or 0),
        "view_offset_ms": offset,
        "title": session.title,
        "show_title": session.show_title,
        "season": session.season,
        "episode": session.episode,
        "media_type": session.media_type or "",
        "can_resume": resume,
        "next_episode": session.next_episode,
        "markers": session.markers,
        "poster_url": session.poster_url,
        "rating_key": session.rating_key,
        "show_rating_key": session.show_rating_key,
        "plex_watch_url": session.plex_watch_url,
        "subtitle_stream_id": session.subtitle_stream_id or "",
        "quality": session_quality_payload(session),
        "audio_tracks": [dict(track) for track in session.audio_tracks],
        "selected_audio_stream_id": session.selected_audio_stream_id or "",
    }


def _playback_profile(raw: Any) -> Any:
    if raw is None or raw == "":
        return None
    from projectionist.engine.profiles import named_profile, profile_from_mapping

    if isinstance(raw, str):
        return named_profile(raw)
    if isinstance(raw, dict):
        return profile_from_mapping(raw)
    if getattr(raw, "video", None) is not None:
        return raw
    return None


def _parent_detail(session: "PlaybackSession") -> Dict[str, Any]:
    parent = str(getattr(session, "parent_session_id", "") or "")
    return {"parent_session_id": parent} if parent else {}


def start_playback(
    db: Any,
    settings: Any,
    *,
    rating_key: str,
    user: Any,
    start_over: bool = False,
    offset_ms: Optional[int] = None,
    fetch: Optional[FetchFn] = None,
    profile: Any = None,
    video_facts: Optional[Mapping[str, Any]] = None,
    audio_tracks: Optional[Sequence[Mapping[str, Any]]] = None,
    part_id: str = "",
    parent_session_id: Optional[str] = None,
    audio_file_index: Optional[str] = None,
) -> Dict[str, Any]:
    fetch = fetch or fetch_plex_bytes
    from projectionist.library.cached_art import player_art

    playable = player_art(
        resolve_playable_item(db, rating_key, user_id=str(getattr(user, "id", "") or "") or None), settings
    )
    assert_youth_allowed(user, settings, playable, db=db)
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    if not plex_url:
        raise PlaybackError("Plex isn’t connected.", status_code=503)
    resolved = resolve_plex_watch_token(
        db,
        settings,
        user_id=str(getattr(user, "id", "") or ""),
    )
    token = str(resolved.get("token") or "").strip()
    if not token and resolved.get("source") == "plex_token_enc":
        raise PlaybackError(
            "Plex didn’t confirm your access to this library. Try again in a minute, or sign in with Plex again.",
            status_code=503,
        )
    if not token:
        raise PlaybackError("Plex isn’t connected.", status_code=503)

    # Live join passes the elapsed point in the file. That is not a resume of
    # the viewer's Continue Watching offset.
    live_join = offset_ms is not None
    if offset_ms is not None:
        offset_ms = max(0, int(offset_ms))
    else:
        offset_ms = effective_start_offset_ms(
            playable.get("view_offset_ms"),
            start_over=start_over,
        )
    session_id = str(uuid.uuid4())
    next_ep = playable.get("next_episode")
    show_item_id = int(playable.get("show_item_id") or 0)
    if next_ep is None and playable.get("media_type") == "episode" and show_item_id:
        next_ep = _next_episode(db, show_item_id, playable.get("season"), playable.get("episode"))

    from projectionist.connectors.plex import plex_watch_url as plex_web_watch_url
    from projectionist.connectors.plex import cached_machine_identifier

    # The identity lookup and the start share one hold. A timeout while Plex
    # is busy on this title stays off the host breaker. A refused connection
    # still counts as an outage.
    with host_circuits.hold_transcode_start(plex_url):
        machine_id = ""
        try:
            machine_id = cached_machine_identifier(plex_url, token, timeout=5)
        except Exception:  # noqa: BLE001
            machine_id = ""
        facts = dict(video_facts or {})
        resolved_part_id = str(part_id or "").strip()
        plex_indexes = ""
        raw_audio_tracks: Optional[Sequence[Mapping[str, Any]]] = audio_tracks
        markers = parse_plex_markers(playable.get("markers"))
        cached_markers_raw = str(playable.get("markers_json") or "").strip()
        if (
            not facts or raw_audio_tracks is None or not resolved_part_id
        ) and fetch is fetch_plex_bytes:
            media_info = read_playback_media_info(plex_url, token, str(playable["rating_key"]))
            if not facts:
                facts = dict(media_info.get("video") or {})
            if not resolved_part_id:
                resolved_part_id = str(media_info.get("part_id") or "").strip()
            plex_indexes = str(media_info.get("indexes") or "").strip().lower()
            if raw_audio_tracks is None:
                raw_audio_tracks = list(media_info.get("audio_tracks") or [])
            if media_info.get("markers") is not None:
                markers = parse_plex_markers(media_info.get("markers"))
                if playable.get("media_type") == "episode" and (
                    not cached_markers_raw
                    or (media_info.get("thumb") and not playable.get("thumb_url"))
                ):
                    cache_episode_playback_metadata(
                        db,
                        str(playable["rating_key"]),
                        markers=markers,
                        thumb_url=str(media_info.get("thumb") or ""),
                    )
        normalized_audio, selected_audio_id = _normalize_audio_tracks(raw_audio_tracks)
        session = PlaybackSession(
            session_id=session_id,
            plex_session_id=session_id,
            user_id=str(getattr(user, "id", "") or ""),
            rating_key=str(playable["rating_key"]),
            plex_base=plex_url.rstrip("/"),
            token=token,
            token_source=str(resolved.get("source") or "") or None,
            duration_ms=int(playable.get("duration_ms") or 0),
            file_size=int(playable.get("file_size") or 0),
            view_offset_ms=offset_ms,
            title=str(playable.get("title") or ""),
            show_title=str(playable.get("show_title") or ""),
            season=playable.get("season"),
            episode=playable.get("episode"),
            media_type=str(playable.get("media_type") or ""),
            poster_url=str(playable.get("poster_url") or ""),
            content_rating=str(playable.get("content_rating") or ""),
            show_rating_key=str(playable.get("show_rating_key") or ""),
            next_episode=next_ep,
            markers=markers,
            plex_watch_url=plex_web_watch_url(machine_id, str(playable["rating_key"])),
            last_offset_s=offset_ms / 1000.0,
            part_id=resolved_part_id,
            plex_indexes=plex_indexes,
            audio_tracks=normalized_audio,
            selected_audio_stream_id=selected_audio_id,
            audio_ids_by_file_index=_audio_ids_by_file_index(raw_audio_tracks),
        )
        _apply_video_facts(session, facts)
        codecs, copy_video = direct_stream_choice(
            _playback_profile(profile),
            session.video_codec,
            bit_depth=session.video_bit_depth,
            level=session.video_level,
            video_profile=session.video_profile,
        )
        session.video_codecs = codecs
        session.copy_video = copy_video
        if tone_map_transcode(facts, copy_video) and not hardware_transcoder_present():
            raise PlaybackError(PREPARE_FOR_SCREEN, status_code=409)
        if audio_file_index:
            try:
                # The track list was read a moment ago: don't hold the start for another try.
                select_file_audio(session, audio_file_index, fetch=fetch, reread=False)
            except PlaybackError as error:
                # The film matters more than the track: play it with the one Plex picks.
                logger.warning("Plex could not take the chosen audio for session %s: %s", session.session_id, error)
        start_plex_hls(session, offset_seconds=session.last_offset_s, fetch=fetch)
    session.parent_session_id = str(parent_session_id or "")
    _put_session(session)
    from projectionist.playback_log.events import emit_server_event

    emit_server_event(
        db,
        session.session_id,
        session.user_id,
        "open",
        path="plex",
        rating_key=session.rating_key,
        **_parent_detail(session),
    )
    return session_public_payload(
        session,
        can_resume=should_resume_from_offset(offset_ms) and not start_over and not live_join,
    )


def set_plex_part_audio_stream(
    session: PlaybackSession,
    audio_stream_id: str,
    *,
    fetch: Optional[FetchFn] = None,
) -> None:
    """Tell Plex to select ``audio_stream_id`` on the active media part."""
    fetch = fetch or fetch_plex_bytes
    part_id = str(session.part_id or "").strip()
    if not part_id or not part_id.isdigit():
        raise PlaybackError("Audio track switching isn’t available for this title.", status_code=400)
    stream_id = normalize_audio_stream_id(audio_stream_id)
    base = session.plex_base.rstrip("/")
    query = urlencode({"audioStreamID": stream_id, "allParts": "1"})
    url = f"{base}/library/parts/{quote(part_id, safe='')}?{query}"
    fetch(
        url,
        headers=plex_identity_headers(session.token),
        timeout=15,
        method="PUT",
    )


def _mark_selected_audio(session: PlaybackSession, stream_id: str) -> None:
    session.selected_audio_stream_id = stream_id
    for track in session.audio_tracks:
        track["selected"] = str(track.get("id") or "") == stream_id


def select_file_audio(
    session: PlaybackSession,
    file_index: str,
    *,
    fetch: Optional[FetchFn] = None,
    reread: bool = True,
) -> None:
    """Choose a track by its position in the file. The next start or seek plays it."""
    fetch = fetch or fetch_plex_bytes
    if reread and not session.audio_ids_by_file_index and fetch is fetch_plex_bytes:
        # Plex didn't give its track list when the film started. It may be well again.
        media_info = read_playback_media_info(session.plex_base, session.token, session.rating_key)
        raw_tracks = media_info.get("audio_tracks") or []
        session.audio_ids_by_file_index = _audio_ids_by_file_index(raw_tracks)
        session.part_id = session.part_id or str(media_info.get("part_id") or "").strip()
        if not session.audio_tracks:
            session.audio_tracks, session.selected_audio_stream_id = _normalize_audio_tracks(raw_tracks)
    stream_id = session.audio_ids_by_file_index.get(str(file_index))
    if not stream_id:
        raise PlaybackError("That audio track is not available for this title.", status_code=400)
    set_plex_part_audio_stream(session, stream_id, fetch=fetch)
    _mark_selected_audio(session, stream_id)


def seek_playback(
    session: PlaybackSession,
    offset_ms: int,
    *,
    fetch: Optional[FetchFn] = None,
    db: Any = None,
    subtitle_stream_id: Any = _KEEP_SUBTITLES,
    quality: Any = _KEEP_QUALITY,
    on_before_restore: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    """Stop the current transcode and open a new one at ``offset_ms``.

    The public playlist URL does not change (same session id). Callers must
    reload that URL. If the new transcode fails, the previous offset,
    quality step, and burn-in stream are started again so the session is
    still playable.

    Pass ``subtitle_stream_id`` to burn that Plex stream into the new
    transcode, or ``None`` to restore ``subtitles=none``. Omit it to keep
    the current burn-in setting through a seek. Pass ``quality`` to switch
    between ``original`` and a capped step below the source resolution.
    """
    fetch = fetch or fetch_plex_bytes
    offset = max(0, int(offset_ms or 0))
    previous_ms = int(session.view_offset_ms or 0)
    previous_s = float(session.last_offset_s or 0.0)
    previous_sub = session.subtitle_stream_id
    previous_quality = session.quality
    next_quality = previous_quality
    if quality is not _KEEP_QUALITY:
        try:
            parsed_quality = parse_playback_quality(quality)
        except ValueError as err:
            raise PlaybackError(str(err), status_code=400) from err
        step = effective_quality_step(
            parsed_quality,
            source_width=session.video_width,
            source_height=session.video_height,
            source_bitrate_kbps=_session_source_kbps(session),
        )
        next_quality = step.id if step is not None else ORIGINAL_QUALITY
    if subtitle_stream_id is not _KEEP_SUBTITLES:
        session.subtitle_stream_id = normalize_burn_in_stream_id(subtitle_stream_id)
    session.quality = next_quality
    stop_plex_session(session, fetch=fetch)
    session.plex_session_id = str(uuid.uuid4())
    session.view_offset_ms = offset
    try:
        start_plex_hls(session, offset_seconds=offset / 1000.0, fetch=fetch)
    except Exception:
        session.view_offset_ms = previous_ms
        session.subtitle_stream_id = previous_sub
        session.quality = previous_quality
        if on_before_restore is not None:
            try:
                on_before_restore()
            except Exception:
                logger.debug("Plex seek restore callback failed for %s", session.session_id, exc_info=True)
        try:
            session.plex_session_id = str(uuid.uuid4())
            start_plex_hls(session, offset_seconds=previous_s, fetch=fetch)
        except Exception:
            logger.debug("Plex seek restore failed for %s", session.session_id, exc_info=True)
        _put_session(session)
        if db is not None:
            update_local_view_offset(
                db,
                session.rating_key,
                previous_ms,
                int(session.duration_ms or 0),
                user_id=session.user_id,
            )
        raise
    _put_session(session)
    if db is not None:
        update_local_view_offset(db, session.rating_key, offset, int(session.duration_ms or 0), user_id=session.user_id)
    return session_public_payload(session, can_resume=False)


def change_playback_quality(
    session: PlaybackSession,
    quality: str,
    offset_ms: int,
    *,
    fetch: Optional[FetchFn] = None,
    db: Any = None,
) -> Dict[str, Any]:
    """Switch quality step at ``offset_ms`` while preserving subtitles, audio, and session ownership."""
    return seek_playback(
        session,
        offset_ms,
        fetch=fetch,
        db=db,
        subtitle_stream_id=_KEEP_SUBTITLES,
        quality=quality,
    )


def switch_playback_audio(
    session: PlaybackSession,
    audio_stream_id: str,
    offset_ms: int,
    *,
    fetch: Optional[FetchFn] = None,
    db: Any = None,
) -> Dict[str, Any]:
    """Select ``audio_stream_id`` on Plex and restart the universal session.

    If Plex rejects the part selection, returns the error without stopping or
    mutating the active playing session so the client keeps playing.
    """
    fetch = fetch or fetch_plex_bytes
    stream_id = normalize_audio_stream_id(audio_stream_id)
    if session.audio_tracks:
        known_ids = {str(track.get("id") or "") for track in session.audio_tracks}
        if stream_id not in known_ids:
            raise PlaybackError("That audio track is not available for this title.", status_code=400)
    if not session.part_id and fetch is fetch_plex_bytes:
        media_info = read_playback_media_info(session.plex_base, session.token, session.rating_key)
        resolved_part = str(media_info.get("part_id") or "").strip()
        if resolved_part:
            session.part_id = resolved_part
        if not session.audio_tracks and media_info.get("audio_tracks"):
            tracks, selected_id = _normalize_audio_tracks(media_info.get("audio_tracks"))
            session.audio_tracks = tracks
            if not session.selected_audio_stream_id:
                session.selected_audio_stream_id = selected_id
    previous_audio_id = session.selected_audio_stream_id

    # Step 1: select the audio stream on Plex BEFORE stopping the active transcode.
    # If this fails, the currently playing session stays completely intact.
    set_plex_part_audio_stream(session, stream_id, fetch=fetch)

    def _restore_previous_audio() -> None:
        if previous_audio_id and previous_audio_id != stream_id and session.part_id:
            set_plex_part_audio_stream(session, previous_audio_id, fetch=fetch)

    # Step 2: restart via the existing fresh-session-per-seek path (preserving
    # subtitle_stream_id, quality, and keeping only one Plex transcode open).
    seek_playback(
        session,
        offset_ms,
        fetch=fetch,
        db=db,
        on_before_restore=_restore_previous_audio,
    )
    _mark_selected_audio(session, stream_id)
    _put_session(session)
    return session_public_payload(session, can_resume=False)


def report_progress(
    db: Any,
    session: PlaybackSession,
    *,
    state: str,
    time_ms: int,
    duration_ms: int,
    now: Optional[float] = None,
    force: bool = False,
    fetch: Optional[FetchFn] = None,
) -> Dict[str, Any]:
    fetch = fetch or fetch_plex_bytes
    stamp = time.time() if now is None else float(now)
    mapped = _timeline_state(state)
    # Pause and stop are the moments we know the playhead. Do not wait out
    # the playing-state throttle to put that offset on Continue Watching.
    if mapped in {"stopped", "paused"}:
        force = True
    if not force and not should_send_progress(session.last_progress_at, stamp):
        return {"ok": True, "throttled": True}
    with _position_lock:
        if session.closed:
            return {"ok": True, "throttled": True}
        session.last_progress_at = stamp
        session.view_offset_ms = max(0, int(time_ms or 0))
        if duration_ms:
            session.duration_ms = int(duration_ms)
    with session.report_lock:
        if session.closed:
            return {"ok": True, "throttled": True}
        send_plex_timeline(
            session,
            state=mapped,
            time_ms=session.view_offset_ms,
            duration_ms=int(session.duration_ms or duration_ms or 0),
            fetch=fetch,
        )
    with _position_lock:
        if not session.closed:
            update_local_view_offset(
                db,
                session.rating_key,
                session.view_offset_ms,
                int(session.duration_ms or 0),
                user_id=session.user_id,
            )
    return {"ok": True, "throttled": False}


def stop_playback(
    db: Any,
    session: PlaybackSession,
    *,
    time_ms: Optional[int] = None,
    duration_ms: Optional[int] = None,
    fetch: Optional[FetchFn] = None,
) -> Dict[str, Any]:
    fetch = fetch or fetch_plex_bytes
    with _position_lock:
        session.closed = True
        if time_ms is not None:
            session.view_offset_ms = max(0, int(time_ms))
        if duration_ms:
            session.duration_ms = int(duration_ms)
    with session.report_lock:
        send_plex_timeline(
            session,
            state="stopped",
            time_ms=int(session.view_offset_ms or 0),
            duration_ms=int(session.duration_ms or 0),
            fetch=fetch,
        )
    stop_plex_session(session, fetch=fetch)
    update_local_view_offset(
        db,
        session.rating_key,
        int(session.view_offset_ms or 0),
        int(session.duration_ms or 0),
        user_id=session.user_id,
    )
    forget_session(session.session_id)
    from projectionist.playback_log.events import emit_server_event

    emit_server_event(
        db,
        session.session_id,
        session.user_id,
        "stop",
        path="plex",
        rating_key=session.rating_key,
        position_ms=int(session.view_offset_ms or 0),
        **_parent_detail(session),
    )
    return {"ok": True}


def _master_peak_bps(session: PlaybackSession, fetch: FetchFn) -> Optional[int]:
    """Measure segment peaks for the session the master request just started.

    The media playlist GET is not another universal start, so Plex's start
    parameters stay as they are. A failed probe leaves BANDWIDTH unchanged.
    """
    base = str(session.plex_base or "").strip().rstrip("/")
    media_url = (
        f"{base}/video/:/transcode/universal/session/"
        f"{plex_transcode_id(session)}/base/index.m3u8"
    )
    headers = plex_identity_headers(session.token)
    try:
        body, _content_type, status, _final = fetch(
            media_url, headers=headers, timeout=PLEX_PLAYLIST_TIMEOUT
        )
    except PlaybackError:
        logger.warning("Could not read the media playlist to measure segment peaks")
        return None
    if int(status or 0) != 200 or not body:
        return None
    return measured_peak_bps(
        body.decode("utf-8", errors="replace"),
        media_url,
        headers=headers,
    )


def proxy_session_asset(
    session: PlaybackSession,
    relative_path: str,
    *,
    fetch: Optional[FetchFn] = None,
    media_token: str = "",
) -> Dict[str, Any]:
    # Media segments stream straight through unless a test injects ``fetch``.
    stream_media = fetch is None
    fetch = fetch or fetch_plex_bytes
    path = validate_playback_path(relative_path)
    variant_bandwidth = None
    variant_average = None
    if path in {"index.m3u8", "master.m3u8"}:
        max_bitrate, resolution, copy_video = _session_quality_params(session)
        url = universal_start_url(
            session.plex_base,
            session.rating_key,
            session_id=plex_transcode_id(session),
            offset_seconds=session.last_offset_s,
            subtitle_stream_id=session.subtitle_stream_id,
            video_codecs=session.video_codecs,
            copy_video=copy_video,
            max_video_bitrate=max_bitrate,
            video_resolution=resolution,
        )
        rewrite_base = UNIVERSAL_HLS_MASTER
        if max_bitrate is None:
            variant_average = variant_average_bps(session.file_size, session.duration_ms)
            if not session.peak_probed:
                session.peak_probed = True
                session.measured_peak_bps_cache = _master_peak_bps(session, fetch)
            measured = session.measured_peak_bps_cache
            if measured is None:
                # The probe found nothing ready. Publish the container average
                # rather than leaving Plex's own tag in place.
                variant_bandwidth = variant_average
            elif variant_average is None:
                variant_bandwidth = measured
            else:
                variant_bandwidth = max(measured, variant_average)
        if session.initial_master_body:
            body = session.initial_master_body
            upstream_ct = session.initial_master_ct
            status = session.initial_master_status or 200
            final_url = session.initial_master_url or url
            session.initial_master_body = b""
            session.initial_master_ct = ""
            session.initial_master_status = 0
            session.initial_master_url = ""
            used_cached_master = True
        else:
            used_cached_master = False
    else:
        base = session.plex_base.rstrip("/")
        upstream = plex_fetch_path(path)
        url = f"{base}/{upstream.lstrip('/')}"
        rewrite_base = upstream
        used_cached_master = False
    if not used_cached_master and stream_media and not is_playlist_path(path):
        chunks, upstream_ct, status = open_plex_stream(
            url,
            headers=plex_identity_headers(session.token),
            timeout=30,
        )
        return {
            "stream": chunks,
            "media_type": content_type_for_path(path, upstream_ct),
            "status": status,
            "path": path,
        }
    if not used_cached_master:
        if path in {"index.m3u8", "master.m3u8"}:
            fetch_timeout = start_timeout_seconds(session)
        elif str(path).endswith(".m3u8"):
            fetch_timeout = PLEX_PLAYLIST_TIMEOUT
        else:
            fetch_timeout = 30
        body, upstream_ct, status, final_url = fetch(
            url,
            headers=plex_identity_headers(session.token),
            timeout=fetch_timeout,
        )
    media_type = content_type_for_path(path, upstream_ct)
    if is_playlist_path(path):
        final_path = urlparse(str(final_url or "")).path.lstrip("/")
        if final_path and UNIVERSAL_HLS_DIR in final_path:
            rewrite_base = final_path
        text = body.decode("utf-8", errors="replace")
        rewritten = rewrite_plex_hls_playlist(
            text,
            session_id=session.session_id,
            plex_base=session.plex_base,
            playlist_path=rewrite_base,
            variant_bandwidth=variant_bandwidth,
            variant_average=variant_average,
            media_token=media_token,
        )
        return {
            "body": rewritten.encode("utf-8"),
            "media_type": "application/vnd.apple.mpegurl",
            "status": status,
            "path": path,
        }
    return {
        "body": body,
        "media_type": media_type,
        "status": status,
        "path": path,
    }


def iter_chunked(data: bytes, size: int = 64 * 1024):
    view = memoryview(data)
    for start in range(0, len(view), size):
        yield bytes(view[start : start + size])
