"""Rooms: the household's named screens and active remote status (SES-002 / 11j).

A room is a paired screen. Handhelds are not rooms. Every signed-in member can
read the room list; playback details (`now_playing`, `started_by`, `session_id`)
are included only when the caller is allowed to read that room's active session
and pass the Youth rating gate when applicable.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Optional

from projectionist.library.cached_art import art_route
from projectionist.library.db._shared import begin_immediate
from projectionist.sessions.live import estimate_playhead, server_time_ms
from projectionist.sessions.browser_tabs import TAB_KIND, list_live_tabs, tab_signed_in_user
from projectionist.sessions.shared import (
    SharedSession,
    can_read,
    get_shared_session_for_screen,
)

_DEVICE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

SCREEN_KIND = "tv"
HOST_KINDS = frozenset({"tv", "mac", "ipad"})


class RoomError(Exception):
    def __init__(self, detail: str, *, status_code: int = 400, code: str = "room_error") -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = int(status_code)
        self.code = code


def room_name(raw: str) -> str:
    text = " ".join(str(raw or "").split())
    if not text:
        raise RoomError("A room needs a name.")
    return text[:40]


def _row_cell(row: Any, key: str) -> Any:
    if row is None:
        return None
    if isinstance(row, Mapping):
        return row.get(key)
    try:
        keys = row.keys()
    except AttributeError:
        return None
    return row[key] if key in keys else None


def _row_kind(row: Any) -> str:
    raw = _row_cell(row, "kind")
    if raw is None or str(raw).strip() == "":
        return SCREEN_KIND
    return str(raw)


def _positive_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None
    return num if num > 0 else None


def _poster_route_for_row(row: Any, fallback_rating_key: str = "") -> Optional[str]:
    if row is None:
        return None
    media_type = str(_row_cell(row, "media_type") or "").strip().lower()
    if media_type == "episode":
        media_type = "show"
    if media_type not in {"movie", "show"}:
        return None
    tmdb_id = _positive_int(_row_cell(row, "tmdb_id"))
    if tmdb_id:
        return art_route(media_type, "tmdb", str(tmdb_id), "poster")
    rating_key = str(_row_cell(row, "rating_key") or fallback_rating_key or "").strip()
    if rating_key:
        return art_route(media_type, "rating_key", rating_key, "poster")
    if media_type == "show":
        tvdb_id = _positive_int(_row_cell(row, "tvdb_id"))
        if tvdb_id:
            return art_route("show", "tvdb", str(tvdb_id), "poster")
    return None


def _lookup_episode_and_show(db: Any, rating_key: str) -> tuple[Any, Any]:
    key = str(rating_key or "").strip()
    if not key:
        return None, None
    try:
        with db.connect() as conn:
            ep = conn.execute(
                "SELECT * FROM library_episodes WHERE rating_key = ?",
                (key,),
            ).fetchone()
            if ep is None:
                return None, None
            show_id = _row_cell(ep, "show_item_id")
            show = None
            if show_id is not None:
                show = conn.execute(
                    "SELECT * FROM library_items WHERE id = ?",
                    (show_id,),
                ).fetchone()
            return ep, show
    except Exception:  # noqa: BLE001
        return None, None


def find_next_episode(db: Any, rating_key: str) -> Optional[tuple[str, str]]:
    """Return ``(next_rating_key, content_rating)`` for the next episode in a show, if any."""
    ep, show = _lookup_episode_and_show(db, rating_key)
    if ep is None:
        return None
    show_id = _row_cell(ep, "show_item_id")
    season = _row_cell(ep, "season_number")
    episode = _row_cell(ep, "episode_number")
    if show_id is None or season is None or episode is None:
        return None
    try:
        with db.connect() as conn:
            nxt = conn.execute(
                """
                SELECT rating_key
                FROM library_episodes
                WHERE show_item_id = ?
                  AND rating_key IS NOT NULL
                  AND rating_key != ''
                  AND (
                      season_number > ?
                      OR (season_number = ? AND episode_number > ?)
                  )
                ORDER BY season_number ASC, episode_number ASC
                LIMIT 1
                """,
                (int(show_id), int(season), int(season), int(episode)),
            ).fetchone()
    except Exception:  # noqa: BLE001
        return None
    if nxt is None:
        return None
    next_key = str(_row_cell(nxt, "rating_key") or "").strip()
    if not next_key:
        return None
    rating = str(_row_cell(show, "content_rating") or "") if show is not None else ""
    return next_key, rating


def _title_allowed_for_viewer(
    content_rating: str,
    *,
    user: Any,
    settings: Any,
    db: Any = None,
    rating_key: str = "",
) -> bool:
    if user is None or not bool(getattr(user, "is_youth", False)):
        return True
    if settings is not None:
        from projectionist.youth.apply import title_allowed_for_user

        return bool(
            title_allowed_for_user(
                {"content_rating": content_rating, "rating_key": rating_key},
                user=user,
                settings=settings,
                db=db,
            )
        )
    from projectionist.youth.rating_gate import DEFAULT_YOUTH_MAX_RATING, content_rating_allowed

    return bool(content_rating_allowed(content_rating, max_rating=DEFAULT_YOUTH_MAX_RATING))


def _started_by_name(db: Any, owner_id: str) -> Optional[str]:
    uid = str(owner_id or "").strip()
    if not uid:
        return None
    try:
        row = db.get_user(uid)
    except Exception:  # noqa: BLE001
        return None
    if row is None:
        return None
    name = str(_row_cell(row, "display_name") or "").strip()
    return name or None


def _duration_ms_from_row(row: Any) -> Optional[int]:
    if row is None:
        return None
    dur = _positive_int(_row_cell(row, "duration_ms"))
    if dur:
        return dur
    mins = _positive_int(_row_cell(row, "runtime_minutes"))
    if mins:
        return mins * 60_000
    return None


def _format_episode_subtitle(
    season: Optional[int], episode: Optional[int], episode_title: str
) -> Optional[str]:
    code = ""
    if season is not None and episode is not None:
        code = f"S{season:02d}E{episode:02d}"
    elif episode is not None:
        code = f"E{episode:02d}"
    clean_title = episode_title.strip()
    if code and clean_title:
        return f"{code} · {clean_title}"
    return code or clean_title or None


def build_now_playing(
    db: Any,
    session: SharedSession,
    *,
    user: Any = None,
    settings: Any = None,
    now_ms: Optional[int] = None,
) -> Optional[dict[str, Any]]:
    """Build the viewer-safe ``now_playing`` object for a readable room session."""
    if session.state == "ended":
        return None
    is_youth = bool(getattr(user, "is_youth", False)) if user is not None else False
    if is_youth and session.held_for_ceiling:
        return None

    rating_key = str(session.rating_key or "").strip()
    item_row = None
    if rating_key:
        try:
            item_row = db.library_item_by_rating_key(rating_key)
        except Exception:  # noqa: BLE001
            item_row = None

    ep_row = None
    show_row = None
    if item_row is None and rating_key:
        ep_row, show_row = _lookup_episode_and_show(db, rating_key)

    source_for_rating = item_row if item_row is not None else show_row
    content_rating = str(
        _row_cell(source_for_rating, "content_rating") or session.content_rating or ""
    )
    if not _title_allowed_for_viewer(
        content_rating, user=user, settings=settings, db=db, rating_key=rating_key
    ):
        return None

    current_ms = server_time_ms() if now_ms is None else int(now_ms)
    origin_ms = int(session.updated_at * 1000)
    position_ms = estimate_playhead(session.position_ms, origin_ms, current_ms, session.state)

    title = "Now playing"
    subtitle: Optional[str] = None
    media_type = "movie"
    year: Optional[int] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    episode_title: Optional[str] = None
    show_title: Optional[str] = None
    poster_url: Optional[str] = None
    duration_ms: Optional[int] = None

    if ep_row is not None:
        media_type = "episode"
        season_number = _positive_int(_row_cell(ep_row, "season_number"))
        episode_number = _positive_int(_row_cell(ep_row, "episode_number"))
        ep_title = str(_row_cell(ep_row, "title") or "").strip()
        episode_title = ep_title or None
        parent_title = str(_row_cell(show_row, "title") or "").strip() if show_row is not None else ""
        show_title = parent_title or None
        title = parent_title or ep_title or "Now playing"
        subtitle = _format_episode_subtitle(season_number, episode_number, ep_title)
        year = _positive_int(_row_cell(show_row, "year")) if show_row is not None else None
        duration_ms = _duration_ms_from_row(ep_row)
        poster_url = _poster_route_for_row(show_row)
    elif item_row is not None:
        media_type = str(_row_cell(item_row, "media_type") or "movie").strip().lower() or "movie"
        title = str(_row_cell(item_row, "title") or "").strip() or "Now playing"
        year = _positive_int(_row_cell(item_row, "year"))
        duration_ms = _duration_ms_from_row(item_row)
        poster_url = _poster_route_for_row(item_row, rating_key)

    if duration_ms is not None and duration_ms > 0:
        position_ms = min(position_ms, duration_ms)

    return {
        "rating_key": rating_key,
        "title": title,
        "subtitle": subtitle,
        "media_type": media_type,
        "year": year,
        "season_number": season_number,
        "episode_number": episode_number,
        "episode_title": episode_title,
        "show_title": show_title,
        "poster_url": poster_url,
        "position_ms": position_ms,
        "duration_ms": duration_ms,
        "server_time_ms": current_ms,
        "subtitles_on": str(session.captions_track or "off").lower() != "off",
        "volume": int(session.volume),
        "muted": bool(session.muted),
    }


def _session_role(session: SharedSession, *, viewer_id: str, screen_user_id: str) -> Optional[str]:
    if not viewer_id:
        return None
    if session.owner_id == viewer_id:
        return "owner"
    if screen_user_id and screen_user_id == viewer_id:
        return "screen"
    if viewer_id in session.guest_ids:
        return "guest"
    return None


def list_rooms(db: Any, *, user: Any = None, settings: Any = None) -> list[dict[str, Any]]:
    """Named screens in this household with viewer-scoped playback state."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, user_id, label, kind
            FROM paired_devices
            WHERE revoked_at IS NULL
            ORDER BY label COLLATE NOCASE, id
            """
        ).fetchall()
    viewer_id = str(getattr(user, "id", "") or "") if user is not None else ""
    rooms: list[dict[str, Any]] = []
    for row in rows:
        kind = _row_kind(row)
        if kind not in HOST_KINDS:
            continue
        room_id = str(row["id"])
        screen_user_id = str(_row_cell(row, "user_id") or "")
        entry: dict[str, Any] = {
            "id": room_id,
            "name": str(row["label"] or "Screen"),
            "kind": kind,
            "status": "idle",
            "session_id": None,
            "started_by": None,
            "can_control": False,
            "now_playing": None,
        }
        session = get_shared_session_for_screen(room_id)
        if (
            session is not None
            and session.state != "ended"
            and viewer_id
            and can_read(session, user_id=viewer_id, screen_user_id=screen_user_id)
        ):
            role = _session_role(session, viewer_id=viewer_id, screen_user_id=screen_user_id)
            entry["status"] = "paused" if session.state == "paused" else "playing"
            entry["session_id"] = session.id
            entry["started_by"] = _started_by_name(db, session.owner_id)
            entry["can_control"] = bool(
                role in {"owner", "screen"}
                or (role == "guest" and session.guests_may_remote)
            )
            entry["now_playing"] = build_now_playing(
                db, session, user=user, settings=settings
            )
        rooms.append(entry)
    for tab in list_live_tabs(db):
        room_id = str(tab["id"])
        screen_user_id = str(tab.get("user_id") or "")
        entry = {
            "id": room_id,
            "name": str(tab.get("label") or "This browser"),
            "kind": TAB_KIND,
            "status": "idle",
            "session_id": None,
            "started_by": None,
            "can_control": False,
            "now_playing": None,
        }
        session = get_shared_session_for_screen(room_id)
        if (
            session is not None
            and session.state != "ended"
            and viewer_id
            and can_read(session, user_id=viewer_id, screen_user_id=screen_user_id)
        ):
            role = _session_role(session, viewer_id=viewer_id, screen_user_id=screen_user_id)
            entry["status"] = "paused" if session.state == "paused" else "playing"
            entry["session_id"] = session.id
            entry["started_by"] = _started_by_name(db, session.owner_id)
            entry["can_control"] = bool(
                role in {"owner", "screen"}
                or (role == "guest" and session.guests_may_remote)
            )
            entry["now_playing"] = build_now_playing(
                db, session, user=user, settings=settings
            )
        rooms.append(entry)
    return rooms


def screen_signed_in_user(db: Any, room_id: str) -> str | None:
    """The member signed in on a live screen, or None when it is not a room."""
    device = str(room_id or "").strip().lower()
    if not _DEVICE_ID.match(device):
        return None
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT user_id, kind, revoked_at
            FROM paired_devices
            WHERE id = ?
            """,
            (device,),
        ).fetchone()
    if row is None:
        return tab_signed_in_user(db, device)
    if row["revoked_at"] is not None or _row_kind(row) not in HOST_KINDS:
        return None
    return str(row["user_id"] or "")


def rename_room(db: Any, room_id: str, name: str, *, user_id: str, is_owner: bool) -> dict[str, str]:
    """The household owner, or the member signed in on that screen, may rename it."""
    device = str(room_id or "").strip().lower()
    if not _DEVICE_ID.match(device):
        raise RoomError("That room is not in this household.", status_code=404)
    cleaned = room_name(name)

    def _write() -> dict[str, str]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = conn.execute(
                """
                SELECT id, user_id, label, kind, revoked_at
                FROM paired_devices
                WHERE id = ?
                """,
                (device,),
            ).fetchone()
            if row is None or row["revoked_at"] is not None or _row_kind(row) not in HOST_KINDS:
                raise RoomError("That room is not in this household.", status_code=404)
            if not is_owner and str(row["user_id"] or "") != str(user_id or ""):
                raise RoomError("Only the household owner can rename that room.", status_code=403)
            conn.execute(
                "UPDATE paired_devices SET label = ? WHERE id = ?",
                (cleaned, device),
            )
        kind = SCREEN_KIND
        with db.connect() as conn:
            found = conn.execute(
                "SELECT kind FROM paired_devices WHERE id = ?", (device,)
            ).fetchone()
            if found is not None:
                kind = _row_kind(found)
        return {"id": device, "name": cleaned, "kind": kind}

    return db.run_write(_write, label="room_rename")
