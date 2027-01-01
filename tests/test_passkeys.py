"""SEC-031 / SEC-042: passkey ceremony, origin, replay, and counter."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.identity.passkeys import reset_passkey_challenges
from projectionist.web.addresses import remember_home, reset_observed_home
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.passkey_soft import SoftAuthenticator
from tests.plex_sign_in import sign_in_plex_token
from unittest.mock import patch

ORIGIN = "http://projectionist.test"
RP_ID = "projectionist.test"


class PasskeyCeremonyTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-passkey-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        clear_session_secret_cache()
        clear_rate_limits()
        reset_passkey_challenges()
        reset_observed_home()
        remember_home(ORIGIN)
        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "open_auto_provision": True},
                    "auth": {
                        "mode": "plex",
                        "plex_login_enabled": True,
                        "passkeys_enabled": True,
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
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 1, "title": "Owner", "email": "owner@example.com"},
        ):
            signed = sign_in_plex_token(self.client, "token-1")
        self.assertEqual(signed.status_code, 200, signed.text)
        self.headers = {"Origin": ORIGIN}

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        reset_passkey_challenges()
        reset_observed_home()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _challenge(self, public_key: dict) -> str:
        challenge = public_key["challenge"]
        if isinstance(challenge, str):
            return challenge
        from webauthn.helpers import bytes_to_base64url

        return bytes_to_base64url(bytes(challenge))

    def test_register_and_sign_in(self) -> None:
        device = SoftAuthenticator()
        began = self.client.post("/api/me/passkeys/begin", json={}, headers=self.headers)
        self.assertEqual(began.status_code, 200, began.text)
        public_key = began.json()["publicKey"]
        if isinstance(public_key, str):
            public_key = json.loads(public_key)
        credential = device.register(
            challenge=self._challenge(public_key),
            origin=ORIGIN,
            rp_id=RP_ID,
        )
        finished = self.client.post(
            "/api/me/passkeys/finish",
            json={
                "challenge_id": began.json()["challenge_id"],
                "credential": credential,
                "name": "Owner phone",
            },
            headers=self.headers,
        )
        self.assertEqual(finished.status_code, 200, finished.text)
        listed = self.client.get("/api/me/passkeys")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["passkeys"][0]["name"], "Owner phone")

        bare = TestClient(self.client.app)
        login = bare.post("/api/auth/passkey/login/begin", json={}, headers=self.headers)
        self.assertEqual(login.status_code, 200, login.text)
        login_key = login.json()["publicKey"]
        if isinstance(login_key, str):
            login_key = json.loads(login_key)
        assertion = device.authenticate(
            challenge=self._challenge(login_key),
            origin=ORIGIN,
            rp_id=RP_ID,
        )
        done = bare.post(
            "/api/auth/passkey/login/finish",
            json={"challenge_id": login.json()["challenge_id"], "credential": assertion},
            headers=self.headers,
        )
        self.assertEqual(done.status_code, 200, done.text)
        self.assertTrue(done.json().get("authenticated"))

    def test_wrong_origin_is_refused(self) -> None:
        refused = self.client.post(
            "/api/me/passkeys/begin",
            json={},
            headers={"Origin": "http://evil.test"},
        )
        self.assertEqual(refused.status_code, 403, refused.text)

    def test_replayed_challenge_is_refused(self) -> None:
        device = SoftAuthenticator()
        began = self.client.post("/api/me/passkeys/begin", json={}, headers=self.headers)
        public_key = began.json()["publicKey"]
        if isinstance(public_key, str):
            public_key = json.loads(public_key)
        credential = device.register(
            challenge=self._challenge(public_key),
            origin=ORIGIN,
            rp_id=RP_ID,
        )
        body = {
            "challenge_id": began.json()["challenge_id"],
            "credential": credential,
            "name": "Once",
        }
        first = self.client.post("/api/me/passkeys/finish", json=body, headers=self.headers)
        self.assertEqual(first.status_code, 200, first.text)
        replay = self.client.post("/api/me/passkeys/finish", json=body, headers=self.headers)
        self.assertEqual(replay.status_code, 410, replay.text)

    def test_rolled_back_counter_is_refused(self) -> None:
        device = SoftAuthenticator()
        began = self.client.post("/api/me/passkeys/begin", json={}, headers=self.headers)
        public_key = began.json()["publicKey"]
        if isinstance(public_key, str):
            public_key = json.loads(public_key)
        credential = device.register(
            challenge=self._challenge(public_key),
            origin=ORIGIN,
            rp_id=RP_ID,
        )
        self.client.post(
            "/api/me/passkeys/finish",
            json={
                "challenge_id": began.json()["challenge_id"],
                "credential": credential,
                "name": "Counter",
            },
            headers=self.headers,
        )
        bare = TestClient(self.client.app)
        login = bare.post("/api/auth/passkey/login/begin", json={}, headers=self.headers)
        login_key = login.json()["publicKey"]
        if isinstance(login_key, str):
            login_key = json.loads(login_key)
        first = device.authenticate(
            challenge=self._challenge(login_key),
            origin=ORIGIN,
            rp_id=RP_ID,
            sign_count=5,
        )
        ok = bare.post(
            "/api/auth/passkey/login/finish",
            json={"challenge_id": login.json()["challenge_id"], "credential": first},
            headers=self.headers,
        )
        self.assertEqual(ok.status_code, 200, ok.text)
        again = bare.post("/api/auth/passkey/login/begin", json={}, headers=self.headers)
        again_key = again.json()["publicKey"]
        if isinstance(again_key, str):
            again_key = json.loads(again_key)
        rolled = device.authenticate(
            challenge=self._challenge(again_key),
            origin=ORIGIN,
            rp_id=RP_ID,
            sign_count=4,
        )
        refused = bare.post(
            "/api/auth/passkey/login/finish",
            json={"challenge_id": again.json()["challenge_id"], "credential": rolled},
            headers=self.headers,
        )
        self.assertEqual(refused.status_code, 401, refused.text)

    def test_plex_stays_locked_until_owner_has_another_method(self) -> None:
        refused = self.client.put(
            "/api/settings",
            json={"auth": {"plex_login_enabled": False}},
        )
        self.assertEqual(refused.status_code, 400, refused.text)
        self.assertIn("passkey", refused.json()["detail"].lower())
