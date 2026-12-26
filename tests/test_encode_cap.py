"""Software transcodes take a household slot (PERF-018)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from projectionist.playback.encode_cap import (
    acquire_encode_slot,
    encode_limit,
    held_encodes,
    release_encode_slot,
    reset_encode_slots,
)


def _running() -> bool:
    return True


class EncodeCapTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_encode_slots()
        self.addCleanup(reset_encode_slots)

    def test_a_small_box_allows_one_transcode(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=4):
            self.assertEqual(encode_limit(), 1)
            acquire_encode_slot("a", _running)
            self.assertEqual(held_encodes(), 1)
            with self.assertRaises(RuntimeError):
                acquire_encode_slot("b", _running)
            release_encode_slot("a")
            self.assertEqual(held_encodes(), 0)

    def test_a_larger_box_allows_two(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=8):
            self.assertEqual(encode_limit(), 2)
            acquire_encode_slot("a", _running)
            acquire_encode_slot("b", _running)
            with self.assertRaises(RuntimeError):
                acquire_encode_slot("c", _running)

    def test_a_finished_conversion_frees_its_slot_without_a_stop(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=4):
            alive = [True]
            acquire_encode_slot("paused film", lambda: alive[0])
            alive[0] = False
            acquire_encode_slot("next film", _running)
            self.assertEqual(held_encodes(), 1)

    def test_the_same_film_never_counts_twice(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=4):
            acquire_encode_slot("a", _running)
            acquire_encode_slot("a", _running)
            self.assertEqual(held_encodes(), 1)


if __name__ == "__main__":
    unittest.main()
