"""Media servers, behind one shape.

Projectionist reads titles, people and pictures from a media server. Plex is the
first; the rest of the app sees only the types here and its own row numbers. Each
server's own ids live in ``external_ids`` beside IMDb's and the others.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple


@dataclass(frozen=True)
class PersonCredit:
    name: str
    job: str
    department: str
    character: str = ""
    photo_url: str = ""
    server_id: str = ""


@dataclass(frozen=True)
class TitleFacts:
    """What a media server says about one title. Empty means the server doesn't know."""

    summary: str = ""
    tagline: str = ""
    genres: List[str] = field(default_factory=list)
    countries: List[str] = field(default_factory=list)
    studios: List[str] = field(default_factory=list)
    collection: str = ""
    released: str = ""
    rating: Optional[float] = None
    poster: str = ""
    backdrop: str = ""
    people: List[PersonCredit] = field(default_factory=list)


class MediaServer(Protocol):
    name: str

    def title(self, server_id: str) -> Any: ...

    def titles(self, server_ids: Sequence[str]) -> Dict[str, Any]: ...

    def facts(self, item: Any) -> TitleFacts: ...


def art_address(server: str, path: str) -> str:
    """A picture on a media server, without its address or key: ``plex:/library/...``."""
    return f"{server}:{path}" if path.startswith("/") else ""


def split_art_address(address: str) -> Tuple[str, str]:
    """``(server, path)``, or two empty strings when this isn't such an address."""
    server, colon, path = str(address or "").partition(":")
    if colon and server in SERVERS and path.startswith("/") and not path.startswith("//"):
        return server, path
    return "", ""


SERVERS = frozenset({"plex"})


def picture_owner(server: str, path: str) -> Optional[Tuple[str, str, str]]:
    """``(title's id on the server, poster or backdrop, version)`` for a picture's path."""
    if server == "plex":
        from projectionist.media_server.plex import picture_owner as owner

        return owner(path)
    return None


def media_server(settings: Any) -> Optional[MediaServer]:
    """The household's media server, or None when none is set up."""
    if getattr(settings, "plex_url", "") and getattr(settings, "plex_token", ""):
        from projectionist.connectors.plex import PlexClient
        from projectionist.media_server.plex import PlexServer

        return PlexServer(PlexClient(settings.plex_url, settings.plex_token))
    return None


def title_ids(server: str, row: Mapping[str, Any]) -> Dict[str, str]:
    """A library row's ids by source, for ``external_ids``."""
    found = {server: row.get("rating_key"), "imdb": row.get("imdb_id"), "tmdb": row.get("tmdb_id"), "tvdb": row.get("tvdb_id")}
    return {source: str(value) for source, value in found.items() if value}
