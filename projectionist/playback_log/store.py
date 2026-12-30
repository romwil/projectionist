"""Client player events (``play_events``) and the summary maths behind the owner report.

Clients batch events and may flush them late or twice, so every event carries a
client-made ``event_id`` (duplicates are ignored) and its own ``at`` time.
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from projectionist.library.db import Database

RETENTION_DAYS = 90
SERVER_CLIENT = "server"  # written by the server, never accepted from a client
UNKNOWN_CLIENT = "unknown"  # a play only the server saw
TOP_FALLBACK_LIMIT = 10


@dataclass(frozen=True)
class PlayEvent:
    event_id: str
    session_id: str
    user_id: str
    client: str  # web, appletv, iphone, ipad, mac; "server" for events the server wrote itself
    profile_id: str
    rating_key: str
    path: str  # engine, plex, copy, file
    kind: str  # open, first_frame, seek, stall, fallback, quality, error, stop
    at: float  # epoch seconds, as the client saw it
    value_ms: Optional[int] = None  # ttff, seek latency, stall length
    detail: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ClientSummary:
    plays: int = 0
    ttff_p50_ms: Optional[int] = None
    ttff_p95_ms: Optional[int] = None
    seek_p50_ms: Optional[int] = None
    seek_p95_ms: Optional[int] = None
    stalls_per_hour: float = 0.0
    plex_share: float = 0.0
    wrong_start_count: int = 0
    disk_wait_p95_ms: Optional[int] = None
    first_segment_p50_ms: Optional[int] = None
    preroll_asked: int = 0
    preroll_played: int = 0
    preroll_skipped: int = 0
    preroll_not_asked: int = 0


@dataclass
class PlaySummary:
    clients: Dict[str, ClientSummary] = field(default_factory=dict)
    top_fallback_titles: List[Tuple[str, int, str]] = field(default_factory=list)


# How long a player's report waits for its save. On a healthy disk it takes milliseconds.
REPORT_WAIT_S = 0.25


def record_play_events_later(db: Database, events: Sequence[PlayEvent], *, wait_s: float = REPORT_WAIT_S) -> int:
    """Insert events without holding the caller up. Returns rows inserted, or how many
    were taken in when the database is too slow to say."""
    if not events:
        return 0
    stored: List[int] = []
    key = ("play_events", object())
    db.later.put(key, lambda: stored.append(record_play_events(db, events)), owner=str(events[0].user_id or ""))
    if wait_s > 0:
        db.later.wait(key, wait_s)
    return stored[0] if stored else len(events)


def record_play_events(db: Database, events: Sequence[PlayEvent]) -> int:
    """Insert events; rows whose ``event_id`` already exists are ignored. Returns rows inserted."""
    if not events:
        return 0
    inserted = 0
    with db.connect() as conn:
        for e in events:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO play_events (event_id, session_id, user_id, client, "
                "profile_id, rating_key, path, kind, at, value_ms, detail_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    e.event_id,
                    e.session_id,
                    e.user_id,
                    e.client,
                    e.profile_id,
                    e.rating_key,
                    e.path,
                    e.kind,
                    float(e.at),
                    None if e.value_ms is None else int(e.value_ms),
                    json.dumps(e.detail or {}, separators=(",", ":"), sort_keys=True),
                ),
            )
            inserted += int(cursor.rowcount or 0)
    return inserted


def _percentile(values: Sequence[int], pct: float) -> Optional[int]:
    """Linear-interpolation percentile (the "inclusive" method); None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * pct / 100.0
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    return int(round(ordered[low] + (ordered[high] - ordered[low]) * (rank - low)))


def _played_ms(detail: Dict[str, Any]) -> int:
    """``detail.played_ms`` as a non-negative int; anything else counts as 0."""
    try:
        return max(0, int(float(detail.get("played_ms") or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _detail(raw: Any) -> Dict[str, Any]:
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def play_summary(db: Database, since: float, until: float) -> PlaySummary:
    """Per-client playback health for events with ``since <= at < until``."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT session_id, client, rating_key, path, kind, value_ms, detail_json "
            "FROM play_events WHERE at >= ? AND at < ?",
            (float(since), float(until)),
        ).fetchall()

    ttff: Dict[str, List[int]] = defaultdict(list)
    seeks: Dict[str, List[int]] = defaultdict(list)
    disk_waits: Dict[str, List[int]] = defaultdict(list)
    first_segments: Dict[str, List[int]] = defaultdict(list)
    # A Plex play started as an engine fallback names its engine session as parent;
    # both are one play. client -> root session id -> paths opened under it.
    sessions: Dict[str, Dict[str, set]] = defaultdict(dict)
    stalls: Counter = Counter()
    played: Dict[str, Dict[str, int]] = defaultdict(dict)  # client -> root -> max played_ms
    wrong_starts: Counter = Counter()
    preroll_asked: Counter = Counter()
    preroll_played: Counter = Counter()
    preroll_skipped: Counter = Counter()
    preroll_not_asked: Counter = Counter()
    clients = set()
    fallbacks: Dict[str, List[str]] = defaultdict(list)

    parsed = [(row, _detail(row["detail_json"])) for row in rows]
    parents = {
        str(row["session_id"]): str(detail["parent_session_id"])
        for row, detail in parsed
        if detail.get("parent_session_id")
    }

    def root_of(session_id: str) -> str:
        return parents.get(session_id, session_id)

    # A play belongs to the client its own (non-server) events name, in any session of the root.
    named: Dict[str, Counter] = defaultdict(Counter)
    for row, _detail_unused in parsed:
        row_client = str(row["client"])
        if row_client != SERVER_CLIENT:
            named[root_of(str(row["session_id"]))][row_client] += 1

    def client_of_root(root: str) -> str:
        counts = named.get(root)
        if not counts:
            return UNKNOWN_CLIENT
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    for row, detail in parsed:
        kind = str(row["kind"])
        value = row["value_ms"]
        root = root_of(str(row["session_id"]))
        client = str(row["client"])
        if client == SERVER_CLIENT:
            client = client_of_root(root)
        elif kind in ("open", "stop"):
            client = client_of_root(root)
        clients.add(client)
        if kind == "open":
            sessions[client].setdefault(root, set()).add(str(row["path"]))
            if isinstance(detail.get("disk_ms"), int):
                disk_waits[client].append(detail["disk_ms"])
        elif kind == "first_segment" and value is not None:
            first_segments[client].append(int(value))
        elif kind == "first_frame" and value is not None:
            ttff[client].append(int(value))
        elif kind == "seek" and value is not None:
            seeks[client].append(int(value))
        elif kind == "stall":
            stalls[client] += 1
        elif kind == "stop":
            played[client][root] = max(played[client].get(root, 0), _played_ms(detail))
        elif kind == "fallback":
            fallbacks[str(row["rating_key"])].append(str(detail.get("reason") or ""))
        elif kind == "preroll_asked":
            preroll_asked[client] += 1
        elif kind == "preroll_played":
            preroll_played[client] += 1
        elif kind == "preroll_skipped":
            preroll_skipped[client] += 1
        elif kind == "preroll_not_asked":
            preroll_not_asked[client] += 1
        if detail.get("wrong_start"):
            wrong_starts[client] += 1

    summary = PlaySummary()
    for client in sorted(clients):
        opens = sessions[client]
        if client == UNKNOWN_CLIENT and not opens:
            continue  # only server fallback rows, no play of its own
        hours = sum(played[client].values()) / 3_600_000.0
        summary.clients[client] = ClientSummary(
            plays=len(opens),
            ttff_p50_ms=_percentile(ttff[client], 50),
            ttff_p95_ms=_percentile(ttff[client], 95),
            seek_p50_ms=_percentile(seeks[client], 50),
            seek_p95_ms=_percentile(seeks[client], 95),
            stalls_per_hour=round(stalls[client] / hours, 2) if hours > 0 else 0.0,
            plex_share=(
                sum(1 for p in opens.values() if "plex" in p) / len(opens) if opens else 0.0
            ),
            wrong_start_count=wrong_starts[client],
            disk_wait_p95_ms=_percentile(disk_waits[client], 95),
            first_segment_p50_ms=_percentile(first_segments[client], 50),
            preroll_asked=preroll_asked[client],
            preroll_played=preroll_played[client],
            preroll_skipped=preroll_skipped[client],
            preroll_not_asked=preroll_not_asked[client],
        )

    ranked = sorted(fallbacks.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    for rating_key, reasons in ranked[:TOP_FALLBACK_LIMIT]:
        top_reason = Counter(reasons).most_common(1)[0][0]
        summary.top_fallback_titles.append((rating_key, len(reasons), top_reason))
    return summary


def prune_play_events(db: Database, now: Optional[float] = None) -> int:
    """Delete events older than ``RETENTION_DAYS``. Returns rows deleted."""
    cutoff = (time.time() if now is None else float(now)) - RETENTION_DAYS * 86400
    with db.connect() as conn:
        cursor = conn.execute("DELETE FROM play_events WHERE at < ?", (cutoff,))
        return int(cursor.rowcount or 0)
