"""Live Antenna phase 2: guide providers, matching, refresh, ratings and the youth gate.

Every outside service is faked: XMLTV and the HDHomeRun guide through an httpx
MockTransport, Schedules Direct through a recorded-shape fake. Call signs are made up.
"""

from __future__ import annotations

import gzip
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional

import httpx

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from fake_hdhomerun import FakeTuner  # noqa: E402
from test_live_ota import drivers_for  # noqa: E402

from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota import guide_store, matching, providers  # noqa: E402
from projectionist.live_ota.guide import antenna_rows  # noqa: E402
from projectionist.live_ota.service import LiveOtaService  # noqa: E402
from projectionist.live_ota.xmltv import (  # noqa: E402
    GuideChannel,
    GuideProgramme,
    XmltvError,
    channel_number,
    iter_xmltv,
    parse_xmltv_time,
)

DAY = 86400.0


def _stamp(epoch: float) -> str:
    return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(epoch))


def xmltv_document(
    now: float,
    *,
    days: int = 8,
    channels: Optional[List[Dict[str, object]]] = None,
    rating: str = "TV-PG",
    icon: str = "https://images.example.org/show.jpg",
) -> bytes:
    """An XMLTV file with hourly programmes from an hour ago for ``days`` days."""
    channels = channels or [
        {"id": "waaa.example", "names": ["6.1", "WAAA", "WAAA-HD"]},
        {"id": "waaa2.example", "names": ["6.2 WAAA-SD", "WAAA"]},
        {"id": "wbbb.example", "names": ["10.1", "WBBB"]},
        {"id": "far.example", "names": ["44.1", "KZZZ"]},
    ]
    start = now - (now % 3600) - 3600
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="test">']
    for ch in channels:
        names = "".join(f"<display-name>{n}</display-name>" for n in ch["names"])  # type: ignore[union-attr]
        parts.append(f'<channel id="{ch["id"]}">{names}<icon src="https://images.example.org/{ch["id"]}.png"/></channel>')
    for ch in channels:
        for hour in range(days * 24):
            s = start + hour * 3600
            parts.append(
                f'<programme start="{_stamp(s)}" stop="{_stamp(s + 3600)}" channel="{ch["id"]}">'
                f"<title>Show {hour}</title><sub-title>Part {hour}</sub-title><desc>About {hour}.</desc>"
                f'<category>News</category><episode-num system="onscreen">S1E{hour}</episode-num>'
                f'<episode-num system="xmltv_ns">0.{hour}.</episode-num>'
                f'<icon src="{icon}"/><rating system="VCHIP"><value>{rating}</value></rating><new/>'
                "</programme>"
            )
    parts.append("</tv>")
    return "".join(parts).encode("utf-8")


class XmltvTests(unittest.TestCase):
    def test_parses_channels_and_programmes(self) -> None:
        events = list(iter_xmltv(io.BytesIO(xmltv_document(1_800_000_000.0, days=1))))
        channels = [e for e in events if isinstance(e, GuideChannel)]
        programmes = [e for e in events if isinstance(e, GuideProgramme)]
        self.assertEqual(len(channels), 4)
        self.assertEqual(channels[0].display_names, ["6.1", "WAAA", "WAAA-HD"])
        self.assertTrue(channels[0].icon_url.endswith("waaa.example.png"))
        self.assertEqual(len(programmes), 4 * 24)
        first = programmes[0]
        self.assertEqual(first.title, "Show 0")
        self.assertEqual(first.subtitle, "Part 0")
        self.assertEqual(first.rating, "TV-PG")
        self.assertEqual(first.rating_system, "VCHIP")
        self.assertEqual(first.episode_onscreen, "S1E0")
        self.assertEqual(first.episode_ns, "0.0.")
        self.assertEqual(first.categories, ["News"])
        self.assertTrue(first.is_new)
        self.assertEqual(first.stop - first.start, 3600)

    def test_gzip(self) -> None:
        raw = xmltv_document(1_800_000_000.0, days=1)
        events = list(iter_xmltv(io.BytesIO(gzip.compress(raw))))
        self.assertEqual(sum(isinstance(e, GuideProgramme) for e in events), 96)

    def test_dates(self) -> None:
        self.assertEqual(parse_xmltv_time("20261210180000 +0000"), parse_xmltv_time("20261210130000 -0500"))
        self.assertEqual(parse_xmltv_time("202612101800"), parse_xmltv_time("20261210180000 +0000"))
        self.assertIsNone(parse_xmltv_time("tomorrow"))
        self.assertIsNone(parse_xmltv_time("20261340180000"))

    def test_bad_dates_skipped_and_missing_stop_filled(self) -> None:
        doc = (
            b'<tv><programme start="nonsense" channel="a"><title>Bad</title></programme>'
            b'<programme start="20261210180000 +0000" channel="a"><title>One</title></programme>'
            b'<programme start="20261210190000 +0000" channel="a"><title>Two</title></programme></tv>'
        )
        programmes = [e for e in iter_xmltv(io.BytesIO(doc)) if isinstance(e, GuideProgramme)]
        self.assertEqual([p.title for p in programmes], ["One", "Two"])
        filled = guide_store._fill_stops(programmes)
        self.assertEqual(filled[0].stop, filled[1].start)
        self.assertEqual(filled[1].stop - filled[1].start, guide_store.DEFAULT_SLOT_S)

    def test_xxe_and_entities_refused(self) -> None:
        xxe = b'<?xml version="1.0"?><!DOCTYPE tv [<!ENTITY x SYSTEM "file:///etc/passwd">]><tv><channel id="a"><display-name>&x;</display-name></channel></tv>'
        with self.assertRaises(XmltvError):
            list(iter_xmltv(io.BytesIO(xxe)))
        bomb = b'<?xml version="1.0"?><!DOCTYPE tv [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]><tv>&b;</tv>'
        with self.assertRaises(XmltvError):
            list(iter_xmltv(io.BytesIO(bomb)))

    def test_size_time_and_garbage_caps(self) -> None:
        raw = xmltv_document(1_800_000_000.0, days=2)
        with self.assertRaises(XmltvError):
            list(iter_xmltv(io.BytesIO(raw), max_bytes=1000))
        # A gzip bomb is measured after decompression.
        with self.assertRaises(XmltvError):
            list(iter_xmltv(io.BytesIO(gzip.compress(b"<tv>" + b" " * 5_000_000 + b"</tv>")), max_bytes=1_000_000))
        ticks = iter([0.0, 0.0, 100.0, 100.0, 100.0])
        with self.assertRaises(XmltvError):
            list(iter_xmltv(io.BytesIO(raw), max_seconds=1, clock=lambda: next(ticks, 100.0)))
        with self.assertRaises(XmltvError):
            list(iter_xmltv(io.BytesIO(b"<tv><programme")))

    def test_channel_number_and_callsign(self) -> None:
        self.assertEqual(channel_number(["WAAA", "6.1"]), "6.1")
        self.assertEqual(channel_number(["6-1"]), "6.1")
        self.assertEqual(channel_number(["10.1 WBBB"]), "10.1")
        self.assertEqual(channel_number(["106"]), "106")
        self.assertEqual(channel_number(["Shop"]), "")
        self.assertEqual(guide_store.callsign_from(["6.1", "WAAA-HD"]), "WAAA")
        self.assertEqual(guide_store.callsign_from(["KBBB-LD"]), "KBBB")
        self.assertEqual(guide_store.callsign_from(["Shopping"]), "")


class _Base(unittest.TestCase):
    NOW = 0.0

    def setUp(self) -> None:
        self.NOW = time.time()  # per test: a class-level value goes stale across an hour boundary
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "ota.db")
        self.tuner = FakeTuner()
        service = LiveOtaService(drivers=drivers_for(self.tuner), sleep=lambda _s: None, run_async=False)
        service.adopt(self.db, address=self.tuner.host, data_dir=self.data_dir)
        self.requests: List[httpx.Request] = []
        self.documents: Dict[str, httpx.Response] = {}
        self._old = (providers.client_factory, providers.schedules_direct_factory, providers.device_auth_reader)
        providers.client_factory = lambda: httpx.Client(transport=httpx.MockTransport(self._handle))
        providers.device_auth_reader = lambda _tuner: "fresh-device-auth"

    def tearDown(self) -> None:
        providers.client_factory, providers.schedules_direct_factory, providers.device_auth_reader = self._old
        self._tmp.cleanup()

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = f"{request.url.host}{request.url.path}"
        return self.documents.get(key) or httpx.Response(404)

    def channels(self) -> Dict[str, Dict[str, object]]:
        from projectionist.live_ota import store

        return {str(c["display_number"]): c for c in store.list_channels(self.db)}


class MatchingTests(_Base):
    def _catalog(self, names: List[List[str]]) -> None:
        self.db.run_write(
            lambda: _insert_provider(self.db, "xmltv_url:a", 40), label="test provider"
        )
        guide_store.save_guide_channels(
            self.db, "xmltv_url:a", [GuideChannel(id=f"g{i}", display_names=n) for i, n in enumerate(names)]
        )

    def test_rules_in_order(self) -> None:
        self._catalog([["6.1", "WAAA"], ["6.2", "WAAA"], ["10.1"], ["WBBB-DT"], ["35.1", "WCCC"], ["35.1", "WXYZ"]])
        counts = matching.run_matching(self.db)
        ch = self.channels()
        found = {n: (c["guide_channel_id"], c["match_method"]) for n, c in ch.items()}
        self.assertEqual(found["6.1"], ("g0", "number_callsign"))
        self.assertEqual(found["6.2"], ("g1", "number_callsign"))
        self.assertEqual(found["10.1"], ("g2", "number"))  # one guide channel with 10.1
        self.assertEqual(found["35.1"], ("g4", "number_callsign"))  # two 35.1s: the call sign decides
        self.assertEqual(found["10.4"], (None, None))
        self.assertGreaterEqual(counts["matched"], 3)

    def test_callsign_only_is_a_suggestion_and_manual_wins(self) -> None:
        self._catalog([["WBBB-DT"], ["6.2", "KQQQ"]])
        matching.run_matching(self.db)
        ch = self.channels()
        self.assertEqual(ch["10.1"]["match_method"], "callsign")
        self.assertIsNone(ch["6.2"]["guide_channel_id"], "a number with a different call sign is not a match")
        # The owner says 10.1 has no guide from this source; matching never undoes it.
        matching.set_manual_match(self.db, str(ch["10.1"]["id"]), "xmltv_url:a", None)
        matching.run_matching(self.db)
        self.assertIsNone(self.channels()["10.1"]["guide_channel_id"])
        matching.set_manual_match(self.db, str(ch["6.2"]["id"]), "xmltv_url:a", "g1")
        matching.run_matching(self.db)
        self.assertEqual(self.channels()["6.2"]["match_method"], "manual")
        with self.assertRaises(matching.MatchError):
            matching.set_manual_match(self.db, str(ch["6.2"]["id"]), "xmltv_url:a", "nope")
        matching.clear_manual_match(self.db, str(ch["10.1"]["id"]), "xmltv_url:a")
        self.assertEqual(self.channels()["10.1"]["match_method"], "callsign")


def _insert_provider(db, provider_id: str, priority: int, kind: str = "xmltv_url") -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO ota_guide_providers (id, kind, name, priority) VALUES (?, ?, ?, ?)",
            (provider_id, kind, provider_id, priority),
        )
        conn.commit()


class ProviderRefreshTests(_Base):
    def test_xmltv_url_gives_a_week_for_every_enabled_channel(self) -> None:
        self.documents["guide.example.lan/guide.xml.gz"] = httpx.Response(
            200, content=gzip.compress(xmltv_document(self.NOW))
        )
        pid = providers.create_provider(
            self.db, "xmltv_url", config={"url": "http://guide.example.lan/guide.xml.gz", "username": "u"}, secret="pw", data_dir=self.data_dir
        )
        result = providers.refresh_all(self.db, data_dir=self.data_dir)
        self.assertEqual(result["results"][0]["status"], "ok", result)
        self.assertIn("Authorization", self.requests[0].headers)  # basic auth from the encrypted secret
        # Only matched channels' programmes are kept (44.1 is not in the lineup).
        with self.db.connect() as conn:
            kept = {r[0] for r in conn.execute("SELECT DISTINCT guide_channel_id FROM ota_programs WHERE provider_id = ?", (pid,))}
        self.assertEqual(kept, {"waaa.example", "waaa2.example", "wbbb.example"})
        # The gate: turn on 6.1, 6.2, 10.1 only (the guide covers them), and check 7 days.
        from projectionist.live_ota import store

        edits = [{"id": c["id"], "enabled": c["display_number"] in {"6.1", "6.2", "10.1"}} for c in store.list_channels(self.db) if c["state"] == "ok"]
        store.patch_channels(self.db, edits)
        summary = providers.coverage_summary(self.db)
        self.assertEqual(summary["enabled_channels"], 3)
        self.assertEqual(summary["full_week"], 3, summary)
        row = next(r for r in antenna_rows(self.db, include_programs=True, window_seconds=6 * 3600) if r["number_display"] == "6.1")
        self.assertTrue(row["has_guide"])
        self.assertEqual(row["now"]["content_rating"], "TV-PG")
        self.assertTrue(row["now"]["art_url"].startswith(f"/api/live-ota/art/{pid.replace(':', '%3A')}/waaa.example/"))
        self.assertEqual(row["now"]["episode_title"], row["now"]["episode_title"])
        public = providers.public_provider(providers.get_provider(self.db, pid))
        self.assertTrue(public["has_secret"])
        self.assertNotIn("pw", json.dumps(public))
        self.assertEqual(public["outside_host"], "guide.example.lan")

    def test_failed_refresh_keeps_the_last_good_guide(self) -> None:
        self.documents["guide.example.lan/guide.xml"] = httpx.Response(200, content=xmltv_document(self.NOW, days=2))
        pid = providers.create_provider(self.db, "xmltv_url", config={"url": "http://guide.example.lan/guide.xml"})
        providers.refresh_all(self.db, data_dir=self.data_dir)
        with self.db.connect() as conn:
            before = conn.execute("SELECT COUNT(*) FROM ota_programs WHERE provider_id = ?", (pid,)).fetchone()[0]
        self.assertGreater(before, 0)
        self.documents["guide.example.lan/guide.xml"] = httpx.Response(200, content=b"<tv><programme")
        result = providers.refresh_all(self.db, data_dir=self.data_dir)
        self.assertEqual(result["results"][0]["status"], "failed")
        self.documents["guide.example.lan/guide.xml"] = httpx.Response(500)
        providers.refresh_all(self.db, data_dir=self.data_dir)
        row = providers.get_provider(self.db, pid)
        self.assertEqual(row["last_status"], "failed")
        self.assertIn("500", row["last_error"])
        with self.db.connect() as conn:
            after = conn.execute("SELECT COUNT(*) FROM ota_programs WHERE provider_id = ?", (pid,)).fetchone()[0]
        self.assertEqual(after, before)

    def test_xmltv_file_and_path_guard(self) -> None:
        relative = providers.save_upload(self.data_dir, "xmltv_file:abc", iter([xmltv_document(self.NOW, days=1)]))
        pid = providers.create_provider(self.db, "xmltv_file", config={"path": relative}, provider_id="xmltv_file:abc")
        result = providers.refresh_all(self.db, data_dir=self.data_dir, provider_id=pid)
        self.assertEqual(result["results"][0]["status"], "ok", result)
        self.assertIsNone(providers._file_path(self.data_dir, "../outside.xml"))
        bad = providers.create_provider(self.db, "xmltv_file", config={"path": "../../etc/passwd"})
        self.assertEqual(providers.refresh_all(self.db, data_dir=self.data_dir, provider_id=bad)["results"][0]["status"], "failed")
        with self.assertRaises(providers.ProviderError):
            providers.save_upload(self.data_dir, "x", iter([b"x" * (providers.MAX_UPLOAD_BYTES + 1)]))
        self.assertTrue(providers.delete_provider(self.db, pid, data_dir=self.data_dir))
        self.assertFalse((self.data_dir / relative).exists())

    def test_hdhomerun_guide_entitlement_and_rhythm(self) -> None:
        self.assertTrue(providers.hdhomerun_available(self.db))
        self.documents["api.hdhomerun.com/api/xmltv"] = httpx.Response(403)
        pid = providers.create_provider(self.db, "hdhomerun")
        result = providers.refresh_all(self.db, data_dir=self.data_dir)
        self.assertEqual(result["results"][0]["status"], "not_entitled")
        self.assertIn("DeviceAuth=fresh-device-auth", str(self.requests[-1].url))
        self.assertNotIn("fresh-device-auth", providers.get_provider(self.db, pid)["last_error"] or "")
        # Entitled: two days of guide, then not due again for 20–28 hours.
        self.documents["api.hdhomerun.com/api/xmltv"] = httpx.Response(200, content=xmltv_document(self.NOW, days=2))
        result = providers.refresh_all(self.db, data_dir=self.data_dir)
        self.assertEqual(result["results"][0]["status"], "ok")
        next_at = providers._config(providers.get_provider(self.db, pid))["next_refresh_at"]
        self.assertGreaterEqual(next_at - self.NOW, providers.HDHR_MIN_GAP_S - 60)
        self.assertLessEqual(next_at - self.NOW, providers.HDHR_MAX_GAP_S + 60)
        calls = len(self.requests)
        self.assertEqual(providers.refresh_all(self.db, data_dir=self.data_dir)["results"], [])
        self.assertEqual(len(self.requests), calls)
        with self.assertRaises(providers.ProviderError):
            providers.create_provider(self.db, "hdhomerun")

    def test_m3u_source_guide_is_added_automatically(self) -> None:
        from projectionist.live_ota import store

        def add() -> None:
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT INTO ota_tuners (id, driver, name, base_url, epg_url, adopted_at) VALUES "
                    "('m1', 'm3u', 'Lineup', 'http://192.0.2.5', 'http://192.0.2.5/epg.xml', 0)"
                )
                conn.commit()

        self.db.run_write(add, label="test m3u")
        self.documents["192.0.2.5/epg.xml"] = httpx.Response(200, content=xmltv_document(self.NOW, days=1))
        providers.refresh_all(self.db, data_dir=self.data_dir)
        row = providers.get_provider(self.db, "m3u_epg:m1")
        self.assertEqual(row["last_status"], "ok")
        store.delete_tuner(self.db, "m1")
        providers.refresh_all(self.db, data_dir=self.data_dir)
        self.assertIsNone(providers.get_provider(self.db, "m3u_epg:m1"))

    def test_priority_and_disable(self) -> None:
        self.documents["a.example.lan/a.xml"] = httpx.Response(200, content=xmltv_document(self.NOW, days=1, rating="TV-G"))
        self.documents["b.example.lan/b.xml"] = httpx.Response(200, content=xmltv_document(self.NOW, days=1, rating="TV-MA"))
        a = providers.create_provider(self.db, "xmltv_url", config={"url": "http://a.example.lan/a.xml"}, priority=50)
        b = providers.create_provider(self.db, "xmltv_url", config={"url": "http://b.example.lan/b.xml"}, priority=10)
        providers.refresh_all(self.db, data_dir=self.data_dir)
        row = next(r for r in antenna_rows(self.db) if r["number_display"] == "6.1")
        self.assertEqual(row["now"]["content_rating"], "TV-MA")
        self.assertEqual(self.channels()["6.1"]["guide_provider_id"], b)
        providers.update_provider(self.db, b, enabled=False)
        row = next(r for r in antenna_rows(self.db) if r["number_display"] == "6.1")
        self.assertEqual(row["now"]["content_rating"], "TV-G")
        self.assertEqual(self.channels()["6.1"]["guide_provider_id"], a)
        providers.delete_provider(self.db, a)
        row = next(r for r in antenna_rows(self.db) if r["number_display"] == "6.1")
        self.assertFalse(row["has_guide"])


class FakeSchedulesDirect:
    """The response shapes of the Schedules Direct JSON API (20141201), served from memory."""

    def __init__(self, now: float, *, password_ok: str = "") -> None:
        self.now = now
        self.password_ok = password_ok
        self.calls: List[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.replace("/20141201", "")
        self.calls.append(f"{request.method} {path}")
        if path == "/token":
            body = json.loads(request.content)
            if self.password_ok and body["password"] != self.password_ok:
                return httpx.Response(400, json={"code": 4003, "message": "Invalid username or password."})
            return httpx.Response(200, json={"code": 0, "token": "sd-token"})
        if request.headers.get("token") != "sd-token":
            return httpx.Response(403, json={"code": 4006, "message": "Token expired."})
        if path == "/headends":
            return httpx.Response(200, json=[
                {"headend": "X", "transport": "Cable", "location": "Town", "lineups": [{"lineup": "USA-CABLE", "name": "Cable"}]},
                {"headend": "Y", "transport": "Antenna", "location": "Town", "lineups": [{"lineup": "USA-OTA-00000", "name": "Antenna"}]},
            ])
        if path == "/lineups" and request.method == "GET":
            return httpx.Response(200, json={"code": 0, "lineups": []})
        if path.startswith("/lineups/") and request.method == "PUT":
            return httpx.Response(200, json={"code": 0})
        if path == "/lineups/USA-OTA-00000":
            return httpx.Response(200, json={
                "map": [
                    {"stationID": "1001", "channel": "6.1", "atscMajor": 6, "atscMinor": 1},
                    {"stationID": "1002", "channel": "10.1", "atscMajor": 10, "atscMinor": 1},
                ],
                "stations": [
                    {"stationID": "1001", "callsign": "WAAA", "name": "WAAA", "affiliate": "ABC", "logo": {"URL": "https://img.example/1001.png"}},
                    {"stationID": "1002", "callsign": "WBBB", "name": "WBBB"},
                ],
            })
        if path == "/schedules":
            start = self.now - (self.now % 3600) - 3600
            out = []
            for entry in json.loads(request.content):
                programs = []
                for hour in range(14 * 24):
                    pid = f"EP{entry['stationID']}{hour % 3:04d}"
                    programs.append({
                        "programID": pid,
                        "airDateTime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start + hour * 3600)),
                        "duration": 3600,
                        "new": hour == 0,
                        "ratings": [{"body": "USA Parental Rating", "code": "TV14" if hour % 3 == 2 else "TVG"}],
                    })
                out.append({"stationID": entry["stationID"], "programs": programs})
            return httpx.Response(200, json=out)
        if path == "/programs":
            return httpx.Response(200, json=[
                {
                    "programID": pid,
                    "titles": [{"title120": f"Programme {pid[-1]}"}],
                    "episodeTitle150": "An episode",
                    "descriptions": {"description1000": [{"description": "What happens."}]},
                    "metadata": [{"Gracenote": {"season": 2, "episode": 5}}],
                    "genres": ["Drama"],
                }
                for pid in json.loads(request.content)
            ])
        if path == "/metadata/programs":
            return httpx.Response(200, json=[
                {"programID": root, "data": [{"uri": f"assets/{root}.jpg", "width": "960", "aspect": "16x9", "category": "Iconic", "tier": "Series"}]}
                for root in json.loads(request.content)
            ])
        if path.startswith("/image/"):
            return httpx.Response(200, content=b"\x89PNG\r\n\x1a\n" + b"0" * 32, headers={"content-type": "image/png"})
        return httpx.Response(404)


class SchedulesDirectTests(_Base):
    def _client_factory(self, fake: FakeSchedulesDirect):
        from projectionist.live_ota.schedules_direct import SchedulesDirect

        transport = httpx.MockTransport(fake.handler)
        providers.schedules_direct_factory = lambda user, secret: SchedulesDirect(
            user, secret, client_factory=lambda: httpx.Client(transport=transport)
        )

    def test_lineups_fetch_ratings_and_art(self) -> None:
        from projectionist.live_ota.schedules_direct import password_hash

        fake = FakeSchedulesDirect(self.NOW, password_ok=password_hash("right"))
        self._client_factory(fake)
        sd = providers._schedules_direct({"username": "u"}, password_hash("right"))
        self.assertEqual(sd.antenna_lineups("00000"), [{"lineup": "USA-OTA-00000", "name": "Antenna", "location": "Town"}])
        sd.add_lineup("USA-OTA-00000")
        self.assertIn("PUT /lineups/USA-OTA-00000", fake.calls)
        bad = providers._schedules_direct({"username": "u"}, password_hash("wrong"))
        with self.assertRaises(Exception) as caught:
            bad.antenna_lineups("00000")
        self.assertIn("Invalid username", str(caught.exception))

        pid = providers.create_provider(
            self.db, "schedules_direct", config={"username": "u", "lineup": "USA-OTA-00000"}, secret=password_hash("right"), data_dir=self.data_dir
        )
        result = providers.refresh_all(self.db, data_dir=self.data_dir)
        self.assertEqual(result["results"][0]["status"], "ok", result)
        ch = self.channels()
        self.assertEqual((ch["6.1"]["guide_provider_id"], ch["6.1"]["guide_channel_id"]), (pid, "1001"))
        self.assertEqual(ch["10.1"]["match_method"], "number_callsign")
        rows = {r["number_display"]: r for r in antenna_rows(self.db, include_programs=True, window_seconds=12 * 3600)}
        now = rows["6.1"]["now"]
        self.assertEqual(now["title"], "Programme 1")  # the schedule starts an hour back
        self.assertEqual(now["episode_onscreen"], "S2E5")
        self.assertEqual(now["content_rating"], "TV-G")
        self.assertTrue(now["art_url"])
        with self.db.connect() as conn:
            icon = conn.execute("SELECT icon_url FROM ota_programs WHERE provider_id = ? LIMIT 1", (pid,)).fetchone()[0]
        self.assertTrue(icon.startswith("sd:assets/EP"))
        self.assertGreaterEqual(providers.channel_coverage(self.db)[ch["6.1"]["id"]]["longest_until"], self.NOW + 13 * DAY)
        body, _ = sd.image("assets/EP10010000.jpg")
        self.assertTrue(body.startswith(b"\x89PNG"))


class YouthTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self.documents["guide.example.lan/g.xml"] = httpx.Response(200, content=xmltv_document(
            self.NOW, days=1, rating="TV-MA", channels=[{"id": "waaa.example", "names": ["6.1", "WAAA"]}]
        ))
        self.pid = providers.create_provider(self.db, "xmltv_url", config={"url": "http://guide.example.lan/g.xml"})
        providers.refresh_all(self.db, data_dir=self.data_dir)

    def _settings(self, unrated: str = "allow"):
        from projectionist.config_store import Settings

        return Settings.from_mapping({"live_ota": {"youth_unrated": unrated}, "youth": {"max_content_rating": "TV-PG"}, "features": {"live_ota_enabled": True}})

    def _tune(self, user, number: str, unrated: str = "allow"):
        import projectionist.live_ota.hub as hub_mod
        from test_live_ota_hub import FakeEncoder, FakeReader

        from projectionist.live_ota.antenna import tune_antenna

        hub = hub_mod.StreamHub(self.data_dir / "sessions", open_source=FakeReader, spawn_encoder=FakeEncoder, sleep=lambda _s: None, start_threads=False)
        channel = self.channels()[number]
        return tune_antenna(self.db, self._settings(unrated), user, str(channel["id"]), client_ip="192.0.2.9", data_dir=self.data_dir, hub=hub)

    def test_tune_blocks_above_the_ceiling_and_follows_the_unrated_setting(self) -> None:
        from projectionist.live_ota.antenna import AntennaForbidden

        kid = SimpleNamespace(id="kid", is_youth=True)
        adult = SimpleNamespace(id="adult", is_youth=False)
        with self.assertRaises(AntennaForbidden) as caught:
            self._tune(kid, "6.1")
        self.assertIn("above", str(caught.exception))
        self.assertEqual(self._tune(adult, "6.1")["source"], "ota")
        # 10.1 has no guide: unrated, allowed by default, blocked when the household says so.
        self.assertEqual(self._tune(kid, "10.1")["source"], "ota")
        with self.assertRaises(AntennaForbidden) as caught:
            self._tune(kid, "10.1", unrated="block")
        self.assertIn("no rating", str(caught.exception))

    def test_guide_rows_for_youth(self) -> None:
        rows = antenna_rows(self.db, youth_max_rating="TV-PG")
        numbers = {r["number_display"] for r in rows}
        self.assertNotIn("6.1", numbers)
        self.assertIn("10.1", numbers)
        self.assertNotIn("10.1", {r["number_display"] for r in antenna_rows(self.db, youth_max_rating="TV-PG", youth_unrated_blocked=True)})

    def test_playlist_recheck_stops_a_stream_when_the_rating_rises(self) -> None:
        from fastapi import HTTPException

        from projectionist.live_ota.youth import YouthRule, youth_tokens
        from projectionist.web import live_ota_routes as routes

        channel = self.channels()["10.1"]
        routes._db_factory = lambda: self.db
        left: List[str] = []
        hub = SimpleNamespace(leave=lambda sid, tok: left.append(tok))
        youth_tokens.remember("tok", YouthRule("kid", str(channel["id"]), "TV-PG", False))
        routes._youth_playlist_check(hub, "s1", "tok")  # unrated, allowed
        self.assertEqual(left, [])
        # The guide now says the programme is TV-MA: the next playlist (after the recheck gap) stops it.
        def rate() -> None:
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT INTO ota_programs (provider_id, guide_channel_id, start, stop, title, rating) VALUES (?, 'x', ?, ?, 'Late', 'TV-MA')",
                    (self.pid, self.NOW - 60, self.NOW + 3600),
                )
                conn.commit()

        self.db.run_write(rate, label="test")
        matching.set_manual_match(self.db, str(channel["id"]), self.pid, None)
        with self.db.connect() as conn:
            conn.execute("UPDATE ota_channels SET guide_channel_id = 'x', match_locked = 1, guide_provider_id = NULL WHERE id = ?", (channel["id"],))
            conn.commit()
        routes._YOUTH_CHECKED.clear()
        with self.assertRaises(HTTPException) as caught:
            routes._youth_playlist_check(hub, "s1", "tok")
        self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(left, ["tok"])
        self.assertIsNone(youth_tokens.get("tok"))


class GuideRouteTests(unittest.TestCase):
    NOW = 0.0

    def setUp(self) -> None:
        self.NOW = time.time()
        import importlib
        import os

        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

        self._tmp = tempfile.TemporaryDirectory()
        self._env = {
            "DATA_DIR": self._tmp.name,
            "PROJECTIONIST_SKIP_DOTENV": "1",
            "LLM_PROVIDER": "ollama",
            "PROJECTIONIST_SESSION_SECRET": "test-live-ota-guide-secret",
            "PROJECTIONIST_SETUP_STATE": "active",
        }
        os.environ.update(self._env)
        from fastapi.testclient import TestClient

        from projectionist.web.jobs import reset_job_manager_for_tests

        clear_session_secret_cache()
        clear_rate_limits()
        reset_job_manager_for_tests()
        import projectionist.web.app as app_mod

        self.app_mod = importlib.reload(app_mod)
        self.client = TestClient(self.app_mod.app)
        self.tuner = FakeTuner()
        import projectionist.live_ota.service as service_mod
        from projectionist.web import live_ota_routes as routes

        self.routes = routes
        routes._guide_jobs_sync = True
        routes._guide_jobs.job = None
        self.service_mod = service_mod
        service_mod._SERVICE = LiveOtaService(drivers=drivers_for(self.tuner), sleep=lambda _s: None, run_async=False)
        self.documents: Dict[str, httpx.Response] = {}
        self._old = (providers.client_factory, providers.schedules_direct_factory, providers.device_auth_reader)
        providers.client_factory = lambda: httpx.Client(
            transport=httpx.MockTransport(lambda r: self.documents.get(f"{r.url.host}{r.url.path}") or httpx.Response(404))
        )
        settings = Path(self._tmp.name) / "settings.json"
        settings.write_text(json.dumps({"features": {"live_ota_enabled": True}}))
        self.client.post("/api/admin/live-ota/tuners", json={"address": self.tuner.host})

    def tearDown(self) -> None:
        import os

        self.routes._guide_jobs_sync = False
        self.service_mod._SERVICE = None
        providers.client_factory, providers.schedules_direct_factory, providers.device_auth_reader = self._old
        for key in self._env:
            os.environ.pop(key, None)
        self._tmp.cleanup()

    def test_xmltv_url_provider_end_to_end(self) -> None:
        self.documents["guide.example.lan/guide.xml"] = httpx.Response(200, content=xmltv_document(self.NOW))
        added = self.client.post(
            "/api/admin/live-ota/guide/providers",
            json={"kind": "xmltv_url", "url": "http://me:secret-pass@guide.example.lan/guide.xml"},
        )
        self.assertEqual(added.status_code, 200, added.text)
        self.assertNotIn("secret-pass", added.text)
        provider = added.json()["provider"]
        self.assertTrue(provider["has_secret"])
        self.assertEqual(provider["config"]["url"], "http://guide.example.lan/guide.xml")
        self.assertEqual(added.json()["refresh"]["results"][0]["status"], "ok")
        listing = self.client.get("/api/admin/live-ota/guide/providers").json()
        self.assertNotIn("secret-pass", json.dumps(listing))
        self.assertTrue(listing["hdhomerun_available"])
        self.assertGreaterEqual(listing["coverage"]["full_week"], 2)
        lineup = self.client.get("/api/admin/live-ota/channels").json()
        six = next(c for c in lineup["channels"] if c["display_number"] == "6.1")
        self.assertEqual(six["guide"]["provider_id"], provider["id"])
        self.assertEqual(six["guide"]["via"], "number_callsign")
        matches = self.client.get("/api/admin/live-ota/guide/matches").json()
        self.assertIn(provider["id"], matches["guide_channels"])
        ten_four = next(c for c in matches["channels"] if c["display_number"] == "10.4")
        self.assertIn(ten_four["id"], matches["unmatched"])
        put = self.client.put(
            "/api/admin/live-ota/guide/matches",
            json={"channel_id": ten_four["id"], "provider_id": provider["id"], "guide_channel_id": "far.example"},
        )
        self.assertEqual(put.status_code, 200, put.text)
        bad = self.client.put(
            "/api/admin/live-ota/guide/matches",
            json={"channel_id": ten_four["id"], "provider_id": provider["id"], "guide_channel_id": "nope"},
        )
        self.assertEqual(bad.status_code, 400)
        refreshed = self.client.post("/api/admin/live-ota/guide/refresh", json={})
        self.assertEqual(refreshed.status_code, 200)
        self.assertEqual(self.client.get("/api/admin/live-ota/guide/refresh").json()["job"]["running"], False)
        lineup = self.client.get("/api/admin/live-ota/channels").json()
        ten_four_row = next(c for c in lineup["channels"] if c["display_number"] == "10.4")
        self.assertEqual(ten_four_row["guide"]["via"], "manual")
        patched = self.client.patch(f"/api/admin/live-ota/guide/providers/{provider['id']}", json={"enabled": False})
        self.assertFalse(patched.json()["provider"]["enabled"])
        self.assertEqual(self.client.delete(f"/api/admin/live-ota/guide/providers/{provider['id']}").status_code, 200)
        self.assertEqual(self.client.delete("/api/admin/live-ota/guide/providers/psip").status_code, 404)
        self.assertEqual(self.client.post("/api/admin/live-ota/guide/providers", json={"kind": "xmltv_url", "url": "ftp://x"}).status_code, 400)

    def test_upload_file_and_art(self) -> None:
        doc = xmltv_document(self.NOW, days=1, icon="https://images.example.org/show.jpg")
        uploaded = self.client.post("/api/admin/live-ota/guide/providers/xmltv-file?name=Grabber", content=gzip.compress(doc))
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["refresh"]["results"][0]["status"], "ok")
        self.assertNotIn("path", uploaded.json()["provider"]["config"])
        guide = self.client.get("/api/live-channels/guide?hours=3&sources=ota").json()
        row = next(r for r in guide["channels"] if r.get("number_display") == "6.1")
        art = row["now"]["art_url"]
        self.assertTrue(art.startswith("/api/live-ota/art/"))

        async def fake_request(url, headers, *, public):
            from projectionist.library.art_egress import ArtHttpResponse

            self.assertTrue(public)
            return ArtHttpResponse(200, {}, b"\x89PNG\r\n\x1a\n" + b"0" * 16)

        from unittest import mock

        with mock.patch("projectionist.library.art_egress.request_art", fake_request):
            got = self.client.get(art)
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.headers["content-type"], "image/png")
        self.assertEqual(self.client.get(art).status_code, 200)  # cached on disk now
        self.assertEqual(self.client.get("/api/live-ota/art/nope/x/1").status_code, 404)
        empty = self.client.post("/api/admin/live-ota/guide/providers/xmltv-file", content=b"")
        self.assertEqual(empty.status_code, 400)

    def test_schedules_direct_setup(self) -> None:
        from projectionist.live_ota.schedules_direct import SchedulesDirect, password_hash

        fake = FakeSchedulesDirect(self.NOW, password_ok=password_hash("right"))
        transport = httpx.MockTransport(fake.handler)
        providers.schedules_direct_factory = lambda user, secret: SchedulesDirect(
            user, secret, client_factory=lambda: httpx.Client(transport=transport)
        )
        lookup = self.client.post(
            "/api/admin/live-ota/guide/providers/schedules-direct/lineups",
            json={"username": "u", "password": "right", "postal_code": "00000"},
        )
        self.assertEqual(lookup.status_code, 200, lookup.text)
        self.assertEqual(lookup.json()["lineups"][0]["lineup"], "USA-OTA-00000")
        wrong = self.client.post(
            "/api/admin/live-ota/guide/providers/schedules-direct/lineups",
            json={"username": "u", "password": "wrong", "postal_code": "00000"},
        )
        self.assertEqual(wrong.status_code, 400)
        added = self.client.post(
            "/api/admin/live-ota/guide/providers",
            json={"kind": "schedules_direct", "username": "u", "password": "right", "postal_code": "00000", "lineup": "USA-OTA-00000"},
        )
        self.assertEqual(added.status_code, 200, added.text)
        self.assertNotIn("right", json.dumps(added.json()["provider"]))
        self.assertEqual(added.json()["provider"]["outside_host"], "json.schedulesdirect.org")
        again = self.client.post(
            "/api/admin/live-ota/guide/providers",
            json={"kind": "schedules_direct", "username": "u", "password": "right", "lineup": "USA-OTA-00000"},
        )
        self.assertEqual(again.status_code, 400)
        # The saved sign-in is reused for a new lookup.
        reuse = self.client.post("/api/admin/live-ota/guide/providers/schedules-direct/lineups", json={"postal_code": "00000"})
        self.assertEqual(reuse.status_code, 200, reuse.text)
        guide = self.client.get("/api/live-channels/guide?hours=3&sources=ota").json()
        row = next(r for r in guide["channels"] if r.get("number_display") == "6.1")
        got = self.client.get(row["now"]["art_url"])
        self.assertEqual(got.status_code, 200, got.text)
        self.assertTrue(got.content.startswith(b"\x89PNG"))
        self.assertTrue(any(c.startswith("GET /image/") for c in fake.calls))


class TaskTests(_Base):
    def test_task_skips_while_antenna_is_off_and_registers(self) -> None:
        import asyncio

        from projectionist.config_store import Settings
        from projectionist.scheduler.tasks import live_ota_guide_refresh as task

        off = asyncio.run(task.run(self.db, Settings(), lambda: False))
        self.assertEqual(off["status"], "skipped")
        registered = []
        task.register(SimpleNamespace(register=registered.append))
        self.assertEqual(registered[0].name, "live_ota_guide_refresh")
        self.assertEqual(registered[0].run_interval_seconds, 6 * 3600)


if __name__ == "__main__":
    unittest.main()
