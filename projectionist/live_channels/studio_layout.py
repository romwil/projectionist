"""Between programmes: station IDs, mid-programme breaks and each channel's filler.

An airing's ``layout`` says how its wall-clock time splits up:

* ``ident_ms``: a station ID card (logo, name, number, up next) before the programme;
* ``breaks``: mid-programme breaks, each at a point in the file (``at_ms``) and
  lasting ``len_ms``, filled from the channel's filler.

The airing's ``ends_at_ms`` already includes both, so the guide shows one row per
programme. :func:`position` turns "this much wall-clock into the airing" into what
should be on screen. Pure: nothing here reads or writes the store.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

IDENT_MS = 5_000
# Station IDs "every hour" skip a programme that starts within this long of the last ID.
IDENT_HOURLY_GAP_MS = 55 * 60 * 1000
BREAK_STYLES = ("none", "light", "classic")
# style -> (minutes of programme per break, break length, most breaks, shortest programme with one)
_BREAK_RULES: Dict[str, tuple[int, int, int, int]] = {
    "light": (30, 60_000, 3, 20),
    "classic": (9, 120_000, 8, 8),
}
# No break this close to the start or the end of a programme.
_EDGE_MS = 3 * 60 * 1000
FILLER_MODES = ("clips", "card")


def station_id_rule(rules: Mapping[str, Any]) -> Dict[str, Any]:
    raw = rules.get("station_ids") if isinstance(rules, Mapping) else None
    if not isinstance(raw, Mapping):
        return {"enabled": False, "every": "programme"}
    every = str(raw.get("every") or "programme")
    return {
        "enabled": bool(raw.get("enabled", True)),
        "every": every if every in {"programme", "hour"} else "programme",
    }


def break_style(rules: Mapping[str, Any]) -> str:
    style = str((rules or {}).get("breaks") or "none")
    return style if style in BREAK_STYLES else "none"


def filler_rule(rules: Mapping[str, Any]) -> Dict[str, Any]:
    """The channel's filler: ``mode`` clips or card, which folders (None = all), trailers or not."""
    raw = rules.get("filler") if isinstance(rules, Mapping) else None
    if not isinstance(raw, Mapping):
        return {"mode": "clips", "folders": None, "trailers": False}
    mode = str(raw.get("mode") or "clips")
    folders = raw.get("folders")
    return {
        "mode": mode if mode in FILLER_MODES else "clips",
        "folders": [str(f) for f in folders] if isinstance(folders, list) else None,
        "trailers": bool(raw.get("trailers")),
    }


def break_points(
    duration_ms: int, style: str, *, intro_end_ms: Optional[int] = None
) -> List[Dict[str, int]]:
    """Where a programme breaks, as points in the file. Evenly spaced; the first snaps to
    the end of the intro when the title has an intro marker in its first third."""
    rule = _BREAK_RULES.get(style)
    duration = int(duration_ms or 0)
    if rule is None or duration <= 2 * _EDGE_MS:
        return []
    every_min, length, most, shortest_min = rule
    minutes = duration / 60_000
    if minutes < shortest_min:
        return []
    count = max(1, min(most, int(minutes // every_min)))
    points = [int(duration * (i + 1) / (count + 1)) for i in range(count)]
    if intro_end_ms and _EDGE_MS <= int(intro_end_ms) <= duration // 3:
        points[0] = int(intro_end_ms)
        if count > 1:
            rest = duration - points[0]
            points[1:] = [points[0] + int(rest * (i + 1) / count) for i in range(count - 1)]
    points = [p for p in points if _EDGE_MS <= p <= duration - _EDGE_MS]
    # Whole seconds: players seek to them.
    return [{"at_ms": (p // 1000) * 1000, "len_ms": length} for p in sorted(set(points))]


def make_layout(
    duration_ms: int,
    *,
    ident: bool,
    style: str,
    intro_end_ms: Optional[int] = None,
) -> Dict[str, Any]:
    layout: Dict[str, Any] = {}
    if ident:
        layout["ident_ms"] = IDENT_MS
    breaks = break_points(duration_ms, style, intro_end_ms=intro_end_ms)
    if breaks:
        layout["breaks"] = breaks
    return layout


def extra_ms(layout: Optional[Mapping[str, Any]]) -> int:
    """Wall-clock the layout adds to the programme's own running time."""
    if not layout:
        return 0
    total = int(layout.get("ident_ms") or 0)
    for item in layout.get("breaks") or []:
        total += int(item.get("len_ms") or 0)
    return total


def loads(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, Mapping):
        return dict(raw)
    try:
        value = json.loads(str(raw or "") or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def dumps(layout: Optional[Mapping[str, Any]]) -> str:
    return json.dumps(dict(layout or {}), separators=(",", ":"), sort_keys=True)


def position(layout: Optional[Mapping[str, Any]], elapsed_ms: int) -> Dict[str, Any]:
    """What is on screen ``elapsed_ms`` of wall-clock into an airing.

    Returns ``part`` (ident, break or content) and ``until_ms`` (wall-clock into the
    airing when that part ends; None for the last content part). Content also has
    ``offset_ms`` (where to seek in the file); a break has ``index``.
    """
    at = max(0, int(elapsed_ms))
    ident = int((layout or {}).get("ident_ms") or 0)
    if at < ident:
        return {"part": "ident", "until_ms": ident}
    wall = ident
    file_pos = 0
    for index, item in enumerate(
        sorted((layout or {}).get("breaks") or [], key=lambda b: int(b["at_ms"]))
    ):
        point, length = int(item["at_ms"]), int(item["len_ms"])
        content_end = wall + (point - file_pos)
        if at < content_end:
            return {"part": "content", "offset_ms": file_pos + (at - wall), "until_ms": content_end}
        if at < content_end + length:
            return {"part": "break", "index": index, "until_ms": content_end + length}
        wall = content_end + length
        file_pos = point
    return {"part": "content", "offset_ms": file_pos + (at - wall), "until_ms": None}


def describe(layout: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """A summary for owners and clients: ident, break count and minutes."""
    breaks: Sequence[Mapping[str, Any]] = (layout or {}).get("breaks") or []
    return {
        "ident": bool((layout or {}).get("ident_ms")),
        "breaks": len(breaks),
        "break_ms": sum(int(b.get("len_ms") or 0) for b in breaks),
    }
