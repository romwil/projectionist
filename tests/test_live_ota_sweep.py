"""PSIP idle sweep: plan, remember frequencies, viewers pre-empt, guide rows saved."""

from __future__ import annotations

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from fake_hdhomerun import FakeTuner  # noqa: E402
from psip_builder import eit, mgt, mss, packets, tvct  # noqa: E402
from test_live_ota import drivers_for  # noqa: E402

from projectionist.config_store import FeatureFlags, LiveOtaSettings  # noqa: E402
from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota.psip import BASE_PID, PsipCollector  # noqa: E402
from projectionist.live_ota.service import LiveOtaService  # noqa: E402
from projectionist.live_ota.sweep import PsipSweeper, SweepCancelled, us_broadcast_frequencies  # noqa: E402

NOW = 1_800_000_000.0
GOOD = 473_000_000


class FakeHub:
    def __init__(self) -> None:
        self.watching = False
        self.active: set = set()
        self.cancel_after: int = 0
        self.calls = 0

    def begin_sweep(self, tuner_id):
        if self.watching:
            return None
        self.calls += 1
        self.active.add(tuner_id)
        event = threading.Event()
        if self.cancel_after and self.calls >= self.cancel_after:
            event.set()
        return event

    def end_sweep(self, tuner_id) -> None:
        self.active.discard(tuner_id)


def mux_collector() -> PsipCollector:
    c = PsipCollector()
    c.feed(packets(BASE_PID, [mgt(0x1D00, 0x1E00), tvct([("TEST-1", 6, 1, 3)])]))
    c.feed(packets(0x1D00, [eit(3, [(1, NOW, 1800, mss("News"), b"")])]))
    return c


class SweepTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "ota.db")
        tuner = FakeTuner()
        LiveOtaService(drivers=drivers_for(tuner), sleep=lambda _s: None, run_async=False).adopt(
            self.db, address=tuner.host, data_dir=self.data_dir
        )
        self.settings = SimpleNamespace(features=FeatureFlags(live_ota_enabled=True), live_ota=LiveOtaSettings())
        self.hub = FakeHub()
        self.reads: list = []
        self.clock = [NOW]

        def read(url, cancel, dwell):
            if cancel.is_set():
                raise SweepCancelled()
            self.reads.append(url)
            return mux_collector() if url.endswith(f"/auto/ch{GOOD}") else None

        self.sweeper = PsipSweeper(
            data_dir=self.data_dir,
            db_factory=lambda: self.db,
            settings_factory=lambda: self.settings,
            hub_factory=lambda: self.hub,
            read=read,
            clock=lambda: self.clock[0],
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_frequency_table(self) -> None:
        freqs = us_broadcast_frequencies()
        self.assertEqual(len(freqs), 35)
        self.assertEqual(freqs[0], 57_000_000)
        self.assertIn(GOOD, freqs)
        self.assertEqual(freqs[-1], 605_000_000)

    def test_first_sweep_is_full_then_only_known(self) -> None:
        result = self.sweeper.run_once()
        self.assertEqual(result["frequencies"], 35)
        self.assertEqual(result["locked"], 1)
        self.assertEqual(result["programmes"], 1)
        self.assertFalse(self.hub.active, "every sweep slot is released")
        with self.db.connect() as conn:
            row = conn.execute("SELECT guide_channel_id, title FROM ota_programs").fetchone()
        self.assertEqual(tuple(row), ("psip:6.1", "News"))
        self.assertFalse(self.sweeper.due())
        self.clock[0] += 4 * 3600
        self.assertTrue(self.sweeper.due())
        self.reads.clear()
        self.sweeper.run_once()
        self.assertEqual(len(self.reads), 1)
        # State survives a restart.
        again = PsipSweeper(
            data_dir=self.data_dir,
            db_factory=lambda: self.db,
            settings_factory=lambda: self.settings,
            hub_factory=lambda: self.hub,
        )
        self.assertEqual(list(again.state.known.values()), [[GOOD]])

    def test_scan_forces_full_pass(self) -> None:
        self.sweeper.run_once()
        tuner_id = next(iter(self.sweeper.state.known))
        self.sweeper.request_full_pass(tuner_id)
        self.reads.clear()
        self.sweeper.run_once()
        self.assertEqual(len(self.reads), 35)

    def test_viewer_pre_empts(self) -> None:
        self.hub.watching = True
        result = self.sweeper.run_once()
        self.assertTrue(result["cancelled"])
        self.assertEqual(self.reads, [])
        self.assertTrue(self.sweeper.due(), "a cancelled sweep tries again")
        self.hub.watching = False
        self.hub.cancel_after = 3
        result = self.sweeper.run_once()
        self.assertTrue(result["cancelled"])
        self.assertEqual(self.sweeper.state.known, {}, "a cut-short full pass forgets nothing")

    def test_off(self) -> None:
        self.settings.live_ota = LiveOtaSettings(psip_sweep=False)
        self.assertFalse(self.sweeper.due())
        self.assertEqual(self.sweeper.run_once()["reason"], "off")


if __name__ == "__main__":
    unittest.main()
