"""Tests for safe, provenance-aware title research."""

from __future__ import annotations

import sqlite3
import unittest
from unittest.mock import MagicMock, patch

from projectionist.config_store import Settings


class TitleResearchTests(unittest.TestCase):
    @patch("projectionist.research.title_research.FilmReference")
    def test_person_research_and_filmography_comparison(self, tmdb_cls) -> None:
        from projectionist.research.title_research import compare_filmographies, research_person

        tmdb_cls.return_value.person_details.side_effect = [
            {
                "id": 1, "name": "One", "combined_credits": {
                    "cast": [{"id": 10, "media_type": "movie", "title": "Shared"}],
                    "crew": [{"id": 11, "media_type": "tv", "name": "Only One", "job": "Director"}],
                },
            },
            {
                "id": 2, "name": "Two", "combined_credits": {
                    "cast": [{"id": 10, "media_type": "movie", "title": "Shared"}],
                },
            },
        ]
        left = research_person(Settings(tmdb_api_key="configured"), name="One", tmdb_id=1)
        right = research_person(Settings(tmdb_api_key="configured"), name="Two", tmdb_id=2)
        comparison = compare_filmographies(left, right)
        self.assertEqual(len(left["filmography"]), 2)
        self.assertEqual(comparison["shared_credits"], 1)
        self.assertEqual(comparison["left_only"], 1)
        self.assertFalse(left["filmography"][0]["in_library"])

    @patch("projectionist.research.title_research.FilmReference")
    def test_person_filmography_annotates_library_ownership(self, tmdb_cls) -> None:
        from projectionist.library.db import Database
        from projectionist.research.title_research import research_person
        import tempfile
        from pathlib import Path

        tmdb_cls.return_value.person_details.return_value = {
            "id": 1,
            "name": "Guest",
            "combined_credits": {
                "cast": [
                    {"id": 10, "media_type": "movie", "title": "Owned Guest"},
                    {"id": 11, "media_type": "movie", "title": "Missing Guest"},
                ],
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            db.upsert_library_items(
                [
                    {
                        "rating_key": "rk-10",
                        "media_type": "movie",
                        "title": "Owned Guest",
                        "tmdb_id": 10,
                        "in_radarr": 0,
                    }
                ]
            )
            result = research_person(
                Settings(tmdb_api_key="configured"), name="Guest", tmdb_id=1, db=db
            )
        by_id = {entry["tmdb_id"]: entry for entry in result["filmography"]}
        self.assertTrue(by_id[10]["in_library"])
        self.assertFalse(by_id[10]["in_radarr"])
        self.assertFalse(by_id[11]["in_library"])

    @patch("projectionist.research.title_research.FilmReference")
    def test_company_research_needs_the_exact_name(self, tmdb_cls) -> None:
        from projectionist.research.title_research import research_company

        tmdb_cls.return_value.search_company.return_value = [{"id": 42, "name": "Studio"}]
        other = research_company(Settings(), name="Ambiguous")
        self.assertEqual(other["sources_checked"]["wikidata"]["status"], "empty")
        tmdb_cls.return_value.company_details.return_value = {
            "id": 42, "name": "Studio", "description": "Public facts",
        }
        result = research_company(Settings(tmdb_api_key="configured"), name="Studio", tmdb_id=42)
        self.assertEqual(result["identity"]["wikidata_id"], "Q42")
        self.assertEqual(result["sources_checked"]["wikidata"]["status"], "ok")

    @patch("projectionist.research.title_research.fetch_extract", return_value="Wikipedia context.")
    @patch("projectionist.research.title_research.FilmReference")
    def test_research_combines_wikidata_and_wikipedia_with_provenance(self, tmdb_cls, wiki) -> None:
        from projectionist.research.title_research import research_title

        tmdb_cls.return_value.movie_details.return_value = {
            "id": 1725116,
            "title": "Simpsley",
            "release_date": "2026-07-03",
            "overview": "TMDB plot.",
            "tagline": "A Simpsons noir?",
            "credits": {
                "cast": [{"name": "Dan Castellaneta", "character": "Homer Simpsley"}],
                "crew": [{"name": "Debbie Bruce Mahan", "job": "Director"}],
            },
            "keywords": {"keywords": []},
            "external_ids": {"imdb_id": "tt43140642"},
        }

        result = research_title(
            Settings(tmdb_api_key="configured"),
            title="Simpsley",
            year=2026,
            media_type="movie",
            tmdb_id=1725116,
        )

        self.assertEqual(result["identity"]["title"], "Simpsley")
        self.assertEqual(result["plot"]["overview"], "TMDB plot.")
        self.assertEqual(result["plot"]["wikipedia_extract"], "Wikipedia context.")
        self.assertEqual(result["credits"]["cast"][0]["name"], "Dan Castellaneta")
        self.assertEqual(result["sources_checked"]["wikidata"]["status"], "ok")
        self.assertEqual(result["sources_checked"]["wikipedia"]["status"], "ok")
        self.assertNotIn("api_key", str(result))
        wiki.assert_called_once_with(
            "Simpsley", year=2026, media_type="movie", imdb_id="tt43140642", tmdb_id=1725116
        )

    @patch("projectionist.research.title_research.fetch_extract", return_value="")
    def test_research_reports_unconfigured_optional_sources(self, _extract) -> None:
        from projectionist.research.title_research import research_title

        result = research_title(Settings(), title="Unknown", media_type="movie")

        self.assertEqual(result["sources_checked"]["wikidata"]["status"], "unavailable")
        self.assertEqual(result["sources_checked"]["omdb"]["status"], "not_configured")
        self.assertEqual(result["sources_checked"]["tvdb"]["status"], "not_configured")

    @patch("projectionist.research.title_research.fetch_extract", return_value="")
    def test_title_research_returns_result_when_memory_save_fails(self, _extract) -> None:
        from projectionist.research.title_research import research_title

        db = MagicMock()
        db.save_repository_research.side_effect = sqlite3.OperationalError("database is locked")

        result = research_title(Settings(), title="Unknown", db=db)

        self.assertEqual(result["identity"]["title"], "Unknown")
        self.assertNotIn("memory", result)
        self.assertIn("could not be saved", result["warnings"][-1])

    @patch("projectionist.research.title_research.FilmReference")
    def test_person_research_returns_result_when_memory_save_fails(self, tmdb_cls) -> None:
        from projectionist.research.title_research import research_person

        tmdb_cls.return_value.person_details.return_value = {"id": 1, "name": "One"}
        db = MagicMock()
        db.save_repository_research.side_effect = sqlite3.OperationalError("database is locked")

        result = research_person(Settings(tmdb_api_key="configured"), name="One", tmdb_id=1, db=db)

        self.assertEqual(result["identity"]["name"], "One")
        self.assertNotIn("memory", result)
        self.assertIn("could not be saved", result["warnings"][-1])

    @patch("projectionist.research.title_research.FilmReference")
    def test_company_research_returns_result_when_memory_save_fails(self, tmdb_cls) -> None:
        from projectionist.research.title_research import research_company

        tmdb_cls.return_value.search_company.return_value = [{"id": 42, "name": "Studio"}]
        tmdb_cls.return_value.company_details.return_value = {"id": 42, "name": "Studio"}
        db = MagicMock()
        db.save_repository_research.side_effect = sqlite3.OperationalError("database is locked")

        result = research_company(Settings(tmdb_api_key="configured"), name="Studio", tmdb_id=42, db=db)

        self.assertEqual(result["identity"]["name"], "Studio")
        self.assertNotIn("memory", result)
        self.assertIn("could not be saved", result["warnings"][-1])


if __name__ == "__main__":
    unittest.main()
