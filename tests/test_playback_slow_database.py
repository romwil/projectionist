"""A player starts, reports and stops while something else holds the database."""

from __future__ import annotations

import sqlite3
import threading
import time
from unittest.mock import patch

from projectionist.library.db import _later_writer
from projectionist.library.member_progress import mark_watched, record_progress, resume_offset_ms
from projectionist.playback.store import SessionStore
from projectionist.privacy import registry
from tests.test_playback_routes import _Base

# One wait for the held database takes 30 s, so anything well under that did not wait.
# The steps take about 2 s together; the rest is room for a busy test machine.
SOON_S = 15.0


class SlowDatabaseTests(_Base):
    native_play = True

    def setUp(self) -> None:
        super().setUp()
        self.service = self.install_service()
        # What the first request of a server's life writes is not what is measured here.
        first = self.open_native().json()["session_id"]
        self.client.post(f"/api/playback/sessions/{first}/stop", json={})
        self.assertTrue(self.db.later.flush(10))
        self.other = sqlite3.connect(self.db.path, isolation_level=None, check_same_thread=False)
        self.addCleanup(self.other.close)

    def hold(self) -> None:
        self.other.execute("BEGIN IMMEDIATE")

    def release(self) -> None:
        self.other.execute("ROLLBACK")
        self.assertTrue(self.db.later.flush(20))

    def saved(self, session_id: str):
        return self.other.execute(
            "SELECT state, position_ms FROM playback_sessions WHERE id = ?", (session_id,)
        ).fetchone()

    def test_a_film_starts_plays_and_stops_while_the_database_is_held(self) -> None:
        self.hold()
        began = time.monotonic()
        opened = self.open_native()
        self.assertEqual(opened.status_code, 200, opened.text)
        session_id = opened.json()["session_id"]
        self.made[-1].produce(4.0, 2)
        read = self.client.get(f"/api/playback/sessions/{session_id}")
        self.assertEqual(read.json()["state"], "ready", read.text)
        told = self.client.post(
            f"/api/playback/sessions/{session_id}/progress",
            json={"time_ms": 120_000, "duration_ms": 600_000, "state": "playing"},
        )
        self.assertEqual(told.status_code, 200, told.text)
        stopped = self.client.post(f"/api/playback/sessions/{session_id}/stop", json={"time_ms": 130_000})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertLess(time.monotonic() - began, SOON_S)
        self.assertIsNone(self.saved(session_id))

        self.release()
        self.assertEqual(self.saved(session_id), ("stopped", 130_000))
        user_id = self.service.store.load(session_id).user_id
        self.assertEqual(resume_offset_ms(self.db, user_id, "100001"), 130_000)
        kinds = [r[0] for r in self.other.execute("SELECT kind FROM play_events WHERE session_id = ?", (session_id,))]
        self.assertEqual(kinds, ["open", "first_segment", "stop"])

    def test_the_next_start_uses_a_place_that_is_not_saved_yet(self) -> None:
        self.hold()
        first = self.open_native().json()["session_id"]
        self.client.post(f"/api/playback/sessions/{first}/stop", json={"time_ms": 240_000})
        again = self.open_native().json()["session_id"]
        self.assertEqual(self.service.store.load(again).position_ms, 240_000)
        self.release()

    def test_every_store_of_a_database_sees_a_session_that_is_not_saved_yet(self) -> None:
        self.hold()
        session_id = self.open_native().json()["session_id"]
        self.assertIn(session_id, [s.id for s in SessionStore(self.db).active()])
        self.release()
        self.assertIn(session_id, [s.id for s in SessionStore(self.db).active()])

    def test_erasing_a_member_takes_what_is_still_waiting(self) -> None:
        self.hold()
        session_id = self.open_native().json()["session_id"]
        self.client.post(f"/api/playback/sessions/{session_id}/stop", json={"time_ms": 240_000})
        user_id = self.service.store.load(session_id).user_id
        threading.Timer(0.5, lambda: self.other.execute("ROLLBACK")).start()
        self.db._erase_account_rows(user_id)
        self.assertTrue(self.db.later.flush(10))
        self.assertIsNone(self.saved(session_id))
        self.assertEqual(resume_offset_ms(self.db, user_id, "100001"), 0)

    def completed(self, user_id: str) -> int:
        return self.other.execute(
            "SELECT completed FROM user_title_progress WHERE user_id = ? AND rating_key = '100001'", (user_id,)
        ).fetchone()[0]

    def test_a_late_save_does_not_undo_a_newer_mark_or_place(self) -> None:
        for newer, place, done in (
            (lambda user: mark_watched(self.db, user, "100001", watched=True), 0, 1),
            (lambda user: record_progress(self.db, user, "100001", 300_000, 600_000), 300_000, 0),
        ):
            with self.subTest(place=place):
                session_id = self.open_native().json()["session_id"]
                user_id = self.service.store.load(session_id).user_id
                with self.db.later.held(5):
                    self.client.post(f"/api/playback/sessions/{session_id}/stop", json={"time_ms": 90_000})
                    newer(user_id)
                    # Before the late save has had its turn, too.
                    self.assertIsNone(self.service._waiting_position(self.db, user_id, "100001"))
                self.assertTrue(self.db.later.flush(10))
                self.assertEqual(resume_offset_ms(self.db, user_id, "100001"), place)
                self.assertEqual(self.completed(user_id), done)

    def test_reports_saved_late_keep_their_order(self) -> None:
        session_id = self.open_native().json()["session_id"]
        user_id = self.service.store.load(session_id).user_id
        for place in (60_000, 90_000):
            self.client.post(
                f"/api/playback/sessions/{session_id}/progress",
                json={"time_ms": place, "duration_ms": 600_000, "state": "playing"},
            )
        self.assertTrue(self.db.later.flush(10))
        self.assertEqual(resume_offset_ms(self.db, user_id, "100001"), 90_000)

    def erase_during_a_stop(self, groups):
        """Erase, with a stop coming in while the rows go. Returns the session's row."""
        session_id = self.open_native().json()["session_id"]
        user_id = self.service.store.load(session_id).user_id
        self.assertTrue(self.db.later.flush(10))
        real = registry.erase_user

        def erase(conn, *args, **kwargs):
            counts = real(conn, *args, **kwargs)
            reply = self.client.post(f"/api/playback/sessions/{session_id}/stop", json={"time_ms": 90_000})
            self.assertEqual(reply.status_code, 200)
            return counts

        with patch.object(registry, "erase_user", erase):
            self.db._erase_account_rows(user_id, groups=groups)
        self.assertTrue(self.db.later.flush(10))
        self.assertIsNone(self.service._waiting_position(self.db, user_id, "100001"))
        self.assertEqual(resume_offset_ms(self.db, user_id, "100001"), 0)
        return self.saved(session_id)

    def test_a_report_during_an_erase_of_everything_goes_with_it(self) -> None:
        self.assertIsNone(self.erase_during_a_stop(registry.ERASE_ALL))

    def test_clearing_only_memory_keeps_the_play_in_progress(self) -> None:
        self.assertEqual(self.erase_during_a_stop(registry.ERASE_MEMORY), ("stopped", 90_000))

    def test_a_save_that_was_given_up_leaves_nothing_in_memory(self) -> None:
        session_id = self.open_native().json()["session_id"]
        user_id = self.service.store.load(session_id).user_id
        self.assertTrue(self.db.later.flush(10))
        busy = sqlite3.OperationalError("database is locked")
        with (
            patch.object(_later_writer, "MAX_TRIES", 2),
            patch.object(_later_writer, "RETRY_S", 0.01),
            patch("projectionist.library.playback.update_local_view_offset", side_effect=busy) as tried,
        ):
            self.client.post(f"/api/playback/sessions/{session_id}/stop", json={"time_ms": 90_000})
            self.assertTrue(self.db.later.flush(10))
        self.assertEqual(tried.call_count, 2)
        self.assertIsNone(self.service._waiting_position(self.db, user_id, "100001"))

    def test_closing_the_database_saves_what_is_waiting(self) -> None:
        session_id = self.open_native().json()["session_id"]
        self.client.post(f"/api/playback/sessions/{session_id}/stop", json={"time_ms": 90_000})
        self.db.close()
        self.assertEqual(self.saved(session_id), ("stopped", 90_000))
