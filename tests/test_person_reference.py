"""Who a person in the library is on Wikidata, and what the person page says about them."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.connectors.film_reference import FilmReference
from projectionist.library.db import Database
from projectionist.library.person_reference import person_facts


def someone(number, film):
    return {
        "id": number, "wikidata_id": f"Q{number}", "name": "Pat Example", "biography": f"Person {number}.",
        "combined_credits": {"cast": [], "crew": [{"id": film, "media_type": "movie", "job": "Director"}]},
    }


class PersonReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "t.db")
        self.db.upsert_library_item({
            "rating_key": "k7", "media_type": "movie", "title": "Example Film", "tmdb_id": 7,
            "structured_credits": [{"tmdb_person_id": 5, "name": "Pat Example", "department": "Directing", "job": "Director"}],
        })
        with self.db.connect() as conn:
            self.person = int(conn.execute("SELECT id FROM people").fetchone()["id"])
        self.details = {20: someone(20, 99), 10: someone(10, 7)}
        for name, effect in {
            "search_person": lambda _s, _n: [{"id": 20, "name": "Pat Example"}, {"id": 10, "name": "Pat Example"}, {"id": 30, "name": "Patty"}],
            "person_details": lambda _s, number, **_: self.details[number],
            "person_by_tmdb": lambda _s, number: 0,
        }.items():
            one = patch.object(FilmReference, name, autospec=True, side_effect=effect)
            setattr(self, name, one.start())
            self.addCleanup(one.stop)

    def test_a_namesake_who_made_none_of_these_films_is_passed_over(self) -> None:
        facts = person_facts(self.db, self.person, FilmReference())
        self.assertEqual(facts["wikidata_id"], "Q10")
        self.assertEqual(self.db.external_ids("person", self.person)["wikidata"], "Q10")

    def test_once_known_a_person_is_not_searched_for_again(self) -> None:
        person_facts(self.db, self.person, FilmReference())
        self.search_person.reset_mock()
        self.assertEqual(person_facts(self.db, self.person, FilmReference())["wikidata_id"], "Q10")
        self.search_person.assert_not_called()

    def test_nobody_is_better_than_the_wrong_person(self) -> None:
        self.details[10] = someone(10, 98)
        self.assertEqual(person_facts(self.db, self.person, FilmReference()), {})
        self.assertNotIn("wikidata", self.db.external_ids("person", self.person))


if __name__ == "__main__":
    unittest.main()
