"""PSIP parser on synthetic A/65 sections."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from psip_builder import advisory, eit, ett, mgt, mss, packets, section, stt, tvct  # noqa: E402

from projectionist.live_ota.psip import BASE_PID, PsipCollector, crc32_mpeg2, decode_mss, rating_from_advisory  # noqa: E402

T0 = 1_800_000_000
EIT_PID, ETT_PID = 0x1D00, 0x1E00


def broadcast() -> bytes:
    base = packets(
        BASE_PID,
        [mgt(EIT_PID, ETT_PID), tvct([("WAAA-HD", 6, 1, 3), ("WAAA-2", 6, 2, 4), ("HIDE", 6, 9, 9)], hidden=[9]), stt()],
    )
    events = packets(
        EIT_PID,
        [
            eit(3, [(1, T0, 1800, mss("Morning News"), advisory("TV-PG-D")), (2, T0 + 1800, 3600, mss("Movie"), advisory(dims=[(0, 4)]))]),
            eit(4, [(7, T0, 1800, mss("Cartoons", mode=0x3F), advisory(dims=[(5, 2)]))]),
            eit(9, [(8, T0, 1800, mss("Hidden"), b"")]),
        ],
    )
    texts = packets(ETT_PID, [ett(3, 1, "Local headlines and weather.")])
    noise = bytes([0x47, 0x01, 0x00, 0x10]) + b"\x00" * 184
    return noise + base + noise + events + texts


class PsipTests(unittest.TestCase):
    def test_full_parse(self) -> None:
        c = PsipCollector()
        data = broadcast()
        # Feed in odd-sized chunks of whole packets, the way the hub would.
        for i in range(0, len(data), 188 * 3):
            c.feed(data[i : i + 188 * 3])
        self.assertEqual(sorted(ch.number for ch in c.channels.values()), ["6.1", "6.2"])
        programs = c.programs()
        self.assertEqual([p["title"] for p in programs], ["Morning News", "Movie", "Cartoons"])
        news = programs[0]
        self.assertEqual(news["number"], "6.1")
        self.assertEqual(news["start"], float(T0))
        self.assertEqual(news["stop"], float(T0 + 1800))
        self.assertEqual(news["rating"], "TV-PG")
        self.assertEqual(news["description"], "Local headlines and weather.")
        self.assertEqual(programs[1]["rating"], "TV-14")
        self.assertEqual(programs[2]["rating"], "TV-Y7")
        self.assertIn(EIT_PID, c.pids)
        self.assertEqual(c.crc_errors, 0)

    def test_repeat_sections_are_cheap_and_bad_crc_dropped(self) -> None:
        c = PsipCollector()
        data = broadcast()
        c.feed(data)
        seen = c.sections_seen
        c.feed(data)
        self.assertLessEqual(c.sections_seen - seen, 1)  # only STT is re-read
        bad = bytearray(section(0xC8, 1, b"\x00\x00\x00"))
        bad[-1] ^= 0xFF
        c.feed(packets(BASE_PID, [bytes(bad)]))
        self.assertEqual(c.crc_errors, 1)

    def test_gps_offset_from_stt(self) -> None:
        c = PsipCollector()
        c.feed(packets(BASE_PID, [stt(17)]))
        self.assertEqual(c.gps_utc_offset, 17)

    def test_compressed_text_skipped_and_garbage_safe(self) -> None:
        self.assertEqual(decode_mss(mss("x", compression=1))[0], "")
        self.assertIsNone(rating_from_advisory(b""))
        c = PsipCollector()
        c.feed(b"\x47\x1f\xfb\x10" + b"\xff" * 184)
        c.feed(b"\x47\x5f\xfb\x10\x00\xc8\xff\xff" + b"\x00" * 180)
        self.assertEqual(c.programs(), [])

    def test_crc(self) -> None:
        self.assertEqual(crc32_mpeg2(b"123456789"), 0x0376E6E7)


if __name__ == "__main__":
    unittest.main()


class PsipStoreTests(unittest.TestCase):
    def test_save_upsert_move_and_prune(self) -> None:
        import tempfile

        from projectionist.library.db import Database
        from projectionist.live_ota.psip_store import save_psip_programs

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "p.db")
            now = float(T0)
            base = {"number": "6.1", "title": "News", "description": None, "rating": "TV-PG"}
            n = save_psip_programs(
                db,
                [
                    {**base, "start": now, "stop": now + 1800},
                    {**base, "title": "Old", "start": now - 9 * 3600, "stop": now - 8 * 3600},
                ],
                now=now,
            )
            self.assertEqual(n, 1)
            # Same start: title updated, description kept when the new copy has none.
            save_psip_programs(db, [{**base, "title": "News at 6", "description": "Text", "start": now, "stop": now + 1800}], now=now)
            save_psip_programs(db, [{**base, "title": "News at 6", "start": now, "stop": now + 1800}], now=now)
            # A moved event replaces the old overlapping slot.
            save_psip_programs(db, [{**base, "title": "Moved", "start": now + 600, "stop": now + 2400}], now=now)
            with db.connect() as conn:
                rows = conn.execute("SELECT title, description, rating, guide_channel_id FROM ota_programs ORDER BY start").fetchall()
                provider = conn.execute("SELECT priority, guide_until FROM ota_guide_providers WHERE id='psip'").fetchone()
            self.assertEqual([r[0] for r in rows], ["Moved"])
            self.assertEqual(rows[0][3], "psip:6.1")
            self.assertEqual(provider[0], 10_000)
            self.assertEqual(provider[1], now + 2400)
