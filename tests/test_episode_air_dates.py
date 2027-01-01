"""Tests for TV season and episode air dates (the media server first, then TVmaze)."""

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


def _aired(**dates: str):
    """TVmaze's episodes, as ``s2e1="2016-09-18"``."""
    found = []
    for name, day in dates.items():
        season, number = name[1:].split("e")
        found.append({"id": 1, "season": int(season), "episode": int(number), "title": "", "overview": "",
                      "air_date": day, "runtime_minutes": None, "still_url": ""})

    def episodes(show, season=None, **_kwargs):
        return [e for e in found if season in (None, e["season"])]

    return patch("projectionist.library.episode_facts.episodes", side_effect=episodes)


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
                    "tvdb_id": 7001,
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

    def test_query_show_seasons_asks_tvmaze_only_for_missing_dates(self) -> None:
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

        with _aired(s2e1="2016-09-18", s2e2="2016-09-25") as asked:
            payload = query_show_seasons(self.db, show_id=self.show_id, settings=SimpleNamespace())

        # Season 1 already had its dates, so only season 2 is asked about.
        self.assertEqual([call.kwargs["season"] for call in asked.call_args_list], [2])
        s2 = payload["seasons"][1]
        self.assertEqual(s2["air_date_first"], "2016-09-18")
        self.assertEqual(s2["air_date_last"], "2016-09-25")
        self.assertEqual(s2["episodes"][0]["air_date"], "2016-09-18")
        self.assertEqual(s2["episodes"][1]["air_date"], "2016-09-25")

    def test_episode_detail_and_context_include_air_dates_from_tvmaze(self) -> None:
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

        base = get_episode_detail(self.db, "ep-202")
        self.assertEqual(base["prev_episode"]["air_date"], "2016-09-18")
        self.assertIsNone(base["episode"]["air_date"])

        settings = SimpleNamespace(plex_url="", plex_token="")
        with (
            _aired(s2e1="2016-09-18", s2e2="2016-09-25", s2e3="2016-10-02"),
            patch("projectionist.library.episode_facts.people", return_value={}),
        ):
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
