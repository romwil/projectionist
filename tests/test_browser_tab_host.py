"""A browser tab hosts Watch together; closing it ends the room."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.sessions.browser_tabs import TAB_LEASE_SECONDS
from projectionist.sessions.shared import reset_shared_sessions
from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim


class BrowserTabHostTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-browser-tab-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        reset_shared_sessions()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_shared_sessions()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        self._tmpdir.cleanup()

    def test_tab_hosts_a_room_and_close_ends_it(self) -> None:
        self.client.get("/api/features")
        opened = self.client.post("/api/screens/tabs", json={"label": "This browser"})
        self.assertEqual(opened.status_code, 200, opened.text)
        tab_id = opened.json()["id"]
        rooms = self.client.get("/api/rooms").json()["rooms"]
        self.assertTrue(any(row["id"] == tab_id and row["kind"] == "browser" for row in rooms))
        session = self.client.post(
            "/api/sessions", json={"screen_id": tab_id, "rating_key": "rk-1"}
        )
        self.assertEqual(session.status_code, 200, session.text)
        beat = self.client.post(f"/api/screens/tabs/{tab_id}/heartbeat")
        self.assertEqual(beat.status_code, 200, beat.text)
        closed = self.client.delete(f"/api/screens/tabs/{tab_id}")
        self.assertEqual(closed.status_code, 200, closed.text)
        gone = self.client.get(f"/api/sessions/{session.json()['id']}")
        self.assertEqual(gone.status_code, 404, gone.text)
        rooms_after = self.client.get("/api/rooms").json()["rooms"]
        self.assertFalse(any(row["id"] == tab_id for row in rooms_after))
        self.assertGreater(TAB_LEASE_SECONDS, 30)

    def test_mac_and_ipad_are_rooms_iphone_is_not(self) -> None:
        from projectionist.library.db._shared import begin_immediate
        import projectionist.web.app as app_mod

        owner_id = self.client.get("/api/features").json()["user"]["id"]
        db = app_mod._db()

        def _write() -> None:
            with db.connect() as conn:
                begin_immediate(conn)
                for device_id, label, kind in (
                    ("00000000-0000-4000-8000-0000000000b1", "Desk", "mac"),
                    ("00000000-0000-4000-8000-0000000000b2", "Pad", "ipad"),
                    ("00000000-0000-4000-8000-0000000000b3", "Pocket", "iphone"),
                ):
                    conn.execute(
                        """
                        INSERT INTO paired_devices (
                            id, user_id, label, credential_hash, created_at, kind
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (device_id, owner_id, label, f"hash-{device_id}", 10.0, kind),
                    )

        db.run_write(_write, label="test_hosts")
        rooms = {row["id"]: row for row in self.client.get("/api/rooms").json()["rooms"]}
        self.assertIn("00000000-0000-4000-8000-0000000000b1", rooms)
        self.assertIn("00000000-0000-4000-8000-0000000000b2", rooms)
        self.assertNotIn("00000000-0000-4000-8000-0000000000b3", rooms)
        opened = self.client.post(
            "/api/sessions",
            json={"screen_id": "00000000-0000-4000-8000-0000000000b1", "rating_key": "rk-1"},
        )
        self.assertEqual(opened.status_code, 200, opened.text)
