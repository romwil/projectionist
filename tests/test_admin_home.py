"""Admin Home: grouped Needs you, dismiss until worse, watch hours, Decline all."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.library.db import Database
from projectionist.library.db.migrations import CURRENT_SCHEMA_VERSION
from projectionist.web.auth import _hash_password, clear_pin_bindings
from projectionist.web.owner_ops import (
    _is_worse,
    group_needs_you,
    visible_needs_you,
    watch_hours,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache

_ENV_KEYS = (
    "DATA_DIR",
    "PROJECTIONIST_SKIP_DOTENV",
    "LLM_PROVIDER",
    "PROJECTIONIST_SESSION_SECRET",
    "PROJECTIONIST_SETUP_STATE",
    "PROJECTIONIST_SECRETS_KEY",
)


class AdminHomeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-admin-home-secret"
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
        for user_id, name, role in (
            ("local-owner", "owner", "owner"),
            ("local-member", "member", "member"),
        ):
            self.db.create_local_user(
                user_id=user_id,
                display_name=name,
                password_hash=_hash_password("correct-horse"),
                role=role,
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
            "/api/auth/local/login", json={"username": username, "password": "correct-horse"}
        )
        from tests.totp_login import finish_sign_in_code

        resp = finish_sign_in_code(client, resp, username, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)
        clear_rate_limits()
        return client

    def test_schema_has_dismissals(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 100)
        with self.db.connect() as conn:
            tables = {
                str(row["name"])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        self.assertIn("attention_dismissals", tables)

    def test_group_one_row_per_cause_with_counts(self) -> None:
        rows = group_needs_you(
            [
                {"id": "setup-plex", "kind": "setup", "severity": "low", "title": "Connect Plex", "detail": "a", "to": "/x"},
                {"id": "setup-libraries", "kind": "setup", "severity": "low", "title": "Map", "detail": "b", "to": "/y"},
                {
                    "id": "access-requests",
                    "kind": "people",
                    "severity": "medium",
                    "count": 2,
                    "title": "2 people asked to join",
                    "detail": "waiting",
                    "to": "/admin/people/invites",
                },
            ],
            people={"requests": 2, "invites_expired": 0, "invites_expiring": 0},
        )
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(by_id["cause-setup"]["count"], 2)
        self.assertEqual(by_id["cause-people"]["count"], 2)
        self.assertEqual(by_id["cause-people"]["bulk"], ["decline_all"])
        self.assertEqual(len(rows), 2)

    def test_worse_means_higher_severity_or_count(self) -> None:
        self.assertTrue(_is_worse("high:1", "medium:1"))
        self.assertTrue(_is_worse("medium:3", "medium:2"))
        self.assertFalse(_is_worse("medium:2", "medium:2"))
        self.assertFalse(_is_worse("low:1", "medium:2"))

    def test_dismiss_hides_until_worse(self) -> None:
        owner = self._client_for("owner")
        overview = owner.get("/api/admin/ops/overview").json()
        self.assertTrue(overview["needs_you"])
        key = overview["needs_you"][0]["id"]
        resp = owner.post(f"/api/admin/attention/{key}/dismiss")
        self.assertEqual(resp.status_code, 200, resp.text)
        hidden = owner.get("/api/admin/ops/overview").json()
        self.assertNotIn(key, [row["id"] for row in hidden["needs_you"]])
        # Same fingerprint stays hidden after a fresh Database open.
        fresh = Database(self.db.path)
        still = visible_needs_you(fresh, hidden["needs_attention"], people=hidden["people_waiting"])
        self.assertNotIn(key, [row["id"] for row in still])

        with self.db.connect() as conn:
            conn.execute(
                "UPDATE attention_dismissals SET fingerprint = ? WHERE key = ?",
                ("low:0", key),
            )
        back = owner.get("/api/admin/ops/overview").json()
        self.assertIn(key, [row["id"] for row in back["needs_you"]])

    def test_member_cannot_dismiss_or_read_hours(self) -> None:
        member = self._client_for("member")
        self.assertEqual(member.post("/api/admin/attention/cause-setup/dismiss").status_code, 403)
        self.assertEqual(member.get("/api/admin/watch-hours").status_code, 403)
        self.assertEqual(member.post("/api/admin/access-requests/deny-all").status_code, 403)

    def test_watch_hours_from_ledger(self) -> None:
        now_ms = int(time.time() * 1000)
        self._session("rk-a", "Sample Film", now_ms - 3_600_000, watched_ms=3_600_000)
        self._session("rk-b", "Other Film", now_ms - 2 * 86_400_000, watched_ms=1_800_000)
        hours = watch_hours(self.db, days=14, now_ms=now_ms)
        self.assertEqual(hours["hours_7d"], 1.5)
        self.assertEqual(hours["hours_14d"], 1.5)
        self.assertEqual(hours["most_watched"]["title"], "Sample Film")
        self.assertEqual(hours["most_watched"]["hours"], 1.0)
        owner = self._client_for("owner")
        body = owner.get("/api/admin/watch-hours").json()
        self.assertEqual(body["most_watched"]["title"], "Sample Film")
        overview = owner.get("/api/admin/ops/overview").json()
        self.assertEqual(overview["watch"]["hours_7d"], 1.5)

    def test_deny_all_clears_pending_requests(self) -> None:
        self.db.create_access_request(display_name="Cousin Pat")
        self.db.create_access_request(display_name="Cousin Sam")
        owner = self._client_for("owner")
        overview = owner.get("/api/admin/ops/overview").json()
        people = next(row for row in overview["needs_you"] if row["id"] == "cause-people")
        self.assertEqual(people["bulk"], ["decline_all"])
        resp = owner.post("/api/admin/access-requests/deny-all")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["denied"], 2)
        pending = owner.get("/api/admin/access-requests", params={"status": "pending"}).json()
        self.assertEqual(pending["count"], 0)
        again = owner.get("/api/admin/ops/overview").json()
        self.assertNotIn("cause-people", [row["id"] for row in again["needs_you"]])

    def _session(self, rating_key: str, title: str, started_at_ms: int, *, watched_ms: int) -> None:
        event_id = f"evt-{uuid.uuid4().hex[:12]}"
        session_id = f"sess-{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO library_items (rating_key, media_type, title, updated_at) VALUES (?, 'movie', ?, ?)",
                (rating_key, title, now),
            )
            conn.execute(
                """
                INSERT INTO watch_events (
                    id, source, source_event_id, source_event_kind, server_machine_id,
                    source_user_key, user_id, rating_key, media_type,
                    occurred_at_ms, terminal, manual, payload_hash, ingested_at
                ) VALUES (?, 'plex', ?, 'scrobble', 'server', 'household', NULL, ?, 'movie', ?, 1, 0, ?, ?)
                """,
                (event_id, event_id, rating_key, started_at_ms, f"hash-{event_id}", now),
            )
            conn.execute(
                """
                INSERT INTO watch_sessions (
                    id, user_id, source_user_key, rating_key, media_type,
                    started_at_ms, ended_at_ms, start_progress_ms, max_progress_ms,
                    first_event_id, last_event_id, client_count, event_count,
                    algorithm_version, created_at, updated_at
                ) VALUES (?, NULL, 'household', ?, 'movie', ?, ?, 0, ?, ?, ?, 1, 1, 1, ?, ?)
                """,
                (
                    session_id,
                    rating_key,
                    started_at_ms,
                    started_at_ms + watched_ms,
                    watched_ms,
                    event_id,
                    event_id,
                    now,
                    now,
                ),
            )
