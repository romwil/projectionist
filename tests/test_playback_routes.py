"""Native Play routes: the switch, ownership, stop, the capability and the library shim."""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.source import MediaAsset
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.playback_helpers import FakeBackend, make


def _asset(path: Path) -> MediaAsset:
    return MediaAsset(
        rating_key="100001",
        source_path="/media/placeholder.mkv",
        local_path=str(path),
        readable=True,
        reason="",
        probe=ProbeResult(
            container="mkv",
            format_name="matroska,webm",
            duration_s=600.0,
            bitrate=4_500_000,
            size=100,
            streams=[
                MediaStream(index=0, codec_type="video", codec="h264", profile="High", width=1920, height=1080, level="41"),
                MediaStream(index=1, codec_type="audio", codec="aac", language="eng", channels=2),
            ],
        ),
    )


class _Base(unittest.TestCase):
    native_play = False

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        self.media = self.data_dir / "placeholder.mkv"
        self.media.write_bytes(b"not-a-real-mkv")
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-native-play-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        features: dict = {"multi_user_enabled": False}
        if self.native_play:
            features["native_play"] = True
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "features": features,
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.playback.routes as native_routes

        native_routes.set_service(None)
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.native_routes = native_routes
        self.client = TestClient(app_mod.app)
        self.db = jobs.get_job_manager().db
        self.db.upsert_library_item(
            {"rating_key": "100001", "media_type": "movie", "title": "Placeholder Film", "duration_ms": 600_000}
        )
        self.made: list[FakeBackend] = []

    def tearDown(self) -> None:
        from projectionist.engine.session import reset_engine_sessions

        self.native_routes.set_service(None)
        reset_engine_sessions()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for name in ("PROJECTIONIST_SKIP_DOTENV", "LLM_PROVIDER", "PROJECTIONIST_SESSION_SECRET", "PROJECTIONIST_SETUP_STATE"):
            os.environ.pop(name, None)
        self._tmpdir.cleanup()

    def install_service(self):
        from projectionist.engine.routes import _db, _settings

        def factory(session, step, context):
            backend = FakeBackend(step.kind, self.data_dir / "runs" / session.id)
            self.made.append(backend)
            return backend

        service = self.native_routes.NativePlayService(
            db_factory=_db,
            settings_factory=_settings,
            data_dir=self.data_dir,
            backend_factory=factory,
            first_segment_wait_s=0.0,
        )
        self.native_routes.set_service(service)
        return service

    def title_patches(self):
        return (
            patch("projectionist.engine.routes.describe_title", return_value=_asset(self.media)),
            patch("projectionist.engine.routes.household_media_source", return_value=None),
            patch("projectionist.library.playback.resolve_episode_markers", return_value={}),
        )

    def open_native(self, path: str = "/api/playback/sessions", **body):
        first, second, third = self.title_patches()
        with first, second, third:
            return self.client.post(path, json={"rating_key": "100001", "client": "web", **body})


class SwitchOffTests(_Base):
    native_play = False

    def test_switch_off_behaves_exactly_as_today(self) -> None:
        from projectionist.engine.session import declined_engine_session

        opened = self.client.post("/api/playback/sessions", json={"rating_key": "100001"})
        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(opened.json(), declined_engine_session("100001"))
        for method, path in (
            ("post", "/api/playback/sessions/abc/seek"),
            ("post", "/api/playback/sessions/abc/subtitles"),
            ("post", "/api/playback/sessions/abc/ping"),
            ("get", "/api/playback/sessions/abc/stats"),
        ):
            with self.subTest(path=path):
                response = getattr(self.client, method)(path, **({"json": {}} if method == "post" else {}))
                self.assertEqual(response.status_code, 404, response.text)
        with patch("projectionist.web.playback_routes.start_playback", return_value={"session_id": "plex-1"}) as start:
            started = self.client.post("/api/library/playback/start", json={"rating_key": "100001"})
        self.assertEqual(started.status_code, 200, started.text)
        start.assert_called_once()
        self.assertIsNone(self.native_routes._SERVICE)

    def test_features_native_play_follows_setting(self) -> None:
        caps = self.client.get("/api/features").json()["capabilities"]
        self.assertNotIn("native_play", caps)


class SwitchOnTests(_Base):
    native_play = True

    def test_features_native_play_follows_setting(self) -> None:
        caps = self.client.get("/api/features").json()["capabilities"]
        self.assertEqual(caps.get("native_play"), 1)

    def test_a_play_is_counted_with_the_pick_it_came_from(self) -> None:
        from projectionist.curator_ledger.picks import record_shown
        from projectionist.library.db import DEFAULT_LENS_ID

        db = self.db
        db.ensure_chat_session("chat-1", DEFAULT_LENS_ID)
        db.save_chat_message(
            "chat-1",
            "message-1",
            "assistant",
            [{"type": "title_cards", "items": [{"title": "A film"}]}],
            lens_id=DEFAULT_LENS_ID,
        )
        # Saved cards carry no play key; the ledger does.
        record_shown(
            db, user_id=None, session_id="chat-1", message_id="message-1", surface="chat",
            blocks=[{"type": "title_cards", "items": [{"rating_key": "100001", "title": "A film"}]}],
        )
        self.install_service()
        self.assertEqual(self.open_native(rec="chat:message-1").status_code, 200)
        self.assertEqual(self.open_native(rec="chat:someone-elses").status_code, 200)
        self.assertEqual(self.open_native(offset_ms=5000).status_code, 200)  # joining Live is not a pick
        plays: list = []
        for _ in range(100):
            with db.connect() as conn:
                plays = [
                    json.loads(row[0])
                    for row in conn.execute(
                        "SELECT payload_json FROM system_telemetry_stream WHERE event_class = 'play_start' ORDER BY id"
                    )
                ]
            if len(plays) >= 2:
                break
            time.sleep(0.05)
        # Saved in the background, each on its own thread: the order is not fixed.
        self.assertCountEqual([(p["rec_source"], p["rec_id"]) for p in plays], [("chat", "message-1"), (None, None)])

    def test_the_stream_header_is_served_with_playable_opus(self) -> None:
        self.install_service()
        session_id = self.open_native().json()["session_id"]
        self.made[-1].produce(4.0, 2)
        run = self.native_routes.get_service().store.load(session_id).current_run()
        opus = b"\x00\x00\x00\x13dOps\x00\x02\x01\x38" + (44_100).to_bytes(4, "big") + b"\x00\x00\x00"
        (run.path() / "init.mp4").write_bytes(b"head" + opus + b"tail")
        master = self.client.get(f"/api/playback/sessions/{session_id}").json()["master_url"]
        served = self.client.get(master.replace("master.m3u8", f"e1/r{run.index}/init.mp4"))
        self.assertEqual(served.status_code, 200, served.text)
        self.assertEqual(served.content, b"head" + opus.replace((44_100).to_bytes(4, "big"), (48_000).to_bytes(4, "big")) + b"tail")

    def test_an_audio_change_continues_where_the_player_is(self) -> None:
        self.install_service()
        session_id = self.open_native().json()["session_id"]
        self.made[-1].produce(4.0, 2)
        url = f"/api/playback/sessions/{session_id}"
        self.client.post(f"{url}/progress", json={"time_ms": 20_000, "duration_ms": 600_000, "state": "playing"})
        track = self.client.get(url).json()["audio_tracks"][0]["id"]
        # The player saves its place every ten seconds, so the server is always a little behind.
        moved = self.client.post(f"{url}/audio", json={"audio_stream_id": track, "offset_ms": 27_500})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.assertEqual(moved.json()["position_ms"], 27_500)
        # An installed app that sends no position still restarts at the last saved one.
        self.client.post(f"{url}/progress", json={"time_ms": 40_000, "duration_ms": 600_000, "state": "playing"})
        older = self.client.post(f"{url}/audio", json={"audio_stream_id": track})
        self.assertEqual(older.json()["position_ms"], 40_000)

    def test_a_refused_audio_change_keeps_the_film_and_the_track(self) -> None:
        from projectionist.library.playback import PlaybackError

        self.install_service()
        session_id = self.open_native().json()["session_id"]
        self.made[-1].produce(4.0, 2)
        url = f"/api/playback/sessions/{session_id}"
        before = self.client.get(url).json()
        track = before["audio_tracks"][0]["id"]
        refusal = PlaybackError("That audio track is not available for this title.", status_code=400)
        with patch.object(self.made[-1], "set_audio", side_effect=refusal):
            refused = self.client.post(f"{url}/audio", json={"audio_stream_id": track, "offset_ms": 27_500})
        self.assertEqual(refused.status_code, 400, refused.text)
        self.assertIn("not available", refused.json()["detail"])
        after = self.client.get(url).json()
        for key in ("state", "version", "selected_audio_stream_id", "start_offset_ms"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(len(self.made), 1)

    def test_a_play_never_carries_the_plex_token(self) -> None:
        self.db.upsert_library_item(
            {
                "rating_key": "100001",
                "media_type": "movie",
                "title": "Placeholder Film",
                "duration_ms": 600_000,
                "poster_url": "http://plex.test:32400/library/metadata/100001/thumb/1?X-Plex-Token=server-token",
            }
        )
        self.install_service()
        body = self.open_native().json()
        self.assertTrue(body["poster_url"].startswith("/api/library/art/movie/100001?"), body["poster_url"])
        self.assertNotIn("server-token", json.dumps(body))
        # A play opened by an older version saved Plex's own address.
        store = self.native_routes.get_service().store
        session = store.load(body["session_id"])
        session.info["poster_url"] = "http://plex.test:32400/library/metadata/1/thumb/1?X-Plex-Token=server-token"
        store.save(session)
        self.assertNotIn("server-token", self.client.get(f"/api/playback/sessions/{session.id}").text)

    def test_open_returns_one_master_and_serves_it(self) -> None:
        self.install_service()
        opened = self.open_native()
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertTrue(body["native"])
        self.assertEqual(body["backend"], "file")
        self.assertEqual(body["plan"], "remux")
        self.assertEqual(body["client"], "web")
        self.assertNotIn(str(self.media), json.dumps(body))
        self.assertEqual(body["state"], "starting")
        self.made[-1].produce(4.0, 2)
        self.assertEqual(self.client.get(f"/api/playback/sessions/{body['session_id']}").json()["state"], "ready")
        master = self.client.get(body["master_url"])
        self.assertEqual(master.status_code, 200, master.text)
        self.assertIn("#EXT-X-STREAM-INF", master.text)
        media = self.client.get(body["master_url"].replace("master.m3u8", f"e{body['version']}/media.m3u8"))
        self.assertEqual(media.status_code, 200, media.text)
        self.assertIn("#EXT-X-DISCONTINUITY", media.text)
        token = body["master_url"].split("/")[-2]
        wrong = self.client.get(body["master_url"].replace(f"/{token}/", "/not-the-token/"))
        self.assertEqual(wrong.status_code, 404)
        read = self.client.get(f"/api/playback/sessions/{body['session_id']}")
        self.assertEqual(read.json()["session_id"], body["session_id"])
        stats = self.client.get(f"/api/playback/sessions/{body['session_id']}/stats")
        self.assertEqual(stats.status_code, 200, stats.text)

    def test_a_film_link_rests_after_six_quiet_hours_until_its_player_reports_in(self) -> None:
        service = self.install_service()
        opened = self.open_native()
        body = opened.json()
        self.made[-1].produce(4.0, 2)
        self.client.get(f"/api/playback/sessions/{body['session_id']}")
        start = time.time()
        service.runtime.clock = lambda: start + 6 * 3600 - 60
        self.assertEqual(self.client.get(body["master_url"]).status_code, 200)
        service.runtime.clock = lambda: start + 14 * 3600
        media_url = body["master_url"].replace("master.m3u8", f"e{body['version']}/media.m3u8")
        for url in (body["master_url"], media_url, body["master_url"]):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        ping = self.client.post(f"/api/playback/sessions/{body['session_id']}/ping")
        self.assertEqual(ping.status_code, 200, ping.text)
        self.assertEqual(self.client.get(body["master_url"]).status_code, 200)

    def test_a_plex_stream_does_not_claim_the_files_codecs(self) -> None:
        self.install_service()
        with patch("projectionist.engine.captions.caption_fallback_reason", return_value="captions are not ready"):
            body = self.open_native().json()
        self.assertEqual(body["backend"], "plex")
        self.made[-1].produce(4.0, 2)
        self.assertNotIn("CODECS", self.client.get(body["master_url"]).text)

    def test_the_master_names_the_sound_that_is_sent(self) -> None:
        # AC-3 first, AAC second: Chrome gets the first one converted, and is told so.
        self.install_service()
        asset = _asset(self.media)
        asset.probe.streams[1:] = [
            MediaStream(index=1, codec_type="audio", codec="ac3", language="eng", channels=6),
            MediaStream(index=2, codec_type="audio", codec="aac", language="fra", channels=2),
        ]
        with patch.object(sys.modules[__name__], "_asset", return_value=asset):
            body = self.open_native(profile="chrome").json()
        self.assertEqual((body["backend"], body["plan"]), ("file", "audio"))
        self.made[-1].produce(4.0, 2)
        master = self.client.get(body["master_url"]).text
        self.assertIn("mp4a.40.2", master)
        self.assertNotIn("ac-3", master)

    def test_a_start_remembers_how_good_a_conversion_this_visitor_gets(self) -> None:
        service = self.install_service()
        asset = _asset(self.media)
        asset.probe.bitrate = 28_000_000
        for home, wanted in ((True, "1080p-20"), (False, "1080p-12")):
            for path in ("/api/playback/sessions", "/api/library/playback/start"):
                with (
                    self.subTest(home=home, path=path),
                    patch.object(sys.modules[__name__], "_asset", return_value=asset),
                    patch("projectionist.web.visitor.at_home", return_value=home),
                ):
                    body = self.open_native(path).json()
                    session = service.store.load(body["session_id"])
                    self.assertEqual(session.info["convert_quality"], wanted)

    def test_the_master_follows_a_chosen_track_the_device_cannot_play(self) -> None:
        self.install_service()
        asset = _asset(self.media)
        asset.probe.streams.append(MediaStream(index=2, codec_type="audio", codec="ac3", language="fra", channels=6))
        with patch.object(sys.modules[__name__], "_asset", return_value=asset):
            body = self.open_native(profile="chrome").json()
        self.assertEqual(body["plan"], "remux")
        url = f"/api/playback/sessions/{body['session_id']}"
        moved = self.client.post(f"{url}/audio", json={"audio_stream_id": "2", "offset_ms": 0})
        self.assertEqual(moved.status_code, 200, moved.text)
        self.made[-1].produce(4.0, 2)
        master = self.client.get(moved.json()["master_url"]).text
        self.assertIn('LANGUAGE="fra"', master)
        self.assertIn("mp4a.40.2", master)
        self.assertNotIn("ac-3", master)

    def test_subtitles_follow_a_seek_and_are_never_written_to_disk(self) -> None:
        from projectionist.engine.captions import CaptionRendition

        cue = "WEBVTT\n\n00:05:05.000 --> 00:05:06.000\nLine\n"
        track = CaptionRendition(track_id="en", language="en", name="English", default=True, webvtt=cue)
        service = self.install_service()
        with patch("projectionist.engine.captions.prepare_webvtt_renditions", return_value=[track]):
            body = self.open_native().json()
        self.made[-1].produce(4.0, 2)
        base = body["master_url"].rsplit("/", 1)[0]
        self.assertIn('URI="e1/subs/en.m3u8"', self.client.get(body["master_url"]).text)
        listed = self.client.get(f"{base}/e1/subs/en.m3u8")
        self.assertEqual(listed.status_code, 200, listed.text)
        pieces = [line for line in listed.text.splitlines() if line.endswith(".vtt")]
        texts = [self.client.get(f"{base}/e1/subs/{piece}").text for piece in pieces]
        self.assertEqual(sum("00:05:05.000 --> 00:05:06.000" in text for text in texts), 1)

        moved = self.client.post(f"/api/playback/sessions/{body['session_id']}/seek", json={"position_ms": 300_000})
        self.assertEqual(moved.status_code, 200, moved.text)
        session = service.store.load(body["session_id"])
        start_s = 305 - session.epoch_origin_ms() / 1000
        piece = self.client.get(f"{base}/e{session.epoch}/subs/en.vtt")
        self.assertIn(f"00:00:{start_s:06.3f} -->", piece.text)
        self.assertEqual(self.client.get(f"{base}/e9/subs/en.vtt").status_code, 404)
        self.assertEqual(self.client.get(f"{base}/e1/subs/fr.vtt").status_code, 404)
        self.assertEqual([p for p in self.data_dir.rglob("*") if p.suffix == ".vtt" or p.name == "captions"], [])

    def test_playlist_uris_resolve_like_a_player(self) -> None:
        # Players resolve each URI against the playlist that lists it, so the
        # init and segments of e1/media.m3u8 are fetched as e1/r1/....
        from urllib.parse import urljoin

        self.install_service()
        body = self.open_native().json()
        self.made[-1].produce(4.0, 2, files=True)
        master_url = "http://testserver" + body["master_url"]
        master = self.client.get(master_url)
        variant = next(line for line in master.text.splitlines() if line and not line.startswith("#"))
        media_url = urljoin(master_url, variant)
        media = self.client.get(media_url)
        self.assertEqual(media.status_code, 200, media.text)
        uris = [line for line in media.text.splitlines() if line and not line.startswith("#")]
        uris += [line.split('URI="', 1)[1].split('"', 1)[0] for line in media.text.splitlines() if line.startswith("#EXT-X-MAP")]
        self.assertTrue(uris)
        for uri in uris:
            got = self.client.get(urljoin(media_url, uri))
            self.assertEqual(got.status_code, 200, f"{uri}: {got.text}")

    def test_polling_a_starting_session_fails_over_a_stalled_run(self) -> None:
        # The player polls the session while it is starting and fetches no playlist,
        # so the read itself must notice a run that never makes its first segment.
        service = self.install_service()
        body = self.open_native().json()
        self.assertEqual(body["state"], "starting")
        service.runtime.stall_after_s = 0.0
        for _ in range(2):
            read = self.client.get(f"/api/playback/sessions/{body['session_id']}").json()
        self.assertTrue(read["swaps"], read)
        self.assertEqual(read["swaps"][-1]["reason"], "backend_stalled")
        self.assertNotEqual(read["backend"], body["backend"])

    def test_player_failed_moves_down_the_chain_in_a_new_epoch(self) -> None:
        # The browser could not decode what the step made, though the backend is
        # healthy: the session moves to its next step at the player's position.
        self.install_service()
        body = self.open_native().json()
        failed = self.client.post(
            f"/api/playback/sessions/{body['session_id']}/failed",
            json={"position_ms": 120000, "reason": "bufferAppendError"},
        )
        self.assertEqual(failed.status_code, 200, failed.text)
        after = failed.json()
        self.assertGreater(after["version"], body["version"])
        self.assertNotEqual(after["backend"], body["backend"])
        self.assertEqual(after["swaps"][-1]["reason"], "player_bufferAppendError")
        self.assertEqual(after["swaps"][-1]["at_ms"], 120000)

    def test_player_failed_past_the_last_step_is_a_503(self) -> None:
        self.install_service()
        sid = self.open_native().json()["session_id"]
        answer = None
        for _ in range(6):
            answer = self.client.post(f"/api/playback/sessions/{sid}/failed", json={"position_ms": 0})
            if answer.status_code != 200:
                break
        self.assertEqual(answer.status_code, 503, answer.text)

    def test_garbage_profile_is_a_400(self) -> None:
        self.install_service()
        refused = self.open_native(profile={"video": [{"codec": "realvideo"}]})
        self.assertEqual(refused.status_code, 400, refused.text)

    def test_other_member_gets_403_on_every_route(self) -> None:
        service = self.install_service()
        theirs = make(rating_key="100001", user_id="someone-else")
        service.store.save(theirs)
        sid = theirs.id
        for method, path, body in (
            ("get", f"/api/playback/sessions/{sid}", None),
            ("post", f"/api/playback/sessions/{sid}/seek", {"position_ms": 1000}),
            ("post", f"/api/playback/sessions/{sid}/quality", {"quality": "720p"}),
            ("post", f"/api/playback/sessions/{sid}/audio", {"audio_stream_id": "1"}),
            ("post", f"/api/playback/sessions/{sid}/subtitles", {"subtitle_id": None}),
            ("post", f"/api/playback/sessions/{sid}/progress", {"time_ms": 1000}),
            ("post", f"/api/playback/sessions/{sid}/first-frame", {"arrived": True}),
            ("post", f"/api/playback/sessions/{sid}/failed", {"position_ms": 0}),
            ("post", f"/api/playback/sessions/{sid}/ping", {}),
            ("get", f"/api/playback/sessions/{sid}/stats", None),
            ("post", f"/api/playback/sessions/{sid}/stop", {}),
            ("post", f"/api/library/playback/{sid}/seek", {"offset_ms": 1000}),
            ("post", f"/api/library/playback/{sid}/stop", {}),
            ("get", f"/api/library/playback/{sid}/master.m3u8", None),
            ("get", f"/api/playback/{sid}/thumbs", None),
        ):
            with self.subTest(path=path):
                kwargs = {"json": body} if body is not None else {}
                response = getattr(self.client, method)(path, **kwargs)
                self.assertEqual(response.status_code, 403, f"{path}: {response.text}")

    def test_stop_kills_recorded_pids(self) -> None:
        service = self.install_service()
        body = self.open_native().json()
        sid = body["session_id"]
        backend = self.made[-1]
        self.assertTrue(service.store.pids_for(sid))
        stopped = self.client.post(f"/api/playback/sessions/{sid}/stop", json={})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertTrue(backend.stopped)
        self.assertEqual(service.store.pids_for(sid), [])
        admin = self.client.get("/api/admin/playback/sessions").json()
        self.assertTrue(admin["native_play"])
        self.assertNotIn(sid, [row["session_id"] for row in admin["sessions"]])

    def test_stop_saves_the_last_position_it_is_given(self) -> None:
        service = self.install_service()
        sid = self.open_native().json()["session_id"]
        with patch("projectionist.library.playback.update_local_view_offset") as saved:
            stopped = self.client.post(f"/api/playback/sessions/{sid}/stop", json={"time_ms": 92_000})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        saved.assert_called_once()
        self.assertEqual(saved.call_args.args[2], 92_000)
        self.assertEqual(service.store.load(sid).position_ms, 92_000)

    def test_a_report_still_running_when_the_stop_lands_does_not_reopen_the_session(self) -> None:
        for name in ("progress", "ping"):
            with self.subTest(name=name):
                service = self.install_service()
                sid = self.open_native().json()["session_id"]
                touch = service.runtime.touch

                def stop_lands_now(session, touch=touch, sid=sid, service=service):
                    service.runtime.touch = touch
                    self.client.post(f"/api/playback/sessions/{sid}/stop", json={"time_ms": 92_000})
                    touch(session)

                service.runtime.touch = stop_lands_now
                with patch("projectionist.engine.plex_report.report_engine_progress_to_plex") as to_plex:
                    late = self.client.post(f"/api/playback/sessions/{sid}/{name}", json={"time_ms": 90_000})
                self.assertEqual(late.status_code, 200, late.text)
                stored = service.store.load(sid)
                self.assertEqual((stored.state, stored.position_ms), ("stopped", 92_000))
                self.assertEqual([call.kwargs["state"] for call in to_plex.call_args_list], ["stopped"])

    def test_a_progress_report_after_the_stop_changes_nothing(self) -> None:
        for when in ("loaded before the stop", "arrives after the stop", "stop lands before the Plex report"):
            with self.subTest(when=when):
                service = self.install_service()
                sid = self.open_native().json()["session_id"]
                load, report = service.load_owned, service._report_to_plex

                def stop(service=service, load=load, report=report, sid=sid):
                    service.load_owned, service._report_to_plex = load, report
                    self.client.post(f"/api/playback/sessions/{sid}/stop", json={"time_ms": 92_000})

                def load_then_stop(*args, load=load, stop=stop):
                    session = load(*args)
                    stop()
                    return session

                def stop_then_report(*args, report=report, stop=stop):
                    stop()
                    report(*args)

                with patch("projectionist.engine.plex_report.report_engine_progress_to_plex") as to_plex, patch(
                    "projectionist.library.playback.update_local_view_offset"
                ) as saved:
                    if when.startswith("loaded"):
                        service.load_owned = load_then_stop
                    elif when.startswith("arrives"):
                        stop()
                    else:
                        service._report_to_plex = stop_then_report
                    late = self.client.post(f"/api/playback/sessions/{sid}/progress", json={"time_ms": 90_000})
                self.assertEqual(late.status_code, 200, late.text)
                stored = service.store.load(sid)
                self.assertEqual((stored.state, stored.position_ms), ("stopped", 92_000))
                self.assertEqual(saved.call_args.args[2], 92_000)
                self.assertEqual([call.kwargs["state"] for call in to_plex.call_args_list], ["stopped"])

    def test_no_request_that_was_under_way_starts_a_stopped_session_again(self) -> None:
        # Each request loads the session, then the stop lands, then the request carries on.
        for name in ("read", "master", "media", "seek", "quality", "audio", "failed"):
            with self.subTest(name=name):
                service = self.install_service()
                opened = self.open_native().json()
                sid, master = opened["session_id"], opened["master_url"]
                if name != "read":
                    self.made[-1].produce(4.0, 2, files=True)
                backends = len(self.made)
                context = service.context

                def stop_lands_now(session, context=context, sid=sid, service=service):
                    service.context = context
                    self.client.post(f"/api/playback/sessions/{sid}/stop", json={"time_ms": 92_000})
                    return context(session)

                service.context = stop_lands_now
                base = f"/api/playback/sessions/{sid}"
                first, second, third = self.title_patches()
                with first, second, third:
                    late = {
                        "read": lambda: self.client.get(base),
                        "master": lambda: self.client.get(master),
                        "media": lambda: self.client.get(master.replace("master.m3u8", f"e{opened['version']}/media.m3u8")),
                        "seek": lambda: self.client.post(f"{base}/seek", json={"position_ms": 10_000}),
                        "quality": lambda: self.client.post(f"{base}/quality", json={"quality": "480p", "offset_ms": 10_000}),
                        "audio": lambda: self.client.post(f"{base}/audio", json={"audio_stream_id": "1"}),
                        "failed": lambda: self.client.post(f"{base}/failed", json={"position_ms": 10_000, "reason": "media"}),
                    }[name]()
                self.assertIsNot(service.context, stop_lands_now, "the stop landed")
                self.assertEqual(late.status_code, 404, late.text)
                self.assertEqual(len(self.made), backends, "no new stream")
                self.assertIsNone(service.runtime.backend(service.store.load(sid)))
                stored = service.store.load(sid)
                self.assertEqual((stored.state, stored.position_ms), ("stopped", 92_000))

    def test_plex_hears_the_stop_last(self) -> None:
        import threading

        service = self.install_service()
        sid = self.open_native().json()["session_id"]
        session = service.store.load(sid)
        sent: list[str] = []
        sending, go_on = threading.Event(), threading.Event()

        def to_plex(*_args, state, **_kwargs):
            if state == "playing":
                sending.set()
                go_on.wait(5)
            sent.append(state)

        with patch("projectionist.engine.plex_report.report_engine_progress_to_plex", side_effect=to_plex):
            playing = threading.Thread(target=service._report_to_plex, args=(session, "playing", 90_000, 0))
            playing.start()
            self.assertTrue(sending.wait(5))
            stopping = threading.Thread(target=service._report_to_plex, args=(session, "stopped", 92_000, 0))
            stopping.start()
            stopping.join(0.2)
            go_on.set()
            playing.join(5)
            stopping.join(5)
        self.assertEqual(sent, ["playing", "stopped"])

    def _with_folder(self, service, session_id: str) -> Path:
        run = service.session_root(session_id) / "runs" / "file-001"
        run.mkdir(parents=True, exist_ok=True)
        (run / "seg_0000.m4s").write_bytes(b"x")
        return service.session_root(session_id)

    def test_stop_deletes_the_session_folder_and_no_other(self) -> None:
        service = self.install_service()
        first = self.open_native().json()["session_id"]
        second = self.open_native().json()["session_id"]
        gone, kept = self._with_folder(service, first), self._with_folder(service, second)
        self.assertEqual(self.client.post(f"/api/playback/sessions/{first}/stop", json={}).status_code, 200)
        self.assertFalse(gone.exists())
        self.assertTrue((kept / "runs" / "file-001" / "seg_0000.m4s").is_file())

    def test_a_pause_outlasts_the_idle_limit_and_then_plays_on(self) -> None:
        service = self.install_service()
        now = [service.clock()]
        service.clock = lambda: now[0]
        service.runtime.clock = service.clock
        body = self.open_native().json()
        sid = body["session_id"]
        self.made[-1].produce(6.0, 2, finished=True, files=True)
        folder = self._with_folder(service, sid)
        self.client.post(f"/api/playback/sessions/{sid}/progress", json={"time_ms": 5000, "state": "paused"})
        now[0] += 3600
        self.assertEqual(service.close_idle(), [])
        media = body["master_url"].rsplit("/", 1)[0]
        self.assertEqual(self.client.get(f"{media}/e1/r1/seg_0001.m4s").status_code, 200)
        self.client.post(f"/api/playback/sessions/{sid}/progress", json={"time_ms": 6000, "state": "playing"})
        now[0] += 121
        self.assertEqual(service.close_idle(), [sid])
        self.assertFalse(folder.exists())

    def test_prune_removes_only_folders_no_open_session_owns(self) -> None:
        from projectionist.playback.folders import prune_session_folders, remove_session_folder, sessions_root

        service = self.install_service()
        live = self._with_folder(service, self.open_native().json()["session_id"])
        orphan, young = self._with_folder(service, "orphan"), self._with_folder(service, "young")
        outside = self.data_dir / "outside"
        outside.mkdir()
        link = sessions_root(self.data_dir) / "link"
        link.symlink_to(outside)
        for folder in (live, orphan):
            os.utime(folder, (1, 1))
        self.assertEqual(prune_session_folders(self.db, self.data_dir), 1)
        self.assertFalse(orphan.exists())
        self.assertTrue(live.exists() and young.exists() and outside.exists() and link.is_symlink())
        for name in ("", ".", "..", "../sessions", "link"):
            self.assertFalse(remove_session_folder(self.data_dir, name))

    def test_a_segment_that_lands_during_the_wait_is_served(self) -> None:
        import threading
        import time

        service = self.install_service()
        service.segment_wait_s = 1.0
        body = self.open_native().json()
        self.made[-1].produce(4.0, 2, files=False)
        media = body["master_url"].rsplit("/", 1)[0]
        run = self.made[-1].run_dir
        assert run is not None

        def _write() -> None:
            time.sleep(0.15)
            (run / "init.mp4").write_bytes(b"init")
            (run / "seg_0000.m4s").write_bytes(b"seg")

        writer = threading.Thread(target=_write)
        writer.start()
        try:
            got = self.client.get(f"{media}/e1/r1/seg_0000.m4s")
        finally:
            writer.join(2)
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(got.content, b"seg")

    def test_a_segment_still_being_written_is_not_sent(self) -> None:
        from projectionist.playback.session import read_run_playlist

        service = self.install_service()
        service.segment_wait_s = 0.2
        body = self.open_native().json()
        self.made[-1].produce(4.0, 1, files=False)
        run = service.store.load(body["session_id"]).current_run()
        self.assertNotIn("seg_0007.m4s", read_run_playlist(run) or "")
        half_written = run.path() / "seg_0007.m4s"
        half_written.write_bytes(b"ha")
        media = body["master_url"].rsplit("/", 1)[0]
        got = self.client.get(f"{media}/e1/r{run.index}/seg_0007.m4s")
        self.assertEqual(got.status_code, 404, got.text)

    def test_a_run_folders_own_notes_are_never_served(self) -> None:
        """ffmpeg's log names the server Plex runs on, and the link needs no sign-in."""
        self.install_service()
        body = self.open_native().json()
        self.made[-1].produce(4.0, 1, files=True)
        first = self.made[-1].run_dir
        assert first is not None
        (first / "ffmpeg.log").write_text("Input #0, hls, from 'http://plex.test:32400/x'")
        media = body["master_url"].rsplit("/", 1)[0]
        for moved_on in (False, True):
            if moved_on:  # an earlier run is served from disk as it is
                self.client.post(f"/api/playback/sessions/{body['session_id']}/seek", json={"position_ms": 60_000})
                self.assertEqual(self.client.get(f"{media}/r1/seg_0000.m4s").status_code, 200)
            for path in ("r1/ffmpeg.log", "e1/r1/ffmpeg.log"):
                self.assertEqual(self.client.get(f"{media}/{path}").status_code, 404, path)

    def test_shim_start_returns_a_native_session(self) -> None:
        self.install_service()
        with patch("projectionist.web.playback_routes.start_playback") as plex_start:
            started = self.open_native("/api/library/playback/start")
        plex_start.assert_not_called()
        self.assertEqual(started.status_code, 200, started.text)
        body = started.json()
        self.assertTrue(body["native"])
        self.assertEqual(body["stream_url"], body["master_url"])
        sid = body["session_id"]
        moved = self.client.get(f"/api/library/playback/{sid}/master.m3u8", follow_redirects=False)
        self.assertEqual(moved.status_code, 307)
        self.assertEqual(moved.headers["location"], body["master_url"])
        sought = self.client.post(f"/api/library/playback/{sid}/seek", json={"offset_ms": 60_000})
        self.assertEqual(sought.status_code, 200, sought.text)
        self.assertEqual(sought.json()["start_offset_ms"], 60_000)


if __name__ == "__main__":
    unittest.main()
