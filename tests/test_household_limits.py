"""Limits that hold for everyone outside together, and how one visitor is counted."""

from __future__ import annotations

import unittest

from fastapi import HTTPException
from starlette.requests import Request

from projectionist.web.rate_limit import (
    clear_rate_limits,
    enforce_household_limit,
    enforce_rate_limit,
    limit_key,
)


def _from(address: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "query_string": b"",
            "headers": [],
            "client": (address, 5000),
        }
    )


class HouseholdLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limits()
        self.addCleanup(clear_rate_limits)

    def test_many_outside_addresses_share_one_count_and_home_does_not(self) -> None:
        for index in range(5):
            enforce_household_limit(_from(f"8.8.8.{index}"), bucket="b", limit=5)
        with self.assertRaises(HTTPException) as refused:
            enforce_household_limit(_from("9.9.9.9"), bucket="b", limit=5)
        self.assertEqual(refused.exception.status_code, 429)
        enforce_household_limit(_from("9.9.9.9"), bucket="other", limit=5)
        for _ in range(10):
            enforce_household_limit(_from("10.0.0.8"), bucket="b", limit=5)

    def test_one_ipv6_network_is_one_visitor(self) -> None:
        self.assertEqual(limit_key("2606:4700:1:2::1"), limit_key("2606:4700:1:2:ffff::9"))
        self.assertNotEqual(limit_key("2606:4700:1:2::1"), limit_key("2606:4700:1:3::1"))
        self.assertEqual(limit_key("8.8.8.8"), "8.8.8.8")
        self.assertEqual(limit_key("fe80::1"), "fe80::1")
        self.assertEqual(limit_key("testclient"), "testclient")
        enforce_rate_limit(_from("2606:4700:1:2::1"), bucket="v6", limit=1)
        with self.assertRaises(HTTPException):
            enforce_rate_limit(_from("2606:4700:1:2::2"), bucket="v6", limit=1)


if __name__ == "__main__":
    unittest.main()
