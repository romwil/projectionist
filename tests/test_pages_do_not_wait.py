"""A page opens with what we have. What an outside site knows follows when it answers."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from concurrent.futures import Future
from concurrent.futures import TimeoutError as TooSlow
from pathlib import Path
from unittest.mock import MagicMock, patch

from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.library import in_time, person_reference
from projectionist.library.db import Database
from projectionist.library.episode_context import attach_episode_context
from projectionist.library.episodes import get_episode_detail
from projectionist.library.titles import get_title_detail


class InTimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.go = threading.Event()
        self.addCleanup(self.go.set)

    def _slow(self):
        self.go.wait(5)
        return "late"

    def test_a_quick_answer_is_used(self) -> None:
        self.assertEqual(in_time.ask("quick", lambda: 7, 5), (7, True))

    def test_a_slow_one_is_left_to_finish(self) -> None:
        self.assertEqual(in_time.ask("slow", self._slow, 0.05), (None, False))
        self.go.set()
        self.assertEqual(in_time.ask("slow", self._slow, 5), ("late", True))

    def test_the_same_question_is_asked_once_at_a_time(self) -> None:
        asked = []

        def slow():
            asked.append(1)
            return self._slow()

        for _ in range(3):
            in_time.ask("once", slow, 0.02)
        self.assertEqual(len(asked), 1)

    def test_many_slow_questions_do_not_pile_up(self) -> None:
        asked = []

        def slow():
            asked.append(1)
            return self._slow()

        for n in range(in_time.MOST_AT_ONCE + 5):
            self.assertEqual(in_time.ask(f"many:{n}", slow, 0.01), (None, False))
        self.assertLessEqual(len(asked), in_time.MOST_AT_ONCE)

    def test_an_answer_that_comes_as_the_wait_ends_is_used(self) -> None:
        late = Future()
        late.set_result("just in time")
        with patch.object(late, "result", side_effect=[TooSlow(), "just in time"]), patch.dict(
            in_time._running, {"edge": late}
        ):
            self.assertEqual(in_time.ask("edge", self._slow, 0.01), ("just in time", True))

    def test_a_failure_reaches_the_caller(self) -> None:
        def fail():
            raise RuntimeError("busy")

        with self.assertRaises(RuntimeError):
            in_time.ask("fails", fail, 5)


class PagesTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "t.db")
        self.item = self.db.upsert_library_item({
            "rating_key": "k7", "media_type": "movie", "title": "Example Film", "summary": "A plot.", "tmdb_id": 7,
        })
        self.go = threading.Event()
        self.addCleanup(self.go.set)
        patcher = patch.object(in_time, "WAIT_SECONDS", 0.05)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_an_owned_title_asks_nobody_without_tmdb(self) -> None:
        with patch.object(FilmReference, "movie_details") as asked:
            detail = get_title_detail(self.db, Settings(), media_type="movie", rating_key="k7")
        asked.assert_not_called()
        self.assertEqual(detail.overview, "A plot.")

    def test_a_title_without_a_story_is_still_looked_up(self) -> None:
        with patch.object(FilmReference, "movie_details", side_effect=RuntimeError("busy")) as asked:
            get_title_detail(self.db, Settings(), media_type="movie", tmdb_id=99)
        asked.assert_called_once()

    def test_a_person_opens_before_wikidata_answers(self) -> None:
        def slow(*_):
            self.go.wait(5)
            return {"biography": "A life."}

        person = {"id": 41}
        with patch.object(person_reference, "person_facts", side_effect=slow):
            began = time.monotonic()
            self.assertEqual(person_reference.outside_facts(self.db, person), ({}, True))
            self.assertLess(time.monotonic() - began, 2)
            self.go.set()
            deadline = time.monotonic() + 5
            while (found := person_reference.outside_facts(self.db, person))[1] and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(found, ({"biography": "A life."}, False))

    def test_a_person_wikidata_is_too_busy_for_opens_and_is_asked_again(self) -> None:
        with patch.object(person_reference, "person_facts", side_effect=RuntimeError("busy")):
            self.assertEqual(person_reference.outside_facts(self.db, {"id": 42}), ({}, True))

    def test_an_episode_opens_before_tvmaze_answers(self) -> None:
        show = self.db.upsert_library_item(
            {"rating_key": "s1", "media_type": "show", "title": "Example Show", "tvdb_id": 70}
        )
        self.db.upsert_library_episode(
            {"show_item_id": show, "rating_key": "e1", "season_number": 1, "episode_number": 1, "title": "One"}
        )
        found = [{"id": 5, "url": "https://tv.example/5", "season": 1, "episode": 1, "title": "One",
                  "overview": "A story.", "air_date": "2004-05-06", "runtime_minutes": 50, "still_url": ""}]

        def slow(*_, **__):
            self.go.wait(5)
            return found

        people = {"guest_stars": [], "writers": [], "directors": []}
        settings = MagicMock(plex_url="", plex_token="")

        def page():
            return attach_episode_context(self.db, settings, "member-a", get_episode_detail(self.db, "e1"))

        with patch("projectionist.library.episode_context.episode_facts.episodes", side_effect=slow), patch(
            "projectionist.library.episode_context.episode_facts.people", return_value=people
        ):
            self.assertTrue(page()["facts_pending"])
            self.go.set()
            deadline = time.monotonic() + 5
            while (late := page())["facts_pending"] and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertFalse(late["facts_pending"])
        self.assertEqual(late["episode"]["summary"], "A story.")


if __name__ == "__main__":
    unittest.main()
