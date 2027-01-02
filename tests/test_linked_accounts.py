"""Linked accounts and invite-by-Plex-user (SEC-029, SEC-030)."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.linked_accounts import OWNER_PICK_DETAIL
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class LinkedAccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-linked-accounts-secret"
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
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "open_auto_provision": True},
                    "auth": {
                        "mode": "plex",
                        "plex_login_enabled": True,
                        "local_login_enabled": True,
                    },
                    "plex_token": "owner-plex-token",
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )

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

    def _plex_login(self, plex_id: int, title: str) -> dict:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["user"]

    def test_plex_login_writes_a_linked_account_and_lookup_uses_it(self) -> None:
        user = self._plex_login(41, "Maya")
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db
        row = db.get_linked_account(user["id"], "plex")
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["server_user_id"], "41")
        self.assertTrue(row["has_token"])
        found = db.get_user_by_plex_id("41")
        self.assertIsNotNone(found)
        assert found is not None
        self.assertEqual(str(found["id"]), user["id"])

    def test_unlink_clears_both_token_stores(self) -> None:
        user = self._plex_login(42, "Sam")
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db
        self.assertTrue(db.get_user_plex_token_enc(user["id"]))
        gone = self.client.post("/api/linked-accounts/plex/unlink")
        self.assertEqual(gone.status_code, 200, gone.text)
        self.assertIsNone(db.get_user_plex_token_enc(user["id"]))
        with db.connect() as conn:
            stored = conn.execute(
                "SELECT plex_token_enc FROM users WHERE id = ?", (user["id"],)
            ).fetchone()
        self.assertIsNone(stored["plex_token_enc"])
        still = db.get_user_by_plex_id("42")
        self.assertIsNotNone(still)

    def test_invite_refuses_a_plex_user_already_linked(self) -> None:
        self._plex_login(7, "Owner")
        created = self.client.post(
            "/api/admin/invites",
            json={"allowed_methods": ["local"], "expected_plex_user_id": "7"},
        )
        self.assertEqual(created.status_code, 400, created.text)
        self.assertIn("already linked", created.json()["detail"])

    def test_local_join_keeps_the_owner_picked_plex_user(self) -> None:
        self._plex_login(1, "Owner")
        with patch(
            "projectionist.connectors.plex_account.fetch_plex_household_users",
            return_value=[{"id": "88", "name": "maya.example", "source": "home"}],
        ):
            listed = self.client.get("/api/admin/plex-users")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["items"][0]["available"], True)
        created = self.client.post(
            "/api/admin/invites",
            json={"allowed_methods": ["local"], "expected_plex_user_id": "88"},
        )
        self.assertEqual(created.status_code, 200, created.text)
        token = created.json()["token"]
        self.client.post("/api/auth/logout")
        preview = self.client.get("/api/invites/validate", params={"token": token})
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertTrue(preview.json()["invite"]["plex_matched"])
        joined = self.client.post(
            "/api/invites/redeem/local",
            json={
                "token": token,
                "username": "maya",
                "password": "correct-horse-battery",
            },
        )
        self.assertEqual(joined.status_code, 200, joined.text)
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db
        user = joined.json()["user"]
        self.assertEqual(user["plex_user_id"], "88")
        self.assertIsNone(db.get_user_plex_token_enc(user["id"]))
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 88, "title": "Plex Maya"},
        ):
            refused = sign_in_plex_token(self.client, "token-88")
        self.assertEqual(refused.status_code, 403, refused.text)
        kept = db.get_user(user["id"])
        self.assertIsNotNone(kept)
        assert kept is not None
        self.assertEqual(str(kept["display_name"]), "maya")
        login = self.client.post(
            "/api/auth/local/login",
            json={"username": "maya", "password": "correct-horse-battery"},
        )
        self.assertEqual(login.status_code, 200, login.text)

    def test_invite_refuses_a_plex_user_already_named_on_another_invite(self) -> None:
        self._plex_login(1, "Owner")
        first = self.client.post(
            "/api/admin/invites",
            json={"allowed_methods": ["local"], "expected_plex_user_id": "91"},
        )
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post(
            "/api/admin/invites",
            json={"allowed_methods": ["local"], "expected_plex_user_id": "91"},
        )
        self.assertEqual(second.status_code, 400, second.text)
        self.assertIn("already named", second.json()["detail"])
        with patch(
            "projectionist.connectors.plex_account.fetch_plex_household_users",
            return_value=[{"id": "91", "name": "reserved.example", "source": "home"}],
        ):
            listed = self.client.get("/api/admin/plex-users")
        self.assertEqual(listed.status_code, 200, listed.text)
        reserved = listed.json()["items"][0]
        self.assertEqual(reserved["available"], False)
        self.assertEqual(reserved["linked_to"], "a pending invite")

    def test_connect_later_cannot_replace_the_owner_pick(self) -> None:
        from projectionist.web.auth import _hash_password
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db
        db.create_local_user(
            user_id="local-maya",
            display_name="maya",
            password_hash=_hash_password("correct-horse-battery"),
            role="member",
        )
        db.bind_plex_user_id("local-maya", plex_user_id="88")
        login = self.client.post(
            "/api/auth/local/login",
            json={"username": "maya", "password": "correct-horse-battery"},
        )
        self.assertEqual(login.status_code, 200, login.text)
        with (
            patch(
                "projectionist.web.auth.fetch_plex_pin",
                return_value={"authToken": "other-token"},
            ),
            patch(
                "projectionist.web.auth.fetch_plex_account",
                return_value={"id": 99, "title": "someone-else"},
            ),
            patch("projectionist.web.auth._require_pin_nonce"),
        ):
            linked = self.client.post(
                "/api/auth/plex/link",
                json={"pin_id": 1, "password": "correct-horse-battery"},
            )
        self.assertEqual(linked.status_code, 409, linked.text)
        self.assertEqual(linked.json()["detail"], OWNER_PICK_DETAIL)

    def test_oidc_member_can_link_plex_while_signed_in(self) -> None:
        from projectionist.web.jobs import get_job_manager
        from projectionist.web.session_tokens import SESSION_COOKIE_NAME, create_session_token

        db = get_job_manager().db
        db.upsert_oidc_user(oidc_sub="sso-maya", display_name="maya", role="member")
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("oidc-sso-maya"))
        with (
            patch(
                "projectionist.web.auth.fetch_plex_pin",
                return_value={"authToken": "oidc-plex-token"},
            ),
            patch(
                "projectionist.web.auth.fetch_plex_account",
                return_value={"id": 55, "title": "Maya Plex"},
            ),
            patch("projectionist.web.auth._require_pin_nonce"),
        ):
            linked = self.client.post(
                "/api/auth/plex/link",
                json={"pin_id": 3, "password": ""},
            )
        self.assertEqual(linked.status_code, 200, linked.text)
        self.assertTrue(linked.json()["linked"])
        self.assertEqual(str(db.get_user("oidc-sso-maya")["plex_user_id"]), "55")
        self.assertTrue(db.get_user_plex_token_enc("oidc-sso-maya"))
