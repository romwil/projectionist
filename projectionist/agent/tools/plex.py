"""Plex collection agent tools."""

from __future__ import annotations

from typing import Dict, List, Tuple

from projectionist.agent.tools._helpers import (
    Any,
    Mapping,
    Optional,
    _PENDING_CONFIRM_HINT,
    json,
    plex_collections_configuration_error,
    uuid,
)

class PlexToolsMixin:
    def _plex_section_for_media_type(self, media_type: str) -> Optional[str]:
        normalized = str(media_type or "").strip().lower()
        if normalized == "movie":
            section = str(self.settings.plex_movie_section or "").strip()
        elif normalized == "show":
            section = str(self.settings.plex_tv_section or "").strip()
        else:
            return None
        return section or None

    def _plex_configuration_error(self) -> Optional[str]:
        if not self.settings.plex_url or not self.settings.plex_token:
            return "Plex is not configured. Add Plex URL and token in Configuration."
        return None

    def _plex_collection_sections(self, media_type: str) -> List[Tuple[str, str]]:
        """(media_type, section_id) pairs to read: one type, or both when unset."""
        wanted = str(media_type or "").strip().lower()
        kinds = [wanted] if wanted in {"movie", "show"} else ["movie", "show"]
        out = []
        for kind in kinds:
            section = self._plex_section_for_media_type(kind)
            if section:
                out.append((kind, section))
        return out

    async def _tool_list_plex_collections(self, args: Mapping[str, Any]) -> str:
        from projectionist.connectors.plex import PlexClient
        from projectionist.connectors.plex_collections import list_collections

        config_error = plex_collections_configuration_error(self.settings)
        if config_error:
            return json.dumps({"error": config_error})
        sections = self._plex_collection_sections(str(args.get("media_type") or ""))
        if not sections:
            return json.dumps(
                {
                    "error": (
                        "No Plex library section is configured. "
                        "Open Configuration → Plex library mapping."
                    )
                }
            )
        client = PlexClient(self.settings.plex_url, self.settings.plex_token)
        rows: List[Dict[str, Any]] = []
        for _kind, section_id in sections:
            for item in list_collections(client, section_id):
                rows.append(
                    {
                        "rating_key": item.rating_key,
                        "title": item.title,
                        "section_id": item.section_id,
                        "media_type": item.media_type,
                    }
                )
        return json.dumps({"items": rows, "count": len(rows)})

    async def _tool_get_plex_collection_items(self, args: Mapping[str, Any]) -> str:
        """The titles inside one Plex collection, matched to the library."""
        from projectionist.connectors.plex import PlexClient
        from projectionist.connectors.plex_collections import (
            list_collection_items,
            list_collections,
        )
        from projectionist.library.search import _title_key

        config_error = plex_collections_configuration_error(self.settings)
        if config_error:
            return json.dumps({"error": config_error})
        client = PlexClient(self.settings.plex_url, self.settings.plex_token)
        key = str(args.get("collection_rating_key") or "").strip()
        name = str(args.get("collection") or args.get("title") or "").strip()
        found_title = name
        if not key:
            if not name:
                return json.dumps(
                    {"error": "collection (name) or collection_rating_key is required"}
                )
            wanted = _title_key(name)
            matches: List[Any] = []
            sections = self._plex_collection_sections(str(args.get("media_type") or ""))
            for _kind, section_id in sections:
                for collection in list_collections(client, section_id):
                    title_key = _title_key(collection.title)
                    if title_key == wanted:
                        matches.insert(0, collection)
                    elif wanted and wanted in title_key:
                        matches.append(collection)
            if not matches:
                return json.dumps(
                    {"error": f"No Plex collection named '{name}'. Call list_plex_collections."}
                )
            key, found_title = matches[0].rating_key, matches[0].title
        limit = max(1, min(int(args.get("limit") or 100), 200))
        items = []
        for entry in list_collection_items(client, key, limit=limit):
            row = self.db.library_item_by_rating_key(entry.rating_key) if entry.rating_key else None
            data: Dict[str, Any] = {
                "rating_key": entry.rating_key,
                "title": entry.title,
                "media_type": entry.media_type,
                "in_library": row is not None,
            }
            if row is not None:
                record = dict(row)
                data.update(
                    {
                        "year": record.get("year"),
                        "tmdb_id": record.get("tmdb_id"),
                        "content_rating": record.get("content_rating"),
                        "media_type": record.get("media_type") or entry.media_type,
                    }
                )
            items.append(data)
        items = self._youth_filter_tool_items(items)
        return json.dumps(
            {"collection": found_title, "rating_key": key, "items": items, "count": len(items)}
        )

    async def _tool_create_plex_collection(self, args: Mapping[str, Any]) -> str:
        config_error = plex_collections_configuration_error(self.settings)
        if config_error:
            return json.dumps({"error": config_error})
        media_type = str(args.get("media_type") or "movie")
        section_id = self._plex_section_for_media_type(media_type)
        if not section_id:
            return json.dumps(
                {
                    "error": (
                        f"Plex {media_type} library section is not configured. "
                        "Open Configuration → Plex library mapping."
                    )
                }
            )
        title = str(args.get("title") or "").strip()
        if not title:
            return json.dumps({"error": "title is required"})
        rating_keys = [str(key).strip() for key in (args.get("rating_keys") or []) if str(key).strip()]
        token = uuid.uuid4().hex
        payload = {
            "action": "create_plex_collection",
            "title": title,
            "media_type": media_type,
            "section_id": section_id,
            "rating_keys": rating_keys,
        }
        self.db.save_pending_action(token, "create_plex_collection", payload, user_id=self.user_id)
        self._register_pending_token(token, "create_plex_collection")
        return json.dumps(
            {
                "confirmation_token": token,
                "scope": "plex_only",
                "message": (
                    f"Awaiting user confirmation to create Plex collection '{title}' "
                    "(Plex only — this will NOT create a Projectionist collection or course; "
                    "use create_list for that). "
                    f"{_PENDING_CONFIRM_HINT}"
                ),
            }
        )

    async def _tool_add_to_plex_collection(self, args: Mapping[str, Any]) -> str:
        config_error = plex_collections_configuration_error(self.settings)
        if config_error:
            return json.dumps({"error": config_error})
        media_type = str(args.get("media_type") or "movie")
        section_id = self._plex_section_for_media_type(media_type)
        if not section_id:
            return json.dumps(
                {
                    "error": (
                        f"Plex {media_type} library section is not configured. "
                        "Open Configuration → Plex library mapping."
                    )
                }
            )
        rating_keys = [str(key).strip() for key in (args.get("rating_keys") or []) if str(key).strip()]
        if not rating_keys:
            return json.dumps({"error": "rating_keys is required"})
        collection_rating_key = str(args.get("collection_rating_key") or "").strip()
        collection_title = str(args.get("collection_title") or "").strip()
        if not collection_rating_key and not collection_title:
            return json.dumps({"error": "collection_rating_key or collection_title is required"})
        token = uuid.uuid4().hex
        payload = {
            "action": "add_to_plex_collection",
            "media_type": media_type,
            "section_id": section_id,
            "rating_keys": rating_keys,
            "collection_rating_key": collection_rating_key,
            "collection_title": collection_title,
        }
        self.db.save_pending_action(token, "add_to_plex_collection", payload, user_id=self.user_id)
        self._register_pending_token(token, "add_to_plex_collection")
        label = collection_title or collection_rating_key
        return json.dumps(
            {
                "confirmation_token": token,
                "message": (
                    f"Awaiting user confirmation to add items to Plex collection '{label}'. "
                    f"{_PENDING_CONFIRM_HINT}"
                ),
            }
        )

