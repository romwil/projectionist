"""Idle trickle: read titles again from the media server.

Library sync already reads new and changed titles. This job catches rows it has
not read yet, and rows with no release or first air date. Small batches, a short
pause between them, and dates are never made up from the year.

Default interval: 6 hours.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.knowledge_fetch import KIND_METADATA, FetchRunTracker
from projectionist.library.sync import refresh_title
from projectionist.media_server import media_server
from projectionist.scheduler.autotune import resolve_batch_size
from projectionist.scheduler.engine import IdleScheduler
from projectionist.scheduler.run_log import emit_task_event
from projectionist.scheduler.tasks.base_augmentation import register_severity_task
from projectionist.scheduler.tasks.coverage_signals import emit_metadata_backlog_signals
from projectionist.scheduler.tasks.kinship_augmentation import (
    KinshipMissAugmentationTask,
    stage_kinship_demand,
    with_stage_stats,
)

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 21600  # 6 hours
# Paced follow-up while a backlog is draining (see scheduler/cadence.py).
CATCHUP_GAP_SECONDS = 300
DEFAULT_BATCH_SIZE = 25
# Pause between reads, so the media server stays quick for viewers.
REQUEST_PAUSE_SECONDS = 0.5
TASK_NAME = "metadata_enrichment"


class MetadataEnrichmentAugmentation(KinshipMissAugmentationTask):
    """Stage kinship-miss titles that still lack TMDB dates/plot."""

    action = "enrich_tmdb_metadata"

    def __init__(self, db: Database) -> None:
        super().__init__(db, task_name=TASK_NAME)

    def item_still_needs(self, item_id: int) -> bool:
        return self.db.item_still_needs_metadata(int(item_id))


async def run(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    if should_stop():
        return {"status": "interrupted", "enriched": 0}

    if media_server(settings) is None:
        return {"status": "skipped", "reason": "no_media_server", "enriched": 0}

    augmenter = MetadataEnrichmentAugmentation(db)
    stage_stats, interrupted = await stage_kinship_demand(augmenter, should_stop)
    if interrupted:
        return with_stage_stats({"status": "interrupted", "enriched": 0}, stage_stats)

    batch_size = resolve_batch_size(db, TASK_NAME, DEFAULT_BATCH_SIZE)
    # Parked titles (retry backoff / exhausted) are skipped, so ``batch_size``
    # bounds TMDB calls per run regardless of how big the gap is.
    from projectionist.telemetry.kinship_miss import prioritize_enrichment_rows

    def _prefer_metadata(database: Database, item_id: int):
        if not database.item_still_needs_metadata(int(item_id)):
            return None
        return database.library_item_by_id(int(item_id))

    backlog = prioritize_enrichment_rows(
        db,
        db.items_needing_metadata_enrichment(limit=batch_size),
        limit=batch_size,
        include_item_id=_prefer_metadata,
    )
    if not backlog:
        coverage_signals = emit_metadata_backlog_signals(db, limit=batch_size)
        return with_stage_stats(
            {
                "status": "completed",
                "enriched": 0,
                "remaining": 0,
                "coverage_signals": coverage_signals,
            },
            stage_stats,
        )

    tracker = FetchRunTracker(db, KIND_METADATA)
    enriched = 0
    emit_task_event(f"Enriching metadata for {len(backlog)} titles", batch_size=len(backlog))

    interrupted = False
    for idx, row in enumerate(backlog):
        if should_stop():
            interrupted = True
            break

        item_id = int(row["id"])
        try:
            if not refresh_title(db, settings, item_id):
                continue
        except RuntimeError as error:
            logger.debug("Title details: read failed id=%s: %s", item_id, error)
            if tracker.error(item_id, error):
                break
            await asyncio.sleep(REQUEST_PAUSE_SECONDS)
            continue
        enriched += 1
        # The server answered. If the title is *still* missing its date, it simply
        # does not have them: that is a strike (backoff, then an owner-visible
        # exception), not something to re-ask every cycle.
        if db.item_still_needs_metadata(item_id):
            tracker.miss(item_id, "the media server has no release date for this title")
        else:
            tracker.success(item_id)
        if enriched == 1 or enriched % 5 == 0:
            emit_task_event(
                f"Enriched {enriched}/{len(backlog)}",
                enriched=enriched,
                errors=tracker.errors,
            )

        if idx + 1 < len(backlog):
            await asyncio.sleep(REQUEST_PAUSE_SECONDS)

    run_stats = tracker.finish()
    if run_stats["breaker_tripped"]:
        emit_task_event(
            f"Pausing title details: {run_stats['breaker_reason']}",
            enriched=enriched,
            errors=run_stats["errors"],
        )

    # Only exhausted retries reach the owner; "not fetched yet" is backlog.
    coverage_signals = emit_metadata_backlog_signals(db, limit=batch_size)

    remaining = db.count_items_needing_metadata_enrichment()
    logger.info(
        "Metadata enrichment trickle: enriched=%s errors=%s misses=%s remaining=%s",
        enriched,
        run_stats["errors"],
        run_stats["misses"],
        remaining,
    )
    return with_stage_stats(
        {
            "status": "interrupted" if interrupted else "completed",
            "enriched": enriched,
            "errors": run_stats["errors"],
            "misses": run_stats["misses"],
            "exhausted": run_stats["newly_exhausted"],
            "breaker_tripped": run_stats["breaker_tripped"],
            "batch_size": batch_size,
            "has_more": remaining > 0,
            "coverage_signals": coverage_signals,
        },
        stage_stats,
    )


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
            "Trickles through titles that have a TMDB id but still lack release/air "
            f"dates or plot text. Prefers titles owners hit with empty kinship shelves, "
            f"then about {DEFAULT_BATCH_SIZE} backlog titles per run with paced TMDB "
            "requests so free-tier limits stay safe (batch auto-tunes from measured history)."
        ),
        items_per_cycle=DEFAULT_BATCH_SIZE,
        catchup_gap_seconds=CATCHUP_GAP_SECONDS,
        progress_scope="metadata_backlog",
    )
