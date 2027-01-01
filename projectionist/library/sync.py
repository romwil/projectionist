"""Library sync from Plex with TMDB enrichment.

During the enriching phase each Plex title is hydrated from TMDB details
(credits, keywords, countries, languages, **full release/air dates**, collections,
networks, production companies).  Cast/directors stay dual-written as JSON on
``library_items`` for older callers; structured ``people`` / ``credits`` rows are
written in the same upsert transaction.

Titles that already exist without dates (e.g. synced before this enrichment)
are filled by the idle ``metadata_enrichment`` trickle task — small batches with
TMDB rate-limit pauses — so Explore date feeds stay honest without inventing
dates from ``year``.
"""

from __future__ import annotations

import json
import logging
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Mapping, NamedTuple, Optional, Set

from projectionist.config_store import Settings
from projectionist.connectors.fanart import FanartClient
from projectionist.connectors.plex import PlexClient
from projectionist.connectors.radarr import RadarrClient
from projectionist.connectors.sonarr import SonarrClient
from projectionist.media_server import MediaServer, media_server
from projectionist.media_server.plex import PlexServer
from projectionist.library.db import Database
from projectionist.library.embeddings import rebuild_embeddings
from projectionist.library.episodes import sync_tv_episodes
from projectionist.library.facets import rebuild_library_facets, rebuild_library_fts
from projectionist.library.query import refresh_library_overview_cache
from projectionist.reviews.store import scan_for_rating_prompts
from projectionist.web.job_progress import format_count_message

logger = logging.getLogger(__name__)

ProgressCallback = Optional[Callable[[str, int, int, str], None]]

DEFAULT_LIBRARY_ENRICH_WORKERS = 6
MAX_LIBRARY_ENRICH_WORKERS = 16
# Commit enriched rows in batches to cut SQLite write contention with the HTTP API.
DEFAULT_LIBRARY_UPSERT_BATCH_SIZE = 50

SYNC_CHECKPOINT_KEY = "sync_checkpoint"
SYNC_CHECKPOINT_MAX_AGE_SECONDS = 72 * 3600
SYNC_PHASE_ORDER = (
    "preparing",
    "movies",
    "tv",
    "enriching",
    "indexing",
    "episodes",
    "finishing",
)


class _EnrichOutcome(NamedTuple):
    status: str  # ok | skip | error
    row: Optional[dict] = None
    title: str = ""
    media_type: str = ""
    error: Optional[Exception] = None


def _resolve_enrich_workers(settings: Settings) -> int:
    try:
        raw = getattr(settings, "library_enrich_workers", None)
        workers = int(raw if raw is not None else DEFAULT_LIBRARY_ENRICH_WORKERS)
    except (TypeError, ValueError):
        workers = DEFAULT_LIBRARY_ENRICH_WORKERS
    return max(1, min(workers, MAX_LIBRARY_ENRICH_WORKERS))


def _phase_index(phase: str) -> int:
    try:
        return SYNC_PHASE_ORDER.index(phase)
    except ValueError:
        return -1


def _load_sync_checkpoint(db: Database) -> Optional[dict]:
    raw = db.get_sync_state(SYNC_CHECKPOINT_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    phase = str(data.get("phase_completed") or "")
    if phase not in SYNC_PHASE_ORDER or phase == "finishing":
        return None
    try:
        stamped = float(data.get("timestamp") or 0)
    except (TypeError, ValueError):
        return None
    if stamped <= 0 or (time.time() - stamped) > SYNC_CHECKPOINT_MAX_AGE_SECONDS:
        return None
    counts = db.library_counts()
    checkpoint_items = int(data.get("items") or 0)
    # After enrich, items must still match the DB (including empty-DB mismatch).
    if checkpoint_items > 0:
        if abs(counts["items"] - checkpoint_items) > max(5, int(checkpoint_items * 0.02)):
            logger.info(
                "Library sync: ignoring stale checkpoint (db items=%s checkpoint items=%s)",
                counts["items"],
                checkpoint_items,
            )
            return None
    return data


def _save_sync_checkpoint(
    db: Database,
    phase_completed: str,
    *,
    movies: int,
    shows: int,
    items: int,
) -> None:
    payload = {
        "phase_completed": phase_completed,
        "movies": int(movies),
        "shows": int(shows),
        "items": int(items),
        "timestamp": time.time(),
    }
    db.set_sync_state(SYNC_CHECKPOINT_KEY, json.dumps(payload))
    logger.info("Library sync: checkpoint saved after %s", phase_completed)


def _clear_sync_checkpoint(db: Database) -> None:
    db.set_sync_state(SYNC_CHECKPOINT_KEY, "")


def _should_run_phase(resume_after: Optional[str], phase: str) -> bool:
    """Return True if ``phase`` still needs to run given last completed ``resume_after``."""
    if not resume_after:
        return True
    return _phase_index(phase) > _phase_index(resume_after)


def _stored_text(row: Any, key: str) -> str:
    try:
        return str(row[key] or "")
    except (KeyError, IndexError, TypeError):
        return ""


_REFRESH_EVERY_DAYS = 7


def _refresh_turn(rating_key: Any, today: Optional[int] = None) -> bool:
    """One day in seven per title, spread evenly, so no title keeps old details for good."""
    day = int(time.time() // 86_400) if today is None else int(today)
    return zlib.crc32(str(rating_key or "").encode("utf-8")) % _REFRESH_EVERY_DAYS == (
        day % _REFRESH_EVERY_DAYS
    )


def _enrichment_still_fresh(item: Any, stored: Any, *, today: Optional[int] = None) -> bool:
    """True when the title is unchanged and its facts were read from the media server.
    """
    if stored is None:
        return False
    if not _stored_text(stored, "facts_from"):
        return False
    if _refresh_turn(getattr(item, "rating_key", None), today):
        return False
    if str(getattr(item, "title", "") or "") != _stored_text(stored, "title"):
        return False
    if getattr(item, "year", None) != stored["year"]:
        return False
    item_tmdb = str(getattr(item, "tmdb_id", None) or "")
    stored_tmdb = str(stored["tmdb_id"] or "")
    if item_tmdb and item_tmdb != stored_tmdb:
        return False
    if str(getattr(item, "summary", "") or "") != _stored_text(stored, "summary"):
        return False
    if getattr(item, "added_at", None) != stored["added_at"]:
        return False
    if int(getattr(item, "file_size", 0) or 0) != int(stored["file_size"] or 0):
        return False
    return True


def _maybe_json_list(value: Any) -> Any:
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _row_from_stored_enrichment(item: Any, stored: Any, *, in_radarr: bool, in_sonarr: bool) -> dict:
    """Keep the stored facts and refresh the watch and file fields."""
    row = {key: stored[key] for key in stored.keys()}
    for key in (
        "genres",
        "cast",
        "directors",
        "keywords",
        "countries",
        "networks",
        "production_companies",
    ):
        if key in row:
            row[key] = _maybe_json_list(row[key])
    row.update(
        {
            "rating_key": item.rating_key,
            "media_type": item.media_type,
            "title": item.title,
            "year": item.year,
            "summary": item.summary,
            "view_count": item.view_count,
            "added_at": item.added_at,
            "last_viewed_at": item.last_viewed_at,
            "file_size": item.file_size,
            "in_radarr": in_radarr,
            "in_sonarr": in_sonarr,
            "content_rating": item.content_rating,
            "season_count": item.season_count,
            "leaf_count": item.leaf_count,
            "viewed_leaf_count": item.viewed_leaf_count,
            "view_offset_ms": item.view_offset_ms,
            "duration_ms": item.duration_ms,
            "plex_user_rating_stars": item.user_rating_stars,
        }
    )
    return row


def _enrich_plex_item(
    item: Any,
    server: MediaServer,
    radarr_tmdb: Set[int],
    sonarr_series: Mapping[int, Mapping[str, str]],
    stored: Any = None,
    fanart: Optional[FanartClient] = None,
) -> _EnrichOutcome:
    """Build an enriched library row for one Plex item (network I/O only)."""
    title = str(getattr(item, "title", "") or "")
    media_type = str(getattr(item, "media_type", "") or "")
    rating_key = str(getattr(item, "rating_key", None) or "").strip()
    if not rating_key:
        return _EnrichOutcome(status="skip", title=title, media_type=media_type)
    try:
        tmdb_id = getattr(item, "tmdb_id", None)
        tvdb_id = getattr(item, "tvdb_id", None)
        in_radarr = bool(tmdb_id and int(tmdb_id) in radarr_tmdb)
        series = sonarr_series.get(int(tvdb_id)) if tvdb_id else None
        unread = not getattr(item, "complete", False) and _stored_text(stored, "facts_from")
        if unread or _enrichment_still_fresh(item, stored):
            row = _row_from_stored_enrichment(
                item, stored, in_radarr=in_radarr, in_sonarr=series is not None
            )
            _apply_series_state(row, series)
            return _EnrichOutcome(status="ok", row=row, title=title, media_type=media_type)
        row = _row_from_server_item(
            item, server, fanart, in_radarr=in_radarr, series=series, stored=stored
        )
        row["rating_key"] = rating_key
        return _EnrichOutcome(status="ok", row=row, title=title, media_type=media_type)
    except Exception as error:  # noqa: BLE001 — per-item isolation for sync
        return _EnrichOutcome(
            status="error",
            title=title,
            media_type=media_type,
            error=error,
        )


class _PhaseClock:
    """INFO-level phase start/end timing without spam."""

    def __init__(self) -> None:
        self._name: Optional[str] = None
        self._started: Optional[float] = None

    def begin(self, name: str) -> None:
        self.finish()
        self._name = name
        self._started = time.time()
        logger.info("Library sync: starting %s", name)

    def finish(self, *, extra: str = "") -> None:
        if not self._name or self._started is None:
            return
        elapsed = time.time() - self._started
        suffix = f" — {extra}" if extra else ""
        logger.info("Library sync: finished %s in %.1fs%s", self._name, elapsed, suffix)
        self._name = None
        self._started = None


def _emit(
    progress: ProgressCallback,
    phase: str,
    current: int,
    total: int,
    message: str,
) -> None:
    if progress:
        progress(phase, current, total, message)


def _runtime_minutes_from_ms(duration_ms: Optional[int]) -> Optional[int]:
    from projectionist.connectors.plex import runtime_minutes_from_ms

    return runtime_minutes_from_ms(duration_ms)


# Facts other sources add after the media server has had its say.
_ADDED_LATER = ("keywords", "original_language", "status", "networks", "last_air_date")
# Of those, what Wikidata replaces as soon as it is asked. An old value may stay until then.
_ASKED_SOON = ("keywords", "original_language")
_SERIES_STATES = {"ended": "Ended", "continuing": "Returning Series", "upcoming": "Planned"}


def _apply_series_state(row: dict, series: Optional[Mapping[str, str]]) -> None:
    """A series' state changes while its media server page stays the same: Sonarr knows."""
    if not series:
        return
    state = _SERIES_STATES.get(str(series.get("status") or "").lower())
    if state:
        row["status"] = state
    if series.get("network"):
        row["networks"] = [series["network"]]
    if series.get("last_aired"):
        row["last_air_date"] = series["last_aired"]


def _row_from_server_item(
    item: Any,
    server: MediaServer,
    fanart: Optional[FanartClient],
    *,
    in_radarr: bool,
    series: Optional[Mapping[str, str]],
    stored: Any = None,
) -> dict:
    """A library row built from the media server, with a series' state from Sonarr."""
    facts = server.facts(item)
    tmdb_id = int(item.tmdb_id) if item.tmdb_id else None
    tvdb_id = int(item.tvdb_id) if item.tvdb_id else None
    is_show = item.media_type == "show"
    poster, backdrop = facts.poster, facts.backdrop
    if fanart and not (poster and backdrop) and (tvdb_id if is_show else tmdb_id):
        try:
            art = fanart.tv(tvdb_id) if is_show else fanart.movie(tmdb_id)
            poster = poster or fanart.best_poster(art)
            backdrop = backdrop or fanart.best_backdrop(art)
        except RuntimeError as error:
            logger.debug("Fanart skipped for %s: %s", item.rating_key, error)

    row = {
        "facts_from": server.name if item.complete else "",
        "rating_key": item.rating_key,
        "media_type": item.media_type,
        "title": item.title,
        "year": item.year,
        "summary": facts.summary,
        "tagline": facts.tagline,
        "genres": facts.genres,
        "cast": list(dict.fromkeys(p.name for p in facts.people if p.job == "Actor"))[:8],
        "directors": list(dict.fromkeys(p.name for p in facts.people if p.job == "Director")),
        "tmdb_id": tmdb_id,
        "tvdb_id": tvdb_id,
        "imdb_id": item.imdb_id,
        "poster_url": poster,
        "backdrop_url": backdrop,
        "view_count": item.view_count,
        "added_at": item.added_at,
        "last_viewed_at": item.last_viewed_at,
        "file_size": item.file_size,
        "in_radarr": in_radarr,
        "in_sonarr": series is not None,
        "runtime_minutes": _runtime_minutes_from_ms(item.duration_ms),
        "content_rating": item.content_rating,
        "vote_average": facts.rating,
        "countries": facts.countries,
        "production_companies": facts.studios,
        "collection_name": facts.collection,
        "season_count": item.season_count,
        "leaf_count": item.leaf_count,
        "viewed_leaf_count": item.viewed_leaf_count,
        "view_offset_ms": item.view_offset_ms,
        "duration_ms": item.duration_ms,
        "plex_user_rating_stars": item.user_rating_stars,
        "release_date": None if is_show else facts.released or None,
        "first_air_date": facts.released or None if is_show else None,
        "structured_credits": [
            {
                "source": server.name,
                "source_id": person.server_id,
                "name": person.name,
                "profile_url": person.photo_url,
                "department": person.department,
                "job": person.job,
                "character": person.character,
                "billing_order": index,
            }
            for index, person in enumerate(facts.people)
        ],
    }
    # Before a title's first read here these held TMDB's values: most are not carried on.
    known = stored is not None and bool(_stored_text(stored, "facts_from"))
    for key in _ADDED_LATER:
        value = stored[key] if known or (stored is not None and key in _ASKED_SOON) else None
        row[key] = _maybe_json_list(value) if key in ("keywords", "networks") else value or ""
    _apply_series_state(row, series)
    return row


def refresh_title(db: Database, settings: Settings, item_id: int) -> bool:
    """Read one library title again from the media server."""
    server = media_server(settings)
    stored = db.library_item_by_id(int(item_id))
    if server is None or stored is None:
        return False
    row = _row_from_server_item(
        server.title(str(stored["rating_key"])),
        server,
        None,
        in_radarr=bool(stored["in_radarr"]),
        series={} if stored["in_sonarr"] else None,
        stored=stored,
    )
    for key in (
        "unwatched_episode_count",
        "total_episode_count",
        "last_episode_watched_at",
        "last_episode_sync_at",
    ):
        row[key] = stored[key]
    db.upsert_library_item(row)
    return True


def _snapshot_library_rating_keys(db: Database) -> Set[str]:
    """Return every indexed movie/show/episode rating_key currently in SQLite."""
    keys: Set[str] = set()
    try:
        with db.connect() as conn:
            for row in conn.execute(
                "SELECT rating_key FROM library_items WHERE rating_key IS NOT NULL AND rating_key != ''"
            ).fetchall():
                keys.add(str(row["rating_key"]).strip())
            for row in conn.execute(
                "SELECT rating_key FROM library_episodes WHERE rating_key IS NOT NULL AND rating_key != ''"
            ).fetchall():
                keys.add(str(row["rating_key"]).strip())
    except Exception:  # noqa: BLE001 — never fail a full sync over summary stats
        pass
    return keys


def _previous_sync_timestamp(db: Database) -> Optional[float]:
    raw = db.get_sync_state("last_sync")
    if not raw:
        return None
    try:
        payload = json.loads(raw)
        ts = float(payload.get("timestamp") or 0)
        return ts if ts > 0 else None
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


async def sync_library(
    db: Database,
    settings: Settings,
    *,
    progress: ProgressCallback = None,
) -> dict:
    if not settings.plex_url or not settings.plex_token:
        raise RuntimeError("Plex is not configured")

    before_sync_keys = _snapshot_library_rating_keys(db)
    previous_sync_ts = _previous_sync_timestamp(db)

    clock = _PhaseClock()
    logger.info("Library sync starting")
    clock.begin("preparing")
    _emit(progress, "preparing", 0, 1, "Connecting to Plex…")

    plex = PlexClient(
        settings.plex_url,
        settings.plex_token,
        movie_section=settings.plex_movie_section or None,
        tv_section=settings.plex_tv_section or None,
    )
    server = PlexServer(plex)
    fanart = FanartClient(settings.fanart_api_key) if settings.fanart_api_key else None

    radarr_tmdb: set[int] = set()
    sonarr_series: dict[int, dict[str, str]] = {}
    if settings.radarr_url and settings.radarr_api_key:
        _emit(progress, "preparing", 0, 1, "Loading Radarr index…")
        radarr_tmdb = {m.tmdb_id for m in RadarrClient(settings.radarr_url, settings.radarr_api_key).movies()}
        logger.info("Library sync: Radarr index loaded (%s movies)", len(radarr_tmdb))
    if settings.sonarr_url and settings.sonarr_api_key:
        _emit(progress, "preparing", 0, 1, "Loading Sonarr index…")
        sonarr_series = {
            s.tvdb_id: {"status": s.status, "network": s.network, "last_aired": s.last_aired}
            for s in SonarrClient(settings.sonarr_url, settings.sonarr_api_key).series_list()
        }
        logger.info("Library sync: Sonarr index loaded (%s shows)", len(sonarr_series))

    _emit(progress, "preparing", 1, 1, "Ready to scan Plex")
    clock.finish()

    checkpoint = _load_sync_checkpoint(db)
    resume_after = str(checkpoint.get("phase_completed")) if checkpoint else None
    if resume_after:
        logger.info(
            "Library sync: resuming after checkpoint phase=%s items=%s",
            resume_after,
            checkpoint.get("items"),
        )
        _emit(
            progress,
            "preparing",
            1,
            1,
            f"Resuming after {resume_after.replace('_', ' ')}…",
        )

    page_size = max(50, int(settings.tv_page_size or 500))
    movies: list = []
    shows: list = []
    count = int(checkpoint.get("items") or 0) if checkpoint else 0
    movie_count = int(checkpoint.get("movies") or 0) if checkpoint else 0
    show_count = int(checkpoint.get("shows") or 0) if checkpoint else 0
    skipped_no_rating_key = 0
    items_pruned = 0
    facet_count = 0
    fts_count = 0
    episode_stats: dict = {}
    enrich_workers = _resolve_enrich_workers(settings)

    if _should_run_phase(resume_after, "movies"):
        clock.begin("scanning movies")
        _emit(progress, "movies", 0, 1, "Scanning Plex movies…")

        def movie_progress(current: int, total: int, message: str) -> None:
            _emit(progress, "movies", current, total, message)

        movies = plex.movie_items(page_size=page_size, progress_callback=movie_progress)
        movie_count = len(movies)
        _emit(
            progress,
            "movies",
            max(movie_count, 1),
            max(movie_count, 1),
            format_count_message("Scanning movies", movie_count, movie_count, unit="movies", done=True),
        )
        clock.finish(extra=f"{movie_count} movies")
        _save_sync_checkpoint(db, "movies", movies=movie_count, shows=show_count, items=count)
    else:
        _emit(progress, "movies", 1, 1, "Movies already scanned — skipped")
        logger.info("Library sync: skipping movies (checkpoint)")

    if _should_run_phase(resume_after, "tv"):
        clock.begin("scanning TV")
        _emit(progress, "tv", 0, 1, "Scanning Plex TV shows…")

        def tv_progress(current: int, total: int, message: str) -> None:
            _emit(progress, "tv", current, total, message)

        shows = plex.show_items(page_size=page_size, progress_callback=tv_progress)
        show_count = len(shows)
        _emit(
            progress,
            "tv",
            max(show_count, 1),
            max(show_count, 1),
            format_count_message("Scanning shows", show_count, show_count, unit="shows", done=True),
        )
        clock.finish(extra=f"{show_count} shows")
        _save_sync_checkpoint(db, "tv", movies=movie_count, shows=show_count, items=count)
    else:
        _emit(progress, "tv", 1, 1, "TV already scanned — skipped")
        logger.info("Library sync: skipping TV scan (checkpoint)")

    if _should_run_phase(resume_after, "enriching"):
        # After a resume, skipped scan phases leave movies/shows empty in memory.
        # Only re-fetch when those phases were skipped — not when they returned [].
        if not _should_run_phase(resume_after, "movies") and not movies:
            movies = plex.movie_items(page_size=page_size)
            movie_count = len(movies)
        if not _should_run_phase(resume_after, "tv") and not shows:
            shows = plex.show_items(page_size=page_size)
            show_count = len(shows)

        plex_items = movies + shows
        enrich_total = max(len(plex_items), 1)
        stored_by_key = {
            str(row["rating_key"] or ""): row
            for row in db.all_library_items()
            if str(row["rating_key"] or "")
        }
        clock.begin("enriching metadata")
        to_read = [
            str(item.rating_key)
            for item in plex_items
            if str(getattr(item, "rating_key", "") or "")
            and not _enrichment_still_fresh(item, stored_by_key.get(str(item.rating_key)))
        ]
        details = server.titles(to_read)
        plex_items = [details.get(str(getattr(item, "rating_key", "") or ""), item) for item in plex_items]
        logger.info("Library sync: enriching metadata with %s workers", enrich_workers)
        _emit(progress, "enriching", 0, enrich_total, "Enriching metadata…")

        count = 0
        skipped_no_rating_key = 0
        last_enrich_log = 0.0
        completed = 0
        pending_rows: list[dict] = []

        def _emit_enrich_progress(index: int) -> None:
            nonlocal last_enrich_log
            now = time.time()
            should_emit = index == 1 or index == enrich_total or index % 25 == 0 or (now - last_enrich_log) >= 3.0
            if not should_emit:
                return
            message = format_count_message("Enriching metadata", index, enrich_total, unit="titles")
            _emit(progress, "enriching", index, enrich_total, message)
            if now - last_enrich_log >= 3.0 or index == enrich_total:
                logger.info(
                    "Library sync: enriching metadata — %s of %s titles",
                    index,
                    enrich_total,
                )
                last_enrich_log = now

        def _flush_pending_rows() -> None:
            if not pending_rows:
                return
            db.upsert_library_items(pending_rows)
            pending_rows.clear()

        with ThreadPoolExecutor(max_workers=enrich_workers) as pool:
            futures = [
                pool.submit(
                    _enrich_plex_item,
                    item,
                    server,
                    radarr_tmdb,
                    sonarr_series,
                    stored_by_key.get(str(getattr(item, "rating_key", "") or "")),
                    fanart,
                )
                for item in plex_items
            ]
            for future in as_completed(futures):
                completed += 1
                try:
                    outcome = future.result()
                except Exception as error:  # noqa: BLE001 — keep sync alive
                    logger.exception("Library sync: unexpected enrich worker failure: %s", error)
                    _emit_enrich_progress(completed)
                    continue

                if outcome.status == "skip":
                    skipped_no_rating_key += 1
                    logger.debug(
                        "Skipping Plex item without rating_key title=%r media_type=%s",
                        outcome.title,
                        outcome.media_type,
                    )
                elif outcome.status == "error":
                    logger.warning(
                        "Library sync: enrichment failed title=%r media_type=%s: %s",
                        outcome.title,
                        outcome.media_type,
                        outcome.error,
                    )
                elif outcome.row is not None:
                    pending_rows.append(outcome.row)
                    count += 1
                    if len(pending_rows) >= DEFAULT_LIBRARY_UPSERT_BATCH_SIZE:
                        _flush_pending_rows()

                _emit_enrich_progress(completed)

        _flush_pending_rows()
        seen_rating_keys = {
            str(getattr(item, "rating_key", "") or "").strip()
            for item in plex_items
            if str(getattr(item, "rating_key", "") or "").strip()
        }
        if seen_rating_keys:
            items_pruned = db.prune_library_items_not_in_plex_scan(seen_rating_keys)
            if items_pruned:
                logger.info(
                    "Library sync: pruned %s stale index row(s) absent from Plex scan",
                    items_pruned,
                )
        else:
            logger.warning(
                "Library sync: skipping stale-row prune — Plex scan returned no rating keys "
                "(%s item(s); empty or failed scan would wipe the index)",
                len(plex_items),
            )
        clock.finish(extra=f"{count} titles saved, pruned={items_pruned}")
        with db.connect() as conn:
            items_with_tmdb = conn.execute(
                "SELECT COUNT(*) AS cnt FROM library_items WHERE tmdb_id IS NOT NULL"
            ).fetchone()["cnt"]
            items_with_countries = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM library_items
                WHERE countries IS NOT NULL AND countries != '' AND countries != '[]'
                """
            ).fetchone()["cnt"]
            items_with_language = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM library_items
                WHERE original_language IS NOT NULL AND original_language != ''
                """
            ).fetchone()["cnt"]
        logger.info(
            "Library metadata coverage after sync: tmdb_id=%s countries=%s original_language=%s (of %s items)",
            items_with_tmdb,
            items_with_countries,
            items_with_language,
            count,
        )
        if count and items_with_tmdb == 0:
            logger.warning(
                "No library items have tmdb_id — verify Plex metadata is matched (not local:// only)."
            )
        if skipped_no_rating_key:
            logger.warning(
                "Skipped %s Plex items without rating_key during library sync",
                skipped_no_rating_key,
            )
        _save_sync_checkpoint(db, "enriching", movies=movie_count, shows=show_count, items=count)
    else:
        counts = db.library_counts()
        count = counts["items"]
        movie_count = counts["movies"]
        show_count = counts["shows"]
        _emit(progress, "enriching", 1, 1, "Metadata already enriched — skipped")
        logger.info("Library sync: skipping enriching (checkpoint)")

    if _should_run_phase(resume_after, "indexing"):
        clock.begin("building indexes")
        _emit(progress, "indexing", 0, 1, "Building search facets…")
        facet_count = rebuild_library_facets(db, progress=progress)
        _emit(progress, "indexing", 0, 1, "Building search index…")
        fts_count = rebuild_library_fts(db, progress=progress)
        _emit(progress, "indexing", 1, 1, "Search indexes ready")
        clock.finish(extra=f"facets={facet_count} fts={fts_count}")
        _save_sync_checkpoint(db, "indexing", movies=movie_count, shows=show_count, items=count)
    else:
        _emit(progress, "indexing", 1, 1, "Search indexes already built — skipped")
        logger.info("Library sync: skipping indexing (checkpoint)")

    if _should_run_phase(resume_after, "episodes"):
        clock.begin("syncing episodes")
        _emit(progress, "episodes", 0, 1, "Syncing TV episodes…")
        episode_stats = sync_tv_episodes(
            db,
            plex,
            progress=progress,
            plex_shows=shows or None,
            workers=enrich_workers,
        )
        clock.finish(
            extra=(
                f"shows={episode_stats.get('shows_synced')} "
                f"skipped_unchanged={episode_stats.get('shows_skipped_unchanged', 0)} "
                f"episodes={episode_stats.get('episodes_synced')}"
            )
        )
        _save_sync_checkpoint(db, "episodes", movies=movie_count, shows=show_count, items=count)
    else:
        _emit(progress, "episodes", 1, 1, "Episodes already synced — skipped")
        logger.info("Library sync: skipping episodes (checkpoint)")
        episode_stats = {"resumed": True}

    clock.begin("finishing")
    _emit(progress, "finishing", 0, 1, "Building recommendations…")
    embedded = await rebuild_embeddings(db, settings, progress=progress)
    refresh_library_overview_cache(db)
    # Household PLEX_TOKEN progress is not personal. Only attribute scans in
    # single-user mode (bootstrap owner). Multi-user relies on webhook Account.
    scan_user_id = None
    if not settings.features.multi_user_enabled:
        from projectionist.library.db import BOOTSTRAP_OWNER_ID

        scan_user_id = BOOTSTRAP_OWNER_ID
    rating_prompts = scan_for_rating_prompts(db, settings, user_id=scan_user_id)
    _emit(progress, "finishing", 1, 1, "Wrapping up…")
    clock.finish(extra=f"embeddings={embedded} rating_prompts={rating_prompts}")

    db.set_sync_state(
        "last_sync",
        json.dumps(
            {
                "items": count,
                "movies": movie_count,
                "shows": show_count,
                "embeddings": embedded,
                "facets": facet_count,
                "fts": fts_count,
                "episodes": episode_stats,
                "rating_prompts": rating_prompts,
                "items_pruned": items_pruned,
                "resumed_after": resume_after,
                "timestamp": time.time(),
            }
        ),
    )
    _clear_sync_checkpoint(db)

    from projectionist.library.arrival_pipeline import summarize_arrivals_for_full_sync

    after_sync_keys = _snapshot_library_rating_keys(db)
    newly_added_keys = after_sync_keys - before_sync_keys
    arrivals_reconcile = summarize_arrivals_for_full_sync(
        db,
        newly_added_keys=newly_added_keys,
        since_ts=previous_sync_ts,
    )
    logger.info(
        "Library sync arrivals since last sync: %s via events, %s via poll, found only by full sync: %s",
        arrivals_reconcile["via_events"],
        arrivals_reconcile["via_poll"],
        arrivals_reconcile["found_only_by_full_sync"],
    )

    logger.info(
        "Library sync complete — %s movies, %s shows, %s titles indexed",
        movie_count,
        show_count,
        count,
    )
    return {
        "items_synced": count,
        "movies": movie_count,
        "shows": show_count,
        "embeddings": embedded,
        "facets": facet_count,
        "fts": fts_count,
        "episodes": episode_stats,
        "rating_prompts": rating_prompts,
        "items_pruned": items_pruned,
        "resumed_after": resume_after,
        "arrivals_reconcile": arrivals_reconcile,
    }
