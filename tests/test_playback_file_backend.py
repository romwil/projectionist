"""Native Play phase 1: the file and copy backends over the engine's own producers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.profiles import named_profile
from projectionist.engine.source import MediaAsset
from projectionist.playback.backends.base import default_spawner
from projectionist.playback.backends.file import CopyBackend, FileBackend, is_4k_or_hdr


def asset(*, width=1920, height=1080, hdr="", codec="h264", audio="aac", path="/media/placeholder.mkv"):
    return MediaAsset(
        rating_key="rk-1",
        source_path=path,
        local_path=path,
        readable=True,
        probe=ProbeResult(
            container="mkv",
            format_name="matroska",
            duration_s=7200.0,
            bitrate=10_000_000,
            size=9_000_000_000,
            streams=[
                MediaStream(index=0, codec_type="video", codec=codec, width=width, height=height, hdr=hdr),
                MediaStream(index=1, codec_type="audio", codec=audio, channels=6, language="eng"),
                MediaStream(index=2, codec_type="audio", codec="aac", channels=2, language="fra"),
            ],
        ),
    )


class RecordingSpawner:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Path]] = []
        self.processes: list["FakeProcess"] = []

    def __call__(self, argv, cwd):
        self.calls.append((list(argv), Path(cwd)))
        process = FakeProcess(1000 + len(self.calls))
        self.processes.append(process)
        return process


class FakeProcess:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15

    def wait(self, timeout=None):
        self.code = -15 if self.code is None else self.code
        return self.code


def keyframes_every_4s(path: Path, offset_s: float):
    return float(int(offset_s // 4) * 4)


class FileBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.work = Path(self._tmp.name)
        self.spawn = RecordingSpawner()
        self.chrome = named_profile("chrome")

    def tearDown(self) -> None:
        from projectionist.playback.encode_cap import reset_encode_slots

        reset_encode_slots()
        self._tmp.cleanup()

    def backend(self, plan, media=None, **kwargs):
        return FileBackend(
            media or asset(),
            self.chrome,
            plan,
            ffmpeg="ffmpeg",
            workdir=self.work,
            spawner=self.spawn,
            anchor_probe=keyframes_every_4s,
            **kwargs,
        )

    def test_each_copy_plan_starts_at_a_keyframe_at_or_before_the_target(self) -> None:
        for plan in ("direct", "remux", "try", "audio"):
            with self.subTest(plan=plan):
                started = self.backend(plan).start(601_500)
                self.assertEqual(started.actual_start_ms, 600_000)
                self.assertLessEqual(started.actual_start_ms, 601_500)
                self.assertEqual(started.init_name, "init.mp4")

    def test_a_failover_backend_never_reuses_a_run_folder(self) -> None:
        # Failover makes a new backend of the same kind (audio -> transcode). Its run
        # must not land in the failed run's folder, where the stopped packer can still
        # write a finished playlist and the new run overwrites seg_0000.
        first = self.backend("audio").start(0).directory
        (first / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n")
        second = self.backend("transcode").start(0).directory
        self.assertNotEqual(first, second)
        self.assertFalse((second / "stream.m3u8").exists())

    def test_ffmpeg_gets_the_requested_time(self) -> None:
        self.backend("remux").start(601_500)
        argv, cwd = self.spawn.calls[-1]
        self.assertIn("601.500", argv)
        self.assertIn("-noaccurate_seek", argv)
        self.assertIn("fmp4", argv)
        self.assertTrue(cwd.is_dir())

    def test_from_zero_needs_no_anchor_probe(self) -> None:
        calls = []
        backend = FileBackend(
            asset(), self.chrome, "remux", ffmpeg="ffmpeg", workdir=self.work, spawner=self.spawn,
            anchor_probe=lambda p, s: calls.append(s) or 0.0,
        )
        self.assertEqual(backend.start(0).actual_start_ms, 0)
        self.assertEqual(calls, [])

    def test_seek_restarts_the_process_in_a_new_run_and_reports_the_new_anchor(self) -> None:
        backend = self.backend("remux")
        first = backend.start(10_000)
        second = backend.seek(1_234_567)
        self.assertNotEqual(first.directory, second.directory)
        self.assertEqual(second.actual_start_ms, 1_232_000)
        self.assertEqual(self.spawn.processes[0].code, -15)
        self.assertEqual(backend.pids(), [self.spawn.processes[1].pid])

    def test_transcode_is_libx264_at_most_1080_lines(self) -> None:
        backend = self.backend("transcode")
        started = backend.start(42_000)
        self.assertEqual(started.actual_start_ms, 42_000)
        argv = self.spawn.calls[-1][0]
        self.assertIn("libx264", argv)
        scale = argv[argv.index("-vf") + 1]
        self.assertIn("min(ih,1080)", scale)

    def _bitrate(self) -> str:
        argv = self.spawn.calls[-1][0]
        return argv[argv.index("-b:v") + 1]

    def test_a_conversion_uses_the_quality_picked_for_this_play(self) -> None:
        self.backend("transcode", convert_quality="1080p-20").start(0)
        self.assertEqual(self._bitrate(), "20000k")

    def test_a_chosen_quality_wins_over_the_one_picked_for_this_play(self) -> None:
        backend = self.backend("transcode", convert_quality="1080p-20")
        backend.set_quality("720p")
        self.assertEqual(self._bitrate(), "4000k")

    def test_a_second_conversion_at_once_stays_at_eight(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=32):
            self.backend("transcode", convert_quality="1080p-20").start(0)
            self.backend("transcode", convert_quality="1080p-20").start(0)
        self.assertEqual(self._bitrate(), "8000k")

    def test_never_software_transcodes_4k_or_hdr(self) -> None:
        for media in (asset(width=3840, height=2160), asset(hdr="hdr10"), asset(hdr="hlg"), asset(hdr="dolby-vision")):
            with self.subTest(media=media.probe.streams[0]):
                self.assertTrue(is_4k_or_hdr(media))
                with self.assertRaises(ValueError):
                    self.backend("transcode", media)
                remux = self.backend("remux", media)
                with self.assertRaises(ValueError):
                    remux.set_quality("720p")

    def test_quality_step_moves_a_remux_to_transcode_and_back(self) -> None:
        backend = self.backend("remux")
        backend.start(0)
        backend.note_position(90_000)
        started = backend.set_quality("720p")
        self.assertEqual(started.actual_start_ms, 90_000)
        argv = self.spawn.calls[-1][0]
        self.assertIn("libx264", argv)
        self.assertIn("min(ih,720)", argv[argv.index("-vf") + 1])
        backend.set_quality("original")
        self.assertIn("copy", self.spawn.calls[-1][0])

    def test_audio_choice_maps_that_stream(self) -> None:
        backend = self.backend("remux")
        backend.set_audio("2")
        backend.start(0)
        argv = self.spawn.calls[-1][0]
        self.assertIn("0:2", argv)
        self.assertNotIn("0:a:0", argv)

    def test_audio_plan_uses_the_packer_with_the_chosen_stream(self) -> None:
        backend = self.backend("audio", asset(audio="truehd"))
        backend.set_audio("2")
        backend.start(0)
        argv = self.spawn.calls[-1][0]
        self.assertEqual(argv[0], sys.executable)
        self.assertTrue(argv[3].endswith("copied_hls.py"))
        self.assertIn("0:2", argv)
        self.assertNotIn("0:a:0", argv)

    def test_a_track_the_device_cannot_play_is_converted_not_copied(self) -> None:
        # Chrome has no AC-3. The first track plays when nobody chose, so it is the
        # one that decides, not the AAC track after it.
        for plan in ("direct", "remux", "try"):
            with self.subTest(plan=plan):
                self.backend(plan, asset(audio="ac3")).start(0)
                argv = self.spawn.calls[-1][0]
                self.assertIn("0:a:0", argv)
                self.assertEqual(argv[argv.index("-c:a") + 1], "aac")

    def test_choosing_a_track_decides_whether_its_sound_is_converted(self) -> None:
        media = asset(audio="aac")
        media.probe.streams[2] = MediaStream(index=2, codec_type="audio", codec="ac3", channels=6, language="fra")
        backend = self.backend("remux", media)
        backend.start(0)
        self.assertNotIn("aac", self.spawn.calls[-1][0])
        backend.set_audio("2")
        backend.start(0)
        argv = self.spawn.calls[-1][0]
        self.assertIn("0:2", argv)
        self.assertEqual(argv[argv.index("-c:a") + 1], "aac")
        backend.set_audio("1")
        backend.start(0)
        self.assertNotIn("aac", self.spawn.calls[-1][0])

    def test_a_converted_track_keeps_its_own_channels(self) -> None:
        # Counted from the chosen track, not the first: Chrome takes 5.1 only when it is named.
        media = asset(audio="aac")
        media.probe.streams[1] = MediaStream(index=1, codec_type="audio", codec="aac", channels=2, language="eng")
        media.probe.streams[2] = MediaStream(index=2, codec_type="audio", codec="ac3", channels=6, language="fra")
        chosen = self.backend("remux", media)
        chosen.set_audio("2")
        chosen.start(0)
        media.probe.streams[1], media.probe.streams[2] = (
            MediaStream(index=1, codec_type="audio", codec="ac3", channels=6, language="fra"),
            MediaStream(index=2, codec_type="audio", codec="aac", channels=2, language="eng"),
        )
        self.backend("remux", media).start(0)
        chosen_argv, first_argv = (call[0] for call in self.spawn.calls[-2:])
        self.assertEqual([a for a in chosen_argv if a != "0:2"], [a for a in first_argv if a != "0:a:0"])

    def test_health_dead_when_ffmpeg_exits_before_finishing(self) -> None:
        backend = self.backend("remux")
        backend.start(0)
        self.assertEqual(backend.health(), "ok")
        self.spawn.processes[-1].code = 1
        self.assertEqual(backend.health(), "dead")

    def test_health_ok_when_ffmpeg_finished_the_playlist(self) -> None:
        backend = self.backend("remux")
        started = backend.start(0)
        (started.directory / "stream.m3u8").write_text("#EXTM3U\n#EXTINF:6,\nseg_0000.m4s\n#EXT-X-ENDLIST\n")
        self.spawn.processes[-1].code = 0
        self.assertEqual(backend.health(), "ok")

    def test_health_dead_after_two_missing_segments(self) -> None:
        backend = self.backend("remux")
        backend.start(0)
        for _ in range(2):
            with self.assertRaises(FileNotFoundError):
                backend.segment("seg_0009.m4s")
        self.assertEqual(backend.health(), "dead")

    def test_segment_refuses_paths_outside_the_run(self) -> None:
        backend = self.backend("remux")
        backend.start(0)
        for name in ("../x", "/etc/passwd", ".hidden", "a/b.m4s"):
            with self.assertRaises(ValueError):
                backend.segment(name)

    def test_unknown_plan_and_missing_file_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.backend("plex")
        with self.assertRaises(ValueError):
            FileBackend(MediaAsset(rating_key="rk"), self.chrome, "remux", ffmpeg="ffmpeg", workdir=self.work)

    def test_copy_backend_remuxes_the_copy_and_refuses_lower_quality(self) -> None:
        copy = CopyBackend(
            asset(path="/copies/rk-1.mp4"), self.chrome, workdir=self.work, ffmpeg="ffmpeg",
            spawner=self.spawn, anchor_probe=keyframes_every_4s,
        )
        self.assertEqual(copy.kind, "copy")
        copy.start(5_000)
        self.assertIn("/copies/rk-1.mp4", self.spawn.calls[-1][0])
        with self.assertRaises(ValueError):
            copy.set_quality("720p")
        with self.assertRaises(ValueError):
            CopyBackend(asset(), self.chrome, workdir=self.work, ffmpeg="ffmpeg", plan="transcode")


class RealProcessTests(unittest.TestCase):
    """``stop`` really ends the producer (and anything it started)."""

    def test_stop_leaves_no_pid_alive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            class Sleeper(FileBackend):
                def _argv(self, at_ms):
                    return ["/bin/sh", "-c", "sleep 30 & sleep 30"]

            backend = Sleeper(asset(), named_profile("chrome"), "remux", ffmpeg="ffmpeg", workdir=Path(tmp), spawner=default_spawner, anchor_probe=keyframes_every_4s)
            backend.start(0)
            pid = backend.pids()[0]
            group = os.getpgid(pid)
            backend.stop()
            self.assertEqual(backend.pids(), [])
            deadline = time.time() + 3
            alive = True
            while time.time() < deadline and alive:
                listing = subprocess.run(["ps", "-o", "pid=", "-g", str(group)], capture_output=True, text=True).stdout.split()
                alive = bool(listing)
                time.sleep(0.05)
            self.assertFalse(alive, "a process from the run is still alive")


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class RealFfmpegTests(unittest.TestCase):
    """A real remux run from a mid-file position: zero-based fMP4 HLS in its own run folder."""

    def test_remux_run_publishes_fmp4_from_the_anchor(self) -> None:
        ffmpeg = shutil.which("ffmpeg")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "clip.mkv"
            subprocess.run(
                [ffmpeg, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=24",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "24",
                 "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)],
                check=True,
            )
            media = asset(path=str(src), width=320, height=180)
            backend = FileBackend(media, named_profile("chrome"), "remux", ffmpeg=ffmpeg, workdir=root / "work")
            started = backend.start(9_000)
            self.assertEqual(started.actual_start_ms, 8_000)
            deadline = time.time() + 20
            while time.time() < deadline and backend.health() == "ok" and "#EXT-X-ENDLIST" not in (backend.media_playlist() or ""):
                time.sleep(0.1)
            playlist = backend.media_playlist() or ""
            self.assertIn("#EXT-X-ENDLIST", playlist)
            self.assertIn('#EXT-X-MAP:URI="init.mp4"', playlist)
            self.assertEqual(backend.health(), "ok")
            self.assertTrue((started.directory / "init.mp4").is_file())
            first = backend.segment("seg_0000.m4s")
            self.assertTrue(first.path.is_file())
            backend.stop()


if __name__ == "__main__":
    unittest.main()
