"""Build the 6-card Year in Review payload (strictly per-member, Youth-filtered)."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from projectionist.config_store import Settings
from projectionist.library.cached_art import serialize_library_art
from projectionist.library.db import Database
from projectionist.notifications.good_news import persona_from_db
from projectionist.persona.display import curator_display_name
from projectionist.web.library_privacy import sanitize_library_payload
from projectionist.watch_tracker.models import YearRollup
from projectionist.watch_tracker.rollups import (
    build_year_rollup,
    month_label,
    peak_month,
    year_bounds_ms,
)
from projectionist.year_in_review.recap import format_catalog_hours, ranked_names
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    youth_ceiling_for,
)

MAX_TOP_POSTERS = 3
MAX_TOP_TITLES = 6
MAX_GENRES = 5
MAX_RECOMMENDATIONS = 4


def year_availability(
    year: int, *, now: Optional[float | datetime] = None
) -> Dict[str, Any]:
    """Return December-1 availability metadata for a calendar year.

    Past calendar years are always open. The current calendar year opens on
    December 1 (UTC). Future years are closed.
    """
    if isinstance(now, datetime):
        dt = now.astimezone(timezone.utc) if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    else:
        dt = datetime.fromtimestamp(
            now if now is not None else datetime.now(tz=timezone.utc).timestamp(),
            tz=timezone.utc,
        )
    current_year = int(dt.year)
    opens_on = f"{int(year)}-12-01"
    if int(year) < current_year:
        return {"available": True, "opens_on": opens_on, "reason": None}
    if int(year) > current_year:
        return {"available": False, "opens_on": opens_on, "reason": "future"}
    if dt.month >= 12:
        return {"available": True, "opens_on": opens_on, "reason": None}
    return {"available": False, "opens_on": opens_on, "reason": "before_december"}


def _parse_json_list(raw: Any) -> List[str]:
    if not raw:
        return []
    parsed: Any = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _positive_int(value: Any) -> Optional[int]:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None
    return num if num > 0 else None


def _round_hours(minutes: float) -> float:
    hours = max(0.0, float(minutes)) / 60.0
    if hours >= 10.0:
        return float(int(round(hours)))
    return round(hours, 1)


def _format_hours_number(hours: float) -> str:
    if hours <= 0:
        return "0"
    if hours >= 10.0 or hours.is_integer():
        return str(int(round(hours)))
    text = f"{hours:.1f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _resolve_curator_name(db: Database, *, user_id: str) -> str:
    template_id = None
    persona: Dict[str, Any] = {}
    try:
        template_id = db.get_user_default_persona_id(user_id)
    except Exception:  # noqa: BLE001
        template_id = None
    if template_id:
        try:
            row = db.get_persona_template(str(template_id))
            if isinstance(row, dict) and row:
                persona = row
        except Exception:  # noqa: BLE001
            persona = {}
    if not persona:
        try:
            templates = db.list_persona_templates() or []
            for item in templates:
                if isinstance(item, dict) and item.get("is_default"):
                    persona = item
                    break
            if not persona and templates and isinstance(templates[0], dict):
                persona = templates[0]
        except Exception:  # noqa: BLE001
            persona = {}
    base_name, _ = persona_from_db(db)
    return curator_display_name(base_name, persona or None)


def _fetch_library_meta_by_keys(
    db: Database, rating_keys: Sequence[str]
) -> Dict[str, Dict[str, Any]]:
    keys = sorted({str(k).strip() for k in rating_keys if str(k or "").strip()})
    if not keys:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    with db.connect() as conn:
        placeholders = ",".join("?" for _ in keys)
        rows = conn.execute(
            f"""
            SELECT rating_key, media_type, tmdb_id, tvdb_id, title, year,
                   poster_url, runtime_minutes, genres, content_rating
            FROM library_items
            WHERE rating_key IN ({placeholders})
            """,
            keys,
        ).fetchall()
    for row in rows:
        key = str(row["rating_key"] or "").strip()
        if not key:
            continue
        out[key] = {
            "rating_key": key,
            "media_type": "show" if str(row["media_type"] or "").lower() == "show" else "movie",
            "tmdb_id": _positive_int(row["tmdb_id"]),
            "tvdb_id": _positive_int(row["tvdb_id"]),
            "title": str(row["title"] or "Untitled").strip(),
            "year": _positive_int(row["year"]),
            "poster_url": str(row["poster_url"] or "").strip() or None,
            "runtime_minutes": _positive_int(row["runtime_minutes"]),
            "genres": _parse_json_list(row["genres"]),
            "content_rating": str(row["content_rating"] or "").strip() or None,
            "in_library": True,
        }
    return out


def _prepare_titles_for_viewer(
    items: Sequence[Mapping[str, Any]],
    *,
    user: Any,
    settings: Settings,
) -> List[Dict[str, Any]]:
    """Apply fail-closed Youth filtering and cached-art URL rewriting."""
    ceiling = youth_ceiling_for(user, settings)
    filtered: List[Dict[str, Any]] = []
    for raw in items:
        item = dict(raw)
        if ceiling is not None:
            if not content_rating_allowed(item.get("content_rating"), max_rating=ceiling):
                continue
        filtered.append(item)
    if not filtered:
        return []
    pointed = serialize_library_art(filtered, settings)
    sanitized = sanitize_library_payload(pointed, settings=settings, user=user)
    if not isinstance(sanitized, list):
        return []
    cleaned: List[Dict[str, Any]] = []
    for entry in sanitized:
        if not isinstance(entry, dict):
            continue
        cleaned.append(entry)
    return cleaned


def _favorite_release_year(
    db: Database,
    *,
    user_id: str,
    year: int,
    rollup: YearRollup,
    youth_ceiling: Optional[str],
) -> Tuple[Optional[int], str]:
    """Compute the member's most-watched release year (or top decade fallback)."""
    start_ms, end_ms = year_bounds_ms(int(year))
    year_counts: Counter[int] = Counter()
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT i.year, i.content_rating
            FROM watch_completions c
            JOIN library_items i ON i.rating_key = COALESCE(NULLIF(c.parent_rating_key, ''), c.rating_key)
            WHERE c.user_id = ?
              AND c.superseded_by_completion_id IS NULL
              AND c.completed_at_ms >= ?
              AND c.completed_at_ms < ?
              AND i.year IS NOT NULL
            """,
            (user_id, start_ms, end_ms),
        ).fetchall()
    for row in rows:
        if youth_ceiling is not None and not content_rating_allowed(
            row["content_rating"], max_rating=youth_ceiling
        ):
            continue
        yr = _positive_int(row["year"])
        if yr and 1880 <= yr <= 2100:
            year_counts[yr] += 1

    if year_counts:
        best_year, _ = max(year_counts.items(), key=lambda kv: (kv[1], kv[0]))
        return best_year, str(best_year)

    if rollup.movie_decade_counts:
        best_dec, best_n = max(
            rollup.movie_decade_counts.items(),
            key=lambda kv: (int(kv[1]), -int(kv[0])),
        )
        if int(best_n) > 0:
            return int(best_dec), f"{int(best_dec)}s"

    return None, "—"


def _headline_accent_for_member(
    db: Database,
    *,
    user_id: str,
    year: int,
    rollup: YearRollup,
) -> str:
    """Honest italic second line derived from the member's actual viewing pattern."""
    start_ms, end_ms = year_bounds_ms(int(year))
    after_dark = 0
    total = 0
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
            (user_id, start_ms, end_ms),
        ).fetchall()
    for row in rows:
        ts_ms = int(row["completed_at_ms"] or 0)
        if ts_ms <= 0:
            continue
        total += 1
        hour = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).hour
        if hour >= 20 or hour < 4:
            after_dark += 1

    if total > 0 and (after_dark / total) >= 0.5:
        return "mostly after dark."
    weekend = int(rollup.weekday_counts.get(5, 0)) + int(rollup.weekday_counts.get(6, 0))
    weekday_total = sum(int(v) for v in rollup.weekday_counts.values())
    if weekday_total > 0 and (weekend / weekday_total) >= 0.45:
        return "mostly on weekends."
    if len(rollup.movie_decade_counts) >= 3:
        return "across the decades."
    if rollup.movie_completions > 0 and rollup.episode_completions > 0:
        return "features and series."
    return "at the pictures."


def _combined_genre_counts(rollup: YearRollup) -> Counter[str]:
    combined: Counter[str] = Counter()
    for name, count in (rollup.movie_genre_counts or {}).items():
        if str(name).strip() and int(count) > 0:
            combined[str(name).strip()] += int(count)
    for name, count in (rollup.tv_genre_counts or {}).items():
        if str(name).strip() and int(count) > 0:
            combined[str(name).strip()] += int(count)
    return combined


def _build_genre_shift(
    db: Database,
    *,
    user_id: str,
    year: int,
    rollup: YearRollup,
) -> Dict[str, Any]:
    current = _combined_genre_counts(rollup)
    if not current:
        return {
            "top_genre": None,
            "top_genre_count": 0,
            "previous_rank": None,
            "rank_delta": None,
            "previous_top_genre": None,
            "genre_change": "Not enough genre history yet",
            "genres": [],
        }

    prev_rollup = build_year_rollup(db, user_id=user_id, year=int(year) - 1)
    previous = _combined_genre_counts(prev_rollup)
    prev_ranked = ranked_names(previous, limit=50)
    prev_rank_map = {item["name"].lower(): idx + 1 for idx, item in enumerate(prev_ranked)}
    prev_count_map = {item["name"].lower(): int(item["count"]) for item in prev_ranked}
    prev_top = prev_ranked[0]["name"] if prev_ranked else None

    ranked = ranked_names(current, limit=MAX_GENRES)
    total_count = sum(current.values()) or 1
    top = ranked[0]
    top_name = str(top["name"])
    top_count = int(top["count"])
    prev_rank = prev_rank_map.get(top_name.lower())
    rank_delta = (prev_rank - 1) if prev_rank is not None else None

    if prev_rank is None:
        if prev_ranked:
            genre_change = f"New at #1 this year (replaced {prev_top})"
        else:
            genre_change = "Your #1 genre this year"
    elif prev_rank == 1:
        genre_change = "Held #1 two years running"
    else:
        genre_change = f"Up from #{prev_rank} last year"

    genres_breakdown: List[Dict[str, Any]] = []
    for item in ranked:
        name = str(item["name"])
        count = int(item["count"])
        share_pct = int(round((count / total_count) * 100))
        genres_breakdown.append(
            {
                "name": name,
                "count": count,
                "share_pct": share_pct,
                "prev_count": prev_count_map.get(name.lower(), 0),
                "prev_rank": prev_rank_map.get(name.lower()),
            }
        )

    return {
        "top_genre": top_name,
        "top_genre_count": top_count,
        "previous_rank": prev_rank,
        "rank_delta": rank_delta,
        "previous_top_genre": prev_top,
        "genre_change": genre_change,
        "genres": genres_breakdown,
    }


def _build_live_nights(
    db: Database,
    *,
    user_id: str,
    year: int,
    signals: Mapping[str, Any],
) -> Dict[str, Any]:
    start_ms, end_ms = year_bounds_ms(int(year))
    start_s = start_ms / 1000.0
    end_s = end_ms / 1000.0
    live_nights = int(signals.get("live_sessions") or 0)
    live_hours = 0.0
    top_channel: Optional[str] = None

    with db.connect() as conn:
        tables = {
            str(r["name"])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for candidate in ("live_channel_sessions", "live_watch_sessions", "live_sessions"):
            if candidate not in tables:
                continue
            cols = {
                str(r["name"])
                for r in conn.execute(f"PRAGMA table_info({candidate})").fetchall()
            }
            if "user_id" not in cols:
                continue
            time_col = (
                "started_at"
                if "started_at" in cols
                else ("created_at" if "created_at" in cols else None)
            )
            if not time_col:
                continue
            count_row = conn.execute(
                f"""
                SELECT COUNT(*) AS c FROM {candidate}
                WHERE user_id = ? AND {time_col} >= ? AND {time_col} < ?
                """,
                (user_id, start_s, end_s),
            ).fetchone()
            live_nights = max(live_nights, int(count_row["c"] if count_row else 0))

            dur_col = (
                "duration_seconds"
                if "duration_seconds" in cols
                else ("duration_s" if "duration_s" in cols else None)
            )
            if dur_col:
                dur_row = conn.execute(
                    f"""
                    SELECT COALESCE(SUM({dur_col}), 0) AS s FROM {candidate}
                    WHERE user_id = ? AND {time_col} >= ? AND {time_col} < ?
                    """,
                    (user_id, start_s, end_s),
                ).fetchone()
                secs = float(dur_row["s"] if dur_row else 0)
                live_hours = _round_hours(secs / 60.0)
            elif "ended_at" in cols:
                dur_row = conn.execute(
                    f"""
                    SELECT COALESCE(SUM(MAX(0, ended_at - {time_col})), 0) AS s FROM {candidate}
                    WHERE user_id = ? AND {time_col} >= ? AND {time_col} < ?
                      AND ended_at IS NOT NULL
                    """,
                    (user_id, start_s, end_s),
                ).fetchone()
                secs = float(dur_row["s"] if dur_row else 0)
                live_hours = _round_hours(secs / 60.0)

            chan_col = (
                "channel_name"
                if "channel_name" in cols
                else ("channel_title" if "channel_title" in cols else None)
            )
            if chan_col:
                ch_row = conn.execute(
                    f"""
                    SELECT {chan_col} AS ch, COUNT(*) AS c FROM {candidate}
                    WHERE user_id = ? AND {time_col} >= ? AND {time_col} < ?
                      AND {chan_col} IS NOT NULL AND trim({chan_col}) != ''
                    GROUP BY {chan_col}
                    ORDER BY c DESC, ch ASC
                    LIMIT 1
                    """,
                    (user_id, start_s, end_s),
                ).fetchone()
                if ch_row and ch_row["ch"]:
                    top_channel = str(ch_row["ch"]).strip()
            break

    if live_nights > 0:
        headline_accent = "channels on in the room."
        channel_bit = f" Most often on {top_channel}." if top_channel else ""
        note = (
            f"You tuned into Live {live_nights} time{'s' if live_nights != 1 else ''}"
            f"{channel_bit} Channels as a living room, not a queue."
        )
    else:
        headline_accent = "waiting in the wings."
        note = (
            "No Live nights on record this year — Live channels are always running "
            "whenever you want something already playing."
        )

    return {
        "live_nights": live_nights,
        "live_hours": live_hours,
        "top_channel": top_channel,
        "headline_accent": headline_accent,
        "note": note,
    }


def _build_household_together(db: Database, *, year: int) -> Dict[str, Any]:
    """Aggregate household totals ONLY — strictly zero titles or member names."""
    start_ms, end_ms = year_bounds_ms(int(year))
    household_titles_count = 0
    active_members_count = 0
    together_nights = 0
    total_minutes = 0

    with db.connect() as conn:
        tables = {
            str(r["name"])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "watch_completions" in tables and "users" in tables:
            summary = conn.execute(
                """
                SELECT COUNT(*) AS finishes,
                       COUNT(DISTINCT c.user_id) AS members
                FROM watch_completions c
                JOIN users u ON u.id = c.user_id
                WHERE c.superseded_by_completion_id IS NULL
                  AND c.completed_at_ms >= ?
                  AND c.completed_at_ms < ?
                  AND COALESCE(u.role, 'member') != 'guest'
                """,
                (start_ms, end_ms),
            ).fetchone()
            if summary:
                household_titles_count = int(summary["finishes"] or 0)
                active_members_count = int(summary["members"] or 0)

            nights_row = conn.execute(
                """
                SELECT COUNT(*) AS nights FROM (
                    SELECT strftime('%Y-%m-%d', c.completed_at_ms / 1000, 'unixepoch') AS utc_day
                    FROM watch_completions c
                    JOIN users u ON u.id = c.user_id
                    WHERE c.superseded_by_completion_id IS NULL
                      AND c.completed_at_ms >= ?
                      AND c.completed_at_ms < ?
                      AND COALESCE(u.role, 'member') != 'guest'
                    GROUP BY utc_day
                    HAVING COUNT(DISTINCT c.user_id) >= 2
                )
                """,
                (start_ms, end_ms),
            ).fetchone()
            if nights_row:
                together_nights = int(nights_row["nights"] or 0)

            if "library_items" in tables:
                movie_mins_row = conn.execute(
                    """
                    SELECT COALESCE(SUM(i.runtime_minutes), 0) AS mins
                    FROM watch_completions c
                    JOIN users u ON u.id = c.user_id
                    JOIN library_items i ON i.rating_key = c.rating_key
                    WHERE c.media_type = 'movie'
                      AND c.superseded_by_completion_id IS NULL
                      AND c.completed_at_ms >= ?
                      AND c.completed_at_ms < ?
                      AND COALESCE(u.role, 'member') != 'guest'
                      AND i.runtime_minutes IS NOT NULL
                    """,
                    (start_ms, end_ms),
                ).fetchone()
                if movie_mins_row:
                    total_minutes += int(movie_mins_row["mins"] or 0)

            if "library_episodes" in tables:
                ep_mins_row = conn.execute(
                    """
                    SELECT COALESCE(SUM(e.runtime_minutes), 0) AS mins
                    FROM watch_completions c
                    JOIN users u ON u.id = c.user_id
                    JOIN library_episodes e ON e.rating_key = c.rating_key
                    WHERE c.media_type != 'movie'
                      AND c.superseded_by_completion_id IS NULL
                      AND c.completed_at_ms >= ?
                      AND c.completed_at_ms < ?
                      AND COALESCE(u.role, 'member') != 'guest'
                      AND e.runtime_minutes IS NOT NULL
                    """,
                    (start_ms, end_ms),
                ).fetchone()
                if ep_mins_row:
                    total_minutes += int(ep_mins_row["mins"] or 0)

    household_hours = _round_hours(total_minutes)
    if together_nights > 0:
        note = (
            f"Across the household, screens lit up together on {together_nights} "
            f"shared night{'s' if together_nights != 1 else ''}. "
            "Only aggregate totals are shown here — everyone's own titles stay private."
        )
    elif household_titles_count > 0:
        note = (
            "Household totals combine everyone's hours and finishes for the year — "
            "individual titles and watch history stay strictly private to each member."
        )
    else:
        note = "Household totals appear here once members finish titles this year."

    return {
        "household_hours": household_hours,
        "household_titles_count": household_titles_count,
        "active_members_count": active_members_count,
        "together_nights": together_nights,
        "note": note,
    }


def _build_top_titles(
    db: Database,
    *,
    rollup: YearRollup,
    signals: Mapping[str, Any],
    user: Any,
    settings: Settings,
) -> Dict[str, Any]:
    ratings = list(signals.get("ratings") or [])
    candidate_keys: List[str] = []
    for row in ratings:
        key = str(row.get("rating_key") or "").strip()
        if key:
            candidate_keys.append(key)
    for t in list(rollup.top_movies) + list(rollup.top_shows):
        if t.rating_key:
            candidate_keys.append(str(t.rating_key))
    meta_by_key = _fetch_library_meta_by_keys(db, candidate_keys)

    rollup_by_key: Dict[str, Any] = {}
    for t in list(rollup.top_movies) + list(rollup.top_shows):
        rollup_by_key[str(t.rating_key)] = t

    raw_items: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def _append_title(
        *,
        rating_key: str,
        title: str,
        media_type: str,
        year: Optional[int],
        poster_url: Optional[str],
        stars: Optional[float] = None,
        completions: int = 1,
        is_rewatch: bool = False,
    ) -> None:
        key = str(rating_key or "").strip()
        identity = key or title.lower()
        if not title or identity in seen:
            return
        seen.add(identity)
        lib = meta_by_key.get(key) or {}
        resolved_media = (
            lib.get("media_type")
            or ("show" if media_type in ("show", "episode") else "movie")
        )
        runtime = lib.get("runtime_minutes")
        minutes = int(runtime) * max(1, int(completions)) if runtime else None
        raw_items.append(
            {
                "rating_key": key,
                "media_type": resolved_media,
                "tmdb_id": lib.get("tmdb_id"),
                "tvdb_id": lib.get("tvdb_id"),
                "title": str(lib.get("title") or title),
                "year": lib.get("year") if lib.get("year") is not None else year,
                "poster_url": lib.get("poster_url") or poster_url,
                "content_rating": lib.get("content_rating"),
                "in_library": bool(lib),
                "stars": stars,
                "minutes": minutes,
                "completions": int(completions),
                "is_rewatch": bool(is_rewatch),
            }
        )

    for row in ratings:
        key = str(row.get("rating_key") or "").strip()
        matched = rollup_by_key.get(key)
        _append_title(
            rating_key=key,
            title=str(row.get("title") or (matched.title if matched else "")),
            media_type=(matched.media_type if matched else "movie"),
            year=(matched.year if matched else row.get("year")),
            poster_url=(matched.poster_url if matched else row.get("poster_url")),
            stars=float(row["stars"]) if row.get("stars") is not None else None,
            completions=int(matched.completions) if matched else 1,
            is_rewatch=bool(matched.is_rewatch) if matched else False,
        )

    for t in list(rollup.top_movies) + list(rollup.top_shows):
        _append_title(
            rating_key=str(t.rating_key),
            title=str(t.title),
            media_type=str(t.media_type),
            year=t.year,
            poster_url=t.poster_url,
            completions=int(t.completions),
            is_rewatch=bool(t.is_rewatch),
        )

    items = _prepare_titles_for_viewer(raw_items, user=user, settings=settings)[:MAX_TOP_TITLES]
    rewatch_count = sum(1 for t in rollup.top_movies if t.is_rewatch)

    if any(i.get("stars") is not None for i in items):
        headline_accent = "the ones you rated highest."
    elif rewatch_count > 0:
        headline_accent = "worth the return trip."
    else:
        headline_accent = "the standouts on your screen."

    subtitle = (
        f"{int(rollup.movie_completions)} movie finish{'es' if rollup.movie_completions != 1 else ''}"
        f" and {int(rollup.unique_episodes or rollup.episode_completions)} "
        f"episode{'s' if (rollup.unique_episodes or rollup.episode_completions) != 1 else ''}"
        + (
            f" across {int(rollup.unique_shows)} show{'s' if rollup.unique_shows != 1 else ''}."
            if rollup.unique_shows
            else "."
        )
    )

    return {
        "headline": "Top titles",
        "headline_accent": headline_accent,
        "subtitle": subtitle,
        "items": items,
        "total_movies": int(rollup.movie_completions),
        "total_shows": int(rollup.unique_shows),
        "total_episodes": int(rollup.unique_episodes or rollup.episode_completions),
        "rewatch_count": rewatch_count,
    }


def _build_next_year_recommendations(
    db: Database,
    *,
    user_id: str,
    top_genres: Sequence[str],
    user: Any,
    settings: Settings,
) -> Dict[str, Any]:
    """Select 3–4 unseen library titles for this member, respecting Youth gate."""
    ceiling = youth_ceiling_for(user, settings)
    preferred_lower = {g.lower(): idx for idx, g in enumerate(top_genres[:3])}

    with db.connect() as conn:
        seen_rows = conn.execute(
            """
            SELECT DISTINCT rating_key, parent_rating_key
            FROM watch_completions
            WHERE user_id = ?
              AND superseded_by_completion_id IS NULL
            """,
            (user_id,),
        ).fetchall()
        watched_keys: Set[str] = set()
        for row in seen_rows:
            if row["rating_key"]:
                watched_keys.add(str(row["rating_key"]))
            if row["parent_rating_key"]:
                watched_keys.add(str(row["parent_rating_key"]))

        where_clauses = ["media_type IN ('movie', 'show')"]
        params: List[Any] = []
        if ceiling is not None:
            from projectionist.youth.grants import youth_rating_sql

            youth_sql, youth_params = youth_rating_sql(
                db,
                max_rating=ceiling,
                member_id=str(user_id or ""),
                column="content_rating",
            )
            where_clauses.append(f"({youth_sql})")
            params.extend(youth_params)

        rows = conn.execute(
            f"""
            SELECT rating_key, media_type, tmdb_id, tvdb_id, title, year,
                   poster_url, runtime_minutes, genres, content_rating,
                   vote_average, plex_user_rating_stars
            FROM library_items
            WHERE {" AND ".join(where_clauses)}
            ORDER BY COALESCE(vote_average, 0) DESC, year DESC, title ASC
            LIMIT 80
            """,
            params,
        ).fetchall()

    scored: List[Tuple[Tuple[int, float, int], Dict[str, Any]]] = []
    for row in rows:
        key = str(row["rating_key"] or "").strip()
        if not key or key in watched_keys:
            continue
        genres = _parse_json_list(row["genres"])
        matched_genre: Optional[str] = None
        best_genre_rank = 99
        for g in genres:
            rank = preferred_lower.get(g.lower())
            if rank is not None and rank < best_genre_rank:
                best_genre_rank = rank
                matched_genre = g
        vote = float(row["vote_average"] or 0.0)
        yr = _positive_int(row["year"]) or 0
        has_poster = 1 if str(row["poster_url"] or "").strip() else 0
        reason = (
            f"Matches your {matched_genre} streak"
            if matched_genre
            else ("Unseen in your library" if not top_genres else "Something fresh in the library")
        )
        candidate = {
            "rating_key": key,
            "media_type": "show" if str(row["media_type"] or "").lower() == "show" else "movie",
            "tmdb_id": _positive_int(row["tmdb_id"]),
            "tvdb_id": _positive_int(row["tvdb_id"]),
            "title": str(row["title"] or "Untitled").strip(),
            "year": _positive_int(row["year"]),
            "runtime_minutes": _positive_int(row["runtime_minutes"]),
            "genres": genres[:3],
            "poster_url": str(row["poster_url"] or "").strip() or None,
            "content_rating": str(row["content_rating"] or "").strip() or None,
            "in_library": True,
            "reason": reason,
        }
        sort_key = (
            1 if matched_genre else 0,
            has_poster * 2.0 + vote,
            yr,
        )
        scored.append((sort_key, candidate))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    raw_picks = [item for _, item in scored[:MAX_RECOMMENDATIONS]]
    picks = _prepare_titles_for_viewer(raw_picks, user=user, settings=settings)

    return {
        "headline": "Next year, try…",
        "headline_accent": "waiting on your shelf.",
        "subtitle": (
            "Unseen picks from the library, chosen for what you gravitated toward this year."
            if picks
            else "Once your library has unseen titles waiting, your curator will line up picks for next year here."
        ),
        "recommendations": picks,
    }


def _default_curator_quote(
    *,
    rollup: YearRollup,
    genre_shift: Mapping[str, Any],
    favorite_year_label: str,
) -> str:
    top_genre = str(genre_shift.get("top_genre") or "").strip()
    peak = peak_month(dict(rollup.monthly_counts or {}))
    peak_name = month_label(peak[0]) if peak else ""
    if top_genre and peak_name:
        return (
            f"{peak_name} was your busiest stretch, and {top_genre} kept pulling you back. "
            "I've lined up a few unseen titles on your shelf for January."
        )
    if top_genre:
        return (
            f"You kept coming back to {top_genre} this year. "
            "Let's try a few fresh picks from the shelf when the new year opens."
        )
    if favorite_year_label and favorite_year_label != "—":
        return (
            f"You kept finding your way back to {favorite_year_label}. "
            "Here's to another year at the pictures."
        )
    return "A quiet, personal year on your screen — and plenty of unseen titles waiting for next year."


def build_year_in_review_cards(
    db: Database,
    *,
    user: Any,
    year: int,
    rollup: YearRollup,
    signals: Mapping[str, Any],
    settings: Settings,
    curator_name: Optional[str] = None,
    curator_quote: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble the 6 full-screen Year in Review cards for one member."""
    user_id = str(
        user.get("id") if isinstance(user, Mapping) else getattr(user, "id", "")
    ).strip()
    youth_ceiling = youth_ceiling_for(user, settings)

    genre_shift = _build_genre_shift(db, user_id=user_id, year=year, rollup=rollup)
    live_card = _build_live_nights(db, user_id=user_id, year=year, signals=signals)
    top_titles = _build_top_titles(
        db, rollup=rollup, signals=signals, user=user, settings=settings
    )
    household_card = _build_household_together(db, year=year)
    top_genre_names = [
        str(g["name"]) for g in (genre_shift.get("genres") or []) if g.get("name")
    ]
    next_year_card = _build_next_year_recommendations(
        db,
        user_id=user_id,
        top_genres=top_genre_names,
        user=user,
        settings=settings,
    )

    fav_year, fav_year_label = _favorite_release_year(
        db,
        user_id=user_id,
        year=year,
        rollup=rollup,
        youth_ceiling=youth_ceiling,
    )
    hours_watched = _round_hours(rollup.catalog_minutes)
    hours_label = (
        format_catalog_hours(rollup.catalog_minutes)
        if rollup.catalog_minutes > 0
        else _format_hours_number(hours_watched)
    )
    resolved_curator = str(curator_name or "").strip() or _resolve_curator_name(
        db, user_id=user_id
    )
    resolved_quote = str(curator_quote or "").strip() or _default_curator_quote(
        rollup=rollup,
        genre_shift=genre_shift,
        favorite_year_label=fav_year_label,
    )
    headline_accent = _headline_accent_for_member(
        db, user_id=user_id, year=year, rollup=rollup
    )

    overview_card = {
        "hours_watched": hours_watched,
        "hours_label": hours_label,
        "headline_accent": headline_accent,
        "titles_finished": int(rollup.completion_count),
        "unique_titles": int(rollup.unique_titles),
        "movies_finished": int(rollup.movie_completions),
        "episodes_finished": int(rollup.unique_episodes or rollup.episode_completions),
        "shows_watched": int(rollup.unique_shows),
        "favorite_year": fav_year,
        "favorite_year_label": fav_year_label,
        "live_nights": int(live_card["live_nights"]),
        "top_genre": genre_shift.get("top_genre"),
        "genre_change": genre_shift.get("genre_change"),
        "curator_quote": resolved_quote,
        "curator_name": resolved_curator,
        "top_posters": list(top_titles["items"][:MAX_TOP_POSTERS]),
    }

    return {
        "overview": overview_card,
        "top_titles": top_titles,
        "genre_shift": genre_shift,
        "live_nights": live_card,
        "household_together": household_card,
        "next_year": next_year_card,
    }


def scrub_reel_for_youth(
    db: Database,
    reel: Optional[Dict[str, Any]],
    *,
    user: Any,
    settings: Settings,
) -> Optional[Dict[str, Any]]:
    """Strip any over-ceiling titles from legacy reel sections for Youth accounts."""
    if not isinstance(reel, dict):
        return reel
    ceiling = youth_ceiling_for(user, settings)
    if ceiling is None:
        return reel

    keys: Set[str] = set()
    raw_rollup = reel.get("rollup")
    rollup: Dict[str, Any] = raw_rollup if isinstance(raw_rollup, dict) else {}
    for field in ("top_movies", "top_shows", "peak_month_titles"):
        for item in rollup.get(field) or []:
            if isinstance(item, Mapping) and item.get("rating_key"):
                keys.add(str(item["rating_key"]))
    raw_recap = reel.get("recap")
    recap: Dict[str, Any] = raw_recap if isinstance(raw_recap, dict) else {}
    for field in ("top_movies", "top_shows"):
        for item in recap.get(field) or []:
            if isinstance(item, Mapping) and item.get("rating_key"):
                keys.add(str(item["rating_key"]))
    peak_month_obj = recap.get("peak_month")
    if isinstance(peak_month_obj, Mapping):
        for item in peak_month_obj.get("titles") or []:
            if isinstance(item, Mapping) and item.get("rating_key"):
                keys.add(str(item["rating_key"]))
    for single_key in ("rewatch", "binge"):
        single_val = recap.get(single_key)
        if isinstance(single_val, Mapping) and single_val.get("rating_key"):
            keys.add(str(single_val["rating_key"]))
    for ch in reel.get("chapters") or []:
        if isinstance(ch, Mapping):
            for p in ch.get("posters") or []:
                if isinstance(p, Mapping) and p.get("rating_key"):
                    keys.add(str(p["rating_key"]))

    meta = _fetch_library_meta_by_keys(db, sorted(keys))
    blocked_titles: Set[str] = set()

    def _allowed(entry: Any) -> bool:
        if not isinstance(entry, Mapping):
            return False
        rk = str(entry.get("rating_key") or "").strip()
        rating = entry.get("content_rating")
        if rating is None and rk and rk in meta:
            rating = meta[rk].get("content_rating")
        ok = content_rating_allowed(rating, max_rating=ceiling)
        if not ok:
            title_text = str(entry.get("title") or "").strip()
            if title_text:
                blocked_titles.add(title_text)
        return ok

    out = dict(reel)
    if isinstance(rollup, dict) and rollup:
        clean_rollup = dict(rollup)
        for field in ("top_movies", "top_shows", "peak_month_titles"):
            if isinstance(clean_rollup.get(field), list):
                clean_rollup[field] = [x for x in clean_rollup[field] if _allowed(x)]
        out["rollup"] = clean_rollup
    if isinstance(recap, dict) and recap:
        clean_recap = dict(recap)
        for field in ("top_movies", "top_shows"):
            if isinstance(clean_recap.get(field), list):
                clean_recap[field] = [x for x in clean_recap[field] if _allowed(x)]
        if isinstance(clean_recap.get("peak_month"), Mapping):
            pm = dict(clean_recap["peak_month"])
            if isinstance(pm.get("titles"), list):
                pm["titles"] = [x for x in pm["titles"] if _allowed(x)]
            clean_recap["peak_month"] = pm
        for single_key in ("rewatch", "binge"):
            single_val = clean_recap.get(single_key)
            if isinstance(single_val, Mapping) and not _allowed(single_val):
                clean_recap[single_key] = None
        out["recap"] = clean_recap
    if isinstance(out.get("chapters"), list):
        clean_chapters = []
        blocked_lower = [t.lower() for t in blocked_titles if t]

        def _mentions_blocked(text: Any) -> bool:
            s = str(text or "").lower()
            return any(bt in s for bt in blocked_lower)

        for ch in out["chapters"]:
            if not isinstance(ch, Mapping):
                continue
            ch_copy = dict(ch)
            if isinstance(ch_copy.get("posters"), list):
                ch_copy["posters"] = [p for p in ch_copy["posters"] if _allowed(p)]
            if blocked_lower:
                if _mentions_blocked(ch_copy.get("body")):
                    kept_names = [
                        str(p.get("title") or "").strip()
                        for p in (ch_copy.get("posters") or [])
                        if isinstance(p, Mapping) and str(p.get("title") or "").strip()
                    ]
                    if kept_names:
                        ch_copy["body"] = f"Highlights on your screen: {', '.join(kept_names[:3])}."
                    else:
                        ch_copy["body"] = "Highlights from your year on screen."
                if isinstance(ch_copy.get("stat_lines"), list):
                    ch_copy["stat_lines"] = [
                        line for line in ch_copy["stat_lines"] if not _mentions_blocked(line)
                    ]
            clean_chapters.append(ch_copy)
        out["chapters"] = clean_chapters
    return out
