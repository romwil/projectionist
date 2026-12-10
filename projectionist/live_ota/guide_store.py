"""Write one provider's guide into ``ota_guide_channels`` and ``ota_programs``.

A refresh replaces the provider's upcoming programmes for the channels it sent,
in one transaction, so a failed refresh never leaves a half-written guide: the
last good data stays until a new fetch succeeds. Anything that ended more than
6 hours ago is pruned.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence

from projectionist.live_ota.xmltv import GuideChannel, GuideProgramme, channel_number

PRUNE_AFTER_S = 6 * 3600
MAX_AHEAD_S = 21 * 24 * 3600
DEFAULT_SLOT_S = 30 * 60
MAX_PROGRAMMES = 400_000

_CALLSIGN_RE = re.compile(r"\b([KWC][A-Z]{2,3})(?:-(?:HD|DT|LD|LP|CD|CA|TV)\d*)?\b")


def callsign_from(names: Iterable[str]) -> str:
    """The first US/Canadian call sign in the names (``KAAA-HD`` → ``KAAA``), else ``""``."""
    for name in names:
        match = _CALLSIGN_RE.search(str(name or "").upper())
        if match:
            return match.group(1)
    return ""


def save_guide_channels(db, provider_id: str, channels: Sequence[GuideChannel], *, now: Optional[float] = None) -> int:
    ts = float(now if now is not None else time.time())
    rows = []
    seen = set()
    for ch in channels:
        if not ch.id or ch.id in seen:
            continue
        seen.add(ch.id)
        rows.append(
            (
                provider_id,
                ch.id[:200],
                json.dumps(ch.display_names[:8]),
                channel_number(ch.display_names) or None,
                callsign_from(ch.display_names) or None,
                (ch.icon_url or None),
                ts,
            )
        )

    def write() -> int:
        with db.connect() as conn:
            conn.execute("DELETE FROM ota_guide_channels WHERE provider_id = ?", (provider_id,))
            conn.executemany(
                "INSERT INTO ota_guide_channels (provider_id, guide_channel_id, display_names_json, number, "
                "callsign, icon_url, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.commit()
        return len(rows)

    return int(db.run_write(write, label="live_ota guide channels"))


def list_guide_channels(db, provider_id: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM ota_guide_channels"
    params: tuple = ()
    if provider_id:
        sql += " WHERE provider_id = ?"
        params = (provider_id,)
    sql += " ORDER BY provider_id, number, guide_channel_id"
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    for row in rows:
        try:
            row["display_names"] = json.loads(row.pop("display_names_json") or "[]")
        except ValueError:
            row["display_names"] = []
    return rows


def _fill_stops(programmes: List[GuideProgramme]) -> List[GuideProgramme]:
    """Programmes without a stop end where the next one on the channel starts."""
    by_channel: Dict[str, List[GuideProgramme]] = {}
    for p in programmes:
        by_channel.setdefault(p.channel, []).append(p)
    out: List[GuideProgramme] = []
    for items in by_channel.values():
        items.sort(key=lambda p: p.start)
        for i, p in enumerate(items):
            if not p.stop:
                nxt = items[i + 1].start if i + 1 < len(items) else 0.0
                p.stop = nxt if nxt > p.start else p.start + DEFAULT_SLOT_S
            out.append(p)
    return out


def save_programmes(
    db,
    provider_id: str,
    programmes: List[GuideProgramme],
    *,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Replace the provider's upcoming programmes for the channels present. Returns counts and ``guide_until``."""
    ts = float(now if now is not None else time.time())
    kept = [
        p
        for p in _fill_stops(programmes)
        if p.stop > ts - PRUNE_AFTER_S and p.start < ts + MAX_AHEAD_S and p.stop > p.start
    ][:MAX_PROGRAMMES]
    channels = sorted({p.channel for p in kept})
    rows = [
        (
            provider_id,
            p.channel[:200],
            p.start,
            p.stop,
            p.title[:300],
            p.subtitle or None,
            p.description or None,
            p.episode_ns or None,
            p.episode_onscreen or None,
            json.dumps(p.categories) if p.categories else None,
            p.rating_system or None,
            p.rating or None,
            p.icon_url or None,
            1 if p.is_new else 0,
            1 if p.is_premiere else 0,
        )
        for p in kept
    ]

    def write() -> Dict[str, Any]:
        with db.connect() as conn:
            for i in range(0, len(channels), 500):
                chunk = channels[i : i + 500]
                marks = ",".join("?" for _ in chunk)
                conn.execute(
                    f"DELETE FROM ota_programs WHERE provider_id = ? AND guide_channel_id IN ({marks}) AND stop > ?",
                    (provider_id, *chunk, ts - PRUNE_AFTER_S),
                )
            conn.executemany(
                "INSERT INTO ota_programs (provider_id, guide_channel_id, start, stop, title, subtitle, description, "
                "episode_ns, episode_onscreen, categories_json, rating_system, rating, icon_url, is_new, is_premiere) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(provider_id, guide_channel_id, start) DO UPDATE SET stop = excluded.stop, "
                "title = excluded.title, subtitle = excluded.subtitle, description = excluded.description, "
                "episode_ns = excluded.episode_ns, episode_onscreen = excluded.episode_onscreen, "
                "categories_json = excluded.categories_json, rating_system = excluded.rating_system, "
                "rating = excluded.rating, icon_url = excluded.icon_url, is_new = excluded.is_new, "
                "is_premiere = excluded.is_premiere",
                rows,
            )
            conn.execute("DELETE FROM ota_programs WHERE provider_id = ? AND stop < ?", (provider_id, ts - PRUNE_AFTER_S))
            until = conn.execute(
                "SELECT MAX(stop) AS until FROM ota_programs WHERE provider_id = ?", (provider_id,)
            ).fetchone()
            conn.commit()
        return {"programmes": len(rows), "channels": len(channels), "guide_until": (until["until"] if until else None)}

    return db.run_write(write, label="live_ota guide programmes")


def delete_provider_data(db, provider_id: str) -> None:
    def write() -> None:
        with db.connect() as conn:
            conn.execute("DELETE FROM ota_programs WHERE provider_id = ?", (provider_id,))
            conn.execute("DELETE FROM ota_guide_channels WHERE provider_id = ?", (provider_id,))
            conn.execute("DELETE FROM ota_guide_matches WHERE provider_id = ?", (provider_id,))
            conn.execute(
                "UPDATE ota_channels SET guide_provider_id = NULL, guide_channel_id = NULL, match_method = NULL, "
                "match_confidence = NULL, match_locked = 0 WHERE guide_provider_id = ?",
                (provider_id,),
            )
            conn.commit()

    db.run_write(write, label="live_ota guide provider remove")
