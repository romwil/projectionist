"""Task: send red Needs-attention rows to owners by email and Apprise (OPS-035).

Builds the same list as Admin → Overview and hands the red rows to
``projectionist.notifications.owner_alerts``, which sends each kind at most once a
day. Runs only while Projectionist runs.

Default interval: 1 hour.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.scheduler.engine import RUNS_ANYTIME, IdleScheduler, TaskDefinition

INTERVAL_SECONDS = 3600


def make_run(scheduler: Any) -> Callable[..., Any]:
    async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
        if should_stop():
            return {"status": "interrupted"}
        from projectionist.notifications.owner_alerts import send_owner_alerts
        from projectionist.web.owner_ops import build_owner_ops_overview

        data_dir = Path(db.path).parent
        overview = build_owner_ops_overview(db, settings, data_dir, scheduler)
        return send_owner_alerts(db, settings, data_dir, overview.get("needs_attention") or [])

    return run


def register(scheduler: IdleScheduler) -> None:
    scheduler.register(
        TaskDefinition(
            name="owner_alerts",
            run_interval_seconds=INTERVAL_SECONDS,
            playback=RUNS_ANYTIME,
            enabled=True,
            off_loop=True,
            run_fn=make_run(scheduler),
            description=(
                "Sends red Needs attention rows (backups, saved keys, people waiting, owner "
                "sign-in) to owners by email and Apprise, at most once a day each. Choose which "
                "in Admin → Letters & alerts → Owner alerts. Nothing is sent while Projectionist is down."
            ),
        )
    )
