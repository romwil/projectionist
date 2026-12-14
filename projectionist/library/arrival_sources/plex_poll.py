"""Plex incremental poll arrival source (safety net, no Plex Pass required)."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexClient
from projectionist.library.arrival_pipeline import ArrivalEvent, process_arrivals
from projectionist.library.db import Database


def _optional_int(raw: Any) -> Optional[int]:
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None

logger = logging.getLogger(__name__)

PLEX_POLL_CURSOR_KEY = "arrivals.plex_poll.cursor"
DEFAULT_PAGE_SIZE = 100
MAX_PAGES_PER_SECTION = 50


def _section_matches_config(plex: Any, section_type: str, section_key: str) -> bool:
    if section_type == "movie":
        configured = getattr(plex, "movie_section", None)
        return not configured or str(configured) == str(section_key)
    if section_type == "show":
        configured = getattr(plex, "tv_section", None)
        return not configured or str(configured) == str(section_key)
    return False


def _recent_entries_for_section(
    plex: Any,
    section_key: str,
    *,
    plex_type: int,
    start: int,
    size: int,
) -> List[Dict[str, Any]]:
    """Fetch one newest-first page from a Plex section."""
    custom = getattr(plex, "recently_added_in_section", None)
    if callable(custom):
        return list(custom(section_key, plex_type=plex_type, start=start, size=size))

    root = plex._request_xml(
        f"/library/sections/{section_key}/all"
        f"?type={plex_type}&sort=addedAt:desc"
        f"&X-Plex-Container-Start={start}"
        f"&X-Plex-Container-Size={size}"
    )
    entries: List[Dict[str, Any]] = []
    for video in root.findall(".//Video"):
        rating_key = str(video.attrib.get("ratingKey") or "").strip()
        if not rating_key:
            continue
        entries.append(
            {
                "rating_key": rating_key,
                "added_at": _optional_int(video.attrib.get("addedAt")) or 0,
                "show_rating_key": str(video.attrib.get("grandparentRatingKey") or "").strip(),
                "parent_rating_key": str(video.attrib.get("parentRatingKey") or "").strip(),
                "season_number": _optional_int(video.attrib.get("parentIndex")),
                "episode_number": _optional_int(video.attrib.get("index")),
            }
        )
    return entries


class PlexPollSource:
    """Polls Plex library sections newest-first and stops at ``since_added_at``."""

    name: str = "plex-poll"
    platform: str = "plex"

    def __init__(self, plex: Any, *, page_size: int = DEFAULT_PAGE_SIZE) -> None:
        self.plex = plex
        self.page_size = max(10, int(page_size))

    def poll(self, since_added_at: Optional[int] = None) -> List[ArrivalEvent]:
        """Return ``added`` events across movie & TV sections newer than ``since_added_at``."""
        cutoff = int(since_added_at) if since_added_at is not None else 0
        events: List[ArrivalEvent] = []
        sections = self.plex.list_sections()

        for section in sections:
            section_type = str(getattr(section, "type", "") or "").strip().lower()
            section_key = str(getattr(section, "key", "") or "").strip()
            if section_type not in {"movie", "show"} or not section_key:
                continue
            if not _section_matches_config(self.plex, section_type, section_key):
                continue

            plex_type = 1 if section_type == "movie" else 4
            media_type = "movie" if section_type == "movie" else "episode"
            start = 0

            for _ in range(MAX_PAGES_PER_SECTION):
                page = _recent_entries_for_section(
                    self.plex,
                    section_key,
                    plex_type=plex_type,
                    start=start,
                    size=self.page_size,
                )
                if not page:
                    break

                reached_cursor = False
                for entry in page:
                    rating_key = str(entry.get("rating_key") or "").strip()
                    if not rating_key:
                        continue
                    added_at = int(entry.get("added_at") or 0)
                    if since_added_at is not None and added_at <= cutoff:
                        reached_cursor = True
                        break
                    ids: Dict[str, Any] = {"rating_key": rating_key}
                    if media_type == "episode":
                        show_key = str(entry.get("show_rating_key") or "").strip()
                        if show_key:
                            ids["show_rating_key"] = show_key
                        parent_key = str(entry.get("parent_rating_key") or "").strip()
                        if parent_key:
                            ids["parent_rating_key"] = parent_key
                        if entry.get("season_number") is not None:
                            ids["season_number"] = int(entry["season_number"])
                        if entry.get("episode_number") is not None:
                            ids["episode_number"] = int(entry["episode_number"])
                    events.append(
                        ArrivalEvent(
                            source=self.name,
                            platform=self.platform,
                            kind="added",
                            media_type=media_type,
                            ids=ids,
                            occurred_at=float(added_at),
                        )
                    )

                if reached_cursor or len(page) < self.page_size:
                    break
                start += len(page)

        events.sort(key=lambda ev: ev.occurred_at)
        return events


def _initial_cursor(db: Database, settings: Settings, now: float) -> int:
    """Choose a safe first-run cursor without backfilling the entire library."""
    raw_sync = db.get_sync_state("last_sync")
    if raw_sync:
        try:
            payload = json.loads(raw_sync)
            ts = float(payload.get("timestamp") or 0)
            if ts > 0 and (now - ts) <= 86400:
                return int(ts)
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    poll_minutes = max(5, min(60, int(getattr(settings, "arrivals_poll_minutes", 15) or 15)))
    return max(0, int(now) - poll_minutes * 60)


def poll_plex_arrivals(
    db: Database,
    settings: Settings,
    *,
    plex: Any = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Poll Plex since the stored cursor, process arrivals, and advance the cursor."""
    ts = time.time() if now is None else float(now)
    plex_client = plex
    if plex_client is None:
        if not settings.plex_url or not settings.plex_token:
            return {"status": "skipped", "reason": "plex_not_configured", "events": 0}
        plex_client = PlexClient(
            settings.plex_url,
            settings.plex_token,
            movie_section=settings.plex_movie_section or None,
            tv_section=settings.plex_tv_section or None,
        )

    raw_cursor = db.get_sync_state(PLEX_POLL_CURSOR_KEY)
    had_cursor = raw_cursor is not None
    if had_cursor:
        try:
            since_added_at = int(float(str(raw_cursor).strip()))
        except (TypeError, ValueError):
            since_added_at = _initial_cursor(db, settings, ts)
    else:
        since_added_at = _initial_cursor(db, settings, ts)

    source = PlexPollSource(plex_client)
    events = source.poll(since_added_at=since_added_at)
    result = process_arrivals(db, settings, events, plex=plex_client, now=ts)

    if events:
        if result.get("errors", 0) == 0 or result.get("processed", 0) > 0:
            max_seen = max(int(ev.occurred_at) for ev in events)
            new_cursor = max(since_added_at, max_seen)
            db.set_sync_state(PLEX_POLL_CURSOR_KEY, str(new_cursor))
    elif not had_cursor:
        db.set_sync_state(PLEX_POLL_CURSOR_KEY, str(since_added_at))

    return {
        "status": "completed",
        "events": len(events),
        "cursor": db.get_sync_state(PLEX_POLL_CURSOR_KEY),
        **result,
    }
