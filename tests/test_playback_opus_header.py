"""Chrome refuses copied Opus sound whose header names another sample rate than 48 kHz."""

from __future__ import annotations

import struct
import unittest

from projectionist.playback.opus_header import with_playable_opus


def dops(rate: int, *, version: int = 0) -> bytes:
    body = b"dOps" + bytes([version, 2]) + struct.pack(">HIhB", 312, rate, 0, 0)
    return struct.pack(">I", len(body) + 4) + body


class OpusHeaderTests(unittest.TestCase):
    def test_another_rate_becomes_48_khz_and_nothing_else_moves(self) -> None:
        for rate in (0, 24_000, 44_100, 96_000):
            header = b"ftyp...." + dops(rate) + b"mdhd...."
            self.assertEqual(with_playable_opus(header), b"ftyp...." + dops(48_000) + b"mdhd....")

    def test_every_opus_track_is_covered(self) -> None:
        self.assertEqual(with_playable_opus(dops(48_000) + dops(44_100)), dops(48_000) * 2)

    def test_a_good_header_or_one_without_opus_is_untouched(self) -> None:
        for header in (b"", b"dOps", b"ftypavc1mp4a", dops(48_000), dops(44_100, version=1), dops(44_100)[:-2]):
            self.assertEqual(with_playable_opus(header), header)


if __name__ == "__main__":
    unittest.main()
