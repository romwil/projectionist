"""Live Studio programme: materialise airings from a channel's pool, blocks and rules.

``build_programme`` fills the next 14 days (``live_airings``). A rebuild keeps
everything that starts before ``now + 6 h`` and every pinned airing, rewinds the
source cursors to the first airing it drops, and rewrites the rest, so members
never see the next six hours change under them.

The planner (:func:`plan`) is pure: it takes sources with resolved pools, the
cursor state and the time range, and returns airings plus the new cursor state.
``preview`` runs it without writing.
"""

from __future__ import annotations

import copy
import logging
import random
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from projectionist.live_channels import studio_layout
from projectionist.live_channels import studio_store as store
from projectionist.live_channels.filler import QUARTER_HOUR_MS, gap_to_next_quarter_hour_ms
from projectionist.live_channels.studio_sources import resolve_source_pool, show_key_for

logger = logging.getLogger(__name__)

HOUR_MS = 3600 * 1000
DAY_MS = 24 * HOUR_MS
FREEZE_MS = 6 * HOUR_MS
HORIZON_DAYS = 14
HISTORY_MS = DAY_MS
ORDERS = ("in_order", "rotate", "shuffle", "newest_first")
_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_SHUFFLE_PEEK = 12
_HELD_CAP = 40
_INF = float("inf")


def floor_quarter(ms: int) -> int:
    return int(ms) - int(ms) % QUARTER_HOUR_MS


def local_tz() -> tzinfo:
    tz = datetime.now().astimezone().tzinfo
    assert tz is not None
    return tz


# ── Sources and drawers ────────────────────────────────────────────────────


@dataclass
class Source:
    id: str
    label: str
    weight: int
    order: str
    rules: Dict[str, Any]
    pool: List[Dict[str, Any]]


def _ordered_pool(pool: Sequence[Mapping[str, Any]], sequence: Sequence[str]) -> List[Dict[str, Any]]:
    """Pool in ``sequence`` order (an imported cycle), then anything new in pool order."""
    if not sequence:
        return [dict(p) for p in pool]
    remaining: Dict[str, List[Dict[str, Any]]] = {}
    for program in pool:
        remaining.setdefault(str(program["plex_rating_key"]), []).append(dict(program))
    ordered: List[Dict[str, Any]] = []
    used: Dict[str, int] = {}
    by_key = {str(p["plex_rating_key"]): dict(p) for p in pool}
    for key in sequence:
        key = str(key)
        if key not in by_key:
            continue
        ordered.append(dict(by_key[key]))
        used[key] = used.get(key, 0) + 1
    for program in pool:
        key = str(program["plex_rating_key"])
        if used.get(key):
            continue
        ordered.append(dict(program))
    return ordered


def _ep_tuple(program: Mapping[str, Any]) -> Tuple[int, int]:
    try:
        season = int(program.get("season") or 0)
    except (TypeError, ValueError):
        season = 0
    try:
        episode = int(program.get("episode") or 0)
    except (TypeError, ValueError):
        episode = 0
    return season, episode


class Drawer:
    """Draws a source's next titles under its order rule; state is ``{show_key: dict}``."""

    def __init__(self, source: Source, state: Optional[Mapping[str, Mapping[str, Any]]] = None):
        self.source = source
        self.state: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in (state or {}).items()}
        sequence = [str(k) for k in (source.rules.get("sequence") or [])]
        pool = list(source.pool)
        if source.order == "newest_first":
            pool.sort(
                key=lambda p: (
                    str(p.get("added_at") or ""),
                    int(p.get("year") or 0),
                ),
                reverse=True,
            )
        self.seq = _ordered_pool(pool, sequence)
        self.by_key = {str(p["plex_rating_key"]): p for p in self.seq}
        self._units: Optional[List[Tuple[str, List[Dict[str, Any]]]]] = None

    # Shared helpers
    def _head(self) -> Dict[str, Any]:
        return self.state.setdefault("", {})

    def _snapshot(self, keys: Iterable[str]) -> Dict[str, Any]:
        return {k: (copy.deepcopy(self.state[k]) if k in self.state else None) for k in keys}

    def empty(self) -> bool:
        return not self.seq

    # Rotate units: one per show (in first-seen order) and one per movie.
    def units(self) -> List[Tuple[str, List[Dict[str, Any]]]]:
        if self._units is None:
            units: List[Tuple[str, List[Dict[str, Any]]]] = []
            index: Dict[str, int] = {}
            for program in self.seq:
                skey = show_key_for(program)
                ukey = f"s:{skey}" if skey else f"m:{program['plex_rating_key']}"
                if ukey not in index:
                    index[ukey] = len(units)
                    units.append((ukey, []))
                units[index[ukey]][1].append(program)
            self._units = units
        return self._units

    def _next_episode_in(self, show_key: str, episodes: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        cursor = self.state.get(show_key) or {}
        if cursor.get("next_season") is None:
            return dict(episodes[0])
        target = (int(cursor.get("next_season") or 0), int(cursor.get("next_episode") or 0))
        for episode in episodes:
            if _ep_tuple(episode) >= target:
                return dict(episode)
        return dict(episodes[0])

    def _deck(self, gen: int) -> List[str]:
        keys = [str(p["plex_rating_key"]) for p in self.seq]
        if self.source.rules.get("reshuffle") is False:
            return keys
        if gen == 0 and self.source.rules.get("sequence"):
            return keys
        rng = random.Random(f"{self.source.id}:{gen}")
        deck = list(keys)
        rng.shuffle(deck)
        return deck

    def candidates(self, limit: int = 1, avoid: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
        if not self.seq:
            return []
        order = self.source.order
        if order in {"in_order", "newest_first"}:
            pos = int(self._head().get("pos") or 0) % len(self.seq)
            return [dict(self.seq[pos])]
        if order == "rotate":
            units = self.units()
            u = int(self._head().get("unit") or 0) % len(units)
            ukey, programs = units[u]
            if ukey.startswith("s:"):
                return [self._next_episode_in(ukey[2:], programs)]
            return [dict(programs[0])]
        # shuffle
        head = self._head()
        gen = int(head.get("gen") or 0)
        pos = int(head.get("pos") or 0)
        upcoming = [k for k in head.get("held") or [] if k in self.by_key]
        deck = self._deck(gen)
        upcoming.extend(deck[pos:])
        if len(upcoming) < limit:
            upcoming.extend(self._deck(gen + 1))
        seen: Set[str] = set()
        picked: List[Dict[str, Any]] = []
        fallback: List[Dict[str, Any]] = []
        for key in upcoming:
            if key in seen or key not in self.by_key:
                continue
            seen.add(key)
            program = dict(self.by_key[key])
            if avoid and key in avoid:
                fallback.append(program)
            else:
                picked.append(program)
            if len(picked) >= limit:
                break
        if not picked:
            picked = fallback[:limit]
        return picked

    def take(self, program: Mapping[str, Any]) -> Dict[str, Any]:
        """Advance past ``program``; returns the touched state as it was before."""
        key = str(program["plex_rating_key"])
        skey = show_key_for(program)
        touched = {""} | ({skey} if skey else set())
        before = self._snapshot(touched)
        head = self._head()
        order = self.source.order
        if order in {"in_order", "newest_first"}:
            pos = int(head.get("pos") or 0) % max(1, len(self.seq))
            head["pos"] = (pos + 1) % max(1, len(self.seq))
        elif order == "rotate":
            units = self.units()
            head["unit"] = (int(head.get("unit") or 0) + 1) % max(1, len(units))
        else:
            held = [k for k in head.get("held") or [] if k in self.by_key]
            if key in held:
                held.remove(key)
            else:
                gen = int(head.get("gen") or 0)
                pos = int(head.get("pos") or 0)
                deck = self._deck(gen)
                index = None
                for i in range(pos, len(deck)):
                    if deck[i] == key:
                        index = i
                        break
                if index is None:
                    held.extend(deck[pos:])
                    gen += 1
                    pos = 0
                    deck = self._deck(gen)
                    index = deck.index(key) if key in deck else 0
                held.extend(deck[pos:index])
                pos = index + 1
                if pos >= len(deck):
                    gen += 1
                    pos = 0
                head["gen"] = gen
                head["pos"] = pos
            head["held"] = held[-_HELD_CAP:]
        if skey:
            season, episode = _ep_tuple(program)
            self.state[skey] = {"next_season": season, "next_episode": episode + 1}
        return before


# ── Blocks, takeovers and segments ─────────────────────────────────────────


@dataclass
class Window:
    start: int
    end: int
    priority: int
    block_id: str
    pattern: str
    source_ids: List[str]
    label: str = ""
    feature_source_id: str = ""


def _local_ms(day: date, minute: int, tz: tzinfo) -> int:
    """Wall-clock ``minute`` of ``day`` in ``tz`` as epoch ms (1440 = next midnight)."""
    if minute >= 1440:
        day = day + timedelta(days=1)
        minute = 0
    stamp = datetime(day.year, day.month, day.day, minute // 60, minute % 60, tzinfo=tz)
    return int(stamp.timestamp() * 1000)


def block_windows(
    blocks: Sequence[Mapping[str, Any]],
    takeovers: Sequence[Mapping[str, Any]],
    start_ms: int,
    end_ms: int,
    tz: tzinfo,
) -> List[Window]:
    windows: List[Window] = []
    for special in takeovers:
        payload = special.get("payload") if isinstance(special.get("payload"), Mapping) else {}
        windows.append(
            Window(
                start=int(special["starts_at_ms"]),
                end=int(special["ends_at_ms"]),
                priority=-1,
                block_id=f"special:{special['id']}",
                pattern=str(payload.get("pattern") or "mix"),
                source_ids=[str(s) for s in payload.get("source_ids") or []],
                label=str(payload.get("title") or "Special"),
            )
        )
    if blocks:
        first = datetime.fromtimestamp(start_ms / 1000, tz).date() - timedelta(days=1)
        last = datetime.fromtimestamp(end_ms / 1000, tz).date() + timedelta(days=1)
        day = first
        while day <= last:
            weekday = day.weekday()
            for position, block in enumerate(blocks):
                days = str(block.get("days") or store.DAYS_ALL).ljust(7, "0")
                if days[weekday] != "1":
                    continue
                s_min = int(block.get("start_min") or 0)
                e_min = int(block.get("end_min") or 0)
                ws = _local_ms(day, s_min, tz)
                if e_min > s_min:
                    we = _local_ms(day, e_min, tz)
                else:
                    we = _local_ms(day + timedelta(days=1), e_min, tz)
                windows.append(
                    Window(
                        start=ws,
                        end=we,
                        priority=position,
                        block_id=str(block.get("id") or ""),
                        pattern=str(block.get("pattern") or "mix"),
                        source_ids=[str(s) for s in block.get("source_ids") or []],
                        label=str(block.get("label") or ""),
                        feature_source_id=str(block.get("feature_source_id") or ""),
                    )
                )
            day += timedelta(days=1)
    return windows


class Segments:
    def __init__(self, windows: Sequence[Window]):
        self.windows = sorted(windows, key=lambda w: (w.priority, w.start))
        bounds = {w.start for w in windows} | {w.end for w in windows}
        self.bounds = sorted(bounds)

    def active(self, t: int) -> Optional[Window]:
        for window in self.windows:
            if window.start <= t < window.end:
                return window
        return None

    def until(self, t: int) -> float:
        """First moment after ``t`` where the active window changes (inf when never)."""
        current = self.active(t)
        for bound in self.bounds:
            if bound <= t:
                continue
            if self.active(bound) is not current:
                return bound
        return _INF


# ── The planner ────────────────────────────────────────────────────────────


@dataclass
class PlanResult:
    airings: List[Dict[str, Any]] = field(default_factory=list)
    cursors: Dict[str, Dict[str, Dict[str, Any]]] = field(default_factory=dict)


def _why(window: Optional[Window], source: Source, program: Mapping[str, Any], *, feature: bool, tz: tzinfo, at_ms: int) -> str:
    if feature:
        day = _DAY_NAMES[datetime.fromtimestamp(at_ms / 1000, tz).weekday()]
        return f"{day} feature"
    if window is not None and window.pattern == "marathon":
        return f"{source.label or 'Marathon'} marathon"
    show = str(program.get("show_title") or "").strip()
    if show and source.order in {"in_order", "rotate"}:
        return f"Next episode of {show}"
    if source.order == "newest_first":
        return f"Newest in {source.label}" if source.label else "Newest first"
    if source.order == "in_order":
        return f"Next in {source.label}" if source.label else "Next in order"
    return f"From {source.label}" if source.label else "From the pool"


def plan(
    *,
    channel_id: str,
    sources: Sequence[Source],
    cursors: Mapping[str, Mapping[str, Mapping[str, Any]]],
    start_ms: int,
    end_ms: int,
    blocks: Sequence[Mapping[str, Any]] = (),
    takeovers: Sequence[Mapping[str, Any]] = (),
    pins: Sequence[Mapping[str, Any]] = (),
    recent: Optional[Mapping[str, int]] = None,
    no_repeat_ms: int = 0,
    pad_cap_ms: int = 15 * 60 * 1000,
    tz: Optional[tzinfo] = None,
    station_ids: Optional[Mapping[str, Any]] = None,
    breaks: str = "none",
    intro_end_for: Optional[Callable[[str], Optional[int]]] = None,
    last_ident_ms: Optional[int] = None,
) -> PlanResult:
    """Fill ``[start_ms, end_ms)`` with airings. Pure: nothing is read or written.

    ``station_ids`` and ``breaks`` give each content airing a layout (a station ID
    before it, breaks inside it); its ``ends_at_ms`` includes them.
    """
    zone = tz or local_tz()
    ident_rule = dict(station_ids or {})
    ident_state = {"last": last_ident_ms}

    def layout_for(program: Mapping[str, Any], at: int) -> Dict[str, Any]:
        ident = bool(ident_rule.get("enabled"))
        if ident and ident_rule.get("every") == "hour" and ident_state["last"] is not None:
            ident = at - int(ident_state["last"]) >= studio_layout.IDENT_HOURLY_GAP_MS
        intro = intro_end_for(str(program["plex_rating_key"])) if intro_end_for and breaks != "none" else None
        return studio_layout.make_layout(int(program["duration_ms"]), ident=ident, style=breaks, intro_end_ms=intro)

    drawers = {s.id: Drawer(s, cursors.get(s.id)) for s in sources}
    usable = [s for s in sources if not drawers[s.id].empty()]
    segments = Segments(block_windows(blocks, takeovers, start_ms, end_ms, zone))
    pin_list = sorted(
        (p for p in pins if int(p["ends_at_ms"]) > start_ms),
        key=lambda p: int(p["starts_at_ms"]),
    )
    last_aired: Dict[str, int] = dict(recent or {})
    wrr: Dict[str, int] = {s.id: 0 for s in usable}
    pairs_state: Dict[str, Any] = {"source": "", "count": 0, "window": None}
    features_done: Set[Tuple[str, int]] = set()
    out: List[Dict[str, Any]] = []
    t = int(start_ms)

    def add_flex(start: int, stop: int, window: Optional[Window]) -> None:
        if stop <= start:
            return
        if out and out[-1]["kind"] == "flex" and int(out[-1]["ends_at_ms"]) == start:
            out[-1]["ends_at_ms"] = stop
            return
        out.append(
            {
                "id": store.new_id(),
                "channel_id": channel_id,
                "starts_at_ms": start,
                "ends_at_ms": stop,
                "kind": "flex",
                "block_id": window.block_id if window else None,
                "why": "",
            }
        )

    def eligible(window: Optional[Window]) -> List[Source]:
        if window is not None and window.source_ids:
            chosen = [s for s in usable if s.id in window.source_ids]
            if chosen:
                return chosen
        # A takeover-only source (a holiday's lineup) airs only where a takeover names it.
        return [s for s in usable if not s.rules.get("takeover_only")]

    def wrr_order(pool: Sequence[Source]) -> List[Source]:
        """Smooth weighted round-robin: the pick first, then the rest by weight."""
        if not pool:
            return []
        total = sum(max(1, s.weight) for s in pool)
        for s in pool:
            wrr[s.id] = wrr.get(s.id, 0) + max(1, s.weight)
        pick = max(pool, key=lambda s: (wrr[s.id], s.weight))
        wrr[pick.id] -= total
        rest = sorted((s for s in pool if s is not pick), key=lambda s: -s.weight)
        return [pick] + rest

    guard = 0
    while t < end_ms and usable and guard < 200_000:
        guard += 1
        # Pins first: skip over one that has started; it bounds the next placement otherwise.
        while pin_list and int(pin_list[0]["starts_at_ms"]) <= t:
            t = max(t, int(pin_list.pop(0)["ends_at_ms"]))
        if t >= end_ms:
            break
        window = segments.active(t)
        boundary = segments.until(t)
        if pin_list:
            boundary = min(boundary, int(pin_list[0]["starts_at_ms"]))
        pool = eligible(window)
        pattern = window.pattern if window is not None else "mix"

        def _avoid(source: Source) -> Set[str]:
            # A source's own "don't repeat" window wins over the channel's.
            days = source.rules.get("no_repeat_days") if isinstance(source.rules, Mapping) else None
            window = no_repeat_ms if days is None else int(float(days) * DAY_MS)
            return {k for k, at in last_aired.items() if window and t - at < window}

        feature = False
        ordered: List[Source]
        if pattern == "feature" and window is not None and (window.block_id, window.start) not in features_done:
            feature = True
            ordered = sorted(pool, key=lambda s: -s.weight)
            lead = next((s for s in usable if s.id == window.feature_source_id), None)
            if lead is not None:
                ordered = [lead] + [s for s in ordered if s is not lead]
        elif pattern == "marathon":
            ordered = pool[:1]
        elif pattern == "pairs":
            key = (window.block_id, window.start) if window else None
            if pairs_state["window"] != key:
                pairs_state.update(source="", count=0, window=key)
            current = next((s for s in pool if s.id == pairs_state["source"]), None)
            if current is not None and pairs_state["count"] < 2:
                ordered = [current] + [s for s in pool if s is not current]
            else:
                others = [s for s in pool if s is not current] or pool
                ordered = wrr_order(others)
                if current is not None and current not in ordered:
                    ordered.append(current)
        else:
            ordered = wrr_order(pool)

        chosen: Optional[Tuple[Source, Dict[str, Any], Dict[str, Any]]] = None
        for source in ordered:
            limit = _SHUFFLE_PEEK if source.order == "shuffle" else 1
            for program in drawers[source.id].candidates(limit, _avoid(source)):
                if feature and str(program.get("media_type") or "") != "movie":
                    continue
                layout = layout_for(program, t)
                if t + int(program["duration_ms"]) + studio_layout.extra_ms(layout) <= boundary:
                    chosen = (source, program, layout)
                    break
            if chosen:
                break
        if chosen is None and feature:
            features_done.add((window.block_id, window.start))  # type: ignore[union-attr]
            continue
        if chosen is None:
            if boundary == _INF:
                break
            add_flex(t, int(boundary), window)
            t = int(boundary)
            continue
        source, program, layout = chosen
        if layout.get("ident_ms"):
            ident_state["last"] = t
        if feature and window is not None:
            features_done.add((window.block_id, window.start))
        if pattern == "pairs":
            if pairs_state["source"] == source.id:
                pairs_state["count"] += 1
            else:
                pairs_state.update(source=source.id, count=1)
        before = drawers[source.id].take(program)
        stop = t + int(program["duration_ms"]) + studio_layout.extra_ms(layout)
        key = str(program["plex_rating_key"])
        out.append(
            {
                "id": store.new_id(),
                "channel_id": channel_id,
                "starts_at_ms": t,
                "ends_at_ms": stop,
                "kind": "content",
                "rating_key": key,
                "title": program.get("title") or "",
                "show_title": program.get("show_title") or "",
                "season": program.get("season"),
                "episode": program.get("episode"),
                "media_type": program.get("media_type") or ("episode" if program.get("show_title") else "movie"),
                "content_rating": program.get("content_rating") or "",
                "year": program.get("year"),
                "summary": program.get("overview") or "",
                "source_id": source.id,
                "block_id": window.block_id if window else None,
                "pinned": 0,
                "why": _why(window, source, program, feature=feature, tz=zone, at_ms=t),
                "show_key": show_key_for(program),
                "cursor_json": {"source": source.id, "before": before},
                "layout_json": layout,
            }
        )
        last_aired[key] = t
        t = stop
        gap = gap_to_next_quarter_hour_ms(t)
        if pad_cap_ms > 0 and 0 < gap <= pad_cap_ms:
            pad_end = min(t + gap, boundary)
            add_flex(t, int(pad_end), window)
            t = int(pad_end)
    return PlanResult(airings=out, cursors={sid: d.state for sid, d in drawers.items()})


# ── Loading a channel and (re)building its programme ───────────────────────


def _rule(channel_rules: Mapping[str, Any], source_rules: Mapping[str, Any], key: str, default: Any) -> Any:
    if key in source_rules and source_rules[key] is not None:
        return source_rules[key]
    if key in channel_rules and channel_rules[key] is not None:
        return channel_rules[key]
    return default


def _watched_recently(conn: sqlite3.Connection, days: int, now_ms: int) -> Set[str]:
    if days <= 0:
        return set()
    try:
        rows = conn.execute(
            "SELECT rating_key, last_viewed_at FROM user_title_progress WHERE completed = 1"
        ).fetchall()
    except sqlite3.Error:
        return set()
    cutoff_s = now_ms / 1000 - days * 86400
    out: Set[str] = set()
    for row in rows:
        seen = float(row[1] or 0)
        if seen > 1e11:
            seen /= 1000.0
        if seen >= cutoff_s:
            out.add(str(row[0]))
    return out


def load_sources(
    conn: sqlite3.Connection,
    channel: Mapping[str, Any],
    *,
    settings: Any = None,
    db: Any = None,
    now_ms: Optional[int] = None,
    source_rows: Optional[Sequence[Mapping[str, Any]]] = None,
) -> List[Source]:
    """Resolve each source's pool under the channel's rules."""
    channel_rules = channel.get("rules") if isinstance(channel.get("rules"), Mapping) else {}
    rows = list(source_rows) if source_rows is not None else store.list_sources(conn, str(channel["id"]))
    watched_days = int(channel_rules.get("skip_watched_days") or 0)
    watched = _watched_recently(conn, watched_days, int(now_ms or time.time() * 1000))
    sources: List[Source] = []
    for row in rows:
        rules = dict(row.get("rules") or {})
        pool = resolve_source_pool(
            row,
            settings=settings,
            db=db,
            channel_name=str(channel.get("name") or ""),
            youth_safe=bool(channel.get("youth_safe")),
            youth_max_rating=str(_rule(channel_rules, rules, "youth_max_rating", "") or "") or None,
        )
        if watched:
            fresh = [p for p in pool if str(p["plex_rating_key"]) not in watched]
            pool = fresh or pool
        order = str(_rule(channel_rules, rules, "order", "shuffle") or "shuffle")
        if order not in ORDERS:
            order = "shuffle"
        sources.append(
            Source(
                id=str(row["id"]),
                label=str(row.get("label") or ""),
                weight=max(1, int(row.get("weight") or 2)),
                order=order,
                rules=rules,
                pool=pool,
            )
        )
    return sources


def pad_cap_for(channel: Mapping[str, Any], settings: Any = None) -> int:
    rules = channel.get("rules") if isinstance(channel.get("rules"), Mapping) else {}
    if rules.get("pad_max_ms") is not None:
        return max(0, int(rules["pad_max_ms"]))
    from projectionist.live_channels.publish_programming import pad_flex_max_ms

    return pad_flex_max_ms(settings)


def _rewind(
    cursors: Dict[str, Dict[str, Dict[str, Any]]],
    dropped: Sequence[Mapping[str, Any]],
) -> None:
    """Put each source's cursor back to where it stood before the earliest dropped airing."""
    for airing in sorted(dropped, key=lambda a: int(a["starts_at_ms"]), reverse=True):
        info = store.loads(airing.get("cursor_json"), {})
        source_id = str(info.get("source") or "")
        before = info.get("before") if isinstance(info.get("before"), Mapping) else None
        if not source_id or before is None:
            continue
        states = cursors.setdefault(source_id, {})
        for show_key, state in before.items():
            if state is None:
                states.pop(show_key, None)
            else:
                states[show_key] = dict(state)


def _recent_keys(airings: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    recent: Dict[str, int] = {}
    for airing in airings:
        if airing.get("kind") == "flex" or not airing.get("rating_key"):
            continue
        recent[str(airing["rating_key"])] = int(airing["starts_at_ms"])
    return recent


@dataclass
class Draft:
    """Everything the planner needs for one channel, loaded from the store."""

    channel: Dict[str, Any]
    sources: List[Source]
    blocks: List[Dict[str, Any]]
    takeovers: List[Dict[str, Any]]
    cursors: Dict[str, Dict[str, Dict[str, Any]]]
    airings: List[Dict[str, Any]]
    intro_end_for: Optional[Callable[[str], Optional[int]]] = None


def intro_ends(conn: sqlite3.Connection) -> Callable[[str], Optional[int]]:
    """Look up an episode's intro end (ms) from the cached Plex markers, once per key."""
    cache: Dict[str, Optional[int]] = {}

    def lookup(rating_key: str) -> Optional[int]:
        if rating_key in cache:
            return cache[rating_key]
        value: Optional[int] = None
        try:
            row = conn.execute(
                "SELECT markers_json FROM library_episodes WHERE rating_key = ?", (rating_key,)
            ).fetchone()
        except sqlite3.Error:
            row = None
        if row is not None and row[0]:
            intro = studio_layout.loads(row[0]).get("intro")
            if isinstance(intro, Mapping) and intro.get("end_ms") is not None:
                try:
                    value = int(intro["end_ms"])
                except (TypeError, ValueError):
                    value = None
        cache[rating_key] = value
        return value

    return lookup


def load_draft(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    settings: Any = None,
    db: Any = None,
    now_ms: int,
    edits: Optional[Mapping[str, Any]] = None,
) -> Optional[Draft]:
    channel = store.get_channel(conn, channel_id)
    if channel is None:
        return None
    edits = edits or {}
    if isinstance(edits.get("channel"), Mapping):
        patch = dict(edits["channel"])
        if isinstance(patch.get("rules"), Mapping):
            channel["rules"] = {**channel.get("rules", {}), **patch.pop("rules")}
        channel.update(patch)
    source_rows = store.list_sources(conn, channel_id)
    if isinstance(edits.get("sources"), list):
        source_rows = [dict(s, id=str(s.get("id") or f"draft-{i}")) for i, s in enumerate(edits["sources"])]
    blocks = store.list_blocks(conn, channel_id)
    if isinstance(edits.get("blocks"), list):
        blocks = [dict(b, id=str(b.get("id") or f"draft-block-{i}")) for i, b in enumerate(edits["blocks"])]
    specials = store.list_specials(conn, channel_id)
    takeovers = [s for s in specials if s.get("kind") == "takeover"]
    sources = load_sources(conn, channel, settings=settings, db=db, now_ms=now_ms, source_rows=source_rows)
    return Draft(
        channel=channel,
        sources=sources,
        blocks=blocks,
        takeovers=takeovers,
        cursors=store.load_cursors(conn, channel_id),
        airings=store.all_airings(conn, channel_id),
        intro_end_for=intro_ends(conn),
    )


def _run(
    draft: Draft,
    *,
    now_ms: int,
    rebuild_from_ms: int,
    horizon_end_ms: int,
    start_ms: Optional[int],
    settings: Any,
    tz: Optional[tzinfo],
) -> Tuple[PlanResult, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Dict[str, Dict[str, Any]]]]:
    channel = draft.channel
    airings = [a for a in draft.airings if int(a["ends_at_ms"]) >= now_ms - HISTORY_MS or a.get("pinned")]
    kept = [a for a in airings if int(a["starts_at_ms"]) < rebuild_from_ms or a.get("pinned")]
    kept_ids = {str(a["id"]) for a in kept}
    dropped = [a for a in airings if str(a["id"]) not in kept_ids]
    cursors = copy.deepcopy(draft.cursors)
    _rewind(cursors, dropped)
    flowing = [a for a in kept if not a.get("pinned") and int(a["starts_at_ms"]) < rebuild_from_ms]
    last_end = max((int(a["ends_at_ms"]) for a in flowing), default=0)
    if last_end > now_ms:
        t0 = last_end
    elif start_ms is not None:
        t0 = max(int(start_ms), last_end)
    else:
        # Nothing on now (a new channel, or a programme that ran out): start this quarter hour.
        t0 = max(floor_quarter(now_ms), last_end)
    rules = channel.get("rules") if isinstance(channel.get("rules"), Mapping) else {}
    no_repeat_ms = int(float(rules.get("no_repeat_days") or 0) * DAY_MS)
    pins = [a for a in kept if a.get("pinned")]
    idents = [int(a["starts_at_ms"]) for a in flowing if studio_layout.loads(a.get("layout_json")).get("ident_ms")]
    result = plan(
        channel_id=str(channel["id"]),
        sources=draft.sources,
        cursors=cursors,
        start_ms=t0,
        end_ms=horizon_end_ms,
        blocks=draft.blocks,
        takeovers=draft.takeovers,
        pins=pins,
        recent=_recent_keys(kept),
        no_repeat_ms=no_repeat_ms,
        pad_cap_ms=pad_cap_for(channel, settings),
        tz=tz,
        station_ids=studio_layout.station_id_rule(rules),
        breaks=studio_layout.break_style(rules),
        intro_end_for=draft.intro_end_for,
        last_ident_ms=max(idents) if idents else None,
    )
    return result, kept, dropped, cursors


def build_programme(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    settings: Any = None,
    db: Any = None,
    now_ms: Optional[int] = None,
    horizon_days: int = HORIZON_DAYS,
    rebuild_from_ms: Optional[int] = None,
    start_ms: Optional[int] = None,
    tz: Optional[tzinfo] = None,
) -> Dict[str, Any]:
    """(Re)build one channel's programme to ``now + horizon_days``.

    Keeps airings that start before ``rebuild_from_ms`` (default ``now + 6 h``)
    and every pinned airing; the cursors rewind to the first airing dropped.
    An airing deleted before the call keeps its draw (a skipped title is not
    drawn again).
    """
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    freeze = int(rebuild_from_ms) if rebuild_from_ms is not None else now + FREEZE_MS
    draft = load_draft(conn, channel_id, settings=settings, db=db, now_ms=now)
    if draft is None:
        return {"ok": False, "reason": "not_found"}
    result, kept, dropped, _ = _run(
        draft,
        now_ms=now,
        rebuild_from_ms=freeze,
        horizon_end_ms=now + int(horizon_days) * DAY_MS,
        start_ms=start_ms,
        settings=settings,
        tz=tz,
    )
    store.prune_airings_before(conn, channel_id, now - HISTORY_MS)
    store.delete_airings(conn, [str(a["id"]) for a in dropped])
    store.insert_airings(conn, result.airings)
    store.save_cursors(conn, channel_id, result.cursors)
    store.update_channel(conn, channel_id, {"programme_built_at": time.time()})
    return {
        "ok": True,
        "channel_id": channel_id,
        "kept": len(kept),
        "added": len(result.airings),
        "dropped": len(dropped),
        "until_ms": max((int(a["ends_at_ms"]) for a in result.airings), default=0),
        "empty_pool": not any(s.pool for s in draft.sources),
    }


def preview(
    conn: sqlite3.Connection,
    channel_id: str,
    edits: Optional[Mapping[str, Any]] = None,
    *,
    settings: Any = None,
    db: Any = None,
    now_ms: Optional[int] = None,
    hours: int = 24,
    tz: Optional[tzinfo] = None,
) -> Optional[List[Dict[str, Any]]]:
    """The first ``hours`` after now for unsaved ``edits`` (channel/sources/blocks). Writes nothing."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    draft = load_draft(conn, channel_id, settings=settings, db=db, now_ms=now, edits=edits)
    if draft is None:
        return None
    if isinstance((edits or {}).get("sources"), list):
        # Draft sources are new ids: start their cursors fresh.
        draft.cursors = {}
    result, kept, _dropped, _ = _run(
        draft,
        now_ms=now,
        rebuild_from_ms=now,
        horizon_end_ms=now + hours * HOUR_MS,
        start_ms=None,
        settings=settings,
        tz=tz,
    )
    end = now + hours * HOUR_MS
    rows = [a for a in kept if int(a["ends_at_ms"]) > now and int(a["starts_at_ms"]) < end]
    rows.extend(a for a in result.airings if int(a["starts_at_ms"]) < end)
    rows.sort(key=lambda a: int(a["starts_at_ms"]))
    return [public_airing(a) for a in rows]


# ── Owner edits on single airings ──────────────────────────────────────────


class AiringError(ValueError):
    pass


def _program_for_key(sources: Sequence[Source], rating_key: str) -> Optional[Dict[str, Any]]:
    for source in sources:
        for program in source.pool:
            if str(program["plex_rating_key"]) == rating_key:
                return dict(program, _source_id=source.id)
    return None


def _program_from_library(settings: Any, db: Any, rating_key: str) -> Optional[Dict[str, Any]]:
    from projectionist.live_channels.curator_channel import (
        _explicit_rating_key_programs,
        _library_connection,
    )

    with _library_connection(settings, db=db) as conn:
        if conn is None:
            return None
        programs = _explicit_rating_key_programs(conn, [rating_key], "both")
    for program in programs:
        if str(program["plex_rating_key"]) == rating_key:
            return dict(program)
    return None


def _library_title_matches(settings: Any, db: Any, query: str, limit: int) -> List[Dict[str, Any]]:
    """Movies whose title matches ``query`` (for "Pick any title…")."""
    from projectionist.live_channels.curator_channel import _library_connection, _movie_program_from_row

    out: List[Dict[str, Any]] = []
    with _library_connection(settings, db=db) as conn:
        if conn is None:
            return out
        rows = conn.execute(
            """
            SELECT * FROM library_items
            WHERE media_type = 'movie' AND rating_key IS NOT NULL AND rating_key != '' AND title LIKE ?
            ORDER BY title LIMIT ?
            """,
            (f"%{query}%", int(limit)),
        ).fetchall()
        for row in rows:
            program = _movie_program_from_row(row)
            if program:
                out.append(program)
    return out


def swap_options(
    conn: sqlite3.Connection,
    channel_id: str,
    airing_id: str,
    *,
    query: str = "",
    limit: int = 12,
    settings: Any = None,
    db: Any = None,
    now_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Titles that could take an airing's slot: its own source's first, then (with ``query``) any title.

    Each option says when it would end, how it fits against the original, and whether a repeat rule
    blocks it (``blocked`` with a plain reason such as "aired 6 h earlier").
    """
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    airing = store.get_airing(conn, channel_id, airing_id)
    if airing is None:
        raise AiringError("No such airing.")
    if airing.get("kind") == "flex":
        raise AiringError("Filler can't be swapped.")
    channel = store.get_channel(conn, channel_id) or {"id": channel_id}
    sources = load_sources(conn, channel, settings=settings, db=db, now_ms=now)
    start = int(airing["starts_at_ms"])
    original_ms = int(airing["ends_at_ms"]) - start
    own = next((s for s in sources if s.id == airing.get("source_id")), None)
    rules = channel.get("rules") if isinstance(channel.get("rules"), Mapping) else {}
    days = (own.rules.get("no_repeat_days") if own is not None else None)
    if days is None:
        days = rules.get("no_repeat_days") or 0
    window_ms = int(float(days) * DAY_MS)
    nearby = store.airings_between(conn, channel_id, start - 7 * DAY_MS, start + 7 * DAY_MS)
    aired: Dict[str, List[int]] = {}
    for other in nearby:
        if other["id"] == airing_id or other.get("kind") == "flex":
            continue
        aired.setdefault(str(other.get("rating_key") or ""), []).append(int(other["starts_at_ms"]))

    needle = query.strip().lower()
    pools: List[Tuple[Optional[Source], Sequence[Mapping[str, Any]]]] = []
    if own is not None:
        pools.append((own, own.pool))
    if needle:
        pools += [(s, s.pool) for s in sources if s is not own]
        pools.append((None, _library_title_matches(settings, db, query.strip(), limit)))

    options: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for source, pool in pools:
        for program in pool:
            key = str(program.get("plex_rating_key") or "")
            if not key or key in seen:
                continue
            title = str(program.get("title") or "")
            show = str(program.get("show_title") or "")
            if needle and needle not in title.lower() and needle not in show.lower():
                continue
            seen.add(key)
            duration = int(program.get("duration_ms") or 0)
            if duration <= 0:
                continue
            blocked = ""
            nearest = min((abs(start - at) for at in aired.get(key, [])), default=None)
            if nearest is not None and window_ms and nearest < window_ms:
                hours = max(1, round(nearest / HOUR_MS))
                before = any(at < start and start - at == nearest for at in aired.get(key, []))
                blocked = f"aired {hours} h {'earlier' if before else 'later'}" if hours < 48 else (
                    f"aired {round(nearest / DAY_MS)} days {'earlier' if before else 'later'}"
                )
            options.append(
                {
                    "rating_key": key,
                    "title": title,
                    "show_title": show,
                    "season": program.get("season"),
                    "episode": program.get("episode"),
                    "year": program.get("year"),
                    "media_type": program.get("media_type") or "movie",
                    "duration_ms": duration,
                    "ends_at_ms": start + duration,
                    "delta_ms": duration - original_ms,
                    "source_id": source.id if source is not None else None,
                    "original": key == str(airing.get("rating_key") or ""),
                    "blocked": blocked,
                }
            )
    options.sort(key=lambda o: (not o["original"], bool(o["blocked"]), abs(int(o["delta_ms"]))))
    return {
        "airing_id": airing_id,
        "locked": start < now + FREEZE_MS,
        "options": options[: max(1, limit)],
    }


def _pinned_airing(channel_id: str, program: Mapping[str, Any], start: int, *, why: str, kind: str = "content", source_id: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": store.new_id(),
        "channel_id": channel_id,
        "starts_at_ms": int(start),
        "ends_at_ms": int(start) + int(program["duration_ms"]),
        "kind": kind,
        "rating_key": str(program["plex_rating_key"]),
        "title": program.get("title") or "",
        "show_title": program.get("show_title") or "",
        "season": program.get("season"),
        "episode": program.get("episode"),
        "media_type": program.get("media_type") or "movie",
        "content_rating": program.get("content_rating") or "",
        "year": program.get("year"),
        "summary": program.get("overview") or "",
        "source_id": source_id if source_id is not None else program.get("_source_id"),
        "pinned": 1,
        "why": why,
        "show_key": show_key_for(program),
        "cursor_json": {},
    }


def edit_airing(
    conn: sqlite3.Connection,
    channel_id: str,
    airing_id: str,
    action: str,
    *,
    rating_key: str = "",
    settings: Any = None,
    db: Any = None,
    now_ms: Optional[int] = None,
    tz: Optional[tzinfo] = None,
) -> Dict[str, Any]:
    """``pin`` / ``unpin`` / ``skip`` / ``swap`` / ``air_next`` on one airing, then rebuild after it."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    airing = store.get_airing(conn, channel_id, airing_id)
    if airing is None:
        raise AiringError("No such airing.")
    if action in {"pin", "unpin"}:
        conn.execute(
            "UPDATE live_airings SET pinned = ? WHERE id = ?",
            (1 if action == "pin" else 0, airing_id),
        )
        return {"ok": True, "action": action}
    if airing.get("kind") == "flex":
        raise AiringError("Filler can't be skipped, swapped or moved.")
    start = int(airing["starts_at_ms"])
    if start < now + FREEZE_MS:
        # The guide people already saw stays true: the next 6 hours are locked.
        raise AiringError("The next 6 hours are locked. Pin it, or edit a later airing.")
    if action == "skip":
        if int(airing["ends_at_ms"]) <= now:
            raise AiringError("That airing is over.")
        # Deleted before the rebuild, so its draw still counts and the title isn't drawn again.
        conn.execute("DELETE FROM live_airings WHERE id = ?", (airing_id,))
        result = build_programme(
            conn, channel_id, settings=settings, db=db, now_ms=now, rebuild_from_ms=start, tz=tz
        )
        return {"ok": True, "action": action, "build": result}
    draft_sources = load_sources(conn, store.get_channel(conn, channel_id) or {"id": channel_id}, settings=settings, db=db, now_ms=now)
    if action == "swap":
        key = str(rating_key or "").strip()
        if not key:
            raise AiringError("Pick a title to swap in.")
        program = _program_for_key(draft_sources, key) or _program_from_library(settings, db, key)
        if program is None:
            raise AiringError("That title isn't in the library.")
        # The replaced airing is dropped by the rebuild, so its title comes back later.
        conn.execute("UPDATE live_airings SET pinned = 0 WHERE id = ?", (airing_id,))
        store.insert_airings(conn, [_pinned_airing(channel_id, program, start, why="Swapped in by the owner")])
        result = build_programme(conn, channel_id, settings=settings, db=db, now_ms=now, rebuild_from_ms=start, tz=tz)
        return {"ok": True, "action": action, "build": result}
    if action == "air_next":
        if start <= now:
            raise AiringError("That airing is already on.")
        nxt = conn.execute(
            """
            SELECT starts_at_ms FROM live_airings
            WHERE channel_id = ? AND starts_at_ms >= ? ORDER BY starts_at_ms LIMIT 1
            """,
            (channel_id, now + FREEZE_MS),
        ).fetchone()
        slot = int(nxt[0]) if nxt else start
        program = {
            "plex_rating_key": airing["rating_key"],
            "title": airing["title"],
            "show_title": airing["show_title"],
            "season": airing["season"],
            "episode": airing["episode"],
            "media_type": airing["media_type"],
            "content_rating": airing["content_rating"],
            "year": airing["year"],
            "overview": airing["summary"],
            "duration_ms": int(airing["ends_at_ms"]) - start,
        }
        moved = _pinned_airing(channel_id, program, slot, why="Airing next, by the owner", source_id=airing.get("source_id"))
        conn.execute("DELETE FROM live_airings WHERE id = ?", (airing_id,))
        store.insert_airings(conn, [moved])
        result = build_programme(conn, channel_id, settings=settings, db=db, now_ms=now, rebuild_from_ms=slot, tz=tz)
        return {"ok": True, "action": action, "build": result}
    raise AiringError("Unknown action.")


def rebuild_from_for(conn: sqlite3.Connection, channel_id: str, at_ms: int) -> int:
    """The start of whatever is airing at ``at_ms`` (so a rebuild from it leaves no overlap)."""
    current = store.airing_at(conn, channel_id, at_ms)
    if current is not None and not current.get("pinned"):
        return min(int(at_ms), int(current["starts_at_ms"]))
    return int(at_ms)


def add_special(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    kind: str,
    starts_at_ms: int,
    ends_at_ms: Optional[int],
    payload: Mapping[str, Any],
    notify: bool = False,
    settings: Any = None,
    db: Any = None,
    now_ms: Optional[int] = None,
    tz: Optional[tzinfo] = None,
) -> Dict[str, Any]:
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    start = int(starts_at_ms)
    if kind == "airing":
        key = str(payload.get("rating_key") or "").strip()
        program = _program_from_library(settings, db, key) if key else None
        if program is None:
            raise AiringError("That title isn't in the library.")
        end = start + int(program["duration_ms"])
        special_id = store.insert_special(
            conn, channel_id, starts_at_ms=start, ends_at_ms=end, kind=kind, payload=payload, notify=notify
        )
        rebuild_at = rebuild_from_for(conn, channel_id, start)
        store.insert_airings(
            conn,
            [
                _pinned_airing(
                    channel_id,
                    program,
                    start,
                    why=str(payload.get("why") or payload.get("title") or "Special"),
                    kind="special",
                    source_id=f"special:{special_id}",
                )
            ],
        )
    elif kind == "takeover":
        if ends_at_ms is None or int(ends_at_ms) <= start:
            raise AiringError("A takeover needs an end after its start.")
        special_id = store.insert_special(
            conn, channel_id, starts_at_ms=start, ends_at_ms=int(ends_at_ms), kind=kind, payload=payload, notify=notify
        )
        rebuild_at = rebuild_from_for(conn, channel_id, start)
    else:
        raise AiringError("Unknown special kind.")
    result = build_programme(conn, channel_id, settings=settings, db=db, now_ms=now, rebuild_from_ms=max(now, rebuild_at), tz=tz)
    return {"ok": True, "id": special_id, "build": result}


# ── Reading the programme (guide, on now, tune) ────────────────────────────


def public_airing(airing: Mapping[str, Any]) -> Dict[str, Any]:
    out = {k: airing.get(k) for k in store.AIRING_FIELDS if k not in {"cursor_json", "show_key", "channel_id", "layout_json"}}
    out["pinned"] = bool(out.get("pinned"))
    layout = studio_layout.loads(airing.get("layout_json"))
    if layout:
        out["layout"] = layout
    return out


def guide_rows(airings: Sequence[Mapping[str, Any]], *, flex_title: str) -> List[Dict[str, Any]]:
    """Airings in the shape ``native_schedule.guide_programs`` returns."""
    programs: List[Dict[str, Any]] = []
    for airing in airings:
        start_s = int(airing["starts_at_ms"]) / 1000.0
        stop_s = int(airing["ends_at_ms"]) / 1000.0
        duration_ms = int(airing["ends_at_ms"]) - int(airing["starts_at_ms"])
        if airing.get("kind") == "flex":
            programs.append(
                {"type": "flex", "title": flex_title, "start": start_s, "stop": stop_s, "duration": duration_ms}
            )
            continue
        show_title = str(airing.get("show_title") or "").strip()
        title = str(airing.get("title") or "").strip() or "Untitled"
        media_type = str(airing.get("media_type") or "").strip().lower()
        nested: Dict[str, Any] = {
            "type": media_type or ("episode" if show_title else "movie"),
            "title": title,
            "plexRatingKey": str(airing.get("rating_key") or ""),
            "externalKey": str(airing.get("rating_key") or ""),
            "contentRating": str(airing.get("content_rating") or ""),
            "summary": str(airing.get("summary") or ""),
            "year": airing.get("year"),
            "seasonNumber": airing.get("season"),
            "episodeNumber": airing.get("episode"),
        }
        if show_title:
            nested["show"] = {"title": show_title}
            nested["type"] = "episode"
        row = {
            "type": "content",
            "title": show_title or title,
            "start": start_s,
            "stop": stop_s,
            "duration": duration_ms,
            "program": nested,
        }
        if airing.get("why"):
            row["why"] = str(airing["why"])
        if airing.get("id"):
            row["airing_id"] = str(airing["id"])
        layout = studio_layout.loads(airing.get("layout_json"))
        if layout:
            row["layout"] = layout
        if airing.get("kind") == "special" or str(airing.get("block_id") or "").startswith("special:"):
            row["special"] = True
        programs.append(row)
    return programs


def read_guide_programs(
    conn: sqlite3.Connection, channel_id: str, *, start_ms: int, end_ms: int, flex_title: str
) -> List[Dict[str, Any]]:
    return guide_rows(store.airings_between(conn, channel_id, start_ms, end_ms), flex_title=flex_title)
