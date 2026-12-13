"""Tests for Curator list canonical ID resolution and broken list item repair."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.agent.tools.registry import ToolRegistry
from projectionist.config_store import Settings
from projectionist.library.curated_list_repair import repair_curated_list_items
from projectionist.library.db import Database


class CuratorListIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "projectionist.db")
        self.settings = Settings.from_mapping(
            {
                "tmdb_api_key": "fake-key",
                "features": {"multi_user_enabled": False},
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "234264",
                "media_type": "show",
                "title": "Iron Chef",
                "tmdb_id": 4594,
                "tvdb_id": 71991,
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "176433",
                "media_type": "show",
                "title": "Secret Chef",
                "tmdb_id": 211059,
                "tvdb_id": 435120,
            }
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_create_list_heals_swapped_tmdb_in_tvdb_and_resolves_gap_via_tmdb(self) -> None:
        class _FakeTMDB:
            def __init__(self, api_key: str, timeout: int = 8) -> None:
                del api_key, timeout

            def search_tv(self, query: str):
                if "top chef" in query.lower():
                    return [{"id": 41822, "name": "Top Chef"}]
                return []

            def tv_details(self, tmdb_id: int):
                if tmdb_id == 41822:
                    return {"id": 41822, "external_ids": {"tvdb_id": 79313}}
                return {}

        registry = ToolRegistry(self.db, self.settings, "general")
        with patch("projectionist.connectors.tmdb.TMDBClient", _FakeTMDB):
            raw = asyncio.run(
                registry.execute(
                    "create_list",
                    {
                        "name": "Competition Cooking Shows",
                        "items": [
                            # Exact prod failure mode: LLM put TMDB id 4594 in tvdb_id!
                            {"title": "Iron Chef", "media_type": "show", "tvdb_id": 4594},
                            # Exact prod failure mode: LLM hallucinated tvdb_id 83125 for Top Chef gap!
                            {"title": "Top Chef", "media_type": "show", "tvdb_id": 83125},
                        ],
                    },
                )
            )
        payload = json.loads(raw)
        self.assertEqual(payload["items_added"], 2)
        items = {row["title"]: row for row in payload["items"]}

        iron = items["Iron Chef"]
        self.assertEqual(iron["tmdb_id"], 4594)
        self.assertEqual(iron["tvdb_id"], 71991)
        self.assertIsNotNone(iron["library_item_id"])
        self.assertEqual(iron["title_url"], "/title/show/4594")

        top = items["Top Chef"]
        self.assertEqual(top["tmdb_id"], 41822)
        self.assertEqual(top["tvdb_id"], 79313)
        self.assertIsNone(top["library_item_id"])
        self.assertEqual(top["title_url"], "/title/show/41822")

    def test_repair_curated_list_items_reconciles_legacy_broken_rows(self) -> None:
        created = self.db.create_curated_list(
            list_id="list-cooking",
            user_id=None,
            name="Competition Cooking Shows",
        )
        # Insert raw broken rows bypassing add_curated_list_item (simulating existing prod DB state).
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO curated_list_items
                    (id, list_id, tmdb_id, tvdb_id, media_type, title, library_item_id, position, note, created_at)
                VALUES
                    ('i1', ?, NULL, 4594, 'show', 'Iron Chef', NULL, 0, '', 1.0),
                    ('i2', ?, NULL, 83125, 'show', 'Top Chef', NULL, 1, '', 2.0)
                """,
                (created["id"], created["id"]),
            )

        class _FakeTMDB:
            def __init__(self, api_key: str, timeout: int = 8) -> None:
                del api_key, timeout

            def search_tv(self, query: str):
                if "top chef" in query.lower():
                    return [{"id": 41822, "name": "Top Chef"}]
                return []

            def tv_details(self, tmdb_id: int):
                return {"id": tmdb_id, "external_ids": {"tvdb_id": 79313}}

        with patch("projectionist.connectors.tmdb.TMDBClient", _FakeTMDB):
            summary = repair_curated_list_items(self.db, self.settings, use_tmdb=True)
        self.assertEqual(summary["library_repaired"], 1)
        self.assertEqual(summary["tmdb_repaired"], 1)
        self.assertEqual(summary["unresolved"], 0)

        repaired = self.db.get_curated_list(created["id"], user_id=None, include_items=True)
        assert repaired is not None
        by_title = {r["title"]: r for r in repaired["items"]}
        self.assertEqual(by_title["Iron Chef"]["tmdb_id"], 4594)
        self.assertEqual(by_title["Iron Chef"]["tvdb_id"], 71991)
        self.assertIsNotNone(by_title["Iron Chef"]["library_item_id"])
        self.assertEqual(by_title["Top Chef"]["tmdb_id"], 41822)
        self.assertEqual(by_title["Top Chef"]["tvdb_id"], 79313)


if __name__ == "__main__":
    unittest.main()
