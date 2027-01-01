"""Person page (new look): per-member watched state, where to start, Search beyond."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from projectionist.library import member_progress
from projectionist.library.db import Database
from projectionist.library.person_beyond import beyond_count, beyond_credits
from projectionist.library.person_member import start_with, watched_keys


def _movie(db: Database, key: str, title: str, tmdb_id: int, credit: dict) -> int:
    return db.upsert_library_item(
        {
            "rating_key": key,
            "media_type": "movie",
            "title": title,
            "year": 2001,
            "tmdb_id": tmdb_id,
            "structured_credits": [{"tmdb_person_id": 7, "name": "Placeholder Person", **credit}],
        }
    )


class WatchedKeysTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "t.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_watched_is_per_member(self) -> None:
        _movie(self.db, "rk-1", "Title One", 101, {"department": "Acting", "character": "A"})
        _movie(self.db, "rk-2", "Title Two", 102, {"department": "Acting", "character": "B"})
        member_progress.mark_watched(self.db, "member-a", "rk-1", watched=True)
        titles = [
            {"rating_key": "rk-1", "media_type": "movie"},
            {"rating_key": "rk-2", "media_type": "movie"},
        ]
        self.assertEqual(watched_keys(self.db, {"id": "member-a"}, titles), {"rk-1"})
        self.assertEqual(watched_keys(self.db, {"id": "member-b"}, titles), set())
        self.assertEqual(watched_keys(self.db, {"id": ""}, titles), set())

    def test_in_progress_is_not_watched(self) -> None:
        _movie(self.db, "rk-1", "Title One", 101, {"department": "Acting", "character": "A"})
        member_progress.record_progress(
            self.db, "member-a", "rk-1", offset_ms=60_000, duration_ms=6_000_000
        )
        titles = [{"rating_key": "rk-1", "media_type": "movie"}]
        self.assertEqual(watched_keys(self.db, {"id": "member-a"}, titles), set())


class StartWithTests(unittest.TestCase):
    def test_prefers_directed_then_named_part_and_skips_watched(self) -> None:
        titles = [
            {"rating_key": "a", "title": "Cameo", "year": 2000, "department": "Crew", "rating": 9},
            {
                "rating_key": "b",
                "title": "Lead Role",
                "year": 2003,
                "character": "Hero",
                "rating": 7,
            },
            {
                "rating_key": "c",
                "title": "Their Film",
                "year": 2010,
                "job": "Director",
                "rating": 6,
            },
        ]
        pick = start_with(titles, set())
        assert pick is not None
        self.assertEqual(pick["rating_key"], "c")
        self.assertEqual(pick["sentence"], "Start with Their Film (2010), which they directed.")
        pick = start_with(titles, {"c"})
        assert pick is not None
        self.assertEqual(pick["sentence"], "Start with Lead Role (2003), with them as Hero.")
        self.assertIsNone(start_with(titles, {"a", "b", "c"}))


class BeyondCreditsTests(unittest.TestCase):
    def test_drops_owned_talk_shows_and_self_and_merges_roles(self) -> None:
        credits = {
            "cast": [
                {"id": 1, "media_type": "movie", "character": "Lead", "popularity": 5},
                {"id": 2, "media_type": "movie", "character": "Owned", "popularity": 9},
                {"id": 3, "media_type": "tv", "character": "Self", "popularity": 50},
                {"id": 4, "media_type": "tv", "genre_ids": [10767], "popularity": 40},
                {"id": 5, "media_type": "tv", "character": "Captain", "popularity": 8},
            ],
            "crew": [{"id": 1, "media_type": "movie", "job": "Director"}],
        }
        out = beyond_credits(credits, owned_movies={2}, owned_shows=set())
        self.assertEqual([(c["media_type"], c["id"]) for c in out], [("show", 5), ("movie", 1)])
        self.assertEqual(out[1]["role"], "Lead · Director")
        self.assertEqual(beyond_count(credits, owned_movies={2}, owned_shows=set()), 2)
        self.assertEqual(beyond_credits(None, owned_movies=(), owned_shows=()), [])


class PersonApiMemberTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        self._tmpdir.cleanup()

    def _settings(self, tmdb_key: str) -> MagicMock:
        settings = MagicMock()
        settings.tmdb_api_key = tmdb_key
        settings.features.multi_user_enabled = False
        return settings

    def test_person_payload_has_member_fields_without_tmdb(self) -> None:
        _movie(self.db, "rk-9", "Title Nine", 909, {"department": "Directing", "job": "Director"})
        with patch.object(self.app_mod, "_settings", return_value=self._settings("")):
            response = self.client.get("/api/person/7")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIsNone(payload["beyond_count"])
        self.assertEqual(payload["watched_count"], 0)
        self.assertFalse(payload["titles"][0]["watched"])
        self.assertEqual(payload["start_with"]["rating_key"], "rk-9")
        self.assertIn("name", payload["curator"])

    def test_a_person_has_a_page_by_our_own_number(self) -> None:
        item_id = self.db.upsert_library_item(
            {
                "rating_key": "rk-10",
                "media_type": "movie",
                "title": "Title Ten",
                "year": 2001,
                "facts_from": "plex",
                "structured_credits": [
                    {
                        "source": "plex",
                        "source_id": "aaaa",
                        "name": "Placeholder Person",
                        "department": "Directing",
                        "job": "Director",
                    }
                ],
            }
        )
        number = self.db.list_credits_for_item(item_id)[0]["person_id"]
        with patch.object(self.app_mod, "_settings", return_value=self._settings("tmdb")), patch(
            "projectionist.connectors.tmdb.TMDBClient", side_effect=AssertionError("asked TMDB")
        ):
            response = self.client.get(f"/api/person/p{number}")
            self.assertEqual(self.client.get("/api/person/p99999").status_code, 404)
            self.assertEqual(self.client.get("/api/person/pickle").status_code, 404)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["name"], "Placeholder Person")
        self.assertEqual(payload["known_for_department"], "Directing")
        self.assertEqual([t["title"] for t in payload["titles"]], ["Title Ten"])
        self.assertEqual(payload["in_library_count"], 1)
        self.assertIsNone(payload["beyond_count"])
        self.assertEqual(payload["start_with"]["rating_key"], "rk-10")

    def test_beyond_needs_tmdb(self) -> None:
        import projectionist.web.library_routes as library_routes

        with patch.object(library_routes, "_settings", return_value=self._settings("")):
            response = self.client.get("/api/person/7/beyond")
        self.assertEqual(response.status_code, 503)

    @patch("projectionist.connectors.tmdb.TMDBClient")
    def test_beyond_lists_unowned_credits(self, mock_tmdb_cls) -> None:
        import projectionist.web.library_routes as library_routes

        _movie(self.db, "rk-9", "Title Nine", 909, {"department": "Acting", "character": "A"})
        mock_tmdb = mock_tmdb_cls.return_value
        mock_tmdb.person_details.return_value = {
            "id": 7,
            "name": "Placeholder Person",
            "combined_credits": {
                "cast": [
                    {"id": 909, "media_type": "movie", "character": "A"},
                    {"id": 910, "media_type": "movie", "title": "Title Ten", "character": "B"},
                ],
                "crew": [],
            },
        }
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""
        with patch.object(library_routes, "_settings", return_value=self._settings("tmdb")):
            response = self.client.get("/api/person/7/beyond")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["tmdb_id"], 910)
        self.assertEqual(payload["items"][0]["role"], "B")
        self.assertFalse(payload["items"][0]["already_queued"])


if __name__ == "__main__":
    unittest.main()
