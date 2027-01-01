"""Idle trickle: what the media server can't say about a title, from Wikidata and Wikipedia.

Language, composer, camera, series and subjects. No key needed. Small batches with a pause
between titles; each title is read again after half a year.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.library.db import Database
from projectionist.library.facets import rebuild_library_facets, rebuild_library_fts
from projectionist.library.reference_facts import due, store
from projectionist.scheduler.engine import IdleScheduler
from projectionist.scheduler.tasks.base_augmentation import register_severity_task

logger = logging.getLogger(__name__)

TASK_NAME = "reference_facts"
INTERVAL_SECONDS = 21600
CATCHUP_GAP_SECONDS = 300
BATCH_SIZE = 40
PAUSE_SECONDS = 0.5
_GIVE_UP_AFTER = 3


async def run(db: Database, settings: Settings, should_stop: Callable[[], bool]) -> Dict[str, Any]:
    client, enriched, known, failed = FilmReference(), 0, 0, 0
    status = "completed"
    for row in due(db, limit=BATCH_SIZE):
        if should_stop():
            status = "interrupted"
            break
        try:
            facts = client.library_facts(
                str(row["media_type"]), tmdb_id=row["tmdb_id"], imdb_id=str(row["imdb_id"] or "")
            )
        except RuntimeError as error:
            logger.debug("Reference facts: id=%s: %s", row["id"], error)
            failed += 1
            if failed >= _GIVE_UP_AFTER:
                break
            continue
        failed = 0
        store(db, int(row["id"]), facts)
        enriched += 1
        known += bool(facts)
        await asyncio.sleep(PAUSE_SECONDS)
    remaining = len(due(db, limit=100_000))
    if known and not remaining:
        # The next sync would do this too. While catching up, once at the end is enough.
        rebuild_library_facets(db)
        rebuild_library_fts(db)
    return {
        "status": status,
        "enriched": enriched,
        "known": known,
        "remaining": remaining,
        "has_more": remaining > 0,
        "batch_size": BATCH_SIZE,
    }


def register(scheduler: IdleScheduler) -> None:
    register_severity_task(
        scheduler,
        name=TASK_NAME,
        priority="P2",
        run_fn=run,
        run_interval_seconds=INTERVAL_SECONDS,
        enabled=True,
        off_loop=True,
        description=(
            "Adds what your media server doesn't know about a title: language, composer, camera, "
            f"series and subjects, from Wikidata and Wikipedia. About {BATCH_SIZE} titles per run."
        ),
        items_per_cycle=BATCH_SIZE,
        catchup_gap_seconds=CATCHUP_GAP_SECONDS,
    )
