"""Audio-only transcode (ENG-012).

The video stream is copied. The audio is encoded to the first codec on the
device profile that ffmpeg can write. A plan whose video is not playable
never reaches this module. One heavy ffmpeg holds the shared media slot
until it exits. A Play probe does not take that slot.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
import subprocess
from typing import Any, Callable, Optional, Sequence

from projectionist.engine.captions import CaptionRendition
from projectionist.engine.late_sound import first_audio_index, silence_until_sound, sound_is_late
from projectionist.engine.planner import canonical_codec
from projectionist.engine.probe import ProbeResult
from projectionist.engine.profiles import DeviceProfile
from projectionist.engine.remux import write_master

_LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "eng": "English",
    "es": "Spanish",
    "spa": "Spanish",
    "fr": "French",
    "fre": "French",
    "fra": "French",
    "de": "German",
    "ger": "German",
    "deu": "German",
    "it": "Italian",
    "ita": "Italian",
    "pt": "Portuguese",
    "por": "Portuguese",
    "ja": "Japanese",
    "jpn": "Japanese",
    "ko": "Korean",
    "kor": "Korean",
    "zh": "Chinese",
    "chi": "Chinese",
    "zho": "Chinese",
    "ru": "Russian",
    "rus": "Russian",
    "ar": "Arabic",
    "ara": "Arabic",
    "hi": "Hindi",
    "hin": "Hindi",
    "nl": "Dutch",
    "dut": "Dutch",
    "nld": "Dutch",
    "sv": "Swedish",
    "swe": "Swedish",
    "no": "Norwegian",
    "nor": "Norwegian",
    "da": "Danish",
    "dan": "Danish",
    "fi": "Finnish",
    "fin": "Finnish",
    "pl": "Polish",
    "pol": "Polish",
    "tr": "Turkish",
    "tur": "Turkish",
    "el": "Greek",
    "gre": "Greek",
    "ell": "Greek",
    "he": "Hebrew",
    "heb": "Hebrew",
    "th": "Thai",
    "tha": "Thai",
    "vi": "Vietnamese",
    "vie": "Vietnamese",
    "cs": "Czech",
    "cze": "Czech",
    "ces": "Czech",
    "hu": "Hungarian",
    "hun": "Hungarian",
    "ro": "Romanian",
    "rum": "Romanian",
    "ron": "Romanian",
    "uk": "Ukrainian",
    "ukr": "Ukrainian",
    "id": "Indonesian",
    "ind": "Indonesian",
}


def language_display_name(code: str) -> str:
    cleaned = str(code or "").strip().lower()
    if not cleaned:
        return ""
    if cleaned in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[cleaned]
    primary = cleaned.split("-", 1)[0]
    if primary in _LANGUAGE_NAMES:
        return _LANGUAGE_NAMES[primary]
    return cleaned.upper() if len(cleaned) <= 3 else cleaned.title()


def channel_display_label(channels: int, channel_layout: str = "") -> str:
    layout = str(channel_layout or "").strip().lower()
    if "7.1" in layout or channels >= 8:
        return "7.1"
    if "5.1" in layout or channels == 6:
        return "5.1"
    if "2.1" in layout:
        return "2.1"
    if channels == 2 or "stereo" in layout:
        return "Stereo"
    if channels == 1 or "mono" in layout:
        return "Mono"
    if channels > 0:
        return f"{channels}ch"
    return ""


@dataclass
class AudioRendition:
    """One selectable audio track in an engine HLS session."""

    track_id: str
    index: int
    audio_ordinal: int
    language: str = ""
    language_code: str = ""
    channels: int = 0
    channel_layout: str = ""
    codec: str = ""
    title: str = ""
    default: bool = False
    needs_transcode: bool = False
    output_codec: str = ""
    output_channels: int = 0

    @property
    def name(self) -> str:
        lang = self.language or "Audio"
        ch = channel_display_label(self.channels, self.channel_layout)
        parts = [lang]
        if ch:
            parts.append(ch)
        if "commentary" in self.title.lower():
            parts.append("Commentary")
        return " · ".join(parts)

    @property
    def uri(self) -> str:
        return f"audio/{self.track_id}/stream.m3u8"


def build_audio_renditions(
    probe: Optional[ProbeResult],
    profile: DeviceProfile,
) -> list[AudioRendition]:
    """Build all audio renditions for ``probe`` against ``profile``."""
    if probe is None:
        return []
    audios = [stream for stream in probe.streams if stream.codec_type == "audio"]
    if not audios:
        return []
    playable_codecs = {canonical_codec(name) for name in profile.audio}
    encode_codec = audio_encode_codec(profile)
    max_channels = int(getattr(profile, "max_channels", 0) or 0)
    any_default = any(bool(getattr(stream, "default", False)) for stream in audios)
    renditions: list[AudioRendition] = []
    for ordinal, stream in enumerate(audios):
        codec = canonical_codec(stream.codec)
        needs_transcode = bool(codec) and codec not in playable_codecs
        out_codec = encode_codec if needs_transcode and encode_codec else codec
        channels = int(stream.channels or 0)
        out_channels = (
            aac_channel_count(channels, max_channels=max_channels)
            if needs_transcode and out_codec == "aac"
            else channels
        )
        lang_code = str(stream.language or "").strip().lower()
        renditions.append(
            AudioRendition(
                track_id=str(stream.index),
                index=int(stream.index),
                audio_ordinal=ordinal,
                language=language_display_name(lang_code),
                language_code=lang_code,
                channels=channels,
                channel_layout=str(stream.channel_layout or "").strip(),
                codec=codec,
                title=str(getattr(stream, "title", "") or "").strip(),
                default=bool(getattr(stream, "default", False)) if any_default else ordinal == 0,
                needs_transcode=needs_transcode,
                output_codec=out_codec,
                output_channels=out_channels,
            )
        )
    return renditions


def convert_late_tracks(
    renditions: Sequence[AudioRendition],
    path: Any,
    profile: DeviceProfile,
) -> list[AudioRendition]:
    """The same tracks, with those whose sound starts late marked for converting."""
    codec = audio_encode_codec(profile)
    wanted = [item for item in renditions if codec and not item.needs_transcode]
    if not path or not wanted:
        return list(renditions)
    with ThreadPoolExecutor(max_workers=4) as pool:
        late = dict(zip((r.track_id for r in wanted), pool.map(lambda r: sound_is_late(path, r.index), wanted)))
    limit = int(getattr(profile, "max_channels", 0) or 0)
    return [
        replace(
            item,
            needs_transcode=True,
            output_codec=codec,
            output_channels=(
                aac_channel_count(item.channels, max_channels=limit) if codec == "aac" else item.channels
            ),
        )
        if late.get(item.track_id)
        else item
        for item in renditions
    ]


def _silence_from(offset_s: float, video_start_s: Optional[float]) -> float:
    """Where the picture starts, seen from the place ffmpeg was asked to start at."""
    asked = max(0.0, float(offset_s or 0.0))
    return min(0.0, (asked if video_start_s is None else float(video_start_s)) - asked)


def pick_initial_audio_rendition(renditions: Sequence[AudioRendition]) -> Optional[AudioRendition]:
    """Initial audio track: default if playable, else first playable, else default/first."""
    if not renditions:
        return None
    for item in renditions:
        if item.default and not item.needs_transcode:
            return item
    for item in renditions:
        if not item.needs_transcode:
            return item
    for item in renditions:
        if item.default:
            return item
    return renditions[0]

# Encoder name, then the bitrate flags that encoder accepts. No video encoder.
_ENCODERS: dict[str, tuple[str, ...]] = {
    "aac": ("aac", "-b:a", "256k"),
    "mp3": ("libmp3lame", "-b:a", "192k"),
    "opus": ("libopus", "-b:a", "160k"),
    "ac3": ("ac3", "-b:a", "384k"),
    "flac": ("flac",),
    "alac": ("alac",),
}


def audio_encode_codec(profile: DeviceProfile) -> str:
    """First profile audio codec this server can encode. Empty when none match."""
    for name in profile.audio:
        codec = canonical_codec(name)
        if codec in _ENCODERS:
            return codec
    return ""


# AAC-LC can name these. 5.1(side), 7.1, and Atmos cannot, and the init
# segment then says the layout is unknown. Players reject that segment.
_AAC_LAYOUT = {1: "mono", 2: "stereo", 6: "5.1"}


def aac_channel_count(source_channels: int, *, max_channels: int = 0) -> int:
    """Channel count AAC can name, capped by the profile.

    A missing cap stays at 5.1. Seven or eight channels, including Atmos,
    fold down to that cap. One and two stay as they are.
    """
    count = int(source_channels or 0)
    if count <= 0:
        count = 2
    cap = int(max_channels or 0)
    if cap <= 0:
        cap = 6
    capped = min(count, max(1, cap))
    if capped >= 6 and cap >= 6:
        return 6
    if capped >= 2:
        return 2
    return 1


def _aac_layout_flags(source_channels: int, *, max_channels: int = 0) -> list[str]:
    output = aac_channel_count(source_channels, max_channels=max_channels)
    if output == 2 and int(source_channels or 0) in {0, 2}:
        return []
    return ["-ac", str(output), "-channel_layout", _AAC_LAYOUT[output]]


def audio_transcode_command(
    ffmpeg: str,
    source: Path,
    audio_codec: str,
    *,
    channels: int = 0,
    max_channels: int = 0,
    output: str = "hls",
    offset_s: float = 0.0,
    piece_us: int = 0,
    silence_from_s: Optional[float] = None,
) -> list[str]:
    """Copy video, encode audio, package fMP4 HLS. Never a video encoder.

    ``piece_us`` also ends a ``frag`` piece after that long, not only at a keyframe.

    ``silence_from_s`` is for sound that starts late: see ``late_sound``.

    ``event`` publishes the media playlist as each segment is written.
    ``vod`` waits until ffmpeg exits, so a feature-length encode has
    segments and no playlist.
    """
    encoder = _ENCODERS[audio_codec]
    # Video is stream-copied (-c:v copy) so it starts at the preceding IDR
    # keyframe; -noaccurate_seek keeps transcoded audio anchored to that exact
    # same keyframe instead of trimming leading audio to offset_s.
    seek_args = (
        ["-noaccurate_seek", "-ss", f"{float(offset_s):.3f}"]
        if float(offset_s or 0.0) > 0
        else []
    )
    command = [
        ffmpeg,
        "-y",
        *seek_args,
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c:v",
        "copy",
        "-c:a",
        *encoder,
    ]
    if audio_codec == "aac":
        command.extend(_aac_layout_flags(channels, max_channels=max_channels))
    if silence_from_s is not None:
        command.extend(silence_until_sound(silence_from_s))
    if output == "frag":
        # One fragmented MP4 on stdout. The packer cuts a new HLS segment only
        # where the picture is an IDR, then writes the playlist beside it.
        command.extend(
            [
                "-f",
                "mp4",
                "-movflags",
                "frag_keyframe+empty_moov+default_base_moof",
                "-frag_duration",
                str(int(piece_us)),
                "pipe:1",
            ]
        )
    else:
        command.extend(
            [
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
        )
    return command


def _source_channels(probe: Optional[ProbeResult]) -> int:
    if probe is None:
        return 0
    for stream in probe.streams:
        if stream.codec_type == "audio":
            return int(stream.channels or 0)
    return 0


def start_audio_transcode(
    source: Path,
    directory: Path,
    *,
    probe: Optional[ProbeResult],
    file_size: int,
    duration_ms: int,
    audio_codec: str,
    runner: Optional[Callable[..., object]] = None,
    ffmpeg: Optional[str] = None,
    captions: Optional[Sequence[CaptionRendition]] = None,
    still_wanted: Optional[Callable[[], bool]] = None,
    attach: Optional[Callable[..., bool]] = None,
    max_channels: int = 0,
    offset_s: float = 0.0,
    caption_offset_s: Optional[float] = None,
) -> None:
    """Write the master playlist and start the audio transcode.

    ``runner`` replaces ffmpeg in tests and holds the media slot until it
    returns, so the playlist files exist before the caller continues. Without
    a runner, ffmpeg starts on a background thread once the slot is free.
    """
    if audio_codec not in _ENCODERS:
        raise ValueError(f"cannot encode {audio_codec}")
    av = directory / "av"
    av.mkdir(parents=True, exist_ok=True)
    source_channels = _source_channels(probe)
    output_channels = (
        aac_channel_count(source_channels, max_channels=max_channels) if audio_codec == "aac" else 0
    )
    write_master(
        directory,
        probe,
        file_size=file_size,
        duration_ms=duration_ms,
        captions=captions,
        audio_codec=audio_codec,
        audio_channels=output_channels,
        caption_offset_s=offset_s if caption_offset_s is None else caption_offset_s,
    )
    binary = ffmpeg
    if not binary and runner is None:
        from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

        binary = resolve_ffmpeg()
    silence_from_s = (
        _silence_from(offset_s, caption_offset_s) if sound_is_late(source, first_audio_index(probe)) else None
    )
    argv = audio_transcode_command(
        binary or "ffmpeg",
        source,
        audio_codec,
        channels=source_channels,
        max_channels=max_channels,
        offset_s=offset_s,
        silence_from_s=silence_from_s,
    )
    if runner is not None:
        from projectionist.engine.media_slot import run_media_tool

        run_media_tool(argv, runner, cwd=av)
        return
    if not binary:
        raise FileNotFoundError("ffmpeg is not available")
    from projectionist.engine.copied_hls import copied_hls_command
    from projectionist.engine.media_slot import spawn_heavy
    from projectionist.engine.planner import canonical_codec

    video_codec = "h264"
    if probe is not None:
        for stream in probe.streams:
            if stream.codec_type == "video" and stream.codec:
                video_codec = canonical_codec(stream.codec)
                break
    spawn_heavy(
        copied_hls_command(
            binary,
            source,
            audio_codec,
            channels=source_channels,
            max_channels=max_channels,
            video_codec=video_codec,
            offset_s=offset_s,
            silence_from_s=silence_from_s,
        ),
        cwd=str(av),
        still_wanted=still_wanted or (lambda: True),
        attach=attach or (lambda _process: True),
    )


def audio_rendition_command(
    ffmpeg: str,
    source: Path,
    rendition: AudioRendition,
    *,
    max_channels: int = 0,
    offset_s: float = 0.0,
    accurate_seek: bool = False,
    silence_from_s: Optional[float] = None,
) -> list[str]:
    """Package one audio stream into audio-only fMP4 HLS (copy or on-demand encode).

    When paired with ``-c:v copy`` (``accurate_seek=False``), ``-noaccurate_seek``
    aligns the audio stream to the exact video keyframe cluster so video and
    audio stay in sync after scrubbing. When paired with a video transcode
    (``accurate_seek=True``), audio trims accurately to ``offset_s`` (re-encoding
    rather than copying when seeking so audio does not snap to an earlier keyframe).
    """
    has_offset = float(offset_s or 0.0) > 0
    if has_offset:
        seek_args = (
            ["-ss", f"{float(offset_s):.3f}"]
            if accurate_seek
            else ["-noaccurate_seek", "-ss", f"{float(offset_s):.3f}"]
        )
    else:
        seek_args = []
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
        f"0:a:{int(rendition.audio_ordinal)}",
        "-vn",
    ]
    must_encode = rendition.needs_transcode or (has_offset and accurate_seek) or silence_from_s is not None
    if must_encode:
        codec = rendition.output_codec or "aac"
        if codec not in _ENCODERS:
            codec = "aac"
        command.extend(["-c:a", *_ENCODERS[codec]])
        if codec == "aac":
            command.extend(_aac_layout_flags(rendition.channels, max_channels=max_channels))
        if silence_from_s is not None:
            command.extend(silence_until_sound(silence_from_s))
    else:
        command.extend(["-c:a", "copy"])
    command.extend(
        [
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
    )
    return command


def start_audio_rendition(
    source: Path,
    directory: Path,
    rendition: AudioRendition,
    *,
    runner: Optional[Callable[..., object]] = None,
    ffmpeg: Optional[str] = None,
    still_wanted: Optional[Callable[[], bool]] = None,
    attach: Optional[Callable[..., bool]] = None,
    max_channels: int = 0,
    offset_s: float = 0.0,
    accurate_seek: bool = False,
    video_start_s: Optional[float] = None,
) -> Optional[subprocess.Popen]:
    """Start one audio-only HLS rendition on demand under ``directory/audio/{track_id}``."""
    out_dir = directory / "audio" / rendition.track_id
    out_dir.mkdir(parents=True, exist_ok=True)
    binary = ffmpeg
    if not binary and runner is None:
        from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

        binary = resolve_ffmpeg()
    argv = audio_rendition_command(
        binary or "ffmpeg",
        source,
        rendition,
        max_channels=max_channels,
        offset_s=offset_s,
        accurate_seek=accurate_seek,
        silence_from_s=(
            _silence_from(offset_s, offset_s if accurate_seek else video_start_s)
            if sound_is_late(source, rendition.index)
            else None
        ),
    )
    if runner is not None:
        if rendition.needs_transcode:
            from projectionist.engine.media_slot import run_media_tool

            proc = run_media_tool(argv, runner, cwd=out_dir)
        else:
            proc = runner(argv, cwd=out_dir)
        if proc is not None and attach is not None:
            if not attach(proc):
                terminate = getattr(proc, "terminate", None)
                if callable(terminate):
                    try:
                        terminate()
                    except OSError:
                        pass
                return None
        return proc  # type: ignore[return-value]
    if not binary:
        raise FileNotFoundError("ffmpeg is not available")
    if rendition.needs_transcode:
        from projectionist.engine.media_slot import spawn_heavy

        spawn_heavy(
            argv,
            cwd=str(out_dir),
            still_wanted=still_wanted or (lambda: True),
            attach=attach or (lambda _process: True),
        )
        return None
    log = open(out_dir / "ffmpeg.log", "ab")
    process = subprocess.Popen(
        argv,
        cwd=out_dir,
        stdout=subprocess.DEVNULL,
        stderr=log,
    )
    log.close()
    if attach is not None:
        if not attach(process):
            try:
                process.terminate()
            except OSError:
                pass
            return None
    return process
