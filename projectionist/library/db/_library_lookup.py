"""Library item lookups, *arr presence/queue, facets/FTS, episodes.

Behavior-preserving split of the original ``projectionist.library.db`` module: this
mixin carries a verbatim cluster of ``Database`` methods. Composed back into the
single ``Database`` class in ``projectionist/library/db/__init__.py``.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from typing import (
    Any,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)



class LibraryLookupMixin:
    def library_item_by_tmdb(self, tmdb_id: int, media_type: str) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM library_items WHERE tmdb_id = ? AND media_type = ?",
                (tmdb_id, media_type),
            ).fetchone()

    def library_item_by_rating_key(self, rating_key: str) -> Optional[sqlite3.Row]:
        key = str(rating_key or "").strip()
        if not key:
            return None
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM library_items WHERE rating_key = ?",
                (key,),
            ).fetchone()

    def library_item_by_id(self, item_id: int) -> Optional[sqlite3.Row]:
        from projectionist.library.play_counts import library_items_with_episode_plays_select

        with self.connect() as conn:
            return conn.execute(
                f"""
                {library_items_with_episode_plays_select(alias="li")}
                WHERE li.id = ?
                """,
                (item_id,),
            ).fetchone()

    def library_item_by_tvdb(self, tvdb_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM library_items WHERE tvdb_id = ? AND media_type = 'show'",
                (tvdb_id,),
            ).fetchone()

    def library_item_by_title(self, title: str, *, media_type: Optional[str] = None) -> Optional[sqlite3.Row]:
        pattern = f"%{title.strip().lower()}%"
        with self.connect() as conn:
            if media_type:
                return conn.execute(
                    """
                    SELECT * FROM library_items
                    WHERE lower(title) LIKE ? AND media_type = ?
                    ORDER BY length(title) ASC
                    LIMIT 1
                    """,
                    (pattern, media_type),
                ).fetchone()
            return conn.execute(
                """
                SELECT * FROM library_items
                WHERE lower(title) LIKE ?
                ORDER BY length(title) ASC
                LIMIT 1
                """,
                (pattern,),
            ).fetchone()

    def library_shows(self) -> List[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    "SELECT * FROM library_items WHERE media_type = 'show' ORDER BY title"
                ).fetchall()
            )

    def update_library_item_rating_key(self, show_id: int, rating_key: str) -> bool:
        key = str(rating_key or "").strip()
        if not key:
            return False
        now = time.time()
        with self.connect() as conn:
            conflict = conn.execute(
                """
                SELECT id FROM library_items
                WHERE rating_key = ? AND id != ?
                """,
                (key, show_id),
            ).fetchone()
            if conflict:
                return False
            cursor = conn.execute(
                """
                UPDATE library_items
                SET rating_key = ?, updated_at = ?
                WHERE id = ?
                """,
                (key, now, show_id),
            )
            return cursor.rowcount > 0

    def set_arr_presence(
        self,
        *,
        tmdb_id: Optional[int] = None,
        tvdb_id: Optional[int] = None,
        in_radarr: Optional[bool] = None,
        in_sonarr: Optional[bool] = None,
    ) -> int:
        now = time.time()
        with self.connect() as conn:
            if tmdb_id is not None and in_radarr is not None:
                cursor = conn.execute(
                    """
                    UPDATE library_items
                    SET in_radarr = ?, updated_at = ?
                    WHERE tmdb_id = ? AND media_type = 'movie'
                    """,
                    (int(bool(in_radarr)), now, tmdb_id),
                )
                return int(cursor.rowcount)
            if tvdb_id is not None and in_sonarr is not None:
                cursor = conn.execute(
                    """
                    UPDATE library_items
                    SET in_sonarr = ?, updated_at = ?
                    WHERE tvdb_id = ? AND media_type = 'show'
                    """,
                    (int(bool(in_sonarr)), now, tvdb_id),
                )
                return int(cursor.rowcount)
        return 0

    def record_arr_queue(
        self,
        *,
        media_type: str,
        source: str,
        title: str = "",
        tmdb_id: Optional[int] = None,
        tvdb_id: Optional[int] = None,
        session_id: Optional[str] = None,
    ) -> None:
        """Remember a confirmed Radarr/Sonarr/Seerr add so gap tools won't re-pitch it."""
        if tmdb_id is None and tvdb_id is None:
            return
        now = time.time()
        with self.connect() as conn:
            existing = conn.execute(
                """
                SELECT id FROM arr_queued_titles
                WHERE media_type = ?
                  AND COALESCE(tmdb_id, -1) = COALESCE(?, -1)
                  AND COALESCE(tvdb_id, -1) = COALESCE(?, -1)
                """,
                (
                    media_type,
                    int(tmdb_id) if tmdb_id is not None else None,
                    int(tvdb_id) if tvdb_id is not None else None,
                ),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE arr_queued_titles
                    SET title = COALESCE(NULLIF(?, ''), title),
                        source = ?,
                        session_id = COALESCE(?, session_id),
                        queued_at = ?
                    WHERE id = ?
                    """,
                    (str(title or ""), str(source or ""), session_id, now, str(existing["id"])),
                )
                return
            conn.execute(
                """
                INSERT INTO arr_queued_titles (
                    id, media_type, tmdb_id, tvdb_id, title, source, session_id, queued_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    media_type,
                    int(tmdb_id) if tmdb_id is not None else None,
                    int(tvdb_id) if tvdb_id is not None else None,
                    str(title or ""),
                    str(source or ""),
                    session_id,
                    now,
                ),
            )

    def queued_tmdb_ids(self, media_type: str = "movie") -> set[int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT tmdb_id FROM arr_queued_titles
                WHERE media_type = ? AND tmdb_id IS NOT NULL
                """,
                (media_type,),
            ).fetchall()
            return {int(row["tmdb_id"]) for row in rows}

    def queued_tvdb_ids(self) -> set[int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT tvdb_id FROM arr_queued_titles
                WHERE media_type = 'show' AND tvdb_id IS NOT NULL
                """
            ).fetchall()
            return {int(row["tvdb_id"]) for row in rows}

    def list_recent_arr_queue(self, *, limit: int = 40) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT media_type, tmdb_id, tvdb_id, title, source, session_id, queued_at
                FROM arr_queued_titles
                ORDER BY queued_at DESC
                LIMIT ?
                """,
                (max(1, min(int(limit or 40), 100)),),
            ).fetchall()
        return [
            {
                "media_type": str(row["media_type"]),
                "tmdb_id": int(row["tmdb_id"]) if row["tmdb_id"] is not None else None,
                "tvdb_id": int(row["tvdb_id"]) if row["tvdb_id"] is not None else None,
                "title": str(row["title"] or ""),
                "source": str(row["source"] or ""),
                "session_id": str(row["session_id"]) if row["session_id"] is not None else None,
                "queued_at": float(row["queued_at"]),
            }
            for row in rows
        ]

    def is_arr_queued(
        self,
        *,
        media_type: str,
        tmdb_id: Optional[int] = None,
        tvdb_id: Optional[int] = None,
    ) -> bool:
        clauses: List[str] = ["media_type = ?"]
        params: List[Any] = [media_type]
        if tmdb_id is not None:
            clauses.append("tmdb_id = ?")
            params.append(int(tmdb_id))
        elif tvdb_id is not None:
            clauses.append("tvdb_id = ?")
            params.append(int(tvdb_id))
        else:
            return False
        with self.connect() as conn:
            row = conn.execute(
                f"SELECT 1 FROM arr_queued_titles WHERE {' AND '.join(clauses)} LIMIT 1",
                params,
            ).fetchone()
        return row is not None

    def record_acquisition_exclusion(
        self,
        *,
        media_type: str,
        title: str = "",
        tmdb_id: Optional[int] = None,
        tvdb_id: Optional[int] = None,
        source: str = "full_remove",
    ) -> None:
        """Remember a deleted title so recommend/add paths will not re-acquire it."""
        if tmdb_id is None and tvdb_id is None:
            return
        now = time.time()
        with self.connect() as conn:
            existing = conn.execute(
                """
                SELECT id FROM acquisition_exclusions
                WHERE media_type = ?
                  AND COALESCE(tmdb_id, -1) = COALESCE(?, -1)
                  AND COALESCE(tvdb_id, -1) = COALESCE(?, -1)
                """,
                (
                    media_type,
                    int(tmdb_id) if tmdb_id is not None else None,
                    int(tvdb_id) if tvdb_id is not None else None,
                ),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE acquisition_exclusions
                    SET title = COALESCE(NULLIF(?, ''), title),
                        source = ?,
                        excluded_at = ?
                    WHERE id = ?
                    """,
                    (str(title or ""), str(source or "full_remove"), now, str(existing["id"])),
                )
                return
            conn.execute(
                """
                INSERT INTO acquisition_exclusions (
                    id, media_type, tmdb_id, tvdb_id, title, source, excluded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid.uuid4().hex,
                    media_type,
                    int(tmdb_id) if tmdb_id is not None else None,
                    int(tvdb_id) if tvdb_id is not None else None,
                    str(title or ""),
                    str(source or "full_remove"),
                    now,
                ),
            )

    def excluded_tmdb_ids(self, media_type: str = "movie") -> set[int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT tmdb_id FROM acquisition_exclusions
                WHERE media_type = ? AND tmdb_id IS NOT NULL
                """,
                (media_type,),
            ).fetchall()
            return {int(row["tmdb_id"]) for row in rows}

    def excluded_tvdb_ids(self) -> set[int]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT tvdb_id FROM acquisition_exclusions
                WHERE media_type = 'show' AND tvdb_id IS NOT NULL
                """
            ).fetchall()
            return {int(row["tvdb_id"]) for row in rows}

    def is_acquisition_excluded(
        self,
        *,
        media_type: str,
        tmdb_id: Optional[int] = None,
        tvdb_id: Optional[int] = None,
    ) -> bool:
        clauses: List[str] = ["media_type = ?"]
        params: List[Any] = [media_type]
        if tmdb_id is not None:
            clauses.append("tmdb_id = ?")
            params.append(int(tmdb_id))
        elif tvdb_id is not None:
            clauses.append("tvdb_id = ?")
            params.append(int(tvdb_id))
        else:
            return False
        with self.connect() as conn:
            row = conn.execute(
                f"SELECT 1 FROM acquisition_exclusions WHERE {' AND '.join(clauses)} LIMIT 1",
                params,
            ).fetchone()
        return row is not None

    def clear_library_facets(self) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM library_facets")

    def add_library_facet(self, item_id: int, facet_type: str, facet_value: str) -> None:
        cleaned = str(facet_value or "").strip()
        if not cleaned:
            return
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO library_facets (item_id, facet_type, facet_value)
                VALUES (?, ?, ?)
                """,
                (item_id, facet_type, cleaned),
            )

    def replace_library_facets(self, rows: Sequence[Tuple[int, str, str]]) -> int:
        """Bulk-replace sync-managed facets; preserve idle-derived types like ``motif``."""

        def _write() -> int:
            with self.connect() as conn:
                # Motifs/themes come from idle tasks — do not wipe them on sync rebuild.
                conn.execute(
                    "DELETE FROM library_facets WHERE facet_type NOT IN ('motif', 'theme')"
                )
                if rows:
                    conn.executemany(
                        """
                        INSERT INTO library_facets (item_id, facet_type, facet_value)
                        VALUES (?, ?, ?)
                        """,
                        rows,
                    )
            return len(rows)

        return self.run_write(_write, label="replace_library_facets")

    def clear_library_fts(self) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM library_fts")

    def upsert_library_fts_row(
        self,
        item_id: int,
        title: str,
        summary: str,
        cast_text: str,
        directors_text: str,
        keywords_text: str,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO library_fts (
                    item_id, title, summary, cast_text, directors_text, keywords_text
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, title, summary, cast_text, directors_text, keywords_text),
            )

    def replace_library_fts(self, rows: Sequence[Tuple[int, str, str, str, str, str]]) -> int:
        """Delete all FTS rows and bulk-insert ``rows`` in a single transaction."""

        def _write() -> int:
            with self.connect() as conn:
                conn.execute("DELETE FROM library_fts")
                if rows:
                    conn.executemany(
                        """
                        INSERT INTO library_fts (
                            item_id, title, summary, cast_text, directors_text, keywords_text
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        rows,
                    )
            return len(rows)

        return self.run_write(_write, label="replace_library_fts")

    _UPSERT_LIBRARY_EPISODE_SQL = """
                INSERT INTO library_episodes (
                    show_item_id, rating_key, season_number, episode_number, title,
                    runtime_minutes, view_count, last_viewed_at, file_size, aired_at,
                    summary, view_offset_ms, duration_ms, plex_user_rating_stars, added_at,
                    thumb_url, markers_json, season_rating_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rating_key) DO UPDATE SET
                    show_item_id=excluded.show_item_id,
                    season_number=excluded.season_number,
                    episode_number=excluded.episode_number,
                    title=excluded.title,
                    runtime_minutes=excluded.runtime_minutes,
                    view_count=excluded.view_count,
                    last_viewed_at=excluded.last_viewed_at,
                    file_size=excluded.file_size,
                    aired_at=excluded.aired_at,
                    summary=excluded.summary,
                    view_offset_ms=excluded.view_offset_ms,
                    duration_ms=excluded.duration_ms,
                    plex_user_rating_stars=excluded.plex_user_rating_stars,
                    added_at=excluded.added_at,
                    thumb_url=CASE
                        WHEN excluded.thumb_url != '' THEN excluded.thumb_url
                        ELSE library_episodes.thumb_url
                    END,
                    markers_json=CASE
                        WHEN excluded.markers_json != '' THEN excluded.markers_json
                        ELSE library_episodes.markers_json
                    END,
                    season_rating_key=CASE
                        WHEN excluded.season_rating_key != '' THEN excluded.season_rating_key
                        ELSE library_episodes.season_rating_key
                    END
                """

    @staticmethod
    def _library_episode_params(episode: Mapping[str, Any]) -> tuple:
        return (
            episode["show_item_id"],
            episode.get("rating_key"),
            episode.get("season_number"),
            episode.get("episode_number"),
            episode.get("title", ""),
            episode.get("runtime_minutes"),
            episode.get("view_count", 0),
            episode.get("last_viewed_at"),
            episode.get("file_size", 0),
            episode.get("aired_at"),
            str(episode.get("summary") or "").strip(),
            episode.get("view_offset_ms"),
            episode.get("duration_ms"),
            episode.get("plex_user_rating_stars"),
            episode.get("added_at"),
            str(episode.get("thumb_url") or "").strip(),
            str(episode.get("markers_json") or "").strip(),
            str(episode.get("season_rating_key") or "").strip(),
        )

    def update_episode_playback_metadata(
        self,
        rating_key: str,
        *,
        markers_json: Optional[str] = None,
        thumb_url: Optional[str] = None,
    ) -> None:
        """Persist lazily-fetched markers and/or episode thumb path on one episode row."""
        key = str(rating_key or "").strip()
        if not key:
            return
        updates: List[str] = []
        params: List[Any] = []
        if markers_json is not None:
            updates.append("markers_json = ?")
            params.append(str(markers_json).strip())
        if thumb_url is not None and str(thumb_url).strip():
            updates.append("thumb_url = ?")
            params.append(str(thumb_url).strip())
        if not updates:
            return
        params.append(key)

        def _write() -> None:
            with self.connect() as conn:
                conn.execute(
                    f"UPDATE library_episodes SET {', '.join(updates)} WHERE rating_key = ?",
                    params,
                )

        self.run_write(_write, label="update_episode_playback_metadata")

    def delete_episodes_for_show(self, show_item_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM library_episodes WHERE show_item_id = ?", (show_item_id,))

    def delete_episodes_for_season(self, show_item_id: int, season_number: int) -> int:
        """Delete indexed episodes for one season and refresh show rollups."""

        def _write() -> int:
            with self.connect() as conn:
                cursor = conn.execute(
                    """
                    DELETE FROM library_episodes
                    WHERE show_item_id = ? AND season_number = ?
                    """,
                    (int(show_item_id), int(season_number)),
                )
                removed = int(cursor.rowcount or 0)
                self._update_show_episode_rollups_on_conn(conn, int(show_item_id))
                return removed

        return self.run_write(_write, label="delete_episodes_for_season")

    def delete_episode_by_rating_key(self, show_item_id: int, rating_key: str) -> int:
        """Delete one indexed episode by Plex rating_key and refresh show rollups."""
        key = str(rating_key or "").strip()
        if not key:
            return 0

        def _write() -> int:
            with self.connect() as conn:
                cursor = conn.execute(
                    """
                    DELETE FROM library_episodes
                    WHERE show_item_id = ? AND rating_key = ?
                    """,
                    (int(show_item_id), key),
                )
                removed = int(cursor.rowcount or 0)
                if removed:
                    self._update_show_episode_rollups_on_conn(conn, int(show_item_id))
                return removed

        return self.run_write(_write, label="delete_episode_by_rating_key")

    def library_episodes_for_show(
        self,
        show_item_id: int,
        *,
        season_number: Optional[int] = None,
        rating_key: Optional[str] = None,
    ) -> List[sqlite3.Row]:
        clauses = ["show_item_id = ?"]
        params: List[Any] = [int(show_item_id)]
        if season_number is not None:
            clauses.append("season_number = ?")
            params.append(int(season_number))
        if rating_key is not None:
            clauses.append("rating_key = ?")
            params.append(str(rating_key).strip())
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT * FROM library_episodes
                    WHERE {' AND '.join(clauses)}
                    ORDER BY season_number ASC, episode_number ASC
                    """,
                    params,
                ).fetchall()
            )

    def upsert_library_episode(self, episode: Mapping[str, Any]) -> int:
        with self.connect() as conn:
            conn.execute(self._UPSERT_LIBRARY_EPISODE_SQL, self._library_episode_params(episode))
            row = conn.execute(
                "SELECT id FROM library_episodes WHERE rating_key = ?",
                (episode.get("rating_key"),),
            ).fetchone()
            return int(row["id"]) if row else 0

    def upsert_library_episodes(self, episodes: Sequence[Mapping[str, Any]]) -> int:
        """Upsert episode rows in short transactions so one show cannot hold the writer."""
        if not episodes:
            return 0
        written = 0
        batch_size = 40
        rows = list(episodes)
        for start in range(0, len(rows), batch_size):
            chunk = rows[start : start + batch_size]

            def _write(chunk: Sequence[Mapping[str, Any]] = chunk) -> int:
                with self.connect() as conn:
                    conn.executemany(
                        self._UPSERT_LIBRARY_EPISODE_SQL,
                        [self._library_episode_params(episode) for episode in chunk],
                    )
                return len(chunk)

            written += self.run_write(_write, label="upsert_library_episodes")
        return written

    def replace_library_episodes_for_show(
        self,
        show_item_id: int,
        episodes: Sequence[Mapping[str, Any]],
    ) -> int:
        """Delete a show's episodes, upsert replacements, and refresh rollups in one commit."""

        def _write() -> int:
            with self.connect() as conn:
                conn.execute(
                    "DELETE FROM library_episodes WHERE show_item_id = ?",
                    (show_item_id,),
                )
                if episodes:
                    conn.executemany(
                        self._UPSERT_LIBRARY_EPISODE_SQL,
                        [self._library_episode_params(episode) for episode in episodes],
                    )
                self._update_show_episode_rollups_on_conn(conn, show_item_id)
            return len(episodes)

        return self.run_write(_write, label="replace_library_episodes_for_show")

    def show_episode_view_counts(self, show_item_id: int) -> Tuple[int, int]:
        """Return (total_episodes, viewed_episodes) for incremental sync checks."""
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN COALESCE(view_count, 0) > 0 THEN 1 ELSE 0 END) AS viewed
                FROM library_episodes
                WHERE show_item_id = ?
                """,
                (show_item_id,),
            ).fetchone()
        return int(row["total"] or 0), int(row["viewed"] or 0)

    def show_episode_play_sums(self, show_item_ids: Sequence[int]) -> Dict[int, int]:
        """Return total episode plays (SUM view_count) keyed by show library item id."""
        ids = [int(item_id) for item_id in show_item_ids if item_id is not None]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT show_item_id, SUM(COALESCE(view_count, 0)) AS episode_play_sum
                FROM library_episodes
                WHERE show_item_id IN ({placeholders})
                GROUP BY show_item_id
                """,
                ids,
            ).fetchall()
        return {int(row["show_item_id"]): int(row["episode_play_sum"] or 0) for row in rows}

    def _update_show_episode_rollups_on_conn(
        self, conn: sqlite3.Connection, show_item_id: int
    ) -> None:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN view_count IS NULL OR view_count = 0 THEN 1 ELSE 0 END) AS unwatched,
                MAX(last_viewed_at) AS last_watched,
                COALESCE(SUM(COALESCE(file_size, 0)), 0) AS bytes_on_disk
            FROM library_episodes
            WHERE show_item_id = ?
            """,
            (show_item_id,),
        ).fetchone()
        conn.execute(
            """
            UPDATE library_items
            SET total_episode_count = ?,
                unwatched_episode_count = ?,
                last_episode_watched_at = ?,
                last_episode_sync_at = ?,
                file_size = ?
            WHERE id = ?
            """,
            (
                int(row["total"] or 0),
                int(row["unwatched"] or 0),
                row["last_watched"],
                time.time(),
                int(row["bytes_on_disk"] or 0),
                show_item_id,
            ),
        )

    def backfill_show_file_size_rollups(self) -> int:
        """Recompute show episode rollups (including file_size) from library_episodes."""
        with self.connect() as conn:
            show_ids = [
                int(row["id"])
                for row in conn.execute(
                    "SELECT id FROM library_items WHERE media_type = 'show'"
                ).fetchall()
            ]
            for show_id in show_ids:
                self._update_show_episode_rollups_on_conn(conn, show_id)
        return len(show_ids)

    def update_show_episode_rollups(self, show_item_id: int) -> None:
        with self.connect() as conn:
            self._update_show_episode_rollups_on_conn(conn, show_item_id)

    def owned_tmdb_ids(self, media_type: str) -> set[int]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT tmdb_id FROM library_items WHERE media_type = ? AND tmdb_id IS NOT NULL",
                (media_type,),
            ).fetchall()
            return {int(r["tmdb_id"]) for r in rows}

    def owned_tvdb_ids(self) -> set[int]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT tvdb_id FROM library_items WHERE media_type = 'show' AND tvdb_id IS NOT NULL"
            ).fetchall()
            return {int(r["tvdb_id"]) for r in rows}

    def search_keyword(self, query: str, *, limit: int = 20) -> List[sqlite3.Row]:
        pattern = f"%{query.lower()}%"
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT * FROM library_items
                    WHERE lower(title) LIKE ? OR lower(summary) LIKE ? OR lower(genres) LIKE ?
                    ORDER BY view_count DESC, title
                    LIMIT ?
                    """,
                    (pattern, pattern, pattern, limit),
                ).fetchall()
            )

    def get_embeddings(self) -> List[Tuple[int, List[float]]]:
        """Return every stored vector, JSON-decoding the TEXT column.

        Callers that only need item ids must use ``embedding_item_ids()`` —
        a full-table ``json.loads`` here is reserved for cosine / ANN paths
        that actually read the floats. Idle cost at ~5.4k / 384-dim is
        sub-second; BLOB storage waits on a 10k-library measurement.
        """
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT item_id, vector FROM embeddings"
            ).fetchall()
            return [(int(r["item_id"]), json.loads(r["vector"])) for r in rows]

