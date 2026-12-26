"""Choosing the database must not drop SQLite's lock on it."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.dbfiles import is_usable_sqlite, resolve_database_path

# SQLite's shared lock is on 510 bytes at this offset. Another process gets them only when nobody holds it.
_TRY_THE_LOCK = """
import fcntl, sys
with open(sys.argv[1], "r+b") as handle:
    try:
        fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB, 510, 0x40000002)
    except OSError:
        print("held")
    else:
        print("free")
"""


class DatabaseLockTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "projectionist.db"

    def _database(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        self.addCleanup(conn.close)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE t (x)")
        conn.commit()
        return conn

    def _lock(self) -> str:
        done = subprocess.run([sys.executable, "-c", _TRY_THE_LOCK, str(self.path)], capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def test_the_lock_stays_when_the_database_is_looked_up_again(self) -> None:
        self._database()
        self.assertEqual(self._lock(), "held")
        self.assertEqual(resolve_database_path(self.path.parent), self.path)
        self.assertEqual(self._lock(), "held")

    def test_a_failed_look_does_not_drop_the_lock_either(self) -> None:
        self._database()
        with patch("projectionist.dbfiles.sqlite3.connect", side_effect=sqlite3.OperationalError("disk I/O error")):
            self.assertTrue(is_usable_sqlite(self.path))
        self.assertEqual(self._lock(), "held")

    def test_another_program_does_not_take_the_journal_away(self) -> None:
        conn = self._database()
        resolve_database_path(self.path.parent)
        look = "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); print(c.execute('SELECT count(*) FROM t').fetchone()[0]); c.close()"
        subprocess.run([sys.executable, "-c", look, str(self.path)], capture_output=True, check=True)
        conn.execute("INSERT INTO t VALUES (1)")
        conn.commit()
        seen = subprocess.run([sys.executable, "-c", look, str(self.path)], capture_output=True, text=True, check=True)
        self.assertEqual(seen.stdout.strip(), "1")

    def test_what_counts_as_a_database(self) -> None:
        self.assertFalse(is_usable_sqlite(self.path))
        self.assertFalse(self.path.exists())
        for contents in (b"", b"not a database" * 100):
            self.path.write_bytes(contents)
            self.assertFalse(is_usable_sqlite(self.path), contents[:20])
        self.path.unlink()
        self._database().close()
        before = sorted(p.name for p in self.path.parent.iterdir())
        self.assertTrue(is_usable_sqlite(self.path))
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), before)

    def test_a_damaged_database_is_still_the_one(self) -> None:
        self._database().close()
        data = bytearray(self.path.read_bytes())
        data[100:] = b"\xff" * (len(data) - 100)
        self.path.write_bytes(bytes(data))
        self.assertTrue(is_usable_sqlite(self.path))


if __name__ == "__main__":
    unittest.main()
