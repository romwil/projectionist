"""Native Play phase 1: failover keeps the position and the stable playlist."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.engine.copies import load_copy_requests, remember_copy_request
from projectionist.library.db import Database
from projectionist.playback.playlist import compose_media
from projectionist.playback.session import EndOfChain, PlanStep
from tests.playback_helpers import Harness, make


class FailoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = Database(self.root / "play.db")
        self.h = Harness(self.root, self.db)
        self.rt = self.h.runtime

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_failover_resumes_at_seek_target_not_old_position(self) -> None:
        session = self.rt.open(make(position_ms=30_000))
        self.h.made[0].produce(6.0, 3)
        session.position_ms = 42_000  # progress before the seek
        self.rt.seek(session, 600_000)
        self.assertEqual(self.h.made[0].started_at, [30_000, 600_000])
        self.h.made[0].state = "dead"  # dies before producing anything after the seek
        self.rt.watch_backend(session)
        self.assertEqual(session.step.kind, "file")
        self.assertEqual(self.h.made[1].started_at, [600_000])
        self.assertEqual(session.swaps[-1]["at_ms"], 600_000)
        self.assertEqual(session.swaps[-1]["reason"], "backend_dead")

    def test_failover_continues_from_what_the_dead_run_produced(self) -> None:
        session = self.rt.open(make(position_ms=600_000))
        self.h.made[0].produce(6.0, 4)  # 24 s past 600 000
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.assertEqual(self.h.made[1].started_at, [624_000])
        self.h.made[1].produce(6.0, 2)
        text = compose_media(session)
        self.assertEqual(text.count("#EXT-X-DISCONTINUITY\n"), 1)
        self.assertIn("r2/seg_0001.m4s", text)

    def test_the_start_point_follows_each_epoch_and_survives_a_swap(self) -> None:
        def tag(session):
            return next(line for line in compose_media(session).splitlines() if line.startswith("#EXT-X-START"))

        session = self.rt.open(make(position_ms=600_000))
        session.runs[0].start_ms = 596_500  # the keyframe before the asked position
        self.h.made[0].produce(6.0, 4)
        opened = "#EXT-X-START:TIME-OFFSET=3.500,PRECISE=YES"
        self.assertEqual(tag(session), opened)

        session.position_ms = 612_000  # the viewer watches on, then the source is switched mid-film
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.h.made[1].produce(6.0, 2)
        self.assertEqual(tag(session), opened)
        self.assertEqual(tag(self.h.store.load(session.id)), opened)  # kept over a restart

        self.rt.seek(session, 1_200_000)
        session.runs[-1].start_ms = 1_199_000
        self.h.made[1].produce(6.0, 1)
        self.assertEqual(tag(session), "#EXT-X-START:TIME-OFFSET=1.000,PRECISE=YES")

        self.rt.set_quality(session, "720p", at_ms=1_300_000)
        session.runs[-1].start_ms = 1_300_000
        self.h.made[1].produce(6.0, 1)
        self.assertEqual(tag(session), "#EXT-X-START:TIME-OFFSET=0.000,PRECISE=YES")

    def to_plex_mid_film(self, position_ms: int):
        """Our own conversion made 24 s from 10:00, then died; Plex begins 8 s before it is asked to."""
        self.h.early = {"plex": 8_000}
        session = make(position_ms=600_000)
        session.chain = session.chain[1:]
        self.rt.open(session)
        self.h.made[0].produce(6.0, 4)
        session.position_ms = position_ms
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.h.made[1].produce(6.0, 3)
        return session

    def test_plex_taking_over_mid_film_starts_a_new_stream_where_the_viewer_is(self) -> None:
        session = self.to_plex_mid_film(612_000)
        self.assertEqual(session.step.kind, "plex")
        self.assertEqual(self.h.made[1].started_at, [612_000])  # not at 624 000, the end of what was made
        self.assertEqual((session.epoch, session.epoch_origin_ms()), (2, 604_000))
        text = compose_media(session)
        self.assertNotIn("#EXT-X-DISCONTINUITY\n", text)
        self.assertNotIn("r1/", text)
        self.assertIn("#EXT-X-START:TIME-OFFSET=8.000,PRECISE=YES", text)
        self.assertEqual(session.swaps[-1]["at_ms"], 612_000)
        self.assertEqual(self.h.store.load(session.id).epoch, 2)

    def test_plex_taking_over_before_the_first_picture_says_where_it_begins(self) -> None:
        self.h.early = {"file": 2_000, "plex": 8_000}
        session = make(position_ms=600_000)
        session.chain = session.chain[1:]
        self.rt.open(session)
        self.h.made[0].state = "dead"  # nothing made yet
        self.rt.watch_backend(session)
        self.assertEqual(self.h.made[1].started_at, [600_000])
        self.assertEqual(session.epoch_origin_ms(), 592_000)

    def test_a_step_that_fails_on_the_way_to_plex_still_gives_plex_its_own_stream(self) -> None:
        self.h.early = {"plex": 8_000}
        self.h.failing = {"file"}
        session = self.rt.open(make(position_ms=600_000))
        self.h.made[0].produce(6.0, 4)
        session.position_ms = 612_000
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.assertEqual((session.step.kind, session.epoch), ("plex", 2))
        self.assertEqual(session.epoch_origin_ms(), 604_000)

    def test_a_copied_picture_is_not_joined_mid_film(self) -> None:
        self.h.early = {"file": 3_000}
        session = make(position_ms=600_000)
        session.chain[1] = PlanStep("file", "remux", "the picture is copied")
        self.rt.open(session)
        self.h.made[0].produce(6.0, 4)
        session.position_ms = 612_000
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.assertEqual((session.epoch, session.epoch_origin_ms()), (2, 609_000))

    def test_failover_while_paused_keeps_position(self) -> None:
        session = self.rt.open(make(position_ms=1_000_000))
        session.state = "paused"
        session.position_ms = 1_000_000
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.assertEqual(self.h.made[1].started_at, [1_000_000])
        self.assertEqual(session.position_ms, 1_000_000)
        self.assertEqual(session.state, "paused")

    def test_stalled_playlist_fails_over_after_15_seconds(self) -> None:
        session = self.rt.open(make())
        self.h.made[0].produce(6.0, 1)
        self.rt.watch_backend(session)  # first sight of the playlist
        self.h.now += 14
        self.rt.watch_backend(session)
        self.assertEqual(session.step.kind, "copy")
        self.h.now += 2
        self.rt.watch_backend(session)
        self.assertEqual(session.step.kind, "file")
        self.assertEqual(session.swaps[-1]["reason"], "backend_stalled")

    def test_a_finished_run_is_not_stalled(self) -> None:
        session = self.rt.open(make())
        self.h.made[0].produce(6.0, 2, finished=True)
        self.rt.watch_backend(session)
        self.h.now += 600
        self.rt.watch_backend(session)
        self.assertEqual(session.step.kind, "copy")

    def test_failover_emits_a_fallback_event(self) -> None:
        session = self.rt.open(make())
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        kind, detail = self.h.events[-1]
        self.assertEqual(kind, "fallback")
        self.assertEqual(detail["reason"], "backend_dead")
        self.assertEqual(detail["path"], "file")

    def test_end_of_chain_returns_honest_error(self) -> None:
        session = self.rt.open(make(rating_key="rk-7"))
        for _ in range(2):
            self.h.made[-1].state = "dead"
            self.rt.watch_backend(session)
        self.assertEqual(session.step.kind, "plex")
        self.h.made[-1].state = "dead"
        self.rt.watch_backend(session)  # the last way to play gets a second try
        self.h.made[-1].state = "dead"
        with self.assertRaises(EndOfChain) as caught:
            self.rt.watch_backend(session)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIn("can't play this right now", caught.exception.message)
        self.assertEqual(session.state, "stopped")
        self.assertEqual(self.h.ended, ["rk-7"])

    def last_step(self, position_ms: int = 0):
        session = make(position_ms=position_ms)
        session.chain = session.chain[-1:]
        return self.rt.open(session)

    def test_the_last_way_to_play_is_tried_again_when_its_start_dies(self) -> None:
        session = self.last_step(600_000)
        self.h.made[0].state = "dead"  # Plex's converter died before the first segment
        self.rt.watch_backend(session)
        self.assertEqual((session.state, session.step.kind), ("starting", "plex"))
        self.assertEqual(self.h.made[1].started_at, [600_000])
        self.assertTrue(self.h.made[0].stopped)
        self.h.made[1].produce(6.0, 2)
        self.rt.watch_backend(session)
        self.assertEqual(self.h.ended, [])

    def test_the_last_way_to_play_is_tried_again_only_once(self) -> None:
        session = self.last_step()
        self.h.made[0].state = "dead"
        self.rt.watch_backend(session)
        self.h.made[1].state = "dead"
        with self.assertRaises(EndOfChain):
            self.rt.watch_backend(self.h.store.load(session.id))
        self.assertEqual(len(self.h.made), 2)

    def test_the_last_way_to_play_is_not_started_over_mid_film(self) -> None:
        session = self.last_step()
        self.h.made[0].produce(6.0, 4)
        self.h.made[0].state = "dead"
        with self.assertRaises(EndOfChain):
            self.rt.watch_backend(session)
        self.assertEqual(len(self.h.made), 1)

    def test_end_of_chain_queues_the_title_first_for_a_copy(self) -> None:
        remember_copy_request(self.root, "rk-1")
        remember_copy_request(self.root, "rk-7", first=True)
        self.assertEqual(load_copy_requests(self.root), ["rk-7", "rk-1"])
        remember_copy_request(self.root, "rk-1", first=True)
        self.assertEqual(load_copy_requests(self.root), ["rk-1", "rk-7"])
        remember_copy_request(self.root, "rk-9")
        self.assertEqual(load_copy_requests(self.root), ["rk-1", "rk-7", "rk-9"])

    def test_stopping_one_session_does_not_touch_another_during_failover(self) -> None:
        a = self.rt.open(make())
        b = self.rt.open(make())
        self.h.made[0].state = "dead"
        self.rt.watch_backend(a)
        self.rt.stop(a)
        self.assertFalse(self.h.made[1].stopped)
        self.assertEqual(b.step.kind, "copy")


if __name__ == "__main__":
    unittest.main()
