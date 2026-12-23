"""Courses: modules and notes on list items, Curator tools, syllabus by module,
and the member's own progress on course titles."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from projectionist.agent.tools import ToolRegistry
from projectionist.config_store import FeatureFlags, Settings
from projectionist.library import member_progress
from projectionist.library.db import DEFAULT_LENS_ID, Database
from projectionist.syllabus import build_syllabus_for_course
from projectionist.web.lists_helpers import enrich_curated_lists

MULTI = Settings(features=FeatureFlags(multi_user_enabled=True, agent_may_mutate_personal_data=True))

COURSE_ITEMS = [
    {"title": "Title A", "media_type": "movie", "tmdb_id": 9001, "group_title": "Module 1: Origins",
     "group_subtitle": "Where it began", "note": "**Watch for** the opening."},
    {"title": "Title B", "media_type": "movie", "tmdb_id": 9002, "group_title": "Module 1: Origins",
     "note": "The sequel."},
    {"title": "Title C", "media_type": "movie", "tmdb_id": 9003, "group_title": "Module 2: Revival",
     "note": "A return."},
]


class _Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for uid in ("m1", "m2"):
            self.db.create_local_user(user_id=uid, display_name=uid, password_hash="x", role="member")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def registry(self, uid: str) -> ToolRegistry:
        return ToolRegistry(self.db, MULTI, DEFAULT_LENS_ID, user_id=uid, user_role="member")

    async def make_course(self, uid: str = "m1") -> str:
        created = json.loads(
            await self.registry(uid).execute(
                "create_list", {"name": "Example Course", "list_kind": "course", "items": COURSE_ITEMS}
            )
        )
        return str(created["list"]["id"] if "list" in created else created["id"])


class CourseDataTests(_Base):
    async def test_create_list_stores_modules_and_notes(self) -> None:
        list_id = await self.make_course()
        detail = self.db.get_curated_list_by_id(list_id, include_items=True)
        items = detail["items"]
        self.assertEqual([i["group_title"] for i in items],
                         ["Module 1: Origins", "Module 1: Origins", "Module 2: Revival"])
        self.assertEqual(items[0]["group_subtitle"], "Where it began")
        self.assertEqual(items[0]["note"], "**Watch for** the opening.")

    async def test_update_list_item_changes_note_and_module(self) -> None:
        list_id = await self.make_course()
        out = json.loads(
            await self.registry("m1").execute(
                "update_list_item",
                {"list_id": list_id, "title": "Title C", "note": "Took away: pacing.",
                 "group_title": "Module 3: Legacy"},
            )
        )
        self.assertEqual(out["item"]["note"], "Took away: pacing.")
        self.assertEqual(out["item"]["group_title"], "Module 3: Legacy")

    async def test_update_list_item_refuses_another_members_private_course(self) -> None:
        list_id = await self.make_course("m1")
        out = json.loads(
            await self.registry("m2").execute(
                "update_list_item", {"list_id": list_id, "title": "Title A", "note": "nope"}
            )
        )
        self.assertIn("error", out)
        detail = self.db.get_curated_list_by_id(list_id, include_items=True)
        self.assertEqual(detail["items"][0]["note"], "**Watch for** the opening.")

    async def test_copy_keeps_modules(self) -> None:
        list_id = await self.make_course()
        copied, _ = self.db.copy_curated_list_for_user(list_id, target_user_id="m2")
        detail = self.db.get_curated_list_by_id(str(copied["id"]), include_items=True)
        self.assertEqual(detail["items"][2]["group_title"], "Module 2: Revival")


class SyllabusTests(_Base):
    async def test_private_course_sessions_follow_modules(self) -> None:
        list_id = await self.make_course("m1")
        built = build_syllabus_for_course(self.db, user_id="m1", list_id=list_id)
        titles = [s["title"] for s in built["sessions"]]
        self.assertEqual(titles, ["Module 1: Origins", "Module 2: Revival"])
        self.assertEqual(len(built["sessions"][0]["item_ids"]), 2)

    async def test_other_member_cannot_build_private_course(self) -> None:
        list_id = await self.make_course("m1")
        with self.assertRaises(ValueError):
            build_syllabus_for_course(self.db, user_id="m2", list_id=list_id)

    async def test_reorganized_course_rebuilds_unstudied_sessions(self) -> None:
        list_id = await self.make_course("m1")
        build_syllabus_for_course(self.db, user_id="m1", list_id=list_id)
        await self.registry("m1").execute(
            "update_list_item", {"list_id": list_id, "title": "Title B", "group_title": "Module 2: Revival"}
        )
        rebuilt = build_syllabus_for_course(self.db, user_id="m1", list_id=list_id)
        self.assertEqual([len(s["item_ids"]) for s in rebuilt["sessions"]], [1, 2])


class CourseProgressTests(_Base):
    async def test_progress_is_the_viewers_own(self) -> None:
        list_id = await self.make_course("m1")
        for n, key in ((9001, "rk-a"), (9002, "rk-b")):
            self.db.upsert_library_item(
                {"rating_key": key, "media_type": "movie", "title": f"T{n}", "tmdb_id": n,
                 "runtime_minutes": 100}
            )
        member_progress.mark_watched(self.db, "m1", "rk-a", watched=True)
        member_progress.record_progress(self.db, "m1", "rk-b", 600_000, 6_000_000)
        member_progress.mark_watched(self.db, "m2", "rk-b", watched=True)
        raw = self.db.get_curated_list_by_id(list_id, include_items=True)

        mine = enrich_curated_lists(self.db, [raw], user=SimpleNamespace(id="m1", role="member"),
                                    settings=MULTI, include_items=True)[0]
        states = [i["watch_state"] for i in mine["items"]]
        self.assertEqual(states, ["watched", "in_progress", "unwatched"])
        self.assertEqual(mine["watched_count"], 1)
        self.assertEqual(mine["next_item_id"], mine["items"][1]["id"])
        self.assertEqual(mine["items"][1]["view_offset_ms"], 600_000)

        # The list index (no items) still carries the next title for Continue.
        raw = self.db.get_curated_list_by_id(list_id, include_items=True)
        index = enrich_curated_lists(self.db, [raw], user=SimpleNamespace(id="m1", role="member"),
                                     settings=MULTI, include_items=False)[0]
        self.assertNotIn("items", index)
        self.assertEqual(index["next_item"]["id"], mine["items"][1]["id"])
        self.assertEqual(index["next_item"]["rating_key"], "rk-b")
        self.assertEqual(index["next_item"]["watch_state"], "in_progress")
        self.assertEqual(index["next_item"]["view_offset_ms"], 600_000)

        raw = self.db.get_curated_list_by_id(list_id, include_items=True)
        theirs = enrich_curated_lists(self.db, [raw], user=SimpleNamespace(id="m2", role="member"),
                                      settings=MULTI, include_items=True)[0]
        self.assertEqual([i["watch_state"] for i in theirs["items"]], ["unwatched", "watched", "unwatched"])


if __name__ == "__main__":
    unittest.main()
