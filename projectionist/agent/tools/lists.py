"""Curated-list agent tools."""

from __future__ import annotations

import asyncio
import re

from projectionist.agent.tools._helpers import (
    Any,
    Dict,
    List,
    Mapping,
    Optional,
    json,
    logger,
    uuid,
)

# A list filled from the library: how many titles it may take, and how many the model sees back.
MAX_LIBRARY_ITEMS = 5000
_SAMPLE = 20

_TITLE_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def _norm_title(value: Any) -> str:
    return _TITLE_CLEAN_RE.sub(" ", str(value or "").casefold()).strip()


def _parse_pos_int(raw: Any) -> Optional[int]:
    if raw is None or raw == "":
        return None
    try:
        n = int(raw)
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def _item_title_url(item: Mapping[str, Any]) -> str:
    media_type = "show" if str(item.get("media_type") or "").lower() == "show" else "movie"
    tmdb_id = _parse_pos_int(item.get("tmdb_id"))
    if tmdb_id is not None:
        return f"/title/{media_type}/{tmdb_id}"
    tvdb_id = _parse_pos_int(item.get("tvdb_id"))
    if media_type == "show" and tvdb_id is not None:
        return f"/title/show/{tvdb_id}?id_type=tvdb"
    return ""




def _item_extras(entry: Mapping[str, Any]) -> Dict[str, str]:
    """Optional study note and course module carried on a list item."""
    return {
        "note": str(entry.get("note") or "")[:4000],
        "group_title": str(entry.get("group_title") or "")[:200],
        "group_subtitle": str(entry.get("group_subtitle") or "")[:300],
    }


def _sample_note(added: List[Dict[str, Any]], taken: int, total: int) -> Dict[str, str]:
    if total > taken:
        return {
            "note": f"Not complete: a list takes {taken} titles at a time and {total} match. "
            "Tell the member, and suggest a narrower filter."
        }
    if len(added) <= _SAMPLE:
        return {}
    return {"note": f"All {len(added)} titles are on the list; items shows the first {_SAMPLE}."}


class ListsToolsMixin:
    def _resolve_list_item_identity(
        self,
        entry: Mapping[str, Any],
    ) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Resolve canonical ``tmdb_id``, ``tvdb_id``, and ``library_item_id`` for a list entry.

        Prevents LLM hallucinations (e.g. putting a show's TMDB id into ``tvdb_id``
        or guessing wrong TVDB ids for gaps) from saving unlinked ghost rows.
        """
        title = str(entry.get("title") or "").strip()
        media_type = str(entry.get("media_type") or "movie").strip().lower()
        if media_type in {"tv", "series"}:
            media_type = "show"
        if not title:
            return None, "title is required"
        if media_type not in {"movie", "show"}:
            return None, "media_type must be movie or show"

        raw_lib_id = _parse_pos_int(entry.get("library_item_id"))
        raw_tmdb = _parse_pos_int(entry.get("tmdb_id"))
        raw_tvdb = _parse_pos_int(entry.get("tvdb_id"))
        norm_wanted = _norm_title(title)

        lib_row = None
        with self.db.connect() as conn:
            if raw_lib_id is not None:
                cand = conn.execute(
                    "SELECT id, title, media_type, tmdb_id, tvdb_id FROM library_items WHERE id = ? LIMIT 1",
                    (raw_lib_id,),
                ).fetchone()
                if cand is not None and str(cand["media_type"] or "").lower() == media_type:
                    lib_row = cand
            if lib_row is None and raw_tmdb is not None:
                cand = conn.execute(
                    "SELECT id, title, media_type, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND tmdb_id = ? LIMIT 1",
                    (media_type, raw_tmdb),
                ).fetchone()
                if cand is not None:
                    lib_row = cand
            if lib_row is None and media_type == "show" and raw_tvdb is not None:
                cand = conn.execute(
                    "SELECT id, title, media_type, tmdb_id, tvdb_id FROM library_items WHERE media_type = 'show' AND tvdb_id = ? LIMIT 1",
                    (raw_tvdb,),
                ).fetchone()
                if cand is not None:
                    lib_row = cand
                elif raw_tmdb is None:
                    # Common LLM mistake: putting a show's TMDB id in tvdb_id.
                    swapped = conn.execute(
                        "SELECT id, title, media_type, tmdb_id, tvdb_id FROM library_items WHERE media_type = 'show' AND tmdb_id = ? LIMIT 1",
                        (raw_tvdb,),
                    ).fetchone()
                    if swapped is not None and _norm_title(swapped["title"]) == norm_wanted:
                        lib_row = swapped
            if lib_row is None:
                exact_rows = conn.execute(
                    "SELECT id, title, media_type, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND lower(trim(title)) = lower(?) LIMIT 2",
                    (media_type, title),
                ).fetchall()
                if len(exact_rows) == 1:
                    lib_row = exact_rows[0]

        if lib_row is not None:
            resolved_tmdb = _parse_pos_int(lib_row["tmdb_id"]) or raw_tmdb
            resolved_tvdb = _parse_pos_int(lib_row["tvdb_id"])
            if resolved_tvdb is None and raw_tvdb is not None and raw_tvdb != resolved_tmdb:
                resolved_tvdb = raw_tvdb
            if resolved_tmdb is None and resolved_tvdb is None:
                return None, f"Library title '{title}' has no tmdb_id or tvdb_id"
            return (
                {
                    "title": str(lib_row["title"] or title).strip() or title,
                    "media_type": media_type,
                    "tmdb_id": resolved_tmdb,
                    "tvdb_id": resolved_tvdb,
                    "library_item_id": int(lib_row["id"]),
                    "in_library": True,
                },
                None,
            )

        # Not in library (gap item): resolve canonical tmdb_id via TMDB when configured.
        tmdb_key = str(getattr(self.settings, "tmdb_api_key", "") or "").strip()
        resolved_tmdb = raw_tmdb
        resolved_tvdb = raw_tvdb
        if tmdb_key and resolved_tmdb is None:
            try:
                from projectionist.connectors.tmdb import TMDBClient

                client = TMDBClient(tmdb_key, timeout=8)
                results = (
                    client.search_tv(title)
                    if media_type == "show"
                    else client.search_movie(title)
                )
                best = None
                for cand in results or []:
                    cand_title = str(cand.get("name" if media_type == "show" else "title") or "").strip()
                    if _norm_title(cand_title) == norm_wanted:
                        best = cand
                        break
                if best is None and results:
                    best = results[0]
                if best and _parse_pos_int(best.get("id")) is not None:
                    resolved_tmdb = _parse_pos_int(best.get("id"))
                    # Discard unverified LLM tvdb_id guess when TMDB resolved the gap cleanly;
                    # pull real tvdb_id from external_ids when available.
                    resolved_tvdb = None
                    if media_type == "show" and resolved_tmdb is not None:
                        try:
                            details = client.tv_details(resolved_tmdb)
                            ext = details.get("external_ids") if isinstance(details, Mapping) else None
                            if isinstance(ext, Mapping):
                                resolved_tvdb = _parse_pos_int(ext.get("tvdb_id"))
                        except Exception:  # noqa: BLE001
                            pass
            except Exception:  # noqa: BLE001
                logger.debug("TMDB resolution for list item '%s' failed", title, exc_info=True)

        if resolved_tmdb is None and resolved_tvdb is None:
            return None, "title and verified tmdb_id or tvdb_id are required"

        return (
            {
                "title": title,
                "media_type": media_type,
                "tmdb_id": resolved_tmdb,
                "tvdb_id": resolved_tvdb,
                "library_item_id": None,
                "in_library": False,
            },
            None,
        )

    def _viewer(self) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(id=self.user_id or "", role=self.user_role or "member")

    def _visible_lists(self, *, include_items: bool = False) -> List[Dict[str, Any]]:
        """Every list this member can see: their own, shared with them, curator
        lists and household-published collections/courses (same rules as /lists)."""
        from projectionist.web.lists_helpers import enrich_curated_lists

        user_id = self.user_id if self.settings.features.multi_user_enabled else None
        raw: List[Dict[str, Any]] = list(self.db.list_visible_curated_lists(user_id=user_id))
        seen = {str(row["id"]) for row in raw}
        for row in self.db.list_published_lists():
            if str(row["id"]) not in seen:
                raw.append(row)
                seen.add(str(row["id"]))
        if include_items:
            raw = [
                self.db.get_curated_list_by_id(str(row["id"]), include_items=True) or row
                for row in raw
            ]
        enriched = enrich_curated_lists(
            self.db, raw, user=self._viewer(), settings=self.settings, include_items=include_items
        )
        return list(enriched)

    def _resolve_curated_list_id(self, args: Mapping[str, Any]) -> tuple[Optional[str], Optional[str]]:
        """Find a visible list by id, exact name, or a unique partial name."""
        list_id = str(args.get("list_id") or "").strip() or None
        list_name = str(args.get("list_name") or "").strip() or None
        if not list_id and not list_name:
            return None, "list_id or list_name is required"
        visible = self._visible_lists()
        if list_id:
            for row in visible:
                if str(row["id"]) == list_id:
                    return list_id, None
            return None, "List not found (call list_lists to see the lists this member can open)"
        wanted = (list_name or "").lower()
        exact = [row for row in visible if str(row.get("name") or "").strip().lower() == wanted]
        if exact:
            mine = [row for row in exact if row.get("source") == "mine"]
            return str((mine or exact)[0]["id"]), None
        partial = [row for row in visible if wanted in str(row.get("name") or "").lower()]
        if len(partial) == 1:
            return str(partial[0]["id"]), None
        if partial:
            names = ", ".join(str(row.get("name")) for row in partial[:6])
            return None, f"Several lists match '{list_name}': {names}. Use list_id."
        return None, "List not found (call list_lists to see the lists this member can open)"

    def _editable_list(self, list_id: str) -> tuple[Optional[str], Dict[str, str], Optional[str]]:
        """Edit target for ``list_id``: copy-on-edit for curator lists, editor shares
        allowed, view-only refused. Returns ``(target_id, item_id_map, error)``."""
        from fastapi import HTTPException

        from projectionist.web.lists_helpers import require_editable_list

        try:
            target, _access, id_map = require_editable_list(
                self.db, list_id, user=self._viewer(), settings=self.settings
            )
        except HTTPException as error:
            return None, {}, str(error.detail)
        return str(target["id"]), id_map, None

    def _edit_target(self, args: Mapping[str, Any]) -> tuple[Optional[str], Dict[str, str], Optional[str]]:
        """Resolve a visible list by id/name, then its edit target (copy-on-edit)."""
        list_id, error = self._resolve_curated_list_id(args)
        if error or not list_id:
            return None, {}, error or "List not found"
        return self._editable_list(list_id)

    def _match_list_item(
        self, list_id: str, args: Mapping[str, Any], id_map: Mapping[str, str]
    ) -> Optional[Dict[str, Any]]:
        """Find an item on ``list_id`` by item_id (through a copy's id map), tmdb_id or title."""
        from projectionist.library.search import _title_key

        full = self.db.get_curated_list_by_id(list_id, include_items=True) or {}
        items = list(full.get("items") or [])
        item_id = str(args.get("item_id") or "").strip()
        item_id = id_map.get(item_id, item_id)
        if item_id:
            hit = next((item for item in items if str(item["id"]) == item_id), None)
            if hit is not None:
                return hit
        tmdb_id = args.get("tmdb_id")
        if tmdb_id is not None:
            media_type = str(args.get("media_type") or "").strip()
            hit = next(
                (
                    item
                    for item in items
                    if item.get("tmdb_id") == int(tmdb_id)
                    and (not media_type or item.get("media_type") == media_type)
                ),
                None,
            )
            if hit is not None:
                return hit
        title = _title_key(str(args.get("title") or ""))
        if title:
            return next(
                (item for item in items if _title_key(str(item.get("title") or "")) == title), None
            )
        return None

    async def _tool_list_lists(self, args: Mapping[str, Any]) -> str:
        kind = str((args or {}).get("list_kind") or "").strip().lower()
        rows = self._visible_lists()
        out = []
        for row in rows:
            if kind and str(row.get("list_kind") or "list") != kind:
                continue
            entry = {
                "id": row["id"],
                "name": row.get("name"),
                "description": row.get("description") or "",
                "list_kind": row.get("list_kind") or "list",
                "source": row.get("source"),
                "visibility": row.get("visibility") or "private",
                "can_edit": bool(row.get("can_edit")),
                "item_count": row.get("item_count", 0),
                "owner": (row.get("owner") or {}).get("name"),
            }
            if row.get("watched_count") is not None:
                entry["watched_count"] = row.get("watched_count")
            out.append(entry)
        return json.dumps({"items": out, "count": len(out)})

    async def _tool_get_list(self, args: Mapping[str, Any]) -> str:
        list_id, error = self._resolve_curated_list_id(args)
        if error or not list_id:
            return json.dumps({"error": error or "List not found"})
        raw = self.db.get_curated_list_by_id(list_id, include_items=True)
        if raw is None:
            return json.dumps({"error": "List not found"})
        from projectionist.web.lists_helpers import enrich_curated_lists

        row = enrich_curated_lists(
            self.db, [raw], user=self._viewer(), settings=self.settings, include_items=True
        )[0]
        items = []
        for item in row.get("items") or []:
            entry = {
                "item_id": item["id"],
                "title": item.get("title"),
                "year": item.get("year"),
                "media_type": item.get("media_type"),
                "tmdb_id": item.get("tmdb_id"),
                "rating_key": item.get("rating_key"),
                "in_library": bool(item.get("in_library")),
                "title_url": _item_title_url(item),
            }
            for key in ("note", "group_title", "group_subtitle", "watch_state"):
                if item.get(key):
                    entry[key] = item[key]
            items.append(entry)
        payload = {
            "id": row["id"],
            "name": row.get("name"),
            "description": row.get("description") or "",
            "list_kind": row.get("list_kind") or "list",
            "source": row.get("source"),
            "visibility": row.get("visibility") or "private",
            "can_edit": bool(row.get("can_edit")),
            "item_count": len(items),
            "items": items,
        }
        for key in ("watched_count", "in_progress_count", "next_item_id"):
            if row.get(key) is not None:
                payload[key] = row[key]
        return json.dumps(payload)

    async def _tool_create_list(self, args: Mapping[str, Any]) -> str:
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        name = str(args.get("name") or "").strip()
        if not name:
            return json.dumps({"error": "name is required"})
        list_kind = str(args.get("list_kind") or "list").strip().lower() or "list"
        if list_kind not in {"list", "playlist", "course"}:
            return json.dumps({"error": "list_kind must be list, playlist, or course"})
        publish = bool(args.get("publish"))
        if (
            publish
            and self.settings.features.multi_user_enabled
            and (self.user_role or "") != "owner"
        ):
            return json.dumps(
                {"error": "Only the household owner can publish a collection or course."}
            )
        raw_items = args.get("items") or []
        if not isinstance(raw_items, list):
            return json.dumps({"error": "items must be an array"})
        matched: Optional[List[Dict[str, Any]]] = None
        if args.get("from_library") is not None:
            matched, total, problem = await asyncio.to_thread(self._library_matches, args["from_library"])
            if problem:
                return json.dumps({"error": problem})
        user_id = self.user_id if self.settings.features.multi_user_enabled else None
        try:
            created = self.db.create_curated_list(
                list_id=str(uuid.uuid4()),
                user_id=user_id,
                name=name,
                description=str(args.get("description") or ""),
                list_kind=list_kind,
            )
        except ValueError as error:
            return json.dumps({"error": str(error)})
        list_id = str(created["id"])

        # Every step reports its own outcome: a partially built list must say so
        # instead of looking like a success (or a blank failure).
        added: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []
        for raw in raw_items:
            entry = raw if isinstance(raw, Mapping) else {}
            resolved, err = self._resolve_list_item_identity(entry)
            if err or resolved is None:
                failed.append({"title": str(entry.get("title") or "").strip(), "error": err or "unresolved item"})
                continue
            try:
                saved = self.db.add_curated_list_item(
                    item_id=str(uuid.uuid4()),
                    list_id=list_id,
                    user_id=user_id,
                    tmdb_id=resolved["tmdb_id"],
                    tvdb_id=resolved["tvdb_id"],
                    media_type=resolved["media_type"],
                    title=resolved["title"],
                    library_item_id=resolved["library_item_id"],
                    **_item_extras(entry),
                )
                saved["in_library"] = bool(saved.get("library_item_id") is not None)
                saved["title_url"] = _item_title_url(saved)
                added.append(saved)
            except (ValueError, TypeError) as error:
                failed.append({"title": resolved["title"], "error": str(error)})

        if matched is not None:
            result = await asyncio.to_thread(self._add_library_rows, list_id, matched)
            added.extend(result["added"])
            failed.extend(result["failed"])

        published = False
        publish_error: Optional[str] = None
        if publish:
            try:
                updated = self.db.set_curated_list_visibility(
                    list_id, user_id=user_id, visibility="published"
                )
                published = updated is not None
                if updated is not None:
                    created = updated
                else:
                    publish_error = "List not found when publishing"
            except ValueError as error:
                publish_error = str(error)

        payload: Dict[str, Any] = {
            "list": created,
            "list_kind": list_kind,
            "scope": "projectionist",
            "published": published,
            "items_added": len(added),
            "items": added[:_SAMPLE] if matched is not None else added,
        }
        if matched is not None:
            payload.update(library_matched=total, **_sample_note(added, len(matched), total))
        if failed:
            payload["items_failed"] = failed
        if publish and not published:
            payload["error"] = (
                f"List '{name}' was created but could not be published: "
                f"{publish_error or 'unknown error'}. It is still private."
            )
        elif failed:
            payload["warning"] = (
                f"{len(failed)} of {len(raw_items) + len(matched or [])} item(s) could not be added; "
                "tell the user which ones."
            )
        self.record_action_result(
            action_type="create_list",
            status="ok",
            label=f"Created list {name}",
            target={
                "type": "list",
                "id": list_id,
                "label": "Open list",
                "url": f"/lists?list={list_id}",
            },
        )
        return json.dumps(payload)

    def _library_matches(self, raw: Any) -> tuple[List[Dict[str, Any]], int, Optional[str]]:
        """Every owned title a ``query_library`` filter matches: (rows, true total, error)."""
        from projectionist.library.query import MAX_QUERY_LIMIT, filters_from_mapping, query_library

        wanted = {
            key: value
            for key, value in (raw if isinstance(raw, Mapping) else {}).items()
            if value not in (None, "", [], False)
        }
        if wanted.pop("semantic_query", None):
            return [], 0, "from_library can't use semantic_query: it ranks titles, it doesn't choose them. Use filters."
        if not set(wanted) - {"sort", "sort_dir", "limit", "offset"}:
            return [], 0, "from_library needs at least one filter, for example genres or year_from and year_to."
        rows: List[Dict[str, Any]] = []
        total = 0
        offset = 0
        while len(rows) < MAX_LIBRARY_ITEMS:
            page = {**wanted, "limit": MAX_QUERY_LIMIT, "offset": offset}
            result = query_library(self.watch_db, self._apply_youth_filters(filters_from_mapping(page)))
            page_rows = [
                row
                for row in self._youth_discovery_items(result["items"])
                if not row.get("locked")
            ]
            total = int(result.get("total_matched") or 0)
            rows.extend(page_rows)
            offset += len(result["items"])
            if not result.get("has_more") or not result["items"]:
                break
        if not rows:
            return [], 0, "No owned titles match those filters, so nothing was changed."
        return rows[:MAX_LIBRARY_ITEMS], total, None

    def _add_library_rows(self, list_id: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        added: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []
        for row in rows:
            title = str(row.get("title") or "")
            try:
                item = self.db.add_curated_list_item(
                    item_id=str(uuid.uuid4()),
                    list_id=list_id,
                    user_id=None,
                    tmdb_id=_parse_pos_int(row.get("tmdb_id")),
                    tvdb_id=_parse_pos_int(row.get("tvdb_id")),
                    media_type=str(row.get("media_type") or ""),
                    title=title,
                    library_item_id=_parse_pos_int(row.get("id")),
                    added_by_user_id=self.user_id or None,
                    skip_owner_check=True,
                )
            except (ValueError, TypeError) as error:
                failed.append({"title": title, "error": str(error)})
                continue
            added.append(
                {
                    "title": item.get("title"),
                    "media_type": item.get("media_type"),
                    "tmdb_id": item.get("tmdb_id"),
                    "in_library": True,
                    "title_url": _item_title_url(item),
                }
            )
        return {"added": added, "failed": failed}

    async def _add_library_to_list(self, list_id: str, raw: Any) -> str:
        """Add every owned title a filter matches that isn't on the list yet."""
        rows, total, problem = await asyncio.to_thread(self._library_matches, raw)
        if problem:
            return json.dumps({"error": problem})
        full = self.db.get_curated_list_by_id(list_id, include_items=True) or {}
        here = {(i.get("media_type"), i.get("tmdb_id") or f"tvdb{i.get('tvdb_id')}") for i in full.get("items") or []}
        new = [r for r in rows if (r.get("media_type"), r.get("tmdb_id") or f"tvdb{r.get('tvdb_id')}") not in here]
        result = await asyncio.to_thread(self._add_library_rows, list_id, new)
        name = str(full.get("name") or "list")
        added = result["added"]
        payload: Dict[str, Any] = {
            "list_id": list_id,
            "library_matched": total,
            "items_added": len(added),
            "already_on_list": len(rows) - len(new),
            "items": added[:_SAMPLE],
            **_sample_note(added, len(rows), total),
        }
        if result["failed"]:
            payload["items_failed"] = result["failed"]
        if added:
            self.record_action_result(
                action_type="add_to_list",
                status="ok",
                label=f"Added {len(added)} titles to {name}",
                target={"type": "list", "id": list_id, "label": "Open list", "url": f"/lists?list={list_id}"},
            )
        return json.dumps(payload)

    async def _tool_add_to_list(self, args: Mapping[str, Any]) -> str:
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        list_id, _id_map, error = self._edit_target(args)
        if error or not list_id:
            return json.dumps({"error": error or "List not found"})
        if args.get("from_library") is not None:
            return await self._add_library_to_list(str(list_id), args["from_library"])
        resolved, err = self._resolve_list_item_identity(args)
        if err or resolved is None:
            return json.dumps({"error": err or "title and tmdb_id are required"})
        if self._match_list_item(list_id, {"tmdb_id": resolved["tmdb_id"], "media_type": resolved["media_type"]}, {}):
            return json.dumps({"error": f"{resolved['title']} is already on this list", "list_id": list_id})
        user_id = self.user_id if self.settings.features.multi_user_enabled else None
        try:
            item = self.db.add_curated_list_item(
                item_id=str(uuid.uuid4()),
                list_id=str(list_id),
                user_id=user_id,
                tmdb_id=resolved["tmdb_id"],
                tvdb_id=resolved["tvdb_id"],
                media_type=resolved["media_type"],
                title=resolved["title"],
                library_item_id=resolved["library_item_id"],
                added_by_user_id=self.user_id or None,
                skip_owner_check=True,
                **_item_extras(args),
            )
        except ValueError as add_err:
            return json.dumps({"error": str(add_err)})
        item["in_library"] = bool(item.get("library_item_id") is not None)
        item["title_url"] = _item_title_url(item)
        list_row = self.db.get_curated_list_by_id(str(list_id))
        list_name = str(list_row["name"]) if list_row and list_row.get("name") else "list"
        self.record_action_result(
            action_type="add_to_list",
            status="ok",
            label=f"Added {resolved['title']} to {list_name}",
            target={
                "type": "list",
                "id": str(list_id),
                "label": "Open list",
                "url": f"/lists?list={list_id}",
            },
        )
        return json.dumps({"item": item, "list_id": list_id})

    async def _tool_update_list_item(self, args: Mapping[str, Any]) -> str:
        """Change one item's study note and/or course module.

        Same edit rules as the list page: a curator list is copied into the
        member's own list on first edit; view-only lists are refused.
        """
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        note = args.get("note")
        group_title = args.get("group_title")
        group_subtitle = args.get("group_subtitle")
        if note is None and group_title is None and group_subtitle is None:
            return json.dumps({"error": "note, group_title or group_subtitle is required"})
        original_id, _ = self._resolve_curated_list_id(args)
        target_id, id_map, error = self._edit_target(args)
        if error or not target_id:
            return json.dumps({"error": error or "List not found"})
        full = self.db.get_curated_list_by_id(target_id) or {}
        match = self._match_list_item(target_id, args, id_map)
        if match is None:
            return json.dumps({"error": "That title is not on this list"})
        try:
            updated = self.db.update_curated_list_item(
                target_id,
                str(match["id"]),
                note=str(note)[:4000] if note is not None else None,
                group_title=str(group_title)[:200] if group_title is not None else None,
                group_subtitle=str(group_subtitle)[:300] if group_subtitle is not None else None,
                skip_owner_check=True,
            )
        except ValueError as error:
            return json.dumps({"error": str(error)})
        if updated is None:
            return json.dumps({"error": "List item not found"})
        self.record_action_result(
            action_type="update_list_item",
            status="ok",
            label=f"Updated {updated['title']} in {full.get('name') or 'your list'}",
            target={
                "type": "list",
                "id": target_id,
                "label": "Open list",
                "url": f"/lists?list={target_id}",
            },
        )
        return json.dumps(
            {"item": updated, "list_id": target_id, "copied": target_id != original_id}
        )

    async def _tool_remove_from_list(self, args: Mapping[str, Any]) -> str:
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        list_id, id_map, error = self._edit_target(args)
        if error or not list_id:
            return json.dumps({"error": error or "List not found"})
        item = self._match_list_item(list_id, args, id_map)
        if item is None:
            return json.dumps({"error": "That title is not on this list"})
        removed = self.db.delete_curated_list_item(
            str(list_id), str(item["id"]), user_id=self.user_id or None, skip_owner_check=True
        )
        if removed:
            self.record_action_result(
                action_type="remove_from_list",
                status="ok",
                label=f"Removed {item.get('title') or 'title'} from list",
                target={
                    "type": "list",
                    "id": str(list_id),
                    "label": "Open list",
                    "url": f"/lists?list={list_id}",
                },
            )
        return json.dumps({"removed": removed, "item": item, "list_id": list_id})

