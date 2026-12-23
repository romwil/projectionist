"""Resolve a Live Studio source to its pool of playable programmes.

A source is one row of a channel's pool (``live_sources``). Library-backed
kinds reuse today's recipe resolution (``resolve_native_programs_for_recipe``),
so an imported station draws from exactly the pool it drew from before.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Mapping, Optional

from projectionist.live_channels.recipes import ChannelRecipe, recipe_from_mapping

_RECENT_LIMIT = 60


def show_key_for(program: Mapping[str, Any]) -> str:
    """Continuity key: the show for an episode, empty for a movie."""
    show = str(program.get("show_title") or "").strip()
    if show and str(program.get("media_type") or "episode") == "episode":
        return show.casefold()
    return ""


def recipe_for_source(source: Mapping[str, Any], *, channel_name: str = "", youth_safe: bool = False) -> Optional[ChannelRecipe]:
    """The recipe a library-backed source resolves through, or None for snapshot kinds."""
    kind = str(source.get("kind") or "").strip().lower()
    rules: Mapping[str, Any] = source.get("rules") if isinstance(source.get("rules"), Mapping) else {}
    stored = rules.get("recipe")
    if isinstance(stored, Mapping) and stored:
        return recipe_from_mapping(stored)
    ref = str(source.get("ref") or "").strip()
    scope = str(rules.get("media_scope") or "both")
    base: Dict[str, Any] = {
        "name": channel_name or str(source.get("label") or "Channel"),
        "number": 0,
        "media_scope": scope,
        "programming_mode": "sequential",
        "youth_safe": youth_safe,
        "craft_filters": rules.get("filters") or {},
    }
    if kind == "list":
        base.update(source="collection", collection_id=ref)
    elif kind == "collection":
        if ref.isdigit():
            base.update(source="collection", collection_id=ref)
        else:
            base.update(source="collection", collection_title=ref)
    elif kind == "show":
        base.update(source="show", item_rating_keys=[ref] if ref else [], item_hints=[source.get("label") or ""])
    elif kind == "filter":
        base.update(source="motif", motif=str(rules.get("motif") or ""), programming_mode="shuffle")
    elif kind == "items":
        keys = [str(k) for k in (rules.get("rating_keys") or []) if str(k).strip()]
        if not keys:
            return None
        base.update(source="collection", item_rating_keys=keys)
    else:
        return None
    return recipe_from_mapping(base)


def _apply_show_rules(programs: List[Dict[str, Any]], rules: Mapping[str, Any]) -> List[Dict[str, Any]]:
    season_from = rules.get("season_from")
    season_to = rules.get("season_to")
    skip_specials = bool(rules.get("skip_specials"))
    out: List[Dict[str, Any]] = []
    for program in programs:
        season = program.get("season")
        if program.get("media_type") == "episode" and season is not None:
            try:
                number = int(season)
            except (TypeError, ValueError):
                number = None
            if number is not None:
                if skip_specials and number == 0:
                    continue
                if season_from is not None and number < int(season_from):
                    continue
                if season_to is not None and number > int(season_to):
                    continue
        out.append(program)
    return out


def _holiday_pool(settings: Any, source: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Holiday channels keep their own sync: the pool is that channel's synced cycle."""
    from projectionist.live_channels.native_schedule import load_schedule

    rules = source.get("rules") if isinstance(source.get("rules"), Mapping) else {}
    lineup_id = str(rules.get("lineup_channel_id") or "").strip()
    doc = load_schedule(settings)
    channel = (doc.get("channels") or {}).get(lineup_id)
    if not isinstance(channel, Mapping):
        return []
    return snapshot_programs(channel.get("items") or [])


def snapshot_programs(items: Any) -> List[Dict[str, Any]]:
    """Content items of a stored lineup cycle, as programmes."""
    out: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, Mapping) or str(item.get("type") or "") == "flex":
            continue
        try:
            duration = int(item.get("duration_ms") or 0)
        except (TypeError, ValueError):
            duration = 0
        key = str(item.get("plex_rating_key") or "").strip()
        if duration <= 0 or not key:
            continue
        out.append(
            {
                "plex_rating_key": key,
                "title": str(item.get("title") or "").strip() or "Untitled",
                "show_title": str(item.get("show_title") or ""),
                "season": item.get("season"),
                "episode": item.get("episode"),
                "year": item.get("year"),
                "overview": str(item.get("overview") or ""),
                "content_rating": str(item.get("content_rating") or ""),
                "media_type": str(item.get("media_type") or ("episode" if item.get("show_title") else "movie")),
                "duration_ms": duration,
            }
        )
    return out


def _recently_added(conn: sqlite3.Connection, rules: Mapping[str, Any]) -> List[Dict[str, Any]]:
    from projectionist.live_channels.curator_channel import _movie_program_from_row
    from projectionist.live_channels.cycle_rebuild import _columns

    cols = _columns(conn, "library_items")
    if "added_at" not in cols:
        return []
    limit = max(1, min(int(rules.get("limit") or _RECENT_LIMIT), 200))
    rows = conn.execute(
        """
        SELECT * FROM library_items
        WHERE media_type = 'movie' AND rating_key IS NOT NULL AND rating_key != ''
        ORDER BY added_at DESC, id DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for row in rows:
        program = _movie_program_from_row(row)
        if program:
            out.append(program)
    return out


def resolve_source_pool(
    source: Mapping[str, Any],
    *,
    settings: Any = None,
    db: Any = None,
    channel_name: str = "",
    youth_safe: bool = False,
    youth_max_rating: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Every programme ``source`` can air, in its natural order (before the order rule)."""
    kind = str(source.get("kind") or "").strip().lower()
    rules = source.get("rules") if isinstance(source.get("rules"), Mapping) else {}
    programs: List[Dict[str, Any]]
    if kind == "holiday":
        programs = _holiday_pool(settings, source)
    elif kind == "items" and rules.get("snapshot"):
        programs = snapshot_programs(rules.get("snapshot"))
    elif kind == "recently_added":
        from projectionist.live_channels.curator_channel import _library_connection

        with _library_connection(settings, db=db) as conn:
            programs = _recently_added(conn, rules) if conn is not None else []
    else:
        recipe = recipe_for_source(source, channel_name=channel_name, youth_safe=youth_safe)
        if recipe is None:
            return []
        from projectionist.live_channels.curator_channel import resolve_native_programs_for_recipe

        programs = [dict(p) for p in resolve_native_programs_for_recipe(recipe, settings=settings, db=db)]
    programs = [dict(p) for p in programs if int(p.get("duration_ms") or 0) > 0 and p.get("plex_rating_key")]
    programs = _apply_show_rules(programs, rules)
    if youth_safe or youth_max_rating:
        from projectionist.live_channels.recipes import (
            apply_youth_gate_to_items,
            resolve_recipe_youth_max_rating,
        )

        ceiling = resolve_recipe_youth_max_rating(settings=settings, max_rating=youth_max_rating)
        programs = list(apply_youth_gate_to_items(programs, settings=settings, max_rating=ceiling))
    return programs
