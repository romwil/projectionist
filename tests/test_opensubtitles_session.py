"""OpenSubtitles account sign-in: one cached session, renewal, VIP base URL, key-only fallback."""

from __future__ import annotations

import logging
import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from projectionist.library import subtitle_cache
from projectionist.library.subtitle_cache import (
    OpenSubtitlesAuthError,
    OpenSubtitlesClient,
    opensubtitles_client,
)
from projectionist.web.setup import test_opensubtitles as check_opensubtitles

PASSWORD = "hunter2-secret"
TOKEN = "jwt-token-1"


class FakeApi:
    """Records calls; answers /login, /subtitles and /download."""

    def __init__(
        self,
        *,
        login: Optional[Dict[str, Any]] = None,
        login_error: Optional[str] = None,
        fail_401: int = 0,
    ) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.login_reply = login or {
            "token": TOKEN,
            "base_url": "vip-api.opensubtitles.com",
            "user": {"vip": True, "allowed_downloads": 1000},
        }
        self.login_error = login_error
        self.fail_401 = fail_401
        self.tokens = iter([TOKEN, "jwt-token-2", "jwt-token-3"])

    def __call__(self, url: str, *, headers=None, timeout=None, method="GET", body=None) -> Any:
        self.calls.append({"url": url, "headers": dict(headers or {}), "method": method, "body": body})
        if url.endswith("/login"):
            if self.login_error:
                raise RuntimeError(f"{self.login_error} from {url}: nope")
            reply = dict(self.login_reply)
            reply["token"] = next(self.tokens)
            return reply
        if self.fail_401 > 0:
            self.fail_401 -= 1
            raise RuntimeError(f"HTTP 401 from {url}: expired")
        if "/download" in url:
            return {"link": "https://dl.example/file.srt", "remaining": 999, "reset_time_utc": ""}
        return {"data": [{"id": "1"}]}

    def logins(self) -> int:
        return sum(1 for call in self.calls if call["url"].endswith("/login"))

    def api_calls(self) -> List[Dict[str, Any]]:
        return [call for call in self.calls if not call["url"].endswith("/login")]


def _bytes(*_args: Any, **_kwargs: Any) -> bytes:
    return b"1\n00:00:01,000 --> 00:00:02,000\nHi\n"


class OpenSubtitlesSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()
        subtitle_cache._os_fallback_warned_at = 0.0
        self.clock = [1_000_000.0]
        self._clock = patch.object(subtitle_cache, "_now", lambda: self.clock[0])
        self._clock.start()

    def tearDown(self) -> None:
        self._clock.stop()
        subtitle_cache._OS_SESSIONS.clear()

    def _client(self, api: FakeApi, *, username: str = "will", password: str = PASSWORD) -> OpenSubtitlesClient:
        return OpenSubtitlesClient(
            "api-key", username=username, password=password, request_json=api, request_bytes=_bytes
        )

    def test_key_only_never_signs_in(self) -> None:
        api = FakeApi()
        client = self._client(api, username="", password="")
        client.search({"imdb_id": 1})
        client.download(5)
        self.assertEqual(api.logins(), 0)
        for call in api.api_calls():
            self.assertTrue(call["url"].startswith("https://api.opensubtitles.com/api/v1/"))
            self.assertNotIn("Authorization", call["headers"])

    def test_account_signs_in_once_and_uses_token_and_base_url(self) -> None:
        api = FakeApi()
        client = self._client(api)
        client.search({"imdb_id": 1})
        client.download(5)
        self.assertEqual(api.logins(), 1)
        login = api.calls[0]
        self.assertEqual(login["body"], {"username": "will", "password": PASSWORD})
        self.assertEqual(login["headers"]["Api-Key"], "api-key")
        for call in api.api_calls():
            self.assertTrue(call["url"].startswith("https://vip-api.opensubtitles.com/api/v1/"))
            self.assertEqual(call["headers"]["Authorization"], f"Bearer {TOKEN}")

    def test_two_clients_reuse_the_cached_session(self) -> None:
        api = FakeApi()
        self._client(api).search({"imdb_id": 1})
        self._client(api).download(5)
        self.assertEqual(api.logins(), 1)

    def test_session_renews_after_23_hours(self) -> None:
        api = FakeApi()
        self._client(api).search({"imdb_id": 1})
        self.clock[0] += 23 * 3600 - 5
        self._client(api).search({"imdb_id": 1})
        self.assertEqual(api.logins(), 1)
        self.clock[0] += 10
        self._client(api).search({"imdb_id": 1})
        self.assertEqual(api.logins(), 2)
        self.assertEqual(api.api_calls()[-1]["headers"]["Authorization"], "Bearer jwt-token-2")

    def test_401_signs_in_again_and_retries_once(self) -> None:
        api = FakeApi(fail_401=1)
        body, remaining, _reset = self._client(api).download(5)
        self.assertTrue(body)
        self.assertEqual(remaining, 999)
        self.assertEqual(api.logins(), 2)
        self.assertEqual(api.api_calls()[-1]["headers"]["Authorization"], "Bearer jwt-token-2")

    def test_second_401_raises_auth_error(self) -> None:
        api = FakeApi(fail_401=2)
        with self.assertRaises(OpenSubtitlesAuthError):
            self._client(api).download(5)
        self.assertEqual(api.logins(), 2)
        self.assertEqual(subtitle_cache._OS_SESSIONS, {})

    def test_401_without_account_is_a_plain_error(self) -> None:
        api = FakeApi(fail_401=1)
        with self.assertRaises(RuntimeError) as caught:
            self._client(api, username="", password="").search({"imdb_id": 1})
        self.assertNotIsInstance(caught.exception, OpenSubtitlesAuthError)
        self.assertEqual(api.logins(), 0)

    def test_failed_sign_in_falls_back_to_key_only_and_logs_without_password(self) -> None:
        api = FakeApi(login_error="HTTP 401")
        with self.assertLogs(subtitle_cache.logger, level=logging.WARNING) as logs:
            rows = self._client(api).search({"imdb_id": 1})
            self._client(api).search({"imdb_id": 1})
        self.assertEqual(rows, [{"id": "1"}])
        self.assertEqual(len(logs.records), 1)
        joined = "\n".join(logs.output)
        self.assertNotIn(PASSWORD, joined)
        self.assertIn("anonymous allowance", joined)
        last = api.api_calls()[-1]
        self.assertNotIn("Authorization", last["headers"])
        self.assertTrue(last["url"].startswith("https://api.opensubtitles.com/"))

    def test_wrong_password_message_has_no_secret(self) -> None:
        api = FakeApi(login_error="HTTP 401")
        with self.assertRaises(OpenSubtitlesAuthError) as caught:
            self._client(api)._session(force=True)
        self.assertEqual(str(caught.exception), "OpenSubtitles rejected the username or password.")
        self.assertNotIn(PASSWORD, repr(self._client(api)))

    def test_missing_base_url_defaults_to_the_public_host(self) -> None:
        api = FakeApi(login={"token": "t", "user": {}})
        self._client(api).search({"imdb_id": 1})
        self.assertTrue(api.api_calls()[0]["url"].startswith("https://api.opensubtitles.com/api/v1/"))

    def test_factory_reads_key_and_account_from_settings(self) -> None:
        class S:
            opensubtitles_api_key = "saved-key"
            opensubtitles_username = "saved-user"
            opensubtitles_password = "saved-pass"

        env = {"PROJECTIONIST_OPENSUBTITLES_USERNAME": "", "PROJECTIONIST_OPENSUBTITLES_PASSWORD": "",
               "PROJECTIONIST_OPENSUBTITLES_API_KEY": "", "OPENSUBTITLES_API_KEY": ""}
        with patch.dict("os.environ", env):
            client = opensubtitles_client(S())
        self.assertEqual(client.api_key, "saved-key")
        self.assertEqual(client.username, "saved-user")
        with patch.dict("os.environ", {**env, "PROJECTIONIST_OPENSUBTITLES_USERNAME": "env-user"}):
            self.assertEqual(opensubtitles_client(S()).username, "env-user")


class OpenSubtitlesConnectionTestMessages(unittest.TestCase):
    def setUp(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()

    def tearDown(self) -> None:
        subtitle_cache._OS_SESSIONS.clear()

    def _run(self, api: FakeApi, **kwargs: Any) -> Dict[str, Any]:
        real = OpenSubtitlesClient

        def build(*args: Any, **kw: Any) -> OpenSubtitlesClient:
            kw.setdefault("request_json", api)
            return real(*args, **kw)

        with patch.object(subtitle_cache, "OpenSubtitlesClient", side_effect=build):
            return check_opensubtitles("api-key", **kwargs)

    def test_vip_message_comes_from_the_sign_in_reply(self) -> None:
        result = self._run(FakeApi(), username="will", password=PASSWORD)
        self.assertEqual(result, {"ok": True, "message": "Signed in as will — VIP, 1000 downloads a day."})

    def test_regular_account_message(self) -> None:
        api = FakeApi(login={"token": "t", "base_url": "api.opensubtitles.com",
                             "user": {"vip": False, "allowed_downloads": 20}})
        result = self._run(api, username="will", password=PASSWORD)
        self.assertEqual(result["message"], "Signed in as will — 20 downloads a day.")

    def test_test_forces_a_fresh_sign_in(self) -> None:
        api = FakeApi()
        self._run(api, username="will", password=PASSWORD)
        self._run(api, username="will", password=PASSWORD)
        self.assertEqual(api.logins(), 2)

    def test_wrong_password_is_reported(self) -> None:
        result = self._run(FakeApi(login_error="HTTP 401"), username="will", password=PASSWORD)
        self.assertEqual(result, {"ok": False, "message": "OpenSubtitles rejected the username or password."})

    def test_key_only_message(self) -> None:
        api = FakeApi()
        result = self._run(api)
        self.assertTrue(result["ok"])
        self.assertIn("API key only", result["message"])
        self.assertEqual(api.logins(), 0)


if __name__ == "__main__":
    unittest.main()
