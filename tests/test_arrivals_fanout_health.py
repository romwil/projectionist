"""Tests for Arrivals fan-out bell cards, Health arrivals block, and settings (offload 10)."""

from __future__ import annotations

import importlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexEpisode, PlexLibraryItem
from projectionist.library.arrival_pipeline import (
    ArrivalEvent,
    fanout_new_episode_notifications,
    process_arrivals,
)
from projectionist.library.db import Database
from projectionist.library.member_progress import mark_watched
from projectionist.web.health_summary import build_health_summary
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.watching import Watching


class _FakePlex:
    """Minimal Plex stub serving one show and its episodes."""

    def __init__(self, *, show_key: str, episode_key: str, aired_at: str, added_at: int) -> None:
        self.show_key = show_key
        self.episode_key = episode_key
        self.aired_at = aired_at
        self.added_at = added_at

    def thumb_url(self, path: str) -> str:
        return f"http://example.invalid{path}" if path else ""

    def get_metadata(self, rating_key: str) -> PlexLibraryItem:
        if rating_key != self.show_key:
            raise RuntimeError(f"Unknown key {rating_key}")
        return PlexLibraryItem(
            rating_key=self.show_key,
            media_type="show",
            title="Placeholder Show",
            year=2025,
            summary="Placeholder show summary.",
            genres=["Drama"],
            cast=[],
            directors=[],
            studio="Placeholder Studio",
            content_rating="TV-14",
            rating=8.1,
            audience_rating=8.2,
            duration_ms=2_700_000,
            added_at=self.added_at - 86400 * 30,
            view_count=0,
            last_viewed_at=None,
            thumb="/library/metadata/rk-show-1/thumb/1",
            art="",
            tmdb_id=910001,
            imdb_id=None,
            tvdb_id=810001,
            video_resolution="1080",
            audio_codec="aac",
            audio_channels=2,
            file_paths=[],
            file_size_bytes=0,
        )

    def get_episode_metadata(self, rating_key: str):
        if rating_key != self.episode_key:
            raise RuntimeError(f"Unknown episode key {rating_key}")
        return (
            PlexEpisode(
                rating_key=self.episode_key,
                season_number=1,
                episode_number=3,
                title="Placeholder Episode Three",
                summary="Placeholder episode synopsis.",
                duration_ms=2_700_000,
                aired_at=self.aired_at,
                added_at=self.added_at,
                view_count=0,
                last_viewed_at=None,
                file_size=0,
                thumb="",
            ),
            self.show_key,
        )


def _seed_show_and_base_episodes(db: Database, *, now: int) -> int:
    show_id = db.upsert_library_item(
        {
            "rating_key": "rk-show-1",
            "media_type": "show",
            "title": "Placeholder Show",
            "year": 2025,
            "tmdb_id": 910001,
            "tvdb_id": 810001,
            "added_at": now - 86400 * 60,
        }
    )
    db.upsert_library_episode(
        {
            "show_item_id": show_id,
            "rating_key": "rk-ep-1",
            "season_number": 1,
            "episode_number": 1,
            "title": "Placeholder Episode One",
            "aired_at": time.strftime("%Y-%m-%d", time.gmtime(now - 86400 * 28)),
            "added_at": now - 86400 * 28,
        }
    )
    db.upsert_library_episode(
        {
            "show_item_id": show_id,
            "rating_key": "rk-ep-2",
            "season_number": 1,
            "episode_number": 2,
            "title": "Placeholder Episode Two",
            "aired_at": time.strftime("%Y-%m-%d", time.gmtime(now - 86400 * 21)),
            "added_at": now - 86400 * 21,
        }
    )
    return show_id


def _create_member(db: Database, *, user_id: str, username: str) -> None:
    db.upsert_plex_user(
        user_id=user_id,
        display_name=username.title(),
        email=f"{username}@example.test",
        plex_user_id=f"plex-{user_id}",
        role="member",
    )
    with db.connect() as conn:
        conn.execute(
            "UPDATE users SET notify_channel_inbox = 1, notify_channel_email = 1, "
            "notify_channel_apprise = 1 WHERE id = ?",
            (user_id,),
        )


class ArrivalsFanoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "projectionist.db"
        self.db = Database(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_migration_allows_new_episode_notification_kind(self) -> None:
        _create_member(self.db, user_id="u-caughtup", username="member-a")
        self.assertFalse(
            self.db.has_notification_for_rating_key(
                user_id="u-caughtup", kind="new-episode", rating_key="rk-ep-3"
            )
        )
        created = self.db.create_notification(
            notification_id="notif-new-ep-1",
            user_id="u-caughtup",
            kind="new-episode",
            title="New episode of Placeholder Show",
            body="S1 E3 · Placeholder Episode Three",
            rating_key="rk-ep-3",
            media_type="episode",
            payload={"path": "/title/rk-show-1"},
        )
        self.assertEqual(created["kind"], "new-episode")
        self.assertTrue(
            self.db.has_notification_for_rating_key(
                user_id="u-caughtup", kind="new-episode", rating_key="rk-ep-3"
            )
        )

    def test_caught_up_gets_bell_card_behind_and_unwatched_get_none_and_bell_only(self) -> None:
        now = 1_765_000_000
        _seed_show_and_base_episodes(self.db, now=now)
        _create_member(self.db, user_id="u-caughtup", username="member-a")
        _create_member(self.db, user_id="u-behind", username="member-b")
        _create_member(self.db, user_id="u-unwatched", username="member-c")

        # member-a finished S1E1 and S1E2 10 days ago (caught up).
        mark_watched(
            self.db,
            "u-caughtup",
            "rk-ep-1",
            watched=True,
            now=float(now - 86400 * 15),
        )
        mark_watched(
            self.db,
            "u-caughtup",
            "rk-ep-2",
            watched=True,
            now=float(now - 86400 * 10),
        )
        # member-b only finished S1E1 5 days ago; their next unwatched is S1E2 which aired 21 days ago (behind).
        mark_watched(
            self.db,
            "u-behind",
            "rk-ep-1",
            watched=True,
            now=float(now - 86400 * 5),
        )

        # S1E3 aired 1 day ago and arrives now via Plex event stream.
        aired_iso = time.strftime("%Y-%m-%d", time.gmtime(now - 86400))
        fake_plex = _FakePlex(
            show_key="rk-show-1",
            episode_key="rk-ep-3",
            aired_at=aired_iso,
            added_at=now,
        )
        settings = Settings(
            plex_url="http://placeholder-plex:32400",
            plex_token="placeholder-token",
            arrivals_new_episode_cards=True,
        )

        with (
            patch("projectionist.notifications.service.send_mail") as mock_mail,
            patch("projectionist.notifications.service.send_apprise") as mock_apprise,
        ):
            event = ArrivalEvent(
                source="plex-events",
                platform="plex",
                kind="added",
                media_type="episode",
                ids={"rating_key": "rk-ep-3", "show_rating_key": "rk-show-1"},
                occurred_at=float(now),
            )
            result = process_arrivals(
                self.db, settings, [event], plex=fake_plex, now=float(now)
            )
            self.assertEqual(result["upserted"], 1)
            self.assertEqual(result["new_episode_notifications"], 1)
            mock_mail.assert_not_called()
            mock_apprise.assert_not_called()

        caught_up_notifs = self.db.list_notifications_for_user("u-caughtup", kinds=["new-episode"])
        self.assertEqual(len(caught_up_notifs), 1)
        card = caught_up_notifs[0]
        self.assertEqual(card["title"], "New episode of Placeholder Show")
        self.assertIn("S1 E3", card["body"])
        self.assertEqual(card["rating_key"], "rk-ep-3")
        self.assertEqual(card["payload"]["path"], "/title/rk-show-1")
        self.assertEqual(card["payload"]["source"], "plex-events")

        self.assertEqual(
            self.db.list_notifications_for_user("u-behind", kinds=["new-episode"]), []
        )
        self.assertEqual(
            self.db.list_notifications_for_user("u-unwatched", kinds=["new-episode"]), []
        )

        # Repeat event after dedupe window or direct re-fanout does not create a duplicate card.
        second = fanout_new_episode_notifications(
            self.db,
            settings,
            result["affected_show_ids"],
            source_label="plex-poll",
            now=float(now + 600),
        )
        self.assertEqual(second["delivered"], 0)
        self.assertEqual(second["deduped"], 1)
        self.assertEqual(
            len(self.db.list_notifications_for_user("u-caughtup", kinds=["new-episode"])), 1
        )

    def test_fanout_respects_arrivals_new_episode_cards_setting(self) -> None:
        now = 1_765_000_000
        show_id = _seed_show_and_base_episodes(self.db, now=now)
        _create_member(self.db, user_id="u-caughtup", username="member-a")
        mark_watched(
            self.db,
            "u-caughtup",
            "rk-ep-2",
            watched=True,
            now=float(now - 86400 * 10),
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": "rk-ep-3",
                "season_number": 1,
                "episode_number": 3,
                "title": "Placeholder Episode Three",
                "aired_at": time.strftime("%Y-%m-%d", time.gmtime(now - 86400)),
                "added_at": now,
            }
        )
        settings = Settings(arrivals_new_episode_cards=False)
        res = fanout_new_episode_notifications(
            self.db, settings, [show_id], source_label="plex-poll", now=float(now)
        )
        self.assertEqual(res["delivered"], 0)
        self.assertEqual(
            self.db.list_notifications_for_user("u-caughtup", kinds=["new-episode"]), []
        )


class ArrivalsHealthSummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "projectionist.db")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _insert_arrival(self, *, source: str, item_key: str, processed_at: float) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO arrival_events (platform, item_key, kind, source, occurred_at, processed_at)
                VALUES ('plex', ?, 'added', ?, ?, ?)
                """,
                (item_key, source, processed_at, processed_at),
            )

    def test_health_summary_reports_latest_source_and_per_source_counts(self) -> None:
        now = 1_765_000_000.0
        self._insert_arrival(source="plex-poll", item_key="rk-1", processed_at=now - 720)
        self._insert_arrival(source="plex-events", item_key="rk-2", processed_at=now - 120)
        self._insert_arrival(source="sonarr", item_key="rk-3", processed_at=now - 840)

        settings = Settings(
            plex_url="http://placeholder-plex:32400",
            plex_token="placeholder-token",
            sonarr_url="http://placeholder-sonarr:8989",
            sonarr_api_key="placeholder-key",
            arrivals_poll_minutes=15,
        )
        summary = build_health_summary(
            settings,
            self.data_dir,
            db=self.db,
            now=now,
            uptime_s=7200.0,
            watching=lambda _s: Watching(plex=0),
            log_reader=lambda **_kw: {"lines": []},
        )
        arr = summary["arrivals"]
        self.assertEqual(arr["last_source"], "plex-events")
        self.assertEqual(arr["last_seen_at"], now - 120)
        self.assertEqual(arr["status"], "healthy")
        self.assertFalse(arr["stale"])
        self.assertEqual(arr["poll_interval_minutes"], 15)
        self.assertEqual(arr["sources"]["plex-poll"]["count_24h"], 1)
        self.assertEqual(arr["sources"]["plex-events"]["count_24h"], 1)
        self.assertEqual(arr["sources"]["arr-imports"]["count_24h"], 1)
        self.assertTrue(arr["sources"]["arr-imports"]["configured"])

    def test_health_summary_warns_when_quiet_past_two_poll_intervals_while_up(self) -> None:
        now = 1_765_000_000.0
        # 15 min poll -> warn after 30 min (1800s). Last seen 45 min ago, server up 2 hours.
        self._insert_arrival(source="plex-poll", item_key="rk-1", processed_at=now - 2700)
        settings = Settings(
            plex_url="http://placeholder-plex:32400",
            plex_token="placeholder-token",
            arrivals_poll_minutes=15,
        )
        summary = build_health_summary(
            settings,
            self.data_dir,
            db=self.db,
            now=now,
            uptime_s=7200.0,
            watching=lambda _s: Watching(plex=0),
            log_reader=lambda **_kw: {"lines": []},
        )
        self.assertEqual(summary["arrivals"]["status"], "warn")
        self.assertTrue(summary["arrivals"]["stale"])

        # Just restarted (uptime 5 min < 30 min): not stale yet.
        fresh = build_health_summary(
            settings,
            self.data_dir,
            db=self.db,
            now=now,
            uptime_s=300.0,
            watching=lambda _s: Watching(plex=0),
            log_reader=lambda **_kw: {"lines": []},
        )
        self.assertEqual(fresh["arrivals"]["status"], "healthy")
        self.assertFalse(fresh["arrivals"]["stale"])

    def test_health_summary_idle_when_plex_unconfigured(self) -> None:
        now = 1_765_000_000.0
        summary = build_health_summary(
            Settings(),
            self.data_dir,
            db=self.db,
            now=now,
            uptime_s=7200.0,
            watching=lambda _s: Watching(plex=None),
            log_reader=lambda **_kw: {"lines": []},
        )
        self.assertEqual(summary["arrivals"]["status"], "idle")
        self.assertFalse(summary["arrivals"]["stale"])


class ArrivalsSettingsPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-arrivals-settings-secret"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def test_put_settings_persists_and_preserves_arrivals_fields(self) -> None:
        r1 = self.client.put(
            "/api/settings",
            json={
                "arrivals_poll_minutes": 30,
                "arrivals_poll_enabled": False,
                "arrivals_event_stream": False,
                "arrivals_arr_poll_enabled": False,
                "arrivals_new_episode_cards": False,
            },
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        body1 = r1.json()
        self.assertEqual(body1["arrivals_poll_minutes"], 30)
        self.assertFalse(body1["arrivals_poll_enabled"])
        self.assertFalse(body1["arrivals_event_stream"])
        self.assertFalse(body1["arrivals_arr_poll_enabled"])
        self.assertFalse(body1["arrivals_new_episode_cards"])

        # Partial PUT omitting arrival fields must preserve saved values.
        r2 = self.client.put("/api/settings", json={"tv_page_size": 250})
        self.assertEqual(r2.status_code, 200, r2.text)
        body2 = r2.json()
        self.assertEqual(body2["arrivals_poll_minutes"], 30)
        self.assertFalse(body2["arrivals_poll_enabled"])
        self.assertFalse(body2["arrivals_event_stream"])
        self.assertFalse(body2["arrivals_arr_poll_enabled"])
        self.assertFalse(body2["arrivals_new_episode_cards"])


if __name__ == "__main__":
    unittest.main()
