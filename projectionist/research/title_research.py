"""Configured, provenance-aware media research for agent tools.

Only official JSON APIs are used here.  This is intentionally not a web browser.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Mapping, Optional

from projectionist.config_store import Settings
from projectionist.connectors.omdb import OMDbClient
from projectionist.connectors.film_reference import FilmReference
from projectionist.connectors.tvdb import TVDBClient
from projectionist.connectors.wikipedia import fetch_extract
from projectionist.library.db import Database

logger = logging.getLogger(__name__)


def _source(status: str, **values: Any) -> Dict[str, Any]:
    return {"status": status, **values}


def _persist_research(
    result: Dict[str, Any],
    db: Optional[Database],
    *,
    entity_type: str,
    name: str,
    external_ids: Mapping[str, Any],
    library_item_id: Optional[int] = None,
) -> None:
    """Persist research opportunistically without losing a usable provider result."""
    if db is None or not name:
        return
    try:
        result["memory"] = db.save_repository_research(
            entity_type=entity_type,
            name=name,
            payload=result,
            external_ids=external_ids,
            library_item_id=library_item_id,
        )
    except Exception:
        logger.exception("Could not persist %s research for %r", entity_type, name)
        result["warnings"].append("Research was returned but could not be saved to repository memory.")


def _clean_credits(details: Mapping[str, Any]) -> Dict[str, list[Dict[str, str]]]:
    credits = details.get("credits") if isinstance(details.get("credits"), Mapping) else {}
    cast = [
        {"name": str(entry.get("name") or ""), "character": str(entry.get("character") or "")}
        for entry in credits.get("cast", [])[:12]
        if isinstance(entry, Mapping) and str(entry.get("name") or "").strip()
    ]
    crew = [
        {"name": str(entry.get("name") or ""), "job": str(entry.get("job") or "")}
        for entry in credits.get("crew", [])[:12]
        if isinstance(entry, Mapping) and str(entry.get("name") or "").strip()
    ]
    return {"cast": cast, "crew": crew}


def _number_by_name(client: FilmReference, title: str, year: Optional[int], kind: str) -> int:
    """The one title of exactly this name (and about this year), or 0."""
    found = client.search_tv(title) if kind == "show" else client.search_movie(title)
    same = [
        item
        for item in found
        if str(item.get("title") or item.get("name") or "").casefold() == title.casefold()
        and (year is None or abs(int((_released(item) or "0")[:4]) - int(year)) <= 1)
    ]
    return int(same[0]["id"]) if len(same) == 1 else 0


def _released(item: Mapping[str, Any]) -> str:
    return str(item.get("release_date") or item.get("first_air_date") or "")


def research_title(
    settings: Settings,
    *,
    title: str,
    year: Optional[int] = None,
    media_type: str = "movie",
    tmdb_id: Optional[int] = None,
    tvdb_id: Optional[int] = None,
    imdb_id: str = "",
    db: Optional[Database] = None,
    library_item_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Research one title through official providers and persist a safe repository snapshot."""
    kind = "show" if str(media_type).lower() == "show" else "movie"
    resolved_title = str(title or "").strip()
    result: Dict[str, Any] = {
        "identity": {
            "title": resolved_title,
            "year": year,
            "media_type": kind,
            "tmdb_id": tmdb_id,
            "tvdb_id": tvdb_id,
            "imdb_id": str(imdb_id or "").strip() or None,
        },
        "sources_checked": {
            "wikidata": _source("not_checked"),
            "wikipedia": _source("not_checked"),
            "omdb": _source("not_configured"),
            "tvdb": _source("not_configured"),
        },
        "plot": {},
        "credits": {"cast": [], "crew": []},
        "keywords": [],
        "warnings": [],
    }

    if tmdb_id or resolved_title:
        try:
            client = FilmReference()
            number = int(tmdb_id or 0) or _number_by_name(client, resolved_title, year, kind)
            details: Mapping[str, Any] = {}
            if number:
                details = client.tv_details(number) if kind == "show" else client.movie_details(number)
            if details:
                actual_title = str(details.get("name") or details.get("title") or "").strip()
                if resolved_title and actual_title and resolved_title.casefold() != actual_title.casefold():
                    result["sources_checked"]["wikidata"] = _source("identity_mismatch")
                    result["warnings"].append(
                        f"The number resolved to '{actual_title}', not requested title '{resolved_title}'."
                    )
                    details = {}
            if details:
                actual_title = str(details.get("name") or details.get("title") or "").strip()
                if actual_title:
                    result["identity"]["title"] = actual_title
                    resolved_title = actual_title
                result["identity"]["tmdb_id"] = int(details.get("id") or tmdb_id or 0) or None
                result["identity"]["imdb_id"] = (
                    str((details.get("external_ids") or {}).get("imdb_id") or imdb_id or "").strip() or None
                )
                result["plot"] = {
                    "overview": str(details.get("overview") or "").strip(),
                    "source_url": str(details.get("source_url") or ""),
                }
                result["credits"] = _clean_credits(details)
                keywords = details.get("keywords") if isinstance(details.get("keywords"), Mapping) else {}
                result["keywords"] = [
                    str(entry.get("name") or "")
                    for entry in keywords.get("keywords", [])
                    if isinstance(entry, Mapping) and str(entry.get("name") or "").strip()
                ][:20]
                result["sources_checked"]["wikidata"] = _source("ok")
            elif result["sources_checked"]["wikidata"]["status"] != "identity_mismatch":
                result["sources_checked"]["wikidata"] = _source("empty")
        except (RuntimeError, ValueError):
            result["sources_checked"]["wikidata"] = _source("unavailable")

    if resolved_title:
        try:
            extract = fetch_extract(
                resolved_title,
                year=year,
                media_type=kind,
                imdb_id=str(result["identity"]["imdb_id"] or ""),
                tmdb_id=result["identity"]["tmdb_id"],
            )
            if extract:
                result["plot"]["wikipedia_extract"] = extract
                result["sources_checked"]["wikipedia"] = _source("ok")
            else:
                result["sources_checked"]["wikipedia"] = _source("empty")
        except RuntimeError:
            result["sources_checked"]["wikipedia"] = _source("unavailable")

    if settings.omdb_api_key:
        try:
            omdb = OMDbClient(settings.omdb_api_key)
            plot = omdb.plot_by_imdb(str(result["identity"]["imdb_id"] or "")) or omdb.plot_by_title(
                resolved_title, year=year
            )
            if plot:
                result["plot"]["omdb_plot"] = plot
                result["sources_checked"]["omdb"] = _source("ok")
            else:
                result["sources_checked"]["omdb"] = _source("empty")
        except RuntimeError:
            result["sources_checked"]["omdb"] = _source("unavailable")

    if settings.tvdb_api_key:
        if kind != "show" or not tvdb_id:
            result["sources_checked"]["tvdb"] = _source("not_applicable")
        else:
            try:
                details = TVDBClient(settings.tvdb_api_key).series(int(tvdb_id))
                result["sources_checked"]["tvdb"] = _source("ok" if details else "empty")
            except (RuntimeError, ValueError):
                result["sources_checked"]["tvdb"] = _source("unavailable")

    if not result["plot"]:
        result["warnings"].append("Configured research sources returned no plot text.")
    # Only provider-normalized metadata is stored. Caller-provided Plex paths,
    # tokens, and provider URLs are intentionally absent from this payload.
    _persist_research(
        result,
        db,
        entity_type="title",
        name=str(result["identity"]["title"] or resolved_title),
        external_ids={
            key: value for key, value in result["identity"].items()
            if key in {"tmdb_id", "tvdb_id", "imdb_id"} and value
        },
        library_item_id=library_item_id,
    )
    return result


def _filmography(credits: Mapping[str, Any]) -> list[Dict[str, Any]]:
    seen: set[tuple[str, int]] = set()
    entries: list[Dict[str, Any]] = []
    for credit_type in ("cast", "crew"):
        for entry in credits.get(credit_type, []) if isinstance(credits.get(credit_type), list) else []:
            if not isinstance(entry, Mapping) or entry.get("id") is None:
                continue
            media_type = str(entry.get("media_type") or "").lower()
            if media_type not in {"movie", "tv"}:
                continue
            key = (media_type, int(entry["id"]))
            if key in seen:
                continue
            seen.add(key)
            entries.append(
                {
                    "tmdb_id": int(entry["id"]),
                    "media_type": "show" if media_type == "tv" else "movie",
                    "title": str(entry.get("title") or entry.get("name") or ""),
                    "year": str(entry.get("release_date") or entry.get("first_air_date") or "")[:4],
                    "credit_type": credit_type,
                    "role": str(entry.get("character") or entry.get("job") or ""),
                    "in_library": False,
                    "in_radarr": False,
                    "in_sonarr": False,
                }
            )
    return sorted(entries, key=lambda item: (item["year"], item["title"]), reverse=True)


def _annotate_filmography_ownership(db: Optional[Database], filmography: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    """Attach in_library / in_radarr / in_sonarr flags from the local library index."""
    if db is None or not filmography:
        return filmography
    owned_movies = db.owned_tmdb_ids("movie")
    owned_shows = db.owned_tmdb_ids("show")
    radarr_ids: set[int] = set()
    sonarr_by_tmdb: set[int] = set()
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT tmdb_id, media_type, in_radarr, in_sonarr
            FROM library_items
            WHERE tmdb_id IS NOT NULL
            """
        ).fetchall()
        for row in rows:
            tid = int(row["tmdb_id"])
            if str(row["media_type"] or "") == "movie" and int(row["in_radarr"] or 0):
                radarr_ids.add(tid)
            if str(row["media_type"] or "") == "show" and int(row["in_sonarr"] or 0):
                sonarr_by_tmdb.add(tid)
    for entry in filmography:
        tid = int(entry.get("tmdb_id") or 0)
        media_type = str(entry.get("media_type") or "movie")
        if media_type == "show":
            entry["in_library"] = tid in owned_shows
            entry["in_sonarr"] = tid in sonarr_by_tmdb
            entry["in_radarr"] = False
        else:
            entry["in_library"] = tid in owned_movies
            entry["in_radarr"] = tid in radarr_ids
            entry["in_sonarr"] = False
    return filmography


def research_person(
    settings: Settings, *, name: str, tmdb_id: Optional[int] = None, db: Optional[Database] = None
) -> Dict[str, Any]:
    """Research a person through Wikidata and Wikipedia and retain only public, source-attributed facts."""
    result: Dict[str, Any] = {
        "identity": {"name": str(name).strip(), "tmdb_id": tmdb_id},
        "sources_checked": {"wikidata": _source("not_checked")},
        "profile": {},
        "filmography": [],
        "warnings": [],
    }
    try:
        client = FilmReference()
        number = client.person_by_tmdb(int(tmdb_id)) if tmdb_id else 0
        if not number:
            matches = client.search_person(str(name))
            number = int(matches[0]["id"]) if matches else 0
        details = client.person_details(number) if number else {}
        if not details:
            result["sources_checked"]["wikidata"] = _source("empty")
            return result
        result["identity"] = {
            "name": str(details.get("name") or name).strip(),
            "tmdb_id": tmdb_id,
            "wikidata_id": f"Q{int(details['id'])}",
        }
        result["profile"] = {
            "known_for_department": str(details.get("known_for_department") or ""),
            "biography": str(details.get("biography") or ""),
            "source_url": str(details.get("source_url") or ""),
            "birthday": str(details.get("birthday") or ""),
            "place_of_birth": str(details.get("place_of_birth") or ""),
        }
        result["filmography"] = _annotate_filmography_ownership(
            db, _filmography(details.get("combined_credits") or {})
        )
        result["sources_checked"]["wikidata"] = _source("ok")
    except (RuntimeError, ValueError, KeyError):
        result["sources_checked"]["wikidata"] = _source("unavailable")
    _persist_research(
        result,
        db,
        entity_type="person",
        name=str(result["identity"]["name"]),
        external_ids={
            key: value for key, value in result["identity"].items() if key != "name" and value
        },
    )
    return result


def research_company(
    settings: Settings, *, name: str, tmdb_id: Optional[int] = None, db: Optional[Database] = None
) -> Dict[str, Any]:
    """Research a production company by name."""
    result: Dict[str, Any] = {
        "identity": {"name": str(name).strip(), "tmdb_id": tmdb_id},
        "sources_checked": {"wikidata": _source("not_checked")},
        "profile": {},
        "warnings": [],
    }
    try:
        client = FilmReference()
        wanted = str(name).strip().casefold()
        matches = [m for m in client.search_company(str(name)) if str(m["name"]).casefold() == wanted]
        details = client.company_details(int(matches[0]["id"])) if matches else {}
        if not details:
            result["sources_checked"]["wikidata"] = _source("empty")
            return result
        result["identity"] = {
            "name": str(details.get("name") or name).strip(),
            "tmdb_id": tmdb_id,
            "wikidata_id": f"Q{int(details['id'])}",
        }
        result["profile"] = {
            "description": str(details.get("description") or ""),
            "headquarters": str(details.get("headquarters") or ""),
            "homepage": str(details.get("homepage") or ""),
            "origin_country": str(details.get("origin_country") or ""),
        }
        result["sources_checked"]["wikidata"] = _source("ok")
    except (RuntimeError, ValueError, KeyError):
        result["sources_checked"]["wikidata"] = _source("unavailable")
    _persist_research(
        result,
        db,
        entity_type="company",
        name=str(result["identity"]["name"]),
        external_ids={
            key: value for key, value in result["identity"].items() if key != "name" and value
        },
    )
    return result


def compare_filmographies(left: Mapping[str, Any], right: Mapping[str, Any]) -> Dict[str, Any]:
    """Compare two normalized research results without claiming subjective similarity."""
    left_titles = {(item["media_type"], item["tmdb_id"]) for item in left.get("filmography", [])}
    right_titles = {(item["media_type"], item["tmdb_id"]) for item in right.get("filmography", [])}
    return {
        "left": left.get("identity", {}),
        "right": right.get("identity", {}),
        "left_total": len(left_titles),
        "right_total": len(right_titles),
        "shared_credits": len(left_titles & right_titles),
        "left_only": len(left_titles - right_titles),
        "right_only": len(right_titles - left_titles),
    }
