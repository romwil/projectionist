"""Pictures for titles the household doesn't own, looked up when a browser asks.

A card only holds our own address, so the curator never reads a picture source."""

from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import quote

from projectionist.connectors.fanart import FanartClient
from projectionist.connectors.film_reference import FilmReference
from projectionist.connectors.tmdb import TMDBClient
from projectionist.connectors.tvmaze import TVmaze, picture


def _details(client: Any, media_type: str, tmdb_id: int) -> Mapping[str, Any]:
    return client.tv_details(tmdb_id) if media_type == "show" else client.movie_details(tmdb_id)


def outside_art(settings: Any, media_type: str, tmdb_id: int, kind: str) -> str:
    """The picture's public address, or empty. One source being away doesn't stop the next."""

    def from_tvmaze() -> str:
        ids = _details(FilmReference(), "show", tmdb_id).get("external_ids") or {}
        return picture(TVmaze().show(tvdb_id=int(ids.get("tvdb_id") or 0), imdb_id=str(ids.get("imdb_id") or "")))

    def from_fanart() -> str:
        fanart = FanartClient(settings.fanart_api_key, timeout=8)
        if media_type == "show":
            ids = _details(FilmReference(), "show", tmdb_id).get("external_ids") or {}
            found = fanart.tv(int(ids["tvdb_id"])) if ids.get("tvdb_id") else {}
        else:
            found = fanart.movie(tmdb_id)
        return fanart.best_backdrop(found) if kind == "backdrop" else fanart.best_poster(found)

    def from_tmdb() -> str:
        client = TMDBClient(settings.tmdb_api_key, timeout=8)
        found = _details(client, media_type, tmdb_id)
        if kind == "backdrop":
            return client.backdrop_url(found.get("backdrop_path"))
        return client.poster_url(found.get("poster_path"))

    sources = []
    if media_type == "show" and kind == "poster":
        sources.append(from_tvmaze)
    if str(getattr(settings, "fanart_api_key", "") or "").strip():
        sources.append(from_fanart)
    if str(getattr(settings, "tmdb_api_key", "") or "").strip():
        sources.append(from_tmdb)
    for source in sources:
        try:
            address = source()
        except RuntimeError:
            continue
        if address:
            # fanart.tv still lists some of its pictures with plain http.
            return f"https://{quote(address.split('://', 1)[-1], safe='/:%?=&')}"
    return ""


def outside_rating(settings: Any, media_type: str, tmdb_id: int) -> str:
    from projectionist.library.external_search import screen_client

    client = screen_client(settings, timeout=8)
    try:
        return str(client.us_content_rating(_details(client, media_type, tmdb_id)) or "")
    except RuntimeError:
        return ""


def outside_row(settings: Any, media_type: str, tmdb_id: int, kind: str, *, youth: bool) -> dict[str, Any]:
    """Like a library row. Without a rating, a Youth member is refused by the usual rule."""
    return {
        "media_type": media_type,
        "tmdb_id": tmdb_id,
        "content_rating": outside_rating(settings, media_type, tmdb_id) if youth else "",
        f"{kind}_url": outside_art(settings, media_type, tmdb_id, kind),
    }
