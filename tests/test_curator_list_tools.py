"""The Curator sees and edits the same lists a member sees on /lists, and can
look inside Plex collections."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.agent.tools import ToolRegistry
from projectionist.config_store import FeatureFlags, Settings
from projectionist.connectors.plex_collections import PlexCollection, PlexCollectionItem
from projectionist.library.db import DEFAULT_LENS_ID, Database

MULTI = Settings(
    features=FeatureFlags(multi_user_enabled=True, agent_may_mutate_personal_data=True)
)
ITEMS = [
    {"title": "Title A", "media_type": "movie", "tmdb_id": 9001},
    {"title": "Title B: The Return!", "media_type": "movie", "tmdb_id": 9002},
]


class CuratorListToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for uid in ("m1", "m2"):
            self.db.create_local_user(
                user_id=uid, display_name=uid, password_hash="x", role="member"
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def registry(self, uid: str, settings: Settings = MULTI) -> ToolRegistry:
        return ToolRegistry(self.db, settings, DEFAULT_LENS_ID, user_id=uid, user_role="member")

    async def call(self, uid: str, tool: str, args: dict) -> dict:
        return json.loads(await self.registry(uid).execute(tool, args))

    async def make_list(self, uid: str, name: str = "Weekend Picks") -> str:
        created = await self.call(uid, "create_list", {"name": name, "items": ITEMS})
        return str(created["list"]["id"] if "list" in created else created["id"])

    async def test_get_list_returns_the_titles_the_curator_added(self) -> None:
        list_id = await self.make_list("m1")
        out = await self.call("m1", "get_list", {"list_name": "weekend"})
        self.assertEqual(out["id"], list_id)
        self.assertEqual([i["title"] for i in out["items"]], ["Title A", "Title B: The Return!"])
        self.assertTrue(out["can_edit"])

    def own(self, count: int, year: int = 1955, start: int = 1) -> None:
        self.db.upsert_library_items(
            [
                {
                    "rating_key": f"rk-{year}-{n}",
                    "tmdb_id": year * 1000 + n,
                    "media_type": "movie",
                    "title": f"Example {year} {n:03d}",
                    "year": year,
                    "genres": ["Horror"],
                }
                for n in range(start, start + count)
            ]
        )

    async def test_a_list_from_the_library_holds_every_match(self) -> None:
        self.own(130)
        self.own(5, year=1999)
        out = await self.call(
            "m1",
            "create_list",
            {"name": "Fifties", "from_library": {"genres": "Horror", "year_from": 1950, "year_to": 1959}},
        )
        self.assertEqual((out["items_added"], out["library_matched"]), (130, 130))
        self.assertLess(len(out["items"]), 30, "the model gets a sample, not 130 rows")
        opened = await self.call("m1", "get_list", {"list_name": "Fifties"})
        self.assertEqual(opened["item_count"], 130)
        # Topping it up adds only what is new.
        self.own(3, start=131)
        more = await self.call(
            "m1", "add_to_list", {"list_name": "Fifties", "from_library": {"year_from": 1950, "year_to": 1959}}
        )
        self.assertEqual((more["items_added"], more["already_on_list"]), (3, 130))

    async def test_a_list_too_long_to_finish_says_so(self) -> None:
        from unittest.mock import patch

        self.own(130)
        with patch("projectionist.agent.tools.lists.MAX_LIBRARY_ITEMS", 100):
            out = await self.call("m1", "create_list", {"name": "Big", "from_library": {"genres": "Horror"}})
        self.assertEqual((out["items_added"], out["library_matched"]), (100, 130))
        self.assertIn("Not complete", out["note"])

    async def test_a_filter_switched_off_is_not_a_filter(self) -> None:
        self.own(3)
        out = await self.call("m1", "create_list", {"name": "All", "from_library": {"unwatched_only": False}})
        self.assertIn("at least one filter", str(out))

    async def test_a_library_filter_that_matches_nothing_makes_no_list(self) -> None:
        out = await self.call("m1", "create_list", {"name": "Empty", "from_library": {"genres": "Horror"}})
        self.assertIn("error", out)
        out = await self.call("m1", "create_list", {"name": "Everything", "from_library": {}})
        self.assertIn("error", out)
        self.assertEqual((await self.call("m1", "list_lists", {}))["count"], 0)

    async def test_household_collection_is_visible_to_other_members(self) -> None:
        list_id = await self.make_list("m1", "Household Classics")
        self.db.set_curated_list_visibility(list_id, user_id="m1", visibility="published")
        listed = await self.call("m2", "list_lists", {})
        self.assertIn(list_id, [row["id"] for row in listed["items"]])
        opened = await self.call("m2", "get_list", {"list_name": "Household Classics"})
        self.assertEqual(len(opened["items"]), 2)
        self.assertFalse(opened["can_edit"])

    async def test_private_lists_stay_private(self) -> None:
        await self.make_list("m1", "Private Shelf")
        listed = await self.call("m2", "list_lists", {})
        self.assertNotIn("Private Shelf", [row["name"] for row in listed["items"]])
        opened = await self.call("m2", "get_list", {"list_name": "Private Shelf"})
        self.assertIn("error", opened)

    async def test_editor_share_lets_the_curator_add_and_remove(self) -> None:
        list_id = await self.make_list("m1", "Shared Shelf")
        self.db.upsert_curated_list_share(list_id, member_id="m2", can_edit=True)
        added = await self.call(
            "m2",
            "add_to_list",
            {
                "list_name": "Shared Shelf",
                "title": "Title C",
                "tmdb_id": 9003,
                "media_type": "movie",
            },
        )
        self.assertEqual(added.get("list_id"), list_id, added)
        removed = await self.call(
            "m2", "remove_from_list", {"list_id": list_id, "title": "title b the return"}
        )
        self.assertTrue(removed["removed"], removed)
        titles = [
            i["title"] for i in self.db.get_curated_list_by_id(list_id, include_items=True)["items"]
        ]
        self.assertEqual(titles, ["Title A", "Title C"])

    async def test_view_only_share_refuses_edits(self) -> None:
        list_id = await self.make_list("m1", "Look Only")
        self.db.upsert_curated_list_share(list_id, member_id="m2", can_edit=False)
        out = await self.call("m2", "remove_from_list", {"list_id": list_id, "title": "Title A"})
        self.assertIn("error", out)
        self.assertEqual(
            len(self.db.get_curated_list_by_id(list_id, include_items=True)["items"]), 2
        )

    async def test_add_to_list_does_not_duplicate(self) -> None:
        list_id = await self.make_list("m1")
        out = await self.call(
            "m1",
            "add_to_list",
            {"list_id": list_id, "title": "Title A", "tmdb_id": 9001, "media_type": "movie"},
        )
        self.assertIn("already on this list", out["error"])


class PlexCollectionToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        self.db.upsert_library_item(
            {
                "rating_key": "rk1",
                "media_type": "movie",
                "title": "Title A",
                "year": 1956,
                "tmdb_id": 9001,
            }
        )
        self.settings = Settings(
            plex_url="http://plex.invalid:32400",
            plex_token="placeholder",
            plex_movie_section="1",
            plex_tv_section="2",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    async def test_lists_both_sections_and_opens_a_collection_by_partial_name(self) -> None:
        collections = {
            "1": [
                PlexCollection(
                    rating_key="c1",
                    title="Example Monster Collection",
                    section_id="1",
                    media_type="movie",
                )
            ],
            "2": [
                PlexCollection(
                    rating_key="c2", title="Cooking Competition", section_id="2", media_type="show"
                )
            ],
        }
        registry = ToolRegistry(self.db, self.settings, DEFAULT_LENS_ID)
        with (
            patch(
                "projectionist.agent.tools.plex.plex_collections_configuration_error",
                return_value=None,
            ),
            patch(
                "projectionist.connectors.plex_collections.list_collections",
                side_effect=lambda _client, section: collections[section],
            ),
            patch(
                "projectionist.connectors.plex_collections.list_collection_items",
                return_value=[
                    PlexCollectionItem(rating_key="rk1", title="Title A", media_type="movie"),
                    PlexCollectionItem(rating_key="rk9", title="Not Synced", media_type="movie"),
                ],
            ),
        ):
            listed = json.loads(await registry.execute("list_plex_collections", {}))
            self.assertEqual(
                sorted(row["title"] for row in listed["items"]),
                ["Cooking Competition", "Example Monster Collection"],
            )
            opened = json.loads(
                await registry.execute(
                    "get_plex_collection_items", {"collection": "example monster"}
                )
            )
        self.assertEqual(opened["collection"], "Example Monster Collection")
        first = opened["items"][0]
        self.assertEqual(
            (first["title"], first["year"], first["in_library"]), ("Title A", 1956, True)
        )
        self.assertFalse(opened["items"][1]["in_library"])


if __name__ == "__main__":
    unittest.main()
