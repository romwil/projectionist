"""Copied H.264 segments must start on an IDR, or VideoToolbox rejects them.

An open GOP marks a recovery point as a keyframe. The HLS muxer then starts
a segment on a non-IDR slice. Decoding that segment alone reports a missing
reference (``mmco: unref short failure``), which Chrome surfaces as
PIPELINE_ERROR_DECODE / -12909. Grouping fragments onto the previous IDR
removes that break.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from projectionist.engine.audio import audio_transcode_command
from projectionist.engine import copied_hls
from projectionist.engine.copied_hls import copied_hls_command, fragment_starts_on_idr, pack_copied_hls


def _fragment(nal: int) -> bytes:
    payload = bytes((nal, 0x88))
    body = len(payload).to_bytes(4, "big") + payload
    mdat = (len(body) + 8).to_bytes(4, "big") + b"mdat" + body
    moof = (8).to_bytes(4, "big") + b"moof"
    return moof + mdat


class IdrFragmentTests(unittest.TestCase):
    def test_an_idr_starts_a_segment_and_a_recovery_point_does_not(self) -> None:
        self.assertTrue(fragment_starts_on_idr(_fragment(5), "h264"))
        self.assertFalse(fragment_starts_on_idr(_fragment(1), "h264"))
        sei = (2).to_bytes(4, "big") + bytes((6, 0x01))
        idr = (2).to_bytes(4, "big") + bytes((5, 0x00))
        body = sei + idr
        mdat = (len(body) + 8).to_bytes(4, "big") + b"mdat" + body
        self.assertTrue(fragment_starts_on_idr(b"\x00\x00\x00\x08moof" + mdat, "h264"))
        recovery = (2).to_bytes(4, "big") + bytes((6, 0x01)) + (2).to_bytes(4, "big") + bytes((1, 0x00))
        mdat = (len(recovery) + 8).to_bytes(4, "big") + b"mdat" + recovery
        self.assertFalse(fragment_starts_on_idr(b"\x00\x00\x00\x08moof" + mdat, "h264"))

    def test_a_large_non_idr_slice_is_not_cut_as_an_idr(self) -> None:
        """A slice over two megabytes used to slip one byte and look like an IDR.

        The opening of a dark frame stays small and decodes. The first busy
        picture is the large slice. Cutting there is the -12909 at about 13.7s:
        the new segment starts inside a frame VideoToolbox cannot decode, while
        each earlier segment, and the source around that time, still decode.
        """
        def fragment(body: bytes) -> bytes:
            mdat = (len(body) + 8).to_bytes(4, "big") + b"mdat" + body
            return b"\x00\x00\x00\x08moof" + mdat

        non_idr = (3_000_000).to_bytes(4, "big") + bytes([1]) + (1).to_bytes(4, "big") + bytes([5, 0])
        self.assertFalse(fragment_starts_on_idr(fragment(non_idr), "h264"))
        large_idr = (3_000_000).to_bytes(4, "big") + bytes([5]) + b"\x00" * (3_000_000 - 1)
        self.assertTrue(fragment_starts_on_idr(fragment(large_idr), "h264"))


def _mdat(body: bytes) -> bytes:
    return b"\x00\x00\x00\x08moof" + (len(body) + 8).to_bytes(4, "big") + b"mdat" + body


class OtherCodecFragmentTests(unittest.TestCase):
    """AV1 and VP9 carry no NAL units, so an IDR never appears in them."""

    def test_av1_key_frames_start_a_segment(self) -> None:
        sequence = bytes([0x0A, 0x03, 0, 0, 0])
        long_metadata = bytes([0x2A, 0x80 | 0x48, 0x01]) + b"\x00" * 200  # a two-byte LEB128 size
        key = bytes([0x32, 0x02, 0b0001_0000, 0])
        inter = bytes([0x32, 0x02, 0b0011_0000, 0])
        hidden_key = bytes([0x32, 0x02, 0b0000_0000, 0])
        shown_again = bytes([0x1A, 0x01, 0b1000_0000])
        no_size_key = bytes([0x30, 0b0001_0000, 0])
        for body, expected in (
            (sequence + key, True),
            (sequence + long_metadata + key, True),
            (no_size_key, True),
            (inter + key, False),
            (hidden_key, False),
            (shown_again, False),
            (sequence, False),
            (bytes([0x32, 0x7F, 0x10]), False),
            (b"", False),
        ):
            with self.subTest(body=body[:12].hex()):
                self.assertIs(fragment_starts_on_idr(_mdat(body), "av1"), expected)

    def test_vp9_key_frames_start_a_segment(self) -> None:
        self.assertTrue(fragment_starts_on_idr(_mdat(bytes([0b1000_0010])), "vp9"))
        self.assertFalse(fragment_starts_on_idr(_mdat(bytes([0b1000_0110])), "vp9"))
        self.assertFalse(fragment_starts_on_idr(_mdat(bytes([0b1000_1000])), "vp9"))
        self.assertTrue(fragment_starts_on_idr(_mdat(bytes([0b1011_0000])), "vp9"))
        self.assertFalse(fragment_starts_on_idr(_mdat(bytes([0b1011_0010])), "vp9"))

    def test_an_unknown_codec_is_cut_at_every_fragment_instead_of_never(self) -> None:
        self.assertTrue(fragment_starts_on_idr(_mdat(b"\x00\x01"), "vvc"))


def _has_encoder(name: str) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        return False
    listed = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, check=False)
    return f" {name} " in listed.stdout


class HevcKeyFrameTests(unittest.TestCase):
    def test_every_random_access_picture_starts_a_segment(self) -> None:
        """x265 writes one IDR and then CRA pictures. A decoder may start on each of them."""
        def piece(*types: int) -> bytes:
            return _mdat(b"".join((3).to_bytes(4, "big") + bytes((kind << 1, 1, 0)) for kind in types))

        for kind, expected in ((19, True), (20, True), (21, True), (16, True), (18, True),
                               (0, False), (1, False), (8, False), (9, False)):
            with self.subTest(kind=kind):
                self.assertIs(fragment_starts_on_idr(piece(kind), "hevc"), expected)
        # Parameter sets and SEI (32-34, 39) come first in a real file.
        self.assertTrue(fragment_starts_on_idr(piece(32, 33, 34, 39, 21), "hevc"))
        # A leading picture before the CRA is not a start.
        self.assertFalse(fragment_starts_on_idr(piece(9, 21), "hevc"))


@unittest.skipUnless(_has_encoder("libx265"), "libx265 is required")
class OpenGopHevcTests(unittest.TestCase):
    def test_an_open_gop_film_gets_a_segment_at_each_key_frame(self) -> None:
        """Cut only on IDR, the whole film was one segment and a play never started."""
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp) / "clip.mkv", Path(tmp) / "out"
            subprocess.run(
                [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=12",
                 "-f", "lavfi", "-i", "sine=440:duration=12", "-c:v", "libx265", "-x265-params",
                 "open-gop=1:keyint=72:min-keyint=72:scenecut=0:bframes=3:log-level=error",
                 "-c:a", "ac3", str(source)],
                check=True, capture_output=True,
            )
            out.mkdir()
            subprocess.run(copied_hls_command(ffmpeg, source, "aac", video_codec="hevc"),
                           cwd=out, check=True, capture_output=True)
            lengths = [float(line[8:-1]) for line in (out / "stream.m3u8").read_text().splitlines()
                       if line.startswith("#EXTINF:")]
            self.assertEqual(len(lengths), 4)
            self.assertAlmostEqual(sum(lengths), 12.0, delta=0.1)
            # Decoded in one go, no frame is lost or damaged at a cut.
            joined = (out / "init.mp4").read_bytes() + b"".join(
                s.read_bytes() for s in sorted(out.glob("seg_*.m4s")))
            hashes = [
                [line.split(b",")[-1] for line in subprocess.run(
                    [ffmpeg, "-v", "error", *given, "-map", "0:v", "-f", "framemd5", "-"],
                    input=data, capture_output=True, check=True).stdout.splitlines() if not line.startswith(b"#")]
                for given, data in ((["-i", str(source)], None), (["-i", "pipe:0"], joined))
            ]
            self.assertEqual(len(hashes[0]), 288)
            self.assertEqual(hashes[0], hashes[1])


class SoundOnlyFragmentTests(unittest.TestCase):
    def test_a_piece_with_no_picture_never_starts_a_segment(self) -> None:
        """Sound that outlasts the picture makes pieces that hold only track 2."""
        def box(kind: bytes, body: bytes) -> bytes:
            return (len(body) + 8).to_bytes(4, "big") + kind + body

        def piece(track: int) -> bytes:
            tfhd = box(b"tfhd", bytes(4) + track.to_bytes(4, "big"))
            idr = (2).to_bytes(4, "big") + bytes((5, 0))
            return box(b"moof", box(b"traf", tfhd)) + box(b"mdat", idr)

        self.assertTrue(fragment_starts_on_idr(piece(1), "h264"))
        self.assertFalse(fragment_starts_on_idr(piece(2), "h264"))


class PackerStartTests(unittest.TestCase):
    """A viewer waits for this process, so it may not load the app."""

    def test_the_packer_runs_with_only_the_standard_library(self) -> None:
        argv = copied_hls_command("ffmpeg", Path("/films/film.mkv"), "aac", channels=6, max_channels=2)
        self.assertEqual(argv[:4], [sys.executable, "-I", "-S", str(Path(copied_hls.__file__).resolve())])
        # -I and -S leave out this repository and every installed package.
        done = subprocess.run([*argv[:4], "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_packer_gets_the_whole_ffmpeg_command(self) -> None:
        argv = copied_hls_command(
            "/bin/ffmpeg", Path("/films/film.mkv"), "aac",
            channels=6, max_channels=2, video_codec="hevc", offset_s=90.5, audio_index=3,
        )
        self.assertEqual(argv[argv.index("--video-codec") + 1], "hevc")
        inner = argv[argv.index("--") + 1 :]
        self.assertEqual(inner[:2], ["/bin/ffmpeg", "-nostats"])
        self.assertEqual(inner[inner.index("-ss") + 1], "90.500")
        self.assertIn("0:3", inner)
        self.assertNotIn("0:a:0", inner)

    def test_ffmpeg_hands_over_a_piece_every_second(self) -> None:
        """The next stretch's first second shows where the cut is; its last does not matter."""
        for codec, expected in (("h264", "1000000"), ("av1", "1000000"), ("vvc", "0")):
            argv = copied_hls_command("ffmpeg", Path("/f.mkv"), "aac", video_codec=codec)
            self.assertEqual(argv[argv.index("-frag_duration") + 1], expected, codec)


class CopiedOtherCodecTests(unittest.TestCase):
    """A real clip: the first segment is there long before the file ends."""

    def _pack(self, codec: str, encoder: list[str]) -> list[str]:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "clip.mkv"
            made = subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=24",
                 "-f", "lavfi", "-i", "sine=440", "-t", "6", *encoder, "-g", "48", "-c:a", "libopus", str(source)],
                capture_output=True, text=True, check=False,
            )
            if made.returncode != 0:
                self.skipTest(f"cannot encode {codec} here")
            out = Path(tmp) / "out"
            command = audio_transcode_command(ffmpeg, source, "aac", channels=1, max_channels=2, output="frag")
            pack_copied_hls(out, command, video_codec=codec)
            segments = sorted(out.glob("seg_*.m4s"))
            for segment in segments:
                self.assertTrue(fragment_starts_on_idr(segment.read_bytes(), codec), segment.name)
            return [segment.name for segment in segments]

    @unittest.skipUnless(_has_encoder("libsvtav1"), "libsvtav1 is required")
    def test_av1_is_cut_at_each_key_frame(self) -> None:
        self.assertEqual(len(self._pack("av1", ["-c:v", "libsvtav1", "-preset", "12"])), 3)

    @unittest.skipUnless(_has_encoder("libvpx-vp9"), "libvpx-vp9 is required")
    def test_vp9_is_cut_at_each_key_frame(self) -> None:
        self.assertEqual(len(self._pack("vp9", ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8"])), 3)


class TooLongPieceTests(unittest.TestCase):
    """A stretch with no clean cut can grow past what a browser takes in one piece."""

    def _pack(self, nals: list[int], *, codec: str = "h264", limit: int) -> tuple[bool, Path]:
        """Pack one fragment per entry of ``nals``. Returns whether it reached the end, and the folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        stream = (8).to_bytes(4, "big") + b"moov" + b"".join(_fragment(nal) for nal in nals)
        (root / "film").write_bytes(stream)
        out = root / "out"
        command = [sys.executable, "-c", f"import sys; sys.stdout.buffer.write(open({str(root / 'film')!r}, 'rb').read())"]
        with mock.patch.object(copied_hls, "_MAX_PIECE_BYTES", limit), mock.patch.object(
            copied_hls, "_duration_seconds", return_value=1.0
        ):
            return pack_copied_hls(out, command, video_codec=codec), out

    def test_a_first_piece_that_never_ends_is_given_up_before_anything_is_published(self) -> None:
        finished, out = self._pack([5] + [1] * 50, limit=len(_fragment(1)) * 10)
        self.assertFalse(finished)
        self.assertEqual(list(out.glob("seg_*.m4s")), [])
        self.assertFalse((out / "stream.m3u8").exists())

    def test_a_long_stretch_later_keeps_the_pieces_before_it_and_does_not_end_the_film(self) -> None:
        finished, out = self._pack([5, 1, 5, 1] + [5] + [1] * 50, limit=len(_fragment(1)) * 10)
        self.assertFalse(finished)
        self.assertEqual(sorted(p.name for p in out.glob("seg_*.m4s")), ["seg_0000.m4s", "seg_0001.m4s"])
        self.assertNotIn("#EXT-X-ENDLIST", (out / "stream.m3u8").read_text())

    def test_pieces_within_the_limit_reach_the_end(self) -> None:
        finished, out = self._pack([5, 1, 1, 5, 1], limit=len(_fragment(1)) * 10)
        self.assertTrue(finished)
        self.assertIn("#EXT-X-ENDLIST", (out / "stream.m3u8").read_text())

    def test_the_limit_is_for_h264_only(self) -> None:
        # HEVC is cut at every key picture, so a big piece there is just a big film,
        # and converting a 4K film would cost its picture.
        trail, idr = 1 << 1, 19 << 1
        finished, _out = self._pack([idr] + [trail] * 50, codec="hevc", limit=len(_fragment(1)) * 10)
        self.assertTrue(finished)

    def test_the_program_fails_so_the_session_moves_on(self) -> None:
        with mock.patch.object(copied_hls, "pack_copied_hls", return_value=False):
            self.assertNotEqual(copied_hls.main(["--", "ffmpeg"]), 0)


@unittest.skipUnless(_has_encoder("libx264"), "libx264 is required")
class SameCutsTests(unittest.TestCase):
    def test_one_second_pieces_cut_the_film_where_whole_stretches_did(self) -> None:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "clip.mkv"
            # Sound outlasts the picture by three seconds.
            subprocess.run(
                [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=24:duration=20",
                 "-f", "lavfi", "-i", "sine=440:duration=23", "-c:v", "libx264", "-g", "96", "-bf", "2",
                 "-x264-params", "open-gop=1:keyint=96", "-c:a", "ac3", str(source)],
                check=True,
            )
            whole, pieces = Path(tmp) / "whole", Path(tmp) / "pieces"
            pack_copied_hls(whole, audio_transcode_command(ffmpeg, source, "aac", output="frag"))
            pieces.mkdir()
            subprocess.run(
                copied_hls_command(ffmpeg, source, "aac"), cwd=pieces, check=True, capture_output=True
            )
            self.assertEqual((pieces / "stream.m3u8").read_text(), (whole / "stream.m3u8").read_text())
            for segment in sorted(pieces.glob("seg_*.m4s")):
                self.assertTrue(fragment_starts_on_idr(segment.read_bytes(), "h264"), segment.name)
            joined = [
                (out / "init.mp4").read_bytes() + b"".join(s.read_bytes() for s in sorted(out.glob("seg_*.m4s")))
                for out in (whole, pieces)
            ]
            frames = [
                subprocess.run([ffmpeg, "-v", "error", "-i", "pipe:0", "-map", "0", "-f", "framemd5", "-"],
                               input=data, capture_output=True, check=True).stdout
                for data in joined
            ]
            self.assertEqual(frames[0], frames[1])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is required")
class OpenGopSegmentTests(unittest.TestCase):
    def test_open_gop_segments_start_on_idr_and_decode(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        assert ffmpeg and ffprobe
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "open.mkv"
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc=duration=24:size=160x90:rate=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:sample_rate=48000:duration=24",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-g",
                    "240",
                    "-keyint_min",
                    "48",
                    "-bf",
                    "2",
                    "-x264-params",
                    "open-gop=1",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(source),
                ],
                check=True,
            )
            broken = root / "broken"
            broken.mkdir()
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(source),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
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
                ],
                check=True,
                cwd=broken,
            )
            broken_segments = sorted(broken.glob("seg_*.m4s"))
            self.assertGreaterEqual(len(broken_segments), 2)
            self.assertFalse(fragment_starts_on_idr(broken_segments[1].read_bytes(), "h264"))
            packed = root / "packed"
            packed.mkdir()
            command = audio_transcode_command(ffmpeg, source, "aac", output="frag")
            pack_copied_hls(packed, command, video_codec="h264", ffprobe=ffprobe)
            segments = sorted(packed.glob("seg_*.m4s"))
            self.assertGreaterEqual(len(segments), 1)
            playlist = (packed / "stream.m3u8").read_text(encoding="utf-8")
            self.assertIn("#EXT-X-ENDLIST", playlist)
            extinfs = [
                float(line.split(":", 1)[1].rstrip(","))
                for line in playlist.splitlines()
                if line.startswith("#EXTINF:")
            ]
            self.assertEqual(len(extinfs), len(segments))
            previous_end = None
            for idx, segment in enumerate(segments):
                self.assertTrue(self._starts_with_idr(packed / "init.mp4", segment))
                start, end, err, code = self._decode(packed / "init.mp4", segment)
                self.assertNotIn("unref short failure", err)
                self.assertNotIn("Decoding error", err)
                self.assertEqual(code, 0)
                # Each #EXTINF must reflect the segment's own duration, never cumulative timestamp.
                seg_span = max(0.1, end - start)
                self.assertLess(abs(extinfs[idx] - seg_span), 1.0, (idx, extinfs[idx], start, end))
                if previous_end is not None:
                    self.assertGreaterEqual(start + 0.05, previous_end - 0.2)
                    self.assertLess(start - previous_end, 0.5)
                previous_end = end

    def _starts_with_idr(self, init: Path, segment: Path) -> bool:
        return fragment_starts_on_idr(init.read_bytes() + segment.read_bytes(), "h264") or fragment_starts_on_idr(
            segment.read_bytes(), "h264"
        )

    def _decode(self, init: Path, segment: Path) -> tuple[float, float, str, int]:
        combo = segment.with_suffix(".check.mp4")
        combo.write_bytes(init.read_bytes() + segment.read_bytes())
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "packet=pts_time",
                "-of",
                "csv=p=0",
                str(combo),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        times = [float(line) for line in (probe.stdout or "").splitlines() if line.strip()]
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(combo), "-f", "null", "-"],
            capture_output=True,
            text=True,
            check=False,
        )
        start = times[0] if times else 0.0
        end = times[-1] if times else start
        return start, end, decoded.stderr or "", int(decoded.returncode)

if __name__ == "__main__":
    unittest.main()
