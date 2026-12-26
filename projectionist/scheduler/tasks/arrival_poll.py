"""Idle task: poll Plex for recently arrived items every arrivals_poll_minutes."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings, load_merged_settings
from projectionist.library.arrival_sources.arr_imports import poll_arr_imports
from projectionist.library.arrival_sources.plex_poll import poll_plex_arrivals
from projectionist.library.db import Database
from projectionist.scheduler.engine import RUNS_ANYTIME, IdleScheduler, TaskDefinition

logger = logging.getLogger(__name__)

DEFAULT_POLL_MINUTES = 15
MIN_POLL_MINUTES = 5
MAX_POLL_MINUTES = 60
INTERVAL_SECONDS = DEFAULT_POLL_MINUTES * 60


def _interval_seconds_for_settings(settings: Settings) -> int:
    raw = getattr(settings, "arrivals_poll_minutes", DEFAULT_POLL_MINUTES)
    try:
        minutes = int(raw)
    except (TypeError, ValueError):
        minutes = DEFAULT_POLL_MINUTES
    minutes = max(MIN_POLL_MINUTES, min(MAX_POLL_MINUTES, minutes))
    return minutes * 60


async def run(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted", "count": 0}
    if not settings.plex_url or not settings.plex_token:
        return {"status": "skipped", "reason": "plex_not_configured", "count": 0}

    result = poll_plex_arrivals(db, settings)
    count = int(result.get("processed") or 0)

    arr_result: Dict[str, Any] = {}
    if not should_stop() and (
        (settings.sonarr_url and settings.sonarr_api_key)
        or (settings.radarr_url and settings.radarr_api_key)
    ):
        arr_result = poll_arr_imports(db, settings)
        count += int(arr_result.get("processed") or 0)

    out: Dict[str, Any] = {
        "status": result.get("status", "completed"),
        "count": count,
        **result,
    }
    if arr_result:
        out["arr_imports"] = arr_result
    return out


def register(scheduler: IdleScheduler) -> None:
    interval_seconds = INTERVAL_SECONDS
    data_dir = getattr(scheduler, "_data_dir", None)
    if data_dir is not None:
        try:
            interval_seconds = _interval_seconds_for_settings(load_merged_settings(data_dir))
        except Exception:  # noqa: BLE001 — fall back to default interval
            interval_seconds = INTERVAL_SECONDS

    scheduler.register(
        TaskDefinition(
            name="arrival_poll",
            run_interval_seconds=interval_seconds,
            playback=RUNS_ANYTIME,
            enabled=True,
            off_loop=True,
            run_fn=run,
            description=(
                "Polls Plex for recently added movies and episodes between full library syncs."
            ),
        )
    )
