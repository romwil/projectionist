"""Idle scheduler task: generate scrubber preview sprite sheets when idle.

Runs one title at a time at low priority (nice/ionice on the shared media slot)
and skips whenever anyone is watching or transcoding on Plex or Projectionist.
Disabled cleanly when the owner turns off scrubber thumbnails on Admin →
Library knowledge.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.engine.trickplay import TASK_NAME, drain_trickplay_queue
from projectionist.library.db import Database
from projectionist.scheduler.engine import ONLY_WHEN_QUIET, IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 30 * 60
BATCH_SIZE = 1
TIMEOUT_SECONDS = 15 * 60


async def run(
    db: Database,
    settings: Settings,
    should_stop: Callable[[], bool],
) -> Dict[str, Any]:
    if not bool(getattr(getattr(settings, "engine", None), "trickplay_enabled", True)):
        return {"status": "disabled", "processed": 0, "has_more": False, "batch_size": BATCH_SIZE}
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {"status": "skipped", "processed": 0, "has_more": False, "batch_size": BATCH_SIZE}
    from projectionist.logging_config import resolve_data_dir

    data_dir = Path(getattr(run, "data_dir", None) or resolve_data_dir())

    def locate(rating_key: str):
        from projectionist.engine.routes import describe_title

        return describe_title(settings, db, data_dir, rating_key, background=True)

    result = drain_trickplay_queue(
        db=db,
        settings=settings,
        data_dir=data_dir,
        locate=locate,
        should_stop=should_stop,
        limit=BATCH_SIZE,
    )
    result["batch_size"] = BATCH_SIZE
    logger.info(
        "Trickplay thumbs status=%s processed=%s has_more=%s",
        result.get("status"),
        result.get("processed"),
        result.get("has_more"),
    )
    return result


def register(scheduler: IdleScheduler) -> None:
    run.data_dir = scheduler._data_dir  # type: ignore[attr-defined]
    scheduler.register(
        TaskDefinition(
            name=TASK_NAME,
            run_interval_seconds=INTERVAL_SECONDS,
            playback=ONLY_WHEN_QUIET,
            enabled=True,
            timeout_seconds=TIMEOUT_SECONDS,
            run_fn=run,
            off_loop=True,
            description=(
                "Builds JPEG scrubber preview sprite sheets (10×10 frames, one every 10 s, "
                "240 px wide) for titles without Plex preview thumbnails. Runs one title at "
                "a time at low priority and never runs while anyone is watching or transcoding."
            ),
            items_per_cycle=BATCH_SIZE,
        )
    )
