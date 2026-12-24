"""Off-box copy of the daily household snapshot (PERF-016)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from projectionist import backups
from projectionist.config_store import BackupSettings, Settings
from projectionist.library.db import Database
from projectionist.web.owner_ops import OFFSITE_STALE_HOURS, backup_health, build_needs_attention


class OffsiteFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.data_dir = root / "config"
        self.dest = root / "offsite"
        self.data_dir.mkdir()
        self.dest.mkdir()
        (self.data_dir / "settings.json").write_text(json.dumps({"llm_provider": "ollama"}), encoding="utf-8")
        self.db = Database(self.data_dir / "projectionist.db")
        for uid in ("owner", "adult-a"):
            self.db.create_local_user(
                user_id=uid, display_name=uid, password_hash="x", role="owner" if uid == "owner" else "member"
            )

    def tearDown(self) -> None:
        os.chmod(self.dest, 0o700)
        self._tmp.cleanup()

    def snapshot(self, offset_days: int = 0) -> Path:
        return backups.create_snapshot_file(self.data_dir, now=1_700_000_000 + offset_days * 86400)


class CopyTests(OffsiteFixture):
    def test_copy_is_checked_renamed_and_pruned(self) -> None:
        for day in range(4):
            result = backups.copy_snapshot_offsite(self.snapshot(day), self.data_dir, self.dest, keep=2)
        copies = sorted(p.name for p in self.dest.iterdir())
        self.assertEqual(len(copies), 2)
        self.assertEqual(copies[-1], result["file"])
        self.assertFalse([p for p in copies if p.startswith(".partial-")])
        self.assertEqual(oct(stat.S_IMODE((self.dest / result["file"]).stat().st_mode)), "0o600")
        state = backups.read_offsite_state(self.data_dir)
        self.assertEqual(state["last_ok_file"], result["file"])
        self.assertEqual(state["last_error"], "")

    def test_a_partial_copy_left_by_a_crash_is_cleared(self) -> None:
        (self.dest / ".partial-projectionist-auto-20231114-000000.zip").write_bytes(b"half a file")
        backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest)
        self.assertEqual([p.name for p in self.dest.iterdir() if p.name.startswith(".partial-")], [])

    def test_a_copy_that_fails_its_check_is_not_kept(self) -> None:
        snapshot = self.snapshot()
        with mock.patch.object(backups, "verify_snapshot", side_effect=backups.OffsiteError("damaged")):
            with self.assertRaises(backups.OffsiteError):
                backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(backups.read_offsite_state(self.data_dir)["last_error"], "damaged")

    def test_verify_catches_a_damaged_database(self) -> None:
        bad = self.dest / "bad.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("projectionist.db", b"not a database")
        with self.assertRaises(backups.OffsiteError):
            backups.verify_snapshot(bad, self.data_dir)

    @unittest.skipIf(os.geteuid() == 0, "root writes through read-only folders")
    def test_a_folder_it_cannot_write_is_reported_and_recorded(self) -> None:
        os.chmod(self.dest, 0o500)
        check = backups.check_offsite_destination(self.dest, self.data_dir)
        self.assertFalse(check["ok"])
        self.assertIn("can't write", " ".join(check["problems"]))
        with self.assertRaises(backups.OffsiteError):
            backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest)
        self.assertIn("failed", backups.read_offsite_state(self.data_dir)["last_error"])

    def test_check_refuses_a_missing_folder_and_the_data_folder(self) -> None:
        self.assertFalse(backups.check_offsite_destination(self.dest / "nope", self.data_dir)["ok"])
        self.assertFalse(backups.check_offsite_destination(self.data_dir / "backups", self.data_dir)["ok"])
        self.assertFalse(backups.check_offsite_destination(Path("relative"), self.data_dir)["ok"])
        self.snapshot()
        good = backups.check_offsite_destination(self.dest, self.data_dir)
        self.assertTrue(good["ok"], good["problems"])
        self.assertGreater(good["need_bytes"], 0)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_the_daily_task_copies_when_on_and_not_when_off(self) -> None:
        from projectionist.scheduler.tasks import household_backup

        off = asyncio.run(household_backup.run(self.db, Settings(), lambda: False))
        self.assertNotIn("offsite", off)
        self.assertEqual(list(self.dest.iterdir()), [])
        on = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest)))
        out = asyncio.run(household_backup.run(self.db, on, lambda: False))
        self.assertEqual(out["status"], "completed")
        self.assertTrue((self.dest / out["offsite"]).is_file())

    def test_the_daily_task_still_completes_when_the_copy_fails(self) -> None:
        from projectionist.scheduler.tasks import household_backup

        gone = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest / "unmounted")))
        out = asyncio.run(household_backup.run(self.db, gone, lambda: False))
        self.assertEqual(out["status"], "completed")
        self.assertIn("isn't mounted", out["offsite_error"])
        self.assertEqual(len(backups.list_snapshots(self.data_dir)), 1)


class RestoreFromOffsiteTests(OffsiteFixture):
    def test_restoring_the_offsite_copy_keeps_a_removed_member_removed(self) -> None:
        snapshot = backups.create_snapshot_file(self.data_dir, now=time.time() - 60)
        copied = backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.db.delete_user("adult-a")
        result = backups.restore_snapshot(self.dest / copied["file"], self.data_dir)
        self.assertEqual(result["erasures_applied"], 1)
        with Database(self.data_dir / "projectionist.db").connect() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM users WHERE id='adult-a'").fetchone())
            self.assertIsNotNone(conn.execute("SELECT 1 FROM users WHERE id='owner'").fetchone())


class AttentionTests(OffsiteFixture):
    def _items(self, backup):
        return {
            item["id"]: item
            for item in build_needs_attention(
                secrets={"services": []}, setup={"items": []}, monday={"completed_at": 1}, failed=[], backup=backup
            )
        }

    def test_row_after_36_hours_and_not_before(self) -> None:
        on = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest)))
        now = time.time()
        backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest, now=now)
        fresh = backup_health(self.data_dir, None, settings=on, now=now + (OFFSITE_STALE_HOURS - 1) * 3600)
        self.assertNotIn("backup-offsite-stale", self._items(fresh))
        stale = backup_health(self.data_dir, None, settings=on, now=now + OFFSITE_STALE_HOURS * 3600)
        row = self._items(stale)["backup-offsite-stale"]
        self.assertEqual(row["severity"], "high")
        self.assertIn("36 hours", row["title"])
        self.assertEqual(row["to"], "/admin/overview#admin-backup-offsite")

    def test_row_when_on_without_any_copy_and_none_when_off(self) -> None:
        on = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest)))
        self.assertIn("backup-offsite-stale", self._items(backup_health(self.data_dir, None, settings=on)))
        self.assertNotIn("backup-offsite-stale", self._items(backup_health(self.data_dir, None, settings=Settings())))


class SettingsTests(unittest.TestCase):
    def test_defaults_and_bounds(self) -> None:
        self.assertFalse(Settings().backup.offsite_enabled)
        self.assertEqual(Settings().backup.offsite_dir, "/backups")
        self.assertEqual(Settings.from_mapping({"backup": {"offsite_keep": 0}}).backup.offsite_keep, 1)
        self.assertEqual(Settings.from_mapping({"backup": {"offsite_keep": "x"}}).backup.offsite_keep, 14)

    def test_settings_put_keeps_the_offsite_section(self) -> None:
        from projectionist.web.setup import preserve_backup_settings

        existing = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir="/backups", offsite_keep=9))
        merged = {"llm_provider": "ollama"}
        preserve_backup_settings(existing, merged)
        self.assertEqual(Settings.from_mapping(merged).backup.offsite_keep, 9)


if __name__ == "__main__":
    unittest.main()
