"""Tests for native library-backed Live channel publishing and plain-text Curator creation."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.agent.tools.registry import ToolRegistry
from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.live_channels.curator_channel import (
    create_channel_from_description,
    propose_channel_from_description,
)
from projectionist.live_channels.lineup_client import LocalLineupClient
from projectionist.live_channels.publish import publish_custom_channel, publish_show_channel


class NativePublishAndCuratorChannelTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "projectionist.db")
        self.settings = Settings.from_mapping(
            {
                "features": {"live_channels_enabled": True, "multi_user_enabled": True},
                "tunarr": {"url": "", "channel_number_base": 100},
            }
        )
        # Seed movies + a TV show with episodes.
        self.db.upsert_library_item(
            {
                "rating_key": "m1",
                "media_type": "movie",
                "title": "Godzilla vs. Mechagodzilla",
                "year": 1974,
                "genres": ["Science Fiction", "Action"],
                "keywords": ["kaiju", "giant monster"],
                "content_rating": "PG",
                "duration_ms": 5_040_000,
                "runtime_minutes": 84,
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "m2",
                "media_type": "movie",
                "title": "Terror of Mechagodzilla",
                "year": 1975,
                "genres": ["Science Fiction", "Horror"],
                "keywords": ["kaiju"],
                "content_rating": "PG",
                "duration_ms": 4_980_000,
                "runtime_minutes": 83,
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "m3",
                "media_type": "movie",
                "title": "The Notebook",
                "year": 2004,
                "genres": ["Romance", "Drama"],
                "content_rating": "PG-13",
                "duration_ms": 7_380_000,
                "runtime_minutes": 123,
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "s1",
                "media_type": "show",
                "title": "Iron Chef",
                "year": 1993,
                "genres": ["Reality"],
                "keywords": ["cooking", "competition"],
                "content_rating": "TV-G",
                "duration_ms": 2_700_000,
                "runtime_minutes": 45,
            }
        )
        show_row = self.db.library_item_by_rating_key("s1")
        assert show_row is not None
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO library_episodes
                    (show_item_id, rating_key, season_number, episode_number, title, runtime_minutes, duration_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (int(show_row["id"]), "e1", 1, 1, "Battle Lobster", 45, 2_700_000),
            )
            conn.execute(
                """
                INSERT INTO library_episodes
                    (show_item_id, rating_key, season_number, episode_number, title, runtime_minutes, duration_ms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (int(show_row["id"]), "e2", 1, 2, "Battle Octopus", 45, 2_700_000),
            )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_local_lineup_client_assigns_number_and_preserves_metadata(self) -> None:
        with patch("projectionist.live_channels.native_schedule.resolve_data_dir", return_value=self.data_dir):
            client = LocalLineupClient(self.settings)
            ch = client.create_channel({"name": "Iron Chef", "number": 0})
            self.assertEqual(ch["name"], "Iron Chef")
            self.assertEqual(ch["number"], 100)
            client.set_channel_programming(
                ch["id"],
                {
                    "type": "manual",
                    "lineup": [
                        {
                            "type": "content",
                            "id": "e1",
                            "plex_rating_key": "e1",
                            "title": "Battle Lobster",
                            "show_title": "Iron Chef",
                            "media_type": "episode",
                            "season": 1,
                            "episode": 1,
                            "year": 1993,
                            "content_rating": "TV-G",
                            "duration": 2_700_000,
                        }
                    ],
                },
            )
            doc = json.loads((self.data_dir / "live_lineup.json").read_text(encoding="utf-8"))
            saved = doc["channels"][ch["id"]]
            self.assertEqual(saved["number"], 100)
            self.assertEqual(len(saved["items"]), 1)
            self.assertEqual(saved["items"][0]["show_title"], "Iron Chef")
            self.assertEqual(saved["items"][0]["media_type"], "episode")
            self.assertEqual(saved["items"][0]["season"], 1)

    def test_native_publish_show_and_custom_populate_real_items(self) -> None:
        with (
            patch("projectionist.live_channels.native_schedule.resolve_data_dir", return_value=self.data_dir),
            patch("projectionist.live_channels.curator_channel.resolve_data_dir", return_value=self.data_dir),
        ):
            client = LocalLineupClient(self.settings)
            show_res = publish_show_channel(
                client,
                show_rating_key="s1",
                show_title="Iron Chef",
                name="Iron Chef",
                settings=self.settings,
            )
            self.assertTrue(show_res["ok"])
            self.assertEqual(show_res["count_content_filled"], 1)
            self.assertEqual(show_res["lineup_programs"], 2)

            movie_res = publish_custom_channel(
                client,
                {
                    "name": "70s Sci-Fi",
                    "source": "motif",
                    "media_scope": "movies",
                    "craft_filters": {"genres": ["Science Fiction"], "decade": "1970s"},
                },
                settings=self.settings,
            )
            self.assertTrue(movie_res["ok"])
            self.assertEqual(movie_res["count_content_filled"], 1)
            self.assertEqual(movie_res["lineup_programs"], 2)

    def test_plain_text_description_proposes_and_creates_channel(self) -> None:
        with (
            patch("projectionist.live_channels.native_schedule.resolve_data_dir", return_value=self.data_dir),
            patch("projectionist.live_channels.curator_channel.resolve_data_dir", return_value=self.data_dir),
        ):
            proposal = propose_channel_from_description(
                self.db,
                self.settings,
                "Late-night 70s sci-fi kaiju movies",
            )
            self.assertTrue(proposal["ok"])
            self.assertEqual(proposal["matched_count"], 2)
            self.assertIn("Godzilla vs. Mechagodzilla", proposal["sample_titles"])
            self.assertNotIn("The Notebook", proposal["sample_titles"])

            created = create_channel_from_description(
                self.db,
                self.settings,
                "Late-night 70s sci-fi kaiju movies",
                name="Kaiju Midnight",
            )
            self.assertTrue(created["ok"])
            self.assertEqual(created["name"], "Kaiju Midnight")
            self.assertGreaterEqual(created["number"], 100)
            self.assertEqual(created["program_count"], 2)

    def test_curator_tool_create_live_channel_owner_only(self) -> None:
        with (
            patch("projectionist.live_channels.native_schedule.resolve_data_dir", return_value=self.data_dir),
            patch("projectionist.live_channels.curator_channel.resolve_data_dir", return_value=self.data_dir),
        ):
            member_tools = ToolRegistry(
                self.db,
                self.settings,
                "general",
                user_id="member-1",
                user_role="member",
            )
            denied = json.loads(
                asyncio.run(
                    member_tools.execute(
                        "create_live_channel",
                        {"description": "70s kaiju movies"},
                    )
                )
            )
            self.assertEqual(denied.get("code"), "agent_tool_not_permitted")

            owner_tools = ToolRegistry(
                self.db,
                self.settings,
                "general",
                user_id="owner-1",
                user_role="owner",
            )
            res = json.loads(
                asyncio.run(
                    owner_tools.execute(
                        "create_live_channel",
                        {"description": "70s sci-fi kaiju movies", "name": "Kaiju Lab"},
                    )
                )
            )
            self.assertTrue(res.get("ok"))
            self.assertEqual(res.get("name"), "Kaiju Lab")
            self.assertEqual(len(owner_tools.action_results), 1)
            self.assertEqual(owner_tools.action_results[0]["type"], "create_live_channel")
            self.assertIn("/live?channel=", owner_tools.action_results[0]["target"]["url"])


if __name__ == "__main__":
    unittest.main()
