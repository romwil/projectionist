"""Tests for per-member notification preferences matrix, test push, and weekly letter preview."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from projectionist.config_store import AppriseSettings, MailSettings, Settings
from projectionist.notifications.apprise_transport import AppriseSendError, AppriseSendResult
from projectionist.notifications.prefs import (
    DEFAULT_NOTIFICATION_PREFS,
    NOTIFICATION_PREF_KINDS,
    get_notification_prefs,
    save_notification_prefs,
)
from projectionist.notifications.service import deliver_notification


class NotificationPrefsApiTests(unittest.TestCase):
    """Per-member isolation, auth, validation, locked security channels, test push, and letter preview."""

    def setUp(self) -> None:
        from projectionist.web.auth import _hash_password, clear_pin_bindings
        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

        self._tmp = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-notif-prefs-session-secret-value"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        Path(self._tmp.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "local", "plex_login_enabled": False, "local_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        self.db = jobs.get_job_manager().db
        for name, role in (("owner", "owner"), ("alice", "member"), ("bob", "member")):
            self.db.create_local_user(
                user_id=f"local-{name}",
                display_name=name,
                password_hash=_hash_password("correct-horse"),
                role=role,
            )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs
        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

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
        self._tmp.cleanup()

    def _login(self, name: str) -> None:
        from tests.totp_login import finish_sign_in_code

        self.client.cookies.clear()
        resp = self.client.post(
            "/api/auth/local/login",
            json={"username": name, "password": "correct-horse"},
        )
        resp = finish_sign_in_code(self.client, resp, name, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_requires_authentication(self) -> None:
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/me/notification-prefs").status_code, 401)
        self.assertEqual(
            self.client.put(
                "/api/me/notification-prefs",
                json={"curator_note": {"app": False}},
            ).status_code,
            401,
        )
        self.assertEqual(self.client.post("/api/me/test-push").status_code, 401)
        self.assertEqual(self.client.get("/api/me/weekly-letter/preview").status_code, 401)

    def test_defaults_and_locked_security_channels(self) -> None:
        self._login("alice")
        resp = self.client.get("/api/me/notification-prefs")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(set(body["prefs"].keys()), set(NOTIFICATION_PREF_KINDS))
        self.assertEqual(body["prefs"], DEFAULT_NOTIFICATION_PREFS)
        self.assertEqual(body["locked"], {"security": ["app", "email"]})

        # Attempting to turn off security.app or security.email stays locked True,
        # while security.push can still be toggled.
        updated = self.client.put(
            "/api/me/notification-prefs",
            json={"security": {"app": False, "email": False, "push": True}},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        sec = updated.json()["prefs"]["security"]
        self.assertTrue(sec["app"])
        self.assertTrue(sec["email"])
        self.assertTrue(sec["push"])

    def test_per_member_isolation_and_round_trip(self) -> None:
        self._login("alice")
        put_resp = self.client.put(
            "/api/me/notification-prefs",
            json={
                "prefs": {
                    "curator_note": {"app": False, "email": True, "push": False},
                    "weekly_letter": {"app": True, "email": False, "push": True},
                }
            },
        )
        self.assertEqual(put_resp.status_code, 200, put_resp.text)
        alice_prefs = put_resp.json()["prefs"]
        self.assertEqual(alice_prefs["curator_note"], {"app": False, "email": True, "push": False})
        self.assertEqual(alice_prefs["weekly_letter"], {"app": True, "email": False, "push": True})
        # Unspecified kinds keep defaults.
        self.assertEqual(alice_prefs["arrival"], DEFAULT_NOTIFICATION_PREFS["arrival"])

        # Bob is unaffected by Alice's changes.
        self._login("bob")
        bob_resp = self.client.get("/api/me/notification-prefs")
        self.assertEqual(bob_resp.status_code, 200)
        self.assertEqual(bob_resp.json()["prefs"], DEFAULT_NOTIFICATION_PREFS)

        # Alice's changes persist on subsequent GET.
        self._login("alice")
        again = self.client.get("/api/me/notification-prefs")
        self.assertEqual(again.json()["prefs"]["curator_note"], {"app": False, "email": True, "push": False})

    def test_validation_rejects_bad_payloads(self) -> None:
        self._login("alice")
        for bad in (
            {},
            {"prefs": {}},
            {"unknown_kind": {"app": True}},
            {"arrival": {"sms": True}},
            {"arrival": {"app": "yes"}},
            {"arrival": {"app": 1}},
            {"arrival": {}},
            {"prefs": {"arrival": {"app": True}}, "extra": True},
        ):
            resp = self.client.put("/api/me/notification-prefs", json=bad)
            self.assertEqual(resp.status_code, 422, f"Expected 422 for {bad!r}, got {resp.status_code}")

    def test_push_unconfigured_returns_clean_honest_status(self) -> None:
        self._login("alice")
        with patch("projectionist.notifications.apprise_transport.apprise_available", return_value=True):
            resp = self.client.post("/api/me/test-push")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertFalse(data["configured"])
        self.assertEqual(data["status"], "unconfigured")
        self.assertIn("Admin → Mail", data["detail"])

    def test_push_unavailable_returns_clean_honest_status(self) -> None:
        self._login("alice")
        with patch("projectionist.notifications.apprise_transport.apprise_available", return_value=False):
            resp = self.client.post("/api/me/test-push")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertFalse(data["ok"])
        self.assertEqual(data["status"], "unavailable")

    def test_push_configured_sends_and_handles_errors(self) -> None:
        self._login("owner")
        configured_settings = Settings(
            apprise=AppriseSettings(enabled=True, urls="json://example.com/hook"),
        )
        with (
            patch("projectionist.web.notification_prefs_routes._settings", return_value=configured_settings),
            patch("projectionist.notifications.apprise_transport.apprise_available", return_value=True),
            patch(
                "projectionist.notifications.apprise_transport.send_apprise",
                return_value=AppriseSendResult(ok=True, notified=1, detail="ok"),
            ) as send_mock,
        ):
            resp = self.client.post("/api/me/test-push")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["status"], "sent")
        self.assertEqual(resp.json()["notified"], 1)
        send_mock.assert_called_once()

        with (
            patch("projectionist.web.notification_prefs_routes._settings", return_value=configured_settings),
            patch("projectionist.notifications.apprise_transport.apprise_available", return_value=True),
            patch(
                "projectionist.notifications.apprise_transport.send_apprise",
                side_effect=AppriseSendError("upstream rejected"),
            ),
        ):
            failed = self.client.post("/api/me/test-push")
        self.assertEqual(failed.status_code, 502)
        self.assertIn("upstream rejected", failed.json()["detail"])

    def test_weekly_letter_preview_for_signed_in_member(self) -> None:
        self._login("alice")
        resp = self.client.get("/api/me/weekly-letter/preview")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertIn("empty", data)

    def test_deliver_notification_respects_saved_matrix_prefs(self) -> None:
        self.db.update_user_profile("local-alice", notification_email="alice@example.com")
        save_notification_prefs(
            self.db,
            "local-alice",
            {
                "arrival": {"app": False, "email": True, "push": False},
            },
        )
        settings = Settings(
            mail=MailSettings(enabled=True, provider="smtp", smtp_host="mail.example.com", from_email="noreply@example.com"),
            apprise=AppriseSettings(enabled=True, urls="json://example.com/hook"),
        )
        with (
            patch("projectionist.notifications.service.mail_configured", return_value=True),
            patch("projectionist.notifications.service.send_mail", return_value=MagicMock(provider="smtp")) as mail_mock,
            patch("projectionist.notifications.service.send_apprise") as push_mock,
        ):
            result = deliver_notification(
                self.db,
                settings,
                user_id="local-alice",
                kind="arrival",
                title="Placeholder Film arrived",
                body="Now in the library.",
            )
        self.assertIsNone(result["notification"])
        self.assertTrue(result["emailed"])
        self.assertFalse(result["apprised"])
        mail_mock.assert_called_once()
        push_mock.assert_not_called()

        # Verify persisted helper reads back saved values cleanly.
        prefs = get_notification_prefs(self.db, "local-alice")
        self.assertEqual(prefs["arrival"], {"app": False, "email": True, "push": False})


if __name__ == "__main__":
    unittest.main()
