"""Tuners, scanned tuner channels and the household antenna lineup (SQLite).

Two layers: tuner channels are raw scan results keyed by ``(tuner_id, guide_number)``;
antenna channels (``ota:<slug>``) are what Live shows and only change when the
owner edits them. ``merge_lineup`` keeps the second in step with the first.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from projectionist.live_ota.drivers.base import DeviceInfo, TunerChannel
from projectionist.live_ota.numbers import (
    channel_id_for,
    display_number,
    is_main_channel,
    parse_number,
)
from projectionist.secrets_crypto import decrypt_secret, encrypt_secret

EDITABLE_FIELDS = ("enabled", "name", "display_number", "logo_url", "custom_order", "guide_channel_id")
_PUBLIC_TUNER_FIELDS = (
    "id",
    "driver",
    "device_id",
    "name",
    "model",
    "firmware",
    "base_url",
    "tuner_count",
    "source_type",
    "atsc3",
    "enabled",
    "status",
    "last_seen_at",
    "last_scan_at",
    "adopted_at",
)


class LineupError(ValueError):
    """An owner edit the lineup can't accept (unknown channel, unavailable channel…)."""


def _rows(conn, sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, tuple(params))
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


# ── Tuners ──────────────────────────────────────────────────────────────────


def public_tuner(row: Dict[str, Any]) -> Dict[str, Any]:
    out = {key: row.get(key) for key in _PUBLIC_TUNER_FIELDS}
    out["atsc3"] = bool(out["atsc3"])
    out["enabled"] = bool(out["enabled"])
    out["has_secret"] = bool(row.get("secret_enc"))
    return out


def list_tuners(db) -> List[Dict[str, Any]]:
    with db.connect() as conn:
        return _rows(conn, "SELECT * FROM ota_tuners ORDER BY adopted_at, id")


def get_tuner(db, tuner_id: str) -> Optional[Dict[str, Any]]:
    with db.connect() as conn:
        rows = _rows(conn, "SELECT * FROM ota_tuners WHERE id = ?", (tuner_id,))
    return rows[0] if rows else None


def device_info(row: Dict[str, Any], *, data_dir: Optional[Path] = None) -> DeviceInfo:
    """Rebuild the driver's view of an adopted tuner (decrypts its secret)."""
    return DeviceInfo(
        driver=str(row["driver"]),
        device_id=row.get("device_id"),
        name=str(row.get("name") or ""),
        model=str(row.get("model") or ""),
        firmware=str(row.get("firmware") or ""),
        base_url=str(row["base_url"]),
        lineup_url=str(row.get("lineup_url") or ""),
        epg_url=str(row.get("epg_url") or ""),
        tuner_count=int(row.get("tuner_count") or 1),
        source_type=str(row.get("source_type") or "antenna"),
        atsc3=bool(row.get("atsc3")),
        secret=decrypt_secret(row.get("secret_enc"), data_dir=data_dir),
    )


def default_tuner_name(info: DeviceInfo) -> str:
    tail = (info.device_id or "")[-4:]
    base = info.model or info.name or "Tuner"
    return f"{base} {tail}".strip() if tail else base


def adopt_tuner(db, info: DeviceInfo, *, data_dir: Optional[Path] = None, name: str = "") -> str:
    """Insert or refresh a tuner. The device id is the identity, so a moved tuner keeps its row."""
    now = time.time()
    secret_enc = encrypt_secret(info.secret, data_dir=data_dir) if info.secret else None

    def _write() -> str:
        with db.connect() as conn:
            existing = _rows(
                conn,
                "SELECT id FROM ota_tuners WHERE driver = ? AND device_id IS ?",
                (info.driver, info.device_id),
            )
            if existing:
                tuner_id = str(existing[0]["id"])
                conn.execute(
                    """
                    UPDATE ota_tuners SET base_url = ?, lineup_url = ?, epg_url = ?, model = ?,
                        firmware = ?, tuner_count = ?, source_type = ?, atsc3 = ?,
                        secret_enc = COALESCE(?, secret_enc), status = 'online', last_seen_at = ?
                    WHERE id = ?
                    """,
                    (
                        info.base_url,
                        info.lineup_url,
                        info.epg_url,
                        info.model,
                        info.firmware,
                        info.tuner_count,
                        info.source_type,
                        int(info.atsc3),
                        secret_enc,
                        now,
                        tuner_id,
                    ),
                )
                return tuner_id
            tuner_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO ota_tuners (id, driver, device_id, name, model, firmware, base_url,
                    lineup_url, epg_url, tuner_count, source_type, atsc3, secret_enc, enabled,
                    status, last_seen_at, adopted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'online', ?, ?)
                """,
                (
                    tuner_id,
                    info.driver,
                    info.device_id,
                    (name or default_tuner_name(info))[:80],
                    info.model,
                    info.firmware,
                    info.base_url,
                    info.lineup_url,
                    info.epg_url,
                    info.tuner_count,
                    info.source_type,
                    int(info.atsc3),
                    secret_enc,
                    now,
                    now,
                ),
            )
            return tuner_id

    return db.run_write(_write, label="live_ota_adopt_tuner")


def update_tuner(db, tuner_id: str, *, name: Optional[str] = None, enabled: Optional[bool] = None) -> bool:
    sets: List[str] = []
    params: List[Any] = []
    if name is not None:
        cleaned = name.strip()[:80]
        if not cleaned:
            raise LineupError("A tuner needs a name.")
        sets.append("name = ?")
        params.append(cleaned)
    if enabled is not None:
        sets.append("enabled = ?")
        params.append(int(bool(enabled)))
    if not sets:
        return get_tuner(db, tuner_id) is not None

    def _write() -> bool:
        with db.connect() as conn:
            cur = conn.execute(f"UPDATE ota_tuners SET {', '.join(sets)} WHERE id = ?", (*params, tuner_id))
            return cur.rowcount > 0

    return db.run_write(_write, label="live_ota_update_tuner")


_TUNER_STATUS_WRITE_INTERVAL_S = 600.0
_TUNER_STATUS_CACHE: dict[tuple[int, str], tuple[str, float]] = {}


def set_tuner_status(db, tuner_id: str, status: str, *, scanned: bool = False) -> None:
    now = time.time()
    cache_key = (id(db), str(tuner_id))
    if not scanned:
        prev = _TUNER_STATUS_CACHE.get(cache_key)
        if prev is not None and prev[0] == status and (now - prev[1]) < _TUNER_STATUS_WRITE_INTERVAL_S:
            return

    def _write() -> None:
        with db.connect() as conn:
            if scanned:
                conn.execute(
                    "UPDATE ota_tuners SET status = ?, last_seen_at = ?, last_scan_at = ? WHERE id = ?",
                    (status, now, now, tuner_id),
                )
            else:
                conn.execute(
                    "UPDATE ota_tuners SET status = ?, last_seen_at = CASE WHEN ? = 'offline' "
                    "THEN last_seen_at ELSE ? END WHERE id = ?",
                    (status, status, now, tuner_id),
                )

    db.run_write(_write, label="live_ota_tuner_status")
    _TUNER_STATUS_CACHE[cache_key] = (status, now)


def delete_tuner(db, tuner_id: str) -> bool:
    """Remove a tuner and detach it from every antenna channel.

    Antenna channels left with no tuner are removed too.
    """

    def _write() -> bool:
        with db.connect() as conn:
            cur = conn.execute("DELETE FROM ota_tuners WHERE id = ?", (tuner_id,))
            if cur.rowcount == 0:
                return False
            conn.execute("DELETE FROM ota_tuner_channels WHERE tuner_id = ?", (tuner_id,))
            for row in _rows(conn, "SELECT id, sources_json FROM ota_channels"):
                sources = [s for s in _sources(row) if s.get("tuner_id") != tuner_id]
                if sources:
                    conn.execute(
                        "UPDATE ota_channels SET sources_json = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(sources), time.time(), row["id"]),
                    )
                else:
                    conn.execute("DELETE FROM ota_channels WHERE id = ?", (row["id"],))
            return True

    return db.run_write(_write, label="live_ota_delete_tuner")


# ── Lineup ──────────────────────────────────────────────────────────────────


def _sources(row: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        value = json.loads(row.get("sources_json") or "[]")
    except ValueError:
        return []
    return [s for s in value if isinstance(s, dict)] if isinstance(value, list) else []


def _norm(text: object) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def merge_lineup(db, tuner_id: str, channels: List[TunerChannel]) -> Dict[str, int]:
    """Store a tuner's scan result and fold it into the antenna lineup.

    1. A tuner channel whose number and call sign match an antenna channel joins it.
    2. Anything new becomes an antenna channel: on for HD or main (``.1``), off otherwise.
    3. Tuner channels that disappeared are marked ``missing``.
    4. Encrypted or undecodable channels are ``unavailable`` and stay off.
    5. Owner edits (name, number, logo, order, on/off) are never overwritten.
    """
    now = time.time()
    incoming = {ch.guide_number: ch for ch in channels}

    def _write() -> Dict[str, int]:
        counts = {"added": 0, "attached": 0, "missing": 0, "unavailable": 0, "present": 0}
        with db.connect() as conn:
            existing = {
                row["guide_number"]: row
                for row in _rows(conn, "SELECT * FROM ota_tuner_channels WHERE tuner_id = ?", (tuner_id,))
            }
            for number, row in existing.items():
                if number not in incoming and row["state"] != "missing":
                    conn.execute(
                        "UPDATE ota_tuner_channels SET state = 'missing', last_checked_at = ? "
                        "WHERE tuner_id = ? AND guide_number = ?",
                        (now, tuner_id, number),
                    )
                    counts["missing"] += 1
            for ch in channels:
                state = "unavailable" if ch.unavailable else "present"
                counts[state] += 1
                conn.execute(
                    """
                    INSERT INTO ota_tuner_channels (tuner_id, guide_number, guide_name, stream_path,
                        video_codec, audio_codec, is_hd, encrypted, state, last_checked_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (tuner_id, guide_number) DO UPDATE SET
                        guide_name = excluded.guide_name, stream_path = excluded.stream_path,
                        video_codec = excluded.video_codec, audio_codec = excluded.audio_codec,
                        is_hd = excluded.is_hd, encrypted = excluded.encrypted,
                        state = excluded.state, last_checked_at = excluded.last_checked_at
                    """,
                    (
                        tuner_id,
                        ch.guide_number,
                        ch.guide_name,
                        ch.stream_path,
                        ch.video_codec,
                        ch.audio_codec,
                        int(ch.is_hd),
                        int(ch.encrypted),
                        state,
                        now,
                    ),
                )

            antenna = _rows(conn, "SELECT * FROM ota_channels")
            by_key: Dict[tuple, Dict[str, Any]] = {}
            attached: set[tuple] = set()
            for row in antenna:
                for src in _sources(row):
                    attached.add((src.get("tuner_id"), src.get("guide_number")))
                by_key.setdefault(
                    (display_number(row.get("display_number")), _norm(row.get("callsign"))), row
                )
            taken_ids = {row["id"] for row in antenna}

            # Fill a missing logo from the device (Tvheadend icons, M3U tvg-logo); never an owner's choice.
            by_source = {
                (src.get("tuner_id"), src.get("guide_number")): row for row in antenna for src in _sources(row)
            }
            for ch in channels:
                owner_row = by_source.get((tuner_id, ch.guide_number))
                if not ch.logo_url or owner_row is None or owner_row.get("logo_url"):
                    continue
                if "logo_url" in json.loads(owner_row.get("edited_fields") or "[]"):
                    continue
                conn.execute(
                    "UPDATE ota_channels SET logo_url = ? WHERE id = ?", (ch.logo_url[:500], owner_row["id"])
                )
                owner_row["logo_url"] = ch.logo_url

            for ch in channels:
                if (tuner_id, ch.guide_number) in attached:
                    continue
                number = display_number(ch.guide_number.split("~", 1)[0])
                match = by_key.get((number, _norm(ch.guide_name)))
                source = {"tuner_id": tuner_id, "guide_number": ch.guide_number}
                if match is not None:
                    sources = _sources(match) + [source]
                    match["sources_json"] = json.dumps(sources)
                    conn.execute(
                        "UPDATE ota_channels SET sources_json = ?, updated_at = ? WHERE id = ?",
                        (match["sources_json"], now, match["id"]),
                    )
                    counts["attached"] += 1
                    continue
                channel_id = channel_id_for(number, ch.guide_name)
                suffix = 2
                while channel_id in taken_ids:
                    channel_id = f"{channel_id_for(number, ch.guide_name)}-{suffix}"
                    suffix += 1
                taken_ids.add(channel_id)
                major, minor = parse_number(number)
                enabled = (ch.is_hd or is_main_channel(number)) and not ch.unavailable
                row = {
                    "id": channel_id,
                    "display_number": number,
                    "callsign": ch.guide_name,
                    "sources_json": json.dumps([source]),
                }
                conn.execute(
                    """
                    INSERT INTO ota_channels (id, display_number, sort_major, sort_minor, name, callsign,
                        logo_url, enabled, sources_json, guide_channel_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        channel_id,
                        number,
                        major,
                        minor,
                        (ch.guide_name or number)[:80],
                        ch.guide_name,
                        ch.logo_url or None,
                        int(enabled),
                        row["sources_json"],
                        ch.epg_id or None,
                        now,
                        now,
                    ),
                )
                by_key[(number, _norm(ch.guide_name))] = row
                counts["added"] += 1
        return counts

    return db.run_write(_write, label="live_ota_merge_lineup")


def list_channels(db, *, viewer: bool = False) -> List[Dict[str, Any]]:
    """The antenna lineup with each channel's tuner sources and computed state.

    ``state`` is ``ok`` when any source is present, ``unavailable`` when every
    source is unavailable, else ``missing``. With ``viewer=True`` only enabled,
    playable channels from enabled tuners are returned.
    """
    with db.connect() as conn:
        channels = _rows(conn, "SELECT * FROM ota_channels")
        tuner_rows = {
            (r["tuner_id"], r["guide_number"]): r
            for r in _rows(
                conn,
                "SELECT tc.*, t.name AS tuner_name, t.enabled AS tuner_enabled, t.status AS tuner_status "
                "FROM ota_tuner_channels tc JOIN ota_tuners t ON t.id = tc.tuner_id",
            )
        }
    out: List[Dict[str, Any]] = []
    for row in channels:
        sources = []
        for src in _sources(row):
            tc = tuner_rows.get((src.get("tuner_id"), src.get("guide_number")))
            if tc is None:
                continue
            sources.append(
                {
                    "tuner_id": tc["tuner_id"],
                    "tuner_name": tc["tuner_name"],
                    "guide_number": tc["guide_number"],
                    "state": tc["state"],
                    "tuner_enabled": bool(tc["tuner_enabled"]),
                    "tuner_status": tc["tuner_status"],
                    "video_codec": tc["video_codec"],
                    "audio_codec": tc["audio_codec"],
                    "is_hd": bool(tc["is_hd"]),
                    "last_signal": tc["last_signal"],
                }
            )
        states = {s["state"] for s in sources}
        state = "ok" if "present" in states else ("unavailable" if states == {"unavailable"} else "missing")
        playable = [s for s in sources if s["state"] == "present" and s["tuner_enabled"]]
        item = {
            "id": row["id"],
            "display_number": row["display_number"],
            "sort_key": [row["sort_major"], row["sort_minor"]],
            "custom_order": row["custom_order"],
            "name": row["name"],
            "callsign": row["callsign"],
            "affiliate": row["affiliate"],
            "logo_url": row["logo_url"],
            "enabled": bool(row["enabled"]),
            "state": state,
            "sources": sources,
            "guide_provider_id": row["guide_provider_id"],
            "guide_channel_id": row["guide_channel_id"],
            "match_method": row["match_method"],
            "edited_fields": json.loads(row["edited_fields"] or "[]"),
        }
        if viewer and not (item["enabled"] and playable):
            continue
        if viewer and item["logo_url"]:
            # Viewers get the cached copy: device logo URLs name LAN hosts (and may need a login).
            from projectionist.live_ota.logos import public_logo_path

            item["logo_url"] = public_logo_path(item["id"], str(item["logo_url"]))
        out.append(item)
    out.sort(key=lambda c: (*c["sort_key"], c["id"]))
    return out


def patch_channels(db, edits: List[Dict[str, Any]]) -> int:
    """Bulk owner edits. Every edited field is remembered so a scan never overwrites it."""
    known = {c["id"]: c for c in list_channels(db)}
    for edit in edits:
        channel = known.get(str(edit.get("id") or ""))
        if channel is None:
            raise LineupError(f"Unknown channel {edit.get('id')!r}.")
        if edit.get("enabled") and channel["state"] == "unavailable":
            raise LineupError(f"{channel['display_number']} is encrypted or uses a format Projectionist can't play.")
        if "name" in edit and not str(edit.get("name") or "").strip():
            raise LineupError("A channel needs a name.")
        if "display_number" in edit and not str(edit.get("display_number") or "").strip():
            raise LineupError("A channel needs a number.")
    now = time.time()

    def _write() -> int:
        changed = 0
        with db.connect() as conn:
            for edit in edits:
                channel_id = str(edit["id"])
                sets: List[str] = []
                params: List[Any] = []
                fields = [f for f in EDITABLE_FIELDS if f in edit]
                for field_name in fields:
                    value = edit[field_name]
                    if field_name == "enabled":
                        sets.append("enabled = ?")
                        params.append(int(bool(value)))
                    elif field_name == "display_number":
                        number = display_number(value)
                        major, minor = parse_number(number)
                        sets.extend(["display_number = ?", "sort_major = ?", "sort_minor = ?"])
                        params.extend([number, major, minor])
                    elif field_name == "name":
                        sets.append("name = ?")
                        params.append(str(value).strip()[:80])
                    elif field_name == "custom_order":
                        sets.append("custom_order = ?")
                        params.append(None if value is None else int(value))
                    elif field_name == "guide_channel_id":
                        sets.extend(["guide_channel_id = ?", "match_method = ?", "match_locked = 1"])
                        params.extend([str(value or "") or None, "manual"])
                    else:
                        sets.append(f"{field_name} = ?")
                        params.append(str(value or "").strip()[:500] or None)
                if not sets:
                    continue
                row = _rows(conn, "SELECT edited_fields FROM ota_channels WHERE id = ?", (channel_id,))
                edited = set(json.loads((row[0]["edited_fields"] if row else None) or "[]"))
                edited.update(fields)
                sets.extend(["edited_fields = ?", "updated_at = ?"])
                params.extend([json.dumps(sorted(edited)), now])
                cur = conn.execute(
                    f"UPDATE ota_channels SET {', '.join(sets)} WHERE id = ?", (*params, channel_id)
                )
                changed += cur.rowcount
        return changed

    return db.run_write(_write, label="live_ota_patch_channels")


def device_dict(info: DeviceInfo) -> Dict[str, Any]:
    """Probe result for the API, without the secret."""
    data = asdict(info)
    data["has_secret"] = bool(data.pop("secret", ""))
    return data


def stream_candidates(db, channel_id: str) -> List[Dict[str, Any]]:
    """Tuner rows and stream paths that can carry a channel, in the channel's priority order.

    Server side only: the result includes ``stream_path`` and the tuner row (with
    its encrypted secret). Disabled or offline tuners and missing or unavailable
    tuner channels are left out.
    """
    with db.connect() as conn:
        rows = _rows(conn, "SELECT * FROM ota_channels WHERE id = ?", (channel_id,))
        if not rows or not rows[0]["enabled"]:
            return []
        out: List[Dict[str, Any]] = []
        for src in _sources(rows[0]):
            found = _rows(
                conn,
                "SELECT tc.guide_number, tc.guide_name, tc.stream_path, tc.video_codec, tc.audio_codec, "
                "tc.is_hd, tc.state, tc.last_signal, t.* FROM ota_tuner_channels tc "
                "JOIN ota_tuners t ON t.id = tc.tuner_id WHERE tc.tuner_id = ? AND tc.guide_number = ?",
                (src.get("tuner_id"), src.get("guide_number")),
            )
            if not found:
                continue
            row = found[0]
            if row["state"] != "present" or not row["enabled"] or row["status"] == "offline":
                continue
            out.append(row)
        return out


def get_channel(db, channel_id: str) -> Optional[Dict[str, Any]]:
    for channel in list_channels(db):
        if channel["id"] == channel_id:
            return channel
    return None


def guide_coverage(db, *, now: float) -> Dict[str, Dict[str, Any]]:
    """Per guide channel id with programmes still to come: its provider and how far it runs."""
    with db.connect() as conn:
        rows = _rows(
            conn,
            "SELECT guide_channel_id, provider_id, MAX(stop) AS until FROM ota_programs "
            "WHERE stop > ? GROUP BY guide_channel_id, provider_id",
            (float(now),),
        )
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        key = str(row["guide_channel_id"])
        if key not in out or float(row["until"]) > float(out[key]["until"]):
            out[key] = {"provider_id": str(row["provider_id"]), "until": float(row["until"])}
    return out
