"""Live Antenna phase 3: failover across tuners, tuner health, notifications, tuner strip."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from fake_hdhomerun import FakeTuner  # noqa: E402
from test_live_ota import drivers_for  # noqa: E402
from test_live_ota_hub import Clock, FakeEncoder, FakeReader, cand  # noqa: E402

from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota import store  # noqa: E402
from projectionist.live_ota.health import (  # noqa: E402
    OFFLINE_NOTIFY_AFTER_S,
    TunerHealthMonitor,
    tuner_strip,
)
from projectionist.live_ota.hub import MAX_FAILOVERS, StreamHub  # noqa: E402
from projectionist.live_ota.service import LiveOtaService  # noqa: E402


class DyingReader(FakeReader):
    def chunks(self):
        raise OSError("read timed out")


class FailoverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dying: set = set()
        self.down: set = set()
        self.events: List[tuple] = []

        def open_source(url: str):
            if url in self.down:
                raise ConnectionError("unreachable")
            return DyingReader(url) if url in self.dying else FakeReader(url)

        self.hub = StreamHub(
            Path(self.tmp.name),
            open_source=open_source,
            spawn_encoder=lambda args, out: FakeEncoder(args, out),
            clock=Clock(),
            sleep=lambda s: None,
            start_threads=False,
        )
        self.hub.on_event = lambda event, info: self.events.append((event, info))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_failover_keeps_viewers_and_encoders(self) -> None:
        a, b = cand("t1", signal=90), cand("t2", signal=50)
        ticket = self.hub.tune("ota:a", [a, b], user_id="u1")
        self.assertEqual(ticket.tuner_id, "t1")
        stream = self.hub._streams[ticket.stream_id]
        encoder = stream.encoders["high"]
        self.assertTrue(self.hub.failover(stream))
        self.assertEqual(stream.tuner_id, "t2")
        self.assertIs(stream.encoders["high"], encoder)
        self.assertIn(ticket.token, stream.viewers)
        self.assertEqual(stream.failovers, 1)
        self.assertEqual(self.events[-1][0], "failover")
        self.assertNotIn("u1", str(self.events))  # events never name a member

    def test_failover_skips_full_and_unreachable_tuners(self) -> None:
        a, full, down = cand("t1"), cand("t2", slots=1), cand("t3")
        self.down.add(down.url)
        self.hub.limits.max_encoders = 8
        self.hub.tune("ota:other", [full], user_id="u2")  # t2's only slot in use
        ticket = self.hub.tune("ota:a", [a, full, down], user_id="u1")
        stream = self.hub._streams[ticket.stream_id]
        self.assertFalse(self.hub.failover(stream))
        self.assertIn(("tuner_unreachable", {"tuner_id": "t3"}), self.events)

    def test_pump_fails_over_then_stops_with_no_signal(self) -> None:
        a, b = cand("t1"), cand("t2")
        self.dying.update({a.url, b.url})
        ticket = self.hub.tune("ota:a", [a, b], user_id="u1")
        stream = self.hub._streams[ticket.stream_id]
        self.hub._pump(stream)
        self.assertEqual(stream.failovers, MAX_FAILOVERS)
        self.assertTrue(stream.stopping)
        kinds = [e for e, _ in self.events]
        self.assertEqual(kinds.count("failover"), MAX_FAILOVERS)
        self.assertEqual(kinds[-1], "no_signal")

    def test_snapshot_reports_failovers(self) -> None:
        ticket = self.hub.tune("ota:a", [cand("t1"), cand("t2")], user_id="u1")
        self.hub.failover(self.hub._streams[ticket.stream_id])
        self.assertEqual(self.hub.snapshot()[0]["failovers"], 1)


class Features:
    live_ota_enabled = True


class FakeSettings:
    features = Features()


class HealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.db = Database(self.data_dir / "ota.db")
        self.tuner = FakeTuner()
        self.drivers = drivers_for(self.tuner)
        LiveOtaService(drivers=self.drivers, sleep=lambda s: None, run_async=False).adopt(
            self.db, address=self.tuner.host, data_dir=self.data_dir
        )
        self.row = store.list_tuners(self.db)[0]
        self.sent: List[tuple] = []
        self.now = [10_000.0]
        self.monitor = TunerHealthMonitor(
            db_factory=lambda: self.db,
            settings_factory=lambda: FakeSettings(),
            drivers=self.drivers,
            notify=lambda title, body, payload: self.sent.append((title, payload)),
            data_dir=self.data_dir,
            clock=lambda: self.now[0],
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def _go_offline(self) -> None:
        def broken():
            raise ConnectionError("down")

        self.drivers["hdhomerun"]._client_factory = broken

    def test_offline_after_15_minutes_notifies_once_then_back_online(self) -> None:
        self.assertTrue(self.monitor.check_all()[self.row["id"]].online)
        healthy = self.drivers["hdhomerun"]._client_factory
        self._go_offline()
        entry = self.monitor.check_tuner(store.get_tuner(self.db, self.row["id"]))
        self.assertFalse(entry.online)
        self.assertEqual(store.get_tuner(self.db, self.row["id"])["status"], "offline")
        self.assertEqual(self.sent, [])  # not yet 15 minutes
        self.now[0] += OFFLINE_NOTIFY_AFTER_S
        self.monitor.check_tuner(store.get_tuner(self.db, self.row["id"]))
        self.monitor.check_tuner(store.get_tuner(self.db, self.row["id"]))
        self.assertEqual([t for t, _ in self.sent], [f"{self.row['name']} is offline"])
        self.drivers["hdhomerun"]._client_factory = healthy
        self.monitor.check_tuner(store.get_tuner(self.db, self.row["id"]))
        self.assertEqual(self.sent[-1][0], f"{self.row['name']} is back online")
        self.assertEqual(store.get_tuner(self.db, self.row["id"])["status"], "online")

    def test_offline_tuner_leaves_tune_candidates(self) -> None:
        channel = next(c for c in store.list_channels(self.db) if c["display_number"] == "6.1")
        self.assertTrue(store.stream_candidates(self.db, channel["id"]))
        self._go_offline()
        self.monitor.check_all()
        self.assertEqual(store.stream_candidates(self.db, channel["id"]), [])

    def test_scanning_tuner_is_not_marked_offline(self) -> None:
        store.set_tuner_status(self.db, self.row["id"], "scanning")
        self._go_offline()
        self.monitor.check_all()
        self.assertEqual(store.get_tuner(self.db, self.row["id"])["status"], "scanning")

    def test_live_status_reads_slots_and_hides_target_ip(self) -> None:
        self.tuner.in_use["tuner0"] = "6.1"
        status = self.monitor.live_status()[self.row["id"]]
        self.assertTrue(status["online"])
        self.assertTrue(status["slots"])
        self.assertNotIn("target_ip", str(status))

    def test_no_signal_notifies_once_an_hour(self) -> None:
        for _ in range(3):
            self.monitor.on_hub_event("no_signal", {"tuner_id": "t1", "guide_number": "6.1"})
        self.assertEqual([t for t, _ in self.sent], ["No signal on 6.1"])
        self.now[0] += 3601
        self.monitor.on_hub_event("no_signal", {"tuner_id": "t1", "guide_number": "6.1"})
        self.assertEqual(len(self.sent), 2)

    def test_no_signal_notification_carries_the_tuners_figures(self) -> None:
        signal = {"signal_strength": 71, "signal_quality": 42, "symbol_quality": 0}
        bodies: List[str] = []
        self.monitor._notify = lambda title, body, payload: bodies.append(body)
        self.monitor.on_hub_event("no_signal", {"tuner_id": "t1", "guide_number": "6.1", "signal": signal})
        self.assertIn("Quality 0%, strength 71%.", bodies[0])

    def test_channel_signal_reads_the_slot_on_that_channel(self) -> None:
        self.tuner.in_use["tuner0"] = "6.1"
        self.assertEqual(self.monitor.channel_signal(str(self.row["id"]), "6.1")["channel"], "6.1")
        self.assertIsNone(self.monitor.channel_signal(str(self.row["id"]), "9.9"))

    def test_scan_results_notification(self) -> None:
        self.monitor.on_scan_done({"id": "t1", "name": "Den tuner"}, {"present": 5, "added": 2, "missing": 1})
        title, payload = self.sent[-1]
        self.assertEqual(title, "Channel scan on Den tuner finished")
        self.assertEqual(payload["added"], 2)
        self.monitor.on_scan_done({"id": "t1", "name": "Den tuner"}, None, "The scan stopped.")
        self.assertEqual(self.sent[-1][0], "Channel scan on Den tuner stopped")

    def test_tuner_strip(self) -> None:
        self.tuner.in_use["tuner0"] = "6.1"
        rows = store.list_tuners(self.db)
        strip = tuner_strip(rows, self.monitor.live_status(rows), hub_channels={}, guide_until=None, without_guide=0)
        self.assertEqual(len(strip["tuners"]), 1)
        cell = strip["tuners"][0]
        self.assertEqual(cell["state"], "active")
        self.assertEqual(cell["detail"], "1 of 2 · 6.1")
        self._go_offline()
        self.monitor.check_all()
        rows = store.list_tuners(self.db)
        cell = tuner_strip(rows, self.monitor.live_status(rows), hub_channels={}, guide_until=None, without_guide=2)
        self.assertEqual(cell["tuners"][0]["state"], "error")
        self.assertEqual(cell["epg"]["state"], "warn")


class FullMotionTests(unittest.TestCase):
    def test_profile_reaches_new_encoders(self) -> None:
        from projectionist.config_store import LiveOtaSettings
        from projectionist.live_ota.antenna import configure_hub

        with tempfile.TemporaryDirectory() as tmp:
            spawned: List[list] = []

            def spawn(args, out):
                spawned.append(args)
                return FakeEncoder(args, out)

            hub = StreamHub(Path(tmp), open_source=FakeReader, spawn_encoder=spawn, clock=Clock(), sleep=lambda s: None, start_threads=False)
            configure_hub(hub, LiveOtaSettings(profile="full_motion"))
            hub.tune("ota:a", [cand()], user_id="u1")
            self.assertIn("bwdif=mode=send_field", " ".join(spawned[0]))
            self.assertEqual(spawned[0][spawned[0].index("-fpsmax") + 1], "60")
            configure_hub(hub, LiveOtaSettings(profile="balanced"))
            hub.tune("ota:a", [cand()], user_id="u2", quality="medium")
            self.assertEqual(spawned[1][spawned[1].index("-fpsmax") + 1], "30")


if __name__ == "__main__":
    unittest.main()
