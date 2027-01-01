"""Nothing the curator can call may reach TMDB, even when a key is saved."""

from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.agent.tools import TOOL_DEFINITIONS, ToolRegistry
from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.library.db import DEFAULT_LENS_ID, Database

FILM = {
    "id": 7, "wikidata_id": "Q1", "media_type": "movie", "title": "Example Film", "release_date": "1949",
    "overview": "Example Film is a 1949 film.", "genre_ids": [185867], "external_ids": {}, "fame": 3, "awards": 2,
}
SHOW = {
    "id": 9, "wikidata_id": "Q3", "media_type": "tv", "name": "Example Show", "first_air_date": "2001",
    "overview": "", "genre_ids": [130232], "external_ids": {"tvdb_id": 90}, "fame": 3, "awards": 2,
}
PERSON = {
    "id": 10, "wikidata_id": "Q10", "name": "Pat Example", "biography": "Pat Example was a director.",
    "birthday": "1900", "place_of_birth": "", "known_for_department": "Directing",
    "combined_credits": {"cast": [], "crew": [{**FILM, "job": "Director"}]},
}


class CuratorWithoutTmdbTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = Database(Path(self.dir.name) / "t.db")
        self.settings = Settings(tmdb_api_key="a-saved-key", tmdb_enabled=True)
        self.tmdb_calls: list = []
        self.threads: set = set()

        def answer(value):
            def reply(*_args, **_kwargs):
                self.threads.add(threading.get_ident())
                return value

            return reply

        started = [patch("projectionist.connectors.tmdb.request_json", side_effect=self._tmdb)]
        for name, value in {
            "search_movie": [FILM], "search_tv": [SHOW], "discover_movies": [FILM], "discover_tv": [SHOW],
            "search_movie_page": {"results": [FILM], "total_results": 1},
            "search_tv_page": {"results": [SHOW], "total_results": 1},
            "movie_details": {**FILM, "credits": {"cast": [], "crew": []}}, "tv_details": SHOW,
            "acclaimed": [FILM], "title_names": ["Example Film"],
            "search_person": [{"id": 10, "name": "Pat Example"}], "person_by_tmdb": 10, "person_details": PERSON,
            "search_company": [{"id": 20, "name": "Example Pictures"}],
            "company_details": {"id": 20, "name": "Example Pictures", "description": "A studio."},
        }.items():
            started.append(patch.object(FilmReference, name, side_effect=answer(value)))
        started.append(patch("projectionist.research.title_research.fetch_extract", return_value=""))
        for one in started:
            one.start()
            self.addCleanup(one.stop)
        self.tools = ToolRegistry(self.db, self.settings, DEFAULT_LENS_ID)

    def _tmdb(self, url, **_):
        self.tmdb_calls.append(url)
        raise RuntimeError("TMDB was asked")

    def call(self, tool, /, **args):
        return json.loads(asyncio.run(self.tools.execute(tool, args)))

    def test_every_finding_tool_answers_without_tmdb(self) -> None:
        for name, args in [
            ("find_collection_gaps", {"media_type": "movie", "genres": "Film Noir"}),
            ("find_collection_gaps", {"media_type": "show", "genres": "Drama"}),
            ("recommend_hidden_gems", {"media_type": "movie"}),
            ("search_beyond_library", {"media_type": "movie", "title": "Example Film", "year": 1949}),
            ("search_beyond_library", {"media_type": "show", "title": "Example Show"}),
            ("explore_genre", {"genre": "Film Noir", "media_type": "movie"}),
            ("get_title_detail", {"media_type": "movie", "tmdb_id": 7}),
        ]:
            with self.subTest(name=name, **args):
                answer = self.call(name, **args)
                self.assertNotIn("error", answer)
                self.assertIn("Example", json.dumps(answer))
        self.assertEqual(self.tmdb_calls, [])

    def test_research_answers_without_tmdb_and_says_where_from(self) -> None:
        film = self.call("research_title", title="Example Film", media_type="movie", tmdb_id=7)
        self.assertEqual(film["plot"]["overview"], "Example Film is a 1949 film.")
        self.assertEqual(film["sources_checked"]["wikidata"]["status"], "ok")
        person = self.call("research_person", name="Pat Example")
        self.assertEqual(person["profile"]["biography"], "Pat Example was a director.")
        self.assertEqual(person["identity"]["wikidata_id"], "Q10")
        self.assertEqual(person["filmography"][0]["title"], "Example Film")
        company = self.call("research_company", name="Example Pictures")
        self.assertEqual(company["profile"]["description"], "A studio.")
        self.assertEqual(self.tmdb_calls, [])

    def test_looking_outside_does_not_hold_up_the_server(self) -> None:
        self.call("find_collection_gaps", media_type="movie", genres="Film Noir")
        self.assertTrue(self.threads)
        self.assertNotIn(threading.get_ident(), self.threads)

    def test_a_list_item_is_never_matched_to_another_name(self) -> None:
        made = self.call("create_list", name="Course", items=[{"title": "Something Else", "media_type": "movie"}])
        self.assertEqual(made["items_added"], 0)
        made = self.call("create_list", name="Course 2", items=[{"title": "Example Film", "media_type": "movie"}])
        self.assertEqual(made["items_added"], 1)

    def test_links_in_replies_are_checked_without_tmdb(self) -> None:
        from projectionist.agent.title_links import title_lookup

        self.assertEqual(title_lookup(self.settings)("movie", 7), ["Example Film"])
        self.assertEqual(self.tmdb_calls, [])

    def test_the_curator_is_not_told_to_use_tmdb(self) -> None:
        names = [tool["function"]["name"] for tool in TOOL_DEFINITIONS]
        self.assertNotIn("search_" + "tmdb", names)
        self.assertIn("search_beyond_library", names)
        for tool in TOOL_DEFINITIONS:
            self.assertNotIn("TMDB", tool["function"]["description"], tool["function"]["name"])


if __name__ == "__main__":
    unittest.main()
