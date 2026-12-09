"""Automatic Holiday Live channel lifecycle & curation.

When a holiday observance is inside its active window with both ``enabled`` and
``schedule_publish`` ("Live carries a block for this holiday") turned on,
Projectionist maintains a dedicated native Live channel in ``live_lineup.json``
keyed to that observance (``source="holiday"``, ``holiday_id=<id>``).

* Idempotent: repeated runs update the same channel in place (preserving its
  id, channel number, and playhead origin) without creating duplicates.
* Curated: reuses the holiday's curated Explore shelf (owner/agent pins &
  theme); during scheduled runs with an LLM configured, invokes the seasonal
  curator when the shelf has not yet been curated; always falls back cleanly
  to deterministic matched library titles when no LLM is configured.
* Isolated: when a holiday's window ends, or the owner turns off the holiday
  or its Live toggle, or deletes the observance, only holiday-managed channels
  are retired — ordinary user-created Live channels are never touched.
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from projectionist.config_store import validate_llm_settings
from projectionist.library.db import Database
from projectionist.library.feeds import preview_holiday_rail
from projectionist.library.holidays import active_grounding, normalize_search_terms, window_for
from projectionist.library.seasonal_curation import (
    DEFAULT_PICK_LIMIT,
    apply_seasonal_shelf_proposal,
    candidate_pool,
    propose_seasonal_shelf,
)
from projectionist.live_channels.craft import next_channel_number
from projectionist.live_channels.filler import pad_lineup_with_flex
from projectionist.live_channels.guide_cache import invalidate_live_guide_cache
from projectionist.live_channels.native_schedule import (
    ensure_schedule,
    load_schedule,
    resolve_data_dir,
    save_schedule,
)
from projectionist.live_channels.publish import pad_flex_max_ms
from projectionist.live_channels.status_cache import invalidate_live_status_cache

logger = logging.getLogger(__name__)

HOLIDAY_CHANNEL_SOURCE = "holiday"
HOLIDAY_CHANNEL_ID_PREFIX = "holiday-"
DEFAULT_MOVIE_DURATION_MS = 90 * 60 * 1000
DEFAULT_EPISODE_DURATION_MS = 30 * 60 * 1000
_MIN_DURATION_MS = 60_000
_QUARTER_HOUR_MS = 15 * 60 * 1000
_MAX_HOLIDAY_TITLES = 24
_MAX_EPISODES_PER_SHOW = 4


def holiday_channel_id(observance_id: str) -> str:
    """Stable channel id for a holiday observance."""
    raw = str(observance_id or "").strip().lower()
    slug = re.sub(r"[^a-z0-9._-]+", "-", raw).strip("-") or "seasonal"
    return f"{HOLIDAY_CHANNEL_ID_PREFIX}{slug}"


def is_holiday_channel(channel: Mapping[str, Any]) -> bool:
    """True only for channels owned by the holiday calendar sync."""
    if not isinstance(channel, Mapping):
        return False
    source = str(channel.get("source") or "").strip().lower()
    holiday_id = str(channel.get("holiday_id") or "").strip()
    return source == HOLIDAY_CHANNEL_SOURCE and bool(holiday_id)


def _live_channels_enabled(settings: Any) -> bool:
    features = getattr(settings, "features", None)
    return bool(getattr(features, "live_channels_enabled", False))


def _resolve_data_dir(
    db: Any = None,
    settings: Any = None,
    data_dir: Optional[Path] = None,
) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    explicit = getattr(settings, "data_dir", None) if settings is not None else None
    if explicit:
        return Path(str(explicit))
    env_dir = os.environ.get("DATA_DIR")
    if env_dir:
        return Path(env_dir)
    db_path = getattr(db, "path", None) if db is not None else None
    if db_path:
        return Path(db_path).parent
    return resolve_data_dir(settings)


def _window_containing(
    obs: Mapping[str, Any], selected_day: date, grounding: date
) -> Tuple[date, date, date]:
    """Return ``(grounding, window_start, window_end)`` covering ``selected_day``."""
    for year in (grounding.year, selected_day.year, selected_day.year - 1, selected_day.year + 1):
        try:
            g, start, end = window_for(obs, year)
        except (TypeError, ValueError):
            continue
        if start <= selected_day <= end and g == grounding:
            return g, start, end
    return window_for(obs, grounding.year)


def active_live_holidays(
    db: Database, *, today: Optional[date] = None
) -> List[Dict[str, Any]]:
    """Enabled observances inside their active window with Live block turned on."""
    selected_day = today or date.today()
    observances = db.list_holiday_observances(include_disabled=True)
    active: List[Dict[str, Any]] = []
    for obs in observances:
        if not bool(obs.get("enabled", True)):
            continue
        if not bool(obs.get("schedule_publish", True)):
            continue
        grounding = active_grounding(obs, selected_day)
        if grounding is None:
            continue
        _, window_start, window_end = _window_containing(obs, selected_day, grounding)
        active.append(
            {
                **dict(obs),
                "grounding_date": grounding.isoformat(),
                "window_start": window_start.isoformat(),
                "window_end": window_end.isoformat(),
                "_distance": abs((grounding - selected_day).days),
            }
        )
    active.sort(
        key=lambda row: (
            int(row.get("_distance", 0)),
            str(row.get("window_start") or ""),
            str(row.get("name") or "").lower(),
            str(row.get("id") or ""),
        )
    )
    return active


def _channel_title_count(channel: Mapping[str, Any]) -> int:
    seen: set[str] = set()
    for item in channel.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        if str(item.get("type") or "content").lower() != "content":
            continue
        key = str(item.get("plex_rating_key") or item.get("program_id") or "").strip()
        if key:
            seen.add(key)
    return len(seen)


def _channel_summary(channel: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(channel.get("id") or ""),
        "holiday_id": str(channel.get("holiday_id") or ""),
        "name": str(channel.get("name") or ""),
        "number": channel.get("number"),
        "title_count": _channel_title_count(channel),
        "curated_by": str(channel.get("holiday_curated_by") or "library"),
        "theme": str(channel.get("holiday_theme") or ""),
        "window_start": str(channel.get("holiday_window_start") or ""),
        "window_end": str(channel.get("holiday_window_end") or ""),
    }


def holiday_channel_map(
    settings: Any = None,
    *,
    db: Any = None,
    data_dir: Optional[Path] = None,
) -> Dict[str, Dict[str, Any]]:
    """Map ``holiday_id -> channel summary`` for active holiday channels on disk."""
    root = _resolve_data_dir(db=db, settings=settings, data_dir=data_dir)
    doc = load_schedule(settings, data_dir=root)
    channels = doc.get("channels") if isinstance(doc.get("channels"), Mapping) else {}
    out: Dict[str, Dict[str, Any]] = {}
    for ch in channels.values():
        if not is_holiday_channel(ch):
            continue
        hid = str(ch.get("holiday_id") or "").strip()
        if hid:
            out[hid] = _channel_summary(ch)
    return out


def _duration_ms(
    raw_duration_ms: Any,
    raw_runtime_minutes: Any,
    *,
    fallback_ms: int,
) -> int:
    try:
        exact = int(raw_duration_ms or 0)
    except (TypeError, ValueError):
        exact = 0
    if exact >= _MIN_DURATION_MS:
        return exact
    try:
        minutes = int(raw_runtime_minutes or 0)
    except (TypeError, ValueError):
        minutes = 0
    if minutes > 0:
        return minutes * 60 * 1000
    return int(fallback_ms)


def _row_get(row: Any, key: str, default: Any = None) -> Any:
    if isinstance(row, Mapping):
        return row.get(key, default)
    try:
        keys = row.keys()
    except Exception:  # noqa: BLE001
        return getattr(row, key, default)
    return row[key] if key in keys else default


def _programs_for_library_row(
    db: Database,
    row: Any,
    *,
    search_terms: Sequence[str],
) -> List[Dict[str, Any]]:
    media_type = str(_row_get(row, "media_type") or "movie").strip().lower()
    title = str(_row_get(row, "title") or "").strip() or "Untitled"
    summary = str(_row_get(row, "summary") or "")
    content_rating = str(_row_get(row, "content_rating") or "")
    year = _row_get(row, "year")

    if media_type == "show":
        item_id = int(_row_get(row, "id") or 0)
        episodes: List[Any] = []
        if item_id > 0:
            try:
                episodes = list(db.library_episodes_for_show(item_id))
            except Exception:  # noqa: BLE001
                episodes = []
        playable_eps = [
            ep for ep in episodes if str(_row_get(ep, "rating_key") or "").strip()
        ]
        if playable_eps:
            lowered_terms = [t.casefold() for t in search_terms if t]

            def _ep_rank(ep: Any) -> Tuple[int, int, int]:
                haystack = (
                    f"{_row_get(ep, 'title') or ''} {_row_get(ep, 'summary') or ''}"
                ).casefold()
                matched = 0 if (lowered_terms and any(t in haystack for t in lowered_terms)) else 1
                season = int(_row_get(ep, "season_number") or 0)
                number = int(_row_get(ep, "episode_number") or 0)
                return (matched, season, number)

            playable_eps.sort(key=_ep_rank)
            chosen = playable_eps[:_MAX_EPISODES_PER_SHOW]
            out: List[Dict[str, Any]] = []
            for ep in chosen:
                key = str(_row_get(ep, "rating_key") or "").strip()
                out.append(
                    {
                        "plex_rating_key": key,
                        "title": str(_row_get(ep, "title") or "").strip() or title,
                        "show_title": title,
                        "season": _row_get(ep, "season_number"),
                        "episode": _row_get(ep, "episode_number"),
                        "year": year,
                        "overview": str(_row_get(ep, "summary") or "") or summary,
                        "content_rating": content_rating,
                        "media_type": "episode",
                        "duration_ms": _duration_ms(
                            _row_get(ep, "duration_ms"),
                            _row_get(ep, "runtime_minutes"),
                            fallback_ms=DEFAULT_EPISODE_DURATION_MS,
                        ),
                    }
                )
            return out

        key = str(_row_get(row, "rating_key") or "").strip()
        if not key:
            return []
        return [
            {
                "plex_rating_key": key,
                "title": title,
                "show_title": title,
                "season": None,
                "episode": None,
                "year": year,
                "overview": summary,
                "content_rating": content_rating,
                "media_type": "episode",
                "duration_ms": _duration_ms(
                    _row_get(row, "duration_ms"),
                    _row_get(row, "runtime_minutes"),
                    fallback_ms=DEFAULT_EPISODE_DURATION_MS,
                ),
            }
        ]

    key = str(_row_get(row, "rating_key") or "").strip()
    if not key:
        return []
    return [
        {
            "plex_rating_key": key,
            "title": title,
            "show_title": "",
            "season": None,
            "episode": None,
            "year": year,
            "overview": summary,
            "content_rating": content_rating,
            "media_type": "movie",
            "duration_ms": _duration_ms(
                _row_get(row, "duration_ms"),
                _row_get(row, "runtime_minutes"),
                fallback_ms=DEFAULT_MOVIE_DURATION_MS,
            ),
        }
    ]


def _build_programs_for_holiday(
    db: Database,
    obs: Mapping[str, Any],
    *,
    today: date,
    limit: int = _MAX_HOLIDAY_TITLES,
) -> Tuple[List[Dict[str, Any]], str, str]:
    """Return ``(programs, curated_by, theme)`` for an active holiday."""
    obs_id = str(obs.get("id") or "").strip()
    search_terms = normalize_search_terms(obs.get("search_terms"))
    try:
        curation = db.holiday_rail_curation_maps(obs_id)
    except Exception:  # noqa: BLE001
        curation = {"pins": [], "includes": [], "excludes": []}
    try:
        theme = str(db.holiday_rail_theme(obs_id) or "").strip()
    except Exception:  # noqa: BLE001
        theme = ""
    try:
        replaces = bool(db.holiday_rail_replaces_matches(obs_id))
    except Exception:  # noqa: BLE001
        replaces = False
    try:
        rail_titles = db.list_holiday_rail_titles(obs_id)
    except Exception:  # noqa: BLE001
        rail_titles = []

    has_notes = any(str(t.get("curator_note") or "").strip() for t in rail_titles)
    if curation.get("pins"):
        curated_by = "agent" if (replaces or theme or has_notes) else "owner"
    elif curation.get("includes"):
        curated_by = "owner"
    else:
        curated_by = "library"

    item_ids: List[int] = []
    try:
        preview = preview_holiday_rail(db, obs_id, limit=limit)
    except KeyError:
        preview = {"items": []}
    for item in preview.get("items") or []:
        try:
            iid = int(item.get("id") or 0)
        except (TypeError, ValueError):
            continue
        if iid > 0 and iid not in item_ids:
            item_ids.append(iid)

    if not item_ids:
        try:
            pool = candidate_pool(db, obs_id, limit=min(limit, 16), today=today)
            for cand in pool.get("candidates") or []:
                try:
                    iid = int(cand.get("library_item_id") or 0)
                except (TypeError, ValueError):
                    continue
                if iid > 0 and iid not in item_ids:
                    item_ids.append(iid)
        except Exception:  # noqa: BLE001
            logger.debug("Holiday candidate pool fallback skipped for %s", obs_id, exc_info=True)

    if not item_ids:
        return [], curated_by, theme

    by_id = db.get_library_items_by_ids(item_ids)
    programs: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    for iid in item_ids:
        row = by_id.get(iid)
        if row is None:
            continue
        for prog in _programs_for_library_row(db, row, search_terms=search_terms):
            key = str(prog.get("plex_rating_key") or "").strip()
            if not key or key in seen_keys:
                continue
            seen_keys.add(key)
            programs.append(prog)
    return programs, curated_by, theme


def _build_lineup_items(
    programs: Sequence[Mapping[str, Any]],
    *,
    start_time_ms: int,
    max_flex_ms: int,
) -> List[Dict[str, Any]]:
    by_key = {str(row["plex_rating_key"]): row for row in programs}
    raw_lineup = [
        {
            "type": "content",
            "id": str(row["plex_rating_key"]),
            "duration": int(row["duration_ms"]),
        }
        for row in programs
    ]
    padded = pad_lineup_with_flex(
        raw_lineup,
        max_flex_ms=max_flex_ms,
        start_time_ms=start_time_ms,
    )
    stored: List[Dict[str, Any]] = []
    for row in padded:
        if str(row.get("type") or "") == "flex":
            stored.append({"type": "flex", "duration_ms": int(row["duration"])})
            continue
        program = by_key.get(str(row.get("id") or ""))
        if program is None:
            continue
        stored.append(
            {
                "type": "content",
                "duration_ms": int(row.get("duration") or program["duration_ms"]),
                "program_id": str(program["plex_rating_key"]),
                "title": program["title"],
                "show_title": program["show_title"],
                "season": program["season"],
                "episode": program["episode"],
                "year": program["year"],
                "overview": program["overview"],
                "content_rating": program["content_rating"],
                "media_type": program["media_type"],
                "plex_rating_key": program["plex_rating_key"],
            }
        )
    return stored


def _quarter_hour_floor_ms(now_ts: Optional[float] = None) -> int:
    ms = int((time.time() if now_ts is None else float(now_ts)) * 1000)
    return (ms // _QUARTER_HOUR_MS) * _QUARTER_HOUR_MS


def _existing_channel_numbers(channels: Mapping[str, Any]) -> List[int]:
    numbers: List[int] = []
    for ch in channels.values():
        if not isinstance(ch, Mapping):
            continue
        try:
            num = int(ch.get("number") or 0)
        except (TypeError, ValueError):
            num = 0
        if num > 0:
            numbers.append(num)
    return numbers


def _apply_sync(
    db: Database,
    settings: Any,
    *,
    today: Optional[date] = None,
    data_dir: Optional[Path] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    if not _live_channels_enabled(settings):
        return {
            "ok": True,
            "skipped": True,
            "reason": "live_channels_disabled",
            "changed": False,
            "created": [],
            "updated": [],
            "retired": [],
            "active": [],
        }

    selected_day = today or date.today()
    root = _resolve_data_dir(db=db, settings=settings, data_dir=data_dir)
    doc = ensure_schedule(settings, data_dir=root)
    channels: Dict[str, Any] = dict(doc.get("channels") or {})

    existing_by_holiday: Dict[str, str] = {}
    for cid, ch in channels.items():
        if is_holiday_channel(ch):
            hid = str(ch.get("holiday_id") or "").strip()
            if hid and hid not in existing_by_holiday:
                existing_by_holiday[hid] = str(cid)

    tunarr = getattr(settings, "tunarr", None)
    channel_base = int(getattr(tunarr, "channel_number_base", 100) or 100)
    max_flex_ms = pad_flex_max_ms(settings)

    active = active_live_holidays(db, today=selected_day)
    desired_holiday_ids: set[str] = set()
    created: List[Dict[str, Any]] = []
    updated: List[Dict[str, Any]] = []
    retired: List[Dict[str, Any]] = []
    active_summaries: List[Dict[str, Any]] = []
    changed = False

    for obs in active:
        obs_id = str(obs.get("id") or "").strip()
        if not obs_id:
            continue
        programs, curated_by, theme = _build_programs_for_holiday(
            db, obs, today=selected_day
        )
        if not programs:
            continue

        desired_holiday_ids.add(obs_id)
        name = str(obs.get("name") or "Holiday").strip() or "Holiday"
        existing_cid = existing_by_holiday.get(obs_id)
        if existing_cid and isinstance(channels.get(existing_cid), Mapping):
            cid = existing_cid
            prev = dict(channels[cid])
            try:
                number = int(prev.get("number") or 0)
            except (TypeError, ValueError):
                number = 0
            if number <= 0:
                number = next_channel_number(
                    _existing_channel_numbers(channels), base=channel_base
                )
            try:
                start_ms = int(prev.get("start_time_ms") or 0)
            except (TypeError, ValueError):
                start_ms = 0
            if start_ms <= 0:
                start_ms = _quarter_hour_floor_ms(now)
            icon_url = str(prev.get("icon_url") or "")
            is_new = False
        else:
            candidate_cid = holiday_channel_id(obs_id)
            if candidate_cid in channels and not is_holiday_channel(channels[candidate_cid]):
                candidate_cid = f"{candidate_cid}-live"
            cid = candidate_cid
            number = next_channel_number(
                _existing_channel_numbers(channels), base=channel_base
            )
            start_ms = _quarter_hour_floor_ms(now)
            icon_url = ""
            prev = {}
            is_new = True

        items = _build_lineup_items(
            programs, start_time_ms=start_ms, max_flex_ms=max_flex_ms
        )
        next_channel: Dict[str, Any] = {
            "id": cid,
            "name": name,
            "number": number,
            "guide_flex_title": f"{name} · Up next",
            "icon_url": icon_url,
            "start_time_ms": start_ms,
            "source": HOLIDAY_CHANNEL_SOURCE,
            "holiday_id": obs_id,
            "holiday_label": name,
            "holiday_theme": theme,
            "holiday_curated_by": curated_by,
            "holiday_window_start": str(obs.get("window_start") or ""),
            "holiday_window_end": str(obs.get("window_end") or ""),
            "items": items,
        }
        summary = _channel_summary(next_channel)
        active_summaries.append(summary)

        if is_new:
            channels[cid] = next_channel
            changed = True
            created.append(summary)
        elif prev != next_channel:
            channels[cid] = next_channel
            changed = True
            updated.append(summary)

    # Retire holiday channels whose observance is no longer active / enabled / Live-on
    # (or no longer has any playable titles). User-created channels are never touched.
    for cid in list(channels.keys()):
        ch = channels.get(cid)
        if not is_holiday_channel(ch):
            continue
        hid = str(ch.get("holiday_id") or "").strip()
        if hid not in desired_holiday_ids:
            removed = channels.pop(cid)
            changed = True
            retired.append(_channel_summary(removed))

    if changed:
        doc["channels"] = channels
        save_schedule(doc, settings, data_dir=root)
        invalidate_live_guide_cache()
        invalidate_live_status_cache()

    return {
        "ok": True,
        "skipped": False,
        "changed": changed,
        "created": created,
        "updated": updated,
        "retired": retired,
        "active": active_summaries,
    }


def sync_holiday_live_channels(
    db: Database,
    settings: Any,
    *,
    today: Optional[date] = None,
    data_dir: Optional[Path] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Synchronously create, update, and retire holiday Live channels.

    Fast and deterministic (no LLM network call on request paths): uses any
    existing agent/owner curation on the holiday's shelf and falls back cleanly
    to matched library titles.
    """
    return _apply_sync(db, settings, today=today, data_dir=data_dir, now=now)


async def _curate_holiday_if_needed(
    db: Database,
    settings: Any,
    obs_id: str,
) -> bool:
    """Invoke the seasonal curator once for an uncurated active holiday."""
    try:
        curation = db.holiday_rail_curation_maps(obs_id)
    except Exception:  # noqa: BLE001
        curation = {}
    if curation.get("pins"):
        return False
    if validate_llm_settings(settings):
        return False
    try:
        proposal = await propose_seasonal_shelf(
            db, settings, obs_id, limit=DEFAULT_PICK_LIMIT
        )
        picks = list(proposal.get("picks") or [])
        if not picks:
            return False
        apply_seasonal_shelf_proposal(
            db,
            obs_id,
            picks,
            theme=proposal.get("theme"),
        )
        logger.info(
            "Agent curated holiday shelf & Live channel for %s (%s picks)",
            obs_id,
            len(picks),
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "Seasonal curator fallback for %s (using library matches): %s",
            obs_id,
            exc,
        )
        return False


async def sync_holiday_live_channels_async(
    db: Database,
    settings: Any,
    *,
    today: Optional[date] = None,
    data_dir: Optional[Path] = None,
    now: Optional[float] = None,
    allow_llm_curate: bool = True,
    should_stop: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Async holiday Live channel sync (used by the seasonal scheduler task).

    When ``allow_llm_curate`` is true and an LLM is configured, any active
    holiday with Live enabled that does not yet have curated shelf picks is
    curated by the seasonal agent first, so both the Explore rail and the Live
    channel receive the curated lineup together. Falls back cleanly to matched
    library titles whenever no LLM is configured or curation cannot complete.
    """
    if not _live_channels_enabled(settings):
        return {
            "ok": True,
            "skipped": True,
            "reason": "live_channels_disabled",
            "changed": False,
            "created": [],
            "updated": [],
            "retired": [],
            "active": [],
            "curated_holidays": [],
        }

    selected_day = today or date.today()
    curated_holidays: List[str] = []
    if allow_llm_curate:
        for obs in active_live_holidays(db, today=selected_day):
            if should_stop is not None and should_stop():
                break
            obs_id = str(obs.get("id") or "").strip()
            if not obs_id:
                continue
            if await _curate_holiday_if_needed(db, settings, obs_id):
                curated_holidays.append(obs_id)

    result = _apply_sync(db, settings, today=selected_day, data_dir=data_dir, now=now)
    result["curated_holidays"] = curated_holidays
    return result
