"""Facts the media server doesn't have: subjects, language, composer, camera, series."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.library import reference_facts
from projectionist.library.db import Database
from projectionist.scheduler.tasks import keyword_theme_tagging, reference_facts as job

FACTS = {
    "wikidata_id": "Q1", "page": "Example Film", "language": "ja", "series": "Example Saga",
    "subjects": ["memory loss"],
    "categories": ["1949 films", "American heist films", "Films about time loops", "Films set in San Francisco",
                   "Films set in the 1940s", "Films based on works by Pat Example", "Films about lawyers"],
    "people": [
        {"source_id": "Q50", "tmdb_person_id": None, "name": "Kim Example", "department": "Sound",
         "job": "Original Music Composer"},
        {"source_id": "Q51", "tmdb_person_id": None, "name": "Pat Example", "department": "Camera",
         "job": "Director of Photography"},
    ],
}


def film(**extra) -> dict:
    return {
        "rating_key": "1", "media_type": "movie", "title": "Example Film", "year": 1949, "tmdb_id": 7,
        "facts_from": "plex", "genres": ["Drama"], "keywords": [], "collection_name": "",
        "structured_credits": [
            {"source": "plex", "source_id": "p1", "name": "Pat Example", "department": "Directing", "job": "Director"}
        ],
        **extra,
    }


class ReferenceFactsTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "t.db")
        self.item = self.db.upsert_library_item(film())
        patcher = patch.object(job, "PAUSE_SECONDS", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, answer=FACTS, **patched):
        with patch.object(FilmReference, "library_facts", **(patched or {"return_value": answer})) as asked:
            result = asyncio.run(job.run(self.db, Settings(), lambda: False))
        return result, asked

    def _row(self):
        return self.db.library_item_by_id(self.item)

    def _jobs(self):
        return {c["job"]: (c["name"], c["person_id"]) for c in self.db.list_credits_for_item(self.item)}

    def test_keywords_come_from_what_a_page_is_filed_under(self) -> None:
        self.assertEqual(
            reference_facts.keywords(FACTS["subjects"], FACTS["categories"]),
            ["memory loss", "time loops", "lawyers", "san francisco", "heist", "time loop", "lawyer"],
        )

    def test_a_title_gets_its_facts_once(self) -> None:
        self._run()
        row = self._row()
        self.assertEqual((row["original_language"], row["collection_name"]), ("ja", "Example Saga"))
        self.assertIn("san francisco", json.loads(row["keywords"]))
        self.assertEqual(self._jobs()["Original Music Composer"][0], "Kim Example")
        self.assertEqual(self.db.external_ids("title", self.item)["wikipedia"], "Example Film")
        _, asked = self._run()
        asked.assert_not_called()

    def test_someone_already_credited_on_the_title_stays_one_person(self) -> None:
        self._run()
        jobs = self._jobs()
        self.assertEqual(jobs["Director of Photography"], jobs["Director"])

    def test_they_survive_the_next_library_sync(self) -> None:
        self._run()
        self.db.upsert_library_item(film())
        self.assertEqual(set(self._jobs()), {"Director", "Director of Photography", "Original Music Composer"})
        self.assertEqual(self._row()["collection_name"], "Example Saga")
        self.db.upsert_library_item(film(collection_name="My Shelf"))
        self.assertEqual(self._row()["collection_name"], "My Shelf")

    def test_reading_again_replaces_them(self) -> None:
        self._run()
        with self.db.connect() as conn:
            conn.execute("UPDATE reference_facts SET read_at = 0")
        self._run({**FACTS, "people": FACTS["people"][:1]})
        self.assertEqual(set(self._jobs()), {"Director", "Original Music Composer"})

    def test_a_title_the_media_server_has_not_described_yet_waits(self) -> None:
        with self.db.connect() as conn:
            conn.execute("UPDATE library_items SET facts_from = ''")
        _, asked = self._run()
        asked.assert_not_called()

    def test_a_title_wikidata_does_not_know_is_not_asked_every_time(self) -> None:
        self._run({})
        _, asked = self._run({})
        asked.assert_not_called()

    def test_a_title_wikidata_does_not_know_loses_its_old_keywords(self) -> None:
        with self.db.connect() as conn:
            conn.execute("UPDATE library_items SET keywords = '[\"old\"]'")
            item = conn.execute("SELECT id FROM library_items").fetchone()["id"]
        reference_facts.store(self.db, item, {})
        with self.db.connect() as conn:
            self.assertEqual(conn.execute("SELECT keywords FROM library_items").fetchone()["keywords"], "[]")

    def test_what_was_there_before_goes_once_wikidata_has_answered(self) -> None:
        with self.db.connect() as conn:
            conn.execute("UPDATE library_items SET original_language = 'en'")
            conn.execute("INSERT INTO people (tmdb_person_id, name, created_at) VALUES (5, 'Old Composer', 1)")
            conn.execute("INSERT INTO credits (item_id, person_id, job) SELECT ?, id, 'Original Music Composer' "
                         "FROM people WHERE tmdb_person_id = 5", (self.item,))
        reference_facts.store(self.db, self.item, {})
        self.assertEqual(self._row()["original_language"], "")
        self.assertEqual(set(self._jobs()), {"Director"})

    def test_stops_when_wikidata_is_away_and_tries_again_later(self) -> None:
        for n in range(2, 8):
            self.db.upsert_library_item(film(rating_key=str(n), tmdb_id=n + 10))
        result, asked = self._run(side_effect=RuntimeError("down"))
        self.assertEqual(asked.call_count, 3)
        self.assertEqual(result["enriched"], 0)
        self.assertEqual(result["remaining"], 7)

    def test_themes_stay_until_the_new_keywords_are_in(self) -> None:
        self.db.replace_facets_of_type("theme", [(self.item, "theme", "revenge")])
        self._tag()
        self.assertEqual(self._themes(), {"revenge"})
        self._run()
        self._tag()
        self.assertEqual(self._themes(), {"heist", "time travel", "courtroom", "memory"})

    def _tag(self) -> None:
        asyncio.run(keyword_theme_tagging.run(self.db, Settings(), lambda: False))

    def _themes(self) -> set:
        with self.db.connect() as conn:
            return {r["facet_value"] for r in conn.execute("SELECT * FROM library_facets WHERE facet_type = 'theme'")}


class LibraryFactsTests(unittest.TestCase):
    def test_one_title_in_a_few_questions(self) -> None:
        def claim(value):
            return [{"rank": "normal", "mainsnak": {"datavalue": {"value": value}}}]

        def entity(name, **claims):
            return {"labels": {"en": {"value": name}}, "claims": {p: claim(v) for p, v in claims.items()}}

        known = {
            "Q1": {**entity("Example Film", P86={"id": "Q50"}, P364={"id": "Q5287"}, P921={"id": "Q60"}),
                   "sitelinks": {"enwiki": {"title": "Example Film"}}},
            "Q50": entity("Kim Example", P4985="99"), "Q5287": entity("Japanese", P218="ja"), "Q60": entity("memory"),
        }
        urls: list = []

        def reply(url, **_):
            urls.append(url)
            if "list=search" in url:
                found = [{"title": "Q1"}] if "P345" in url else []
                return {"query": {"search": found}}
            if "prop=categories" in url:
                return {"query": {"pages": {"1": {"categories": [{"title": "Category:Films about memory"}]}}}}
            return {"entities": {k: v for k, v in known.items() if k in url.replace("%7C", "&").replace("=", "&").split("&")}}

        with patch("projectionist.connectors.film_reference.request_json", side_effect=reply):
            facts = FilmReference().library_facts("movie", tmdb_id=7, imdb_id="tt0000001")
        self.assertEqual((facts["language"], facts["subjects"]), ("ja", ["memory"]))
        self.assertEqual(facts["people"][0]["tmdb_person_id"], 99)
        self.assertEqual(facts["categories"], ["Films about memory"])
        self.assertLessEqual(len(urls), 5)


if __name__ == "__main__":
    unittest.main()
