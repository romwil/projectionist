"""Episode page (new look): the member's own progress, the season strip, and TMDB credits.

- ``progress`` / ``resume`` / ``watched``: this member's state from
  ``user_title_progress``, never the household ``view_count``
  (docs/roadmap/accepted/2026-12-02-continue-watching-per-member.md).
- ``season_episodes``: every episode of this season in the library, each with the
  member's progress, for the "More in Season N" strip.
- ``still_url``, ``guest_stars``, ``writers``, ``directors``: one TMDB season call.
  Without TMDB (or when it fails) these are empty and the page falls back to the
  show's art.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

from projectionist.library import member_progress
from projectionist.library.episodes import normalize_iso_date

logger = logging.getLogger(__name__)

GUEST_LIMIT = 12


def _progress_shape(row: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if not row:
        return {"offset_ms": 0, "duration_ms": 0, "completed": False}
    return {
        "offset_ms": max(0, int(row.get("offset_ms") or 0)),
        "duration_ms": max(0, int(row.get("duration_ms") or 0)),
        "completed": bool(int(row.get("completed") or 0)),
    }


def _member_rows(db: Any, user_id: str, keys: List[str]) -> Dict[str, Dict[str, Any]]:
    if not user_id or not keys:
        return {}
    marks = ",".join("?" for _ in keys)
    with db.connect() as conn:
        member_progress.ensure_table(conn)
        rows = conn.execute(
            f"SELECT * FROM user_title_progress WHERE user_id = ? AND rating_key IN ({marks})",
            (user_id, *keys),
        ).fetchall()
    return {str(row["rating_key"]): dict(row) for row in rows}


def _season_rows(db: Any, show_item_id: int, season: int) -> List[Dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT rating_key, title, season_number, episode_number, duration_ms, runtime_minutes, aired_at
            FROM library_episodes
            WHERE show_item_id = ? AND season_number = ?
            ORDER BY episode_number ASC
            """,
            (int(show_item_id), int(season)),
        ).fetchall()
    return [dict(row) for row in rows]


def _show_extras(db: Any, show_item_id: int) -> Dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT content_rating, backdrop_url, genres, year FROM library_items WHERE id = ?",
            (int(show_item_id),),
        ).fetchone()
    if row is None:
        return {}
    data = dict(row)
    genres = data.get("genres") or ""
    if isinstance(genres, str):
        import json

        try:
            parsed = json.loads(genres) if genres.strip().startswith("[") else genres.split(",")
        except ValueError:
            parsed = []
        genres = [str(g).strip() for g in parsed if str(g).strip()]
    return {
        "content_rating": str(data.get("content_rating") or ""),
        "genres": list(genres)[:3],
        "year": data.get("year"),
    }


def _person(entry: Mapping[str, Any], client: Any) -> Dict[str, Any]:
    pid = entry.get("id")
    return {
        "name": str(entry.get("name") or "").strip(),
        "tmdb_person_id": int(pid) if isinstance(pid, int) or str(pid or "").isdigit() else None,
        "character": str(entry.get("character") or "").strip(),
        "profile_url": client.profile_url(entry.get("profile_path")) if client else "",
    }


def tmdb_season_extras(
    season_payload: Mapping[str, Any], episode_number: Optional[int], client: Any
) -> Dict[str, Any]:
    """Stills and air dates for the whole season, plus this episode's credits."""
    stills: Dict[int, str] = {}
    air_dates: Dict[int, str] = {}
    current: Mapping[str, Any] = {}
    for entry in season_payload.get("episodes") or []:
        if not isinstance(entry, Mapping):
            continue
        try:
            number = int(entry.get("episode_number"))
        except (TypeError, ValueError):
            continue
        still = client.backdrop_url(entry.get("still_path"), size="w780") if client else ""
        if still:
            stills[number] = still
        air = normalize_iso_date(entry.get("air_date"))
        if air:
            air_dates[number] = air
        if episode_number is not None and number == int(episode_number):
            current = entry
    crew = [c for c in current.get("crew") or [] if isinstance(c, Mapping)]

    def names(jobs: set) -> List[Dict[str, Any]]:
        seen: set = set()
        out: List[Dict[str, Any]] = []
        for member in crew:
            if str(member.get("job") or "") not in jobs:
                continue
            person = _person(member, client)
            if person["name"] and person["name"] not in seen:
                seen.add(person["name"])
                out.append(person)
        return out

    guests = [
        _person(g, client)
        for g in (current.get("guest_stars") or [])[:GUEST_LIMIT]
        if isinstance(g, Mapping) and g.get("name")
    ]
    return {
        "stills": stills,
        "air_dates": air_dates,
        "overview": str(current.get("overview") or "").strip(),
        "guest_stars": guests,
        "writers": names({"Writer", "Teleplay", "Story", "Screenplay"}),
        "directors": names({"Director"}),
    }


def attach_episode_context(
    db: Any, settings: Any, user_id: Optional[str], payload: Dict[str, Any]
) -> Dict[str, Any]:
    episode = payload.get("episode") or {}
    show = payload.get("show") or {}
    uid = str(user_id or "").strip()
    key = str(episode.get("rating_key") or "")
    season = payload.get("season_number")
    show_item_id = show.get("id")

    season_rows = (
        _season_rows(db, int(show_item_id), int(season))
        if show_item_id and season is not None
        else []
    )
    keys = [str(r["rating_key"]) for r in season_rows if r.get("rating_key")]
    for neighbor in (payload.get("prev_episode"), payload.get("next_episode")):
        if neighbor and neighbor.get("rating_key"):
            keys.append(str(neighbor["rating_key"]))
    if key:
        keys.append(key)
    rows = _member_rows(db, uid, sorted(set(keys)))

    mine = _progress_shape(rows.get(key))
    payload["progress"] = mine
    payload["watched"] = mine["completed"]
    duration = mine["duration_ms"] or int(episode.get("runtime_minutes") or 0) * 60_000
    if mine["offset_ms"] > 0 and not mine["completed"]:
        left = max(0, duration - mine["offset_ms"]) if duration else 0
        payload["resume"] = {
            "offset_ms": mine["offset_ms"],
            "duration_ms": duration,
            "minutes_left": max(1, round(left / 60_000)) if left else None,
        }
    else:
        payload["resume"] = None

    if show_item_id:
        show.update(_show_extras(db, int(show_item_id)))
    show_key = str(show.get("rating_key") or "").strip()
    if show_key:
        # Cached art only: the upstream address stays on the server.
        from projectionist.library.cached_art import art_route

        show["poster_url"] = art_route("show", "rating_key", show_key, "poster")
        show["backdrop_url"] = art_route("show", "rating_key", show_key, "backdrop")

    extras: Dict[str, Any] = {
        "stills": {},
        "air_dates": {},
        "overview": "",
        "guest_stars": [],
        "writers": [],
        "directors": [],
    }
    tmdb_key = getattr(settings, "tmdb_api_key", "") if settings is not None else ""
    if tmdb_key and show.get("tmdb_id") and season is not None:
        try:
            from projectionist.connectors.tmdb import TMDBClient

            client = TMDBClient(tmdb_key, timeout=8)
            extras = tmdb_season_extras(
                client.tv_season_details(int(show["tmdb_id"]), int(season)),
                payload.get("episode_number"),
                client,
            )
        except Exception:
            logger.debug("TMDB season extras unavailable", exc_info=True)

    payload["plex_machine_id"] = ""
    plex_url = str(getattr(settings, "plex_url", "") or "") if settings is not None else ""
    plex_token = str(getattr(settings, "plex_token", "") or "") if settings is not None else ""
    if plex_url and plex_token:
        try:
            from projectionist.connectors.plex import cached_machine_identifier

            payload["plex_machine_id"] = cached_machine_identifier(plex_url, plex_token, timeout=2)
        except Exception:
            logger.debug("Plex machine id unavailable", exc_info=True)

    stills: Dict[int, str] = extras["stills"]
    air_dates: Dict[int, str] = extras.get("air_dates") or {}
    number = payload.get("episode_number")
    payload["still_url"] = stills.get(int(number)) if number is not None else None
    payload["guest_stars"] = extras["guest_stars"]
    payload["writers"] = extras["writers"]
    payload["directors"] = extras["directors"]
    if not str(episode.get("summary") or "").strip() and extras["overview"]:
        episode["summary"] = extras["overview"]
    ep_air_date = normalize_iso_date(episode.get("air_date") or episode.get("aired_at"))
    if not ep_air_date and number is not None:
        ep_air_date = air_dates.get(int(number))
    episode["air_date"] = ep_air_date
    if ep_air_date and not episode.get("aired_at"):
        episode["aired_at"] = ep_air_date

    from projectionist.connectors.plex import runtime_minutes_from_ms

    payload["season_episodes"] = [
        {
            "rating_key": str(r.get("rating_key") or ""),
            "title": str(r.get("title") or ""),
            "episode_number": r.get("episode_number"),
            "runtime_minutes": runtime_minutes_from_ms(r.get("duration_ms"))
            or r.get("runtime_minutes"),
            "air_date": normalize_iso_date(r.get("aired_at"))
            or (
                air_dates.get(int(r["episode_number"]))
                if r.get("episode_number") is not None
                else None
            ),
            "still_url": stills.get(int(r["episode_number"]))
            if r.get("episode_number") is not None
            else None,
            "progress": _progress_shape(rows.get(str(r.get("rating_key") or ""))),
            "current": str(r.get("rating_key") or "") == key,
        }
        for r in season_rows
    ]
    for neighbor in (payload.get("prev_episode"), payload.get("next_episode")):
        if not neighbor:
            continue
        same_season = (
            neighbor.get("season_number") == season and neighbor.get("episode_number") is not None
        )
        neighbor["still_url"] = stills.get(int(neighbor["episode_number"])) if same_season else None
        neighbor_air = normalize_iso_date(neighbor.get("air_date"))
        if not neighbor_air and same_season:
            neighbor_air = air_dates.get(int(neighbor["episode_number"]))
        neighbor["air_date"] = neighbor_air
    return payload
