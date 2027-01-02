"""SEC-036b: the app door is a separate ASGI app, bearer-only, default off."""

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
from projectionist.web.app_door import (
    APP_DOOR_ROUTES,
    assert_allow_list_is_not_client_routes,
    create_app_door,
)
from projectionist.web.client_contract import CLIENT_ROUTES
from projectionist.web.path_tokens import reset_path_tokens
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token

PLAYLIST = (
    "#EXTM3U\n"
    "http://plex.test:32400/video/:/transcode/universal/session/abc/seg.ts?X-Plex-Token=server-token\n"
)


class AppDoorAllowListTests(unittest.TestCase):
    def test_allow_list_is_not_a_copy_of_client_routes(self) -> None:
        assert_allow_list_is_not_client_routes()
        self.assertNotEqual(APP_DOOR_ROUTES, CLIENT_ROUTES)
        self.assertNotIn(("POST", "/api/auth/local/login"), APP_DOOR_ROUTES)
        self.assertNotIn(("GET", "/api/library/playback/{session_id}/master.m3u8"), APP_DOOR_ROUTES)
        self.assertIn(("GET", "/api/live-ota/streams/{stream_id}/{token}/{name}"), APP_DOOR_ROUTES)
        self.assertIn(("GET", "/api/library/playback/{session_id}/t/{token}/{path:path}"), APP_DOOR_ROUTES)

    def test_compose_and_rollout_do_not_map_8789(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for relative in (
            "docker-compose.yml",
            "docker-compose.unraid.yml",
            "scripts/unraid-rollout.sh",
        ):
            text = (root / relative).read_text(encoding="utf-8")
            self.assertNotIn("8789", text, relative)


class AppDoorListenerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-app-door-session-secret"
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
        self.user = TestClient(app_mod.app)
        grant_owner_claim(self.user)
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 1, "title": "Owner", "email": "owner@example.com"},
        ):
            signed = sign_in_plex_token(self.user, "token-1")
        self.assertEqual(signed.status_code, 200, signed.text)
        self.door = TestClient(create_app_door(app_mod.app))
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
            "PROJECTIONIST_TRUST_PROXY_HEADERS",
            "PROJECTIONIST_PROXY_KIND",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _pair(self) -> str:
        issued = self.door.post("/api/devices/pair/issue", json={})
        self.assertEqual(issued.status_code, 200, issued.text)
        self.assertNotIn("set-cookie", {key.lower() for key in issued.headers})
        claimed = self.user.post(
            "/api/devices/pair/claim", json={"code": issued.json()["code"]}
        )
        self.assertEqual(claimed.status_code, 200, claimed.text)
        poll = self.door.get(f"/api/devices/pair/pending/{issued.json()['pending_id']}")
        self.assertEqual(poll.status_code, 200, poll.text)
        credential = poll.json().get("credential")
        self.assertTrue(credential)
        return str(credential)

    def _fake_fetch(self, url, **_kwargs):
        return PLAYLIST.encode("utf-8"), "application/vnd.apple.mpegurl", 200, url

    def test_untagged_html_and_docs_are_404(self) -> None:
        self.assertEqual(self.door.get("/").status_code, 404)
        self.assertEqual(self.door.get("/docs").status_code, 404)
        self.assertEqual(self.door.get("/openapi.json").status_code, 404)
        self.assertEqual(self.door.get("/api/curators").status_code, 404)
        self.assertEqual(self.door.get("/api/settings").status_code, 404)
        self.assertEqual(self.door.post("/api/auth/local/login", json={}).status_code, 404)
        self.assertEqual(self.door.options("/api/features").status_code, 404)

    def test_handshake_routes_stay_off_the_app_door(self) -> None:
        self.assertEqual(self.door.post("/api/auth/plex/pin", json={}).status_code, 404)
        self.assertEqual(self.door.get("/api/auth/plex/pin/1").status_code, 404)
        self.assertEqual(self.door.get("/api/auth/oidc/authorize").status_code, 404)
        self.assertEqual(self.door.post("/api/auth/oidc/authorize", json={}).status_code, 404)
        self.assertEqual(self.door.get("/api/auth/oidc/callback").status_code, 404)
        self.assertEqual(self.door.post("/api/auth/oidc/exchange", json={}).status_code, 404)
        self.assertEqual(self.door.post("/api/auth/native/exchange", json={}).status_code, 404)
        self.assertEqual(self.door.post("/api/auth/native/sheet/finish", json={}).status_code, 404)
        self.assertEqual(self.door.post("/api/auth/owner-code/step", json={}).status_code, 404)
        self.assertEqual(self.door.get("/api/invites/validate").status_code, 404)
        self.assertEqual(self.door.post("/api/invites/redeem/local", json={}).status_code, 404)
        self.assertEqual(self.door.post("/api/access-requests", json={}).status_code, 404)
        self.assertEqual(self.door.post("/api/auth/local/register", json={}).status_code, 404)

    def test_anonymous_features_and_health_are_401(self) -> None:
        self.assertEqual(self.door.get("/api/health").status_code, 401)
        self.assertEqual(self.door.get("/api/features").status_code, 401)

    def test_cookie_does_not_authenticate(self) -> None:
        cookie = self.user.cookies.get(SESSION_COOKIE_NAME)
        self.assertTrue(cookie)
        refused = self.door.get(
            "/api/auth/me",
            headers={"Cookie": f"{SESSION_COOKIE_NAME}={cookie}"},
        )
        self.assertEqual(refused.status_code, 401, refused.text)
        self.assertNotIn("set-cookie", {key.lower() for key in refused.headers})

    def test_access_header_is_not_a_session(self) -> None:
        refused = self.door.get(
            "/api/auth/me",
            headers={"Cf-Access-Jwt-Assertion": "not-a-session"},
        )
        self.assertEqual(refused.status_code, 401, refused.text)

    def test_pairing_and_bearer_on_the_app_door(self) -> None:
        credential = self._pair()
        headers = {"Authorization": f"Bearer {credential}"}
        me = self.door.get("/api/auth/me", headers=headers)
        self.assertEqual(me.status_code, 200, me.text)
        features = self.door.get("/api/features", headers=headers)
        self.assertEqual(features.status_code, 200, features.text)
        claim = self.door.post(
            "/api/devices/pair/claim",
            json={"code": "ABCD-EFGH"},
            headers=headers,
        )
        self.assertEqual(claim.status_code, 404)
        approve = self.door.post(
            "/api/auth/device-code/approve",
            json={"code": "ABCD-EFGH"},
            headers=headers,
        )
        self.assertEqual(approve.status_code, 404)
        settings = self.door.get("/api/settings", headers=headers)
        self.assertEqual(settings.status_code, 404)

    def test_setup_token_cannot_call_me_on_the_app_door(self) -> None:
        issued = self.user.post("/api/devices/setup")
        self.assertEqual(issued.status_code, 200, issued.text)
        token = issued.json()["token"]
        looked = self.door.post("/api/devices/setup/look", json={"token": token})
        self.assertEqual(looked.status_code, 200, looked.text)
        self.assertNotIn("credential", looked.json())
        me = self.door.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(me.status_code, 401, me.text)

    def test_tokenless_live_and_weather_media_are_404(self) -> None:
        self.assertEqual(
            self.door.get("/api/live-channels/stream/ch-1/index.m3u8").status_code,
            404,
        )
        self.assertEqual(self.door.get("/api/live/weather/audio/clip.mp3").status_code, 404)
        self.assertEqual(self.door.get("/api/live/weather/image/img-1").status_code, 404)
        cookie = self.user.cookies.get(SESSION_COOKIE_NAME)
        refused = self.door.get(
            "/api/live/weather/audio/clip.mp3",
            headers={"Cookie": f"{SESSION_COOKIE_NAME}={cookie}"},
        )
        self.assertEqual(refused.status_code, 404)

    def test_tokenless_library_media_is_404_and_path_token_works(self) -> None:
        credential = self._pair()
        headers = {"Authorization": f"Bearer {credential}"}
        with patch(
            "projectionist.connectors.plex.cached_machine_identifier",
            return_value="machine-1",
        ), patch("projectionist.library.playback.fetch_plex_bytes", side_effect=self._fake_fetch):
            started = self.door.post(
                "/api/library/playback/start",
                json={"rating_key": "rk-heat"},
                headers=headers,
            )
            self.assertEqual(started.status_code, 200, started.text)
            body = started.json()
            tokenless = self.door.get(body["stream_url"])
            self.assertEqual(tokenless.status_code, 404)
            cookie_as_auth = self.door.get(
                body["stream_url"],
                headers={"Cookie": f"{SESSION_COOKIE_NAME}=anything"},
            )
            self.assertEqual(cookie_as_auth.status_code, 404)
            token_url = body["token_stream_url"]
            wrong = self.door.get(token_url.replace("/t/", "/t/wrong-", 1))
            self.assertEqual(wrong.status_code, 404)
            token_stream = self.door.get(token_url)
            self.assertEqual(token_stream.status_code, 200, token_stream.text)
            self.assertIn("/t/", token_stream.text)

    def test_live_ota_token_path_is_allowed_without_bearer(self) -> None:
        answered = self.door.get("/api/live-ota/streams/stream-a/not-a-token/index.m3u8")
        self.assertNotEqual(answered.status_code, 401)
        self.assertEqual(answered.status_code, 404)

    def test_public_http_is_refused(self) -> None:
        public = TestClient(create_app_door(), client=("8.8.8.8", 12345))
        refused = public.get("/api/health")
        self.assertEqual(refused.status_code, 403, refused.text)
        spoofed = public.get("/api/health", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(spoofed.status_code, 403, spoofed.text)

    def test_oversized_pairing_body_is_413(self) -> None:
        huge = b'{"kind":"tv","label":"' + (b"a" * 70000) + b'"}'
        refused = self.door.post(
            "/api/devices/pair/issue",
            content=huge,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(refused.status_code, 413, refused.text)

    def test_trusted_connector_https_is_allowed(self) -> None:
        os.environ["PROJECTIONIST_TRUST_PROXY_HEADERS"] = "1"
        os.environ["PROJECTIONIST_PROXY_KIND"] = "forwarded"
        connector = TestClient(create_app_door(), client=("127.0.0.1", 12345))
        answered = connector.get(
            "/api/health",
            headers={
                "X-Forwarded-For": "8.8.8.8",
                "X-Forwarded-Proto": "https",
            },
        )
        self.assertEqual(answered.status_code, 401, answered.text)


class AppDoorSingleOwnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-app-door-single-owner"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.user = TestClient(app_mod.app)
        self.door = TestClient(create_app_door(app_mod.app))

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def test_login_off_does_not_open_the_app_door(self) -> None:
        user_features = self.user.get("/api/features")
        self.assertEqual(user_features.status_code, 200, user_features.text)
        self.assertEqual(self.door.get("/api/features").status_code, 401)
        self.assertEqual(self.door.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.door.get("/api/health").status_code, 401)


class AppDoorDefaultOffTests(unittest.TestCase):
    def test_fresh_install_leaves_the_listener_off(self) -> None:
        from projectionist.web.app_door import app_door_enabled

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {"DATA_DIR": tmp, "PROJECTIONIST_SKIP_DOTENV": "1"},
                clear=False,
            ) as env:
                env.pop("PROJECTIONIST_APP_DOOR_DISABLE", None)
                self.assertFalse(app_door_enabled())
