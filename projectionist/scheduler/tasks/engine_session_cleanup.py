"""Idle task: delete engine session scratch folders that no play is using.

Each engine play writes HLS segments to ``<data>/engine/sessions/<id>``. A stop
removes its folder; this task stops sessions idle for a day (their media
token expired long before) and removes folders no live session owns, such as
those left by a restart or a player that never said stop. Native Play's
folders (``<data>/playback/sessions/<id>``) get the same sweep.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.engine.session import prune_engine_session_folders
from projectionist.library.db import Database
from projectionist.scheduler.engine import RUNS_ANYTIME, IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

TASK_NAME = "engine_session_cleanup"
INTERVAL_SECONDS = 60 * 60


async def run(
    db: Database,
    settings: Settings,
    should_stop: Callable[[], bool],
) -> Dict[str, Any]:
    del settings
    if should_stop():
        return {"status": "interrupted"}
    from projectionist.logging_config import resolve_data_dir

    data_dir = Path(getattr(run, "data_dir", None) or resolve_data_dir())
    result = prune_engine_session_folders(data_dir)
    from projectionist.playback.folders import prune_session_folders

    native_removed = prune_session_folders(db, data_dir)
    return {"status": "completed", **result, "native_removed": native_removed}


def register(scheduler: IdleScheduler) -> None:
    run.data_dir = scheduler._data_dir  # type: ignore[attr-defined]
    scheduler.register(
        TaskDefinition(
            name=TASK_NAME,
            run_interval_seconds=INTERVAL_SECONDS,
            playback=RUNS_ANYTIME,
            enabled=True,
            off_loop=True,
            run_fn=run,
            description=(
                "Deletes engine playback scratch folders (HLS segments) that no play is "
                "using: from a restart, a player that left without stopping, or a play "
                "idle for a day."
            ),
        )
    )
