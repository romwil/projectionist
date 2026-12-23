"""Tests for mark watched/unwatched (DB + mocked Plex scrobble)."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import FeatureFlags, Settings
from projectionist.connectors.plex import PlexClient
from projectionist.library import watch_state as watch_state_mod
from projectionist.library.db import Database
from projectionist.library.watch_state import (
    record_manual_watch_observation,
    set_library_item_watched,
    sync_watched_to_plex,
    wait_for_watched_sync_tasks,
)
from projectionist.web.auth import SESSION_COOKIE_NAME, clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache, create_session_token
from tests.plex_sign_in import sign_in_plex_token


class WatchStateStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "watch.db")
        self.db.upsert_library_item(
            {
                "rating_key": "movie-1",
                "media_type": "movie",
                "title": "Heat",
                "view_count": 0,
            }
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_mark_watched_and_unwatched_updates_db(self) -> None:
        watched = set_library_item_watched(self.db, "movie-1", watched=True)
        self.assertTrue(watched["watched"])
        self.assertEqual(watched["view_count"], 1)
        self.assertIsNotNone(watched["last_viewed_at"])

        unwatched = set_library_item_watched(self.db, "movie-1", watched=False)
        self.assertFalse(unwatched["watched"])
        self.assertEqual(unwatched["view_count"], 0)
        self.assertIsNone(unwatched["last_viewed_at"])

    def test_mark_watched_unknown_key_raises(self) -> None:
        with self.assertRaises(ValueError):
            set_library_item_watched(self.db, "missing", watched=True)

    def test_mark_episode_watched_updates_episode_not_show(self) -> None:
        show_id = self.db.upsert_library_item(
            {
                "rating_key": "show-tz",
                "media_type": "show",
                "title": "The Twilight Zone",
                "view_count": 0,
            }
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": "ep-s1e2",
                "season_number": 1,
                "episode_number": 2,
                "title": "Where Is Everybody?",
                "view_count": 0,
                "view_offset_ms": 180_000,
            }
        )
        watched = set_library_item_watched(self.db, "ep-s1e2", watched=True)
        self.assertEqual(watched["media_type"], "episode")
        self.assertEqual(watched["rating_key"], "ep-s1e2")
        self.assertEqual(watched["view_count"], 1)
        with self.db.connect() as conn:
            episode = conn.execute(
                "SELECT view_count, view_offset_ms FROM library_episodes WHERE rating_key = ?",
                ("ep-s1e2",),
            ).fetchone()
            show = conn.execute(
                "SELECT view_count, unwatched_episode_count FROM library_items WHERE rating_key = ?",
                ("show-tz",),
            ).fetchone()
        self.assertEqual(int(episode["view_count"]), 1)
        self.assertEqual(int(episode["view_offset_ms"] or 0), 0)
        self.assertEqual(int(show["view_count"] or 0), 0)
        self.assertEqual(int(show["unwatched_episode_count"] or 0), 0)

    def test_watched_timestamp_types_match_db_conventions(self) -> None:
        set_library_item_watched(self.db, "movie-1", watched=True)
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT last_viewed_at, updated_at FROM library_items WHERE rating_key = ?",
                ("movie-1",),
            ).fetchone()
        # last_viewed_at is INTEGER epoch seconds; updated_at is a REAL epoch timestamp.
        self.assertIsInstance(row["last_viewed_at"], int)
        self.assertIsInstance(row["updated_at"], float)

        set_library_item_watched(self.db, "movie-1", watched=False)
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT last_viewed_at, updated_at FROM library_items WHERE rating_key = ?",
                ("movie-1",),
            ).fetchone()
        self.assertIsNone(row["last_viewed_at"])
        self.assertIsInstance(row["updated_at"], float)

    def test_manual_mark_and_unmark_are_append_only_mapped_observations(self) -> None:
        user = self.db.upsert_plex_user(
            user_id="plex-user-42",
            display_name="Member",
            email=None,
            plex_user_id="42",
            role="member",
        )

        watched = record_manual_watch_observation(
            self.db,
            "movie-1",
            watched=True,
            user_id=user["id"],
            token_source="plex_token_enc",
            server_machine_id="server-1",
            occurred_at_ms=1_700_000_000_000,
        )
        unwatched = record_manual_watch_observation(
            self.db,
            "movie-1",
            watched=False,
            user_id=user["id"],
            token_source="plex_token_enc",
            server_machine_id="server-1",
            occurred_at_ms=1_700_000_001_000,
        )

        self.assertTrue(watched)
        self.assertTrue(unwatched)
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT source, source_event_kind, source_user_key, user_id, manual
                FROM watch_events
                ORDER BY occurred_at_ms
                """
            ).fetchall()
        self.assertEqual(
            [row["source_event_kind"] for row in rows],
            ["manual_scrobble", "manual_unscrobble"],
        )
        self.assertEqual({row["source"] for row in rows}, {"plex_manual_account"})
        self.assertEqual({row["source_user_key"] for row in rows}, {"42"})
        self.assertEqual({row["user_id"] for row in rows}, {user["id"]})
        self.assertEqual({row["manual"] for row in rows}, {1})

    def test_manual_observation_fails_closed_without_plex_identity(self) -> None:
        self.db.create_local_user(
            user_id="local-user",
            display_name="Local",
            password_hash="not-used",
        )

        recorded = record_manual_watch_observation(
            self.db,
            "movie-1",
            watched=True,
            user_id="local-user",
            token_source="server_plex_token",
            server_machine_id="server-1",
        )

        self.assertFalse(recorded)
        with self.db.connect() as conn:
            count = conn.execute("SELECT COUNT(*) AS c FROM watch_events").fetchone()
        self.assertEqual(count["c"], 0)


class PlexScrobbleClientTests(unittest.TestCase):
    def test_scrobble_and_unscrobble_endpoints(self) -> None:
        client = PlexClient("http://plex.test:32400", "secret-token")
        captured: list[dict[str, str]] = []

        def fake_request_empty(url: str, *, method: str = "PUT", timeout: int = 30) -> None:
            captured.append({"url": url, "method": method, "timeout": str(timeout)})

        with patch("projectionist.connectors.plex.request_empty", side_effect=fake_request_empty):
            client.scrobble("12345")
            client.unscrobble("12345")

        self.assertEqual(captured[0]["method"], "GET")
        self.assertIn("/:/scrobble?", captured[0]["url"])
        self.assertIn("key=12345", captured[0]["url"])
        self.assertIn("identifier=com.plexapp.plugins.library", captured[0]["url"])
        self.assertEqual(captured[1]["method"], "GET")
        self.assertIn("/:/unscrobble?", captured[1]["url"])


class WatchStateApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-watch-state-session-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "features": {"multi_user_enabled": False},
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
        self.client = TestClient(app_mod.app)
        self.db = jobs.get_job_manager().db
        self.db.upsert_library_item(
            {
                "rating_key": "rk-heat",
                "media_type": "movie",
                "title": "Heat",
                "year": 1995,
                "summary": "Test",
                "genres": [],
                "cast": [],
                "directors": [],
                "keywords": [],
                "view_count": 0,
            }
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        wait_for_watched_sync_tasks()
        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        os.environ.pop("PROJECTIONIST_SETUP_STATE", None)
        self._tmpdir.cleanup()

    def _enable_multi_user(self) -> None:
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )

    def test_api_mark_episode_scrobbles_episode_and_clears_continue_watching(self) -> None:
        from projectionist.library.continue_watching_progress import (
            apply_known_continue_watching,
            clear_continue_watching_progress_notes,
        )

        clear_continue_watching_progress_notes()
        show_id = self.db.upsert_library_item(
            {
                "rating_key": "show-tz",
                "media_type": "show",
                "title": "The Twilight Zone",
                "year": 1959,
                "summary": "Test",
                "genres": [],
                "cast": [],
                "directors": [],
                "keywords": [],
                "view_count": 0,
            }
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": "ep-s1e2",
                "season_number": 1,
                "episode_number": 2,
                "title": "Where Is Everybody?",
                "view_count": 0,
                "view_offset_ms": 180_000,
            }
        )
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            resp = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "ep-s1e2", "watched": True},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["media_type"], "episode")
        self.assertEqual(body["view_count"], 1)
        self.assertNotIn("plex_synced", body)
        self.assertNotIn("plex_reason", body)
        mock_scrobble.assert_called_once_with("ep-s1e2")
        me = self.client.get("/api/auth/me").json()["user"]["id"]
        from projectionist.library.member_progress import get_progress

        self.assertEqual(int((get_progress(self.db, me, "ep-s1e2") or {}).get("completed") or 0), 1)
        rail = apply_known_continue_watching(
            self.db,
            {
                "items": [
                    {
                        "title": "The Twilight Zone",
                        "rating_key": "show-tz",
                        "play_rating_key": "ep-s1e2",
                        "view_offset_ms": 180_000,
                        "resume_label": "S1E2 · 18% watched",
                    }
                ],
                "total": 1,
            },
            user_id=me,
        )
        self.assertEqual(rail["items"], [])
        clear_continue_watching_progress_notes()

    def test_api_mark_watched_updates_db_and_calls_plex(self) -> None:
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            resp = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["view_count"], 1)
        self.assertTrue(body["watched"])
        self.assertNotIn("plex_synced", body)
        self.assertNotIn("plex_reason", body)
        mock_scrobble.assert_called_once_with("rk-heat")

        with patch.object(PlexClient, "unscrobble") as mock_unscrobble:
            resp = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": False},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["view_count"], 0)
        mock_unscrobble.assert_called_once_with("rk-heat")

    def test_api_mark_watched_returns_fast_while_plex_is_slow(self) -> None:
        """Endpoint writes locally and returns immediately without waiting on Plex."""
        # Warm FastAPI's lazy route compilation on the freshly reloaded app so
        # coverage overhead during first-POST setup does not skew the timing check.
        self.client.post(
            "/api/library/items/watched",
            json={"rating_key": "__warmup__", "watched": False},
        )
        plex_started = threading.Event()
        release_plex = threading.Event()
        scrobbled: list[str] = []

        def slow_scrobble(_self, key: str) -> None:
            plex_started.set()
            release_plex.wait(timeout=3.0)
            scrobbled.append(key)

        with patch.object(PlexClient, "scrobble", new=slow_scrobble):
            started = time.perf_counter()
            resp = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            try:
                self.assertEqual(resp.status_code, 200, resp.text)
                body = resp.json()
                self.assertTrue(body["watched"])
                self.assertEqual(body["view_count"], 1)
                self.assertNotIn("plex_synced", body)
                # Response returned without waiting for slow_scrobble to finish.
                self.assertEqual(scrobbled, [])
                self.assertLess(elapsed_ms, 500.0)
                # Local DB is already truth before Plex completes.
                row = self.db.library_item_by_rating_key("rk-heat")
                self.assertEqual(int(row["view_count"] or 0), 1)
                self.assertTrue(plex_started.wait(timeout=2.0))
            finally:
                release_plex.set()
            wait_for_watched_sync_tasks()
        self.assertEqual(scrobbled, ["rk-heat"])

    def test_api_mark_watched_retries_once_and_records_activity_failure(self) -> None:
        """A failing Plex sync retries once, then records a retryable failure job."""
        from projectionist.web.jobs import get_job_manager

        with (
            patch.object(watch_state_mod, "PLEX_WATCHED_SYNC_RETRY_DELAY_S", 0.0),
            patch.object(
                PlexClient,
                "scrobble",
                side_effect=RuntimeError("plex timed out"),
            ) as mock_scrobble,
        ):
            resp = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(mock_scrobble.call_count, 2)
        failed_jobs = [
            job
            for job in get_job_manager().list_jobs()
            if job.job_type == "plex_watched_sync" and job.status == "failed"
        ]
        self.assertEqual(len(failed_jobs), 1)
        self.assertEqual(failed_jobs[0].summary.get("rating_key"), "rk-heat")
        self.assertTrue(failed_jobs[0].summary.get("watched"))

        # A subsequent successful sync clears the failure from Activity.
        with patch.object(PlexClient, "scrobble") as mock_ok:
            resp2 = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp2.status_code, 200, resp2.text)
        mock_ok.assert_called_once_with("rk-heat")
        remaining = [
            job
            for job in get_job_manager().list_jobs()
            if job.job_type == "plex_watched_sync" and job.status == "failed"
        ]
        self.assertEqual(remaining, [])

    def test_api_member_can_mark_watched(self) -> None:
        self._enable_multi_user()
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 10, "title": "Owner"},
        ):
            sign_in_plex_token(self.client, "owner-token")

        member_id = "plex-member-1"
        self.db.upsert_plex_user(
            user_id=member_id,
            display_name="Member",
            email="member@example.com",
            plex_user_id="88",
            role="member",
        )
        member_client = TestClient(self.app_mod.app)
        member_client.cookies.set(SESSION_COOKIE_NAME, create_session_token(member_id))
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            resp = member_client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["watched"])
        mock_scrobble.assert_called_once_with("rk-heat")

    def test_api_unauthenticated_forbidden_when_multi_user(self) -> None:
        self._enable_multi_user()
        anon_client = TestClient(self.app_mod.app)
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            resp = anon_client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
        self.assertEqual(resp.status_code, 401)
        mock_scrobble.assert_not_called()
        row = self.db.library_item_by_rating_key("rk-heat")
        self.assertEqual(int(row["view_count"] or 0), 0)

    def test_api_mark_watched_unknown_rating_key_returns_404(self) -> None:
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            resp = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "does-not-exist", "watched": True},
            )
        self.assertEqual(resp.status_code, 404, resp.text)
        mock_scrobble.assert_not_called()

    def test_api_legacy_guest_row_behaves_as_member(self) -> None:
        self._enable_multi_user()
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 10, "title": "Owner"},
        ):
            sign_in_plex_token(self.client, "owner-token")

        guest_id = "plex-guest-1"
        self.db.upsert_plex_user(
            user_id=guest_id,
            display_name="Guest",
            email="guest@example.com",
            plex_user_id="77",
            role="member",
        )
        guest_client = TestClient(self.app_mod.app)
        guest_client.cookies.set(SESSION_COOKIE_NAME, create_session_token(guest_id))
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            resp = guest_client.post(
                "/api/library/items/watched",
                json={"rating_key": "rk-heat", "watched": True},
            )
            wait_for_watched_sync_tasks()
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["watched"])
        mock_scrobble.assert_called_once_with("rk-heat")

    def test_sync_watched_to_plex_handles_errors(self) -> None:
        settings = Settings(
            plex_url="http://plex.test:32400",
            plex_token="tok",
            features=FeatureFlags(multi_user_enabled=False),
        )
        with patch.object(PlexClient, "scrobble", side_effect=RuntimeError("boom")):
            result = sync_watched_to_plex(
                self.db,
                settings,
                "rk-heat",
                watched=True,
                user_id=None,
            )
        self.assertFalse(result["plex_synced"])
        self.assertEqual(result["plex_reason"], "plex_error")

    def test_sync_watched_to_plex_not_configured(self) -> None:
        settings = Settings(
            plex_url="",
            plex_token="",
            features=FeatureFlags(multi_user_enabled=False),
        )
        with patch.object(PlexClient, "scrobble") as mock_scrobble:
            result = sync_watched_to_plex(
                self.db,
                settings,
                "rk-heat",
                watched=True,
                user_id=None,
            )
        self.assertFalse(result["plex_synced"])
        self.assertEqual(result["plex_reason"], "plex_not_configured")
        mock_scrobble.assert_not_called()


if __name__ == "__main__":
    unittest.main()
