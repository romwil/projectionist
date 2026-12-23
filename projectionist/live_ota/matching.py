"""Match each provider's guide channels to antenna channels.

Runs after every guide refresh and after a scan. It suggests and records
matches per provider (``ota_guide_matches``) and never overwrites one the owner
set (``locked``). The rules, in order:

1. Explicit: a mapping the owner saved.
2. Number and call sign: a guide channel whose display names hold the broadcast
   number (``6.1``) and the call sign (``KAAA``).
3. Number only, when exactly one guide channel has that number.
4. Call sign only (suffixes such as ``-HD`` stripped), when exactly one guide
   channel has that call sign.

Each match keeps its method and a confidence; below :data:`HIGH_CONFIDENCE` the
editor shows it as a suggestion with Accept and Change. ``ota_channels`` mirrors
the match from the highest-priority provider, which is what Admin shows.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from projectionist.live_ota.guide_store import callsign_from, list_guide_channels

HIGH_CONFIDENCE = 0.9
CONFIDENCE = {"manual": 1.0, "explicit": 1.0, "number_callsign": 0.95, "number": 0.75, "callsign": 0.6}


def _broadcast_number(channel: Dict[str, Any]) -> str:
    try:
        sources = json.loads(channel.get("sources_json") or "[]")
    except ValueError:
        sources = []
    for src in sources:
        number = str((src or {}).get("guide_number") or "").strip()
        if number:
            return number
    return str(channel.get("display_number") or "").strip()


def _channel_callsign(channel: Dict[str, Any]) -> str:
    return callsign_from([str(channel.get("callsign") or ""), str(channel.get("name") or "")])


def match_channel(
    channel: Dict[str, Any], guide_channels: List[Dict[str, Any]]
) -> Optional[Tuple[str, str]]:
    """``(guide_channel_id, method)`` for one antenna channel against one provider, or None."""
    number = _broadcast_number(channel)
    callsign = _channel_callsign(channel)
    by_number = [g for g in guide_channels if number and str(g.get("number") or "") == number]
    if callsign:
        both = [g for g in by_number if str(g.get("callsign") or "") == callsign]
        if both:
            return str(both[0]["guide_channel_id"]), "number_callsign"
    if len(by_number) == 1:
        found = by_number[0]
        other_callsign = str(found.get("callsign") or "")
        if not (callsign and other_callsign and other_callsign != callsign):
            return str(found["guide_channel_id"]), "number"
    if callsign:
        same = [g for g in guide_channels if str(g.get("callsign") or "") == callsign]
        if len(same) == 1 and not str(same[0].get("number") or ""):
            return str(same[0]["guide_channel_id"]), "callsign"
        if len(same) == 1 and number.endswith(".1"):
            return str(same[0]["guide_channel_id"]), "callsign"
    return None


def run_matching(db, *, now: Optional[float] = None) -> Dict[str, int]:
    """Match every antenna channel against every provider with a channel list. Returns counts."""
    ts = float(now if now is not None else time.time())
    catalog: Dict[str, List[Dict[str, Any]]] = {}
    for row in list_guide_channels(db):
        catalog.setdefault(str(row["provider_id"]), []).append(row)
    with db.connect() as conn:
        channels = [dict(r) for r in conn.execute("SELECT * FROM ota_channels").fetchall()]
        existing = {
            (r["channel_id"], r["provider_id"]): dict(r)
            for r in conn.execute("SELECT * FROM ota_guide_matches").fetchall()
        }
    writes: List[tuple] = []
    deletes: List[tuple] = []
    counts = {"matched": 0, "suggested": 0, "unmatched": 0}
    for provider_id, guide_channels in catalog.items():
        known_ids = {str(g["guide_channel_id"]) for g in guide_channels}
        for channel in channels:
            key = (channel["id"], provider_id)
            current = existing.get(key)
            if current and current["locked"]:
                continue
            found = match_channel(channel, guide_channels)
            if found is None:
                if current:
                    deletes.append(key)
                counts["unmatched"] += 1
                continue
            guide_id, method = found
            if guide_id not in known_ids:
                continue
            confidence = CONFIDENCE[method]
            counts["matched" if confidence >= HIGH_CONFIDENCE else "suggested"] += 1
            writes.append((channel["id"], provider_id, guide_id, method, confidence, ts))
    # Matches to providers that no longer have a channel list go away (unless locked).
    for (channel_id, provider_id), row in existing.items():
        if provider_id not in catalog and not row["locked"]:
            deletes.append((channel_id, provider_id))

    def write() -> None:
        with db.connect() as conn:
            conn.executemany("DELETE FROM ota_guide_matches WHERE channel_id = ? AND provider_id = ?", deletes)
            conn.executemany(
                "INSERT INTO ota_guide_matches (channel_id, provider_id, guide_channel_id, method, confidence, locked, "
                "updated_at) VALUES (?, ?, ?, ?, ?, 0, ?) ON CONFLICT(channel_id, provider_id) DO UPDATE SET "
                "guide_channel_id = excluded.guide_channel_id, method = excluded.method, "
                "confidence = excluded.confidence, updated_at = excluded.updated_at",
                writes,
            )
            _mirror(conn, ts)
            conn.commit()

    db.run_write(write, label="live_ota guide matching")
    return counts


def _mirror(conn, ts: float) -> None:
    """Copy each channel's best match (highest-priority enabled provider) onto ``ota_channels``."""
    rows = conn.execute(
        "SELECT m.*, p.priority FROM ota_guide_matches m JOIN ota_guide_providers p ON p.id = m.provider_id "
        "WHERE p.enabled = 1 AND m.guide_channel_id IS NOT NULL ORDER BY p.priority, m.confidence DESC"
    ).fetchall()
    best: Dict[str, Any] = {}
    for row in rows:
        best.setdefault(row["channel_id"], row)
    for channel in conn.execute("SELECT id, match_locked, guide_provider_id FROM ota_channels").fetchall():
        if channel["match_locked"] and not channel["guide_provider_id"]:
            continue  # a manual mapping from before providers had matches
        hit = best.get(channel["id"])
        conn.execute(
            "UPDATE ota_channels SET guide_provider_id = ?, guide_channel_id = ?, match_method = ?, "
            "match_confidence = ?, match_locked = ?, updated_at = ? WHERE id = ?",
            (
                hit["provider_id"] if hit else None,
                hit["guide_channel_id"] if hit else None,
                hit["method"] if hit else None,
                hit["confidence"] if hit else None,
                int(bool(hit and hit["locked"])),
                ts,
                channel["id"],
            ),
        )


class MatchError(ValueError):
    pass


def set_manual_match(db, channel_id: str, provider_id: str, guide_channel_id: Optional[str]) -> None:
    """The owner's pick (Accept or Change). ``None`` means no guide from this provider."""
    ts = time.time()
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM ota_channels WHERE id = ?", (channel_id,)).fetchone() is None:
            raise MatchError(f"Unknown channel {channel_id!r}.")
        if conn.execute("SELECT 1 FROM ota_guide_providers WHERE id = ?", (provider_id,)).fetchone() is None:
            raise MatchError("Unknown guide provider.")
        if guide_channel_id and conn.execute(
            "SELECT 1 FROM ota_guide_channels WHERE provider_id = ? AND guide_channel_id = ?",
            (provider_id, guide_channel_id),
        ).fetchone() is None:
            raise MatchError("That guide channel isn't in this provider's list.")

    def write() -> None:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO ota_guide_matches (channel_id, provider_id, guide_channel_id, method, confidence, locked, "
                "updated_at) VALUES (?, ?, ?, 'manual', 1.0, 1, ?) ON CONFLICT(channel_id, provider_id) DO UPDATE SET "
                "guide_channel_id = excluded.guide_channel_id, method = 'manual', confidence = 1.0, locked = 1, "
                "updated_at = excluded.updated_at",
                (channel_id, provider_id, guide_channel_id or None, ts),
            )
            conn.execute(
                "UPDATE ota_channels SET match_locked = 0 WHERE id = ? AND guide_provider_id IS NULL", (channel_id,)
            )
            _mirror(conn, ts)
            conn.commit()

    db.run_write(write, label="live_ota guide manual match")


def clear_manual_match(db, channel_id: str, provider_id: str) -> None:
    """Back to automatic matching for this channel and provider."""

    def write() -> None:
        with db.connect() as conn:
            conn.execute(
                "DELETE FROM ota_guide_matches WHERE channel_id = ? AND provider_id = ?", (channel_id, provider_id)
            )
            conn.commit()

    db.run_write(write, label="live_ota guide match reset")
    run_matching(db)


def matches_for(db) -> Dict[str, List[Dict[str, Any]]]:
    """Every channel's matches, best provider first."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT m.*, p.priority, p.name AS provider_name, p.kind AS provider_kind FROM ota_guide_matches m "
            "JOIN ota_guide_providers p ON p.id = m.provider_id ORDER BY p.priority"
        ).fetchall()
    out: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        out.setdefault(str(row["channel_id"]), []).append(dict(row))
    return out


def channel_guide_ids(db, channel_id: str) -> List[Tuple[str, str]]:
    """``(provider_id, guide_channel_id)`` pairs the guide reads for one channel."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT provider_id, guide_channel_id FROM ota_guide_matches WHERE channel_id = ? "
            "AND guide_channel_id IS NOT NULL",
            (channel_id,),
        ).fetchall()
    return [(str(r["provider_id"]), str(r["guide_channel_id"])) for r in rows]
