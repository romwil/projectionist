"""Tests for title detail polish: rating star subset, episode stills, resume CTA, runtime rounding."""

from __future__ import annotations

import pathlib
import tempfile
import unittest

from projectionist.connectors.plex import runtime_minutes_from_ms
from projectionist.db.database import Database
from projectionist.library.episodes import query_show_seasons
from projectionist.library.member_progress import show_episode_for_member


class TestTitleDetailPolish(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(pathlib.Path(self._tmp.name) / "test.db")
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO library_items (id, rating_key, title, media_type, year, tmdb_id)
                VALUES (1, 'show-100', 'Harbor Station', 'show', 2022, 99100)
                """
            )
            conn.execute(
                """
                INSERT INTO library_episodes
                    (id, show_item_id, rating_key, season_number, episode_number,
                     title, summary, duration_ms, runtime_minutes, view_count)
                VALUES
                    (10, 1, 'ep-s0e1', 0, 1, 'Behind the Harbor', 'Bonus', 900000, 15, 0),
                    (11, 1, 'ep-s1e1', 1, 1, 'Pilot', 'First watch.', 2675000, 44, 1),
                    (12, 1, 'ep-s5e1', 5, 1, 'Opening Night', 'Return.', 2675000, 44, 1),
                    (13, 1, 'ep-s5e2', 5, 2, 'Low Tide', 'Next up.', 2675000, 44, 0)
                """
            )
            conn.execute(
                """
                INSERT INTO users (id, username, display_name, password_hash, role)
                VALUES (7, 'member_a', 'Member A', 'x', 'member')
                """
            )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_runtime_minutes_from_ms_half_up(self) -> None:
        self.assertEqual(runtime_minutes_from_ms(2_675_000), 45)
        self.assertEqual(runtime_minutes_from_ms(2_670_000), 45)
        self.assertEqual(runtime_minutes_from_ms(2_669_999), 44)
        self.assertEqual(runtime_minutes_from_ms(12_000), 1)
        self.assertIsNone(runtime_minutes_from_ms(0))
        self.assertIsNone(runtime_minutes_from_ms(None))

    def test_query_show_seasons_includes_still_url_summary_and_rounded_runtime(self) -> None:
        res = query_show_seasons(self.db, show_id=1)
        seasons = {s["season_number"]: s for s in res["seasons"]}
        s5 = seasons[5]
        ep1 = s5["episodes"][0]
        self.assertEqual(ep1["still_url"], "/api/library/art/episode/rating_key/ep-s5e1/thumb")
        self.assertEqual(ep1["summary"], "Return.")
        self.assertEqual(ep1["duration_ms"], 2_675_000)
        # Re-rounded from duration_ms (2_675_000ms -> 45 min), fixing stored 44 truncation
        self.assertEqual(ep1["runtime_minutes"], 45)

    def test_show_episode_for_member_advances_after_completed_without_season_number(self) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO member_watch_progress
                    (user_id, rating_key, media_type, show_rating_key,
                     season_number, episode_number, offset_ms, duration_ms, completed, updated_at)
                VALUES
                    (7, 'ep-s5e1', 'episode', 'show-100', NULL, NULL, 0, 2675000, 1, '2026-12-05T10:00:00Z')
                """
            )
        resume = show_episode_for_member(self.db, user_id=7, show_rating_key="show-100")
        self.assertIsNotNone(resume)
        self.assertEqual(resume["plex_rating_key"], "ep-s5e2")
        self.assertEqual(resume["season_number"], 5)
        self.assertEqual(resume["episode_number"], 2)

    def test_show_episode_for_member_prefers_regular_season_over_specials(self) -> None:
        # No progress rows yet: should pick S1 E1, not S0 E1 special
        resume = show_episode_for_member(self.db, user_id=7, show_rating_key="show-100")
        self.assertIsNotNone(resume)
        self.assertEqual(resume["plex_rating_key"], "ep-s1e1")
        self.assertEqual(resume["season_number"], 1)
        self.assertEqual(resume["episode_number"], 1)

    def test_material_symbols_subset_contains_star(self) -> None:
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        script = (repo_root / "scripts" / "subset_material_symbols.py").read_text(encoding="utf-8")
        self.assertIn('"star"', script)


if __name__ == "__main__":
    unittest.main()
