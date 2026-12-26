"""Idle task: materialize today's seasonal Explore rail & active holiday Live channels."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.feeds import build_seasonal_rail_snapshot
from projectionist.live_channels.holiday_channel import sync_holiday_live_channels_async
from projectionist.scheduler.engine import RUNS_ANYTIME, IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 6 * 3600  # four times a day — holiday windows shift by day


async def run(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted"}
    live_sync = await sync_holiday_live_channels_async(
        db,
        settings,
        allow_llm_curate=True,
        should_stop=should_stop,
    )
    if should_stop():
        return {"status": "interrupted", "live_sync": live_sync}
    result = build_seasonal_rail_snapshot(db, limit=12)
    result["live_sync"] = live_sync
    snapshot = result.get("snapshot") or {}
    logger.info(
        "Seasonal rail schedule: date=%s scope=%s items=%s live_created=%s live_updated=%s live_retired=%s",
        snapshot.get("snapshot_date"),
        snapshot.get("scope_id"),
        snapshot.get("item_count"),
        len(live_sync.get("created") or ()),
        len(live_sync.get("updated") or ()),
        len(live_sync.get("retired") or ()),
    )
    return result


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name="seasonal_rail",
            run_interval_seconds=INTERVAL_SECONDS,
            playback=RUNS_ANYTIME,
            enabled=True,
            off_loop=True,
            run_fn=run,
            description=(
                "Publishes today's seasonal Explore rail and active holiday Live "
                "channels from the household holiday calendar (asymmetric shoulders "
                "+ owner/curator picks)."
            ),
        )
    )
