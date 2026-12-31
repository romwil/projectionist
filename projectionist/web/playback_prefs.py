"""Per-member playback defaults (Settings -> Playback).

Stored in ``users.playback_prefs_json`` as a sparse JSON object of overrides so
defaults (notably ``autoplay_next=False`` for Youth accounts and ``True`` for
adults) stay live until a member explicitly changes a setting.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Literal, Mapping, Optional

from pydantic import BaseModel, Field

SUBTITLE_POSITIONS = ("bottom", "top")
SUBTITLE_SIZES = ("small", "medium", "large")
SUBTITLE_COLORS = ("white", "yellow", "cyan", "green")
SUBTITLE_BACKGROUNDS = ("box", "solid", "outline")
QUALITY_OPTIONS = ("auto", "original", "2160p", "1080p", "720p", "480p")
AUTOPLAY_COUNTDOWN_OPTIONS = (5, 8, 15)

SUBTITLE_LANGUAGE_RE = re.compile(r"^(auto|[a-z]{2,3})$")
AUDIO_LANGUAGE_RE = re.compile(r"^(original|[a-z]{2,3})$")

STILL_WATCHING_MIN = 0
STILL_WATCHING_MAX = 10
DEFAULT_STILL_WATCHING_AFTER = 3
DEFAULT_AUTOPLAY_COUNTDOWN_S = 8

SubtitlePosition = Literal["bottom", "top"]
SubtitleSize = Literal["small", "medium", "large"]
SubtitleColor = Literal["white", "yellow", "cyan", "green"]
SubtitleBackground = Literal["box", "solid", "outline"]
DefaultQuality = Literal["auto", "original", "2160p", "1080p", "720p", "480p"]
AutoplayCountdownSeconds = Literal[5, 8, 15]


class PlaybackPrefsPayload(BaseModel):
    """Partial patch for a member's playback defaults via ``PATCH /api/auth/me``."""

    subtitles_default: Optional[bool] = None
    subtitle_language: Optional[str] = Field(default=None, pattern=r"^(auto|[a-z]{2,3})$")
    subtitle_position: Optional[SubtitlePosition] = None
    subtitle_size: Optional[SubtitleSize] = None
    subtitle_color: Optional[SubtitleColor] = None
    subtitle_background: Optional[SubtitleBackground] = None
    audio_language: Optional[str] = Field(default=None, pattern=r"^(original|[a-z]{2,3})$")
    autoplay_next: Optional[bool] = None
    autoplay_countdown_s: Optional[AutoplayCountdownSeconds] = None
    still_watching_after: Optional[int] = Field(
        default=None,
        ge=STILL_WATCHING_MIN,
        le=STILL_WATCHING_MAX,
    )
    default_quality: Optional[DefaultQuality] = None


def default_playback_prefs(*, is_youth: bool = False) -> Dict[str, Any]:
    """Full playback preferences object with role-appropriate defaults."""
    return {
        "subtitles_default": False,
        "subtitle_language": "en",
        "subtitle_position": "bottom",
        "subtitle_size": "medium",
        "subtitle_color": "white",
        "subtitle_background": "box",
        "audio_language": "original",
        "autoplay_next": not bool(is_youth),
        "autoplay_countdown_s": DEFAULT_AUTOPLAY_COUNTDOWN_S,
        "still_watching_after": DEFAULT_STILL_WATCHING_AFTER,
        "default_quality": "auto",
        # Players follow default_quality only when the member chose it.
        "default_quality_set": False,
    }


def _sanitize_overrides(data: Mapping[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if "subtitles_default" in data and isinstance(data["subtitles_default"], bool):
        out["subtitles_default"] = data["subtitles_default"]
    if "subtitle_language" in data and isinstance(data["subtitle_language"], str):
        lang = data["subtitle_language"].strip().lower()
        if SUBTITLE_LANGUAGE_RE.match(lang):
            out["subtitle_language"] = lang
    if "subtitle_position" in data and data["subtitle_position"] in SUBTITLE_POSITIONS:
        out["subtitle_position"] = str(data["subtitle_position"])
    if "subtitle_size" in data and data["subtitle_size"] in SUBTITLE_SIZES:
        out["subtitle_size"] = str(data["subtitle_size"])
    if "subtitle_color" in data and data["subtitle_color"] in SUBTITLE_COLORS:
        out["subtitle_color"] = str(data["subtitle_color"])
    if "subtitle_background" in data and data["subtitle_background"] in SUBTITLE_BACKGROUNDS:
        out["subtitle_background"] = str(data["subtitle_background"])
    if "audio_language" in data and isinstance(data["audio_language"], str):
        alang = data["audio_language"].strip().lower()
        if AUDIO_LANGUAGE_RE.match(alang):
            out["audio_language"] = alang
    if "autoplay_next" in data and isinstance(data["autoplay_next"], bool):
        out["autoplay_next"] = data["autoplay_next"]
    if (
        "autoplay_countdown_s" in data
        and isinstance(data["autoplay_countdown_s"], int)
        and not isinstance(data["autoplay_countdown_s"], bool)
        and data["autoplay_countdown_s"] in AUTOPLAY_COUNTDOWN_OPTIONS
    ):
        out["autoplay_countdown_s"] = int(data["autoplay_countdown_s"])
    if (
        "still_watching_after" in data
        and isinstance(data["still_watching_after"], int)
        and not isinstance(data["still_watching_after"], bool)
        and STILL_WATCHING_MIN <= data["still_watching_after"] <= STILL_WATCHING_MAX
    ):
        out["still_watching_after"] = int(data["still_watching_after"])
    if "default_quality" in data and data["default_quality"] in QUALITY_OPTIONS:
        out["default_quality"] = str(data["default_quality"])
    return out


def parse_stored_playback_prefs(raw: Any) -> Dict[str, Any]:
    """Decode stored JSON/dict overrides, silently ignoring corrupt or unknown keys."""
    if not raw:
        return {}
    data: Any = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(data, Mapping):
        return {}
    return _sanitize_overrides(data)


def resolve_playback_prefs(raw: Any, *, is_youth: bool = False) -> Dict[str, Any]:
    """Return a complete playback prefs dict combining defaults + stored overrides."""
    resolved = default_playback_prefs(is_youth=is_youth)
    stored = parse_stored_playback_prefs(raw)
    resolved.update(stored)
    resolved["default_quality_set"] = "default_quality" in stored
    return resolved


def merge_playback_prefs(existing_raw: Any, patch: Mapping[str, Any]) -> Dict[str, Any]:
    """Merge a validated partial update onto existing sparse overrides."""
    merged = parse_stored_playback_prefs(existing_raw)
    merged.update(_sanitize_overrides(patch))
    return merged


def preferred_audio_languages(db: Any) -> set[str]:
    """The languages members chose in Settings. Titles made ready in advance carry them too."""
    list_users = getattr(db, "list_users", None)
    if not callable(list_users):
        return set()
    chosen = {
        str((user.get("playback") or {}).get("audio_language") or "")
        for user in list_users()
    }
    return chosen - {"", "original"}
