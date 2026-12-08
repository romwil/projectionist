"""Member-scoped enrichment for Title detail (and shared curator summary).

Assembles the viewer's curator identity, a specific per-member reason from
their own watch history (never a generic fallback), per-member resume state
(never household-wide ``view_offset_ms``), watchlist membership, and cached
playability badges (4K / HDR only when already present on disk).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_DEFAULT_CURATOR_NAME = "Projectionist"


def _clean_user_dict(user: Any) -> Dict[str, Any]:
    if user is None:
        return {}
    if isinstance(user, Mapping):
        return dict(user)
    default_persona_id = getattr(user, "default_persona_id", None)
    if not default_persona_id:
        default_persona_id = getattr(user, "curator_persona_id", None)
    return {
        "id": getattr(user, "id", None),
        "role": getattr(user, "role", None),
        "display_name": getattr(user, "display_name", None),
        "default_persona_id": default_persona_id,
    }


def _initial_for_name(name: str) -> str:
    for ch in str(name or "").strip():
        if ch.isalnum():
            return ch.upper()
    return "P"


def resolve_member_curator(db: Any, user: Any, settings: Any = None) -> Dict[str, str]:
    """Return ``{name, accent, initial}`` for this member's active curator."""
    from projectionist.mail.kit.curator import curator_for
    from projectionist.mail.kit.model import ACCENT

    name = _DEFAULT_CURATOR_NAME
    accent = ACCENT
    try:
        curator, _voice = curator_for(db, settings, _clean_user_dict(user))
        raw_name = str(getattr(curator, "name", "") or "").strip()
        if raw_name:
            name = raw_name
        raw_accent = str(getattr(curator, "accent", "") or "").strip()
        if _HEX_COLOR_RE.match(raw_accent):
            accent = raw_accent
    except Exception:
        logger.debug("resolve_member_curator fell back to defaults", exc_info=True)
    return {
        "name": name,
        "accent": accent,
        "initial": _initial_for_name(name),
    }


def _find_library_row(db: Any, dumped: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    rating_key = str(dumped.get("rating_key") or dumped.get("plex_rating_key") or "").strip()
    row = None
    if rating_key:
        row = db.library_item_by_rating_key(rating_key)
    if row is None and dumped.get("tmdb_id"):
        try:
            row = db.library_item_by_tmdb(
                int(dumped["tmdb_id"]),
                str(dumped.get("media_type") or "movie"),
            )
        except (TypeError, ValueError):
            row = None
    if row is None and dumped.get("tvdb_id"):
        try:
            row = db.library_item_by_tvdb(int(dumped["tvdb_id"]))
        except (TypeError, ValueError):
            row = None
    if row is None:
        return None
    return dict(row) if not isinstance(row, dict) else row


def _seed_title_by_id(db: Any, seed_id: Any) -> str:
    try:
        item_id = int(seed_id)
    except (TypeError, ValueError):
        return ""
    if item_id <= 0:
        return ""
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT title FROM library_items WHERE id = ?",
                (item_id,),
            ).fetchone()
        if row is not None:
            return str(row["title"] or "").strip()
    except Exception:
        logger.debug("seed title lookup failed for id=%s", item_id, exc_info=True)
    return ""


def resolve_member_reason(
    db: Any,
    settings: Any,
    dumped: Mapping[str, Any],
    *,
    user: Any,
    library_row: Optional[Mapping[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Return a specific member-scoped why-bridge for this title, or ``None``."""
    row = dict(library_row) if library_row is not None else _find_library_row(db, dumped)
    if not row:
        return None
    from projectionist.notifications.recommendation_reasons import named_bridge_for_item
    from projectionist.youth.rating_gate import youth_ceiling_for

    member_id = str(getattr(user, "id", "") or "").strip() or None
    multi_user_enabled = bool(getattr(getattr(settings, "features", None), "multi_user_enabled", False))
    youth_max_rating = youth_ceiling_for(user, settings) if settings is not None else None
    try:
        explanation = named_bridge_for_item(
            db,
            row,
            user_id=member_id,
            multi_user_enabled=multi_user_enabled,
            youth_max_rating=youth_max_rating,
        )
    except Exception:
        logger.debug("resolve_member_reason failed", exc_info=True)
        return None
    if not isinstance(explanation, Mapping):
        return None
    sentence = str(explanation.get("sentence") or "").strip()
    if not sentence:
        return None
    seed_ids = explanation.get("seed_ids") or []
    seed_title = _seed_title_by_id(db, seed_ids[0]) if seed_ids else ""
    return {
        "sentence": sentence,
        "seed_title": seed_title,
        "kind": str(explanation.get("kind") or "watched_bridge"),
    }


def _episode_code(season_number: Any, episode_number: Any) -> str:
    try:
        s = int(season_number)
        e = int(episode_number)
    except (TypeError, ValueError):
        return ""
    if s < 0 or e <= 0:
        return ""
    return f"S{s}E{e}"


def resolve_member_resume(
    db: Any,
    dumped: Mapping[str, Any],
    *,
    user: Any,
    library_row: Optional[Mapping[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Return per-member resume state for a movie or show, or ``None``.

    Reads only ``user_title_progress`` for this member — never household-wide
    ``view_offset_ms`` from ``library_items``. Progress below the resume
    threshold (< 2 min) is ignored so the UI never offers mid-way resume.
    """
    from projectionist.library.member_progress import (
        ensure_table,
        get_progress,
        is_finished,
        show_episode_for_member,
    )
    from projectionist.library.playback import RESUME_THRESHOLD_MS, should_resume_from_offset

    member_id = str(getattr(user, "id", "") or "").strip()
    if not member_id or not dumped.get("in_library"):
        return None

    media_type = str(dumped.get("media_type") or "movie").strip().lower()
    rating_key = str(dumped.get("rating_key") or dumped.get("plex_rating_key") or "").strip()

    if media_type == "movie":
        if not rating_key:
            return None
        prog = get_progress(db, member_id, rating_key)
        if not prog or prog.get("completed"):
            return None
        offset_ms = int(prog.get("offset_ms") or 0)
        total_ms = int(prog.get("duration_ms") or 0)
        if total_ms <= 0:
            runtime_minutes = int(dumped.get("runtime_minutes") or 0)
            if runtime_minutes > 0:
                total_ms = runtime_minutes * 60_000
        if not should_resume_from_offset(offset_ms) or is_finished(offset_ms, total_ms):
            return None
        remaining_ms = max(0, total_ms - offset_ms) if total_ms > 0 else 0
        progress_pct = (
            min(99, max(1, round((offset_ms * 100.0) / total_ms))) if total_ms > 0 else 0
        )
        return {
            "plex_rating_key": rating_key,
            "offset_ms": offset_ms,
            "total_ms": total_ms,
            "remaining_ms": remaining_ms,
            "progress_pct": progress_pct,
        }

    if media_type == "show":
        show_item_id = dumped.get("library_item_id")
        if show_item_id is None and library_row is not None:
            show_item_id = library_row.get("id")
        try:
            show_id = int(show_item_id) if show_item_id is not None else 0
        except (TypeError, ValueError):
            show_id = 0
        if show_id <= 0:
            return None
        # Only offer "Resume SxEy" if this member has any progress on this show.
        with db.connect() as conn:
            ensure_table(conn)
            has_any = conn.execute(
                """
                SELECT 1 FROM user_title_progress p
                LEFT JOIN library_episodes e ON e.rating_key = p.rating_key
                WHERE p.user_id = ? AND COALESCE(p.show_item_id, e.show_item_id) = ?
                  AND (p.completed = 1 OR p.offset_ms >= ?)
                LIMIT 1
                """,
                (member_id, show_id, RESUME_THRESHOLD_MS),
            ).fetchone()
        if has_any is None:
            return None
        ep = show_episode_for_member(db, member_id, show_id)
        if ep is None:
            return None
        ep_dict = dict(ep)
        ep_key = str(ep_dict.get("rating_key") or "").strip()
        if not ep_key:
            return None
        ep_prog = get_progress(db, member_id, ep_key)
        raw_offset = int((ep_prog or {}).get("offset_ms") or 0)
        offset_ms = raw_offset if (ep_prog and not ep_prog.get("completed") and should_resume_from_offset(raw_offset)) else 0
        total_ms = int((ep_prog or {}).get("duration_ms") or ep_dict.get("duration_ms") or 0)
        remaining_ms = max(0, total_ms - offset_ms) if total_ms > 0 else 0
        progress_pct = (
            min(99, max(1, round((offset_ms * 100.0) / total_ms)))
            if (total_ms > 0 and offset_ms > 0)
            else 0
        )
        season_number = ep_dict.get("season_number")
        episode_number = ep_dict.get("episode_number")
        return {
            "plex_rating_key": ep_key,
            "offset_ms": offset_ms,
            "total_ms": total_ms,
            "remaining_ms": remaining_ms,
            "progress_pct": progress_pct,
            "season_number": season_number,
            "episode_number": episode_number,
            "episode_code": _episode_code(season_number, episode_number),
            "episode_title": str(ep_dict.get("title") or "").strip(),
        }

    return None


def resolve_member_on_list(
    db: Any,
    settings: Any,
    dumped: Mapping[str, Any],
    *,
    user: Any,
) -> Tuple[bool, Optional[str]]:
    """Return ``(on_list, watchlist_pin_id)`` for this member and title."""
    multi_user_enabled = bool(getattr(getattr(settings, "features", None), "multi_user_enabled", False))
    user_id = getattr(user, "id", None) if multi_user_enabled else None
    try:
        pins = db.list_watchlist_pins(user_id=user_id)
    except Exception:
        logger.debug("resolve_member_on_list failed", exc_info=True)
        return False, None

    media_type = str(dumped.get("media_type") or "").strip().lower()
    tmdb_id = dumped.get("tmdb_id")
    tvdb_id = dumped.get("tvdb_id")
    rating_key = str(dumped.get("rating_key") or dumped.get("plex_rating_key") or "").strip()

    for pin in pins:
        pin_media = str(pin.get("media_type") or "").strip().lower()
        if media_type and pin_media and pin_media != media_type:
            continue
        if tmdb_id is not None and pin.get("tmdb_id") is not None:
            try:
                if int(pin["tmdb_id"]) == int(tmdb_id):
                    return True, str(pin.get("id") or "")
            except (TypeError, ValueError):
                pass
        if tvdb_id is not None and pin.get("tvdb_id") is not None:
            try:
                if int(pin["tvdb_id"]) == int(tvdb_id):
                    return True, str(pin.get("id") or "")
            except (TypeError, ValueError):
                pass
        if rating_key and str(pin.get("plex_rating_key") or "").strip() == rating_key:
            return True, str(pin.get("id") or "")
    return False, None


def resolve_cached_playability_badges(
    data_dir: Any,
    rating_key: str,
) -> Optional[Dict[str, Any]]:
    """Return cached 4K/HDR badge metadata from playability.json without probing."""
    key = str(rating_key or "").strip()
    if not key or not data_dir:
        return None
    try:
        from projectionist.engine.playability import load_playability_report, report_path

        if not report_path(Path(data_dir)).is_file():
            return None
        report = load_playability_report(Path(data_dir))
    except Exception:
        logger.debug("resolve_cached_playability_badges failed", exc_info=True)
        return None
    if not isinstance(report, Mapping):
        return None

    for block in report.get("profiles") or []:
        if not isinstance(block, Mapping):
            continue
        for row in block.get("titles") or []:
            if not isinstance(row, Mapping):
                continue
            if str(row.get("rating_key") or "").strip() != key:
                continue
            resolution = str(row.get("resolution") or "").strip()
            hdr_raw = str(row.get("hdr") or "").strip()
            is_hdr = bool(row.get("video_hdr") or hdr_raw)
            res_low = resolution.lower()
            is_4k = ("4k" in res_low) or ("2160" in res_low)
            if not (is_4k or is_hdr or resolution):
                return None
            return {
                "is_4k": is_4k,
                "is_hdr": is_hdr,
                "resolution": resolution,
                "hdr": hdr_raw or ("HDR" if is_hdr else ""),
            }
    return None


def attach_title_member_context(
    db: Any,
    settings: Any,
    dumped: Dict[str, Any],
    *,
    user: Any,
    data_dir: Any = None,
) -> Dict[str, Any]:
    """Attach member-scoped Title detail fields onto ``dumped`` in place."""
    library_row = _find_library_row(db, dumped) if dumped.get("in_library") else None
    dumped["curator"] = resolve_member_curator(db, user, settings=settings)
    dumped["reason"] = resolve_member_reason(
        db,
        settings,
        dumped,
        user=user,
        library_row=library_row,
    )
    dumped["resume"] = resolve_member_resume(
        db,
        dumped,
        user=user,
        library_row=library_row,
    )
    on_list, pin_id = resolve_member_on_list(db, settings, dumped, user=user)
    dumped["on_list"] = on_list
    dumped["watchlist_pin_id"] = pin_id
    rating_key = str(dumped.get("rating_key") or dumped.get("plex_rating_key") or "").strip()
    dumped["playability"] = (
        resolve_cached_playability_badges(data_dir, rating_key)
        if dumped.get("in_library") and rating_key
        else None
    )
    return dumped
