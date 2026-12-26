"""Admin → Health summary cards (owner only)."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from projectionist._version import __version__
from projectionist.engine import session as engine_session
from projectionist.web.health_summary import build_health_summary, recent_problems
from projectionist.watching import Watching


def _stamp(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S,000")


def _reader(lines):
    def read(**_kwargs):
        return {"lines": lines}

    return read


class HealthSummaryTest(unittest.TestCase):
    def setUp(self) -> None:
        engine_session.reset_engine_sessions()
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        self.settings = SimpleNamespace(movies_root="", tv_root="", plex_url="", plex_token="")
        self.now = time.time()

    def tearDown(self) -> None:
        engine_session.reset_engine_sessions()
        self.tmp.cleanup()

    def test_problems_are_last_day_warnings_newest_first(self) -> None:
        lines = [
            {"timestamp": _stamp(self.now - 2 * 86400), "level": "ERROR", "logger": "old", "message": "stale"},
            {"timestamp": _stamp(self.now - 3600), "level": "WARNING", "logger": "subtitles", "message": "429"},
            {"timestamp": _stamp(self.now - 60), "level": "ERROR", "logger": "watch_history", "message": "timed out"},
            {"timestamp": "not a time", "level": "ERROR", "logger": "x", "message": "unparsed"},
        ]
        problems = recent_problems(now=self.now, reader=_reader(lines))
        self.assertEqual([p["logger"] for p in problems], ["watch_history", "subtitles"])

    def test_cards_without_plex_backups_or_errors(self) -> None:
        summary = build_health_summary(
            self.settings, self.data_dir, now=self.now, uptime_s=3 * 86400, log_reader=_reader([])
        )
        self.assertEqual(summary["server"]["version"], __version__)
        self.assertEqual(summary["server"]["status"], "healthy")
        self.assertEqual(summary["playing"], {"total": 0, "engine": 0, "plex": None})
        self.assertIsNone(summary["backup"])
        self.assertIsNotNone(summary["disk"])
        self.assertGreaterEqual(summary["disk"]["used_percent"], 0)

    def test_errors_mark_attention_and_backup_card_counts_snapshots(self) -> None:
        backups = self.data_dir / "backups"
        backups.mkdir()
        for name in ("projectionist-auto-20261201-030000.zip", "projectionist-auto-20261202-030000.zip"):
            (backups / name).write_bytes(b"x" * 10)
        newest = backups / "projectionist-auto-20261202-030000.zip"
        os.utime(newest, (self.now - 100, self.now - 100))
        lines = [{"timestamp": _stamp(self.now - 30), "level": "ERROR", "logger": "a", "message": "b"}]
        summary = build_health_summary(
            self.settings,
            self.data_dir,
            now=self.now,
            uptime_s=10,
            watching=lambda _s: Watching(plex=2),
            log_reader=_reader(lines),
        )
        self.assertEqual(summary["server"]["status"], "attention")
        self.assertEqual(summary["server"]["errors_24h"], 1)
        self.assertEqual(summary["playing"]["plex"], 2)
        self.assertEqual(summary["backup"]["kept"], 2)
        self.assertEqual(summary["backup"]["size_bytes"], 10)
        self.assertAlmostEqual(summary["backup"]["latest_at"], self.now - 100, delta=1)

    def test_engine_play_counts_only_while_recent(self) -> None:
        live = SimpleNamespace(playable=True, cancelled=False, last_activity_at=self.now - 10, created_at=self.now - 900)
        idle = SimpleNamespace(playable=True, cancelled=False, last_activity_at=self.now - 900, created_at=self.now - 900)
        with engine_session._LOCK:
            engine_session._SESSIONS["live"] = live  # type: ignore[assignment]
            engine_session._SESSIONS["idle"] = idle  # type: ignore[assignment]
        try:
            self.assertEqual(len(engine_session.active_engine_sessions(now=self.now)), 1)
        finally:
            with engine_session._LOCK:
                engine_session._SESSIONS.clear()


if __name__ == "__main__":
    unittest.main()
