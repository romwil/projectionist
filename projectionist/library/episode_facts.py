"""What TVmaze knows about a series' episodes: dates, stories, stills and guests.

The media server's own facts come first; callers fill only what it lacks. TVmaze is
CC BY-SA, so a page that shows these links to ``url``."""

from __future__ import annotations

import html
import logging
import re
from typing import Any, Dict, List, Mapping, Optional

from projectionist.connectors.tvmaze import TVmaze, picture

logger = logging.getLogger(__name__)

_WRITERS = {"Writer", "Teleplay", "Story", "Screenplay"}


def _plain(text: Any) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(text or ""))).split()).replace(" .", ".")


def episodes(show: Mapping[str, Any], season: Optional[int] = None, *, timeout: int = 8) -> List[Dict[str, Any]]:
    """A series' numbered episodes, by its ``tvdb_id`` or ``imdb_id``. Empty when TVmaze is away."""
    tvdb_id, imdb_id = int(show.get("tvdb_id") or 0), str(show.get("imdb_id") or "")
    if not tvdb_id and not imdb_id:
        return []
    client = TVmaze(timeout=timeout)
    try:
        found = client.show(tvdb_id=tvdb_id, imdb_id=imdb_id)
        listed = client.episodes(int(found["id"])) if found else []
    except RuntimeError as error:
        logger.info("TVmaze episodes unavailable: %s", error)
        return []
    return [
        {
            "id": entry.get("id"),
            "url": str(entry.get("url") or ""),
            "season": entry["season"],
            "episode": entry["number"],
            "title": str(entry.get("name") or ""),
            "overview": _plain(entry.get("summary")),
            "air_date": str(entry.get("airdate") or ""),
            "runtime_minutes": entry.get("runtime"),
            "still_url": picture(entry),
        }
        for entry in listed
        if entry.get("number") is not None and entry.get("season") is not None and season in (None, entry["season"])
    ]


def _person(entry: Mapping[str, Any]) -> Dict[str, str]:
    person = entry.get("person") or {}
    return {
        "name": str(person.get("name") or ""),
        "character": str((entry.get("character") or {}).get("name") or ""),
        "profile_url": str((person.get("image") or {}).get("medium") or ""),
    }


def people(episode_id: int, *, timeout: int = 8) -> Dict[str, List[Dict[str, str]]]:
    """An episode's guests, writers and directors."""
    client = TVmaze(timeout=timeout)
    try:
        found = client.guests(episode_id)
    except RuntimeError as error:
        logger.info("TVmaze guests unavailable: %s", error)
        found = {}
    crew = found.get("guestcrew") or []

    def doing(jobs: set[str]) -> List[Dict[str, str]]:
        named = {_person(m)["name"]: _person(m) for m in crew if m.get("guestCrewType") in jobs}
        return [person for name, person in named.items() if name]

    return {
        "guest_stars": [person for person in map(_person, found.get("guestcast") or []) if person["name"]],
        "writers": doing(_WRITERS),
        "directors": doing({"Director"}),
    }
