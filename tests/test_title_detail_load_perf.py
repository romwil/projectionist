"""Title detail hot path: badge index cache and facet lookup index choice."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from projectionist.engine.playability import report_path
from projectionist.library import title_member_context as tmc
from projectionist.library.db import Database


def _write_report(data_dir: Path, titles: list[dict]) -> Path:
    target = report_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"profiles": [{"id": "web", "titles": titles}]}), encoding="utf-8")
    return target


class PlayabilityBadgeIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        tmc._badge_index_cache = None

    def tearDown(self) -> None:
        tmc._badge_index_cache = None
        self._tmp.cleanup()

    def test_report_parsed_once_across_lookups(self) -> None:
        _write_report(self.data_dir, [{"rating_key": "rk-a", "resolution": "4K"}])
        from projectionist.engine import playability

        real = playability.load_playability_report
        with mock.patch.object(playability, "load_playability_report", side_effect=real) as spy:
            for _ in range(5):
                badge = tmc.resolve_cached_playability_badges(self.data_dir, "rk-a")
                self.assertTrue(badge["is_4k"])
            self.assertIsNone(tmc.resolve_cached_playability_badges(self.data_dir, "rk-missing"))
        self.assertEqual(spy.call_count, 1)

    def test_index_rebuilds_when_report_changes(self) -> None:
        target = _write_report(self.data_dir, [{"rating_key": "rk-a", "resolution": "1080p"}])
        self.assertFalse(tmc.resolve_cached_playability_badges(self.data_dir, "rk-a")["is_4k"])
        _write_report(self.data_dir, [{"rating_key": "rk-a", "resolution": "2160p", "video_hdr": True}])
        stat = target.stat()
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        badge = tmc.resolve_cached_playability_badges(self.data_dir, "rk-a")
        self.assertTrue(badge["is_4k"])
        self.assertTrue(badge["is_hdr"])

    def test_first_row_per_key_wins(self) -> None:
        _write_report(
            self.data_dir,
            [
                {"rating_key": "rk-a", "resolution": ""},
                {"rating_key": "rk-a", "resolution": "4K"},
            ],
        )
        self.assertIsNone(tmc.resolve_cached_playability_badges(self.data_dir, "rk-a"))

    def test_report_removed_returns_none(self) -> None:
        target = _write_report(self.data_dir, [{"rating_key": "rk-a", "resolution": "4K"}])
        self.assertIsNotNone(tmc.resolve_cached_playability_badges(self.data_dir, "rk-a"))
        target.unlink()
        self.assertIsNone(tmc.resolve_cached_playability_badges(self.data_dir, "rk-a"))

    def test_warm_never_raises(self) -> None:
        tmc.warm_playability_badge_index(self.data_dir)
        tmc.warm_playability_badge_index(None)


class FacetLookupIndexTests(unittest.TestCase):
    def test_facet_lookup_uses_item_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "lib.db")
            captured: list[str] = []
            with db.connect() as conn:
                conn.set_trace_callback(None)
            real_connect = db.connect

            # Capture the SQL the method runs, then explain it on a real connection.
            class _Spy:
                def __init__(self, inner):
                    self._inner = inner

                def __enter__(self):
                    conn = self._inner.__enter__()
                    conn.set_trace_callback(captured.append)
                    return conn

                def __exit__(self, *exc):
                    return self._inner.__exit__(*exc)

            with mock.patch.object(db, "connect", lambda: _Spy(real_connect())):
                db.facet_values_for_items([1, 2], "motif")
            sql = next(s for s in captured if "library_facets" in s)
            with db.connect() as conn:
                plan = " ".join(str(row[3]) for row in conn.execute("EXPLAIN QUERY PLAN " + sql))
            self.assertIn("idx_facets_item", plan)
            self.assertNotIn("idx_facets_lookup", plan)


if __name__ == "__main__":
    unittest.main()
