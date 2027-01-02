"""SEC-033: a Plex-only member is asked to add another way in."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class MethodReminderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-method-reminder-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        clear_session_secret_cache()
        clear_rate_limits()
        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "open_auto_provision": True},
                    "auth": {
                        "mode": "plex",
                        "plex_login_enabled": True,
                        "plex_method_deadline": "",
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
        grant_owner_claim(self.client)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _plex_member(self) -> None:
        account = {
            "id": 42,
            "uuid": "plex-uuid-42",
            "username": "sam",
            "title": "Sam",
            "email": "sam@example.test",
            "thumb": "",
        }
        with patch("projectionist.web.auth.fetch_plex_account", return_value=account):
            signed = sign_in_plex_token(self.client, "member-token")
        self.assertEqual(signed.status_code, 200, signed.text)

    def test_plex_only_member_is_asked_and_can_skip(self) -> None:
        self._plex_member()
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200, me.text)
        reminder = me.json()["user"]["add_another_method"]
        self.assertTrue(reminder["needed"])
        self.assertTrue(reminder["skippable"])
        skipped = self.client.post(
            "/api/me/method-reminder/skip",
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(skipped.status_code, 200, skipped.text)
        again = self.client.get("/api/auth/me")
        self.assertNotIn("add_another_method", again.json()["user"])

    def test_after_the_deadline_the_reminder_cannot_be_skipped(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["auth"]["plex_method_deadline"] = "2020-01-01"
        path.write_text(json.dumps(payload), encoding="utf-8")
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        self._plex_member()
        me = self.client.get("/api/auth/me")
        reminder = me.json()["user"]["add_another_method"]
        self.assertFalse(reminder["skippable"])
        refused = self.client.post(
            "/api/me/method-reminder/skip",
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(refused.status_code, 400, refused.text)

    def test_saving_the_date_keeps_household_login(self) -> None:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 1, "title": "Owner", "email": "owner@example.com"},
        ):
            signed = sign_in_plex_token(self.client, "token-1")
        self.assertEqual(signed.status_code, 200, signed.text)
        saved = self.client.put(
            "/api/settings",
            json={"auth": {"plex_method_deadline": "2027-02-01"}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        settings = self.client.get("/api/settings")
        self.assertEqual(settings.status_code, 200, settings.text)
        body = settings.json()
        self.assertTrue(body["features"]["multi_user_enabled"])
        self.assertTrue(body["auth"]["plex_login_enabled"])
        self.assertEqual(body["auth"]["plex_method_deadline"], "2027-02-01")

    def test_plex_member_can_add_a_password(self) -> None:
        self._plex_member()
        added = self.client.post(
            "/api/auth/password/set",
            json={"new_password": "another-way-in"},
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(added.status_code, 200, added.text)
        me = self.client.get("/api/auth/me")
        self.assertTrue(me.json()["user"]["has_password"])
        self.assertNotIn("add_another_method", me.json()["user"])
