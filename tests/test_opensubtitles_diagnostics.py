"""OpenSubtitles sign-in errors say what OpenSubtitles said; the owner diagnostics never echo secrets."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.library import subtitle_cache
from projectionist.library.subtitle_cache import (
    OpenSubtitlesAuthError,
    OpenSubtitlesClient,
    opensubtitles_error_message,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.web.setup import opensubtitles_diagnostics
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token

KEY = "os-api-key-secret"
PASSWORD = "hunter2-secret"
TOKEN = "jwt-token-secret"
EMAIL_REPLY = json.dumps(
    {
        "message": "Error, invalid username/password   - remember to use your username "
        "and not your email to authenticate",
        "status": 400,
    }
)
_HTTP = "projectionist.connectors.http.request_json"
_OS_ENV = (
    "PROJECTIONIST_OPENSUBTITLES_API_KEY",
    "OPENSUBTITLES_API_KEY",
    "PROJECTIONIST_OPENSUBTITLES_USERNAME",
    "PROJECTIONIST_OPENSUBTITLES_PASSWORD",
)


class FakeOpenSubtitles:
    """Answers /subtitles, /login and /infos/user like api.opensubtitles.com."""

    def __init__(
        self,
        *,
        search_error: Optional[str] = None,
        login_error: Optional[str] = None,
        vip: bool = True,
    ) -> None:
        self.search_error = search_error
        self.login_error = login_error
        self.vip = vip
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, url: str, *, headers=None, timeout=None, method="GET", body=None) -> Any:
        self.calls.append({"url": url, "headers": dict(headers or {}), "body": body})
        if "/subtitles" in url:
            if self.search_error:
                raise RuntimeError(f"HTTP {self.search_error} from {url}: " + json.dumps({"message": "You cannot consume this service"}))
            return {"data": []}
        if url.endswith("/login"):
            if self.login_error:
                raise RuntimeError(f"HTTP {self.login_error} from {url}: {EMAIL_REPLY}")
            return {
                "token": TOKEN,
                "base_url": "vip-api.opensubtitles.com",
                "user": {"vip": self.vip, "allowed_downloads": 1000},
            }
        if url.endswith("/infos/user"):
            return {"data": {"allowed_downloads": 1000, "remaining_downloads": 987, "vip": self.vip}}
        raise AssertionError(f"unexpected call {url}")


class SignInMessageTests(unittest.TestCase):
    def setUp(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()

    def tearDown(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()

    def test_opensubtitles_message_is_one_clean_line(self) -> None:
        error = RuntimeError(
            'HTTP 400 from https://api.opensubtitles.com/api/v1/login: {"message": "bad\\nthing\\u001b[31m  here"}'
        )
        self.assertEqual(opensubtitles_error_message(error), "bad thing [31m here")
        self.assertEqual(opensubtitles_error_message(RuntimeError("HTTP 400")), "")
        self.assertEqual(
            opensubtitles_error_message(RuntimeError('HTTP 400 from u: {"errors": ["first"]}')),
            "first",
        )

    def test_an_email_username_gets_the_username_hint(self) -> None:
        api = FakeOpenSubtitles(login_error="400")
        client = OpenSubtitlesClient(KEY, username="will@example.com", password=PASSWORD, request_json=api)
        with self.assertRaises(OpenSubtitlesAuthError) as caught:
            client._session(force=True)
        self.assertIn("username, not your email address", str(caught.exception))

    def test_a_refused_username_shows_what_opensubtitles_said(self) -> None:
        api = FakeOpenSubtitles(login_error="401")
        client = OpenSubtitlesClient(KEY, username="will", password=PASSWORD, request_json=api)
        with self.assertRaises(OpenSubtitlesAuthError) as caught:
            client._session(force=True)
        message = str(caught.exception)
        self.assertTrue(message.startswith("OpenSubtitles refused the sign-in: Error, invalid username/password"))
        self.assertNotIn(PASSWORD, message)
        self.assertNotIn(KEY, message)


class DiagnosticsTests(unittest.TestCase):
    def setUp(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()

    def tearDown(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()

    def _run(self, api: FakeOpenSubtitles, **kwargs: Any) -> Dict[str, Any]:
        args: Dict[str, Any] = {
            "api_key": KEY,
            "key_source": "file",
            "username": "will",
            "username_source": "file",
            "password": PASSWORD,
            "password_source": "file",
        }
        args.update(kwargs)
        with patch(_HTTP, api):
            result = opensubtitles_diagnostics(**args)
        blob = json.dumps(result)
        for secret in (KEY, PASSWORD, TOKEN):
            self.assertNotIn(secret, blob)
        return result

    def test_every_step_passes_and_reports_the_allowance(self) -> None:
        result = self._run(FakeOpenSubtitles())
        self.assertTrue(result["ok"])
        self.assertEqual(
            [row["step"] for row in result["steps"]],
            ["API key", "Key check", "Username", "Password", "Sign-in", "Allowance"],
        )
        self.assertTrue(all(row["status"] == "ok" for row in result["steps"]))
        self.assertIn("VIP: yes", result["steps"][4]["detail"])
        self.assertIn("vip-api.opensubtitles.com", result["steps"][4]["detail"])
        self.assertEqual(result["steps"][5]["detail"], "987 of 1000 downloads left today.")

    def test_a_free_account_says_a_key_package_needs_no_sign_in(self) -> None:
        result = self._run(FakeOpenSubtitles(vip=False))
        self.assertTrue(result["ok"])
        last = result["steps"][-1]
        self.assertEqual((last["step"], last["status"]), ("Sign-in or key?", "warn"))
        self.assertIn("clear the username and password", last["detail"])

    def test_an_email_warns_and_the_refusal_says_why(self) -> None:
        result = self._run(FakeOpenSubtitles(login_error="400"), username="will@example.com")
        self.assertFalse(result["ok"])
        statuses = {row["step"]: row["status"] for row in result["steps"]}
        self.assertEqual(statuses["Username"], "warn")
        self.assertEqual(statuses["Sign-in"], "fail")
        self.assertIn("not your email", result["steps"][-1]["detail"])

    def test_a_refused_key_stops_before_the_account(self) -> None:
        api = FakeOpenSubtitles(search_error="403")
        result = self._run(api)
        self.assertFalse(result["ok"])
        self.assertEqual(result["steps"][-1]["step"], "Key check")
        self.assertIn("HTTP 403", result["steps"][-1]["detail"])
        self.assertIn("You cannot consume this service", result["steps"][-1]["detail"])
        self.assertFalse(any(call["url"].endswith("/login") for call in api.calls))

    def test_key_only_skips_the_account(self) -> None:
        result = self._run(FakeOpenSubtitles(), username="", password="")
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps"][-1]["status"], "skip")

    def test_an_environment_key_says_the_saved_key_is_ignored(self) -> None:
        result = self._run(FakeOpenSubtitles(), key_source="env", saved_key_shadowed=True)
        self.assertIn("host environment", result["steps"][0]["detail"])
        self.assertIn("not used while the environment key is set", result["steps"][0]["detail"])

    def test_no_key_fails_without_a_call(self) -> None:
        api = FakeOpenSubtitles()
        result = self._run(api, api_key="", key_source="")
        self.assertFalse(result["ok"])
        self.assertEqual(api.calls, [])


class DiagnosticsRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()
        self._tmpdir = tempfile.TemporaryDirectory()
        env = {key: value for key, value in os.environ.items() if key not in _OS_ENV}
        self._env = patch.dict(os.environ, env, clear=True)
        self._env.start()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-os-diagnostics-session-secret"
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
        subtitle_cache._OS_SESSIONS.clear()

    def test_owner_diagnostics_use_the_saved_account_and_save_nothing(self) -> None:
        self.client.put(
            "/api/settings",
            json={
                "opensubtitles_api_key": KEY,
                "opensubtitles_username": "will",
                "opensubtitles_password": PASSWORD,
            },
        )
        settings_path = os.path.join(self._tmpdir.name, "settings.json")
        before = open(settings_path, encoding="utf-8").read()
        api = FakeOpenSubtitles()
        with patch(_HTTP, api):
            resp = self.client.post("/api/setup/opensubtitles/diagnostics", json={})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"], body)
        self.assertIn("saved in Connections", body["steps"][0]["detail"])
        self.assertIn("(saved)", body["steps"][2]["detail"])
        for secret in (KEY, PASSWORD, TOKEN):
            self.assertNotIn(secret, resp.text)
        login = next(call for call in api.calls if call["url"].endswith("/login"))
        self.assertEqual(login["body"], {"username": "will", "password": PASSWORD})
        self.assertEqual(open(settings_path, encoding="utf-8").read(), before)

    def test_typed_values_are_tested_before_saving(self) -> None:
        api = FakeOpenSubtitles()
        with patch(_HTTP, api):
            resp = self.client.post(
                "/api/setup/opensubtitles/diagnostics",
                json={
                    "opensubtitles_api_key": "typed-key",
                    "opensubtitles_username": "typed-user",
                    "opensubtitles_password": "typed-pass",
                },
            )
        body = resp.json()
        self.assertTrue(body["ok"], body)
        self.assertIn("typed above", body["steps"][0]["detail"])
        self.assertIn("typed-user (typed above)", body["steps"][2]["detail"])
        self.assertEqual(api.calls[0]["headers"]["Api-Key"], "typed-key")

    def _login_as(self, plex_id: int, title: str) -> None:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title}@example.com"},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_a_member_cannot_run_diagnostics(self) -> None:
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
        api = FakeOpenSubtitles()
        with patch(_HTTP, api):
            resp = self.client.post("/api/setup/opensubtitles/diagnostics", json={})
        self.assertEqual(resp.status_code, 403, resp.text)
        self.assertEqual(api.calls, [])


if __name__ == "__main__":
    unittest.main()
