"""The prepared file: one MP4 with an index, played without ffmpeg."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from projectionist.engine.prepared_file import MOVFLAGS, PreparedIndex, pack_command, read_pieces

SECONDS = 20


def _has_encoder(name: str) -> bool:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return False
    found = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, check=False)
    return f" {name} " in found.stdout


def _source(path: Path, codec: str, extra: list[str]) -> Path:
    """Two languages that start half a second after the picture."""
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r=24000/1001:d={SECONDS}"]
        + ["-itsoffset", "0.5", "-f", "lavfi", "-i", f"sine=440:d={SECONDS - 1}"]
        + ["-itsoffset", "0.5", "-f", "lavfi", "-i", f"sine=880:d={SECONDS - 1}"]
        + ["-map", "0", "-map", "1", "-map", "2", "-c:v", codec, "-preset", "ultrafast", *extra, "-c:a", "aac", str(path)],
        check=True,
    )
    return path


def _first(path: Path, stream: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "packet=pts_time", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return min(float(line.split(",")[0]) for line in out.split() if line[0].isdigit())


class _Base(unittest.TestCase):
    codec = "libx264"
    kind = "h264"
    extra = ["-g", "48", "-bf", "3"]
    tag: list[str] = []

    @classmethod
    def setUpClass(cls) -> None:
        if not _has_encoder(cls.codec):
            raise unittest.SkipTest(f"{cls.codec} is required")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.source = _source(cls.root / "source.mkv", cls.codec, cls.extra)
        cls.out, cls.idx = cls.root / "film.projectionist", cls.root / "film.idx"
        cls.done = cls.pack()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    @classmethod
    def pack(cls) -> subprocess.CompletedProcess:
        ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(cls.source), "-map", "0:0", "-map", "0:1", "-map", "0:2"]
        ffmpeg += ["-c", "copy", *cls.tag, "-f", "mp4", "-movflags", MOVFLAGS, "pipe:1"]
        command = pack_command(ffmpeg, cls.out, cls.idx, video_codec=cls.kind, audio_tracks=2)
        return subprocess.run(command, capture_output=True, text=True, check=False)


class PreparedH264Tests(_Base):
    def index(self) -> PreparedIndex:
        self.assertEqual(self.done.returncode, 0, self.done.stderr)
        found = PreparedIndex.load(self.idx, self.out)
        assert found is not None
        return found

    def segment(self, number: int, audio: int) -> Path:
        index = self.index()
        path = self.root / f"piece-{number}-{audio}.mp4"
        path.write_bytes(
            index.init(audio) + b"".join(read_pieces(open(self.out, "rb"), index.pieces(f"seg_{number:04d}.m4s", audio)))
        )
        return path

    def test_the_playlist_is_the_whole_film_from_the_start(self) -> None:
        index = self.index()
        text = index.playlist()
        self.assertTrue(text.rstrip().endswith("#EXT-X-ENDLIST"))
        self.assertAlmostEqual(sum(index.seconds), SECONDS, delta=0.1)
        self.assertGreater(len(index.seconds), 3)
        self.assertTrue(all(3 <= s <= 5 for s in index.seconds[:-1]), index.seconds)
        self.assertEqual(text.count("#EXTINF"), len(index.seconds))

    def test_every_segment_decodes_alone_in_both_languages(self) -> None:
        for number in range(len(self.index().seconds)):
            for audio in (0, 1):
                path = self.segment(number, audio)
                check = subprocess.run(
                    ["ffmpeg", "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, text=True, check=False
                )
                # A film cut at an open-GOP start drops pictures that need the stretch before.
                noise = [x for x in check.stderr.splitlines() if "Skipping" not in x and "RASL" not in x]
                self.assertEqual((check.returncode, noise), (0, []))

    def test_segments_start_where_the_playlist_says(self) -> None:
        index = self.index()
        first = _first(self.segment(0, 0), "v:0")
        self.assertAlmostEqual(_first(self.segment(2, 0), "v:0") - first, sum(index.seconds[:2]), delta=0.05)

    def test_sound_that_starts_late_stays_late(self) -> None:
        there = _first(self.source, "a:0") - _first(self.source, "v:0")
        self.assertGreater(there, 0.4)
        for audio in (0, 1):
            piece = self.segment(0, audio)
            self.assertAlmostEqual(_first(piece, "a:0") - _first(piece, "v:0"), there, delta=0.03)

    def test_other_players_can_skip_through_the_file(self) -> None:
        self.index()
        shot = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "12%+#1"]
            + ["-show_entries", "packet=pts_time", "-of", "csv=p=0", "-f", "mp4", str(self.out)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertAlmostEqual(float(shot.stdout.strip().split(",")[0]), 12, delta=4.5)

    def test_an_index_for_another_file_is_not_used(self) -> None:
        self.index()
        other = self.root / "other.projectionist"
        other.write_bytes(self.out.read_bytes()[:-1])
        self.assertIsNone(PreparedIndex.load(self.idx, other))
        damaged = self.root / "damaged.idx"
        for text in ("", "[]", "{}", json.dumps({"version": 1, "size": self.out.stat().st_size, "header": 1, "segments": [{}]})):
            damaged.write_text(text, encoding="utf-8")
            self.assertIsNone(PreparedIndex.load(damaged, self.out))
        self.assertIsNone(PreparedIndex.load(self.root / "none.idx", self.out))

    def test_names_that_are_not_segments_are_refused(self) -> None:
        index = self.index()
        for name in ("seg_9999.m4s", "seg_-001.m4s", "seg_.m4s", "init.mp4", "../seg_0000.m4s", ""):
            with self.assertRaises(KeyError):
                index.pieces(name, 0)


class PreparedHevcTests(PreparedH264Tests):
    codec = "libx265"
    kind = "hevc"
    extra = ["-x265-params", "log-level=none:open-gop=1:keyint=96:min-keyint=96:scenecut=0"]
    tag = ["-tag:v", "hvc1"]


class OpenGopH264Tests(_Base):
    """One place to start in the whole film: no way to play it in pieces."""

    extra = ["-x264-params", "open-gop=1:keyint=24:min-keyint=24:bframes=3:scenecut=0"]
    # The limit is a minute of film; a short test film needs a shorter one.
    limit = "p.MAX_SEGMENT_S = 8"

    @classmethod
    def pack(cls) -> subprocess.CompletedProcess:
        code = f"import sys; from projectionist.engine import prepared_file as p; {cls.limit}; sys.exit(p.main(sys.argv[1:]))"
        ffmpeg = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(cls.source), "-map", "0:0", "-map", "0:1", "-c", "copy"]
        ffmpeg += ["-f", "mp4", "-movflags", MOVFLAGS, "pipe:1"]
        command = pack_command(ffmpeg, cls.out, cls.idx, video_codec="h264", audio_tracks=1)
        return subprocess.run([command[0], "-c", code, *command[3:]], capture_output=True, text=True, check=False)

    def test_it_gives_up_early_and_leaves_no_index(self) -> None:
        self.assertEqual(self.done.returncode, 3, self.done.stderr)
        self.assertIn("no picture to start on", self.done.stderr)
        self.assertFalse(self.idx.exists())


class TooBigPieceTests(OpenGopH264Tests):
    """Under a minute, but more than a browser takes in one piece."""

    limit = "p._MAX_PIECE_BYTES = 20_000"


del _Base


if __name__ == "__main__":
    unittest.main()
