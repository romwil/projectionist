"""Live channel fan-out, device-key sockets, and privilege recheck."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.library.db._shared import begin_immediate
from projectionist.sessions.shared import reset_shared_sessions
from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
    create_session_token,
)
from tests.owner_claim_helpers import grant_owner_claim

TV = "00000000-0000-4000-8000-0000000000aa"


class LiveFanoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-live-fanout-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        reset_shared_sessions()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "local", "local_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        db = app_mod._db()
        db.upsert_plex_user(
            user_id="owner-1",
            display_name="Owner",
            email=None,
            plex_user_id="1",
            role="owner",
        )
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("owner-1"))

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_shared_sessions()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        self._tmpdir.cleanup()

    def _add_tv(self, user_id: str) -> None:
        db = self.app_mod._db()

        def _write() -> None:
            with db.connect() as conn:
                begin_immediate(conn)
                conn.execute(
                    """
                    INSERT INTO paired_devices (
                        id, user_id, label, credential_hash, created_at, kind
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (TV, user_id, "Living Room", "hash-tv", 10.0, "tv"),
                )

        db.run_write(_write, label="test_tv")

    def test_guest_pause_reaches_the_host_socket(self) -> None:
        owner_id = self.client.get("/api/features").json()["user"]["id"]
        self._add_tv(owner_id)
        opened = self.client.post("/api/sessions", json={"screen_id": TV, "rating_key": "rk-1"})
        self.assertEqual(opened.status_code, 200, opened.text)
        session_id = opened.json()["id"]
        self.client.patch(
            f"/api/sessions/{session_id}", json={"guests_may_remote": True}
        )
        with self.client.websocket_connect(f"/api/sessions/{session_id}/live") as host:
            first = host.receive_json()
            self.assertEqual(first["type"], "state")
            with self.client.websocket_connect(f"/api/sessions/{session_id}/live") as guest:
                guest.receive_json()
                guest.send_json({"command": "pause"})
                paused = guest.receive_json()
                self.assertEqual(paused["state"], "paused")
                heard = host.receive_json()
                self.assertEqual(heard["state"], "paused")

    def test_browser_socket_from_another_origin_is_refused(self) -> None:
        owner_id = self.client.get("/api/features").json()["user"]["id"]
        self._add_tv(owner_id)
        opened = self.client.post("/api/sessions", json={"screen_id": TV, "rating_key": "rk-1"})
        session_id = opened.json()["id"]
        with self.client.websocket_connect(
            f"/api/sessions/{session_id}/live",
            headers={"Origin": "http://evil.example"},
        ) as sock:
            err = sock.receive_json()
            self.assertEqual(err["type"], "error")
