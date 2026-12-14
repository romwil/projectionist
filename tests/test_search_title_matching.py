"""The Curator's library presence check: punctuation and years in titles."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from projectionist.agent.tools import ToolRegistry
from projectionist.config_store import Settings
from projectionist.library.db import DEFAULT_LENS_ID, Database


class TitleMatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for key, title, year in [
            ("rk1", "Example Monster: King of the Beasts!", 1956),
            ("rk2", "Example Monster", 1954),
            ("rk3", "Example Monster", 2014),
            ("rk4", "Example Monster 1985", 1985),
        ]:
            self.db.upsert_library_item(
                {
                    "rating_key": key,
                    "media_type": "movie",
                    "title": title,
                    "year": year,
                    "tmdb_id": int(key[2:]) + 100,
                }
            )
        self.registry = ToolRegistry(self.db, Settings(), DEFAULT_LENS_ID)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _search(self, query: str) -> dict:
        return json.loads(asyncio.run(self.registry.execute("search_library", {"query": query})))

    def _titles(self, out: dict) -> list:
        return [(item["title"], item["year"]) for item in out.get("items", [])]

    def test_punctuation_differences_still_find_the_title(self) -> None:
        out = self._search("Example Monster, King of the Beasts")
        self.assertEqual(out["presence"], "exact")
        self.assertEqual(self._titles(out)[0], ("Example Monster: King of the Beasts!", 1956))

    def test_a_year_in_the_query_picks_that_release(self) -> None:
        out = self._search("Example Monster 1954")
        self.assertEqual(out["presence"], "exact")
        self.assertEqual(self._titles(out), [("Example Monster", 1954)])

    def test_a_title_that_ends_in_a_year_matches_itself(self) -> None:
        out = self._search("Example Monster 1985")
        self.assertEqual(self._titles(out)[0], ("Example Monster 1985", 1985))

    def test_bare_title_returns_every_release(self) -> None:
        out = self._search("example monster")
        self.assertEqual(out["presence"], "exact")
        self.assertEqual(
            sorted(self._titles(out)), [("Example Monster", 1954), ("Example Monster", 2014)]
        )


if __name__ == "__main__":
    unittest.main()
