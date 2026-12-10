"""Save PSIP programmes as the lowest-priority guide provider.

PSIP rows go into ``ota_programs`` under provider ``psip`` with
``guide_channel_id = "psip:<number>"`` (``psip:6.1``). The guide reads them for
any antenna channel with the same broadcast number, behind every richer provider
(lower ``priority`` wins), so no channel mapping is needed.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, Optional

PSIP_PROVIDER_ID = "psip"
PSIP_PRIORITY = 10_000
PRUNE_AFTER_S = 6 * 3600
MAX_AHEAD_S = 4 * 24 * 3600


def psip_channel_id(number: str) -> str:
    return f"psip:{number}"


def save_psip_programs(db, programs: Iterable[Dict[str, Any]], *, now: Optional[float] = None) -> int:
    """Upsert programmes; prune old PSIP rows. Returns how many rows were written."""
    ts = float(now if now is not None else time.time())
    rows = []
    for p in programs:
        start, stop = float(p["start"]), float(p["stop"])
        if stop <= ts - PRUNE_AFTER_S or start > ts + MAX_AHEAD_S or stop <= start:
            continue
        rows.append(
            (
                PSIP_PROVIDER_ID,
                psip_channel_id(str(p["number"])),
                start,
                stop,
                str(p["title"])[:300],
                (str(p["description"])[:4000] if p.get("description") else None),
                p.get("rating") or None,
            )
        )

    def write() -> int:
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO ota_guide_providers (id, kind, name, priority, enabled) VALUES (?, 'psip', 'Broadcast (PSIP)', ?, 1) "
                "ON CONFLICT(id) DO NOTHING",
                (PSIP_PROVIDER_ID, PSIP_PRIORITY),
            )
            # An event can move: drop PSIP rows these programmes overlap before writing them.
            for row in rows:
                conn.execute(
                    "DELETE FROM ota_programs WHERE provider_id = ? AND guide_channel_id = ? AND start < ? AND stop > ? AND start != ?",
                    (PSIP_PROVIDER_ID, row[1], row[3], row[2], row[2]),
                )
            conn.executemany(
                "INSERT INTO ota_programs (provider_id, guide_channel_id, start, stop, title, description, rating, rating_system) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, CASE WHEN ? IS NULL THEN NULL ELSE 'us-tv' END) "
                "ON CONFLICT(provider_id, guide_channel_id, start) DO UPDATE SET "
                "stop = excluded.stop, title = excluded.title, "
                "description = COALESCE(excluded.description, ota_programs.description), "
                "rating = COALESCE(excluded.rating, ota_programs.rating), "
                "rating_system = COALESCE(excluded.rating_system, ota_programs.rating_system)",
                [(*row, row[6]) for row in rows],
            )
            conn.execute(
                "DELETE FROM ota_programs WHERE provider_id = ? AND stop < ?",
                (PSIP_PROVIDER_ID, ts - PRUNE_AFTER_S),
            )
            conn.execute(
                "UPDATE ota_guide_providers SET last_refresh_at = ?, last_status = 'ok', "
                "guide_until = (SELECT MAX(stop) FROM ota_programs WHERE provider_id = ?) WHERE id = ?",
                (ts, PSIP_PROVIDER_ID, PSIP_PROVIDER_ID),
            )
            conn.commit()
        return len(rows)

    return int(db.run_write(write, label="live_ota psip save"))
