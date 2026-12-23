"""Explore hub feed helpers — recently added, recent releases, on-this-day, revisit,
continue-watching, unfinished leftover runtime, post-watch afterglow, and
tonight's three-seat table.

Honest empties: recent-releases returns ``[]`` when no ``release_date`` /
``first_air_date`` rows exist. On-this-day prefers calendar month-day matches
from those dates; when none exist it falls back to the legacy milestone-year
anniversaries behavior used by ``GET /api/library/anniversaries``.
Revisit These samples partially watched TV idle for 60+ days.
Unfinished is leftover runtime last touched inside that idle window — not the
two-month forgotten shelf.
Afterglow attaches the existing persona review dialogue to recent finishes.
Tonight's table is under two hours: two unwatched seats and one comfort —
never afterglow, unfinished, or revisit titles.
Continue Watching prefers live Plex on-deck reads, then local in-progress rows.
"""

from __future__ import annotations

import json
import random
import time
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.connectors.plex import PlexClient, PlexOnDeckItem
from projectionist.library.db import Database
from projectionist.library.holidays import (
    SEASONAL_FALLBACKS as _SEASONAL_FALLBACK_ROWS,
    compose_rail_items,
    resolve_seasonal_context,
)
from projectionist.library.query import row_to_query_item

DEFAULT_FEED_LIMIT = 12
# Plex Continue Watching reads /library/onDeck up to this container size
# (see PlexClient.on_deck). Explore carousels use the same window instead of
# the old 12-title request / 24-title hub cap.
EXPLORE_RAIL_LIMIT = 50
MAX_FEED_LIMIT = EXPLORE_RAIL_LIMIT
MAX_PAGE_LIMIT = 100
REVISIT_DEFAULT_LIMIT = 20
REVISIT_IDLE_DAYS = 60
AFTERGLOW_DEFAULT_DAYS = 14
AFTERGLOW_NEAR_COMPLETE_PCT = 85.0
TONIGHT_TABLE_LIMIT = 3
TONIGHT_TABLE_UNWATCHED_SEATS = 2
TONIGHT_TABLE_COMFORT_SEATS = 1
TONIGHT_MAX_RUNTIME_MINUTES = 120
COMFORT_GENRE_NEEDLES = (
    "comedy",
    "family",
    "romance",
    "animation",
    "music",
    "holiday",
    "feel-good",
    "feel good",
    "musical",
)
MILESTONE_AGES = (5, 10, 15, 20, 25, 30, 40, 50, 75)
DIRECTOR_MIN_TITLES = 3
GENRE_MIN_TITLES = 4

# Legacy label/months/terms shape for callers that still unpack SEASONAL_FALLBACKS.
SEASONAL_FALLBACKS = tuple(
    (label, months, terms) for _scope_id, label, months, terms in _SEASONAL_FALLBACK_ROWS
)


def _cap_limit(
    limit: Optional[int],
    *,
    default: int = DEFAULT_FEED_LIMIT,
    max_limit: int = MAX_FEED_LIMIT,
) -> int:
    return min(max(1, int(limit if limit is not None else default)), max_limit)


def _cap_offset(offset: Optional[int]) -> int:
    return max(0, int(offset if offset is not None else 0))


def _normalize_media_type(media_type: Optional[str]) -> Optional[str]:
    normalized = str(media_type or "").strip().lower()
    if normalized in {"movie", "movies"}:
        return "movie"
    if normalized in {"show", "shows", "tv"}:
        return "show"
    return None


def _cap_days(days: Optional[int], *, default: int = 30) -> int:
    return min(max(1, int(days if days is not None else default)), 3650)


def _recent_releases_where_sql(
    earliest_iso: str,
    today_iso: str,
    *,
    media_type: Optional[str] = None,
) -> tuple[str, tuple[Any, ...]]:
    """Shared WHERE clause for recent-releases count + page queries."""
    media_filter = _normalize_media_type(media_type)
    params: List[Any] = []
    if media_filter == "movie":
        return (
            """
            (release_date IS NOT NULL AND release_date != ''
             AND release_date >= ? AND release_date <= ?)
            """,
            (earliest_iso, today_iso),
        )
    if media_filter == "show":
        return (
            """
            (first_air_date IS NOT NULL AND first_air_date != ''
             AND first_air_date >= ? AND first_air_date <= ?)
            """,
            (earliest_iso, today_iso),
        )
    params = (
        earliest_iso,
        today_iso,
        earliest_iso,
        today_iso,
        earliest_iso,
        today_iso,
        earliest_iso,
        today_iso,
    )
    return (
        """
        (
            (media_type = 'movie'
             AND release_date IS NOT NULL AND release_date != ''
             AND release_date >= ? AND release_date <= ?)
            OR
            (media_type = 'show'
             AND first_air_date IS NOT NULL AND first_air_date != ''
             AND first_air_date >= ? AND first_air_date <= ?)
            OR
            (media_type NOT IN ('movie', 'show')
             AND (
               (release_date IS NOT NULL AND release_date != ''
                AND release_date >= ? AND release_date <= ?)
               OR
               (first_air_date IS NOT NULL AND first_air_date != ''
                AND first_air_date >= ? AND first_air_date <= ?)
             ))
        )
        """,
        params,
    )


def _parse_iso_date(raw: Any) -> Optional[date]:
    text = str(raw or "").strip()
    if len(text) < 10:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _release_iso(row: Mapping[str, Any]) -> str:
    keys = row.keys()
    media = str(row["media_type"] or "")
    if media == "show" and "first_air_date" in keys and row["first_air_date"]:
        return str(row["first_air_date"])[:10]
    if "release_date" in keys and row["release_date"]:
        return str(row["release_date"])[:10]
    if "first_air_date" in keys and row["first_air_date"]:
        return str(row["first_air_date"])[:10]
    return ""


def _is_anniversary_rail_mode(mode: str, label: str) -> bool:
    """True when a seasonal snapshot/rail is an anniversary shelf (not holiday keywords)."""
    mode_l = str(mode or "").strip().lower()
    if mode_l in {"weekend_anniversary", "holiday_anniversary"}:
        return True
    label_l = str(label or "").casefold()
    return "anniversar" in label_l or "on this day" in label_l


def _revalidate_anniversary_snapshot_items(
    db: Database,
    items: Sequence[Mapping[str, Any]],
    selected_day: date,
    *,
    limit: int,
) -> List[Dict[str, Any]]:
    """Drop poisoned anniversary snapshot rows that lack a real month+day match.

    Watched-anniversary rows (``anniversary_text`` starts with \"Watched\") are kept.
    Release rows must join a library item whose release/air date matches
    ``selected_day``'s month+day. Year-only or wrong-day junk is discarded so a
    stale snapshot cannot serve an alphabetical library dump.
    """
    capped = _cap_limit(limit)
    ids: List[int] = []
    for item in items:
        try:
            ids.append(int(item["id"]))
        except (KeyError, TypeError, ValueError):
            continue
    by_id = db.get_library_items_by_ids(ids)
    kept: List[Dict[str, Any]] = []
    for item in items:
        try:
            item_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        text = str(item.get("anniversary_text") or "")
        if text.casefold().startswith("watched"):
            kept.append(dict(item))
        else:
            lib = by_id.get(item_id)
            if lib is None:
                continue
            release = _parse_iso_date(_release_iso(lib))
            if release is None:
                continue
            if release.month == selected_day.month and release.day == selected_day.day:
                kept.append(dict(item))
        if len(kept) >= capped:
            break
    return kept


def _feed_item(row: Mapping[str, Any], **extra: Any) -> Dict[str, Any]:
    item = row_to_query_item(row)
    release = _release_iso(row)
    if release:
        item["release_date"] = release
    if "collection_name" in row.keys() and row["collection_name"]:
        item["collection_name"] = str(row["collection_name"])
    if "tmdb_collection_id" in row.keys() and row["tmdb_collection_id"] is not None:
        item["tmdb_collection_id"] = int(row["tmdb_collection_id"])
    # Feed rows are always library_items — TitleCard needs this to hide Add/Radarr.
    item["in_library"] = True
    item.update(extra)
    return item


def _json_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(value).strip() for value in raw if str(value).strip()]
    try:
        decoded = json.loads(str(raw or "[]"))
    except (TypeError, ValueError):
        return []
    return [str(value).strip() for value in decoded if str(value).strip()] if isinstance(decoded, list) else []


def _daily_choice(values: Sequence[str], today: date) -> Optional[str]:
    """Stable daily rotation without database state or request-time randomness."""
    ordered = sorted(set(values), key=str.casefold)
    return ordered[today.toordinal() % len(ordered)] if ordered else None


def _sort_rail_items(rows: Sequence[Mapping[str, Any]], limit: int) -> List[Dict[str, Any]]:
    ordered = sorted(
        rows,
        key=lambda row: (
            -(int(row["year"]) if row["year"] is not None else 0),
            str(row["title"] or "").casefold(),
        ),
    )
    return [_feed_item(row) for row in ordered[:limit]]


def feed_director_spotlight(
    db: Database, *, limit: int = DEFAULT_FEED_LIMIT, today: Optional[date] = None
) -> Dict[str, Any]:
    """Daily rotating filmography rail, only when a director has real depth."""
    selected_day = today or date.today()
    rows = db.all_library_items()
    by_director: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        for director in _json_list(row["directors"]):
            by_director.setdefault(director, []).append(row)
    candidates = [
        name for name, titles in by_director.items() if len(titles) >= DIRECTOR_MIN_TITLES
    ]
    director = _daily_choice(candidates, selected_day)
    if not director:
        return {
            "feed": "director-spotlight", "date": selected_day.isoformat(), "items": [],
            "total": 0, "note": f"Add director credits to show this rail (needs {DIRECTOR_MIN_TITLES} titles per director).",
        }
    items = _sort_rail_items(by_director[director], _cap_limit(limit))
    return {
        "feed": "director-spotlight", "date": selected_day.isoformat(), "director": director,
        "items": items, "total": len(by_director[director]), "note": None,
    }


def feed_genre_spotlight(
    db: Database, *, limit: int = DEFAULT_FEED_LIMIT, today: Optional[date] = None
) -> Dict[str, Any]:
    """Daily rotating genre rail with enough owned titles to feel intentional."""
    selected_day = today or date.today()
    rows = db.all_library_items()
    by_genre: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        for genre in _json_list(row["genres"]):
            by_genre.setdefault(genre, []).append(row)
    candidates = [name for name, titles in by_genre.items() if len(titles) >= GENRE_MIN_TITLES]
    genre = _daily_choice(candidates, selected_day)
    if not genre:
        return {
            "feed": "genre-spotlight", "date": selected_day.isoformat(), "items": [],
            "total": 0, "note": f"Add genre metadata to show this rail (needs {GENRE_MIN_TITLES} titles per genre).",
        }
    items = _sort_rail_items(by_genre[genre], _cap_limit(limit))
    return {
        "feed": "genre-spotlight", "date": selected_day.isoformat(), "genre": genre,
        "items": items, "total": len(by_genre[genre]), "note": None,
    }


def _holiday_observances(db: Database) -> List[Dict[str, Any]]:
    """Load enabled+disabled observances from SQLite (seeds on first read)."""
    try:
        return db.list_holiday_observances(include_disabled=True)
    except Exception:  # noqa: BLE001
        # Pre-migration or bare test doubles — resolve from built-in seeds.
        from projectionist.library.holidays import DEFAULT_OBSERVANCES

        return [
            {
                **seed,
                "enabled": True,
                "is_builtin": True,
                "search_terms": list(seed["search_terms"]),
            }
            for seed in DEFAULT_OBSERVANCES
        ]


def _seasonal_context(
    db: Database, today: date, *, require_schedule_publish: bool = False
) -> Dict[str, Any]:
    ctx = resolve_seasonal_context(
        _holiday_observances(db),
        today,
        require_schedule_publish=require_schedule_publish,
    )
    return {
        "scope_id": ctx.scope_id,
        "label": ctx.label,
        "terms": ctx.terms,
        "mode": ctx.mode,
        "grounding_date": ctx.grounding_date.isoformat() if ctx.grounding_date else None,
        "pre_shoulder_days": ctx.pre_shoulder_days,
        "post_shoulder_days": ctx.post_shoulder_days,
        "schedule_publish": ctx.schedule_publish,
    }


def _match_seasonal_rows(
    rows: Sequence[Mapping[str, Any]], terms: Sequence[str]
) -> List[Mapping[str, Any]]:
    matches: List[Mapping[str, Any]] = []
    for row in rows:
        haystack = " ".join(
            [
                str(row["title"] or ""),
                str(row["summary"] or ""),
                " ".join(_json_list(row["genres"])),
                " ".join(_json_list(row["keywords"])),
            ]
        ).casefold()
        if any(term.casefold() in haystack for term in terms):
            matches.append(row)
    return matches


def _shelf_role_mix(db: Database, scope_id: str) -> Dict[str, int]:
    try:
        mix = db.holiday_rail_role_mix(scope_id)
    except Exception:  # noqa: BLE001
        return {}
    return dict(mix or {})


def _shelf_theme(db: Database, scope_id: str) -> str:
    try:
        return str(db.holiday_rail_theme(scope_id) or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _rail_pick_details(db: Database, scope_id: str) -> Dict[int, Dict[str, str]]:
    try:
        titles = db.list_holiday_rail_titles(scope_id)
    except Exception:  # noqa: BLE001
        return {}
    details: Dict[int, Dict[str, str]] = {}
    for title in titles:
        try:
            item_id = int(title["library_item_id"])
        except (TypeError, ValueError, KeyError):
            continue
        details[item_id] = {
            "note": str(title.get("curator_note") or "").strip(),
            "shelf_role": str(title.get("shelf_role") or "").strip(),
            "matched_because": str(title.get("matched_because") or "").strip(),
        }
    return details


def _attach_shelf_details(
    items: List[Dict[str, Any]], details: Mapping[int, Mapping[str, str]]
) -> List[Dict[str, Any]]:
    if not details:
        return items
    for item in items:
        try:
            item_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        detail = details.get(item_id)
        if not detail:
            continue
        note = str(detail.get("note") or "").strip()
        if note:
            item["curator_note"] = note
            if not str(item.get("why") or "").strip():
                item["why"] = note
        role = str(detail.get("shelf_role") or "").strip()
        if role:
            item["shelf_role"] = role
        because = str(detail.get("matched_because") or "").strip()
        if because:
            item["matched_because"] = because
    return items


def _rail_curator_notes(db: Database, scope_id: str) -> Dict[int, str]:
    """Map library_item_id → staff-pick note for a seasonal shelf scope."""
    try:
        titles = db.list_holiday_rail_titles(scope_id)
    except Exception:  # noqa: BLE001
        return {}
    notes: Dict[int, str] = {}
    for title in titles:
        note = str(title.get("curator_note") or "").strip()
        if not note:
            continue
        try:
            notes[int(title["library_item_id"])] = note
        except (TypeError, ValueError, KeyError):
            continue
    return notes


def _attach_curator_notes(
    items: List[Dict[str, Any]], notes: Mapping[int, str]
) -> List[Dict[str, Any]]:
    if not notes:
        return items
    for item in items:
        try:
            item_id = int(item.get("id"))
        except (TypeError, ValueError):
            continue
        note = notes.get(item_id)
        if not note:
            continue
        item["curator_note"] = note
        # Explore FeedRail surfaces item.why under each poster.
        if not str(item.get("why") or "").strip():
            item["why"] = note
    return items


def _apply_rail_curation(
    db: Database,
    *,
    scope_id: str,
    matches: Sequence[Mapping[str, Any]],
    limit: int,
) -> List[Dict[str, Any]]:
    """pins → includes ∪ matches − excludes; year-sort the unpinned tail."""
    details = _rail_pick_details(db, scope_id)
    notes = {item_id: str(detail.get("note") or "") for item_id, detail in details.items() if detail.get("note")}
    try:
        curation = db.holiday_rail_curation_maps(scope_id)
    except Exception:  # noqa: BLE001
        curation = {"pins": [], "includes": [], "excludes": []}
    pin_ids = list(curation.get("pins") or [])
    include_ids = list(curation.get("includes") or [])
    exclude_ids = list(curation.get("excludes") or [])
    if _shelf_replaces_matches(db, scope_id) and pin_ids:
        return _attach_shelf_details(
            _attach_curator_notes(
                _curated_replacement_items(
                    db,
                    pin_ids=pin_ids,
                    include_ids=include_ids,
                    exclude_ids=exclude_ids,
                    limit=limit,
                ),
                notes,
            ),
            details,
        )
    if not pin_ids and not include_ids and not exclude_ids:
        return _attach_shelf_details(_attach_curator_notes(_sort_rail_items(matches, limit), notes), details)

    needed_ids = list(dict.fromkeys([*pin_ids, *include_ids]))
    by_id = db.get_library_items_by_ids(needed_ids)
    pin_rows = [by_id[item_id] for item_id in pin_ids if item_id in by_id]
    include_rows = [by_id[item_id] for item_id in include_ids if item_id in by_id]

    def _feed(row: Mapping[str, Any], **extra: Any) -> Dict[str, Any]:
        return _feed_item(row, **extra)

    items = compose_rail_items(
        pins=pin_rows,
        includes=include_rows,
        matches=matches,
        excludes=exclude_ids,
        limit=limit,
        feed_item_fn=_feed,
        sort_unpinned_fn=_sort_rail_items,
    )
    return _attach_shelf_details(_attach_curator_notes(items, notes), details)


def _curated_replacement_items(
    db: Database,
    *,
    pin_ids: Sequence[int],
    include_ids: Sequence[int],
    exclude_ids: Sequence[int],
    limit: int,
) -> List[Dict[str, Any]]:
    """Pins (then owner includes) only — the keyword year-sort dump stays off."""
    exclude = {int(item_id) for item_id in exclude_ids}
    needed = list(dict.fromkeys([*pin_ids, *include_ids]))
    by_id = db.get_library_items_by_ids(needed)
    items: List[Dict[str, Any]] = []
    seen: set[int] = set()
    for item_id in pin_ids:
        if len(items) >= limit:
            break
        if item_id in exclude or item_id in seen or item_id not in by_id:
            continue
        seen.add(item_id)
        items.append(_feed_item(by_id[item_id], rail_role="pin"))
    for item_id in include_ids:
        if len(items) >= limit:
            break
        if item_id in exclude or item_id in seen or item_id not in by_id:
            continue
        seen.add(item_id)
        items.append(_feed_item(by_id[item_id], rail_role="include"))
    return items


def _has_curated_seasonal_pins(db: Database, scope_id: str) -> bool:
    """True when the owner/agent has pinned deliberate picks for this season."""
    try:
        curation = db.holiday_rail_curation_maps(scope_id)
    except Exception:  # noqa: BLE001
        return False
    return bool(curation.get("pins"))


def _shelf_replaces_matches(db: Database, scope_id: str) -> bool:
    """True when a professor curate replaced the keyword/anniversary dump."""
    try:
        return bool(db.holiday_rail_replaces_matches(scope_id))
    except Exception:  # noqa: BLE001
        return False


def _seasonal_spotlight_payload(
    *,
    selected_day: date,
    label: str,
    mode: str,
    scope_id: str,
    context: Mapping[str, Any],
    items: List[Dict[str, Any]],
    total: int,
    note: Optional[str] = None,
    from_schedule: bool = False,
    theme: str = "",
) -> Dict[str, Any]:
    return {
        "feed": "seasonal-spotlight",
        "date": selected_day.isoformat(),
        "label": label,
        "theme": theme,
        "mode": mode,
        "scope_id": scope_id,
        "grounding_date": context.get("grounding_date"),
        "pre_shoulder_days": context.get("pre_shoulder_days"),
        "post_shoulder_days": context.get("post_shoulder_days"),
        "items": items,
        "total": total,
        "note": note,
        "from_schedule": from_schedule,
    }


def feed_seasonal_spotlight(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    today: Optional[date] = None,
    prefer_snapshot: bool = True,
) -> Dict[str, Any]:
    """Holiday-near matching with a modest, explicit season fallback.

    Observances + asymmetric shoulders come from the Admin holiday store.
    Agent/owner rail curation: pins (front) → includes ∪ keyword matches − excludes.
    Curated pins win over anniversary dumps so staff-pick notes stay visible on Explore.
    Without pins, weekends (and holiday windows) may use the anniversary scanner.
    """
    selected_day = today or date.today()
    capped = _cap_limit(limit)
    context = _seasonal_context(db, selected_day)
    label = str(context["label"])
    terms = tuple(context["terms"] or ())
    mode = str(context["mode"])
    scope_id = str(context["scope_id"])
    theme = _shelf_theme(db, scope_id)
    is_weekend = selected_day.weekday() >= 5
    curated_pins = _has_curated_seasonal_pins(db, scope_id)

    # B2: prefer today's scheduled snapshot when present (stable through the day).
    # Skip anniversary snapshots when this scope already has agent/owner pins —
    # those pins carry curator notes members should see on Explore.
    if prefer_snapshot:
        try:
            snapshot = db.get_seasonal_rail_snapshot(selected_day.isoformat())
        except Exception:  # noqa: BLE001
            snapshot = None
        if snapshot and isinstance(snapshot.get("items"), list) and snapshot["items"]:
            snap_label = str(snapshot.get("label") or label)
            snap_mode = str(snapshot.get("mode") or mode)
            snap_scope = str(snapshot.get("scope_id") or scope_id)
            raw_items = list(snapshot["items"])
            # Anniversary snapshots can be poisoned by a stale year-only scanner;
            # re-validate against library release dates before serving.
            if _is_anniversary_rail_mode(snap_mode, snap_label):
                if curated_pins:
                    pass  # fall through to curated live rail
                else:
                    items = _revalidate_anniversary_snapshot_items(
                        db, raw_items, selected_day, limit=capped
                    )
                    if not items:
                        # Fall through to live computation — do not return alpha dump.
                        pass
                    else:
                        return _seasonal_spotlight_payload(
                            selected_day=selected_day,
                            label=snap_label,
                            mode=snap_mode,
                            scope_id=snap_scope,
                            context=context,
                            items=_attach_curator_notes(
                                items, _rail_curator_notes(db, snap_scope)
                            ),
                            total=len(items),
                            from_schedule=True,
                        )
            elif _shelf_replaces_matches(db, snap_scope) or _shelf_replaces_matches(
                db, scope_id
            ):
                # Professor curate replaced this shelf. A morning keyword or
                # year-sort snapshot must not keep the old cards on Explore.
                pass
            else:
                items = _attach_curator_notes(
                    raw_items[:capped], _rail_curator_notes(db, snap_scope)
                )
                return _seasonal_spotlight_payload(
                    selected_day=selected_day,
                    label=snap_label,
                    mode=snap_mode,
                    scope_id=snap_scope,
                    context=context,
                    items=items,
                    total=len(items),
                    from_schedule=True,
                )

    # Agent/owner curated shelves beat anniversary dumps for every grounded season.
    if curated_pins:
        matches = _match_seasonal_rows(db.all_library_items(), terms)
        items = _apply_rail_curation(db, scope_id=scope_id, matches=matches, limit=capped)
        if _shelf_replaces_matches(db, scope_id):
            items = [item for item in items if str(item.get("curator_note") or "").strip()]
        return _seasonal_spotlight_payload(
            selected_day=selected_day,
            label=label,
            mode=mode,
            scope_id=scope_id,
            context=context,
            items=items,
            total=len(items),
            note=None if items else f"No {label.lower()} matches in your library yet.",
            theme=theme,
        )

    anniversary_items: List[Mapping[str, Any]] = []
    if is_weekend or mode == "holiday":
        try:
            with db.connect() as conn:
                has = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_anniversaries'"
                ).fetchone()
                if has:
                    rows = conn.execute(
                        """
                        SELECT li.*, a.anniversary_type, a.anniversary_text
                        FROM daily_anniversaries a
                        JOIN library_items li ON li.id = a.item_id
                        WHERE a.scanned_date = ?
                        ORDER BY a.id ASC
                        LIMIT ?
                        """,
                        (selected_day.isoformat(), max(capped * 4, 48)),
                    ).fetchall()
                    # Re-validate release anniversaries against real month+day so a
                    # stale scanner table (year-only false positives) cannot fill the rail.
                    kept: List[Mapping[str, Any]] = []
                    for row in rows:
                        ann_type = str(row["anniversary_type"] or "")
                        if ann_type == "watched_anniversary":
                            kept.append(row)
                            continue
                        if ann_type != "release_anniversary":
                            continue
                        release = _parse_iso_date(_release_iso(row))
                        if release is None:
                            continue
                        if release.month == selected_day.month and release.day == selected_day.day:
                            kept.append(row)
                        if len(kept) >= capped:
                            break
                    anniversary_items = kept
        except Exception:  # noqa: BLE001
            anniversary_items = []

    if anniversary_items:
        items = [_feed_item(row) for row in anniversary_items[:capped]]
        for item, row in zip(items, anniversary_items[:capped]):
            try:
                item["anniversary_text"] = str(row["anniversary_text"] or "")
            except (TypeError, KeyError, IndexError):
                pass
        weekend_label = label
        weekend_mode = mode
        if is_weekend and mode != "holiday":
            weekend_label = "Weekend anniversaries"
            weekend_mode = "weekend_anniversary"
        elif mode == "holiday":
            weekend_label = f"{label} · On this day"
            weekend_mode = "holiday_anniversary"
        return _seasonal_spotlight_payload(
            selected_day=selected_day,
            label=weekend_label,
            mode=weekend_mode,
            scope_id=scope_id,
            context=context,
            items=_attach_curator_notes(items, _rail_curator_notes(db, scope_id)),
            total=len(items),
        )

    matches = _match_seasonal_rows(db.all_library_items(), terms)
    items = _apply_rail_curation(db, scope_id=scope_id, matches=matches, limit=capped)
    if is_weekend and mode == "season":
        label = f"Weekend · {label}"
        mode = "weekend"
    return _seasonal_spotlight_payload(
        selected_day=selected_day,
        label=label,
        mode=mode,
        scope_id=scope_id,
        context=context,
        items=items,
        total=len(matches),
        note=None if items else f"No {label.lower()} matches in your library yet.",
    )


def build_seasonal_rail_snapshot(
    db: Database, *, today: Optional[date] = None, limit: int = DEFAULT_FEED_LIMIT
) -> Dict[str, Any]:
    """Materialize today's seasonal rail for the B2 schedule task / Admin preview."""
    selected_day = today or date.today()
    payload = feed_seasonal_spotlight(
        db, limit=limit, today=selected_day, prefer_snapshot=False
    )
    snapshot = db.save_seasonal_rail_snapshot(
        snapshot_date=selected_day.isoformat(),
        scope_id=str(payload.get("scope_id") or ""),
        label=str(payload.get("label") or ""),
        mode=str(payload.get("mode") or ""),
        items=list(payload.get("items") or []),
    )
    return {"status": "completed", "snapshot": snapshot, "payload": payload}


def preview_holiday_rail(
    db: Database, scope_id: str, *, limit: int = DEFAULT_FEED_LIMIT
) -> Dict[str, Any]:
    """Admin preview for one observance or season scope (ignores active window)."""
    capped = _cap_limit(limit)
    obs = None
    try:
        obs = db.get_holiday_observance(scope_id)
    except Exception:  # noqa: BLE001
        obs = None
    if obs is not None:
        label = str(obs["name"])
        terms = tuple(obs.get("search_terms") or ())
        grounding = obs.get("grounding_date")
        mode = "holiday"
        pre = obs.get("pre_shoulder_days")
        post = obs.get("post_shoulder_days")
    elif scope_id.startswith("season:"):
        label = "Seasonal picks"
        terms: tuple[str, ...] = ()
        grounding = None
        mode = "season"
        pre = None
        post = None
        for sid, lab, _months, t in _SEASONAL_FALLBACK_ROWS:
            if sid == scope_id:
                label = lab
                terms = t
                break
    else:
        raise KeyError("Holiday not found")

    matches = _match_seasonal_rows(db.all_library_items(), terms)
    items = _apply_rail_curation(db, scope_id=scope_id, matches=matches, limit=capped)
    try:
        curation = db.list_holiday_rail_titles(scope_id)
    except Exception:  # noqa: BLE001
        curation = []
    try:
        replaces_matches = bool(db.holiday_rail_replaces_matches(scope_id))
    except Exception:  # noqa: BLE001
        replaces_matches = False
    return {
        "scope_id": scope_id,
        "label": label,
        "mode": mode,
        "grounding_date": grounding,
        "pre_shoulder_days": pre,
        "post_shoulder_days": post,
        "items": items,
        "curation": curation,
        "match_count": len(matches),
        "replaces_matches": replaces_matches,
        "theme": _shelf_theme(db, scope_id),
        "role_mix": _shelf_role_mix(db, scope_id),
        "note": None if items else "Add a favorite or loosen filter terms.",
    }


_EPISODE_BURST_WINDOW_SECONDS = 86400


def feed_recently_added(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    days: int = 30,
    offset: int = 0,
    media_type: Optional[str] = None,
) -> Dict[str, Any]:
    capped = _cap_limit(limit, max_limit=MAX_PAGE_LIMIT)
    off = _cap_offset(offset)
    window = _cap_days(days)
    cutoff = int(time.time()) - window * 86400
    media_filter = _normalize_media_type(media_type)

    if media_filter == "movie":
        with db.connect() as conn:
            count_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM library_items WHERE media_type = 'movie' AND added_at IS NOT NULL AND added_at >= ?",
                (cutoff,),
            ).fetchone()
            total = int(count_row["cnt"] or 0)
            rows = conn.execute(
                """
                SELECT *
                FROM library_items
                WHERE media_type = 'movie' AND added_at IS NOT NULL AND added_at >= ?
                ORDER BY added_at DESC, title ASC
                LIMIT ? OFFSET ?
                """,
                (cutoff, capped, off),
            ).fetchall()
        items = [_feed_item(row) for row in rows]
        note = None
        if not items:
            note = (
                "No titles added in this window — or library sync has not recorded "
                "added_at yet."
            )
        return {
            "feed": "recently-added",
            "days": window,
            "items": items,
            "total": total,
            "offset": off,
            "limit": capped,
            "has_more": off + len(items) < total,
            "media_type": media_filter,
            "note": note,
        }

    candidates: List[tuple[int, str, Dict[str, Any]]] = []
    with db.connect() as conn:
        if media_filter is None:
            movie_rows = conn.execute(
                """
                SELECT *
                FROM library_items
                WHERE media_type = 'movie' AND added_at IS NOT NULL AND added_at >= ?
                """,
                (cutoff,),
            ).fetchall()
            for row in movie_rows:
                added_ts = int(row["added_at"] or 0)
                candidates.append((added_ts, str(row["title"] or ""), _feed_item(row)))

        # TV shows qualify when either the show itself was added in the window
        # OR at least one of its episodes arrived in the window (one card per show).
        ep_rows = conn.execute(
            """
            SELECT
                e.show_item_id,
                e.rating_key AS episode_rating_key,
                e.title AS episode_title,
                e.season_number AS episode_season,
                e.episode_number AS episode_number,
                e.added_at AS episode_added_at
            FROM library_episodes e
            JOIN library_items s ON s.id = e.show_item_id
            WHERE s.media_type = 'show'
              AND e.added_at IS NOT NULL
              AND e.added_at >= ?
            ORDER BY
                e.show_item_id ASC,
                e.added_at DESC,
                COALESCE(e.season_number, -1) DESC,
                COALESCE(e.episode_number, -1) DESC
            """,
            (cutoff,),
        ).fetchall()

        episodes_by_show: Dict[int, List[Any]] = {}
        for erow in ep_rows:
            sid = int(erow["show_item_id"])
            episodes_by_show.setdefault(sid, []).append(erow)

        ep_show_ids = list(episodes_by_show.keys())
        if ep_show_ids:
            placeholders = ",".join("?" for _ in ep_show_ids)
            show_rows = conn.execute(
                f"""
                SELECT *
                FROM library_items
                WHERE media_type = 'show'
                  AND (
                    (added_at IS NOT NULL AND added_at >= ?)
                    OR id IN ({placeholders})
                  )
                """,
                (cutoff, *ep_show_ids),
            ).fetchall()
        else:
            show_rows = conn.execute(
                """
                SELECT *
                FROM library_items
                WHERE media_type = 'show' AND added_at IS NOT NULL AND added_at >= ?
                """,
                (cutoff,),
            ).fetchall()

        for srow in show_rows:
            sid = int(srow["id"])
            show_added = int(srow["added_at"] or 0) if srow["added_at"] is not None else 0
            recent_eps = episodes_by_show.get(sid) or []
            latest_ep = recent_eps[0] if recent_eps else None
            latest_ep_added = (
                int(latest_ep["episode_added_at"] or 0)
                if latest_ep is not None and latest_ep["episode_added_at"] is not None
                else 0
            )
            effective_added = max(show_added, latest_ep_added)
            if effective_added < cutoff:
                continue

            extra: Dict[str, Any] = {"added_at": effective_added}
            if latest_ep is not None:
                burst_cutoff = latest_ep_added - _EPISODE_BURST_WINDOW_SECONDS
                burst_count = sum(
                    1
                    for ep in recent_eps
                    if ep["episode_added_at"] is not None
                    and int(ep["episode_added_at"]) >= burst_cutoff
                )
                is_initial_show_import = (
                    show_added >= cutoff
                    and latest_ep_added <= show_added + _EPISODE_BURST_WINDOW_SECONDS
                )
                play_key = str(latest_ep["episode_rating_key"] or "").strip()
                season = (
                    int(latest_ep["episode_season"])
                    if latest_ep["episode_season"] is not None
                    else None
                )
                episode_num = (
                    int(latest_ep["episode_number"])
                    if latest_ep["episode_number"] is not None
                    else None
                )
                episode_title = str(latest_ep["episode_title"] or "").strip()

                if burst_count == 1 and not is_initial_show_import and play_key:
                    label = _episode_arrival_label(
                        season_number=season,
                        episode_number=episode_num,
                        episode_title=episode_title,
                    )
                    extra.update(
                        {
                            "recent_arrival_kind": "episode",
                            "card_kind": "recently_added_episode",
                            "episode_rating_key": play_key,
                            "play_rating_key": play_key,
                            "season_number": season,
                            "episode_number": episode_num,
                            "episode_title": episode_title or None,
                            "continue_season": season,
                            "continue_episode": episode_num,
                            "continue_episode_title": episode_title or None,
                            "episode_label": label,
                            "new_episode_count": 1,
                        }
                    )
                elif not is_initial_show_import and burst_count > 1:
                    extra.update(
                        {
                            "recent_arrival_kind": "episodes",
                            "episode_label": f"{burst_count} new episodes",
                            "new_episode_count": burst_count,
                        }
                    )
                else:
                    extra["recent_arrival_kind"] = "show"
            else:
                extra["recent_arrival_kind"] = "show"

            candidates.append((effective_added, str(srow["title"] or ""), _feed_item(srow, **extra)))

    candidates.sort(key=lambda entry: (-entry[0], entry[1].casefold()))
    total = len(candidates)
    items = [entry[2] for entry in candidates[off : off + capped]]
    note = None
    if not items:
        note = (
            "No titles added in this window — or library sync has not recorded "
            "added_at yet."
        )
    return {
        "feed": "recently-added",
        "days": window,
        "items": items,
        "total": total,
        "offset": off,
        "limit": capped,
        "has_more": off + len(items) < total,
        "media_type": media_filter,
        "note": note,
    }


def _episode_arrival_label(
    *,
    season_number: Optional[int],
    episode_number: Optional[int],
    episode_title: str,
) -> str:
    parts: List[str] = []
    if season_number is not None and episode_number is not None:
        parts.append(f"S{int(season_number)}E{int(episode_number)}")
    title = str(episode_title or "").strip()
    if title:
        parts.append(title)
    return " · ".join(parts) if parts else "New episode"


def feed_recently_added_episodes(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    days: int = 30,
    offset: int = 0,
) -> Dict[str, Any]:
    """Explore rail: recently added *episodes* (fresh arrivals), not whole shows.

    Cards use the show poster/title; Play targets the episode rating key.
    One card per show — the freshest episode in the window wins.
    """
    capped = _cap_limit(limit, max_limit=MAX_PAGE_LIMIT)
    off = _cap_offset(offset)
    window = _cap_days(days)
    cutoff = int(time.time()) - window * 86400
    with db.connect() as conn:
        # Prefer episode.added_at; fall back to show.added_at when episode sync
        # has not yet recorded per-episode arrival times.
        count_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM (
                SELECT e.show_item_id
                FROM library_episodes e
                JOIN library_items s ON s.id = e.show_item_id
                WHERE COALESCE(e.added_at, s.added_at) IS NOT NULL
                  AND COALESCE(e.added_at, s.added_at) >= ?
                GROUP BY e.show_item_id
            )
            """,
            (cutoff,),
        ).fetchone()
        total = int(count_row["cnt"] or 0)
        rows = conn.execute(
            """
            SELECT
                s.*,
                e.rating_key AS episode_rating_key,
                e.title AS episode_title,
                e.season_number AS episode_season,
                e.episode_number AS episode_number,
                COALESCE(e.added_at, s.added_at) AS episode_added_at
            FROM library_episodes e
            JOIN library_items s ON s.id = e.show_item_id
            INNER JOIN (
                SELECT
                    e2.show_item_id AS show_item_id,
                    MAX(COALESCE(e2.added_at, s2.added_at)) AS max_added
                FROM library_episodes e2
                JOIN library_items s2 ON s2.id = e2.show_item_id
                WHERE COALESCE(e2.added_at, s2.added_at) IS NOT NULL
                  AND COALESCE(e2.added_at, s2.added_at) >= ?
                GROUP BY e2.show_item_id
            ) latest ON latest.show_item_id = e.show_item_id
                AND COALESCE(e.added_at, s.added_at) = latest.max_added
            WHERE s.media_type = 'show'
            GROUP BY e.show_item_id
            ORDER BY episode_added_at DESC, s.title ASC
            LIMIT ? OFFSET ?
            """,
            (cutoff, capped, off),
        ).fetchall()
    items: List[Dict[str, Any]] = []
    for row in rows:
        season = int(row["episode_season"]) if row["episode_season"] is not None else None
        episode_num = int(row["episode_number"]) if row["episode_number"] is not None else None
        episode_title = str(row["episode_title"] or "")
        play_key = str(row["episode_rating_key"] or "").strip()
        label = _episode_arrival_label(
            season_number=season,
            episode_number=episode_num,
            episode_title=episode_title,
        )
        extra: Dict[str, Any] = {
            "card_kind": "recently_added_episode",
            "episode_label": label,
            "continue_episode_title": episode_title or None,
            "continue_season": season,
            "continue_episode": episode_num,
            "added_at": int(row["episode_added_at"]) if row["episode_added_at"] is not None else None,
        }
        if play_key:
            extra["play_rating_key"] = play_key
        items.append(_feed_item(row, **extra))
    note = None
    if not items:
        note = (
            "No episodes added in this window — or episode sync has not recorded "
            "arrivals yet."
        )
    return {
        "feed": "recently-added-episodes",
        "days": window,
        "items": items,
        "total": total,
        "offset": off,
        "limit": capped,
        "has_more": off + len(items) < total,
        "note": note,
    }


_AIR_DATE_SLACK_SECONDS = 86400


def _parse_aired_timestamp(raw: Any) -> Optional[int]:
    """Parse an episode ``aired_at`` TEXT value into UTC epoch seconds.

    Returns ``None`` when missing, blank, or unparseable so callers never guess.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    text = str(raw).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    try:
        if len(text) == 10:
            parsed = date.fromisoformat(text)
            return int(
                datetime(
                    parsed.year,
                    parsed.month,
                    parsed.day,
                    tzinfo=timezone.utc,
                ).timestamp()
            )
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        return None


def feed_new_episodes_for_member(
    db: Database,
    *,
    user_id: Optional[str],
    limit: int = DEFAULT_FEED_LIMIT,
    days: int = 30,
    offset: int = 0,
    now: Optional[int] = None,
) -> Dict[str, Any]:
    """Member-scoped New episode feed: at most one newly aired episode per show.

    For member M and show S, a card exists only when:
    1. M has finished at least one episode of S (``user_title_progress.completed = 1``).
    2. Candidate E is the first episode after M's last finished episode in
       ``(season_number, episode_number)`` order, and M has neither finished E
       nor started open progress on E.
    3. E has a known ``aired_at`` on or after ``last_viewed_at - 1 day``.
    4. E arrived within ``days`` (``added_at`` window).
    5. Missing ``aired_at`` produces no card and is counted in ``note``.
    """
    from projectionist.library.member_progress import ensure_table

    capped = _cap_limit(limit, max_limit=MAX_PAGE_LIMIT)
    off = _cap_offset(offset)
    window = _cap_days(days)
    uid = str(user_id or "").strip()
    if not uid:
        return {
            "feed": "new-episodes",
            "days": window,
            "items": [],
            "total": 0,
            "offset": off,
            "limit": capped,
            "has_more": False,
            "note": None,
        }

    now_ts = int(time.time()) if now is None else int(now)
    cutoff = now_ts - window * 86400
    matched: List[tuple[int, str, Dict[str, Any]]] = []
    skipped_no_air_date = 0

    with db.connect() as conn:
        ensure_table(conn)
        finished_rows = conn.execute(
            """
            SELECT
                e.show_item_id,
                e.season_number,
                e.episode_number,
                p.last_viewed_at
            FROM user_title_progress p
            JOIN library_episodes e ON e.rating_key = p.rating_key
            JOIN library_items s ON s.id = e.show_item_id
            WHERE p.user_id = ?
              AND p.completed = 1
              AND s.media_type = 'show'
              AND e.season_number IS NOT NULL
              AND e.episode_number IS NOT NULL
            ORDER BY
                e.show_item_id ASC,
                e.season_number DESC,
                e.episode_number DESC,
                p.last_viewed_at DESC
            """,
            (uid,),
        ).fetchall()

        last_finished_by_show: Dict[int, tuple[int, int, int]] = {}
        for row in finished_rows:
            show_id = int(row["show_item_id"])
            if show_id in last_finished_by_show:
                continue
            last_finished_by_show[show_id] = (
                int(row["season_number"]),
                int(row["episode_number"]),
                int(row["last_viewed_at"] or 0),
            )

        if last_finished_by_show:
            progress_rows = conn.execute(
                """
                SELECT rating_key, completed, offset_ms
                FROM user_title_progress
                WHERE user_id = ?
                """,
                (uid,),
            ).fetchall()
            progress_by_key = {
                str(r["rating_key"]): (int(r["completed"] or 0), int(r["offset_ms"] or 0))
                for r in progress_rows
            }

            for show_id, (last_season, last_episode, last_viewed_at) in last_finished_by_show.items():
                candidate = conn.execute(
                    """
                    SELECT
                        s.*,
                        e.rating_key AS episode_rating_key,
                        e.title AS episode_title,
                        e.season_number AS episode_season,
                        e.episode_number AS episode_number,
                        e.aired_at AS episode_aired_at,
                        COALESCE(e.added_at, s.added_at) AS episode_added_at
                    FROM library_episodes e
                    JOIN library_items s ON s.id = e.show_item_id
                    WHERE e.show_item_id = ?
                      AND s.media_type = 'show'
                      AND e.season_number IS NOT NULL
                      AND e.episode_number IS NOT NULL
                      AND (e.season_number > ? OR (e.season_number = ? AND e.episode_number > ?))
                    ORDER BY e.season_number ASC, e.episode_number ASC
                    LIMIT 1
                    """,
                    (show_id, last_season, last_season, last_episode),
                ).fetchone()
                if candidate is None:
                    continue

                play_key = str(candidate["episode_rating_key"] or "").strip()
                prog = progress_by_key.get(play_key)
                if prog is not None and (prog[0] == 1 or prog[1] > 0):
                    continue

                added_raw = candidate["episode_added_at"]
                added_ts = int(added_raw) if added_raw is not None else None
                if added_ts is None or added_ts < cutoff:
                    continue

                aired_ts = _parse_aired_timestamp(candidate["episode_aired_at"])
                if aired_ts is None:
                    skipped_no_air_date += 1
                    continue

                if last_viewed_at <= 0 or aired_ts < last_viewed_at - _AIR_DATE_SLACK_SECONDS:
                    continue

                season = int(candidate["episode_season"])
                episode_num = int(candidate["episode_number"])
                episode_title = str(candidate["episode_title"] or "")
                label = _episode_arrival_label(
                    season_number=season,
                    episode_number=episode_num,
                    episode_title=episode_title,
                )
                extra: Dict[str, Any] = {
                    "card_kind": "new_episode",
                    "episode_label": label,
                    "continue_episode_title": episode_title or None,
                    "continue_season": season,
                    "continue_episode": episode_num,
                    "added_at": added_ts,
                }
                if play_key:
                    extra["play_rating_key"] = play_key
                matched.append(
                    (added_ts, str(candidate["title"] or ""), _feed_item(candidate, **extra))
                )

    matched.sort(key=lambda entry: (-entry[0], entry[1].casefold()))
    total = len(matched)
    items = [entry[2] for entry in matched[off : off + capped]]
    note: Optional[str] = None
    if skipped_no_air_date:
        noun = "episode" if skipped_no_air_date == 1 else "episodes"
        note = f"{skipped_no_air_date} {noun} skipped: no air date"
    return {
        "feed": "new-episodes",
        "days": window,
        "items": items,
        "total": total,
        "offset": off,
        "limit": capped,
        "has_more": off + len(items) < total,
        "note": note,
    }


def feed_revisit_these(
    db: Database,
    *,
    limit: int = REVISIT_DEFAULT_LIMIT,
    idle_days: int = REVISIT_IDLE_DAYS,
) -> Dict[str, Any]:
    """Random sample of partially watched TV idle for ``idle_days``+.

    Selection:
    - ``media_type = 'show'``
    - some but not all episodes watched
    - last activity (``last_viewed_at`` or ``last_episode_watched_at``) older
      than ``idle_days`` (default 60 / ~2 months)
    - ``ORDER BY RANDOM()`` capped at ``limit`` (default 20)
    """
    capped = _cap_limit(limit, default=REVISIT_DEFAULT_LIMIT, max_limit=REVISIT_DEFAULT_LIMIT)
    window = _cap_days(idle_days, default=REVISIT_IDLE_DAYS)
    cutoff = int(time.time()) - window * 86400
    where_sql = """
        media_type = 'show'
        AND total_episode_count > 0
        AND unwatched_episode_count > 0
        AND unwatched_episode_count < total_episode_count
        AND COALESCE(last_viewed_at, last_episode_watched_at) IS NOT NULL
        AND COALESCE(last_viewed_at, last_episode_watched_at) > 0
        AND COALESCE(last_viewed_at, last_episode_watched_at) < ?
    """
    with db.connect() as conn:
        count_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM library_items WHERE {where_sql}",
            (cutoff,),
        ).fetchone()
        total = int(count_row["cnt"] or 0)
        rows = conn.execute(
            f"""
            SELECT *
            FROM library_items
            WHERE {where_sql}
            ORDER BY RANDOM()
            LIMIT ?
            """,
            (cutoff, capped),
        ).fetchall()

    items = [_feed_item(row) for row in rows]
    note = None
    if not items:
        note = (
            "No partially watched shows idle for over two months — "
            "or episode progress has not been synced yet."
        )
    return {
        "feed": "revisit-these",
        "idle_days": window,
        "items": items,
        "total": total,
        "limit": capped,
        "note": note,
    }


def feed_trending(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    offset: int = 0,
    media_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Popular owned titles by TMDB ``vote_average`` (movies by default)."""
    capped = _cap_limit(limit, max_limit=MAX_PAGE_LIMIT)
    off = _cap_offset(offset)
    media_filter = _normalize_media_type(media_type) or "movie"
    where_parts = ["vote_average IS NOT NULL", "vote_average > 0"]
    params: List[Any] = []
    if media_filter:
        where_parts.append("media_type = ?")
        params.append(media_filter)
    where_sql = " AND ".join(where_parts)
    with db.connect() as conn:
        count_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM library_items WHERE {where_sql}",
            tuple(params),
        ).fetchone()
        total = int(count_row["cnt"] or 0)
        rows = conn.execute(
            f"""
            SELECT *
            FROM library_items
            WHERE {where_sql}
            ORDER BY vote_average DESC, title ASC
            LIMIT ? OFFSET ?
            """,
            tuple(params) + (capped, off),
        ).fetchall()
    items = [_feed_item(row) for row in rows]
    note = None
    if not items:
        note = (
            "No rated titles in the library yet — run library sync or metadata "
            "enrichment for vote_average."
        )
    return {
        "feed": "trending",
        "items": items,
        "total": total,
        "offset": off,
        "limit": capped,
        "has_more": off + len(items) < total,
        "media_type": media_filter,
        "note": note,
    }


def feed_recent_releases(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    days: int = 90,
    offset: int = 0,
    media_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Titles whose release/first-air date falls within the last ``days``.

    Returns an honest empty list when the library has no enriched dates.
    """
    capped = _cap_limit(limit, max_limit=MAX_PAGE_LIMIT)
    off = _cap_offset(offset)
    window = _cap_days(days, default=90)
    today = date.today()
    earliest = date.fromordinal(max(date.min.toordinal(), today.toordinal() - window))
    earliest_iso = earliest.isoformat()
    today_iso = today.isoformat()
    media_filter = _normalize_media_type(media_type)

    with db.connect() as conn:
        dated = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM library_items
            WHERE (release_date IS NOT NULL AND release_date != '')
               OR (first_air_date IS NOT NULL AND first_air_date != '')
            """
        ).fetchone()
        has_dates = int(dated["cnt"] or 0) > 0
        if not has_dates:
            return {
                "feed": "recent-releases",
                "days": window,
                "items": [],
                "total": 0,
                "offset": off,
                "limit": capped,
                "has_more": False,
                "media_type": media_filter,
                "note": (
                    "No release_date/first_air_date enriched yet — run library sync "
                    "or metadata_enrichment."
                ),
            }
        where_sql, where_params = _recent_releases_where_sql(
            earliest_iso,
            today_iso,
            media_type=media_filter,
        )
        count_row = conn.execute(
            f"SELECT COUNT(*) AS cnt FROM library_items WHERE {where_sql}",
            where_params,
        ).fetchone()
        total = int(count_row["cnt"] or 0)
        rows = conn.execute(
            f"""
            SELECT *
            FROM library_items
            WHERE {where_sql}
            ORDER BY COALESCE(
                NULLIF(CASE WHEN media_type = 'show' THEN first_air_date ELSE release_date END, ''),
                NULLIF(release_date, ''),
                NULLIF(first_air_date, '')
            ) DESC, title ASC
            LIMIT ? OFFSET ?
            """,
            where_params + (capped, off),
        ).fetchall()

    items = [_feed_item(row) for row in rows]
    note = None
    if not items:
        note = f"No library titles released in the last {window} days."
    return {
        "feed": "recent-releases",
        "days": window,
        "items": items,
        "total": total,
        "offset": off,
        "limit": capped,
        "has_more": off + len(items) < total,
        "media_type": media_filter,
        "note": note,
    }


def _calendar_on_this_day(
    rows: Sequence[Mapping[str, Any]],
    today: date,
    *,
    limit: int,
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for row in rows:
        release = _parse_iso_date(_release_iso(row))
        if release is None:
            continue
        if release.month != today.month or release.day != today.day:
            continue
        if release.year == today.year:
            context = "Released today"
            age = 0
        else:
            age = today.year - release.year
            context = f"Released {age} year{'s' if age != 1 else ''} ago today"
        items.append(
            _feed_item(
                row,
                anniversary_context=context,
                anniversary_type="release_anniversary",
                anniversary_years=age,
            )
        )
        if len(items) >= limit:
            break
    items.sort(
        key=lambda item: (
            -(item.get("anniversary_years") or 0),
            str(item.get("title") or ""),
        )
    )
    return items[:limit]


def _milestone_fallback(
    rows: Sequence[Mapping[str, Any]],
    today: date,
    *,
    limit: int,
) -> List[Dict[str, Any]]:
    milestone_years = {today.year - age for age in MILESTONE_AGES}
    items: List[Dict[str, Any]] = []
    for row in rows:
        year = row["year"] if "year" in row.keys() else None
        if year is None:
            continue
        try:
            year_i = int(year)
        except (TypeError, ValueError):
            continue
        if year_i not in milestone_years:
            continue
        age = today.year - year_i
        context = f"Released {age} year{'s' if age != 1 else ''} ago"
        last_viewed = row["last_viewed_at"] if "last_viewed_at" in row.keys() else None
        if last_viewed:
            try:
                months_ago = max(1, int((time.time() - int(last_viewed)) / (30 * 86400)))
                context += f" · Last played on this server {months_ago} month{'s' if months_ago != 1 else ''} ago"
            except (TypeError, ValueError, OSError):
                pass
        items.append(
            _feed_item(
                row,
                anniversary_context=context,
                anniversary_type="milestone_year",
                anniversary_years=age,
            )
        )
    items.sort(key=lambda item: (item.get("anniversary_years") or 0, str(item.get("title") or "")))
    return items[:limit]


def feed_on_this_day(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    month: Optional[int] = None,
    day: Optional[int] = None,
) -> Dict[str, Any]:
    """Date-aware On This Day with milestone-year fallback.

    When ``release_date`` / ``first_air_date`` month-day matches exist, those
    win (``mode=calendar``). Otherwise falls back to milestone release years
    (5/10/15/…), matching ``GET /api/library/anniversaries`` (``mode=milestone_fallback``).
    """
    capped = _cap_limit(limit)
    today = date.today()
    if month is not None and day is not None:
        try:
            today = date(today.year, int(month), int(day))
        except ValueError:
            pass

    rows = list(db.all_library_items())
    calendar_items = _calendar_on_this_day(rows, today, limit=capped)
    if calendar_items:
        return {
            "feed": "on-this-day",
            "date": today.isoformat(),
            "mode": "calendar",
            "items": calendar_items,
            "total": len(calendar_items),
            "note": None,
        }

    fallback = _milestone_fallback(rows, today, limit=capped)
    note = None
    if not fallback:
        note = (
            "No calendar release anniversaries or milestone years for today. "
            "Enrich release dates for date-aware On This Day."
        )
    elif not any(_release_iso(r) for r in rows):
        note = (
            "Using milestone-year fallback (same idea as /api/library/anniversaries) "
            "because release/first_air dates are not enriched yet."
        )
    else:
        note = (
            "No titles share today's month-day on release/first_air; "
            "showing milestone-year fallback."
        )
    return {
        "feed": "on-this-day",
        "date": today.isoformat(),
        "mode": "milestone_fallback",
        "items": fallback,
        "total": len(fallback),
        "note": note,
    }


def neighbors_payload(
    db: Database,
    item_id: int,
    *,
    mode: str = "similar",
    limit: int = DEFAULT_FEED_LIMIT,
) -> Dict[str, Any]:
    """Cached plot neighbors for Explore / Plot Lab (by library item id)."""
    capped = _cap_limit(limit)
    normalized = str(mode or "similar").strip().lower()
    if normalized not in {"similar", "surprising"}:
        normalized = "similar"
    seed = db.library_item_by_id(int(item_id))
    if seed is None:
        return {
            "item_id": int(item_id),
            "mode": normalized,
            "items": [],
            "total": 0,
            "note": "Library item not found",
        }
    # Explainable-only: cosine peers without a named plot link stay off More Like This.
    neighbor_rows = db.get_neighbors(
        int(item_id), mode=normalized, limit=capped, explainable_only=True
    )
    raw_neighbor_count = len(
        db.get_neighbors(int(item_id), mode=normalized, limit=1, explainable_only=False)
    )
    seed_genres = []
    if "genres" in seed.keys() and seed["genres"]:
        raw_seed_genres = seed["genres"]
        if isinstance(raw_seed_genres, list):
            seed_genres = [str(g) for g in raw_seed_genres if g]
        elif isinstance(raw_seed_genres, str):
            try:
                parsed = json.loads(raw_seed_genres)
            except (TypeError, json.JSONDecodeError):
                parsed = []
            if isinstance(parsed, list):
                seed_genres = [str(g) for g in parsed if g]
    items: List[Dict[str, Any]] = []
    surprise_link = None
    seed_labels: set[str] = set()
    seed_plot = ""
    from projectionist.library.neighbors import (
        _director_writer_names,
        _directors_field_names,
    )
    from projectionist.library.plot_kinship import (
        explanation_from_plot_link,
        honest_plot_link,
        parse_plot_link_json,
        plot_blob,
        surprising_items_if_distinct,
    )

    credit_shelf = _director_writer_names(
        db,
        [int(item_id)]
        + [
            int(row["neighbor_id"]) if "neighbor_id" in row.keys() else int(row["id"])
            for row in neighbor_rows
        ],
    )
    credit_shelf |= _directors_field_names(seed)

    if normalized == "surprising":
        from projectionist.library.neighbors import (
            measured_metadata_overlap,
            metadata_overlap_tokens,
        )
        from projectionist.library.plot_kinship import surprising_plot_link

        surprise_link = surprising_plot_link
        seed_labels = metadata_overlap_tokens(seed)
        seed_plot = plot_blob(seed)
    for neighbor in neighbor_rows:
        item = _feed_item(neighbor)
        # Prefer neighbor_id as the related title's library id.
        nid = int(neighbor["neighbor_id"]) if "neighbor_id" in neighbor.keys() else int(neighbor["id"])
        item["id"] = nid
        item["neighbor_id"] = nid
        score = float(neighbor["score"] or 0)
        surprise = float(neighbor["surprise_score"] or 0) if "surprise_score" in neighbor.keys() else 0.0
        item["score"] = score
        item["surprise_score"] = surprise
        item["match_score"] = surprise if normalized == "surprising" else score
        # Exact inverse of surprise_score = cosine × (1 − overlap); never invent.
        if score > 0:
            item["metadata_overlap"] = max(0.0, min(1.0, 1.0 - (surprise / score)))
        else:
            item["metadata_overlap"] = None
        item["overview"] = str(neighbor["summary"] or "") if "summary" in neighbor.keys() else ""
        item["in_library"] = True
        stored_link = honest_plot_link(
            parse_plot_link_json(neighbor["plot_link_json"])
            if "plot_link_json" in neighbor.keys()
            else None,
            shelf_labels=credit_shelf | _directors_field_names(neighbor),
        )
        if normalized == "surprising" and surprise_link is not None:
            peer_labels = metadata_overlap_tokens(neighbor)
            plot_shelf = (
                seed_labels
                | peer_labels
                | credit_shelf
                | _directors_field_names(neighbor)
            )
            live = surprise_link(
                cosine=score,
                overlap=measured_metadata_overlap(seed_labels, peer_labels),
                seed_text=seed_plot,
                peer_text=plot_blob(neighbor),
                shelf_labels=plot_shelf,
            )
            link = honest_plot_link(live, shelf_labels=plot_shelf)
            if link is None:
                continue
            item["plot_link"] = link["sentence"]
            item["shelf_note"] = str((live or {}).get("shelf_note") or "") or None
            item["explanation"] = explanation_from_plot_link(
                {**link, "shelf_note": item["shelf_note"]},
                seed_ids=[int(item_id)],
                peer_id=nid,
                evidence={"shelf_note": item["shelf_note"]},
            )
        elif stored_link:
            item["plot_link"] = stored_link["sentence"]
            item["explanation"] = explanation_from_plot_link(
                stored_link,
                seed_ids=[int(item_id)],
                peer_id=nid,
            )
        else:
            continue
        items.append(item)
    if normalized == "surprising" and items:
        similar_honest: List[Dict[str, Any]] = []
        for neighbor in db.get_neighbors(
            int(item_id), mode="similar", limit=capped, explainable_only=True
        ):
            accepted = honest_plot_link(
                parse_plot_link_json(neighbor["plot_link_json"])
                if "plot_link_json" in neighbor.keys()
                else None,
                shelf_labels=credit_shelf,
            )
            if accepted:
                similar_honest.append(neighbor)
        items = surprising_items_if_distinct(similar_honest, items)
    if items:
        note = None
    elif normalized == "surprising" and (neighbor_rows or raw_neighbor_count):
        note = "No surprising story link is ready for this title."
    elif raw_neighbor_count:
        note = "No named plot link yet — similar titles need a concrete story overlap."
    else:
        note = "Empty — plot_neighbors cache not built yet for this title."
    if not items:
        try:
            from projectionist.telemetry.kinship_miss import schedule_kinship_miss

            schedule_kinship_miss(
                item_id=int(item_id),
                reason="more_like_this_empty",
                context_source="more_like_this",
                extra={"mode": normalized, "note": str(note or "")[:200]},
            )
        except Exception:  # noqa: BLE001 — never break More Like This
            pass
    return {
        "item_id": int(item_id),
        "seed": {
            "id": int(seed["id"]),
            "title": str(seed["title"]),
            "year": seed["year"],
            "media_type": str(seed["media_type"]),
            "genres": seed_genres,
        },
        "mode": normalized,
        "items": items,
        "total": len(items),
        "note": note,
    }


def _continue_watching_resume_label(
    *,
    media_type: str,
    view_offset_ms: Optional[int],
    duration_ms: Optional[int],
    season_number: Optional[int] = None,
    episode_number: Optional[int] = None,
    episode_title: str = "",
) -> str:
    parts: List[str] = []
    if media_type == "episode" or season_number is not None or episode_number is not None:
        if season_number is not None and episode_number is not None:
            parts.append(f"S{int(season_number)}E{int(episode_number)}")
        elif episode_title:
            parts.append(episode_title)
    offset = int(view_offset_ms or 0)
    duration = int(duration_ms or 0)
    if offset > 0 and duration > 0:
        pct = min(99, max(1, int(round(100 * offset / duration))))
        parts.append(f"{pct}% watched")
    elif offset > 0:
        mins = max(1, int(round(offset / 60000)))
        parts.append(f"Resume at {mins}m")
    else:
        parts.append("Resume")
    return " · ".join(parts)


def _library_row_for_on_deck(db: Database, entry: "PlexOnDeckItem"):
    """Resolve an on-deck Plex entry to a Projectionist library row."""
    if entry.media_type == "episode":
        if entry.show_rating_key:
            row = db.library_item_by_rating_key(entry.show_rating_key)
            if row is not None:
                return row, "show"
        # Fall back to episode key (rare — usually not indexed as library_items).
        row = db.library_item_by_rating_key(entry.rating_key)
        if row is not None:
            return row, str(row["media_type"] or "show")
        return None, "show"
    row = db.library_item_by_rating_key(entry.rating_key)
    if row is not None:
        return row, str(row["media_type"] or "movie")
    return None, "movie"


def _items_from_plex_on_deck(
    db: Database,
    on_deck: Sequence["PlexOnDeckItem"],
    *,
    limit: int,
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for entry in on_deck:
        row, resolved_type = _library_row_for_on_deck(db, entry)
        if row is None:
            continue
        key = str(row["rating_key"] or "")
        if not key or key in seen:
            continue
        seen.add(key)
        play_key = entry.rating_key  # episode or movie play target
        resume = _continue_watching_resume_label(
            media_type=entry.media_type,
            view_offset_ms=entry.view_offset_ms,
            duration_ms=entry.duration_ms,
            season_number=entry.season_number,
            episode_number=entry.episode_number,
            episode_title=entry.title if entry.media_type == "episode" else "",
        )
        extra: Dict[str, Any] = {
            "in_library": True,
            "card_kind": "continue_watching",
            "resume_label": resume,
            "view_offset_ms": entry.view_offset_ms,
            "duration_ms": entry.duration_ms or (
                int(row["duration_ms"]) if "duration_ms" in row.keys() and row["duration_ms"] is not None else None
            ),
            "play_rating_key": play_key,
            "watch_state": "partial",
        }
        if entry.media_type == "episode":
            extra["continue_episode_title"] = entry.title
            extra["continue_season"] = entry.season_number
            extra["continue_episode"] = entry.episode_number
            if resolved_type == "show":
                # Prefer show poster/title for the rail while Play targets the episode.
                pass
        item = _feed_item(row, **extra)
        # Ensure Play uses the in-progress media (episode) when distinct from show.
        if play_key and play_key != key:
            item["play_rating_key"] = play_key
        items.append(item)
        if len(items) >= limit:
            break
    return items


def _local_continue_watching(db: Database, *, user_id: Optional[str], limit: int) -> List[Dict[str, Any]]:
    """This member's own unfinished titles (``member_progress``), newest first.

    Never the household-wide ``view_offset_ms`` columns: with no member, nothing.
    """
    from projectionist.library.member_progress import in_progress

    items: List[Dict[str, Any]] = []
    for progress in in_progress(db, user_id, limit=limit):
        play_key = str(progress.get("rating_key") or "")
        if progress.get("media_type") == "episode":
            show_key = str(progress.get("show_rating_key") or "")
            row = db.library_item_by_rating_key(show_key) if show_key else None
            if row is None:
                continue
            episode = None
            with db.connect() as conn:
                episode = conn.execute(
                    "SELECT title FROM library_episodes WHERE rating_key = ?", (play_key,)
                ).fetchone()
            resume = _continue_watching_resume_label(
                media_type="episode",
                view_offset_ms=int(progress.get("offset_ms") or 0),
                duration_ms=int(progress.get("duration_ms") or 0) or None,
                season_number=progress.get("season_number"),
                episode_number=progress.get("episode_number"),
                episode_title=str(episode["title"] or "") if episode is not None else "",
            )
            item = _feed_item(
                row,
                in_library=True,
                card_kind="continue_watching",
                resume_label=resume,
                watch_state="partial",
                view_offset_ms=int(progress.get("offset_ms") or 0),
                duration_ms=int(progress.get("duration_ms") or 0) or None,
                play_rating_key=play_key,
                continue_season=progress.get("season_number"),
                continue_episode=progress.get("episode_number"),
                continue_episode_title=str(episode["title"] or "") if episode is not None else "",
            )
        else:
            row = db.library_item_by_rating_key(play_key)
            if row is None:
                continue
            resume = _continue_watching_resume_label(
                media_type="movie",
                view_offset_ms=int(progress.get("offset_ms") or 0),
                duration_ms=int(progress.get("duration_ms") or 0) or None,
            )
            item = _feed_item(
                row,
                in_library=True,
                card_kind="continue_watching",
                resume_label=resume,
                watch_state="partial",
                view_offset_ms=int(progress.get("offset_ms") or 0),
                duration_ms=int(progress.get("duration_ms") or 0) or None,
                play_rating_key=play_key,
            )
        items.append(item)
    return items


def feed_continue_watching(
    db: Database,
    *,
    user_id: Optional[str] = None,
    limit: int = DEFAULT_FEED_LIMIT,
    plex_client: Optional["PlexClient"] = None,
) -> Dict[str, Any]:
    """Continue Watching for one member: their own progress only.

    ``plex_client`` must use **this member's own** Plex account token (Sign in
    with Plex); its on-deck merges after local progress. Never pass a client
    built on the server token: that shelf is the server account's viewing.
    This is **not** live session / now-playing polling.
    """
    capped = _cap_limit(limit)
    items = _local_continue_watching(db, user_id=user_id, limit=capped)
    source = "member"
    plex_error = None
    if plex_client is not None and len(items) < capped:
        try:
            from projectionist.library.member_progress import known_keys

            on_deck = plex_client.on_deck(limit=capped)
            seen = {str(item.get("rating_key") or "") for item in items}
            # This member's own record wins: a title they finished or reset here
            # doesn't come back from Plex's shelf while Plex catches up.
            mine = known_keys(db, user_id)
            for extra in _items_from_plex_on_deck(db, on_deck, limit=capped):
                if str(extra.get("rating_key") or "") in seen:
                    continue
                if str(extra.get("play_rating_key") or extra.get("rating_key") or "") in mine:
                    continue
                items.append(extra)
                if len(items) >= capped:
                    break
            source = "member_and_plex_account"
        except Exception as error:  # noqa: BLE001 — degrade to local
            plex_error = str(error)
    note = None
    if not items:
        note = (
            "Nothing in progress — start something in Plex, or wait for watch "
            "progress to sync."
        )
    from projectionist.library.continue_watching_progress import apply_known_continue_watching

    return apply_known_continue_watching(
        db,
        {
            "feed": "continue-watching",
            "source": source,
            "items": items,
            "total": len(items),
            "limit": capped,
            "note": note,
            "plex_error": plex_error,
        },
        user_id=user_id,
    )


def member_plex_client(
    db: Database,
    settings: Any,
    user_id: Optional[str],
    *,
    timeout: Optional[int] = None,
) -> Optional["PlexClient"]:
    """A Plex client on **this member's own** token for the server, or ``None``.

    Members who didn't sign in with Plex have no Plex shelf; the server token
    is never used for a member's Continue Watching.
    """
    uid = str(user_id or "").strip()
    if not uid or not str(getattr(settings, "plex_url", "") or "").strip():
        return None
    try:
        from projectionist.library.watch_state import resolve_plex_watch_token

        resolved = resolve_plex_watch_token(db, settings, user_id=uid)
    except Exception:  # noqa: BLE001
        return None
    token = str(resolved.get("token") or "").strip()
    if not token or resolved.get("source") != "plex_token_enc":
        return None
    from projectionist.connectors.plex import PlexClient

    extra: Dict[str, Any] = {"timeout": int(timeout)} if timeout else {}
    return PlexClient(
        settings.plex_url,
        token,
        movie_section=getattr(settings, "plex_movie_section", None) or None,
        tv_section=getattr(settings, "plex_tv_section", None) or None,
        **extra,
    )


def _row_int(row: Mapping[str, Any], key: str) -> Optional[int]:
    keys = row.keys() if hasattr(row, "keys") else row
    if key not in keys or row[key] is None:
        return None
    try:
        return int(row[key])
    except (TypeError, ValueError):
        return None


def _duration_ms_from_row(row: Mapping[str, Any]) -> Optional[int]:
    duration = _row_int(row, "duration_ms")
    if duration and duration > 0:
        return duration
    runtime = _row_int(row, "runtime_minutes")
    if runtime and runtime > 0:
        return runtime * 60_000
    return None


def _completion_pct_from_row(row: Mapping[str, Any]) -> Optional[float]:
    offset = _row_int(row, "view_offset_ms") or 0
    duration = _duration_ms_from_row(row)
    if offset > 0 and duration and duration > 0:
        return min(100.0, (float(offset) / float(duration)) * 100.0)
    return None


def _leftover_ms_from_row(row: Mapping[str, Any]) -> Optional[int]:
    offset = _row_int(row, "view_offset_ms") or 0
    duration = _duration_ms_from_row(row)
    if offset > 0 and duration and duration > offset:
        return duration - offset
    return None


def _leftover_runtime_label(
    *,
    leftover_ms: Optional[int] = None,
    leftover_episodes: Optional[int] = None,
) -> str:
    parts: List[str] = []
    if leftover_episodes and leftover_episodes > 0:
        noun = "episode" if leftover_episodes == 1 else "episodes"
        parts.append(f"{leftover_episodes} {noun} left")
    if leftover_ms and leftover_ms > 0:
        mins = max(1, int(round(leftover_ms / 60_000)))
        hours, rem = divmod(mins, 60)
        if hours and rem:
            parts.append(f"{hours}h {rem}m left")
        elif hours:
            parts.append(f"{hours}h left")
        else:
            parts.append(f"{mins} minute{'s' if mins != 1 else ''} left")
    return " · ".join(parts) if parts else "Leftover runtime"


def _feed_persona(db: Database) -> tuple[Optional[str], str]:
    persona = db.get_persona()
    if persona is None:
        return None, "Curator"
    preset_id = None
    if "persona_preset_id" in persona.keys() and persona["persona_preset_id"]:
        preset_id = str(persona["persona_preset_id"])
    name = "Curator"
    if "curator_name" in persona.keys() and persona["curator_name"]:
        name = str(persona["curator_name"]).strip() or "Curator"
    return preset_id, name


def _reviewed_rating_keys(db: Database, *, user_id: Optional[str] = None) -> set[str]:
    cleaned = str(user_id or "").strip()
    try:
        with db.connect() as conn:
            if cleaned:
                rows = conn.execute(
                    """
                    SELECT rating_key FROM user_title_reviews
                    WHERE rating_key IS NOT NULL AND rating_key != ''
                      AND (user_id = ? OR user_id IS NULL)
                    """,
                    (cleaned,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT rating_key FROM user_title_reviews
                    WHERE rating_key IS NOT NULL AND rating_key != ''
                    """
                ).fetchall()
    except Exception:  # noqa: BLE001 — bare test doubles / pre-migration
        return set()
    return {str(row["rating_key"]) for row in rows if row["rating_key"]}


def feed_unfinished(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    idle_days: int = REVISIT_IDLE_DAYS,
) -> Dict[str, Any]:
    """Leftover runtime still in play — not the 60-day idle Revisit These shelf.

    Movies: unfinished playhead with remaining minutes, last touched inside
    ``idle_days``. Near-complete sittings (≥85%) belong on Afterglow instead.
    Shows: leftover episodes last touched inside ``idle_days`` (idle partials
    stay on Revisit These).
    """
    capped = _cap_limit(limit)
    window = _cap_days(idle_days, default=REVISIT_IDLE_DAYS)
    cutoff = int(time.time()) - window * 86400
    items: List[Dict[str, Any]] = []
    with db.connect() as conn:
        movie_rows = conn.execute(
            """
            SELECT *
            FROM library_items
            WHERE media_type = 'movie'
              AND view_offset_ms IS NOT NULL
              AND view_offset_ms > 0
              AND COALESCE(last_viewed_at, 0) >= ?
            ORDER BY COALESCE(last_viewed_at, 0) DESC, title ASC
            LIMIT ?
            """,
            (cutoff, max(capped * 3, 24)),
        ).fetchall()
        show_rows = conn.execute(
            """
            SELECT *
            FROM library_items
            WHERE media_type = 'show'
              AND total_episode_count > 0
              AND unwatched_episode_count > 0
              AND unwatched_episode_count < total_episode_count
              AND COALESCE(last_viewed_at, last_episode_watched_at, 0) >= ?
            ORDER BY COALESCE(last_viewed_at, last_episode_watched_at, 0) DESC, title ASC
            LIMIT ?
            """,
            (cutoff, max(capped * 2, 16)),
        ).fetchall()

    for row in movie_rows:
        leftover = _leftover_ms_from_row(row)
        completion = _completion_pct_from_row(row)
        if completion is not None and completion >= AFTERGLOW_NEAR_COMPLETE_PCT:
            continue
        # Playhead without duration is still leftover runtime we can surface.
        if leftover is None and (_row_int(row, "view_offset_ms") or 0) <= 0:
            continue
        label = _leftover_runtime_label(leftover_ms=leftover)
        items.append(
            _feed_item(
                row,
                in_library=True,
                card_kind="unfinished",
                leftover_label=label,
                leftover_ms=leftover,
                why=label,
                watch_state="partial",
                play_rating_key=str(row["rating_key"] or ""),
            )
        )

    for row in show_rows:
        leftover_eps = _row_int(row, "unwatched_episode_count") or 0
        if leftover_eps <= 0:
            continue
        leftover_ms = _leftover_ms_from_row(row)
        label = _leftover_runtime_label(
            leftover_ms=leftover_ms,
            leftover_episodes=leftover_eps,
        )
        items.append(
            _feed_item(
                row,
                in_library=True,
                card_kind="unfinished",
                leftover_label=label,
                leftover_ms=leftover_ms,
                leftover_episodes=leftover_eps,
                why=label,
                watch_state="partial",
                play_rating_key=str(row["rating_key"] or ""),
            )
        )

    def _unfinished_sort(item: Mapping[str, Any]) -> tuple[int, str]:
        leftover_ms = int(item.get("leftover_ms") or 0)
        leftover_eps = int(item.get("leftover_episodes") or 0)
        # Finishable leftover first (smaller remaining), then title.
        remaining = leftover_ms if leftover_ms > 0 else leftover_eps * 45 * 60_000
        return (remaining if remaining > 0 else 10**12, str(item.get("title") or "").casefold())

    items.sort(key=_unfinished_sort)
    items = items[:capped]
    note = None
    if not items:
        note = (
            "Nothing leftover to finish right now — leftover runtime lives here, "
            "not titles idle for two months."
        )
    return {
        "feed": "unfinished",
        "idle_days": window,
        "items": items,
        "total": len(items),
        "limit": capped,
        "note": note,
    }


def feed_afterglow(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    days: int = AFTERGLOW_DEFAULT_DAYS,
    user_id: Optional[str] = None,
    preset_id: Optional[str] = None,
    curator_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Post-watch review afterglow using the existing persona review dialogue.

    Recently finished titles, plus near-complete sittings (≥85%), that the
    household has not already reviewed. Idle unfinished leftovers stay off
    this rail (Unfinished / Revisit These).
    """
    from projectionist.persona.presets import build_review_dialogue

    capped = _cap_limit(limit)
    window = _cap_days(days, default=AFTERGLOW_DEFAULT_DAYS)
    cutoff = int(time.time()) - window * 86400
    resolved_preset, resolved_name = _feed_persona(db)
    if preset_id is not None:
        resolved_preset = preset_id
    if curator_name:
        resolved_name = curator_name
    reviewed = _reviewed_rating_keys(db, user_id=user_id)
    candidates: List[tuple[Mapping[str, Any], float, str]] = []
    with db.connect() as conn:
        movie_rows = conn.execute(
            """
            SELECT *
            FROM library_items
            WHERE media_type = 'movie'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND COALESCE(last_viewed_at, 0) >= ?
              AND plex_user_rating_stars IS NULL
            ORDER BY COALESCE(last_viewed_at, 0) DESC, title ASC
            LIMIT ?
            """,
            (cutoff, max(capped * 4, 32)),
        ).fetchall()
        show_rows = conn.execute(
            """
            SELECT *
            FROM library_items
            WHERE media_type = 'show'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND total_episode_count > 0
              AND unwatched_episode_count = 0
              AND COALESCE(last_viewed_at, last_episode_watched_at, 0) >= ?
              AND plex_user_rating_stars IS NULL
            ORDER BY COALESCE(last_viewed_at, last_episode_watched_at, 0) DESC, title ASC
            LIMIT ?
            """,
            (cutoff, max(capped * 2, 16)),
        ).fetchall()

    for row in movie_rows:
        key = str(row["rating_key"] or "")
        if not key or key in reviewed:
            continue
        view_count = _row_int(row, "view_count") or 0
        completion = _completion_pct_from_row(row)
        finished = view_count > 0
        near = completion is not None and completion >= AFTERGLOW_NEAR_COMPLETE_PCT
        if not finished and not near:
            continue
        pct = 100.0 if finished and (completion is None or completion >= 99) else float(completion or 100.0)
        candidates.append((row, pct, "near_complete"))

    for row in show_rows:
        key = str(row["rating_key"] or "")
        if not key or key in reviewed:
            continue
        candidates.append((row, 100.0, "near_complete"))

    items: List[Dict[str, Any]] = []
    for row, pct, template_key in candidates[:capped]:
        dialogue = build_review_dialogue(
            resolved_preset,
            template_key,
            curator_name=resolved_name,
            title=str(row["title"] or ""),
            media_type=str(row["media_type"] or "movie"),
            rating_key=str(row["rating_key"] or "") or None,
            completion_pct=pct,
        )
        opener = str(dialogue.get("opener") or "")
        items.append(
            _feed_item(
                row,
                in_library=True,
                card_kind="afterglow",
                why=opener,
                afterglow_opener=opener,
                afterglow_questions=list(dialogue.get("questions") or []),
                review_dialogue=dialogue,
                dialogue_band=dialogue.get("dialogue_band"),
                template_key=template_key,
                completion_pct=pct,
                watch_state="watched" if pct >= 99 else "partial",
            )
        )

    note = None
    if not items:
        note = (
            "No recent finishes waiting for a take — watch something, then "
            "come back while it's still warm."
        )
    return {
        "feed": "afterglow",
        "days": window,
        "items": items,
        "total": len(items),
        "limit": capped,
        "dialogue_band": items[0]["dialogue_band"] if items else None,
        "note": note,
    }


def _runtime_minutes_from_row(row: Mapping[str, Any]) -> Optional[int]:
    runtime = _row_int(row, "runtime_minutes")
    if runtime and runtime > 0:
        return runtime
    duration = _duration_ms_from_row(row)
    if duration and duration > 0:
        return max(1, int(round(duration / 60_000)))
    return None


def _row_genres(row: Mapping[str, Any]) -> List[str]:
    keys = row.keys() if hasattr(row, "keys") else []
    if "genres" not in keys:
        return []
    return _json_list(row["genres"])


def _is_comfort_title(row: Mapping[str, Any]) -> bool:
    genres = [str(genre).casefold() for genre in _row_genres(row)]
    return any(
        any(needle in genre for needle in COMFORT_GENRE_NEEDLES) for genre in genres
    )


def _is_unwatched_movie(row: Mapping[str, Any]) -> bool:
    if str(row["media_type"] or "") != "movie":
        return False
    if (_row_int(row, "view_count") or 0) > 0:
        return False
    return (_row_int(row, "view_offset_ms") or 0) <= 0


def _tonight_excluded_rating_keys(db: Database) -> set[str]:
    """Rating keys that belong on afterglow, unfinished, or revisit — not tonight."""
    now = int(time.time())
    unfinished_cutoff = now - REVISIT_IDLE_DAYS * 86400
    afterglow_cutoff = now - AFTERGLOW_DEFAULT_DAYS * 86400
    keys: set[str] = set()
    with db.connect() as conn:
        for row in conn.execute(
            """
            SELECT rating_key, view_offset_ms, duration_ms, runtime_minutes
            FROM library_items
            WHERE media_type = 'movie'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND view_offset_ms IS NOT NULL AND view_offset_ms > 0
              AND COALESCE(last_viewed_at, 0) >= ?
            """,
            (unfinished_cutoff,),
        ).fetchall():
            completion = _completion_pct_from_row(row)
            if completion is not None and completion >= AFTERGLOW_NEAR_COMPLETE_PCT:
                continue
            keys.add(str(row["rating_key"]))
        for row in conn.execute(
            """
            SELECT rating_key
            FROM library_items
            WHERE media_type = 'show'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND total_episode_count > 0
              AND unwatched_episode_count > 0
              AND unwatched_episode_count < total_episode_count
              AND COALESCE(last_viewed_at, last_episode_watched_at, 0) >= ?
            """,
            (unfinished_cutoff,),
        ).fetchall():
            keys.add(str(row["rating_key"]))
        for row in conn.execute(
            """
            SELECT *
            FROM library_items
            WHERE media_type = 'movie'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND COALESCE(last_viewed_at, 0) >= ?
            """,
            (afterglow_cutoff,),
        ).fetchall():
            view_count = _row_int(row, "view_count") or 0
            completion = _completion_pct_from_row(row)
            finished = view_count > 0
            near = completion is not None and completion >= AFTERGLOW_NEAR_COMPLETE_PCT
            if finished or near:
                keys.add(str(row["rating_key"]))
        for row in conn.execute(
            """
            SELECT rating_key
            FROM library_items
            WHERE media_type = 'show'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND total_episode_count > 0
              AND unwatched_episode_count = 0
              AND COALESCE(last_viewed_at, last_episode_watched_at, 0) >= ?
            """,
            (afterglow_cutoff,),
        ).fetchall():
            keys.add(str(row["rating_key"]))
        for row in conn.execute(
            """
            SELECT rating_key
            FROM library_items
            WHERE media_type = 'show'
              AND rating_key IS NOT NULL AND rating_key != ''
              AND total_episode_count > 0
              AND unwatched_episode_count > 0
              AND unwatched_episode_count < total_episode_count
              AND COALESCE(last_viewed_at, last_episode_watched_at) IS NOT NULL
              AND COALESCE(last_viewed_at, last_episode_watched_at) > 0
              AND COALESCE(last_viewed_at, last_episode_watched_at) < ?
            """,
            (unfinished_cutoff,),
        ).fetchall():
            keys.add(str(row["rating_key"]))
    return keys


def _tonight_why(*, seat: str, genres: Sequence[str], runtime_minutes: Optional[int]) -> str:
    runtime = f"{runtime_minutes}m" if runtime_minutes else "under 2h"
    if seat == "comfort":
        comfort = next(
            (
                genre
                for genre in genres
                if any(needle in str(genre).casefold() for needle in COMFORT_GENRE_NEEDLES)
            ),
            "comfort",
        )
        return f"Comfort · {comfort} · {runtime}"
    return f"Unwatched · {runtime}"


def feed_tonight_table(
    db: Database,
    *,
    limit: int = TONIGHT_TABLE_LIMIT,
) -> Dict[str, Any]:
    """Three-seat tonight table: two unwatched under 2h, one comfort.

    Distinct from Afterglow (recent finish / near-complete), Unfinished
    (leftover playhead inside 60 days), and Revisit These (60-day idle).
    """
    capped = min(
        _cap_limit(limit, default=TONIGHT_TABLE_LIMIT, max_limit=TONIGHT_TABLE_LIMIT),
        TONIGHT_TABLE_LIMIT,
    )
    excluded = _tonight_excluded_rating_keys(db)
    unwatched_need = min(TONIGHT_TABLE_UNWATCHED_SEATS, capped)
    comfort_need = min(TONIGHT_TABLE_COMFORT_SEATS, max(0, capped - unwatched_need))
    if capped < TONIGHT_TABLE_LIMIT:
        unwatched_need = min(unwatched_need, max(0, capped - comfort_need))
    candidates: List[Mapping[str, Any]] = []
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM library_items
            WHERE media_type = 'movie'
              AND rating_key IS NOT NULL AND rating_key != ''
            ORDER BY COALESCE(vote_average, 0) DESC, title ASC
            LIMIT 120
            """
        ).fetchall()
    for row in rows:
        runtime = _runtime_minutes_from_row(row)
        if runtime is None or runtime > TONIGHT_MAX_RUNTIME_MINUTES:
            continue
        key = str(row["rating_key"] or "")
        if not key or key in excluded:
            continue
        candidates.append(row)

    seated_keys: set[str] = set()
    items: List[Dict[str, Any]] = []

    def _append_seat(row: Mapping[str, Any], seat: str) -> None:
        key = str(row["rating_key"] or "")
        if not key or key in seated_keys:
            return
        runtime = _runtime_minutes_from_row(row)
        genres = _row_genres(row)
        seated_keys.add(key)
        items.append(
            _feed_item(
                row,
                in_library=True,
                card_kind="tonight-table",
                table_seat=seat,
                why=_tonight_why(seat=seat, genres=genres, runtime_minutes=runtime),
                runtime_minutes=runtime,
                watch_state=(
                    "unwatched"
                    if seat == "unwatched" or (_row_int(row, "view_count") or 0) <= 0
                    else "watched"
                ),
                play_rating_key=key,
            )
        )

    for row in candidates:
        if len([item for item in items if item.get("table_seat") == "unwatched"]) >= unwatched_need:
            break
        if _is_unwatched_movie(row):
            _append_seat(row, "unwatched")

    comfort_rows = [row for row in candidates if _is_comfort_title(row)]
    comfort_rows.sort(
        key=lambda row: (
            0 if (_row_int(row, "view_count") or 0) > 0 else 1,
            -(float(row["vote_average"]) if row["vote_average"] is not None else 0.0),
            str(row["title"] or "").casefold(),
        )
    )
    for row in comfort_rows:
        if len([item for item in items if item.get("table_seat") == "comfort"]) >= comfort_need:
            break
        _append_seat(row, "comfort")

    items = items[:capped]
    note = None
    if not items:
        note = (
            "No finishable under-two-hour seats right now — tonight's table "
            "is two unwatched and one comfort, not leftover or afterglow."
        )
    return {
        "feed": "tonight-table",
        "items": items,
        "total": len(items),
        "limit": capped,
        "seats": {
            "unwatched": TONIGHT_TABLE_UNWATCHED_SEATS,
            "comfort": TONIGHT_TABLE_COMFORT_SEATS,
            "max_runtime_minutes": TONIGHT_MAX_RUNTIME_MINUTES,
        },
        "note": note,
    }


def feed_for_you(
    db: Database,
    *,
    limit: int = DEFAULT_FEED_LIMIT,
    user_id: Optional[str] = None,
    multi_user_enabled: bool = False,
    youth_max_rating: Optional[str] = None,
) -> Dict[str, Any]:
    """Explore For you — unwatched titles with named household ``watched_bridge`` whys.

    Reuses the shared ``watched_bridge`` builder (same refusal rules as inbox
    nudges / whispers / member newsletter). Empty means no named link yet —
    never cosine-only filler. Youth max skips adult seeds and over-ceiling
    peers; empty is success.
    """
    from projectionist.notifications.recommendation_reasons import list_linked_unwatched

    capped = _cap_limit(limit)
    raw = list_linked_unwatched(
        db,
        limit=capped,
        user_id=user_id,
        multi_user_enabled=multi_user_enabled,
        youth_max_rating=youth_max_rating,
    )
    items: List[Dict[str, Any]] = []
    for pick in raw:
        if not isinstance(pick, dict):
            continue
        item = dict(pick)
        why = str(item.get("why") or item.get("recommendation_reason") or "").strip()
        if why:
            item["why"] = why
            item["recommendation_reason"] = why
        if item.get("rating_key") or item.get("id") is not None:
            item["in_library"] = True
        items.append(item)
    note = None
    if not items:
        note = (
            "No named link to something you finished yet. "
            "Finish a title, or give the household a bit more time to learn links."
        )
    return {
        "feed": "for-you",
        "items": items,
        "total": len(items),
        "limit": capped,
        "note": note,
        "mode": "watched_bridge",
        "empty": not items,
    }


def feed_pick_for_me(
    db: Database,
    *,
    limit: int = 8,
    user_id: Optional[str] = None,
    multi_user_enabled: bool = False,
    youth_max_rating: Optional[str] = None,
    filler_items: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Youth Pick for me — XC-01 sentence when a youth-safe bridge exists, else no why."""
    from projectionist.notifications.recommendation_reasons import list_linked_unwatched

    capped = _cap_limit(limit, default=8)
    named = list_linked_unwatched(
        db,
        limit=capped,
        user_id=user_id,
        multi_user_enabled=multi_user_enabled,
        youth_max_rating=youth_max_rating,
    )
    random.shuffle(named)
    items: List[Dict[str, Any]] = []
    seen: set[int] = set()
    for pick in named:
        if not isinstance(pick, dict):
            continue
        item = dict(pick)
        explanation = item.get("explanation") if isinstance(item.get("explanation"), dict) else None
        sentence = str((explanation or {}).get("sentence") or item.get("why") or "").strip()
        if explanation and sentence:
            item["why"] = sentence
            item["recommendation_reason"] = sentence
            item["explanation"] = explanation
        else:
            item["why"] = None
            item.pop("recommendation_reason", None)
            item["explanation"] = None
        item["in_library"] = True
        try:
            seen.add(int(item["id"]))
        except (TypeError, ValueError, KeyError):
            pass
        items.append(item)
        if len(items) >= capped:
            break
    if len(items) < capped:
        from projectionist.youth.rating_gate import content_rating_allowed

        for raw in filler_items or []:
            if not isinstance(raw, Mapping):
                continue
            if youth_max_rating and not content_rating_allowed(
                raw.get("content_rating"), max_rating=youth_max_rating
            ):
                continue
            try:
                item_id = int(raw.get("id") or 0)
            except (TypeError, ValueError):
                item_id = 0
            if item_id and item_id in seen:
                continue
            filler = dict(raw)
            filler.pop("why", None)
            filler.pop("recommendation_reason", None)
            filler.pop("explanation", None)
            filler["in_library"] = True
            if item_id:
                seen.add(item_id)
            items.append(filler)
            if len(items) >= capped:
                break
    return {
        "feed": "pick-for-me",
        "title": "Pick for me",
        "items": items,
        "total": len(items),
        "limit": capped,
        "total_matched": len(items),
        "live_station": None,
    }
