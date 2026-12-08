"""Tests for member-scoped New episode feed (spec Part A)."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.library.db import Database
from projectionist.library.feeds import (
    feed_new_episodes_for_member,
    feed_recently_added_episodes,
)
from projectionist.library.member_progress import mark_watched, record_progress

NOW = int(datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc).timestamp())
DAY = 86400


def _iso_day(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


class FeedNewEpisodesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "test.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _add_show(self, rating_key: str, title: str, *, added_at: int = NOW - 365 * DAY) -> int:
        return self.db.upsert_library_item(
            {
                "rating_key": rating_key,
                "media_type": "show",
                "title": title,
                "year": 2024,
                "added_at": added_at,
            }
        )

    def test_back_catalogue_episode_downloaded_today_produces_no_card(self) -> None:
        """Old episode of a decades-old show downloaded today, finished years ago -> No."""
        show_id = self._add_show("show-vintage", "Vintage Serial", added_at=NOW - 1000 * DAY)
        finished_ts = int(datetime(2020, 5, 1, 20, 0, tzinfo=timezone.utc).timestamp())
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-vintage-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot Hour",
                    "aired_at": "1994-09-10",
                    "added_at": NOW - 1000 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-vintage-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Lost Reel",
                    "aired_at": "1994-09-17",
                    "added_at": NOW - 600,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-vintage-1", watched=True, now=finished_ts)

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["feed"], "new-episodes")
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 0)
        self.assertIsNone(payload["note"])

    def test_weekly_show_newly_aired_episode_produces_card(self) -> None:
        """Weekly show: finished last week; new episode aired yesterday and arrived today -> Yes."""
        show_id = self._add_show("show-weekly", "Weekly Drama")
        last_week = NOW - 7 * DAY
        yesterday = NOW - DAY
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-weekly-3",
                    "season_number": 1,
                    "episode_number": 3,
                    "title": "Chapter Three",
                    "aired_at": _iso_day(last_week - DAY),
                    "added_at": last_week - DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-weekly-4",
                    "season_number": 1,
                    "episode_number": 4,
                    "title": "Chapter Four",
                    "aired_at": _iso_day(yesterday),
                    "added_at": NOW - 1800,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-weekly-3", watched=True, now=last_week)

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["total"], 1)
        item = payload["items"][0]
        self.assertEqual(item["rating_key"], "show-weekly")
        self.assertEqual(item["card_kind"], "new_episode")
        self.assertEqual(item["play_rating_key"], "ep-weekly-4")
        self.assertEqual(item["continue_season"], 1)
        self.assertEqual(item["continue_episode"], 4)
        self.assertEqual(item["continue_episode_title"], "Chapter Four")
        self.assertEqual(item["episode_label"], "S1E4 · Chapter Four")
        self.assertEqual(item["added_at"], NOW - 1800)

    def test_new_season_premiere_after_season_finale_produces_card(self) -> None:
        """Finished S1 finale; S2E1 aired last week and arrived -> Yes (S2E1)."""
        show_id = self._add_show("show-seasons", "Seasonal Anthology")
        s1_finished = NOW - 180 * DAY
        s2_aired = NOW - 7 * DAY
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-s1e10",
                    "season_number": 1,
                    "episode_number": 10,
                    "title": "Season Finale",
                    "aired_at": _iso_day(s1_finished - 2 * DAY),
                    "added_at": s1_finished - 2 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-s2e1",
                    "season_number": 2,
                    "episode_number": 1,
                    "title": "Return",
                    "aired_at": _iso_day(s2_aired),
                    "added_at": NOW - 3600,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-s1e10", watched=True, now=s1_finished)

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["total"], 1)
        item = payload["items"][0]
        self.assertEqual(item["card_kind"], "new_episode")
        self.assertEqual(item["play_rating_key"], "ep-s2e1")
        self.assertEqual(item["continue_season"], 2)
        self.assertEqual(item["continue_episode"], 1)
        self.assertEqual(item["episode_label"], "S2E1 · Return")

    def test_member_behind_in_season_gets_no_card(self) -> None:
        """Halfway through season 1 (behind); a new episode arrives -> No."""
        show_id = self._add_show("show-behind", "Long Serial")
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-b-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "One",
                    "aired_at": _iso_day(NOW - 60 * DAY),
                    "added_at": NOW - 60 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-b-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Two",
                    "aired_at": _iso_day(NOW - 53 * DAY),
                    "added_at": NOW - 53 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-b-3",
                    "season_number": 1,
                    "episode_number": 3,
                    "title": "Three",
                    "aired_at": _iso_day(NOW - 46 * DAY),
                    "added_at": NOW - 46 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-b-4",
                    "season_number": 1,
                    "episode_number": 4,
                    "title": "Four",
                    "aired_at": _iso_day(NOW - DAY),
                    "added_at": NOW - 1200,
                },
            ]
        )
        # Member finished only ep 1 yesterday; ep 2 aired weeks earlier.
        mark_watched(self.db, "member-a", "ep-b-1", watched=True, now=NOW - DAY)

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 0)

    def test_never_watched_show_ignores_shared_view_count(self) -> None:
        """Member never watched S (even with library_episodes.view_count > 0) -> No."""
        show_id = self._add_show("show-unwatched", "Unwatched Show")
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-u-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Opening",
                    "view_count": 3,
                    "last_viewed_at": NOW - 7 * DAY,
                    "aired_at": _iso_day(NOW - 8 * DAY),
                    "added_at": NOW - 8 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-u-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Follow-Up",
                    "view_count": 0,
                    "aired_at": _iso_day(NOW - DAY),
                    "added_at": NOW - 600,
                },
            ]
        )

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 0)

    def test_open_progress_on_new_episode_suppresses_new_card(self) -> None:
        """New episode arrived, but member has 10 minutes of progress on it -> No New card."""
        show_id = self._add_show("show-partial", "Partial Show")
        last_week = NOW - 7 * DAY
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-p-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "First",
                    "aired_at": _iso_day(last_week - DAY),
                    "added_at": last_week - DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-p-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Second",
                    "aired_at": _iso_day(NOW - DAY),
                    "added_at": NOW - 3600,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-p-1", watched=True, now=last_week)
        record_progress(
            self.db,
            "member-a",
            "ep-p-2",
            offset_ms=10 * 60 * 1000,
            duration_ms=45 * 60 * 1000,
            now=NOW - 300,
        )

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["total"], 0)

    def test_missing_air_date_skips_card_and_counts_in_note(self) -> None:
        """New episode has no aired_at -> No card, counted in note."""
        show_one = self._add_show("show-undated-1", "Undated Show One")
        show_two = self._add_show("show-undated-2", "Undated Show Two")
        last_week = NOW - 7 * DAY
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_one,
                    "rating_key": "ep-nd1-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "One",
                    "aired_at": _iso_day(last_week - DAY),
                    "added_at": last_week - DAY,
                },
                {
                    "show_item_id": show_one,
                    "rating_key": "ep-nd1-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Two",
                    "aired_at": "",
                    "added_at": NOW - 1200,
                },
                {
                    "show_item_id": show_two,
                    "rating_key": "ep-nd2-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Start",
                    "aired_at": _iso_day(last_week - DAY),
                    "added_at": last_week - DAY,
                },
                {
                    "show_item_id": show_two,
                    "rating_key": "ep-nd2-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Next",
                    "aired_at": None,
                    "added_at": NOW - 600,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-nd1-1", watched=True, now=last_week)
        single = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(single["items"], [])
        self.assertEqual(single["note"], "1 episode skipped: no air date")

        mark_watched(self.db, "member-a", "ep-nd2-1", watched=True, now=last_week)
        multiple = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(multiple["items"], [])
        self.assertEqual(multiple["note"], "2 episodes skipped: no air date")

    def test_two_members_different_states(self) -> None:
        """Two members: A caught up, B behind -> A gets the card; B doesn't."""
        show_id = self._add_show("show-shared", "Shared Show")
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-sh-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "First",
                    "aired_at": _iso_day(NOW - 30 * DAY),
                    "added_at": NOW - 30 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-sh-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Second",
                    "aired_at": _iso_day(NOW - 23 * DAY),
                    "added_at": NOW - 23 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-sh-3",
                    "season_number": 1,
                    "episode_number": 3,
                    "title": "Third",
                    "aired_at": _iso_day(NOW - 16 * DAY),
                    "added_at": NOW - 16 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-sh-4",
                    "season_number": 1,
                    "episode_number": 4,
                    "title": "Fourth",
                    "aired_at": _iso_day(NOW - DAY),
                    "added_at": NOW - 900,
                },
            ]
        )
        # Member A caught up through ep 3 last week.
        mark_watched(self.db, "member-a", "ep-sh-3", watched=True, now=NOW - 7 * DAY)
        # Member B only finished ep 1 yesterday (behind on ep 2 and ep 3).
        mark_watched(self.db, "member-b", "ep-sh-1", watched=True, now=NOW - DAY)

        feed_a = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        feed_b = feed_new_episodes_for_member(self.db, user_id="member-b", now=NOW)

        self.assertEqual(feed_a["total"], 1)
        self.assertEqual(feed_a["items"][0]["play_rating_key"], "ep-sh-4")
        self.assertEqual(feed_b["total"], 0)
        self.assertEqual(feed_b["items"], [])

    def test_card_disappears_after_30_days_or_when_finished(self) -> None:
        """Card disappears when member finishes E or 30 days pass."""
        show_id = self._add_show("show-window", "Window Show")
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-w-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "First",
                    "aired_at": _iso_day(NOW - 45 * DAY),
                    "added_at": NOW - 45 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-w-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Second",
                    "aired_at": _iso_day(NOW - 35 * DAY),
                    "added_at": NOW - 31 * DAY,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-w-1", watched=True, now=NOW - 40 * DAY)

        # Older than 30 days -> gone
        expired = feed_new_episodes_for_member(self.db, user_id="member-a", days=30, now=NOW)
        self.assertEqual(expired["items"], [])

        # Within wider window -> present until finished
        active = feed_new_episodes_for_member(self.db, user_id="member-a", days=40, now=NOW)
        self.assertEqual(active["total"], 1)

        mark_watched(self.db, "member-a", "ep-w-2", watched=True, now=NOW - 60)
        finished = feed_new_episodes_for_member(self.db, user_id="member-a", days=40, now=NOW)
        self.assertEqual(finished["items"], [])

    def test_timezone_one_day_slack_allows_same_day_air_date(self) -> None:
        """Allow one day of slack when episode aired on the same calendar day."""
        show_id = self._add_show("show-tz", "Timezone Drama")
        watched_evening = int(datetime(2026, 12, 5, 22, 0, tzinfo=timezone.utc).timestamp())
        same_day_str = (
            datetime.fromtimestamp(watched_evening, tz=timezone.utc)
        ).strftime("%Y-%m-%d")
        two_days_prior_str = (
            datetime.fromtimestamp(watched_evening, tz=timezone.utc) - timedelta(days=2)
        ).strftime("%Y-%m-%d")

        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-tz-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Part One",
                    "aired_at": two_days_prior_str,
                    "added_at": watched_evening - 2 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-tz-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Part Two",
                    "aired_at": same_day_str,
                    "added_at": NOW - 600,
                },
            ]
        )
        mark_watched(self.db, "member-a", "ep-tz-1", watched=True, now=watched_evening)

        payload = feed_new_episodes_for_member(self.db, user_id="member-a", now=NOW)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["play_rating_key"], "ep-tz-2")

    def test_missing_user_id_returns_empty_and_recently_added_unchanged(self) -> None:
        show_id = self._add_show("show-recent", "Fresh Arrival Show")
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-r-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot",
                    "aired_at": _iso_day(NOW - DAY),
                    "added_at": NOW - 600,
                }
            ]
        )
        empty = feed_new_episodes_for_member(self.db, user_id=None, now=NOW)
        self.assertEqual(empty["items"], [])
        self.assertEqual(empty["total"], 0)

        recent = feed_recently_added_episodes(self.db, limit=12, days=30)
        self.assertEqual(recent["feed"], "recently-added-episodes")
        self.assertEqual(recent["total"], 1)
        self.assertEqual(recent["items"][0]["card_kind"], "recently_added_episode")


class NewEpisodesRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        self._tmpdir.cleanup()

    def test_route_returns_member_scoped_new_episodes(self) -> None:
        now = int(datetime.now(tz=timezone.utc).timestamp())
        show_id = self.db.upsert_library_item(
            {
                "rating_key": "show-route-1",
                "media_type": "show",
                "title": "Route Drama",
                "year": 2025,
                "added_at": now - 90 * DAY,
            }
        )
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-route-1",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Pilot",
                    "aired_at": _iso_day(now - 10 * DAY),
                    "added_at": now - 10 * DAY,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-route-2",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Second Hour",
                    "aired_at": _iso_day(now - DAY),
                    "added_at": now - 600,
                },
            ]
        )

        # Before current user watches ep 1, route returns empty.
        before = self.client.get("/api/library/feeds/new-episodes")
        self.assertEqual(before.status_code, 200)
        self.assertEqual(before.json()["feed"], "new-episodes")
        self.assertEqual(before.json()["items"], [])

        # Progress for a different user does not leak to the current user.
        mark_watched(self.db, "other-member", "ep-route-1", watched=True, now=now - 7 * DAY)
        isolated = self.client.get("/api/library/feeds/new-episodes")
        self.assertEqual(isolated.status_code, 200)
        self.assertEqual(isolated.json()["items"], [])

        # Current single-owner user finishes ep 1 -> gets ep 2.
        me = self.client.get("/api/auth/me").json()
        current_user_id = str((me.get("user") or {}).get("id") or "")
        self.assertTrue(current_user_id)
        mark_watched(self.db, current_user_id, "ep-route-1", watched=True, now=now - 7 * DAY)

        after = self.client.get("/api/library/feeds/new-episodes", params={"limit": 10, "days": 30})
        self.assertEqual(after.status_code, 200)
        body = after.json()
        self.assertEqual(body["feed"], "new-episodes")
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["items"][0]["card_kind"], "new_episode")
        self.assertEqual(body["items"][0]["play_rating_key"], "ep-route-2")
        self.assertEqual(body["items"][0]["continue_season"], 1)
        self.assertEqual(body["items"][0]["continue_episode"], 2)


if __name__ == "__main__":
    unittest.main()
