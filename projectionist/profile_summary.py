"""Profile summary for GET /api/me/profile.

Year numbers come from the watch ledger. The curator note is read from cache
only: this request never calls a model.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from projectionist.config_store import Settings, validate_llm_settings
from projectionist.watch_tracker.rollups import build_year_rollup
from projectionist.year_in_review.cards import _combined_genre_counts
from projectionist.youth.chat_route import CHAT_ROUTE_NONE, resolve_youth_chat_route
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    resolve_youth_max_rating,
    youth_ceiling_for,
)

RECENT_DAYS = 7
RECENT_LIMIT = 20
NOTE_MAX_AGE_S = 7 * 86400


def _utc_year(now: Optional[float] = None) -> int:
    stamp = datetime.fromtimestamp(float(now if now is not None else time.time()), tz=timezone.utc)
    return int(stamp.year)


def _longest_streak_days(completed_at_ms: List[int]) -> int:
    days = sorted(
        {
            datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).date()
            for ms in completed_at_ms
            if ms
        }
    )
    if not days:
        return 0
    best = 1
    run = 1
    for prev, cur in zip(days, days[1:]):
        if (cur - prev).days == 1:
            run += 1
            best = max(best, run)
        else:
            run = 1
    return best


def _year_completion_times(db: Any, *, user_id: str, year: int) -> List[int]:
    from projectionist.watch_tracker.rollups import year_bounds_ms

    start_ms, end_ms = year_bounds_ms(int(year))
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT completed_at_ms
            FROM watch_completions
            WHERE user_id = ?
              AND superseded_by_completion_id IS NULL
              AND completed_at_ms >= ?
              AND completed_at_ms < ?
            """,
            (str(user_id), start_ms, end_ms),
        ).fetchall()
    return [int(row["completed_at_ms"] or 0) for row in rows]


def _title_meta(conn: Any, *, rating_key: str, media_type: str) -> Dict[str, Any]:
    key = str(rating_key or "").strip()
    if str(media_type) == "episode":
        row = conn.execute(
            """
            SELECT e.title AS episode_title, e.rating_key, i.title AS show_title,
                   i.content_rating, i.year
            FROM library_episodes e
            LEFT JOIN library_items i ON i.id = e.show_item_id
            WHERE e.rating_key = ?
            """,
            (key,),
        ).fetchone()
        if row is None:
            return {"title": "", "content_rating": "", "year": None}
        show = str(row["show_title"] or "").strip()
        episode = str(row["episode_title"] or "").strip()
        title = f"{show}: {episode}" if show and episode else (episode or show)
        return {
            "title": title,
            "content_rating": str(row["content_rating"] or ""),
            "year": row["year"],
        }
    row = conn.execute(
        """
        SELECT title, content_rating, year
        FROM library_items
        WHERE rating_key = ?
        """,
        (key,),
    ).fetchone()
    if row is None:
        return {"title": "", "content_rating": "", "year": None}
    return {
        "title": str(row["title"] or "").strip(),
        "content_rating": str(row["content_rating"] or ""),
        "year": row["year"],
    }


def recent_titles(
    db: Any,
    *,
    user_id: str,
    user: Any,
    settings: Any,
    now: Optional[float] = None,
) -> List[Dict[str, Any]]:
    cutoff_ms = int((float(now if now is not None else time.time()) - RECENT_DAYS * 86400) * 1000)
    ceiling = youth_ceiling_for(user, settings)
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT rating_key, media_type, completed_at_ms
            FROM watch_completions
            WHERE user_id = ?
              AND superseded_by_completion_id IS NULL
              AND completed_at_ms >= ?
            ORDER BY completed_at_ms DESC
            """,
            (str(user_id), cutoff_ms),
        ).fetchall()
        for row in rows:
            key = str(row["rating_key"] or "").strip()
            if not key or key in seen:
                continue
            meta = _title_meta(conn, rating_key=key, media_type=str(row["media_type"] or "movie"))
            if ceiling is not None and not content_rating_allowed(
                meta.get("content_rating"), max_rating=ceiling
            ):
                continue
            seen.add(key)
            item: Dict[str, Any] = {
                "rating_key": key,
                "media_type": str(row["media_type"] or "movie"),
                "title": meta.get("title") or "",
                "completed_at_ms": int(row["completed_at_ms"] or 0),
            }
            if meta.get("year") is not None:
                item["year"] = meta.get("year")
            out.append(item)
            if len(out) >= RECENT_LIMIT:
                break
    return out


def badges_count(db: Any, *, user_id: str, youth_safe_only: bool = False) -> int:
    badges = db.list_user_badges(str(user_id))
    if youth_safe_only:
        badges = [badge for badge in badges if badge.get("youth_safe")]
    return len(badges)


def readable_note(note: Any) -> str:
    """The saved line, or "" for a raw model reply that 1.60 saved in its place."""
    text = str(note or "").strip()
    return "" if text.startswith("{") else text


def cached_curator_note(db: Any, *, user_id: str) -> str:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT note FROM user_profile_notes WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()
    if row is None:
        return ""
    return readable_note(row["note"])


def youth_chat_allowed(settings: Settings) -> bool:
    route = resolve_youth_chat_route(settings)
    return route.route != CHAT_ROUTE_NONE and route.settings is not None


def curator_note_for_profile(
    db: Any,
    settings: Settings,
    *,
    user_id: str,
    is_youth: bool,
) -> str:
    if is_youth and not youth_chat_allowed(settings):
        return ""
    model_settings = settings
    if is_youth:
        routed = resolve_youth_chat_route(settings)
        if routed.settings is None:
            return ""
        model_settings = routed.settings
    if validate_llm_settings(model_settings):
        return ""
    return cached_curator_note(db, user_id=user_id)


def member_since(db: Any, *, user_id: str) -> Optional[float]:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT created_at FROM users WHERE id = ?",
            (str(user_id),),
        ).fetchone()
    if row is None or row["created_at"] is None:
        return None
    try:
        stamp = float(row["created_at"])
    except (TypeError, ValueError):
        return None
    return stamp if stamp > 0 else None


def year_numbers(db: Any, *, user_id: str, year: int) -> Dict[str, Any]:
    rollup = build_year_rollup(db, user_id=user_id, year=year)
    genres = _combined_genre_counts(rollup)
    return {
        "year": year,
        "films": int(rollup.unique_movies or rollup.movie_completions or 0),
        "episodes": int(rollup.unique_episodes or rollup.episode_completions or 0),
        "hours": round(int(rollup.catalog_minutes or 0) / 60.0, 1),
        "top_genre": genres.most_common(1)[0][0] if genres else None,
        "longest_streak_days": _longest_streak_days(
            _year_completion_times(db, user_id=user_id, year=year)
        ),
    }


def build_profile_summary(
    db: Any,
    settings: Settings,
    *,
    user: Any,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    user_id = str(getattr(user, "id", "") or "")
    is_youth = bool(getattr(user, "is_youth", False))
    year = _utc_year(now)
    payload: Dict[str, Any] = {
        **year_numbers(db, user_id=user_id, year=year),
        "recent_titles": recent_titles(
            db, user_id=user_id, user=user, settings=settings, now=now
        ),
        "badges": badges_count(db, user_id=user_id, youth_safe_only=is_youth),
        "curator_note": curator_note_for_profile(
            db, settings, user_id=user_id, is_youth=is_youth
        ),
        "member_since": member_since(db, user_id=user_id),
        "youth_limit": resolve_youth_max_rating(settings) if is_youth else None,
    }
    return payload


def note_is_fresh(generated_at: Any, *, now: Optional[float] = None) -> bool:
    try:
        stamp = float(generated_at or 0)
    except (TypeError, ValueError):
        return False
    return stamp > 0 and (float(now if now is not None else time.time()) - stamp) < NOTE_MAX_AGE_S
