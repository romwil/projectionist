"""SEC-036c: setup token, addresses, exposure, and Bonjour fingerprint."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.bonjour import (
    advertisement_record,
    announcement_packet,
    public_fingerprint,
    public_server_id,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.web.setup_link import consume_setup_token, issue_setup_token, reset_setup_tokens
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class SetupLinkUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-setup-link-secret"
        clear_session_secret_cache()
        reset_setup_tokens()

    def tearDown(self) -> None:
        reset_setup_tokens()
        clear_session_secret_cache()
        os.environ.pop("DATA_DIR", None)
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        self._tmpdir.cleanup()

    def test_token_works_once(self) -> None:
        issued = issue_setup_token()
        self.assertTrue(consume_setup_token(issued["token"]))
        self.assertFalse(consume_setup_token(issued["token"]))

    def test_bonjour_fingerprint_is_public_and_not_the_session_secret(self) -> None:
        server_id = public_server_id(Path(self._tmpdir.name))
        fingerprint = public_fingerprint(server_id)
        record = advertisement_record()
        blob = json.dumps(record)
        self.assertEqual(record["txt"]["fingerprint"], fingerprint)
        self.assertNotIn("test-setup-link-secret", blob)
        self.assertNotIn(os.environ["PROJECTIONIST_SESSION_SECRET"], blob)
        self.assertNotEqual(fingerprint, server_id)

    def test_bonjour_packet_carries_the_fingerprint_and_no_secret(self) -> None:
        record = advertisement_record(port=8788)
        packet = announcement_packet(record, host="projectionist", address="192.0.2.10")
        self.assertIn(record["txt"]["fingerprint"].encode("ascii"), packet)
        self.assertIn(record["txt"]["fingerprint"][:8].encode("ascii"), packet)
        self.assertNotIn(b"test-setup-link-secret", packet)
        self.assertNotIn(os.environ["PROJECTIONIST_SESSION_SECRET"].encode("ascii"), packet)
        self.assertEqual(record["port"], 8788)


class SetupLinkApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-setup-link-api-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        clear_session_secret_cache()
        clear_rate_limits()
        reset_setup_tokens()
        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "open_auto_provision": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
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

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        reset_setup_tokens()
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

    def test_setup_token_returns_addresses_once_and_cannot_call_me(self) -> None:
        issued = self.client.post("/api/devices/setup")
        self.assertEqual(issued.status_code, 200, issued.text)
        body = issued.json()
        self.assertIn("#setup=", body["link"])
        token = body["token"]
        bare = TestClient(self.client.app)
        looked = bare.post("/api/devices/setup/look", json={"token": token})
        self.assertEqual(looked.status_code, 200, looked.text)
        self.assertIn("addresses", looked.json())
        self.assertNotIn("credential", looked.json())
        again = bare.post("/api/devices/setup/look", json={"token": token})
        self.assertEqual(again.status_code, 410)
        me = bare.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(me.status_code, 401)

    def test_setup_look_does_not_rewrite_home(self) -> None:
        from projectionist.web.addresses import observed_home, remember_home, reset_observed_home

        reset_observed_home()
        remember_home("http://192.168.1.20:8788")
        issued = self.client.post("/api/devices/setup")
        token = issued.json()["token"]
        bare = TestClient(self.client.app)
        looked = bare.post(
            "/api/devices/setup/look",
            json={"token": token},
            headers={"Host": "10.0.0.9:8789"},
        )
        self.assertEqual(looked.status_code, 200, looked.text)
        self.assertEqual(observed_home(), "http://192.168.1.20:8788")
        reset_observed_home()

    def test_features_omit_app_away_while_the_listener_is_off(self) -> None:
        features = self.client.get("/api/features")
        self.assertEqual(features.status_code, 200, features.text)
        addresses = features.json().get("addresses") or {}
        self.assertEqual(addresses.get("app_away"), "")
        self.assertNotIn("app_door", features.json().get("capabilities") or {})

    def test_owner_can_read_the_exposure_card(self) -> None:
        card = self.client.get("/api/network/exposure")
        self.assertEqual(card.status_code, 200, card.text)
        body = card.json()
        self.assertFalse(body["app_door"]["on"])
        self.assertFalse(body["app_door"]["tunnel"])
        self.assertEqual(body["addresses"]["app_away"], "")
