"""Who hears about Year in Review, on which channel, and how often."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.mail import MailSendError
from projectionist.notifications.newsletters import deliver_weekly_newsletters
from projectionist.scheduler.tasks.year_in_review import run_drop, run_tease
from projectionist.watch_tracker.correlate import rebuild_watch_derivations
from projectionist.watch_tracker.models import WatchEventInput
from projectionist.watch_tracker.rollups import year_bounds_ms
from projectionist.watch_tracker.store import ingest_watch_events
from projectionist.year_in_review.delivery import deliver_year_in_review

YEAR = 2026
DEC_20 = datetime(2026, 12, 20, 9, tzinfo=timezone.utc).timestamp()
DEC_21 = DEC_20 + 86400
JAN_1 = datetime(2027, 1, 1, 9, tzinfo=timezone.utc).timestamp()
JAN_2 = JAN_1 + 86400
SERVICE = "projectionist.notifications.service"


class YearInReviewDeliveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "yir.db")
        self.settings = Settings()
        self._member("adult", "111")
        self.sent: list[str] = []
        self.mail_down = False

        def send(_settings, *, to_email, rendered):
            if self.mail_down:
                raise MailSendError("mail is down")
            self.sent.append(to_email)

        for target, value in (
            (f"{SERVICE}.mail_configured", lambda _s: True),
            (f"{SERVICE}.send_mail", send),
            ("projectionist.watch_tracker.year_backfill.backfill_member_year_history", lambda *a, **k: None),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _member(self, user_id: str, plex_id: str, *, youth: bool = False) -> None:
        self.db.upsert_plex_user(
            user_id=user_id,
            display_name=user_id.title(),
            email=f"{user_id}@example.com",
            plex_user_id=plex_id,
            role="member",
        )
        if youth:
            with self.db.connect() as conn:
                conn.execute("UPDATE users SET is_youth = 1 WHERE id = ?", (user_id,))
        start_ms, _ = year_bounds_ms(YEAR)
        ingest_watch_events(
            self.db,
            [
                WatchEventInput(
                    source="plex_history",
                    source_event_id=f"{user_id}-{i}",
                    source_event_kind="history_played",
                    server_machine_id="srv",
                    source_user_key=plex_id,
                    rating_key=f"movie-{i}",
                    media_type="movie",
                    occurred_at_ms=start_ms + i * 86_400_000,
                    terminal=True,
                )
                for i in range(4)
            ],
        )
        rebuild_watch_derivations(self.db, user_id=user_id)

    def _run(self, hint: str, now: float, **kwargs) -> dict:
        return deliver_year_in_review(
            self.db, self.settings, year=YEAR, status_hint=hint, now=now, **kwargs
        )

    def _notes(self, user_id: str) -> list:
        return self.db.list_notifications_for_user(user_id, kinds=["year-in-review"])

    def test_adult_gets_the_inbox_note_without_opting_in_and_no_email(self) -> None:
        self.db.update_user_profile("adult", notify_channel_email=True)
        result = self._run("ready", JAN_1)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(len(self._notes("adult")), 1)
        self.assertEqual(self.sent, [])

    def test_opting_in_is_enough_to_get_the_email(self) -> None:
        self.db.update_user_profile("adult", year_in_review_opt_in=True)
        result = self._run("ready", JAN_1)
        self.assertEqual((result["delivered"], result["emailed"]), (1, 1))
        self.assertEqual(self.sent, ["adult@example.com"])

    def test_daily_runs_send_the_teaser_once_and_the_full_reel_once(self) -> None:
        self.db.update_user_profile("adult", year_in_review_opt_in=True)
        self._run("tease", DEC_20)
        again = self._run("tease", DEC_21)
        self.assertEqual((again["generated"], again["skipped_already"]), (0, 1))
        self._run("ready", JAN_1)
        self._run("ready", JAN_2)
        self.assertEqual(
            sorted(n["title"] for n in self._notes("adult")),
            [f"Your {YEAR} Year in Review is ready", f"Your {YEAR} reel is almost ready"],
        )
        self.assertEqual(len(self.sent), 2)

    def test_email_only_member_is_not_emailed_every_day(self) -> None:
        self.db.update_user_profile(
            "adult", year_in_review_opt_in=True, notify_channel_inbox=False, notify_channel_email=True
        )
        self._run("tease", DEC_20)
        self._run("tease", DEC_21)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self._notes("adult"), [])

    def test_failed_email_is_tried_again_when_nothing_else_arrived(self) -> None:
        self.db.update_user_profile("adult", year_in_review_opt_in=True, notify_channel_inbox=False)
        self.mail_down = True
        self._run("ready", JAN_1)
        self.mail_down = False
        self._run("ready", JAN_2)
        self.assertEqual(self.sent, ["adult@example.com"])

    def test_inbox_off_and_not_opted_in_does_no_work(self) -> None:
        self.db.update_user_profile("adult", notify_channel_inbox=False)
        result = self._run("ready", JAN_1)
        self.assertEqual((result["generated"], result["skipped_opt_out"]), (0, 1))

    def test_youth_member_still_has_to_opt_in(self) -> None:
        self._member("kid", "222", youth=True)
        self._run("ready", JAN_1, user_ids=["kid"])
        self.assertEqual(self._notes("kid"), [])
        self.db.update_user_profile("kid", year_in_review_opt_in=True)
        self._run("ready", JAN_1, user_ids=["kid"])
        self.assertEqual(len(self._notes("kid")), 1)

    def test_owner_test_send_always_sends(self) -> None:
        self._run("ready", JAN_1)
        self._run("ready", JAN_1, user_ids=["adult"], force=True)
        self.assertEqual(len(self._notes("adult")), 2)

    def test_scheduled_run_keeps_the_curator_voice(self) -> None:
        """The scheduler runs tasks inside an event loop; the voice used to be skipped there."""

        async def written(_db, _settings, reel, **_kwargs):
            return {"chapters": [{"id": c["id"], "title": c["title"], "body": "In the curator's words."} for c in reel["chapters"]]}

        with (
            patch("projectionist.year_in_review.voice.validate_llm_settings", return_value=None),
            patch("projectionist.year_in_review.voice._generate_voice_async", written),
            patch("projectionist.scheduler.tasks.year_in_review.in_drop_window", return_value=True),
            patch("projectionist.scheduler.tasks.year_in_review.prior_calendar_year", return_value=YEAR),
        ):
            result = asyncio.run(run_drop(self.db, self.settings, lambda: False))
        self.assertEqual(result["delivered"], 1)
        with self.db.connect() as conn:
            reel = json.loads(conn.execute("SELECT reel_json FROM year_in_review_snapshots").fetchone()[0])
        self.assertEqual(reel["voice"]["source"], "curator_llm")

    def test_a_stopped_run_carries_on_with_whoever_has_not_heard(self) -> None:
        self._member("second", "222")
        both = ["adult", "second"]
        asked: list[int] = []

        def stop_after_one() -> bool:
            asked.append(1)
            return len(asked) > 1

        first = self._run("ready", JAN_1, user_ids=both, should_stop=stop_after_one)
        self.assertEqual((first["delivered"], first["interrupted"]), (1, True))
        rest = self._run("ready", JAN_2, user_ids=both)
        self.assertEqual((rest["delivered"], rest["skipped_already"], rest["interrupted"]), (1, 1, False))
        self.assertEqual([len(self._notes(u)) for u in ("adult", "second")], [1, 1])

    def test_weekly_letter_run_reports_in_before_each_member_and_never_stops_early(self) -> None:
        self._member("second", "222")
        beats: list[int] = []

        def says_stop() -> bool:
            beats.append(1)
            return True

        result = deliver_weekly_newsletters(
            self.db, self.settings, user_ids=["adult", "second"], heartbeat=says_stop
        )
        self.assertEqual((len(beats), result["targeted"]), (2, 2))

    def test_teaser_task_finishes(self) -> None:
        with (
            patch("projectionist.scheduler.tasks.year_in_review.in_tease_window", return_value=True),
            patch("projectionist.scheduler.tasks.year_in_review.current_calendar_year", return_value=YEAR),
        ):
            result = asyncio.run(run_tease(self.db, self.settings, lambda: False))
        self.assertEqual((result["status"], result["delivered"]), ("completed", 1))


if __name__ == "__main__":
    unittest.main()
