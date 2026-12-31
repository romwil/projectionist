"""Per-member, per-title audio track and subtitle timing.

These used to live only in one browser. They now follow the member.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

SUBTITLE_DELAY_MAX_S = 30.0
AUDIO_TRACK_MAX = 64
RATING_KEY_MAX = 64


def clean_rating_key(raw: Any) -> str:
    key = str(raw or "").strip()
    if not key or len(key) > RATING_KEY_MAX or ".." in key:
        return ""
    return key


def clean_audio_track(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    return value[:AUDIO_TRACK_MAX]


def clean_subtitle_delay(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if value != value:  # NaN
        return 0.0
    if value > SUBTITLE_DELAY_MAX_S:
        return SUBTITLE_DELAY_MAX_S
    if value < -SUBTITLE_DELAY_MAX_S:
        return -SUBTITLE_DELAY_MAX_S
    return round(value, 1)


def empty_title_prefs(rating_key: str) -> Dict[str, Any]:
    return {
        "rating_key": rating_key,
        "audio_track": None,
        "subtitle_delay_s": 0.0,
    }


def get_title_prefs(db: Any, *, user_id: str, rating_key: str) -> Dict[str, Any]:
    key = clean_rating_key(rating_key)
    uid = str(user_id or "").strip()
    if not key or not uid:
        return empty_title_prefs(key)
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT audio_track, subtitle_delay_s
            FROM user_title_prefs
            WHERE user_id = ? AND rating_key = ?
            """,
            (uid, key),
        ).fetchone()
    if row is None:
        return empty_title_prefs(key)
    track = str(row["audio_track"]).strip() if row["audio_track"] else None
    return {
        "rating_key": key,
        "audio_track": track or None,
        "subtitle_delay_s": clean_subtitle_delay(row["subtitle_delay_s"]),
    }


def put_title_prefs(
    db: Any,
    *,
    user_id: str,
    rating_key: str,
    audio_track: Any = ...,
    subtitle_delay_s: Any = ...,
) -> Dict[str, Any]:
    key = clean_rating_key(rating_key)
    uid = str(user_id or "").strip()
    if not key or not uid:
        raise ValueError("A title is required.")
    current = get_title_prefs(db, user_id=uid, rating_key=key)
    next_track = current["audio_track"] if audio_track is ... else clean_audio_track(audio_track)
    next_delay = (
        current["subtitle_delay_s"]
        if subtitle_delay_s is ...
        else clean_subtitle_delay(subtitle_delay_s)
    )

    def _write() -> None:
        with db.connect() as conn:
            if next_track is None and next_delay == 0.0:
                conn.execute(
                    "DELETE FROM user_title_prefs WHERE user_id = ? AND rating_key = ?",
                    (uid, key),
                )
                return
            conn.execute(
                """
                INSERT INTO user_title_prefs (
                    user_id, rating_key, audio_track, subtitle_delay_s, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, rating_key) DO UPDATE SET
                    audio_track = excluded.audio_track,
                    subtitle_delay_s = excluded.subtitle_delay_s,
                    updated_at = excluded.updated_at
                """,
                (uid, key, next_track, next_delay, time.time()),
            )

    db.run_write(_write, label="user_title_prefs")
    return get_title_prefs(db, user_id=uid, rating_key=key)
