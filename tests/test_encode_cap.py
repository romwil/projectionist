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


class EncodeCapTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_encode_slots()

    def tearDown(self) -> None:
        reset_encode_slots()

    def test_a_small_box_allows_one_transcode(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=4):
            self.assertEqual(encode_limit(), 1)
            acquire_encode_slot()
            self.assertEqual(held_encodes(), 1)
            with self.assertRaises(RuntimeError):
                acquire_encode_slot()
            release_encode_slot()
            self.assertEqual(held_encodes(), 0)

    def test_a_larger_box_allows_two(self) -> None:
        with patch("projectionist.playback.encode_cap.os.cpu_count", return_value=8):
            self.assertEqual(encode_limit(), 2)
            acquire_encode_slot()
            acquire_encode_slot()
            with self.assertRaises(RuntimeError):
                acquire_encode_slot()
