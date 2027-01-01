"""Native Play phase 1: the playback session, its SQLite store and the runtime lifecycle."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from projectionist.web.session_tokens import clear_session_secret_cache

from projectionist.library.db import Database
from projectionist.library.db.migrations import CURRENT_SCHEMA_VERSION
from projectionist.library.playback import PlexCannotPlayError
from projectionist.playback.session import EndOfChain, playlist_duration_ms
from projectionist.playback.store import SessionNotFound, SessionStore
from tests.playback_helpers import CHAIN, Harness, make

class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        os.environ["DATA_DIR"] = str(self.root)
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-playback-session-secret-value"
        clear_session_secret_cache()
        self.db = Database(self.root / "play.db")
        self.store = SessionStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        clear_session_secret_cache()
        self._tmp.cleanup()

    def test_migration_number_is_current(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 97)

    def test_session_round_trips_through_sqlite(self) -> None:
        session = make(position_ms=12_345)
        session.swaps.append({"from": "copy:remux", "to": "plex:transcode", "at_ms": 1, "reason": "x"})
        session.audio_id = "a2"
        session.subtitle_id = "en"
        self.store.save(session)
        loaded = self.store.load(session.id)
        self.assertEqual(loaded.position_ms, 12_345)
        self.assertEqual(loaded.chain, CHAIN)
        self.assertEqual(loaded.media_token, session.media_token)
        self.store._later.flush(5.0)
        with self.db.connect() as conn:
            saved = json.loads(
                conn.execute(
                    "SELECT data_json FROM playback_sessions WHERE id = ?", (session.id,)
                ).fetchone()["data_json"]
            )
        self.assertIn("media_nonce", saved)
        self.assertNotIn("media_token", saved)
        self.assertEqual(loaded.swaps, session.swaps)
        self.assertEqual((loaded.audio_id, loaded.subtitle_id), ("a2", "en"))
        self.assertEqual(loaded.profile, {"id": "chrome"})
        self.assertEqual(loaded.info["title"], "Placeholder Film")

    def test_load_unknown_session_raises(self) -> None:
        with self.assertRaises(SessionNotFound):
            self.store.load("missing")

    def test_close_idle_closes_only_sessions_idle_over_2_minutes(self) -> None:
        fresh = make(now=1_000.0)
        fresh.last_seen_at = 1_000.0 - 119
        stale = make(now=1_000.0)
        stale.last_seen_at = 1_000.0 - 121
        self.store.save(fresh)
        self.store.save(stale)
        self.assertEqual(self.store.close_idle(now=1_000.0), [stale.id])
        self.assertEqual(self.store.load(stale.id).state, "stopped")
        self.assertEqual(self.store.load(fresh.id).state, "starting")
        self.assertEqual([s.id for s in self.store.active()], [fresh.id])

    def test_a_paused_session_keeps_its_place_for_a_day(self) -> None:
        paused = make(now=1_000.0)
        paused.state = "paused"
        self.store.save(paused)
        self.assertEqual(self.store.close_idle(now=1_000.0 + 23 * 3600), [])
        self.assertEqual(self.store.recover_after_restart(now=1_000.0 + 23 * 3600), ([], [paused.id]))
        self.assertEqual(self.store.close_idle(now=1_000.0 + 25 * 3600), [paused.id])

    def test_restart_marks_recent_sessions_for_respawn(self) -> None:
        recent = make(now=1_000.0, position_ms=600_000)
        recent.last_seen_at = 990.0
        old = make(now=1_000.0)
        old.last_seen_at = 700.0
        self.store.save(recent)
        self.store.save(old)
        self.store.record_pids(recent.id, [111])
        closed, respawn = self.store.recover_after_restart(now=1_000.0)
        self.assertEqual(closed, [old.id])
        self.assertEqual(respawn, [recent.id])
        loaded = self.store.load(recent.id)
        self.assertTrue(loaded.needs_respawn)
        self.assertEqual(loaded.position_ms, 600_000)
        self.assertEqual(self.store.pids_for(recent.id), [])

    def test_orphans_lists_pids_without_a_live_session(self) -> None:
        live = make()
        dead = make()
        self.store.save(live)
        dead.state = "stopped"
        self.store.save(dead)
        self.store.record_pids(live.id, [10, 11])
        self.store.record_pids(dead.id, [20])
        self.store.record_pids("gone", [30])
        self.assertEqual(self.store.orphans({10, 11, 20, 30, 99}), [20, 30])
        self.assertEqual(self.store.orphans(set()), [])


class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        os.environ["DATA_DIR"] = str(self.root)
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-playback-session-secret-value"
        clear_session_secret_cache()
        self.db = Database(self.root / "play.db")
        self.h = Harness(self.root, self.db)

    def tearDown(self) -> None:
        self.db.close()
        clear_session_secret_cache()
        self._tmp.cleanup()

    def test_open_starts_first_step_and_records_its_pid(self) -> None:
        session = self.h.runtime.open(make(position_ms=90_000))
        self.assertEqual(session.step.kind, "copy")
        self.assertEqual(self.h.made[0].started_at, [90_000])
        self.assertEqual(self.h.store.pids_for(session.id), [self.h.made[0].pid])
        self.assertEqual(len(session.runs), 1)

    def test_a_session_reports_the_track_that_is_playing(self) -> None:
        make_backend = self.h.runtime.factory

        def factory(session, step):
            backend = make_backend(session, step)
            backend.playing_audio_id = lambda: "1"
            return backend

        self.h.runtime.factory = factory
        session = make()
        session.audio_id = "2"
        self.assertEqual(self.h.runtime.open(session).audio_id, "1")

    def test_open_moves_down_the_chain_when_a_step_cannot_start(self) -> None:
        self.h.failing = {"copy"}
        session = self.h.runtime.open(make())
        self.assertEqual(session.step.kind, "file")
        self.assertEqual(session.swaps[0]["reason"], "start_failed")

    def test_two_sessions_same_member_same_title_are_independent(self) -> None:
        a = self.h.runtime.open(make())
        b = self.h.runtime.open(make())
        self.assertNotEqual(a.id, b.id)
        self.assertNotEqual(a.media_token, b.media_token)
        a_backend, b_backend = self.h.made
        self.h.runtime.stop(a)
        self.assertTrue(a_backend.stopped)
        self.assertFalse(b_backend.stopped)
        self.assertEqual(self.h.store.pids_for(a.id), [])
        self.assertEqual(self.h.store.pids_for(b.id), [b_backend.pid])
        self.assertEqual(self.h.store.load(a.id).state, "stopped")

    def test_stop_returns_the_pids_that_were_running(self) -> None:
        session = self.h.runtime.open(make())
        pid = self.h.made[0].pid
        self.assertEqual(self.h.runtime.stop(session), [pid])

    def test_respawn_after_restart_starts_at_saved_position(self) -> None:
        session = make(position_ms=600_000)
        session.needs_respawn = True
        self.h.store.save(session)
        loaded = self.h.store.load(session.id)
        self.h.runtime.respawn(loaded)
        self.assertEqual(self.h.made[0].started_at, [600_000])
        self.assertFalse(loaded.needs_respawn)
        self.assertEqual(loaded.epoch, 2)

    def test_a_progress_save_cannot_undo_a_change_made_meanwhile(self) -> None:
        # Start over sends a progress save and the remembered audio track at the same moment.
        # The save loaded its copy first and lands last: it must not bring the old stream back.
        opened = self.h.runtime.open(make(position_ms=600_000))
        late = self.h.store.load(opened.id)
        self.h.runtime.set_audio(self.h.store.load(opened.id), "2", 0)
        late.position_ms = 600_500
        late.last_seen_at = opened.last_seen_at + 30
        self.assertTrue(self.h.store.save(late))
        saved = self.h.store.load(opened.id)
        self.assertEqual((saved.epoch, len(saved.runs), saved.audio_id, saved.position_ms), (2, 2, "2", 0))
        self.assertEqual(saved.last_seen_at, opened.last_seen_at + 30)
        # The caller now holds what is really playing.
        self.assertEqual((late.epoch, late.audio_id), (2, "2"))

    def test_a_late_save_that_stops_the_session_still_stops_it(self) -> None:
        opened = self.h.runtime.open(make())
        late = self.h.store.load(opened.id)
        self.h.runtime.seek(self.h.store.load(opened.id), 60_000)
        late.state, late.position_ms = "stopped", 61_000
        self.h.store.save(late)
        saved = self.h.store.load(opened.id)
        self.assertEqual((saved.state, saved.position_ms, saved.epoch), ("stopped", 61_000, 2))
        self.assertFalse(self.h.store.save(self.h.store.load(opened.id)))

    def test_changes_at_the_same_moment_build_on_each_other(self) -> None:
        opened = self.h.runtime.open(make(position_ms=600_000))
        quality, audio = self.h.store.load(opened.id), self.h.store.load(opened.id)
        self.h.runtime.set_quality(quality, "original", 0)
        self.h.runtime.set_audio(audio, "2")
        saved = self.h.store.load(opened.id)
        self.assertEqual((saved.epoch, len(saved.runs), saved.audio_id), (3, 3, "2"))
        self.assertEqual(saved.position_ms, 0)
        self.assertEqual(len({run.directory for run in saved.runs}), 3)

    def test_the_stall_check_looks_at_the_stream_that_is_playing(self) -> None:
        opened = self.h.runtime.open(make())
        late = self.h.store.load(opened.id)
        self.h.runtime.seek(self.h.store.load(opened.id), 60_000)
        self.h.runtime.watch_backend(late)
        self.assertEqual((late.epoch, len(late.runs)), (2, 2))

    def test_end_of_chain_is_honest(self) -> None:
        self.h.failing = {"copy", "file", "plex"}
        with self.assertRaises(EndOfChain) as caught:
            self.h.runtime.open(make(rating_key="rk-9"))
        self.assertIn("can't play this right now", caught.exception.message)
        self.assertEqual(self.h.ended, ["rk-9"])
        self.assertEqual(self.h.events[-1][0], "error")

    def end_with(self, failures: dict[str, Exception], client: str = "web") -> str:
        """Open a play whose steps fail with these errors, and return what the member reads."""
        factory = self.h.runtime.factory

        def failing(session, step):
            if step.kind in failures:
                raise failures[step.kind]
            return factory(session, step)

        self.h.runtime.factory = failing
        session = make()
        session.client = client
        session.chain = [step for step in session.chain if step.kind in failures]
        with self.assertRaises(EndOfChain) as caught:
            self.h.runtime.open(session)
        self.assertEqual(session.error, caught.exception.message)
        self.assertEqual(self.h.events[-1][1]["message"], caught.exception.message)
        return caught.exception.message

    def test_a_title_plex_can_never_convert_does_not_say_try_again(self) -> None:
        refused = PlexCannotPlayError("File is unplayable. DoVi (Profile 5) color space is not supported.")
        message = self.end_with({"plex": refused})
        self.assertIn("can't play in this browser", message)
        self.assertIn("Dolby Vision", message)
        self.assertNotIn("Try again", message)

    def test_an_app_is_not_called_a_browser(self) -> None:
        message = self.end_with({"plex": PlexCannotPlayError("File is unplayable.")}, client="tvos")
        self.assertIn("can't play on this device", message)

    def test_a_step_that_may_work_later_keeps_try_again(self) -> None:
        message = self.end_with({"file": OSError("disk"), "plex": PlexCannotPlayError("File is unplayable.")})
        self.assertIn("Try again in a moment", message)

    def test_playlist_duration(self) -> None:
        self.assertEqual(playlist_duration_ms("#EXTINF:6.006,\na\n#EXTINF:2.5,\nb\n"), 8506)
        self.assertEqual(playlist_duration_ms(None), 0)


if __name__ == "__main__":
    unittest.main()
