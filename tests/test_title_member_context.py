"""Tests for member-scoped Title detail context (curator, reason, resume, on_list, playability)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.member_progress import record_progress
from projectionist.library.title_member_context import (
    attach_title_member_context,
    resolve_cached_playability_badges,
    resolve_member_curator,
    resolve_member_on_list,
    resolve_member_reason,
    resolve_member_resume,
)
from projectionist.web.library_privacy import sanitize_library_payload


def _seed_movie(
    db: Database,
    *,
    rating_key: str,
    title: str,
    tmdb_id: int,
    directors: list[str] | None = None,
    genres: list[str] | None = None,
    view_offset_ms: int = 0,
    duration_ms: int = 7_200_000,
) -> int:
    db.upsert_library_items(
        [
            {
                "rating_key": rating_key,
                "media_type": "movie",
                "title": title,
                "year": 2021,
                "tmdb_id": tmdb_id,
                "summary": f"{title} summary.",
                "genres": genres or ["Thriller"],
                "directors": directors or ["Elena Vance"],
                "cast": ["Samira Cole", "David Park"],
                "keywords": ["harbor", "lighthouse"],
                "view_offset_ms": view_offset_ms,
                "duration_ms": duration_ms,
                "file_size": 12_500_000_000,
            }
        ]
    )
    row = db.library_item_by_rating_key(rating_key)
    assert row is not None
    return int(row["id"])


class TestTitleMemberContext(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "test.db")
        self.settings = Settings()
        self.settings.features.multi_user_enabled = True
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO users (id, display_name, role, created_at) VALUES (?, ?, ?, ?)",
                ("u-alice", "Alice", "member", 1700000000.0),
            )
            conn.execute(
                "INSERT INTO users (id, display_name, role, created_at) VALUES (?, ?, ?, ?)",
                ("u-bob", "Bob", "member", 1700000000.0),
            )
        self.alice = SimpleNamespace(id="u-alice", role="member", display_name="Alice", curator_persona_id=None)
        self.bob = SimpleNamespace(id="u-bob", role="member", display_name="Bob", curator_persona_id=None)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_curator_returns_name_accent_and_initial(self) -> None:
        curator = resolve_member_curator(self.db, self.alice)
        self.assertTrue(curator["name"])
        self.assertTrue(curator["accent"].startswith("#"))
        self.assertEqual(len(curator["initial"]), 1)

    def test_resume_is_member_scoped_and_ignores_household_offset(self) -> None:
        _seed_movie(
            self.db,
            rating_key="rk-101",
            title="Harbor Watch",
            tmdb_id=10101,
            # Household offset should NEVER be surfaced as member resume
            view_offset_ms=1_800_000,
            duration_ms=7_200_000,
        )
        dumped = {
            "in_library": True,
            "media_type": "movie",
            "rating_key": "rk-101",
            "plex_rating_key": "rk-101",
            "tmdb_id": 10101,
            "runtime_minutes": 120,
        }
        # Neither Alice nor Bob has per-member progress yet
        self.assertIsNone(resolve_member_resume(self.db, dumped, user=self.alice))
        self.assertIsNone(resolve_member_resume(self.db, dumped, user=self.bob))

        # Progress under 2 minutes (60s) must not trigger resume
        record_progress(self.db, "u-alice", "rk-101", offset_ms=60_000, duration_ms=7_200_000)
        self.assertIsNone(resolve_member_resume(self.db, dumped, user=self.alice))

        # Progress at 30 minutes triggers resume for Alice only, not Bob
        record_progress(self.db, "u-alice", "rk-101", offset_ms=1_800_000, duration_ms=7_200_000)
        alice_resume = resolve_member_resume(self.db, dumped, user=self.alice)
        self.assertIsNotNone(alice_resume)
        assert alice_resume is not None
        self.assertEqual(alice_resume["offset_ms"], 1_800_000)
        self.assertEqual(alice_resume["total_ms"], 7_200_000)
        self.assertEqual(alice_resume["remaining_ms"], 5_400_000)
        self.assertEqual(alice_resume["progress_pct"], 25)
        self.assertIsNone(resolve_member_resume(self.db, dumped, user=self.bob))

    def test_show_resume_picks_members_unfinished_episode(self) -> None:
        self.db.upsert_library_items(
            [
                {
                    "rating_key": "rk-show-1",
                    "media_type": "show",
                    "title": "Signal Tower",
                    "year": 2023,
                    "tmdb_id": 20202,
                    "summary": "A coastal relay crew tracks an odd transmission.",
                }
            ]
        )
        show_row = self.db.library_item_by_rating_key("rk-show-1")
        assert show_row is not None
        show_id = int(show_row["id"])
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "rk-ep-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "First Light",
                    "duration_ms": 3_000_000,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "rk-ep-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Dead Frequency",
                    "duration_ms": 3_000_000,
                },
            ]
        )
        record_progress(self.db, "u-alice", "rk-ep-1", offset_ms=2_900_000, duration_ms=3_000_000)
        record_progress(self.db, "u-alice", "rk-ep-2", offset_ms=900_000, duration_ms=3_000_000)

        dumped = {
            "in_library": True,
            "media_type": "show",
            "rating_key": "rk-show-1",
            "library_item_id": show_id,
            "tmdb_id": 20202,
        }
        alice_resume = resolve_member_resume(self.db, dumped, user=self.alice)
        self.assertIsNotNone(alice_resume)
        assert alice_resume is not None
        self.assertEqual(alice_resume["plex_rating_key"], "rk-ep-2")
        self.assertEqual(alice_resume["episode_code"], "S1E2")
        self.assertEqual(alice_resume["episode_title"], "Dead Frequency")
        self.assertEqual(alice_resume["progress_pct"], 30)
        self.assertIsNone(resolve_member_resume(self.db, dumped, user=self.bob))

    def test_watchlist_on_list_is_member_scoped(self) -> None:
        self.db.add_watchlist_pin(
            pin_id="pin-alice-1",
            user_id="u-alice",
            tmdb_id=10101,
            tvdb_id=None,
            media_type="movie",
            title="Harbor Watch",
            plex_rating_key="rk-101",
        )
        dumped = {"media_type": "movie", "tmdb_id": 10101, "rating_key": "rk-101"}
        on_list_a, pin_a = resolve_member_on_list(self.db, self.settings, dumped, user=self.alice)
        on_list_b, pin_b = resolve_member_on_list(self.db, self.settings, dumped, user=self.bob)
        self.assertTrue(on_list_a)
        self.assertEqual(pin_a, "pin-alice-1")
        self.assertFalse(on_list_b)
        self.assertIsNone(pin_b)

    def test_playability_badges_only_from_cached_report(self) -> None:
        self.assertIsNone(resolve_cached_playability_badges(self.data_dir, "rk-4k"))
        report = {
            "profiles": [
                {
                    "id": "web",
                    "titles": [
                        {
                            "rating_key": "rk-4k",
                            "resolution": "4K",
                            "video_hdr": True,
                            "hdr": "HDR10",
                        },
                        {
                            "rating_key": "rk-1080",
                            "resolution": "1080p",
                            "video_hdr": False,
                        },
                    ],
                }
            ]
        }
        from projectionist.engine.playability import report_path

        target = report_path(self.data_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report), encoding="utf-8")
        badges_4k = resolve_cached_playability_badges(self.data_dir, "rk-4k")
        self.assertEqual(
            badges_4k,
            {"is_4k": True, "is_hdr": True, "resolution": "4K", "hdr": "HDR10"},
        )
        badges_hd = resolve_cached_playability_badges(self.data_dir, "rk-1080")
        self.assertEqual(
            badges_hd,
            {"is_4k": False, "is_hdr": False, "resolution": "1080p", "hdr": ""},
        )
        self.assertIsNone(resolve_cached_playability_badges(self.data_dir, "rk-missing"))

    def test_member_sanitization_preserves_new_title_fields(self) -> None:
        _seed_movie(self.db, rating_key="rk-501", title="Salt Fog", tmdb_id=50501)
        record_progress(self.db, "u-alice", "rk-501", offset_ms=1_200_000, duration_ms=6_000_000)
        self.db.add_watchlist_pin(
            pin_id="pin-501",
            user_id="u-alice",
            tmdb_id=50501,
            tvdb_id=None,
            media_type="movie",
            title="Salt Fog",
            plex_rating_key="rk-501",
        )
        dumped = {
            "in_library": True,
            "media_type": "movie",
            "title": "Salt Fog",
            "rating_key": "rk-501",
            "plex_rating_key": "rk-501",
            "tmdb_id": 50501,
            "file_size_bytes": 12_500_000_000,
        }
        attach_title_member_context(
            self.db,
            self.settings,
            dumped,
            user=self.alice,
            data_dir=self.data_dir,
        )
        sanitized = sanitize_library_payload(dumped, settings=self.settings, user=self.alice)
        # Privacy keys stripped for members
        self.assertNotIn("file_size_bytes", sanitized)
        self.assertEqual(sanitized["rating_key"], "rk-501")
        # Member-scoped fields preserved intact
        self.assertIn("curator", sanitized)
        self.assertEqual(sanitized["on_list"], True)
        self.assertEqual(sanitized["watchlist_pin_id"], "pin-501")
        self.assertIsNotNone(sanitized["resume"])
        self.assertEqual(sanitized["resume"]["plex_rating_key"], "rk-501")
        self.assertEqual(sanitized["resume"]["progress_pct"], 20)
        self.assertEqual(sanitized["resume"]["total_ms"], 6_000_000)

    def test_reason_returns_none_when_no_watch_history(self) -> None:
        _seed_movie(self.db, rating_key="rk-777", title="Quiet Harbor", tmdb_id=77701)
        dumped = {"in_library": True, "media_type": "movie", "rating_key": "rk-777", "tmdb_id": 77701}
        self.assertIsNone(resolve_member_reason(self.db, self.settings, dumped, user=self.alice))

    def test_curator_uses_member_default_persona_id(self) -> None:
        persona = self.db.create_persona_template(
            template_id="persona-midnight-guide",
            name="Midnight Guide",
            system_prompt_override="Be brief.",
            accent_color="#4A90D9",
        )
        alice_custom = SimpleNamespace(
            id="u-alice",
            role="member",
            display_name="Alice",
            default_persona_id=persona["id"],
        )
        curator = resolve_member_curator(self.db, alice_custom, settings=self.settings)
        self.assertEqual(curator["name"], "Midnight Guide")
        self.assertEqual(curator["initial"], "M")
        self.assertEqual(curator["accent"], "#4A90D9")

    def test_show_resume_ignores_sub_threshold_offset(self) -> None:
        self.db.upsert_library_items(
            [
                {
                    "rating_key": "rk-show-sub",
                    "media_type": "show",
                    "title": "Brief Glance",
                    "year": 2024,
                    "tmdb_id": 88801,
                    "summary": "Short preview check.",
                }
            ]
        )
        show_row = self.db.library_item_by_rating_key("rk-show-sub")
        assert show_row is not None
        show_id = int(show_row["id"])
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "rk-ep-sub1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot",
                    "duration_ms": 3_000_000,
                }
            ]
        )
        record_progress(
            self.db,
            "u-alice",
            "rk-ep-sub1",
            offset_ms=45_000,
            duration_ms=3_000_000,
        )
        dumped = {
            "in_library": True,
            "media_type": "show",
            "library_item_id": show_id,
            "rating_key": "rk-show-sub",
        }
        self.assertIsNone(resolve_member_resume(self.db, dumped, user=self.alice))


if __name__ == "__main__":
    unittest.main()
