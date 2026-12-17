"""Live Studio health: how well a channel's programme holds up, from its airings.

Pure functions over airing rows (``studio_store.AIRING_FIELDS``), so the Board,
the Look & health tab and tests all read the same numbers.

- **Thinnest day**: of the next 7 local days, the one with the least airtime
  of titles that didn't air in the 7 days before it. Under half a day of new
  airtime is "thin".
- **Repeats**: in the next 14 days, how many airings repeat a title already
  aired in that window, and the shortest gap between two airings of one title.
  A gap under 7 days is a "repeats" warning.
- **Runtime fit**: content's share of airtime (the rest is filler), and the
  filler minutes per hour.
- **Tonight**: the first programme starting 8 pm to 11 pm local time today
  (tomorrow once it's past 11 pm).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

HOUR_MS = 60 * 60 * 1000
DAY_MS = 24 * HOUR_MS
THIN_SHARE = 0.5
REPEAT_WARN_DAYS = 7.0
TONIGHT_FROM_MIN = 20 * 60
TONIGHT_TO_MIN = 23 * 60
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _content(airings: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    return [a for a in airings if a.get("kind") != "flex"]


def _key(airing: Mapping[str, Any]) -> str:
    return str(airing.get("rating_key") or airing.get("title") or "")


def _local_day_start(day: date, tz: tzinfo) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=tz).timestamp() * 1000)


def _overlap(airing: Mapping[str, Any], lo: int, hi: int) -> int:
    return max(0, min(int(airing["ends_at_ms"]), hi) - max(int(airing["starts_at_ms"]), lo))


def thinnest_day(
    airings: Sequence[Mapping[str, Any]], *, now_ms: int, tz: tzinfo, days: int = 7
) -> Optional[Dict[str, Any]]:
    """The next ``days`` full local days; the one with the least new-to-the-week airtime."""
    first = datetime.fromtimestamp(now_ms / 1000, tz).date() + timedelta(days=1)
    content = _content(airings)
    best: Optional[Dict[str, Any]] = None
    for offset in range(days):
        day = first + timedelta(days=offset)
        lo = _local_day_start(day, tz)
        hi = _local_day_start(day + timedelta(days=1), tz)
        if not any(int(a["starts_at_ms"]) < hi and int(a["ends_at_ms"]) > lo for a in airings):
            continue  # Not built that far; not a thin day.
        seen = {_key(a) for a in content if lo - 7 * DAY_MS <= int(a["starts_at_ms"]) < lo}
        new_ms = sum(_overlap(a, lo, hi) for a in content if _key(a) not in seen)
        if best is None or new_ms < best["new_ms"]:
            best = {"day": DAY_NAMES[day.weekday()], "date": day.isoformat(), "new_ms": new_ms, "day_ms": hi - lo}
    if best is not None:
        best["thin"] = best["new_ms"] < best["day_ms"] * THIN_SHARE
    return best


def repeat_stats(airings: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Repeats inside the window the airings cover."""
    content = sorted(_content(airings), key=lambda a: int(a["starts_at_ms"]))
    last: Dict[str, int] = {}
    repeated: set = set()
    repeats = 0
    min_gap: Optional[int] = None
    for airing in content:
        key = _key(airing)
        if not key:
            continue
        start = int(airing["starts_at_ms"])
        if key in last:
            repeats += 1
            repeated.add(key)
            gap = start - last[key]
            min_gap = gap if min_gap is None else min(min_gap, gap)
        last[key] = start
    total = len(content)
    return {
        "airings": total,
        "repeats": repeats,
        "repeat_rate": round(repeats / total, 3) if total else 0.0,
        "repeated_titles": len(repeated),
        "min_gap_days": round(min_gap / DAY_MS, 1) if min_gap is not None else None,
    }


def runtime_fit(airings: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    content_ms = sum(int(a["ends_at_ms"]) - int(a["starts_at_ms"]) for a in airings if a.get("kind") != "flex")
    flex_ms = sum(int(a["ends_at_ms"]) - int(a["starts_at_ms"]) for a in airings if a.get("kind") == "flex")
    total = content_ms + flex_ms
    return {
        "fit": round(content_ms / total, 3) if total else 0.0,
        "filler_min_per_hour": round((flex_ms / 60000) / (total / HOUR_MS), 1) if total else 0.0,
    }


def tonight(
    airings: Sequence[Mapping[str, Any]], *, now_ms: int, tz: tzinfo
) -> Optional[Mapping[str, Any]]:
    """The first programme starting between 8 and 11 pm tonight (tomorrow after 11 pm)."""
    local = datetime.fromtimestamp(now_ms / 1000, tz)
    day = local.date()
    if local.hour * 60 + local.minute >= TONIGHT_TO_MIN:
        day += timedelta(days=1)
    midnight = _local_day_start(day, tz)
    lo = midnight + TONIGHT_FROM_MIN * 60 * 1000
    hi = midnight + TONIGHT_TO_MIN * 60 * 1000
    for airing in sorted(_content(airings), key=lambda a: int(a["starts_at_ms"])):
        start = int(airing["starts_at_ms"])
        if lo <= start < hi:
            return airing
    return None


def channel_health(
    channel: Mapping[str, Any], airings: Sequence[Mapping[str, Any]], *, now_ms: int, tz: tzinfo
) -> Dict[str, Any]:
    """Verdict + numbers for one channel. ``airings`` cover about now-7d to now+14d."""
    ahead = [a for a in airings if int(a["ends_at_ms"]) > now_ms]
    week = [a for a in ahead if int(a["starts_at_ms"]) < now_ms + 7 * DAY_MS]
    fortnight = [a for a in ahead if int(a["starts_at_ms"]) < now_ms + 14 * DAY_MS]
    thin = thinnest_day(airings, now_ms=now_ms, tz=tz)
    repeats = repeat_stats(fortnight)
    fit = runtime_fit(week)
    name = str(channel.get("name") or "This channel")
    notes: List[Dict[str, str]] = []
    if not channel.get("enabled", True):
        state, label = "off", "Off air"
    elif not any(int(a["starts_at_ms"]) < now_ms + DAY_MS for a in ahead):
        state, label = "empty", "Not built"
        notes.append({"tone": "err", "text": f"{name} has nothing scheduled in the next 24 hours."})
    else:
        state, label = "ok", "Healthy"
        if thin and thin["thin"]:
            state, label = "warn", f"Thin {thin['day']}"
            notes.append({"tone": "warn", "text": f"{name} runs thin on {thin['day']}."})
        gap = repeats["min_gap_days"]
        if gap is not None and gap < REPEAT_WARN_DAYS:
            if state == "ok":
                state, label = "warn", "Repeats"
            days = max(1, round(gap))
            notes.append(
                {"tone": "warn", "text": f"{name} repeats titles in {days} {'day' if days == 1 else 'days'}."}
            )
    return {
        "state": state,
        "label": label,
        "notes": notes,
        "thinnest_day": thin,
        "repeats": repeats,
        "runtime": fit,
        "checked_at_ms": now_ms,
    }
