"""Tests for 11h browser code sign-in and /link approval."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.devices.pairing import CODE_ALPHABET, hash_secret, normalize_code
from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
)


class DeviceCodeSignInTests(unittest.TestCase):
    """End-to-end HTTP and security coverage for browser code sign-in."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._prev_env = {
            k: os.environ.get(k)
            for k in (
                "DATA_DIR",
                "PROJECTIONIST_SKIP_DOTENV",
                "LLM_PROVIDER",
                "PROJECTIONIST_SESSION_SECRET",
                "PROJECTIONIST_SETUP_STATE",
            )
        }
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-device-code-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()

        Path(self._tmpdir.name, "settings.json").write_text(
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

        import projectionist.web.app as web_app
        import projectionist.web.jobs as jobs

        jobs._manager = None
        importlib.reload(web_app)
        self.web_app = web_app
        self.client = TestClient(web_app.app)
        self.db = web_app._db()

        self.owner = self.db.create_local_user(
            user_id="owner-code",
            display_name="owner-code",
            password_hash=_hash_password("correct-horse"),
            role="owner",
            email="owner-code@example.test",
        )
        self.member = self.db.create_local_user(
            user_id="member-code",
            display_name="member-code",
            password_hash=_hash_password("correct-horse"),
            role="member",
            email="member-code@example.test",
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key, prev in self._prev_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        self._tmpdir.cleanup()

    def _login_as(self, username: str) -> str:
        from tests.totp_login import finish_sign_in_code

        clear_rate_limits()
        client = TestClient(self.web_app.app)
        resp = client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse"},
        )
        resp = finish_sign_in_code(client, resp, username, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)
        cookie = client.cookies.get(SESSION_COOKIE_NAME)
        self.assertTrue(cookie)
        return str(cookie)

    def test_features_advertises_device_code_capability(self) -> None:
        resp = self.client.get("/api/features")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["capabilities"]["device_code"], 1)

    def test_happy_path_issue_poll_approve_claim_sets_session_cookie(self) -> None:
        waiting = TestClient(self.web_app.app)
        issued = waiting.post("/api/auth/device-code")
        self.assertEqual(issued.status_code, 200, issued.text)
        self.assertIn("no-store", issued.headers.get("cache-control", ""))
        body = issued.json()
        self.assertEqual(body["status"], "pending")
        code = body["code"]
        poll_token = body["poll_token"]
        self.assertRegex(code, r"^[A-Z2-9]{3}-[A-Z2-9]{3}$")
        self.assertTrue(all(ch in CODE_ALPHABET for ch in normalize_code(code)))
        self.assertGreaterEqual(len(poll_token), 24)
        self.assertEqual(body["qr_url"], f"/link?code={code}")
        self.assertEqual(body["expires_in_seconds"], 300)

        # Still pending before approval
        poll_pending = waiting.get(f"/api/auth/device-code/{poll_token}")
        self.assertEqual(poll_pending.status_code, 200)
        self.assertEqual(poll_pending.json()["status"], "pending")
        self.assertIsNone(waiting.cookies.get(SESSION_COOKIE_NAME))

        # Signed-in member approves using lowercase dashless code
        member_cookie = self._login_as("member-code")
        approver = TestClient(self.web_app.app)
        approver.cookies.set(SESSION_COOKIE_NAME, member_cookie)
        approved = approver.post(
            "/api/auth/device-code/approve",
            json={"code": code.replace("-", "").lower()},
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        self.assertEqual(approved.json()["status"], "approved")

        # Waiting browser polls and receives a real session cookie once
        poll_done = waiting.get(f"/api/auth/device-code/{poll_token}")
        self.assertEqual(poll_done.status_code, 200, poll_done.text)
        self.assertIn("no-store", poll_done.headers.get("cache-control", ""))
        done_body = poll_done.json()
        self.assertEqual(done_body["status"], "approved")
        self.assertTrue(done_body["authenticated"])
        self.assertEqual(done_body["user"]["id"], self.member["id"])
        self.assertTrue(waiting.cookies.get(SESSION_COOKIE_NAME))
        set_cookie = poll_done.headers.get("set-cookie", "")
        self.assertIn("HttpOnly", set_cookie)

        # The established session works on authenticated routes
        me = waiting.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["user"]["id"], self.member["id"])

        # Replay poll on the same token must fail with 410 and never set a cookie
        replay = TestClient(self.web_app.app).get(f"/api/auth/device-code/{poll_token}")
        self.assertEqual(replay.status_code, 410)
        self.assertEqual(replay.json()["status"], "expired")
        self.assertNotIn("set-cookie", {k.lower() for k in replay.headers})

    def test_unauthenticated_approve_rejected_401(self) -> None:
        issued = self.client.post("/api/auth/device-code").json()
        resp = self.client.post(
            "/api/auth/device-code/approve",
            json={"code": issued["code"]},
        )
        self.assertEqual(resp.status_code, 401)

    def test_double_approve_rejected_409(self) -> None:
        issued = self.client.post("/api/auth/device-code").json()
        member_cookie = self._login_as("member-code")
        approver = TestClient(self.web_app.app)
        approver.cookies.set(SESSION_COOKIE_NAME, member_cookie)

        first = approver.post("/api/auth/device-code/approve", json={"code": issued["code"]})
        self.assertEqual(first.status_code, 200)
        second = approver.post("/api/auth/device-code/approve", json={"code": issued["code"]})
        self.assertEqual(second.status_code, 409)

    def test_expired_code_rejected_on_approve_and_poll(self) -> None:
        issued = self.client.post("/api/auth/device-code").json()
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE device_pair_pending SET expires_at = ? WHERE id = ?",
                (time.time() - 10, hash_secret(issued["poll_token"])),
            )
            conn.commit()

        member_cookie = self._login_as("member-code")
        approver = TestClient(self.web_app.app)
        approver.cookies.set(SESSION_COOKIE_NAME, member_cookie)
        approve_resp = approver.post(
            "/api/auth/device-code/approve",
            json={"code": issued["code"]},
        )
        self.assertEqual(approve_resp.status_code, 400)

        poll_resp = self.client.get(f"/api/auth/device-code/{issued['poll_token']}")
        self.assertEqual(poll_resp.status_code, 410)
        self.assertEqual(poll_resp.json()["status"], "expired")

    def test_poll_with_short_code_or_guess_returns_410_without_cookie(self) -> None:
        issued = self.client.post("/api/auth/device-code").json()
        # Guessing with the 6-char display code must not work as a poll token
        for guess in (
            issued["code"],
            issued["code"].replace("-", ""),
            "A" * 32,
        ):
            resp = self.client.get(f"/api/auth/device-code/{guess}")
            self.assertEqual(resp.status_code, 410)
            self.assertEqual(resp.json()["status"], "expired")
            self.assertNotIn("set-cookie", {k.lower() for k in resp.headers})

    def test_disabled_user_cannot_complete_poll_claim(self) -> None:
        issued = self.client.post("/api/auth/device-code").json()
        member_cookie = self._login_as("member-code")
        approver = TestClient(self.web_app.app)
        approver.cookies.set(SESSION_COOKIE_NAME, member_cookie)
        self.assertEqual(
            approver.post(
                "/api/auth/device-code/approve",
                json={"code": issued["code"]},
            ).status_code,
            200,
        )
        # Disable the member before the waiting browser polls
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE users SET disabled = 1 WHERE id = ?",
                (self.member["id"],),
            )
            conn.commit()

        poll_resp = self.client.get(f"/api/auth/device-code/{issued['poll_token']}")
        self.assertEqual(poll_resp.status_code, 410)
        self.assertNotIn("set-cookie", {k.lower() for k in poll_resp.headers})

    def test_tv_and_browser_codes_are_isolated(self) -> None:
        tv = self.client.post("/api/devices/pair/issue").json()
        browser = self.client.post("/api/auth/device-code").json()

        member_cookie = self._login_as("member-code")
        approver = TestClient(self.web_app.app)
        approver.cookies.set(SESSION_COOKIE_NAME, member_cookie)

        # TV code cannot be approved on browser endpoint
        self.assertEqual(
            approver.post("/api/auth/device-code/approve", json={"code": tv["code"]}).status_code,
            400,
        )
        # Browser code cannot be claimed on TV endpoint
        self.assertEqual(
            approver.post("/api/devices/pair/claim", json={"code": browser["code"]}).status_code,
            400,
        )
        # TV pending id cannot be polled on browser endpoint
        self.assertEqual(
            self.client.get(f"/api/auth/device-code/{tv['pending_id']}").status_code,
            410,
        )

    def test_rate_limits_enforced_on_issue_and_approve(self) -> None:
        clear_rate_limits()
        statuses = [self.client.post("/api/auth/device-code").status_code for _ in range(21)]
        self.assertEqual(statuses[:20], [200] * 20)
        self.assertEqual(statuses[20], 429)

        clear_rate_limits()
        member_cookie = self._login_as("member-code")
        approver = TestClient(self.web_app.app)
        approver.cookies.set(SESSION_COOKIE_NAME, member_cookie)
        approve_statuses = [
            approver.post("/api/auth/device-code/approve", json={"code": "BAD-000"}).status_code
            for _ in range(21)
        ]
        self.assertEqual(approve_statuses[:20], [400] * 20)
        self.assertEqual(approve_statuses[20], 429)

    def test_spa_routes_serve_shell_on_cold_get(self) -> None:
        for route in ("/sign-in/code", "/link"):
            resp = self.client.get(route)
            self.assertEqual(resp.status_code, 200, route)
            self.assertIn("text/html", resp.headers.get("content-type", ""))
