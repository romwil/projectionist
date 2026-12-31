"""Cut copied-video HLS on IDR pictures.

ffmpeg's HLS muxer starts a new fMP4 segment on every packet it calls a
keyframe. An open-GOP recovery point is that kind of packet, and its first
slice is not an IDR. VideoToolbox then fails the segment
(``kVTVideoDecoderBadDataErr``, -12909) even though a continuous decode of
the whole playlist still works. Chrome appends each segment on its own.

A busy picture makes the same error a different way. The first slice of a
non-IDR frame can be larger than two megabytes. Treating that length as
impossible and stepping one byte looks like a new IDR inside the slice, so
the next segment starts in the middle of a frame. The dark opening stays
under that size and decodes; the first detailed stretch does not.

This packs ffmpeg's fragmented MP4 and publishes a segment only when the
first video slice really is an IDR. A length that does not fit is not an
IDR. Recovery-point fragments stay in the segment that began at the previous
IDR, so the decoder still has the frames they use.

HEVC marks its open-GOP starts with their own picture type (CRA), and players
start on them, so those are cuts too. H.264 has no such type.

AV1 and VP9 are not NAL streams: their key frames are read from the OBU or
frame header instead. A codec with no reader here is cut at every fragment,
because ffmpeg only starts a fragment on a packet it calls a keyframe.

A viewer waits while this process starts, so at run time it uses only the
standard library: the app builds the whole ffmpeg command and hands it over.
Loading the app's own modules here cost more than a second a play.
"""

from __future__ import annotations

import argparse
import logging
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Optional

logger = logging.getLogger(__name__)

_IDR = {
    "h264": frozenset({5}),
    # Every random access picture: BLA, IDR and CRA. An open-GOP film (x265's
    # default) has one IDR and then only CRA, so cutting on IDR alone kept the
    # whole film in the first segment and nothing was ever published. A decoder
    # may start on a CRA; it drops the leading pictures that need the stretch before.
    "hevc": frozenset(range(16, 22)),
}
_VCL = {
    "h264": frozenset({1, 2, 3, 4, 5}),
    "hevc": frozenset(range(0, 32)),
}


_CODEC_KINDS = {
    "": "h264",
    "h264": "h264",
    "avc": "h264",
    "avc1": "h264",
    "hevc": "hevc",
    "h265": "hevc",
    "hvc1": "hevc",
    "hev1": "hevc",
    "av1": "av1",
    "av01": "av1",
    "vp9": "vp9",
    "vp09": "vp9",
}
_OBU_FRAME_HEADER = 3
_OBU_FRAME = 6

# ffmpeg hands over a piece at every keyframe, and at least this often. The
# segment before a cut is published once the next piece shows the cut, so a
# long stretch between keyframes is not made in full first.
_PIECE_US = 1_000_000

# Some H.264 discs go close to a minute between two IDR pictures. At disc quality
# that is a piece of 100 to 200 MB; a browser downloads it, can't keep it and shows
# nothing. Past this size the packer gives up, and the session goes on with its next
# way to play from the end of the last good piece. HEVC, AV1 and VP9 are cut at every
# key picture, so a big piece there is an ordinary one of a very big film.
_MAX_PIECE_BYTES = 64_000_000
# The exit code for that. Anything but 0 tells the session this way to play ended early.
_TOO_LONG_EXIT = 3


def copied_hls_command(
    ffmpeg: str,
    source: Path,
    audio_codec: str,
    *,
    channels: int = 0,
    max_channels: int = 0,
    video_codec: str = "h264",
    offset_s: float = 0.0,
    audio_index: Optional[int] = None,
    silence_from_s: Optional[float] = None,
) -> list[str]:
    """Argv spawn_heavy runs. ffmpeg itself is the child of this module.

    ``audio_index`` encodes that stream of the file instead of the first audio one.
    """
    from projectionist.engine.audio import audio_transcode_command
    from projectionist.library.episode_investigate.capabilities import resolve_ffprobe

    kind = str(video_codec or "h264")
    command = audio_transcode_command(
        ffmpeg,
        source,
        audio_codec,
        channels=channels,
        max_channels=max_channels,
        output="frag",
        offset_s=offset_s,
        # A codec with no reader is cut at every piece, so its pieces stay whole stretches.
        piece_us=_PIECE_US if kind.strip().lower() in _CODEC_KINDS else 0,
        silence_from_s=silence_from_s,
    )
    command.insert(1, "-nostats")
    if audio_index is not None:
        command = [f"0:{int(audio_index)}" if item == "0:a:0" else item for item in command]
    return [
        sys.executable,
        "-I",
        "-S",
        str(Path(__file__).resolve()),
        "--video-codec",
        kind,
        "--ffprobe",
        resolve_ffprobe() or "ffprobe",
        "--",
        *command,
    ]


def _leb128(payload: bytes, i: int) -> tuple[int, int]:
    """The value at ``i`` and the index after it. ``-1`` when it does not fit."""
    value = 0
    for n in range(8):
        if i + n >= len(payload):
            return -1, i
        byte = payload[i + n]
        value |= (byte & 0x7F) << (7 * n)
        if not byte & 0x80:
            return value, i + n + 1
    return -1, i


def _av1_starts_on_key_frame(payload: bytes, i: int) -> bool:
    """True when the first frame at ``i`` is a shown AV1 key frame."""
    while i < len(payload):
        header = payload[i]
        obu_type = (header >> 3) & 0x0F
        i += 2 if header & 0x04 else 1
        size = len(payload) - i
        if header & 0x02:
            size, i = _leb128(payload, i)
        if size < 0 or i + size > len(payload):
            return False
        if obu_type in {_OBU_FRAME_HEADER, _OBU_FRAME}:
            if size < 1:
                return False
            # show_existing_frame(1)=0, frame_type(2)=KEY_FRAME, show_frame(1)=1
            return payload[i] >> 4 == 0b0001
        i += size
    return False


def _vp9_starts_on_key_frame(payload: bytes, i: int) -> bool:
    """True when the frame at ``i`` is a VP9 key frame."""
    if i >= len(payload) or payload[i] >> 6 != 0b10:
        return False
    bits = payload[i]
    # frame_marker(2), profile low and high (2), a reserved bit for profile 3,
    # show_existing_frame(1), frame_type(1): 0 is a key frame.
    shift = 2 if (bits >> 4) & 0b11 == 0b11 else 3
    return (bits >> (shift - 1)) & 0b11 == 0


def fragment_starts_on_idr(payload: bytes, codec: str = "h264") -> bool:
    """True when the first picture in ``payload`` is one a decoder can start on."""
    if _first_track(payload) not in {None, _VIDEO_TRACK}:
        return False  # sound that outlasts the picture
    kind = _CODEC_KINDS.get(str(codec or "").strip().lower())
    if kind is None:
        return True
    idx = payload.find(b"mdat")
    if idx < 0:
        return False
    i = idx + 4
    if kind == "av1":
        return _av1_starts_on_key_frame(payload, i)
    if kind == "vp9":
        return _vp9_starts_on_key_frame(payload, i)
    idr = _IDR[kind]
    vcl = _VCL[kind]
    # Stay on the length prefixes. A slice larger than the old two-megabyte
    # guess is still one NAL. Stepping a byte into it invents an IDR and
    # cuts the segment in the middle of that frame.
    while i + 5 <= len(payload):
        length = int.from_bytes(payload[i : i + 4], "big")
        if length <= 0 or i + 4 + length > len(payload):
            return False
        nal = payload[i + 4]
        if kind == "hevc":
            nal_type = (nal >> 1) & 0x3F
        else:
            nal_type = nal & 0x1F
        if nal_type in idr:
            return True
        if nal_type in vcl:
            return False
        i += 4 + length
    return False


def _iter_boxes(stream: BinaryIO | Any) -> Iterator[bytes]:
    buf = bytearray()
    while True:
        while len(buf) < 8:
            chunk = stream.read(65536)
            if not chunk:
                return
            buf.extend(chunk)
        size = int.from_bytes(buf[0:4], "big")
        header = 8
        if size == 1:
            while len(buf) < 16:
                chunk = stream.read(65536)
                if not chunk:
                    return
                buf.extend(chunk)
            size = int.from_bytes(buf[8:16], "big")
            header = 16
        if size < header:
            return
        while len(buf) < size:
            chunk = stream.read(max(65536, size - len(buf)))
            if not chunk:
                return
            buf.extend(chunk)
        box = bytes(buf[:size])
        del buf[:size]
        yield box


def _iter_subboxes(data: bytes, start: int = 0, end: Optional[int] = None) -> Iterator[tuple[bytes, int, int]]:
    """Yield ``(box_type, payload_start, box_end)`` for MP4 boxes in ``data``."""
    limit = len(data) if end is None else min(len(data), end)
    pos = start
    while pos + 8 <= limit:
        size = int.from_bytes(data[pos : pos + 4], "big")
        btype = data[pos + 4 : pos + 8]
        header = 8
        if size == 1:
            if pos + 16 > limit:
                return
            size = int.from_bytes(data[pos + 8 : pos + 16], "big")
            header = 16
        elif size == 0:
            size = limit - pos
        if size < header or pos + size > limit:
            return
        yield btype, pos + header, pos + size
        pos += size


# audio_transcode_command maps the picture first.
_VIDEO_TRACK = 1


def _first_track(fragment: bytes) -> Optional[int]:
    """The track whose samples come first in ``fragment``. ffmpeg skips a track with none."""
    for btype, start, end in _iter_subboxes(fragment):
        if btype != b"moof":
            continue
        for ctype, cstart, cend in _iter_subboxes(fragment, start, end):
            if ctype != b"traf":
                continue
            for ttype, tstart, tend in _iter_subboxes(fragment, cstart, cend):
                if ttype == b"tfhd" and tend - tstart >= 8:
                    return int.from_bytes(fragment[tstart + 4 : tstart + 8], "big")
        return None
    return None


def _parse_init_track_info(init_bytes: bytes) -> tuple[Optional[int], int, int]:
    """Return ``(video_track_id, timescale, trex_default_sample_duration)`` from ``init.mp4``."""
    video_track_id: Optional[int] = None
    video_timescale = 0
    trex_defaults: dict[int, int] = {}

    for btype, pstart, pend in _iter_subboxes(init_bytes):
        if btype != b"moov":
            continue
        for ctype, cpstart, cpend in _iter_subboxes(init_bytes, pstart, pend):
            if ctype == b"trak":
                tid: Optional[int] = None
                timescale = 0
                handler = b""
                for ttype, tpstart, tpend in _iter_subboxes(init_bytes, cpstart, cpend):
                    if ttype == b"tkhd" and tpend - tpstart >= 20:
                        version = init_bytes[tpstart]
                        if version == 1 and tpend - tpstart >= 28:
                            tid = int.from_bytes(init_bytes[tpstart + 20 : tpstart + 24], "big")
                        elif version == 0:
                            tid = int.from_bytes(init_bytes[tpstart + 12 : tpstart + 16], "big")
                    elif ttype == b"mdia":
                        for mtype, mpstart, mpend in _iter_subboxes(init_bytes, tpstart, tpend):
                            if mtype == b"mdhd" and mpend - mpstart >= 20:
                                version = init_bytes[mpstart]
                                if version == 1 and mpend - mpstart >= 24:
                                    timescale = int.from_bytes(init_bytes[mpstart + 20 : mpstart + 24], "big")
                                elif version == 0:
                                    timescale = int.from_bytes(init_bytes[mpstart + 12 : mpstart + 16], "big")
                            elif mtype == b"hdlr" and mpend - mpstart >= 12:
                                handler = init_bytes[mpstart + 8 : mpstart + 12]
                if handler == b"vide" and tid is not None and timescale > 0:
                    video_track_id = tid
                    video_timescale = timescale
            elif ctype == b"mvex":
                for mtype, mpstart, mpend in _iter_subboxes(init_bytes, cpstart, cpend):
                    if mtype == b"trex" and mpend - mpstart >= 16:
                        tid = int.from_bytes(init_bytes[mpstart + 4 : mpstart + 8], "big")
                        default_dur = int.from_bytes(init_bytes[mpstart + 12 : mpstart + 16], "big")
                        trex_defaults[tid] = default_dur

    default_dur = trex_defaults.get(video_track_id or -1, 0)
    return video_track_id, video_timescale, default_dur


def _fmp4_segment_duration_seconds(init_bytes: bytes, segment_bytes: bytes) -> Optional[float]:
    """Compute exact segment duration from fMP4 ``moof/traf/{tfhd,trun}`` boxes.

    Unlike ``ffprobe -show_entries format=duration`` (which returns cumulative
    ``tfdt + segment_duration`` for fragmented MP4 segments), summing ``trun``
    sample durations gives the segment's own duration in microseconds without
    spawning a subprocess.
    """
    track_id, timescale, trex_default = _parse_init_track_info(init_bytes)
    if track_id is None or timescale <= 0:
        return None
    total_ticks = 0
    found_trun = False
    for btype, pstart, pend in _iter_subboxes(segment_bytes):
        if btype != b"moof":
            continue
        for ctype, cpstart, cpend in _iter_subboxes(segment_bytes, pstart, pend):
            if ctype != b"traf":
                continue
            traf_tid: Optional[int] = None
            default_sample_dur = trex_default
            trun_boxes: list[tuple[int, int]] = []
            for ttype, tpstart, tpend in _iter_subboxes(segment_bytes, cpstart, cpend):
                if ttype == b"tfhd" and tpend - tpstart >= 8:
                    flags = int.from_bytes(segment_bytes[tpstart + 1 : tpstart + 4], "big")
                    traf_tid = int.from_bytes(segment_bytes[tpstart + 4 : tpstart + 8], "big")
                    off = tpstart + 8
                    if flags & 0x000001:
                        off += 8  # base-data-offset
                    if flags & 0x000002:
                        off += 4  # sample-description-index
                    if flags & 0x000008 and off + 4 <= tpend:
                        default_sample_dur = int.from_bytes(segment_bytes[off : off + 4], "big")
                elif ttype == b"trun" and tpend - tpstart >= 8:
                    trun_boxes.append((tpstart, tpend))
            if traf_tid != track_id:
                continue
            for tpstart, tpend in trun_boxes:
                flags = int.from_bytes(segment_bytes[tpstart + 1 : tpstart + 4], "big")
                sample_count = int.from_bytes(segment_bytes[tpstart + 4 : tpstart + 8], "big")
                off = tpstart + 8
                if flags & 0x000001:
                    off += 4  # data-offset
                if flags & 0x000004:
                    off += 4  # first-sample-flags
                has_dur = bool(flags & 0x000100)
                has_size = bool(flags & 0x000200)
                has_flags = bool(flags & 0x000400)
                has_cto = bool(flags & 0x000800)
                if not has_dur:
                    total_ticks += sample_count * default_sample_dur
                    found_trun = True
                    continue
                entry_extra = (4 if has_size else 0) + (4 if has_flags else 0) + (4 if has_cto else 0)
                for _ in range(sample_count):
                    if off + 4 > tpend:
                        break
                    total_ticks += int.from_bytes(segment_bytes[off : off + 4], "big")
                    off += 4 + entry_extra
                found_trun = True
    if not found_trun or total_ticks <= 0:
        return None
    return max(0.001, total_ticks / float(timescale))


def _duration_seconds(ffprobe: str, init: Path, segment: Path) -> float:
    try:
        init_bytes = init.read_bytes()
        segment_bytes = segment.read_bytes()
    except OSError:
        return 6.0
    parsed = _fmp4_segment_duration_seconds(init_bytes, segment_bytes)
    if parsed is not None:
        return parsed

    combo = segment.with_suffix(".probe.mp4")
    try:
        combo.write_bytes(init_bytes + segment_bytes)
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "packet=pts_time,duration_time",
                "-of",
                "csv=p=0",
                str(combo),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        pts_values: list[float] = []
        end_values: list[float] = []
        dur_sum = 0.0
        for raw_line in (result.stdout or "").splitlines():
            parts = [p.strip() for p in raw_line.split(",")]
            pts = float(parts[0]) if len(parts) >= 1 and parts[0] not in {"", "N/A"} else None
            dur = float(parts[1]) if len(parts) >= 2 and parts[1] not in {"", "N/A"} else None
            if dur is not None and dur > 0:
                dur_sum += dur
            if pts is not None:
                pts_values.append(pts)
                end_values.append(pts + (dur if dur is not None and dur > 0 else 0.0))
        if pts_values and end_values:
            span = max(end_values) - min(pts_values)
            if span > 0:
                return max(0.001, span)
        if dur_sum > 0:
            return max(0.001, dur_sum)
        return 6.0
    except (OSError, ValueError):
        return 6.0
    finally:
        try:
            combo.unlink()
        except OSError:
            pass


def _write_playlist(directory: Path, rows: list[tuple[str, float]], *, finished: bool) -> None:
    target = max([1] + [int(duration) + (0 if duration.is_integer() else 1) for _, duration in rows])
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        f"#EXT-X-TARGETDURATION:{target}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
        '#EXT-X-MAP:URI="init.mp4"',
    ]
    for name, duration in rows:
        lines.append(f"#EXTINF:{duration:.6f},")
        lines.append(name)
    if finished:
        lines.append("#EXT-X-ENDLIST")
    lines.append("")
    (directory / "stream.m3u8").write_text("\n".join(lines), encoding="utf-8")


def pack_copied_hls(
    directory: Path,
    ffmpeg_argv: list[str],
    *,
    video_codec: str = "h264",
    ffprobe: str = "ffprobe",
) -> bool:
    """Run ``ffmpeg_argv`` and write IDR-aligned fMP4 HLS into ``directory``.

    Returns ``False`` when a stretch without a clean cut grew too big for a player.
    The pieces before it stay, and the playlist gets no end marker.
    """
    directory.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(
        ffmpeg_argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    def _stop(*_args: object) -> None:
        if process.poll() is None:
            process.terminate()

    signal.signal(signal.SIGTERM, _stop)
    errors: list[str] = []

    def _drain() -> None:
        if process.stderr is None:
            return
        errors.append(process.stderr.read().decode("utf-8", errors="replace")[-4000:])

    threading.Thread(target=_drain, name="projectionist-copied-hls-log", daemon=True).start()
    init = bytearray()
    init_path = directory / "init.mp4"
    pending = b""
    open_parts: list[bytes] = []
    open_bytes = 0
    limited = _CODEC_KINDS.get(str(video_codec or "").strip().lower()) == "h264"
    rows: list[tuple[str, float]] = []

    def flush() -> None:
        if not open_parts or not init_path.is_file():
            open_parts.clear()
            return
        name = f"seg_{len(rows):04d}.m4s"
        segment = directory / name
        segment.write_bytes(b"".join(open_parts))
        open_parts.clear()
        rows.append((name, _duration_seconds(ffprobe, init_path, segment)))
        _write_playlist(directory, rows, finished=False)

    code = 1
    try:
        assert process.stdout is not None
        for box in _iter_boxes(process.stdout):
            marker = box[4:8]
            if marker in {b"ftyp", b"moov"}:
                init.extend(box)
                if marker == b"moov":
                    init_path.write_bytes(init)
            elif marker == b"moof":
                pending = box
            elif marker == b"mdat" and pending:
                fragment = pending + box
                pending = b""
                if fragment_starts_on_idr(fragment, video_codec) and open_parts:
                    flush()
                    open_bytes = 0
                open_parts.append(fragment)
                open_bytes += len(fragment)
                if limited and open_bytes > _MAX_PIECE_BYTES:
                    logger.warning(
                        "no clean cut in %d MB after piece %d: giving up on copying the picture",
                        open_bytes // 1_000_000,
                        len(rows),
                    )
                    return False
        flush()
        code = int(process.wait() or 0)
    finally:
        if process.poll() is None:
            process.kill()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    if rows:
        _write_playlist(directory, rows, finished=True)
    if code != 0:
        logger.warning("copied video ffmpeg exited %s %s", code, "".join(errors)[-500:])
    return True


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="IDR-aligned copied-video HLS")
    parser.add_argument("--video-codec", default="h264")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("command", nargs="+", help="the ffmpeg command, after --")
    args = parser.parse_args(argv)
    if not pack_copied_hls(Path.cwd(), args.command, video_codec=args.video_codec, ffprobe=args.ffprobe):
        return _TOO_LONG_EXIT
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
