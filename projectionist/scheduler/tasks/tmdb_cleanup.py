"""Daily: take out what older versions kept from TMDB, once the owner has said yes."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from projectionist.config_store import Settings
from projectionist.library import tmdb_cleanup
from projectionist.library.db import Database
from projectionist.logging_config import resolve_data_dir
from projectionist.scheduler.engine import IdleScheduler
from projectionist.scheduler.tasks.base_augmentation import register_severity_task

logger = logging.getLogger(__name__)

TASK_NAME = "tmdb_cleanup"
INTERVAL_SECONDS = 86400


async def run(
    db: Database, settings: Settings, should_stop: Callable[[], bool], data_dir: Optional[Path] = None
) -> Dict[str, Any]:
    del settings
    if should_stop():
        return {"status": "interrupted"}
    if tmdb_cleanup.needs_owner(db):
        return {"status": "skipped", "reason": "waiting_for_owner"}
    gone = tmdb_cleanup.clean(db, Path(data_dir or resolve_data_dir()))
    if any(gone.values()):
        logger.info("TMDB clean-up: %s", ", ".join(f"{kind} {count}" for kind, count in gone.items() if count))
    return {"status": "completed", "enriched": sum(gone.values()), **gone}


def register(scheduler: IdleScheduler) -> None:
    register_severity_task(
        scheduler,
        name=TASK_NAME,
        priority="P2",
        run_fn=run,
        run_interval_seconds=INTERVAL_SECONDS,
        enabled=True,
        off_loop=True,
        description=(
            "Takes out what older versions kept from TMDB, which may not be kept over six months. "
            "Starts once you agree on Admin → System → Health."
        ),
    )
