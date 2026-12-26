"""Idle task: refresh the antenna guide from every provider (Live Antenna).

Runs every 6 hours and soon after startup. The HDHomeRun guide keeps its own
20–28 hour rhythm inside the run, as SiliconDust asks. A failed provider keeps
its last good guide; the reason shows on its Admin card.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.scheduler.engine import RUNS_ANYTIME, IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 6 * 3600
TASK_NAME = "live_ota_guide_refresh"


async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted"}
    if not settings.features.live_ota_enabled:
        return {"status": "skipped", "reason": "Live Antenna is off"}
    from projectionist.live_ota.providers import refresh_all
    from projectionist.web.avatars import data_dir

    result = refresh_all(db, data_dir=data_dir())
    failed = [r for r in result.get("results") or [] if r.get("status") != "ok"]
    if failed:
        logger.warning("live_ota guide refresh: %d of %d providers failed", len(failed), len(result.get("results") or []))
    return {
        "status": "completed" if result.get("status") == "ok" else result.get("status", "completed"),
        "providers": len(result.get("results") or []),
        "failed": len(failed),
        "matching": result.get("matching"),
    }


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name=TASK_NAME,
            run_interval_seconds=INTERVAL_SECONDS,
            playback=RUNS_ANYTIME,
            enabled=True,
            off_loop=True,
            timeout_seconds=15 * 60,
            run_fn=run,
            description=(
                "Refreshes the antenna guide from Schedules Direct, the HDHomeRun guide and "
                "XMLTV sources, and matches their channels to the antenna lineup. Does nothing "
                "while Live Antenna is off."
            ),
        )
    )
