"""Live Studio jobs: one rebuild per channel, and the nightly upkeep."""

from __future__ import annotations

import threading
import time
import unittest
from datetime import datetime

from projectionist.live_channels.studio_jobs import ChannelBusy, StudioJobs, _rebuild_due


class StudioJobsTests(unittest.TestCase):
    def test_same_channel_is_refused_and_two_channels_run_together(self) -> None:
        jobs = StudioJobs()
        gate = threading.Event()
        started = []

        def slow(name: str):
            def _run():
                started.append(name)
                gate.wait(2)
                return {"ok": True}

            return _run

        jobs.start("a", slow("a"))
        jobs.start("b", slow("b"))
        with self.assertRaises(ChannelBusy):
            jobs.start("a", slow("a2"))
        queued = jobs.start("a", slow("a3"), coalesce=True)
        self.assertEqual(queued["state"], "queued")
        for _ in range(100):
            if len(started) >= 2:
                break
            time.sleep(0.01)
        self.assertEqual(sorted(started[:2]), ["a", "b"])
        gate.set()
        for _ in range(200):
            if not jobs.busy("a") and not jobs.busy("b"):
                break
            time.sleep(0.01)
        self.assertEqual(started.count("a3"), 1, "the queued edit ran once after the first rebuild")
        self.assertNotIn("a2", started)
        self.assertEqual(jobs.status("a")["state"], "done")

    def test_failed_job_reports_and_frees_the_slot(self) -> None:
        jobs = StudioJobs()

        def boom():
            raise RuntimeError("pool empty")

        with self.assertRaises(RuntimeError):
            jobs.run("c", boom)
        self.assertEqual(jobs.status("c")["state"], "failed")
        self.assertEqual(jobs.run("c", lambda: {"ok": True}), {"ok": True})

    def test_rebuild_due(self) -> None:
        now = datetime(2026, 3, 2, 5, 0).astimezone()
        far = int(now.timestamp() * 1000) + 14 * 24 * 3600 * 1000
        self.assertTrue(_rebuild_due({"programme_built_at": None}, now, far))
        yesterday_noon = datetime(2026, 3, 1, 12, 0).astimezone().timestamp()
        self.assertTrue(_rebuild_due({"programme_built_at": yesterday_noon, "rules": {}}, now, far))
        after_four = datetime(2026, 3, 2, 4, 30).astimezone().timestamp()
        self.assertFalse(_rebuild_due({"programme_built_at": after_four, "rules": {}}, now, far))
        self.assertTrue(_rebuild_due({"programme_built_at": after_four, "rules": {}}, now, far - 3 * 24 * 3600 * 1000))
        self.assertFalse(
            _rebuild_due({"programme_built_at": yesterday_noon, "rules": {"rebuild_at": "06:00"}}, now, far)
        )


if __name__ == "__main__":
    unittest.main()
