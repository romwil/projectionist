"""A person's credits that are not in the library (the Person page's "Search beyond").

TMDB lists everything a person has worked on. The Person page shows what the
household owns first; this module finds the rest, so the page can offer
"made N more films that aren't in your collection" and, on demand, list them
with their queue state.

Pure shaping lives here (``beyond_credits``) so it can be tested without TMDB.
``beyond_cards`` adds the queue flags and show TVDB ids the add flow needs.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

# TMDB genre ids for talk shows and news: a person "appears" on these as
# themselves, which is not a credit worth listing.
_TALK_GENRES = {10767, 10763}
_SELF = re.compile(r"\b(self|himself|herself|themselves|archive footage|uncredited)\b", re.I)

BEYOND_LIMIT = 60
_SHOW_ENRICH_LIMIT = 12


def _year(entry: Mapping[str, Any]) -> Optional[int]:
    date = str(entry.get("release_date") or entry.get("first_air_date") or "")
    try:
        return int(date[:4]) if date else None
    except ValueError:
        return None


def _role_label(entry: Mapping[str, Any], *, crew: bool) -> str:
    if crew:
        return str(entry.get("job") or entry.get("department") or "").strip()
    return str(entry.get("character") or "").strip() or "Actor"


def _is_noise(entry: Mapping[str, Any], *, crew: bool) -> bool:
    genres = {int(g) for g in (entry.get("genre_ids") or []) if str(g).isdigit()}
    if genres & _TALK_GENRES:
        return True
    if not crew and _SELF.search(str(entry.get("character") or "")):
        return True
    return False


def beyond_credits(
    combined_credits: Any,
    *,
    owned_movies: Iterable[int],
    owned_shows: Iterable[int],
) -> List[Dict[str, Any]]:
    """Credits that are not owned, one per title, most popular first.

    Each item keeps the TMDB fields ``external_search`` cards are built from,
    plus ``media_type`` (``movie`` / ``show``) and ``role`` (the character, or
    the job for crew). A title credited several ways lists each role once.
    """
    if not isinstance(combined_credits, Mapping):
        return []
    owned = {"movie": set(owned_movies), "show": set(owned_shows)}
    found: Dict[tuple[str, int], Dict[str, Any]] = {}
    for crew, key in ((False, "cast"), (True, "crew")):
        entries = combined_credits.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, Mapping) or _is_noise(entry, crew=crew):
                continue
            raw_type = str(entry.get("media_type") or "").strip().lower()
            media_type = {"movie": "movie", "tv": "show"}.get(raw_type)
            try:
                tmdb_id = int(entry.get("id") or 0)
            except (TypeError, ValueError):
                tmdb_id = 0
            if not media_type or tmdb_id <= 0 or tmdb_id in owned[media_type]:
                continue
            role = _role_label(entry, crew=crew)
            existing = found.get((media_type, tmdb_id))
            if existing is None:
                item = dict(entry)
                item["media_type"] = media_type
                item["roles"] = [role] if role else []
                found[(media_type, tmdb_id)] = item
            elif role and role not in existing["roles"]:
                existing["roles"].append(role)

    def _popularity(item: Mapping[str, Any]) -> float:
        try:
            return float(item.get("popularity") or 0)
        except (TypeError, ValueError):
            return 0.0

    ordered = sorted(found.values(), key=_popularity, reverse=True)
    for item in ordered:
        item["role"] = " · ".join(item["roles"][:2])
    return ordered


def beyond_count(
    combined_credits: Any,
    *,
    owned_movies: Iterable[int],
    owned_shows: Iterable[int],
) -> int:
    return len(beyond_credits(combined_credits, owned_movies=owned_movies, owned_shows=owned_shows))


def beyond_cards(
    db: Any,
    settings: Any,
    tmdb: Any,
    credits: List[Dict[str, Any]],
    *,
    limit: int = BEYOND_LIMIT,
) -> List[Dict[str, Any]]:
    """Card-shaped items with queue flags, the shape ``/api/search/external`` returns."""
    from projectionist.library.external_search import (
        _apply_queue_flags,
        _enrich_show_external_ids,
        _tmdb_card,
    )

    items: List[Dict[str, Any]] = []
    shows_enriched = 0
    for credit in credits[: max(1, int(limit))]:
        media_type = credit["media_type"]
        source: Mapping[str, Any] = credit
        if media_type == "show" and shows_enriched < _SHOW_ENRICH_LIMIT:
            # One TMDB call per show to learn its TVDB id (Sonarr needs it).
            source = _enrich_show_external_ids(credit, tmdb, settings=settings)
            shows_enriched += 1
        card = _apply_queue_flags(db, _tmdb_card(source, media_type, tmdb))
        payload = card.model_dump()
        payload["already_queued"] = bool(card.in_radarr or card.in_sonarr)
        payload["role"] = str(credit.get("role") or "")
        items.append(payload)
    return items
