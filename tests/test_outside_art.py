"""Posters for titles the household does not own: found when a browser asks, never told to the model."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.connectors.film_reference import FilmReference
from projectionist.library.art_egress import plan_art_fetch
from projectionist.library.cached_art import ArtNotFound, load_cached_art
from projectionist.library.db import Database
from projectionist.library.external_search import _tmdb_card
from projectionist.library.outside_art import outside_art
from projectionist.theater.poster_cache import reset_poster_caches_for_tests

JPEG = b"\xff\xd8\xff" + b"\x00" * 32
TVMAZE = "https://static.tvmaze.com/uploads/images/original_untouched/1/2.jpg"
FANART = "https://assets.fanart.tv/fanart/movies/7/movieposter/a.jpg"


def settings(**keys):
    return SimpleNamespace(**{"active_tmdb_key": "", "fanart_api_key": "", "plex_url": "", "plex_token": "",
                              "youth": SimpleNamespace(max_content_rating="PG-13"), **keys})


class OutsideArtTests(unittest.TestCase):
    def test_a_series_picture_comes_from_tvmaze(self) -> None:
        with patch.object(FilmReference, "tv_details", return_value={"external_ids": {"tvdb_id": 70}}), patch(
            "projectionist.connectors.tvmaze.request_json", return_value={"id": 1, "image": {"original": TVMAZE}}
        ):
            self.assertEqual(outside_art(settings(), "show", 7, "poster"), TVMAZE)
        self.assertIsNotNone(plan_art_fetch(TVMAZE, settings()))

    def test_a_film_picture_comes_from_fanart_when_there_is_a_key(self) -> None:
        with patch("projectionist.connectors.fanart.request_json", return_value={"movieposter": [{"url": FANART}]}):
            self.assertEqual(outside_art(settings(fanart_api_key="k"), "movie", 7, "poster"), FANART)
        self.assertEqual(outside_art(settings(), "movie", 7, "poster"), "")

    def test_a_card_names_our_own_address(self) -> None:
        card = _tmdb_card({"id": 7, "title": "Example Film", "release_date": "1949"}, "movie", FilmReference())
        self.assertEqual(card.poster_url, "/api/library/art/movie/7?id_type=outside&kind=poster")


class OutsideArtRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.db = Database(self.folder / "t.db")
        reset_poster_caches_for_tests()
        self.addCleanup(reset_poster_caches_for_tests)

    def load(self, user, rating):
        async def fetch(plan, _settings):
            return JPEG, "image/jpeg"

        with patch("projectionist.library.cached_art.fetch_art", fetch), patch(
            "projectionist.library.outside_art.outside_art", return_value=FANART
        ), patch("projectionist.library.outside_art.outside_rating", return_value=rating):
            return asyncio.run(load_cached_art(
                self.db, settings(), media_type="movie", item_id="7", id_type="outside", kind="poster",
                user=user, data_dir=self.folder,
            ))

    def test_an_adult_gets_the_picture(self) -> None:
        self.assertEqual(self.load(SimpleNamespace(is_youth=False, role="member", id="a"), "R")[0], JPEG)

    def test_a_youth_member_only_gets_it_within_their_limit(self) -> None:
        youth = SimpleNamespace(is_youth=True, role="member", id="y")
        for rating in ("R", ""):
            with self.assertRaises(ArtNotFound):
                self.load(youth, rating)
        self.assertEqual(self.load(youth, "PG")[0], JPEG)


if __name__ == "__main__":
    unittest.main()
