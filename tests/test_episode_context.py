"""Episode page (new look): per-member progress, season strip, TMDB credits."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from projectionist.library import member_progress
from projectionist.library.db import Database
from projectionist.library.episode_context import attach_episode_context, tmdb_season_extras
from projectionist.library.episodes import get_episode_detail


class _Client:
    def backdrop_url(self, path, size="w1280"):
        return f"https://img.example/{size}{path}" if path else ""

    def profile_url(self, path, size="w185"):
        return f"https://img.example/{size}{path}" if path else ""


SEASON_2 = {
    "episodes": [
        {"episode_number": 1, "still_path": "/s1.jpg", "overview": "One."},
        {
            "episode_number": 2,
            "still_path": "/s2.jpg",
            "overview": "Two from TMDB.",
            "guest_stars": [
                {"id": 11, "name": "Guest Person", "character": "Visitor", "profile_path": "/g.jpg"}
            ],
            "crew": [
                {"id": 21, "name": "Writer Person", "job": "Writer"},
                {"id": 22, "name": "Director Person", "job": "Director"},
                {"id": 21, "name": "Writer Person", "job": "Story"},
            ],
        },
    ]
}


class EpisodeContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "t.db")
        self.show_id = self.db.upsert_library_item(
            {
                "rating_key": "show-1",
                "media_type": "show",
                "title": "Placeholder Show",
                "year": 2019,
                "tmdb_id": 500,
                "content_rating": "TV-14",
                "genres": ["Drama"],
            }
        )
        for season, number, key in (
            (1, 9, "e-109"),
            (2, 1, "e-201"),
            (2, 2, "e-202"),
            (3, 1, "e-301"),
        ):
            self.db.upsert_library_episode(
                {
                    "show_item_id": self.show_id,
                    "rating_key": key,
                    "season_number": season,
                    "episode_number": number,
                    "title": f"Episode {key}",
                    "runtime_minutes": 50,
                    # Household-wide counter: must never decide a member's state.
                    "view_count": 3,
                }
            )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _detail(self, key: str, user_id: str, settings=None):
        payload = get_episode_detail(self.db, key)
        return attach_episode_context(
            self.db,
            settings or MagicMock(tmdb_api_key="", plex_url="", plex_token=""),
            user_id,
            payload,
        )

    def test_progress_is_per_member(self) -> None:
        member_progress.record_progress(
            self.db, "member-a", "e-201", offset_ms=600_000, duration_ms=3_000_000
        )
        mine = self._detail("e-201", "member-a")
        self.assertEqual(mine["resume"]["minutes_left"], 40)
        self.assertFalse(mine["watched"])
        other = self._detail("e-201", "member-b")
        self.assertIsNone(other["resume"])
        self.assertFalse(other["watched"])
        self.assertEqual(other["progress"]["offset_ms"], 0)

    def test_season_strip_marks_current_and_member_watched(self) -> None:
        member_progress.mark_watched(self.db, "member-a", "e-201", watched=True)
        payload = self._detail("e-202", "member-a")
        strip = payload["season_episodes"]
        self.assertEqual([e["rating_key"] for e in strip], ["e-201", "e-202"])
        self.assertTrue(strip[0]["progress"]["completed"])
        self.assertTrue(strip[1]["current"])
        self.assertEqual(payload["show"]["content_rating"], "TV-14")

    def test_neighbors_cross_season_boundaries(self) -> None:
        payload = self._detail("e-201", "member-a")
        self.assertEqual(payload["prev_episode"]["rating_key"], "e-109")
        self.assertEqual(payload["next_episode"]["rating_key"], "e-202")
        last = self._detail("e-202", "member-a")
        self.assertEqual(last["next_episode"]["rating_key"], "e-301")
        self.assertIsNone(self._detail("e-301", "member-a")["next_episode"])

    def test_tmdb_extras(self) -> None:
        extras = tmdb_season_extras(SEASON_2, 2, _Client())
        self.assertEqual(extras["stills"][1], "https://img.example/w780/s1.jpg")
        self.assertEqual(extras["guest_stars"][0]["character"], "Visitor")
        self.assertEqual([w["name"] for w in extras["writers"]], ["Writer Person"])
        self.assertEqual([d["tmdb_person_id"] for d in extras["directors"]], [22])

    @patch("projectionist.connectors.tmdb.TMDBClient")
    def test_attach_uses_one_tmdb_season_call(self, mock_cls) -> None:
        client = mock_cls.return_value
        client.tv_season_details.return_value = SEASON_2
        client.backdrop_url.side_effect = _Client().backdrop_url
        client.profile_url.side_effect = _Client().profile_url
        payload = self._detail(
            "e-202", "member-a", MagicMock(tmdb_api_key="k", plex_url="", plex_token="")
        )
        client.tv_season_details.assert_called_once_with(500, 2)
        self.assertEqual(payload["still_url"], "https://img.example/w780/s2.jpg")
        self.assertEqual(payload["prev_episode"]["still_url"], "https://img.example/w780/s1.jpg")
        self.assertEqual(payload["next_episode"]["still_url"], None)
        self.assertEqual(payload["episode"]["summary"], "Two from TMDB.")
        self.assertEqual(payload["guest_stars"][0]["name"], "Guest Person")

    @patch("projectionist.connectors.tmdb.TMDBClient")
    def test_tmdb_failure_leaves_page_usable(self, mock_cls) -> None:
        mock_cls.return_value.tv_season_details.side_effect = RuntimeError("down")
        payload = self._detail(
            "e-202", "member-a", MagicMock(tmdb_api_key="k", plex_url="", plex_token="")
        )
        self.assertIsNone(payload["still_url"])
        self.assertEqual(payload["guest_stars"], [])
        self.assertEqual(len(payload["season_episodes"]), 2)


if __name__ == "__main__":
    unittest.main()
