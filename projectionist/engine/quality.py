"""Owner quality ceiling.

The ceiling is a household setting, 1080p unless the owner changes it. The
playability report lists titles above it. There is no earlier replaced or
copy-preferred flag: a ready copy is still what the planner plays when the
source would be transcoded. Marking a title replaced records that choice
here. The planner then treats the title as replaced, and the list drops it.

This module does not start an encode and does not copy the library.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

DEFAULT_QUALITY_CEILING = "1080p"
ORIGINAL_QUALITY = "original"


@dataclass(frozen=True)
class QualityStep:
    """One playback quality step below Original."""

    id: str
    short_label: str
    label: str
    width: int
    height: int
    bitrate_kbps: int
    resolution: str

    def as_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "short_label": self.short_label,
            "height": self.height,
            "bitrate_kbps": self.bitrate_kbps,
            "resolution": self.resolution,
        }


def _step(step_id: str, height_label: str, width: int, height: int, kbps: int) -> QualityStep:
    mbps = f"{kbps / 1000:g}"
    return QualityStep(
        id=step_id,
        short_label=height_label,
        label=f"{height_label} · {mbps} Mbps",
        width=width,
        height=height,
        bitrate_kbps=kbps,
        resolution=f"{width}x{height}",
    )


# Ordered highest to lowest below Original: the same ladder Plex offers, so a
# fast home network can step from a 30+ Mbps remux to 20 or 12 Mbps rather
# than straight to 8. The ids "1080p", "720p" and "480p" are the original
# three steps (saved defaults and old clients use them).
PLAYBACK_QUALITY_STEPS: tuple[QualityStep, ...] = (
    _step("1080p-20", "1080p", 1920, 1080, 20000),
    _step("1080p-12", "1080p", 1920, 1080, 12000),
    _step("1080p-10", "1080p", 1920, 1080, 10000),
    _step("1080p", "1080p", 1920, 1080, 8000),
    _step("720p", "720p", 1280, 720, 4000),
    _step("720p-3", "720p", 1280, 720, 3000),
    _step("720p-2", "720p", 1280, 720, 2000),
    _step("480p", "480p", 854, 480, 1500),
    _step("328p", "328p", 576, 328, 700),
)

_PLAYBACK_STEP_MAP: dict[str, QualityStep] = {step.id: step for step in PLAYBACK_QUALITY_STEPS}
_PLAYBACK_QUALITY_ALIASES: dict[str, str] = {
    "original": ORIGINAL_QUALITY,
    "source": ORIGINAL_QUALITY,
    "1080": "1080p",
    "1080p": "1080p",
    "720": "720p",
    "720p": "720p",
    "480": "480p",
    **{step_id: step_id for step_id in _PLAYBACK_STEP_MAP},
}
_HDR_TAGS = {"hdr", "hdr10", "hlg", "dolby-vision", "dv"}

# Pixel box for each named ceiling. A title is above the ceiling when its
# picture is wider or taller than this box. Matching the box is within it.
QUALITY_CEILINGS: dict[str, tuple[int, int]] = {
    "720p": (1280, 720),
    "1080p": (1920, 1080),
    "2160p": (3840, 2160),
}

_ALIASES = {
    "4k": "2160p",
    "uhd": "2160p",
    "2160": "2160p",
    "1080": "1080p",
    "720": "720p",
}

_REPLACED_NAME = "replaced-titles.json"
LIST_TITLE = "Above your quality target"


def normalize_quality_ceiling(value: Any) -> str:
    """A known ceiling, or the default when the stored value is blank or unknown."""
    text = _alias(value)
    if text in QUALITY_CEILINGS:
        return text
    return DEFAULT_QUALITY_CEILING


def parse_quality_ceiling(value: Any) -> str:
    """The ceiling the owner asked for. Unknown values are refused."""
    text = _alias(value)
    if text not in QUALITY_CEILINGS:
        raise ValueError("Quality ceiling must be 720p, 1080p, or 4K.")
    return text


def exceeds_quality_ceiling(width: int, height: int, ceiling: str) -> bool:
    """True when the picture is wider or taller than the ceiling."""
    name = normalize_quality_ceiling(ceiling)
    max_width, max_height = QUALITY_CEILINGS[name]
    wide = _pixels(width)
    tall = _pixels(height)
    if wide <= 0 and tall <= 0:
        return False
    return tall > max_height or wide > max_width


def resolution_label(width: int, height: int) -> str:
    wide = _pixels(width)
    tall = _pixels(height)
    if wide > 0 and tall > 0:
        return f"{wide}×{tall}"
    if tall > 0:
        return f"{tall}p"
    if wide > 0:
        return f"{wide} wide"
    return ""


def above_quality_target(
    report: Mapping[str, Any],
    *,
    ceiling: str,
    replaced: Sequence[str] = (),
    paths: Optional[Mapping[str, str]] = None,
) -> dict[str, Any]:
    """Titles above the ceiling, and how many.

    A marked-replaced title is not still above the target. File paths come
    from ``paths``; this function does not read the disk.
    """
    name = normalize_quality_ceiling(ceiling)
    skipped = {str(key or "").strip() for key in replaced if str(key or "").strip()}
    known = paths or {}
    rows = _unique_titles(report)
    titles: list[dict[str, Any]] = []
    for key, row in rows.items():
        if key in skipped:
            continue
        wide = _pixels(row.get("width"))
        tall = _pixels(row.get("height"))
        if wide <= 0 and tall <= 0:
            if not (name == "1080p" and row.get("above_1080p")):
                continue
            resolution = "Above 1080p"
        elif not exceeds_quality_ceiling(wide, tall, name):
            continue
        else:
            resolution = resolution_label(wide, tall)
        titles.append(
            {
                "rating_key": key,
                "title": str(row.get("title") or ""),
                "resolution": resolution,
                "codec": str(row.get("video_codec") or ""),
                "file_size": _pixels(row.get("file_size")),
                "path": str(known.get(key) or ""),
            }
        )
    titles.sort(key=lambda item: (str(item.get("title") or "").casefold(), item["rating_key"]))
    return {
        "title": LIST_TITLE,
        "ceiling": name,
        "count": len(titles),
        "titles": titles,
    }


def load_replaced_titles(data_dir: Path) -> list[str]:
    path = _replaced_path(data_dir)
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw = blob.get("rating_keys") if isinstance(blob, dict) else None
    keys: list[str] = []
    for item in raw or []:
        key = str(item or "").strip()
        if key and "/" not in key and key not in {".", ".."} and key not in keys:
            keys.append(key)
    return keys


def mark_title_replaced(data_dir: Path, rating_key: str) -> list[str]:
    """Remember that this title is replaced. Does not transcode or delete the file."""
    key = str(rating_key or "").strip()
    if not key or "/" in key or key in {".", ".."}:
        raise ValueError("rating_key is required")
    folder = Path(data_dir) / "engine"
    folder.mkdir(parents=True, exist_ok=True)
    keys = load_replaced_titles(data_dir)
    if key not in keys:
        keys.append(key)
    _replaced_path(data_dir).write_text(
        json.dumps({"rating_keys": keys}),
        encoding="utf-8",
    )
    return keys


def title_is_replaced(data_dir: Path, rating_key: str) -> bool:
    key = str(rating_key or "").strip()
    return bool(key) and key in load_replaced_titles(data_dir)


def _alias(value: Any) -> str:
    text = str(value or "").strip().lower()
    return _ALIASES.get(text, text)


def _pixels(value: Any) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _unique_titles(report: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    found: dict[str, Mapping[str, Any]] = {}
    for block in report.get("profiles") or []:
        if not isinstance(block, Mapping):
            continue
        for row in block.get("titles") or []:
            if not isinstance(row, Mapping):
                continue
            key = str(row.get("rating_key") or "").strip()
            if key and key not in found:
                found[key] = row
    return found


def _replaced_path(data_dir: Path) -> Path:
    return Path(data_dir) / "engine" / _REPLACED_NAME


def parse_playback_quality(value: Any) -> str:
    """Validate a playback quality id: ``original`` or a step the menu offers."""
    text = str(value or "").strip().lower()
    mapped = _PLAYBACK_QUALITY_ALIASES.get(text)
    if mapped is None:
        raise ValueError("Quality must be original or one of the offered steps.")
    return mapped


def normalize_playback_quality(value: Any) -> str:
    """Normalize a stored/optional playback quality id, defaulting to ``original``."""
    try:
        return parse_playback_quality(value)
    except ValueError:
        return ORIGINAL_QUALITY


def quality_step_by_id(quality_id: str) -> Optional[QualityStep]:
    """Return the capped ``QualityStep`` for an id, or ``None`` for ``original``."""
    key = normalize_playback_quality(quality_id)
    if key == ORIGINAL_QUALITY:
        return None
    return _PLAYBACK_STEP_MAP.get(key)


DEFAULT_CONVERT_QUALITY = "1080p"
HOME_CONVERT_KBPS = 20_000
AWAY_CONVERT_KBPS = 12_000


def convert_quality(source_kbps: int, codec: str, *, at_home: bool, limit_kbps: int = 0) -> str:
    """The step to convert to when Original is asked for but can't be sent.

    20 Mbps on the home network and 12 elsewhere, and never more than the
    original is worth. Newer codecs hold the same picture in about half the bits.
    """
    most = HOME_CONVERT_KBPS if at_home else AWAY_CONVERT_KBPS
    if int(limit_kbps or 0) > 0:
        most = min(most, int(limit_kbps))
    older = str(codec or "").strip().lower() in {"", "h264", "avc", "avc1", "mpeg2video", "mpeg4", "vc1"}
    most = min(most, max(0, int(source_kbps or 0)) * (1 if older else 2))
    for step in PLAYBACK_QUALITY_STEPS:
        if step.height == 1080 and step.bitrate_kbps <= most:
            return step.id
    return DEFAULT_CONVERT_QUALITY


# A same-resolution step counts as "below" the source when the source's
# average bitrate is this many times the step's bitrate (a 33 Mbps 1080p
# remux can step down to 1080p · 8 Mbps; a 9 Mbps 1080p encode cannot).
SAME_RESOLUTION_BITRATE_FACTOR = 1.25


def source_bitrate_kbps_from(*, file_size: int = 0, duration_ms: int = 0, bitrate_bps: int = 0) -> int:
    """Average source bitrate in kbps from a container bitrate or size/duration."""
    if int(bitrate_bps or 0) > 0:
        return int(bitrate_bps) // 1000
    size = int(file_size or 0)
    duration = int(duration_ms or 0)
    if size <= 0 or duration <= 0:
        return 0
    return int(size * 8 / (duration / 1000.0) / 1000)


def is_step_below_source(
    step: QualityStep,
    *,
    source_width: int = 0,
    source_height: int = 0,
    source_bitrate_kbps: int = 0,
) -> bool:
    """True when ``step`` sits below the source: smaller picture, or the same
    picture at a much lower bitrate than a high-bitrate source."""
    wide = _pixels(source_width)
    tall = _pixels(source_height)
    if wide <= 0 and tall <= 0:
        return True
    if wide > 0 and tall > 0:
        smaller = tall > step.height or wide > step.width
        same = tall == step.height or wide == step.width
    elif tall > 0:
        smaller = tall > step.height
        same = tall == step.height
    else:
        smaller = wide > step.width
        same = wide == step.width
    if smaller:
        return True
    kbps = int(source_bitrate_kbps or 0)
    return bool(same and kbps > step.bitrate_kbps * SAME_RESOLUTION_BITRATE_FACTOR)


def effective_quality_step(
    requested: Any,
    *,
    source_width: int = 0,
    source_height: int = 0,
    source_bitrate_kbps: int = 0,
) -> Optional[QualityStep]:
    """Resolve ``requested`` against the source size; returns ``None`` for Original."""
    parsed = parse_playback_quality(requested)
    if parsed == ORIGINAL_QUALITY:
        return None
    step = _PLAYBACK_STEP_MAP.get(parsed)
    if step is None:
        return None
    if not is_step_below_source(
        step,
        source_width=source_width,
        source_height=source_height,
        source_bitrate_kbps=source_bitrate_kbps,
    ):
        return None
    return step


def available_quality_steps(
    *,
    source_width: int = 0,
    source_height: int = 0,
    source_bitrate_kbps: int = 0,
) -> list[dict[str, Any]]:
    """Original followed by every quality step strictly below the source resolution."""
    wide = _pixels(source_width)
    tall = _pixels(source_height)
    original_resolution = f"{wide}x{tall}" if wide > 0 and tall > 0 else ""
    steps: list[dict[str, Any]] = [
        {
            "id": ORIGINAL_QUALITY,
            "label": "Original",
            "short_label": "Original",
            "height": tall if tall > 0 else None,
            # The source's average bitrate, so the menu can say "34.1 Mbps".
            "bitrate_kbps": int(source_bitrate_kbps) if int(source_bitrate_kbps or 0) > 0 else None,
            "resolution": original_resolution,
        }
    ]
    for step in PLAYBACK_QUALITY_STEPS:
        if is_step_below_source(
            step,
            source_width=wide,
            source_height=tall,
            source_bitrate_kbps=source_bitrate_kbps,
        ):
            steps.append(step.as_public())
    return steps


def source_quality_summary(
    *,
    width: int = 0,
    height: int = 0,
    hdr: str = "",
) -> str:
    """Short human-readable source label such as ``4K HDR`` or ``1080p``."""
    wide = _pixels(width)
    tall = _pixels(height)
    tier = ""
    if tall >= 2000 or wide >= 3200:
        tier = "4K"
    elif tall >= 1000 or wide >= 1800:
        tier = "1080p"
    elif tall >= 680 or wide >= 1200:
        tier = "720p"
    elif tall >= 400 or wide >= 640:
        tier = "480p"
    elif tall > 0:
        tier = f"{tall}p"
    is_hdr = str(hdr or "").strip().lower() in _HDR_TAGS
    if tier and is_hdr:
        return f"{tier} HDR"
    if tier:
        return tier
    return "HDR" if is_hdr else ""


def quality_display_summary(
    *,
    current: str,
    source: str = "",
    delivery: str = "",
) -> str:
    """Build the Settings -> Quality summary line, e.g. ``Original · 4K HDR · remux``."""
    step = quality_step_by_id(current)
    clean_delivery = str(delivery or "").strip().lower()
    if step is None:
        parts = ["Original"]
        if source:
            parts.append(source)
        if clean_delivery:
            parts.append(clean_delivery)
        return " · ".join(parts)
    parts = [step.label]
    if clean_delivery:
        parts.append(clean_delivery)
    return " · ".join(parts)


def build_quality_metadata(
    *,
    current: str = ORIGINAL_QUALITY,
    source_width: int = 0,
    source_height: int = 0,
    source_hdr: str = "",
    delivery: str = "remux",
    source_bitrate_kbps: int = 0,
) -> dict[str, Any]:
    """Shared quality payload for both Plex playback and EngineSession responses."""
    normalized = normalize_playback_quality(current)
    step = effective_quality_step(
        normalized,
        source_width=source_width,
        source_height=source_height,
        source_bitrate_kbps=source_bitrate_kbps,
    )
    current_id = step.id if step is not None else ORIGINAL_QUALITY
    source = source_quality_summary(
        width=source_width,
        height=source_height,
        hdr=source_hdr,
    )
    raw_delivery = str(delivery or "").strip().lower()
    if current_id != ORIGINAL_QUALITY:
        delivery_mode = "transcode"
    elif raw_delivery in {"direct", "remux", "transcode"}:
        delivery_mode = raw_delivery
    else:
        delivery_mode = "remux"
    steps = available_quality_steps(
        source_width=source_width,
        source_height=source_height,
        source_bitrate_kbps=source_bitrate_kbps,
    )
    summary = quality_display_summary(
        current=current_id,
        source=source,
        delivery=delivery_mode,
    )
    return {
        "current": current_id,
        "source": source,
        "delivery": delivery_mode,
        "summary": summary,
        "steps": steps,
        # The web client reads these names; keep both until every client moves.
        "available": steps,
        "source_summary": source,
    }
