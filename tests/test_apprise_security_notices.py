"""Owner alerts owns apprise.security_notices; an Email & push save must keep it."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.config_store import AppriseSettings, Settings, load_merged_settings, save_settings
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.web.rate_limit import clear_rate_limits


class AppriseSecurityNoticesSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-apprise-security-notices"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import importlib
        import projectionist.web.jobs as jobs
        import projectionist.web.app as app_mod

        jobs._manager = None
        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        from tests.owner_claim_helpers import grant_owner_claim

        grant_owner_claim(self.client)
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                apprise=AppriseSettings(
                    enabled=True,
                    urls="json://localhost/household",
                    security_notices=True,
                )
            ),
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        os.environ.pop("PROJECTIONIST_SETUP_STATE", None)
        self._tmpdir.cleanup()

    def test_get_settings_returns_security_notices(self) -> None:
        resp = self.client.get("/api/settings")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["apprise"]["security_notices"])

    def test_email_push_save_keeps_security_notices(self) -> None:
        current = self.client.get("/api/settings").json()
        payload = {
            **current,
            "apprise": {
                "enabled": True,
                "urls": "",
                "config": "",
                "tag": "",
            },
        }
        saved = self.client.put("/api/settings", json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["apprise"]["security_notices"])
        reloaded = load_merged_settings(Path(self._tmpdir.name))
        self.assertTrue(reloaded.apprise.security_notices)

    def test_owner_alerts_can_turn_security_notices_off(self) -> None:
        current = self.client.get("/api/settings").json()
        payload = {
            **current,
            "apprise": {
                **(current.get("apprise") or {}),
                "urls": "",
                "config": "",
                "security_notices": False,
            },
        }
        saved = self.client.put("/api/settings", json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()["apprise"]["security_notices"])
        reloaded = load_merged_settings(Path(self._tmpdir.name))
        self.assertFalse(reloaded.apprise.security_notices)
