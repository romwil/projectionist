"""Tests for TV season and episode air dates (Plex primary, TMDB fallback)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.library.db import Database
from projectionist.library.episode_context import attach_episode_context
from projectionist.library.episodes import (
    get_episode_detail,
    normalize_iso_date,
    query_show_seasons,
)


class _FakeTMDBClient:
    """Stub TMDB client returning deterministic season air dates."""

    calls: list[tuple[int, int]] = []
    seasons: dict[int, list[dict]] = {}

    def __init__(self, api_key: str, timeout: int = 8) -> None:
        self.api_key = api_key
        self.timeout = timeout

    def tv_season_details(self, tmdb_id: int, season_number: int) -> dict:
        self.__class__.calls.append((tmdb_id, season_number))
        return {"episodes": list(self.__class__.seasons.get(season_number, []))}

    @staticmethod
    def backdrop_url(path: str | None, size: str = "w780") -> str:
        return f"https://img.example/{size}{path}" if path else ""

    @staticmethod
    def profile_url(path: str | None) -> str:
        return f"https://img.example/w185{path}" if path else ""


class EpisodeAirDatesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        self.db.upsert_library_items(
            [
                {
                    "title": "Harbor Lights",
                    "media_type": "show",
                    "year": 2015,
                    "rating_key": "show-100",
                    "tmdb_id": 4040,
                    "tvdb_id": None,
                    "imdb_id": None,
                }
            ]
        )
        show = self.db.library_item_by_title("Harbor Lights", media_type="show")
        assert show is not None
        self.show_id = int(show["id"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_normalize_iso_date_handles_valid_and_invalid_values(self) -> None:
        self.assertEqual(normalize_iso_date("2015-05-05"), "2015-05-05")
        self.assertEqual(normalize_iso_date("2015-05-05T19:00:00Z"), "2015-05-05")
        self.assertIsNone(normalize_iso_date(""))
        self.assertIsNone(normalize_iso_date(None))
        self.assertIsNone(normalize_iso_date("not-a-date"))
        self.assertIsNone(normalize_iso_date("2015-02-30"))

    def test_query_show_seasons_exposes_episode_air_dates_and_season_bounds(self) -> None:
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-101",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot",
                    "runtime_minutes": 44,
                    "view_count": 1,
                    "aired_at": "2015-10-12",
                },
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-102",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Storm Surge",
                    "runtime_minutes": 45,
                    "view_count": 0,
                    "aired_at": "2016-02-14",
                },
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-201",
                    "season_number": 2,
                    "episode_number": 1,
                    "title": "Low Tide",
                    "runtime_minutes": 46,
                    "view_count": 0,
                    "aired_at": "not-valid",
                },
            ]
        )

        payload = query_show_seasons(self.db, show_id=self.show_id)
        seasons = payload["seasons"]
        self.assertEqual(len(seasons), 2)

        s1 = seasons[0]
        self.assertEqual(s1["air_date_first"], "2015-10-12")
        self.assertEqual(s1["air_date_last"], "2016-02-14")
        self.assertEqual(s1["episodes"][0]["air_date"], "2015-10-12")
        self.assertEqual(s1["episodes"][1]["air_date"], "2016-02-14")

        s2 = seasons[1]
        self.assertIsNone(s2["air_date_first"])
        self.assertIsNone(s2["air_date_last"])
        self.assertIsNone(s2["episodes"][0]["air_date"])

    def test_query_show_seasons_falls_back_to_tmdb_only_for_missing_dates(self) -> None:
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-101",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot",
                    "aired_at": "2015-05-05",
                },
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-201",
                    "season_number": 2,
                    "episode_number": 1,
                    "title": "Next Watch",
                    "aired_at": "",
                },
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-202",
                    "season_number": 2,
                    "episode_number": 2,
                    "title": "Deep Water",
                    "aired_at": None,
                },
            ]
        )

        _FakeTMDBClient.calls = []
        _FakeTMDBClient.seasons = {
            2: [
                {"episode_number": 1, "air_date": "2016-09-18"},
                {"episode_number": 2, "air_date": "2016-09-25"},
            ]
        }
        settings = SimpleNamespace(tmdb_api_key="test-key")
        with patch("projectionist.connectors.tmdb.TMDBClient", _FakeTMDBClient):
            payload = query_show_seasons(self.db, show_id=self.show_id, settings=settings)

        # Season 1 already had Plex air dates, so TMDB is only called for season 2.
        self.assertEqual(_FakeTMDBClient.calls, [(4040, 2)])
        s2 = payload["seasons"][1]
        self.assertEqual(s2["air_date_first"], "2016-09-18")
        self.assertEqual(s2["air_date_last"], "2016-09-25")
        self.assertEqual(s2["episodes"][0]["air_date"], "2016-09-18")
        self.assertEqual(s2["episodes"][1]["air_date"], "2016-09-25")

    def test_episode_detail_and_context_include_air_dates_with_tmdb_fallback(self) -> None:
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-201",
                    "season_number": 2,
                    "episode_number": 1,
                    "title": "Morning Fog",
                    "aired_at": "2016-09-18",
                },
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-202",
                    "season_number": 2,
                    "episode_number": 2,
                    "title": "Signal Fire",
                    "aired_at": "",
                },
                {
                    "show_item_id": self.show_id,
                    "rating_key": "ep-203",
                    "season_number": 2,
                    "episode_number": 3,
                    "title": "Night Bell",
                    "aired_at": "",
                },
            ]
        )

        _FakeTMDBClient.calls = []
        _FakeTMDBClient.seasons = {
            2: [
                {"episode_number": 1, "air_date": "2016-09-18"},
                {"episode_number": 2, "air_date": "2016-09-25"},
                {"episode_number": 3, "air_date": "2016-10-02"},
            ]
        }
        base = get_episode_detail(self.db, "ep-202")
        self.assertEqual(base["prev_episode"]["air_date"], "2016-09-18")
        self.assertIsNone(base["episode"]["air_date"])

        settings = SimpleNamespace(tmdb_api_key="test-key", plex_url="", plex_token="")
        with patch("projectionist.connectors.tmdb.TMDBClient", _FakeTMDBClient):
            enriched = attach_episode_context(self.db, settings, "user-1", base)

        self.assertEqual(enriched["episode"]["air_date"], "2016-09-25")
        self.assertEqual(enriched["prev_episode"]["air_date"], "2016-09-18")
        self.assertEqual(enriched["next_episode"]["air_date"], "2016-10-02")
        self.assertEqual(
            [ep["air_date"] for ep in enriched["season_episodes"]],
            ["2016-09-18", "2016-09-25", "2016-10-02"],
        )


if __name__ == "__main__":
    unittest.main()
