"""Live Antenna phase 1 (drivers, discovery, adopt, scan, lineup). Placeholder call signs only."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from fake_hdhomerun import EMULATOR_DEVICE_ID, REAL_DEVICE_ID, FakeTuner, make_app  # noqa: E402

from projectionist.config_store import LiveOtaSettings, Settings  # noqa: E402
from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota import is_ota_channel_id, store  # noqa: E402
from projectionist.live_ota.addresses import (  # noqa: E402
    AddressNotAllowed,
    check_address,
    default_sweep_network,
    sweep_networks,
)
from projectionist.live_ota.discovery import (  # noqa: E402
    Discovery,
    DiscoveryBusy,
    parse_hdhr_reply,
)
from projectionist.live_ota.drivers import (  # noqa: E402
    DriverError,
    HdhrCompatibleDriver,
    HdHomeRunDriver,
    M3uDriver,
    TunerChannel,
    detect,
)
from projectionist.live_ota.drivers.hdhomerun import valid_silicondust_id  # noqa: E402
from projectionist.live_ota.drivers.m3u import parse_m3u  # noqa: E402
from projectionist.live_ota.numbers import (  # noqa: E402
    channel_id_for,
    display_number,
    is_main_channel,
    parse_number,
)
from projectionist.live_ota.service import AdoptError, LiveOtaService  # noqa: E402

M3U_TEXT = """#EXTM3U url-tvg="http://10.0.0.50/xmltv.xml"
#EXTINF:-1 tvg-id="waaa.us" tvg-chno="6.1" tvg-name="WAAA HD" tvg-logo="http://10.0.0.50/logo/waaa.png",WAAA HD
http://10.0.0.50:9981/stream/channel/aaa
#EXTINF:-1 tvg-chno="6.1" tvg-name="WAAA HD backup",WAAA backup
http://10.0.0.50:9981/stream/channel/aaa2
#EXTINF:-1,No number
/stream/channel/relative
#EXTINF:-1 tvg-chno="9.1",Public host
http://203.0.113.9/stream
"""


def fake_client_factory(tuner: FakeTuner):
    app = make_app(tuner)
    return lambda: TestClient(app)


def m3u_client_factory(text: str = M3U_TEXT):
    app = FastAPI()

    @app.get("/playlist.m3u")
    def playlist() -> PlainTextResponse:
        return PlainTextResponse(text)

    return lambda: TestClient(app)


def drivers_for(tuner: FakeTuner, m3u_text: str = M3U_TEXT):
    factory = fake_client_factory(tuner)
    return {
        "hdhomerun": HdHomeRunDriver(factory),
        "hdhr_compatible": HdhrCompatibleDriver(factory),
        "m3u": M3uDriver(m3u_client_factory(m3u_text)),
    }


class NumberTests(unittest.TestCase):
    def test_parse_and_display(self) -> None:
        self.assertEqual(parse_number("6.1"), (6, 1))
        self.assertEqual(parse_number("6-1"), (6, 1))
        self.assertEqual(parse_number("106"), (106, 0))
        self.assertEqual(parse_number("abc"), (99999, 0))
        self.assertEqual(display_number("6-1"), "6.1")
        self.assertEqual(display_number(" 06 "), "6")
        self.assertEqual(display_number("News"), "News")

    def test_ids_and_main_channels(self) -> None:
        self.assertEqual(channel_id_for("6.1", "WAAA-HD"), "ota:6-1-waaa-hd")
        self.assertTrue(is_ota_channel_id("ota:6-1-waaa-hd"))
        self.assertFalse(is_ota_channel_id("12"))
        self.assertTrue(is_main_channel("6.1"))
        self.assertTrue(is_main_channel("106"))
        self.assertFalse(is_main_channel("6.4"))


class AddressTests(unittest.TestCase):
    def test_private_addresses_pass(self) -> None:
        self.assertEqual(check_address("192.168.1.40"), "http://192.168.1.40")
        self.assertEqual(check_address("http://10.0.0.40:8080/"), "http://10.0.0.40:8080")

    def test_public_addresses_refused_unless_allowed(self) -> None:
        with self.assertRaises(AddressNotAllowed):
            check_address("203.0.113.9")
        self.assertEqual(check_address("203.0.113.9", allow_public=True), "http://203.0.113.9")

    def test_host_names_resolve_before_the_check(self) -> None:
        public = lambda host, port: [(0, 0, 0, "", ("198.51.100.7", 0))]  # noqa: E731
        private = lambda host, port: [(0, 0, 0, "", ("192.168.1.9", 0))]  # noqa: E731
        with self.assertRaises(AddressNotAllowed):
            check_address("tuner.example", resolve=public)
        self.assertEqual(check_address("tuner.lan", resolve=private), "http://tuner.lan")

    def test_sweep_ranges(self) -> None:
        self.assertEqual([str(n) for n in sweep_networks(["192.168.1.0/24"])], ["192.168.1.0/24"])
        with self.assertRaises(AddressNotAllowed):
            sweep_networks(["10.0.0.0/16"])
        with self.assertRaises(AddressNotAllowed):
            sweep_networks(["8.8.8.0/24"])

    def test_default_sweep_widens_to_22_and_skips_docker(self) -> None:
        self.assertEqual(str(default_sweep_network(["192.168.5.20/24"])), "192.168.4.0/22")
        self.assertIsNone(default_sweep_network(["172.17.0.5/16"]))
        self.assertIsNone(default_sweep_network([]))


class DriverContractTests(unittest.TestCase):
    """Every driver: probe → lineup → stream URL on the device's own host → status calls don't raise."""

    def _contract(self, driver, base_url: str, **probe_kwargs) -> None:
        info = driver.probe(base_url, **probe_kwargs)
        self.assertIsNotNone(info)
        self.assertEqual(info.driver, driver.kind)
        self.assertTrue(info.device_id)
        self.assertGreaterEqual(info.tuner_count, 1)
        channels = driver.lineup(info)
        self.assertTrue(channels)
        for channel in channels:
            self.assertIsInstance(channel, TunerChannel)
            self.assertTrue(channel.guide_number)
            url = driver.stream_url(info, channel)
            self.assertTrue(url.startswith("http"))
        status = driver.scan_status(info)
        self.assertEqual(status.supported, driver.supports_scan)
        self.assertIsInstance(driver.tuner_status(info), list)
        if not driver.supports_scan:
            with self.assertRaises(DriverError):
                driver.start_scan(info)

    def test_hdhomerun(self) -> None:
        tuner = FakeTuner()
        driver = HdHomeRunDriver(fake_client_factory(tuner))
        self._contract(driver, tuner.base_url)
        info = driver.probe(tuner.base_url)
        self.assertEqual(info.device_id, REAL_DEVICE_ID)
        self.assertEqual(info.secret, "fake-device-auth")
        self.assertEqual(info.tuner_count, 2)
        channel = driver.lineup(info)[0]
        self.assertEqual(driver.stream_url(info, channel), "http://10.0.0.40:5004/auto/v6.1")

    def test_hdhr_compatible(self) -> None:
        tuner = FakeTuner(emulator=True)
        driver = HdhrCompatibleDriver(fake_client_factory(tuner))
        self._contract(driver, tuner.base_url)
        self.assertEqual(driver.probe(tuner.base_url).secret, "")
        self.assertIsNone(HdHomeRunDriver(fake_client_factory(tuner)).probe(tuner.base_url))

    def test_m3u(self) -> None:
        driver = M3uDriver(m3u_client_factory())
        url = "http://10.0.0.50/playlist.m3u"
        self._contract(driver, url, lineup_url=url)
        self.assertEqual(driver.probe(url, lineup_url=url).epg_url, "http://10.0.0.50/xmltv.xml")

    def test_tvheadend(self) -> None:
        from fake_tvheadend import FakeTvheadend
        from fake_tvheadend import make_app as make_tvh_app

        from projectionist.live_ota.drivers import TvheadendDriver

        tvh = FakeTvheadend()
        app = make_tvh_app(tvh)
        self._contract(TvheadendDriver(lambda: TestClient(app)), tvh.base_url)

    def test_detect_picks_the_right_driver(self) -> None:
        real, emu = FakeTuner(), FakeTuner(emulator=True)
        self.assertEqual(detect(real.base_url, drivers_for(real)).driver, "hdhomerun")
        self.assertEqual(detect(emu.base_url, drivers_for(emu)).driver, "hdhr_compatible")

    def test_device_id_checksum(self) -> None:
        self.assertTrue(valid_silicondust_id(REAL_DEVICE_ID))
        self.assertFalse(valid_silicondust_id(EMULATOR_DEVICE_ID))
        self.assertFalse(valid_silicondust_id("nothex"))

    def test_lineup_entry_on_another_host_is_refused(self) -> None:
        tuner = FakeTuner()
        driver = HdHomeRunDriver(fake_client_factory(tuner))
        info = driver.probe(tuner.base_url)
        info.base_url = "http://10.0.0.41"
        info.lineup_url = "http://10.0.0.41/lineup.json"
        with self.assertRaises(DriverError):
            driver.lineup(info)


class M3uParseTests(unittest.TestCase):
    def test_parse(self) -> None:
        header, channels = parse_m3u(M3U_TEXT, base_url="http://10.0.0.50/playlist.m3u")
        self.assertEqual(header["url-tvg"], "http://10.0.0.50/xmltv.xml")
        numbers = [c.guide_number for c in channels]
        self.assertEqual(numbers[0], "6.1")
        self.assertTrue(numbers[1].startswith("6.1~"))
        self.assertEqual(channels[0].epg_id, "waaa.us")
        self.assertEqual(channels[0].logo_url, "http://10.0.0.50/logo/waaa.png")
        self.assertEqual(channels[2].stream_path, "http://10.0.0.50/stream/channel/relative")

    def test_not_m3u(self) -> None:
        with self.assertRaises(DriverError):
            parse_m3u("<html></html>")


class LineupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "ota.db")
        self.tuner = FakeTuner()
        self.service = LiveOtaService(drivers=drivers_for(self.tuner), sleep=lambda _s: None, run_async=False)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _adopt(self) -> str:
        result = self.service.adopt(self.db, address=self.tuner.host, data_dir=self.data_dir)
        return str(result["tuner"]["id"])

    def _by_number(self):
        return {c["display_number"]: c for c in store.list_channels(self.db)}

    def test_adopt_reads_lineup_with_on_off_rules(self) -> None:
        tuner_id = self._adopt()
        row = store.get_tuner(self.db, tuner_id)
        self.assertEqual(row["driver"], "hdhomerun")
        self.assertEqual(row["name"], "HDHR-TEST B0C4")
        self.assertTrue(row["secret_enc"].startswith("enc:") or row["secret_enc"] != "fake-device-auth")
        public = store.public_tuner(row)
        self.assertTrue(public["has_secret"])
        self.assertNotIn("secret_enc", public)
        channels = self._by_number()
        self.assertTrue(channels["6.1"]["enabled"])  # HD main
        self.assertFalse(channels["6.2"]["enabled"])  # SD subchannel
        self.assertTrue(channels["10.1"]["enabled"])
        self.assertFalse(channels["10.4"]["enabled"])
        self.assertEqual(channels["35.1"]["state"], "unavailable")  # AC-4
        self.assertFalse(channels["35.1"]["enabled"])
        self.assertEqual(channels["40.1"]["state"], "unavailable")  # DRM
        self.assertEqual(channels["6.1"]["id"], "ota:6-1-waaa-hd")
        for channel in channels.values():
            for source in channel["sources"]:
                self.assertNotIn("stream_path", source)

    def test_adopt_twice_keeps_one_row_and_follows_a_moved_tuner(self) -> None:
        first = self._adopt()
        self.tuner.host = "10.0.0.41"
        self.service.drivers = drivers_for(self.tuner)
        second = self._adopt()
        self.assertEqual(first, second)
        self.assertEqual(store.get_tuner(self.db, first)["base_url"], "http://10.0.0.41")
        self.assertEqual(len(store.list_tuners(self.db)), 1)

    def test_adopt_refuses_public_and_silent_addresses(self) -> None:
        with self.assertRaises(AdoptError):
            self.service.adopt(self.db, address="203.0.113.9")
        silent = LiveOtaService(
            drivers={k: v for k, v in drivers_for(self.tuner).items() if k == "m3u"}, run_async=False
        )
        with self.assertRaises(AdoptError):
            silent.adopt(self.db, address="10.0.0.99")

    def test_scan_marks_missing_and_keeps_owner_edits(self) -> None:
        tuner_id = self._adopt()
        channel = self._by_number()["6.1"]
        store.patch_channels(self.db, [{"id": channel["id"], "name": "Local Six", "enabled": False}])
        self.tuner.scan_lineup = [row for row in self.tuner.lineup if row["GuideNumber"] != "10.1"]
        job = self.service.start_scan(self.db, tuner_id, data_dir=self.data_dir)
        self.assertFalse(job.in_progress)
        self.assertEqual(job.error, "")
        self.assertEqual(self.tuner.scans_started, 1)
        self.assertEqual(job.merged["missing"], 1)
        channels = self._by_number()
        self.assertEqual(channels["10.1"]["state"], "missing")
        self.assertEqual(channels["6.1"]["name"], "Local Six")
        self.assertFalse(channels["6.1"]["enabled"])
        self.assertEqual(sorted(channels["6.1"]["edited_fields"]), ["enabled", "name"])
        self.assertIsNotNone(store.get_tuner(self.db, tuner_id)["last_scan_at"])
        viewer_ids = {c["id"] for c in store.list_channels(self.db, viewer=True)}
        self.assertNotIn(channels["10.1"]["id"], viewer_ids)
        self.assertNotIn(channels["6.1"]["id"], viewer_ids)

    def test_second_tuner_attaches_to_the_same_channel(self) -> None:
        first = self._adopt()
        other = FakeTuner(host="10.0.0.42", lineup=[dict(r) for r in self.tuner.lineup[:1]])
        other_driver = HdHomeRunDriver(fake_client_factory(other))
        info = other_driver.probe(other.base_url)
        info.device_id = "OTHERDEV"
        second = store.adopt_tuner(self.db, info, data_dir=self.data_dir)
        store.merge_lineup(self.db, second, other_driver.lineup(info))
        channel = self._by_number()["6.1"]
        self.assertEqual([s["tuner_id"] for s in channel["sources"]], [first, second])
        store.delete_tuner(self.db, first)
        channels = self._by_number()
        self.assertEqual([s["tuner_id"] for s in channels["6.1"]["sources"]], [second])
        self.assertNotIn("10.1", channels)

    def test_patch_rules(self) -> None:
        self._adopt()
        channels = self._by_number()
        with self.assertRaises(store.LineupError):
            store.patch_channels(self.db, [{"id": "ota:nope", "enabled": True}])
        with self.assertRaises(store.LineupError):
            store.patch_channels(self.db, [{"id": channels["35.1"]["id"], "enabled": True}])
        with self.assertRaises(store.LineupError):
            store.patch_channels(self.db, [{"id": channels["6.1"]["id"], "name": "  "}])
        store.patch_channels(self.db, [{"id": channels["6.2"]["id"], "display_number": "106", "enabled": True}])
        moved = {c["id"]: c for c in store.list_channels(self.db)}[channels["6.2"]["id"]]
        self.assertEqual(moved["display_number"], "106")
        self.assertEqual(moved["sort_key"], [106, 0])
        self.assertTrue(moved["enabled"])

    def test_m3u_public_entries_are_unavailable(self) -> None:
        result = self.service.adopt(
            self.db, driver="m3u", lineup_url="http://10.0.0.50/playlist.m3u", data_dir=self.data_dir
        )
        self.assertEqual(result["tuner"]["driver"], "m3u")
        by_number = self._by_number()
        self.assertEqual(by_number["9.1"]["state"], "unavailable")
        self.assertEqual(by_number["6.1"]["state"], "ok")

    def test_scan_refused_for_sources_without_scan(self) -> None:
        emulator = FakeTuner(emulator=True)
        service = LiveOtaService(drivers=drivers_for(emulator), sleep=lambda _s: None, run_async=False)
        tuner_id = str(service.adopt(self.db, address=emulator.host)["tuner"]["id"])
        with self.assertRaises(DriverError):
            service.start_scan(self.db, tuner_id)


def _reply(device_id: int) -> bytes:
    body = bytes([0x02, 0x04]) + struct.pack(">I", device_id)
    packet = struct.pack(">HH", 0x0003, len(body)) + body
    return packet + struct.pack("<I", zlib.crc32(packet) & 0xFFFFFFFF)


class DiscoveryTests(unittest.TestCase):
    def test_reply_parsing(self) -> None:
        self.assertEqual(parse_hdhr_reply(_reply(0x10A0B0C4)), "10A0B0C4")
        corrupt = bytearray(_reply(0x10A0B0C4))
        corrupt[-1] ^= 0xFF
        self.assertIsNone(parse_hdhr_reply(bytes(corrupt)))
        self.assertIsNone(parse_hdhr_reply(b"\x00\x02\x00\x00"))

    def _discovery(self, clock):
        tuner = FakeTuner(host="192.168.7.40")
        app = make_app(tuner)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host != "192.168.7.40":
                raise httpx.ConnectTimeout("nobody home", request=request)
            with TestClient(app) as client:
                upstream = client.get(request.url.path)
            return httpx.Response(upstream.status_code, content=upstream.content, headers=upstream.headers)

        return Discovery(
            client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)),
            broadcast=lambda: {"192.168.7.40": REAL_DEVICE_ID},
            ssdp=lambda: ["192.168.7.40"],
            interfaces=lambda: ["172.17.0.4/16"],
            clock=clock,
        )

    def test_methods_merge_by_device_id(self) -> None:
        now = [1000.0]
        discovery = self._discovery(lambda: now[0])
        job = discovery.start(["broadcast", "ssdp", "sweep"], ["192.168.7.32/28"], run_async=False)
        data = job.as_dict()
        self.assertFalse(data["running"])
        self.assertEqual(len(data["devices"]), 1)
        device = data["devices"][0]
        self.assertEqual(device["device_id"], REAL_DEVICE_ID)
        self.assertEqual(device["kind"], "hdhomerun")
        self.assertEqual(sorted(device["methods"]), ["broadcast", "ssdp", "sweep"])
        self.assertEqual(data["progress"]["done"], 14)

    def test_rate_limit_and_bridge_note(self) -> None:
        now = [1000.0]
        discovery = self._discovery(lambda: now[0])
        job = discovery.start(["sweep", "cloud"], [], run_async=False)
        self.assertNotIn("cloud", job.methods)
        self.assertTrue(job.notes)  # bridge mode: asks for a range
        with self.assertRaises(DiscoveryBusy):
            discovery.start(["broadcast"], [], run_async=False)
        now[0] += 61
        discovery.start(["broadcast"], [], run_async=False)


class SettingsTests(unittest.TestCase):
    def test_clamps(self) -> None:
        clamped = LiveOtaSettings(
            max_concurrent_streams=0,
            remote_default_quality="ultra",
            lan_cidrs=["192.168.0.0/16", "junk"],
            idle_stop_seconds="5",  # type: ignore[arg-type]
        )
        self.assertEqual(clamped.max_concurrent_streams, 1)
        self.assertEqual(clamped.remote_default_quality, "medium")
        self.assertEqual(clamped.lan_cidrs, ["192.168.0.0/16"])
        self.assertEqual(clamped.idle_stop_seconds, 10)

    def test_settings_round_trip(self) -> None:
        settings = Settings.from_mapping({"live_ota": {"max_concurrent_streams": 3}, "features": {"live_ota_enabled": True}})
        self.assertEqual(settings.live_ota.max_concurrent_streams, 3)
        self.assertTrue(settings.features.live_ota_enabled)
        self.assertFalse(Settings().features.live_ota_enabled)


class RouteTests(unittest.TestCase):
    def setUp(self) -> None:
        import importlib
        import os

        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

        self._tmp = tempfile.TemporaryDirectory()
        self._env = {
            "DATA_DIR": self._tmp.name,
            "PROJECTIONIST_SKIP_DOTENV": "1",
            "LLM_PROVIDER": "ollama",
            "PROJECTIONIST_SESSION_SECRET": "test-live-ota-secret",
            "PROJECTIONIST_SETUP_STATE": "active",
        }
        os.environ.update(self._env)
        from projectionist.web.jobs import reset_job_manager_for_tests

        clear_session_secret_cache()
        clear_rate_limits()
        reset_job_manager_for_tests()  # it caches the previous test's database
        import projectionist.web.app as app_mod

        self.app_mod = importlib.reload(app_mod)
        self.client = TestClient(self.app_mod.app)
        self.tuner = FakeTuner()
        import projectionist.live_ota.service as service_mod

        self.service_mod = service_mod
        service_mod._SERVICE = LiveOtaService(drivers=drivers_for(self.tuner), sleep=lambda _s: None, run_async=False)

    def tearDown(self) -> None:
        import os

        self.service_mod._SERVICE = None
        for key in self._env:
            os.environ.pop(key, None)
        self._tmp.cleanup()

    def _enable(self, on: bool = True) -> None:
        path = Path(self._tmp.name) / "settings.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        data.setdefault("features", {})["live_ota_enabled"] = on
        path.write_text(json.dumps(data))

    def test_health_and_tuner_strip(self) -> None:
        import projectionist.live_ota.health as health_mod

        self.assertEqual(self.client.get("/api/live/tuners").json(), {"strip": None})
        self._enable()
        self.assertEqual(self.client.get("/api/admin/live-ota/health").json()["tuners"], {})
        self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})
        health_mod._MONITOR = health_mod.TunerHealthMonitor(
            db_factory=self.app_mod._db,
            settings_factory=self.app_mod._settings,
            drivers=drivers_for(self.tuner),
            data_dir=Path(self._tmp.name),
        )
        try:
            self.tuner.in_use["tuner0"] = "6.1"
            health = self.client.get("/api/admin/live-ota/health").json()
            (tuner_id, row), = health["tuners"].items()
            self.assertTrue(row["online"])
            self.assertTrue(row["slots"][0]["in_use"])
            check = self.client.post(f"/api/admin/live-ota/tuners/{tuner_id}/check").json()
            self.assertTrue(check["online"])
            strip = self.client.get("/api/live/tuners").json()["strip"]
            self.assertEqual(strip["tuners"][0]["state"], "active")
            self.assertEqual(strip["tuners"][0]["detail"], "1 of 2 · 6.1")
            self.assertIn("epg", strip)
            self.assertNotIn("user", str(strip))
        finally:
            health_mod._MONITOR = None

    def test_logo_upload_and_cached_serving(self) -> None:
        self._enable()
        self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})
        channel = self.client.get("/api/admin/live-ota/channels").json()["channels"][0]
        self.assertIsNone(channel["logo_src"])
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
        bad = self.client.post(
            f"/api/admin/live-ota/channels/{channel['id']}/logo", files={"file": ("x.svg", b"<svg/>", "image/svg+xml")}
        )
        self.assertEqual(bad.status_code, 400)
        up = self.client.post(f"/api/admin/live-ota/channels/{channel['id']}/logo", files={"file": ("l.png", png, "image/png")})
        self.assertEqual(up.status_code, 200, up.text)
        served = self.client.get(up.json()["logo_src"])
        self.assertEqual(served.status_code, 200)
        self.assertEqual(served.content, png)
        self.assertEqual(served.headers["content-type"], "image/png")
        again = self.client.get("/api/admin/live-ota/channels").json()["channels"][0]
        self.assertTrue(again["logo_uploaded"])
        self.assertIn("logo_url", again["edited_fields"])

    def test_streams_panel_fields(self) -> None:
        self._enable()
        data = self.client.get("/api/admin/live-ota/streams").json()
        self.assertEqual(data["max_encoders"], 2)
        self.assertEqual(data["profile"], "balanced")
        self.client.patch("/api/admin/live-ota/settings", json={"profile": "full_motion"})
        self.assertEqual(self.client.get("/api/admin/live-ota/streams").json()["profile"], "full_motion")

    def test_off_by_default_then_adopt_list_and_edit(self) -> None:
        self.assertEqual(self.client.get("/api/admin/live-ota/tuners").status_code, 404)
        self._enable()
        response = self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["tuner"]["has_secret"])
        self.assertNotIn("fake-device-auth", response.text)
        tuners = self.client.get("/api/admin/live-ota/tuners").json()["tuners"]
        self.assertEqual(len(tuners), 1)
        lineup = self.client.get("/api/admin/live-ota/channels").json()
        self.assertEqual(lineup["counts"]["unavailable"], 2)
        self.assertNotIn("auto/v", json.dumps(lineup))
        first = lineup["channels"][0]["id"]
        patched = self.client.patch("/api/admin/live-ota/channels", json=[{"id": first, "name": "Renamed"}])
        self.assertEqual(patched.json()["changed"], 1)
        refused = self.client.post("/api/admin/live-ota/tuners", json={"address": "203.0.113.9"})
        self.assertEqual(refused.status_code, 400)
        settings = self.client.patch("/api/admin/live-ota/settings", json={"max_concurrent_streams": 3})
        self.assertEqual(settings.json()["live_ota"]["max_concurrent_streams"], 3)


    def test_settings_save_turns_antenna_on_and_keeps_it(self) -> None:
        def put(features_patch, drop_flag=False):
            body = self.client.get("/api/settings").json()
            features = dict(body.get("features") or {})
            features.pop("live_ota_enabled", None) if drop_flag else None
            features.update(features_patch)
            body["features"] = features
            response = self.client.put("/api/settings", json=body)
            self.assertEqual(response.status_code, 200, response.text)

        put({"live_ota_enabled": True})
        self.assertEqual(self.client.get("/api/admin/live-ota/tuners").status_code, 200)
        # An older client saves settings without knowing the switch: Antenna stays on.
        put({}, drop_flag=True)
        self.assertEqual(self.client.get("/api/admin/live-ota/tuners").status_code, 200)
        put({"live_ota_enabled": False})
        self.assertEqual(self.client.get("/api/admin/live-ota/tuners").status_code, 404)

    def test_put_settings_keeps_live_ota_youth_unrated(self) -> None:
        self._enable()
        saved = self.client.patch("/api/admin/live-ota/settings", json={"youth_unrated": "block"})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["live_ota"]["youth_unrated"], "block")
        body = self.client.get("/api/settings").json()
        response = self.client.put("/api/settings", json=body)
        self.assertEqual(response.status_code, 200, response.text)
        kept = self.client.get("/api/admin/live-ota/settings").json()["live_ota"]
        self.assertEqual(kept["youth_unrated"], "block")
        body = self.client.get("/api/settings").json()
        features = dict(body.get("features") or {})
        features["live_ota_enabled"] = False
        body["features"] = features
        self.client.put("/api/settings", json=body)
        still = self.client.get("/api/admin/live-ota/settings")
        self.assertEqual(still.status_code, 200, still.text)
        self.assertEqual(still.json()["live_ota"]["youth_unrated"], "block")
        patched = self.client.patch("/api/admin/live-ota/settings", json={"youth_unrated": "allow"})
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertEqual(patched.json()["live_ota"]["youth_unrated"], "allow")

    def test_blended_guide_and_sources(self) -> None:
        self.assertEqual(self.client.get("/api/live/sources").json()["sources"], [])
        self._enable()
        self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})
        sources = self.client.get("/api/live/sources").json()["sources"]
        ota = next(s for s in sources if s["id"] == "ota")
        self.assertEqual(ota["icon"], "settings_input_antenna")
        self.assertGreater(ota["channel_count"], 0)
        guide = self.client.get("/api/live-channels/guide?hours=3").json()
        self.assertTrue(guide["enabled"])
        self.assertIn("ota", guide["sources"])
        row = guide["channels"][0]
        self.assertEqual(row["source"], "ota")
        self.assertIsInstance(row["number"], int)
        self.assertEqual(row["programs"][0]["title"], "Live broadcast")
        only_stations = self.client.get("/api/live-channels/guide?sources=projectionist").json()
        self.assertEqual(only_stations["channels"], [])
        on_now = self.client.get("/api/live-channels/on-now?sources=ota").json()
        self.assertEqual(on_now["count"], len(on_now["channels"]))
        self.assertNotIn("programs", on_now["channels"][0])
        admin = self.client.get("/api/admin/live-ota/channels").json()
        self.assertEqual(admin["number_clashes"], [])
        self.assertEqual(admin["counts"]["no_guide"], admin["counts"]["total"])
        self.assertIsNone(admin["channels"][0]["guide"])
        # PSIP rows for the first channel's number give it a guide.
        import time as _time

        from projectionist.web import live_ota_routes

        number = admin["channels"][0]["display_number"]
        with live_ota_routes._db().connect() as conn:
            conn.execute(
                "INSERT INTO ota_programs (provider_id, guide_channel_id, start, stop, title) VALUES (?,?,?,?,?)",
                ("psip", f"psip:{number}", _time.time() - 60, _time.time() + 3600, "[Program]"),
            )
            conn.commit()
        admin = self.client.get("/api/admin/live-ota/channels").json()
        self.assertEqual(admin["channels"][0]["guide"]["via"], "psip")
        self.assertEqual(admin["counts"]["no_guide"], admin["counts"]["total"] - 1)

    def test_psip_sweep_now_and_status(self) -> None:
        import threading
        import time

        import projectionist.live_ota.sweep as sweep_mod

        self.assertEqual(self.client.post("/api/admin/live-ota/psip/sweep").status_code, 404)
        self._enable()
        self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})
        done = threading.Event()
        reads: list = []

        def read(url, cancel, dwell):
            reads.append(url)
            return None

        sweep_mod._SWEEPER = sweep_mod.PsipSweeper(
            data_dir=Path(self._tmp.name),
            db_factory=self.app_mod._db,
            settings_factory=self.app_mod._settings,
            hub_factory=lambda: type("Hub", (), {"begin_sweep": lambda s, t: threading.Event(), "end_sweep": lambda s, t: done.set()})(),
            read=read,
        )
        try:
            started = self.client.post("/api/admin/live-ota/psip/sweep")
            self.assertEqual(started.status_code, 200, started.text)
            deadline = time.time() + 5
            while sweep_mod._SWEEPER.state.last_sweep_at == 0 and time.time() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(reads), 35)
            self.assertTrue(all(":5004/auto/ch" in u for u in reads))
            status = self.client.get("/api/admin/live-ota/streams").json()["psip_sweep"]
            self.assertEqual(status["last_result"]["frequencies"], 35)
            self.assertFalse(status["running"])
        finally:
            sweep_mod._SWEEPER = None

    def test_tune_routes_ota_through_the_hub(self) -> None:
        import projectionist.live_ota.hub as hub_mod

        sys.path.insert(0, str(Path(__file__).parent))
        from test_live_ota_hub import FakeEncoder, FakeReader

        hub_mod._HUB = hub_mod.StreamHub(
            Path(self._tmp.name) / "live_ota" / "sessions",
            open_source=FakeReader,
            spawn_encoder=FakeEncoder,
            sleep=lambda _s: None,
            start_threads=False,
        )
        try:
            self._enable()
            self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})
            channel = self.client.get("/api/admin/live-ota/channels").json()["channels"][0]["id"]
            tuned = self.client.post("/api/live-channels/tune", json={"channel_id": channel})
            self.assertEqual(tuned.status_code, 200, tuned.text)
            body = tuned.json()
            self.assertEqual(body["source"], "ota")
            self.assertTrue(body["stream_url"].startswith(f"/api/live-ota/streams/{body['session_id']}/"))
            self.assertNotIn("auto/v", tuned.text)
            playlist = self.client.get(body["stream_url"])
            self.assertEqual(playlist.status_code, 200)
            self.assertIn("no-store", playlist.headers["cache-control"])
            wrong = body["stream_url"].replace(body["token"], "nope")
            self.assertEqual(self.client.get(wrong).status_code, 404)
            streams = self.client.get("/api/admin/live-ota/streams").json()
            self.assertEqual(streams["encoders"], 1)
            subs = self.client.get(f"/api/live-channels/channels/{channel}/subtitles").json()
            self.assertTrue(subs["embedded_cea608"])
            left = self.client.post(
                f"/api/live-ota/streams/{body['session_id']}/leave", json={"token": body["token"]}
            )
            self.assertTrue(left.json()["left"])
            self.assertEqual(self.client.get(body["stream_url"]).status_code, 404)
            self._enable(False)
            off = self.client.post("/api/live-channels/tune", json={"channel_id": channel})
            self.assertEqual(off.status_code, 404)
        finally:
            hub_mod._HUB = None


if __name__ == "__main__":
    unittest.main()
