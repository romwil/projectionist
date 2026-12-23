"""The New look switch is retired: /api/features hides ui_new_look and PATCH ignores it."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class NewLookFlagRemovedTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-new-look-removed-session-secret"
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
        for key in (
            "DATA_DIR",
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _multi_user(self) -> None:
        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True, "seerr_enabled": False},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)

    def _login_as(self, plex_id: int, title: str) -> None:
        from projectionist.web.auth import has_real_owner
        from projectionist.web.jobs import get_job_manager

        if not has_real_owner(get_job_manager().db):
            grant_owner_claim(self.client)
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title}@example.com"},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_features_and_auth_me_omit_ui_new_look(self) -> None:
        self._multi_user()
        self._login_as(101, "owner")

        features_user = self.client.get("/api/features").json().get("user") or {}
        self.assertNotIn("ui_new_look", features_user)

        me_user = self.client.get("/api/auth/me").json().get("user") or {}
        self.assertNotIn("ui_new_look", me_user)

    def test_patch_auth_me_accepts_and_ignores_ui_new_look_for_owner_and_member(self) -> None:
        self._multi_user()
        self._login_as(101, "owner")

        # Owner sending legacy ui_new_look field gets 200 and no flag in response.
        owner_resp = self.client.patch("/api/auth/me", json={"ui_new_look": True})
        self.assertEqual(owner_resp.status_code, 200, owner_resp.text)
        self.assertNotIn("ui_new_look", owner_resp.json().get("user") or {})
        self.assertNotIn("ui_new_look", self.client.get("/api/features").json().get("user") or {})

        # Non-owner sending ui_new_look also gets 200 (not 400 or 403), and other fields still save.
        self.client.cookies.clear()
        self._login_as(202, "member")
        member_only = self.client.patch("/api/auth/me", json={"ui_new_look": True})
        self.assertEqual(member_only.status_code, 200, member_only.text)
        self.assertNotIn("ui_new_look", member_only.json().get("user") or {})

        member_mixed = self.client.patch(
            "/api/auth/me",
            json={"ui_new_look": False, "preferred_name": "Sam"},
        )
        self.assertEqual(member_mixed.status_code, 200, member_mixed.text)
        user_body = member_mixed.json().get("user") or {}
        self.assertEqual(user_body.get("preferred_name"), "Sam")
        self.assertNotIn("ui_new_look", user_body)


if __name__ == "__main__":
    unittest.main()
