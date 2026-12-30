"""How good a picture live conversion makes when the original can't be sent."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.engine.quality import convert_quality
from projectionist.web.visitor import Visitor, at_home


class ConvertQualityTests(unittest.TestCase):
    def test_a_big_disc_gets_twenty_at_home_and_twelve_away(self) -> None:
        self.assertEqual(convert_quality(28_000, "h264", at_home=True), "1080p-20")
        self.assertEqual(convert_quality(28_000, "h264", at_home=False), "1080p-12")

    def test_never_more_than_the_original_is_worth(self) -> None:
        self.assertEqual(convert_quality(15_000, "h264", at_home=True), "1080p-12")
        self.assertEqual(convert_quality(9_000, "h264", at_home=True), "1080p")
        self.assertEqual(convert_quality(3_000, "h264", at_home=True), "1080p")

    def test_hevc_and_av1_need_more_bits_as_h264(self) -> None:
        self.assertEqual(convert_quality(10_000, "hevc", at_home=True), "1080p-20")
        self.assertEqual(convert_quality(6_000, "av1", at_home=True), "1080p-12")

    def test_an_unknown_original_stays_at_eight(self) -> None:
        self.assertEqual(convert_quality(0, "h264", at_home=True), "1080p")

    def test_a_device_limit_is_kept(self) -> None:
        self.assertEqual(convert_quality(28_000, "h264", at_home=True, limit_kbps=10_000), "1080p-10")
        self.assertEqual(convert_quality(28_000, "h264", at_home=True, limit_kbps=2_000), "1080p")


class AtHomeTests(unittest.TestCase):
    def home(self, address, *, known=True, outside=False, lan=()):
        with patch("projectionist.web.visitor.identify", return_value=Visitor(address, known, outside)):
            return at_home(SimpleNamespace(), lan)

    def test_home_is_the_local_network(self) -> None:
        self.assertTrue(self.home("192.168.1.20"))
        self.assertTrue(self.home("203.0.113.9", outside=True, lan=["203.0.113.0/24"]))

    def test_the_internet_a_vpn_and_an_unknown_visitor_are_away(self) -> None:
        self.assertFalse(self.home("203.0.113.9", outside=True))
        self.assertFalse(self.home("100.100.1.2"))  # Tailscale
        self.assertFalse(self.home("172.17.0.1", known=False))
        self.assertFalse(self.home("172.17.0.1", outside=True))
        self.assertFalse(self.home("unknown"))


if __name__ == "__main__":
    unittest.main()
