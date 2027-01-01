"""The shelf: whole pages the curator reads about a film or a subject, kept with their source."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.agent.tools import ToolRegistry, build_tool_definitions
from projectionist.agent.tools._helpers import fence_tool_result
from projectionist.config_store import Settings
from projectionist.library import shelf
from projectionist.library.db import DEFAULT_LENS_ID, Database

FILM_TEXT = """Example Film is a 1949 mystery film directed by Pat Example.

== Plot ==
A man climbs a tower.

== Themes and interpretations ==
Critics read the film as a study of obsession.

== Production ==
=== Filming ===
It was shot on location.
=== Music ===
The score returns to one rising figure.

== Reception ==
=== Contemporaneous reception ===
Reviews were mixed.
=== Re-evaluation ===
Later critics called it a masterpiece.

== References ==
A list nobody needs."""
SUBJECT_TEXT = "A leitmotif is a recurring theme. In film, composers use it; a film score may hold many. Cinema borrowed it."


def page(title: str, text: str) -> dict:
    return {"title": title, "revision": 7, "text": text}


class ShelfCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "t.db")
        self.pages = {"Example Film": page("Example Film", FILM_TEXT), "Leitmotif": page("Leitmotif", SUBJECT_TEXT)}
        self.asked: list = []
        for name, reply in (
            ("fetch_page", self._page),
            ("film_page", lambda **_: "Example Film"),
            ("search_pages", lambda words, **_: []),
        ):
            patcher = patch.object(shelf, name, side_effect=reply)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _page(self, title, **_):
        self.asked.append(title)
        return self.pages.get(title)



class ShelfTests(ShelfCase):
    def _film(self, about="", **extra):
        return shelf.read_film(self.db, {"title": "Example Film", "year": 1949, "tmdb_id": 7, **extra}, about)

    def _headings(self, about):
        return [passage["heading"] for passage in self._film(about)["passages"]]

    def test_gives_the_sections_a_question_is_about(self) -> None:
        self.assertEqual(self._headings("music"), ["Introduction", "Production: Music"])
        self.assertEqual(self._headings("themes"), ["Introduction", "Themes and interpretations"])
        self.assertEqual(
            self._headings("why_it_matters")[:3],
            ["Introduction", "Reception: Re-evaluation", "Themes and interpretations"],
        )

    def test_says_so_when_the_page_has_nothing_on_it(self) -> None:
        found = self._film("influence")
        self.assertEqual([p["heading"] for p in found["passages"]], ["Introduction"])
        self.assertIn("nothing on this", found["note"])
        self.assertIn("Reception: Re-evaluation", found["other_sections"])
        self.assertNotIn("References", found["other_sections"])

    def test_names_its_source_and_licence(self) -> None:
        self.assertEqual(
            self._film()["source"],
            {"title": "Example Film", "url": "https://en.wikipedia.org/wiki/Example_Film", "license": "CC BY-SA 4.0"},
        )

    def test_a_page_is_fetched_once_and_again_when_old(self) -> None:
        self._film("music")
        self._film("themes")
        self.assertEqual(self.asked, ["Example Film"])
        with patch.object(shelf, "_now", return_value=shelf._now() + shelf.KEEP_SECONDS + 1):
            self._film()
        self.assertEqual(len(self.asked), 2)

    def test_an_old_page_is_better_than_none_when_wikipedia_is_away(self) -> None:
        self._film()
        later = shelf._now() + shelf.KEEP_SECONDS + 1
        with patch.object(shelf, "_now", return_value=later), patch.object(shelf, "fetch_page", side_effect=RuntimeError):
            self.assertEqual(len(self._film("music")["passages"]), 2)

    def test_without_a_number_only_a_page_about_that_film_counts(self) -> None:
        self.pages = {"Example Film": page("Example Film", "A village in the north.")}
        with patch.object(shelf, "film_page", return_value=""):
            self.assertIsNone(self._film())

    def test_long_sections_are_cut_at_a_paragraph(self) -> None:
        long = "\n".join(f"Paragraph {n} " + "word " * 60 for n in range(40))
        self.pages["Example Film"] = page("Example Film", f"Example Film is a 1949 film.\n\n== Music ==\n{long}")
        text = self._film("music")["passages"][1]["text"]
        self.assertLess(len(text), 3000)
        self.assertTrue(text.endswith("word …"), text[-30:])

    def test_a_subject_is_read_by_name(self) -> None:
        found = shelf.read_subject(self.db, "Leitmotif")
        self.assertIn("recurring theme", found["passages"][0]["text"])

    def test_a_subject_with_nothing_to_do_with_film_is_looked_for_again(self) -> None:
        self.pages["Cutting"] = page("Cutting", "Cutting is the separation of an object with a tool.")
        self.pages["Film editing"] = page("Film editing", "Film editing joins shots. A film editor works on a film.")
        with patch.object(shelf, "search_pages", return_value=["Cutting", "The Cutting (film)", "Film editing"]):
            self.assertEqual(shelf.read_subject(self.db, "Cutting")["source"]["title"], "Film editing")
        self.pages.pop("Film editing")
        # A film that happens to have the word in its name is not the subject.
        self.pages["The Cutting (film)"] = page("The Cutting (film)", "The Cutting is a film. " * 3)
        self.assertIsNone(shelf.read_subject(self.db, "Cutting"))


class ReadingToolTests(ShelfCase):
    def _call(self, name, args, **who):
        registry = ToolRegistry(self.db, Settings(), DEFAULT_LENS_ID, **who)
        return registry, json.loads(asyncio.run(registry.execute(name, args)))

    def test_reading_a_film_leaves_its_source_for_the_answer(self) -> None:
        registry, found = self._call("read_about_film", {"title": "Example Film", "year": 1949, "about": "music"})
        self.assertIn("one rising figure", found["passages"][1]["text"])
        self.assertEqual([s["url"] for s in registry.sources], ["https://en.wikipedia.org/wiki/Example_Film"])
        self._read_twice(registry)

    def _read_twice(self, registry) -> None:
        asyncio.run(registry.execute("read_about_film", {"title": "Example Film", "year": 1949}))
        self.assertEqual(len(registry.sources), 1)

    def test_nothing_found_leaves_no_source(self) -> None:
        registry, found = self._call("read_about_subject", {"subject": "No Such Thing"})
        self.assertIn("error", found)
        self.assertEqual(registry.sources, [])

    def test_wikipedia_away_is_said_plainly(self) -> None:
        with patch.object(shelf, "fetch_page", side_effect=RuntimeError("down")):
            _, found = self._call("read_about_subject", {"subject": "Leitmotif"})
        self.assertIn("can't be reached", found["error"])

    def test_what_it_reads_is_marked_as_information_not_instructions(self) -> None:
        for name in ("read_about_film", "read_about_subject"):
            self.assertIn("UNTRUSTED", fence_tool_result(name, "{}"))

    def test_a_youth_member_reads_only_about_films_within_their_limit(self) -> None:
        film = {"title": "Example Film", "year": 1949, "media_type": "movie", "tmdb_id": 7}
        youth = {"user_id": "kid", "user_role": "member", "is_youth": True}
        for rating, allowed in (("R", False), ("", False), ("G", True)):
            with patch("projectionist.library.outside_art.outside_rating", return_value=rating):
                registry, found = self._call("read_about_film", film, **youth)
            self.assertEqual("passages" in found, allowed, rating)
            self.assertEqual(bool(registry.sources), allowed)
        _, found = self._call("read_about_subject", {"subject": "Leitmotif"}, **youth)
        self.assertEqual(found["code"], "agent_tool_not_permitted")
        offered = {tool["function"]["name"] for tool in build_tool_definitions(Settings(), role="member", is_youth=True)}
        self.assertIn("read_about_film", offered)
        self.assertNotIn("read_about_subject", offered)

    def test_wikipedia_text_from_the_research_lookups_is_credited_too(self) -> None:
        registry = ToolRegistry(self.db, Settings(), DEFAULT_LENS_ID)
        registry._credit({"source_url": "https://en.wikipedia.org/wiki/Example_Film_(1951)"})
        registry._credit({"source_url": "https://en.wikipedia.org/wiki/Example_Film_(1951)"})
        registry._credit({"source_url": "https://www.wikidata.org/wiki/Q1"})
        registry._credit({})
        self.assertEqual([s["title"] for s in registry.sources], ["Example Film (1951)"])

    def test_sources_are_part_of_the_saved_answer(self) -> None:
        from projectionist.agent.curator import _append_sources_block, _finalize_chat_blocks

        registry, _ = self._call("read_about_film", {"title": "Example Film", "year": 1949})
        blocks: list = [{"type": "text", "content": "It matters."}]
        _append_sources_block(blocks, registry)
        self.assertEqual(
            _finalize_chat_blocks(blocks, registry)[1],
            {"type": "sources", "items": [{"title": "Example Film", "url": "https://en.wikipedia.org/wiki/Example_Film",
                                           "license": "CC BY-SA 4.0"}]},
        )


if __name__ == "__main__":
    unittest.main()
