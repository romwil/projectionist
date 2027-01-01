"""Episode page (new look): per-member progress, season strip, credits."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from projectionist.library import member_progress
from projectionist.library.db import Database
from projectionist.library.episode_context import attach_episode_context
from projectionist.library.episodes import get_episode_detail


def _episode(number: int, **facts):
    return {"url": f"https://www.tvmaze.com/episodes/{90 + number}", "id": 90 + number, "season": 2, "episode": number, "title": "", "overview": "", "air_date": "",
            "runtime_minutes": None, "still_url": f"https://img.example/s{number}.jpg", **facts}


PEOPLE = {
    "guest_stars": [{"name": "Guest Person", "character": "Visitor", "profile_url": ""}],
    "writers": [{"name": "Writer Person", "character": "", "profile_url": ""}],
    "directors": [],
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
            settings or MagicMock(plex_url="", plex_token=""),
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

    @patch("projectionist.library.episode_facts.people", return_value=PEOPLE)
    @patch("projectionist.library.episode_facts.episodes")
    def test_stills_story_and_guests_come_from_tvmaze(self, episodes, people) -> None:
        with self.db.connect() as conn:
            guest = conn.execute(
                "INSERT INTO people (name, created_at) VALUES ('Guest Person', 0)"
            ).lastrowid
        episodes.return_value = [_episode(1), _episode(2, overview="Two, told.")]
        payload = self._detail("e-202", "member-a")
        self.assertEqual(episodes.call_args.kwargs["season"], 2)
        people.assert_called_once_with(92)
        self.assertEqual(payload["guest_stars"][0]["person_id"], guest)
        self.assertEqual(payload["still_url"], "/api/library/art/episode/e-202?id_type=rating_key&kind=thumb")
        self.assertEqual(payload["prev_episode"]["still_url"], "/api/library/art/episode/e-201?id_type=rating_key&kind=thumb")
        self.assertEqual(payload["next_episode"]["still_url"], None)
        self.assertEqual(payload["episode"]["summary"], "Two, told.")
        self.assertEqual(payload["guest_stars"][0]["name"], "Guest Person")
        self.assertEqual(payload["writers"][0]["name"], "Writer Person")
        self.assertEqual(payload["facts_from"], "https://www.tvmaze.com/episodes/92")

    @patch("projectionist.library.episode_facts.episodes", return_value=[])
    def test_tvmaze_away_leaves_the_page_usable(self, _episodes) -> None:
        payload = self._detail("e-202", "member-a")
        self.assertIsNone(payload["still_url"])
        self.assertEqual(payload["guest_stars"], [])
        self.assertEqual(payload["facts_from"], "")
        self.assertEqual(len(payload["season_episodes"]), 2)


if __name__ == "__main__":
    unittest.main()
