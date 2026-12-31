"""The curator tells each member about their own watching, never someone else's.

``library_items.view_count`` and friends mirror the Plex account behind the server
token: the owner's. Any other member must be answered from their own plays.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from projectionist.agent.tools import ToolRegistry
from projectionist.config_store import FeatureFlags, Settings
from projectionist.library.db import DEFAULT_LENS_ID, Database
from projectionist.library.member_library import member_library
from projectionist.library.member_progress import mark_watched, record_progress

MULTI = Settings(features=FeatureFlags(multi_user_enabled=True))
HOUR = 3_600_000
NOW = int(time.time())


def movie(key: str, title: str, tmdb: int, **over) -> dict:
    return {
        "rating_key": key,
        "media_type": "movie",
        "title": title,
        "year": 1990,
        "tmdb_id": tmdb,
        "genres": ["Drama"],
        "directors": ["Director One"],
        "runtime_minutes": 100,
        "duration_ms": 2 * HOUR,
        "vote_average": 8.0,
        **over,
    }


class OwnHistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for uid, role in (("boss", "owner"), ("ann", "member"), ("new", "member")):
            self.db.create_local_user(user_id=uid, display_name=uid, password_hash="x", role=role)
        self.db.upsert_library_items(
            [
                movie("m-owner", "Owner Film", 101, view_count=3, last_viewed_at=NOW - 86400),
                movie("m-ann", "Ann Film", 102),
                movie("m-half", "Half Film", 103, view_offset_ms=HOUR, last_viewed_at=NOW - 3600),
                movie("m-none", "Nobody Film", 104),
                {
                    "rating_key": "s-1",
                    "media_type": "show",
                    "title": "Some Show",
                    "year": 2001,
                    "tmdb_id": 201,
                    "genres": ["Comedy"],
                    "view_count": 3,
                    "last_viewed_at": NOW - 7200,
                    "total_episode_count": 4,
                    "unwatched_episode_count": 1,
                },
            ]
        )
        with self.db.connect() as conn:
            show = conn.execute("SELECT id FROM library_items WHERE rating_key = 's-1'").fetchone()["id"]
            conn.executemany(
                "INSERT INTO library_episodes (show_item_id, rating_key, season_number, episode_number,"
                " title, view_count, view_offset_ms, last_viewed_at) VALUES (?, ?, 1, ?, ?, ?, ?, ?)",
                [
                    (show, "e-1", 1, "One", 1, 0, NOW - 9000),
                    (show, "e-2", 2, "Two", 1, 0, NOW - 8000),
                    (show, "e-3", 3, "Three", 1, 0, NOW - 7200),
                    (show, "e-4", 4, "Four", 0, 600_000, NOW - 7000),
                ],
            )
        mark_watched(self.db, "ann", "m-ann", watched=True)
        mark_watched(self.db, "ann", "e-1", watched=True)
        record_progress(self.db, "ann", "m-none", HOUR // 2, 2 * HOUR)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def registry(self, uid: str) -> ToolRegistry:
        role = "owner" if uid == "boss" else "member"
        return ToolRegistry(self.db, MULTI, DEFAULT_LENS_ID, user_id=uid, user_role=role)

    async def call(self, uid: str, tool: str, **args) -> dict:
        return json.loads(await self.registry(uid).execute(tool, args))

    async def titles(self, uid: str, **args) -> set:
        out = await self.call(uid, "query_library", limit=50, **args)
        return {item["title"] for item in out["items"]}

    async def test_a_new_member_has_watched_nothing(self) -> None:
        out = await self.call("new", "analyze_watch_patterns")
        self.assertEqual(out["total_completed_units"], 0)
        self.assertEqual(out["unwatched_count"], 5)
        self.assertEqual(await self.titles("new", watched_only=True), set())
        self.assertEqual(len(await self.titles("new", unwatched_only=True)), 5)

    async def test_the_owner_keeps_their_own_plex_marks(self) -> None:
        out = await self.call("boss", "analyze_watch_patterns")
        self.assertEqual(out["movie_completed_watches"], 3)
        self.assertEqual(out["episode_completed_plays"], 3)
        self.assertEqual(await self.titles("boss", min_view_count=1), {"Owner Film", "Some Show"})

    async def test_a_member_is_told_their_own_plays(self) -> None:
        self.assertEqual(await self.titles("ann", min_view_count=1), {"Ann Film", "Some Show"})
        out = await self.call("ann", "analyze_watch_patterns")
        self.assertEqual((out["movie_completed_watches"], out["episode_completed_plays"]), (1, 1))

    async def test_last_watched_order_is_the_members(self) -> None:
        out = await self.call("ann", "query_library", sort="last_viewed_at", media_type="movie", limit=1)
        self.assertIn(out["items"][0]["title"], {"Ann Film", "Nobody Film"})
        out = await self.call("boss", "query_library", sort="last_viewed_at", media_type="movie", limit=1)
        self.assertEqual(out["items"][0]["title"], "Half Film")

    async def test_each_title_carries_the_members_own_state(self) -> None:
        out = await self.call("ann", "query_library", limit=50)
        by = {item["title"]: item for item in out["items"]}
        self.assertEqual((by["Owner Film"]["view_count"], by["Owner Film"]["watch_state"]), (0, "unwatched"))
        self.assertEqual((by["Ann Film"]["view_count"], by["Ann Film"]["watch_state"]), (1, "watched"))
        self.assertEqual(by["Nobody Film"]["watch_state"], "partial")
        self.assertEqual(by["Half Film"]["watch_state"], "unwatched")
        self.assertEqual(by["Some Show"]["watched_episode_count"], 1)
        self.assertEqual(by["Some Show"]["unwatched_episode_count"], 3)

    async def test_cards_carry_the_members_own_state(self) -> None:
        for tool, args in (
            ("query_library", {"limit": 50}),
            ("search_library", {"query": "Owner Film"}),
            ("get_title_detail", {"tmdb_id": 101, "media_type": "movie"}),
            ("explore_genre", {"genre": "Drama", "include_missing": False}),
        ):
            registry = self.registry("new")
            await registry.execute(tool, args)
            self.assertTrue(registry.cards, tool)
            for card in registry.cards:
                self.assertEqual((card.view_count, card.view_offset_ms or 0), (0, 0), (tool, card.title))
                if card.media_type == "show":
                    self.assertEqual(card.unwatched_episode_count, card.total_episode_count)

    async def test_show_progress_is_the_members(self) -> None:
        for uid, seen in (("boss", 3), ("ann", 1), ("new", 0)):
            for group in ("show", "season"):
                out = await self.call(uid, "summarize_tv_progress", group_by=group)
                self.assertEqual(out["buckets"][0]["watched_episodes"], seen, (uid, group))
        out = await self.call("ann", "query_tv_episodes", show="Some Show", unwatched_only=True)
        self.assertEqual([i["episode_number"] for i in out["items"]], [2, 3, 4])

    async def test_continue_watching_is_the_members(self) -> None:
        out = await self.call("new", "what_to_watch_tonight")
        self.assertEqual(out["continue"], [])
        out = await self.call("ann", "what_to_watch_tonight")
        self.assertNotIn("e-4", json.dumps(out))

    async def test_picks_leave_out_only_what_this_member_watched(self) -> None:
        def names(out: dict) -> set:
            return {item["title"] for item in out["items"]}

        self.assertIn("Owner Film", names(await self.call("new", "get_tonight_picks", limit=20)))
        self.assertNotIn("Ann Film", names(await self.call("ann", "get_tonight_picks", limit=20)))
        self.assertNotIn("Owner Film", names(await self.call("boss", "get_tonight_picks", limit=20)))

    async def test_the_overview_does_not_count_someone_elses_shows(self) -> None:
        from projectionist.agent.tools.prompt import member_overview

        self.assertEqual((await self.call("new", "get_library_overview"))["in_progress_shows"], 0)
        self.assertEqual((await self.call("ann", "get_library_overview"))["in_progress_shows"], 1)
        self.assertEqual(member_overview(self.db, MULTI, "new")["unwatched_movies"], 4)
        self.assertEqual((await self.call("boss", "get_library_overview"))["unwatched_movies"], 3)

    async def test_no_lookup_tells_a_member_what_the_owner_watched(self) -> None:
        """Every read tool, for a member who has played nothing."""
        calls = {
            "query_library": {"limit": 50},
            "search_library": {"query": "Film"},
            "get_title_detail": {"tmdb_id": 101, "media_type": "movie"},
            "get_todays_anniversaries": {},
            "get_library_snapshot": {},
            "suggest_double_feature": {},
            "quick_pick_roulette": {},
            "get_for_you": {},
            "find_similar_titles": {"title": "Owner Film"},
            "summarize_library": {"group_by": "genre"},
        }
        marks = {
            "view_count", "view_offset_ms", "last_viewed_at", "watched_episode_count",
            "completed_watches", "rewatch_count", "plex_played_event_count", "watch_progress_percent",
        }

        def walk(value, where):
            if isinstance(value, list):
                for item in value:
                    walk(item, where)
            elif isinstance(value, dict):
                for key, item in value.items():
                    if key in marks:
                        self.assertFalse(item, (where, value.get("title"), key))
                    if key == "watch_state":
                        self.assertEqual(item, "unwatched", (where, value.get("title")))
                    walk(item, where)

        for tool, args in calls.items():
            walk(await self.call("new", tool, **args), tool)

    async def test_marking_unwatched_beats_an_older_finish(self) -> None:
        mark_watched(self.db, "ann", "m-ann", watched=False)
        self.assertNotIn("Ann Film", await self.titles("ann", min_view_count=1))

    def test_a_second_owner_does_not_inherit_the_marks(self) -> None:
        self.db.create_local_user(user_id="boss2", display_name="boss2", password_hash="x", role="owner")
        with member_library(self.db, "boss2").connect() as conn:
            seen = conn.execute("SELECT COUNT(*) AS n FROM library_items WHERE view_count > 0").fetchone()["n"]
        self.assertEqual(seen, 0)

    def test_the_members_view_cannot_be_written_through(self) -> None:
        with self.assertRaises(PermissionError):
            with member_library(self.db, "ann").connect() as conn:
                conn.execute("UPDATE library_items SET view_count = 0")
        with self.db.connect() as conn:
            row = conn.execute("SELECT view_count FROM library_items WHERE rating_key = 'm-owner'").fetchone()
        self.assertEqual(row["view_count"], 3)

    def test_the_members_view_has_every_library_column(self) -> None:
        for table in ("library_items", "library_episodes"):
            with self.db.connect() as conn:
                want = conn.execute(f"SELECT * FROM {table} LIMIT 1").fetchone().keys()
            with member_library(self.db, "ann").connect() as conn:
                got = conn.execute(f"SELECT * FROM {table} LIMIT 1").fetchone().keys()
            self.assertEqual(list(got), list(want))


if __name__ == "__main__":
    unittest.main()
