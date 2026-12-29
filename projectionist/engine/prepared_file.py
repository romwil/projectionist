"""One prepared file that plays without ffmpeg, and the index that says how.

A prepared file is one fragmented MP4: the picture as it is in the original and
one or more languages. It is cut only at pictures a decoder can start on (the
rules are ``copied_hls``'s). Each cut writes the picture's stretch and then each
language's, so an HLS segment is two reads: the picture, and the language the
member chose. The index lists where every stretch is. It is written last, and
names the file's size, so a half-made file is never played.

Each track keeps its real start. ffmpeg notes a track's offset in an edit list,
which players of fragments ignore: sound that starts half a second after the
picture would play half a second early. The offset goes into the fragments' own
times here, and the edit list is left out.

Run as a program it reads ffmpeg's output and writes both files (``pack_command``).
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Optional, Sequence

if __name__ == "__main__":
    # Run with -I, which leaves the app's own folder off the path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from projectionist.engine.copied_hls import (
    _CODEC_KINDS,
    _MAX_PIECE_BYTES,
    _fmp4_segment_duration_seconds,
    _iter_boxes,
    _iter_subboxes,
    fragment_starts_on_idr,
)

logger = logging.getLogger(__name__)

INDEX_VERSION = 1
VIDEO_TRACK = 1  # the picture is mapped first; languages follow, from 2
MIN_SEGMENT_S = 3.0
# A film with no picture to cut at for this long (open-GOP H.264) can't be played this way.
MAX_SEGMENT_S = 60.0
# ffmpeg's part of the command: one track per fragment, real start times kept in edit lists.
MOVFLAGS = "frag_keyframe+delay_moov+default_base_moof+separate_moof"
_READ_BYTES = 1024 * 1024


class CannotPrepare(Exception):
    """This file can't be made into one that plays without ffmpeg."""


def cuts_are_known(codec: str) -> bool:
    """Whether a safe picture to start on can be told apart in this codec."""
    return str(codec or "").strip().lower() in _CODEC_KINDS


def _uint(data: bytes, at: int, size: int = 4) -> int:
    return int.from_bytes(data[at : at + size], "big")


def _box(kind: bytes, payload: bytes) -> bytes:
    return (len(payload) + 8).to_bytes(4, "big") + kind + payload


def _find(data: bytes, start: int, end: Optional[int], kind: bytes) -> Optional[tuple[int, int]]:
    return next(((a, b) for k, a, b in _iter_subboxes(data, start, end) if k == kind), None)


# --- start times --------------------------------------------------------------
def _edit(data: bytes, start: int, end: int) -> tuple[int, int]:
    """``(wait before the track, media time it begins at)`` from one ``trak``."""
    edts = _find(data, start, end, b"edts")
    elst = _find(data, *edts, b"elst") if edts else None
    if elst is None:
        return 0, 0
    at = elst[0]
    size = 8 if data[at] == 1 else 4
    wait = 0
    row = at + 8
    for _ in range(_uint(data, at + 4)):
        length = _uint(data, row, size)
        media = int.from_bytes(data[row + size : row + 2 * size], "big", signed=True)
        if media >= 0:
            return wait, media
        wait += length
        row += 2 * size + 4
    return wait, 0


def _tracks(moov: bytes) -> tuple[dict[int, int], dict[int, int]]:
    """``(ticks a second, ticks to add to its fragments)`` for each track.

    The amounts line the tracks up as the original had them. All are raised
    together so that none is negative.
    """
    mvhd = _find(moov, 8, None, b"mvhd")
    if mvhd is None:
        raise CannotPrepare("the header has no clock")
    movie = _uint(moov, mvhd[0] + (20 if moov[mvhd[0]] == 1 else 12)) or 1000
    scales: dict[int, int] = {}
    starts: dict[int, float] = {}
    for kind, start, end in _iter_subboxes(moov, 8):
        if kind != b"trak":
            continue
        tkhd, mdia = _find(moov, start, end, b"tkhd"), _find(moov, start, end, b"mdia")
        mdhd = _find(moov, *mdia, b"mdhd") if mdia else None
        if tkhd is None or mdhd is None:
            raise CannotPrepare("a track has no header")
        track = _uint(moov, tkhd[0] + (20 if moov[tkhd[0]] == 1 else 12))
        scale = _uint(moov, mdhd[0] + (20 if moov[mdhd[0]] == 1 else 12))
        if scale <= 0:
            raise CannotPrepare("a track has no clock")
        wait, media = _edit(moov, start, end)
        scales[track] = scale
        starts[track] = wait / movie - media / scale
    lift = max(0.0, -min(starts.values(), default=0.0))
    return scales, {track: round((start + lift) * scales[track]) for track, start in starts.items()}


def _without_edits(moov: bytes) -> bytes:
    out = b""
    for kind, start, end in _iter_subboxes(moov, 8):
        payload = moov[start:end]
        if kind == b"trak":
            payload = b"".join(_box(k, moov[a:b]) for k, a, b in _iter_subboxes(moov, start, end) if k != b"edts")
        out += _box(kind, payload)
    return _box(b"moov", out)


def _shifted(moof: bytes, shifts: dict[int, int]) -> tuple[int, int, bytes]:
    """``(track, its start in ticks, the fragment header)`` after the track's shift."""
    traf = _find(moof, 8, None, b"traf")
    tfhd = _find(moof, *traf, b"tfhd") if traf else None
    tfdt = _find(moof, *traf, b"tfdt") if traf else None
    if tfhd is None or tfdt is None:
        raise CannotPrepare("a fragment has no start time")
    track = _uint(moof, tfhd[0] + 4)
    size = 8 if moof[tfdt[0]] == 1 else 4
    at = tfdt[0] + 4
    start = _uint(moof, at, size) + shifts.get(track, 0)
    if start < 0 or start >= 1 << (8 * size):
        raise CannotPrepare("a fragment starts outside its clock")
    return track, start, moof[:at] + start.to_bytes(size, "big") + moof[at + size :]


# --- packing --------------------------------------------------------------------
@dataclass
class _Open:
    """The segment being written. The picture goes straight to disk; sound waits for the cut."""

    start: int
    offset: int
    length: int
    headers: list[bytes]
    sound: dict[int, list[bytes]]


def _seek_table(points: list[tuple[int, int]]) -> bytes:
    """An ``mfra``: where each cut is, so any other player can skip through the file too."""
    rows = b"".join(t.to_bytes(8, "big") + at.to_bytes(8, "big") + b"\x01\x01\x01" for t, at in points)
    head = b"\x01\x00\x00\x00" + VIDEO_TRACK.to_bytes(4, "big") + bytes(4) + len(points).to_bytes(4, "big")
    tfra = _box(b"tfra", head + rows)
    size = 8 + len(tfra) + 16
    return _box(b"mfra", tfra + _box(b"mfro", bytes(4) + size.to_bytes(4, "big")))


def pack(ffmpeg_argv: Sequence[str], out: Path, index: Path, *, video_codec: str, audio_tracks: int) -> None:
    """Write ``out`` and then ``index`` from ffmpeg's fragments. Raises ``CannotPrepare``."""
    index.unlink(missing_ok=True)
    process = subprocess.Popen(list(ffmpeg_argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    assert process.stdout is not None
    header = b""
    scales: dict[int, int] = {}
    shifts: dict[int, int] = {}
    segments: list[dict[str, Any]] = []
    current: Optional[_Open] = None
    pending: Optional[tuple[int, int, bytes]] = None
    try:
        with open(out, "wb") as target:

            def close(segment: _Open, seconds: float) -> None:
                parts = {VIDEO_TRACK: [segment.offset, segment.length]}
                for track in range(VIDEO_TRACK + 1, VIDEO_TRACK + 1 + audio_tracks):
                    data = b"".join(segment.sound.get(track, []))
                    parts[track] = [target.tell(), len(data)]
                    target.write(data)
                segments.append({"start": segment.start, "seconds": round(seconds, 6), "parts": parts})

            for box in _iter_boxes(process.stdout):
                kind = box[4:8]
                if kind == b"ftyp":
                    header = box
                elif kind == b"moov":
                    scales, shifts = _tracks(box)
                    if sorted(scales) != list(range(VIDEO_TRACK, VIDEO_TRACK + 1 + audio_tracks)):
                        raise CannotPrepare(f"expected {1 + audio_tracks} tracks, found {len(scales)}")
                    header += _without_edits(box)
                    target.write(header)
                elif kind == b"moof":
                    if not scales:
                        raise CannotPrepare("a fragment came before the header")
                    pending = _shifted(box, shifts)
                elif kind == b"mdat" and pending is not None:
                    track, start, moof = pending
                    pending = None
                    if track != VIDEO_TRACK:
                        if current is None:
                            # Sound ahead of the first picture belongs to the first segment.
                            current = _Open(-1, target.tell(), 0, [], {})
                        current.sound.setdefault(track, []).append(moof + box)
                        continue
                    if current is not None and current.start < 0:
                        current.start = start
                    elif current is not None:
                        so_far = (start - current.start) / scales[VIDEO_TRACK]
                        if so_far >= MIN_SEGMENT_S and fragment_starts_on_idr(moof + box, video_codec):
                            close(current, so_far)
                            current = None
                        elif so_far > MAX_SEGMENT_S:
                            raise CannotPrepare("no picture to start on for a minute")
                    if current is None:
                        current = _Open(start, target.tell(), 0, [], {})
                    current.headers.append(moof)
                    current.length += len(moof) + len(box)
                    if _CODEC_KINDS.get(video_codec) == "h264" and current.length > _MAX_PIECE_BYTES:
                        raise CannotPrepare("a stretch with no picture to start on is too big for a player")
                    target.write(moof)
                    target.write(box)
            if process.wait() != 0:
                raise CannotPrepare("ffmpeg did not finish")
            if current is None or not current.length:
                raise CannotPrepare("there is no picture")
            last = _fmp4_segment_duration_seconds(header, b"".join(current.headers))
            close(current, last or 0.001)
            target.write(_seek_table([(s["start"], s["parts"][VIDEO_TRACK][0]) for s in segments]))
            size = target.tell()
        index.write_text(
            json.dumps(
                {"version": INDEX_VERSION, "size": size, "header": len(header), "segments": segments},
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        process.stdout.close()


def pack_command(
    ffmpeg_argv: Sequence[str], out: Path, index: Path, *, video_codec: str, audio_tracks: int
) -> list[str]:
    """Argv that runs ``pack`` in its own process, so it can be given idle priority and stopped."""
    return [
        sys.executable,
        "-I",
        str(Path(__file__).resolve()),
        "--out",
        str(out),
        "--index",
        str(index),
        "--video-codec",
        str(video_codec or "h264"),
        "--audio-tracks",
        str(int(audio_tracks)),
        "--",
        *ffmpeg_argv,
    ]


# --- playing --------------------------------------------------------------------
@dataclass(frozen=True)
class PreparedIndex:
    """Where every stretch of a prepared file is."""

    file: Path
    header: int
    seconds: tuple[float, ...]
    parts: tuple[dict[int, tuple[int, int]], ...]

    @classmethod
    def load(cls, index: Path, file: Path) -> Optional["PreparedIndex"]:
        """The index, or None when it is missing, damaged, or for a file that isn't there."""
        try:
            raw = json.loads(Path(index).read_text(encoding="utf-8"))
            if raw["version"] != INDEX_VERSION or int(raw["size"]) != Path(file).stat().st_size:
                return None
            segments = raw["segments"]
            found = cls(
                file=Path(file),
                header=int(raw["header"]),
                seconds=tuple(float(s["seconds"]) for s in segments),
                parts=tuple({int(t): (int(p[0]), int(p[1])) for t, p in s["parts"].items()} for s in segments),
            )
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return None
        return found if found.parts else None

    def playlist(self) -> str:
        """The whole film, finished from the start."""
        longest = max(self.seconds)
        lines = [
            "#EXTM3U",
            "#EXT-X-VERSION:7",
            f"#EXT-X-TARGETDURATION:{int(longest) + 1}",
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:VOD",
            '#EXT-X-MAP:URI="init.mp4"',
        ]
        for number, seconds in enumerate(self.seconds):
            lines += [f"#EXTINF:{seconds:.6f},", f"seg_{number:04d}.m4s"]
        return "\n".join([*lines, "#EXT-X-ENDLIST", ""])

    def init(self, audio: int) -> bytes:
        """The header for the picture and language number ``audio`` (0 is the first)."""
        from projectionist.playback.opus_header import with_playable_opus

        keep = {VIDEO_TRACK, VIDEO_TRACK + 1 + int(audio)}
        with open(self.file, "rb") as handle:
            data = handle.read(self.header)
        out = b""
        for kind, start, end in _iter_subboxes(data):
            if kind != b"moov":
                out += _box(kind, data[start:end])
                continue
            moov = b""
            track = 0
            for child, a, b in _iter_subboxes(data, start, end):
                payload = data[a:b]
                if child == b"trak":
                    track += 1  # ffmpeg numbers tracks in order, from 1
                    if track not in keep:
                        continue
                elif child == b"mvex":
                    payload = b"".join(
                        _box(k, data[p:q])
                        for k, p, q in _iter_subboxes(data, a, b)
                        if k != b"trex" or _uint(data, p + 4) in keep
                    )
                moov += _box(child, payload)
            out += _box(b"moov", moov)
        return with_playable_opus(out)

    def peak_bps(self, audio: int) -> int:
        """The highest bitrate of any segment, with language number ``audio``."""
        keep = (VIDEO_TRACK, VIDEO_TRACK + 1 + int(audio))
        rates = [
            int(sum(parts.get(track, (0, 0))[1] for track in keep) * 8 / seconds)
            for parts, seconds in zip(self.parts, self.seconds)
            if seconds > 0
        ]
        return max(rates, default=0)

    def pieces(self, name: str, audio: int) -> list[tuple[int, int]]:
        """``(offset, length)`` of what segment ``name`` is made of. KeyError when there is none."""
        stem = str(name or "")
        digits = stem[4:-4]
        if not (stem.startswith("seg_") and stem.endswith(".m4s") and digits.isascii() and digits.isdigit()):
            raise KeyError(name)
        number = int(digits)
        if number >= len(self.parts):
            raise KeyError(name)
        parts = self.parts[number]
        wanted = [parts[VIDEO_TRACK], parts.get(VIDEO_TRACK + 1 + int(audio), (0, 0))]
        return [piece for piece in wanted if piece[1] > 0]


def read_pieces(file: BinaryIO, pieces: Sequence[tuple[int, int]]) -> Iterator[bytes]:
    """The bytes of ``pieces``, in order. Closes ``file`` when done."""
    with file as handle:
        for offset, length in pieces:
            handle.seek(offset)
            left = length
            while left > 0:
                chunk = handle.read(min(_READ_BYTES, left))
                if not chunk:
                    return
                left -= len(chunk)
                yield chunk


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Pack a file that plays without ffmpeg")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--video-codec", default="h264")
    parser.add_argument("--audio-tracks", type=int, default=1)
    parser.add_argument("command", nargs="+", help="the ffmpeg command, after --")
    args = parser.parse_args(argv)
    try:
        pack(
            args.command, args.out, args.index, video_codec=args.video_codec, audio_tracks=args.audio_tracks
        )
    except CannotPrepare as error:
        print(f"cannot prepare: {error}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
