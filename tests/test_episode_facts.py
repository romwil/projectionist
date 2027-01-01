"""Episodes' dates, stories, stills and guests from TVmaze, without a key."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from projectionist.connectors import tvmaze
from projectionist.library import episode_facts

SHOW = {"tvdb_id": 7001, "imdb_id": ""}
ANSWERS = {
    "/lookup/shows?thetvdb=7001": {"id": 9, "url": "https://www.tvmaze.com/shows/9/example"},
    "/shows/9/episodes?specials=1": [
        {
            "id": 91,
            "season": 2,
            "number": 1,
            "url": "https://www.tvmaze.com/episodes/91/fog",
            "name": "Morning Fog",
            "airdate": "2016-09-18",
            "runtime": 44,
            "summary": "<p>The <b>fog</b> &amp; the harbor.</p>",
            "image": {"medium": "https://static.tvmaze.com/m.jpg", "original": "https://static.tvmaze.com/o.jpg"},
        },
        {"id": 92, "season": 2, "number": None, "name": "A special", "airdate": ""},
        {"id": 93, "season": 3, "number": 1, "name": "Return", "airdate": "", "image": None, "summary": None},
    ],
    "/episodes/91?embed[]=guestcast&embed[]=guestcrew": {"_embedded": {"guestcast": [
        {
            "person": {"name": "Guest Person", "image": {"medium": "https://static.tvmaze.com/g.jpg"}},
            "character": {"name": "Visitor"},
        }
    ], "guestcrew": [
        {"guestCrewType": "Writer", "person": {"name": "Writer Person"}},
        {"guestCrewType": "Story", "person": {"name": "Writer Person"}},
        {"guestCrewType": "Director", "person": {"name": "Director Person"}},
        {"guestCrewType": "Gaffer", "person": {"name": "Somebody Else"}},
    ]}},
}


def answer(url: str, **_kwargs):
    return ANSWERS[url.removeprefix("https://api.tvmaze.com")]


class EpisodeFactsTests(unittest.TestCase):
    def setUp(self) -> None:
        tvmaze.forget()
        patcher = patch.object(tvmaze, "request_json", side_effect=answer)
        self.calls = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(tvmaze.forget)

    def test_a_seasons_episodes(self) -> None:
        episodes = episode_facts.episodes(SHOW, season=2)
        self.assertEqual(
            episodes,
            [
                {
                    "id": 91,
                    "url": "https://www.tvmaze.com/episodes/91/fog",
                    "season": 2,
                    "episode": 1,
                    "title": "Morning Fog",
                    "overview": "The fog & the harbor.",
                    "air_date": "2016-09-18",
                    "runtime_minutes": 44,
                    "still_url": "https://static.tvmaze.com/o.jpg",
                }
            ],
        )

    def test_every_season_when_none_is_named(self) -> None:
        found = episode_facts.episodes(SHOW)
        self.assertEqual([(e["season"], e["episode"]) for e in found], [(2, 1), (3, 1)])
        self.assertEqual((found[1]["still_url"], found[1]["overview"], found[1]["air_date"]), ("", "", ""))

    def test_guests_writers_and_directors(self) -> None:
        people = episode_facts.people(91)
        self.assertEqual(
            people["guest_stars"],
            [{"name": "Guest Person", "character": "Visitor", "profile_url": "https://static.tvmaze.com/g.jpg"}],
        )
        self.assertEqual([p["name"] for p in people["writers"]], ["Writer Person"])
        self.assertEqual([p["name"] for p in people["directors"]], ["Director Person"])

    def test_a_show_without_public_numbers_asks_nobody(self) -> None:
        self.assertEqual(episode_facts.episodes({"tvdb_id": None, "imdb_id": None}), [])
        self.calls.assert_not_called()

    def test_tvmaze_away_leaves_the_page_usable(self) -> None:
        self.calls.side_effect = RuntimeError("down")
        self.assertEqual(episode_facts.episodes(SHOW), [])
        self.assertEqual(episode_facts.people(91), {"guest_stars": [], "writers": [], "directors": []})


if __name__ == "__main__":
    unittest.main()
