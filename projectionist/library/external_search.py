"""Shared external (TMDB) title search + card/item mapping.

This is the single source of truth for turning a TMDB query into de-duped,
ownership/queue-flagged :class:`TitleCard` results. Both the agent chat tool
(``search_tmdb``) and the ``GET /api/search/external`` HTTP endpoint call
:func:`external_tmdb_search`, so their behavior stays identical and DRY.

The helper functions below (title matching, ranking, card/item mapping,
external-id enrichment, queue flagging) used to live inside
``projectionist.agent.tools``; they are re-exported there to preserve the existing
import surface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from projectionist.config_store import Settings
from projectionist.connectors.film_reference import FilmReference
from projectionist.connectors.tmdb import TMDBClient
from projectionist.library.cached_art import art_route
from projectionist.library.db import Database
from projectionist.models.recommendation import sanitize_recommendation_reason
from projectionist.models.schemas import TitleCard


def screen_client(settings: Settings, *, timeout: int = 15) -> Any:
    """Who answers about titles nobody here owns, for a page that no language model reads.

    TMDB when the owner has turned it on, else Wikidata and Wikipedia."""
    key = settings.active_tmdb_key
    return TMDBClient(key, timeout=timeout) if key else FilmReference(timeout=timeout)


def _normalize_title_key(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def normalize_external_media_type(media_type: Any) -> str:
    """Canonical Beyond-search type: ``movie``, ``show``, or ``all``."""
    raw = str(media_type or "").strip().lower()
    if raw in {"show", "shows", "tv", "series"}:
        return "show"
    if raw in {"all", "any", "*", "both"}:
        return "all"
    return "movie"


def external_search_media_types(media_type: Any) -> List[str]:
    canonical = normalize_external_media_type(media_type)
    if canonical == "all":
        return ["movie", "show"]
    return [canonical]


def _titles_roughly_match(expected: str, actual: str) -> bool:
    """True when expected title aligns with actual (exact or containment)."""
    left = _normalize_title_key(expected)
    right = _normalize_title_key(actual)
    if not left or not right:
        return True
    if left == right:
        return True
    if left in right or right in left:
        return True
    # Token overlap for minor punctuation differences.
    left_tokens = {t for t in left.replace(":", " ").replace("-", " ").split() if t}
    right_tokens = {t for t in right.replace(":", " ").replace("-", " ").split() if t}
    if not left_tokens or not right_tokens:
        return False
    overlap = len(left_tokens & right_tokens) / max(len(left_tokens), len(right_tokens))
    return overlap >= 0.6


def _tmdb_result_year(item: Mapping[str, Any]) -> Optional[int]:
    date = item.get("release_date") or item.get("first_air_date") or ""
    if not date:
        return None
    try:
        return int(str(date)[:4])
    except ValueError:
        return None


def _rank_tmdb_search_results(
    results: List[Mapping[str, Any]],
    *,
    year: Optional[int],
    title: Optional[str] = None,
) -> List[Mapping[str, Any]]:
    """Order/filter TMDB search hits.

    When ``year`` is set, keep only that release year so one recommendation
    (e.g. Mandy 2018) does not expand into every same-name hit.

    When both ``title`` and ``year`` are set, exact title matches are preferred
    so that "Munich (2005)" pins Spielberg's film and not every same-year title
    containing "Munich" (e.g. "Munich Mambo").

    When only ``title`` is set, exact title matches are ranked ahead of partial
    hits so agents do not recommend unrelated IDs from a noisy search page.
    """
    ordered = [item for item in results if isinstance(item, Mapping)]
    normalised = title.strip().casefold() if title else ""
    if year is None:
        if not normalised:
            return ordered
        exact = [
            item
            for item in ordered
            if str(item.get("title") or item.get("name") or "").strip().casefold() == normalised
        ]
        if exact:
            return exact + [item for item in ordered if item not in exact]
        close = [
            item
            for item in ordered
            if _titles_roughly_match(normalised, str(item.get("title") or item.get("name") or ""))
        ]
        if close:
            return close
        return ordered
    year_matched = [item for item in ordered if _tmdb_result_year(item) == year]
    if not year_matched and normalised:
        # A festival premiere and a general release are often a year apart.
        year_matched = [item for item in ordered if abs((_tmdb_result_year(item) or 0) - year) == 1]
    if normalised and year_matched:
        exact = [
            item
            for item in year_matched
            if str(item.get("title") or item.get("name") or "").strip().casefold() == normalised
        ]
        if exact:
            return exact
        close = [
            item
            for item in year_matched
            if _titles_roughly_match(normalised, str(item.get("title") or item.get("name") or ""))
        ]
        # Fail closed: do not return same-year unrelated hits (wrong posters).
        return close
    return year_matched


def _tmdb_search_item_to_tool_item(item: Mapping[str, Any], media_type: str) -> Dict[str, Any]:
    title = str(item.get("title") or item.get("name") or "")
    overview = str(item.get("overview") or "")
    payload: Dict[str, Any] = {
        "title": title,
        "year": _tmdb_result_year(item),
        "media_type": media_type,
        "tmdb_id": int(item.get("id") or 0),
        "overview": overview[:200] if overview else "",
        "in_library": False,
    }
    if media_type == "show":
        tvdb_id = _external_tvdb_id(item)
        if tvdb_id:
            payload["tvdb_id"] = tvdb_id
        else:
            payload["add_blocked_reason"] = "Can't add — no TVDB id yet"
    return payload


def _external_tvdb_id(item: Mapping[str, Any]) -> Optional[int]:
    external = item.get("external_ids") or {}
    if not isinstance(external, Mapping):
        return None
    raw = external.get("tvdb_id")
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _sonarr_resolve_tvdb_id(
    settings: Settings,
    *,
    title: str,
    year: Optional[int],
    tmdb_id: Optional[int],
) -> Optional[int]:
    """Best-effort TVDB id via Sonarr's TVDB-backed series lookup."""
    if not str(getattr(settings, "sonarr_url", "") or "").strip():
        return None
    if not str(getattr(settings, "sonarr_api_key", "") or "").strip():
        return None
    cleaned = str(title or "").strip()
    if not cleaned:
        return None
    try:
        from projectionist.connectors.sonarr import SonarrClient

        results = SonarrClient(settings.sonarr_url, settings.sonarr_api_key).lookup(cleaned)
    except Exception:
        return None
    if not isinstance(results, list) or not results:
        return None

    def _tvdb(entry: Mapping[str, Any]) -> Optional[int]:
        try:
            value = int(entry.get("tvdbId") or 0)
        except (TypeError, ValueError):
            return None
        return value if value > 0 else None

    # Prefer exact TMDB id match when Sonarr exposes it (AU remakes etc.).
    if tmdb_id:
        for entry in results:
            if not isinstance(entry, Mapping):
                continue
            try:
                entry_tmdb = int(entry.get("tmdbId") or 0)
            except (TypeError, ValueError):
                entry_tmdb = 0
            if entry_tmdb == int(tmdb_id):
                found = _tvdb(entry)
                if found:
                    return found

    needle = cleaned.casefold()
    year_matched: List[Mapping[str, Any]] = []
    title_matched: List[Mapping[str, Any]] = []
    for entry in results:
        if not isinstance(entry, Mapping):
            continue
        entry_title = str(entry.get("title") or "").strip().casefold()
        if entry_title != needle and not _titles_roughly_match(cleaned, str(entry.get("title") or "")):
            continue
        title_matched.append(entry)
        try:
            entry_year = int(entry.get("year") or 0) or None
        except (TypeError, ValueError):
            entry_year = None
        if year is not None and entry_year is not None and abs(entry_year - int(year)) <= 1:
            year_matched.append(entry)

    for pool in (year_matched, title_matched):
        for entry in pool:
            found = _tvdb(entry)
            if found:
                return found
    return None


def _tmdb_card(item: Mapping[str, Any], media_type: str, tmdb: Any, *, reason: str = "") -> TitleCard:
    poster = tmdb.poster_url(item.get("poster_path"))
    if not poster and item.get("id"):
        poster = art_route(media_type, "outside", str(item["id"]), "poster")
    backdrop = tmdb.backdrop_url(item.get("backdrop_path"))
    title = item.get("title") or item.get("name") or ""
    year = None
    date = item.get("release_date") or item.get("first_air_date") or ""
    if date:
        year = int(str(date)[:4])
    tvdb_id = _external_tvdb_id(item) if media_type == "show" else None
    add_blocked_reason = ""
    if media_type == "show" and not tvdb_id:
        add_blocked_reason = "Can't add — no TVDB id yet"
    return TitleCard(
        media_type=media_type,  # type: ignore[arg-type]
        title=str(title),
        year=year,
        tmdb_id=int(item.get("id") or 0),
        tvdb_id=tvdb_id,
        poster_url=poster,
        backdrop_url=backdrop,
        overview=str(item.get("overview") or ""),
        rating=float(item.get("vote_average") or 0) or None,
        recommendation_reason=sanitize_recommendation_reason(reason),
        add_blocked_reason=add_blocked_reason,
        in_library=False,
    )


def _enrich_show_external_ids(
    item: Mapping[str, Any],
    tmdb: Any,
    *,
    settings: Optional[Settings] = None,
) -> Mapping[str, Any]:
    """Attach TMDB external_ids; fall back to Sonarr lookup when TVDB is missing."""
    enriched: Mapping[str, Any] = item
    if not item.get("external_ids"):
        tmdb_id = int(item.get("id") or 0)
        if tmdb_id:
            try:
                details = tmdb.tv_details(tmdb_id)
                enriched = {**item, "external_ids": details.get("external_ids") or {}}
            except RuntimeError:
                enriched = item

    if _external_tvdb_id(enriched) or settings is None:
        return enriched

    title = str(enriched.get("name") or enriched.get("title") or "")
    year = _tmdb_result_year(enriched)
    tmdb_id = int(enriched.get("id") or 0) or None
    tvdb_id = _sonarr_resolve_tvdb_id(settings, title=title, year=year, tmdb_id=tmdb_id)
    if not tvdb_id:
        return enriched
    external = dict(enriched.get("external_ids") or {})
    external["tvdb_id"] = tvdb_id
    return {**enriched, "external_ids": external}


def _apply_queue_flags(db: Database, card: TitleCard) -> TitleCard:
    if card.media_type == "movie" and card.tmdb_id:
        if db.is_arr_queued(media_type="movie", tmdb_id=card.tmdb_id):
            card.in_radarr = True
    if card.media_type == "show":
        if card.tvdb_id and db.is_arr_queued(media_type="show", tvdb_id=card.tvdb_id):
            card.in_sonarr = True
        elif card.tmdb_id and db.is_arr_queued(media_type="show", tmdb_id=card.tmdb_id):
            card.in_sonarr = True
    return card


# --- Shared search service -------------------------------------------------

# Structured error kinds so HTTP and chat callers can present errors in the
# way that suits each surface without re-deriving the message strings.
ERROR_NOT_CONFIGURED = "not_configured"
ERROR_BAD_ID = "bad_id"
ERROR_MISSING_QUERY = "missing_query"
ERROR_NOT_FOUND = "not_found"
ERROR_MISMATCH = "mismatch"
ERROR_TMDB = "tmdb_error"


@dataclass
class ExternalSearchResult:
    """Outcome of an external TMDB search.

    ``cards`` includes every result (owned titles keep ``in_library=True`` so
    callers can badge/suppress them); ``items`` is the tool-item projection with
    ``in_library``/``in_radarr``/``in_sonarr``/``already_queued`` flags.
    """

    cards: List[TitleCard] = field(default_factory=list)
    items: List[Dict[str, Any]] = field(default_factory=list)
    total_matched: int = 0
    error: Optional[str] = None
    error_kind: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


def external_tmdb_search(
    db: Database,
    settings: Settings,
    *,
    media_type: str = "movie",
    title: str = "",
    tmdb_id: Optional[int] = None,
    year: Optional[int] = None,
    limit: int = 10,
    reason: str = "",
    client: Any = None,
) -> ExternalSearchResult:
    """Search TMDB for titles and map them to de-duped, flagged cards/items.

    Ownership and Radarr/Sonarr-queue flags are applied against the local
    library so callers can suppress or badge titles already owned/queued.
    """
    title = str(title or "").strip()
    pinned_tmdb_id = int(tmdb_id) if tmdb_id is not None else None
    if pinned_tmdb_id is not None and pinned_tmdb_id <= 0:
        return ExternalSearchResult(
            error="tmdb_id must be a positive integer", error_kind=ERROR_BAD_ID
        )
    if not title and pinned_tmdb_id is None:
        return ExternalSearchResult(
            error="title or tmdb_id is required", error_kind=ERROR_MISSING_QUERY
        )

    year_int = int(year) if year is not None else None
    limit = min(int(limit or 10), 20)
    reason = sanitize_recommendation_reason(reason)

    # The curator always brings its own client: TMDB must not feed a language model.
    tmdb = client or screen_client(settings)
    search_types = external_search_media_types(media_type)
    typed_results: List[tuple[str, Mapping[str, Any]]] = []
    total_matched = 0

    def _search_by_title(
        search_type: str,
    ) -> ExternalSearchResult | tuple[List[Mapping[str, Any]], int]:
        if search_type == "movie":
            page = tmdb.search_movie_page(title, year=year_int)
        else:
            page = tmdb.search_tv_page(title)
        raw_results = page.get("results", [])
        if not isinstance(raw_results, list):
            raw_results = []
        matched = int(page.get("total_results") or len(raw_results))
        ranked = _rank_tmdb_search_results(raw_results, year=year_int, title=title)
        if year_int is not None:
            # Year pin: honest count is filtered matches, not unscoped TMDB total.
            matched = len(ranked)
        # Fail closed: when the caller named a title(+year), never return unrelated hits.
        if title and not ranked:
            return ExternalSearchResult(
                error=(
                    f"No confident match for '{title}'"
                    + (f" ({year_int})" if year_int is not None else "")
                    + ". Do not invent ids; try another title+year."
                ),
                error_kind=ERROR_NOT_FOUND,
            )
        if title and ranked:
            top = ranked[0]
            top_title = str(top.get("title") or top.get("name") or "")
            if not _titles_roughly_match(title, top_title):
                return ExternalSearchResult(
                    error=(
                        f"Top hit '{top_title}' does not match requested title '{title}'. "
                        "Refuse unrelated posters; re-search with a clearer title+year."
                    ),
                    error_kind=ERROR_MISMATCH,
                )
        return ranked, matched

    def _pin_details(search_type: str) -> tuple[Mapping[str, Any], str] | ExternalSearchResult | None:
        assert pinned_tmdb_id is not None
        try:
            details = (
                tmdb.movie_details(pinned_tmdb_id)
                if search_type == "movie"
                else tmdb.tv_details(pinned_tmdb_id)
            )
        except RuntimeError as error:
            return ExternalSearchResult(error=str(error), error_kind=ERROR_TMDB)
        if not isinstance(details, Mapping) or not int(details.get("id") or 0):
            return None
        actual_title = str(details.get("title") or details.get("name") or "")
        actual_year = _tmdb_result_year(details)
        title_ok = (not title) or _titles_roughly_match(title, actual_title)
        year_ok = (
            year_int is None
            or actual_year is None
            or abs(int(actual_year) - int(year_int)) <= 1
        )
        if title_ok and year_ok:
            return details, search_type
        return None

    need_title_search = pinned_tmdb_id is None
    pin_errors: List[ExternalSearchResult] = []
    if pinned_tmdb_id is not None:
        pinned = False
        for search_type in search_types:
            pinned_hit = _pin_details(search_type)
            if isinstance(pinned_hit, ExternalSearchResult):
                pin_errors.append(pinned_hit)
                continue
            if pinned_hit is None:
                continue
            details, resolved_type = pinned_hit
            typed_results = [(resolved_type, details)]
            total_matched = 1
            pinned = True
            break
        if not pinned:
            if title:
                # Stale/wrong numeric ids are common in agent turns — re-search by
                # title+year instead of attaching an unrelated poster.
                need_title_search = True
            elif pin_errors and len(search_types) == 1:
                return pin_errors[0]
            else:
                return ExternalSearchResult(
                    error=f"{search_types[0]} {pinned_tmdb_id} not found",
                    error_kind=ERROR_NOT_FOUND,
                )

    if need_title_search:
        type_errors: List[ExternalSearchResult] = []
        typed_results = []
        total_matched = 0
        for search_type in search_types:
            searched = _search_by_title(search_type)
            if isinstance(searched, ExternalSearchResult):
                type_errors.append(searched)
                continue
            ranked, matched = searched
            total_matched += matched
            typed_results.extend((search_type, item) for item in ranked)
        if not typed_results:
            return type_errors[0] if type_errors else ExternalSearchResult(
                error=(
                    f"No confident match for '{title}'"
                    + (f" ({year_int})" if year_int is not None else "")
                    + ". Do not invent ids; try another title+year."
                ),
                error_kind=ERROR_NOT_FOUND,
            )

    needle = title.casefold()
    typed_results.sort(
        key=lambda pair: 0
        if str(pair[1].get("title") or pair[1].get("name") or "").strip().casefold() == needle
        else 1
    )

    owned_by_type = {search_type: db.owned_tmdb_ids(search_type) for search_type in search_types}
    queued_by_type = {search_type: db.queued_tmdb_ids(search_type) for search_type in search_types}
    excluded_by_type = {search_type: db.excluded_tmdb_ids(search_type) for search_type in search_types}
    cards: List[TitleCard] = []
    items: List[Dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for search_type, item in typed_results:
        if not isinstance(item, Mapping):
            continue
        result_tmdb_id = int(item.get("id") or 0)
        if result_tmdb_id <= 0:
            continue
        key = (search_type, result_tmdb_id)
        if key in seen:
            continue
        seen.add(key)
        if search_type == "show":
            item = _enrich_show_external_ids(item, tmdb, settings=settings)
        card = _apply_queue_flags(db, _tmdb_card(item, search_type, tmdb, reason=reason))
        owned = owned_by_type.get(search_type) or set()
        queued = queued_by_type.get(search_type) or set()
        excluded = excluded_by_type.get(search_type) or set()
        card.in_library = result_tmdb_id in owned
        if result_tmdb_id in queued and search_type == "movie":
            card.in_radarr = True
        cards.append(card)
        tool_item = _tmdb_search_item_to_tool_item(item, search_type)
        tool_item["in_library"] = card.in_library
        tool_item["in_radarr"] = bool(card.in_radarr)
        tool_item["in_sonarr"] = bool(card.in_sonarr)
        tool_item["already_queued"] = bool(
            card.in_radarr
            or card.in_sonarr
            or result_tmdb_id in queued
            or result_tmdb_id in excluded
        )
        tool_item["acquisition_excluded"] = result_tmdb_id in excluded
        if reason:
            tool_item["recommendation_reason"] = reason
        items.append(tool_item)
        if len(items) >= limit:
            break

    return ExternalSearchResult(cards=cards, items=items, total_matched=total_matched)
