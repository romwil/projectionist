"""Tests for agent tools."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from projectionist.agent.tools import (
    PLEX_COLLECTION_TOOL_NAMES,
    SEERR_TOOL_NAMES,
    TOOL_DEFINITIONS,
    ToolRegistry,
    _append_recommendation_cards,
    _card_to_tool_item,
    _query_item_to_tool_item,
    _rank_tmdb_search_results,
    build_system_prompt,
    build_tool_definitions,
    execute_confirmed_action,
)
from projectionist.config_store import FeatureFlags, Settings
from projectionist.connectors.arr_errors import ArrTitleNotFoundError
from projectionist.connectors.radarr import RadarrMovie
from projectionist.library.db import DEFAULT_LENS_ID, Database
from projectionist.library.query import query_library, row_to_query_item
from projectionist.library.search import row_to_title_card
from projectionist.models.schemas import TitleCard
from projectionist.watch_tracker.models import WatchEventInput
from projectionist.watch_tracker.store import ingest_watch_events


class ToolRegistryTests(unittest.IsolatedAsyncioTestCase):
    async def test_remember_about_user_returns_error_when_note_is_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID, user_id="user-1")
            with patch("projectionist.memory.UserMemoryService.remember", return_value={}):
                result = await registry.execute(
                    "remember_about_user",
                    {"kind": "preference", "text": "loves stop-motion"},
                )

            payload = json.loads(result)
            self.assertIn("error", payload)
            self.assertNotIn("saved", payload)

    async def test_remember_preference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("remember_preference", {"text": "loves 70s sci-fi"})
            self.assertIn("saved", result)
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("sci-fi", prompt)

    async def test_remember_preference_uses_agent_lens_not_active_lens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.create_lens("noir", "Noir Studies", "Hardboiled crime cinema")
            db.set_active_lens_id(DEFAULT_LENS_ID)

            registry = ToolRegistry(db, Settings(), "noir")
            result = await registry.execute("remember_preference", {"text": "loves neo-noir"})
            self.assertIn("saved", result)

            noir_taste = db.get_lens_taste_profile("noir")
            general_taste = db.get_lens_taste_profile(DEFAULT_LENS_ID)
            self.assertEqual(len(noir_taste), 1)
            self.assertEqual(noir_taste[0]["cluster_tag"], "neo-noir")
            self.assertEqual(len(general_taste), 0)
            self.assertIn("neo-noir", build_system_prompt(db, lens_id="noir"))

    async def test_analyze_watch_patterns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Test Movie",
                    "genres": ["Sci-Fi"],
                    "view_count": 0,
                }
            )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("analyze_watch_patterns", {})
            payload = json.loads(result)
            self.assertEqual(payload["unwatched_count"], 1)

    async def test_search_library_returns_structured_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "search-1",
                    "media_type": "movie",
                    "title": "Blade Runner",
                    "year": 1982,
                    "summary": "A noir detective hunts replicants.",
                    "genres": ["Science Fiction"],
                }
            )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)

            result = await registry.execute("search_library", {"query": "Blade Runner"})

            self.assertIsNotNone(result)
            payload = json.loads(result)
            self.assertEqual(payload["total_matched"], 1)
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(payload["presence"], "exact")
            self.assertEqual(len(payload["exact_title_matches"]), 1)
            self.assertFalse(payload["has_more"])
            self.assertEqual(payload["items"][0]["title"], "Blade Runner")
            self.assertEqual(registry.cards[0].title, "Blade Runner")

    async def test_search_library_partial_hits_do_not_attach_rail_cards(self) -> None:
        """Fuzzy substring noise (e.g. Adventures of…) must not fill title cards."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            for idx, title in enumerate(
                (
                    "Example Subtitled Film",
                    "The Adventures of Baron Munchausen",
                    "The Adventures of Sherlock Holmes",
                )
            ):
                db.upsert_library_item(
                    {
                        "rating_key": f"adv-{idx}",
                        "media_type": "movie",
                        "title": title,
                        "year": 1960 + idx,
                        "summary": "Adventure film",
                        "genres": ["Adventure"],
                    }
                )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_library",
                {"query": "Adventures of Buckaroo Banzai"},
            )
            payload = json.loads(result)
            self.assertEqual(payload["presence"], "partial")
            self.assertEqual(payload["exact_title_matches"], [])
            self.assertEqual(registry.cards, [])
            self.assertGreater(payload["total_matched"], 0)

    def test_tool_definitions_include_library_query_tools(self) -> None:
        names = {tool["function"]["name"] for tool in TOOL_DEFINITIONS}
        for expected in (
            "query_library",
            "summarize_library",
            "get_library_overview",
            "get_facet_catalog",
            "find_similar_titles",
            "get_for_you",
            "list_relations",
            "walk_relations",
            "titles_by_person",
            "query_tv_episodes",
            "summarize_tv_progress",
            "search_tmdb",
            "set_recommendation_reasons",
            "get_title_detail",
            "explore_genre",
            "what_to_watch_tonight",
            "analyze_watch_patterns",
            "list_plex_collections",
            "create_plex_collection",
            "add_to_plex_collection",
            "confirm_pending_action",
            "get_user_reviews",
            "save_user_review",
            "suggest_titles_to_rate",
            "start_review_dialogue",
            "query_watchlist",
            "add_to_watchlist",
            "remove_from_watchlist",
            "curate_watchlist",
            "critique_watchlist",
            "upcoming_premieres",
        ):
            self.assertIn(expected, names)

    def test_build_tool_definitions_omits_disabled_features(self) -> None:
        disabled = Settings(
            features=FeatureFlags(
                seerr_enabled=False,
                plex_collections_enabled=False,
            )
        )
        names = {tool["function"]["name"] for tool in build_tool_definitions(disabled)}
        for omitted in PLEX_COLLECTION_TOOL_NAMES | SEERR_TOOL_NAMES:
            self.assertNotIn(omitted, names)
        self.assertIn("save_user_review", names)

    def test_build_tool_definitions_includes_enabled_features(self) -> None:
        enabled = Settings(
            features=FeatureFlags(
                seerr_enabled=True,
                plex_collections_enabled=True,
            )
        )
        names = {tool["function"]["name"] for tool in build_tool_definitions(enabled)}
        for expected in PLEX_COLLECTION_TOOL_NAMES | SEERR_TOOL_NAMES:
            self.assertIn(expected, names)

    async def test_save_user_review_returns_conflict_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db,
                Settings(plex_url="http://plex.test", plex_token="token", sync_reviews_to_plex=True),
                DEFAULT_LENS_ID,
            )
            with patch(
                "projectionist.reviews.plex_sync.lookup_plex_user_rating_stars",
                return_value=5,
            ), patch("projectionist.connectors.plex.PlexClient.set_user_rating"):
                result = await registry.execute(
                    "save_user_review",
                    {
                        "title": "Blade Runner",
                        "media_type": "movie",
                        "stars": 3,
                        "rating_key": "555",
                    },
                )
            payload = json.loads(result)
            self.assertTrue(payload["saved"])
            self.assertTrue(payload["plex_rating_conflict"])
            self.assertEqual(payload["code"], "plex_rating_conflict")
            self.assertEqual(payload["plex_stars"], 5)
            self.assertEqual(payload["submitted_stars"], 3)
            self.assertIn("replace_plex_rating=true", payload["message"])

    async def test_save_user_review_force_replace_overwrites_plex(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db,
                Settings(plex_url="http://plex.test", plex_token="token", sync_reviews_to_plex=True),
                DEFAULT_LENS_ID,
            )
            with patch(
                "projectionist.reviews.plex_sync.lookup_plex_user_rating_stars",
                return_value=5,
            ), patch("projectionist.connectors.plex.PlexClient.set_user_rating") as mock_rate:
                result = await registry.execute(
                    "save_user_review",
                    {
                        "title": "Blade Runner",
                        "media_type": "movie",
                        "stars": 3,
                        "rating_key": "555",
                        "force_replace": True,
                    },
                )
            payload = json.loads(result)
            self.assertTrue(payload["review"]["plex_rating_synced"])
            self.assertNotIn("plex_rating_conflict", payload)
            mock_rate.assert_called_once_with("555", 3)

    async def test_query_watchlist_returns_pins(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.add_watchlist_pin(
                pin_id="pin-1",
                user_id=None,
                tmdb_id=27205,
                tvdb_id=None,
                media_type="movie",
                title="Inception",
            )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("query_watchlist", {"limit": 10})
            payload = json.loads(result)
            self.assertEqual(payload["count"], 1)
            self.assertEqual(payload["items"][0]["title"], "Inception")
            self.assertIn("in_library", payload["items"][0])

    async def test_add_and_critique_watchlist_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.ensure_seed_data()
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            added = json.loads(
                await registry.execute(
                    "add_to_watchlist",
                    {
                        "title": "Heat",
                        "media_type": "movie",
                        "tmdb_id": 949,
                    },
                )
            )
            self.assertIn("pin", added)
            critique = json.loads(await registry.execute("critique_watchlist", {}))
            self.assertIn("critique", critique)
            curated = json.loads(await registry.execute("curate_watchlist", {}))
            self.assertIn("remove_suggestions", curated)

    async def test_upcoming_premieres_without_tmdb_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("upcoming_premieres", {})
            payload = json.loads(result)
            self.assertIn("error", payload)

    async def test_query_library_attaches_facet_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Blade Runner",
                    "genres": ["Sci-Fi"],
                    "directors": ["Ridley Scott"],
                    "view_count": 0,
                }
            )
            from projectionist.library.facets import rebuild_library_facets

            rebuild_library_facets(db)
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            await registry.execute(
                "query_library",
                {"genres": "Sci-Fi", "directors": "Ridley Scott", "unwatched_only": True},
            )
            self.assertEqual(len(registry.cards), 1)
            card = registry.cards[0]
            self.assertIn("Sci-Fi", card.recommendation_reason)
            self.assertTrue(any("Genre" in match for match in card.facet_matches))

    async def test_get_facet_catalog_directors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Dunkirk",
                    "directors": ["Christopher Nolan"],
                }
            )
            from projectionist.library.facets import rebuild_library_facets

            rebuild_library_facets(db)
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("get_facet_catalog", {"facet_type": "director"})
            payload = json.loads(result)
            self.assertEqual(payload["facet_type"], "director")
            self.assertEqual(payload["facets"][0]["value"], "Christopher Nolan")

    async def test_query_tv_episodes_tool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            show_id = db.upsert_library_item(
                {
                    "rating_key": "show-1",
                    "media_type": "show",
                    "title": "The Wire",
                }
            )
            db.upsert_library_episode(
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot",
                    "view_count": 0,
                }
            )
            db.update_show_episode_rollups(show_id)
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute(
                "query_tv_episodes",
                {"show": "Wire", "unwatched_only": True},
            )
            payload = json.loads(result)
            self.assertEqual(payload["total_matched"], 1)

    async def test_query_library_returns_total_matched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            for year in (1974, 1977, 1982):
                db.upsert_library_item(
                    {
                        "rating_key": f"k{year}",
                        "media_type": "movie",
                        "title": f"Film {year}",
                        "year": year,
                        "genres": ["Drama"],
                    }
                )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute(
                "query_library",
                {"year_from": 1970, "year_to": 1979, "limit": 10},
            )
            payload = json.loads(result)
            self.assertEqual(payload["total_matched"], 2)
            self.assertEqual(len(payload["items"]), 2)

    async def test_find_similar_titles_uses_year_to_disambiguate_seed(self) -> None:
        from projectionist.library.neighbors import enrich_neighbors_with_explanations

        bake = "Amateur bakers compete around a signature bake inside a failing colony."
        spy = "Rivals reunite after amateur bakers compete and ruin a signature bake tonight."
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            old_id = db.upsert_library_item(
                {
                    "rating_key": "wild-old",
                    "media_type": "movie",
                    "title": "Wild",
                    "year": 1980,
                    "summary": spy,
                }
            )
            new_id = db.upsert_library_item(
                {
                    "rating_key": "wild-new",
                    "media_type": "movie",
                    "title": "Wild",
                    "year": 2014,
                    "summary": bake,
                }
            )
            db.set_neighbors(
                new_id,
                enrich_neighbors_with_explanations(db, new_id, [(old_id, 0.8, 0.2)]),
            )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)

            result = json.loads(
                await registry.execute(
                    "find_similar_titles",
                    {"title": "Wild", "year": 2014, "media_type": "movie"},
                )
            )

            self.assertEqual(result["seed"]["id"], new_id)
            self.assertEqual(result["seed"]["year"], 2014)
            self.assertEqual(result["items"][0]["rating_key"], "wild-old")

    async def test_summarize_library_by_decade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Chinatown",
                    "year": 1974,
                    "genres": ["Crime"],
                }
            )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("summarize_library", {"group_by": "decade"})
            payload = json.loads(result)
            self.assertEqual(payload["group_by"], "decade")
            self.assertEqual(payload["buckets"][0]["count"], 1)

    def test_system_prompt_includes_library_overview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "1",
                    "media_type": "movie",
                    "title": "Test",
                    "year": 1970,
                    "genres": ["Drama"],
                }
            )
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("Library inventory", prompt)
            self.assertIn("query_library", prompt)
            self.assertIn("search_tmdb", prompt)
            self.assertIn("Query cookbook", prompt)

    def test_system_prompt_includes_persona_and_lens(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_persona(curator_name="Atlas", val_bro_prof=0.9)
            db.create_lens("noir", "Noir Studies", "Hardboiled crime cinema")
            prompt = build_system_prompt(db, lens_id="noir")
            self.assertIn("Atlas", prompt)
            self.assertIn("Noir Studies", prompt)
            self.assertIn("Hardboiled", prompt)
            self.assertIn(DEFAULT_LENS_ID, build_system_prompt(db, lens_id=DEFAULT_LENS_ID) or "")

    def test_card_to_tool_item_includes_external_ids(self) -> None:
        movie = TitleCard(media_type="movie", title="Blade Runner", year=1982, tmdb_id=78, in_library=False)
        show = TitleCard(media_type="show", title="The Wire", year=2002, tmdb_id=1438, tvdb_id=79126, in_library=False)
        owned = TitleCard(
            media_type="movie",
            title="Chinatown",
            year=1974,
            rating_key="rk-1",
            in_library=True,
        )

        movie_item = _card_to_tool_item(movie)
        show_item = _card_to_tool_item(show)
        owned_item = _card_to_tool_item(owned)

        self.assertEqual(movie_item["tmdb_id"], 78)
        self.assertNotIn("tvdb_id", movie_item)
        self.assertEqual(show_item["tmdb_id"], 1438)
        self.assertEqual(show_item["tvdb_id"], 79126)
        self.assertEqual(owned_item["rating_key"], "rk-1")
        self.assertNotIn("tmdb_id", owned_item)

    def _seed_big_train_show(self, db: Database) -> int:
        """Big Train-style fixture: show view_count=1, 12/12 watched, episode plays sum=19."""
        show_id = db.upsert_library_item(
            {
                "rating_key": "show-big-train",
                "media_type": "show",
                "title": "Big Train",
                "year": 1998,
                "genres": ["Comedy"],
                "view_count": 1,
            }
        )
        episode_plays = [2, 1, 3, 1, 2, 1, 1, 2, 1, 2, 2, 1]
        for idx, plays in enumerate(episode_plays, start=1):
            db.upsert_library_episode(
                {
                    "show_item_id": show_id,
                    "rating_key": f"bt-ep-{idx}",
                    "season_number": 1,
                    "episode_number": idx,
                    "title": f"Episode {idx}",
                    "view_count": plays,
                }
            )
        db.update_show_episode_rollups(show_id)
        return show_id

    def test_card_to_tool_item_show_uses_total_episode_plays(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            show_id = self._seed_big_train_show(db)
            row = db.library_item_by_id(show_id)
            assert row is not None
            card = row_to_title_card(row)
            tool_item = _card_to_tool_item(card)

            self.assertEqual(tool_item["view_count"], 19)
            self.assertEqual(tool_item["total_episode_count"], 12)
            self.assertEqual(tool_item["unwatched_episode_count"], 0)
            self.assertEqual(tool_item["watched_episode_count"], 12)
            self.assertEqual(tool_item["watch_state"], "watched")

    def test_card_to_tool_item_show_omits_watched_count_when_unwatched_unknown(self) -> None:
        card = TitleCard(
            media_type="show",
            title="Partial Sync Show",
            year=2020,
            total_episode_count=12,
            unwatched_episode_count=None,
            in_library=True,
        )
        tool_item = _card_to_tool_item(card)
        self.assertEqual(tool_item["total_episode_count"], 12)
        self.assertNotIn("unwatched_episode_count", tool_item)
        self.assertNotIn("watched_episode_count", tool_item)
        self.assertEqual(tool_item["watch_state"], "unwatched")

    def test_query_item_to_tool_item_show_omits_watched_count_when_unwatched_unknown(self) -> None:
        tool_item = _query_item_to_tool_item(
            {
                "title": "Partial Sync Show",
                "media_type": "show",
                "total_episode_count": 12,
                "unwatched_episode_count": None,
                "view_count": 0,
            }
        )
        self.assertNotIn("watched_episode_count", tool_item)
        self.assertEqual(tool_item["watch_state"], "unwatched")

    def test_card_to_tool_item_movie_view_count_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            movie_id = db.upsert_library_item(
                {
                    "rating_key": "movie-blade",
                    "media_type": "movie",
                    "title": "Blade Runner",
                    "year": 1982,
                    "genres": ["Sci-Fi"],
                    "view_count": 7,
                }
            )
            row = db.library_item_by_id(movie_id)
            assert row is not None
            tool_item = _card_to_tool_item(row_to_title_card(row))
            self.assertEqual(tool_item["view_count"], 7)
            self.assertEqual(tool_item["plex_played_event_count"], 7)
            self.assertEqual(tool_item["completed_watches"], 7)
            self.assertEqual(tool_item["rewatch_count"], 6)
            self.assertIsNone(tool_item["play_sessions"])
            self.assertEqual(tool_item["watch_state"], "watched")
            self.assertFalse(tool_item["partial"])
            self.assertEqual(
                tool_item["count_semantics"],
                "plex_completed_or_marked_played",
            )
            self.assertNotIn("total_episode_count", tool_item)

    def test_query_item_to_tool_item_movie_exposes_partial_progress_not_a_play(self) -> None:
        tool_item = _query_item_to_tool_item(
            {
                "title": "Example Subtitled Film",
                "media_type": "movie",
                "view_count": 0,
                "view_offset_ms": 1_200_000,
                "duration_ms": 6_000_000,
            }
        )
        self.assertEqual(tool_item["completed_watches"], 0)
        self.assertEqual(tool_item["plex_played_event_count"], 0)
        self.assertEqual(tool_item["rewatch_count"], 0)
        self.assertIsNone(tool_item["play_sessions"])
        self.assertEqual(tool_item["watch_state"], "partial")
        self.assertTrue(tool_item["partial"])
        self.assertEqual(tool_item["watch_progress_percent"], 20)

    def test_movie_can_have_prior_completion_and_current_partial_sitting(self) -> None:
        tool_item = _query_item_to_tool_item(
            {
                "title": "Example Subtitled Sequel",
                "media_type": "movie",
                "view_count": 1,
                "view_offset_ms": 1_200_000,
                "duration_ms": 6_000_000,
            }
        )
        self.assertEqual(tool_item["completed_watches"], 1)
        self.assertEqual(tool_item["rewatch_count"], 0)
        self.assertEqual(tool_item["watch_state"], "watched")
        self.assertTrue(tool_item["partial"])
        self.assertEqual(tool_item["watch_progress_percent"], 20)

    def test_query_item_to_tool_item_show_uses_episode_play_sum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            show_id = self._seed_big_train_show(db)
            row = db.library_item_by_id(show_id)
            assert row is not None
            query_item = row_to_query_item(row)
            tool_item = _query_item_to_tool_item(query_item)

            self.assertEqual(query_item["view_count"], 19)
            self.assertEqual(tool_item["view_count"], 19)
            self.assertEqual(tool_item["watch_state"], "watched")

    def test_query_library_show_view_count_is_episode_play_sum(self) -> None:
        from projectionist.library.query import LibraryFilters

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            self._seed_big_train_show(db)
            result = query_library(db, LibraryFilters(query="Big Train", limit=5))
            self.assertEqual(result["total_matched"], 1)
            item = result["items"][0]
            self.assertEqual(item["view_count"], 19)
            self.assertEqual(item["total_episode_count"], 12)
            self.assertEqual(item["unwatched_episode_count"], 0)

    def test_system_prompt_documents_tv_view_count_semantics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("total episode plays", prompt)
            self.assertIn("watch_state", prompt)
            self.assertIn("completed_watches", prompt)
            self.assertIn("not playback sessions", prompt)
            self.assertIn("never infer favourite", prompt)
            self.assertIn("tracked completion", prompt)
            self.assertIn("plex_event_only", prompt)
            self.assertIn("uninterrupted", prompt)
            self.assertIn("sittings_observed", prompt)
            self.assertIn("ingests Plex history", prompt)
            self.assertIn("watched twice", prompt)
            self.assertNotIn("play_sessions=null means Projectionist has no per-session history evidence", prompt)
            self.assertNotIn("does not currently ingest", prompt)

    async def test_query_library_prefers_user_scoped_tracker_fields_without_relabeling_plex_count(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_plex_user(
                user_id="viewer-a",
                display_name="Viewer A",
                email=None,
                plex_user_id="plex-a",
                role="member",
            )
            db.upsert_library_item(
                {
                    "rating_key": "movie-tracked",
                    "media_type": "movie",
                    "title": "Tracked Movie",
                    "view_count": 3,
                }
            )
            ingest_watch_events(
                db,
                [
                    WatchEventInput(
                        source="plex_session",
                        source_event_id="tracked-low",
                        source_event_kind="session_progress",
                        server_machine_id="server",
                        source_user_key="plex-a",
                        rating_key="movie-tracked",
                        media_type="movie",
                        occurred_at_ms=1_704_067_200_000,
                        progress_ms=100_000,
                        duration_ms=1_000_000,
                    ),
                    WatchEventInput(
                        source="plex_session",
                        source_event_id="tracked-done",
                        source_event_kind="session_stop",
                        server_machine_id="server",
                        source_user_key="plex-a",
                        rating_key="movie-tracked",
                        media_type="movie",
                        occurred_at_ms=1_704_067_800_000,
                        progress_ms=950_000,
                        duration_ms=1_000_000,
                        terminal=True,
                    ),
                ],
            )
            registry = ToolRegistry(
                db,
                Settings(),
                DEFAULT_LENS_ID,
                user_id="viewer-a",
                user_role="member",
            )

            payload = json.loads(
                await registry.execute("query_library", {"query": "Tracked Movie"})
            )
            item = payload["items"][0]

            self.assertEqual(item["plex_played_event_count"], 3)
            self.assertEqual(item["completed_watches"], 3)
            self.assertEqual(item["tracked_completions"], 1)
            self.assertEqual(item["completion_confidence"]["certain"], 1)
            self.assertEqual(item["tracker_coverage"], "partial")
            self.assertGreaterEqual(item["sittings_observed"], 1)
            self.assertEqual(item["play_sessions"], item["sittings_observed"])

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_items_include_tmdb_id(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = []
        mock_tmdb.discover_movies.return_value = [
            {
                "id": 603,
                "title": "The Matrix",
                "release_date": "1999-03-31",
                "vote_average": 8.2,
            }
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute("find_collection_gaps", {"media_type": "movie"})
            payload = json.loads(result)
            self.assertEqual(payload["items"][0]["tmdb_id"], 603)
            self.assertEqual(payload["items"][0]["title"], "The Matrix")

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_excludes_owned_tmdb_id(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = []
        mock_tmdb.discover_movies.return_value = [
            {
                "id": 603,
                "title": "The Matrix",
                "release_date": "1999-03-31",
                "vote_average": 8.2,
            },
            {
                "id": 604,
                "title": "The Matrix Reloaded",
                "release_date": "2003-05-15",
                "vote_average": 7.0,
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "owned-matrix",
                    "media_type": "movie",
                    "title": "The Matrix",
                    "tmdb_id": 603,
                }
            )
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute("find_collection_gaps", {"media_type": "movie"})
            payload = json.loads(result)
            self.assertEqual(len(payload["items"]), 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 604)
            self.assertFalse(payload["items"][0]["in_library"])
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 604)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_excludes_queued_tmdb_id(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = []
        mock_tmdb.discover_movies.return_value = [
            {
                "id": 603,
                "title": "The Matrix",
                "release_date": "1999-03-31",
                "vote_average": 8.2,
            },
            {
                "id": 604,
                "title": "The Matrix Reloaded",
                "release_date": "2003-05-15",
                "vote_average": 7.0,
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.record_arr_queue(
                media_type="movie",
                source="radarr",
                tmdb_id=603,
                title="The Matrix",
            )
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute("find_collection_gaps", {"media_type": "movie"})
            payload = json.loads(result)
            self.assertEqual(len(payload["items"]), 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 604)
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("Already queued", prompt)
            self.assertIn("The Matrix", prompt)

    async def test_save_user_review_accepts_half_stars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db,
                Settings(sync_reviews_to_plex=False),
                DEFAULT_LENS_ID,
            )
            result = await registry.execute(
                "save_user_review",
                {
                    "title": "Ghost in the Shell 2.0",
                    "media_type": "movie",
                    "stars": 4.5,
                    "rating_key": "gits-2",
                },
            )
            payload = json.loads(result)
            self.assertTrue(payload["saved"])
            self.assertEqual(payload["review"]["stars"], 4.5)

    async def test_suggest_titles_to_rate_attaches_review_prompts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "viewed-1",
                    "media_type": "movie",
                    "title": "Heat",
                    "view_count": 1,
                    "last_viewed_at": 1_700_000_000,
                    "poster_url": "http://example/heat.jpg",
                }
            )
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute("suggest_titles_to_rate", {"limit": 5})
            payload = json.loads(result)
            self.assertEqual(payload["count"], 1)
            self.assertEqual(len(registry.review_prompts), 1)
            self.assertEqual(registry.review_prompts[0]["title"], "Heat")

    def test_append_recommendation_cards_skips_queued(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.record_arr_queue(media_type="movie", source="radarr", tmdb_id=99, title="Queued")
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            queued = TitleCard(media_type="movie", title="Queued", tmdb_id=99, in_library=False)
            missing = TitleCard(media_type="movie", title="Missing", tmdb_id=2, in_library=False)
            _append_recommendation_cards(registry, [queued, missing])
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 2)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_recommend_hidden_gems_excludes_owned_tmdb_id(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.discover_movies.return_value = [
            {
                "id": 603,
                "title": "The Matrix",
                "release_date": "1999-03-31",
                "vote_average": 8.2,
            },
            {
                "id": 27205,
                "title": "Inception",
                "release_date": "2010-07-16",
                "vote_average": 8.8,
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "owned-matrix",
                    "media_type": "movie",
                    "title": "The Matrix",
                    "tmdb_id": 603,
                }
            )
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute("recommend_hidden_gems", {"media_type": "movie"})
            payload = json.loads(result)
            self.assertEqual(len(payload["items"]), 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 27205)
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 27205)

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_omits_owned_from_cards_but_reports_in_library(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 2,
            "results": [
                {
                    "id": 603,
                    "title": "The Matrix",
                    "release_date": "1999-03-31",
                    "overview": "Owned already.",
                    "vote_average": 8.2,
                },
                {
                    "id": 604,
                    "title": "The Matrix Reloaded",
                    "release_date": "2003-05-15",
                    "overview": "Not owned.",
                    "vote_average": 7.0,
                },
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "owned-matrix",
                    "media_type": "movie",
                    "title": "The Matrix",
                    "tmdb_id": 603,
                }
            )
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"title": "The Matrix", "media_type": "movie"},
            )
            payload = json.loads(result)
            self.assertEqual(payload["returned"], 2)
            self.assertTrue(payload["items"][0]["in_library"])
            self.assertFalse(payload["items"][1]["in_library"])
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 604)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_explore_genre_include_missing_only_attaches_gap_cards(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = [{"id": 878, "name": "Science Fiction"}]
        mock_tmdb.discover_movies.return_value = [
            {
                "id": 603,
                "title": "The Matrix",
                "release_date": "1999-03-31",
                "vote_average": 8.2,
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_item(
                {
                    "rating_key": "owned-blade",
                    "media_type": "movie",
                    "title": "Blade Runner",
                    "year": 1982,
                    "genres": ["Science Fiction"],
                }
            )
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "explore_genre",
                {"genre": "Science Fiction", "media_type": "movie", "include_missing": True},
            )
            payload = json.loads(result)
            self.assertEqual(payload["returned_in_library"], 1)
            self.assertEqual(payload["returned_missing"], 1)
            self.assertEqual(len(payload["items"]), 2)
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 603)
            self.assertFalse(registry.cards[0].in_library)

    def test_system_prompt_discourages_owned_as_add_recommendations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("Never present in_library=true or already_queued", prompt)
            self.assertIn("find_collection_gaps", prompt)
            self.assertIn("half-stars", prompt)

    def test_append_recommendation_cards_skips_owned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            owned = TitleCard(media_type="movie", title="Owned", tmdb_id=1, in_library=True)
            missing = TitleCard(media_type="movie", title="Missing", tmdb_id=2, in_library=False)
            _append_recommendation_cards(registry, [owned, missing])
            self.assertTrue(registry.recommendation_context)
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 2)

    def test_rank_tmdb_search_results_year_filters_out_other_years(self) -> None:
        results = [
            {"id": 460885, "title": "Mandy", "release_date": "2018-09-14"},
            {"id": 111, "title": "Mandy", "release_date": "1952-01-01"},
            {"id": 222, "title": "Mandy", "release_date": "2016-06-01"},
        ]
        ranked = _rank_tmdb_search_results(results, year=2018)
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["id"], 460885)

    def test_rank_tmdb_search_results_without_year_keeps_all(self) -> None:
        results = [
            {"id": 1, "title": "Mandy", "release_date": "2018-09-14"},
            {"id": 2, "title": "Mandy", "release_date": "1952-01-01"},
        ]
        ranked = _rank_tmdb_search_results(results, year=None)
        self.assertEqual(len(ranked), 2)

    def test_rank_tmdb_search_results_title_year_fails_closed_on_unrelated(self) -> None:
        results = [
            {"id": 1, "title": "Lord of Illusions", "release_date": "1995-08-25"},
            {"id": 2, "title": "Take Away", "release_date": "1995-01-01"},
        ]
        ranked = _rank_tmdb_search_results(results, year=1995, title="Hardware")
        self.assertEqual(ranked, [])

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_movie_returns_structured_matches(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 42,
            "results": [
                {
                    "id": 603,
                    "title": "The Matrix",
                    "release_date": "1999-03-31",
                    "overview": "A hacker discovers reality is a simulation.",
                    "vote_average": 8.2,
                },
                {
                    "id": 604,
                    "title": "The Matrix Reloaded",
                    "release_date": "2003-05-15",
                    "overview": "Neo continues the fight.",
                    "vote_average": 7.0,
                },
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"title": "The Matrix", "media_type": "movie", "year": 1999},
            )
            payload = json.loads(result)
            # Year pin filters Reloaded (2003) out of cards and items.
            self.assertEqual(payload["total_matched"], 1)
            self.assertEqual(payload["returned"], 1)
            self.assertFalse(payload["has_more"])
            self.assertEqual(payload["items"][0]["tmdb_id"], 603)
            self.assertEqual(payload["items"][0]["title"], "The Matrix")
            self.assertEqual(payload["items"][0]["year"], 1999)
            self.assertIn("simulation", payload["items"][0]["overview"])
            self.assertNotIn("tvdb_id", payload["items"][0])
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 603)
            self.assertEqual(registry.cards[0].recommendation_reason, "")
            self.assertNotIn("recommendation_reason", payload["items"][0])

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_year_does_not_expand_ambiguous_title(self, mock_tmdb_cls) -> None:
        """Mandy + year=2018 must pin Cosmatos 2018, not every same-name hit."""
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 5,
            "results": [
                {
                    "id": 111,
                    "title": "Mandy",
                    "release_date": "1952-07-29",
                    "overview": "British drama.",
                    "vote_average": 6.8,
                },
                {
                    "id": 460885,
                    "title": "Mandy",
                    "release_date": "2018-09-14",
                    "overview": "A psychedelic revenge nightmare.",
                    "vote_average": 6.5,
                },
                {
                    "id": 222,
                    "title": "Mandy",
                    "release_date": "2016-01-01",
                    "overview": "Unrelated Mandy.",
                    "vote_average": 5.0,
                },
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {
                    "title": "Mandy",
                    "media_type": "movie",
                    "year": 2018,
                    "reason": "Cosmic neon revenge for your B-movie streak",
                },
            )
            payload = json.loads(result)
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 460885)
            self.assertEqual(payload["items"][0]["year"], 2018)
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 460885)
            self.assertEqual(registry.cards[0].year, 2018)
            self.assertIn("Cosmic neon", registry.cards[0].recommendation_reason)

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_by_tmdb_id_pins_exact_work(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.movie_details.return_value = {
            "id": 460885,
            "title": "Mandy",
            "release_date": "2018-09-14",
            "overview": "A psychedelic revenge nightmare.",
            "vote_average": 6.5,
            "poster_path": "/mandy.jpg",
        }
        mock_tmdb.poster_url.return_value = "https://image.tmdb.org/t/p/w500/mandy.jpg"
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"tmdb_id": 460885, "media_type": "movie", "reason": "Panos Cosmatos fever dream"},
            )
            payload = json.loads(result)
            mock_tmdb.search_movie_page.assert_not_called()
            mock_tmdb.movie_details.assert_called_once_with(460885)
            self.assertEqual(payload["total_matched"], 1)
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 460885)
            self.assertEqual(payload["items"][0]["title"], "Mandy")
            self.assertEqual(len(registry.cards), 1)
            self.assertEqual(registry.cards[0].tmdb_id, 460885)
            self.assertEqual(registry.cards[0].title, "Mandy")
            self.assertEqual(registry.cards[0].year, 2018)

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_title_only_may_return_multiple_same_name(self, mock_tmdb_cls) -> None:
        """Without year/tmdb_id, disambiguation candidates are still allowed."""
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 3,
            "results": [
                {"id": 460885, "title": "Mandy", "release_date": "2018-09-14", "vote_average": 6.5},
                {"id": 111, "title": "Mandy", "release_date": "1952-07-29", "vote_average": 6.8},
                {"id": 222, "title": "Mandy", "release_date": "2016-01-01", "vote_average": 5.0},
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"title": "Mandy", "media_type": "movie"},
            )
            payload = json.loads(result)
            self.assertEqual(payload["returned"], 3)
            self.assertEqual(len(registry.cards), 3)
            self.assertEqual({c.tmdb_id for c in registry.cards}, {460885, 111, 222})

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_accepts_curator_reason(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 603,
                    "title": "The Matrix",
                    "release_date": "1999-03-31",
                    "overview": "A hacker discovers reality is a simulation.",
                    "vote_average": 8.2,
                }
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {
                    "title": "The Matrix",
                    "media_type": "movie",
                    "reason": "Mind-bending sci-fi that fits your unwatched cyberpunk streak",
                },
            )
            payload = json.loads(result)
            self.assertEqual(
                payload["items"][0]["recommendation_reason"],
                "Mind-bending sci-fi that fits your unwatched cyberpunk streak",
            )
            self.assertEqual(
                registry.cards[0].recommendation_reason,
                "Mind-bending sci-fi that fits your unwatched cyberpunk streak",
            )

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_set_recommendation_reasons_updates_cards(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 603,
                    "title": "The Matrix",
                    "release_date": "1999-03-31",
                    "overview": "A hacker discovers reality is a simulation.",
                    "vote_average": 8.2,
                }
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            await registry.execute("search_tmdb", {"title": "The Matrix", "media_type": "movie"})
            self.assertEqual(registry.cards[0].recommendation_reason, "")
            result = await registry.execute(
                "set_recommendation_reasons",
                {
                    "reasons": [
                        {"tmdb_id": 603, "reason": "British Quatermass energy"},
                        {"tmdb_id": 603, "reason": "TMDB title match"},
                    ]
                },
            )
            payload = json.loads(result)
            self.assertEqual(payload["updated"], 1)
            self.assertEqual(registry.cards[0].recommendation_reason, "British Quatermass energy")

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_show_enriches_tvdb_id(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_tv_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 1438,
                    "name": "The Wire",
                    "first_air_date": "2002-06-02",
                    "overview": "Baltimore drug scene.",
                    "vote_average": 8.7,
                }
            ],
        }
        mock_tmdb.tv_details.return_value = {"external_ids": {"tvdb_id": 79126}}
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"title": "The Wire", "media_type": "show"},
            )
            payload = json.loads(result)
            self.assertEqual(payload["total_matched"], 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 1438)
            self.assertEqual(payload["items"][0]["tvdb_id"], 79126)
            self.assertEqual(payload["items"][0]["title"], "The Wire")

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_search_tmdb_requires_api_key(self, mock_tmdb_cls) -> None:
        del mock_tmdb_cls
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"title": "Obscure Film", "media_type": "movie"},
            )
            payload = json.loads(result)
            self.assertIn("error", payload)

    @patch("projectionist.library.titles.TMDBClient")
    async def test_get_title_detail_tool_returns_tmdb_id(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.movie_details.return_value = {
            "title": "The Matrix",
            "overview": "A hacker discovers reality is a simulation.",
            "vote_average": 8.2,
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute("get_title_detail", {"media_type": "movie", "tmdb_id": 603})
            payload = json.loads(result)
            self.assertEqual(payload["tmdb_id"], 603)
            self.assertEqual(payload["title"], "The Matrix")
            self.assertNotIn("error", payload)

    @patch("projectionist.library.titles.TMDBClient")
    async def test_get_title_detail_tool_reports_missing_metadata(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.movie_details.side_effect = RuntimeError("HTTP 404")

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute("get_title_detail", {"media_type": "movie", "tmdb_id": 999999})
            payload = json.loads(result)
            self.assertEqual(payload["tmdb_id"], 999999)
            self.assertIn("error", payload)

    async def test_add_to_radarr_requires_root_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db,
                Settings(
                    radarr_url="http://radarr",
                    radarr_api_key="secret",
                    radarr_root_folder="",
                    movies_root="",
                ),
                DEFAULT_LENS_ID,
            )
            result = await registry.execute("add_to_radarr", {"tmdb_id": 603, "title": "The Matrix"})
            payload = json.loads(result)
            self.assertIn("error", payload)
            self.assertIn("root folder", payload["error"])
            self.assertEqual(registry.pending_tokens, [])

    async def test_remove_from_arr_resolves_tmdb_id_and_registers_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db,
                Settings(radarr_url="http://radarr", radarr_api_key="secret"),
                DEFAULT_LENS_ID,
            )
            movie = RadarrMovie(
                id=42,
                title="The Producers",
                year=1968,
                tmdb_id=5156,
                monitored=True,
                has_file=True,
            )
            with patch(
                "projectionist.agent.tools.RadarrClient.movie_by_tmdb_id",
                return_value=movie,
            ):
                result = await registry.execute(
                    "remove_from_arr",
                    {
                        "media_type": "movie",
                        "tmdb_id": 5156,
                        "title": "The Producers",
                        "delete_files": True,
                    },
                )
            payload = json.loads(result)
            self.assertIn("confirmation_token", payload)
            self.assertEqual(payload["arr_id"], 42)
            self.assertEqual(
                registry.pending_tokens,
                [{"token": payload["confirmation_token"], "action": "remove_arr"}],
            )

    async def test_remove_from_arr_returns_error_when_not_in_radarr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db,
                Settings(radarr_url="http://radarr", radarr_api_key="secret"),
                DEFAULT_LENS_ID,
            )
            with patch(
                "projectionist.agent.tools.RadarrClient.movie_by_tmdb_id",
                return_value=None,
            ):
                result = await registry.execute(
                    "remove_from_arr",
                    {"media_type": "movie", "tmdb_id": 999, "title": "Missing Movie"},
                )
            payload = json.loads(result)
            self.assertIn("error", payload)
            self.assertIn("not in Radarr", payload["error"])
            self.assertEqual(registry.pending_tokens, [])

    async def test_execute_confirmed_remove_arr_uses_friendly_not_found_error(self) -> None:
        from projectionist.agent.tools import execute_confirmed_action

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            settings = Settings(radarr_url="http://radarr", radarr_api_key="secret")
            token = "remove-token"
            db.save_pending_action(
                token,
                "remove_arr",
                {
                    "action": "remove_arr",
                    "media_type": "movie",
                    "arr_id": 76478,
                    "tmdb_id": 5156,
                    "title": "Rust",
                    "delete_files": True,
                },
            )
            movie = RadarrMovie(
                id=99,
                title="Rust",
                year=2024,
                tmdb_id=5156,
                monitored=True,
                has_file=True,
            )
            with patch(
                "projectionist.agent.tools.RadarrClient.movie_by_tmdb_id",
                return_value=movie,
            ), patch(
                "projectionist.agent.tools.RadarrClient.delete_movie",
                side_effect=RuntimeError(
                    'HTTP 404 from http://radarr/api/v3/movie/99: '
                    '{"message":"Movie with ID 99 does not exist"}'
                ),
            ):
                with self.assertRaises(ArrTitleNotFoundError):
                    await execute_confirmed_action(db, settings, token)

    async def test_create_plex_collection_propose_then_ui_confirm(self) -> None:
        """Propose returns a token; the model cannot redeem it, the UI confirm route can."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            settings = Settings(
                plex_url="http://plex.test",
                plex_token="token",
                plex_tv_section="2",
                features=FeatureFlags(plex_collections_enabled=True),
            )
            registry = ToolRegistry(db, settings, DEFAULT_LENS_ID, user_id="owner-1")
            propose = json.loads(
                await registry.execute(
                    "create_plex_collection",
                    {
                        "title": "Gilligan's Island Collection",
                        "media_type": "show",
                        "rating_keys": ["185560"],
                    },
                )
            )
            self.assertIn("confirmation_token", propose)
            self.assertIn("Confirm button", propose["message"])
            token = propose["confirmation_token"]
            self.assertEqual(
                registry.pending_tokens,
                [{"token": token, "action": "create_plex_collection"}],
            )

            from projectionist.connectors.plex_collections import PlexCollection

            fake = PlexCollection(
                rating_key="col-1",
                title="[CuratorX] Gilligan's Island Collection",
                section_id="2",
                media_type="show",
            )
            with patch(
                "projectionist.connectors.plex_collections.create_collection",
                return_value=fake,
            ) as mock_create:
                refused = json.loads(
                    await registry.execute(
                        "confirm_pending_action",
                        {"confirmation_token": token, "confirmed": True},
                    )
                )
                self.assertFalse(refused.get("ok", True))
                self.assertEqual(refused.get("code"), "confirm_requires_user")
                mock_create.assert_not_called()
                confirmed = await execute_confirmed_action(db, settings, token, user_id="owner-1")
            self.assertEqual(confirmed.get("action"), "create_plex_collection")
            self.assertEqual(confirmed["result"]["rating_key"], "col-1")
            mock_create.assert_called_once()
            with self.assertRaises(RuntimeError):
                await execute_confirmed_action(db, settings, token, user_id="owner-1")

    async def test_confirm_pending_action_can_cancel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            settings = Settings(
                plex_url="http://plex.test",
                plex_token="token",
                plex_movie_section="1",
                features=FeatureFlags(plex_collections_enabled=True),
            )
            registry = ToolRegistry(db, settings, DEFAULT_LENS_ID, user_id="owner-1")
            propose = json.loads(
                await registry.execute(
                    "create_plex_collection",
                    {"title": "Cancel Me", "media_type": "movie"},
                )
            )
            token = propose["confirmation_token"]
            cancelled = json.loads(
                await registry.execute(
                    "confirm_pending_action",
                    {"confirmation_token": token, "confirmed": False},
                )
            )
            self.assertTrue(cancelled.get("cancelled"))
            self.assertTrue(cancelled.get("found"))
            missing = json.loads(
                await registry.execute(
                    "confirm_pending_action",
                    {"confirmation_token": token, "confirmed": True},
                )
            )
            self.assertIn("error", missing)

    async def test_confirm_pending_action_denied_for_guests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(
                db, Settings(), DEFAULT_LENS_ID, user_id="guest-1", user_role="guest"
            )
            result = json.loads(
                await registry.execute(
                    "confirm_pending_action",
                    {"confirmation_token": "anything"},
                )
            )
            self.assertIn("error", result)
            self.assertNotIn("Guests", result["error"])

    def test_system_prompt_instructs_confirm_pending_action_on_assent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("confirm_pending_action", prompt)
            self.assertIn("confirmation_token", prompt)

    def test_system_prompt_keeps_working_narration_in_persona_voice(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            prompt = build_system_prompt(db, lens_id=DEFAULT_LENS_ID)
            self.assertIn("Working narration", prompt)
            self.assertIn("persona's voice", prompt)
            self.assertIn("Searching…", prompt)

    def test_tools_have_no_inlined_genre_fallback_pack(self) -> None:
        import projectionist.agent.tools as tools

        self.assertFalse(hasattr(tools, "_build_gaps_suggested_fallback"))
        gaps = next(
            item
            for item in TOOL_DEFINITIONS
            if item.get("function", {}).get("name") == "find_collection_gaps"
        )
        self.assertNotIn(
            "is_fallback_attempt",
            gaps["function"]["parameters"]["properties"],
        )

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_unresolved_keywords(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = []
        mock_tmdb.search_keywords.return_value = [{"id": 999, "name": "totally different"}]
        mock_tmdb.search_company.return_value = []
        mock_tmdb.discover_movies.return_value = [{"id": 1, "title": "Nope"}]

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "find_collection_gaps",
                {"media_type": "movie", "keywords": "found footage, nonsense combo"},
            )
            payload = json.loads(result)
            self.assertEqual(payload["returned"], 0)
            self.assertTrue(payload.get("keywords_unresolved"))
            self.assertTrue(payload.get("stop_retrying"))
            mock_tmdb.discover_movies.assert_not_called()

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_partial_keywords_use_or(self, mock_tmdb_cls) -> None:
        """Resolved keywords proceed (OR'd); unresolved theme words do not fail the whole call."""
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = []

        def _kw_search(query: str, **_kwargs):
            if query == "based on novel":
                return [{"id": 818, "name": "based on novel"}]
            return [{"id": 1, "name": "unrelated"}]

        mock_tmdb.search_keywords.side_effect = _kw_search
        mock_tmdb.search_company.return_value = []
        mock_tmdb.discover_movies.return_value = [
            {"id": 50, "title": "Novel Film", "release_date": "2001-01-01", "vote_average": 7.2},
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            payload = json.loads(
                await registry.execute(
                    "find_collection_gaps",
                    {"media_type": "movie", "keywords": "based on novel, anthropology jargon"},
                )
            )
            self.assertEqual(payload["returned"], 1)
            call_kwargs = mock_tmdb.discover_movies.call_args.kwargs
            self.assertEqual(call_kwargs.get("with_keywords"), "818")
            self.assertIn("anthropology jargon", payload.get("keywords_unresolved") or [])

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_tv_passes_keywords(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [{"id": 99, "name": "Documentary"}]
        mock_tmdb.search_keywords.return_value = [{"id": 100, "name": "science"}]
        mock_tmdb.search_company.return_value = []
        mock_tmdb.discover_tv.return_value = [
            {
                "id": 700,
                "name": "Science Hour",
                "first_air_date": "2018-01-01",
                "vote_average": 8.0,
                "overview": "science",
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: item,
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "genres": "Documentary",
                            "keywords": "science",
                        },
                    )
                )
            mock_tmdb.discover_tv.assert_called_once()
            self.assertEqual(mock_tmdb.discover_tv.call_args.kwargs.get("with_keywords"), "100")
            self.assertEqual(payload["returned"], 1)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_query_and_company_for_bbc_docs(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [{"id": 99, "name": "Documentary"}]
        mock_tmdb.search_company.return_value = [{"id": 3324, "name": "BBC"}]
        mock_tmdb.search_tv.return_value = [
            {
                "id": 801,
                "name": "Human Planet",
                "first_air_date": "2011-01-13",
                "genre_ids": [99],
                "overview": "BBC anthropology and science of human cultures",
            },
            {
                "id": 802,
                "name": "Cooking Race",
                "first_air_date": "2020-01-01",
                "genre_ids": [35],
                "overview": "reality competition",
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: item,
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "genres": "Documentary",
                            "companies": "BBC",
                            "query": "BBC science anthropology documentary",
                        },
                    )
                )
            mock_tmdb.discover_tv.assert_not_called()
            mock_tmdb.search_tv.assert_called_once()
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(payload["items"][0]["title"], "Human Planet")
            self.assertEqual(payload["companies_resolved"][0]["id"], 3324)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_promotes_bbc_keyword_to_company(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [{"id": 99, "name": "Documentary"}]
        mock_tmdb.search_keywords.return_value = []
        mock_tmdb.search_company.return_value = [{"id": 3324, "name": "BBC"}]
        mock_tmdb.discover_tv.return_value = [
            {
                "id": 900,
                "name": "Planet Earth",
                "first_air_date": "2006-03-05",
                "vote_average": 8.9,
                "overview": "BBC nature",
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: item,
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "genres": "Documentary",
                            "keywords": "bbc",
                        },
                    )
                )
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(mock_tmdb.discover_tv.call_args.kwargs.get("with_companies"), "3324")
            self.assertEqual(payload["companies_resolved"][0]["id"], 3324)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_genre_alias_science(self, mock_tmdb_cls) -> None:
        """Science alias resolves to Science Fiction instead of empty+stop_retrying."""
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_movies.return_value = [
            {"id": 878, "name": "Science Fiction"},
            {"id": 18, "name": "Drama"},
        ]
        mock_tmdb.discover_movies.return_value = [
            {
                "id": 42,
                "title": "Arrival",
                "release_date": "2016-11-11",
                "genre_ids": [878],
                "vote_average": 8.0,
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            payload = json.loads(
                await registry.execute(
                    "find_collection_gaps",
                    {"media_type": "movie", "genres": "Science"},
                )
            )
            mock_tmdb.discover_movies.assert_called_once()
            self.assertEqual(mock_tmdb.discover_movies.call_args.kwargs.get("with_genres"), "878")
            self.assertEqual(payload["returned"], 1)
            self.assertFalse(payload.get("stop_retrying"))
            self.assertEqual(payload["genres_resolved"][0]["name"], "Science Fiction")

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_query_applies_year_range(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [{"id": 36, "name": "History"}]
        mock_tmdb.search_tv.return_value = [
            {
                "id": 1,
                "name": "Old History",
                "first_air_date": "2001-01-01",
                "genre_ids": [36],
                "overview": "history",
            },
            {
                "id": 2,
                "name": "Recent History",
                "first_air_date": "2022-06-01",
                "genre_ids": [36],
                "overview": "history",
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: item,
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "genres": "History",
                            # Short topical needle (not NL ask / not mini-series) keeps search.
                            "query": "civil war history",
                            "year_from": 2018,
                            "year_to": 2025,
                        },
                    )
                )
            mock_tmdb.search_tv.assert_called_once()
            mock_tmdb.discover_tv.assert_not_called()
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(payload["items"][0]["title"], "Recent History")

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_tv_type_and_without_genres(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [
            {"id": 36, "name": "History"},
            {"id": 10765, "name": "Sci-Fi & Fantasy"},
        ]
        mock_tmdb.discover_tv.return_value = [
            {
                "id": 77,
                "name": "Chernobyl",
                "first_air_date": "2019-05-06",
                "vote_average": 8.6,
                "overview": "history",
            },
        ]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: item,
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "genres": "History",
                            "without_genres": "Science",
                            "tv_type": "miniseries",
                            "year_from": 2015,
                        },
                    )
                )
            kwargs = mock_tmdb.discover_tv.call_args.kwargs
            self.assertEqual(kwargs.get("with_type"), "2")
            self.assertEqual(kwargs.get("without_genres"), "10765")
            self.assertEqual(kwargs.get("with_genres"), "36")
            self.assertEqual(payload["returned"], 1)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_empty_themed_fails_closed(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [{"id": 36, "name": "History"}]
        mock_tmdb.discover_tv.return_value = []
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            payload = json.loads(
                await registry.execute(
                    "find_collection_gaps",
                    {
                        "media_type": "show",
                        "genres": "History",
                        "tv_type": "miniseries",
                        "without_genres": "Science Fiction",
                    },
                )
            )
            self.assertEqual(payload["returned"], 0)
            self.assertTrue(payload.get("stop_retrying"))
            self.assertNotIn("suggested_fallback", payload)
            # Honest empty — no second pass that invents History/miniseries identity.
            self.assertEqual(mock_tmdb.discover_tv.call_count, 1)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_unresolved_genre_not_rescued_by_pack(
        self, mock_tmdb_cls
    ) -> None:
        """Empty resolve_genre_ids must fail closed — taxonomy packs cannot substitute ids."""
        mock_tmdb = mock_tmdb_cls.return_value
        # No History / War & Politics on the live list → History stays unresolved.
        mock_tmdb.genre_list_tv.return_value = [{"id": 18, "name": "Drama"}]
        mock_tmdb.discover_tv.return_value = [
            {"id": 87108, "name": "Chernobyl", "overview": "nuclear history"}
        ]
        mock_tmdb.search_keywords.return_value = [{"id": 9672, "name": "based on true story"}]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            payload = json.loads(
                await registry.execute(
                    "find_collection_gaps",
                    {"media_type": "show", "genres": "History", "tv_type": "miniseries"},
                )
            )
            self.assertEqual(payload["returned"], 0)
            self.assertTrue(payload.get("stop_retrying"))
            self.assertIn("History", payload.get("genres_unresolved") or [])
            self.assertEqual(payload.get("items") or [], [])
            mock_tmdb.discover_tv.assert_not_called()
            mock_tmdb.search_keywords.assert_not_called()

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_empty_does_not_inject_genre_identity(
        self, mock_tmdb_cls
    ) -> None:
        """Year-only empty gaps must not invent History/Documentary/miniseries in the tool."""
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.discover_tv.return_value = []
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            payload = json.loads(
                await registry.execute(
                    "find_collection_gaps",
                    {"media_type": "show", "year_from": 2018},
                )
            )
            self.assertEqual(payload["returned"], 0)
            self.assertTrue(payload.get("stop_retrying"))
            mock_tmdb.genre_list_tv.assert_not_called()
            self.assertEqual(mock_tmdb.discover_tv.call_count, 1)
            kwargs = mock_tmdb.discover_tv.call_args.kwargs
            self.assertFalse(kwargs.get("with_genres"))
            self.assertFalse(kwargs.get("with_type"))

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_history_miniseries_nl_uses_discover(
        self, mock_tmdb_cls
    ) -> None:
        """NL history-miniseries asks must not search_tv the sentence (wrong IDs)."""
        mock_tmdb = mock_tmdb_cls.return_value
        # Real TMDB TV genres: no History — only War & Politics (plus Drama, etc.).
        mock_tmdb.genre_list_tv.return_value = [
            {"id": 18, "name": "Drama"},
            {"id": 10768, "name": "War & Politics"},
            {"id": 10765, "name": "Sci-Fi & Fantasy"},
        ]

        def _discover_tv(**kwargs):
            if kwargs.get("with_genres") == "10768":
                return [
                    {
                        "id": 46518,
                        "name": "Masters of the Air",
                        "first_air_date": "2024-01-26",
                        "genre_ids": [18, 10768],
                        "vote_average": 8.0,
                        "overview": "World War II bomber crews",
                        "poster_path": "/motair.jpg",
                    },
                    {
                        "id": 0,
                        "name": "Broken Id",
                        "first_air_date": "2020-01-01",
                        "genre_ids": [10768],
                        "overview": "should be dropped",
                    },
                ]
            if kwargs.get("with_keywords"):
                return [
                    {
                        "id": 87108,
                        "name": "Chernobyl",
                        "first_air_date": "2019-05-06",
                        "genre_ids": [18],
                        "vote_average": 8.6,
                        "overview": "Workers at the Chernobyl nuclear power plant",
                        "poster_path": "/chernobyl.jpg",
                    },
                    {
                        "id": 999001,
                        "name": "True Crime Serial",
                        "first_air_date": "2022-01-01",
                        "genre_ids": [80, 18],
                        "overview": "A modern murder investigation in a coastal town",
                    },
                ]
            return []

        mock_tmdb.discover_tv.side_effect = lambda **kwargs: _discover_tv(**kwargs)

        def _search_keywords(q: str, **_kwargs):
            needle = str(q or "").casefold()
            if "true story" in needle:
                return [{"id": 9672, "name": "based on true story"}]
            if "historical" in needle:
                return [{"id": 159289, "name": "historical event"}]
            if "world war" in needle:
                return [{"id": 1956, "name": "world war ii"}]
            return []

        mock_tmdb.search_keywords.side_effect = _search_keywords
        mock_tmdb.poster_url.return_value = "https://image.tmdb.org/t/p/w500/chernobyl.jpg"
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: {
                    **item,
                    "external_ids": {"tvdb_id": 360893},
                },
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "query": (
                                "Any good recent history miniseries that aren't science-focused?"
                            ),
                        },
                    )
                )
            mock_tmdb.search_tv.assert_not_called()
            genre_calls = [
                c
                for c in mock_tmdb.discover_tv.call_args_list
                if c.kwargs.get("with_genres") == "10768"
            ]
            self.assertTrue(genre_calls, "History must alias to War & Politics on TV")
            kwargs = genre_calls[0].kwargs
            self.assertEqual(kwargs.get("with_type"), "2")
            self.assertEqual(kwargs.get("without_genres"), "10765")
            self.assertEqual(kwargs.get("year_from"), datetime.now().year - 8)
            titles = {item["title"] for item in payload["items"]}
            ids = {item["tmdb_id"] for item in payload["items"]}
            self.assertIn("Masters of the Air", titles)
            self.assertIn("Chernobyl", titles)
            self.assertIn(87108, ids)
            self.assertNotIn("Broken Id", titles)
            self.assertNotIn("True Crime Serial", titles)
            self.assertFalse(payload.get("stop_retrying"))

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_find_collection_gaps_tv_type_with_query_still_discovers(
        self, mock_tmdb_cls
    ) -> None:
        """tv_type must win over free-text query so search cannot bypass miniseries."""
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [
            {"id": 10768, "name": "War & Politics"},
        ]
        mock_tmdb.discover_tv.return_value = [
            {
                "id": 87108,
                "name": "Chernobyl",
                "first_air_date": "2019-05-06",
                "genre_ids": [18],
                "overview": "Chernobyl Soviet history",
            }
        ]
        mock_tmdb.search_keywords.return_value = [{"id": 9672, "name": "based on true story"}]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            with patch(
                "projectionist.agent.tools._enrich_show_external_ids",
                side_effect=lambda item, _tmdb, **_kwargs: item,
            ):
                payload = json.loads(
                    await registry.execute(
                        "find_collection_gaps",
                        {
                            "media_type": "show",
                            "genres": "History",
                            "tv_type": "miniseries",
                            "query": "history miniseries",
                            "year_from": 2018,
                        },
                    )
                )
            mock_tmdb.search_tv.assert_not_called()
            self.assertTrue(
                any(c.kwargs.get("with_type") == "2" for c in mock_tmdb.discover_tv.call_args_list)
            )
            self.assertEqual(payload["items"][0]["tmdb_id"], 87108)

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_explore_genre_passes_tv_type_and_without_genres(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [
            {"id": 36, "name": "History"},
            {"id": 10765, "name": "Sci-Fi & Fantasy"},
        ]
        mock_tmdb.discover_tv.return_value = []
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            await registry.execute(
                "explore_genre",
                {
                    "genre": "History",
                    "media_type": "show",
                    "include_missing": True,
                    "tv_type": "miniseries",
                    "without_genres": "Science",
                },
            )
            kwargs = mock_tmdb.discover_tv.call_args.kwargs
            self.assertEqual(kwargs.get("with_type"), "2")
            self.assertEqual(kwargs.get("without_genres"), "10765")

    @patch("projectionist.agent.tools.TMDBClient")
    async def test_explore_genre_unresolved_does_not_discover(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.genre_list_tv.return_value = [{"id": 18, "name": "Drama"}]
        mock_tmdb.discover_tv.return_value = [{"id": 1, "name": "Nope"}]
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            payload = json.loads(
                await registry.execute(
                    "explore_genre",
                    {
                        "genre": "NotAFacet",
                        "media_type": "show",
                        "include_missing": True,
                    },
                )
            )
            mock_tmdb.discover_tv.assert_not_called()
            self.assertEqual(payload.get("returned_missing"), 0)

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_mismatched_pinned_id_falls_back_to_title(self, mock_tmdb_cls) -> None:
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.movie_details.return_value = {
            "id": 11,
            "title": "Star Wars",
            "release_date": "1977-05-25",
        }
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 603,
                    "title": "The Matrix",
                    "release_date": "1999-03-31",
                    "overview": "Wake up",
                }
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            result = await registry.execute(
                "search_tmdb",
                {"media_type": "movie", "title": "The Matrix", "tmdb_id": 11, "year": 1999},
            )
            payload = json.loads(result)
            self.assertNotIn("error", payload)
            self.assertEqual(payload["returned"], 1)
            self.assertEqual(payload["items"][0]["tmdb_id"], 603)
            self.assertEqual(payload["items"][0]["title"], "The Matrix")
            mock_tmdb.search_movie_page.assert_called_once()

    @patch("projectionist.library.external_search.TMDBClient")
    async def test_search_tmdb_replaces_prior_gap_discussed_cards(self, mock_tmdb_cls) -> None:
        """Targeted search_tmdb must not leave earlier discover junk on the rail."""
        from projectionist.models.schemas import TitleCard

        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 9426,
                    "title": "Hardware",
                    "release_date": "1990-09-14",
                    "overview": "Cyberpunk",
                }
            ],
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            registry = ToolRegistry(db, Settings(tmdb_api_key="test-key"), DEFAULT_LENS_ID)
            registry._recommendation_context = True
            registry._discussed_cards.append(
                TitleCard(media_type="movie", title="Lord of Illusions", year=1995, tmdb_id=9991)
            )
            result = await registry.execute(
                "search_tmdb",
                {"media_type": "movie", "title": "Hardware", "year": 1990},
            )
            payload = json.loads(result)
            self.assertEqual(payload["returned"], 1)
            discussed = registry.discussed_cards
            self.assertEqual(len(discussed), 1)
            self.assertEqual(discussed[0].title, "Hardware")
            self.assertEqual(discussed[0].tmdb_id, 9426)

if __name__ == "__main__":
    unittest.main()
