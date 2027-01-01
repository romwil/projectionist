"""Episode page: the member's own progress, the season strip, and credits.

- ``progress`` / ``resume`` / ``watched``: this member's state from
  ``user_title_progress``, never the household ``view_count``
  (docs/roadmap/accepted/2026-12-02-continue-watching-per-member.md).
- ``season_episodes``: every episode of this season in the library, each with the
  member's progress, for the "More in Season N" strip.
- ``still_url``: our own picture route, when the media server or TVmaze has a still.
- ``guest_stars``, ``writers``, ``directors``: from TVmaze; ``facts_from`` is the page to credit.
  Without TVmaze these are empty and the page falls back to the show's art.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional, Tuple

from projectionist.library import episode_facts, in_time, member_progress
from projectionist.library.cached_art import art_route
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
            SELECT rating_key, title, season_number, episode_number, duration_ms, runtime_minutes, aired_at, thumb_url
            FROM library_episodes
            WHERE show_item_id = ? AND season_number = ?
            ORDER BY episode_number ASC
            """,
            (int(show_item_id), int(season)),
        ).fetchall()
    return [dict(row) for row in rows]


def _show_numbers(db: Any, show_item_id: int) -> Dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute("SELECT tvdb_id, imdb_id FROM library_items WHERE id = ?", (show_item_id,)).fetchone()
    return dict(row) if row else {}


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


def _in_library(db: Any, people: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Each person with our own number, so their name opens their page. Shared names get none."""
    with db.connect() as conn:
        known = {
            person["name"]: conn.execute(
                "SELECT id FROM people WHERE name = ? LIMIT 2", (person["name"],)
            ).fetchall()
            for person in people
        }
    return [
        {**person, "person_id": int(known[person["name"]][0]["id"]) if len(known[person["name"]]) == 1 else None}
        for person in people
    ]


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
        show["poster_url"] = art_route("show", "rating_key", show_key, "poster")
        show["backdrop_url"] = art_route("show", "rating_key", show_key, "backdrop")

    number = payload.get("episode_number")

    def outside() -> Tuple[Dict[int, Dict[str, Any]], Dict[str, Any]]:
        found = episode_facts.episodes(_show_numbers(db, int(show_item_id)), season=int(season))
        listed = {int(entry["episode"]): entry for entry in found}
        return listed, episode_facts.people(listed[number]["id"]) if number in listed else {}

    published: Dict[int, Dict[str, Any]] = {}
    people: Dict[str, Any] = {}
    # TVmaze's part is still on its way: ask again in a few seconds.
    payload["facts_pending"] = False
    if show_item_id and season is not None:
        answer, here = in_time.ask(f"episode:{show_item_id}:{season}:{number}", outside)
        published, people = answer or ({}, {})
        payload["facts_pending"] = not here

    payload["plex_machine_id"] = ""
    plex_url = str(getattr(settings, "plex_url", "") or "") if settings is not None else ""
    plex_token = str(getattr(settings, "plex_token", "") or "") if settings is not None else ""
    if plex_url and plex_token:
        try:
            from projectionist.connectors.plex import cached_machine_identifier

            payload["plex_machine_id"] = cached_machine_identifier(plex_url, plex_token, timeout=2)
        except Exception:
            logger.debug("Plex machine id unavailable", exc_info=True)

    own_stills = {str(r["rating_key"]) for r in season_rows if r.get("thumb_url")}

    def still(rating_key: Any, episode_number: Any) -> Optional[str]:
        """Our own picture route, which tries the media server first."""
        outside = (published.get(episode_number) or {}).get("still_url")
        if rating_key and (str(rating_key) in own_stills or outside):
            return art_route("episode", "rating_key", str(rating_key), "thumb")
        return None

    air_dates = {k: day for k, entry in published.items() if (day := normalize_iso_date(entry["air_date"]))}
    current = published.get(number) or {}
    payload["still_url"] = still(key, number)
    for role in ("guest_stars", "writers", "directors"):
        payload[role] = _in_library(db, (people.get(role) or [])[:GUEST_LIMIT])
    payload["facts_from"] = current.get("url") or ""
    if not str(episode.get("summary") or "").strip() and current.get("overview"):
        episode["summary"] = current["overview"]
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
            "still_url": still(r.get("rating_key"), r.get("episode_number")),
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
        neighbor["still_url"] = still(neighbor.get("rating_key"), neighbor["episode_number"]) if same_season else None
        neighbor_air = normalize_iso_date(neighbor.get("air_date"))
        if not neighbor_air and same_season:
            neighbor_air = air_dates.get(int(neighbor["episode_number"]))
        neighbor["air_date"] = neighbor_air
    return payload
