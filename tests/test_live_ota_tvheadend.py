"""Live Antenna: the Tvheadend native driver. Placeholder call signs only."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from fake_tvheadend import FakeTvheadend, make_app  # noqa: E402

from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota import store  # noqa: E402
from projectionist.live_ota.drivers import DriverError, TunerChannel, TvheadendDriver  # noqa: E402
from projectionist.live_ota.drivers.base import split_url_auth  # noqa: E402
from projectionist.live_ota.drivers.tvheadend import (  # noqa: E402
    guide_number,
    pack_secret,
    signal_percent,
    unpack_secret,
    with_default_port,
)
from projectionist.live_ota.service import AdoptError, LiveOtaService  # noqa: E402


def driver_for(tvh: FakeTvheadend) -> TvheadendDriver:
    app = make_app(tvh)
    return TvheadendDriver(lambda: TestClient(app))


class HelperTests(unittest.TestCase):
    def test_numbers(self) -> None:
        self.assertEqual(guide_number(6.1), "6.1")
        self.assertEqual(guide_number(10), "10")
        self.assertEqual(guide_number("29.4"), "29.4")
        self.assertEqual(guide_number(0), "")
        self.assertEqual(guide_number(None), "")

    def test_signal_scale(self) -> None:
        self.assertEqual(signal_percent(65535, 1), 100)
        self.assertEqual(signal_percent(32768, 1), 50)
        self.assertIsNone(signal_percent(-45000, 2))  # dBm has no percent
        self.assertIsNone(signal_percent("x", 1))

    def test_secret_and_port(self) -> None:
        self.assertEqual(unpack_secret(pack_secret("viewer", "a\\nb")), ("viewer", "a\\nb"))
        self.assertEqual(pack_secret("", "pw"), "")
        self.assertEqual(unpack_secret(""), ("", ""))
        self.assertEqual(with_default_port("http://10.0.0.60"), "http://10.0.0.60:9981")
        self.assertEqual(with_default_port("http://10.0.0.60:8080"), "http://10.0.0.60:8080")

    def test_split_url_auth(self) -> None:
        url, auth = split_url_auth("http://viewer:s3cret%20pass@10.0.0.60:9981/stream/channel/a?profile=pass")
        self.assertEqual(url, "http://10.0.0.60:9981/stream/channel/a?profile=pass")
        self.assertIsNotNone(auth)
        self.assertEqual(split_url_auth("http://10.0.0.40:5004/auto/v6.1"), ("http://10.0.0.40:5004/auto/v6.1", None))


class DriverTests(unittest.TestCase):
    def test_probe_and_lineup(self) -> None:
        tvh = FakeTvheadend()
        driver = driver_for(tvh)
        info = driver.probe("http://10.0.0.60")  # port 9981 is added
        self.assertIsNotNone(info)
        self.assertEqual(info.driver, "tvheadend")
        self.assertEqual(info.base_url, "http://10.0.0.60:9981")
        self.assertEqual(info.epg_url, "http://10.0.0.60:9981/xmltv/channels")
        self.assertEqual(info.tuner_count, 2)
        channels = driver.lineup(info)
        numbers = [c.guide_number for c in channels]
        self.assertEqual(numbers, ["6.1", "6.2", "10", "T4"])  # disabled skipped; no number gets T<n>
        first = channels[0]
        self.assertEqual(first.epg_id, "a1b2c3d4e5f60718293a4b5c6d7e8f90")
        self.assertEqual(first.logo_url, "http://10.0.0.60:9981/imagecache/1")
        self.assertTrue(first.is_hd)
        self.assertEqual(first.stream_path, "/stream/channel/a1b2c3d4e5f60718293a4b5c6d7e8f90?profile=pass")
        self.assertEqual(
            driver.stream_url(info, first),
            "http://10.0.0.60:9981/stream/channel/a1b2c3d4e5f60718293a4b5c6d7e8f90?profile=pass",
        )

    def test_not_tvheadend(self) -> None:
        driver = TvheadendDriver(lambda: TestClient(__import__("fastapi").FastAPI()))
        self.assertIsNone(driver.probe("http://10.0.0.61"))

    def test_digest_and_basic_logins(self) -> None:
        for kind in ("digest", "basic"):
            with self.subTest(kind=kind):
                tvh = FakeTvheadend(auth=kind)
                driver = driver_for(tvh)
                with self.assertRaises(DriverError):
                    driver.probe(tvh.base_url)  # no login → refused, said plainly
                with self.assertRaises(DriverError):
                    driver.probe(tvh.base_url, secret=pack_secret("viewer", "wrong"))
                info = driver.probe(tvh.base_url, secret=pack_secret(tvh.username, tvh.password))
                self.assertIsNotNone(info)
                self.assertEqual(len(driver.lineup(info)), 4)
                url = driver.stream_url(info, driver.lineup(info)[0])
                self.assertTrue(url.startswith("http://viewer:s3cret%20pass@10.0.0.60:9981/stream/"))

    def test_scan_and_signal(self) -> None:
        tvh = FakeTvheadend(scan_steps=2)
        driver = driver_for(tvh)
        info = driver.probe(tvh.base_url)
        driver.start_scan(info)
        self.assertEqual(tvh.scans_started, ["net0"])
        first = driver.scan_status(info)
        self.assertTrue(first.in_progress)
        self.assertEqual(first.progress, 75)
        driver.scan_status(info)
        done = driver.scan_status(info)
        self.assertFalse(done.in_progress)
        self.assertEqual(done.found, 5)
        tvh.tuned[0] = "6.1 KAAA HD"
        slots = driver.tuner_status(info)
        self.assertEqual(len(slots), 2)
        self.assertTrue(slots[0].in_use)
        self.assertEqual(slots[0].signal_strength, 80)
        self.assertEqual(slots[0].signal_quality, 70)
        self.assertFalse(slots[1].in_use)

    def test_stream_path_must_stay_on_the_server(self) -> None:
        tvh = FakeTvheadend()
        driver = driver_for(tvh)
        info = driver.probe(tvh.base_url)
        with self.assertRaises(DriverError):
            driver.stream_url(info, TunerChannel("1", "x", "http://203.0.113.9/x"))


class AdoptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.db = Database(self.data_dir / "ota.db")
        self.tvh = FakeTvheadend(auth="digest")
        self.service = LiveOtaService(drivers={"tvheadend": driver_for(self.tvh)}, run_async=False, sleep=lambda s: None)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_adopt_with_login_reads_lineup_and_hides_the_secret(self) -> None:
        with self.assertRaises(AdoptError):
            self.service.adopt(self.db, driver="tvheadend", address="10.0.0.60", data_dir=self.data_dir)
        result = self.service.adopt(
            self.db,
            driver="tvheadend",
            address="10.0.0.60",
            username=self.tvh.username,
            password=self.tvh.password,
            data_dir=self.data_dir,
        )
        tuner = result["tuner"]
        self.assertEqual(tuner["driver"], "tvheadend")
        self.assertTrue(tuner["has_secret"])
        self.assertNotIn("secret", tuner)
        self.assertNotIn("secret_enc", tuner)
        self.assertEqual(result["lineup"].get("added"), 4)
        row = store.get_tuner(self.db, tuner["id"])
        self.assertNotIn(self.tvh.password, str(row["secret_enc"]))
        channels = {c["display_number"]: c for c in store.list_channels(self.db)}
        self.assertEqual(channels["6.1"]["logo_url"], "http://10.0.0.60:9981/imagecache/1")
        # The stream URL carries the login server-side only.
        from projectionist.live_ota.antenna import candidates_for

        cands = candidates_for(self.db, channels["6.1"]["id"], data_dir=self.data_dir)
        self.assertTrue(cands and "viewer:" in cands[0].url)

    def test_public_address_refused(self) -> None:
        with self.assertRaises(AdoptError):
            self.service.adopt(self.db, driver="tvheadend", address="203.0.113.9", data_dir=self.data_dir)

    def test_scan_through_the_service(self) -> None:
        result = self.service.adopt(
            self.db,
            driver="tvheadend",
            address="10.0.0.60",
            username=self.tvh.username,
            password=self.tvh.password,
            data_dir=self.data_dir,
        )
        job = self.service.start_scan(self.db, result["tuner"]["id"], data_dir=self.data_dir)
        self.assertFalse(job.in_progress)
        self.assertEqual(job.error, "")
        self.assertIsNotNone(job.merged)


if __name__ == "__main__":
    unittest.main()
