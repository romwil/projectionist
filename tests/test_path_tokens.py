"""SEC-036a: path tokens for library playback, Live Studio stream, and weather media."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.library.playback import reset_playback_sessions
from projectionist.web.path_tokens import reset_path_tokens
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


PLAYLIST = (
    "#EXTM3U\n"
    "http://plex.test:32400/video/:/transcode/universal/session/abc/seg.ts?X-Plex-Token=server-token\n"
)


class PathTokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-path-token-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        clear_session_secret_cache()
        clear_rate_limits()
        reset_playback_sessions()
        reset_path_tokens()
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "features": {
                        "multi_user_enabled": True,
                        "open_auto_provision": True,
                        "live_channels_enabled": True,
                    },
                    "auth": {"mode": "plex", "plex_login_enabled": True},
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
        grant_owner_claim(self.client)
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 1, "title": "Owner", "email": "owner@example.com"},
        ):
            signed = sign_in_plex_token(self.client, "token-1")
        self.assertEqual(signed.status_code, 200, signed.text)
        import projectionist.web.jobs as jobs

        self.db = jobs.get_job_manager().db
        self.db.upsert_library_item(
            {
                "rating_key": "rk-heat",
                "media_type": "movie",
                "title": "Heat",
                "content_rating": "R",
                "view_offset_ms": 0,
                "duration_ms": 1000,
            }
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        reset_playback_sessions()
        reset_path_tokens()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _fake_fetch(self, url, **_kwargs):
        return PLAYLIST.encode("utf-8"), "application/vnd.apple.mpegurl", 200, url

    def test_library_token_playlist_needs_no_bearer_and_keeps_cookie_hls(self) -> None:
        with patch(
            "projectionist.connectors.plex.cached_machine_identifier",
            return_value="machine-1",
        ), patch("projectionist.library.playback.fetch_plex_bytes", side_effect=self._fake_fetch):
            started = self.client.post("/api/library/playback/start", json={"rating_key": "rk-heat"})
            self.assertEqual(started.status_code, 200, started.text)
            body = started.json()
            cookie_stream = self.client.get(body["stream_url"])
            self.assertEqual(cookie_stream.status_code, 200, cookie_stream.text)
            self.assertIn("/api/library/playback/", cookie_stream.text)
            self.assertNotIn("/t/", cookie_stream.text)

            token_url = body["token_stream_url"]
            self.assertIn("/t/", token_url)
            self.client.cookies.clear()
            bare = TestClient(self.client.app)
            tokenless = bare.get(body["stream_url"])
            self.assertEqual(tokenless.status_code, 401)
            wrong = bare.get(token_url.replace("/t/", "/t/wrong-", 1))
            self.assertEqual(wrong.status_code, 404)
            token_stream = bare.get(token_url)
            self.assertEqual(token_stream.status_code, 200, token_stream.text)
            self.assertIn("/t/", token_stream.text)
            self.assertNotIn("server-token", token_stream.text)
            self.assertNotIn("plex.test", token_stream.text)
            leaked = bare.get(token_url.replace("index.m3u8", "library/sections"))
            self.assertEqual(leaked.status_code, 404)
            other_media = bare.get(token_url.replace("index.m3u8", "library/metadata/1/file.mp4"))
            self.assertEqual(other_media.status_code, 404)
            odd = bare.get(token_url.replace("/t/", "/t/töken-", 1))
            self.assertEqual(odd.status_code, 404)

    def test_live_studio_token_path_is_not_a_cookie_gate(self) -> None:
        self.client.cookies.clear()
        bare = TestClient(self.client.app)
        tokenless = bare.get("/api/live-channels/stream/station-a/index.m3u8")
        self.assertEqual(tokenless.status_code, 401)
        wrong = bare.get("/api/live-channels/stream/station-a/t/not-a-token/index.m3u8")
        self.assertEqual(wrong.status_code, 404)
        from projectionist.web.path_tokens import live_token_url

        issued = live_token_url("station-a")
        answered = bare.get(issued)
        self.assertNotEqual(answered.status_code, 401)
        self.assertEqual(answered.status_code, 404)

    def test_weather_token_media_needs_no_bearer(self) -> None:
        weather = self.client.get("/api/live/weather")
        self.assertEqual(weather.status_code, 200, weather.text)
        token = weather.json().get("media_token")
        self.assertTrue(token)
        name = "a" * 32 + ".opus"
        image_id = "b" * 32
        self.client.cookies.clear()
        bare = TestClient(self.client.app)
        self.assertEqual(bare.get(f"/api/live/weather/audio/{name}").status_code, 401)
        self.assertEqual(bare.get(f"/api/live/weather/t/wrong-token/audio/{name}").status_code, 404)
        missing = bare.get(f"/api/live/weather/t/{token}/audio/{name}")
        self.assertEqual(missing.status_code, 404)
        self.assertNotEqual(missing.status_code, 401)
        self.assertEqual(bare.get(f"/api/live/weather/t/{token}/image/{image_id}").status_code, 404)
