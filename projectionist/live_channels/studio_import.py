"""Import today's Live lineup into Live Studio, and compare the two engines.

Each ``live_lineup.json`` channel and its ``settings.tunarr.station_meta``
recipe becomes one Live Studio channel (same id, number, name and icon) with
one source and no blocks (the implicit all-day Mix). The source keeps the
station's mode and filters; its cursor starts where the old loop is now, so the
switch-over doesn't jump. The JSON file is only read, so turning
``features.live_studio`` off is the rollback. Running the import again skips
channels it already has.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import tzinfo
from typing import Any, Dict, List, Mapping, Optional

from projectionist.live_channels import studio_store as store
from projectionist.live_channels.native_schedule import iter_slots, load_schedule
from projectionist.live_channels.programme import HOUR_MS, build_programme
from projectionist.live_channels.recipes import ProgrammingMode

logger = logging.getLogger(__name__)

IMPORTED_FROM = "live_lineup.json"


def _content_items(channel: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    out: List[Mapping[str, Any]] = []
    for item in channel.get("items") or []:
        if not isinstance(item, Mapping) or str(item.get("type") or "") == "flex":
            continue
        try:
            if int(item.get("duration_ms") or 0) <= 0:
                continue
        except (TypeError, ValueError):
            continue
        out.append(item)
    return out


def _source_kind(recipe: Any) -> str:
    source = str(getattr(recipe, "source", "") or "").strip().lower()
    if source == "show":
        return "show"
    cid = str(getattr(recipe, "collection_id", "") or "").strip()
    ctitle = str(getattr(recipe, "collection_title", "") or "").strip()
    if cid and not cid.isdigit():
        return "list"
    if cid or ctitle:
        return "collection"
    if getattr(recipe, "item_rating_keys", ()):
        return "items"
    return "filter"


def _source_ref(recipe: Any, kind: str) -> str:
    if kind == "show":
        keys = list(getattr(recipe, "item_rating_keys", ()) or ())
        hints = list(getattr(recipe, "item_hints", ()) or ())
        return str((keys or hints or [""])[0])
    if kind in {"list", "collection"}:
        return str(getattr(recipe, "collection_id", "") or getattr(recipe, "collection_title", "") or "")
    if kind == "filter":
        return str(getattr(recipe, "motif", "") or getattr(recipe, "cluster_tag", "") or "")
    return ""


def _source_label(recipe: Any, channel: Mapping[str, Any]) -> str:
    for value in (
        getattr(recipe, "collection_title", "") if recipe is not None else "",
        (list(getattr(recipe, "item_hints", ()) or ()) or [""])[0] if recipe is not None else "",
        channel.get("name"),
    ):
        text = str(value or "").strip()
        if text:
            return text
    return "Channel"


def _on_now_slots(channel: Mapping[str, Any], now_ms: int) -> tuple[List[tuple[Mapping[str, Any], int, int]], Optional[Mapping[str, Any]]]:
    """Old-loop slots from the one on now up to the next title, and that next title's item."""
    slots: List[tuple[Mapping[str, Any], int, int]] = []
    following: Optional[Mapping[str, Any]] = None
    for item, start, stop in iter_slots(channel, start_ms=now_ms, end_ms=now_ms + 48 * HOUR_MS):
        is_flex = str(item.get("type") or "") == "flex"
        if slots and not is_flex:
            following = item
            break
        slots.append((item, start, stop))
    return slots, following


def _slot_airing(channel_id: str, item: Mapping[str, Any], start: int, stop: int) -> Dict[str, Any]:
    if str(item.get("type") or "") == "flex":
        return {
            "channel_id": channel_id,
            "starts_at_ms": start,
            "ends_at_ms": stop,
            "kind": "flex",
            "why": "",
        }
    return {
        "channel_id": channel_id,
        "starts_at_ms": start,
        "ends_at_ms": stop,
        "kind": "content",
        "rating_key": str(item.get("plex_rating_key") or ""),
        "title": str(item.get("title") or ""),
        "show_title": str(item.get("show_title") or ""),
        "season": item.get("season"),
        "episode": item.get("episode"),
        "media_type": str(item.get("media_type") or ("episode" if item.get("show_title") else "movie")),
        "content_rating": str(item.get("content_rating") or ""),
        "year": item.get("year"),
        "summary": str(item.get("overview") or ""),
        "why": "On now",
    }


def import_channel(
    conn: sqlite3.Connection,
    settings: Any,
    channel: Mapping[str, Any],
    *,
    now_ms: int,
) -> Dict[str, Any]:
    """Create one Live Studio channel from a lineup channel. Returns what it did."""
    from projectionist.live_channels.publish import recipe_from_station_meta, station_meta_row

    cid = str(channel.get("id") or "").strip()
    name = str(channel.get("name") or "Channel").strip() or "Channel"
    if not cid:
        return {"id": "", "status": "skipped", "reason": "no_id"}
    if store.get_channel(conn, cid) is not None:
        return {"id": cid, "name": name, "status": "skipped", "reason": "already_imported"}
    try:
        number = int(channel.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    remapped_from = None
    if number <= 0 or store.number_taken(conn, number):
        remapped_from = number or None
        number = store.next_free_number(conn, number or 100)
    meta = station_meta_row(settings, cid)
    recipe = recipe_from_station_meta(settings, cid, name=name, number=number)
    holiday = str(channel.get("source") or "").strip().lower() == "holiday"
    contents = _content_items(channel)
    sequence = [str(item.get("plex_rating_key") or "") for item in contents]

    if holiday:
        kind, ref = "holiday", str(channel.get("holiday_id") or "")
        order = "in_order"
        source_rules: Dict[str, Any] = {"lineup_channel_id": cid}
    elif recipe is None:
        kind, ref = "items", ""
        order = "in_order"
        source_rules = {"snapshot": [dict(item) for item in contents]}
    else:
        kind = _source_kind(recipe)
        ref = _source_ref(recipe, kind)
        order = "in_order" if recipe.programming_mode == ProgrammingMode.SEQUENTIAL else "shuffle"
        source_rules = {"recipe": recipe.to_dict()}
    source_rules["order"] = order
    source_rules["sequence"] = sequence
    if order == "shuffle":
        # Today's shuffle is one shuffle at build time; keep that loop until the owner changes it.
        source_rules["reshuffle"] = False

    youth_safe = bool(meta.get("youth_safe")) or bool(getattr(recipe, "youth_safe", False))
    rules: Dict[str, Any] = {"order": order, "imported_from": IMPORTED_FROM}
    look = {"guide_flex_title": str(channel.get("guide_flex_title") or "")}
    if holiday and channel.get("holiday_id"):
        look["holiday_id"] = str(channel.get("holiday_id"))
    store.insert_channel(
        conn,
        channel_id=cid,
        number=number,
        name=name,
        icon_url=str(channel.get("icon_url") or meta.get("icon_url") or ""),
        youth_safe=youth_safe,
        rules=rules,
        look=look,
    )
    source_id = store.insert_source(
        conn,
        cid,
        kind=kind,
        ref=ref,
        label=_source_label(recipe, channel),
        weight=store.WEIGHTS["normal"],
        rules=source_rules,
        position=0,
    )

    slots, following = _on_now_slots(channel, now_ms)
    start_ms: Optional[int] = None
    if slots:
        store.insert_airings(conn, [_slot_airing(cid, item, s, e) for item, s, e in slots])
        start_ms = slots[-1][2]
    next_index = 0
    if following is not None:
        for index, item in enumerate(contents):
            if item is following:
                next_index = index
                break
    head = {"pos": next_index} if order == "in_order" else {"gen": 0, "pos": next_index, "held": []}
    store.save_cursors(conn, cid, {source_id: {"": head}})
    return {
        "id": cid,
        "name": name,
        "number": number,
        "remapped_from": remapped_from,
        "status": "imported",
        "source_kind": kind,
        "order": order,
        "start_ms": start_ms,
    }


def import_lineup(
    conn: sqlite3.Connection,
    settings: Any,
    *,
    db: Any = None,
    now_ms: Optional[int] = None,
    build: bool = True,
    tz: Optional[tzinfo] = None,
) -> Dict[str, Any]:
    """Import every lineup channel not yet in Live Studio, then build their programmes."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    doc = load_schedule(settings)
    channels = [ch for ch in (doc.get("channels") or {}).values() if isinstance(ch, Mapping)]
    channels.sort(key=lambda ch: (int(ch.get("number") or 0) if str(ch.get("number") or "").lstrip("-").isdigit() else 0, str(ch.get("name") or "")))
    report: Dict[str, Any] = {"imported": [], "skipped": [], "built": []}
    for channel in channels:
        outcome = import_channel(conn, settings, channel, now_ms=now)
        report["imported" if outcome["status"] == "imported" else "skipped"].append(outcome)
    if build:
        for outcome in report["imported"]:
            result = build_programme(
                conn,
                outcome["id"],
                settings=settings,
                db=db,
                now_ms=now,
                start_ms=outcome.get("start_ms"),
                tz=tz,
            )
            report["built"].append(result)
    return report


def parity_report(
    conn: sqlite3.Connection,
    settings: Any,
    channel_id: str,
    *,
    now_ms: Optional[int] = None,
    hours: int = 24,
) -> Dict[str, Any]:
    """Old loop vs Live Studio for the next ``hours``: titles in order, by rating key."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    end = now + hours * HOUR_MS
    doc = load_schedule(settings)
    channel = (doc.get("channels") or {}).get(channel_id)
    old: List[str] = []
    if isinstance(channel, Mapping):
        for item, _s, _e in iter_slots(channel, start_ms=now, end_ms=end):
            if str(item.get("type") or "") != "flex":
                old.append(str(item.get("plex_rating_key") or ""))
    new = [
        str(a["rating_key"])
        for a in store.airings_between(conn, channel_id, now, end)
        if a.get("kind") != "flex"
    ]
    first_mismatch = None
    for index, (a, b) in enumerate(zip(old, new)):
        if a != b:
            first_mismatch = index
            break
    # Quarter-hour padding can move the last title of the window across its edge.
    return {
        "channel_id": channel_id,
        "match": first_mismatch is None and abs(len(old) - len(new)) <= 1,
        "exact": first_mismatch is None and len(old) == len(new),
        "old_count": len(old),
        "new_count": len(new),
        "first_mismatch": first_mismatch,
        "old": old,
        "new": new,
    }
