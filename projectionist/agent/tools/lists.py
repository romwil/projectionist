"""Curated-list agent tools."""

from __future__ import annotations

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

    def _resolve_curated_list_id(self, args: Mapping[str, Any]) -> tuple[Optional[str], Optional[str]]:
        user_id = self.user_id if self.settings.features.multi_user_enabled else None
        list_id = str(args.get("list_id") or "").strip() or None
        list_name = str(args.get("list_name") or "").strip() or None
        if list_id:
            found = self.db.get_curated_list(list_id, user_id=user_id)
            if found is None:
                return None, "List not found"
            return str(found["id"]), None
        if list_name:
            for candidate in self.db.list_curated_lists(user_id=user_id):
                if str(candidate["name"]).strip().lower() == list_name.lower():
                    return str(candidate["id"]), None
            return None, "List not found"
        return None, "list_id or list_name is required"

    async def _tool_list_lists(self, args: Mapping[str, Any]) -> str:
        del args
        user_id = self.user_id if self.settings.features.multi_user_enabled else None
        items = self.db.list_curated_lists(user_id=user_id)
        return json.dumps({"items": items, "count": len(items)})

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
            "items": added,
        }
        if failed:
            payload["items_failed"] = failed
        if publish and not published:
            payload["error"] = (
                f"List '{name}' was created but could not be published: "
                f"{publish_error or 'unknown error'}. It is still private."
            )
        elif failed:
            payload["warning"] = (
                f"{len(failed)} of {len(raw_items)} item(s) could not be added; "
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

    async def _tool_add_to_list(self, args: Mapping[str, Any]) -> str:
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        list_id, error = self._resolve_curated_list_id(args)
        if error:
            return json.dumps({"error": error})
        resolved, err = self._resolve_list_item_identity(args)
        if err or resolved is None:
            return json.dumps({"error": err or "title and tmdb_id are required"})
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
                **_item_extras(args),
            )
        except ValueError as add_err:
            return json.dumps({"error": str(add_err)})
        item["in_library"] = bool(item.get("library_item_id") is not None)
        item["title_url"] = _item_title_url(item)
        list_row = self.db.get_curated_list(str(list_id), user_id=user_id)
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
        return json.dumps({"item": item})

    async def _tool_update_list_item(self, args: Mapping[str, Any]) -> str:
        """Change one item's study note and/or course module.

        Same edit rules as the list page: a curator list is copied into the
        member's own list on first edit; view-only lists are refused.
        """
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        from types import SimpleNamespace

        from fastapi import HTTPException

        from projectionist.web.lists_helpers import require_editable_list

        note = args.get("note")
        group_title = args.get("group_title")
        group_subtitle = args.get("group_subtitle")
        if note is None and group_title is None and group_subtitle is None:
            return json.dumps({"error": "note, group_title or group_subtitle is required"})
        list_id = str(args.get("list_id") or "").strip()
        if not list_id:
            found_id, error = self._resolve_curated_list_id(args)
            if error or not found_id:
                return json.dumps({"error": error or "List not found"})
            list_id = found_id
        viewer = SimpleNamespace(id=self.user_id, role=self.user_role)
        try:
            target, _access, id_map = require_editable_list(
                self.db, list_id, user=viewer, settings=self.settings
            )
        except HTTPException as error:
            return json.dumps({"error": str(error.detail)})
        target_id = str(target["id"])
        full = self.db.get_curated_list_by_id(target_id, include_items=True) or {}
        items = list(full.get("items") or [])
        item_id = str(args.get("item_id") or "").strip()
        item_id = id_map.get(item_id, item_id)
        match = None
        if item_id:
            match = next((item for item in items if str(item["id"]) == item_id), None)
        if match is None:
            title = str(args.get("title") or "").strip().lower()
            tmdb_id = args.get("tmdb_id")
            match = next(
                (
                    item
                    for item in items
                    if (tmdb_id is not None and item.get("tmdb_id") == int(tmdb_id))
                    or (title and str(item.get("title") or "").strip().lower() == title)
                ),
                None,
            )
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
        return json.dumps({"item": updated, "list_id": target_id, "copied": target_id != list_id})

    async def _tool_remove_from_list(self, args: Mapping[str, Any]) -> str:
        denied = self._deny_personal_mutation_if_gated()
        if denied:
            return denied
        list_id, error = self._resolve_curated_list_id(args)
        if error:
            return json.dumps({"error": error})
        user_id = self.user_id if self.settings.features.multi_user_enabled else None
        item_id = str(args.get("item_id") or "").strip() or None
        item = self.db.find_curated_list_item(
            str(list_id),
            user_id=user_id,
            item_id=item_id,
            tmdb_id=int(args["tmdb_id"]) if args.get("tmdb_id") is not None else None,
            tvdb_id=int(args["tvdb_id"]) if args.get("tvdb_id") is not None else None,
            media_type=str(args.get("media_type") or "") or None,
            title=str(args.get("title") or "").strip() or None,
        )
        if item is None:
            return json.dumps({"error": "List item not found"})
        removed = self.db.delete_curated_list_item(str(list_id), str(item["id"]), user_id=user_id)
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
        return json.dumps({"removed": removed, "item": item})

