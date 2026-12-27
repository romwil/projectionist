"""Waking a sleeping disk before a play needs it, and what waits for a play to settle."""

from __future__ import annotations

import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.playback.wake import DiskWaker, read_random_spot
from tests.test_playback_routes import _Base


class WakerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reads: list[str] = []
        self.gate = threading.Event()
        self.now = 1000.0

    def _waker(self, **over) -> DiskWaker:
        def reader(path: Path) -> None:
            self.reads.append(str(path))
            self.gate.wait(5)

        return DiskWaker(reader=reader, clock=lambda: self.now, **over)

    def tearDown(self) -> None:
        self.gate.set()

    def test_one_read_at_a_time_for_a_file(self) -> None:
        waker = self._waker()
        for _ in range(3):
            waker.wake("/movies/a.mkv")
        self.assertEqual(waker.wait("/movies/a.mkv", 0.05) >= 40, True)
        self.assertEqual(self.reads, ["/movies/a.mkv"])

    def test_wait_returns_when_the_disk_answers(self) -> None:
        waker = self._waker()
        threading.Timer(0.1, self.gate.set).start()
        waited = waker.wait("/movies/a.mkv", 5)
        self.assertLess(waited, 2000)
        self.assertGreaterEqual(waited, 50)

    def test_a_disk_that_never_answers_does_not_hold_the_play(self) -> None:
        started = time.monotonic()
        self._waker().wait("/movies/a.mkv", 0.1)
        self.assertLess(time.monotonic() - started, 2)

    def test_a_recent_wake_is_not_repeated_and_an_old_one_is(self) -> None:
        self.gate.set()
        waker = self._waker(recent_s=300)
        waker.wait("/movies/a.mkv", 5)
        self.now += 299
        waker.wait("/movies/a.mkv", 5)
        self.assertEqual(len(self.reads), 1)
        self.now += 2
        waker.wait("/movies/a.mkv", 5)
        self.assertEqual(len(self.reads), 2)

    def test_stuck_reads_do_not_pile_up(self) -> None:
        waker = self._waker(max_threads=2)
        for name in "abcd":
            waker.wake(f"/movies/{name}.mkv")
        time.sleep(0.1)
        self.assertEqual(len(self.reads), 2)
        # A play over the cap goes on at once instead of waiting on nothing.
        self.assertLess(waker.wait("/movies/d.mkv", 5), 1000)

    def test_a_failed_read_ends_the_wait_and_is_tried_again(self) -> None:
        calls: list[int] = []

        def broken(path: Path) -> None:
            calls.append(1)
            raise OSError("gone")

        waker = DiskWaker(reader=broken)
        self.assertLess(waker.wait("/movies/a.mkv", 5), 1000)
        waker.wait("/movies/a.mkv", 5)
        self.assertEqual(len(calls), 2)

    def test_the_read_is_not_the_start_of_the_file(self) -> None:
        """The start is often in memory already, and reading it would wake nothing."""
        import tempfile

        with tempfile.NamedTemporaryFile() as handle:
            handle.truncate(400 * 1024 * 1024)
            offsets: list[int] = []
            import os

            real = os.pread

            def spy(fd, size, offset):
                offsets.append(offset)
                return real(fd, size, offset)

            with patch("projectionist.playback.wake.os.pread", side_effect=spy):
                for _ in range(8):
                    read_random_spot(Path(handle.name))
        self.assertGreater(len(set(offsets)), 1)
        self.assertGreater(max(offsets), 1024 * 1024)


class _FakeWaker:
    def __init__(self, order: list) -> None:
        self.order = order

    def wake(self, path) -> None:
        self.order.append(("wake", Path(path).name))

    def wait(self, path, timeout_s) -> int:
        self.order.append(("wait", Path(path).name))
        return 1234


class PlayWaitsForTheDiskTests(_Base):
    native_play = True

    def setUp(self) -> None:
        super().setUp()
        self.order: list = []
        self.service = self.install_service()
        self.service.waker = _FakeWaker(self.order)
        start = self.service.runtime.factory

        def factory(session, step):
            self.order.append(("start", step.kind))
            return start(session, step)

        self.service.runtime.factory = factory

    def test_a_play_waits_before_anything_starts(self) -> None:
        opened = self.open_native()
        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(self.order[:2], [("wait", "placeholder.mkv"), ("start", "file")])

    def test_a_seek_waits_too(self) -> None:
        sid = self.open_native().json()["session_id"]
        self.order.clear()
        self.assertEqual(self.client.post(f"/api/playback/sessions/{sid}/seek", json={"position_ms": 60_000}).status_code, 200)
        self.assertEqual(self.order[0], ("wait", "placeholder.mkv"))

    def test_prepare_wakes_without_opening_anything(self) -> None:
        first, second, third = self.title_patches()
        with first, second, third:
            answer = self.client.post("/api/playback/prepare", json={"rating_key": "100001"})
        self.assertEqual((answer.status_code, answer.json()), (200, {"ok": True, "resume": None}))
        for _ in range(100):
            if self.order:
                break
            time.sleep(0.02)
        self.assertEqual(self.order, [("wake", "placeholder.mkv")])
        self.assertEqual(self.made, [])

    def test_prepare_says_where_a_play_would_go_on(self) -> None:
        first, second, third = self.title_patches()
        with first, second, third, patch.object(self.service, "_waiting_position", return_value=1_800_000):
            answer = self.client.post("/api/playback/prepare", json={"rating_key": "100001"}).json()
        self.assertEqual(answer["resume"]["offset_ms"], 1_800_000)
        self.assertEqual(answer["resume"]["rating_key"], "100001")
        self.assertEqual(self.made, [])
        first, second, third = self.title_patches()
        with first, second, third, patch.object(self.service, "_waiting_position", return_value=5_000):
            answer = self.client.post("/api/playback/prepare", json={"rating_key": "100001"}).json()
        self.assertIsNone(answer["resume"])

    def test_prepare_refuses_what_a_play_refuses(self) -> None:
        from projectionist.library.playback import YouthBlockedError

        first, second, third = self.title_patches()
        with first, second, third, patch(
            "projectionist.engine.session.assert_session_allowed", side_effect=YouthBlockedError("Not for this profile.")
        ):
            answer = self.client.post("/api/playback/prepare", json={"rating_key": "100001"})
        self.assertGreaterEqual(answer.status_code, 400)
        time.sleep(0.05)
        self.assertEqual(self.order, [])

    def test_the_next_episode_waits_until_this_one_has_settled(self) -> None:
        now = [5000.0]
        self.service.clock = lambda: now[0]
        asked: list = []
        self.service._prewarm_next = lambda session, profile: asked.append(session.id)
        sid = self.open_native().json()["session_id"]

        def report(state: str = "playing") -> None:
            body = {"time_ms": 1000, "duration_ms": 600_000, "state": state}
            self.assertEqual(self.client.post(f"/api/playback/sessions/{sid}/progress", json=body).status_code, 200)

        report()
        now[0] += 59
        report()
        self.assertEqual(asked, [])
        now[0] += 1
        report("paused")
        self.assertEqual(asked, [])
        report()
        report()
        self.assertEqual(asked, [sid])

    def test_start_steps_are_logged(self) -> None:
        import json

        sid = self.open_native().json()["session_id"]
        self.made[0].produce(6.0)
        self.client.get(f"/api/playback/sessions/{sid}")
        self.client.get(f"/api/playback/sessions/{sid}")
        with self.db.connect() as conn:
            rows = conn.execute("SELECT kind, value_ms, detail_json FROM play_events WHERE session_id = ?", (sid,)).fetchall()
        opened = [json.loads(r["detail_json"]) for r in rows if r["kind"] == "open"]
        self.assertEqual(opened[0]["disk_ms"], 1234)
        self.assertIn("plan_ms", opened[0])
        self.assertIn("launch_ms", opened[0])
        segments = [r["value_ms"] for r in rows if r["kind"] == "first_segment"]
        self.assertEqual(len(segments), 1)
        self.assertGreaterEqual(segments[0], 0)


class SummaryTests(unittest.TestCase):
    def test_the_report_says_where_the_wait_went(self) -> None:
        import tempfile

        from projectionist.library.db import Database
        from projectionist.playback_log.store import PlayEvent, play_summary, record_play_events

        with tempfile.TemporaryDirectory() as folder:
            db = Database(Path(folder) / "t.db")
            rows = []
            for i, disk in enumerate((0, 0, 9000)):
                base = dict(session_id=f"s{i}", user_id="u", profile_id="", rating_key="100001", at=100.0)
                rows.append(PlayEvent(event_id=f"w{i}", client="web", path="engine", kind="first_frame", value_ms=2000, detail={}, **base))
                rows.append(PlayEvent(event_id=f"o{i}", client="server", path="file", kind="open", value_ms=None, detail={"disk_ms": disk}, **base))
                rows.append(PlayEvent(event_id=f"f{i}", client="server", path="file", kind="first_segment", value_ms=400, detail={}, **base))
            record_play_events(db, rows)
            web = play_summary(db, 0, 200).clients["web"]
        self.assertEqual(web.disk_wait_p95_ms, 8100)  # blended between values, as the other columns are
        self.assertEqual(web.first_segment_p50_ms, 400)


if __name__ == "__main__":
    unittest.main()
