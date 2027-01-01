"""Credential and pairing hardening: HMAC hashes, cookie-only approval, own devices."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.devices.pairing import (
    CLAIM_INVALID_DETAIL,
    COOKIE_ONLY_DETAIL,
    hash_secret,
    hash_secret_legacy,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class CredentialHardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-credential-hardening-secret"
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
        self._enable_multi_user()

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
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

    def _enable_multi_user(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        payload = {
            "features": {"multi_user_enabled": True, "open_auto_provision": True},
            "auth": {"mode": "plex", "plex_login_enabled": True},
            "llm_provider": "ollama",
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _plex_login(self, plex_id: int, title: str) -> dict:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["user"]

    def _pair(self, *, kind: str | None = None) -> str:
        body = {} if not kind else {"kind": kind, "label": "Sam’s MacBook"}
        issued = self.client.post("/api/devices/pair/issue", json=body)
        self.assertEqual(issued.status_code, 200, issued.text)
        claimed = self.client.post(
            "/api/devices/pair/claim", json={"code": issued.json()["code"]}
        )
        self.assertEqual(claimed.status_code, 200, claimed.text)
        poll = self.client.get(f"/api/devices/pair/pending/{issued.json()['pending_id']}")
        self.assertEqual(poll.status_code, 200, poll.text)
        credential = poll.json().get("credential")
        self.assertTrue(credential)
        return str(credential)

    def test_device_hash_is_hmac_not_plain_sha256(self) -> None:
        self.assertNotEqual(hash_secret("cxd_example"), hash_secret_legacy("cxd_example"))

    def test_legacy_sha256_row_still_matches_and_is_rewritten(self) -> None:
        self._plex_login(1, "Owner")
        credential = self._pair()
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db

        def _legacy() -> None:
            with db.connect() as conn:
                conn.execute(
                    "UPDATE paired_devices SET credential_hash = ?",
                    (hash_secret_legacy(credential),),
                )

        db.run_write(_legacy, label="legacy_hash")
        me = self.client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {credential}"}
        )
        self.assertEqual(me.status_code, 200, me.text)
        with db.connect() as conn:
            stored = conn.execute("SELECT credential_hash FROM paired_devices").fetchone()
        self.assertEqual(stored["credential_hash"], hash_secret(credential))

    def test_owner_bearer_cannot_open_settings_or_approve(self) -> None:
        self._plex_login(1, "Owner")
        credential = self._pair()
        headers = {"Authorization": f"Bearer {credential}"}
        self.client.cookies.clear()
        settings = self.client.get("/api/settings", headers=headers)
        self.assertEqual(settings.status_code, 403, settings.text)
        issued = self.client.post("/api/devices/pair/issue", json={})
        claim = self.client.post(
            "/api/devices/pair/claim",
            json={"code": issued.json()["code"]},
            headers=headers,
        )
        self.assertEqual(claim.status_code, 403, claim.text)
        self.assertEqual(claim.json()["detail"], COOKIE_ONLY_DETAIL)
        look = self.client.post(
            "/api/auth/device-code/look",
            json={"code": issued.json()["code"]},
            headers=headers,
        )
        self.assertEqual(look.status_code, 403, look.text)
        self.assertEqual(look.json()["detail"], COOKIE_ONLY_DETAIL)

    def test_member_sees_only_own_devices(self) -> None:
        self._plex_login(1, "Owner")
        self._pair()
        member_client = TestClient(self.client.app)
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 2, "title": "Member"},
        ):
            signed = sign_in_plex_token(member_client, "token-2")
        self.assertEqual(signed.status_code, 200, signed.text)
        listed = member_client.get("/api/devices")
        self.assertEqual(listed.status_code, 200, listed.text)
        ids = {row["user_id"] for row in listed.json()["devices"]}
        self.assertNotIn(
            self.client.get("/api/auth/me").json()["user"]["id"],
            ids,
        )
        owner_list = self.client.get("/api/devices")
        self.assertGreaterEqual(len(owner_list.json()["devices"]), 1)

    def test_mac_pair_is_named_as_a_mac(self) -> None:
        self._plex_login(1, "Owner")
        issued = self.client.post(
            "/api/devices/pair/issue", json={"kind": "mac", "label": "Sam’s MacBook"}
        )
        self.assertEqual(issued.status_code, 200, issued.text)
        look = self.client.post(
            "/api/auth/device-code/look", json={"code": issued.json()["code"]}
        )
        self.assertEqual(look.status_code, 200, look.text)
        self.assertEqual(look.json()["kind"], "mac")
        claimed = self.client.post(
            "/api/devices/pair/claim", json={"code": issued.json()["code"]}
        )
        self.assertEqual(claimed.status_code, 200, claimed.text)
        poll = self.client.get(f"/api/devices/pair/pending/{issued.json()['pending_id']}")
        self.assertEqual(poll.status_code, 200, poll.text)
        listed = self.client.get("/api/devices").json()["devices"]
        macs = [row for row in listed if row["kind"] == "mac"]
        self.assertEqual(len(macs), 1)
        self.assertEqual(macs[0]["label"], "Sam’s MacBook")

    def test_wrong_code_stays_one_sentence(self) -> None:
        self._plex_login(1, "Owner")
        bad = self.client.post("/api/devices/pair/claim", json={"code": "ABCD-EFGH"})
        self.assertEqual(bad.status_code, 400, bad.text)
        self.assertEqual(bad.json()["detail"], CLAIM_INVALID_DETAIL)

    def test_native_mac_kind_is_accepted(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["auth"] = {
            "mode": "local",
            "plex_login_enabled": False,
            "local_login_enabled": True,
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        from projectionist.web.auth import _hash_password
        from projectionist.web.jobs import get_job_manager

        get_job_manager().db.create_local_user(
            user_id="owner-local",
            display_name="Owner",
            password_hash=_hash_password("correct-horse"),
            role="owner",
        )
        resp = self.client.post(
            "/api/auth/local/login",
            json={
                "username": "Owner",
                "password": "correct-horse",
                "client": {"kind": "mac", "label": "Desk"},
            },
        )
        from tests.totp_login import finish_sign_in_code

        payload = {
            "username": "Owner",
            "password": "correct-horse",
            "client": {"kind": "mac", "label": "Desk"},
        }
        resp = finish_sign_in_code(
            self.client, resp, "Owner", "correct-horse", payload=payload
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json().get("kind"), "mac")
        self.assertIn("credential", resp.json())
        self.assertNotIn(SESSION_COOKIE_NAME, resp.cookies)


class SingleOwnerDrillTests(unittest.TestCase):
    def test_public_peer_is_blocked_when_login_is_off(self) -> None:
        from starlette.requests import Request

        from projectionist.web.ingress import wan_interlock_blocks

        request = Request(
            {"type": "http", "client": ("8.8.8.8", 1234), "headers": []}
        )
        self.assertTrue(
            wan_interlock_blocks(request, multi_user_enabled=False, bind_host="0.0.0.0")
        )
        lan = Request({"type": "http", "client": ("192.168.1.20", 1234), "headers": []})
        self.assertFalse(
            wan_interlock_blocks(lan, multi_user_enabled=False, bind_host="0.0.0.0")
        )
