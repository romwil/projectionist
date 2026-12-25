"""On-box household backups and restore (PERF-002, OPS-009).

``household_backup`` (scheduler) writes a snapshot zip under
``DATA_DIR/backups`` every day and keeps the newest few. The zip is the same
shape as Admin → Backup → Download: ``settings.json`` plus a WAL-safe copy of
the SQLite database made with SQLite's online ``backup()`` API.

Restore is offline. Stop Projectionist, then run::

    python -m projectionist.backups restore --data-dir /config --from /config/backups/<zip> --yes

Restore checks the zip, runs ``PRAGMA integrity_check`` on the database copy,
re-applies every erasure in ``DATA_DIR/privacy-erasures.json`` to the staged
copy (so a removed account or a "Delete my data" does not come back), moves
the current files into ``DATA_DIR/backups/pre-restore-<stamp>/`` (nothing is
deleted), and only then puts the snapshot in place. Nothing is uploaded
anywhere; backups stay on the same disk as the data unless you copy them off.
"""

from __future__ import annotations

import argparse
import calendar
import json
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from pathlib import Path
from typing import IO, Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

BACKUP_DIR_NAME = "backups"
AUTO_PREFIX = "projectionist-auto-"
DEFAULT_KEEP = 7
DB_NAMES = ("projectionist.db", "curatorx.db", "mediacurator.db")
SQLITE_SIDECARS = ("-wal", "-shm", "-journal")

README_TEXT = (
    "Projectionist snapshot\n"
    "======================\n"
    "Contains settings.json (secrets encrypted at rest when a secrets key is set)\n"
    "and a WAL-safe copy of the library SQLite database.\n"
    "Restore: stop Projectionist, then run\n"
    "  python -m projectionist.backups restore --data-dir /config --from <this zip> --yes\n"
    "Keep PROJECTIONIST_SECRETS_KEY (or the session secret) with this backup;\n"
    "without it, saved service keys cannot be decrypted after a restore.\n"
)


class RestoreError(RuntimeError):
    """A snapshot could not be restored; nothing in the data dir was changed."""


def resolve_db_path(data_dir: Path) -> Path:
    """Same choice as startup: skip empty or invalid files, refuse two real databases."""
    from projectionist.dbfiles import resolve_database_path

    return resolve_database_path(data_dir)


def backup_dir(data_dir: Path) -> Path:
    return Path(data_dir) / BACKUP_DIR_NAME


def _stamp(now: Optional[float] = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.gmtime(time.time() if now is None else now))


def write_snapshot_zip(data_dir: Path, target: IO[bytes], *, stamp: Optional[str] = None) -> Dict[str, Any]:
    """Write settings.json + an online SQLite copy into ``target`` as a zip."""
    data_dir = Path(data_dir)
    settings_path = data_dir / "settings.json"
    db_path = resolve_db_path(data_dir)
    stamp = stamp or _stamp()
    meta: Dict[str, Any] = {
        "settings_included": False,
        "db_included": False,
        "db_name": db_path.name if db_path.exists() else "",
        "generated_at": stamp,
    }
    with zipfile.ZipFile(target, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        if settings_path.is_file():
            zf.write(settings_path, arcname="settings.json")
            meta["settings_included"] = True
        if db_path.is_file():
            with tempfile.TemporaryDirectory(dir=data_dir, prefix=".snapshot-") as tmp_dir:
                tmp = Path(tmp_dir) / db_path.name
                src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
                try:
                    dst = sqlite3.connect(str(tmp))
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()
                finally:
                    src.close()
                zf.write(tmp, arcname=db_path.name)
            meta["db_included"] = True
        zf.writestr("README.txt", README_TEXT)
        zf.writestr("manifest.json", json.dumps(meta, sort_keys=True))
    return meta


def create_snapshot_file(
    data_dir: Path,
    *,
    prefix: str = AUTO_PREFIX,
    now: Optional[float] = None,
) -> Path:
    """Write one snapshot zip into ``DATA_DIR/backups`` (owner-only file mode)."""
    target_dir = backup_dir(data_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = _stamp(now)
    final = target_dir / f"{prefix}{stamp}.zip"
    fd, tmp_name = tempfile.mkstemp(dir=target_dir, prefix=".partial-", suffix=".zip")
    try:
        with os.fdopen(fd, "wb") as handle:
            write_snapshot_zip(data_dir, handle, stamp=stamp)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, final)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return final


def list_snapshots(data_dir: Path, *, prefix: str = AUTO_PREFIX) -> List[Path]:
    """Snapshot zips with ``prefix``, newest first."""
    target_dir = backup_dir(data_dir)
    if not target_dir.is_dir():
        return []
    files = [p for p in target_dir.glob(f"{prefix}*.zip") if p.is_file()]
    return sorted(files, key=lambda p: p.name, reverse=True)


def prune_snapshots(data_dir: Path, *, keep: int = DEFAULT_KEEP, prefix: str = AUTO_PREFIX) -> List[Path]:
    """Delete all but the newest ``keep`` automatic snapshots. Returns removed paths."""
    removed: List[Path] = []
    for old in list_snapshots(data_dir, prefix=prefix)[max(1, int(keep)):]:
        try:
            old.unlink()
            removed.append(old)
        except OSError:
            logger.warning("Could not prune old backup %s", old.name, exc_info=True)
    return removed


def latest_snapshot_at(data_dir: Path) -> Optional[float]:
    """mtime of the newest automatic snapshot, or None."""
    snapshots = list_snapshots(data_dir)
    if not snapshots:
        return None
    try:
        return snapshots[0].stat().st_mtime
    except OSError:
        return None


OFFSITE_STATE_NAME = "offsite-state.json"
OFFSITE_PARTIAL_PREFIX = ".partial-"
OFFSITE_BUSY_MESSAGE = "An off-box copy is already running. Try again when it finishes."
_COPY_CHUNK = 1024 * 1024
# SQLite virtual-machine steps between should_stop calls during the integrity check.
_PROGRESS_STEPS = 100_000

_offsite_lock = threading.Lock()


class OffsiteError(RuntimeError):
    """The off-box copy could not be made or failed its check."""


class OffsiteBusyError(OffsiteError):
    """Another off-box copy is running in this process."""


class OffsiteInterrupted(OffsiteError):
    """``should_stop`` asked the copy to stop; it is not a failed copy."""


def offsite_copy_running() -> bool:
    return _offsite_lock.locked()


def _check_stop(should_stop: Optional[Callable[[], bool]]) -> None:
    if should_stop is not None and should_stop():
        raise OffsiteInterrupted("The off-box copy stopped because Projectionist is busy.")


def verify_snapshot(zip_path: Path, scratch_dir: Path, *, should_stop: Optional[Callable[[], bool]] = None) -> str:
    """Check a snapshot zip end to end: every member's CRC, then the database's integrity.

    Returns the database member name. ``scratch_dir`` is where the database is
    unpacked for the check (the data dir: ``/tmp`` may be smaller than the database).
    ``should_stop`` is called for every chunk read and during the integrity check;
    when it returns True the check stops with ``OffsiteInterrupted``.
    """
    try:
        archive = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as error:
        raise OffsiteError(f"The copy is not a readable zip: {error}") from error
    with archive, tempfile.TemporaryDirectory(dir=scratch_dir, prefix=".verify-") as tmp:
        db_name = _db_member(archive.namelist())
        if db_name is None:
            raise OffsiteError("The copy has no database in it.")
        db_copy = Path(tmp) / "check.db"
        for info in archive.infolist():
            try:
                with archive.open(info) as member, open(db_copy if info.filename == db_name else os.devnull, "wb") as out:
                    while chunk := member.read(_COPY_CHUNK):
                        out.write(chunk)
                        _check_stop(should_stop)
            except (OSError, EOFError, zipfile.BadZipFile, zlib.error) as error:
                raise OffsiteError(f"The copy is damaged or could not be read back ({info.filename}: {error}).") from error
        stopped = False

        def progress() -> int:
            nonlocal stopped
            stopped = bool(should_stop is not None and should_stop())
            return 1 if stopped else 0

        try:
            _check_sqlite(db_copy, progress=progress if should_stop is not None else None)
        except RestoreError as error:
            if stopped:
                raise OffsiteInterrupted("The off-box copy stopped because Projectionist is busy.") from error
            raise OffsiteError(str(error)) from error
    return db_name


def check_offsite_destination(dest_dir: Path, data_dir: Path) -> Dict[str, Any]:
    """Can ``dest_dir`` take the next copy? Writable, and room for it with some to spare."""
    dest = Path(str(dest_dir or "").strip() or ".")
    out: Dict[str, Any] = {"dir": str(dest_dir or ""), "ok": False, "problems": [], "free_bytes": None, "need_bytes": None}
    if not str(dest_dir or "").strip():
        out["problems"].append("Choose a folder.")
        return out
    if not dest.is_absolute():
        out["problems"].append("Use a full path inside the container, such as /backups.")
        return out
    if not dest.is_dir():
        out["problems"].append(f"{dest} doesn't exist. Mount a folder on other storage there first.")
        return out
    try:
        if dest.resolve() == Path(data_dir).resolve() or Path(data_dir).resolve() in dest.resolve().parents:
            out["problems"].append("That folder is inside the data folder. Pick one on other storage.")
    except OSError:
        pass
    probe = dest / f"{OFFSITE_PARTIAL_PREFIX}probe-{os.getpid()}"
    try:
        probe.write_bytes(b"projectionist")
        probe.unlink(missing_ok=True)
    except OSError as error:
        out["problems"].append(f"Projectionist can't write to {dest}: {error.strerror or error}.")
    try:
        out["free_bytes"] = shutil.disk_usage(dest).free
    except OSError:
        pass
    latest = list_snapshots(data_dir)
    if latest:
        try:
            out["need_bytes"] = latest[0].stat().st_size
        except OSError:
            pass
    if out["free_bytes"] is not None and out["need_bytes"] and out["free_bytes"] < out["need_bytes"] * 2:
        out["problems"].append("There's less free space than two copies need.")
    out["ok"] = not out["problems"]
    return out


def read_offsite_state(data_dir: Path, dest_dir: Optional[Path | str] = None) -> Dict[str, Any]:
    """The last off-box result. With ``dest_dir``, a result recorded for another folder doesn't count."""
    path = backup_dir(data_dir) / OFFSITE_STATE_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if dest_dir is not None and data.get("dir") != str(Path(str(dest_dir).strip())):
        return {}
    return data


def _write_offsite_state(data_dir: Path, state: Dict[str, Any]) -> None:
    target = backup_dir(data_dir)
    target.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target, prefix=".offsite-state-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(state, handle, sort_keys=True)
    os.replace(tmp_name, target / OFFSITE_STATE_NAME)


def copy_snapshot_offsite(
    snapshot: Path,
    data_dir: Path,
    dest_dir: Path,
    *,
    keep: int = 14,
    now: Optional[float] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Copy one snapshot to ``dest_dir``, check the copy, then prune old copies there.

    The copy is written as ``.partial-<name>`` and renamed only after it passes
    ``verify_snapshot``, so a crash or a full disk never leaves a file that looks
    finished. The outcome is kept in ``backups/offsite-state.json`` for Admin.
    One copy runs at a time; a second caller gets ``OffsiteBusyError`` and
    nothing is recorded for it. ``should_stop`` is called for every chunk copied
    and checked; when it returns True the partial copy is removed and
    ``OffsiteInterrupted`` is raised (recorded as ``last_interrupted_at``, not an error).
    """
    if not _offsite_lock.acquire(blocking=False):
        raise OffsiteBusyError(OFFSITE_BUSY_MESSAGE)
    try:
        return _copy_snapshot_offsite(snapshot, Path(data_dir), Path(dest_dir), keep=keep, now=now, should_stop=should_stop)
    finally:
        _offsite_lock.release()


def _copy_snapshot_offsite(
    snapshot: Path,
    data_dir: Path,
    dest: Path,
    *,
    keep: int,
    now: Optional[float],
    should_stop: Optional[Callable[[], bool]],
) -> Dict[str, Any]:
    now = time.time() if now is None else float(now)
    snapshot = Path(snapshot)
    state = read_offsite_state(data_dir, dest)
    state.update({"dir": str(dest), "last_attempt_at": now})
    try:
        if not dest.is_dir():
            raise OffsiteError(f"{dest} doesn't exist or isn't mounted.")
        for leftover in dest.glob(f"{OFFSITE_PARTIAL_PREFIX}*"):
            leftover.unlink(missing_ok=True)
        partial = dest / f"{OFFSITE_PARTIAL_PREFIX}{snapshot.name}"
        final = dest / snapshot.name
        try:
            with open(snapshot, "rb") as src, open(partial, "wb") as dst:
                while chunk := src.read(_COPY_CHUNK):
                    dst.write(chunk)
                    _check_stop(should_stop)
                dst.flush()
                os.fsync(dst.fileno())
            try:
                os.chmod(partial, 0o600)
            except OSError:
                logger.info("Could not chmod the off-box copy %s to 0600 (the share doesn't allow it); keeping it", partial.name)
            verify_snapshot(partial, data_dir, should_stop=should_stop)
            os.replace(partial, final)
        finally:
            partial.unlink(missing_ok=True)
        size = final.stat().st_size
        removed = []
        copies = sorted((p for p in dest.glob(f"{AUTO_PREFIX}*.zip") if p.is_file()), key=lambda p: p.name, reverse=True)
        for old in copies[max(1, int(keep)):]:
            try:
                old.unlink()
                removed.append(old.name)
            except OSError:
                logger.warning("Could not prune old off-box copy %s", old.name, exc_info=True)
    except OffsiteInterrupted:
        state["last_interrupted_at"] = now
        _write_offsite_state(data_dir, state)
        raise
    except OffsiteError as error:
        state.update({"last_error": str(error), "last_error_at": now})
        _write_offsite_state(data_dir, state)
        raise
    except OSError as error:
        failed = OffsiteError(f"Copying to {dest} failed: {error.strerror or error}.")
        state.update({"last_error": str(failed), "last_error_at": now})
        _write_offsite_state(data_dir, state)
        raise failed from error
    state.update({"last_ok_at": now, "last_ok_file": final.name, "last_ok_size": size, "last_error": "", "last_error_at": None})
    _write_offsite_state(data_dir, state)
    return {"file": final.name, "size": size, "pruned": len(removed)}


def _db_member(names: Sequence[str]) -> Optional[str]:
    for name in DB_NAMES:
        if name in names:
            return name
    return None


def _check_sqlite(path: Path, *, progress: Optional[Callable[[], int]] = None) -> None:
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            if progress is not None:
                conn.set_progress_handler(progress, _PROGRESS_STEPS)
            row = conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError as error:
        raise RestoreError(f"The database in this snapshot is not readable: {error}") from error
    if not row or str(row[0]).lower() != "ok":
        raise RestoreError("The database in this snapshot failed SQLite's integrity check.")


def restore_snapshot(zip_path: Path, data_dir: Path, *, now: Optional[float] = None) -> Dict[str, Any]:
    """Replace the data dir's settings.json and database with a snapshot's copies.

    The server must be stopped first. Current files move to
    ``backups/pre-restore-<stamp>/``; nothing is deleted.
    """
    zip_path = Path(zip_path)
    data_dir = Path(data_dir)
    if not zip_path.is_file():
        raise RestoreError(f"Snapshot not found: {zip_path}")
    if not data_dir.is_dir():
        raise RestoreError(f"Data directory not found: {data_dir}")
    try:
        archive = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as error:
        raise RestoreError("This file is not a Projectionist snapshot zip.") from error
    with archive, tempfile.TemporaryDirectory(dir=data_dir, prefix=".restore-") as staging_name:
        names = archive.namelist()
        db_name = _db_member(names)
        if db_name is None:
            raise RestoreError("This snapshot has no database file in it.")
        staging = Path(staging_name)
        archive.extract(db_name, staging)
        has_settings = "settings.json" in names
        if has_settings:
            archive.extract("settings.json", staging)
            try:
                json.loads((staging / "settings.json").read_text(encoding="utf-8"))
            except ValueError as error:
                raise RestoreError("settings.json in this snapshot is not valid JSON.") from error
        _check_sqlite(staging / db_name)
        reapplied = _reapply_erasures(data_dir, staging / db_name, _snapshot_time(archive, names))

        aside = backup_dir(data_dir) / f"pre-restore-{_stamp(now)}"
        aside.mkdir(parents=True, exist_ok=False)
        moved: List[str] = []
        current = [data_dir / name for name in DB_NAMES]
        current += [Path(f"{p}{suffix}") for p in list(current) for suffix in SQLITE_SIDECARS]
        if has_settings:
            current.append(data_dir / "settings.json")
        for path in current:
            if path.exists():
                shutil.move(str(path), str(aside / path.name))
                moved.append(path.name)
        os.replace(staging / db_name, data_dir / db_name)
        if has_settings:
            os.replace(staging / "settings.json", data_dir / "settings.json")
            os.chmod(data_dir / "settings.json", 0o600)
    logger.warning("Restored %s into %s; previous files are in %s", zip_path.name, data_dir, aside)
    return {
        "restored_db": db_name,
        "restored_settings": has_settings,
        "previous_files_dir": str(aside),
        "previous_files": moved,
        **reapplied,
    }


def _snapshot_time(archive: zipfile.ZipFile, names: Sequence[str]) -> Optional[float]:
    """When the snapshot was taken (UTC), from its manifest; None if unknown."""
    if "manifest.json" not in names:
        return None
    try:
        meta = json.loads(archive.read("manifest.json").decode("utf-8"))
        return float(calendar.timegm(time.strptime(str(meta["generated_at"]), "%Y%m%d-%H%M%S")))
    except (KeyError, ValueError, TypeError):
        return None


def _reapply_erasures(data_dir: Path, staged_db: Path, snapshot_at: Optional[float]) -> Dict[str, Any]:
    """Strip accounts and data erased since the snapshot from the staged copy.

    A removed account never comes back through restore. Refuses when the
    ledger cannot be read, rather than restoring rows that may be erased.
    """
    from projectionist.privacy import erasures

    if list(Path(data_dir).glob("privacy-erasures.unreadable-*.json")):
        raise RestoreError(
            "An erasure ledger in the data folder could not be read. Fix or merge it "
            "into privacy-erasures.json before restoring, so erased accounts stay erased."
        )
    try:
        entries = erasures.load_erasures(data_dir)
    except (OSError, ValueError) as error:
        raise RestoreError(f"privacy-erasures.json is unreadable: {error}") from error
    if not entries:
        return {"erasures_applied": 0, "rows_removed": 0}
    try:
        return erasures.apply_erasures(staged_db, entries, snapshot_at=snapshot_at)
    except sqlite3.Error as error:
        raise RestoreError(f"Could not re-apply erasures to this snapshot: {error}") from error


def _main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m projectionist.backups",
        description="Create, list, or restore on-box Projectionist snapshots.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("create", "list", "restore"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "/config"))
        if name == "restore":
            cmd.add_argument("--from", dest="source", required=True, help="Snapshot zip to restore")
            cmd.add_argument(
                "--yes",
                action="store_true",
                help="Confirm that Projectionist is stopped and the data dir may be replaced",
            )
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir)
    if args.command == "create":
        print(create_snapshot_file(data_dir, prefix="projectionist-manual-"))
        return 0
    if args.command == "list":
        for prefix in (AUTO_PREFIX, "projectionist-manual-"):
            for path in list_snapshots(data_dir, prefix=prefix):
                print(path)
        return 0
    if not args.yes:
        print(
            "Restore replaces settings.json and the database in "
            f"{data_dir}. Stop Projectionist first, then re-run with --yes.",
            file=sys.stderr,
        )
        return 2
    try:
        result = restore_snapshot(Path(args.source), data_dir)
    except RestoreError as error:
        print(f"Restore refused: {error}", file=sys.stderr)
        return 1
    print(f"Restored {result['restored_db']}. Previous files: {result['previous_files_dir']}")
    if result.get("erasures_applied"):
        print(f"Re-applied {result['erasures_applied']} erasure(s) recorded since accounts were removed or purged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
