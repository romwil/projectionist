"""Native sign-in sheet: one-time PKCE code, credential never in a URL."""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from projectionist.devices.native_sheet import reset_native_sheet_codes
from projectionist.devices.pairing import CREDENTIAL_PREFIX
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim

CLIENT = {"kind": "mac", "label": "Desk"}
ORIGIN = {"Origin": "http://testserver"}


def _pkce(verifier: str = "a" * 43) -> tuple[str, str]:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class NativeSheetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-native-sheet-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        clear_session_secret_cache()
        clear_rate_limits()
        reset_native_sheet_codes()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        self._write_settings()
        self._seed_owner()

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        reset_native_sheet_codes()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _write_settings(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {
                        "multi_user_enabled": True,
                        "invite_only": True,
                        "open_auto_provision": True,
                        "access_requests_enabled": True,
                    },
                    "auth": {
                        "mode": "local",
                        "plex_login_enabled": False,
                        "local_login_enabled": True,
                        "oidc_enabled": False,
                    },
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )

    def _seed_owner(self) -> None:
        from projectionist.web.auth import _hash_password
        from projectionist.web.jobs import get_job_manager

        get_job_manager().db.create_local_user(
            user_id="local-owner",
            display_name="Owner",
            password_hash=_hash_password("correct-horse"),
            role="owner",
        )

    def _cookie_login(self) -> None:
        from tests.totp_login import finish_sign_in_code

        payload = {"username": "Owner", "password": "correct-horse"}
        resp = self.client.post("/api/auth/local/login", json=payload, headers=ORIGIN)
        resp = finish_sign_in_code(
            self.client, resp, "Owner", "correct-horse", payload=payload
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn(SESSION_COOKIE_NAME, resp.cookies)

    def test_sheet_finish_returns_a_code_and_never_the_credential(self) -> None:
        verifier, challenge = _pkce()
        self._cookie_login()
        finish = self.client.post(
            "/api/auth/native/sheet/finish",
            json={
                "kind": "mac",
                "label": "Desk",
                "code_challenge": challenge,
                "state": "s1",
            },
            headers=ORIGIN,
        )
        self.assertEqual(finish.status_code, 200, finish.text)
        body = finish.json()
        self.assertNotIn("credential", body)
        redirect = str(body.get("redirect") or "")
        parsed = urlparse(redirect)
        self.assertEqual(parsed.scheme, "projectionist")
        query = parse_qs(parsed.query)
        code = query["code"][0]
        self.assertEqual(query["state"][0], "s1")
        self.assertNotIn(CREDENTIAL_PREFIX, redirect)

        exchange = TestClient(self.client.app).post(
            "/api/auth/native/exchange",
            json={"code": code, "code_verifier": verifier, "client": CLIENT},
        )
        self.assertEqual(exchange.status_code, 200, exchange.text)
        issued = exchange.json()
        credential = str(issued.get("credential") or "")
        self.assertTrue(credential.startswith(CREDENTIAL_PREFIX), issued)
        self.assertIn("household_addresses", issued)
        self.assertNotIn(SESSION_COOKIE_NAME, exchange.cookies)

        again = TestClient(self.client.app).post(
            "/api/auth/native/exchange",
            json={"code": code, "code_verifier": verifier, "client": CLIENT},
        )
        self.assertEqual(again.status_code, 401, again.text)

        me = TestClient(self.client.app).get(
            "/api/auth/me", headers={"Authorization": f"Bearer {credential}"}
        )
        self.assertEqual(me.status_code, 200, me.text)

    def test_wrong_verifier_is_refused(self) -> None:
        _verifier, challenge = _pkce()
        self._cookie_login()
        finish = self.client.post(
            "/api/auth/native/sheet/finish",
            json={"kind": "mac", "label": "Desk", "code_challenge": challenge},
            headers=ORIGIN,
        )
        self.assertEqual(finish.status_code, 200, finish.text)
        code = parse_qs(urlparse(finish.json()["redirect"]).query)["code"][0]
        bad = TestClient(self.client.app).post(
            "/api/auth/native/exchange",
            json={"code": code, "code_verifier": "b" * 43, "client": CLIENT},
        )
        self.assertEqual(bad.status_code, 401, bad.text)

    def test_bearer_cannot_finish_the_sheet(self) -> None:
        payload = {"username": "Owner", "password": "correct-horse", "client": CLIENT}
        from tests.totp_login import finish_sign_in_code

        resp = self.client.post("/api/auth/local/login", json=payload)
        resp = finish_sign_in_code(
            self.client, resp, "Owner", "correct-horse", payload=payload
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        credential = resp.json()["credential"]
        _verifier, challenge = _pkce()
        refused = TestClient(self.client.app).post(
            "/api/auth/native/sheet/finish",
            json={"kind": "mac", "label": "Desk", "code_challenge": challenge},
            headers={"Authorization": f"Bearer {credential}", **ORIGIN},
        )
        self.assertEqual(refused.status_code, 403, refused.text)
