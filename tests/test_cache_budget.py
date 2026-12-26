"""Cache trees stay under their ceilings, and a library in use is never trimmed."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from projectionist.engine import cache_budget
from projectionist.engine.cache_budget import (
    enforce_cache_budgets,
    prune_file_count,
    prune_title_folders,
)


def _file(path: Path, size: int, age: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    os.utime(path, (1_000_000 - age, 1_000_000 - age))
    return path


class CacheBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_oldest_probe_files_are_removed_first(self) -> None:
        older = _file(self.root / "old.json", 2, 20)
        newer = _file(self.root / "new.json", 2, 10)
        self.assertEqual(prune_file_count(self.root, 1), 1)
        self.assertFalse(older.exists())
        self.assertTrue(newer.exists())

    def test_previews_go_a_whole_title_at_a_time(self) -> None:
        _file(self.root / "a" / "manifest.json", 1, 30)
        _file(self.root / "a" / "source.bif", 40, 30)
        kept = [_file(self.root / "b" / "manifest.json", 1, 90), _file(self.root / "b" / "s.jpg", 40, 10)]
        self.assertEqual(prune_title_folders(self.root, 50), 1)
        self.assertFalse((self.root / "a").exists())
        self.assertTrue(all(path.exists() for path in kept))

    def test_missing_folders_are_fine(self) -> None:
        self.assertEqual(set(enforce_cache_budgets(self.root / "none").values()), {0})

    def test_a_large_library_keeps_its_probes(self) -> None:
        # 30,000 titles and episodes is an ordinary large library: one probe each.
        self.assertGreaterEqual(cache_budget.PROBE_FILE_LIMIT, 100_000)
        self.assertGreaterEqual(cache_budget.LOCATION_FILE_LIMIT, 100_000)

    def test_subtitles_are_never_removed(self) -> None:
        picked = _file(self.root / "subtitles" / "1" / "en.srt", 64, 9_000)
        _file(self.root / "trickplay" / "1" / "manifest.json", 64, 10)
        from unittest.mock import patch

        with patch.object(cache_budget, "TRICKPLAY_BUDGET_BYTES", 0):
            removed = enforce_cache_budgets(self.root)
        self.assertEqual(removed["trickplay"], 1)
        self.assertTrue(picked.exists())


if __name__ == "__main__":
    unittest.main()
