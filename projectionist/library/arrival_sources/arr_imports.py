"""Sonarr / Radarr import arrival source (``downloadFolderImported``)."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from projectionist.config_store import Settings
from projectionist.connectors.radarr import RadarrClient
from projectionist.connectors.sonarr import SonarrClient
from projectionist.library.arrival_pipeline import ArrivalEvent, process_arrivals
from projectionist.library.db import Database

logger = logging.getLogger(__name__)

SONARR_CURSOR_KEY = "arrivals.sonarr.cursor"
RADARR_CURSOR_KEY = "arrivals.radarr.cursor"
SONARR_PENDING_KEY = "arrivals.sonarr.pending"
RADARR_PENDING_KEY = "arrivals.radarr.pending"

MAX_PENDING_ATTEMPTS = 6
INITIAL_LOOKBACK_SECONDS = 3600  # 1 hour


def _safe_int(value: Any) -> Optional[int]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_iso_ts(raw: Any) -> Optional[float]:
    text = str(raw or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _format_iso_ts(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_pending(db: Database, key: str) -> List[Dict[str, Any]]:
    raw = db.get_sync_state(key)
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in parsed:
        if isinstance(item, dict) and isinstance(item.get("record"), dict):
            out.append(
                {
                    "record": dict(item["record"]),
                    "attempts": int(item.get("attempts") or 0),
                }
            )
    return out


def _save_pending(db: Database, key: str, items: List[Dict[str, Any]]) -> None:
    db.set_sync_state(key, json.dumps(items, separators=(",", ":")))


def _normalize_sonarr_record(raw: Mapping[str, Any]) -> Dict[str, Any]:
    raw_series = raw.get("series")
    series: Mapping[str, Any] = raw_series if isinstance(raw_series, Mapping) else {}
    raw_episode = raw.get("episode")
    episode: Mapping[str, Any] = raw_episode if isinstance(raw_episode, Mapping) else {}
    raw_data = raw.get("data")
    data: Mapping[str, Any] = raw_data if isinstance(raw_data, Mapping) else {}
    return {
        "history_id": _safe_int(raw.get("id")),
        "tvdb_id": _safe_int(series.get("tvdbId") or raw.get("tvdbId")),
        "tmdb_id": _safe_int(series.get("tmdbId") or raw.get("tmdbId")),
        "season_number": _safe_int(
            episode.get("seasonNumber")
            if episode.get("seasonNumber") is not None
            else raw.get("seasonNumber")
        ),
        "episode_number": _safe_int(
            episode.get("episodeNumber")
            if episode.get("episodeNumber") is not None
            else raw.get("episodeNumber")
        ),
        "date": str(raw.get("date") or "").strip(),
        "imported_path": str(
            data.get("importedPath") or data.get("droppedPath") or raw.get("importedPath") or ""
        ).strip(),
    }


def _normalize_radarr_record(raw: Mapping[str, Any]) -> Dict[str, Any]:
    raw_movie = raw.get("movie")
    movie: Mapping[str, Any] = raw_movie if isinstance(raw_movie, Mapping) else {}
    raw_data = raw.get("data")
    data: Mapping[str, Any] = raw_data if isinstance(raw_data, Mapping) else {}
    return {
        "history_id": _safe_int(raw.get("id")),
        "tmdb_id": _safe_int(movie.get("tmdbId") or raw.get("tmdbId")),
        "date": str(raw.get("date") or "").strip(),
        "imported_path": str(
            data.get("importedPath") or data.get("droppedPath") or raw.get("importedPath") or ""
        ).strip(),
    }


def _pending_dedupe_key(source: str, record: Mapping[str, Any]) -> Tuple[Any, ...]:
    history_id = record.get("history_id")
    if history_id is not None:
        return (source, "id", int(history_id))
    return (
        source,
        record.get("tvdb_id"),
        record.get("tmdb_id"),
        record.get("season_number"),
        record.get("episode_number"),
        record.get("date"),
    )


def _lookup_episode_rating_key(
    db: Database,
    *,
    show_item_id: int,
    show_rating_key: str,
    season_number: int,
    episode_number: int,
    plex: Any = None,
) -> Optional[str]:
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT rating_key FROM library_episodes
            WHERE show_item_id = ? AND season_number = ? AND episode_number = ?
            LIMIT 1
            """,
            (show_item_id, season_number, episode_number),
        ).fetchone()
    if row is not None:
        key = str(row["rating_key"] or "").strip()
        if key:
            return key

    if plex is not None and show_rating_key:
        try:
            for ep in plex.show_episodes(show_rating_key):
                if (
                    int(ep.season_number) == int(season_number)
                    and int(ep.episode_number) == int(episode_number)
                    and str(ep.rating_key or "").strip()
                ):
                    return str(ep.rating_key).strip()
        except Exception:  # noqa: BLE001 — fall back to retry queue
            logger.debug("Sonarr arrival Plex episode lookup failed", exc_info=True)
    return None


def map_sonarr_import_to_event(
    db: Database,
    record: Mapping[str, Any],
    *,
    plex: Any = None,
) -> Optional[ArrivalEvent]:
    """Map one normalized Sonarr import record to a Plex :class:`ArrivalEvent`."""
    tvdb_id = _safe_int(record.get("tvdb_id"))
    tmdb_id = _safe_int(record.get("tmdb_id"))
    season_number = _safe_int(record.get("season_number"))
    episode_number = _safe_int(record.get("episode_number"))

    show_row = db.library_item_by_tvdb(tvdb_id) if tvdb_id is not None else None
    if show_row is None and tmdb_id is not None:
        show_row = db.library_item_by_tmdb(tmdb_id, "show")
    if show_row is None:
        return None

    show_item_id = int(show_row["id"])
    show_rating_key = str(show_row["rating_key"] or "").strip()
    if not show_rating_key:
        return None

    occurred_at = _parse_iso_ts(record.get("date")) or 0.0
    imported_path = str(record.get("imported_path") or "").strip()

    if season_number is not None and episode_number is not None:
        ep_key = _lookup_episode_rating_key(
            db,
            show_item_id=show_item_id,
            show_rating_key=show_rating_key,
            season_number=season_number,
            episode_number=episode_number,
            plex=plex,
        )
        if not ep_key:
            return None
        ids: Dict[str, Any] = {
            "rating_key": ep_key,
            "show_rating_key": show_rating_key,
            "season_number": season_number,
            "episode_number": episode_number,
        }
        if tvdb_id is not None:
            ids["tvdb_id"] = tvdb_id
        if tmdb_id is not None:
            ids["tmdb_id"] = tmdb_id
        if imported_path:
            ids["file_path"] = imported_path
        return ArrivalEvent(
            source="sonarr",
            platform="plex",
            kind="added",
            media_type="episode",
            ids=ids,
            occurred_at=occurred_at,
        )

    ids = {"rating_key": show_rating_key}
    if tvdb_id is not None:
        ids["tvdb_id"] = tvdb_id
    if tmdb_id is not None:
        ids["tmdb_id"] = tmdb_id
    if imported_path:
        ids["file_path"] = imported_path
    return ArrivalEvent(
        source="sonarr",
        platform="plex",
        kind="added",
        media_type="show",
        ids=ids,
        occurred_at=occurred_at,
    )


def map_radarr_import_to_event(
    db: Database,
    record: Mapping[str, Any],
) -> Optional[ArrivalEvent]:
    """Map one normalized Radarr import record to a Plex :class:`ArrivalEvent`."""
    tmdb_id = _safe_int(record.get("tmdb_id"))
    if tmdb_id is None:
        return None
    movie_row = db.library_item_by_tmdb(tmdb_id, "movie")
    if movie_row is None:
        return None
    rating_key = str(movie_row["rating_key"] or "").strip()
    if not rating_key:
        return None

    ids: Dict[str, Any] = {
        "rating_key": rating_key,
        "tmdb_id": tmdb_id,
    }
    imported_path = str(record.get("imported_path") or "").strip()
    if imported_path:
        ids["file_path"] = imported_path
    return ArrivalEvent(
        source="radarr",
        platform="plex",
        kind="added",
        media_type="movie",
        ids=ids,
        occurred_at=_parse_iso_ts(record.get("date")) or 0.0,
    )


class ArrImportSource:
    """Poll Sonarr or Radarr ``history/since`` for ``downloadFolderImported`` entries."""

    def __init__(
        self,
        *,
        name: str,
        client: Any,
        db: Database,
        cursor_key: str,
        pending_key: str,
        normalize_fn: Callable[[Mapping[str, Any]], Dict[str, Any]],
        map_fn: Callable[[Database, Mapping[str, Any]], Optional[ArrivalEvent]],
    ) -> None:
        self.name = name
        self.platform = name
        self._client = client
        self._db = db
        self._cursor_key = cursor_key
        self._pending_key = pending_key
        self._normalize_fn = normalize_fn
        self._map_fn = map_fn

    def poll_imports(self, *, now: Optional[float] = None) -> Tuple[List[ArrivalEvent], int, int]:
        """Fetch new imports, retry pending ones, advance cursor, return ``(events, pending, dropped)``."""
        ts = time.time() if now is None else float(now)
        raw_cursor = self._db.get_sync_state(self._cursor_key)
        cursor_ts = _parse_iso_ts(raw_cursor) if raw_cursor else None
        since_str = raw_cursor if cursor_ts is not None else _format_iso_ts(ts - INITIAL_LOOKBACK_SECONDS)

        fetched = self._client.history_since(since_str)
        existing_pending = _load_pending(self._db, self._pending_key)

        candidates: List[Dict[str, Any]] = []
        seen_keys: set[Tuple[Any, ...]] = set()
        for entry in existing_pending:
            key = _pending_dedupe_key(self.name, entry["record"])
            seen_keys.add(key)
            candidates.append(entry)

        max_seen_ts: Optional[float] = cursor_ts
        for raw_item in fetched:
            if not isinstance(raw_item, Mapping):
                continue
            event_type = str(raw_item.get("eventType") or "").strip()
            if event_type and event_type != "downloadFolderImported":
                continue
            record = self._normalize_fn(raw_item)
            rec_ts = _parse_iso_ts(record.get("date"))
            if rec_ts is not None:
                if max_seen_ts is None or rec_ts > max_seen_ts:
                    max_seen_ts = rec_ts
                if cursor_ts is not None and rec_ts <= cursor_ts:
                    continue
            key = _pending_dedupe_key(self.name, record)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            candidates.append({"record": record, "attempts": 0})

        events: List[ArrivalEvent] = []
        next_pending: List[Dict[str, Any]] = []
        dropped = 0

        for candidate in candidates:
            record = candidate["record"]
            mapped = self._map_fn(self._db, record)
            if mapped is not None:
                events.append(mapped)
                continue
            attempts = int(candidate.get("attempts") or 0) + 1
            if attempts >= MAX_PENDING_ATTEMPTS:
                dropped += 1
                logger.debug(
                    "Dropping unscanned %s import after %d attempts: tvdb=%s tmdb=%s s=%s e=%s",
                    self.name,
                    attempts,
                    record.get("tvdb_id"),
                    record.get("tmdb_id"),
                    record.get("season_number"),
                    record.get("episode_number"),
                )
            else:
                next_pending.append({"record": record, "attempts": attempts})

        _save_pending(self._db, self._pending_key, next_pending)
        if max_seen_ts is not None and (cursor_ts is None or max_seen_ts > cursor_ts):
            self._db.set_sync_state(self._cursor_key, _format_iso_ts(max_seen_ts))
        elif cursor_ts is None:
            self._db.set_sync_state(self._cursor_key, _format_iso_ts(ts))

        return events, len(next_pending), dropped


def poll_arr_imports(
    db: Database,
    settings: Settings,
    *,
    sonarr: Any = None,
    radarr: Any = None,
    plex: Any = None,
    now: Optional[float] = None,
    process_fn: Callable[..., Dict[str, Any]] = process_arrivals,
) -> Dict[str, Any]:
    """Poll configured Sonarr and Radarr instances for imported arrivals."""
    ts = time.time() if now is None else float(now)

    sonarr_client = sonarr
    if sonarr_client is None and settings.sonarr_url and settings.sonarr_api_key:
        sonarr_client = SonarrClient(settings.sonarr_url, settings.sonarr_api_key)

    radarr_client = radarr
    if radarr_client is None and settings.radarr_url and settings.radarr_api_key:
        radarr_client = RadarrClient(settings.radarr_url, settings.radarr_api_key)

    if sonarr_client is None and radarr_client is None:
        return {
            "status": "skipped",
            "reason": "arr_not_configured",
            "processed": 0,
            "pending": 0,
            "dropped": 0,
        }

    all_events: List[ArrivalEvent] = []
    total_pending = 0
    total_dropped = 0
    errors = 0

    if sonarr_client is not None:
        source = ArrImportSource(
            name="sonarr",
            client=sonarr_client,
            db=db,
            cursor_key=SONARR_CURSOR_KEY,
            pending_key=SONARR_PENDING_KEY,
            normalize_fn=_normalize_sonarr_record,
            map_fn=lambda d, rec: map_sonarr_import_to_event(d, rec, plex=plex),
        )
        try:
            events, pending, dropped = source.poll_imports(now=ts)
            all_events.extend(events)
            total_pending += pending
            total_dropped += dropped
        except Exception as exc:  # noqa: BLE001
            errors += 1
            logger.warning("Sonarr import arrival poll failed: %s", exc)

    if radarr_client is not None:
        source = ArrImportSource(
            name="radarr",
            client=radarr_client,
            db=db,
            cursor_key=RADARR_CURSOR_KEY,
            pending_key=RADARR_PENDING_KEY,
            normalize_fn=_normalize_radarr_record,
            map_fn=map_radarr_import_to_event,
        )
        try:
            events, pending, dropped = source.poll_imports(now=ts)
            all_events.extend(events)
            total_pending += pending
            total_dropped += dropped
        except Exception as exc:  # noqa: BLE001
            errors += 1
            logger.warning("Radarr import arrival poll failed: %s", exc)

    summary: Dict[str, Any] = {
        "processed": 0,
        "deduped": 0,
        "upserted": 0,
        "removed": 0,
        "errors": errors,
    }
    if all_events:
        pipeline_summary = process_fn(db, settings, all_events, plex=plex, now=ts)
        summary.update(pipeline_summary)
        summary["errors"] = int(pipeline_summary.get("errors") or 0) + errors

    return {
        "status": "completed",
        "events": len(all_events),
        "pending": total_pending,
        "dropped": total_dropped,
        **summary,
    }
