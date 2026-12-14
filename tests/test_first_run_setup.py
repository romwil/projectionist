"""Tests for first-run owner setup API (11h, design/specs/auth.md §4)."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.auth import _hash_password, clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim


class FirstRunSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-first-run-setup-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        self._reload_app()

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        for key in (
            "DATA_DIR",
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _reload_app(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        app_mod.DATA_DIR = self.data_dir
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)

    def _enable_multi_user_with_owner_and_member(self) -> tuple[str, str]:
        (self.data_dir / "settings.json").write_text(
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
        self._reload_app()
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db
        pw = _hash_password("correct-horse-battery")
        db.create_local_user(
            user_id="setup-owner",
            display_name="Owner",
            password_hash=pw,
            role="owner",
            email="owner@example.test",
        )
        db.create_local_user(
            user_id="setup-member",
            display_name="Member",
            password_hash=pw,
            role="member",
            email="member@example.test",
        )
        return self._login("Owner"), self._login("Member")

    def _login(self, username: str) -> str:
        from tests.totp_login import finish_sign_in_code

        self.client.cookies.clear()
        clear_rate_limits()
        resp = self.client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse-battery"},
        )
        resp = finish_sign_in_code(self.client, resp, username, "correct-horse-battery")
        self.assertEqual(resp.status_code, 200, resp.text)
        token = self.client.cookies.get(SESSION_COOKIE_NAME)
        self.assertTrue(token)
        return str(token)

    def test_unconfigured_install_reports_plex_step_and_setup_reminder(self) -> None:
        resp = self.client.get("/api/setup")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["step"], "plex")
        self.assertFalse(body["completed"])
        self.assertFalse(body["already_configured"])
        self.assertTrue(body["reminder"])
        self.assertEqual(body["skipped"], [])
        self.assertFalse(body["steps"]["plex"]["connected"])
        self.assertNotIn("plex_token", body["steps"]["plex"])

        features = self.client.get("/api/features").json()
        self.assertTrue(features["setup_reminder"])

    def test_already_configured_install_reports_complete_and_no_reminder(self) -> None:
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://127.0.0.1:32400",
                    "plex_token": "example-token-placeholder",
                    "plex_movie_section": "Movies",
                    "plex_tv_section": "TV Shows",
                    "onboarding_complete": True,
                }
            ),
            encoding="utf-8",
        )
        self._reload_app()

        resp = self.client.get("/api/setup")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["step"], "done")
        self.assertTrue(body["completed"])
        self.assertTrue(body["already_configured"])
        self.assertFalse(body["reminder"])
        self.assertTrue(body["steps"]["plex"]["connected"])
        self.assertTrue(body["steps"]["libraries"]["complete"])
        self.assertNotIn("example-token-placeholder", resp.text)

        features = self.client.get("/api/features").json()
        self.assertFalse(features["setup_reminder"])

    def test_plex_plus_synced_library_counts_as_already_configured(self) -> None:
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://127.0.0.1:32400",
                    "plex_token": "example-token-placeholder",
                    "onboarding_complete": False,
                }
            ),
            encoding="utf-8",
        )
        self._reload_app()
        from projectionist.web.jobs import get_job_manager

        get_job_manager().db.upsert_library_item(
            {"rating_key": "rk-1", "media_type": "movie", "title": "Example Film", "year": 2020}
        )

        body = self.client.get("/api/setup").json()
        self.assertTrue(body["completed"])
        self.assertTrue(body["already_configured"])
        self.assertFalse(body["reminder"])
        self.assertFalse(self.client.get("/api/features").json()["setup_reminder"])

    def test_step_progression_skip_and_dismiss_reminder(self) -> None:
        # Connect Plex cannot be skipped.
        bad_skip = self.client.post("/api/setup/plex", json={"skip": True})
        self.assertEqual(bad_skip.status_code, 400)

        # Invalid URL rejected.
        bad_url = self.client.post(
            "/api/setup/plex",
            json={"plex_url": "ftp://example.invalid", "plex_token": "tok-placeholder"},
        )
        self.assertEqual(bad_url.status_code, 400)

        # Connect Plex advances to libraries.
        step1 = self.client.post(
            "/api/setup/plex",
            json={"plex_url": "http://127.0.0.1:32400", "plex_token": "tok-placeholder"},
        )
        self.assertEqual(step1.status_code, 200, step1.text)
        self.assertEqual(step1.json()["step"], "libraries")
        self.assertTrue(step1.json()["steps"]["plex"]["connected"])
        self.assertNotIn("tok-placeholder", step1.text)

        # Choose libraries saves sections and advances to invite.
        step2 = self.client.post(
            "/api/setup/libraries",
            json={
                "selected_libraries": [
                    {"key": "1", "title": "Movies", "role": "movies", "item_count": 120},
                    {"key": "2", "title": "TV Shows", "role": "tv", "item_count": 30},
                    {"key": "3", "title": "Kids", "role": "kids", "youth_safe": True, "item_count": 45},
                ]
            },
        )
        self.assertEqual(step2.status_code, 200, step2.text)
        body2 = step2.json()
        self.assertEqual(body2["steps"]["libraries"]["movie_section"], "Movies")
        self.assertEqual(body2["steps"]["libraries"]["tv_section"], "TV Shows")
        self.assertEqual(body2["steps"]["libraries"]["kids_section"], "Kids")

        # Skip invite records skipped step and keeps reminder active after finish.
        step3 = self.client.post("/api/setup/invite", json={"skip": True})
        self.assertEqual(step3.status_code, 200, step3.text)
        self.assertIn("invite", step3.json()["skipped"])

        done = self.client.post("/api/setup/done", json={"complete": True})
        self.assertEqual(done.status_code, 200, done.text)
        done_body = done.json()
        self.assertTrue(done_body["completed"])
        self.assertEqual(done_body["skipped"], ["invite"])
        self.assertTrue(done_body["reminder"])
        self.assertTrue(self.client.get("/api/features").json()["setup_reminder"])

        # Dismissing clears reminder cleanly.
        dismissed = self.client.post("/api/setup", json={"dismiss_reminder": True})
        self.assertEqual(dismissed.status_code, 200, dismissed.text)
        self.assertTrue(dismissed.json()["dismissed"])
        self.assertFalse(dismissed.json()["reminder"])
        self.assertFalse(self.client.get("/api/features").json()["setup_reminder"])

    def test_unknown_step_returns_400(self) -> None:
        resp = self.client.post("/api/setup/not-a-step", json={})
        self.assertEqual(resp.status_code, 400)

    def test_setup_endpoints_and_reminder_are_owner_only(self) -> None:
        owner_tok, member_tok = self._enable_multi_user_with_owner_and_member()

        # Unauthenticated: 401 on GET/POST /api/setup and no setup_reminder leaked on /api/features.
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/setup").status_code, 401)
        self.assertEqual(self.client.post("/api/setup", json={"dismiss_reminder": True}).status_code, 401)
        self.assertEqual(self.client.post("/api/setup/libraries", json={"skip": True}).status_code, 401)
        public_features = self.client.get("/api/features").json()
        self.assertFalse(public_features["authenticated"])
        self.assertNotIn("setup_reminder", public_features)

        # Non-owner member: 403 on GET/POST /api/setup and setup_reminder=False on /api/features.
        self.client.cookies.set(SESSION_COOKIE_NAME, member_tok)
        self.assertEqual(self.client.get("/api/setup").status_code, 403)
        self.assertEqual(self.client.post("/api/setup", json={"dismiss_reminder": True}).status_code, 403)
        self.assertEqual(self.client.post("/api/setup/libraries", json={"skip": True}).status_code, 403)
        member_features = self.client.get("/api/features").json()
        self.assertTrue(member_features["authenticated"])
        self.assertFalse(member_features["setup_reminder"])

        # Owner: 200 and setup_reminder=True while unconfigured.
        self.client.cookies.set(SESSION_COOKIE_NAME, owner_tok)
        self.assertEqual(self.client.get("/api/setup").status_code, 200)
        owner_features = self.client.get("/api/features").json()
        self.assertTrue(owner_features["setup_reminder"])


if __name__ == "__main__":
    unittest.main()
