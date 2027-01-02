"""Native Play phase 1: Plex as a backend, over the existing library playback code."""

from __future__ import annotations

import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.playback import PlaybackError, PlexCannotPlayError, reset_playback_sessions
from projectionist.playback.backends.plex import PlexBackend, rewrap_command, variant_url
from tests.playback_helpers import _ensure_playback_secret

PLEX = "http://plex.test:32400"
TOKEN = "member-plex-token"
MASTER = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=8000000\nsession/abc/base/index.m3u8\n"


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


class PlexBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_playback_sessions()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _ensure_playback_secret()
        self.db = Database(self.root / "play.db")
        self.db.upsert_library_item(
            {
                "rating_key": "rk-1",
                "media_type": "movie",
                "title": "Placeholder Film",
                "content_rating": "PG",
                "duration_ms": 7_200_000,
            }
        )
        self.settings = Settings(plex_url=PLEX, plex_token=TOKEN)
        self.user = type("U", (), {"id": "member-1", "is_youth": False, "role": "member"})()
        self.urls: list[str] = []
        self.argvs: list[list[str]] = []
        self.processes: list[FakeProcess] = []
        # Seconds into the film where Plex's stream begins. None: just where it was asked to.
        self.stream_begins: float | None = None

    def tearDown(self) -> None:
        reset_playback_sessions()
        self.db.close()
        self._tmp.cleanup()

    def fetch(self, url, **_kwargs):
        self.urls.append(url)
        return MASTER, "application/vnd.apple.mpegurl", 200, url

    def spawn(self, argv, cwd):
        self.argvs.append(list(argv))
        asked = float(self.starts()[-1]["offset"][0])
        begins = asked if self.stream_begins is None else self.stream_begins
        # What ffmpeg says about its input. Plex's clock is ten seconds ahead of the film's.
        (Path(cwd) / "ffmpeg.log").write_text(
            f"Input #0, hls, from 'x':\n  Duration: 02:00:00.00, start: {begins + 10:.6f}, bitrate: 0 kb/s\n"
        )
        process = FakeProcess(5000 + len(self.argvs))
        self.processes.append(process)
        return process

    def backend(self, **kwargs) -> PlexBackend:
        return PlexBackend(
            {"rating_key": "rk-1"},
            self.user,
            None,
            db=self.db,
            settings=self.settings,
            workdir=self.root / "work",
            fetch=self.fetch,
            spawner=self.spawn,
            parent_session_id="native-1",
            **kwargs,
        )

    def starts(self) -> list[dict]:
        return [parse_qs(urlparse(u).query) for u in self.urls if "start.m3u8" in u]

    def test_fresh_start_sends_offset_zero(self) -> None:
        started = self.backend().start(0)
        self.assertEqual(started.actual_start_ms, 0)
        self.assertEqual(self.starts()[0]["offset"], ["0"])

    def test_start_at_a_resume_point_sends_that_offset(self) -> None:
        started = self.backend().start(600_000)
        self.assertEqual(started.actual_start_ms, 600_000)
        self.assertEqual(self.starts()[0]["offset"], ["600"])

    def test_a_start_is_where_plex_really_began(self) -> None:
        """Plex cuts a copied film every ten seconds, each piece from the keyframe before."""
        self.stream_begins = 18.0
        backend = self.backend()
        self.assertEqual(backend.start(28_112).actual_start_ms, 18_000)
        self.stream_begins = 1222.452
        self.assertEqual(backend.seek(1_234_700).actual_start_ms, 1_222_452)
        self.stream_begins = 1232.977
        self.assertEqual(backend.set_quality("720p").actual_start_ms, 1_232_977)
        self.assertEqual(self.starts()[-1]["offset"], ["1234"])  # still asks for the viewer's place

    def test_a_skip_near_the_start_begins_at_the_start(self) -> None:
        self.stream_begins = -0.02  # the sound, a moment before the first picture
        self.assertEqual(self.backend().start(5_000).actual_start_ms, 0)

    def test_ffmpeg_is_asked_to_say_where_its_input_begins(self) -> None:
        argv = rewrap_command("ffmpeg", "http://plex.test/x.m3u8", {})
        self.assertEqual(argv[argv.index("-loglevel") + 1], "info")

    def test_a_start_nobody_can_read_is_the_place_asked_for(self) -> None:
        for said in ("", "  Duration: N/A, start: 3.000000, bitrate: N/A\n", "  Duration: N/A, start: 99999.0, bitrate: N/A\n"):
            def spawn(argv, cwd, said=said):
                (Path(cwd) / "ffmpeg.log").write_text(said)
                process = FakeProcess(1)
                process.code = 1  # gave up: nothing more to wait for
                return process

            backend = self.backend()
            backend._spawn = spawn
            self.assertEqual(backend.start(28_112).actual_start_ms, 28_112)

    def test_a_silent_ffmpeg_is_not_waited_for_long(self) -> None:
        now = [0.0]

        def pause(seconds: float) -> None:
            now[0] += seconds

        backend = self.backend(clock=lambda: now[0])
        backend._spawn = lambda argv, cwd: FakeProcess(1)
        backend._pause = pause
        self.assertEqual(backend.start(28_112).actual_start_ms, 28_112)
        self.assertTrue(2 <= now[0] <= 8, now[0])

    def test_plex_decides_on_each_start_first(self) -> None:
        """Without it Plex reuses the last decision made for this app: a member's 720p is
        ignored, or lands on someone else's play."""
        backend = self.backend()
        backend.start(0)
        backend.set_quality("720p")
        asked = [u for u in self.urls if "/decision?" in u or "start.m3u8" in u]
        self.assertEqual(["decision" if "/decision?" in u else "start" for u in asked], ["decision", "start"] * 2)
        for decision, start in zip(asked[::2], asked[1::2]):
            self.assertEqual(urlparse(decision).query, urlparse(start).query)
        self.assertEqual(self.starts()[-1]["videoResolution"], ["1280x720"])
        self.assertNotIn(TOKEN, "".join(asked))

    def test_a_failed_decision_still_starts(self) -> None:
        def fetch(url, **kwargs):
            if "/decision?" in url:
                raise PlaybackError("Plex is unreachable.", status_code=502)
            return PlexBackendTests.fetch(self, url, **kwargs)

        backend = self.backend()
        backend._fetch = fetch
        backend.start(0)
        self.assertEqual(len(self.starts()), 1)

    def refusing(self, code: str, text: str, *, start_works: bool = False):
        """Plex's decision, then its answer to the start."""

        def fetch(url, **kwargs):
            if "/decision?" in url:
                body = f'<MediaContainer transcodeDecisionCode="{code}" transcodeDecisionText="{text}"/>'
                return body.encode(), "text/xml", 200, url
            if "start.m3u8" in url and not start_works:
                raise PlaybackError("Plex HTTP 400", status_code=502)
            return PlexBackendTests.fetch(self, url, **kwargs)

        backend = self.backend()
        backend._fetch = fetch
        return backend

    def test_a_file_plex_calls_unplayable_says_so(self) -> None:
        backend = self.refusing("2003", "File is unplayable. DoVi (Profile 5) color space is not supported.")
        with self.assertRaises(PlexCannotPlayError) as caught:
            backend.start(0)
        self.assertIn("Dolby Vision", caught.exception.explain("in this browser"))
        with self.assertRaises(PlexCannotPlayError) as caught:
            self.refusing("2003", "File is unplayable.").start(0)
        self.assertNotIn("Dolby Vision", caught.exception.explain("in this browser"))

    def test_any_other_refused_start_is_not_called_unplayable(self) -> None:
        with self.assertRaises(PlaybackError) as caught:
            self.refusing("1001", "Direct play not available; Conversion OK.").start(0)
        self.assertNotIsInstance(caught.exception, PlexCannotPlayError)

    def test_a_start_that_works_wins_over_the_decision(self) -> None:
        self.refusing("2003", "File is unplayable.", start_works=True).start(0)
        self.assertEqual(len(self.starts()), 1)

    def test_seek_opens_a_new_transcode_session(self) -> None:
        backend = self.backend()
        backend.start(0)
        first = backend.library.plex_session_id
        backend.seek(1_200_000)
        self.assertNotEqual(backend.library.plex_session_id, first)
        sessions = [q["session"][0] for q in self.starts()]
        self.assertEqual(len(set(sessions)), 2)
        self.assertEqual(self.starts()[-1]["offset"], ["1200"])
        self.assertEqual(self.processes[0].code, -15)
        self.assertEqual(backend.pids(), [self.processes[1].pid])

    def test_rewrap_reads_the_variant_with_the_token_in_a_header_only(self) -> None:
        backend = self.backend()
        backend.start(0)
        argv = self.argvs[-1]
        url = argv[argv.index("-i") + 1]
        self.assertEqual(url.split("?")[0], f"{PLEX}/video/:/transcode/universal/session/abc/base/index.m3u8")
        self.assertNotIn(TOKEN, url)
        headers = argv[argv.index("-headers") + 1]
        self.assertIn(f"X-Plex-Token: {TOKEN}", headers)
        self.assertEqual([item for item in argv if TOKEN in item], [headers])
        self.assertIn("fmp4", argv)
        self.assertNotIn("-copyts", argv)
        self.assertEqual(argv[argv.index("-c:v") + 1], "copy")
        self.assertEqual(argv[argv.index("-c:a") + 1], "aac")

    def test_no_plex_token_in_any_returned_playlist_text(self) -> None:
        backend = self.backend()
        started = backend.start(0)
        (started.directory / "stream.m3u8").write_text(
            '#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:4.0,\nseg_0000.m4s\n'
        )
        text = backend.media_playlist() or ""
        self.assertIn("seg_0000.m4s", text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("plex.test", text)

    def test_health_is_dead_after_two_failed_segment_fetches(self) -> None:
        backend = self.backend()
        backend.start(0)
        self.assertEqual(backend.health(), "ok")
        for _ in range(2):
            with self.assertRaises(FileNotFoundError):
                backend.segment("seg_0042.m4s")
        self.assertEqual(backend.health(), "dead")

    def test_quality_change_keeps_the_session_and_caps_bitrate(self) -> None:
        backend = self.backend()
        backend.start(0)
        backend.note_position(300_000)
        started = backend.set_quality("720p")
        self.assertEqual(started.actual_start_ms, 300_000)
        last = self.starts()[-1]
        self.assertIn("maxVideoBitrate", last)
        self.assertEqual(last["offset"], ["300"])

    def with_tracks(self):
        """Plex's own answer for a film with two tracks: file positions 1 and 2, Plex ids 901 and 902."""
        info = {
            "video": {"codec": "h264", "width": 1920, "height": 1080},
            "markers": None,
            "thumb": "",
            "part_id": "77",
            "indexes": "",
            "audio_tracks": [
                {"id": "901", "index": "1", "language": "English", "selected": True},
                {"id": "902", "index": "2", "language": "Japanese"},
            ],
        }
        library = "projectionist.library.playback"
        stack = contextlib.ExitStack()
        stack.enter_context(patch(f"{library}.fetch_plex_bytes", self.fetch))
        stack.enter_context(patch(f"{library}.read_playback_media_info", return_value=info))
        return stack

    def audio_and_starts(self) -> list[str]:
        out = []
        for url in self.urls:
            if "/library/parts/" in url:
                out.append("audio " + parse_qs(urlparse(url).query)["audioStreamID"][0])
            elif "start.m3u8" in url:
                out.append("start")
        return out

    def plex_backend(self) -> PlexBackend:
        backend = self.backend()
        backend._fetch = None  # the real path: Plex is asked for its track list
        return backend

    def test_an_audio_change_sends_plex_its_own_track_id(self) -> None:
        with self.with_tracks():
            backend = self.plex_backend()
            backend.start(0)
            backend.set_audio("2")
            backend.seek(300_000)
            self.assertEqual(self.audio_and_starts(), ["start", "audio 902", "start"])
            self.assertEqual(backend.library.selected_audio_stream_id, "902")
            self.assertNotIn(TOKEN, "".join(self.urls))

    def test_a_track_chosen_before_the_move_to_plex_is_kept(self) -> None:
        with self.with_tracks():
            backend = self.plex_backend()
            backend.configure(quality="original", audio_id="2")
            backend.start(600_000)
            self.assertEqual(self.audio_and_starts(), ["audio 902", "start"])

    def test_a_film_still_starts_when_plex_does_not_know_the_chosen_track(self) -> None:
        with self.with_tracks():
            backend = self.plex_backend()
            backend.configure(quality="original", audio_id="9")
            backend.start(0)
            self.assertEqual(self.audio_and_starts(), ["start"])
            self.assertEqual(backend.playing_audio_id(), "1")  # what Plex plays, not what was asked for

    def test_plex_refusing_the_chosen_track_reports_the_one_playing(self) -> None:
        def fetch(url, **kwargs):
            if "/library/parts/" in url:
                raise PlaybackError("Plex is unreachable.", status_code=502)
            return PlexBackendTests.fetch(self, url, **kwargs)

        with self.with_tracks(), patch("projectionist.library.playback.fetch_plex_bytes", fetch):
            backend = self.plex_backend()
            backend.configure(quality="original", audio_id="2")
            backend.start(0)
            self.assertEqual(self.audio_and_starts(), ["start"])
            self.assertEqual(backend.playing_audio_id(), "1")

    def test_an_audio_change_works_after_a_failed_track_list(self) -> None:
        library = "projectionist.library.playback"
        nothing = {"video": {}, "markers": None, "thumb": "", "part_id": "", "indexes": "", "audio_tracks": []}
        with self.with_tracks():
            with patch(f"{library}.read_playback_media_info", return_value=nothing):
                backend = self.plex_backend()
                backend.start(0)
                with self.assertRaises(PlaybackError):
                    backend.set_audio("2")
            # Plex is well again.
            backend.set_audio("2")
            backend.seek(300_000)
            self.assertEqual(self.audio_and_starts(), ["start", "audio 902", "start"])

    def test_a_refused_audio_change_leaves_the_play_alone(self) -> None:
        with self.with_tracks():
            backend = self.plex_backend()
            backend.start(0)
            before = list(self.urls)
            with self.assertRaises(PlaybackError):
                backend.set_audio("9")
            self.assertEqual(self.urls, before)
            self.assertIsNone(backend.audio_id)
            self.assertIsNone(self.processes[-1].poll())

    def test_ping_keeps_the_transcode_alive(self) -> None:
        backend = self.backend()
        backend.start(0)
        backend.ping()
        self.assertTrue(any("/universal/ping" in u for u in self.urls))

    def test_stop_ends_ffmpeg_and_the_plex_transcode(self) -> None:
        backend = self.backend()
        backend.start(0)
        backend.stop()
        self.assertEqual(self.processes[-1].code, -15)
        self.assertTrue(any("/universal/stop" in u for u in self.urls))
        self.assertEqual(backend.pids(), [])
        backend.stop()  # twice is harmless

    def test_variant_url_and_hevc_tag(self) -> None:
        self.assertEqual(
            variant_url(MASTER, f"{PLEX}/video/:/transcode/universal/start.m3u8?x=1"),
            f"{PLEX}/video/:/transcode/universal/session/abc/base/index.m3u8",
        )
        self.assertIn("hvc1", rewrap_command("ffmpeg", "u", {}, video_codec="hevc"))
        self.assertNotIn("hvc1", rewrap_command("ffmpeg", "u", {}, video_codec="h264"))

    def test_real_streams_repackage_whatever_sound_plex_sends(self) -> None:
        """Plex sends MP3 to some browsers; an AAC-only step used to end the play at once."""
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg is not installed")
        for codec, layout, expected in (
            ("libmp3lame", "stereo", "stereo"),
            ("aac", "mono", "mono"),
            ("ac3", "5.1(side)", "5.1"),
        ):
            with self.subTest(codec, layout=layout), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / "plex"
                out = Path(tmp) / "out"
                source.mkdir()
                out.mkdir()
                made = subprocess.run(
                    [ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=160x90:r=12:d=6", "-f", "lavfi",
                     "-i", "sine=d=6", "-af", f"aformat=channel_layouts={layout}", "-c:v", "libx264", "-g", "24", "-pix_fmt", "yuv420p", "-c:a", codec,
                     "-f", "hls", "-hls_time", "2", "-hls_playlist_type", "vod", str(source / "index.m3u8")],
                    capture_output=True,
                    timeout=60,
                )
                if made.returncode:
                    self.skipTest(f"this ffmpeg can't make {codec} test media")
                # A local file takes no request headers.
                command = rewrap_command(ffmpeg, str(source / "index.m3u8"), {})
                at = command.index("-headers")
                del command[at : at + 2]
                run = subprocess.run(command, cwd=out, capture_output=True, text=True, timeout=60)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertTrue((out / "init.mp4").stat().st_size)
                self.assertTrue(list(out.glob("seg_*.m4s")))
                self.assertIn(b"mp4a", (out / "init.mp4").read_bytes())
                (out / "whole.mp4").write_bytes(
                    b"".join([(out / "init.mp4").read_bytes(), sorted(out.glob("seg_*.m4s"))[0].read_bytes()])
                )
                named = subprocess.run(
                    [ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channel_layout",
                     "-of", "csv=p=0", str(out / "whole.mp4")],
                    capture_output=True, text=True, timeout=60,
                )
                self.assertEqual(named.stdout.strip(), expected)


if __name__ == "__main__":
    unittest.main()
