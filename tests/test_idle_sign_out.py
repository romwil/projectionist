"""SEC-055: a browser nobody uses signs out by itself, and using it moves the end."""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    _secret,
    clear_session_secret_cache,
    create_session_token,
    parse_session_claims,
)

DAY = 86400


def _cookie(answer) -> str:
    return answer.cookies[SESSION_COOKIE_NAME].strip('"')


class IdleSignOutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._env = patch.dict(
            os.environ,
            {
                "DATA_DIR": self._tmpdir.name,
                "PROJECTIONIST_SKIP_DOTENV": "1",
                "LLM_PROVIDER": "ollama",
                "PROJECTIONIST_SESSION_SECRET": "test-idle-sign-out-secret",
            },
        )
        self._env.start()
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        (Path(self._tmpdir.name) / "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "local", "plex_login_enabled": False, "local_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        from projectionist.web.auth import _hash_password

        self.app = app_mod.app
        self.db = app_mod._db()
        for user_id, role in (("ada", "owner"), ("beau", "member")):
            self.db.create_local_user(
                user_id=user_id,
                display_name=user_id.title(),
                password_hash=_hash_password("correct-horse"),
                role=role,
            )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_rate_limits()
        self._env.stop()
        clear_session_secret_cache()
        self._tmpdir.cleanup()

    def _token(self, user_id: str, *, age: float, jti: str = "session-id") -> str:
        """A session last used ``age`` seconds ago, with its own end still ahead."""
        with patch("projectionist.web.session_tokens.time.time", return_value=time.time() - age):
            return create_session_token(user_id, ttl_seconds=90 * DAY, jti=jti)

    def _get(self, token: str, path: str = "/api/auth/me"):
        client = TestClient(self.app)
        client.cookies.set(SESSION_COOKIE_NAME, token)
        return client.get(path)

    def test_an_owner_has_seven_days_and_a_member_thirty(self) -> None:
        for user_id, days in (("ada", 7), ("beau", 30)):
            used = self._get(self._token(user_id, age=days * DAY - 60))
            self.assertEqual(used.status_code, 200, user_id)
            unused = self._get(self._token(user_id, age=days * DAY + 60))
            self.assertEqual(unused.status_code, 401, user_id)
            self.assertIsNone(unused.cookies.get(SESSION_COOKIE_NAME))

    def test_a_member_made_owner_gets_the_shorter_limit(self) -> None:
        token = self._token("beau", age=10 * DAY)
        self.assertEqual(self._get(token).status_code, 200)
        self.db.update_user_role("beau", "owner")
        self.assertEqual(self._get(token).status_code, 401)

    def test_using_it_moves_the_end_and_keeps_the_same_session(self) -> None:
        for user_id, days in (("ada", 7), ("beau", 30)):
            answer = self._get(self._token(user_id, age=6 * DAY))
            header = answer.headers["set-cookie"].lower()
            self.assertIn("httponly", header)
            self.assertIn("samesite=lax", header)
            self.assertIn(f"max-age={days * DAY}", header)
            claims = parse_session_claims(_cookie(answer))
            assert claims is not None
            self.assertEqual(claims["jti"], "session-id")
            self.assertAlmostEqual(claims["exp"], time.time() + days * DAY, delta=30)

    def test_a_session_just_used_is_left_alone(self) -> None:
        self.assertNotIn("set-cookie", self._get(self._token("ada", age=600)).headers)

    def test_a_session_from_before_the_upgrade_keeps_working(self) -> None:
        token = self._token("ada", age=0)
        payload = json.loads(base64.urlsafe_b64decode(token.rsplit(".", 1)[0]))
        del payload["iat"]
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        signature = hmac.new(_secret(), body.encode(), hashlib.sha256).hexdigest()
        answer = self._get(f"{body}.{signature}")
        self.assertEqual(answer.status_code, 200)
        self.assertIsNotNone(parse_session_claims(_cookie(answer))["iat"])

    def test_signing_out_ends_every_renewed_copy(self) -> None:
        old = self._token("beau", age=2 * DAY)
        renewed = _cookie(self._get(old))
        client = TestClient(self.app)
        client.cookies.set(SESSION_COOKIE_NAME, old)
        gone = client.post("/api/auth/logout")
        cookies = [v for k, v in gone.headers.multi_items() if k == "set-cookie"]
        self.assertEqual(len(cookies), 1)
        self.assertIn("max-age=0", cookies[0].lower())
        for token in (old, renewed):
            self.assertEqual(self._get(token).status_code, 401)
        with self.db.connect() as conn:
            ends = conn.execute("SELECT expires_at FROM session_revocations").fetchone()[0]
        self.assertGreaterEqual(ends, parse_session_claims(renewed)["exp"] - 5)

    def test_signing_out_everywhere_is_not_undone_by_the_old_cookie(self) -> None:
        token = self._token("beau", age=2 * DAY)
        self.db.bump_session_epoch("beau")
        answer = self._get(token)
        self.assertEqual(answer.status_code, 401)
        self.assertNotIn("set-cookie", answer.headers)

    def test_only_a_json_answer_that_is_not_shared_carries_a_sign_in(self) -> None:
        from projectionist.web.auth import _RENEWAL_SCOPE_KEY, _renewed_cookie_header

        scope = {
            "type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b"",
            "client": ("127.0.0.1", 1), "server": ("test", 80), "scheme": "http",
            _RENEWAL_SCOPE_KEY: {"uid": "ada", "jti": "x", "sv": 0, "ttl": 60},
        }

        def carries(status: int, *headers: tuple[bytes, bytes]) -> bool:
            return _renewed_cookie_header(scope, {"status": status, "headers": headers}) is not None

        plain = (b"content-type", b"application/json")
        self.assertTrue(carries(200, plain))
        self.assertFalse(carries(200, (b"content-type", b"image/jpeg")))
        self.assertFalse(carries(200, plain, (b"cache-control", b"public, max-age=60")))
        self.assertFalse(carries(401, plain))
        self.assertFalse(carries(200))

    def test_a_shared_session_socket_refuses_what_a_page_refuses(self) -> None:
        from types import SimpleNamespace

        from projectionist.web.shared_session_routes import _user_from_websocket

        def member(token: str):
            return _user_from_websocket(
                SimpleNamespace(cookies={SESSION_COOKIE_NAME: token}, headers={})
            )

        token = self._token("beau", age=60)
        self.assertEqual(member(token).id, "beau")
        self.assertIsNone(member(self._token("beau", age=31 * DAY)))
        self.db.bump_session_epoch("beau")
        self.assertIsNone(member(token))


if __name__ == "__main__":
    unittest.main()
