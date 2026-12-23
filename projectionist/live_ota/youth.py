"""Youth gate for antenna channels.

A programme rated above the member's ceiling is blocked. A programme with no
rating (including a channel with no guide at all) follows the household's
``live_ota.youth_unrated`` setting: allowed by default, blocked when set to
``block``. The gate runs on the guide rows, on tune, and on every playlist
fetch, so a show that changes to a higher rating stops at the next refresh.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.youth.rating_gate import content_rating_allowed, normalize_content_rating

BLOCKED_RATED = "This channel's current programme is above your youth rating limit."
BLOCKED_UNRATED = "This channel's current programme has no rating, and unrated antenna programmes are off for this account."


def program_allowed(program: Optional[Mapping[str, Any]], *, max_rating: Optional[str], block_unrated: bool) -> bool:
    raw = (program or {}).get("content_rating") or (program or {}).get("rating")
    if not normalize_content_rating(raw):
        return not block_unrated
    if not max_rating:
        return True
    return content_rating_allowed(raw, max_rating=max_rating)


def filter_rows(
    rows: Sequence[Mapping[str, Any]], *, max_rating: Optional[str], block_unrated: bool
) -> List[Dict[str, Any]]:
    """Drop channels whose current programme is blocked; scrub blocked programmes from the rest."""
    out: List[Dict[str, Any]] = []
    for channel in rows:
        row = dict(channel)
        now = row.get("now") if isinstance(row.get("now"), Mapping) else None
        nxt = row.get("next") if isinstance(row.get("next"), Mapping) else None
        if not program_allowed(now if now else nxt, max_rating=max_rating, block_unrated=block_unrated):
            continue
        if nxt and not program_allowed(nxt, max_rating=max_rating, block_unrated=block_unrated):
            row["next"] = None
        programs = row.get("programs")
        if isinstance(programs, list):
            row["programs"] = [
                p
                for p in programs
                if isinstance(p, Mapping) and program_allowed(p, max_rating=max_rating, block_unrated=block_unrated)
            ]
        out.append(row)
    return out


def current_program(db, channel: Mapping[str, Any], *, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The programme on air now from the best provider, or None (no guide: unrated)."""
    from projectionist.live_ota.guide import _program_rows

    ts = float(now if now is not None else time.time())
    for row in _program_rows(db, channel, start=ts, end=ts + 1):
        if row["start"] <= ts < row["stop"]:
            return row
    return None


def check_channel(
    db, channel: Mapping[str, Any], *, max_rating: Optional[str], block_unrated: bool, now: Optional[float] = None
) -> Optional[str]:
    """None when the viewer may watch now, else the reason."""
    program = current_program(db, channel, now=now)
    if program_allowed(program, max_rating=max_rating, block_unrated=block_unrated):
        return None
    rated = normalize_content_rating((program or {}).get("rating"))
    return BLOCKED_RATED if rated else BLOCKED_UNRATED


@dataclass(frozen=True)
class YouthRule:
    user_id: str
    channel_id: str
    max_rating: Optional[str]
    block_unrated: bool


class YouthTokens:
    """Per-viewer gate remembered at tune time, checked again on each playlist fetch."""

    def __init__(self) -> None:
        self._rules: Dict[str, YouthRule] = {}
        self._lock = threading.Lock()

    def remember(self, token: str, rule: YouthRule) -> None:
        with self._lock:
            if len(self._rules) > 2000:
                self._rules.clear()  # tokens are short-lived; a full table means stale entries
            self._rules[token] = rule

    def get(self, token: str) -> Optional[YouthRule]:
        with self._lock:
            return self._rules.get(token)

    def forget(self, token: str) -> None:
        with self._lock:
            self._rules.pop(token, None)


youth_tokens = YouthTokens()
