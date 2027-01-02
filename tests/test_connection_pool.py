"""Database connections are reused, and a reused one is as clean as a new one."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.library.db import Database
from projectionist.library.db._connection_pool import MAX_IDLE_CONNECTIONS


class ConnectionPoolTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "projectionist.db"
        self.db = Database(self.path)
        self.addCleanup(self.db.close)
        with self.db.connect() as conn:
            conn.execute("CREATE TABLE t (n INTEGER)")
            conn.executemany("INSERT INTO t VALUES (?)", [(n,) for n in range(500)])

    def _count(self) -> int:
        with self.db.connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM t").fetchone()[0])

    def test_many_small_reads_open_no_new_connection(self) -> None:
        self._count()
        with patch.object(self.db, "_open_connection", side_effect=AssertionError("opened")):
            for _ in range(200):
                self.assertEqual(self._count(), 500)

    def test_nested_blocks_get_their_own_connection(self) -> None:
        with self.db.connect() as outer, self.db.connect() as inner:
            self.assertIsNot(outer, inner)

    def test_a_half_read_query_does_not_pin_old_data(self) -> None:
        with self.db.connect() as conn:
            half_read = conn.execute("SELECT n FROM t")
            half_read.fetchone()
        self.db.run_write(self._insert_one, label="test")
        with self.db.connect() as again:
            self.assertIs(again, conn)
            self.assertEqual(again.execute("SELECT COUNT(*) FROM t").fetchone()[0], 501)
        with self.assertRaises(sqlite3.ProgrammingError):
            half_read.fetchone()

    def _insert_one(self) -> None:
        with self.db.connect() as conn:
            conn.execute("INSERT INTO t VALUES (1000)")

    def test_settings_do_not_carry_over(self) -> None:
        with self.db.connect() as conn:
            conn.row_factory = None
        with self.db.connect() as conn:
            self.assertEqual(conn.execute("SELECT 1 AS one").fetchone()["one"], 1)
            conn.isolation_level = None
        with self.db.connect() as conn:
            self.assertEqual(conn.isolation_level, "")

    def test_a_failed_block_rolls_back_and_drops_its_connection(self) -> None:
        with self.assertRaises(ValueError):
            with self.db.connect() as failed:
                failed.execute("DELETE FROM t")
                raise ValueError("no")
        self.assertEqual(self._count(), 500)
        with self.assertRaises(sqlite3.ProgrammingError):
            failed.execute("SELECT 1")

    def test_erasing_uses_a_connection_of_its_own(self) -> None:
        with self.db.connect(reuse=False) as conn:
            conn.execute("PRAGMA secure_delete=ON")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_a_restored_file_is_read_not_the_old_one(self) -> None:
        self._count()
        with self.db.connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        copy = self.path.with_suffix(".copy")
        shutil.copy(self.path, copy)
        with sqlite3.connect(copy) as restored:
            restored.execute("DELETE FROM t WHERE n >= 10")
        restored.close()
        for suffix in ("-wal", "-shm"):
            Path(f"{self.path}{suffix}").unlink(missing_ok=True)
        os.replace(copy, self.path)
        self.assertEqual(self._count(), 10)

    def test_idle_connections_are_capped_and_close_with_the_database(self) -> None:
        ready = threading.Barrier(MAX_IDLE_CONNECTIONS + 8)

        def hold() -> None:
            with self.db.connect() as conn:
                conn.execute("SELECT 1").fetchone()
                ready.wait(timeout=20)

        threads = [threading.Thread(target=hold) for _ in range(MAX_IDLE_CONNECTIONS + 8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        pool = self.db._connection_pool
        self.assertEqual(pool.idle_count(), MAX_IDLE_CONNECTIONS)
        self.db.close()
        self.assertEqual(pool.idle_count(), 0)

    def test_reading_holidays_does_not_wait_for_the_write_queue(self) -> None:
        self.assertGreater(len(self.db.list_holiday_observances()), 0)
        with patch.object(self.db, "run_write", side_effect=AssertionError("queued a write")):
            self.assertGreater(len(self.db.list_holiday_observances()), 0)

    def test_a_missing_database_is_not_recreated_on_reconnect(self) -> None:
        moved = self.path.with_name(self.path.name + ".moved")
        self.path.rename(moved)
        with self.assertRaises(FileNotFoundError):
            with self.db.connect() as conn:
                conn.execute("SELECT 1")
        self.assertFalse(self.path.exists())
        self.assertTrue(moved.is_file())


if __name__ == "__main__":
    unittest.main()
