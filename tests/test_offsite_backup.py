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
import zlib
from pathlib import Path
from unittest import mock

from projectionist import backups
from projectionist.config_store import BackupSettings, Settings, save_settings, save_settings_section
from projectionist.library.db import Database
from projectionist.web.owner_ops import OFFSITE_STALE_HOURS, backup_health, build_needs_attention
from tests.test_phase6_owner_ops import _Household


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

    def test_a_share_that_refuses_chmod_still_keeps_the_copy(self) -> None:
        snapshot = self.snapshot()
        with mock.patch.object(backups.os, "chmod", side_effect=PermissionError(1, "Operation not permitted")):
            result = backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.assertTrue((self.dest / result["file"]).is_file())
        self.assertEqual(backups.read_offsite_state(self.data_dir)["last_error"], "")

    def test_an_error_outside_the_copy_itself_is_recorded(self) -> None:
        (self.dest / ".partial-stuck").mkdir()
        with self.assertRaises(backups.OffsiteError):
            backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest)
        self.assertIn("failed", backups.read_offsite_state(self.data_dir)["last_error"])

    def test_a_second_copy_is_refused_and_leaves_the_first_ones_partial_alone(self) -> None:
        running = self.dest / ".partial-projectionist-auto-20231114-000000.zip"
        running.write_bytes(b"being written")
        with backups._offsite_lock:
            self.assertTrue(backups.offsite_copy_running())
            with self.assertRaises(backups.OffsiteBusyError):
                backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest)
        self.assertTrue(running.is_file())
        self.assertEqual(backups.read_offsite_state(self.data_dir), {})
        self.assertFalse(backups.offsite_copy_running())

    def test_the_copy_and_the_check_call_should_stop_while_they_run(self) -> None:
        snapshot = self.snapshot()
        size = snapshot.stat().st_size
        calls = []
        with mock.patch.object(backups, "_COPY_CHUNK", 64), mock.patch.object(backups, "_PROGRESS_STEPS", 2**31 - 1):
            backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest, should_stop=lambda: bool(calls.append(1)))
        self.assertGreater(len(calls), size // 64, "verify reads the copy back in chunks too")

    def test_should_stop_mid_copy_removes_the_partial_and_is_not_an_error(self) -> None:
        snapshot = self.snapshot()
        calls = []

        def stop_on_third() -> bool:
            calls.append(1)
            return len(calls) >= 3

        with mock.patch.object(backups, "_COPY_CHUNK", 64):
            with self.assertRaises(backups.OffsiteInterrupted):
                backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest, should_stop=stop_on_third)
        self.assertEqual(list(self.dest.iterdir()), [])
        state = backups.read_offsite_state(self.data_dir, self.dest)
        self.assertIn("last_interrupted_at", state)
        self.assertFalse(state.get("last_error"))

    def test_should_stop_is_polled_during_the_integrity_check(self) -> None:
        zip_path = self.dest / "check.zip"
        zip_path.write_bytes(self.snapshot().read_bytes())
        reads = []
        with mock.patch.object(backups, "_PROGRESS_STEPS", 2**31 - 1):
            backups.verify_snapshot(zip_path, self.data_dir, should_stop=lambda: bool(reads.append(1)))
        calls = []

        def stop_after_reading() -> bool:
            calls.append(1)
            return len(calls) > len(reads)

        with mock.patch.object(backups, "_PROGRESS_STEPS", 1):
            with self.assertRaises(backups.OffsiteInterrupted):
                backups.verify_snapshot(zip_path, self.data_dir, should_stop=stop_after_reading)

    def test_a_share_that_refuses_chmod_is_logged(self) -> None:
        snapshot = self.snapshot()
        with mock.patch.object(backups.os, "chmod", side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertLogs("projectionist.backups", "INFO") as logs:
                backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.assertTrue(any("chmod" in line for line in logs.output), logs.output)

    def test_a_damaged_copy_is_a_recorded_offsite_error(self) -> None:
        snapshot = self.snapshot()
        data = bytearray(snapshot.read_bytes())
        middle = len(data) // 2
        data[middle : middle + 64] = bytes(64)
        damaged = self.dest / "damaged.zip"
        damaged.write_bytes(bytes(data))
        with self.assertRaises(backups.OffsiteError):
            backups.verify_snapshot(damaged, self.data_dir)
        with mock.patch.object(zipfile.ZipExtFile, "read", side_effect=zlib.error("invalid stored block lengths")):
            with self.assertRaises(backups.OffsiteError):
                backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.assertIn("invalid stored block lengths", backups.read_offsite_state(self.data_dir)["last_error"])
        with mock.patch.object(zipfile.ZipExtFile, "read", side_effect=zipfile.BadZipFile("Bad CRC-32")):
            with self.assertRaises(backups.OffsiteError):
                backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.assertIn("Bad CRC-32", backups.read_offsite_state(self.data_dir)["last_error"])

    def test_a_result_for_another_folder_does_not_count(self) -> None:
        backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest)
        self.assertEqual(backups.read_offsite_state(self.data_dir, self.dest)["dir"], str(self.dest))
        self.assertEqual(backups.read_offsite_state(self.data_dir, self.dest.parent / "elsewhere"), {})
        self.assertEqual(backups.read_offsite_state(self.data_dir, f"{self.dest}/")["dir"], str(self.dest))

    def test_a_result_without_a_folder_counts_for_none(self) -> None:
        backups._write_offsite_state(self.data_dir, {"last_ok_at": 1.0, "last_error": ""})
        self.assertEqual(backups.read_offsite_state(self.data_dir, self.dest), {})
        snapshot = self.snapshot()
        with mock.patch.object(backups, "verify_snapshot", side_effect=backups.OffsiteError("damaged")):
            with self.assertRaises(backups.OffsiteError):
                backups.copy_snapshot_offsite(snapshot, self.data_dir, self.dest)
        self.assertNotIn("last_ok_at", backups.read_offsite_state(self.data_dir, self.dest))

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

    def test_the_daily_task_completes_whatever_the_copy_raises(self) -> None:
        from projectionist.scheduler.tasks import household_backup

        on = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest)))
        with mock.patch.object(household_backup, "copy_snapshot_offsite", side_effect=ValueError("odd")):
            out = asyncio.run(household_backup.run(self.db, on, lambda: False))
        self.assertEqual(out["status"], "completed")
        self.assertIn("odd", out["offsite_error"])
        with backups._offsite_lock:
            out = asyncio.run(household_backup.run(self.db, on, lambda: False))
        self.assertEqual(out["offsite_error"], backups.OFFSITE_BUSY_MESSAGE)

    def test_the_daily_task_stops_cleanly_when_asked_mid_copy(self) -> None:
        from projectionist.scheduler.tasks import household_backup

        on = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest)))
        calls = []

        def busy_after_start() -> bool:
            calls.append(1)
            return len(calls) > 1

        out = asyncio.run(household_backup.run(self.db, on, busy_after_start))
        self.assertEqual(out["status"], "completed")
        self.assertNotIn("offsite_error", out)
        self.assertIn("offsite_interrupted", out)
        self.assertEqual(len(backups.list_snapshots(self.data_dir)), 1)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_the_daily_task_has_room_for_a_large_snapshot(self) -> None:
        from projectionist.scheduler.tasks import household_backup

        scheduler = mock.Mock()
        household_backup.register(scheduler)
        self.assertGreaterEqual(scheduler.register.call_args.args[0].timeout_seconds, 3600)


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
        self.assertEqual(row["to"], "/admin/system/health#admin-backup-offsite")

    def test_row_when_on_without_any_copy_and_none_when_off(self) -> None:
        on = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest)))
        self.assertIn("backup-offsite-stale", self._items(backup_health(self.data_dir, None, settings=on)))
        self.assertNotIn("backup-offsite-stale", self._items(backup_health(self.data_dir, None, settings=Settings())))

    def test_a_copy_in_the_old_folder_does_not_count_for_a_new_one(self) -> None:
        now = time.time()
        backups.copy_snapshot_offsite(self.snapshot(), self.data_dir, self.dest, now=now)
        moved = Settings(backup=BackupSettings(offsite_enabled=True, offsite_dir=str(self.dest.parent / "new")))
        health = backup_health(self.data_dir, None, settings=moved, now=now + 60)
        self.assertIsNone(health["offsite_last_ok_at"])
        self.assertIn("backup-offsite-stale", self._items(health))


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


class SectionSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.path = self.data_dir / "settings.json"
        self.path.write_text(json.dumps({"llm_provider": "ollama", "plex_url": ""}), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_only_the_section_is_written(self) -> None:
        saved = save_settings_section(self.data_dir, "backup", {"offsite_enabled": True, "offsite_keep": 0})
        self.assertEqual(saved, {"offsite_enabled": True, "offsite_dir": "/backups", "offsite_keep": 1})
        on_disk = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk, {"llm_provider": "ollama", "plex_url": "", "backup": saved})

    def test_a_whole_settings_save_keeps_the_section_on_disk(self) -> None:
        stale = Settings.load(self.path)
        save_settings_section(self.data_dir, "backup", {"offsite_enabled": True, "offsite_dir": "/mnt/copy"})
        save_settings(self.data_dir, stale)
        self.assertEqual(Settings.load(self.path).backup.offsite_dir, "/mnt/copy")

    def test_a_section_save_waits_for_the_settings_write_lock(self) -> None:
        import threading

        from projectionist import config_store

        done = threading.Event()
        with config_store._settings_write_lock:
            worker = threading.Thread(
                target=lambda: (save_settings_section(self.data_dir, "backup", {"offsite_keep": 5}), done.set())
            )
            worker.start()
            self.assertFalse(done.wait(0.3))
        worker.join(5)
        self.assertTrue(done.is_set())
        self.assertEqual(Settings.load(self.path).backup.offsite_keep, 5)

    def test_a_section_save_leaves_environment_backed_fields_to_the_environment(self) -> None:
        from projectionist.config_store import load_merged_settings

        with mock.patch.dict(os.environ, {"PROJECTIONIST_ARRIVALS_POLL_MINUTES": "37"}):
            self.assertEqual(load_merged_settings(self.data_dir).arrivals_poll_minutes, 37)
            save_settings_section(self.data_dir, "backup", {"offsite_enabled": True})
            self.assertEqual(load_merged_settings(self.data_dir).arrivals_poll_minutes, 37)
        self.assertNotIn("arrivals_poll_minutes", json.loads(self.path.read_text(encoding="utf-8")))

    def test_other_sections_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            save_settings_section(self.data_dir, "features", {"live_studio": True})


class OffsiteRouteTests(_Household):
    def setUp(self) -> None:
        super().setUp()
        self._outside = tempfile.TemporaryDirectory()
        self.addCleanup(self._outside.cleanup)
        self.dest = Path(self._outside.name) / "offsite-dest"
        self.dest.mkdir()
        self.client = self._client_for("owner")

    def _turn_on(self) -> None:
        resp = self.client.put("/api/admin/backup/offsite", json={"enabled": True, "dir": str(self.dest), "keep": 3})
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_saving_writes_only_the_backup_section(self) -> None:
        before = json.loads((self.data_dir / "settings.json").read_text(encoding="utf-8"))
        self._turn_on()
        after = json.loads((self.data_dir / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(after) - set(before), {"backup"})
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual(after["backup"]["offsite_dir"], str(self.dest))

    def test_changing_folder_drops_the_old_folders_result(self) -> None:
        self._turn_on()
        self.assertEqual(self.client.post("/api/admin/backup/offsite/copy").status_code, 200)
        other = self.dest.parent / "offsite-other"
        other.mkdir()
        resp = self.client.put("/api/admin/backup/offsite", json={"enabled": True, "dir": str(other), "keep": 3})
        self.assertEqual(resp.json()["state"], {})

    def test_a_failed_copy_now_keeps_the_local_backups(self) -> None:
        self._turn_on()
        for day in range(9):
            backups.create_snapshot_file(self.data_dir, now=1_700_000_000 + day * 86400)
        self.dest.rmdir()
        resp = self.client.post("/api/admin/backup/offsite/copy")
        self.assertEqual(resp.status_code, 502, resp.text)
        self.assertEqual(len(backups.list_snapshots(self.data_dir)), 10)
        self.dest.mkdir()
        self.assertEqual(self.client.post("/api/admin/backup/offsite/copy").status_code, 200)
        self.assertEqual(len(backups.list_snapshots(self.data_dir)), backups.DEFAULT_KEEP)

    def test_copy_now_while_a_copy_runs_is_refused(self) -> None:
        self._turn_on()
        with backups._offsite_lock:
            resp = self.client.post("/api/admin/backup/offsite/copy")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.json()["detail"], backups.OFFSITE_BUSY_MESSAGE)
        self.assertEqual(backups.list_snapshots(self.data_dir), [])


if __name__ == "__main__":
    unittest.main()
