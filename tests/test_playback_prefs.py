"""Tests for per-member playback defaults (GET/PATCH /api/auth/me playback{})."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache


class PlaybackPrefsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = cls._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-playback-prefs-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        Path(cls._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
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
        cls.app = app_mod.app
        cls.db = jobs.get_job_manager().db
        pw = _hash_password("correct-horse-battery")
        cls.db.create_local_user(
            user_id="pb-owner",
            display_name="pb-owner",
            password_hash=pw,
            role="owner",
            email="owner@example.test",
        )
        cls.db.create_local_user(
            user_id="pb-member-a",
            display_name="pb-member-a",
            password_hash=pw,
            role="member",
            email="member-a@example.test",
        )
        cls.db.create_local_user(
            user_id="pb-member-b",
            display_name="pb-member-b",
            password_hash=pw,
            role="member",
            email="member-b@example.test",
        )
        cls.db.create_local_user(
            user_id="pb-youth",
            display_name="pb-youth",
            password_hash=pw,
            role="member",
            email="youth@example.test",
        )
        cls.db.set_user_youth("pb-youth", True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def setUp(self) -> None:
        clear_rate_limits()

    def _client_for(self, username: str) -> TestClient:
        client = TestClient(self.app)
        resp = client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse-battery"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn(SESSION_COOKIE_NAME, resp.cookies)
        return client

    def test_requires_auth(self) -> None:
        anon = TestClient(self.app)
        self.assertEqual(anon.get("/api/auth/me").status_code, 401)
        self.assertEqual(
            anon.patch("/api/auth/me", json={"playback": {"autoplay_next": False}}).status_code,
            401,
        )

    def test_adult_and_youth_defaults(self) -> None:
        member = self._client_for("pb-member-a")
        me = member.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        pb = me.json()["user"]["playback"]
        self.assertEqual(
            pb,
            {
                "subtitles_default": False,
                "subtitle_language": "en",
                "subtitle_position": "bottom",
                "subtitle_size": "medium",
                "subtitle_color": "white",
                "subtitle_background": "box",
                "audio_language": "original",
                "autoplay_next": True,
                "autoplay_countdown_s": 8,
                "still_watching_after": 3,
                "default_quality": "auto",
                "default_quality_set": False,
            },
        )

        youth = self._client_for("pb-youth")
        youth_me = youth.get("/api/auth/me")
        self.assertEqual(youth_me.status_code, 200)
        youth_pb = youth_me.json()["user"]["playback"]
        self.assertFalse(youth_pb["autoplay_next"])
        self.assertEqual(youth_pb["autoplay_countdown_s"], 8)
        self.assertEqual(youth_pb["subtitle_position"], "bottom")

        # Updating another playback field on a Youth account keeps autoplay_next False.
        patched = youth.patch("/api/auth/me", json={"playback": {"subtitle_language": "es"}})
        self.assertEqual(patched.status_code, 200)
        self.assertEqual(patched.json()["user"]["playback"]["subtitle_language"], "es")
        self.assertFalse(patched.json()["user"]["playback"]["autoplay_next"])

    def test_partial_patch_persists_and_isolates_members(self) -> None:
        member_a = self._client_for("pb-member-a")
        member_b = self._client_for("pb-member-b")

        r1 = member_a.patch(
            "/api/auth/me",
            json={
                "playback": {
                    "subtitles_default": True,
                    "subtitle_language": "fr",
                    "subtitle_position": "top",
                    "subtitle_size": "large",
                    "subtitle_color": "yellow",
                    "subtitle_background": "solid",
                    "audio_language": "ja",
                    "autoplay_next": False,
                    "autoplay_countdown_s": 15,
                    "still_watching_after": 5,
                    "default_quality": "1080p",
                }
            },
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        pb_a = r1.json()["user"]["playback"]
        self.assertEqual(
            pb_a,
            {
                "subtitles_default": True,
                "subtitle_language": "fr",
                "subtitle_position": "top",
                "subtitle_size": "large",
                "subtitle_color": "yellow",
                "subtitle_background": "solid",
                "audio_language": "ja",
                "autoplay_next": False,
                "autoplay_countdown_s": 15,
                "still_watching_after": 5,
                "default_quality": "1080p",
                "default_quality_set": True,
            },
        )

        # Partial update only changes the sent field.
        r2 = member_a.patch(
            "/api/auth/me",
            json={"playback": {"default_quality": "720p", "autoplay_countdown_s": 5}},
        )
        self.assertEqual(r2.status_code, 200)
        pb_a2 = r2.json()["user"]["playback"]
        self.assertEqual(pb_a2["default_quality"], "720p")
        self.assertEqual(pb_a2["autoplay_countdown_s"], 5)
        self.assertEqual(pb_a2["subtitle_language"], "fr")
        self.assertEqual(pb_a2["subtitle_position"], "top")
        self.assertFalse(pb_a2["autoplay_next"])

        # Re-read via GET /api/auth/me confirms persistence.
        r3 = member_a.get("/api/auth/me")
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(r3.json()["user"]["playback"], pb_a2)

        # Member B is unaffected (strictly per-member).
        pb_b = member_b.get("/api/auth/me").json()["user"]["playback"]
        self.assertEqual(pb_b["default_quality"], "auto")
        self.assertFalse(pb_b["default_quality_set"])
        # Choosing "auto" is a choice too.
        chosen = member_b.patch("/api/auth/me", json={"playback": {"default_quality": "auto"}})
        self.assertTrue(chosen.json()["user"]["playback"]["default_quality_set"])
        self.assertEqual(pb_b["subtitle_language"], "en")
        self.assertTrue(pb_b["autoplay_next"])
        self.assertEqual(pb_b["autoplay_countdown_s"], 8)

    def test_invalid_values_rejected_422(self) -> None:
        member = self._client_for("pb-member-b")
        invalid_payloads = [
            {"playback": {"default_quality": "999p"}},
            {"playback": {"subtitle_position": "middle"}},
            {"playback": {"subtitle_size": "giant"}},
            {"playback": {"subtitle_color": "purple"}},
            {"playback": {"subtitle_background": "glow"}},
            {"playback": {"subtitle_language": "not-a-code!"}},
            {"playback": {"audio_language": "123"}},
            {"playback": {"autoplay_countdown_s": 10}},
            {"playback": {"autoplay_countdown_s": 0}},
            {"playback": {"autoplay_countdown_s": -5}},
            {"playback": {"still_watching_after": 99}},
            {"playback": {"still_watching_after": -1}},
        ]
        for body in invalid_payloads:
            with self.subTest(body=body):
                resp = member.patch("/api/auth/me", json=body)
                self.assertEqual(resp.status_code, 422, f"{body} -> {resp.status_code} {resp.text}")


if __name__ == "__main__":
    unittest.main()
