"""Tonight's programme: one chooser for every Explore client.

The web used to pick the hero in the browser. This module is that choice,
tested on the server, so the hub can hand every client the same picks.
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.config_store import Settings
from projectionist.library.db import Database

TONIGHT_LIMIT = 6
PICK_FOR_ME_LIMIT = 8
TONIGHT_PICKS_KEY = "_tonight_picks"


def llm_is_configured(settings: Settings) -> bool:
    """Same fact ``GET /api/features`` reports as ``llm_configured``."""
    return bool(settings.llm_api_key or settings.llm_provider == "ollama")


def extract_item_reason(item: Optional[Mapping[str, Any]]) -> Dict[str, str]:
    if not item or not isinstance(item, Mapping):
        return {"sentence": "", "seed_title": ""}
    raw_reason = item.get("reason")
    if isinstance(raw_reason, Mapping):
        sentence = str(raw_reason.get("sentence") or "").strip()
        seed_title = str(raw_reason.get("seed_title") or "").strip()
        if sentence:
            return {"sentence": sentence, "seed_title": seed_title}
    bridge = item.get("specific_bridge")
    if isinstance(bridge, Mapping):
        sentence = str(bridge.get("sentence") or "").strip()
        seed_title = str(bridge.get("seed_title") or "").strip()
        if sentence:
            return {"sentence": sentence, "seed_title": seed_title}
    text = str(item.get("recommendation_reason") or item.get("why") or "").strip()
    seed_title = str(item.get("seed_title") or "").strip()
    return {"sentence": text, "seed_title": seed_title}


def item_identity_key(item: Optional[Mapping[str, Any]]) -> str:
    if not item:
        return ""
    rating_key = item.get("rating_key") or item.get("plex_rating_key") or ""
    title = str(item.get("title") or "").lower()
    tmdb = item.get("tmdb_id")
    tmdb_text = "" if tmdb is None else str(tmdb)
    return "|".join(
        (
            str(item.get("media_type") or ""),
            tmdb_text,
            str(rating_key),
            title,
        )
    )


def _item_rating(item: Mapping[str, Any]) -> float:
    """Hub cards store the TMDB score as ``vote_average``; the web field is ``rating``."""
    for key in ("rating", "vote_average"):
        try:
            value = float(item.get(key) or 0)
        except (TypeError, ValueError):
            value = 0.0
        if value:
            return value
    return 0.0


def select_tonight_hero_candidates(
    *,
    for_you: Optional[Sequence[Mapping[str, Any]]] = None,
    pick_for_me: Optional[Sequence[Mapping[str, Any]]] = None,
    recently_added: Optional[Sequence[Mapping[str, Any]]] = None,
    llm_configured: bool = True,
) -> Dict[str, Any]:
    """Choose Tonight hero candidates and mode.

    Curated: For you items with a specific reason, then Pick for me, then the
    rest of For you. No LLM: Pick for me, then For you, with no reason sentence.
    First-run: highest-rated recent arrivals, with no reason.
    """
    for_you_items = [item for item in (for_you or []) if isinstance(item, Mapping)]
    pick_items = [item for item in (pick_for_me or []) if isinstance(item, Mapping)]
    added_items = [item for item in (recently_added or []) if isinstance(item, Mapping)]
    seen: set[str] = set()

    def push_unique(
        bucket: List[Dict[str, Any]],
        item: Mapping[str, Any],
        include_reason: bool,
    ) -> None:
        key = item_identity_key(item)
        if not key or key in seen:
            return
        seen.add(key)
        reason = extract_item_reason(item) if include_reason else {"sentence": "", "seed_title": ""}
        bucket.append(
            {
                "item": dict(item),
                "reasonSentence": reason["sentence"],
                "seedTitle": reason["seed_title"],
            }
        )

    if not llm_configured:
        candidates: List[Dict[str, Any]] = []
        for item in pick_items:
            push_unique(candidates, item, False)
        for item in for_you_items:
            push_unique(candidates, item, False)
        if not candidates:
            ranked = sorted(added_items, key=_item_rating, reverse=True)
            for item in ranked:
                push_unique(candidates, item, False)
        return {"mode": "no-llm", "candidates": candidates}

    curated: List[Dict[str, Any]] = []
    for item in for_you_items:
        if extract_item_reason(item)["sentence"]:
            push_unique(curated, item, True)
    for item in pick_items:
        push_unique(curated, item, True)
    for item in for_you_items:
        push_unique(curated, item, True)
    if curated:
        return {"mode": "curated", "candidates": curated}

    ranked_arrivals = sorted(added_items, key=_item_rating, reverse=True)
    first_run: List[Dict[str, Any]] = []
    for item in ranked_arrivals:
        push_unique(first_run, item, False)
    return {"mode": "first-run", "candidates": first_run}


def backdrop_accent_key(item: Mapping[str, Any]) -> str:
    """Art-cache key for a title's original backdrop, matching ``load_cached_art``."""
    from projectionist.library.cached_art import _identity

    identity = _identity(item)
    if identity is None:
        return ""
    media_type, id_type, item_id = identity
    return f"{id_type}:{media_type}:{item_id}:backdrop"


def lookup_stored_accent(item: Mapping[str, Any], data_dir: Any) -> Optional[str]:
    """Read a stored accent. Never opens the picture."""
    if data_dir is None:
        return None
    key = backdrop_accent_key(item)
    if not key:
        return None
    from projectionist.library.cached_art import ART_CACHE_NAME
    from projectionist.theater.poster_cache import get_poster_cache

    cache = get_poster_cache(data_dir, cache_name=ART_CACHE_NAME)
    stored = cache.get_accent(key)
    if stored:
        return stored
    for width in (780, 500, 342, 185):
        stored = cache.get_accent(f"{key}:w{width}")
        if stored:
            return stored
    return None


def schedule_missing_accents(items: Sequence[Mapping[str, Any]], data_dir: Any) -> None:
    """Fill accents for backdrops already on disk. Runs off the request path."""
    if data_dir is None:
        return
    keys = []
    for item in items:
        key = backdrop_accent_key(item)
        if key:
            keys.append(key)
    if not keys:
        return
    from projectionist.library.art_accent import accent_from_image_bytes
    from projectionist.library.cached_art import ART_CACHE_NAME
    from projectionist.theater.poster_cache import get_poster_cache
    import threading

    def _run() -> None:
        cache = get_poster_cache(data_dir, cache_name=ART_CACHE_NAME)
        for key in keys:
            if cache.get_accent(key):
                continue
            poster = cache.get(key)
            if poster is None:
                for width in (780, 500, 342, 185):
                    poster = cache.get(f"{key}:w{width}")
                    if poster is not None:
                        break
            if poster is None:
                continue
            accent = accent_from_image_bytes(poster.body)
            if accent:
                cache.put_accent(key, accent)

    threading.Thread(target=_run, name="tonight-accent-fill", daemon=True).start()


def tonight_pick_for_me_items(
    db: Database,
    settings: Settings,
    *,
    user_id: Optional[str],
    is_youth: bool,
    youth_max_rating: Optional[str],
) -> List[Dict[str, Any]]:
    """Same Pick for me list the Explore page asks for, kept with the hub."""
    from projectionist.library.feeds import feed_pick_for_me
    from projectionist.library.query import filters_from_mapping, query_library

    multi_user = bool(getattr(getattr(settings, "features", None), "multi_user_enabled", False))
    resolved_user = user_id
    if not resolved_user:
        resolved_user = "bootstrap-owner" if not multi_user else None
    filters = filters_from_mapping(
        {
            "unwatched_only": True,
            "sort": "vote_average",
            "sort_dir": "desc",
            "limit": PICK_FOR_ME_LIMIT,
        }
    )
    if youth_max_rating:
        filters.youth_max_content_rating = youth_max_rating
        if user_id:
            filters.youth_member_id = str(user_id)
    fillers = list((query_library(db, filters).get("items") or []))
    random.shuffle(fillers)
    payload = feed_pick_for_me(
        db,
        limit=PICK_FOR_ME_LIMIT,
        user_id=resolved_user,
        multi_user_enabled=multi_user,
        youth_max_rating=youth_max_rating if is_youth else None,
        filler_items=fillers,
    )
    items = payload.get("items") or []
    return [dict(item) for item in items if isinstance(item, Mapping)]


def attach_title_accent(payload: Any, data_dir: Any) -> Any:
    """Put the stored backdrop accent on a title-detail payload.

    Reads the sidecar only. A missing colour stays ``null`` and is filled off
    the request path when the backdrop is already on disk.
    """
    if not isinstance(payload, dict):
        return payload
    accent = lookup_stored_accent(payload, data_dir)
    payload["accent"] = accent
    if accent is None:
        schedule_missing_accents([payload], data_dir)
    return payload


def assemble_tonight_block(
    *,
    for_you: Sequence[Mapping[str, Any]],
    pick_for_me: Sequence[Mapping[str, Any]],
    recently_added: Sequence[Mapping[str, Any]],
    llm_configured: bool,
    data_dir: Any = None,
    schedule_accents: bool = False,
) -> Dict[str, Any]:
    selection = select_tonight_hero_candidates(
        for_you=for_you,
        pick_for_me=pick_for_me,
        recently_added=recently_added,
        llm_configured=llm_configured,
    )
    mode = str(selection.get("mode") or "first-run")
    include_reason = mode == "curated"
    items: List[Dict[str, Any]] = []
    missing: List[Mapping[str, Any]] = []
    for candidate in (selection.get("candidates") or [])[:TONIGHT_LIMIT]:
        raw = candidate.get("item") if isinstance(candidate, Mapping) else None
        if not isinstance(raw, Mapping):
            continue
        item = dict(raw)
        sentence = str(candidate.get("reasonSentence") or "") if include_reason else ""
        seed_title = str(candidate.get("seedTitle") or "") if include_reason else ""
        accent = lookup_stored_accent(item, data_dir)
        if accent is None:
            missing.append(item)
        items.append(
            {
                "item": item,
                "reason": {"sentence": sentence, "seed_title": seed_title},
                "backdrop_url": str(item.get("backdrop_url") or ""),
                "poster_url": str(item.get("poster_url") or ""),
                "accent": accent,
            }
        )
    if schedule_accents and missing:
        schedule_missing_accents(missing, data_dir)
    return {"mode": mode, "items": items}


def rail_items(payload: Mapping[str, Any], key: str) -> List[Dict[str, Any]]:
    rails = payload.get("rails") if isinstance(payload, Mapping) else None
    rail = rails.get(key) if isinstance(rails, Mapping) else None
    items = rail.get("items") if isinstance(rail, Mapping) else None
    if not isinstance(items, list):
        return []
    return [dict(item) for item in items if isinstance(item, Mapping)]


def attach_tonight_programme(
    payload: Dict[str, Any],
    db: Database,
    settings: Settings,
    *,
    is_youth: bool = False,
    user_id: Optional[str] = None,
    youth_max_rating: Optional[str] = None,
    data_dir: Any = None,
    picks: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Write ``tonight`` and the cached Pick for me list onto a hub payload."""
    stored = picks if picks is not None else payload.get(TONIGHT_PICKS_KEY)
    if not isinstance(stored, list):
        stored = tonight_pick_for_me_items(
            db,
            settings,
            user_id=user_id,
            is_youth=is_youth,
            youth_max_rating=youth_max_rating,
        )
    pick_items = [dict(item) for item in stored if isinstance(item, Mapping)]
    payload[TONIGHT_PICKS_KEY] = pick_items
    if data_dir is None:
        try:
            data_dir = db.path.parent
        except Exception:  # noqa: BLE001
            data_dir = None
    payload["tonight"] = assemble_tonight_block(
        for_you=rail_items(payload, "for_you"),
        pick_for_me=pick_items,
        recently_added=rail_items(payload, "recently_added"),
        llm_configured=llm_is_configured(settings),
        data_dir=data_dir,
        schedule_accents=True,
    )
    return payload
