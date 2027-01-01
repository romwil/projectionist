"""TMDB is an extra for the pages, off until the owner turns it on. Nothing needs it."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.connectors.tmdb import TMDBClient
from projectionist.library.external_search import screen_client
from projectionist.library.outside_art import outside_art
from projectionist.web.setup import build_setup_status

ROOT = Path(__file__).resolve().parents[1]

# A page shows what these ask for. No language model reads it.
MAY_ASK_TMDB = {
    "projectionist/connectors/__init__.py",
    "projectionist/library/external_search.py",
    "projectionist/library/outside_art.py",
    "projectionist/web/setup.py",
}
MAY_USE_THE_SCREEN_CLIENT = {
    "projectionist/library/external_search.py",
    "projectionist/library/outside_art.py",
    "projectionist/library/titles.py",
}


class TmdbSwitchTests(unittest.TestCase):
    def test_a_saved_key_alone_does_not_ask_tmdb(self) -> None:
        self.assertEqual(Settings(tmdb_api_key="k").active_tmdb_key, "")
        self.assertIsInstance(screen_client(Settings(tmdb_api_key="k")), FilmReference)

    def test_the_switch_needs_a_key_too(self) -> None:
        self.assertIsInstance(screen_client(Settings(tmdb_enabled=True)), FilmReference)
        self.assertIsInstance(screen_client(Settings(tmdb_enabled=True, tmdb_api_key="k")), TMDBClient)

    def test_pictures_ask_tmdb_only_when_it_is_on(self) -> None:
        with patch("projectionist.library.outside_art.TMDBClient") as client:
            client.return_value.movie_details.return_value = {"poster_path": "/p.jpg"}
            client.return_value.poster_url.return_value = "https://pictures.example/p.jpg"
            self.assertEqual(outside_art(Settings(tmdb_api_key="k"), "movie", 7, "poster"), "")
            client.assert_not_called()
            on = Settings(tmdb_api_key="k", tmdb_enabled=True)
            self.assertEqual(outside_art(on, "movie", 7, "poster"), "https://pictures.example/p.jpg")

    def test_the_switch_is_kept_with_the_settings(self) -> None:
        self.assertTrue(Settings.from_mapping({"tmdb_enabled": True}).tmdb_enabled)
        self.assertFalse(Settings.from_mapping({}).tmdb_enabled)

    def test_a_hand_written_switch_means_what_it_says(self) -> None:
        for written, on in (("false", False), ("0", False), (None, False), ("true", True), (True, True)):
            kept = Settings.from_mapping({"tmdb_enabled": written, "tmdb_api_key": "k"})
            self.assertEqual(bool(kept.active_tmdb_key), on, written)

    def test_a_household_without_tmdb_is_ready(self) -> None:
        status = build_setup_status(Settings(plex_url="http://plex.example", plex_token="t"))
        self.assertTrue(status["ready_to_curate"])
        self.assertIn("Optional", status["checks"]["tmdb"]["message"])

    def test_only_pages_can_reach_tmdb(self) -> None:
        asks, screens = set(), set()
        for path in (ROOT / "projectionist").rglob("*.py"):
            text, name = path.read_text(encoding="utf-8"), str(path.relative_to(ROOT))
            if re.search(r"import .*TMDBClient|connectors import tmdb|connectors\.tmdb", text):
                asks.add(name)
            if re.search(r"\bscreen_client\b", text):
                screens.add(name)
        self.assertEqual(asks, MAY_ASK_TMDB)
        self.assertEqual(screens, MAY_USE_THE_SCREEN_CLIENT)


if __name__ == "__main__":
    unittest.main()
