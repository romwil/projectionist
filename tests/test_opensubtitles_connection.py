"""OpenSubtitles key in Admin → Connections: stored encrypted, env wins, owner-only Test."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings, load_merged_settings
from projectionist.library.episode_investigate.capabilities import opensubtitles_api_key
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.web.setup import service_credential_stored
from projectionist.web.setup import test_opensubtitles as check_opensubtitles
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token

_OS_ENV = (
    "PROJECTIONIST_OPENSUBTITLES_API_KEY",
    "OPENSUBTITLES_API_KEY",
    "PROJECTIONIST_OPENSUBTITLES_USERNAME",
    "PROJECTIONIST_OPENSUBTITLES_PASSWORD",
)
_SEARCH = "projectionist.library.subtitle_cache.OpenSubtitlesClient.search"


def _without_os_env() -> dict:
    return {key: value for key, value in os.environ.items() if key not in _OS_ENV}


class OpenSubtitlesKeyResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        self._env = patch.dict(os.environ, _without_os_env(), clear=True)
        self._env.start()
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"

    def tearDown(self) -> None:
        self._env.stop()
        self._tmpdir.cleanup()

    def _save_key(self, key: str) -> None:
        settings = Settings()
        settings.opensubtitles_api_key = key
        settings.save(self.data_dir / "settings.json")

    def test_saved_key_is_encrypted_on_disk(self) -> None:
        self._save_key("saved-os-key")
        raw = (self.data_dir / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn("saved-os-key", raw)
        self.assertTrue(str(json.loads(raw).get("opensubtitles_api_key") or "").strip())

    def test_saved_key_is_used_when_no_env(self) -> None:
        self._save_key("saved-os-key")
        settings = load_merged_settings(self.data_dir)
        self.assertEqual(settings.opensubtitles_api_key, "saved-os-key")
        self.assertEqual(opensubtitles_api_key(settings), "saved-os-key")

    def test_env_wins_over_saved_key(self) -> None:
        self._save_key("saved-os-key")
        os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"] = "env-os-key"
        settings = load_merged_settings(self.data_dir)
        self.assertEqual(settings.opensubtitles_api_key, "env-os-key")
        self.assertEqual(opensubtitles_api_key(settings), "env-os-key")

    def test_branded_env_wins_over_plain_env(self) -> None:
        os.environ["OPENSUBTITLES_API_KEY"] = "plain-os-key"
        os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"] = "branded-os-key"
        settings = load_merged_settings(self.data_dir)
        self.assertEqual(settings.opensubtitles_api_key, "branded-os-key")

    def test_service_credential_stored_follows_the_key(self) -> None:
        settings = Settings()
        self.assertFalse(service_credential_stored(settings, "opensubtitles"))
        settings.opensubtitles_api_key = "k"
        self.assertTrue(service_credential_stored(settings, "opensubtitles"))

    def test_empty_key_fails_without_a_call(self) -> None:
        with patch(_SEARCH) as search:
            result = check_opensubtitles("")
        self.assertFalse(result["ok"])
        search.assert_not_called()

    def test_search_error_is_reported(self) -> None:
        with patch(_SEARCH, side_effect=RuntimeError("HTTP 401")):
            result = check_opensubtitles("bad-key")
        self.assertFalse(result["ok"])
        self.assertIn("401", result["message"])


class OpenSubtitlesConnectionApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _without_os_env(), clear=True)
        self._env.start()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-opensubtitles-session-secret"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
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
        self._env.stop()
        self._tmpdir.cleanup()

    def _login_as(self, plex_id: int, title: str) -> None:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title}@example.com"},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_saving_masks_the_key_and_reports_file_source(self) -> None:
        saved = self.client.put("/api/settings", json={"opensubtitles_api_key": "saved-os-key"})
        self.assertEqual(saved.status_code, 200, saved.text)
        raw = (Path(self._tmpdir.name) / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn("saved-os-key", raw)
        body = self.client.get("/api/settings").json()
        self.assertTrue(body["opensubtitles_api_key_set"])
        self.assertEqual(body["opensubtitles_api_key"], "")
        self.assertEqual(body["opensubtitles_api_key_source"], "file")
        revealed = self.client.post(
            "/api/settings/secrets/reveal", json={"field": "opensubtitles_api_key"}
        )
        self.assertEqual(revealed.status_code, 200, revealed.text)
        self.assertEqual(
            revealed.json().get("value") or revealed.json().get("secret"), "saved-os-key"
        )

    def test_account_password_is_encrypted_masked_and_never_revealed(self) -> None:
        saved = self.client.put(
            "/api/settings",
            json={"opensubtitles_username": "will", "opensubtitles_password": "os-password"},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        raw = (Path(self._tmpdir.name) / "settings.json").read_text(encoding="utf-8")
        self.assertNotIn("os-password", raw)
        self.assertIn('"opensubtitles_username": "will"', raw)
        body = self.client.get("/api/settings").json()
        self.assertEqual(body["opensubtitles_username"], "will")
        self.assertTrue(body["opensubtitles_password_set"])
        self.assertEqual(body["opensubtitles_password"], "")
        revealed = self.client.post(
            "/api/settings/secrets/reveal", json={"field": "opensubtitles_password"}
        )
        self.assertGreaterEqual(revealed.status_code, 400, revealed.text)
        self.assertNotIn("os-password", revealed.text)

    def test_blank_password_on_save_keeps_the_stored_one(self) -> None:
        self.client.put(
            "/api/settings",
            json={"opensubtitles_username": "will", "opensubtitles_password": "os-password"},
        )
        again = self.client.put(
            "/api/settings",
            json={"opensubtitles_username": "will", "opensubtitles_password": ""},
        )
        self.assertEqual(again.status_code, 200, again.text)
        stored = load_merged_settings(Path(self._tmpdir.name))
        self.assertEqual(stored.opensubtitles_password, "os-password")

    def test_owner_test_with_blank_password_uses_the_stored_one(self) -> None:
        self.client.put(
            "/api/settings",
            json={
                "opensubtitles_api_key": "k",
                "opensubtitles_username": "will",
                "opensubtitles_password": "os-password",
            },
        )
        import projectionist.web.app as app_mod

        resolved = app_mod._resolve_test_payload(
            app_mod.TestPayload(opensubtitles_username="", opensubtitles_password="")
        )
        self.assertEqual(resolved["opensubtitles_username"], "will")
        self.assertEqual(resolved["opensubtitles_password"], "os-password")

    def test_env_key_reports_env_source(self) -> None:
        os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"] = "env-os-key"
        body = self.client.get("/api/settings").json()
        self.assertTrue(body["opensubtitles_api_key_set"])
        self.assertEqual(body["opensubtitles_api_key_source"], "env")

    def test_owner_test_saves_and_certifies(self) -> None:
        with patch(_SEARCH, return_value=[]) as search:
            ok = self.client.post(
                "/api/setup/test/opensubtitles", json={"opensubtitles_api_key": "good-os-key"}
            )
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(
            ok.json(),
            {
                "ok": True,
                "message": "OpenSubtitles connected (API key only, anonymous download allowance).",
            },
        )
        search.assert_called_once()
        self.assertTrue(self.client.get("/api/settings").json()["opensubtitles_api_key_set"])
        certs = self.client.get("/api/setup/certifications").json()
        self.assertTrue(certs["services"]["opensubtitles"]["certified"])

        with patch(_SEARCH, return_value=[]):
            blank = self.client.post(
                "/api/setup/test/opensubtitles", json={"opensubtitles_api_key": ""}
            )
        self.assertTrue(blank.json()["ok"], blank.text)

    def test_member_cannot_test_the_key(self) -> None:
        enabled = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(enabled.status_code, 200, enabled.text)
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        with patch(_SEARCH, return_value=[]) as search:
            denied = self.client.post(
                "/api/setup/test/opensubtitles", json={"opensubtitles_api_key": "member-key"}
            )
        self.assertEqual(denied.status_code, 403, denied.text)
        search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
