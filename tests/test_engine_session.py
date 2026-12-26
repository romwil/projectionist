"""ENG-003: remux sessions, recorded plans, and header-free token URLs."""

from __future__ import annotations

import unittest
from pathlib import Path

from projectionist.engine.remux import kept_caption
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.profiles import APPLE_TV_4K, CHROME
from projectionist.engine.session import (
    EngineSession,
    open_engine_session,
    reset_engine_sessions,
    resolve_session_file,
    session_for_token,
)
from projectionist.engine.source import MediaAsset
from projectionist.library.playback import PlaybackError


def _asset(audio: str = "ac3") -> MediaAsset:
    return MediaAsset(
        rating_key="121986",
        source_path="/plex/film.mkv",
        local_path="",
        readable=True,
        probe=ProbeResult(
            container="mkv",
            format_name="matroska",
            duration_s=600.0,
            bitrate=4_000_000,
            size=300_000_000,
            streams=[
                MediaStream(
                    index=0, codec_type="video", codec="h264", width=1920, height=1080, level="41"
                ),
                MediaStream(index=1, codec_type="audio", codec=audio, channels=2, language="eng"),
            ],
        ),
    )


class EngineSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_engine_sessions()
        self._root = Path(self.id().replace(".", "_"))

    def tearDown(self) -> None:
        reset_engine_sessions()

    def test_remux_writes_a_vod_master_and_rejects_a_bad_token(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "film.mkv"
            media.write_bytes(b"mkv")
            asset = _asset()
            asset.local_path = str(media)
            seen: dict[str, object] = {}

            def runner(cmd, cwd):
                seen["cmd"] = cmd
                seen["cwd"] = Path(cwd)
                folder = Path(cwd)
                (folder / "init.mp4").write_bytes(b"init")
                (folder / "seg_0000.m4s").write_bytes(b"seg")
                (folder / "stream.m3u8").write_text(
                    "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:6.000,\nseg_0000.m4s\n#EXT-X-ENDLIST\n",
                    encoding="utf-8",
                )

            session = open_engine_session(
                asset,
                APPLE_TV_4K,
                user_id="owner",
                title="3 Ninjas",
                duration_ms=600_000,
                view_offset_ms=12_000,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertEqual(session.plan, "remux")
            self.assertTrue(session.playable)
            self.assertNotIn("Authorization", session.master_url())
            self.assertIn(session.token, session.master_url())
            command = " ".join(str(part) for part in seen["cmd"])
            self.assertIn("-c copy", command)
            self.assertIn("-hls_playlist_type event", command)
            self.assertNotIn("-hls_playlist_type vod", command)
            self.assertIn(str(media), command)
            master = (session.directory / "master.m3u8").read_text(encoding="utf-8")
            self.assertIn("BANDWIDTH=5000000", master)
            self.assertIn("#EXT-X-VERSION:7", master)
            self.assertIn("av/stream.m3u8", master)
            playlist = resolve_session_file(session, "av/stream.m3u8").read_text(encoding="utf-8")
            self.assertIn("#EXT-X-ENDLIST", playlist)
            with self.assertRaises(PlaybackError):
                resolve_session_file(session, "../film.mkv")
            with self.assertRaises(PlaybackError):
                session_for_token(session.session_id, "wrong-token")
            self.assertEqual(
                session_for_token(session.session_id, session.token).rating_key, "121986"
            )

    def test_audio_plan_copies_video_and_is_playable(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "film.mkv"
            media.write_bytes(b"mkv")
            asset = _asset("ac3")
            asset.local_path = str(media)
            seen: dict[str, object] = {}

            def runner(cmd, cwd):
                seen["cmd"] = list(cmd)
                folder = Path(cwd)
                (folder / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")

            session = open_engine_session(
                asset,
                CHROME,
                user_id="owner",
                title="3 Ninjas",
                duration_ms=600_000,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertEqual(session.plan, "audio")
            self.assertTrue(session.playable)
            self.assertIn(session.token, session.master_url())
            self.assertIn("AC-3", session.reason)
            command = " ".join(str(part) for part in seen["cmd"])
            self.assertIn("-c:v copy", command)
            self.assertIn("-c:a aac", command)
            self.assertNotIn("-c copy", command)
            self.assertNotIn("libx264", command)

    def test_a_remembered_failure_is_not_an_engine_playlist(self) -> None:
        import tempfile

        from projectionist.engine.profiles import profile_from_mapping

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "film.mkv"
            media.write_bytes(b"mkv")
            asset = _asset("aac")
            asset.local_path = str(media)
            asset.probe.streams[0].codec = "hevc"
            asset.probe.streams[0].level = "186"
            asset.probe.streams[0].bit_depth = 10
            profile = profile_from_mapping(
                {
                    "id": "web",
                    "containers": ["mp4", "hls-fmp4"],
                    "video": [
                        {"codec": "hevc", "max_level": "5.1", "bit_depth": 10},
                        {"codec": "h264", "max_level": "5.2"},
                    ],
                    "audio": ["aac", "ac3", "eac3"],
                    "captions": ["webvtt"],
                }
            )

            calls = {"n": 0}

            def runner(cmd, cwd):
                calls["n"] += 1
                folder = Path(cwd)
                (folder / "init.mp4").write_bytes(b"init")
                (folder / "seg_0000.m4s").write_bytes(b"seg")
                (folder / "stream.m3u8").write_text(
                    "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:6.000,\nseg_0000.m4s\n#EXT-X-ENDLIST\n",
                    encoding="utf-8",
                )
                del cmd

            first = open_engine_session(
                asset,
                profile,
                user_id="owner",
                title="Example HEVC Film",
                duration_ms=8_840_299,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertEqual(first.plan, "try")
            self.assertTrue(first.playable)
            self.assertIn(first.token, first.master_url())
            self.assertEqual(calls["n"], 1)
            self.assertIn("hevc level is above profile hevc 5.1", first.reason)

            from projectionist.engine.tries import record_first_frame

            record_first_frame(
                Path(tmp),
                rating_key=asset.rating_key,
                profile_id=profile.id,
                arrived=False,
            )
            reset_engine_sessions()

            def refused(cmd, cwd):
                del cmd, cwd
                raise AssertionError("a remembered miss must not start another playlist")

            session = open_engine_session(
                asset,
                profile,
                user_id="owner",
                title="Example HEVC Film",
                duration_ms=8_840_299,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=refused,
                ffmpeg="ffmpeg",
            )
            self.assertEqual(session.plan, "source-transcode")
            self.assertEqual(session.source_reason, "level")
            self.assertEqual(session.provider, "plex")
            self.assertFalse(session.playable)
            self.assertEqual(session.master_url(), "")
            self.assertIn("did not show a picture", session.reason)
            shown = session.public()
            self.assertEqual(shown["plan"], "source-transcode")
            self.assertEqual(shown["source_reason"], "level")
            self.assertEqual(shown["provider"], "plex")
            self.assertNotIn("libx264", shown["reason"])

    def test_a_try_that_never_requests_the_media_playlist_is_remembered(self) -> None:
        """Safari can fetch the master and reject it without asking for the media playlist.

        That try is over. The next play must not open another one.
        """
        import tempfile

        from projectionist.engine.profiles import profile_from_mapping
        from projectionist.engine.routes import playback_session_media
        from projectionist.engine.session import stop_engine_session
        from projectionist.engine.tries import failed_try_keys

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "film.mkv"
            media.write_bytes(b"mkv")
            asset = _asset("aac")
            asset.local_path = str(media)
            asset.probe.streams[0].codec = "hevc"
            asset.probe.streams[0].level = "186"
            asset.probe.streams[0].bit_depth = 10
            profile = profile_from_mapping(
                {
                    "id": "safari",
                    "containers": ["mp4", "hls-fmp4"],
                    "video": [
                        {"codec": "hevc", "max_level": "5.1", "bit_depth": 10},
                        {"codec": "h264", "max_level": "5.2"},
                    ],
                    "audio": ["aac", "ac3", "eac3"],
                    "captions": ["webvtt"],
                }
            )

            def runner(cmd, cwd):
                folder = Path(cwd)
                (folder / "init.mp4").write_bytes(b"init")
                (folder / "seg_0000.m4s").write_bytes(b"seg")
                (folder / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
                del cmd

            played = open_engine_session(
                asset,
                profile,
                user_id="owner",
                title="Example HEVC Film",
                duration_ms=8_840_299,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertEqual(played.plan, "try")
            master = playback_session_media(played.session_id, played.token, "master.m3u8")
            self.assertEqual(master.status_code, 200)
            media_playlist = playback_session_media(
                played.session_id, played.token, "av/stream.m3u8"
            )
            self.assertEqual(media_playlist.status_code, 200)
            stop_engine_session(played)
            self.assertNotIn((asset.rating_key, profile.id), failed_try_keys(Path(tmp)))

            reset_engine_sessions()
            rejected = open_engine_session(
                asset,
                profile,
                user_id="owner",
                title="Example HEVC Film",
                duration_ms=8_840_299,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertEqual(rejected.plan, "try")
            master = playback_session_media(rejected.session_id, rejected.token, "master.m3u8")
            self.assertEqual(master.status_code, 200)
            stop_engine_session(rejected)
            self.assertIn((asset.rating_key, profile.id), failed_try_keys(Path(tmp)))

            reset_engine_sessions()

            def refused(cmd, cwd):
                del cmd, cwd
                raise AssertionError("a fast-failed try must not start another playlist")

            again = open_engine_session(
                asset,
                profile,
                user_id="owner",
                title="Example HEVC Film",
                duration_ms=8_840_299,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=refused,
                ffmpeg="ffmpeg",
            )
            self.assertNotEqual(again.plan, "try")
            self.assertFalse(again.playable)


class _Running:
    def poll(self):
        return None


class _Finished:
    def poll(self):
        return 0


class PlaylistWaitTests(unittest.TestCase):
    def _session(self, root: Path, process: object) -> EngineSession:
        session = EngineSession(
            session_id="s1",
            token="token",
            rating_key="70373",
            user_id="owner",
            plan="remux",
            reason="",
            playable=True,
            title="Example Seed Film",
            duration_ms=1,
            view_offset_ms=0,
            profile_id="chrome",
            directory=root,
            process=process,
        )
        return session

    def test_media_playlist_waits_until_the_event_playlist_appears(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            now = {"t": 0.0}

            def clock() -> float:
                return now["t"]

            def sleep(seconds: float) -> None:
                now["t"] += seconds
                (root / "av" / "stream.m3u8").write_text(
                    "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n",
                    encoding="utf-8",
                )

            path = resolve_session_file(
                self._session(root, _Running()),
                "av/stream.m3u8",
                wait_s=20,
                sleep=sleep,
                clock=clock,
            )
            self.assertIn("EVENT", path.read_text(encoding="utf-8"))

    def test_slowed_source_waits_out_warmup_instead_of_404(self) -> None:
        """Disk spin-up and an audio transcode leave ffmpeg unattached.

        The media playlist appears during that wait. A 404 while the session
        is still live is the failure this covers: TrueHD, DTS, and the first
        open of a title.
        """
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            now = {"t": 0.0}

            def clock() -> float:
                return now["t"]

            def sleep(seconds: float) -> None:
                now["t"] += seconds
                if now["t"] >= 1.0:
                    (root / "av" / "stream.m3u8").write_text(
                        "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:6.000,\nseg_0000.m4s\n",
                        encoding="utf-8",
                    )

            path = resolve_session_file(
                self._session(root, None),
                "av/stream.m3u8",
                sleep=sleep,
                clock=clock,
            )
            self.assertIn("EXTINF", path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(now["t"], 1.0)
            self.assertLess(now["t"], 30.0)

    def test_ffmpeg_failure_is_not_a_bare_404(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            slept: list[float] = []
            with self.assertRaises(PlaybackError) as caught:
                resolve_session_file(
                    self._session(root, _Finished()),
                    "av/stream.m3u8",
                    sleep=slept.append,
                    clock=lambda: 0.0,
                )
            self.assertNotEqual(caught.exception.status_code, 404)
            self.assertIn("ffmpeg", caught.exception.message.lower())
            self.assertEqual(slept, [])

    def test_unknown_session_is_still_a_404(self) -> None:
        from projectionist.engine.session import get_engine_session

        with self.assertRaises(PlaybackError) as caught:
            get_engine_session("missing-session")
        self.assertEqual(caught.exception.status_code, 404)

    def test_a_live_session_that_never_publishes_is_not_a_404(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            now = {"t": 0.0}

            def clock() -> float:
                return now["t"]

            def sleep(seconds: float) -> None:
                now["t"] += seconds

            with self.assertRaises(PlaybackError) as caught:
                resolve_session_file(
                    self._session(root, _Running()),
                    "av/stream.m3u8",
                    sleep=sleep,
                    clock=clock,
                )
            self.assertEqual(caught.exception.status_code, 503)
            self.assertIn("not ready", caught.exception.message.lower())
            self.assertGreaterEqual(now["t"], 30)

    def test_playback_state_is_preparing_until_ready_and_failed_when_ffmpeg_exits(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            live = self._session(root, _Running())
            self.assertEqual(live.public()["state"], "preparing")
            (root / "av" / "stream.m3u8").write_text("#EXTM3U\n", encoding="utf-8")
            self.assertEqual(live.public()["state"], "ready")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            dead = self._session(root, _Finished())
            self.assertEqual(dead.public()["state"], "failed")

    def test_a_missing_segment_stays_a_404(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            slept: list[float] = []
            with self.assertRaises(PlaybackError) as caught:
                resolve_session_file(
                    self._session(root, _Running()),
                    "av/seg_0001.m4s",
                    sleep=slept.append,
                    clock=lambda: 0.0,
                )
            self.assertEqual(caught.exception.status_code, 404)
            self.assertEqual(slept, [])

    def test_preroll_handoff_records_readiness_after_a_slowed_source(self) -> None:
        """A preroll covers the wait. The slowed source publishes during that wait.

        Handoff then records that the film was ready, and how long it took.
        A later read does not rewrite the sample.
        """
        import tempfile

        from projectionist.engine.session import note_handoff

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            now = {"t": 1_000.0}
            session = self._session(root, _Running())
            session.warm = True
            session.created_at = 1_000.0
            session.clock = lambda: now["t"]

            opening = session.public()
            self.assertEqual(opening["state"], "preparing")
            self.assertIsNone(opening["ready_at_handoff"])
            self.assertEqual(opening["prepare_ms"], 0)

            now["t"] = 1_004.0
            self.assertEqual(session.public()["state"], "preparing")
            self.assertEqual(session.public()["prepare_ms"], 4000)

            (root / "av" / "stream.m3u8").write_text(
                "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:6.000,\nseg_0000.m4s\n",
                encoding="utf-8",
            )
            now["t"] = 1_006.5
            ready = session.public()
            self.assertEqual(ready["state"], "ready")
            self.assertEqual(ready["prepare_ms"], 6500)
            self.assertIsNone(ready["ready_at_handoff"])

            note_handoff(session)
            handed = session.public()
            self.assertTrue(handed["ready_at_handoff"])
            self.assertEqual(handed["state"], "ready")
            self.assertEqual(handed["prepare_ms"], 6500)

            now["t"] = 1_020.0
            note_handoff(session)
            self.assertTrue(session.public()["ready_at_handoff"])
            self.assertEqual(session.public()["prepare_ms"], 6500)

    def test_back_during_the_preroll_stops_ffmpeg(self) -> None:
        import tempfile

        from projectionist.engine.session import stop_engine_session

        class _Proc:
            def __init__(self) -> None:
                self.code = None
                self.terminated = False

            def poll(self):
                return self.code

            def terminate(self) -> None:
                self.terminated = True
                self.code = -15

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            proc = _Proc()
            session = self._session(root, proc)
            session.warm = True
            self.assertEqual(session.public()["state"], "preparing")
            stop_engine_session(session)
            self.assertTrue(proc.terminated)
            self.assertIsNone(session.process)
            self.assertTrue(session.cancelled)
            self.assertEqual(session.public()["plan"], "remux")

    def test_engine_failure_during_the_preroll_becomes_the_library_plan(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "av").mkdir()
            session = self._session(root, _Finished())
            session.warm = True
            body = session.public()
            self.assertEqual(body["plan"], "library")
            self.assertFalse(body["playable"])
            self.assertEqual(body["state"], "")
            self.assertEqual(body["step"], "falling_back")
            self.assertIn("library path", body["reason"])

    def test_the_media_token_expires_unless_playback_moves(self) -> None:
        import tempfile

        from projectionist.engine.session import (
            MEDIA_TOKEN_TTL_SECONDS,
            note_playback_progress,
            note_session_media,
            stop_engine_session,
        )

        with tempfile.TemporaryDirectory() as tmp:
            session = open_engine_session(
                _asset(),
                APPLE_TV_4K,
                user_id="owner",
                title="3 Ninjas",
                duration_ms=600_000,
                view_offset_ms=0,
                data_dir=Path(tmp),
                force_reason="held for the token lifetime",
            )
            self.assertEqual(session.token_ttl_s, MEDIA_TOKEN_TTL_SECONDS)
            now = {"t": 1_700_000_000.0}
            session.clock = lambda: now["t"]
            session.token_ttl_s = 60.0
            session.token_expires_at = now["t"] + 60.0
            same_token = session.token

            self.assertEqual(session_for_token(session.session_id, same_token).session_id, session.session_id)
            note_session_media(session, "master.m3u8")
            self.assertEqual(session.token_expires_at, now["t"] + 60.0)

            now["t"] += 60.0
            with self.assertRaises(PlaybackError):
                session_for_token(session.session_id, same_token)

            now["t"] -= 30.0
            note_session_media(session, "av/seg_0001.m4s")
            self.assertEqual(session.token, same_token)
            self.assertEqual(session.token_expires_at, now["t"] + 60.0)
            now["t"] += 59.0
            self.assertEqual(session_for_token(session.session_id, same_token).rating_key, "121986")

            self.assertFalse(note_playback_progress(session, 0))
            self.assertEqual(session.token_expires_at, now["t"] + 1.0)
            self.assertTrue(note_playback_progress(session, 12_000))
            self.assertEqual(session.token_expires_at, now["t"] + 60.0)

            stop_engine_session(session)
            with self.assertRaises(PlaybackError):
                session_for_token(session.session_id, same_token)

    def test_open_engine_session_persists_probe_duration_when_db_duration_missing(self) -> None:
        import tempfile

        from projectionist.engine.profiles import APPLE_TV_4K
        from projectionist.engine.session import open_engine_session, stop_engine_session

        class _DummyProc:
            pid = 12345

            def poll(self) -> None:
                return None

            def terminate(self) -> None:
                return None

            def kill(self) -> None:
                return None

            def wait(self, timeout: float | None = None) -> int:
                return 0

        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "film.mkv"
            media.write_bytes(b"fake-mkv")
            base = _asset()
            asset = MediaAsset(
                rating_key=base.rating_key,
                source_path=base.source_path,
                local_path=str(media),
                readable=True,
                probe=base.probe,
            )
            session = open_engine_session(
                asset,
                APPLE_TV_4K,
                user_id="owner",
                title="Probe Duration Film",
                duration_ms=0,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=lambda cmd, **kw: _DummyProc(),
                ffmpeg="ffmpeg",
            )
            try:
                self.assertTrue(session.playable)
                self.assertEqual(session.duration_ms, 600_000)
                self.assertEqual(session.public()["duration_ms"], 600_000)
            finally:
                stop_engine_session(session)

    def test_open_engine_session_starts_at_resume_offset_and_shifts_captions(self) -> None:
        import tempfile

        from projectionist.engine.captions import CaptionRendition
        from projectionist.engine.profiles import APPLE_TV_4K
        from projectionist.engine.session import open_engine_session, stop_engine_session

        seen: dict[str, list[str]] = {}

        class _DummyProc:
            pid = 12346

            def poll(self) -> None:
                return None

            def terminate(self) -> None:
                return None

            def kill(self) -> None:
                return None

            def wait(self, timeout: float | None = None) -> int:
                return 0

        def _runner(cmd: list[str], **_kw: object) -> _DummyProc:
            seen["cmd"] = list(cmd)
            return _DummyProc()

        caption = CaptionRendition(
            track_id="en",
            name="English",
            language="en",
            default=True,
            webvtt=(
                "WEBVTT\n\n"
                "00:00:10.000 --> 00:00:14.000\nOpening line\n\n"
                "01:04:05.500 --> 01:04:09.000\nGiant Claw finale\n"
            ),
        )
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "giant_claw.mkv"
            media.write_bytes(b"fake-mkv")
            base = _asset()
            asset = MediaAsset(
                rating_key=base.rating_key,
                source_path=base.source_path,
                local_path=str(media),
                readable=True,
                probe=base.probe,
            )
            session = open_engine_session(
                asset,
                APPLE_TV_4K,
                user_id="owner",
                title="The Giant Claw",
                duration_ms=4_500_000,
                view_offset_ms=3_840_000,
                data_dir=Path(tmp),
                captions=[caption],
                runner=_runner,
                ffmpeg="ffmpeg",
            )
            try:
                cmd = seen["cmd"]
                self.assertIn("-noaccurate_seek", cmd)
                self.assertIn("-ss", cmd)
                self.assertEqual(cmd[cmd.index("-ss") + 1], "3840.000")
                pub = session.public()
                self.assertEqual(pub["start_offset_ms"], 3_840_000)
                self.assertEqual(pub["view_offset_ms"], 3_840_000)
                vtt0 = (kept_caption(session.directory, "subs/en.vtt") or "")
                self.assertNotIn("Opening line", vtt0)
                self.assertIn("00:00:05.500 --> 00:00:09.000", vtt0)
                self.assertIn("Giant Claw finale", vtt0)
            finally:
                stop_engine_session(session)
