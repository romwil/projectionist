"""Owner craft vocabulary — motifs / taste / collections → ChannelRecipe options.

Projectionist is the channel-config plane (Coax vocabulary → Tunarr OpenAPI).
This module only assembles picker options + normalizes a craft payload; publish
lives in ``publish.py``.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.live_channels.queue_padding import queue_pad_options
from projectionist.live_channels.recipes import (
    ChannelRecipe,
    MediaScope,
    ProgrammingMode,
    collection_media_type_matches_scope,
    normalize_media_scope,
    recipe_from_mapping,
)

_MEDIA_SCOPES = (
    {
        "id": MediaScope.TV.value,
        "label": "TV",
        "description": "Episodes from TV libraries only.",
    },
    {
        "id": MediaScope.MOVIES.value,
        "label": "Movies",
        "description": "Movies only.",
    },
    {
        "id": MediaScope.BOTH.value,
        "label": "Both",
        "description": "Movies and TV (mixed pacing).",
    },
)


_SOURCES = (
    {
        "id": "motif",
        "label": "Plot motif",
        "description": "Shuffle titles that match a Plot Lab motif.",
    },
    {
        "id": "taste_cluster",
        "label": "Taste cluster",
        "description": "Shuffle from one of your taste-cluster tags.",
    },
    {
        "id": "collection",
        "label": "Collection / list",
        "description": "Play a Plex or published Projectionist collection in order.",
    },
    {
        "id": "show",
        "label": "TV show",
        "description": "Play one show nonstop — every episode, in order or shuffled.",
    },
    {
        "id": "youth",
        "label": "Youth-safe",
        "description": "Shuffle at or below the household youth rating ceiling.",
    },
)

# Owner-facing modes only — Chaos is a deprecated alias of Shuffle.
_MODES = (
    {"id": ProgrammingMode.SHUFFLE.value, "label": "Shuffle"},
    {"id": ProgrammingMode.SEQUENTIAL.value, "label": "Sequential"},
)

# Accepted craft sources including legacy Chaos for refill of old stations.
_ACCEPTED_SOURCES = frozenset({s["id"] for s in _SOURCES} | {"chaos"})


def next_channel_number(
    existing_numbers: Sequence[int] | None = None,
    *,
    base: int = 100,
    occupied: Sequence[int] | None = None,
) -> int:
    """Pick the next virtual channel number at or above ``base``.

    Skips numbers already used by Tunarr stations **and** occupied OTA / Plex
    Live TV majors so virtual stations do not collide past the 100+ floor.
    """
    floor = max(1, int(base or 100))
    used_existing = [int(n) for n in (existing_numbers or ()) if int(n or 0) > 0]
    blocked = {int(n) for n in used_existing}
    blocked |= {int(n) for n in (occupied or ()) if int(n or 0) > 0}
    candidate = max(floor, (max(used_existing) + 1) if used_existing else floor)
    while candidate in blocked:
        candidate += 1
    return candidate


def _append_collection_row(
    collections: List[Dict[str, Any]],
    *,
    collection_id: str,
    title: str,
    item_count: int = 0,
    source: str,
    media_type: str = "",
    extra: Optional[Mapping[str, Any]] = None,
) -> None:
    cid = str(collection_id or "").strip()
    name = str(title or "").strip()
    if not name:
        return
    # One row per id. Two lists may share a title; both stay pickable.
    if cid and any(str(row.get("id") or "") == cid for row in collections):
        return
    row: Dict[str, Any] = {
        "id": cid,
        "title": name,
        "item_count": int(item_count or 0),
        "label": name,
        "source": source,
    }
    if media_type:
        row["media_type"] = media_type
    if extra:
        row.update({k: v for k, v in extra.items() if v not in (None, "")})
    collections.append(row)


_LIST_GROUP_ORDER = ("mine", "course", "shared", "curator", "published")


def _household_list_rows(db: Any, owner_user_id: Optional[str]) -> List[Dict[str, Any]]:
    """Every list the owner can see, tagged by group, with its movie/show split.

    Groups: the owner's own lists ("mine"), courses ("course"), lists shared with
    them ("shared"), curator lists ("curator") and other members' published lists
    ("published"). Other members' private, unshared lists stay private.
    """
    raw: List[Mapping[str, Any]] = []
    for loader in ("list_visible_curated_lists", "list_published_lists"):
        fn = getattr(db, loader, None)
        if fn is None:
            continue
        try:
            rows = fn(user_id=owner_user_id) if loader == "list_visible_curated_lists" else fn()
        except Exception:  # noqa: BLE001
            continue
        raw.extend(r for r in rows or [] if isinstance(r, Mapping))
    seen: set[str] = set()
    lists: List[Dict[str, Any]] = []
    for row in raw:
        lid = str(row.get("id") or "").strip()
        title = str(row.get("name") or row.get("title") or "").strip()
        if not lid or not title or lid in seen:
            continue
        seen.add(lid)
        kind = str(row.get("list_kind") or "list").strip() or "list"
        mine = owner_user_id is None or str(row.get("user_id") or "") == str(owner_user_id)
        if kind == "course":
            group = "course"
        elif mine:
            group = "mine"
        elif str(row.get("curator_name") or "").strip():
            group = "curator"
        elif str(row.get("visibility") or "") == "published":
            group = "published"
        else:
            group = "shared"
        lists.append(
            {
                "id": lid,
                "title": title,
                "item_count": int(row.get("item_count") or 0),
                "list_kind": kind,
                "group": group,
                "owner_name": str(row.get("owner_name") or row.get("curator_name") or ""),
                "media_types": {},
            }
        )
    counts = {}
    fn = getattr(db, "curated_list_media_type_counts", None)
    if fn is not None and lists:
        try:
            counts = fn([row["id"] for row in lists]) or {}
        except Exception:  # noqa: BLE001
            counts = {}
    for row in lists:
        split = dict(counts.get(row["id"]) or {})
        row["media_types"] = split
        kinds = {k for k, v in split.items() if v}
        if kinds == {"movie"}:
            row["media_type"] = "movie"
        elif kinds == {"show"}:
            row["media_type"] = "show"
    lists.sort(
        key=lambda r: (
            _LIST_GROUP_ORDER.index(r["group"]) if r["group"] in _LIST_GROUP_ORDER else 9,
            r["title"].casefold(),
        )
    )
    return lists


def _load_plex_collections(settings: Any) -> tuple[List[Dict[str, Any]], str]:
    """Return (rows, error). Empty error means success (even if zero collections)."""
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    plex_token = str(getattr(settings, "plex_token", "") or "").strip()
    if not plex_url or not plex_token:
        return [], "Plex URL/token not configured — showing Projectionist lists only."

    from projectionist.config_store import resolve_plex_section
    from projectionist.connectors.plex import PlexClient
    from projectionist.connectors.plex_collections import (
        is_ephemeral_collection_title,
        list_collections,
    )
    from projectionist.library.db import EPHEMERAL_COLLECTION_PREFIX

    movie_section = resolve_plex_section(settings, "movie")
    tv_section = resolve_plex_section(settings, "show")
    if not movie_section and not tv_section:
        return [], "Plex movie/TV library sections are not mapped."

    client = PlexClient(plex_url, plex_token, timeout=20)
    rows: List[Dict[str, Any]] = []
    try:
        for section_id, media_type in (
            (movie_section, "movie"),
            (tv_section, "show"),
        ):
            if not section_id:
                continue
            for coll in list_collections(client, str(section_id)):
                title = str(coll.title or "").strip()
                if not title:
                    continue
                if is_ephemeral_collection_title(
                    title, prefix=EPHEMERAL_COLLECTION_PREFIX
                ):
                    continue
                _append_collection_row(
                    rows,
                    collection_id=str(coll.rating_key or ""),
                    title=title,
                    item_count=int(getattr(coll, "child_count", 0) or 0),
                    source="plex",
                    media_type=str(coll.media_type or media_type),
                )
    except Exception as error:  # noqa: BLE001
        return [], f"Could not load Plex collections: {str(error)[:180]}"
    rows.sort(key=lambda r: str(r.get("title") or "").casefold())
    return rows, ""


def build_craft_options(
    db: Any = None,
    *,
    settings: Any = None,
    owner_user_id: Optional[str] = None,
    existing_channel_numbers: Sequence[int] | None = None,
    occupied_channel_numbers: Sequence[int] | None = None,
) -> Dict[str, Any]:
    """Picker payload for Admin → Live Channels → Craft a station."""
    tunarr = getattr(settings, "tunarr", None) if settings is not None else None
    base = int(getattr(tunarr, "channel_number_base", 100) or 100) if tunarr else 100
    occupied = list(occupied_channel_numbers or ())
    if not occupied and settings is not None:
        try:
            from projectionist.live_channels.plex_attach import (
                collect_plex_occupied_channel_numbers,
            )

            occupied = collect_plex_occupied_channel_numbers(settings)
        except Exception:  # noqa: BLE001
            occupied = []

    clusters: List[Dict[str, Any]] = []
    motifs: List[Dict[str, Any]] = []
    collections: List[Dict[str, Any]] = []
    collections_error = ""
    published_count = 0
    plex_count = 0

    if db is not None and owner_user_id and hasattr(db, "get_user_taste_overrides"):
        try:
            for row in db.get_user_taste_overrides(owner_user_id) or []:
                if not isinstance(row, Mapping):
                    continue
                tag = str(row.get("cluster_tag") or row.get("tag") or "").strip()
                if not tag:
                    continue
                clusters.append(
                    {
                        "cluster_tag": tag,
                        "weight": float(row.get("weight") or 0),
                        "label": tag,
                    }
                )
        except Exception:  # noqa: BLE001
            clusters = []
        clusters.sort(key=lambda r: (-float(r.get("weight") or 0), r["cluster_tag"]))

    if db is not None:
        try:
            from projectionist.library.facets import library_facet_catalog

            catalog = library_facet_catalog(db, "motif", limit=24)
            for row in catalog.get("facets") or []:
                if not isinstance(row, Mapping):
                    continue
                value = str(row.get("value") or row.get("motif") or "").strip()
                if not value:
                    continue
                motifs.append(
                    {
                        "value": value,
                        "count": int(row.get("count") or row.get("cnt") or 0),
                        "label": value,
                    }
                )
        except Exception:  # noqa: BLE001
            motifs = []

        for row in _household_list_rows(db, owner_user_id):
            _append_collection_row(
                collections,
                collection_id=str(row["id"]),
                title=str(row["title"]),
                item_count=int(row["item_count"]),
                source="list",
                media_type=str(row.get("media_type") or ""),
                extra={
                    "group": row["group"],
                    "list_kind": row["list_kind"],
                    "owner_name": row.get("owner_name") or "",
                    "media_types": row["media_types"],
                },
            )
            published_count += 1

    if settings is not None:
        plex_rows, plex_error = _load_plex_collections(settings)
        collections_error = plex_error
        for row in plex_rows:
            _append_collection_row(
                collections,
                collection_id=str(row.get("id") or ""),
                title=str(row.get("title") or ""),
                item_count=int(row.get("item_count") or 0),
                source="plex",
                media_type=str(row.get("media_type") or ""),
                extra={"group": "plex"},
            )
            plex_count += 1

    youth_max = "PG-13"
    if settings is not None:
        try:
            from projectionist.youth.rating_gate import resolve_youth_max_rating

            youth_max = resolve_youth_max_rating(settings) or "PG-13"
        except Exception:  # noqa: BLE001
            youth_max = "PG-13"

    from projectionist.live_channels.filters import (
        craft_filter_options,
        exclusion_collection_name,
    )

    filter_opts = craft_filter_options(db)
    exclusion_name = exclusion_collection_name(settings)

    collections_total = len(collections)
    if not collections:
        if collections_error:
            empty_reason = "error"
            empty_hint = collections_error
        else:
            empty_reason = "none"
            empty_hint = (
                "No lists or Plex collections yet. Make a list under Library → Lists, "
                "or ask the Curator to build one."
            )
    else:
        empty_reason = ""
        empty_hint = ""

    pad_minutes = 15
    if tunarr is not None:
        try:
            pad_minutes = max(0, min(int(getattr(tunarr, "pad_flex_max_minutes", 15) or 0), 30))
        except (TypeError, ValueError):
            pad_minutes = 15

    return {
        "sources": list(_SOURCES),
        "programming_modes": list(_MODES),
        "media_scopes": list(_MEDIA_SCOPES),
        "motifs": motifs[:24],
        "taste_clusters": clusters[:16],
        # Full list — Admin filters client-side by media_scope; do not hard-cap.
        "collections": collections,
        "collections_total": collections_total,
        "collections_published_count": published_count,
        "collections_plex_count": plex_count,
        "collections_error": collections_error,
        "collections_empty_reason": empty_reason,
        "collections_empty_hint": empty_hint,
        "channel_number_base": base,
        "next_channel_number": next_channel_number(
            existing_channel_numbers, base=base, occupied=occupied
        ),
        "occupied_channel_numbers": sorted({int(n) for n in occupied if int(n or 0) > 0}),
        "youth_max_rating": youth_max,
        "filter_options": filter_opts,
        "exclusion_collection_name": exclusion_name,
        "pad_flex_max_minutes": pad_minutes,
        "queue_pad": queue_pad_options(),
        "empty_library": not bool(motifs or clusters or collections),
        "soft_default": 30,
        "soft_cap": 80,
        "full_run_cap": 1000,
        "hint": (
            "Pick TV, Movies, or Both, then a motif, taste cluster, collection, "
            "or youth-safe recipe. Stack additive filters (genre ∩ decade ∩ theme) before "
            "publish — preview shows the match count. Collection/show stations fill the "
            "full resolved pool (up to 1000). Motif / taste craft samples about 30–80 "
            "programs (soft cap). Channel numbers skip OTA majors already in Plex. "
            f"Titles in the “{exclusion_name}” Plex collection are skipped."
        ),
    }


def recipe_from_craft_payload(
    data: Mapping[str, Any],
    *,
    default_number: int = 100,
) -> ChannelRecipe:
    """Normalize an Admin craft form into a ``ChannelRecipe``."""
    from projectionist.live_channels.recipes import normalize_programming_mode

    payload = dict(data or {})
    source = str(payload.get("source") or "motif").strip().lower() or "motif"
    if source not in _ACCEPTED_SOURCES:
        source = "motif"
    # Legacy Chaos craft → Shuffle of the media_scope pool.
    if source == "chaos":
        payload.setdefault("programming_mode", ProgrammingMode.SHUFFLE.value)

    name = str(payload.get("name") or "").strip()
    motif = str(payload.get("motif") or "").strip()
    cluster = str(payload.get("cluster_tag") or "").strip()
    collection_title = str(
        payload.get("collection_title") or payload.get("collection_name") or ""
    ).strip()
    collection_id = str(payload.get("collection_id") or "").strip()
    from projectionist.live_channels.filters import (
        craft_filters_station_name,
        normalize_craft_filters,
    )

    craft_filters = normalize_craft_filters(
        payload.get("craft_filters") or payload.get("filters") or {}
    )

    if not name:
        filter_name = craft_filters_station_name(
            craft_filters,
            motif=motif if source == "motif" else "",
            cluster_tag=cluster if source == "taste_cluster" else "",
        )
        # Prefer filter-aware labels when the owner stacked decade/genre/theme —
        # Admin auto-selects the first motif, which otherwise reuses e.g. "Mystery".
        if filter_name and not craft_filters.is_empty():
            name = filter_name
        elif source == "motif" and motif:
            name = motif.title() if motif.islower() else motif
        elif source == "taste_cluster" and cluster:
            name = cluster.title() if cluster.islower() else cluster
        elif source == "collection" and collection_title:
            name = collection_title
        elif source == "youth":
            name = "Youth Safe"
        elif source == "chaos":
            name = "Library Shuffle"
        else:
            name = "Custom Station"
    name = name[:48]

    try:
        number = int(payload.get("number") or 0)
    except (TypeError, ValueError):
        number = 0
    if number <= 0:
        number = int(default_number or 100)

    mode_raw = str(payload.get("programming_mode") or "").strip().lower()
    if not mode_raw:
        if source == "collection":
            mode_raw = ProgrammingMode.SEQUENTIAL.value
        else:
            mode_raw = ProgrammingMode.SHUFFLE.value
    mode_raw = normalize_programming_mode(mode_raw).value

    youth_safe = bool(payload.get("youth_safe")) or source == "youth"
    media_scope = normalize_media_scope(payload.get("media_scope"))
    # Collection media_type can tighten scope when owner left Both.
    collection_media_type = str(payload.get("collection_media_type") or "").strip()
    if (
        source == "collection"
        and collection_media_type
        and media_scope == MediaScope.BOTH.value
    ):
        if collection_media_type_matches_scope(collection_media_type, MediaScope.TV.value):
            media_scope = MediaScope.TV.value
        elif collection_media_type_matches_scope(
            collection_media_type, MediaScope.MOVIES.value
        ):
            media_scope = MediaScope.MOVIES.value

    summary = str(payload.get("summary") or "").strip()
    if not summary:
        if source == "motif" and motif:
            summary = f"Motif station for “{motif}”"
        elif source == "taste_cluster" and cluster:
            summary = f"Shuffle station from your “{cluster}” taste cluster"
        elif source == "collection" and collection_title:
            summary = f"Sequential channel from collection “{collection_title}”"
        elif source == "youth":
            summary = "Youth-safe shuffle (rating gate applied when filling)."
        else:
            summary = "Custom Live Channels station."

    return recipe_from_mapping(
        {
            "name": name,
            "number": number,
            "source": source,
            "programming_mode": mode_raw,
            "media_scope": media_scope,
            "cluster_tag": cluster,
            "motif": motif,
            "collection_id": collection_id,
            "collection_title": collection_title,
            "youth_safe": youth_safe,
            "summary": summary,
            "item_hints": payload.get("item_hints") or (),
            "item_rating_keys": payload.get("item_rating_keys") or (),
            "craft_filters": craft_filters.to_dict(),
            "queue_pad": payload.get("queue_pad") or {},
        }
    )


def refresh_list_rows(payload: Dict[str, Any], db: Any, owner_user_id: Optional[str]) -> Dict[str, Any]:
    """Swap in fresh household list rows; Plex rows (slow to fetch) stay as cached.

    Lists are a local query, so a list made a moment ago shows up on the next
    open of the picker instead of after the cache's soft TTL.
    """
    if db is None or not isinstance(payload, dict):
        return payload
    plex_rows = [
        row
        for row in payload.get("collections") or []
        if isinstance(row, Mapping) and str(row.get("source") or "") == "plex"
    ]
    fresh: List[Dict[str, Any]] = []
    for row in _household_list_rows(db, owner_user_id):
        _append_collection_row(
            fresh,
            collection_id=str(row["id"]),
            title=str(row["title"]),
            item_count=int(row["item_count"]),
            source="list",
            media_type=str(row.get("media_type") or ""),
            extra={
                "group": row["group"],
                "list_kind": row["list_kind"],
                "owner_name": row.get("owner_name") or "",
                "media_types": row["media_types"],
            },
        )
    out = dict(payload)
    out["collections"] = fresh + [dict(row) for row in plex_rows]
    out["collections_total"] = len(out["collections"])
    out["collections_published_count"] = len(fresh)
    if out["collections"]:
        out["collections_empty_reason"] = ""
        out["collections_empty_hint"] = ""
    return out
