"""ENG-001 routes: owner path mappings and a path-free media description."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache


def _probe() -> ProbeResult:
    return ProbeResult(
        container="mkv",
        format_name="matroska,webm",
        duration_s=600.066,
        bitrate=4_500_000,
        size=337_500_000,
        streams=[
            MediaStream(index=0, codec_type="video", codec="h264", width=1920, height=1080, level="41"),
            MediaStream(index=1, codec_type="audio", codec="ac3", language="eng", channels=2),
        ],
    )


class EngineRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        self.media = self.data_dir / "film.mkv"
        self.media.write_bytes(b"not-a-real-mkv")
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-engine-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "features": {"multi_user_enabled": False},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        turned = self.client.patch("/api/auth/me", json={"play_through_just_for_me": True})
        self.assertEqual(turned.status_code, 200, turned.text)
        self.db = jobs.get_job_manager().db
        self.db.upsert_library_item(
            {
                "rating_key": "121986",
                "media_type": "movie",
                "title": "3 Ninjas",
                "tmdb_id": 8856,
                "imdb_id": "tt0103596",
                "duration_ms": 600_000,
            }
        )

    def tearDown(self) -> None:
        from projectionist.engine.session import reset_engine_sessions

        reset_engine_sessions()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        os.environ.pop("PROJECTIONIST_SETUP_STATE", None)
        self._tmpdir.cleanup()

    def test_owner_saves_mappings_and_media_hides_paths(self) -> None:
        saved = self.client.put(
            "/api/playback/path-mappings",
            json={
                "mappings": [
                    {"plex_prefix": "/data/media/movies", "container_prefix": str(self.data_dir)}
                ]
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["mappings"][0]["plex_prefix"], "/data/media/movies")
        listed = self.client.get("/api/playback/path-mappings")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["mappings"]), 1)

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()):
            media = self.client.get("/api/playback/media/121986")
        self.assertEqual(media.status_code, 200, media.text)
        body = media.json()
        self.assertNotIn(str(self.media), media.text)
        self.assertNotIn("/data/media", media.text)
        self.assertNotIn("server-token", media.text)
        self.assertTrue(body["readable"])
        self.assertTrue(body["probed"])
        self.assertEqual(body["container"], "mkv")
        self.assertEqual(body["identity"]["tmdb_id"], 8856)
        self.assertEqual(body["identity"]["imdb_id"], "tt0103596")
        self.assertEqual(body["streams"][0]["codec"], "h264")

    def test_owner_media_details_include_the_file(self) -> None:
        self.client.put(
            "/api/playback/path-mappings",
            json={
                "mappings": [
                    {"plex_prefix": "/data/media/movies", "container_prefix": str(self.data_dir)}
                ]
            },
        )
        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()):
            resp = self.client.get("/api/playback/media/121986/details")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["file"]["name"], "film.mkv")
        self.assertEqual(body["file"]["size_bytes"], 337_500_000)
        self.assertEqual(body["file"]["bitrate_bps"], 4_500_000)
        self.assertNotIn("server-token", resp.text)
        self.assertEqual(body["streams"][0]["codec"], "h264")

    def test_bad_mapping_is_rejected(self) -> None:
        resp = self.client.put(
            "/api/playback/path-mappings",
            json={"mappings": [{"plex_prefix": "relative", "container_prefix": "/movies"}]},
        )
        self.assertEqual(resp.status_code, 400)

    def test_hostile_rating_key_is_rejected(self) -> None:
        resp = self.client.get("/api/playback/media/bad%20key")
        self.assertEqual(resp.status_code, 400)

    def test_settings_put_keeps_path_mappings(self) -> None:
        saved = self.client.put(
            "/api/playback/path-mappings",
            json={"mappings": [{"plex_prefix": "/plex/movies", "container_prefix": "/movies"}]},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        partial = self.client.put("/api/settings", json={"movies_root": "/media/movies"})
        self.assertEqual(partial.status_code, 200, partial.text)
        listed = self.client.get("/api/playback/path-mappings")
        self.assertEqual(listed.json()["mappings"][0]["plex_prefix"], "/plex/movies")

    def test_plan_names_a_remux_without_a_file_path(self) -> None:
        saved = self.client.put(
            "/api/playback/path-mappings",
            json={"mappings": [{"plex_prefix": "/data/media/movies", "container_prefix": str(self.data_dir)}]},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()):
            plan = self.client.get("/api/playback/plan", params={"rating_key": "121986", "profile": "apple-tv-4k-3"})
        self.assertEqual(plan.status_code, 200, plan.text)
        body = plan.json()
        self.assertEqual(body["plan"], "remux")
        self.assertNotIn(str(self.media), plan.text)
        self.assertNotIn("/data/media", plan.text)
        unknown = self.client.get("/api/playback/plan", params={"rating_key": "121986", "profile": "nope"})
        self.assertEqual(unknown.status_code, 400)

    def test_session_token_serves_media_and_records_a_fallback(self) -> None:
        saved = self.client.put(
            "/api/playback/path-mappings",
            json={"mappings": [{"plex_prefix": "/data/media/movies", "container_prefix": str(self.data_dir)}]},
        )
        self.assertEqual(saved.status_code, 200, saved.text)

        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "stream.m3u8").write_text(
                "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXT-X-ENDLIST\n",
                encoding="utf-8",
            )
            return None

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            opened = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            )
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["plan"], "remux")
        self.assertTrue(body["playable"])
        self.assertNotIn(str(self.media), opened.text)
        master = self.client.get(body["master_url"])
        self.assertEqual(master.status_code, 200, master.text)
        self.assertIn("BANDWIDTH=", master.text)
        self.assertNotIn("SUBTITLES", master.text)
        self.assertIn("#EXT-X-ENDLIST", self.client.get(body["master_url"].rsplit("/", 1)[0] + "/av/stream.m3u8").text)
        broken = body["master_url"].replace(body["master_url"].split("/")[5], "not-the-token")
        self.assertEqual(self.client.get(broken).status_code, 404)
        with patch("projectionist.engine.plex_report.report_engine_progress_to_plex") as to_plex:
            progress = self.client.post(
                f"/api/playback/sessions/{body['session_id']}/progress",
                json={"time_ms": 15000, "duration_ms": 600000, "state": "paused"},
            )
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(int(self.db.library_item_by_rating_key("121986")["view_offset_ms"]), 15000)
        # Engine plays have no Plex session: the route tells Plex itself, so Plex marks watched.
        to_plex.assert_called_once()
        self.assertEqual(to_plex.call_args.kwargs["state"], "paused")
        self.assertEqual(to_plex.call_args.kwargs["time_ms"], 15000)

        def fake_audio(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                audio_codec=str(kwargs.get("audio_codec") or "aac"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
            return None

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.audio.start_audio_transcode",
            side_effect=fake_audio,
        ):
            chrome = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "chrome", "engine_opt_in": True},
            )
        self.assertEqual(chrome.status_code, 200, chrome.text)
        audio = chrome.json()
        self.assertEqual(audio["plan"], "audio")
        self.assertTrue(audio["playable"])
        self.assertIn("AC-3", audio["reason"])
        self.assertIn("/master.m3u8", audio["master_url"])
        master = self.client.get(audio["master_url"])
        self.assertEqual(master.status_code, 200, master.text)
        self.assertIn("mp4a.40.2", master.text)
        self.assertNotIn("ac-3", master.text)
        recorded = self.client.get(f"/api/playback/sessions/{audio['session_id']}")
        self.assertEqual(recorded.status_code, 200)
        self.assertEqual(recorded.json()["reason"], audio["reason"])

    def _map_movie(self) -> None:
        saved = self.client.put(
            "/api/playback/path-mappings",
            json={"mappings": [{"plex_prefix": "/data/media/movies", "container_prefix": str(self.data_dir)}]},
        )
        self.assertEqual(saved.status_code, 200, saved.text)

    def _open_with_probe(self, probe: ProbeResult):
        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
            return None

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=probe), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            return self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            )

    def test_engine_session_exposes_can_resume_and_start_over_zeros_offset(self) -> None:
        """Continue Watching offset opens a resume gate; start_over does not."""
        from projectionist.library.playback import update_local_view_offset

        self._map_movie()
        me = self.client.get("/api/auth/me").json()["user"]["id"]
        update_local_view_offset(self.db, "121986", 180_000, 600_000, user_id=me)

        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
            return None

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            resumed = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            )
            started_over = self.client.post(
                "/api/playback/sessions",
                json={
                    "rating_key": "121986",
                    "profile": "apple-tv-4k-3",
                    "engine_opt_in": True,
                    "start_over": True,
                },
            )
            update_local_view_offset(self.db, "121986", 60_000, 600_000, user_id=me)
            subthreshold = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            )
        self.assertEqual(resumed.status_code, 200, resumed.text)
        resume_body = resumed.json()
        self.assertEqual(resume_body["view_offset_ms"], 180_000)
        self.assertTrue(resume_body["can_resume"])
        self.assertEqual(resume_body["media_type"], "movie")
        self.assertEqual(started_over.status_code, 200, started_over.text)
        over_body = started_over.json()
        self.assertEqual(over_body["view_offset_ms"], 0)
        self.assertFalse(over_body["can_resume"])
        self.assertEqual(subthreshold.status_code, 200, subthreshold.text)
        quiet = subthreshold.json()
        self.assertEqual(quiet["view_offset_ms"], 0)
        self.assertFalse(quiet["can_resume"])

    def test_stop_logs_the_players_reason_on_one_line(self) -> None:
        """A first-frame fallback says why; the log line is one line, and no body still stops."""
        self._map_movie()

        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
            return None

        def open_session() -> str:
            opened = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            )
            self.assertEqual(opened.status_code, 200, opened.text)
            return opened.json()["session_id"]

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            first = open_session()
            with self.assertLogs("projectionist.engine.routes", level="INFO") as logs:
                stopped = self.client.post(
                    f"/api/playback/sessions/{first}/stop",
                    json={"reason": "Engine session made no progress\nfor 10 seconds\x1b[31m"},
                )
            self.assertEqual(stopped.status_code, 200, stopped.text)
            line = next(row for row in logs.output if "left by the player" in row)
            self.assertIn("Engine session made no progress for 10 seconds", line)
            self.assertIn(first, line)
            self.assertNotIn("\n", line)
            self.assertNotIn("\x1b", line)

            second = open_session()
            with patch("projectionist.engine.plex_report.report_engine_progress_to_plex") as to_plex:
                bare = self.client.post(f"/api/playback/sessions/{second}/stop")
            self.assertEqual(bare.status_code, 200, bare.text)
            to_plex.assert_called_once()
            self.assertEqual(to_plex.call_args.kwargs["state"], "stopped")

            third = open_session()
            with patch("projectionist.engine.plex_report.report_engine_progress_to_plex") as to_plex, patch(
                "projectionist.library.playback.update_local_view_offset"
            ) as saved:
                last = self.client.post(
                    f"/api/playback/sessions/{third}/stop", json={"time_ms": 92_000, "duration_ms": 600_000}
                )
            self.assertEqual(last.status_code, 200, last.text)
            saved.assert_called_once()
            self.assertEqual(saved.call_args.args[2:4], (92_000, 600_000))
            self.assertEqual(to_plex.call_args.kwargs["time_ms"], 92_000)

            # A progress report that loaded its session before the stop, or whose Plex
            # report is still waiting, changes nothing once the stop is done.
            from projectionist.engine import routes as engine_routes
            from projectionist.engine import session as engine_session

            get, report = engine_session.get_engine_session, engine_routes._report_to_plex
            for when in ("loaded before the stop", "stop lands before the Plex report"):
                with self.subTest(when=when):
                    fourth = open_session()
                    with patch(
                        "projectionist.engine.plex_report.report_engine_progress_to_plex"
                    ) as to_plex, patch("projectionist.library.playback.update_local_view_offset") as saved, patch.object(
                        engine_session, "get_engine_session", side_effect=get
                    ) as getter, patch.object(engine_routes, "_report_to_plex", side_effect=report) as reporter:

                        def stop(sid=fourth, getter=getter, reporter=reporter):
                            getter.side_effect, reporter.side_effect = get, report
                            self.client.post(f"/api/playback/sessions/{sid}/stop", json={"time_ms": 92_000})

                        def load_then_stop(*args, stop=stop, **kwargs):
                            session = get(*args, **kwargs)
                            stop()
                            return session

                        def stop_then_report(*args, stop=stop, **kwargs):
                            stop()
                            report(*args, **kwargs)

                        if when.startswith("loaded"):
                            getter.side_effect = load_then_stop
                        else:
                            reporter.side_effect = stop_then_report
                        late = self.client.post(f"/api/playback/sessions/{fourth}/progress", json={"time_ms": 90_000})
                        gone = self.client.post(f"/api/playback/sessions/{fourth}/progress", json={"time_ms": 90_000})
                    self.assertEqual(late.status_code, 200, late.text)
                    self.assertEqual(gone.status_code, 404, gone.text)
                    self.assertEqual(saved.call_args.args[2], 92_000)
                    self.assertEqual(
                        [(c.kwargs["state"], c.kwargs["time_ms"]) for c in to_plex.call_args_list], [("stopped", 92_000)]
                    )

    def test_household_webvtt_plays_through_the_engine(self) -> None:
        from projectionist.engine.captions import CAPTION_FALLBACK_REASON

        self._map_movie()
        self.db.upsert_library_item(
            {
                "rating_key": "121986",
                "media_type": "movie",
                "title": "A Foreign Film",
                "original_language": "ja",
                "duration_ms": 600_000,
            }
        )
        cache = self.data_dir / "subtitles" / "121986"
        cache.mkdir(parents=True)
        (cache / "en.srt").write_text(
            "1\n00:00:01,500 --> 00:00:03,000\nHello from the house\n",
            encoding="utf-8",
        )
        probe = _probe()
        probe.streams.append(
            MediaStream(
                index=4,
                codec_type="subtitle",
                codec="hdmv_pgs_subtitle",
                language="eng",
                subtitle_kind="image",
            )
        )
        opened = self._open_with_probe(probe)
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["plan"], "remux")
        self.assertTrue(body["playable"])
        self.assertNotIn(CAPTION_FALLBACK_REASON, body["reason"])
        self.assertNotIn(str(self.media), opened.text)
        master = self.client.get(body["master_url"])
        self.assertEqual(master.status_code, 200, master.text)
        self.assertIn('SUBTITLES="subs"', master.text)
        self.assertIn('LANGUAGE="en"', master.text)
        self.assertIn("DEFAULT=YES", master.text)
        self.assertNotIn(str(self.media), master.text)
        base = body["master_url"].rsplit("/", 1)[0]
        playlist = self.client.get(f"{base}/subs/cached-en.m3u8")
        self.assertEqual(playlist.status_code, 200, playlist.text)
        self.assertIn("#EXT-X-PLAYLIST-TYPE:VOD", playlist.text)
        self.assertIn("cached-en.vtt", playlist.text)
        vtt = self.client.get(f"{base}/subs/cached-en.vtt")
        self.assertEqual(vtt.status_code, 200, vtt.text)
        self.assertIn("text/vtt", vtt.headers["content-type"])
        self.assertTrue(vtt.text.startswith("WEBVTT"))
        self.assertIn("Hello from the house", vtt.text)
        self.assertIn("00:00:01.500 --> 00:00:03.000", vtt.text)
        self.assertNotIn(str(self.media), vtt.text)

    def test_picture_captions_record_a_plex_fallback(self) -> None:
        from projectionist.engine.captions import CAPTION_FALLBACK_REASON

        self._map_movie()
        self.db.upsert_library_item(
            {
                "rating_key": "121986",
                "media_type": "movie",
                "title": "Pictures",
                "original_language": "ja",
                "duration_ms": 600_000,
            }
        )
        # A Japanese-language film with Japanese audio needs captions.
        probe = _probe()
        probe.streams[1] = replace(probe.streams[1], language="jpn")
        probe.streams.append(
            MediaStream(
                index=4,
                codec_type="subtitle",
                codec="hdmv_pgs_subtitle",
                language="eng",
                subtitle_kind="image",
            )
        )
        opened = self._open_with_probe(probe)
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["plan"], "plex-fallback")
        self.assertFalse(body["playable"])
        self.assertEqual(body["reason"], CAPTION_FALLBACK_REASON)
        self.assertEqual(body["master_url"], "")
        recorded = self.client.get(f"/api/playback/sessions/{body['session_id']}")
        self.assertEqual(recorded.status_code, 200, recorded.text)
        self.assertEqual(recorded.json()["reason"], CAPTION_FALLBACK_REASON)

    def test_missing_opt_in_stays_on_the_library_path(self) -> None:
        from projectionist.engine.session import OPT_IN_REASON

        self._map_movie()
        with patch("projectionist.engine.session.start_remux") as remux:
            opened = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3"},
            )
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["plan"], "library")
        self.assertFalse(body["playable"])
        self.assertEqual(body["master_url"], "")
        self.assertEqual(body["session_id"], "")
        self.assertEqual(body["reason"], OPT_IN_REASON)
        self.assertNotIn(str(self.media), opened.text)
        remux.assert_not_called()

    def test_device_credential_plays_a_header_free_playlist(self) -> None:
        """A paired device has no session cookie. The playlist token is the credential."""
        from projectionist.devices.native_login import issue_device_credential
        from projectionist.engine.session import OPT_IN_REASON

        self._map_movie()
        self.db.upsert_plex_user(
            user_id="owner-device",
            display_name="Owner",
            email=None,
            plex_user_id="plex-device",
            role="owner",
        )
        self.db.update_user_profile("owner-device", play_through_just_for_me=True)
        issued = issue_device_credential(
            self.db, user_id="owner-device", kind="iphone", label="Phone"
        )
        credential = issued["credential"]
        settings_path = self.data_dir / "settings.json"
        current = json.loads(settings_path.read_text(encoding="utf-8"))
        features = dict(current.get("features") or {})
        features["multi_user_enabled"] = True
        current["features"] = features
        settings_path.write_text(json.dumps(current), encoding="utf-8")
        self.client.cookies.clear()
        bearer = {"Authorization": f"Bearer {credential}"}

        with patch("projectionist.engine.session.start_remux") as remux:
            declined = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3"},
                headers=bearer,
            )
        self.assertEqual(declined.status_code, 200, declined.text)
        self.assertEqual(declined.json()["plan"], "library")
        self.assertFalse(declined.json()["playable"])
        self.assertEqual(declined.json()["reason"], OPT_IN_REASON)
        remux.assert_not_called()
        self.assertEqual(
            self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "engine_opt_in": True},
            ).status_code,
            401,
        )

        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
            return None

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            opened = self.client.post(
                "/api/playback/sessions",
                json={
                    "rating_key": "121986",
                    "profile": "apple-tv-4k-3",
                    "engine_opt_in": True,
                },
                headers=bearer,
            )
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertTrue(body["playable"], body)
        self.assertTrue(body["master_url"])
        self.client.cookies.clear()
        playlist = self.client.get(body["master_url"])
        self.assertEqual(playlist.status_code, 200, playlist.text)
        self.assertIn("#EXTM3U", playlist.text)
        with_bearer = self.client.get(body["master_url"], headers=bearer)
        self.assertEqual(with_bearer.status_code, 200, with_bearer.text)
        wrong = body["master_url"].replace(body["master_url"].split("/")[5], "not-the-token")
        rejected = self.client.get(wrong)
        self.assertEqual(rejected.status_code, 404, rejected.text)
        self.assertNotEqual(rejected.status_code, 401)
        self.assertEqual(
            self.client.get(f"/api/playback/sessions/{body['session_id']}").status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                f"/api/playback/sessions/{body['session_id']}/progress",
                json={"time_ms": 1, "duration_ms": 600000},
            ).status_code,
            401,
        )

    def test_device_credential_fetches_a_segment_with_the_path_token(self) -> None:
        """AVPlayer loads an fMP4 segment with the path token alone. No cookie, no bearer."""
        from projectionist.devices.native_login import issue_device_credential

        self._map_movie()
        self.db.upsert_plex_user(
            user_id="owner-device",
            display_name="Owner",
            email=None,
            plex_user_id="plex-device",
            role="owner",
        )
        self.db.update_user_profile("owner-device", play_through_just_for_me=True)
        issued = issue_device_credential(
            self.db, user_id="owner-device", kind="iphone", label="Living Room"
        )
        credential = issued["credential"]
        settings_path = self.data_dir / "settings.json"
        current = json.loads(settings_path.read_text(encoding="utf-8"))
        features = dict(current.get("features") or {})
        features["multi_user_enabled"] = True
        current["features"] = features
        settings_path.write_text(json.dumps(current), encoding="utf-8")
        self.client.cookies.clear()
        bearer = {"Authorization": f"Bearer {credential}"}

        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            av = directory / "av"
            av.mkdir(parents=True, exist_ok=True)
            (av / "init.mp4").write_bytes(b"fmp4-init")
            (av / "seg_0000.m4s").write_bytes(b"fmp4-segment")
            (av / "stream.m3u8").write_text(
                "#EXTM3U\n"
                '#EXT-X-MAP:URI="init.mp4"\n'
                "#EXTINF:6.000,\n"
                "seg_0000.m4s\n"
                "#EXT-X-ENDLIST\n",
                encoding="utf-8",
            )
            return None

        self.assertEqual(
            self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            ).status_code,
            401,
        )
        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            opened = self.client.post(
                "/api/playback/sessions",
                json={
                    "rating_key": "121986",
                    "profile": "apple-tv-4k-3",
                    "engine_opt_in": True,
                },
                headers=bearer,
            )
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertTrue(body["playable"], body)
        base = body["master_url"].rsplit("/", 1)[0]
        segment_url = f"{base}/av/seg_0000.m4s"
        self.client.cookies.clear()
        segment = self.client.get(segment_url)
        self.assertEqual(segment.status_code, 200, segment.text)
        self.assertEqual(segment.content, b"fmp4-segment")
        self.assertIn("video/iso.segment", segment.headers.get("content-type", ""))
        self.assertNotIn("curatorx_session", self.client.cookies)
        wrong = segment_url.replace(segment_url.split("/")[5], "not-the-token")
        rejected = self.client.get(wrong)
        self.assertEqual(rejected.status_code, 404, rejected.text)
        self.assertNotEqual(rejected.status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(
            self.client.get(f"/api/playback/sessions/{body['session_id']}").status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                f"/api/playback/sessions/{body['session_id']}/progress",
                json={"time_ms": 1, "duration_ms": 600000},
            ).status_code,
            401,
        )

    def test_prepared_text_plays_without_extracting_during_the_session(self) -> None:
        from projectionist.engine.caption_prep import extract_text_captions
        from projectionist.engine.source import MediaAsset

        self._map_movie()
        self.db.upsert_library_item(
            {
                "rating_key": "121986",
                "media_type": "movie",
                "title": "Example Subtitled Film",
                "original_language": "ja",
                "duration_ms": 600_000,
            }
        )
        probe = _probe()
        probe.streams.append(
            MediaStream(index=2, codec_type="subtitle", codec="subrip", language="eng", subtitle_kind="text")
        )
        asset = MediaAsset(
            rating_key="121986",
            readable=True,
            local_path=str(self.media),
            probe=probe,
        )

        def extract(source: Path, index: int, dest: Path) -> None:
            dest.write_text(
                "WEBVTT\n\n00:00:04.000 --> 00:00:05.000\nAlready WebVTT\n",
                encoding="utf-8",
            )

        self.assertEqual(extract_text_captions(asset, data_dir=self.data_dir, extractor=extract), "ready")
        with patch(
            "projectionist.engine.caption_prep.subprocess.run",
            side_effect=AssertionError("play must not extract captions"),
        ):
            opened = self._open_with_probe(probe)
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["plan"], "remux", body)
        self.assertTrue(body["playable"])
        base = body["master_url"].rsplit("/", 1)[0]
        vtt = self.client.get(f"{base}/subs/s2.vtt")
        self.assertEqual(vtt.status_code, 200, vtt.text)
        self.assertIn("Already WebVTT", vtt.text)

    def test_text_not_ready_records_the_caption_fallback_and_queues_prep(self) -> None:
        from projectionist.engine.captions import CAPTION_PENDING_REASON

        self._map_movie()
        self.db.upsert_library_item(
            {
                "rating_key": "121986",
                "media_type": "movie",
                "title": "Example Subtitled Film",
                "original_language": "ja",
                "duration_ms": 600_000,
            }
        )
        # A Japanese-language film with Japanese audio needs captions.
        probe = _probe()
        probe.streams[1] = replace(probe.streams[1], language="jpn")
        probe.streams.append(
            MediaStream(index=2, codec_type="subtitle", codec="subrip", language="eng", subtitle_kind="text")
        )
        calls = {"remux": 0}

        def fake_start(source, directory, **kwargs):
            calls["remux"] += 1
            raise AssertionError("captions that are not ready must not remux")

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=probe), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ), patch(
            "projectionist.engine.caption_prep.subprocess.run",
            side_effect=AssertionError("play must not extract captions"),
        ):
            opened = self.client.post(
                "/api/playback/sessions",
                json={"rating_key": "121986", "profile": "apple-tv-4k-3", "engine_opt_in": True},
            )
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["plan"], "plex-fallback")
        self.assertFalse(body["playable"])
        self.assertEqual(body["reason"], CAPTION_PENDING_REASON)
        self.assertEqual(calls["remux"], 0)
        queued = json.loads((self.data_dir / "caption_prep_queue.json").read_text(encoding="utf-8"))
        self.assertEqual(queued["items"][0]["rating_key"], "121986")
        self.assertEqual(queued["items"][0]["reason"], "play")

    def test_preroll_hands_off_a_slowed_source_and_a_failed_engine_starts_the_library(self) -> None:
        self._map_movie()
        held = {}

        class _Proc:
            def __init__(self) -> None:
                self.code = None
                self.terminated = False

            def poll(self):
                return self.code

            def terminate(self) -> None:
                self.terminated = True
                self.code = -15

        proc = _Proc()

        def fake_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            held["dir"] = directory
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
                captions=kwargs.get("captions"),
            )
            (directory / "av").mkdir(parents=True, exist_ok=True)
            return proc

        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=fake_start,
        ):
            opened = self.client.post(
                "/api/playback/sessions",
                json={
                    "rating_key": "121986",
                    "profile": "apple-tv-4k-3",
                    "engine_opt_in": True,
                    "preroll": True,
                },
            )
        self.assertEqual(opened.status_code, 200, opened.text)
        body = opened.json()
        self.assertEqual(body["state"], "preparing")
        self.assertEqual(body["step"], "remuxing")
        self.assertIsNone(body["ready_at_handoff"])
        self.assertTrue(body["playable"])

        (held["dir"] / "av" / "stream.m3u8").write_text(
            "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:6.000,\nseg_0000.m4s\n",
            encoding="utf-8",
        )
        handed = self.client.get(
            f"/api/playback/sessions/{body['session_id']}",
            params={"handoff": "true"},
        )
        self.assertEqual(handed.status_code, 200, handed.text)
        self.assertEqual(handed.json()["state"], "ready")
        self.assertTrue(handed.json()["ready_at_handoff"])
        self.assertGreaterEqual(handed.json()["prepare_ms"], 0)

        stopped = self.client.post(f"/api/playback/sessions/{body['session_id']}/stop")
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertTrue(proc.terminated)

        def dead_start(source, directory, **kwargs):
            from projectionist.engine.remux import write_master

            directory = Path(directory)
            write_master(
                directory,
                kwargs.get("probe"),
                file_size=100,
                duration_ms=int(kwargs.get("duration_ms") or 600_000),
            )
            (directory / "av").mkdir(parents=True, exist_ok=True)
            return _FinishedProc()

        library = {
            "session_id": "lib-preroll",
            "stream_url": "/api/library/playback/lib-preroll/index.m3u8",
        }
        with patch(
            "projectionist.engine.routes.plex_part_paths",
            return_value=["/data/media/movies/film.mkv"],
        ), patch("projectionist.engine.source.probe_file", return_value=_probe()), patch(
            "projectionist.engine.session.start_remux",
            side_effect=dead_start,
        ), patch(
            "projectionist.library.playback.start_playback",
            return_value=library,
        ) as started, patch(
            "projectionist.library.playback.get_session",
            return_value=object(),
        ), patch(
            "projectionist.library.playback.stop_playback",
            return_value={"ok": True},
        ) as stopped_library:
            failed = self.client.post(
                "/api/playback/sessions",
                json={
                    "rating_key": "121986",
                    "profile": "apple-tv-4k-3",
                    "engine_opt_in": True,
                    "preroll": True,
                    "offset_ms": 12000,
                },
            )
            self.assertEqual(failed.status_code, 200, failed.text)
            switched = failed.json()
            self.assertEqual(switched["plan"], "library")
            self.assertEqual(switched["library_session_id"], "lib-preroll")
            self.assertEqual(switched["stream_url"], library["stream_url"])
            self.assertEqual(switched["state"], "")
            self.assertEqual(switched["step"], "waiting_on_plex")
            started.assert_called_once()
            self.assertEqual(started.call_args.kwargs["offset_ms"], 12000)
            self.client.post(f"/api/playback/sessions/{switched['session_id']}/stop")
            stopped_library.assert_called_once()


class _FinishedProc:
    def poll(self):
        return 1

    def terminate(self) -> None:
        return None
