"""A software encode is cut into segments of the asked length, whatever the frame rate."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from projectionist.engine.beside_copies import ffmpeg_args
from projectionist.engine.prepared_file import PreparedIndex, pack_command
from projectionist.engine.probe import MediaStream
from projectionist.engine.remux import SEGMENT_SECONDS, quality_transcode_command

FFMPEG = shutil.which("ffmpeg")


@unittest.skipUnless(FFMPEG, "ffmpeg is required")
class TranscodeSegmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.source = self.root / "film.mkv"
        # 12 frames a second: x264's own 250-frame limit would be 21 seconds.
        self.run_ffmpeg(
            [
                FFMPEG,
                "-y",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:size=160x90:rate=12:duration=30",
            ]
            + [
                "-f",
                "lavfi",
                "-i",
                "sine=duration=30",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-c:a",
                "aac",
                str(self.source),
            ]
        )

    def run_ffmpeg(self, argv, cwd=None) -> None:
        subprocess.run([str(part) for part in argv], cwd=cwd, check=True, timeout=60)

    def durations(self, folder: Path) -> list[float]:
        return [
            float(value)
            for value in re.findall(r"#EXTINF:([0-9.]+)", (folder / "stream.m3u8").read_text())
        ]

    def assert_even(self, durations: list[float]) -> None:
        self.assertGreater(len(durations), 2)
        for value in durations[:-1]:
            self.assertAlmostEqual(value, SEGMENT_SECONDS, delta=0.3)

    def test_a_live_transcode_from_the_start_and_from_a_resume(self) -> None:
        for offset in (0.0, 7.5):
            with self.subTest(offset=offset):
                folder = self.root / f"at{offset}"
                folder.mkdir()
                self.run_ffmpeg(
                    quality_transcode_command(
                        FFMPEG,
                        self.source,
                        max_width=160,
                        max_height=90,
                        max_bitrate_kbps=400,
                        offset_s=offset,
                    ),
                    cwd=folder,
                )
                self.assert_even(self.durations(folder))

    def test_an_encoded_copy_packs_into_even_segments(self) -> None:
        copy = self.root / "copy.projectionist"
        index = self.root / "copy.idx"
        audio = MediaStream(index=1, codec_type="audio", codec="aac", channels=1)
        encode = ffmpeg_args(
            self.source,
            video=MediaStream(index=0, codec_type="video", codec="h264", width=160, height=90),
            encode=True,
            audio=[(audio, "aac", 1)],
        )
        self.run_ffmpeg(pack_command(encode, copy, index, video_codec="h264", audio_tracks=1))
        folder = self.root / "packed"
        folder.mkdir()
        found = PreparedIndex.load(index, copy)
        assert found is not None
        (folder / "stream.m3u8").write_text(found.playlist())
        self.assert_even(self.durations(folder))


if __name__ == "__main__":
    unittest.main()
