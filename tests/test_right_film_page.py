"""The Wikipedia page we read about a title is about that title."""

from __future__ import annotations

import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from projectionist.connectors import wikidata, wikipedia

FILM = "Signal is a 1958 American thriller film directed by Pat Example."
REMAKE = "Signal is a 2011 thriller film."
PHYSICS = "In physics, a signal is a function that conveys information."
SERIES = "Signal is a British television series that aired from 1994 to 1997."


class Web:
    """A pretend Wikipedia and Wikidata. ``pages`` maps a title to its opening text."""

    def __init__(self, pages, entities=None, disambiguation=(), fail=()) -> None:
        self.pages, self.entities = pages, entities or {}
        self.disambiguation, self.fail = disambiguation, fail
        self.asked: list[str] = []

    def __call__(self, url, **_):
        parts = urlparse(url)
        query = {key: value[0] for key, value in parse_qs(parts.query).items()}
        if parts.netloc in self.fail:
            raise RuntimeError("down")
        if parts.netloc == "www.wikidata.org":
            if query["action"] == "query":
                found = [qid for qid, one in self.entities.items() if query["srsearch"] in one["ids"]]
                return {"query": {"search": [{"title": qid} for qid in found]}}
            page = self.entities[query["ids"]].get("page")
            links = {"enwiki": {"title": page}} if page else {}
            return {"entities": {query["ids"]: {"sitelinks": links}}}
        title = query["titles"]
        self.asked.append(title)
        if title not in self.pages:
            return {"query": {"pages": {"-1": {"title": title, "missing": ""}}}}
        page = {"title": title, "extract": self.pages[title]}
        if title in self.disambiguation:
            page["pageprops"] = {"disambiguation": ""}
        return {"query": {"pages": {"1": page}}}


def read(web, title="Signal", **kwargs):
    with patch.object(wikipedia, "request_json", web), patch.object(wikidata, "request_json", web):
        return wikipedia.fetch_extract(title, **kwargs)


class RightPageTests(unittest.TestCase):
    pages = {"Signal": PHYSICS, "Signal (1958 film)": FILM}
    by_imdb = {"Q1": {"ids": ["haswbstatement:P345=tt0000001"], "page": "Signal (1958 film)"}}

    def test_the_page_is_found_by_film_number(self) -> None:
        web = Web(self.pages, self.by_imdb)
        self.assertEqual(read(web, year=1958, imdb_id="tt0000001"), FILM)
        self.assertEqual(web.asked, ["Signal (1958 film)"])

    def test_a_tmdb_number_finds_films_and_series_apart(self) -> None:
        entities = {
            "Q1": {"ids": ["haswbstatement:P4947=7"], "page": "Signal (1958 film)"},
            "Q2": {"ids": ["haswbstatement:P4983=7"], "page": "Signal (TV series)"},
        }
        pages = {**self.pages, "Signal (TV series)": SERIES}
        self.assertEqual(read(Web(pages, entities), year=1958, tmdb_id=7), FILM)
        self.assertEqual(read(Web(pages, entities), year=1994, tmdb_id=7, media_type="show"), SERIES)

    def test_an_everyday_word_is_not_the_film(self) -> None:
        self.assertEqual(read(Web(self.pages), year=1958), FILM)
        self.assertEqual(read(Web({"Signal": PHYSICS}), year=1958), "")

    def test_a_list_of_meanings_is_not_the_film(self) -> None:
        text = "Signal may refer to: Signal (1958 film), a thriller film."
        self.assertEqual(read(Web({"Signal": text}, disambiguation=["Signal"]), year=1958), "")
        self.assertEqual(read(Web({"Signal": text}), year=1958), "")

    def test_another_version_is_not_the_film(self) -> None:
        self.assertEqual(read(Web({"Signal": REMAKE}), year=1958), "")

    def test_a_plain_title_still_works(self) -> None:
        self.assertEqual(read(Web({"Signal": FILM}), year=1958), FILM)
        self.assertEqual(read(Web({"Signal": FILM}), year=1959), FILM)
        self.assertEqual(read(Web({"Signal": SERIES}), year=1994, media_type="show"), SERIES)

    def test_a_page_that_gives_no_year_is_kept(self) -> None:
        text = "Signal is a British television series about lighthouses."
        self.assertEqual(read(Web({"Signal": text}), year=1994, media_type="show"), text)

    def test_a_film_is_not_a_series(self) -> None:
        self.assertEqual(read(Web({"Signal": FILM}), year=1958, media_type="show"), "")

    def test_wikidata_down_falls_back_to_the_title(self) -> None:
        web = Web(self.pages, self.by_imdb, fail=("www.wikidata.org",))
        self.assertEqual(read(web, year=1958, imdb_id="tt0000001"), FILM)

    def test_strict_tells_an_outage_from_no_page(self) -> None:
        self.assertEqual(read(Web({}), year=1958, imdb_id="tt9", strict=True), "")
        with self.assertRaises(RuntimeError):
            read(Web({}, fail=("en.wikipedia.org",)), year=1958, strict=True)

    def test_only_a_film_number_reaches_the_search(self) -> None:
        """A number from outside can't add words to the search."""
        web = Web(self.pages, self.by_imdb)
        self.assertEqual(wikidata.film_page(imdb_id="tt1|P31=Q5"), "")
        self.assertEqual(read(web, year=1958, imdb_id="nonsense"), FILM)


class CallersPassTheNumbersTests(unittest.TestCase):
    def test_the_nightly_job_asks_by_number(self) -> None:
        from projectionist.scheduler.tasks import long_synopsis_enrichment as job

        row = {"title": "Signal", "year": 1958, "media_type": "movie", "imdb_id": "tt0000001", "tmdb_id": 7}
        with patch.object(job, "fetch_extract", return_value=FILM) as fetch:
            self.assertEqual(job._fetch_for_row(row, source="wikipedia", omdb=None), (FILM, "wikipedia"))
        self.assertEqual(fetch.call_args.kwargs["imdb_id"], "tt0000001")
        self.assertEqual(fetch.call_args.kwargs["tmdb_id"], 7)

    def test_the_curator_asks_by_number(self) -> None:
        from projectionist.config_store import Settings
        from projectionist.research import title_research

        with patch.object(title_research, "fetch_extract", return_value=FILM) as fetch:
            title_research.research_title(Settings(), title="Signal", year=1958, imdb_id="tt0000001", tmdb_id=7)
        self.assertEqual(fetch.call_args.kwargs["imdb_id"], "tt0000001")
        self.assertEqual(fetch.call_args.kwargs["tmdb_id"], 7)



class StoredPagesTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        from pathlib import Path

        from projectionist.library.db import Database

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "library.db"
        self.db = Database(self.path)

    def add(self, key, text, source="wikipedia", media_type="movie", year=1958) -> int:
        item = self.db.upsert_library_item(
            {"rating_key": key, "media_type": media_type, "title": "Signal", "year": year,
             "summary": "Short.", "imdb_id": "tt0000001", "tmdb_id": 7}
        )
        if text:
            self.db.set_long_synopsis(item, text, source)
        return item

    def test_wrong_pages_are_cleared_once_and_fetched_again(self) -> None:
        from projectionist.library.db.migrations import _clear_wrong_synopses

        wrong = [self.add("a", PHYSICS), self.add("b", REMAKE), self.add("c", "Signal may refer to: a film (1958)")]
        kept = [
            self.add("d", FILM),
            self.add("e", SERIES, media_type="show", year=1994),
            self.add("f", "A plot from elsewhere.", source="omdb"),
            self.add("g", FILM.replace("1958 ", ""), year=None),
        ]
        with self.db.connect() as conn:
            _clear_wrong_synopses(self.db, conn)

        def text(item: int) -> str:
            return str(self.db.library_item_by_id(item)["long_synopsis"] or "")

        self.assertEqual([text(item) for item in wrong], ["", "", ""])
        self.assertTrue(all(text(item) for item in kept))
        waiting = {int(row["id"]) for row in self.db.items_needing_long_synopsis(limit=10)}
        self.assertEqual(waiting, set(wrong))

    def test_a_title_that_was_given_up_on_is_tried_again(self) -> None:
        from projectionist.library.db.migrations import _clear_wrong_synopses
        from projectionist.library.knowledge_fetch import KIND_SYNOPSIS, FetchRunTracker

        item = self.add("a", "")
        FetchRunTracker(self.db, KIND_SYNOPSIS).miss(item, "nothing")
        self.assertEqual(self.db.items_needing_long_synopsis(limit=10), [])
        with self.db.connect() as conn:
            _clear_wrong_synopses(self.db, conn)
        self.assertEqual(len(self.db.items_needing_long_synopsis(limit=10)), 1)

    def test_the_job_gets_the_numbers_from_the_library(self) -> None:
        self.add("a", "")
        row = self.db.items_needing_long_synopsis(limit=1)[0]
        self.assertEqual((row["imdb_id"], int(row["tmdb_id"])), ("tt0000001", 7))


if __name__ == "__main__":
    unittest.main()
