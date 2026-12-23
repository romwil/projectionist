"""Live Studio phase 3: the Curator's pass (restock thin channels, weekly tune-ups)."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.scheduler.engine import IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

# Checked a few times a day; each channel gets at most one suggestion a week (studio_curator.quiet).
INTERVAL_SECONDS = 6 * 3600


async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted"}
    features = settings.features
    if not (features.live_channels_enabled and features.live_studio):
        return {"status": "completed", "count": 0, "skipped": "live_studio_off"}
    from projectionist.live_channels.studio_curator import run_all_restocks, run_all_tuneups, run_holiday_takeovers

    import asyncio

    # A plain worker thread: the household LLM helper runs its own event loop (asyncio.run).
    made = await asyncio.to_thread(run_all_restocks, settings, db, should_stop=should_stop)
    tuned = await asyncio.to_thread(run_all_tuneups, settings, db, should_stop=should_stop)
    takeovers = await asyncio.to_thread(run_holiday_takeovers, settings, db)
    if made or tuned or takeovers:
        logger.info(
            "Live Studio curator: %s restock suggestion(s), %s tune-up(s), %s holiday takeover(s)",
            made, tuned, takeovers,
        )
    return {
        "status": "completed",
        "count": made + tuned + takeovers,
        "restocks": made,
        "tuneups": tuned,
        "holiday_takeovers": takeovers,
    }


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name="live_studio_curator",
            run_interval_seconds=INTERVAL_SECONDS,
            enabled=True,
            run_fn=run,
            off_loop=True,
            description=(
                "Live Studio: the Curator restocks channels that run thin (suggests, or adds when set to) "
                "sends each on-air channel a weekly tune-up from what the household watched, and puts "
                "holiday takeover blocks on channels that join holidays."
            ),
        )
    )
