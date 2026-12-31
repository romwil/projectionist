"""Admin Home Finish setting up: nine items, hide per owner, return on regression."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.web.auth import _hash_password, clear_pin_bindings
from projectionist.web.finish_setup import (
    FINISH_SETUP_HIDE_KEY,
    build_finish_setup,
    hide_finish_setup,
    open_fingerprint,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache

_ENV_KEYS = (
    "DATA_DIR",
    "PROJECTIONIST_SKIP_DOTENV",
    "LLM_PROVIDER",
    "PROJECTIONIST_SESSION_SECRET",
    "PROJECTIONIST_SETUP_STATE",
)


class FinishSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-finish-setup-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {
                        "mode": "local",
                        "plex_login_enabled": False,
                        "local_login_enabled": True,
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
        self.app_mod = app_mod
        self.db = jobs.get_job_manager().db
        self.owner_id = "owner-finish"
        self.db.create_local_user(
            user_id=self.owner_id,
            display_name="owner",
            password_hash=_hash_password("correct-horse"),
            role="owner",
        )
        self.db.create_local_user(
            user_id="member-finish",
            display_name="member",
            password_hash=_hash_password("correct-horse"),
            role="member",
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _client_for(self, username: str) -> TestClient:
        client = TestClient(self.app_mod.app)
        resp = client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse"},
        )
        from tests.totp_login import finish_sign_in_code

        resp = finish_sign_in_code(client, resp, username, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)
        clear_rate_limits()
        return client

    def test_overview_lists_nine_items_with_placeholders_only(self) -> None:
        owner = self._client_for("owner")
        body = owner.get("/api/admin/ops/overview").json()
        finish = body["finish_setup"]
        self.assertEqual(finish["total"], 9)
        ids = [item["id"] for item in finish["items"]]
        self.assertEqual(
            ids,
            [
                "plex",
                "curator",
                "household",
                "owner_code",
                "backup",
                "mail",
                "preroll",
                "remote",
                "antenna",
            ],
        )
        dumped = json.dumps(finish)
        self.assertNotIn("10.10.", dumped)
        self.assertNotIn("http://", dumped)
        self.assertNotIn(".local", dumped)

    def test_hide_is_per_owner_and_returns_when_open_set_changes(self) -> None:
        owner = self._client_for("owner")
        first = owner.get("/api/admin/ops/overview").json()["finish_setup"]
        self.assertFalse(first["hidden"])
        hidden = owner.post(
            "/api/admin/finish-setup/hide",
            json={"fingerprint": first["fingerprint"]},
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(hidden.status_code, 200, hidden.text)
        again = owner.get("/api/admin/ops/overview").json()["finish_setup"]
        self.assertTrue(again["hidden"])
        stored = json.loads(self.db.get_config(FINISH_SETUP_HIDE_KEY) or "{}")
        self.assertEqual(stored[self.owner_id], first["fingerprint"])

        settings = self.app_mod._settings()
        secrets = {"services": []}
        user = type("U", (), {"id": self.owner_id, "role": "owner"})()
        payload = build_finish_setup(
            self.db, settings, secrets, user=user, data_dir=self.data_dir
        )
        self.assertEqual(open_fingerprint(payload["items"]), payload["fingerprint"])

        hide_finish_setup(self.db, user, {"fingerprint": "stale-open-set"})
        after = build_finish_setup(
            self.db, settings, secrets, user=user, data_dir=self.data_dir
        )
        self.assertFalse(after["hidden"])

    def test_opening_the_remote_guide_marks_that_row_done(self) -> None:
        owner = self._client_for("owner")
        first = owner.get("/api/admin/ops/overview").json()["finish_setup"]
        remote = next(item for item in first["items"] if item["id"] == "remote")
        self.assertEqual(remote["status"], "open")
        marked = owner.post(
            "/api/admin/finish-setup/remote-read",
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(marked.status_code, 200, marked.text)
        again = owner.get("/api/admin/ops/overview").json()["finish_setup"]
        remote = next(item for item in again["items"] if item["id"] == "remote")
        self.assertEqual(remote["status"], "done")

    def test_member_cannot_hide_finish_setup(self) -> None:
        client = self._client_for("member")
        resp = client.post(
            "/api/admin/finish-setup/hide",
            json={"fingerprint": "plex"},
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(resp.status_code, 403)
