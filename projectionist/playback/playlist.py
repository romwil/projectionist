"""The session's stable HLS playlists.

One master URL for the whole session. Its variant points at the current
epoch's media playlist, which lists every run of that epoch in order. Each
run is fMP4 with timestamps from zero (Task 7 spike: ``rewrap``), so a swap is
an ``EXT-X-DISCONTINUITY`` followed by that run's own ``EXT-X-MAP``. hls.js
and AVFoundation both cross that seam without a reload or an error.

Tags follow Apple's HLS authoring rules: ``EXT-X-INDEPENDENT-SEGMENTS``;
per variant ``CODECS`` from the stream's real profile and level (HEVC tagged
``hvc1``), ``RESOLUTION``, ``FRAME-RATE``, ``VIDEO-RANGE``, ``BANDWIDTH`` (peak
+ 10%) and ``AVERAGE-BANDWIDTH``; audio and WebVTT subtitle renditions with
``LANGUAGE``, ``NAME``, ``DEFAULT``, ``AUTOSELECT``, ``FORCED`` and, for SDH,
``CHARACTERISTICS``.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

from projectionist.playback.session import PlaybackSession, Run, read_run_playlist

STITCH_MODE = "rewrap"  # Task 7: every backend serves zero-based fMP4; swaps are discontinuities.
SDH_CHARACTERISTICS = (
    "public.accessibility.transcribes-spoken-dialog,public.accessibility.describes-music-and-sound"
)
_EXTINF = re.compile(r"^#EXTINF:([0-9.]+)")
_MAP = re.compile(r'^#EXT-X-MAP:URI="([^"]+)"')
_NAME_SAFE = re.compile(r"^[A-Za-z0-9_.-]+$")

# Codec families as playlist CODECS strings. H.264 and HEVC are computed from profile and level.
_AUDIO_CODECS = {
    "aac": "mp4a.40.2",
    "ac3": "ac-3",
    "eac3": "ec-3",
    "mp3": "mp4a.40.34",
    "alac": "alac",
    "flac": "fLaC",
    "opus": "Opus",
}
_H264_PROFILES = {
    "baseline": "42E0",
    "constrained baseline": "42E0",
    "main": "4D40",
    "high": "6400",
    "high 10": "6E00",
    "high 4:2:2": "7A00",
}


def _attr(value: Any) -> str:
    return str(value or "").replace("\\", "").replace('"', "").replace("\n", " ").replace(",", " ").strip()


def _level(codec: str, raw: Any) -> Optional[float]:
    from projectionist.engine.planner import level_number

    return level_number(codec, str(raw or ""))


def video_codec_string(codec: str, profile: str = "", level: Any = "", bit_depth: int = 8) -> str:
    """``avc1.PPCCLL``, ``hvc1.P.C.LNN.B0`` or ``av01.P.LLT.DD`` from the stream's real profile and level."""
    name = str(codec or "").strip().lower()
    if name in {"h264", "avc", "avc1"}:
        key = str(profile or "high").strip().lower()
        prefix = _H264_PROFILES.get(key, "6400")
        value = _level("h264", level) or 4.0
        return f"avc1.{prefix}{int(round(value * 10)):02X}"
    if name in {"hevc", "h265", "hvc1", "hev1"}:
        main10 = int(bit_depth or 8) >= 10 or "10" in str(profile or "")
        value = _level("hevc", level) or 4.0
        lnn = int(round(value * 30))
        return f"hvc1.2.4.L{lnn}.B0" if main10 else f"hvc1.1.6.L{lnn}.90"
    if name in {"av1", "av01"}:
        number = {"high": 1, "professional": 2}.get(str(profile or "").strip().lower(), 0)
        # ffprobe reports seq_level_idx itself (0 is level 2.0); 8 is level 4.0.
        raw = str(level if level is not None else "").strip()
        index = int(raw) if raw.isdigit() and int(raw) <= 31 else 8
        depth = int(bit_depth or 8)
        return f"av01.{number}.{index:02d}M.{depth if depth in {8, 10, 12} else 8:02d}"
    return ""


def audio_codec_string(codec: str) -> str:
    aliases = {"ac-3": "ac3", "e-ac-3": "eac3", "ec-3": "eac3"}
    name = str(codec or "").strip().lower()
    return _AUDIO_CODECS.get(aliases.get(name, name), "")


def video_range(hdr: str) -> str:
    value = str(hdr or "").strip().lower()
    if value in {"hdr10", "hdr", "pq", "dolby-vision", "dv"}:
        return "PQ"
    if value == "hlg":
        return "HLG"
    return "SDR"


@dataclass
class AudioRendition:
    id: str
    name: str
    language: str = ""
    channels: int = 2
    codec: str = "aac"
    default: bool = False
    uri: str = ""  # empty: the audio is muxed into the variant


@dataclass
class SubtitleRendition:
    id: str
    name: str
    language: str = ""
    default: bool = False
    forced: bool = False
    sdh: bool = False


@dataclass
class Renditions:
    video_codec: str  # CODECS token, e.g. avc1.640028
    width: int = 0
    height: int = 0
    frame_rate: float = 0.0
    range: str = "SDR"
    peak_bps: int = 0
    average_bps: int = 0
    audio: list[AudioRendition] = field(default_factory=list)
    subtitles: list[SubtitleRendition] = field(default_factory=list)


def compose_master(session: PlaybackSession, renditions: Renditions) -> str:
    epoch = f"e{session.epoch}"
    lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    used: set[str] = set()
    audio_group = bool(renditions.audio)
    for track in renditions.audio:
        default = "YES" if track.default else "NO"
        attrs = [
            "TYPE=AUDIO",
            'GROUP-ID="aud"',
            f'NAME="{_unique(track.name or "Audio", used)}"',
            f"DEFAULT={default}",
            f"AUTOSELECT={default}",
        ]
        if track.language:
            attrs.append(f'LANGUAGE="{_attr(track.language)}"')
        if int(track.channels or 0) > 0:
            attrs.append(f'CHANNELS="{int(track.channels)}"')
        if track.uri:
            attrs.append(f'URI="{epoch}/{_attr(track.uri)}"')
        lines.append("#EXT-X-MEDIA:" + ",".join(attrs))
    used = set()
    for sub in renditions.subtitles:
        if not _NAME_SAFE.fullmatch(sub.id):
            continue
        default = "YES" if sub.default else "NO"
        attrs = [
            "TYPE=SUBTITLES",
            'GROUP-ID="subs"',
            f'NAME="{_unique(sub.name or "Captions", used)}"',
            f"DEFAULT={default}",
            f"AUTOSELECT={'YES' if sub.default or sub.forced else 'NO'}",
            f"FORCED={'YES' if sub.forced else 'NO'}",
        ]
        if sub.language:
            attrs.append(f'LANGUAGE="{_attr(sub.language)}"')
        if sub.sdh:
            attrs.append(f'CHARACTERISTICS="{SDH_CHARACTERISTICS}"')
        attrs.append(f'URI="{epoch}/subs/{sub.id}.m3u8"')
        lines.append("#EXT-X-MEDIA:" + ",".join(attrs))
    peak = max(1, int(renditions.peak_bps or renditions.average_bps or 5_000_000))
    average = max(1, int(renditions.average_bps or peak))
    codecs = [renditions.video_codec] if renditions.video_codec else []
    muxed = next((a for a in renditions.audio if not a.uri and a.default), None) or (
        renditions.audio[0] if renditions.audio else None
    )
    # CODECS names every codec or is left out: audio alone reads as an audio-only stream.
    if codecs and muxed is not None and audio_codec_string(muxed.codec):
        codecs.append(audio_codec_string(muxed.codec))
    extras = [f"BANDWIDTH={peak}", f"AVERAGE-BANDWIDTH={min(average, peak)}"]
    if codecs:
        extras.append(f'CODECS="{",".join(codecs)}"')
    if renditions.width and renditions.height:
        extras.append(f"RESOLUTION={int(renditions.width)}x{int(renditions.height)}")
    if renditions.frame_rate and renditions.frame_rate > 0:
        extras.append(f"FRAME-RATE={renditions.frame_rate:.3f}")
    extras.append(f"VIDEO-RANGE={renditions.range or 'SDR'}")
    if audio_group:
        extras.append('AUDIO="aud"')
    if renditions.subtitles:
        extras.append('SUBTITLES="subs"')
    lines.append("#EXT-X-STREAM-INF:" + ",".join(extras))
    lines.append(f"{epoch}/media.m3u8")
    return "\n".join(lines) + "\n"


def _unique(name: str, used: set[str]) -> str:
    base = _attr(name) or "Track"
    candidate, number = base, 2
    while candidate in used:
        candidate = f"{base} {number}"
        number += 1
    used.add(candidate)
    return candidate


@dataclass
class _Segment:
    duration: float
    uri: str


def run_segments(run: Run, text: Optional[str] = None) -> tuple[Optional[str], list[_Segment], bool]:
    """The run's init name, its segments (frozen at a swap) and whether ffmpeg finished it."""
    body = read_run_playlist(run) if text is None else text
    if not body:
        return None, [], False
    init: Optional[str] = None
    segments: list[_Segment] = []
    pending: Optional[float] = None
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        found = _MAP.match(line)
        if found:
            init = found.group(1)
            continue
        found = _EXTINF.match(line)
        if found:
            pending = float(found.group(1))
            continue
        if line.startswith("#"):
            continue
        if pending is not None and _NAME_SAFE.fullmatch(line):
            segments.append(_Segment(pending, line))
        pending = None
    frozen = run.frozen_segments
    if frozen is not None:
        segments = segments[: int(frozen)]
    finished = "#EXT-X-ENDLIST" in body and frozen is None
    return init, segments, finished


def compose_media(session: PlaybackSession) -> Optional[str]:
    """Every run of the current epoch, in order, with a discontinuity at each swap.

    ``None`` while not one segment is ready (the route waits, then answers 503).

    ``EXT-X-START`` says where to begin: the asked position, which is a little after
    the first segment when a resume starts on an earlier keyframe. Without it Apple's
    player joins a growing playlist near its end, minutes into the film.
    """
    runs = session.epoch_runs()
    blocks: list[list[str]] = []
    longest = 1.0
    finished = False
    lead_ms = 0
    for position, run in enumerate(runs):
        init, segments, done = run_segments(run)
        if not segments:
            continue
        block: list[str] = []
        if blocks:
            block.append("#EXT-X-DISCONTINUITY")
        elif session.target_ms is not None:
            lead_ms = max(0, int(session.target_ms) - int(run.start_ms))
        if init and _NAME_SAFE.fullmatch(init):
            block.append(f'#EXT-X-MAP:URI="r{run.index}/{init}"')
        for segment in segments:
            longest = max(longest, segment.duration)
            block.append(f"#EXTINF:{segment.duration:.6f},")
            block.append(f"r{run.index}/{segment.uri}")
        blocks.append(block)
        finished = done and position == len(runs) - 1
    if not blocks:
        return None
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        f"#EXT-X-TARGETDURATION:{int(math.ceil(longest))}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-DISCONTINUITY-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
        f"#EXT-X-START:TIME-OFFSET={lead_ms / 1000:.3f},PRECISE=YES",
        "#EXT-X-INDEPENDENT-SEGMENTS",
    ]
    for block in blocks:
        lines.extend(block)
    if finished:
        lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def find_run(session: PlaybackSession, name: str) -> Optional[Run]:
    """``r12`` → run 12 of this session (any epoch, so a late fetch still works)."""
    match = re.fullmatch(r"r(\d+)", str(name or ""))
    if not match:
        return None
    index = int(match.group(1))
    return next((run for run in session.runs if run.index == index), None)


def renditions_for(
    probe: Any,
    *,
    plan: str,
    quality_step: Any = None,
    audio_stream: Any = None,
    audio_codec: str = "",
    captions: Sequence[Any] = (),
    measured_peak_bps: int = 0,
) -> Renditions:
    """Describe what the current run delivers, from the probe and the plan."""
    streams = list(getattr(probe, "streams", []) or [])
    video = next((s for s in streams if s.codec_type == "video"), None)
    audios = [s for s in streams if s.codec_type == "audio"]
    chosen = audio_stream or (audios[0] if audios else None)
    average = int(getattr(probe, "bitrate", 0) or 0)
    if plan == "transcode" or quality_step is not None:
        step = quality_step
        width = min(int(getattr(video, "width", 0) or 0) or 1920, int(getattr(step, "width", 1920) or 1920))
        height = min(int(getattr(video, "height", 0) or 0) or 1080, int(getattr(step, "height", 1080) or 1080))
        average = int(getattr(step, "bitrate_kbps", 8000) or 8000) * 1000
        codec = "avc1.640028"
        rng = "SDR"
    else:
        width = int(getattr(video, "width", 0) or 0)
        height = int(getattr(video, "height", 0) or 0)
        codec = video_codec_string(
            getattr(video, "codec", ""),
            getattr(video, "profile", ""),
            getattr(video, "level", ""),
            int(getattr(video, "bit_depth", 8) or 8),
        )
        rng = video_range(getattr(video, "hdr", ""))
    peak = int(measured_peak_bps * 1.1) if measured_peak_bps else int(average * 1.25)
    out_audio = audio_codec or (str(getattr(chosen, "codec", "") or "aac") if plan in {"direct", "remux", "try"} else "aac")
    audio: list[AudioRendition] = []
    if chosen is not None:
        audio.append(
            AudioRendition(
                id=str(getattr(chosen, "index", "")),
                name=str(getattr(chosen, "title", "") or getattr(chosen, "language", "") or "Audio"),
                language=str(getattr(chosen, "language", "") or ""),
                channels=int(getattr(chosen, "channels", 0) or 2) if out_audio != "aac" or plan in {"direct", "remux", "try"} else min(2, int(getattr(chosen, "channels", 0) or 2)),
                codec=out_audio,
                default=True,
            )
        )
    subtitles = []
    for track in captions:
        name = str(getattr(track, "name", "") or "")
        lowered = name.lower()
        subtitles.append(
            SubtitleRendition(
                id=str(getattr(track, "track_id", "")),
                name=name,
                language=str(getattr(track, "language", "") or ""),
                default=bool(getattr(track, "default", False)),
                forced="forced" in lowered,
                sdh="sdh" in lowered or lowered.endswith(" cc") or "(cc)" in lowered,
            )
        )
    return Renditions(
        video_codec=codec,
        width=width,
        height=height,
        frame_rate=float(getattr(video, "frame_rate", 0.0) or 0.0),
        range=rng,
        peak_bps=max(peak, average),
        average_bps=average,
        audio=audio,
        subtitles=subtitles,
    )


def measured_peak_bps(run: Run) -> int:
    """Highest segment bitrate the run has produced so far (0 before any segment)."""
    if run.kind == "copy":
        from projectionist.playback.backends.prepared import prepared_peak_bps

        known = prepared_peak_bps(run.path())
        if known:
            return known  # its segments aren't files: looking for each is slow on a network share
    _init, segments, _done = run_segments(run)
    peak = 0
    for segment in segments:
        path = run.path() / segment.uri
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if segment.duration > 0:
            peak = max(peak, int(size * 8 / segment.duration))
    return peak


def write_epoch_captions(session: PlaybackSession, captions: Sequence[Any], root: Path) -> list[str]:
    """WebVTT renditions for this epoch, aligned to its first run's real start.

    They are written once per epoch from the title's own caption text, so they
    are the same on every backend (Plex runs included). One file for all of them:
    a film has hundreds of pieces, and a network share takes milliseconds for each.
    """
    from projectionist.engine.remux import caption_files

    lines, files = caption_files(
        list(captions), duration_ms=int(session.duration_ms or 0), offset_s=session.epoch_origin_ms() / 1000.0
    )
    bundle = _epoch_captions_path(root, session.epoch)
    bundle.parent.mkdir(parents=True, exist_ok=True)
    temporary = bundle.with_name(f"{bundle.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(files), encoding="utf-8")
    temporary.replace(bundle)
    return lines


def epoch_caption(root: Path, epoch: int, name: str) -> Optional[str]:
    """One playlist or piece ``write_epoch_captions`` wrote, else None."""
    try:
        files = json.loads(_epoch_captions_path(root, epoch).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    text = files.get(name) if isinstance(files, dict) else None
    return text if isinstance(text, str) else None


def _epoch_captions_path(root: Path, epoch: int) -> Path:
    return Path(root) / f"e{int(epoch)}.json"
