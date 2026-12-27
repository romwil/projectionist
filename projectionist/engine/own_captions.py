"""The film's own text subtitles come before a downloaded copy.

Plex lists a text track that is inside the file and then answers 501 for it, so
the subtitle task used to download a copy of what the film already had. The
household file (``DATA_DIR/subtitles/{rating_key}/{language}.srt``) is now filled
from the film when caption prep reads it. A download is kept when a person
picked it, when the film has nothing usable, or when the film's track is only
the translated signs.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Optional, Sequence

from projectionist.library.subtitle_cache import cache_path, read_cached, read_cached_meta, write_cached

# Tracks that are text in the right language and still not the dialogue.
_PARTIAL_RE = re.compile(r"\b(forced|foreign|signs?|songs?|commentary|lyrics|karaoke)\b", re.I)
_SDH_RE = re.compile(r"\b(sdh|cc|hearing)\b", re.I)
_TIMING_RE = re.compile(r"^\s*((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)")

# A full track has several lines a minute. Below this it is signs, or a cut-off read.
MIN_CUES_PER_MINUTE = 1.0
# Against a download of the same film, less than this share is not the whole dialogue.
MIN_SHARE_OF_DOWNLOAD = 0.5

# "Find more subtitles" let people pick a file from this day (2026-12-25 UTC). At first a
# pick was saved like any download, so an unmarked file from then on may be someone's.
PICKING_BEGAN = 1_798_156_800


def stream_rank(stream: Any) -> int:
    """0 is plain dialogue, 1 is captions for the hard of hearing, 2 is a partial track."""
    title = str(getattr(stream, "title", "") or "")
    if getattr(stream, "forced", False) or _PARTIAL_RE.search(title):
        return 2
    return 1 if _SDH_RE.search(title) else 0


def own_stream(asset: Any, languages: Sequence[str]) -> Optional[Any]:
    """The film's dialogue track in the first of ``languages`` it has, or None."""
    from projectionist.engine.caption_prep import caption_language, text_streams

    streams = [stream for stream in text_streams(asset) if stream_rank(stream) < 2]
    for wanted in languages:
        found = [s for s in streams if caption_language(str(getattr(s, "language", "") or "")) == wanted]
        if found:
            return min(found, key=stream_rank)
    return None


def has_own_text(asset: Any, languages: Sequence[str], *, data_dir: Path) -> bool:
    """True when nothing needs downloading. A track already read and found wanting does not count."""
    from projectionist.engine.caption_prep import _fingerprint_matches, _read_manifest, caption_language

    if not asset.readable or not asset.local_path:
        return False
    stream = own_stream(asset, languages)
    if stream is None:
        return False
    manifest = _read_manifest(data_dir, asset.rating_key) or {}
    unusable = manifest.get("own_unusable") or []
    return caption_language(stream.language) not in unusable or not _fingerprint_matches(asset, manifest)


def replaceable(rating_key: Any, language: str, *, data_dir: Path) -> bool:
    """True when the household file was downloaded by the server, not picked by a person."""
    if read_cached(rating_key, [language], data_dir=data_dir) is None:
        return False
    meta = read_cached_meta(rating_key, language, data_dir=data_dir)
    # Files saved before the source was recorded all came from the same job.
    if meta.get("chosen") or str(meta.get("source") or "opensubtitles") != "opensubtitles":
        return False
    # A pick always had its source recorded.
    if "chosen" in meta or not meta:
        return True
    path = cache_path(rating_key, language, data_dir=data_dir)
    try:
        return path is not None and path.stat().st_mtime < PICKING_BEGAN
    except OSError:
        return False


def save_own(asset: Any, language: str, webvtt: str, *, data_dir: Path) -> bool:
    """Make the film's own track the household file. False when it isn't the whole dialogue."""
    srt, count = _as_srt(webvtt)
    minutes = float(getattr(asset.probe, "duration_s", 0) or 0) / 60.0
    if not count or count < minutes * MIN_CUES_PER_MINUTE:
        return False
    hit = read_cached(asset.rating_key, [language], data_dir=data_dir)
    if hit is not None:
        if not replaceable(asset.rating_key, language, data_dir=data_dir):
            return True
        if count < _cue_count(hit[1].read_text(encoding="utf-8", errors="replace")) * MIN_SHARE_OF_DOWNLOAD:
            return False

    def picked_meanwhile() -> bool:
        there = read_cached(asset.rating_key, [language], data_dir=data_dir) is not None
        return there and not replaceable(asset.rating_key, language, data_dir=data_dir)

    saved = write_cached(
        asset.rating_key, language, srt, data_dir=data_dir, source="embedded", unless=picked_meanwhile
    )
    return saved is not None or picked_meanwhile()


def _cue_count(text: str) -> int:
    return sum(1 for line in text.splitlines() if _TIMING_RE.match(line))


def _srt_time(value: str) -> str:
    clock, _, fraction = value.replace(",", ".").partition(".")
    parts = [int(part) for part in clock.split(":")]
    hours, minutes, seconds = ([0] * (3 - len(parts))) + parts
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{fraction[:3].ljust(3, '0')}"


def _as_srt(webvtt: str) -> tuple[str, int]:
    blocks: list[str] = []
    for raw in re.split(r"\n{2,}", webvtt.replace("\r\n", "\n").replace("\r", "\n")):
        lines = raw.strip("\n").split("\n")
        at = next((i for i, line in enumerate(lines[:2]) if _TIMING_RE.match(line)), None)
        if at is None:
            continue
        timing = _TIMING_RE.match(lines[at])
        body = html.unescape("\n".join(lines[at + 1 :])).strip()
        if timing is None or not body:
            continue
        blocks.append(f"{len(blocks) + 1}\n{_srt_time(timing[1])} --> {_srt_time(timing[2])}\n{body}\n")
    return "\n".join(blocks), len(blocks)
