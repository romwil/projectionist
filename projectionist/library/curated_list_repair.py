"""Idempotent repair for curated_list_items with missing tmdb_id or library_item_id."""

from __future__ import annotations

import logging
import re
import sqlite3
from typing import Any, Dict, Mapping, Optional

from projectionist.config_store import Settings
from projectionist.library.db import Database

logger = logging.getLogger(__name__)
_CLEAN = re.compile(r"[^a-z0-9]+")


def _norm(text: Any) -> str:
    return _CLEAN.sub(" ", str(text or "").casefold()).strip()


def repair_curated_list_items(
    db: Database,
    settings: Optional[Settings] = None,
    *,
    use_tmdb: bool = True,
) -> Dict[str, int]:
    """Reconcile ``curated_list_items`` against ``library_items`` and optionally TMDB.

    Safe to call repeatedly. Returns counts of ``library_repaired``, ``tmdb_repaired``,
    and ``unresolved`` rows.
    """
    library_repaired = 0
    tmdb_repaired = 0
    unresolved = 0

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, list_id, tmdb_id, tvdb_id, media_type, title, library_item_id
            FROM curated_list_items
            WHERE tmdb_id IS NULL OR library_item_id IS NULL
            """
        ).fetchall()

    tmdb_key = str(getattr(settings, "tmdb_api_key", "") or "").strip() if (use_tmdb and settings) else ""
    tmdb_client = None
    if tmdb_key:
        from projectionist.connectors.tmdb import TMDBClient

        tmdb_client = TMDBClient(tmdb_key, timeout=8)

    for row in rows:
        item_id = str(row["id"])
        media_type = str(row["media_type"] or "movie").strip().lower()
        title = str(row["title"] or "").strip()
        tmdb_id = row["tmdb_id"]
        tvdb_id = row["tvdb_id"]
        lib_id = row["library_item_id"]

        lib = None
        with db.connect() as conn:
            if tmdb_id is not None:
                lib = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND tmdb_id = ? LIMIT 1",
                    (media_type, int(tmdb_id)),
                ).fetchone()
            if lib is None and media_type == "show" and tvdb_id is not None:
                lib = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = 'show' AND tvdb_id = ? LIMIT 1",
                    (int(tvdb_id),),
                ).fetchone()
                if lib is None and tmdb_id is None:
                    swapped = conn.execute(
                        "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = 'show' AND tmdb_id = ? LIMIT 1",
                        (int(tvdb_id),),
                    ).fetchone()
                    if swapped is not None and _norm(swapped["title"]) == _norm(title):
                        lib = swapped
            if lib is None and title:
                matches = conn.execute(
                    "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND lower(trim(title)) = lower(?) LIMIT 2",
                    (media_type, title),
                ).fetchall()
                if len(matches) == 1:
                    lib = matches[0]

        if lib is not None:
            new_tmdb = int(lib["tmdb_id"]) if lib["tmdb_id"] is not None else tmdb_id
            new_tvdb = int(lib["tvdb_id"]) if lib["tvdb_id"] is not None else (None if new_tmdb == tvdb_id else tvdb_id)
            new_lib_id = int(lib["id"])
            if (new_tmdb, new_tvdb, new_lib_id) != (tmdb_id, tvdb_id, lib_id):
                try:
                    with db.connect() as conn:
                        conn.execute(
                            "UPDATE curated_list_items SET tmdb_id = ?, tvdb_id = ?, library_item_id = ? WHERE id = ?",
                            (new_tmdb, new_tvdb, new_lib_id, item_id),
                        )
                    library_repaired += 1
                except sqlite3.IntegrityError:
                    pass
            continue

        if tmdb_id is not None:
            continue

        if tmdb_client is None or not title:
            unresolved += 1
            continue

        try:
            results = (
                tmdb_client.search_tv(title)
                if media_type == "show"
                else tmdb_client.search_movie(title)
            )
            best: Optional[Mapping[str, Any]] = None
            wanted = _norm(title)
            for cand in results or []:
                cand_title = str(cand.get("name" if media_type == "show" else "title") or "").strip()
                if _norm(cand_title) == wanted:
                    best = cand
                    break
            if best is None and results:
                best = results[0]
            resolved_tmdb = int(best["id"]) if best and best.get("id") else None
            if resolved_tmdb is None:
                unresolved += 1
                continue
            resolved_tvdb: Optional[int] = None
            if media_type == "show":
                try:
                    details = tmdb_client.tv_details(resolved_tmdb)
                    ext = details.get("external_ids") if isinstance(details, Mapping) else None
                    if isinstance(ext, Mapping) and ext.get("tvdb_id"):
                        resolved_tvdb = int(ext["tvdb_id"])
                except Exception:  # noqa: BLE001
                    pass
            with db.connect() as conn:
                conn.execute(
                    "UPDATE curated_list_items SET tmdb_id = ?, tvdb_id = ? WHERE id = ?",
                    (resolved_tmdb, resolved_tvdb, item_id),
                )
            tmdb_repaired += 1
        except Exception:  # noqa: BLE001
            logger.debug("TMDB list item repair failed for %s", title, exc_info=True)
            unresolved += 1

    return {
        "library_repaired": library_repaired,
        "tmdb_repaired": tmdb_repaired,
        "unresolved": unresolved,
    }
