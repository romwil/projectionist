"""Films, series and people looked up on Wikidata and Wikipedia."""

from __future__ import annotations

import unittest
import urllib.parse
from unittest.mock import patch

from projectionist.connectors import film_reference
from projectionist.connectors.film_reference import FilmReference


def item(value):
    return {"rank": "normal", "mainsnak": {"datavalue": {"value": {"id": value}}}}


def text(value, rank="normal"):
    return {"rank": rank, "mainsnak": {"datavalue": {"value": value}}}


def day(value):
    return text({"time": f"+{value}T00:00:00Z"})


def entity(name, claims=None, links=3, page=""):
    sitelinks = {f"x{n}wiki": {"title": name} for n in range(links - bool(page))}
    if page:
        sitelinks["enwiki"] = {"title": page}
    return {"labels": {"mul": {"value": name}}, "claims": claims or {}, "sitelinks": sitelinks}


ENTITIES = {
    "Q1": entity(
        "Example Film",
        {
            "P4947": [text("7")], "P345": [text("tt0000007")], "P577": [day("1950-02-03"), day("1949-00-00")],
            "P136": [item("Q185867")], "P57": [item("Q10")], "P161": [item("Q11")], "P364": [item("Q20")],
            "P166": [item("Q30"), item("Q31")],
        },
        page="Example Film (1949 film)",
    ),
    "Q2": entity("Example Film", {"P4947": [text("8")], "P577": [day("1999-01-01")], "P136": [item("Q157443")]}),
    "Q3": entity("Example Show", {"P4983": [text("9")], "P4835": [text("90")], "P580": [day("2001-05-00")]}),
    "Q10": entity(
        "Pat Example",
        {"P106": [item("Q2526255")], "P4985": [text("5")], "P569": [day("1900-01-02")]},
        page="Pat Example",
    ),
    "Q11": entity("Alex Example", {"P106": [item("Q33999")]}),
    "Q20": entity("French"),
    "Q50": entity("Pat Example", {"P31": [item("Q101352")]}),
}


class FilmReferenceTests(unittest.TestCase):
    def setUp(self) -> None:
        film_reference.forget()
        self.asked = []
        self.busy = False
        patcher = patch.object(film_reference, "request_json", side_effect=self.answer)
        patcher.start()
        self.addCleanup(patcher.stop)
        pace = patch.object(film_reference, "_PAUSE_S", 0)
        pace.start()
        self.addCleanup(pace.stop)
        self.ref = FilmReference()

    def answer(self, url, **_):
        host = urllib.parse.urlparse(url).hostname
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        self.asked.append(q)
        if host == "en.wikipedia.org":
            pages = {
                "1": {"extract": "Example Film is a 1949 film.", "pageprops": {"wikibase_item": "Q1"}},
                "2": {"extract": "Pat Example was a director.", "pageprops": {"wikibase_item": "Q10"}},
            }
            return {"query": {"pages": pages}}
        if q["action"] == "wbgetentities":
            return {"entities": {i: ENTITIES.get(i, {"missing": ""}) for i in q["ids"].split("|")}}
        if q["action"] == "wbsearchentities":
            return {"search": [{"id": "Q50", "label": "Pat Example"}, {"id": "Q10", "label": "Pat Example"}]}
        if self.busy:
            return {"error": {"code": "cirrussearch-too-busy-error", "info": "too busy"}}
        s = q["srsearch"]
        if "P4947=7" in s:
            hits = ["Q1"]
        elif "P4947=404" in s:
            hits = []
        elif "P4983" in s and "P4947" not in s:
            hits = ["Q3"]
        else:
            hits = ["Q1", "Q2"]
        return {"query": {"search": [{"title": h} for h in hits], "searchinfo": {"totalhits": len(hits)}}}

    def test_a_title_search_gives_number_year_and_opening(self) -> None:
        first, second = self.ref.search_movie("Example Film")
        self.assertEqual((first["id"], first["title"], first["release_date"]), (7, "Example Film", "1949"))
        self.assertEqual(first["overview"], "Example Film is a 1949 film.")
        self.assertEqual(second["id"], 8)
        self.assertNotIn("vote_average", first)

    def test_details_name_the_people_and_the_language(self) -> None:
        film = self.ref.movie_details(7)
        self.assertEqual(film["credits"]["crew"], [{"wikidata_id": "Q10", "name": "Pat Example", "job": "Director"}])
        self.assertEqual(film["credits"]["cast"][0]["name"], "Alex Example")
        self.assertEqual(film["original_language"], "French")
        self.assertEqual(film["external_ids"]["imdb_id"], "tt0000007")

    def test_a_series_carries_its_tvdb_number(self) -> None:
        show = self.ref.search_tv("Example Show")[0]
        self.assertEqual((show["id"], show["name"], show["first_air_date"]), (9, "Example Show", "2001-05"))
        self.assertEqual(show["external_ids"]["tvdb_id"], 90)

    def test_finding_films_by_genre_years_and_exclusion(self) -> None:
        noir = next(g["id"] for g in self.ref.genre_list_movies() if g["name"] == "Film Noir")
        comedy = next(g["id"] for g in self.ref.genre_list_movies() if g["name"] == "Comedy")
        found = self.ref.discover_movies(with_genres=str(noir), without_genres=str(comedy), year_from=1940, year_to=1955)
        self.assertEqual([f["id"] for f in found], [7])
        search = next(q["srsearch"] for q in self.asked if "srsearch" in q)
        self.assertIn("haswbstatement:P136=Q185867", search)
        self.assertIn("-haswbstatement:P136=Q157443", search)

    def test_acclaimed_films_need_more_than_one_award(self) -> None:
        self.assertEqual([f["id"] for f in self.ref.acclaimed("movie")], [7])

    def test_a_person_is_someone_who_makes_films(self) -> None:
        people = self.ref.search_person("Pat Example")
        self.assertEqual([p["id"] for p in people], [10])
        person = self.ref.person_details(10)
        self.assertEqual(person["biography"], "Pat Example was a director.")
        self.assertEqual((person["birthday"], person["known_for_department"]), ("1900-01-02", "Directing"))
        self.assertEqual([(c["id"], c["job"]) for c in person["combined_credits"]["crew"]], [(7, "Director")])

    def test_an_unknown_number_is_empty_but_its_names_are_unsure(self) -> None:
        self.assertEqual(self.ref.movie_details(404), {})
        with self.assertRaises(RuntimeError):
            self.ref.title_names("movie", 404)
        self.assertEqual(self.ref.title_names("movie", 7), ["Example Film"])

    def test_too_busy_is_an_error_not_an_empty_answer(self) -> None:
        self.busy = True
        with self.assertRaises(RuntimeError):
            self.ref.search_movie("Example Film")

    def test_the_same_question_is_asked_once(self) -> None:
        self.ref.search_movie("Example Film")
        count = len(self.asked)
        FilmReference().search_movie("Example Film")
        self.assertEqual(len(self.asked), count)


if __name__ == "__main__":
    unittest.main()
