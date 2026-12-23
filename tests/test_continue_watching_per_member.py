"""Continue Watching, resume and next episode are per member, never household-wide.

docs/roadmap/accepted/2026-12-02-continue-watching-per-member.md
"""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.library.db import Database
from projectionist.library.member_progress import (
    in_progress,
    record_progress,
    resume_offset_ms,
    sync_from_watch_sessions,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


def _seed_titles(db: Database) -> None:
    db.upsert_library_item(
        {
            "rating_key": "movie-1",
            "media_type": "movie",
            "title": "Example Film",
            "year": 2001,
            "tmdb_id": 910001,
            "duration_ms": 6_000_000,
            # A household-wide offset from Plex. It must never reach a member.
            "view_offset_ms": 2_400_000,
        }
    )
    show_id = db.upsert_library_item(
        {
            "rating_key": "show-1",
            "media_type": "show",
            "title": "Example Show",
            "year": 2010,
            "total_episode_count": 3,
            "unwatched_episode_count": 3,
        }
    )
    for number in (1, 2, 3):
        db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": f"ep-{number}",
                "season_number": 1,
                "episode_number": number,
                "title": f"Episode {number}",
                "duration_ms": 1_800_000,
                "view_offset_ms": 900_000 if number == 2 else 0,
            }
        )


class MemberProgressUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "t.db")
        _seed_titles(self.db)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_one_members_viewing_never_reaches_another(self) -> None:
        from projectionist.library.feeds import feed_continue_watching
        from projectionist.library.playback import resolve_playable_item

        record_progress(self.db, "a", "movie-1", 1_200_000, 6_000_000)
        record_progress(self.db, "a", "ep-2", 600_000, 1_800_000)

        a_rail = feed_continue_watching(self.db, user_id="a", limit=12)
        b_rail = feed_continue_watching(self.db, user_id="b", limit=12)
        self.assertEqual({i["rating_key"] for i in a_rail["items"]}, {"movie-1", "show-1"})
        self.assertEqual(b_rail["items"], [])
        # No member: nothing, not the household offsets.
        self.assertEqual(feed_continue_watching(self.db, limit=12)["items"], [])

        self.assertEqual(resolve_playable_item(self.db, "movie-1", user_id="a")["view_offset_ms"], 1_200_000)
        self.assertEqual(resolve_playable_item(self.db, "movie-1", user_id="b")["view_offset_ms"], 0)
        self.assertEqual(resolve_playable_item(self.db, "show-1", user_id="a")["rating_key"], "ep-2")
        self.assertEqual(resolve_playable_item(self.db, "show-1", user_id="b")["rating_key"], "ep-1")

    def test_finishing_removes_it_and_moves_to_the_next_episode(self) -> None:
        from projectionist.library.playback import resolve_playable_item

        record_progress(self.db, "a", "ep-2", 1_750_000, 1_800_000)
        self.assertEqual(in_progress(self.db, "a"), [])
        self.assertEqual(resume_offset_ms(self.db, "a", "ep-2"), 0)
        self.assertEqual(resolve_playable_item(self.db, "show-1", user_id="a")["rating_key"], "ep-3")

    def test_unwatched_survives_the_next_session_sync(self) -> None:
        from projectionist.library.member_progress import mark_watched

        with self.db.connect() as conn:
            conn.execute("INSERT INTO users (id, display_name, role, created_at) VALUES ('a', 'A', 'member', 0)")
            conn.execute(
                """
                INSERT INTO watch_events (id, source, source_event_kind, server_machine_id, source_user_key,
                    rating_key, media_type, occurred_at_ms, payload_hash, ingested_at)
                VALUES ('e1', 'plex', 'stop', 'srv', 'k', 'movie-1', 'movie', 1, 'h', 0)
                """
            )
            conn.execute(
                """
                INSERT INTO watch_sessions (id, user_id, source_user_key, rating_key, media_type, started_at_ms,
                    ended_at_ms, max_progress_ms, duration_ms, first_event_id, last_event_id,
                    algorithm_version, created_at, updated_at)
                VALUES ('s1', 'a', 'k', 'movie-1', 'movie', 1000, 2000, 900000, 6000000, 'e1', 'e1', 1, 0, 0)
                """
            )
        sync_from_watch_sessions(self.db)
        self.assertEqual(resume_offset_ms(self.db, "a", "movie-1"), 900_000)
        mark_watched(self.db, "a", "movie-1", watched=False)
        sync_from_watch_sessions(self.db)
        self.assertEqual(resume_offset_ms(self.db, "a", "movie-1"), 0)
        self.assertEqual(in_progress(self.db, "a"), [])

    def test_plex_shelf_does_not_bring_back_a_title_the_member_finished(self) -> None:
        from projectionist.connectors.plex import PlexOnDeckItem
        from projectionist.library.feeds import feed_continue_watching

        record_progress(self.db, "a", "movie-1", 5_900_000, 6_000_000)

        class OwnPlex:
            def on_deck(self, *, limit: int = 20):
                del limit
                return [PlexOnDeckItem(rating_key="movie-1", media_type="movie", title="Example Film",
                                       view_offset_ms=1_000_000, duration_ms=6_000_000)]

        rail = feed_continue_watching(self.db, user_id="a", limit=12, plex_client=OwnPlex())
        self.assertEqual(rail["items"], [])

    def test_progress_notes_are_per_member(self) -> None:
        from projectionist.library.continue_watching_progress import (
            apply_known_continue_watching,
            clear_continue_watching_progress_notes,
            note_playback_progress,
            notes_for_db,
        )

        clear_continue_watching_progress_notes()
        try:
            note_playback_progress(self.db, "movie-1", 600_000, 6_000_000, user_id="a")
            note_playback_progress(self.db, "movie-1", 600_000, 6_000_000)  # no member: ignored
            self.assertEqual(len(notes_for_db(self.db, "a")), 1)
            self.assertEqual(notes_for_db(self.db, "b"), [])
            empty = {"items": [], "total": 0}
            self.assertEqual(apply_known_continue_watching(self.db, dict(empty), user_id="b")["items"], [])
            self.assertEqual(len(apply_known_continue_watching(self.db, dict(empty), user_id="a")["items"]), 1)
        finally:
            clear_continue_watching_progress_notes()

    def test_sync_takes_only_attributed_sessions_and_is_idempotent(self) -> None:
        with self.db.connect() as conn:
            conn.execute("INSERT INTO users (id, display_name, role, created_at) VALUES ('a', 'A', 'member', 0)")
            for event_id in ("e1", "e2"):
                conn.execute(
                    """
                    INSERT INTO watch_events (id, source, source_event_kind, server_machine_id, source_user_key,
                        rating_key, media_type, occurred_at_ms, payload_hash, ingested_at)
                    VALUES (?, 'plex', 'stop', 'srv', 'k', 'movie-1', 'movie', 1, ?, 0)
                    """,
                    (event_id, event_id),
                )
            for session_id, user_id in (("s1", "a"), ("s2", None)):
                conn.execute(
                    """
                    INSERT INTO watch_sessions (id, user_id, source_user_key, rating_key, media_type,
                        started_at_ms, ended_at_ms, max_progress_ms, duration_ms, first_event_id,
                        last_event_id, algorithm_version, created_at, updated_at)
                    VALUES (?, ?, 'k', 'movie-1', 'movie', 1000, 2000, 300000, 6000000, 'e1', 'e2', 1, 0, 0)
                    """,
                    (session_id, user_id),
                )
        self.assertEqual(sync_from_watch_sessions(self.db), 1)
        self.assertEqual(sync_from_watch_sessions(self.db), 1)
        with self.db.connect() as conn:
            rows = conn.execute("SELECT user_id, offset_ms FROM user_title_progress").fetchall()
        self.assertEqual([(r["user_id"], r["offset_ms"]) for r in rows], [("a", 300000)])

    def test_newer_in_app_progress_wins_over_an_older_session(self) -> None:
        record_progress(self.db, "a", "movie-1", 900_000, 6_000_000, now=10_000)
        with self.db.connect() as conn:
            conn.execute("INSERT INTO users (id, display_name, role, created_at) VALUES ('a', 'A', 'member', 0)")
            conn.execute(
                """
                INSERT INTO watch_events (id, source, source_event_kind, server_machine_id, source_user_key,
                    rating_key, media_type, occurred_at_ms, payload_hash, ingested_at)
                VALUES ('e1', 'plex', 'stop', 'srv', 'k', 'movie-1', 'movie', 1, 'h', 0)
                """
            )
            conn.execute(
                """
                INSERT INTO watch_sessions (id, user_id, source_user_key, rating_key, media_type, started_at_ms,
                    ended_at_ms, max_progress_ms, duration_ms, first_event_id, last_event_id,
                    algorithm_version, created_at, updated_at)
                VALUES ('s1', 'a', 'k', 'movie-1', 'movie', 1000, 2000, 100000, 6000000, 'e1', 'e1', 1, 0, 0)
                """
            )
        sync_from_watch_sessions(self.db)
        self.assertEqual(resume_offset_ms(self.db, "a", "movie-1"), 900_000)


class MemberProgressApiTests(unittest.TestCase):
    """Two signed-in members: B sees none of A's viewing anywhere."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-per-member-progress-secret-value"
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
        from projectionist.library.explore_hub import invalidate_explore_hub_cache

        invalidate_explore_hub_cache()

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

    def _login_as(self, plex_id: int, title: str) -> str:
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
        return self.client.get("/api/auth/me").json()["user"]["id"]

    def test_member_b_sees_none_of_member_as_viewing(self) -> None:
        from projectionist.library.playback import update_local_view_offset
        from projectionist.web.jobs import get_job_manager

        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True, "seerr_enabled": False},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        db = get_job_manager().db
        _seed_titles(db)

        a_id = self._login_as(101, "alpha")
        update_local_view_offset(db, "movie-1", 1_200_000, 6_000_000, user_id=a_id)
        update_local_view_offset(db, "ep-2", 600_000, 1_800_000, user_id=a_id)

        def views() -> dict:
            cw = self.client.get("/api/library/feeds/continue-watching").json()
            hub = self.client.get("/api/library/feeds/hub", params={"refresh": True}).json()
            title = self.client.get("/api/title/movie/910001").json()
            return {
                "cw": {i["rating_key"] for i in cw.get("items") or []},
                "hub": {i["rating_key"] for i in ((hub.get("rails") or {}).get("continue_watching") or {}).get("items") or []},
                "title_offset": int((title.get("item") or title).get("view_offset_ms") or 0),
            }

        a_views = views()
        self.assertEqual(a_views["cw"], {"movie-1", "show-1"})
        self.assertEqual(a_views["hub"], {"movie-1", "show-1"})
        self.assertEqual(a_views["title_offset"], 1_200_000)

        self.client.cookies.clear()
        self._login_as(202, "bravo")
        b_views = views()
        self.assertEqual(b_views["cw"], set())
        self.assertEqual(b_views["hub"], set())
        self.assertEqual(b_views["title_offset"], 0)


if __name__ == "__main__":
    unittest.main()
