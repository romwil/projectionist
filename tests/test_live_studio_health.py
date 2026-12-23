"""Live Studio health: thinnest day, repeats, runtime fit, tonight (phase 2 Board)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from projectionist.live_channels import studio_health as health

UTC = timezone.utc
MIN = 60 * 1000
HOUR = 60 * MIN
DAY = 24 * HOUR


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def _airing(start: int, minutes: int, key: str, kind: str = "content") -> dict:
    return {"starts_at_ms": start, "ends_at_ms": start + minutes * MIN, "kind": kind, "rating_key": key, "title": key}


def _fill(start: int, end: int, keys, minutes: int = 60) -> list:
    out, at, i = [], start, 0
    while at < end:
        out.append(_airing(at, minutes, keys[i % len(keys)]))
        at += minutes * MIN
        i += 1
    return out


# Wednesday 2026-12-16, 7:42 pm UTC.
NOW = _ms(datetime(2026, 12, 16, 19, 42, tzinfo=UTC))


class StudioHealthTests(unittest.TestCase):
    def test_healthy_when_titles_never_repeat(self) -> None:
        airings = _fill(NOW - HOUR, NOW + 15 * DAY, [f"t{i}" for i in range(1000)])
        out = health.channel_health({"name": "Example", "enabled": True}, airings, now_ms=NOW, tz=UTC)
        self.assertEqual(out["state"], "ok")
        self.assertEqual(out["label"], "Healthy")
        self.assertEqual(out["repeats"]["repeats"], 0)
        self.assertEqual(out["runtime"]["fit"], 1.0)
        self.assertFalse(out["thinnest_day"]["thin"])

    def test_short_loop_warns_about_repeats(self) -> None:
        # 30 one-hour titles loop every 30 hours: the same title comes back in about a day.
        airings = _fill(NOW - HOUR, NOW + 15 * DAY, [f"t{i}" for i in range(30)])
        out = health.channel_health({"name": "Example", "enabled": True}, airings, now_ms=NOW, tz=UTC)
        self.assertEqual(out["state"], "warn")
        self.assertEqual(out["repeats"]["min_gap_days"], 1.2)
        self.assertTrue(any("repeats titles in 1 day" in n["text"] for n in out["notes"]))

    def test_thin_day_is_named(self) -> None:
        keys = iter(f"fresh{i}" for i in range(10_000))
        airings = []
        at = NOW - HOUR
        while at < NOW + 15 * DAY:
            day = datetime.fromtimestamp(at / 1000, UTC)
            # Tuesdays rerun Monday hour for hour; every other hour is new.
            key = f"mon-{day.hour}" if day.weekday() in (0, 1) else next(keys)
            airings.append(_airing(at, 60, key))
            at += HOUR
        thin = health.thinnest_day(airings, now_ms=NOW, tz=UTC)
        self.assertEqual(thin["day"], "Tuesday")
        self.assertTrue(thin["thin"])
        out = health.channel_health({"name": "Night Shift", "enabled": True}, airings, now_ms=NOW, tz=UTC)
        self.assertEqual(out["label"], "Thin Tuesday")
        self.assertIn("Night Shift runs thin on Tuesday.", [n["text"] for n in out["notes"]])

    def test_runtime_fit_counts_filler(self) -> None:
        airings = []
        at = NOW
        for i in range(48):
            airings.append(_airing(at, 45, f"t{i}"))
            airings.append(_airing(at + 45 * MIN, 15, "", kind="flex"))
            at += HOUR
        fit = health.runtime_fit(airings)
        self.assertEqual(fit["fit"], 0.75)
        self.assertEqual(fit["filler_min_per_hour"], 15.0)

    def test_off_and_unbuilt(self) -> None:
        self.assertEqual(health.channel_health({"enabled": False}, [], now_ms=NOW, tz=UTC)["state"], "off")
        out = health.channel_health({"name": "Example", "enabled": True}, [], now_ms=NOW, tz=UTC)
        self.assertEqual((out["state"], out["label"]), ("empty", "Not built"))

    def test_tonight_picks_first_programme_from_eight(self) -> None:
        evening = _ms(datetime(2026, 12, 16, 19, 30, tzinfo=UTC))
        airings = [
            _airing(evening, 30, "early"),
            _airing(evening + 30 * MIN, 90, "feature"),
            _airing(evening + 120 * MIN, 60, "later"),
        ]
        self.assertEqual(health.tonight(airings, now_ms=NOW, tz=UTC)["rating_key"], "feature")
        late = _ms(datetime(2026, 12, 16, 23, 30, tzinfo=UTC))
        tomorrow = _ms(datetime(2026, 12, 17, 20, 15, tzinfo=UTC))
        pick = health.tonight(airings + [_airing(tomorrow, 60, "tomorrow")], now_ms=late, tz=UTC)
        self.assertEqual(pick["rating_key"], "tomorrow")
        self.assertIsNone(health.tonight(airings[:1], now_ms=NOW, tz=UTC))
        self.assertEqual(timedelta(minutes=health.TONIGHT_FROM_MIN), timedelta(hours=20))


if __name__ == "__main__":
    unittest.main()
