"""Neighbor token maps load only the titles they score."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.library.db import Database
from projectionist.library.neighbors import build_item_token_map


class TokenMapTests(unittest.TestCase):
    def test_token_map_for_ids_does_not_need_the_whole_library(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "lib.db")
            seed = db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Seed Film",
                    "genres": ["Drama"],
                }
            )
            db.upsert_library_item(
                {
                    "rating_key": "2",
                    "media_type": "movie",
                    "title": "Other Film",
                    "genres": ["Comedy"],
                }
            )
            tokens = build_item_token_map(db, [seed])
            db.close()
        self.assertEqual(set(tokens), {seed})
        self.assertIn("drama", tokens[seed])
