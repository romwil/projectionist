"""Enrichment, access control, copy-on-edit, and youth filtering for Lists & Watchlist."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from fastapi import HTTPException

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.youth.apply import youth_max_for_user
from projectionist.youth.rating_gate import content_rating_allowed


def _user_display_name(user_row: Optional[Mapping[str, Any]], fallback: str = "") -> str:
    if not user_row:
        return fallback
    return str(
        user_row.get("display_name")
        or user_row.get("preferred_name")
        or user_row.get("username")
        or fallback
    )


def _bulk_user_names(db: Database, user_ids: Sequence[Optional[str]]) -> Dict[str, str]:
    clean_ids = sorted({str(uid) for uid in user_ids if uid})
    if not clean_ids:
        return {}
    placeholders = ",".join("?" * len(clean_ids))
    out: Dict[str, str] = {}
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT id, display_name, preferred_name FROM users WHERE id IN ({placeholders})",
            clean_ids,
        ).fetchall()
    for row in rows:
        name = str(row["preferred_name"] or row["display_name"] or "")
        out[str(row["id"])] = name
    return out


def _bulk_library_for_list_items(
    db: Database, items: Sequence[Mapping[str, Any]]
) -> Tuple[Dict[int, Dict[str, Any]], Dict[Tuple[str, str, int], Dict[str, Any]]]:
    lib_ids: List[int] = []
    movie_tmdbs: List[int] = []
    show_tvdbs: List[int] = []
    show_tmdbs: List[int] = []
    for item in items:
        if item.get("library_item_id") is not None:
            lib_ids.append(int(item["library_item_id"]))
        media_type = str(item.get("media_type") or "movie")
        tmdb_id = item.get("tmdb_id")
        tvdb_id = item.get("tvdb_id")
        if media_type == "movie" and tmdb_id is not None:
            movie_tmdbs.append(int(tmdb_id))
        elif media_type == "show":
            if tvdb_id is not None:
                show_tvdbs.append(int(tvdb_id))
            if tmdb_id is not None:
                show_tmdbs.append(int(tmdb_id))

    by_id: Dict[int, Dict[str, Any]] = {}
    by_key: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
    select_cols = (
        "id, media_type, tmdb_id, tvdb_id, rating_key, poster_url, "
        "year, runtime_minutes, content_rating"
    )
    with db.connect() as conn:
        if lib_ids:
            uniq = sorted(set(lib_ids))
            ph = ",".join("?" * len(uniq))
            for row in conn.execute(
                f"SELECT {select_cols} FROM library_items WHERE id IN ({ph})",
                uniq,
            ).fetchall():
                by_id[int(row["id"])] = dict(row)
        if movie_tmdbs:
            uniq = sorted(set(movie_tmdbs))
            ph = ",".join("?" * len(uniq))
            for row in conn.execute(
                f"SELECT {select_cols} FROM library_items WHERE media_type = 'movie' AND tmdb_id IN ({ph})",
                uniq,
            ).fetchall():
                if row["tmdb_id"] is not None:
                    by_key[("movie", "tmdb", int(row["tmdb_id"]))] = dict(row)
        if show_tvdbs:
            uniq = sorted(set(show_tvdbs))
            ph = ",".join("?" * len(uniq))
            for row in conn.execute(
                f"SELECT {select_cols} FROM library_items WHERE media_type = 'show' AND tvdb_id IN ({ph})",
                uniq,
            ).fetchall():
                if row["tvdb_id"] is not None:
                    by_key[("show", "tvdb", int(row["tvdb_id"]))] = dict(row)
        if show_tmdbs:
            uniq = sorted(set(show_tmdbs))
            ph = ",".join("?" * len(uniq))
            for row in conn.execute(
                f"SELECT {select_cols} FROM library_items WHERE media_type = 'show' AND tmdb_id IN ({ph})",
                uniq,
            ).fetchall():
                if row["tmdb_id"] is not None:
                    by_key.setdefault(("show", "tmdb", int(row["tmdb_id"])), dict(row))
    return by_id, by_key


def _match_library_row(
    item: Mapping[str, Any],
    by_id: Dict[int, Dict[str, Any]],
    by_key: Dict[Tuple[str, str, int], Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    lib_id = item.get("library_item_id")
    if lib_id is not None and int(lib_id) in by_id:
        return by_id[int(lib_id)]
    media_type = str(item.get("media_type") or "movie")
    tmdb_id = item.get("tmdb_id")
    tvdb_id = item.get("tvdb_id")
    if media_type == "movie" and tmdb_id is not None:
        return by_key.get(("movie", "tmdb", int(tmdb_id)))
    if media_type == "show":
        if tvdb_id is not None:
            hit = by_key.get(("show", "tvdb", int(tvdb_id)))
            if hit is not None:
                return hit
        if tmdb_id is not None:
            return by_key.get(("show", "tmdb", int(tmdb_id)))
    return None


def filter_watchlist_for_youth(
    db: Database,
    items: List[Dict[str, Any]],
    *,
    user: Any,
    settings: Settings,
) -> List[Dict[str, Any]]:
    """Fail-closed youth content-rating filter for watchlist pins."""
    max_rating = youth_max_for_user(user, settings)
    if max_rating is None or not items:
        return items
    from projectionist.watchlist.curate import _bulk_library_lookup, _row_for_pin

    library_by_key = _bulk_library_lookup(db, items)
    kept: List[Dict[str, Any]] = []
    for item in items:
        rating = item.get("content_rating")
        if not rating:
            row = _row_for_pin(
                library_by_key,
                media_type=str(item.get("media_type") or "movie"),
                tmdb_id=item.get("tmdb_id"),
                tvdb_id=item.get("tvdb_id"),
            )
            if row is not None:
                rating = row.get("content_rating")
        if content_rating_allowed(rating, max_rating=max_rating):
            kept.append(item)
    return kept


def resolve_list_access(
    db: Database,
    raw_list: Mapping[str, Any],
    *,
    user: Any,
    multi_user: bool,
) -> Dict[str, Any]:
    """Determine visibility, ownership, source, and edit rights for ``user`` on ``raw_list``."""
    viewer_id: Optional[str] = str(user.id) if multi_user else None
    list_owner_id: Optional[str] = (
        str(raw_list["user_id"]) if raw_list.get("user_id") is not None else None
    )
    curator_name = str(raw_list.get("curator_name") or "").strip()
    copied_from = raw_list.get("copied_from_list_id")
    is_uncopied_curator = bool(curator_name) and not copied_from
    visibility = str(raw_list.get("visibility") or "private")

    if multi_user:
        owns_row = list_owner_id is not None and list_owner_id == viewer_id
    else:
        owns_row = list_owner_id is None

    share = (
        db.get_curated_list_share(str(raw_list["id"]), viewer_id)
        if multi_user and viewer_id is not None and not owns_row
        else None
    )

    is_curator_visible = is_uncopied_curator and (
        owns_row or visibility == "published" or list_owner_id is None or share is not None
    )
    is_published_visible = visibility == "published"

    visible = owns_row or share is not None or is_curator_visible or is_published_visible

    if is_uncopied_curator:
        source = "curator"
        is_owner = False
        can_edit = True  # triggers copy-on-edit
    elif owns_row:
        source = "mine"
        is_owner = True
        can_edit = True
    else:
        source = "shared"
        is_owner = False
        can_edit = bool(share and share.get("can_edit"))

    return {
        "visible": visible,
        "owns_row": owns_row,
        "is_owner": is_owner,
        "is_uncopied_curator": is_uncopied_curator,
        "source": source,
        "can_edit": can_edit,
        "share": share,
        "viewer_id": viewer_id,
    }


def enrich_curated_lists(
    db: Database,
    raw_lists: List[Dict[str, Any]],
    *,
    user: Any,
    settings: Settings,
    include_items: bool = False,
) -> List[Dict[str, Any]]:
    """Attach owner, shared_with, source, runtime totals, posters, and youth-filtered items."""
    if not raw_lists:
        return []
    multi_user = bool(settings.features.multi_user_enabled)
    max_rating = youth_max_for_user(user, settings)
    list_ids = [str(row["id"]) for row in raw_lists]

    shares_by_list = db.list_curated_list_shares_bulk(list_ids)
    items_by_list: Dict[str, List[Dict[str, Any]]] = {}
    need_fetch: List[str] = []
    for row in raw_lists:
        lid = str(row["id"])
        if row.get("items") is not None:
            items_by_list[lid] = list(row["items"])
        else:
            need_fetch.append(lid)
    if need_fetch:
        items_by_list.update(db.list_curated_list_items_bulk(need_fetch))

    all_items: List[Dict[str, Any]] = [
        item for items in items_by_list.values() for item in items
    ]
    lib_by_id, lib_by_key = _bulk_library_for_list_items(db, all_items)

    user_ids: List[Optional[str]] = [row.get("user_id") for row in raw_lists]
    for item in all_items:
        user_ids.append(item.get("added_by_user_id"))
    user_names = _bulk_user_names(db, user_ids)

    default_owner_name = str(
        getattr(user, "preferred_name", None)
        or getattr(user, "display_name", None)
        or "You"
    )

    # Courses carry the requesting member's own progress (never anyone else's).
    viewer_id = getattr(user, "id", None) if user is not None else None
    progress_by_key: Dict[str, Dict[str, Any]] = {}
    if viewer_id and any(str(row.get("list_kind") or "") == "course" for row in raw_lists):
        from projectionist.library.member_progress import progress_for_keys

        course_keys = [
            str(lib.get("rating_key"))
            for row in raw_lists
            if str(row.get("list_kind") or "") == "course"
            for raw_item in items_by_list.get(str(row["id"]), [])
            for lib in [_match_library_row(raw_item, lib_by_id, lib_by_key)]
            if lib and lib.get("rating_key")
        ]
        progress_by_key = progress_for_keys(db, viewer_id, course_keys)

    enriched_lists: List[Dict[str, Any]] = []
    for raw in raw_lists:
        lid = str(raw["id"])
        access = resolve_list_access(db, raw, user=user, multi_user=multi_user)
        curator_name = str(raw.get("curator_name") or "").strip()
        owner_uid = str(raw["user_id"]) if raw.get("user_id") is not None else None
        if access["source"] == "curator" and curator_name:
            owner_info = {"id": None, "name": curator_name}
        elif owner_uid and owner_uid in user_names:
            owner_info = {"id": owner_uid, "name": user_names[owner_uid]}
        elif access["owns_row"]:
            owner_info = {"id": owner_uid, "name": default_owner_name}
        else:
            owner_info = {"id": owner_uid, "name": "Household"}

        is_course = str(raw.get("list_kind") or "") == "course"
        visible_items: List[Dict[str, Any]] = []
        total_runtime_min = 0
        preview_posters: List[str] = []

        for raw_item in items_by_list.get(lid, []):
            lib_row = _match_library_row(raw_item, lib_by_id, lib_by_key)
            content_rating = str(lib_row.get("content_rating") or "") if lib_row else ""
            if max_rating is not None and not content_rating_allowed(
                content_rating, max_rating=max_rating
            ):
                continue
            runtime_min: Optional[int] = None
            duration_ms: Optional[int] = None
            year: Optional[int] = None
            poster_url: Optional[str] = None
            rating_key: Optional[str] = None
            in_library = False
            if lib_row is not None:
                in_library = True
                if lib_row.get("runtime_minutes") is not None:
                    runtime_min = int(lib_row["runtime_minutes"])
                    duration_ms = runtime_min * 60_000
                    total_runtime_min += runtime_min
                if lib_row.get("year") is not None:
                    year = int(lib_row["year"])
                if lib_row.get("poster_url"):
                    poster_url = str(lib_row["poster_url"])
                if lib_row.get("rating_key"):
                    rating_key = str(lib_row["rating_key"])
            if poster_url and len(preview_posters) < 3:
                preview_posters.append(poster_url)
            added_by_uid = raw_item.get("added_by_user_id")
            item_out = dict(raw_item)
            if lib_row is not None:
                if item_out.get("library_item_id") is None and lib_row.get("id") is not None:
                    item_out["library_item_id"] = int(lib_row["id"])
                if item_out.get("tmdb_id") is None and lib_row.get("tmdb_id") is not None:
                    item_out["tmdb_id"] = int(lib_row["tmdb_id"])
                if item_out.get("tvdb_id") is None and lib_row.get("tvdb_id") is not None:
                    item_out["tvdb_id"] = int(lib_row["tvdb_id"])
            item_out.update(
                {
                    "year": year,
                    "runtime_min": runtime_min,
                    "duration_ms": duration_ms,
                    "poster_url": poster_url,
                    "rating_key": rating_key,
                    "in_library": in_library,
                    "content_rating": content_rating or None,
                    "added_by_name": user_names.get(str(added_by_uid)) if added_by_uid else None,
                }
            )
            if is_course:
                from projectionist.library.member_progress import watch_state_for

                progress = progress_by_key.get(rating_key or "") if rating_key else None
                item_out["watch_state"] = watch_state_for(progress)
                offset = int((progress or {}).get("offset_ms") or 0)
                item_out["view_offset_ms"] = offset if item_out["watch_state"] == "in_progress" else 0
            visible_items.append(item_out)

        list_out = dict(raw)
        if is_course:
            states = [str(item.get("watch_state") or "") for item in visible_items]
            list_out["watched_count"] = states.count("watched")
            list_out["in_progress_count"] = states.count("in_progress")
            # Continue with the first title in progress, else the first unwatched.
            next_item = next(
                (item for item in visible_items if item.get("watch_state") == "in_progress"),
                None,
            ) or next(
                (item for item in visible_items if item.get("watch_state") != "watched"),
                None,
            )
            list_out["next_item_id"] = str(next_item["id"]) if next_item else None
            # Enough to show "Continue your course" without loading every item.
            list_out["next_item"] = (
                {
                    "id": str(next_item["id"]),
                    "title": str(next_item.get("title") or ""),
                    "year": next_item.get("year"),
                    "rating_key": next_item.get("rating_key"),
                    "in_library": bool(next_item.get("in_library")),
                    "poster_url": next_item.get("poster_url") or "",
                    "group_title": str(next_item.get("group_title") or ""),
                    "watch_state": next_item.get("watch_state"),
                    "view_offset_ms": next_item.get("view_offset_ms") or 0,
                }
                if next_item
                else None
            )
        list_out.update(
            {
                "owner": owner_info,
                "shared_with": shares_by_list.get(lid, []),
                "source": access["source"],
                "can_edit": access["can_edit"],
                "is_owner": access["is_owner"],
                "item_count": len(visible_items),
                "total_runtime_min": total_runtime_min,
                "total_runtime_ms": total_runtime_min * 60_000,
                "preview_posters": preview_posters,
            }
        )
        if include_items:
            list_out["items"] = visible_items
        else:
            list_out.pop("items", None)
        enriched_lists.append(list_out)

    return enriched_lists


def require_editable_list(
    db: Database,
    list_id: str,
    *,
    user: Any,
    settings: Settings,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    """Verify edit rights; copy-on-edit curator lists into a personal copy.

    Returns ``(target_list, access, item_id_map)``.
    """
    multi_user = bool(settings.features.multi_user_enabled)
    raw = db.get_curated_list_by_id(list_id, include_items=False)
    if raw is None:
        raise HTTPException(status_code=404, detail="List not found")
    access = resolve_list_access(db, raw, user=user, multi_user=multi_user)
    if not access["visible"]:
        raise HTTPException(status_code=404, detail="List not found")
    if not access["can_edit"]:
        raise HTTPException(
            status_code=403, detail="You have view-only access to this list"
        )
    if access["is_uncopied_curator"]:
        target_uid = str(user.id) if multi_user else None
        copied, id_map = db.copy_curated_list_for_user(list_id, target_user_id=target_uid)
        return copied, access, id_map
    return raw, access, {}


def require_owned_list(
    db: Database,
    list_id: str,
    *,
    user: Any,
    settings: Settings,
) -> Dict[str, Any]:
    """Verify the viewer is the owner of ``list_id`` (404 if hidden, 403 if shared/curator)."""
    multi_user = bool(settings.features.multi_user_enabled)
    raw = db.get_curated_list_by_id(list_id, include_items=False)
    if raw is None:
        raise HTTPException(status_code=404, detail="List not found")
    access = resolve_list_access(db, raw, user=user, multi_user=multi_user)
    if not access["visible"]:
        raise HTTPException(status_code=404, detail="List not found")
    if not access["is_owner"]:
        raise HTTPException(
            status_code=403, detail="Only the list owner can change sharing"
        )
    return raw
