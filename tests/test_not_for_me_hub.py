"""Not for me hides a title from that member's Explore hub."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.library.db import Database
from projectionist.library.explore_hub import _public_copy
from projectionist.models.schemas import PreferenceSignal
from projectionist.preferences.store import (
    dismissed_title_ids,
    remember_preference,
    title_is_dismissed,
)


class NotForMeHubTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")
        for user_id, name in (
            ("member-a", "A"),
            ("member-b", "B"),
            ("youth-a", "Youth"),
        ):
            self.db.create_local_user(
                user_id=user_id,
                display_name=name,
                password_hash="x",
                role="member",
            )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_dismiss_hides_the_title_from_this_member_only(self) -> None:
        remember_preference(
            self.db,
            PreferenceSignal(
                signal_type="dismiss",
                text="Harbor Watch",
                tmdb_id=90101,
                media_type="movie",
            ),
            user_id="member-a",
        )
        tmdb_ids, tvdb_ids = dismissed_title_ids(self.db, "member-a")
        self.assertIn(90101, tmdb_ids)
        other_tmdb, other_tvdb = dismissed_title_ids(self.db, "member-b")
        self.assertEqual(other_tmdb, set())
        self.assertEqual(other_tvdb, set())

        payload = {
            "rails": {
                "for_you": {
                    "items": [
                        {"title": "Harbor Watch", "tmdb_id": 90101},
                        {"title": "Salt Fog", "tmdb_id": 91001},
                    ],
                    "total": 2,
                }
            },
            "tonight": {
                "mode": "curated",
                "items": [{"item": {"title": "Harbor Watch", "tmdb_id": 90101}}],
            },
        }
        hidden = _public_copy(
            payload,
            cached=False,
            stale=False,
            db=self.db,
            user_id="member-a",
        )
        self.assertEqual(
            [row["title"] for row in hidden["rails"]["for_you"]["items"]],
            ["Salt Fog"],
        )
        self.assertEqual(hidden["tonight"]["items"], [])

        kept = _public_copy(
            payload,
            cached=False,
            stale=False,
            db=self.db,
            user_id="member-b",
        )
        self.assertEqual(len(kept["rails"]["for_you"]["items"]), 2)
        self.assertTrue(
            title_is_dismissed({"tmdb_id": 90101}, tmdb_ids, tvdb_ids),
        )

    def test_paused_youth_memory_still_records_a_dismiss(self) -> None:
        remember_preference(
            self.db,
            PreferenceSignal(
                signal_type="dismiss",
                text="Quiet Pier",
                tmdb_id=90102,
                media_type="movie",
            ),
            user_id="youth-a",
            memory_paused=True,
        )
        tmdb_ids, _tvdb_ids = dismissed_title_ids(self.db, "youth-a")
        self.assertIn(90102, tmdb_ids)
        self.assertEqual(self.db.list_user_memory_notes("youth-a"), [])
