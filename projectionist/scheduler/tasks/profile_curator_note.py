"""Idle task: refresh each member's Profile curator note at most weekly."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.profile_note import refresh_all_profile_notes
from projectionist.scheduler.engine import IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 7 * 86400


async def run(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted"}
    result = refresh_all_profile_notes(db, settings, should_stop=should_stop)
    logger.info(
        "Profile curator notes: built=%s skipped=%s",
        result.get("built"),
        result.get("skipped"),
    )
    return result


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name="profile_curator_note",
            run_interval_seconds=INTERVAL_SECONDS,
            enabled=True,
            off_loop=True,
            run_fn=run,
            description=(
                "Writes each member's one-line Profile note in the curator's voice, "
                "at most weekly. Skips Youth unless household Youth chat is on. "
                "Does nothing when no model is set up."
            ),
        )
    )
