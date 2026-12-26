"""Overnight copies beside the originals (ENG-014).

One encode at a time, from 01:00 to 06:00 household time, and only after the
owner turns on Make copies overnight. Tests do not start an encode.
"""

from __future__ import annotations

import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.scheduler.engine import ONLY_WHEN_QUIET, IdleScheduler, TaskDefinition

TASK_NAME = "ahead_of_time_copies"
INTERVAL_SECONDS = 15 * 60
TIMEOUT_SECONDS = 5 * 60 * 60
# Titles that did not work tonight.
_FAILURES: dict[str, int] = {}


async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {"status": "skipped", "processed": 0, "has_more": False}
    if should_stop():
        return {"status": "interrupted", "processed": 0, "has_more": False}
    if not bool(getattr(getattr(settings, "engine", None), "overnight_copies", False)):
        return {"status": "skipped", "processed": 0, "has_more": False}
    now = datetime.now().astimezone()
    from projectionist.engine.copies import in_copy_window, run_copy_pass

    if not in_copy_window(now):
        _FAILURES.clear()  # what went wrong may be fixed by tomorrow night
        return {"status": "asleep", "processed": 0, "has_more": False}
    from projectionist.logging_config import resolve_data_dir

    data_dir = Path(getattr(run, "data_dir", None) or resolve_data_dir())
    from projectionist.engine.playability import load_playability_report

    report = load_playability_report(data_dir)
    ahead = report.get("copy_ahead") if isinstance(report, dict) else None
    titles = ahead.get("titles") if isinstance(ahead, dict) else []
    from projectionist.engine.copies import apply_copy_requests, load_copy_requests

    titles = apply_copy_requests(list(titles or []), load_copy_requests(data_dir))

    def asset_for(rating_key: str):
        from projectionist.engine.routes import describe_title

        return describe_title(settings, db, data_dir, rating_key, background=True)

    def runner(command: list[str], destination: Path) -> str:
        from projectionist.engine.media_slot import run_prepared_command

        # ``subprocess.run`` itself, so a play that needs the slot can stop this encode.
        code = int(run_prepared_command(command, subprocess.run).returncode)
        if code == 0 and destination.is_file() and destination.stat().st_size > 0:
            return "complete"
        return "failed"

    from projectionist.watching import anyone_watching
    from projectionist.web.playback_prefs import preferred_audio_languages

    result = run_copy_pass(
        list(titles or []),
        data_dir,
        budget_bytes=int(settings.engine.copy_budget_bytes),
        now=now,
        runner=runner,
        asset_for=asset_for,
        failures=_FAILURES,
        languages=preferred_audio_languages(db),
        watching=lambda: anyone_watching(settings),
    )
    worked = bool(result.get("rating_key"))
    return {
        "status": str(result.get("status") or "idle"),
        "processed": 1 if worked else 0,
        "has_more": str(result.get("status") or "") in {"ready", "failed"},
    }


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
                "With Make copies overnight on, saves a compatible copy beside titles the "
                "playability report would ask the media source to transcode. Above 1080p first, then the "
                "most-watched, until the owner's disk budget. One encode at a time, "
                "from 1:00 a.m. to 6:00 a.m."
            ),
            items_per_cycle=1,
        )
    )
