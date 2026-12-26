"""A prepared file played without ffmpeg: the backend, the session and the routes."""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.engine import beside_copies
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.source import MediaAsset
from projectionist.playback.backends.prepared import TrackNotHere, prepared_peak_bps, prepared_segment
from tests.test_playback_routes import _Base

KEY = "100001"
SECONDS = 20


def _run(command: list[str], _destination: Path) -> str:
    return "complete" if subprocess.run(command, check=False).returncode == 0 else "failed"


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is required")
class PreparedPlayTests(_Base):
    """One real small film, with its real copy, opened through the routes."""

    native_play = True

    def setUp(self) -> None:
        super().setUp()
        folder = self.data_dir / "library"
        folder.mkdir()
        self.media = folder / "placeholder.mkv"
        sound = ["-f", "lavfi", "-i", f"sine=440:d={SECONDS}"]
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=320x180:r=24:d={SECONDS}", *sound, *sound, *sound]
            + ["-map", "0", "-map", "1", "-map", "2", "-map", "3", "-c:v", "libx264", "-preset", "ultrafast", "-g", "48"]
            + ["-c:a", "aac", str(self.media)],
            check=True,
        )
        self.asset = MediaAsset(
            rating_key=KEY,
            source_path="/media/placeholder.mkv",
            local_path=str(self.media),
            readable=True,
            probe=ProbeResult(
                container="mkv",
                format_name="matroska,webm",
                duration_s=float(SECONDS),
                bitrate=1_000_000,
                size=self.media.stat().st_size,
                streams=[
                    MediaStream(index=0, codec_type="video", codec="h264", profile="High", width=320, height=180, level="41"),
                    MediaStream(index=1, codec_type="audio", codec="aac", language="eng", channels=2, default=True),
                    MediaStream(index=2, codec_type="audio", codec="aac", language="fra", channels=2, title="French"),
                    MediaStream(index=3, codec_type="audio", codec="aac", language="deu", channels=2),
                ],
            ),
        )
        made = beside_copies.make_copy(
            self.data_dir, KEY, self.media, self.asset.probe, plan="audio", budget_bytes=10**9, runner=_run, languages={"fra"}
        )
        self.assertEqual(made, "made")
        self.copy = folder / "placeholder.projectionist"
        self.service = self.new_service()
        self.addCleanup(beside_copies._HELD.clear)
        for target, value in (
            ("projectionist.engine.routes.describe_title", self.asset),
            ("projectionist.engine.routes.household_media_source", None),
            ("projectionist.library.playback.resolve_episode_markers", {}),
        ):
            patcher = patch(target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def new_service(self):
        """The real backends, as after a start of the app."""
        from projectionist.engine.routes import _db, _settings

        service = self.native_routes.NativePlayService(
            db_factory=_db, settings_factory=_settings, data_dir=self.data_dir, first_segment_wait_s=10.0
        )
        self.native_routes.set_service(service)
        return service

    def play(self, **body) -> dict:
        opened = self.client.post("/api/playback/sessions", json={"rating_key": KEY, "client": "web", **body})
        self.assertEqual(opened.status_code, 200, opened.text)
        return opened.json()

    def media_get(self, body: dict, path: str):
        return self.client.get(body["master_url"].replace("master.m3u8", path))

    def stats(self, body: dict) -> dict:
        return self.client.get(f"/api/playback/sessions/{body['session_id']}/stats").json()

    def test_it_is_ready_at_once_with_the_whole_film_and_no_process(self) -> None:
        body = self.play(offset_ms=12_000)
        self.assertEqual((body["state"], body["backend"], body["start_offset_ms"], body["position_ms"]), ("ready", "copy", 0, 12_000))
        text = self.media_get(body, "e1/media.m3u8").text
        self.assertIn("#EXT-X-START:TIME-OFFSET=12.000,PRECISE=YES", text)
        self.assertIn("#EXT-X-ENDLIST", text)
        stats = self.stats(body)
        self.assertEqual((stats["processes"], stats["health"], stats["swaps"]), (0, "ok", []))
        self.assertFalse(list(self.data_dir.glob("playback/sessions/*/runs/*/*.m4s")))

    def test_the_segments_play(self) -> None:
        body = self.play()
        header = self.media_get(body, "e1/r1/init.mp4")
        segment = self.media_get(body, "e1/r1/seg_0002.m4s")
        self.assertEqual((header.status_code, segment.status_code), (200, 200))
        self.assertEqual(int(segment.headers["content-length"]), len(segment.content))
        self.assertIn("private", segment.headers["cache-control"])
        piece = self.data_dir / "piece.mp4"
        piece.write_bytes(header.content + segment.content)
        check = subprocess.run(["ffmpeg", "-v", "error", "-i", str(piece), "-f", "null", "-"], capture_output=True, check=False)
        self.assertEqual((check.returncode, check.stderr), (0, b""))
        self.assertEqual(self.media_get(body, "e1/r1/seg_9999.m4s").status_code, 404)

    def test_the_playlist_names_the_real_peak_without_looking_for_segment_files(self) -> None:
        from projectionist.playback.playlist import measured_peak_bps
        from projectionist.playback.session import Run

        body = self.play()
        directory = next(self.data_dir.glob("playback/sessions/*/runs/copy-001"))
        sizes = [
            len(self.media_get(body, f"e1/r1/{name}").content) * 8 / float(seconds)
            for seconds, name in re.findall(r"#EXTINF:([\d.]+),\n(seg_\d+\.m4s)", (directory / "stream.m3u8").read_text())
        ]
        peak = prepared_peak_bps(directory)
        self.assertAlmostEqual(peak, max(sizes), delta=2)
        run = Run(index=1, epoch=1, kind="copy", plan="direct", start_ms=0, directory=str(directory))
        with patch("projectionist.playback.playlist.run_segments", side_effect=AssertionError("looked for files")):
            self.assertEqual(measured_peak_bps(run), peak)

    def test_a_copy_made_again_is_not_played_under_the_old_playlist(self) -> None:
        import os

        from projectionist.playback.backends.prepared import prepared_segment

        self.play()
        run = next(self.data_dir.glob("playback/sessions/*/runs/copy-001"))
        name = next(line for line in (run / "stream.m3u8").read_text().splitlines() if line.endswith(".m4s"))
        self.assertIsNotNone(prepared_segment(run, name))
        changed = self.copy.stat().st_mtime_ns + 1_000_000_000
        os.utime(self.copy, ns=(changed, changed))
        self.assertIsNone(prepared_segment(run, name))

    def test_a_player_that_starts_over_is_not_sent_to_the_lost_file(self) -> None:
        body = self.play()
        self.copy.unlink()
        self.assertIn("e2/media.m3u8", self.media_get(body, "master.m3u8").text)

    def test_nothing_that_names_a_file_on_the_server_can_be_fetched(self) -> None:
        body = self.play()
        runs = next(self.data_dir.glob("playback/sessions/*/runs"))
        self.assertIn(str(self.copy), (runs / "copy-001.json").read_text())
        for path in (runs / "copy-001").iterdir():
            self.assertNotIn(str(self.data_dir).encode(), path.read_bytes(), path.name)
        for name in ("e1/r1/copy-001.json", "e1/r1/prepared.json", "r1/copy-001.json"):
            self.assertEqual(self.media_get(body, name).status_code, 404, name)

    def test_asking_for_original_quality_when_the_file_is_gone_moves_on(self) -> None:
        body = self.play()
        self.copy.unlink()
        moved = self.client.post(
            f"/api/playback/sessions/{body['session_id']}/quality", json={"quality": "original", "offset_ms": 9_000}
        )
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual((moved.json()["backend"], moved.json()["position_ms"]), ("file", 9_000))
        self.assertEqual([s["reason"] for s in moved.json()["swaps"]], ["backend_dead"])

    def test_a_seek_when_the_file_is_gone_moves_on_and_says_why(self) -> None:
        body = self.play()
        self.copy.unlink()
        moved = self.client.post(f"/api/playback/sessions/{body['session_id']}/seek", json={"position_ms": 9_000}).json()
        self.assertEqual((moved["backend"], moved["position_ms"]), ("file", 9_000))
        self.assertEqual([s["reason"] for s in moved["swaps"]], ["backend_dead"])

    def test_a_language_it_carries_needs_no_other_source(self) -> None:
        body = self.play()
        moved = self.client.post(
            f"/api/playback/sessions/{body['session_id']}/audio", json={"audio_stream_id": "2", "offset_ms": 9_000}
        ).json()
        self.assertEqual((moved["backend"], moved["start_offset_ms"], moved["position_ms"]), ("copy", 0, 9_000))
        self.assertEqual([t["id"] for t in moved["audio_tracks"] if t["selected"]], ["2"])
        self.assertIn('NAME="French"', self.media_get(moved, "master.m3u8").text)
        one = self.media_get(body, "r1/seg_0001.m4s").content
        two = self.media_get(moved, "r2/seg_0001.m4s").content
        self.assertNotEqual(one, two)
        self.assertEqual(self.stats(moved)["processes"], 0)

    def test_a_language_it_lacks_comes_from_the_original_at_the_same_spot(self) -> None:
        body = self.play()
        moved = self.client.post(
            f"/api/playback/sessions/{body['session_id']}/audio", json={"audio_stream_id": "3", "offset_ms": 9_000}
        ).json()
        self.assertEqual((moved["backend"], moved["position_ms"]), ("file", 9_000))
        self.assertLessEqual(moved["start_offset_ms"], 9_000)
        self.assertGreater(moved["start_offset_ms"], 4_000)
        self.assertEqual([s["reason"] for s in moved["swaps"]], ["audio_unavailable"])

    def test_a_server_seek_keeps_the_file(self) -> None:
        body = self.play()
        moved = self.client.post(f"/api/playback/sessions/{body['session_id']}/seek", json={"position_ms": 15_000}).json()
        self.assertEqual((moved["backend"], moved["start_offset_ms"], moved["position_ms"]), ("copy", 0, 15_000))

    def test_a_restart_of_the_app_changes_nothing_for_the_player(self) -> None:
        body = self.play(offset_ms=12_000)
        before = self.media_get(body, "e1/r1/seg_0003.m4s").content
        beside_copies._HELD.clear()
        self.new_service().startup()
        self.assertEqual(self.media_get(body, "e1/r1/seg_0003.m4s").content, before)
        now = self.client.get(f"/api/playback/sessions/{body['session_id']}").json()
        self.assertEqual((now["version"], now["backend"], now["swaps"]), (1, "copy", []))
        self.assertTrue(beside_copies._held(KEY))

    def test_a_file_that_vanishes_goes_on_from_where_the_viewer_is(self) -> None:
        body = self.play()
        url = f"/api/playback/sessions/{body['session_id']}"
        self.client.post(f"{url}/progress", json={"time_ms": 8_000, "duration_ms": 20_000, "state": "playing"})
        self.copy.unlink()
        self.assertEqual(self.media_get(body, "e1/r1/seg_0003.m4s").status_code, 404)
        # Whichever comes first: the player's report, or another request for the playlist.
        self.assertEqual(self.media_get(body, "e1/media.m3u8").status_code, 404)
        now = self.client.get(url).json()
        self.assertEqual((now["backend"], now["position_ms"], now["version"]), ("file", 8_000, 2))
        self.assertLessEqual(now["start_offset_ms"], 8_000)

    def test_stopping_lets_go_of_the_file(self) -> None:
        body = self.play()
        self.assertTrue(beside_copies._held(KEY))
        self.client.post(f"/api/playback/sessions/{body['session_id']}/stop", json={"time_ms": 1_000})
        self.assertFalse(beside_copies._held(KEY))

    def test_a_lower_quality_comes_from_the_original(self) -> None:
        asset = beside_copies.ready_asset(self.data_dir, KEY)
        from projectionist.playback.backends.prepared import PreparedBackend

        backend = PreparedBackend(asset, workdir=self.data_dir / "runs", holder="s")
        with self.assertRaises(ValueError):
            backend.configure(quality="720p")
        with self.assertRaises(TrackNotHere):
            backend.configure(audio_id="3")
        started = backend.start(5_000)
        assert started.directory is not None
        self.assertIsNone(prepared_segment(started.directory, "seg_9999.m4s"))
        self.assertEqual(backend.pids(), [])


del _Base


if __name__ == "__main__":
    unittest.main()
