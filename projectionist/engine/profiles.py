"""Named device profiles. The planner never guesses from a user-agent string.

ENG-003 accepts the same shape in a session body. A name here is the dry-run
shortcut for ``GET /api/playback/plan``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Optional

from projectionist.engine.quality import QualityStep


@dataclass(frozen=True)
class TranscodeProfile:
    """Target H.264/audio ceiling derived from a device profile and a quality step."""

    step_id: str
    max_width: int
    max_height: int
    max_bitrate_kbps: int
    video_codec: str = "h264"
    audio_codec: str = "aac"
    max_channels: int = 0

    def as_public(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "video_codec": self.video_codec,
            "max_width": self.max_width,
            "max_height": self.max_height,
            "max_bitrate_kbps": self.max_bitrate_kbps,
            "audio_codec": self.audio_codec,
            "max_channels": self.max_channels,
        }


@dataclass
class VideoCapability:
    codec: str
    max_level: str = ""
    hdr: list[str] = field(default_factory=list)
    # 0 means the profile does not state a bit depth. 8 or 10 is the browser's answer.
    bit_depth: int = 0


@dataclass
class DeviceProfile:
    id: str
    containers: list[str]
    video: list[VideoCapability]
    audio: list[str]
    captions: list[str] = field(default_factory=lambda: ["webvtt"])
    max_bitrate_kbps: Optional[int] = None
    # 0 means the client did not say. AAC then stays within a named 5.1 layout.
    max_channels: int = 0
    # The client that reported this profile (native sessions). Empty for named profiles.
    client: str = ""

    def as_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "containers": list(self.containers),
            "video": [
                {
                    "codec": item.codec,
                    "max_level": item.max_level,
                    "hdr": list(item.hdr),
                    **({"bit_depth": item.bit_depth} if item.bit_depth else {}),
                }
                for item in self.video
            ],
            "audio": list(self.audio),
            "captions": list(self.captions),
            "max_bitrate_kbps": self.max_bitrate_kbps,
            "max_channels": self.max_channels,
        }


def _video(*rows: tuple[str, str]) -> list[VideoCapability]:
    return [VideoCapability(codec=codec, max_level=level) for codec, level in rows]


APPLE_TV_4K = DeviceProfile(
    id="apple-tv-4k-3",
    containers=["mp4", "hls-fmp4", "hls-ts"],
    video=[
        VideoCapability("hevc", "5.1", ["hdr10", "dolby-vision"]),
        VideoCapability("h264", "5.2"),
    ],
    audio=["aac", "ac3", "eac3", "alac", "flac"],
)

SAFARI = DeviceProfile(
    id="safari",
    containers=["mp4", "hls-fmp4"],
    video=_video(("hevc", "5.1"), ("h264", "5.2")),
    audio=["aac", "ac3", "eac3", "alac", "flac", "mp3"],
)

# Chrome 157.0.8103.79 on this Mac, headless with its own profile, answered
# probably / Media Source / decodingInfo for Main and Main 10 through level 6.2
# (hvc1 and hev1). The named profile uses that level. It does not list HDR.
CHROME = DeviceProfile(
    id="chrome",
    containers=["mp4", "hls-fmp4"],
    video=[
        VideoCapability("hevc", "6.2", bit_depth=10),
        VideoCapability("hevc", "6.2", bit_depth=8),
        VideoCapability("h264", "5.2"),
    ],
    audio=["aac", "mp3", "opus", "flac"],
)

_NAMED = {
    APPLE_TV_4K.id: APPLE_TV_4K,
    SAFARI.id: SAFARI,
    CHROME.id: CHROME,
}


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


KNOWN_CLIENTS = ("web", "appletv", "iphone", "ipad", "mac")
KNOWN_VIDEO_CODECS = frozenset({"h264", "hevc", "av1", "vp9"})
KNOWN_AUDIO_CODECS = frozenset({"aac", "ac3", "eac3", "opus", "mp3", "flac", "alac", "truehd", "dts"})
KNOWN_CONTAINERS = frozenset({"mp4", "hls-fmp4", "hls-ts"})
KNOWN_HDR = frozenset({"hdr10", "hlg", "dolby-vision"})
KNOWN_CAPTIONS = frozenset({"webvtt", "srt", "cea608"})
# The highest level each codec defines. A reported level above it is clamped.
_MAX_LEVEL = {"h264": 6.2, "hevc": 6.2, "av1": 7.3, "vp9": 6.2}


class ProfileError(ValueError):
    """A client profile that names something the server does not know."""


def _clamp_level(codec: str, raw: str) -> str:
    try:
        value = float(str(raw).strip())
    except ValueError:
        if str(raw).strip():
            raise ProfileError(f"Unknown level {raw!r} for {codec}") from None
        return ""
    ceiling = _MAX_LEVEL.get(codec, value)
    if value <= 0:
        raise ProfileError(f"Unknown level {raw!r} for {codec}")
    text = f"{min(value, ceiling):g}"
    # Keep the ".0": an AV1 level without a dot means ffprobe's index, not a level.
    return text if "." in text else f"{text}.0"


def _validate(profile: DeviceProfile, client: str) -> DeviceProfile:
    if client not in KNOWN_CLIENTS:
        raise ProfileError(f"Unknown client {client!r}")
    if not profile.video:
        raise ProfileError("The profile lists no video codecs")
    for name in profile.containers:
        if name not in KNOWN_CONTAINERS:
            raise ProfileError(f"Unknown container {name!r}")
    for item in profile.video:
        item.codec = item.codec.strip().lower()
        if item.codec not in KNOWN_VIDEO_CODECS:
            raise ProfileError(f"Unknown video codec {item.codec!r}")
        item.max_level = _clamp_level(item.codec, item.max_level)
        item.hdr = [str(name).strip().lower() for name in item.hdr]
        for name in item.hdr:
            if name not in KNOWN_HDR:
                raise ProfileError(f"Unknown HDR format {name!r}")
        if item.bit_depth not in (0, 8, 10, 12):
            raise ProfileError(f"Unknown bit depth {item.bit_depth}")
    profile.audio = [str(name).strip().lower() for name in profile.audio]
    for name in profile.audio:
        if name not in KNOWN_AUDIO_CODECS:
            raise ProfileError(f"Unknown audio codec {name!r}")
    for name in profile.captions:
        if name not in KNOWN_CAPTIONS:
            raise ProfileError(f"Unknown caption format {name!r}")
    if profile.max_channels < 0 or profile.max_channels > 16:
        raise ProfileError(f"Unknown channel count {profile.max_channels}")
    profile.client = client
    return profile


def profile_from_mapping(raw: Mapping[str, Any], *, client: Optional[str] = None) -> DeviceProfile:
    """The object a client sends. Same fields as a named profile, including bit depth.

    With ``client`` (native sessions), every name must be one the server knows,
    levels are clamped to the codec's highest level, and the client is recorded.
    A ``ProfileError`` names the first unknown value. Without it, as before.
    """
    if client is not None and not isinstance(raw, Mapping):
        raise ProfileError("The profile must be an object")
    video: list[VideoCapability] = []
    for item in raw.get("video") or []:
        if not isinstance(item, dict):
            continue
        video.append(
            VideoCapability(
                codec=str(item.get("codec") or ""),
                max_level=str(item.get("max_level") or ""),
                hdr=[str(name) for name in (item.get("hdr") or [])],
                bit_depth=_int(item.get("bit_depth")),
            )
        )
    captions = raw.get("captions")
    bitrate = raw.get("max_bitrate_kbps")
    profile = DeviceProfile(
        id=str(raw.get("id") or "custom"),
        containers=[str(name) for name in (raw.get("containers") or [])],
        video=video,
        audio=[str(name) for name in (raw.get("audio") or [])],
        captions=[str(name) for name in (captions if isinstance(captions, list) else ["webvtt"])],
        max_bitrate_kbps=_int(bitrate) if bitrate not in (None, "") else None,
        max_channels=_int(raw.get("max_channels")),
    )
    return _validate(profile, client) if client is not None else profile


def named_profile(name: str) -> Optional[DeviceProfile]:
    return _NAMED.get(str(name or "").strip().lower())


def known_profile_ids() -> list[str]:
    return list(_NAMED)


_TRANSCODE_AUDIO_ORDER = ("aac", "ac3", "eac3", "opus", "mp3")


def transcode_profile_for_quality(
    profile: Optional[DeviceProfile],
    step: QualityStep,
) -> TranscodeProfile:
    """Derive a quality-capped transcode profile for ``profile`` and ``step``."""
    audio_codec = "aac"
    max_channels = 0
    if profile is not None:
        supported = [str(c or "").strip().lower() for c in profile.audio]
        for candidate in _TRANSCODE_AUDIO_ORDER:
            if candidate in supported:
                audio_codec = candidate
                break
        max_channels = int(profile.max_channels or 0)
    return TranscodeProfile(
        step_id=step.id,
        max_width=step.width,
        max_height=step.height,
        max_bitrate_kbps=step.bitrate_kbps,
        video_codec="h264",
        audio_codec=audio_codec,
        max_channels=max_channels,
    )


def profile_with_quality(
    profile: DeviceProfile,
    step: Optional[QualityStep],
) -> DeviceProfile:
    """Return a profile copy capped to ``step``'s bitrate when ``step`` is set."""
    if step is None:
        return profile
    return replace(profile, max_bitrate_kbps=step.bitrate_kbps)
