"""Watch Part 6: Quality menu — shared ladder, Plex path, and Engine path."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from projectionist.config_store import Settings
from projectionist.engine.captions import CaptionRendition
from projectionist.engine.planner import plan_playback
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.profiles import APPLE_TV_4K, CHROME, transcode_profile_for_quality
from projectionist.engine.quality import (
    available_quality_steps,
    build_quality_metadata,
    parse_playback_quality,
    quality_step_by_id,
)
from projectionist.engine.remux import quality_transcode_command
from projectionist.engine.session import (
    open_engine_session,
    reset_engine_sessions,
    resolve_session_file,
    select_engine_audio,
    switch_engine_session_quality,
)
from projectionist.engine.source import MediaAsset
from projectionist.library.db import Database
from projectionist.library.playback import (
    PlaybackError,
    change_playback_quality,
    get_session,
    reset_playback_sessions,
    start_playback,
    switch_playback_audio,
    universal_start_url,
)
from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.playback_helpers import _ensure_playback_secret


def _query_param(url: str, name: str) -> str:
    return (parse_qs(urlparse(url).query).get(name) or [""])[0]


def _fake_asset(
    *,
    width: int = 3840,
    height: int = 2160,
    hdr: str = "hdr10",
    codec: str = "hevc",
    level: str = "",
    audio: str = "aac",
    local_path: str = "",
    bitrate: int = 24_000_000,
) -> MediaAsset:
    resolved_level = level or ("153" if codec == "hevc" else "41")
    return MediaAsset(
        rating_key="sample-4k-1",
        source_path="/media/movies/example-film.mkv",
        local_path=local_path,
        readable=True,
        probe=ProbeResult(
            container="mkv",
            format_name="matroska",
            duration_s=5400.0,
            bitrate=bitrate,
            size=16_000_000_000,
            streams=[
                MediaStream(
                    index=0,
                    codec_type="video",
                    codec=codec,
                    width=width,
                    height=height,
                    level=resolved_level,
                    hdr=hdr,
                    bit_depth=10 if hdr else 8,
                ),
                MediaStream(
                    index=1,
                    codec_type="audio",
                    codec=audio,
                    channels=6,
                    language="eng",
                ),
            ],
        ),
    )


class _TrackedProc:
    def __init__(self) -> None:
        self.terminated = False
        self._code: int | None = None

    def poll(self) -> int | None:
        return self._code

    def terminate(self) -> None:
        self.terminated = True
        self._code = -15


class SharedQualityModelTests(unittest.TestCase):
    def test_filters_steps_below_source_resolution(self) -> None:
        steps_4k = available_quality_steps(source_width=3840, source_height=2160)
        self.assertEqual([s["id"] for s in steps_4k], ["original", "1080p-20", "1080p-12", "1080p-10", "1080p", "720p", "720p-3", "720p-2", "480p", "328p"])

        steps_1080 = available_quality_steps(source_width=1920, source_height=1080)
        self.assertEqual([s["id"] for s in steps_1080], ["original", "720p", "720p-3", "720p-2", "480p", "328p"])

        steps_720 = available_quality_steps(source_width=1280, source_height=720)
        self.assertEqual([s["id"] for s in steps_720], ["original", "480p", "328p"])

        steps_480 = available_quality_steps(source_width=854, source_height=480)
        self.assertEqual([s["id"] for s in steps_480], ["original", "328p"])

        steps_unknown = available_quality_steps(source_width=0, source_height=0)
        self.assertEqual([s["id"] for s in steps_unknown], ["original", "1080p-20", "1080p-12", "1080p-10", "1080p", "720p", "720p-3", "720p-2", "480p", "328p"])

    def test_build_quality_metadata_formats_summary_and_delivery(self) -> None:
        orig_4k = build_quality_metadata(
            current="original",
            source_width=3840,
            source_height=2160,
            source_hdr="hdr10",
            delivery="remux",
        )
        self.assertEqual(orig_4k["current"], "original")
        self.assertEqual(orig_4k["source"], "4K HDR")
        self.assertEqual(orig_4k["delivery"], "remux")
        self.assertEqual(orig_4k["summary"], "Original · 4K HDR · remux")
        self.assertEqual([s["id"] for s in orig_4k["steps"]], ["original", "1080p-20", "1080p-12", "1080p-10", "1080p", "720p", "720p-3", "720p-2", "480p", "328p"])

        capped = build_quality_metadata(
            current="720p",
            source_width=3840,
            source_height=2160,
            source_hdr="hdr10",
            delivery="remux",
        )
        self.assertEqual(capped["current"], "720p")
        self.assertEqual(capped["delivery"], "transcode")
        self.assertEqual(capped["summary"], "720p · 4 Mbps · transcode")

    def test_parse_quality_validation_and_transcode_profile(self) -> None:
        self.assertEqual(parse_playback_quality("original"), "original")
        self.assertEqual(parse_playback_quality("720"), "720p")
        self.assertEqual(parse_playback_quality("1080P"), "1080p")
        with self.assertRaises(ValueError):
            parse_playback_quality("999p")
        with self.assertRaises(ValueError):
            parse_playback_quality("")

        step = quality_step_by_id("720p")
        self.assertIsNotNone(step)
        assert step is not None
        tprof = transcode_profile_for_quality(CHROME, step)
        self.assertEqual(tprof.step_id, "720p")
        self.assertEqual(tprof.max_width, 1280)
        self.assertEqual(tprof.max_height, 720)
        self.assertEqual(tprof.max_bitrate_kbps, 4000)
        self.assertEqual(tprof.audio_codec, "aac")

    def test_planner_returns_transcode_for_step_below_source(self) -> None:
        asset = _fake_asset(width=3840, height=2160, hdr="hdr10", codec="hevc")
        planned = plan_playback(asset, APPLE_TV_4K, quality="720p")
        self.assertEqual(planned["plan"], "transcode")
        self.assertEqual(planned["quality_step"], "720p")
        self.assertEqual(planned["transcode_profile"]["max_bitrate_kbps"], 4000)

        # Step at/above source resolution stays on Original plan (no upscaling).
        # A 1080p source near the 8 Mbps step has nothing to gain from it.
        asset_1080 = _fake_asset(width=1920, height=1080, hdr="", codec="h264", bitrate=9_000_000)
        same = plan_playback(asset_1080, APPLE_TV_4K, quality="1080p")
        self.assertEqual(same["plan"], "remux")
        # A high-bitrate 1080p remux (33 Mbps) can drop to 1080p · 8 Mbps.
        remux = _fake_asset(width=1920, height=1080, hdr="", codec="h264", bitrate=33_000_000)
        dropped = plan_playback(remux, APPLE_TV_4K, quality="1080p")
        self.assertEqual(dropped["plan"], "transcode")
        self.assertEqual(dropped["quality_step"], "1080p")


class PlexQualitySwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        _ensure_playback_secret()
        self.db = Database(Path(self._tmpdir.name) / "play.db")
        self.db.upsert_library_item(
            {
                "rating_key": "sample-movie-1",
                "media_type": "movie",
                "title": "Sample Feature",
                "content_rating": "PG-13",
                "view_offset_ms": 15_000,
                "duration_ms": 6_000_000,
            }
        )
        reset_playback_sessions()
        self.settings = Settings(plex_url="http://plex.test:32400", plex_token="server-token")
        self.user = type("U", (), {"id": "owner", "is_youth": False})()

    def tearDown(self) -> None:
        reset_playback_sessions()
        self._tmpdir.cleanup()

    def test_universal_start_url_parameterizes_bitrate_and_resolution(self) -> None:
        orig_url = universal_start_url(
            "http://plex.test:32400",
            "sample-movie-1",
            session_id="sess-1",
            copy_video=True,
        )
        self.assertEqual(_query_param(orig_url, "maxVideoBitrate"), "200000")
        self.assertEqual(_query_param(orig_url, "videoResolution"), "")

        capped_url = universal_start_url(
            "http://plex.test:32400",
            "sample-movie-1",
            session_id="sess-1",
            copy_video=True,
            max_video_bitrate=4000,
            video_resolution="1280x720",
        )
        self.assertEqual(_query_param(capped_url, "maxVideoBitrate"), "4000")
        self.assertEqual(_query_param(capped_url, "videoResolution"), "1280x720")
        self.assertEqual(_query_param(capped_url, "autoAdjustQuality"), "0")

    def test_change_playback_quality_stops_prior_session_preserves_subtitles_and_restores_on_error(
        self,
    ) -> None:
        calls: list[str] = []

        def ok_fetch(url, **_kwargs):
            calls.append(url)
            return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

        video_facts = {
            "codec": "hevc",
            "profile": "main 10",
            "level": "153",
            "bit_depth": 10,
            "width": 3840,
            "height": 2160,
            "hdr": "hdr10",
        }
        started = start_playback(
            self.db,
            self.settings,
            rating_key="sample-movie-1",
            user=self.user,
            profile=CHROME.as_public(),
            video_facts=video_facts,
            fetch=ok_fetch,
        )

        self.assertEqual(started["quality"]["current"], "original")
        self.assertEqual(started["quality"]["summary"], "Original · 4K HDR · remux")
        self.assertEqual(
            [s["id"] for s in started["quality"]["steps"]],
            ["original", "1080p-20", "1080p-12", "1080p-10", "1080p", "720p", "720p-3", "720p-2", "480p", "328p"],
        )

        session = get_session(started["session_id"], user_id="owner")
        session.subtitle_stream_id = "42"
        first_plex_id = session.plex_session_id
        calls.clear()

        switched = change_playback_quality(
            session,
            "720p",
            120_000,
            fetch=ok_fetch,
            db=self.db,
        )
        stop_urls = [u for u in calls if "/transcode/universal/stop" in u]
        start_urls = [u for u in calls if "start.m3u8" in u]
        self.assertEqual(len(stop_urls), 1)
        self.assertEqual(len(start_urls), 1)
        self.assertEqual(_query_param(stop_urls[0], "session"), first_plex_id)
        second_plex_id = _query_param(start_urls[0], "session")
        self.assertNotEqual(second_plex_id, first_plex_id)
        self.assertEqual(_query_param(start_urls[0], "maxVideoBitrate"), "4000")
        self.assertEqual(_query_param(start_urls[0], "videoResolution"), "1280x720")
        self.assertEqual(_query_param(start_urls[0], "offset"), "120")
        self.assertEqual(_query_param(start_urls[0], "subtitleStreamID"), "42")
        self.assertEqual(switched["subtitle_stream_id"], "42")
        self.assertEqual(switched["quality"]["current"], "720p")
        self.assertEqual(switched["quality"]["delivery"], "transcode")
        self.assertEqual(switched["quality"]["summary"], "720p · 4 Mbps · transcode")

        # On Plex failure, keep session intact at previous quality & offset.
        calls.clear()

        def failing_480_fetch(url, **_kwargs):
            calls.append(url)
            if "start.m3u8" in url and "maxVideoBitrate=1500" in url:
                raise PlaybackError("Plex transcode failed")
            return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

        with self.assertRaises(PlaybackError):
            change_playback_quality(
                session,
                "480p",
                135_000,
                fetch=failing_480_fetch,
                db=self.db,
            )

        still_there = get_session(started["session_id"], user_id="owner")
        self.assertEqual(still_there.quality, "720p")
        self.assertEqual(still_there.view_offset_ms, 120_000)
        self.assertEqual(still_there.subtitle_stream_id, "42")

        # Switching back to original removes cap and restores remux summary.
        calls.clear()
        back = change_playback_quality(
            still_there,
            "original",
            140_000,
            fetch=ok_fetch,
            db=self.db,
        )
        start_urls = [u for u in calls if "start.m3u8" in u]
        self.assertEqual(len(start_urls), 1)
        self.assertEqual(_query_param(start_urls[0], "maxVideoBitrate"), "200000")
        self.assertEqual(_query_param(start_urls[0], "videoResolution"), "")
        self.assertEqual(back["quality"]["current"], "original")
        self.assertEqual(back["quality"]["summary"], "Original · 4K HDR · remux")


class EngineQualitySwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_engine_sessions()

    def tearDown(self) -> None:
        reset_engine_sessions()

    def test_engine_session_switches_to_transcode_and_back_to_remux_stopping_prior_ffmpeg(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "example-film.mkv"
            media.write_bytes(b"mkv")
            asset = _fake_asset(width=3840, height=2160, hdr="hdr10", codec="hevc", local_path=str(media))
            captions = [
                CaptionRendition(
                    track_id="en",
                    name="English",
                    language="en",
                    webvtt="WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nSample line\n",
                    default=True,
                )
            ]
            seen_cmds: list[list[str]] = []

            def runner(cmd, cwd):
                seen_cmds.append([str(part) for part in cmd])
                folder = Path(cwd)
                (folder / "init.mp4").write_bytes(b"init")
                (folder / "seg_0000.m4s").write_bytes(b"seg")
                (folder / "stream.m3u8").write_text(
                    "#EXTM3U\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:6.000,\nseg_0000.m4s\n",
                    encoding="utf-8",
                )

            session = open_engine_session(
                asset,
                APPLE_TV_4K,
                user_id="owner",
                title="Sample 4K Feature",
                duration_ms=5_400_000,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
                captions=captions,
            )
            pub1 = session.public()
            self.assertEqual(pub1["version"], 1)
            self.assertEqual(pub1["start_offset_ms"], 0)
            self.assertEqual(pub1["quality"]["current"], "original")
            self.assertEqual(pub1["quality"]["summary"], "Original · 4K HDR · remux")
            self.assertEqual(
                [s["id"] for s in pub1["quality"]["steps"]],
                ["original", "1080p-20", "1080p-12", "1080p-10", "1080p", "720p", "720p-3", "720p-2", "480p", "328p"],
            )

            # Attach a live mock process to prove switch terminates it cleanly.
            proc1 = _TrackedProc()
            session.process = proc1
            seen_cmds.clear()

            switch_engine_session_quality(
                session,
                quality="720p",
                offset_ms=120_000,
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertTrue(proc1.terminated)
            self.assertEqual(len(seen_cmds), 1)
            transcode_cmd = " ".join(seen_cmds[0])
            self.assertIn("-ss 120.000", transcode_cmd)
            self.assertIn("libx264", transcode_cmd)
            self.assertIn("4000k", transcode_cmd)

            pub2 = session.public()
            self.assertEqual(pub2["version"], 2)
            self.assertEqual(pub2["plan"], "transcode")
            self.assertEqual(pub2["start_offset_ms"], 120_000)
            self.assertIn("/v2/master.m3u8", pub2["playlist_url"])
            self.assertEqual(pub2["playlist_url"], pub2["master_url"])
            self.assertEqual(pub2["quality"]["current"], "720p")
            self.assertEqual(pub2["quality"]["delivery"], "transcode")
            self.assertEqual(pub2["quality"]["summary"], "720p · 4 Mbps · transcode")

            # Master playlist in v2/ advertises 720p resolution, 4 Mbps bandwidth, and keeps captions.
            master2 = resolve_session_file(session, "v2/master.m3u8").read_text(encoding="utf-8")
            self.assertIn("BANDWIDTH=4000000", master2)
            self.assertIn("RESOLUTION=1280x720", master2)
            self.assertIn('SUBTITLES="subs"', master2)

            # Switch back to Original restores remux plan & stops proc2.
            proc2 = _TrackedProc()
            session.process = proc2
            seen_cmds.clear()

            switch_engine_session_quality(
                session,
                quality="original",
                offset_ms=180_000,
                runner=runner,
                ffmpeg="ffmpeg",
            )
            self.assertTrue(proc2.terminated)
            self.assertEqual(len(seen_cmds), 1)
            remux_cmd = " ".join(seen_cmds[0])
            self.assertIn("-ss 180.000", remux_cmd)
            self.assertIn("-c copy", remux_cmd)

            pub3 = session.public()
            self.assertEqual(pub3["version"], 3)
            self.assertEqual(pub3["plan"], "try")
            self.assertEqual(pub3["start_offset_ms"], 180_000)
            self.assertIn("/v3/master.m3u8", pub3["playlist_url"])
            self.assertEqual(pub3["quality"]["current"], "original")
            self.assertEqual(pub3["quality"]["summary"], "Original · 4K HDR · remux")

    def test_quality_transcode_command_builds_expected_ffmpeg_args(self) -> None:
        cmd = quality_transcode_command(
            "ffmpeg",
            Path("/tmp/example.mkv"),
            max_width=1280,
            max_height=720,
            max_bitrate_kbps=4000,
            audio_codec="aac",
            audio_channels=6,
            max_channels=2,
            offset_s=95.5,
        )
        joined = " ".join(cmd)
        self.assertIn("-ss 95.500", joined)
        self.assertIn("libx264", joined)
        self.assertIn("-b:v 4000k", joined)
        self.assertIn("min(iw,1280)", joined)
        self.assertIn("min(ih,720)", joined)
        self.assertIn("-ac 2", joined)


class QualityRoutesHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_env = {
            key: os.environ.get(key)
            for key in (
                "DATA_DIR",
                "PROJECTIONIST_SKIP_DOTENV",
                "LLM_PROVIDER",
                "PROJECTIONIST_SESSION_SECRET",
                "PROJECTIONIST_SETUP_STATE",
            )
        }
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-quality-routes-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        reset_playback_sessions()
        reset_engine_sessions()
        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "features": {"multi_user_enabled": True},
                    "auth": {
                        "mode": "local",
                        "local_login_enabled": True,
                        "plex_login_enabled": False,
                    },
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
        from projectionist.web.jobs import get_job_manager

        self.db = get_job_manager().db
        pw = _hash_password("correct-horse-battery")
        self.db.create_local_user(
            user_id="member-a",
            display_name="Member A",
            password_hash=pw,
            role="member",
            email="a@example.test",
        )
        self.db.create_local_user(
            user_id="member-b",
            display_name="Member B",
            password_hash=pw,
            role="member",
            email="b@example.test",
        )
        self.db.upsert_library_item(
            {
                "rating_key": "sample-4k-1",
                "media_type": "movie",
                "title": "Sample 4K Feature",
                "content_rating": "PG",
                "view_offset_ms": 0,
                "duration_ms": 5_400_000,
            }
        )

    def tearDown(self) -> None:
        reset_playback_sessions()
        reset_engine_sessions()
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _login(self, username: str) -> None:
        self.client.cookies.clear()
        resp = self.client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse-battery"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_plex_quality_route_auth_ownership_and_validation(self) -> None:
        self._login("Member A")

        def ok_fetch(url, **_kwargs):
            return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

        with patch("projectionist.library.playback.fetch_plex_bytes", side_effect=ok_fetch), patch(
            "projectionist.library.playback.read_playback_metadata",
            return_value={
                "video": {
                    "codec": "hevc",
                    "width": 3840,
                    "height": 2160,
                    "hdr": "hdr10",
                    "bit_depth": 10,
                    "level": "153",
                },
                "markers": None,
                "thumb": "",
            },
        ):
            started = self.client.post(
                "/api/library/playback/start",
                json={"rating_key": "sample-4k-1", "profile": CHROME.as_public()},
            )
            self.assertEqual(started.status_code, 200, started.text)
            sid = started.json()["session_id"]

            # Bad quality value -> 400
            bad = self.client.post(
                f"/api/library/playback/{sid}/quality",
                json={"quality": "999p", "offset_ms": 60_000},
            )
            self.assertEqual(bad.status_code, 400)

            # Owner of session can switch to 720p
            ok = self.client.post(
                f"/api/library/playback/{sid}/quality",
                json={"quality": "720p", "offset_ms": 60_000},
            )
            self.assertEqual(ok.status_code, 200, ok.text)
            self.assertEqual(ok.json()["quality"]["current"], "720p")

            # Another household member is denied (403 Forbidden)
            self._login("Member B")
            other = self.client.post(
                f"/api/library/playback/{sid}/quality",
                json={"quality": "480p", "offset_ms": 60_000},
            )
            self.assertEqual(other.status_code, 403)

    def test_engine_quality_route_auth_ownership_and_offset_sec(self) -> None:
        media = Path(self._tmpdir.name) / "sample-film.mkv"
        media.write_bytes(b"mkv")
        asset = _fake_asset(width=3840, height=2160, hdr="hdr10", codec="hevc", local_path=str(media))

        def runner(cmd, cwd):
            del cmd
            folder = Path(cwd)
            (folder / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")

        session = open_engine_session(
            asset,
            APPLE_TV_4K,
            user_id="member-a",
            title="Sample 4K Feature",
            duration_ms=5_400_000,
            view_offset_ms=0,
            data_dir=Path(self._tmpdir.name),
            runner=runner,
            ffmpeg="ffmpeg",
        )

        # Unauthenticated -> 401
        self.client.cookies.clear()
        unauth = self.client.post(
            f"/api/playback/sessions/{session.session_id}/quality",
            json={"quality": "720p", "offset_sec": 90},
        )
        self.assertEqual(unauth.status_code, 401)

        # Different user -> 404
        self._login("Member B")
        other = self.client.post(
            f"/api/playback/sessions/{session.session_id}/quality",
            json={"quality": "720p", "offset_sec": 90},
        )
        self.assertEqual(other.status_code, 404)

        # Session owner -> 200 (accepts offset_sec)
        self._login("Member A")
        proc = _TrackedProc()
        with patch("projectionist.engine.session.start_quality_transcode", return_value=proc) as mock_start, patch(
            "projectionist.library.episode_investigate.capabilities.resolve_ffmpeg",
            return_value="ffmpeg",
        ):
            ok = self.client.post(
                f"/api/playback/sessions/{session.session_id}/quality",
                json={"quality": "720p", "offset_sec": 90.5},
            )
            self.assertEqual(ok.status_code, 200, ok.text)
            body = ok.json()
            self.assertEqual(body["quality"]["current"], "720p")
            self.assertEqual(body["quality"]["summary"], "720p · 4 Mbps · transcode")
            self.assertEqual(body["version"], 2)
            self.assertEqual(body["start_offset_ms"], 90_500)
            mock_start.assert_called_once()
            self.assertAlmostEqual(mock_start.call_args.kwargs["offset_s"], 90.5, places=2)

            bad = self.client.post(
                f"/api/playback/sessions/{session.session_id}/quality",
                json={"quality": "bogus", "offset_ms": 90_500},
            )
            self.assertEqual(bad.status_code, 400)


class QualityAndAudioInteractionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_engine_sessions()
        reset_playback_sessions()

    def tearDown(self) -> None:
        reset_engine_sessions()
        reset_playback_sessions()

    def test_engine_quality_switch_preserves_multi_audio_renditions_and_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "sample-multi-audio.mkv"
            media.write_bytes(b"mkv")
            probe = ProbeResult(
                container="mkv",
                format_name="matroska",
                duration_s=5400.0,
                bitrate=18_000_000,
                size=12_000_000_000,
                streams=[
                    MediaStream(
                        index=0,
                        codec_type="video",
                        codec="hevc",
                        width=3840,
                        height=2160,
                        level="153",
                        hdr="hdr10",
                        bit_depth=10,
                    ),
                    MediaStream(
                        index=1,
                        codec_type="audio",
                        codec="aac",
                        channels=2,
                        language="eng",
                        title="English",
                        default=True,
                    ),
                    MediaStream(
                        index=2,
                        codec_type="audio",
                        codec="aac",
                        channels=2,
                        language="fra",
                        title="French",
                        default=False,
                    ),
                ],
            )
            asset = MediaAsset(
                rating_key="multi-audio-4k",
                source_path="/media/movies/multi-audio.mkv",
                local_path=str(media),
                readable=True,
                probe=probe,
            )
            invocations: list[tuple[list[str], Path]] = []

            def runner(cmd, cwd):
                folder = Path(cwd)
                invocations.append((list(cmd), folder))
                (folder / "stream.m3u8").write_text("#EXTM3U\n#EXT-X-ENDLIST\n", encoding="utf-8")
                return _TrackedProc()

            session = open_engine_session(
                asset,
                APPLE_TV_4K,
                user_id="member-a",
                title="Sample Multi-Audio 4K",
                duration_ms=5_400_000,
                view_offset_ms=0,
                data_dir=Path(tmp),
                runner=runner,
                ffmpeg="ffmpeg",
            )
            # Select French track (stream index 2) before switching quality.
            after_audio = select_engine_audio(session, "2")
            self.assertEqual(after_audio["selected_audio_stream_id"], "2")

            invocations.clear()
            switch_engine_session_quality(
                session,
                quality="720p",
                offset_ms=60_000,
                runner=runner,
                ffmpeg="ffmpeg",
            )
            payload = session.public()
            self.assertEqual(payload["quality"]["current"], "720p")
            self.assertEqual(payload["selected_audio_stream_id"], "2")
            self.assertEqual(len(payload["audio_tracks"]), 2)

            v2_master = (session.directory / "v2" / "master.m3u8").read_text(encoding="utf-8")
            self.assertIn('TYPE=AUDIO,GROUP-ID="audio"', v2_master)
            self.assertIn('DEFAULT=YES,AUTOSELECT=YES,LANGUAGE="fra",CHANNELS="2",URI="audio/2/stream.m3u8"', v2_master)
            self.assertIn('RESOLUTION=1280x720,AUDIO="audio"', v2_master)

            # Video transcode ran video-only (-an) and selected audio rendition ran in v2/audio/2 at 60s.
            video_cmds = [cmd for cmd, cwd in invocations if cwd.name == "av"]
            audio_cmds = [cmd for cmd, cwd in invocations if cwd.parent.name == "audio"]
            self.assertEqual(len(video_cmds), 1)
            self.assertIn("-an", video_cmds[0])
            self.assertEqual(len(audio_cmds), 1)
            self.assertIn("-ss", audio_cmds[0])
            self.assertEqual(audio_cmds[0][audio_cmds[0].index("-ss") + 1], "60.000")
            self.assertTrue((session.directory / "v2" / "audio" / "2" / "stream.m3u8").is_file())

            # Switching back to Original keeps French selected.
            switch_engine_session_quality(
                session,
                quality="original",
                offset_ms=120_000,
                runner=runner,
                ffmpeg="ffmpeg",
            )
            restored = session.public()
            self.assertEqual(restored["quality"]["current"], "original")
            self.assertEqual(restored["selected_audio_stream_id"], "2")
            self.assertTrue((session.directory / "v3" / "audio" / "2" / "stream.m3u8").is_file())

    def test_plex_quality_and_audio_switches_preserve_each_others_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "projectionist.db")
            db.upsert_library_items(
                [
                    {
                        "rating_key": "plex-combo-1",
                        "title": "Sample Combo Film",
                        "year": 2024,
                        "media_type": "movie",
                        "duration_ms": 5_400_000,
                        "library_section": "Movies",
                    }
                ]
            )
            settings = Settings(plex_url="http://plex.test:32400", plex_token="tok-1")
            user = type("U", (), {"id": "member-a", "role": "member", "is_youth": False})()
            calls: list[tuple[str, str]] = []

            def fake_fetch(url, **kwargs):
                calls.append((str(kwargs.get("method") or "GET"), url))
                return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

            started = start_playback(
                db,
                settings,
                rating_key="plex-combo-1",
                user=user,
                fetch=fake_fetch,
                profile=CHROME,
                video_facts={"codec": "hevc", "width": 3840, "height": 2160, "hdr": "sdr", "bit_depth": 8},
                part_id="9001",
                audio_tracks=[
                    {"id": "101", "language": "English", "language_code": "eng", "channels": 6, "codec": "eac3", "selected": True, "default": True},
                    {"id": "102", "language": "Spanish", "language_code": "spa", "channels": 2, "codec": "aac", "selected": False, "default": False},
                ],
            )
            self.assertEqual(started["quality"]["current"], "original")
            self.assertEqual(started["selected_audio_stream_id"], "101")
            self.assertEqual(len(started["audio_tracks"]), 2)

            session = get_session(started["session_id"], user_id="member-a")
            self.assertEqual(session.part_id, "9001")

            # Switch quality -> preserves audio_tracks, selected_audio_stream_id, part_id, markers
            after_q = change_playback_quality(session, "720p", 45_000, fetch=fake_fetch, db=db)
            self.assertEqual(after_q["quality"]["current"], "720p")
            self.assertEqual(after_q["selected_audio_stream_id"], "101")
            self.assertEqual(len(after_q["audio_tracks"]), 2)
            self.assertEqual(session.part_id, "9001")
            self.assertIn("markers", after_q)

            # Switch audio -> preserves 720p quality step and updates selected_audio_stream_id
            after_a = switch_playback_audio(session, "102", 50_000, fetch=fake_fetch, db=db)
            self.assertEqual(after_a["quality"]["current"], "720p")
            self.assertEqual(after_a["selected_audio_stream_id"], "102")
            self.assertEqual(len(after_a["audio_tracks"]), 2)
            self.assertEqual(session.part_id, "9001")
            self.assertIn("markers", after_a)


if __name__ == "__main__":
    unittest.main()
