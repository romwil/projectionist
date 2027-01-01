"""Tests for the GET /api/search/external ("Search beyond the collection") endpoint."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


def _movie_page():
    return {
        "total_results": 2,
        "results": [
            {
                "id": 603,
                "title": "The Matrix",
                "release_date": "1999-03-31",
                "overview": "A hacker discovers reality is a simulation.",
                "vote_average": 8.2,
            },
            {
                "id": 604,
                "title": "The Matrix Reloaded",
                "release_date": "2003-05-15",
                "overview": "Neo continues the fight.",
                "vote_average": 7.0,
            },
        ],
    }


class ExternalSearchApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-external-search-session-secret"
        os.environ["LLM_PROVIDER"] = "ollama"
        # Keep TMDB config driven purely by settings.json so the not-configured
        # case is deterministic even if another test leaked TMDB_API_KEY.
        self._prev_tmdb_env = os.environ.pop("TMDB_API_KEY", None)
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()

        self._settings_path = Path(self._tmpdir.name) / "settings.json"
        self._write_settings(tmdb=True)

        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        app_mod.DATA_DIR = Path(self._tmpdir.name)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        self._jobs = jobs
        self._app_mod = app_mod

        self._login(10, "Owner")

        db = jobs.get_job_manager().db
        # Owned title so de-dupe flags one of the two search hits as in_library.
        db.upsert_library_item(
            {
                "rating_key": "rk-matrix",
                "media_type": "movie",
                "title": "The Matrix",
                "year": 1999,
                "tmdb_id": 603,
            }
        )
        db.upsert_plex_user(
            user_id="plex-20",
            display_name="Member",
            email="member@example.com",
            plex_user_id="20",
            role="member",
        )
        db.upsert_plex_user(
            user_id="plex-30",
            display_name="Guest",
            email="guest@example.com",
            plex_user_id="30",
            role="guest",
        )

    def tearDown(self) -> None:
        self._jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        for key in ("PROJECTIONIST_SKIP_DOTENV", "LLM_PROVIDER", "PROJECTIONIST_SESSION_SECRET", "DATA_DIR"):
            os.environ.pop(key, None)
        if self._prev_tmdb_env is not None:
            os.environ["TMDB_API_KEY"] = self._prev_tmdb_env
        self._tmpdir.cleanup()

    def _write_settings(self, *, tmdb: bool) -> None:
        payload = {
            "features": {"multi_user_enabled": True},
            "auth": {"mode": "plex", "plex_login_enabled": True},
            "llm_provider": "ollama",
            "onboarding_complete": True,
        }
        if tmdb:
            payload.update(tmdb_api_key="test-tmdb-key", tmdb_enabled=True)
        self._settings_path.write_text(json.dumps(payload), encoding="utf-8")

    def _login(self, plex_id: int, title: str) -> None:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title}@example.com"},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)

    def _mock_tmdb(self, mock_cls):
        mock_tmdb = mock_cls.return_value
        mock_tmdb.search_movie_page.return_value = _movie_page()
        mock_tmdb.poster_url.return_value = ""
        mock_tmdb.backdrop_url.return_value = ""
        return mock_tmdb

    @patch("projectionist.library.external_search.TMDBClient")
    def test_success_returns_titlecard_items(self, mock_cls) -> None:
        self._mock_tmdb(mock_cls)
        resp = self.client.get("/api/search/external", params={"q": "the matrix", "media_type": "movie"})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["query"], "the matrix")
        self.assertEqual(body["media_type"], "movie")
        self.assertEqual(body["returned"], 2)
        titles = {item["title"] for item in body["items"]}
        self.assertEqual(titles, {"The Matrix", "The Matrix Reloaded"})
        for item in body["items"]:
            self.assertIn("already_queued", item)
            self.assertIn("in_library", item)

    @patch("projectionist.library.external_search.TMDBClient")
    def test_dedupe_flags_owned_title_in_library(self, mock_cls) -> None:
        self._mock_tmdb(mock_cls)
        resp = self.client.get("/api/search/external", params={"q": "the matrix"})
        self.assertEqual(resp.status_code, 200, resp.text)
        by_id = {item["tmdb_id"]: item for item in resp.json()["items"]}
        self.assertTrue(by_id[603]["in_library"])  # owned
        self.assertFalse(by_id[604]["in_library"])  # not owned

    def test_without_a_tmdb_key_wikidata_answers(self) -> None:
        self._write_settings(tmdb=False)
        film = {"id": 7, "title": "Example Film", "release_date": "1949", "overview": "", "fame": 1, "awards": 0}
        with patch(
            "projectionist.connectors.film_reference.FilmReference.search_movie_page",
            return_value={"results": [film], "total_results": 1},
        ):
            resp = self.client.get("/api/search/external", params={"q": "Example Film"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["items"][0]["title"], "Example Film")

    def test_empty_query_rejected(self) -> None:
        resp = self.client.get("/api/search/external", params={"q": "   "})
        self.assertEqual(resp.status_code, 400)

    @patch("projectionist.library.external_search.TMDBClient")
    def test_member_gets_public_schema(self, mock_cls) -> None:
        self._mock_tmdb(mock_cls)
        self.client.post("/api/auth/logout")
        self._login(20, "Member")
        resp = self.client.get("/api/search/external", params={"q": "the matrix"})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["returned"], 2)
        for item in body["items"]:
            # Public schema drops internal fields but keeps the acquisition flags
            # a member card needs (in_library + already_queued). These cards carry
            # no play ID for anyone; the title page has it.
            self.assertFalse(item.get("rating_key"))
            self.assertNotIn("in_radarr", item)
            self.assertNotIn("in_sonarr", item)
            self.assertIn("in_library", item)
            self.assertIn("already_queued", item)

    @patch("projectionist.library.external_search.TMDBClient")
    def test_guest_can_search_beyond_collection(self, mock_cls) -> None:
        self._mock_tmdb(mock_cls)
        self.client.post("/api/auth/logout")
        self._login(30, "Guest")
        resp = self.client.get("/api/search/external", params={"q": "the matrix"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["returned"], 2)

    @patch("projectionist.library.external_search.TMDBClient")
    def test_type_all_searches_movies_and_shows_gap_stays_out_of_library(self, mock_cls) -> None:
        """Type All looks beyond as movies+TV. A similar-title gap movie stays in_library false."""
        db = self._jobs.get_job_manager().db
        db.upsert_library_item(
            {
                "rating_key": "sliders-1995",
                "media_type": "show",
                "title": "Sliders",
                "year": 1995,
                "tmdb_id": 1227,
            }
        )
        mock_tmdb = self._mock_tmdb(mock_cls)
        mock_tmdb.search_movie_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 90001,
                    "title": "Sliders of Ghost Town",
                    "release_date": "2024-06-01",
                    "overview": "A western.",
                    "vote_average": 5.1,
                }
            ],
        }
        mock_tmdb.search_tv_page.return_value = {
            "total_results": 1,
            "results": [
                {
                    "id": 1227,
                    "name": "Sliders",
                    "first_air_date": "1995-03-22",
                    "overview": "Parallel Earths.",
                    "vote_average": 7.4,
                }
            ],
        }
        mock_tmdb.tv_details.return_value = {"id": 1227, "external_ids": {"tvdb_id": 4085}}

        resp = self.client.get("/api/search/external", params={"q": "sliders", "media_type": "all"})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["media_type"], "all")
        by_id = {item["tmdb_id"]: item for item in body["items"]}
        self.assertIn(1227, by_id)
        self.assertIn(90001, by_id)
        self.assertTrue(by_id[1227]["in_library"])
        self.assertEqual(by_id[1227]["media_type"], "show")
        self.assertFalse(by_id[90001]["in_library"])
        self.assertEqual(by_id[90001]["media_type"], "movie")
        self.assertEqual(by_id[90001]["title"], "Sliders of Ghost Town")
        mock_tmdb.search_movie_page.assert_called()
        mock_tmdb.search_tv_page.assert_called()


if __name__ == "__main__":
    unittest.main()
