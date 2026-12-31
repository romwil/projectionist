"""A film whose sound starts after its picture keeps that gap, however it is played.

A player reads the fragments' own times and ignores edit lists, so these tests do too.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from projectionist.engine.audio import (
    audio_encode_codec,
    build_audio_renditions,
    convert_late_tracks,
    start_audio_transcode,
)
from projectionist.engine.beside_copies import copy_path_for, index_path, make_copy
from projectionist.engine.late_sound import sound_is_late
from projectionist.engine.prepared_file import PreparedIndex
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.profiles import named_profile
from projectionist.engine.source import MediaAsset
from projectionist.playback.backends.file import FileBackend
from projectionist.playback.backends.plex import rewrap_command

FFMPEG = shutil.which("ffmpeg")
SOUND_AT = 8.0
KEY_EVERY = 3.0


def make_film(path: Path, *, sound_at: float = SOUND_AT, codec: str = "ac3", rate: int = 44100) -> Path:
    """24 seconds of picture with a keyframe every 3, and a tone that starts at ``sound_at``."""
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24:duration=24",
         "-itsoffset", str(sound_at), "-f", "lavfi", "-i", f"sine=440:sample_rate={rate}:duration={24 - sound_at}",
         "-c:v", "libx264", "-preset", "ultrafast", "-bf", "0", "-g", str(int(24 * KEY_EVERY)),
         "-pix_fmt", "yuv420p", "-c:a", codec, str(path)],
        check=True, capture_output=True, timeout=60,
    )
    return path


def tone_starts_at(folder: Path) -> float:
    """Seconds from the first picture to the tone in a finished run, as a player would hear it."""
    whole = folder / "whole.mp4"
    whole.write_bytes(
        (folder / "init.mp4").read_bytes() + b"".join(s.read_bytes() for s in sorted(folder.glob("seg_*.m4s")))
    )
    heard = subprocess.run(
        [FFMPEG, "-nostats", "-ignore_editlist", "1", "-i", str(whole), "-map", "0:v:0", "-map", "0:a:0",
         "-c:v", "copy", "-af", "silencedetect=noise=-40dB:duration=0.05", "-f", "null", "-"],
        check=True, capture_output=True, text=True, timeout=60,
    ).stderr
    first = re.search(r"silence_start: (-?[\d.]+)", heard)
    if first is None or float(first.group(1)) > 0.05:
        return 0.0
    ended = re.search(r"silence_end: ([\d.]+)", heard)
    return float(ended.group(1)) if ended else float("inf")


def film_asset(path: Path, codec: str = "ac3") -> MediaAsset:
    return MediaAsset(
        rating_key="rk-1", source_path=str(path), local_path=str(path), readable=True,
        probe=ProbeResult(
            container="mkv", format_name="matroska", duration_s=24.0, bitrate=1_000_000, size=1_000_000,
            streams=[
                MediaStream(index=0, codec_type="video", codec="h264", width=160, height=90),
                MediaStream(index=1, codec_type="audio", codec=codec, channels=1),
            ],
        ),
    )


@unittest.skipUnless(FFMPEG and shutil.which("ffprobe"), "ffmpeg is required")
class LateSoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name)
        cls.film = make_film(cls.root / "film.mkv")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def play(self, plan: str, at_ms: int, film: Path | None = None) -> tuple[float, float]:
        """``(where the run starts, when its tone starts)`` in seconds."""
        work = Path(tempfile.mkdtemp(dir=self.root))
        backend = FileBackend(
            film_asset(film or self.film), named_profile("safari"), plan, ffmpeg=FFMPEG, workdir=work,
        )
        started = backend.start(at_ms)
        backend._process.wait(timeout=60)
        backend.stop()
        return started.actual_start_ms / 1000, tone_starts_at(started.directory)

    def test_every_way_of_playing_the_file_keeps_the_gap(self) -> None:
        # From the start, into the silent stretch between two keyframes, and past it.
        for plan in ("remux", "audio", "transcode"):
            for at_ms in (0, 5_000, 13_000):
                with self.subTest(plan=plan, at_ms=at_ms):
                    start, tone = self.play(plan, at_ms)
                    self.assertAlmostEqual(start + tone, max(SOUND_AT, start), delta=0.06)

    def test_a_small_gap_is_kept_too(self) -> None:
        film = make_film(self.root / "small.mkv", sound_at=0.4, rate=48000)
        for plan in ("remux", "audio", "transcode"):
            with self.subTest(plan=plan):
                self.assertAlmostEqual(self.play(plan, 0, film)[1], 0.4, delta=0.06)

    def test_the_plex_stream_keeps_the_gap(self) -> None:
        source, out = self.root / "plex", self.root / "plex-out"
        source.mkdir()
        out.mkdir()
        subprocess.run(
            [FFMPEG, "-v", "error", "-i", str(self.film), "-map", "0:v", "-map", "0:a", "-c:v", "copy", "-c:a", "aac",
             "-f", "hls", "-hls_time", "3", "-hls_playlist_type", "vod", str(source / "index.m3u8")],
            check=True, capture_output=True, timeout=60,
        )
        command = rewrap_command(FFMPEG, str(source / "index.m3u8"), {})
        at = command.index("-headers")
        del command[at : at + 2]  # a local file takes no request headers
        subprocess.run(command, cwd=out, check=True, capture_output=True, timeout=60)
        self.assertAlmostEqual(tone_starts_at(out), SOUND_AT, delta=0.06)

    def test_a_prepared_copy_keeps_the_gap(self) -> None:
        def run(argv, _part):
            subprocess.run(argv, check=True, capture_output=True, timeout=60)
            return "complete"

        for codec in ("ac3", "aac"):
            with self.subTest(codec=codec):
                library, data = self.root / f"library-{codec}", self.root / f"data-{codec}"
                library.mkdir()
                film = make_film(library / "film.mkv", codec=codec)
                made = make_copy(
                    data, "rk-1", film, film_asset(film, codec).probe, plan="remux", budget_bytes=10**12, runner=run
                )
                self.assertEqual(made, "made")
                out = copy_path_for(film)
                ready = PreparedIndex.load(index_path(data, "rk-1"), out)
                folder = self.root / f"played-{codec}"
                folder.mkdir()
                (folder / "init.mp4").write_bytes(ready.init(0))
                (folder / "seg_0000.m4s").write_bytes(out.read_bytes()[ready.header :])
                self.assertAlmostEqual(tone_starts_at(folder), SOUND_AT, delta=0.06)

    def test_the_older_engine_keeps_the_gap(self) -> None:
        profile = named_profile("chrome")
        for offset_s, video_s in ((0.0, 0.0), (5.0, 3.0)):
            with self.subTest(offset_s=offset_s):
                folder = Path(tempfile.mkdtemp(dir=self.root))
                running = threading.Event()
                made = []
                start_audio_transcode(
                    self.film, folder, probe=film_asset(self.film).probe, file_size=1, duration_ms=24_000,
                    audio_codec=audio_encode_codec(profile), ffmpeg=FFMPEG, offset_s=offset_s,
                    caption_offset_s=video_s, attach=lambda process: made.append(process) or running.set() or True,
                )
                self.assertTrue(running.wait(20))
                made[0].wait(timeout=60)
                self.assertAlmostEqual(tone_starts_at(folder / "av"), SOUND_AT - video_s, delta=0.06)

    def test_a_late_language_is_converted_and_the_others_are_not(self) -> None:
        film = self.root / "two.mkv"
        subprocess.run(
            [FFMPEG, "-v", "error", "-i", str(self.film), "-f", "lavfi", "-i", "sine=300:duration=24",
             "-map", "0", "-map", "1", "-c", "copy", "-c:a:1", "ac3", str(film)],
            check=True, capture_output=True, timeout=60,
        )
        probe = film_asset(film).probe
        probe.streams.append(MediaStream(index=2, codec_type="audio", codec="ac3", channels=1, language="fra"))
        profile = named_profile("safari")
        tracks = build_audio_renditions(probe, profile)
        self.assertEqual([t.needs_transcode for t in tracks], [False, False])
        self.assertEqual([t.needs_transcode for t in convert_late_tracks(tracks, film, profile)], [True, False])


class SoundIsLateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.film = Path(self._tmp.name) / "film.mkv"
        self.film.write_bytes(b"x")
        self.now = 0.0
        self.reads: list[int] = []

    def late(self, gap, index=1) -> bool:
        return sound_is_late(
            self.film, index, reader=lambda _path, i: self.reads.append(i) or gap, clock=lambda: self.now
        )

    def test_only_a_gap_people_notice_counts(self) -> None:
        self.assertFalse(self.late(-0.007, 1))
        self.assertFalse(self.late(0.05, 2))
        self.assertTrue(self.late(11.006, 3))

    def test_the_file_is_read_once_until_it_changes(self) -> None:
        self.assertTrue(self.late(8.0))
        self.assertTrue(self.late(0.0))
        self.assertEqual(len(self.reads), 1)
        self.film.write_bytes(b"another file")
        self.assertFalse(self.late(0.0))

    def test_a_read_that_failed_is_tried_again_later(self) -> None:
        self.assertFalse(self.late(None))
        self.assertFalse(self.late(8.0))  # the play and its playlist agree
        self.now = 61.0
        self.assertTrue(self.late(8.0))

    def test_a_missing_file_is_not_late(self) -> None:
        self.assertFalse(sound_is_late("/nowhere/film.mkv", 1))
        self.assertFalse(sound_is_late(None, 1))


if __name__ == "__main__":
    unittest.main()
