"""Antenna rows for the blended Live guide, and the merge with Projectionist stations.

Antenna rows use the station row shape (``id``, ``name``, ``number``, ``icon_url``,
``now``, ``next``, optional ``programs``) so the guide component and native
clients need no new code to list and tune them. Every row, from either source,
also carries ``number_display``, ``sort_key``, ``source`` and ``affiliate``.

Programmes come from ``ota_programs``: the channel's mapped provider, then the
station's own PSIP (``psip:<number>``, lowest priority). The first provider with
data for a slot wins. Where there is no
programme the row shows a ``Live broadcast`` bar, so a channel without a guide
still fills the grid and still plays.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from projectionist.live_ota import store

SOURCE_PROJECTIONIST = "projectionist"
SOURCE_OTA = "ota"
SOURCES = (SOURCE_PROJECTIONIST, SOURCE_OTA)
LIVE_BROADCAST = "Live broadcast"
UNNUMBERED = 99999


def parse_sources(raw: Optional[str]) -> Optional[List[str]]:
    """``?sources=projectionist,ota`` → list; empty or unknown-only → None (every ready source)."""
    if not raw:
        return None
    wanted = [part.strip() for part in str(raw).split(",") if part.strip() in SOURCES]
    return wanted or None


def decorate_station_rows(channels: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Add the blended-guide fields to Projectionist station rows (shape otherwise unchanged)."""
    out: List[Dict[str, Any]] = []
    for channel in channels:
        row = dict(channel)
        number = row.get("number")
        row.setdefault("source", SOURCE_PROJECTIONIST)
        row.setdefault("number_display", str(number) if isinstance(number, int) else None)
        row.setdefault("sort_key", [number if isinstance(number, int) else UNNUMBERED, 0])
        row.setdefault("affiliate", None)
        out.append(row)
    return out


def _program_rows(db, channel: Mapping[str, Any], *, start: float, end: float) -> List[Dict[str, Any]]:
    """Programmes overlapping [start, end) for one antenna channel, providers merged by priority."""
    from projectionist.live_ota.matching import channel_guide_ids
    from projectionist.live_ota.psip_store import psip_channel_id

    # Any provider's guide channel matched to this channel, the legacy single mapping,
    # and the station's own PSIP by broadcast number (lowest priority).
    pairs = channel_guide_ids(db, str(channel.get("id") or ""))
    ids = [psip_channel_id(str(channel.get("display_number") or ""))]
    if channel.get("guide_channel_id"):
        ids.insert(0, str(channel["guide_channel_id"]))
    clauses = [f"p.guide_channel_id IN ({','.join('?' for _ in ids)})"]
    params: List[Any] = list(ids)
    for provider_id, guide_id in pairs:
        clauses.append("(p.provider_id = ? AND p.guide_channel_id = ?)")
        params.extend([provider_id, guide_id])
    with db.connect() as conn:
        conn_rows = conn.execute(
            "SELECT p.*, COALESCE(g.priority, 1000) AS provider_priority FROM ota_programs p "
            "LEFT JOIN ota_guide_providers g ON g.id = p.provider_id "
            f"WHERE ({' OR '.join(clauses)}) AND p.stop > ? AND p.start < ? "
            "AND (g.enabled IS NULL OR g.enabled = 1) "
            "ORDER BY provider_priority, p.start",
            (*params, start, end),
        ).fetchall()
        rows = [dict(r) for r in conn_rows]
    chosen: List[Dict[str, Any]] = []
    for row in rows:
        if any(row["start"] < c["stop"] and c["start"] < row["stop"] for c in chosen):
            continue  # a higher-priority provider already covers this slot
        chosen.append(row)
    chosen.sort(key=lambda r: r["start"])
    return chosen


def art_path(row: Mapping[str, Any]) -> Optional[str]:
    """Same-origin URL for a programme's provider image (the server fetches and caches it)."""
    if not row.get("icon_url"):
        return None
    from urllib.parse import quote

    return (
        f"/api/live-ota/art/{quote(str(row['provider_id']), safe='')}"
        f"/{quote(str(row['guide_channel_id']), safe='')}/{int(float(row['start']))}"
    )


def _program(row: Mapping[str, Any], *, now: float) -> Optional[Dict[str, Any]]:
    from projectionist.live_channels.guide import _normalize_program

    item = _normalize_program(
        {"title": row["title"], "start": row["start"], "stop": row["stop"], "rating": row.get("rating") or None},
        now=now,
    )
    if item is None:
        return None
    item["episode_title"] = row.get("subtitle") or None
    item["overview"] = row.get("description") or None
    art = art_path(row) if row.get("provider_id") else None
    item["icon_url"] = art
    item["art_url"] = art
    item["episode_onscreen"] = row.get("episode_onscreen") or None
    item["is_new"] = bool(row.get("is_new"))
    item["is_live_broadcast"] = False
    return item


def _live_broadcast(start: float, stop: float, *, now: float) -> Dict[str, Any]:
    from projectionist.live_channels.guide import _normalize_program

    item = _normalize_program({"title": LIVE_BROADCAST, "start": start, "stop": stop}, now=now) or {}
    item["is_live_broadcast"] = True
    return item


def _fill_gaps(programs: List[Dict[str, Any]], *, start: float, end: float, now: float) -> List[Dict[str, Any]]:
    """Programmes plus ``Live broadcast`` bars in every gap across the window."""
    out: List[Dict[str, Any]] = []
    cursor = start
    for program in programs:
        p_start = float(program.get("start") or cursor)
        if p_start > cursor + 60:
            out.append(_live_broadcast(cursor, p_start, now=now))
        out.append(program)
        cursor = max(cursor, float(program.get("stop") or p_start))
    if cursor < end - 60:
        out.append(_live_broadcast(cursor, end, now=now))
    return out


def antenna_rows(
    db,
    *,
    now: Optional[float] = None,
    window_seconds: int = 3 * 3600,
    include_programs: bool = False,
    youth_max_rating: Optional[str] = None,
    youth_unrated_blocked: bool = False,
) -> List[Dict[str, Any]]:
    """One guide row per enabled, playable antenna channel."""
    ts = float(now if now is not None else time.time())
    start = ts - 1800 if include_programs else ts
    end = ts + max(3600, int(window_seconds))
    rows: List[Dict[str, Any]] = []
    for channel in store.list_channels(db, viewer=True):
        programs = [p for p in (_program(r, now=ts) for r in _program_rows(db, channel, start=start, end=end)) if p]
        filled = _fill_gaps(programs, start=start, end=end, now=ts)
        current = next((p for p in filled if p["start"] <= ts < p["stop"]), None)
        upcoming = next((p for p in filled if p["start"] > ts), None)
        sort_key = list(channel["sort_key"])
        row: Dict[str, Any] = {
            "id": channel["id"],
            "name": channel["name"],
            "number": sort_key[0] if sort_key[0] != UNNUMBERED else None,
            "number_display": channel["display_number"],
            "sort_key": sort_key,
            "source": SOURCE_OTA,
            "affiliate": channel.get("affiliate") or None,
            "callsign": channel.get("callsign") or None,
            "icon_url": channel.get("logo_url") or None,
            "now": current,
            "next": upcoming,
            "has_guide": bool(programs),
        }
        if include_programs:
            row["programs"] = filled
        rows.append(row)
    if youth_max_rating or youth_unrated_blocked:
        from projectionist.live_ota.youth import filter_rows

        rows = filter_rows(rows, max_rating=youth_max_rating, block_unrated=youth_unrated_blocked)
    return rows


def _order_key(order: str):
    def key(row: Mapping[str, Any]):
        sort_key = row.get("sort_key") or [UNNUMBERED, 0]
        is_ota = row.get("source") == SOURCE_OTA
        group = 0
        if order == "antenna_first":
            group = 0 if is_ota else 1
        elif order == "projectionist_first":
            group = 1 if is_ota else 0
        # On a tie, the station sorts before the antenna channel (station 6, then 6.1).
        return (group, sort_key[0], sort_key[1], 1 if is_ota else 0, str(row.get("name") or "").lower())

    return key


def merge_rows(
    station_rows: Sequence[Mapping[str, Any]],
    ota_rows: Sequence[Mapping[str, Any]],
    *,
    order: str = "by_number",
) -> List[Dict[str, Any]]:
    """Stations keep today's order when there are no antenna rows."""
    stations = decorate_station_rows(station_rows)
    if not ota_rows:
        return stations
    merged = stations + [dict(r) for r in ota_rows]
    merged.sort(key=_order_key(order))
    return merged


def number_clashes(station_rows: Sequence[Mapping[str, Any]], ota_rows: Sequence[Mapping[str, Any]]) -> List[str]:
    """Display numbers a station and an antenna channel share (Admin flags these)."""
    stations = {str(r.get("number")) for r in station_rows if r.get("number") is not None}
    return sorted({str(r.get("number_display")) for r in ota_rows if str(r.get("number_display")) in stations})
