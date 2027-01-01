"""Every notice kind the app sends is one the database accepts."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.db._notifications import NOTIFICATION_KINDS
from projectionist.library.db.migrations import _notification_kinds
from projectionist.live_ota.health import notify_owners
from projectionist.notifications.events import raise_event


class NotificationKindTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Database(Path(self._tmp.name) / "projectionist.db")
        self.owner = str(self.db.create_local_user(user_id="owner-1", display_name="Owner", password_hash="x", role="owner")["id"])

    def _kinds(self) -> list[str]:
        return [n["kind"] for n in self.db.list_notifications_for_user(self.owner)]

    def test_the_table_accepts_every_kind(self) -> None:
        for kind in sorted(NOTIFICATION_KINDS):
            with self.subTest(kind=kind):
                self.db.create_notification(
                    notification_id=f"n-{kind}", user_id=self.owner, kind=kind, title="Hello"
                )

    def test_an_approval_reaches_the_owners_bell(self) -> None:
        raise_event(self.db, Settings(), user_id=self.owner, event="approval_needed", opaque_id="a-1")
        self.assertEqual(self._kinds(), ["approval"])

    def test_a_tuner_alert_reaches_the_owners_bell(self) -> None:
        send = notify_owners(lambda: self.db, lambda: Settings())
        send("The antenna tuner isn't answering", "Check its power.", {"tuner_id": "t-1"})
        self.assertEqual(self._kinds(), ["live-antenna"])

    def test_the_upgrade_keeps_old_notices(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute(
            "CREATE TABLE user_notifications (id TEXT PRIMARY KEY, "
            "kind TEXT NOT NULL CHECK (kind IN ('recommendation', 'arrival')), title TEXT)"
        )
        conn.execute("CREATE INDEX idx_kind ON user_notifications(kind)")
        conn.execute("INSERT INTO user_notifications VALUES ('old', 'arrival', 'Kept')")
        _notification_kinds(None, conn)  # type: ignore[arg-type]
        _notification_kinds(None, conn)  # type: ignore[arg-type]
        conn.execute("INSERT INTO user_notifications VALUES ('a', 'approval', 't'), ('b', 'live-antenna', 't')")
        self.assertEqual(conn.execute("SELECT count(*) FROM user_notifications").fetchone()[0], 3)
        self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master WHERE name='idx_kind'").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
