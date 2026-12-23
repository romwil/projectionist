"""Curated lists, list items, collections, courses, and household sharing.

Behavior-preserving split of the original ``projectionist.library.db`` module: this
mixin carries a verbatim cluster of ``Database`` methods. Composed back into the
single ``Database`` class in ``projectionist/library/db/__init__.py``.
"""

from __future__ import annotations

import time
import uuid
from typing import (
    Any,
    Dict,
    List,
    Optional,
    Tuple,
)


class CuratedListsMixin:
    def list_curated_lists(self, *, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    """
                    SELECT l.*, (
                        SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                    ) AS item_count
                    FROM curated_lists l
                    WHERE l.user_id IS NULL
                    ORDER BY l.updated_at DESC, l.created_at DESC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT l.*, (
                        SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                    ) AS item_count
                    FROM curated_lists l
                    WHERE l.user_id = ?
                    ORDER BY l.updated_at DESC, l.created_at DESC
                    """,
                    (user_id,),
                ).fetchall()
        return [self._row_to_curated_list(row) for row in rows]

    def list_visible_curated_lists(self, *, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return lists owned by, shared with, or curator-published for the viewer."""
        with self.connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    """
                    SELECT l.*, (
                        SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                    ) AS item_count
                    FROM curated_lists l
                    WHERE l.user_id IS NULL
                       OR (l.visibility = 'published' AND l.curator_name != '')
                    ORDER BY l.updated_at DESC, l.created_at DESC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT DISTINCT l.*, (
                        SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                    ) AS item_count
                    FROM curated_lists l
                    LEFT JOIN curated_list_shares s
                      ON s.list_id = l.id AND s.member_id = ?
                    WHERE l.user_id = ?
                       OR s.member_id IS NOT NULL
                       OR (l.visibility = 'published' AND COALESCE(l.curator_name, '') != '')
                       OR (l.user_id IS NULL AND COALESCE(l.curator_name, '') != '')
                    ORDER BY l.updated_at DESC, l.created_at DESC
                    """,
                    (user_id, user_id),
                ).fetchall()
        return [self._row_to_curated_list(row) for row in rows]

    def get_curated_list(
        self,
        list_id: str,
        *,
        user_id: Optional[str] = None,
        include_items: bool = False,
    ) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            if user_id is None:
                row = conn.execute(
                    """
                    SELECT l.*, (
                        SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                    ) AS item_count
                    FROM curated_lists l
                    WHERE l.id = ? AND l.user_id IS NULL
                    """,
                    (list_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT l.*, (
                        SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                    ) AS item_count
                    FROM curated_lists l
                    WHERE l.id = ? AND l.user_id = ?
                    """,
                    (list_id, user_id),
                ).fetchone()
            if row is None:
                return None
            payload = self._row_to_curated_list(row)
            if include_items:
                items = conn.execute(
                    """
                    SELECT * FROM curated_list_items
                    WHERE list_id = ?
                    ORDER BY position ASC, created_at ASC
                    """,
                    (list_id,),
                ).fetchall()
                payload["items"] = [self._row_to_curated_list_item(item) for item in items]
            return payload

    def get_curated_list_by_id(
        self,
        list_id: str,
        *,
        include_items: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Fetch a curated list by id regardless of owner (caller enforces access)."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT l.*, (
                    SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                ) AS item_count
                FROM curated_lists l
                WHERE l.id = ?
                """,
                (list_id,),
            ).fetchone()
            if row is None:
                return None
            payload = self._row_to_curated_list(row)
            if include_items:
                items = conn.execute(
                    """
                    SELECT * FROM curated_list_items
                    WHERE list_id = ?
                    ORDER BY position ASC, created_at ASC
                    """,
                    (list_id,),
                ).fetchall()
                payload["items"] = [self._row_to_curated_list_item(item) for item in items]
            return payload

    def list_curated_list_items_bulk(
        self, list_ids: List[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not list_ids:
            return {}
        placeholders = ",".join("?" * len(list_ids))
        out: Dict[str, List[Dict[str, Any]]] = {lid: [] for lid in list_ids}
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM curated_list_items
                WHERE list_id IN ({placeholders})
                ORDER BY position ASC, created_at ASC
                """,
                list_ids,
            ).fetchall()
        for row in rows:
            item = self._row_to_curated_list_item(row)
            out.setdefault(item["list_id"], []).append(item)
        return out

    def create_curated_list(
        self,
        *,
        list_id: str,
        user_id: Optional[str],
        name: str,
        description: str = "",
        list_kind: str = "list",
        curator_name: str = "",
        copied_from_list_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cleaned = (name or "").strip()
        if not cleaned:
            raise ValueError("name is required")
        if list_kind not in {"list", "playlist", "course"}:
            raise ValueError("list_kind must be list, playlist, or course")
        cleaned_curator = (curator_name or "").strip()
        now = time.time()
        with self.connect() as conn:
            existing = conn.execute(
                """
                SELECT id FROM curated_lists
                WHERE name = ?
                  AND (
                    (user_id IS NULL AND ? IS NULL) OR user_id = ?
                  )
                """,
                (cleaned, user_id, user_id),
            ).fetchone()
            if existing is not None:
                raise ValueError("A list with that name already exists")
            conn.execute(
                """
                INSERT INTO curated_lists (
                    id, user_id, name, description, list_kind,
                    curator_name, copied_from_list_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    list_id,
                    user_id,
                    cleaned,
                    (description or "").strip(),
                    list_kind,
                    cleaned_curator,
                    copied_from_list_id,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT l.*, 0 AS item_count
                FROM curated_lists l
                WHERE l.id = ?
                """,
                (list_id,),
            ).fetchone()
        assert row is not None
        return self._row_to_curated_list(row)

    def update_curated_list(
        self,
        list_id: str,
        *,
        user_id: Optional[str] = None,
        name: Optional[str] = None,
        description: Optional[str] = None,
        list_kind: Optional[str] = None,
        skip_owner_check: bool = False,
    ) -> Optional[Dict[str, Any]]:
        if name is None and description is None and list_kind is None:
            raise ValueError("No list fields to update")
        cleaned_name = name.strip() if name is not None else None
        if cleaned_name is not None and not cleaned_name:
            raise ValueError("name cannot be empty")
        if list_kind is not None and list_kind not in {"list", "playlist", "course"}:
            raise ValueError("list_kind must be list, playlist, or course")
        now = time.time()
        with self.connect() as conn:
            if skip_owner_check:
                existing = conn.execute(
                    "SELECT * FROM curated_lists WHERE id = ?",
                    (list_id,),
                ).fetchone()
            elif user_id is None:
                existing = conn.execute(
                    "SELECT * FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                existing = conn.execute(
                    "SELECT * FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if existing is None:
                return None
            owner_id = str(existing["user_id"]) if existing["user_id"] is not None else None
            next_name = cleaned_name if cleaned_name is not None else str(existing["name"])
            next_description = (
                description.strip() if description is not None else str(existing["description"] or "")
            )
            next_kind = list_kind if list_kind is not None else str(existing["list_kind"] or "list")
            if cleaned_name is not None and cleaned_name != str(existing["name"]):
                conflict = conn.execute(
                    """
                    SELECT id FROM curated_lists
                    WHERE name = ?
                      AND id != ?
                      AND (
                        (user_id IS NULL AND ? IS NULL) OR user_id = ?
                      )
                    """,
                    (cleaned_name, list_id, owner_id, owner_id),
                ).fetchone()
                if conflict is not None:
                    raise ValueError("A list with that name already exists")
            conn.execute(
                """
                UPDATE curated_lists
                SET name = ?, description = ?, list_kind = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_name, next_description, next_kind, now, list_id),
            )
        return self.get_curated_list_by_id(list_id, include_items=False)

    def delete_curated_list(self, list_id: str, *, user_id: Optional[str] = None) -> bool:
        with self.connect() as conn:
            if user_id is None:
                row = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if row is None:
                return False
            conn.execute("DELETE FROM curated_list_shares WHERE list_id = ?", (list_id,))
            conn.execute("DELETE FROM curated_list_items WHERE list_id = ?", (list_id,))
            conn.execute("DELETE FROM curated_lists WHERE id = ?", (list_id,))
            return True

    def add_curated_list_item(
        self,
        *,
        item_id: str,
        list_id: str,
        user_id: Optional[str],
        tmdb_id: Optional[int],
        tvdb_id: Optional[int],
        media_type: str,
        title: str,
        library_item_id: Optional[int] = None,
        note: str = "",
        added_by_user_id: Optional[str] = None,
        skip_owner_check: bool = False,
        group_title: str = "",
        group_subtitle: str = "",
    ) -> Dict[str, Any]:
        cleaned_title = (title or "").strip()
        if not cleaned_title:
            raise ValueError("title is required")
        if media_type not in {"movie", "show"}:
            raise ValueError("media_type must be movie or show")
        if tmdb_id is None and tvdb_id is None:
            raise ValueError("tmdb_id or tvdb_id is required")
        cleaned_note = (note or "").strip()
        now = time.time()
        with self.connect() as conn:
            if skip_owner_check:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ?",
                    (list_id,),
                ).fetchone()
            elif user_id is None:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if owned is None:
                raise ValueError("List not found")
            resolved_library_id = library_item_id
            resolved_tmdb_id = int(tmdb_id) if tmdb_id is not None else None
            resolved_tvdb_id = int(tvdb_id) if tvdb_id is not None else None
            lib = None
            if resolved_library_id is not None:
                lib = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE id = ? LIMIT 1",
                    (int(resolved_library_id),),
                ).fetchone()
            if lib is None and resolved_tmdb_id is not None:
                lib = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND tmdb_id = ? LIMIT 1",
                    (media_type, resolved_tmdb_id),
                ).fetchone()
            if lib is None and media_type == "show" and resolved_tvdb_id is not None:
                lib = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = 'show' AND tvdb_id = ? LIMIT 1",
                    (resolved_tvdb_id,),
                ).fetchone()
                # Guard against LLM passing a show's TMDB id in the tvdb_id field.
                if lib is None and resolved_tmdb_id is None:
                    swapped = conn.execute(
                        "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = 'show' AND tmdb_id = ? LIMIT 1",
                        (resolved_tvdb_id,),
                    ).fetchone()
                    if swapped is not None and str(swapped["title"] or "").strip().casefold() == cleaned_title.casefold():
                        lib = swapped
                        resolved_tmdb_id = int(swapped["tmdb_id"]) if swapped["tmdb_id"] is not None else resolved_tvdb_id
                        resolved_tvdb_id = int(swapped["tvdb_id"]) if swapped["tvdb_id"] is not None else None
            if lib is None and resolved_tmdb_id is None:
                by_title = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND lower(trim(title)) = lower(?) LIMIT 2",
                    (media_type, cleaned_title),
                ).fetchall()
                if len(by_title) == 1:
                    lib = by_title[0]
            if lib is not None:
                resolved_library_id = int(lib["id"])
                if resolved_tmdb_id is None and lib["tmdb_id"] is not None:
                    resolved_tmdb_id = int(lib["tmdb_id"])
                if resolved_tvdb_id is None and lib["tvdb_id"] is not None:
                    resolved_tvdb_id = int(lib["tvdb_id"])
                elif (
                    media_type == "show"
                    and lib["tvdb_id"] is not None
                    and resolved_tvdb_id != int(lib["tvdb_id"])
                    and resolved_tmdb_id == (int(lib["tmdb_id"]) if lib["tmdb_id"] is not None else None)
                ):
                    resolved_tvdb_id = int(lib["tvdb_id"])
            position_row = conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM curated_list_items WHERE list_id = ?",
                (list_id,),
            ).fetchone()
            position = int(position_row["next_pos"] or 0) if position_row else 0
            conn.execute(
                """
                INSERT INTO curated_list_items (
                    id, list_id, tmdb_id, tvdb_id, media_type, title,
                    library_item_id, position, note, added_by_user_id, created_at,
                    group_title, group_subtitle
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT DO NOTHING
                """,
                (
                    item_id,
                    list_id,
                    resolved_tmdb_id,
                    resolved_tvdb_id,
                    media_type,
                    cleaned_title,
                    resolved_library_id,
                    position,
                    cleaned_note,
                    added_by_user_id,
                    now,
                    (group_title or "").strip(),
                    (group_subtitle or "").strip(),
                ),
            )
            conn.execute(
                "UPDATE curated_lists SET updated_at = ? WHERE id = ?",
                (now, list_id),
            )
            row = conn.execute(
                """
                SELECT * FROM curated_list_items
                WHERE list_id = ?
                  AND media_type = ?
                  AND COALESCE(tmdb_id, -1) = COALESCE(?, -1)
                  AND COALESCE(tvdb_id, -1) = COALESCE(?, -1)
                """,
                (list_id, media_type, resolved_tmdb_id, resolved_tvdb_id),
            ).fetchone()
        if row is None:
            raise ValueError("Could not save list item")
        return self._row_to_curated_list_item(row)

    def delete_curated_list_item(
        self,
        list_id: str,
        item_id: str,
        *,
        user_id: Optional[str] = None,
        skip_owner_check: bool = False,
    ) -> bool:
        with self.connect() as conn:
            if skip_owner_check:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ?",
                    (list_id,),
                ).fetchone()
            elif user_id is None:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if owned is None:
                return False
            row = conn.execute(
                "SELECT id FROM curated_list_items WHERE id = ? AND list_id = ?",
                (item_id, list_id),
            ).fetchone()
            if row is None:
                return False
            conn.execute(
                "DELETE FROM curated_list_items WHERE id = ? AND list_id = ?",
                (item_id, list_id),
            )
            conn.execute(
                "UPDATE curated_lists SET updated_at = ? WHERE id = ?",
                (time.time(), list_id),
            )
            return True

    def find_curated_list_item(
        self,
        list_id: str,
        *,
        user_id: Optional[str] = None,
        item_id: Optional[str] = None,
        tmdb_id: Optional[int] = None,
        tvdb_id: Optional[int] = None,
        media_type: Optional[str] = None,
        title: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            if user_id is None:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if owned is None:
                return None
            if item_id:
                row = conn.execute(
                    "SELECT * FROM curated_list_items WHERE id = ? AND list_id = ?",
                    (item_id, list_id),
                ).fetchone()
                return self._row_to_curated_list_item(row) if row else None
            rows = conn.execute(
                "SELECT * FROM curated_list_items WHERE list_id = ? ORDER BY position ASC, created_at ASC",
                (list_id,),
            ).fetchall()
        for row in rows:
            item = self._row_to_curated_list_item(row)
            if media_type and item["media_type"] != media_type:
                continue
            if tmdb_id is not None and item.get("tmdb_id") == int(tmdb_id):
                return item
            if tvdb_id is not None and item.get("tvdb_id") == int(tvdb_id):
                return item
            if title and item["title"].strip().lower() == title.strip().lower():
                return item
        return None

    def set_curated_list_visibility(
        self,
        list_id: str,
        *,
        user_id: Optional[str] = None,
        visibility: str,
    ) -> Optional[Dict[str, Any]]:
        """Publish a list to household members (``published``) or make it private again."""
        if visibility not in {"private", "published"}:
            raise ValueError("visibility must be private or published")
        now = time.time()
        with self.connect() as conn:
            if user_id is None:
                existing = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                existing = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if existing is None:
                return None
            published_at = now if visibility == "published" else None
            conn.execute(
                "UPDATE curated_lists SET visibility = ?, published_at = ?, updated_at = ? WHERE id = ?",
                (visibility, published_at, now, list_id),
            )
        return self.get_curated_list(list_id, user_id=user_id, include_items=False)

    def curated_list_media_type_counts(self, list_ids: List[str]) -> Dict[str, Dict[str, int]]:
        """``{list_id: {"movie": n, "show": n}}`` for the given lists."""
        ids = [str(i) for i in list_ids if str(i or "").strip()]
        if not ids:
            return {}
        out: Dict[str, Dict[str, int]] = {}
        with self.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start : start + 500]
                marks = ",".join("?" for _ in chunk)
                for row in conn.execute(
                    f"SELECT list_id, media_type, COUNT(*) AS n FROM curated_list_items "
                    f"WHERE list_id IN ({marks}) GROUP BY list_id, media_type",
                    chunk,
                ).fetchall():
                    mtype = "show" if str(row["media_type"] or "") in {"show", "tv"} else "movie"
                    bucket = out.setdefault(str(row["list_id"]), {})
                    bucket[mtype] = bucket.get(mtype, 0) + int(row["n"] or 0)
        return out

    def list_published_lists(self) -> List[Dict[str, Any]]:
        """Return every list published to household members, newest first."""
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT l.*, (
                    SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                ) AS item_count
                FROM curated_lists l
                WHERE l.visibility = 'published'
                ORDER BY l.published_at DESC, l.updated_at DESC
                """
            ).fetchall()
        return [self._row_to_curated_list(row) for row in rows]

    def get_published_list(
        self, list_id: str, *, include_items: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Return a published list by id regardless of owner (members read path)."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT l.*, (
                    SELECT COUNT(*) FROM curated_list_items i WHERE i.list_id = l.id
                ) AS item_count
                FROM curated_lists l
                WHERE l.id = ? AND l.visibility = 'published'
                """,
                (list_id,),
            ).fetchone()
            if row is None:
                return None
            payload = self._row_to_curated_list(row)
            if include_items:
                items = conn.execute(
                    """
                    SELECT * FROM curated_list_items
                    WHERE list_id = ?
                    ORDER BY position ASC, created_at ASC
                    """,
                    (list_id,),
                ).fetchall()
                payload["items"] = [self._row_to_curated_list_item(item) for item in items]
            return payload

    def update_curated_list_item(
        self,
        list_id: str,
        item_id: str,
        *,
        user_id: Optional[str] = None,
        note: Optional[str] = None,
        position: Optional[int] = None,
        skip_owner_check: bool = False,
        group_title: Optional[str] = None,
        group_subtitle: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update an item's note, module and/or ordering position."""
        if note is None and position is None and group_title is None and group_subtitle is None:
            raise ValueError("No item fields to update")
        now = time.time()
        with self.connect() as conn:
            if skip_owner_check:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ?",
                    (list_id,),
                ).fetchone()
            elif user_id is None:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id IS NULL",
                    (list_id,),
                ).fetchone()
            else:
                owned = conn.execute(
                    "SELECT id FROM curated_lists WHERE id = ? AND user_id = ?",
                    (list_id, user_id),
                ).fetchone()
            if owned is None:
                return None
            existing = conn.execute(
                "SELECT * FROM curated_list_items WHERE id = ? AND list_id = ?",
                (item_id, list_id),
            ).fetchone()
            if existing is None:
                return None
            if note is not None:
                next_note = note.strip()
            elif "note" in existing.keys():
                next_note = str(existing["note"] or "")
            else:
                next_note = ""
            next_position = (
                int(position) if position is not None else int(existing["position"] or 0)
            )
            keys = existing.keys()
            next_group = (
                group_title.strip()
                if group_title is not None
                else (str(existing["group_title"] or "") if "group_title" in keys else "")
            )
            next_group_sub = (
                group_subtitle.strip()
                if group_subtitle is not None
                else (str(existing["group_subtitle"] or "") if "group_subtitle" in keys else "")
            )
            conn.execute(
                """
                UPDATE curated_list_items
                SET note = ?, position = ?, group_title = ?, group_subtitle = ?
                WHERE id = ? AND list_id = ?
                """,
                (next_note, next_position, next_group, next_group_sub, item_id, list_id),
            )
            conn.execute(
                "UPDATE curated_lists SET updated_at = ? WHERE id = ?",
                (now, list_id),
            )
            row = conn.execute(
                "SELECT * FROM curated_list_items WHERE id = ? AND list_id = ?",
                (item_id, list_id),
            ).fetchone()
        return self._row_to_curated_list_item(row) if row else None

    def reorder_curated_list_items(
        self, list_id: str, item_ids: List[str]
    ) -> List[Dict[str, Any]]:
        """Persist a new 0-based ordering for items in ``list_id``."""
        now = time.time()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id FROM curated_list_items
                WHERE list_id = ?
                ORDER BY position ASC, created_at ASC
                """,
                (list_id,),
            ).fetchall()
            existing_ids = [str(row["id"]) for row in rows]
            existing_set = set(existing_ids)
            seen: set[str] = set()
            ordered: List[str] = []
            for raw_id in item_ids:
                candidate = str(raw_id)
                if candidate in existing_set and candidate not in seen:
                    ordered.append(candidate)
                    seen.add(candidate)
            for leftover in existing_ids:
                if leftover not in seen:
                    ordered.append(leftover)
            for idx, item_id in enumerate(ordered):
                conn.execute(
                    "UPDATE curated_list_items SET position = ? WHERE id = ? AND list_id = ?",
                    (idx, item_id, list_id),
                )
            conn.execute(
                "UPDATE curated_lists SET updated_at = ? WHERE id = ?",
                (now, list_id),
            )
            updated_rows = conn.execute(
                """
                SELECT * FROM curated_list_items
                WHERE list_id = ?
                ORDER BY position ASC, created_at ASC
                """,
                (list_id,),
            ).fetchall()
        return [self._row_to_curated_list_item(row) for row in updated_rows]

    def list_curated_list_shares(self, list_id: str) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT s.member_id, s.can_edit, u.display_name, u.preferred_name
                FROM curated_list_shares s
                JOIN users u ON u.id = s.member_id
                WHERE s.list_id = ? AND COALESCE(u.disabled, 0) = 0
                ORDER BY s.created_at ASC
                """,
                (list_id,),
            ).fetchall()
        return [
            {
                "member_id": str(row["member_id"]),
                "name": str(row["preferred_name"] or row["display_name"] or ""),
                "can_edit": bool(int(row["can_edit"] or 0)),
            }
            for row in rows
        ]

    def list_curated_list_shares_bulk(
        self, list_ids: List[str]
    ) -> Dict[str, List[Dict[str, Any]]]:
        if not list_ids:
            return {}
        placeholders = ",".join("?" * len(list_ids))
        out: Dict[str, List[Dict[str, Any]]] = {lid: [] for lid in list_ids}
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT s.list_id, s.member_id, s.can_edit, u.display_name, u.preferred_name
                FROM curated_list_shares s
                JOIN users u ON u.id = s.member_id
                WHERE s.list_id IN ({placeholders}) AND COALESCE(u.disabled, 0) = 0
                ORDER BY s.created_at ASC
                """,
                list_ids,
            ).fetchall()
        for row in rows:
            out.setdefault(str(row["list_id"]), []).append(
                {
                    "member_id": str(row["member_id"]),
                    "name": str(row["preferred_name"] or row["display_name"] or ""),
                    "can_edit": bool(int(row["can_edit"] or 0)),
                }
            )
        return out

    def get_curated_list_share(
        self, list_id: str, member_id: str
    ) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT list_id, member_id, can_edit
                FROM curated_list_shares
                WHERE list_id = ? AND member_id = ?
                """,
                (list_id, member_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "list_id": str(row["list_id"]),
            "member_id": str(row["member_id"]),
            "can_edit": bool(int(row["can_edit"] or 0)),
        }

    def upsert_curated_list_share(
        self, list_id: str, *, member_id: str, can_edit: bool = False
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO curated_list_shares (id, list_id, member_id, can_edit, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(list_id, member_id)
                DO UPDATE SET can_edit = excluded.can_edit
                """,
                (str(uuid.uuid4()), list_id, member_id, 1 if can_edit else 0, now),
            )
            conn.execute(
                "UPDATE curated_lists SET updated_at = ? WHERE id = ?",
                (now, list_id),
            )
            row = conn.execute(
                """
                SELECT s.member_id, s.can_edit, u.display_name, u.preferred_name
                FROM curated_list_shares s
                JOIN users u ON u.id = s.member_id
                WHERE s.list_id = ? AND s.member_id = ?
                """,
                (list_id, member_id),
            ).fetchone()
        if row is None:
            raise ValueError("Member not found")
        return {
            "member_id": str(row["member_id"]),
            "name": str(row["preferred_name"] or row["display_name"] or ""),
            "can_edit": bool(int(row["can_edit"] or 0)),
        }

    def delete_curated_list_share(self, list_id: str, *, member_id: str) -> bool:
        now = time.time()
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM curated_list_shares WHERE list_id = ? AND member_id = ?",
                (list_id, member_id),
            )
            if cur.rowcount > 0:
                conn.execute(
                    "UPDATE curated_lists SET updated_at = ? WHERE id = ?",
                    (now, list_id),
                )
                return True
        return False

    def copy_curated_list_for_user(
        self,
        source_list_id: str,
        *,
        target_user_id: Optional[str],
    ) -> Tuple[Dict[str, Any], Dict[str, str]]:
        """Clone a curator list into a personal editable copy for ``target_user_id``."""
        source = self.get_curated_list_by_id(source_list_id, include_items=True)
        if source is None:
            raise ValueError("List not found")
        base_name = str(source["name"]).strip()
        new_list_id = str(uuid.uuid4())
        now = time.time()
        id_map: Dict[str, str] = {}
        with self.connect() as conn:
            candidate = base_name
            suffix = 1
            while True:
                conflict = conn.execute(
                    """
                    SELECT id FROM curated_lists
                    WHERE name = ?
                      AND (
                        (user_id IS NULL AND ? IS NULL) OR user_id = ?
                      )
                    """,
                    (candidate, target_user_id, target_user_id),
                ).fetchone()
                if conflict is None:
                    break
                candidate = f"{base_name} (copy)" if suffix == 1 else f"{base_name} (copy {suffix})"
                suffix += 1
            conn.execute(
                """
                INSERT INTO curated_lists (
                    id, user_id, name, description, list_kind, visibility,
                    curator_name, copied_from_list_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, 'private', ?, ?, ?, ?)
                """,
                (
                    new_list_id,
                    target_user_id,
                    candidate,
                    str(source.get("description") or ""),
                    str(source.get("list_kind") or "list"),
                    str(source.get("curator_name") or ""),
                    source_list_id,
                    now,
                    now,
                ),
            )
            for idx, item in enumerate(source.get("items") or []):
                cloned_item_id = str(uuid.uuid4())
                id_map[str(item["id"])] = cloned_item_id
                conn.execute(
                    """
                    INSERT INTO curated_list_items (
                        id, list_id, tmdb_id, tvdb_id, media_type, title,
                        library_item_id, position, note, added_by_user_id, created_at,
                        group_title, group_subtitle
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cloned_item_id,
                        new_list_id,
                        item.get("tmdb_id"),
                        item.get("tvdb_id"),
                        item["media_type"],
                        item["title"],
                        item.get("library_item_id"),
                        idx,
                        str(item.get("note") or ""),
                        item.get("added_by_user_id"),
                        now,
                        str(item.get("group_title") or ""),
                        str(item.get("group_subtitle") or ""),
                    ),
                )
        copied = self.get_curated_list_by_id(new_list_id, include_items=True)
        assert copied is not None
        return copied, id_map
