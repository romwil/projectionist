"""Cache trees stay under their ceilings."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from projectionist.engine.cache_budget import prune_byte_budget, prune_file_count


class CacheBudgetTests(unittest.TestCase):
    def test_oldest_probe_files_are_removed_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            older = root / "old.json"
            newer = root / "new.json"
            older.write_text("{}", encoding="utf-8")
            time.sleep(0.02)
            newer.write_text("{}", encoding="utf-8")
            removed = prune_file_count(root, 1)
            self.assertEqual(removed, 1)
            self.assertFalse(older.exists())
            self.assertTrue(newer.exists())

    def test_byte_budget_drops_oldest_until_under_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "a.bin"
            second = root / "b.bin"
            first.write_bytes(b"x" * 40)
            time.sleep(0.02)
            second.write_bytes(b"y" * 40)
            removed = prune_byte_budget(root, 50)
            self.assertGreaterEqual(removed, 1)
            self.assertFalse(first.exists())
            self.assertTrue(second.exists())
