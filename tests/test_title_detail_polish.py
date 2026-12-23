"""Tests for title detail polish: rating star subset, episode stills, resume CTA, runtime rounding."""

from __future__ import annotations

import asyncio
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from projectionist.connectors.plex import runtime_minutes_from_ms
from projectionist.library.art_egress import ArtUnavailable
from projectionist.library.cached_art import art_route, load_cached_art
from projectionist.library.db import Database
from projectionist.library.episodes import query_show_seasons
from projectionist.library.member_progress import ensure_table, show_episode_for_member
from projectionist.library.title_member_context import resolve_member_resume


class TestTitleDetailPolish(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(pathlib.Path(self._tmp.name) / "test.db")
        self.db.upsert_library_items(
            [
                {
                    "rating_key": "show-100",
                    "media_type": "show",
                    "title": "Harbor Station",
                    "year": 2022,
                    "tmdb_id": 99100,
                    "summary": "A coastal relay drama.",
                }
            ]
        )
        show_row = self.db.library_item_by_rating_key("show-100")
        assert show_row is not None
        self.show_id = int(show_row["id"])
        with self.db.connect() as conn:
            ensure_table(conn)
            conn.execute(
                """
                INSERT INTO library_episodes
                    (show_item_id, rating_key, season_number, episode_number,
                     title, summary, duration_ms, runtime_minutes, view_count)
                VALUES
                    (?, 'ep-s0e1', 0, 1, 'Behind the Harbor', 'Bonus', 900000, 15, 0),
                    (?, 'ep-s1e1', 1, 1, 'Pilot', 'First watch.', 2675000, 44, 1),
                    (?, 'ep-s5e1', 5, 1, 'Opening Night', 'Return.', 2675000, 44, 1),
                    (?, 'ep-s5e2', 5, 2, 'Low Tide', 'Next up.', 2675000, 44, 0)
                """,
                (self.show_id, self.show_id, self.show_id, self.show_id),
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
        res = query_show_seasons(self.db, show_id=self.show_id)
        seasons = {s["season_number"]: s for s in res["seasons"]}
        s5 = seasons[5]
        ep1 = s5["episodes"][0]
        self.assertEqual(
            ep1["still_url"],
            art_route("episode", "rating_key", "ep-s5e1", "thumb"),
        )
        self.assertEqual(ep1["summary"], "Return.")
        self.assertEqual(ep1["duration_ms"], 2_675_000)
        # Re-rounded from duration_ms (2_675_000ms -> 45 min), fixing stored 44 truncation
        self.assertEqual(ep1["runtime_minutes"], 45)

    def test_show_episode_and_resume_advance_after_completed_without_season_or_show_id(
        self,
    ) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_title_progress
                    (user_id, rating_key, media_type, show_item_id,
                     season_number, episode_number, offset_ms, duration_ms,
                     completed, last_viewed_at, updated_at)
                VALUES
                    ('u-member', 'ep-s5e1', 'episode', NULL,
                     NULL, NULL, 0, 2675000, 1, 1730000000, 1730000000)
                """
            )
        ep = show_episode_for_member(self.db, "u-member", self.show_id)
        self.assertIsNotNone(ep)
        assert ep is not None
        self.assertEqual(ep["rating_key"], "ep-s5e2")
        self.assertEqual(ep["season_number"], 5)
        self.assertEqual(ep["episode_number"], 2)

        dumped = {
            "in_library": True,
            "media_type": "show",
            "rating_key": "show-100",
            "library_item_id": self.show_id,
            "tmdb_id": 99100,
        }
        resume = resolve_member_resume(
            self.db,
            dumped,
            user=SimpleNamespace(id="u-member"),
        )
        self.assertIsNotNone(resume)
        assert resume is not None
        self.assertEqual(resume["plex_rating_key"], "ep-s5e2")
        self.assertEqual(resume["season_number"], 5)
        self.assertEqual(resume["episode_number"], 2)

    def test_show_episode_for_member_prefers_regular_season_over_specials(self) -> None:
        # No progress rows yet: should pick S1 E1, not S0 E1 special
        ep = show_episode_for_member(self.db, "u-member", self.show_id)
        self.assertIsNotNone(ep)
        assert ep is not None
        self.assertEqual(ep["rating_key"], "ep-s1e1")
        self.assertEqual(ep["season_number"], 1)
        self.assertEqual(ep["episode_number"], 1)

    def test_episode_thumb_falls_back_to_tmdb_still_when_plex_thumb_missing(self) -> None:
        settings = SimpleNamespace(
            plex_url="http://127.0.0.1:32400",
            plex_token="tok-demo",
            tmdb_api_key="tmdb-demo",
            features=SimpleNamespace(multi_user_enabled=False),
        )
        user = SimpleNamespace(id="u-owner", role="owner", youth_mode=False)

        async def fake_fetch(plan, _settings):
            if "image.tmdb.org" in plan.url:
                return b"\xff\xd8\xff\xd9", "image/jpeg"
            raise ArtUnavailable("plex 404")

        with (
            patch(
                "projectionist.library.cached_art.fetch_art",
                new=AsyncMock(side_effect=fake_fetch),
            ),
            patch(
                "projectionist.connectors.tmdb.TMDBClient.tv_season_details",
                return_value={
                    "episodes": [
                        {"episode_number": 2, "still_path": "/still-s5e2.jpg"},
                    ]
                },
            ),
        ):
            body, content_type, _etag = asyncio.run(
                load_cached_art(
                    self.db,
                    settings,
                    media_type="episode",
                    item_id="ep-s5e2",
                    id_type="rating_key",
                    kind="thumb",
                    user=user,
                    data_dir=pathlib.Path(self._tmp.name),
                )
            )
        self.assertEqual(body, b"\xff\xd8\xff\xd9")
        self.assertEqual(content_type, "image/jpeg")

    def test_material_symbols_subset_contains_star(self) -> None:
        repo_root = pathlib.Path(__file__).resolve().parents[1]
        script = (repo_root / "scripts" / "subset_material_symbols.py").read_text(encoding="utf-8")
        self.assertIn('"star"', script)


if __name__ == "__main__":
    unittest.main()
