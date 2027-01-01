"""Live Studio · viewing insights: who watches a channel, when, and where they leave.

Every tune to a Live Studio programme is logged once per member and airing
(``live_tunes``, kept 90 days). The player retunes at each programme boundary,
so a member who stays for the next programme shows up on it within its first
minutes; one who doesn't has left.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

RETENTION_DAYS = 90
DAY_MS = 24 * 3600 * 1000
# A tune this soon after the next programme starts means the viewer stayed.
STAYED_WITHIN_MS = 10 * 60 * 1000
DAYPARTS = (
    ("morning", "Mornings", 5, 12),
    ("afternoon", "Afternoons", 12, 17),
    ("evening", "Evenings", 17, 22),
    ("late", "Late nights", 22, 29),  # 22:00 to 05:00
)
_MIN_FOR_DAYPART = 5


def record_tune(
    conn: sqlite3.Connection, *, channel_id: str, user_id: str, airing_id: str, at_ms: int
) -> None:
    """Log the first tune of a member to an airing (later tunes to it are retunes)."""
    if not (channel_id and user_id and airing_id):
        return
    conn.execute(
        "INSERT OR IGNORE INTO live_tunes (channel_id, user_id, airing_id, at_ms) VALUES (?, ?, ?, ?)",
        (channel_id, user_id, airing_id, int(at_ms)),
    )


def member_evenings(
    conn: sqlite3.Connection, user_id: str, *, year: int, tz: Optional[tzinfo] = None
) -> Tuple[int, Optional[str]]:
    """How many evenings a member watched Live in a year, and their most-tuned channel.

    Staying on a channel logs a tune per programme, so tunes are not evenings.
    An evening runs to 05:00, as in ``DAYPARTS``, and belongs to the year it began in,
    on the household's clock. Older tunes are pruned.
    """
    # A day wider on both sides than any time zone needs; the evening's own date decides.
    start_ms = int((datetime(year, 1, 1, tzinfo=timezone.utc) - timedelta(days=1)).timestamp() * 1000)
    end_ms = int((datetime(year + 1, 1, 1, tzinfo=timezone.utc) + timedelta(days=2)).timestamp() * 1000)
    rows = conn.execute(
        """
        SELECT t.at_ms, c.name FROM live_tunes t JOIN live_channels c ON c.id = t.channel_id
        WHERE t.user_id = ? AND t.at_ms >= ? AND t.at_ms < ?
        """,
        (user_id, start_ms, end_ms),
    ).fetchall()
    evenings = set()
    channels: Counter[str] = Counter()
    for at_ms, name in rows:
        evening = (datetime.fromtimestamp(at_ms / 1000, tz) - timedelta(hours=5)).date()
        if evening.year != year:
            continue
        evenings.add(evening)
        if str(name or "").strip():
            channels[str(name).strip()] += 1
    top = min(channels, key=lambda name: (-channels[name], name)) if channels else None
    return len(evenings), top


def prune_live_tunes(db: Any, now: Optional[float] = None) -> int:
    """Delete tunes older than ``RETENTION_DAYS``. Returns rows deleted (0 before the table exists)."""
    cutoff = int(((time.time() if now is None else float(now)) - RETENTION_DAYS * 86400) * 1000)
    try:
        with db.connect() as conn:
            cursor = conn.execute("DELETE FROM live_tunes WHERE at_ms < ?", (cutoff,))
            return int(cursor.rowcount or 0)
    except sqlite3.OperationalError:
        return 0


def _daypart(hour: int) -> str:
    for key, _label, start, end in DAYPARTS:
        if start <= hour < end or start <= hour + 24 < end:
            return key
    return "late"


def _names(conn: sqlite3.Connection, user_ids: Sequence[str]) -> Dict[str, str]:
    if not user_ids:
        return {}
    marks = ", ".join("?" for _ in user_ids)
    try:
        rows = conn.execute(
            f"SELECT id, display_name FROM users WHERE id IN ({marks})",
            list(user_ids),
        ).fetchall()
    except sqlite3.Error:
        return {}
    return {str(r[0]): str(r[1] or "") for r in rows}


def channel_insights(
    conn: sqlite3.Connection,
    channel_id: str,
    *,
    now_ms: Optional[int] = None,
    days: int = 30,
    tz: Optional[tzinfo] = None,
) -> Dict[str, Any]:
    """The last ``days`` of viewing on one channel: members, hours, days, stay rate, top programmes."""
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    since = now - int(days) * DAY_MS
    zone = tz or datetime.now().astimezone().tzinfo
    tunes = conn.execute(
        """
        SELECT t.user_id, t.airing_id, t.at_ms, a.starts_at_ms, a.ends_at_ms, a.title, a.show_title
        FROM live_tunes t JOIN live_airings a ON a.id = t.airing_id
        WHERE t.channel_id = ? AND t.at_ms >= ? AND t.at_ms <= ?
        ORDER BY t.at_ms
        """,
        (channel_id, since, now),
    ).fetchall()
    by_hour = [0] * 24
    by_day = [0] * 7
    members: Dict[str, Dict[str, Any]] = {}
    programmes: Counter[str] = Counter()
    seen: Dict[str, set] = defaultdict(set)
    for user_id, airing_id, at_ms, _start, _end, title, show_title in tunes:
        local = datetime.fromtimestamp(int(at_ms) / 1000, zone)
        by_hour[local.hour] += 1
        by_day[local.weekday()] += 1
        entry = members.setdefault(
            str(user_id), {"user_id": str(user_id), "programmes": 0, "last_at_ms": 0}
        )
        entry["programmes"] += 1
        entry["last_at_ms"] = max(int(entry["last_at_ms"]), int(at_ms))
        label = str(show_title or title or "").strip()
        if label and str(user_id) not in seen[label]:
            seen[label].add(str(user_id))
            programmes[label] += 1

    # Stayed: the member is on the channel's next content airing within its first minutes.
    content = conn.execute(
        """
        SELECT id, starts_at_ms FROM live_airings
        WHERE channel_id = ? AND kind != 'flex' AND starts_at_ms >= ? AND starts_at_ms <= ?
        ORDER BY starts_at_ms
        """,
        (channel_id, since - DAY_MS, now + DAY_MS),
    ).fetchall()
    next_of = {str(a[0]): (str(b[0]), int(b[1])) for a, b in zip(content, content[1:])}
    tuned = {(str(r[0]), str(r[1])): int(r[2]) for r in tunes}
    counted = stayed = 0
    parts: Dict[str, List[int]] = {key: [0, 0, 0] for key, *_ in DAYPARTS}  # tunes, counted, stayed
    for user_id, airing_id, at_ms, _start, end_ms, *_ in tunes:
        local = datetime.fromtimestamp(int(at_ms) / 1000, zone)
        part = parts[_daypart(local.hour)]
        part[0] += 1
        nxt = next_of.get(str(airing_id))
        if nxt is None or int(end_ms) > now:
            continue
        counted += 1
        part[1] += 1
        at_next = tuned.get((str(user_id), nxt[0]))
        if at_next is not None and at_next <= nxt[1] + STAYED_WITHIN_MS:
            stayed += 1
            part[2] += 1

    names = _names(conn, list(members))
    member_rows = sorted(members.values(), key=lambda m: (-m["programmes"], -m["last_at_ms"]))[:8]
    for row in member_rows:
        row["name"] = names.get(row["user_id"]) or "A member"
    dayparts = [
        {
            "key": key,
            "label": label,
            "tunes": parts[key][0],
            "stayed_rate": round(parts[key][2] / parts[key][1], 2) if parts[key][1] else None,
        }
        for key, label, *_ in DAYPARTS
    ]
    return {
        "days": int(days),
        "tunes": len(tunes),
        "members": member_rows,
        "by_hour": by_hour,
        "by_day": by_day,
        "stayed": {"rate": round(stayed / counted, 2) if counted else None, "counted": counted},
        "dayparts": dayparts,
        "leave_line": leave_line(dayparts),
        "top": [{"title": title, "viewers": count} for title, count in programmes.most_common(5)],
    }


def leave_line(dayparts: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The daypart where most viewers leave after a programme, when there's enough to say so."""
    rated = [
        p
        for p in dayparts
        if p.get("stayed_rate") is not None and int(p.get("tunes") or 0) >= _MIN_FOR_DAYPART
    ]
    if len(rated) < 2:
        return None
    worst = min(rated, key=lambda p: float(p["stayed_rate"]))
    best = max(rated, key=lambda p: float(p["stayed_rate"]))
    if float(best["stayed_rate"]) - float(worst["stayed_rate"]) < 0.15:
        return None
    return f"{worst['label']} lose the most viewers after a programme ends."
