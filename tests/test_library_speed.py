"""The Library page's per-title lookups are batched and its filter lists are cached."""

from __future__ import annotations

import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from projectionist.library.db import Database
from projectionist.library.member_progress import ensure_table
from projectionist.library.query import LibraryFilters
from projectionist.watch_tracker.store import (
    attach_user_watch_summaries,
    list_user_show_watch_summary,
    list_user_watch_summary,
)


class LibrarySpeedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for n in range(48):
            self.db.upsert_library_item(
                {
                    "rating_key": f"rk-{n}",
                    "tmdb_id": 9000 + n,
                    "media_type": "show" if n % 4 == 0 else "movie",
                    "title": f"Example {n}",
                    "genres": ["Drama"] if n % 2 else ["Comedy"],
                }
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    @contextmanager
    def counted_connects(self):
        calls = []
        real = self.db.connect

        def connect(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        with patch.object(self.db, "connect", side_effect=connect):
            yield calls

    def cards(self):
        return {
            "items": [
                {
                    "rating_key": f"rk-{n}",
                    "media_type": "show" if n % 4 == 0 else "movie",
                    "view_count": 1,
                    "view_offset_ms": 999,
                }
                for n in range(48)
            ]
        }

    def test_a_page_of_titles_does_not_open_the_database_per_title(self) -> None:
        with self.db.connect() as conn:
            ensure_table(conn)
            conn.execute(
                "INSERT INTO user_title_progress (user_id, rating_key, offset_ms, completed, updated_at)"
                " VALUES ('m1', 'rk-1', 61000, 0, 1)"
            )
        with self.counted_connects() as calls:
            out = attach_user_watch_summaries(self.db, self.cards(), user_id="m1")
        self.assertLessEqual(len(calls), 3)
        rows = {row["rating_key"]: row for row in out["items"]}
        self.assertEqual(rows["rk-1"]["view_offset_ms"], 61000)
        self.assertEqual(rows["rk-2"]["view_offset_ms"], 0)
        for key, value in list_user_watch_summary(self.db, user_id="m1", rating_key="rk-1").items():
            self.assertEqual(rows["rk-1"][key], value)
        for key, value in list_user_show_watch_summary(self.db, user_id="m1", rating_key="rk-4").items():
            self.assertEqual(rows["rk-4"][key], value)

    def test_filter_lists_are_cached_until_the_library_changes(self) -> None:
        from projectionist.library import aggregate_cache

        aggregate_cache.reset_for_tests()
        with patch.object(
            aggregate_cache, "aggregate_library", wraps=aggregate_cache.aggregate_library
        ) as computed:
            first = aggregate_cache.cached_aggregate(self.db, "genre", LibraryFilters(), top_examples=0)
            first["buckets"].clear()
            again = aggregate_cache.cached_aggregate(self.db, "genre", LibraryFilters(), top_examples=0)
            self.assertEqual(computed.call_count, 1)
            self.assertEqual({b["genre"] for b in again["buckets"]}, {"Drama", "Comedy"})
            aggregate_cache.cached_aggregate(self.db, "genre", LibraryFilters(media_type="show"), top_examples=0)
            self.assertEqual(computed.call_count, 2)
            self.db.upsert_library_item(
                {"rating_key": "new", "tmdb_id": 1, "media_type": "movie", "title": "New", "genres": ["Western"]}
            )
            fresh = aggregate_cache.cached_aggregate(self.db, "genre", LibraryFilters(), top_examples=0)
            self.assertIn("Western", {b["genre"] for b in fresh["buckets"]})


if __name__ == "__main__":
    unittest.main()
