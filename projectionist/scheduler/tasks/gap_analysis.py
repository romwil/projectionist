"""Idle task: collection gap analysis via Wikidata.

Identifies the most-represented directors in the library, asks Wikidata for
their filmographies, and highlights titles missing from the local
collection.  This helps the owner discover gaps like "you have 4 of Denis
Villeneuve's 10 films."

Results are cached in a ``cached_gap_analysis`` table.

Default interval: 168 hours (weekly).
"""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from typing import Any, Callable, Dict, List, Set

from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.library.db import Database
from projectionist.library.person_reference import person_facts
from projectionist.scheduler.engine import IdleScheduler
from projectionist.scheduler.tasks.base_augmentation import register_severity_task
from projectionist.scheduler.tasks.kinship_augmentation import (
    KinshipMissAugmentationTask,
    stage_kinship_demand,
    with_stage_stats,
)
from projectionist.telemetry.kinship_miss import preferred_item_ids

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = 604800  # 168 hours / 1 week
TOP_DIRECTORS = 10
MIN_DIRECTOR_TITLES = 2
TASK_NAME = "gap_analysis"


class GapAnalysisAugmentation(KinshipMissAugmentationTask):
    """Consume kinship-miss demand to prioritize directors; do not stage a flood."""

    action = "analyze_director_gaps"
    stage_when_needed = False

    def __init__(self, db: Database) -> None:
        super().__init__(db, task_name=TASK_NAME)


def _ensure_table(db: Database) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cached_gap_analysis (
                analysis_key TEXT PRIMARY KEY,
                results_json TEXT NOT NULL,
                generated_at TEXT NOT NULL
            )
            """
        )


def _films_directed(db: Database, name: str, reference: FilmReference) -> List[Dict[str, Any]]:
    """What this library's director of that name has directed."""
    with db.connect() as conn:
        person = conn.execute(
            """
            SELECT people.id FROM people JOIN credits ON credits.person_id = people.id
            WHERE people.name = ? AND credits.department = 'Directing'
            GROUP BY people.id ORDER BY count(*) DESC LIMIT 1
            """,
            (name,),
        ).fetchone()
    if person is None:
        return []
    try:
        facts = person_facts(db, int(person["id"]), reference)
    except RuntimeError as error:
        logger.debug("Nothing from Wikidata for %s: %s", name, error)
        return []
    return [
        {
            "tmdb_id": int(work["id"]),
            "title": str(work.get("title") or ""),
            "year": str(work.get("release_date") or "")[:4] or None,
        }
        for work in (facts.get("combined_credits") or {}).get("crew") or []
        if work.get("job") == "Director" and work.get("media_type") == "movie"
    ]


def _directors_from_row(row: Any) -> List[str]:
    directors_raw = row["directors"] if "directors" in row.keys() else []
    try:
        directors = json.loads(directors_raw) if isinstance(directors_raw, str) else []
    except (json.JSONDecodeError, TypeError):
        directors = []
    if not isinstance(directors, list):
        return []
    return [str(name).strip() for name in directors if str(name).strip()]


async def run(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    augmenter = GapAnalysisAugmentation(db)
    stage_stats, interrupted = await stage_kinship_demand(augmenter, should_stop)
    if interrupted:
        return with_stage_stats({"status": "interrupted", "directors_analyzed": 0}, stage_stats)

    _ensure_table(db)
    rows = list(db.all_library_items())
    if not rows:
        return with_stage_stats(
            {"status": "completed", "directors_analyzed": 0},
            stage_stats,
        )

    # Build director frequency and library TMDB ID sets.
    director_counter: Counter[str] = Counter()
    library_tmdb_ids: Set[int] = set()
    for row in rows:
        if row["tmdb_id"] is not None:
            library_tmdb_ids.add(int(row["tmdb_id"]))
        for name in _directors_from_row(row):
            director_counter[name] += 1

    top_directors = [
        name
        for name, count in director_counter.most_common(TOP_DIRECTORS)
        if count >= MIN_DIRECTOR_TITLES
    ]
    demand_directors: List[str] = []
    seen_directors: Set[str] = set()
    for item_id in preferred_item_ids(db, limit=25):
        item = db.library_item_by_id(int(item_id))
        if item is None:
            continue
        for name in _directors_from_row(item):
            if name in seen_directors or name not in director_counter:
                continue
            seen_directors.add(name)
            demand_directors.append(name)
    ordered_directors: List[str] = []
    seen_order: Set[str] = set()
    for name in [*demand_directors, *top_directors]:
        if name in seen_order:
            continue
        seen_order.add(name)
        ordered_directors.append(name)
        if len(ordered_directors) >= TOP_DIRECTORS:
            break

    if should_stop():
        return with_stage_stats(
            {"status": "interrupted", "directors_analyzed": 0},
            stage_stats,
        )

    gaps: List[Dict[str, Any]] = []
    directors_analyzed = 0
    reference = FilmReference()

    for director in ordered_directors:
        if should_stop():
            break

        filmography = _films_directed(db, director, reference)
        if not filmography:
            continue

        missing = [
            movie
            for movie in filmography
            if movie["tmdb_id"] not in library_tmdb_ids
        ]

        if missing:
            gaps.append(
                {
                    "director": director,
                    "in_library": len(filmography) - len(missing),
                    "total_films": len(filmography),
                    "missing": missing[:20],
                }
            )
        directors_analyzed += 1

    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO cached_gap_analysis (analysis_key, results_json, generated_at)
            VALUES ('director_gaps', ?, ?)
            ON CONFLICT(analysis_key) DO UPDATE SET
                results_json = excluded.results_json,
                generated_at = excluded.generated_at
            """,
            (json.dumps(gaps), str(time.time())),
        )

    logger.info(
        "Gap analysis: analyzed %d directors, found %d with gaps",
        directors_analyzed,
        len(gaps),
    )
    return with_stage_stats(
        {
            "status": "completed",
            "directors_analyzed": directors_analyzed,
            "gaps_found": len(gaps),
            "demand_prioritized": len(demand_directors),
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
            "Looks up what your most-represented directors have made, on Wikidata, and "
            "caches collection gaps (titles you’re missing). Runs weekly by default."
        ),
    )
