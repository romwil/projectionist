"""Idle task: write an on-box household snapshot (PERF-002, OPS-009).

Writes ``DATA_DIR/backups/projectionist-auto-<stamp>.zip`` (settings.json plus a
WAL-safe SQLite copy) and keeps the newest ``DEFAULT_KEEP``. When the owner turns on
the off-box copy (``backup.offsite_*``), the snapshot is also copied to that folder,
checked, and pruned there. Nothing is uploaded. Restore is
``python -m projectionist.backups restore`` with the server stopped.

Default interval: 24 hours.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict

from projectionist.backups import (
    DEFAULT_KEEP,
    OffsiteError,
    OffsiteInterrupted,
    copy_snapshot_offsite,
    create_snapshot_file,
    prune_snapshots,
)
from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.scheduler.engine import IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 86400
# Writing the local snapshot (SQLite's backup()) runs without a heartbeat.
TIMEOUT_SECONDS = 60 * 60


async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted"}
    data_dir = Path(db.path).parent
    path = create_snapshot_file(data_dir)
    removed = prune_snapshots(data_dir, keep=DEFAULT_KEEP)
    logger.info("Household backup written: %s (pruned %d)", path.name, len(removed))
    result: Dict[str, Any] = {"status": "completed", "file": path.name, "pruned": len(removed)}
    backup = getattr(settings, "backup", None)
    if backup is not None and backup.offsite_enabled and backup.offsite_dir:
        try:
            copied = copy_snapshot_offsite(
                path, data_dir, Path(backup.offsite_dir), keep=backup.offsite_keep, should_stop=should_stop
            )
        except OffsiteInterrupted as error:
            # Not "interrupted": the scheduler retries those soon, and each retry would
            # write and prune another local snapshot.
            logger.info("Off-box backup copy stopped: %s", error)
            result["offsite_interrupted"] = str(error)
        except OffsiteError as error:
            logger.warning("Off-box backup copy failed: %s", error)
            result["offsite_error"] = str(error)
        except Exception as error:  # noqa: BLE001
            logger.warning("Off-box backup copy failed", exc_info=True)
            result["offsite_error"] = f"The off-box copy failed: {error}"
        else:
            logger.info("Off-box backup copy checked: %s (pruned %d)", copied["file"], copied["pruned"])
            result["offsite"] = copied["file"]
    return result


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name="household_backup",
            run_interval_seconds=INTERVAL_SECONDS,
            enabled=True,
            off_loop=True,
            timeout_seconds=TIMEOUT_SECONDS,
            run_fn=run,
            description=(
                "Writes a daily snapshot of settings and the database under "
                "DATA_DIR/backups and keeps the newest seven, and copies it to the "
                "off-box folder when that is on. Nothing is uploaded."
            ),
        )
    )
