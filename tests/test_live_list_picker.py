"""Admin → Live picker: every list the owner can see, grouped, with counts."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.library.db import Database
from projectionist.live_channels.craft import build_craft_options, refresh_list_rows


def _item(db: Database, list_id: str, owner: str, n: int, media_type: str) -> None:
    db.add_curated_list_item(
        item_id=f"{list_id}-{n}",
        list_id=list_id,
        user_id=owner,
        tmdb_id=9000 + n,
        tvdb_id=None,
        media_type=media_type,
        title=f"Title {n}",
        skip_owner_check=True,
    )


class LivePickerListTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        db = self.db
        with db.connect() as conn:
            for uid in ("owner", "member", "other"):
                conn.execute(
                    "INSERT INTO users (id, display_name, role, created_at) VALUES (?, ?, 'member', 0)",
                    (uid, uid.title()),
                )
        db.create_curated_list(list_id="mine-1", user_id="owner", name="Nights")
        _item(db, "mine-1", "owner", 1, "movie")
        _item(db, "mine-1", "owner", 2, "show")
        db.create_curated_list(list_id="other-nights", user_id="other", name="Nights")
        db.upsert_curated_list_share("other-nights", member_id="owner")
        db.create_curated_list(list_id="course-1", user_id="owner", name="Example Course", list_kind="course")
        db.create_curated_list(list_id="shared-1", user_id="member", name="Shared Picks")
        db.upsert_curated_list_share("shared-1", member_id="owner")
        db.create_curated_list(list_id="pub-1", user_id="member", name="Household Picks")
        db.set_curated_list_visibility("pub-1", user_id="member", visibility="published")
        db.create_curated_list(list_id="private-1", user_id="member", name="Member Private")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _rows(self) -> dict:
        opts = build_craft_options(self.db, owner_user_id="owner")
        return {row["id"]: row for row in opts["collections"]}

    def test_private_course_shared_and_published_lists_all_appear(self) -> None:
        rows = self._rows()
        self.assertEqual(rows["mine-1"]["group"], "mine")
        self.assertEqual(rows["course-1"]["group"], "course")
        self.assertEqual(rows["shared-1"]["group"], "shared")
        self.assertEqual(rows["pub-1"]["group"], "published")

    def test_another_members_private_list_stays_private(self) -> None:
        self.assertNotIn("private-1", self._rows())

    def test_same_titled_lists_both_appear_with_counts_and_split(self) -> None:
        rows = self._rows()
        self.assertEqual(rows["other-nights"]["title"], rows["mine-1"]["title"])
        self.assertEqual(rows["mine-1"]["item_count"], 2)
        self.assertEqual(rows["mine-1"]["media_types"], {"movie": 1, "show": 1})

    def test_fresh_lists_replace_cached_ones_and_keep_plex_rows(self) -> None:
        cached = build_craft_options(self.db, owner_user_id="owner")
        cached["collections"].append({"id": "77", "title": "Plex One", "source": "plex", "group": "plex"})
        self.db.create_curated_list(list_id="new-1", user_id="owner", name="Brand New")
        out = refresh_list_rows(cached, self.db, "owner")
        ids = [row["id"] for row in out["collections"]]
        self.assertIn("new-1", ids)
        self.assertEqual(ids[-1], "77")


if __name__ == "__main__":
    unittest.main()
