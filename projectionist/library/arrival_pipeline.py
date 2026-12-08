"""Unified arrival-monitoring pipeline across Plex and *arr sources.

Every arrival source (Plex poll, Plex webhook, Plex event stream, Sonarr/Radarr
imports) emits :class:`ArrivalEvent` objects into :func:`process_arrivals`.
The pipeline dedupes events through ``arrival_events`` (1-hour window), performs
a targeted metadata fetch and upsert for just the arrived item, refreshes
episode rollups, invalidates explore caches, and triggers watchlist/gap
arrival notifications once per batch.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence, Set, Tuple, runtime_checkable

from projectionist.config_store import Settings
from projectionist.connectors.fanart import FanartClient
from projectionist.connectors.plex import PlexClient, PlexEpisode
from projectionist.connectors.tmdb import TMDBClient
from projectionist.library.db import Database
from projectionist.library.episodes import _upsert_episodes_for_show
from projectionist.library.sync import _enrich_plex_item
from projectionist.notifications.arrivals import notify_arrivals

logger = logging.getLogger(__name__)

ARRIVAL_DEDUPE_WINDOW_SECONDS = 3600  # 1 hour

_EVENT_SOURCES = frozenset({"plex-events", "plex-webhook"})
_POLL_SOURCES = frozenset({"plex-poll", "sonarr", "radarr"})


@dataclass(frozen=True)
class ArrivalEvent:
    """One normalized arrival notification from any platform source."""

    source: str  # e.g. "plex-poll" | "plex-webhook" | "plex-events" | "sonarr" | "radarr"
    platform: str  # e.g. "plex" | "sonarr" | "radarr"
    kind: str  # "added" | "updated" | "removed"
    media_type: str  # "movie" | "show" | "season" | "episode" | ""
    ids: Dict[str, Any] = field(default_factory=dict)
    occurred_at: float = 0.0

    @property
    def item_key(self) -> str:
        raw = self.ids.get("rating_key") or self.ids.get("item_key") or ""
        return str(raw).strip()


@runtime_checkable
class ArrivalSource(Protocol):
    """Protocol implemented by every arrival source."""

    name: str
    platform: str

    def poll(self, since: Optional[int] = None) -> List[ArrivalEvent]:
        """Return arrival events strictly newer than ``since``."""
        ...


def _is_duplicate(
    db: Database,
    *,
    platform: str,
    item_key: str,
    kind: str,
    now: float,
    window_seconds: int,
) -> bool:
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT processed_at FROM arrival_events
            WHERE platform = ? AND item_key = ? AND kind = ?
            """,
            (platform, item_key, kind),
        ).fetchone()
    if row is None:
        return False
    try:
        processed_at = float(row["processed_at"])
    except (TypeError, ValueError):
        return False
    return (now - processed_at) < float(window_seconds)


def _record_arrival_event(
    db: Database,
    event: ArrivalEvent,
    *,
    item_key: str,
    processed_at: float,
) -> None:
    occurred = float(event.occurred_at or processed_at)

    def _write() -> None:
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO arrival_events (
                    platform, item_key, kind, source, occurred_at, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, item_key, kind) DO UPDATE SET
                    source = excluded.source,
                    occurred_at = excluded.occurred_at,
                    processed_at = excluded.processed_at
                """,
                (
                    event.platform,
                    item_key,
                    event.kind,
                    event.source,
                    occurred,
                    processed_at,
                ),
            )

    db.run_write(_write, label="record_arrival_event")


def _upsert_plex_item(
    db: Database,
    plex: Any,
    tmdb: Optional[Any],
    fanart: Optional[Any],
    rating_key: str,
) -> Optional[Tuple[int, str]]:
    """Fetch one movie or show from Plex, enrich via sync helper, and upsert."""
    item = plex.get_metadata(rating_key)
    outcome = _enrich_plex_item(
        item,
        plex,
        tmdb,
        fanart,
        set(),
        set(),
    )
    if outcome.status != "ok" or outcome.row is None:
        if outcome.error is not None:
            raise outcome.error
        return None
    item_id = db.upsert_library_item(outcome.row)
    return (item_id, str(outcome.row.get("media_type") or item.media_type or ""))


def _ensure_show_in_db(
    db: Database,
    plex: Any,
    tmdb: Optional[Any],
    fanart: Optional[Any],
    show_rating_key: str,
) -> Optional[int]:
    existing = db.library_item_by_rating_key(show_rating_key)
    if existing is not None:
        return int(existing["id"])
    upserted = _upsert_plex_item(db, plex, tmdb, fanart, show_rating_key)
    if upserted is None:
        return None
    return upserted[0]


def _fetch_single_episode(
    plex: Any,
    rating_key: str,
    *,
    fallback_show_key: str = "",
) -> Tuple[PlexEpisode, str]:
    """Return ``(PlexEpisode, show_rating_key)`` for one episode rating key."""
    custom_getter = getattr(plex, "get_episode_metadata", None)
    if callable(custom_getter):
        res = custom_getter(rating_key)
        if isinstance(res, tuple) and len(res) == 2:
            ep, show_key = res
            return ep, str(show_key or fallback_show_key).strip()
        return res, str(getattr(res, "show_rating_key", "") or fallback_show_key).strip()

    root = plex._request_xml(f"/library/metadata/{rating_key}?includeGuids=1&includeMarkers=1")
    video = root.find(".//Video")
    if video is None:
        raise RuntimeError(f"No episode metadata for rating key {rating_key}")
    show_key = str(video.attrib.get("grandparentRatingKey") or fallback_show_key).strip()
    episodes = plex._parse_episode_elements([video])
    if not episodes:
        raise RuntimeError(f"Could not parse episode metadata for rating key {rating_key}")
    return episodes[0], show_key


def _resolve_season_show_key(plex: Any, season_rating_key: str, fallback: str = "") -> str:
    if fallback:
        return fallback
    custom_getter = getattr(plex, "get_season_show_key", None)
    if callable(custom_getter):
        key = str(custom_getter(season_rating_key) or "").strip()
        if key:
            return key
    root = plex._request_xml(f"/library/metadata/{season_rating_key}")
    directory = root.find(".//Directory")
    if directory is not None:
        return str(directory.attrib.get("parentRatingKey") or "").strip()
    return ""


def _resolve_unknown_media_type(plex: Any, rating_key: str) -> str:
    """Inspect Plex metadata XML when an event omitted ``media_type``."""
    root = plex._request_xml(f"/library/metadata/{rating_key}?includeGuids=1&includeMarkers=1")
    node = root.find(".//Video")
    if node is None:
        node = root.find(".//Directory")
    if node is None:
        return ""
    raw_type = str(node.attrib.get("type") or "").strip().lower()
    if raw_type in {"movie", "show", "season", "episode"}:
        return raw_type
    return "show" if node.tag == "Directory" else "movie"


def _handle_upsert_event(
    db: Database,
    plex: Any,
    tmdb: Optional[Any],
    fanart: Optional[Any],
    event: ArrivalEvent,
    *,
    item_key: str,
) -> Optional[int]:
    """Upsert one arrived item and return affected ``show_item_id`` if TV."""
    media_type = str(event.media_type or "").strip().lower()
    if media_type not in {"movie", "show", "season", "episode"}:
        media_type = _resolve_unknown_media_type(plex, item_key)

    if media_type == "movie":
        _upsert_plex_item(db, plex, tmdb, fanart, item_key)
        return None

    if media_type == "show":
        result = _upsert_plex_item(db, plex, tmdb, fanart, item_key)
        if result is None:
            return None
        show_id = result[0]
        episodes = plex.show_all_episodes(item_key)
        _upsert_episodes_for_show(db, show_id, episodes)
        db.update_show_episode_rollups(show_id)
        return show_id

    if media_type == "season":
        fallback_show = str(
            event.ids.get("show_rating_key") or event.ids.get("parent_rating_key") or ""
        ).strip()
        show_key = _resolve_season_show_key(plex, item_key, fallback=fallback_show)
        if not show_key:
            raise RuntimeError(f"Season arrival {item_key} missing parent show rating key")
        season_show_id = _ensure_show_in_db(db, plex, tmdb, fanart, show_key)
        if season_show_id is None:
            return None
        episodes = plex.season_episodes(item_key)
        _upsert_episodes_for_show(db, season_show_id, episodes)
        db.update_show_episode_rollups(season_show_id)
        return season_show_id

    if media_type == "episode":
        fallback_show = str(
            event.ids.get("show_rating_key") or event.ids.get("grandparent_rating_key") or ""
        ).strip()
        episode, show_key = _fetch_single_episode(plex, item_key, fallback_show_key=fallback_show)
        if not show_key:
            raise RuntimeError(f"Episode arrival {item_key} missing parent show rating key")
        ep_show_id = _ensure_show_in_db(db, plex, tmdb, fanart, show_key)
        if ep_show_id is None:
            return None
        _upsert_episodes_for_show(db, ep_show_id, [episode])
        db.update_show_episode_rollups(ep_show_id)
        return ep_show_id

    raise RuntimeError(f"Unsupported arrival media_type={media_type!r} for key={item_key}")


def _handle_removed_event(db: Database, event: ArrivalEvent, *, item_key: str) -> int:
    """Remove an item or episode using the same DB deletion helpers as full sync."""
    media_type = str(event.media_type or "").strip().lower()
    if media_type == "episode":
        with db.connect() as conn:
            row = conn.execute(
                "SELECT show_item_id FROM library_episodes WHERE rating_key = ?",
                (item_key,),
            ).fetchone()
        if row is None:
            return 0
        return db.delete_episode_by_rating_key(int(row["show_item_id"]), item_key)

    if media_type == "season":
        show_key = str(
            event.ids.get("show_rating_key") or event.ids.get("parent_rating_key") or ""
        ).strip()
        season_num = event.ids.get("season_number")
        if show_key and season_num is not None:
            show_row = db.library_item_by_rating_key(show_key)
            if show_row is not None:
                return db.delete_episodes_for_season(int(show_row["id"]), int(season_num))
        return 0

    # Movie, show, or unspecified key: prune via the same method full sync calls.
    removed = db.delete_library_items_by_rating_keys([item_key])
    if removed:
        return removed
    # Fall back to episode removal if the key was an episode with unspecified type.
    with db.connect() as conn:
        row = conn.execute(
            "SELECT show_item_id FROM library_episodes WHERE rating_key = ?",
            (item_key,),
        ).fetchone()
    if row is not None:
        return db.delete_episode_by_rating_key(int(row["show_item_id"]), item_key)
    return 0


def _invalidate_caches() -> None:
    try:
        from projectionist.library.explore_hub import invalidate_explore_hub_cache

        invalidate_explore_hub_cache()
    except Exception:  # noqa: BLE001 — cache invalidation must not break arrivals
        pass


def _show_rating_keys_for_ids(db: Database, show_ids: Sequence[int]) -> Set[str]:
    clean_ids = sorted({int(sid) for sid in show_ids if sid is not None})
    if not clean_ids:
        return set()
    placeholders = ",".join("?" for _ in clean_ids)
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT rating_key FROM library_items WHERE id IN ({placeholders})",
            tuple(clean_ids),
        ).fetchall()
    return {str(row["rating_key"]).strip() for row in rows if row["rating_key"]}


def fanout_new_episode_notifications(
    db: Database,
    settings: Settings,
    affected_show_ids: Sequence[int],
    *,
    source_label: str = "",
    now: Optional[float] = None,
) -> Dict[str, int]:
    """Deliver bell-only ``new-episode`` cards to caught-up members for affected shows."""
    if not affected_show_ids or not bool(getattr(settings, "arrivals_new_episode_cards", True)):
        return {"delivered": 0, "deduped": 0}

    from projectionist.library.feeds import feed_new_episodes_for_member
    from projectionist.notifications.service import deliver_notification

    ts = time.time() if now is None else float(now)
    show_id_set = {int(sid) for sid in affected_show_ids if sid is not None}
    show_key_set = _show_rating_keys_for_ids(db, list(show_id_set))
    if not show_id_set and not show_key_set:
        return {"delivered": 0, "deduped": 0}

    users = [
        u for u in db.list_users(limit=200) if not u.get("disabled") and str(u.get("id") or "").strip()
    ]
    delivered = 0
    deduped = 0
    for user in users:
        uid = str(user["id"]).strip()
        try:
            feed = feed_new_episodes_for_member(
                db, user_id=uid, limit=25, days=30, now=int(ts)
            )
        except Exception:  # noqa: BLE001 — isolate per-member errors
            logger.debug("New-episode feed failed for user %s", uid, exc_info=True)
            continue
        for item in feed.get("items") or ():
            item_id = item.get("id")
            show_key = str(item.get("rating_key") or "").strip()
            id_match = isinstance(item_id, int) and item_id in show_id_set
            key_match = bool(show_key) and show_key in show_key_set
            if not id_match and not key_match:
                continue
            ep_key = str(item.get("play_rating_key") or "").strip()
            if not ep_key:
                continue
            if db.has_notification_for_rating_key(
                user_id=uid, kind="new-episode", rating_key=ep_key
            ):
                deduped += 1
                continue
            show_title = str(item.get("title") or "Show").strip()
            season = item.get("continue_season")
            episode_num = item.get("continue_episode")
            ep_title = str(item.get("continue_episode_title") or "").strip()
            ep_code = (
                f"S{season} E{episode_num}"
                if season is not None and episode_num is not None
                else ""
            )
            body_parts = [part for part in (ep_code, ep_title) if part]
            if episode_num == 1 and not ep_title:
                body_parts.append("season premiere")
            body = " · ".join(body_parts) or "New episode available"
            poster_url = str(item.get("poster_url") or "").strip() or (
                f"/api/poster/plex/{show_key}" if show_key else None
            )
            payload: Dict[str, Any] = {
                "show_rating_key": show_key or None,
                "episode_rating_key": ep_key,
                "season_number": season,
                "episode_number": episode_num,
                "episode_title": ep_title or None,
                "source": source_label or None,
                "path": f"/title/{show_key}" if show_key else None,
            }
            try:
                res = deliver_notification(
                    db,
                    settings,
                    user_id=uid,
                    kind="new-episode",
                    title=f"New episode of {show_title}",
                    body=body,
                    payload=payload,
                    media_type="episode",
                    rating_key=ep_key,
                    poster_url=poster_url,
                    allow_email=False,
                    allow_apprise=False,
                )
                if res.get("notification") is not None:
                    delivered += 1
            except Exception:  # noqa: BLE001 — isolate per-member delivery errors
                logger.debug("New-episode bell delivery failed for user %s", uid, exc_info=True)
    return {"delivered": delivered, "deduped": deduped}


def process_arrivals(
    db: Database,
    settings: Settings,
    events: Sequence[ArrivalEvent],
    *,
    plex: Any = None,
    tmdb: Any = None,
    fanart: Any = None,
    now: Optional[float] = None,
    dedupe_window_seconds: int = ARRIVAL_DEDUPE_WINDOW_SECONDS,
) -> Dict[str, Any]:
    """Dedupe, upsert/remove, and fan out a batch of :class:`ArrivalEvent` items."""
    started = time.monotonic()
    ts = time.time() if now is None else float(now)

    if not events:
        return {
            "processed": 0,
            "deduped": 0,
            "upserted": 0,
            "removed": 0,
            "errors": 0,
            "affected_show_ids": [],
            "ms": 0,
        }

    needs_plex = any(event.kind != "removed" for event in events)
    plex_client = plex
    if needs_plex and plex_client is None:
        if not settings.plex_url or not settings.plex_token:
            logger.debug("Arrivals skipped: Plex is not configured")
            return {
                "processed": 0,
                "deduped": 0,
                "upserted": 0,
                "removed": 0,
                "errors": 0,
                "skipped": len(events),
                "affected_show_ids": [],
                "ms": int((time.monotonic() - started) * 1000),
            }
        plex_client = PlexClient(
            settings.plex_url,
            settings.plex_token,
            movie_section=settings.plex_movie_section or None,
            tv_section=settings.plex_tv_section or None,
        )

    tmdb_client = tmdb if tmdb is not None else (TMDBClient(settings.tmdb_api_key) if settings.tmdb_api_key else None)
    fanart_client = fanart if fanart is not None else (FanartClient(settings.fanart_api_key) if settings.fanart_api_key else None)

    deduped = 0
    upserted = 0
    removed = 0
    errors = 0
    affected_show_ids: Set[int] = set()
    seen_in_batch: Set[Tuple[str, str, str]] = set()
    sources: Set[str] = set()

    for event in events:
        sources.add(event.source or "unknown")
        item_key = event.item_key
        if not item_key:
            logger.debug("Skipping arrival event without item_key source=%s", event.source)
            continue

        dedupe_tuple = (event.platform, item_key, event.kind)
        if dedupe_tuple in seen_in_batch or _is_duplicate(
            db,
            platform=event.platform,
            item_key=item_key,
            kind=event.kind,
            now=ts,
            window_seconds=dedupe_window_seconds,
        ):
            deduped += 1
            continue
        seen_in_batch.add(dedupe_tuple)

        try:
            if event.kind == "removed":
                _handle_removed_event(db, event, item_key=item_key)
                removed += 1
            else:
                show_id = _handle_upsert_event(
                    db,
                    plex_client,
                    tmdb_client,
                    fanart_client,
                    event,
                    item_key=item_key,
                )
                if show_id is not None:
                    affected_show_ids.add(show_id)
                upserted += 1
            _record_arrival_event(db, event, item_key=item_key, processed_at=ts)
        except Exception as exc:  # noqa: BLE001 — isolate per-event errors
            errors += 1
            logger.warning(
                "Arrival event failed source=%s platform=%s kind=%s key=%s: %s",
                event.source,
                event.platform,
                event.kind,
                item_key,
                exc,
            )

    if upserted > 0 or removed > 0:
        _invalidate_caches()

    if upserted > 0:
        try:
            notify_arrivals(db, settings, now=ts)
        except Exception as exc:  # noqa: BLE001 — notifications never break arrivals
            logger.warning("Arrival notifications fan-out failed: %s", exc)

    new_ep_delivered = 0
    if upserted > 0 and affected_show_ids:
        try:
            source_hint = ",".join(sorted(sources)) or "unknown"
            ep_fanout = fanout_new_episode_notifications(
                db,
                settings,
                sorted(affected_show_ids),
                source_label=source_hint,
                now=ts,
            )
            new_ep_delivered = int(ep_fanout.get("delivered") or 0)
        except Exception as exc:  # noqa: BLE001 — notifications never break arrivals
            logger.warning("New-episode bell fan-out failed: %s", exc)

    elapsed_ms = int((time.monotonic() - started) * 1000)
    source_label = ",".join(sorted(sources)) or "unknown"
    logger.info(
        "Arrivals processed: source=%s count=%d deduped=%d upserted=%d removed=%d errors=%d ms=%d",
        source_label,
        len(events),
        deduped,
        upserted,
        removed,
        errors,
        elapsed_ms,
    )
    return {
        "processed": upserted + removed,
        "deduped": deduped,
        "upserted": upserted,
        "removed": removed,
        "errors": errors,
        "affected_show_ids": sorted(affected_show_ids),
        "new_episode_notifications": new_ep_delivered,
        "ms": elapsed_ms,
    }


def summarize_arrivals_for_full_sync(
    db: Database,
    *,
    newly_added_keys: Set[str],
    since_ts: Optional[float] = None,
) -> Dict[str, int]:
    """Compare full-sync additions against ``arrival_events`` for reconciliation logging."""
    via_events = 0
    via_poll = 0
    known_added_keys: Set[str] = set()
    try:
        with db.connect() as conn:
            if since_ts is not None:
                rows = conn.execute(
                    """
                    SELECT source, COUNT(*) AS cnt FROM arrival_events
                    WHERE kind = 'added' AND processed_at >= ?
                    GROUP BY source
                    """,
                    (float(since_ts),),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT source, COUNT(*) AS cnt FROM arrival_events
                    WHERE kind = 'added'
                    GROUP BY source
                    """
                ).fetchall()
            for row in rows:
                src = str(row["source"] or "")
                cnt = int(row["cnt"] or 0)
                if src in _EVENT_SOURCES:
                    via_events += cnt
                elif src in _POLL_SOURCES:
                    via_poll += cnt
            key_rows = conn.execute(
                "SELECT item_key FROM arrival_events WHERE kind = 'added'"
            ).fetchall()
            known_added_keys = {str(row["item_key"]) for row in key_rows if row["item_key"]}
    except Exception:  # noqa: BLE001 — never fail a full sync over summary stats
        pass

    found_only = len(newly_added_keys - known_added_keys)
    return {
        "via_events": via_events,
        "via_poll": via_poll,
        "found_only_by_full_sync": found_only,
    }
