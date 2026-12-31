"""Copy a readable file into VOD fMP4 HLS. No re-encode.

The master playlist is ours, so BANDWIDTH follows the file instead of a
guessed ladder. ffmpeg writes the media playlist and segments beside it.
WebVTT captions, when the session has them, are a SUBTITLES group: one
file and a one-segment VOD playlist per rendition.
"""

from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from projectionist.engine.captions import CaptionRendition
from projectionist.engine.probe import ProbeResult
from projectionist.library.playback import variant_bandwidth_bps

_TRACK_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

Runner = Callable[..., object]

SEGMENT_SECONDS = 6

_CODECS = {
    "h264": "avc1.640028",
    "hevc": "hvc1.1.6.L120.90",
    "aac": "mp4a.40.2",
    "ac3": "ac-3",
    "eac3": "ec-3",
    "mp3": "mp4a.40.34",
    "alac": "alac",
    "flac": "fLaC",
}


def bandwidth_bps(probe: Optional[ProbeResult], *, file_size: int = 0, duration_ms: int = 0) -> int:
    if probe is not None and int(probe.bitrate or 0) > 0:
        return max(1, int(round(probe.bitrate * 1.25)))
    guessed = variant_bandwidth_bps(file_size or (probe.size if probe else 0), duration_ms)
    if guessed:
        return guessed
    return 5_000_000


def _codec_token(name: str) -> str:
    text = str(name or "").strip().lower()
    aliases = {
        "ac-3": "ac3",
        "e-ac-3": "eac3",
        "ec-3": "eac3",
        "avc": "h264",
        "h265": "hevc",
    }
    return _CODECS.get(aliases.get(text, text), "")


def _codecs(
    probe: Optional[ProbeResult],
    *,
    video_codec: str = "",
    audio_codec: str = "",
) -> str:
    """Playlist codec string. ``audio_codec`` is the stream the player will decode.

    A remux advertises the file's audio. An audio-only transcode advertises the
    encoded audio, so the player does not try to decode E-AC-3 or DTS.
    """
    names: list[str] = []
    if video_codec:
        token = _codec_token(video_codec)
        if token:
            names.append(token)
    else:
        video = next(
            (item for item in (probe.streams if probe else []) if item.codec_type == "video"), None
        )
        if video is not None:
            token = _codec_token(video.codec)
            if token:
                names.append(token)
    if audio_codec:
        token = _codec_token(audio_codec)
        if token:
            names.append(token)
    else:
        audio = next(
            (item for item in (probe.streams if probe else []) if item.codec_type == "audio"), None
        )
        if audio is not None:
            token = _codec_token(audio.codec)
            if token:
                names.append(token)
    return ",".join(names)


def _attr(value: str) -> str:
    return str(value or "").replace("\\", "").replace('"', "").replace("\n", " ").replace(",", " ")


def _unique_name(name: str, used: set[str]) -> str:
    base = _attr(name) or "Captions"
    candidate = base
    number = 2
    while candidate in used:
        candidate = f"{base} {number}"
        number += 1
    used.add(candidate)
    return candidate


def _with_timestamp_map(body: str) -> str:
    """Cue times are media times. hls.js drops an fMP4 WebVTT that has no map.

    LOCAL 0 equals MPEG-TS 0, which is the start of this remux. A file that
    already names a map is left alone.
    """
    text = str(body or "")
    if "X-TIMESTAMP-MAP" in text or "-->" not in text:
        return text
    stamp = "X-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:0"
    lines = text.splitlines()
    if lines and lines[0].lstrip("\ufeff").strip().upper().startswith("WEBVTT"):
        lines.insert(1, stamp)
        mapped = "\n".join(lines)
    else:
        mapped = f"WEBVTT\n{stamp}\n\n{text}"
    return mapped if mapped.endswith("\n") else mapped + "\n"


def _media_line(track: CaptionRendition, *, name: str) -> str:
    default = "YES" if track.default else "NO"
    attrs = [
        "TYPE=SUBTITLES",
        'GROUP-ID="subs"',
        f'NAME="{name}"',
        f"DEFAULT={default}",
        f"AUTOSELECT={default}",
        "FORCED=NO",
    ]
    if track.language:
        attrs.append(f'LANGUAGE="{_attr(track.language)}"')
    attrs.append(f'URI="subs/{track.track_id}.m3u8"')
    return "#EXT-X-MEDIA:" + ",".join(attrs)


_CAPTION_SEGMENT_SECONDS = 60.0
_VTT_CUE_TIMING = re.compile(
    r"^(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})[.,](\d{3})"
)


def _vtt_seconds(hours: Optional[str], minutes: str, seconds: str, millis: str) -> float:
    return (
        int(hours or 0) * 3600
        + int(minutes) * 60
        + int(seconds)
        + int(millis) / 1000.0
    )


def _parse_vtt_cues(body: str) -> list[tuple[float, float, str]]:
    """Extract ``(start_s, end_s, cue_block)`` from a WebVTT body."""
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    cues: list[tuple[float, float, str]] = []
    for raw_block in re.split(r"\n{2,}", normalized):
        block = raw_block.strip()
        if not block:
            continue
        lines = block.split("\n")
        timing_idx = -1
        match = None
        for idx, line in enumerate(lines[:2]):
            m = _VTT_CUE_TIMING.match(line.strip())
            if m:
                timing_idx = idx
                match = m
                break
        if match is None or timing_idx < 0:
            continue
        start_s = _vtt_seconds(match.group(1), match.group(2), match.group(3), match.group(4))
        end_s = _vtt_seconds(match.group(5), match.group(6), match.group(7), match.group(8))
        cues.append((start_s, max(end_s, start_s + 0.001), block))
    return cues


def _format_vtt_ts(seconds: float) -> str:
    total_ms = max(0, int(round(seconds * 1000.0)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def _shift_vtt_cues(
    cues: list[tuple[float, float, str]],
    offset_s: float,
) -> list[tuple[float, float, str]]:
    """Shift WebVTT cue timings by ``-offset_s`` so cues align with a 0-based seeked remux."""
    shift = max(0.0, float(offset_s or 0.0))
    if shift <= 0:
        return cues
    shifted: list[tuple[float, float, str]] = []
    for start_s, end_s, block in cues:
        if end_s <= shift:
            continue
        new_start = max(0.0, start_s - shift)
        new_end = max(new_start + 0.001, end_s - shift)
        lines = block.split("\n")
        for idx, line in enumerate(lines[:2]):
            m = _VTT_CUE_TIMING.match(line.strip())
            if m:
                suffix = line.strip()[m.end() :]
                lines[idx] = f"{_format_vtt_ts(new_start)} --> {_format_vtt_ts(new_end)}{suffix}"
                break
        shifted.append((new_start, new_end, "\n".join(lines)))
    return shifted


# Subtitle files of the open sessions, by stream folder. They live as long as the
# session, which is in memory too: a film has hundreds of one-minute pieces, and
# writing them to a network share took seconds.
_KEPT_CAPTIONS: dict[Path, dict[str, str]] = {}


def keep_caption_renditions(
    directory: Path,
    captions: Sequence[CaptionRendition],
    *,
    duration_ms: int,
    offset_s: float = 0.0,
) -> list[str]:
    """Keep ``caption_files`` for ``kept_caption``. Returns the master ``EXT-X-MEDIA`` lines."""
    lines, files = caption_files(captions, duration_ms=duration_ms, offset_s=offset_s)
    _KEPT_CAPTIONS.pop(directory.resolve(), None)
    if files:
        _KEPT_CAPTIONS[directory.resolve()] = files
    return lines


def kept_caption(directory: Path, relative: str) -> Optional[str]:
    """The text of ``subs/{name}`` under a session folder, or None."""
    folder, _, name = str(relative or "").strip().lstrip("/").rpartition("/")
    parent, _, last = folder.rpartition("/")
    if last != "subs" or ".." in parent.split("/"):
        return None
    return _KEPT_CAPTIONS.get((directory / parent).resolve(), {}).get(name)


def drop_captions(directory: Path) -> None:
    """Forget the subtitles of a closed session."""
    root = directory.resolve()
    for kept in [path for path in list(_KEPT_CAPTIONS) if path.is_relative_to(root)]:
        _KEPT_CAPTIONS.pop(kept, None)


def caption_files(
    captions: Sequence[CaptionRendition], *, duration_ms: int, offset_s: float = 0.0
) -> tuple[list[str], dict[str, str]]:
    """Time-sliced WebVTT segments and a VOD playlist per rendition, by file name.

    Splitting long tracks into 60-second segments prevents ``hls.js`` back-buffer
    eviction (``backBufferLength: 30``) from repeatedly re-downloading a single
    full-movie VTT segment. Segment 0 keeps the filename ``{track_id}.vtt``.

    When ``offset_s > 0`` (seek or resume), cue timestamps are shifted by
    ``-offset_s`` so HLS WebVTT captions stay synchronized with the 0-based
    fMP4 segments starting at ``offset_s``.

    Returns the master ``EXT-X-MEDIA`` lines too. A track id that is not a plain
    token is skipped, so a rendition cannot escape ``subs/``.
    """
    lines: list[str] = []
    files: dict[str, str] = {}
    shift = max(0.0, float(offset_s or 0.0))
    total_seconds = max(float(duration_ms or 0) / 1000.0, 1.0)
    seconds = max(total_seconds - shift, 1.0) if shift > 0 else total_seconds
    used_names: set[str] = set()
    vtt_header = "WEBVTT\nX-TIMESTAMP-MAP=MPEGTS:0,LOCAL:00:00:00.000\n\n"

    for track in captions:
        if not _TRACK_ID.fullmatch(track.track_id):
            continue
        body = _with_timestamp_map(str(track.webvtt or ""))
        if "-->" not in body:
            continue
        cues = _shift_vtt_cues(_parse_vtt_cues(body), shift)
        if seconds <= _CAPTION_SEGMENT_SECONDS * 1.5 or not cues:
            target = max(1, math.ceil(seconds - 1e-9))
            if shift > 0:
                out_text = vtt_header + ("\n\n".join(b for _, _, b in cues) + "\n" if cues else "")
            else:
                out_text = body if body.endswith("\n") else body + "\n"
            files[f"{track.track_id}.vtt"] = out_text
            playlist = "\n".join(
                [
                    "#EXTM3U",
                    "#EXT-X-VERSION:3",
                    f"#EXT-X-TARGETDURATION:{target}",
                    "#EXT-X-MEDIA-SEQUENCE:0",
                    "#EXT-X-PLAYLIST-TYPE:VOD",
                    f"#EXTINF:{seconds:.3f},",
                    f"{track.track_id}.vtt",
                    "#EXT-X-ENDLIST",
                    "",
                ]
            )
            files[f"{track.track_id}.m3u8"] = playlist
            lines.append(_media_line(track, name=_unique_name(track.name, used_names)))
            continue

        seg_count = max(1, math.ceil(seconds / _CAPTION_SEGMENT_SECONDS))
        playlist_lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:3",
            f"#EXT-X-TARGETDURATION:{int(math.ceil(_CAPTION_SEGMENT_SECONDS))}",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:VOD",
        ]
        for idx in range(seg_count):
            seg_start = idx * _CAPTION_SEGMENT_SECONDS
            seg_end = min(seconds, (idx + 1) * _CAPTION_SEGMENT_SECONDS)
            seg_dur = max(0.001, seg_end - seg_start)
            seg_name = f"{track.track_id}.vtt" if idx == 0 else f"{track.track_id}_{idx:04d}.vtt"
            seg_blocks = [
                block
                for cue_start, cue_end, block in cues
                # Each cue lives in exactly one segment (the one it starts in);
                # a cue straddling a boundary used to land in both, and Safari's
                # native renderer drew it twice.
                if cue_start >= seg_start and (cue_start < seg_end or idx == seg_count - 1)
            ]
            seg_text = vtt_header + ("\n\n".join(seg_blocks) + "\n" if seg_blocks else "")
            files[seg_name] = seg_text
            playlist_lines.append(f"#EXTINF:{seg_dur:.3f},")
            playlist_lines.append(seg_name)
        playlist_lines.extend(["#EXT-X-ENDLIST", ""])
        files[f"{track.track_id}.m3u8"] = "\n".join(playlist_lines)
        lines.append(_media_line(track, name=_unique_name(track.name, used_names)))
    return lines, files


def _audio_media_line(
    track: Any,
    *,
    name: str,
    is_default: bool,
) -> str:
    default = "YES" if is_default else "NO"
    attrs = [
        "TYPE=AUDIO",
        'GROUP-ID="audio"',
        f'NAME="{name}"',
        f"DEFAULT={default}",
        f"AUTOSELECT={default}",
    ]
    language = str(getattr(track, "language_code", "") or getattr(track, "language", "") or "").strip()
    if language:
        attrs.append(f'LANGUAGE="{_attr(language)}"')
    channels = int(getattr(track, "output_channels", 0) or getattr(track, "channels", 0) or 0)
    if channels > 0:
        attrs.append(f'CHANNELS="{channels}"')
    uri = str(getattr(track, "uri", "") or "").strip()
    if uri:
        attrs.append(f'URI="{_attr(uri)}"')
    return "#EXT-X-MEDIA:" + ",".join(attrs)


def write_master(
    directory: Path,
    probe: Optional[ProbeResult],
    *,
    file_size: int,
    duration_ms: int,
    captions: Optional[Sequence[CaptionRendition]] = None,
    video_codec: str = "",
    audio_codec: str = "",
    audio_channels: int = 0,
    resolution: str = "",
    override_bandwidth_bps: Optional[int] = None,
    audio_renditions: Optional[Sequence[Any]] = None,
    default_audio_id: str = "",
    caption_offset_s: float = 0.0,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    media_lines = keep_caption_renditions(
        directory,
        list(captions or []),
        duration_ms=duration_ms,
        offset_s=caption_offset_s,
    )
    renditions = list(audio_renditions or [])
    multi_audio = len(renditions) > 1
    if multi_audio:
        used_audio_names: set[str] = set()
        selected_id = str(default_audio_id or "")
        if not selected_id:
            default_item = next((r for r in renditions if getattr(r, "default", False)), renditions[0])
            selected_id = str(getattr(default_item, "track_id", "") or "")
        for track in renditions:
            track_id = str(getattr(track, "track_id", "") or "")
            if not _TRACK_ID.fullmatch(track_id):
                continue
            label = _unique_name(str(getattr(track, "name", "") or "Audio"), used_audio_names)
            media_lines.append(
                _audio_media_line(
                    track,
                    name=label,
                    is_default=(track_id == selected_id),
                )
            )
    if override_bandwidth_bps is not None and int(override_bandwidth_bps) > 0:
        bandwidth = int(override_bandwidth_bps)
    else:
        bandwidth = bandwidth_bps(probe, file_size=file_size, duration_ms=duration_ms)
    extras = [f"BANDWIDTH={bandwidth}", f"AVERAGE-BANDWIDTH={bandwidth}"]
    codecs = _codecs(probe, video_codec=video_codec, audio_codec=audio_codec)
    if codecs:
        extras.append(f'CODECS="{codecs}"')
    if int(audio_channels or 0) > 0:
        extras.append(f'CHANNELS="{int(audio_channels)}"')
    clean_resolution = str(resolution or "").strip()
    if clean_resolution:
        extras.append(f"RESOLUTION={clean_resolution}")
    else:
        video = next(
            (item for item in (probe.streams if probe else []) if item.codec_type == "video"), None
        )
        if video and video.width and video.height:
            extras.append(f"RESOLUTION={video.width}x{video.height}")
    if multi_audio:
        extras.append('AUDIO="audio"')
    if any("TYPE=SUBTITLES" in item for item in media_lines):
        extras.append('SUBTITLES="subs"')
    line = "#EXT-X-STREAM-INF:" + ",".join(extras)
    path = directory / "master.m3u8"
    path.write_text(
        "\n".join(
            [
                "#EXTM3U",
                "#EXT-X-VERSION:7",
                *media_lines,
                line,
                "av/stream.m3u8",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return path


def probe_copy_seek_anchor(
    source: Path,
    offset_s: float,
    *,
    ffmpeg: Optional[str] = None,
) -> Optional[float]:
    """Return the exact first video keyframe PTS (seconds) ffmpeg lands on for ``-noaccurate_seek -ss offset_s``."""
    target = float(offset_s or 0.0)
    if target <= 0 or not ffmpeg:
        return None
    try:
        completed = subprocess.run(
            [
                ffmpeg,
                "-nostats",
                "-loglevel",
                "error",
                "-noaccurate_seek",
                "-ss",
                f"{target:.3f}",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-an",
                "-c:v",
                "copy",
                "-copyts",
                "-frames:v",
                "1",
                "-f",
                "framecrc",
                "pipe:1",
            ],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0 or not completed.stdout:
        return None
    return _parse_framecrc_first_pts(completed.stdout)


def _parse_framecrc_first_pts(output: str) -> Optional[float]:
    tb_num = 1
    tb_den = 1000
    tb_found = False
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#tb 0:"):
            frac = line.split(":", 1)[1].strip()
            if "/" in frac:
                num_s, den_s = frac.split("/", 1)
                try:
                    num = int(num_s.strip())
                    den = int(den_s.strip())
                except ValueError:
                    continue
                if num > 0 and den > 0:
                    tb_num, tb_den = num, den
                    tb_found = True
            continue
        if line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < 3 or not tb_found:
            continue
        # framecrc columns: stream_index, dts, pts, duration, size, crc
        raw_pts = cols[2] if cols[2] not in {"", "N/A"} else cols[1]
        try:
            pts_ticks = int(raw_pts)
        except ValueError:
            continue
        if pts_ticks >= 0:
            return pts_ticks * (tb_num / tb_den)
    return None


def remux_command(ffmpeg: str, source: Path, *, offset_s: float = 0.0) -> list[str]:
    """Copy the picture and sound into fMP4 HLS.

    ``event`` writes ``stream.m3u8`` as each segment lands. ``vod`` waits
    until ffmpeg exits, so a feature-length copy has no media playlist and
    the player gets 404 for ``av/stream.m3u8``.
    """
    seek_args = (
        ["-noaccurate_seek", "-ss", f"{float(offset_s):.3f}"]
        if float(offset_s or 0.0) > 0
        else []
    )
    return [
        ffmpeg,
        "-nostats",
        "-loglevel",
        "error",
        "-y",
        *seek_args,
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c",
        "copy",
        "-f",
        "hls",
        "-hls_time",
        "6",
        "-hls_playlist_type",
        "event",
        "-hls_segment_type",
        "fmp4",
        "-hls_fmp4_init_filename",
        "init.mp4",
        "-hls_segment_filename",
        "seg_%04d.m4s",
        "stream.m3u8",
    ]


def video_only_remux_command(ffmpeg: str, source: Path, *, offset_s: float = 0.0) -> list[str]:
    """Copy video only into fMP4 HLS when alternate audio renditions carry sound."""
    seek_args = (
        ["-noaccurate_seek", "-ss", f"{float(offset_s):.3f}"]
        if float(offset_s or 0.0) > 0
        else []
    )
    return [
        ffmpeg,
        "-nostats",
        "-loglevel",
        "error",
        "-y",
        *seek_args,
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-an",
        "-c:v",
        "copy",
        "-f",
        "hls",
        "-hls_time",
        "6",
        "-hls_playlist_type",
        "event",
        "-hls_segment_type",
        "fmp4",
        "-hls_fmp4_init_filename",
        "init.mp4",
        "-hls_segment_filename",
        "seg_%04d.m4s",
        "stream.m3u8",
    ]


def start_remux(
    source: Path,
    directory: Path,
    *,
    probe: Optional[ProbeResult],
    file_size: int,
    duration_ms: int,
    runner: Optional[Runner] = None,
    ffmpeg: Optional[str] = None,
    captions: Optional[Sequence[CaptionRendition]] = None,
    offset_s: float = 0.0,
    audio_codec: str = "",
    audio_channels: int = 0,
    audio_renditions: Optional[Sequence[Any]] = None,
    default_audio_id: str = "",
    caption_offset_s: Optional[float] = None,
) -> Optional[subprocess.Popen]:
    """Write the master playlist and start a copy remux. ``runner`` replaces ffmpeg in tests."""
    av = directory / "av"
    av.mkdir(parents=True, exist_ok=True)
    renditions = list(audio_renditions or [])
    multi_audio = len(renditions) > 1
    write_master(
        directory,
        probe,
        file_size=file_size,
        duration_ms=duration_ms,
        captions=captions,
        audio_codec=audio_codec,
        audio_channels=audio_channels,
        audio_renditions=renditions if multi_audio else None,
        default_audio_id=default_audio_id,
        caption_offset_s=offset_s if caption_offset_s is None else caption_offset_s,
    )
    binary = ffmpeg
    if not binary and runner is None:
        from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

        binary = resolve_ffmpeg()
    cmd_builder = video_only_remux_command if multi_audio else remux_command
    if runner is not None:
        runner(cmd_builder(binary or "ffmpeg", source, offset_s=offset_s), cwd=av)
        return None
    if not binary:
        raise FileNotFoundError("ffmpeg is not available")
    log = open(av / "ffmpeg.log", "ab")
    process = subprocess.Popen(
        cmd_builder(binary, source, offset_s=offset_s),
        cwd=av,
        stdout=subprocess.DEVNULL,
        stderr=log,
    )
    log.close()
    return process


def quality_transcode_command(
    ffmpeg: str,
    source: Path,
    *,
    max_width: int,
    max_height: int,
    max_bitrate_kbps: int,
    audio_codec: str = "aac",
    audio_channels: int = 0,
    max_channels: int = 0,
    offset_s: float = 0.0,
    video_only: bool = False,
) -> list[str]:
    """Transcode picture to a capped H.264 fMP4 HLS step at ``offset_s``."""
    from projectionist.engine.audio import _ENCODERS, _aac_layout_flags
    from projectionist.engine.late_sound import silence_until_sound

    seek_args = ["-ss", f"{float(offset_s):.3f}"] if float(offset_s or 0.0) > 0 else []
    scale_filter = (
        f"scale=w='min(iw,{int(max_width)})':h='min(ih,{int(max_height)})'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
    bitrate = max(250, int(max_bitrate_kbps or 4000))
    command = [
        ffmpeg,
        "-nostats",
        "-loglevel",
        "error",
        "-y",
        *seek_args,
        "-i",
        str(source),
        "-map",
        "0:v:0",
    ]
    if video_only:
        command.append("-an")
    else:
        command.extend(["-map", "0:a:0?"])
    command.extend(
        [
            "-vf",
            scale_filter,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-b:v",
            f"{bitrate}k",
            "-maxrate",
            f"{bitrate}k",
            "-bufsize",
            f"{bitrate * 2}k",
            # Segments can only be cut on a keyframe; x264 alone may leave 250 frames between them.
            "-force_key_frames",
            f"expr:gte(t,n_forced*{SEGMENT_SECONDS})",
        ]
    )
    if not video_only:
        chosen_audio = audio_codec if audio_codec in _ENCODERS else "aac"
        encoder = _ENCODERS[chosen_audio]
        command.extend(["-c:a", *encoder])
        if chosen_audio == "aac":
            command.extend(_aac_layout_flags(audio_channels, max_channels=max_channels))
        # The picture starts exactly where it was asked to, so sound that starts later waits from there.
        command.extend(silence_until_sound())
    command.extend(
        [
            "-f",
            "hls",
            "-hls_time",
            str(SEGMENT_SECONDS),
            "-hls_playlist_type",
            "event",
            "-hls_segment_type",
            "fmp4",
            "-hls_fmp4_init_filename",
            "init.mp4",
            "-hls_segment_filename",
            "seg_%04d.m4s",
            "stream.m3u8",
        ]
    )
    return command


def start_quality_transcode(
    source: Path,
    directory: Path,
    *,
    probe: Optional[ProbeResult],
    file_size: int,
    duration_ms: int,
    max_width: int,
    max_height: int,
    max_bitrate_kbps: int,
    audio_codec: str = "aac",
    max_channels: int = 0,
    offset_s: float = 0.0,
    runner: Optional[Runner] = None,
    ffmpeg: Optional[str] = None,
    captions: Optional[Sequence[CaptionRendition]] = None,
    audio_renditions: Optional[Sequence[Any]] = None,
    default_audio_id: str = "",
    caption_offset_s: Optional[float] = None,
) -> Optional[subprocess.Popen]:
    """Write the master playlist and start a quality-capped fMP4 HLS transcode."""
    from projectionist.engine.audio import aac_channel_count

    av = directory / "av"
    av.mkdir(parents=True, exist_ok=True)
    renditions = list(audio_renditions or [])
    multi_audio = len(renditions) > 1
    source_channels = 0
    if probe is not None:
        for stream in probe.streams:
            if stream.codec_type == "audio":
                source_channels = int(stream.channels or 0)
                break
    output_channels = (
        aac_channel_count(source_channels, max_channels=max_channels)
        if audio_codec == "aac"
        else 0
    )
    write_master(
        directory,
        probe,
        file_size=file_size,
        duration_ms=duration_ms,
        captions=captions,
        video_codec="h264",
        audio_codec=audio_codec,
        audio_channels=output_channels,
        resolution=f"{int(max_width)}x{int(max_height)}",
        override_bandwidth_bps=max(250_000, int(max_bitrate_kbps or 4000) * 1000),
        audio_renditions=renditions if multi_audio else None,
        default_audio_id=default_audio_id,
        caption_offset_s=offset_s if caption_offset_s is None else caption_offset_s,
    )
    binary = ffmpeg
    if not binary and runner is None:
        from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

        binary = resolve_ffmpeg()
    argv = quality_transcode_command(
        binary or "ffmpeg",
        source,
        max_width=max_width,
        max_height=max_height,
        max_bitrate_kbps=max_bitrate_kbps,
        audio_codec=audio_codec,
        audio_channels=source_channels,
        max_channels=max_channels,
        offset_s=offset_s,
        video_only=multi_audio,
    )
    if runner is not None:
        runner(argv, cwd=av)
        return None
    if not binary:
        raise FileNotFoundError("ffmpeg is not available")
    log = open(av / "ffmpeg.log", "ab")
    process = subprocess.Popen(
        argv,
        cwd=av,
        stdout=subprocess.DEVNULL,
        stderr=log,
    )
    log.close()
    return process
