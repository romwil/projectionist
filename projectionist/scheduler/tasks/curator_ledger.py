"""Hourly: credit finished watches to the curator's picks, and drop old ledger rows."""

from __future__ import annotations

from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.curator_ledger import picks, turns
from projectionist.library.db import Database
from projectionist.scheduler.engine import IdleScheduler, TaskDefinition

INTERVAL_SECONDS = 3600


async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted"}
    result: Dict[str, Any] = {"status": "completed"}
    if settings.features.curator_ledger:
        result.update(picks.match_finishes(db))
    result["pruned"] = picks.prune(db) + turns.prune(db)
    return result


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name="curator_ledger",
            run_interval_seconds=INTERVAL_SECONDS,
            enabled=True,
            off_loop=True,
            run_fn=run,
            description=(
                "Counts which of the curator's picks were watched to the end, and removes "
                "its records after 180 days (what each answer looked up: 30 days)."
            ),
        )
    )
