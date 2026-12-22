"""A title link in a Curator reply opens the title it names."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.agent.title_links import repair_blocks, repair_title_links
from projectionist.library.db import Database


class TitleLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        for rk, tmdb, title, year in (
            ("501", 9077, "Example Spider", 1955),
            ("502", 8851, "Example Ooze", 1958),
            ("503", 9599, "Example Ooze", 1988),
            ("504", 700, "Owned Elsewhere", 2001),
            ("505", 800, "Café Example & Sons", 1999),
        ):
            self.db.upsert_library_item(
                {"rating_key": rk, "tmdb_id": tmdb, "media_type": "movie", "title": title, "year": year}
            )
        self.lookups = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def fix(self, text, names=None, **kwargs):
        def lookup(kind, tmdb_id):
            self.lookups.append((kind, tmdb_id))
            return (names or {}).get(tmdb_id)

        return repair_title_links(text, self.db, lookup=lookup, **kwargs)

    def test_right_links_are_left_alone_without_a_lookup(self) -> None:
        text = "**[Example Spider](/title/movie/9077)** (1955), [Cafe Example and Sons](/title/movie/800)"
        self.assertEqual(self.fix(text), text)
        self.assertEqual(self.lookups, [])

    def test_an_invented_id_is_replaced_by_the_owned_title(self) -> None:
        self.assertEqual(
            self.fix("Start with [Example Spider](/title/movie/31693)."),
            "Start with [Example Spider](/title/movie/9077).",
        )

    def test_the_year_beside_the_link_picks_the_right_version(self) -> None:
        self.assertIn("/title/movie/8851", self.fix("**[Example Ooze](/title/movie/26269)** — 1958, a classic"))
        self.assertIn("/title/movie/9599", self.fix("[Example Ooze (1988)](/title/movie/26269)"))

    def test_an_id_that_is_another_owned_title_is_corrected(self) -> None:
        self.assertIn("/title/movie/9077", self.fix("[Example Spider](/title/movie/700)"))

    def test_a_rating_key_written_as_a_tmdb_id_is_corrected(self) -> None:
        self.assertIn("/title/movie/9077", self.fix("[Example Spider](/title/movie/501)"))

    def test_a_title_not_owned_is_checked_and_searched_for_when_wrong(self) -> None:
        self.assertIn("/title/movie/555", self.fix("[Gap Film](/title/movie/555)", {555: ["Gap Film"]}))
        self.assertEqual(
            self.fix("[Odd Gap & Co](/title/movie/39297)", {39297: ["Something Else"]}),
            "[Odd Gap & Co](/search?q=Odd%20Gap%20%26%20Co)",
        )

    def test_a_title_known_by_another_name_keeps_its_link(self) -> None:
        text = "[Its Other Name](/title/movie/700)"
        self.assertEqual(self.fix(text, {700: ["Owned Elsewhere", "Its Other Name"]}), text)

    def test_a_remake_a_tool_confirmed_keeps_its_link_with_a_year(self) -> None:
        text = "**[Example Spider](/title/movie/31693)** (2024)"
        self.assertEqual(self.fix(text, known={("movie", 31693): "Example Spider"}), text)

    def test_another_real_film_of_the_same_name_keeps_its_link(self) -> None:
        text = "[Example Spider](/title/movie/31693)"
        self.assertEqual(self.fix(text, {31693: ["Example Spider"]}), text)
        self.assertIn("/title/movie/9077", self.fix(text, {31693: ["Fish Tank Loop"]}))

    def test_a_shortened_title_keeps_its_link(self) -> None:
        for label, real in (
            ("The Quest: Battle of the Five Hills", "The Quest: The Battle of the Five Hills"),
            ("Skyline: A Family Saga Ch.1", "Skyline: A Family Saga - Chapter 1"),
        ):
            text = f"[{label}](/title/movie/555)"
            self.assertEqual(self.fix(text, {555: [real]}), text)
        self.assertIn("/search?q=", self.fix("[Gap Man 3](/title/movie/555)", {555: ["Gap Man 2"]}))

    def test_a_longer_title_containing_the_words_is_not_the_same_title(self) -> None:
        self.assertIn("/search?q=", self.fix("[Night Boat](/title/movie/555)", {555: ["Last Night Boat Home"]}))
        text = "[Doctor Gap](/title/movie/555)"
        self.assertEqual(self.fix(text, {555: ["Doctor Gap, or How It Began"]}), text)

    def test_a_failed_check_is_not_a_missing_title(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch

        from projectionist.agent import title_links

        for error, answer in (
            ("HTTP 503 from https://tmdb.test/3/movie/14045: busy", None),
            ("Timeout requesting https://tmdb.test/3/movie/14045", None),
            ("HTTP 404 from https://tmdb.test/3/movie/14045: gone", []),
        ):
            title_links._NAMES.clear()
            with patch("projectionist.connectors.tmdb.TMDBClient.title_names", side_effect=RuntimeError(error)):
                lookup = title_links.tmdb_lookup(SimpleNamespace(tmdb_api_key="k"))
                self.assertEqual(lookup("movie", 14045), answer, error)
        title_links._NAMES.clear()

    def test_when_nobody_can_say_the_link_stays(self) -> None:
        text = "[Gap Film](/title/movie/555)"
        self.assertEqual(self.fix(text), text)

    def test_titles_the_tools_returned_need_no_lookup(self) -> None:
        text = "[Gap Film](/title/movie/555)"
        self.assertEqual(self.fix(text, known={("movie", 555): "Gap Film"}), text)
        self.assertEqual(self.lookups, [])

    def test_link_words_that_are_not_a_title_are_left_alone(self) -> None:
        text = "[open it](/title/movie/700) and [here](/title/movie/9077?x=1)"
        self.assertEqual(self.fix(text, {700: ["Owned Elsewhere"], 9077: ["Example Spider"]}), text)

    def test_a_long_thread_reads_the_library_once_and_sees_new_titles(self) -> None:
        from unittest.mock import patch

        from projectionist.agent import title_links

        with patch.object(title_links, "_Library", wraps=title_links._Library) as built:
            for _ in range(30):
                self.fix("[Example Spider](/title/movie/9077)")
            self.assertLessEqual(built.call_count, 1)
        self.db.upsert_library_item(
            {"rating_key": "600", "tmdb_id": 4321, "media_type": "movie", "title": "Late Arrival", "year": 2020}
        )
        self.assertIn("/title/movie/4321", self.fix("[Late Arrival](/title/movie/31693)"))

    def test_blocks_only_change_their_text(self) -> None:
        cards = {"type": "title_cards", "items": [{"title": "Example Spider"}]}
        blocks = [{"type": "text", "content": "[Example Spider](/title/movie/31693)"}, cards]
        out = repair_blocks(blocks, self.db, lookup=lambda *_: None)
        self.assertIn("/title/movie/9077", out[0]["content"])
        self.assertIs(out[1], cards)


if __name__ == "__main__":
    unittest.main()
