"""Blended Live guide: antenna rows, Live broadcast bars, merge order, youth."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from fake_hdhomerun import FakeTuner  # noqa: E402
from test_live_ota import drivers_for  # noqa: E402

from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota.guide import (  # noqa: E402
    LIVE_BROADCAST,
    antenna_rows,
    decorate_station_rows,
    merge_rows,
    number_clashes,
    parse_sources,
)
from projectionist.live_ota.service import LiveOtaService  # noqa: E402

NOW = 1_800_000_000.0


class GuideTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "ota.db")
        tuner = FakeTuner()
        service = LiveOtaService(drivers=drivers_for(tuner), sleep=lambda _s: None, run_async=False)
        service.adopt(self.db, address=tuner.host, data_dir=Path(self._tmp.name))
        self.channels = antenna_rows(self.db, now=NOW)
        self.first = self.channels[0]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _map_and_add(self, channel_id: str, programs, provider="xmltv-a", priority=100) -> None:
        def write(conn):
            conn.execute(
                "INSERT OR IGNORE INTO ota_guide_providers (id, kind, name, priority) VALUES (?, ?, ?, ?)",
                (provider, provider, provider, priority),
            )
            conn.execute("UPDATE ota_channels SET guide_channel_id = ? WHERE id = ?", ("g-" + channel_id, channel_id))
            for start, stop, title, rating in programs:
                conn.execute(
                    "INSERT INTO ota_programs (provider_id, guide_channel_id, start, stop, title, rating) VALUES (?, ?, ?, ?, ?, ?)",
                    (provider, "g-" + channel_id, start, stop, title, rating),
                )

        def run():
            with self.db.connect() as conn:
                write(conn)
                conn.commit()

        self.db.run_write(run, label="test guide")

    def test_rows_carry_blended_fields(self) -> None:
        row = self.first
        self.assertEqual(row["source"], "ota")
        self.assertEqual(row["number_display"], "6.1")
        self.assertEqual(row["number"], 6)
        self.assertEqual(row["sort_key"], [6, 1])
        self.assertTrue(row["id"].startswith("ota:"))

    def test_no_guide_is_one_live_broadcast_bar(self) -> None:
        rows = antenna_rows(self.db, now=NOW, include_programs=True, window_seconds=3 * 3600)
        programs = rows[0]["programs"]
        self.assertEqual(len(programs), 1)
        self.assertEqual(programs[0]["title"], LIVE_BROADCAST)
        self.assertTrue(programs[0]["is_live_broadcast"])
        self.assertEqual(rows[0]["now"]["title"], LIVE_BROADCAST)
        self.assertFalse(rows[0]["has_guide"])

    def test_programmes_fill_gaps_and_priority_wins(self) -> None:
        cid = self.first["id"]
        self._map_and_add(cid, [(NOW - 600, NOW + 1200, "News", "TV-G"), (NOW + 3600, NOW + 5400, "Late", None)])
        self._map_and_add(cid, [(NOW - 600, NOW + 1200, "Other news", None)], provider="xmltv", priority=200)
        rows = antenna_rows(self.db, now=NOW, include_programs=True, window_seconds=2 * 3600)
        row = next(r for r in rows if r["id"] == cid)
        titles = [p["title"] for p in row["programs"]]
        self.assertEqual(row["now"]["title"], "News")
        self.assertNotIn("Other news", titles)
        self.assertEqual(titles, [LIVE_BROADCAST, "News", LIVE_BROADCAST, "Late", LIVE_BROADCAST])
        self.assertEqual(row["next"]["title"], LIVE_BROADCAST)
        self.assertTrue(row["has_guide"])

    def test_psip_rows_fill_by_number_behind_a_mapped_provider(self) -> None:
        from projectionist.live_ota.psip_store import save_psip_programs

        cid = self.first["id"]
        save_psip_programs(
            self.db,
            [
                {"number": "6.1", "title": "PSIP news", "start": NOW - 600, "stop": NOW + 1200, "description": None, "rating": "TV-G"},
                {"number": "6.1", "title": "PSIP late", "start": NOW + 1200, "stop": NOW + 3000, "description": "d", "rating": None},
            ],
            now=NOW,
        )
        row = next(r for r in antenna_rows(self.db, now=NOW) if r["id"] == cid)
        self.assertEqual(row["now"]["title"], "PSIP news")
        self.assertEqual(row["next"]["title"], "PSIP late")
        self._map_and_add(cid, [(NOW - 600, NOW + 1200, "Provider news", None)], provider="sd", priority=100)
        row = next(r for r in antenna_rows(self.db, now=NOW) if r["id"] == cid)
        self.assertEqual(row["now"]["title"], "Provider news")
        self.assertEqual(row["next"]["title"], "PSIP late")

    def test_youth(self) -> None:
        cid = self.first["id"]
        self._map_and_add(cid, [(NOW - 600, NOW + 1200, "Late show", "TV-MA")])
        rows = antenna_rows(self.db, now=NOW, youth_max_rating="PG")
        self.assertNotIn(cid, [r["id"] for r in rows])
        self.assertTrue(rows, "unrated channels stay by default")
        # Unrated blocked: the TV-MA channel is over the ceiling and the rest have no guide.
        self.assertEqual(antenna_rows(self.db, now=NOW, youth_max_rating="PG", youth_unrated_blocked=True), [])
        # A rated programme under the ceiling still shows with unrated blocked.
        self._map_and_add(cid, [(NOW + 1200, NOW + 3000, "Cartoons", "TV-Y")])
        rows = antenna_rows(self.db, now=NOW + 1500, youth_max_rating="TV-PG", youth_unrated_blocked=True)
        self.assertEqual([r["id"] for r in rows], [cid])

    def test_merge_order(self) -> None:
        stations = [{"id": "s7", "name": "Seven", "number": 7}, {"id": "s6", "name": "Six", "number": 6}]
        ota = [{"id": "ota:6-1", "name": "A", "number": 6, "number_display": "6.1", "sort_key": [6, 1], "source": "ota"}]
        ids = [r["id"] for r in merge_rows(stations, ota)]
        self.assertEqual(ids, ["s6", "ota:6-1", "s7"])
        self.assertEqual([r["id"] for r in merge_rows(stations, ota, order="antenna_first")], ["ota:6-1", "s6", "s7"])
        self.assertEqual([r["id"] for r in merge_rows(stations, ota, order="projectionist_first")], ["s6", "s7", "ota:6-1"])
        # One source: today's order untouched, fields added.
        alone = merge_rows(stations, [])
        self.assertEqual([r["id"] for r in alone], ["s7", "s6"])
        self.assertEqual(alone[0]["number_display"], "7")
        self.assertEqual(alone[0]["source"], "projectionist")

    def test_helpers(self) -> None:
        self.assertIsNone(parse_sources(""))
        self.assertIsNone(parse_sources("bogus"))
        self.assertEqual(parse_sources("ota, projectionist"), ["ota", "projectionist"])
        self.assertEqual(decorate_station_rows([{"number": None}])[0]["sort_key"], [99999, 0])
        self.assertEqual(number_clashes([{"number": 6}], [{"number_display": "6"}, {"number_display": "6.1"}]), ["6"])


if __name__ == "__main__":
    unittest.main()
