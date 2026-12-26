"""Schema creation, migrations, and default/seed data.

Behavior-preserving split of the original ``projectionist.library.db`` module: this
mixin carries a verbatim cluster of ``Database`` methods. Composed back into the
single ``Database`` class in ``projectionist/library/db/__init__.py``.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path
from typing import (
    Callable,
    Optional,
)

from ._connection_pool import ConnectionPool
from ._shared import (
    ACTIVE_CONTEXT_CONFIG_KEY,
    ACTIVE_LENS_CONFIG_KEY,
    BOOTSTRAP_OWNER_ID,
    BUILTIN_PERSONA_SEEDS,
    CURATOR_NAME_CONFIG_KEY,
    DEFAULT_CONTEXT_HASH,
    DEFAULT_LENS_ID,
    DEFAULT_PERSONA_ID,
    T,
    run_with_db_lock_retry,
)

logger = logging.getLogger(__name__)

# Docker allows ten seconds to stop.
CLOSE_FLUSH_S = 5.0


class SchemaMigrationsMixin:
    def __init__(self, path: Path) -> None:
        from ._later_writer import later_writer
        from ._write_serializer import WriteSerializer

        self.path = path
        # Saves nobody waits for: play sessions, positions and play events.
        self.later = later_writer(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Dedicated writer thread — ambient mutators enqueue via run_write.
        # Schema bootstrap below still uses connect() on this thread only.
        self._write_serializer = WriteSerializer()
        # Off while the schema is built: migrations change tables under open connections.
        self._connection_pool: Optional[ConnectionPool] = None
        self._bootstrap_owner_ready = False
        try:
            self._init_schema()
        except Exception:
            self._write_serializer.shutdown(timeout=5.0)
            raise
        self._connection_pool = ConnectionPool(self.path)

    def run_write(self, operation: Callable[[], T], *, label: str = "write") -> T:
        """Run a mutating callable on the dedicated writer thread.

        Re-entrant when already on the writer. Applies ``run_with_db_lock_retry``
        inside the worker so blocking ``time.sleep`` never pins the asyncio loop.
        Readers should keep using short-lived ``connect()`` WAL connections.
        """
        return self._write_serializer.run(
            lambda: run_with_db_lock_retry(operation, label=label),
            label=label,
        )

    def try_run_write(self, operation: Callable[[], T], *, label: str = "write") -> bool:
        """Like ``run_write`` but drop the job when the serializer queue is full."""
        return self._write_serializer.try_run(
            lambda: run_with_db_lock_retry(operation, label=label),
            label=label,
        )

    def write_queue_stats(self) -> dict:
        """Queue depth and wait-time samples for the write serializer."""
        return self._write_serializer.stats()

    def checkpoint_wal(self, *, truncate: bool = False) -> tuple[int, int, int]:
        """Move WAL pages back into the database. PASSIVE does not wait on readers."""
        mode = "TRUNCATE" if truncate else "PASSIVE"

        def _run() -> tuple[int, int, int]:
            with self.connect() as conn:
                row = conn.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
            if row is None:
                return (0, 0, 0)
            return (int(row[0]), int(row[1]), int(row[2]))

        return self.run_write(_run, label="wal_checkpoint")

    def close(self) -> None:
        """Drain the waiting saves, then checkpoint WAL without truncating."""
        later = getattr(self, "later", None)
        if later is not None and not later.flush(CLOSE_FLUSH_S):
            logger.warning("Some play positions were not saved before the database closed")
        serializer = getattr(self, "_write_serializer", None)
        if serializer is not None:
            serializer.shutdown()
        try:
            with self.connect() as conn:
                conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except Exception as error:  # noqa: BLE001 — shutdown must not raise
            logger.warning("WAL PASSIVE checkpoint on close failed: %s", error)
        pool = getattr(self, "_connection_pool", None)
        if pool is not None:
            pool.close()

    def _init_schema(self) -> None:
        from .migrations import run_migrations

        with self.connect() as conn:
            run_migrations(self, conn)

    def _table_columns(self, conn: sqlite3.Connection, table: str) -> set[str]:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {str(row["name"]) for row in rows}

    def _migrate_chat_lens_columns(self, conn: sqlite3.Connection) -> None:
        session_cols = self._table_columns(conn, "chat_sessions")
        if "lens_id" not in session_cols:
            conn.execute(
                f"ALTER TABLE chat_sessions ADD COLUMN lens_id TEXT NOT NULL DEFAULT '{DEFAULT_LENS_ID}'"
            )
        message_cols = self._table_columns(conn, "chat_messages")
        if "lens_id" not in message_cols:
            conn.execute(
                f"ALTER TABLE chat_messages ADD COLUMN lens_id TEXT NOT NULL DEFAULT '{DEFAULT_LENS_ID}'"
            )
        conn.execute(
            "UPDATE chat_sessions SET lens_id = ? WHERE lens_id IS NULL OR lens_id = ''",
            (DEFAULT_LENS_ID,),
        )
        conn.execute(
            "UPDATE chat_messages SET lens_id = ? WHERE lens_id IS NULL OR lens_id = ''",
            (DEFAULT_LENS_ID,),
        )

    def _migrate_chat_thread_columns(self, conn: sqlite3.Connection) -> None:
        session_cols = self._table_columns(conn, "chat_sessions")
        if "thread_title" not in session_cols:
            conn.execute(
                "ALTER TABLE chat_sessions ADD COLUMN thread_title TEXT DEFAULT 'New conversation'"
            )
        if "context_hash" not in session_cols:
            conn.execute(
                f"ALTER TABLE chat_sessions ADD COLUMN context_hash TEXT DEFAULT '{DEFAULT_CONTEXT_HASH}'"
            )
        if "context_label" not in session_cols:
            conn.execute(
                "ALTER TABLE chat_sessions ADD COLUMN context_label TEXT DEFAULT 'General Exploration'"
            )
        conn.execute(
            "UPDATE chat_sessions SET thread_title = 'New conversation' WHERE thread_title IS NULL OR thread_title = ''"
        )
        conn.execute(
            "UPDATE chat_sessions SET context_hash = ? WHERE context_hash IS NULL OR context_hash = ''",
            (DEFAULT_CONTEXT_HASH,),
        )
        conn.execute(
            "UPDATE chat_sessions SET context_label = 'General Exploration' WHERE context_label IS NULL OR context_label = ''"
        )

    def _migrate_service_integrations_certified(self, conn: sqlite3.Connection) -> None:
        cols = self._table_columns(conn, "service_integrations")
        if "certified" not in cols:
            conn.execute(
                "ALTER TABLE service_integrations ADD COLUMN certified INTEGER DEFAULT 0"
            )
            conn.execute(
                """
                UPDATE service_integrations
                SET certified = 1
                WHERE connection_status = 'verified'
                """
            )

    def _migrate_phase0_tables(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                email TEXT,
                role TEXT NOT NULL CHECK (role IN ('owner', 'member', 'guest')),
                plex_user_id TEXT UNIQUE,
                plex_token_enc TEXT,
                seerr_user_id INTEGER,
                seerr_permissions INTEGER,
                oidc_sub TEXT UNIQUE,
                avatar_url TEXT,
                disabled INTEGER NOT NULL DEFAULT 0,
                password_hash TEXT,
                auth_method TEXT DEFAULT 'plex',
                created_at REAL NOT NULL,
                last_login_at REAL
            );

            CREATE TABLE IF NOT EXISTS message_feedback (
                id TEXT PRIMARY KEY,
                message_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                user_id TEXT,
                feedback_type TEXT NOT NULL CHECK (feedback_type IN ('helpful', 'not_helpful')),
                excerpt TEXT DEFAULT '',
                created_at REAL NOT NULL,
                FOREIGN KEY(message_id) REFERENCES chat_messages(id) ON DELETE CASCADE,
                FOREIGN KEY(session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,
                UNIQUE(message_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_message_feedback_session ON message_feedback(session_id);
            """
        )

    def _migrate_curator_memory(self, conn: sqlite3.Connection) -> None:
        """Install the v1.8.29 dual-scope memory model and migrate preferences."""
        user_cols = self._table_columns(conn, "users")
        if "is_youth" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN is_youth INTEGER NOT NULL DEFAULT 0")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS memory_entities (
                id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL CHECK (entity_type IN ('person','company','title','location','other')),
                name TEXT NOT NULL,
                external_ids_json TEXT NOT NULL DEFAULT '{}',
                library_item_id INTEGER,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                archived_at REAL,
                UNIQUE(entity_type, name)
            );
            CREATE TABLE IF NOT EXISTS memory_snapshots (
                id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL REFERENCES memory_entities(id),
                payload_json TEXT NOT NULL,
                sources_json TEXT NOT NULL DEFAULT '[]',
                fetched_at REAL NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_relations (
                id TEXT PRIMARY KEY,
                source_entity_id TEXT NOT NULL REFERENCES memory_entities(id),
                target_entity_id TEXT NOT NULL REFERENCES memory_entities(id),
                relation_type TEXT NOT NULL,
                snapshot_id TEXT REFERENCES memory_snapshots(id),
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_insights (
                id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL REFERENCES memory_entities(id),
                insight TEXT NOT NULL,
                citations_json TEXT NOT NULL,
                created_at REAL NOT NULL,
                archived_at REAL
            );
            CREATE TABLE IF NOT EXISTS memory_entity_activity (
                entity_id TEXT PRIMARY KEY REFERENCES memory_entities(id),
                discussion_count INTEGER NOT NULL DEFAULT 0,
                last_discussed_at REAL
            );
            CREATE TABLE IF NOT EXISTS user_memory_notes (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                archived_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_user_memory_notes_user ON user_memory_notes(user_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS user_memory_events (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                target_id TEXT,
                created_at REAL NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        # Preference facts are retained only as a rollback compatibility source.
        # The id prefix makes this migration idempotent on every startup.
        pref_cols = self._table_columns(conn, "preference_facts")
        if "user_id" in pref_cols:
            conn.execute(
                """
                INSERT OR IGNORE INTO user_memory_notes
                    (id, user_id, kind, text, metadata_json, created_at, updated_at)
                SELECT 'pref-' || id, user_id, 'preference', text,
                       json_object('signal_type', signal_type, 'weight', weight,
                                   'tmdb_id', tmdb_id, 'tvdb_id', tvdb_id, 'media_type', media_type),
                       created_at, created_at
                FROM preference_facts
                WHERE user_id IS NOT NULL
                """
            )

    def _migrate_library_indexes(self, conn: sqlite3.Connection) -> None:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_library_year ON library_items(year)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_media_year ON library_items(media_type, year)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_library_added_at ON library_items(added_at)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_media_added "
            "ON library_items(media_type, added_at DESC, title)"
        )

    def _migrate_library_metadata_enrichment(self, conn: sqlite3.Connection) -> None:
        """Add full release/air dates, collections, status, networks, and companies.

        Explore "Recent Releases" and franchise shelves need true ISO dates and
        collection IDs — not just ``year``.  Columns are nullable so older rows
        stay honest until TMDB enrichment (sync or idle trickle) fills them.
        """
        cols = self._table_columns(conn, "library_items")
        new_columns = {
            "release_date": "TEXT",
            "first_air_date": "TEXT",
            "last_air_date": "TEXT",
            "tmdb_collection_id": "INTEGER",
            "collection_name": "TEXT DEFAULT ''",
            "status": "TEXT DEFAULT ''",
            "networks": "TEXT DEFAULT '[]'",
            "production_companies": "TEXT DEFAULT '[]'",
        }
        for name, typedef in new_columns.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE library_items ADD COLUMN {name} {typedef}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_release_date ON library_items(release_date)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_first_air_date ON library_items(first_air_date)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_library_collection "
            "ON library_items(tmdb_collection_id)"
        )

    def _migrate_people_credits(self, conn: sqlite3.Connection) -> None:
        """Normalize cast/crew into people + credits (Stage 1 data platform).

        JSON ``cast`` / ``directors`` on ``library_items`` remain dual-written for
        backward compatibility; person pages and shared-crew queries use these tables.
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS people (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tmdb_person_id INTEGER NOT NULL UNIQUE,
                name TEXT NOT NULL,
                profile_url TEXT DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_people_name ON people(name);

            CREATE TABLE IF NOT EXISTS credits (
                item_id INTEGER NOT NULL,
                person_id INTEGER NOT NULL,
                department TEXT NOT NULL DEFAULT '',
                job TEXT NOT NULL DEFAULT '',
                character TEXT NOT NULL DEFAULT '',
                billing_order INTEGER DEFAULT 0,
                PRIMARY KEY (item_id, person_id, department, job, character),
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE,
                FOREIGN KEY(person_id) REFERENCES people(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_credits_person ON credits(person_id);
            CREATE INDEX IF NOT EXISTS idx_credits_item ON credits(item_id);
            """
        )

    def _migrate_plot_text_columns(self, conn: sqlite3.Connection) -> None:
        """Layered plot text for embeddings (Stage 2): TMDB overview/tagline + optional LLM logline.

        ``summary`` remains the Plex/local blurb.  ``tmdb_overview`` and ``tagline`` are
        filled from TMDB during sync/trickle.  ``llm_logline`` stays empty unless an LLM
        is configured and the optional idle task runs — never invent plot text.
        """
        cols = self._table_columns(conn, "library_items")
        for name, typedef in {
            "tmdb_overview": "TEXT DEFAULT ''",
            "tagline": "TEXT DEFAULT ''",
            "llm_logline": "TEXT DEFAULT ''",
        }.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE library_items ADD COLUMN {name} {typedef}")

    def _migrate_long_synopsis_columns(self, conn: sqlite3.Connection) -> None:
        """Optional longer plot text from Wikipedia/OMDb (never overwrites Plex/TMDB).

        Written only by ``long_synopsis_enrichment`` via ``set_long_synopsis``.
        Not part of library upsert — sync cannot clobber or invent these fields.
        """
        cols = self._table_columns(conn, "library_items")
        for name, typedef in {
            "long_synopsis": "TEXT DEFAULT ''",
            "synopsis_source": "TEXT DEFAULT ''",
        }.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE library_items ADD COLUMN {name} {typedef}")

    def _migrate_embeddings_model(self, conn: sqlite3.Connection) -> None:
        """Record which embedding model produced each vector (hygiene for rebuilds)."""
        cols = self._table_columns(conn, "embeddings")
        if "embedding_model" not in cols:
            conn.execute("ALTER TABLE embeddings ADD COLUMN embedding_model TEXT DEFAULT ''")

    def _migrate_item_neighbors(self, conn: sqlite3.Connection) -> None:
        """Cached plot neighbors + surprise scores (Stage 3).

        Idle ``plot_neighbors`` fills this via exact cosine (+ surprise). Optional
        sqlite-vec ANN may prefilter candidates before scoring when the extension
        is installed; this table stays the read cache either way.
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS item_neighbors (
                item_id INTEGER NOT NULL,
                neighbor_id INTEGER NOT NULL,
                score REAL NOT NULL DEFAULT 0,
                surprise_score REAL NOT NULL DEFAULT 0,
                PRIMARY KEY (item_id, neighbor_id),
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE,
                FOREIGN KEY(neighbor_id) REFERENCES library_items(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_neighbors_item_score
                ON item_neighbors(item_id, score DESC);
            CREATE INDEX IF NOT EXISTS idx_neighbors_item_surprise
                ON item_neighbors(item_id, surprise_score DESC);
            """
        )

    def _migrate_ephemeral_plex_collections(self, conn: sqlite3.Connection) -> None:
        """Agent / movie-night Plex collections tagged for TTL garbage collection."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ephemeral_plex_collections (
                plex_rating_key TEXT PRIMARY KEY,
                section_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                media_type TEXT NOT NULL DEFAULT 'movie',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                created_by_user_id TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_ephemeral_collections_expires
                ON ephemeral_plex_collections(expires_at);
            """
        )

    def _migrate_title_relations(self, conn: sqlite3.Connection) -> None:
        """Theme / franchise / crew relation graph (Stage 4 v1).

        Collection edges are built from ``tmdb_collection_id`` without an LLM.
        Optional mirrors: ``neighbor`` (from item_neighbors), ``shared_crew``,
        ``directed_by`` / ``written_by`` (solo auteur).
        Optional LLM themes write ``relation='llm_theme'`` or ``facet_type='theme'``.
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS title_relations (
                from_id INTEGER NOT NULL,
                to_id INTEGER NOT NULL,
                relation TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0,
                source TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (from_id, to_id, relation),
                FOREIGN KEY(from_id) REFERENCES library_items(id) ON DELETE CASCADE,
                FOREIGN KEY(to_id) REFERENCES library_items(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_title_relations_from
                ON title_relations(from_id, relation);
            CREATE INDEX IF NOT EXISTS idx_title_relations_to
                ON title_relations(to_id, relation);
            CREATE INDEX IF NOT EXISTS idx_title_relations_type
                ON title_relations(relation);
            """
        )

    def _migrate_library_intelligence(self, conn: sqlite3.Connection) -> None:
        cols = self._table_columns(conn, "library_items")
        new_columns = {
            "runtime_minutes": "INTEGER",
            "content_rating": "TEXT DEFAULT ''",
            "vote_average": "REAL",
            "original_language": "TEXT DEFAULT ''",
            "countries": "TEXT DEFAULT '[]'",
            "season_count": "INTEGER",
            "leaf_count": "INTEGER",
            "viewed_leaf_count": "INTEGER",
            "unwatched_episode_count": "INTEGER DEFAULT 0",
            "total_episode_count": "INTEGER DEFAULT 0",
            "last_episode_watched_at": "INTEGER",
            "last_episode_sync_at": "REAL",
            "added_at": "INTEGER",
        }
        for name, typedef in new_columns.items():
            if name not in cols:
                conn.execute(f"ALTER TABLE library_items ADD COLUMN {name} {typedef}")

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS library_facets (
                item_id INTEGER NOT NULL,
                facet_type TEXT NOT NULL,
                facet_value TEXT NOT NULL,
                FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_facets_lookup ON library_facets(facet_type, facet_value);
            CREATE INDEX IF NOT EXISTS idx_facets_item ON library_facets(item_id);

            CREATE TABLE IF NOT EXISTS library_episodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                show_item_id INTEGER NOT NULL,
                rating_key TEXT UNIQUE,
                season_number INTEGER,
                episode_number INTEGER,
                title TEXT,
                runtime_minutes INTEGER,
                view_count INTEGER DEFAULT 0,
                last_viewed_at INTEGER,
                file_size INTEGER DEFAULT 0,
                aired_at TEXT,
                summary TEXT NOT NULL DEFAULT '',
                thumb_url TEXT NOT NULL DEFAULT '',
                markers_json TEXT NOT NULL DEFAULT '',
                season_rating_key TEXT NOT NULL DEFAULT '',
                FOREIGN KEY(show_item_id) REFERENCES library_items(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_episodes_show ON library_episodes(show_item_id);
            CREATE INDEX IF NOT EXISTS idx_episodes_unwatched ON library_episodes(show_item_id, view_count);
            CREATE INDEX IF NOT EXISTS idx_episodes_season_rating_key ON library_episodes(season_rating_key);

            CREATE VIRTUAL TABLE IF NOT EXISTS library_fts USING fts5(
                item_id UNINDEXED,
                title,
                summary,
                cast_text,
                directors_text,
                keywords_text,
                tokenize='porter'
            );
            """
        )

    def _migrate_persona_columns(self, conn: sqlite3.Connection) -> None:
        cols = self._table_columns(conn, "curator_persona_metrics")
        if "persona_identity" not in cols:
            conn.execute(
                "ALTER TABLE curator_persona_metrics ADD COLUMN persona_identity TEXT DEFAULT ''"
            )
        if "persona_preset_id" not in cols:
            conn.execute(
                "ALTER TABLE curator_persona_metrics ADD COLUMN persona_preset_id TEXT"
            )
        if "persona_prompt_override" not in cols:
            conn.execute(
                "ALTER TABLE curator_persona_metrics ADD COLUMN persona_prompt_override TEXT"
            )

    def _migrate_multi_user_columns(self, conn: sqlite3.Connection) -> None:
        session_cols = self._table_columns(conn, "chat_sessions")
        if "user_id" not in session_cols:
            conn.execute("ALTER TABLE chat_sessions ADD COLUMN user_id TEXT REFERENCES users(id)")
        pending_cols = self._table_columns(conn, "pending_actions")
        if "user_id" not in pending_cols:
            conn.execute("ALTER TABLE pending_actions ADD COLUMN user_id TEXT")
        review_cols = self._table_columns(conn, "user_title_reviews")
        if review_cols and "user_id" not in review_cols:
            conn.execute("ALTER TABLE user_title_reviews ADD COLUMN user_id TEXT")
        pref_cols = self._table_columns(conn, "preference_facts")
        if pref_cols and "user_id" not in pref_cols:
            conn.execute("ALTER TABLE preference_facts ADD COLUMN user_id TEXT")
        user_cols = self._table_columns(conn, "users")
        if user_cols and "preferred_name" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN preferred_name TEXT")
        if user_cols and "disabled" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0")
        if user_cols:
            for name, typedef in {
                "watchlist_sync_enabled": "INTEGER NOT NULL DEFAULT 1",
                "watchlist_pull_on_login": "INTEGER NOT NULL DEFAULT 1",
                "watchlist_push_on_pin": "INTEGER NOT NULL DEFAULT 1",
                "watchlist_last_synced_at": "REAL",
                "watchlist_last_pull_total": "INTEGER",
                "watchlist_last_pull_added": "INTEGER",
                "watchlist_last_pull_updated": "INTEGER",
                "watchlist_last_pull_unresolved": "INTEGER",
            }.items():
                if name not in user_cols:
                    conn.execute(f"ALTER TABLE users ADD COLUMN {name} {typedef}")
        pin_cols = self._table_columns(conn, "watchlist_pins")
        if pin_cols and "plex_rating_key" not in pin_cols:
            conn.execute("ALTER TABLE watchlist_pins ADD COLUMN plex_rating_key TEXT")
        if user_cols:
            for name, typedef in {
                "password_hash": "TEXT",
                "auth_method": "TEXT DEFAULT 'plex'",
            }.items():
                if name not in user_cols:
                    conn.execute(f"ALTER TABLE users ADD COLUMN {name} {typedef}")

    def _migrate_curated_lists(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS curated_lists (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_curated_lists_user ON curated_lists(user_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_curated_lists_name ON curated_lists(
                COALESCE(user_id, ''),
                name
            );

            CREATE TABLE IF NOT EXISTS curated_list_items (
                id TEXT PRIMARY KEY,
                list_id TEXT NOT NULL,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                library_item_id INTEGER,
                position INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                FOREIGN KEY (list_id) REFERENCES curated_lists(id) ON DELETE CASCADE,
                FOREIGN KEY (library_item_id) REFERENCES library_items(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_curated_list_items_list ON curated_list_items(list_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_curated_list_items_identity ON curated_list_items(
                list_id,
                media_type,
                COALESCE(tmdb_id, -1),
                COALESCE(tvdb_id, -1)
            );
            """
        )
        cols = self._table_columns(conn, "curated_lists")
        if "list_kind" not in cols:
            conn.execute(
                "ALTER TABLE curated_lists ADD COLUMN list_kind TEXT NOT NULL DEFAULT 'list'"
            )
        conn.execute(
            "UPDATE curated_lists SET list_kind = 'list' "
            "WHERE list_kind IS NULL OR list_kind NOT IN ('list', 'playlist', 'course')"
        )
        # Collections/courses (M4): owner can publish a list to household members and
        # sequence it as an ordered "course" with a note per step.
        if "visibility" not in cols:
            conn.execute(
                "ALTER TABLE curated_lists ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'"
            )
        if "published_at" not in cols:
            conn.execute("ALTER TABLE curated_lists ADD COLUMN published_at REAL")
        conn.execute(
            "UPDATE curated_lists SET visibility = 'private' "
            "WHERE visibility IS NULL OR visibility NOT IN ('private', 'published')"
        )
        item_cols = self._table_columns(conn, "curated_list_items")
        if "note" not in item_cols:
            conn.execute("ALTER TABLE curated_list_items ADD COLUMN note TEXT NOT NULL DEFAULT ''")

    def _migrate_grooming_action_log(self, conn: sqlite3.Connection) -> None:
        """Reversible action log for destructive bulk grooming (M4 safe undo)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS grooming_action_log (
                id TEXT PRIMARY KEY,
                action_type TEXT NOT NULL,
                actor_user_id TEXT,
                summary TEXT NOT NULL DEFAULT '',
                item_count INTEGER NOT NULL DEFAULT 0,
                snapshot_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                undone_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_grooming_action_log_created
            ON grooming_action_log(created_at DESC);
            """
        )

    def _migrate_weekly_digests(self, conn: sqlite3.Connection) -> None:
        """Weekly library digest snapshots (M4 in-app digest)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS weekly_digests (
                id TEXT PRIMARY KEY,
                week_start REAL NOT NULL,
                generated_at REAL NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_weekly_digests_week_start
            ON weekly_digests(week_start);
            CREATE INDEX IF NOT EXISTS idx_weekly_digests_generated
            ON weekly_digests(generated_at DESC);
            """
        )

    def _migrate_media_issues(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS media_issues (
                id TEXT PRIMARY KEY,
                reporter_user_id TEXT,
                rating_key TEXT,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'show')),
                title TEXT NOT NULL,
                code TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'approved', 'repairing', 'resolved', 'rejected')),
                repair_action TEXT NOT NULL DEFAULT '',
                repair_log TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                resolved_at REAL,
                FOREIGN KEY (reporter_user_id) REFERENCES users(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_media_issues_status ON media_issues(status, updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_media_issues_reporter ON media_issues(reporter_user_id);
            """
        )

    def _migrate_embeddings_content_hash(self, conn: sqlite3.Connection) -> None:
        cols = self._table_columns(conn, "embeddings")
        if "content_hash" not in cols:
            conn.execute("ALTER TABLE embeddings ADD COLUMN content_hash TEXT")

    def _migrate_phase4_tables(self, conn: sqlite3.Connection) -> None:
        item_cols = self._table_columns(conn, "library_items")
        for name, typedef in {
            "view_offset_ms": "INTEGER",
            "duration_ms": "INTEGER",
            "plex_user_rating_stars": "INTEGER",
        }.items():
            if name not in item_cols:
                conn.execute(f"ALTER TABLE library_items ADD COLUMN {name} {typedef}")

        episode_cols = self._table_columns(conn, "library_episodes")
        for name, typedef in {
            "view_offset_ms": "INTEGER",
            "duration_ms": "INTEGER",
            "plex_user_rating_stars": "INTEGER",
            "added_at": "INTEGER",
        }.items():
            if name not in episode_cols:
                conn.execute(f"ALTER TABLE library_episodes ADD COLUMN {name} {typedef}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_episodes_added_at ON library_episodes(added_at)"
        )

        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_title_reviews (
                id TEXT PRIMARY KEY,
                rating_key TEXT,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                stars INTEGER CHECK (stars BETWEEN 1 AND 5),
                review_text TEXT DEFAULT '',
                review_tags TEXT DEFAULT '[]',
                prompted_by TEXT DEFAULT 'user',
                session_id TEXT,
                lens_id TEXT,
                plex_rating_synced INTEGER DEFAULT 0,
                plex_synced_at REAL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                user_id TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_reviews_rating_key ON user_title_reviews(rating_key);
            CREATE INDEX IF NOT EXISTS idx_reviews_tmdb ON user_title_reviews(tmdb_id, media_type);

            CREATE TABLE IF NOT EXISTS rating_prompt_queue (
                id TEXT PRIMARY KEY,
                rating_key TEXT NOT NULL,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                completion_pct REAL NOT NULL,
                detected_at REAL NOT NULL,
                prompted_at REAL,
                dismissed_at REAL,
                review_id TEXT,
                user_id TEXT NOT NULL,
                UNIQUE(user_id, rating_key)
            );
            -- Index creation deferred to _migrate_rating_prompt_user_scope: legacy
            -- DBs already have this table without user_id, so CREATE TABLE IF NOT
            -- EXISTS is a no-op and indexing user_id here would fail startup.

            CREATE TABLE IF NOT EXISTS arr_queued_titles (
                id TEXT PRIMARY KEY,
                media_type TEXT NOT NULL,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                title TEXT DEFAULT '',
                source TEXT NOT NULL,
                session_id TEXT,
                queued_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_arr_queued_tmdb ON arr_queued_titles(tmdb_id, media_type);
            CREATE INDEX IF NOT EXISTS idx_arr_queued_tvdb ON arr_queued_titles(tvdb_id, media_type);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_arr_queued_identity ON arr_queued_titles(
                media_type,
                COALESCE(tmdb_id, -1),
                COALESCE(tvdb_id, -1)
            );
            """
        )

    def _migrate_rating_prompt_user_scope(self, conn: sqlite3.Connection) -> None:
        """Scope rating nudges to a CuratorX user — never household-global progress.

        Legacy ``UNIQUE(rating_key)`` queues from the server ``PLEX_TOKEN`` were shown
        to every signed-in account as “you’re X% through…”. Rebuild with
        ``UNIQUE(user_id, rating_key)`` and discard unscoped rows.
        """
        cols = self._table_columns(conn, "rating_prompt_queue")
        if not cols:
            return
        if "user_id" in cols:
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_rating_prompt_user_key
                ON rating_prompt_queue(user_id, rating_key)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_rating_prompt_user
                ON rating_prompt_queue(user_id, dismissed_at, completion_pct)
                """
            )
            return

        conn.executescript(
            """
            DROP TABLE IF EXISTS rating_prompt_queue_v2;
            CREATE TABLE rating_prompt_queue_v2 (
                id TEXT PRIMARY KEY,
                rating_key TEXT NOT NULL,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                completion_pct REAL NOT NULL,
                detected_at REAL NOT NULL,
                prompted_at REAL,
                dismissed_at REAL,
                review_id TEXT,
                user_id TEXT NOT NULL,
                UNIQUE(user_id, rating_key)
            );
            DROP TABLE rating_prompt_queue;
            ALTER TABLE rating_prompt_queue_v2 RENAME TO rating_prompt_queue;
            CREATE INDEX IF NOT EXISTS idx_rating_prompt_user
                ON rating_prompt_queue(user_id, dismissed_at, completion_pct);
            """
        )

    def _migrate_context_tables(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS derived_contexts (
                context_hash TEXT PRIMARY KEY,
                inferred_label TEXT DEFAULT 'General Exploration',
                thematic_centroid_json TEXT,
                interaction_density INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                last_active_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS system_telemetry_stream (
                id TEXT PRIMARY KEY,
                media_node_id TEXT,
                associated_context_hash TEXT,
                event_class TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (associated_context_hash) REFERENCES derived_contexts(context_hash)
            );
            """
        )
        # integration_profiles view — prefer credential_marker (honest name); fall back
        # to legacy api_token_encrypted until migration 35 renames the column.
        cols = self._table_columns(conn, "service_integrations")
        marker_col = (
            "credential_marker"
            if "credential_marker" in cols
            else "api_token_encrypted"
        )
        conn.execute("DROP VIEW IF EXISTS integration_profiles")
        conn.execute(
            f"""
            CREATE VIEW integration_profiles AS
            SELECT
                service_name AS service_id,
                base_url AS endpoint_url,
                {marker_col} AS credential_encrypted,
                connection_status AS verification_state,
                last_tested_at AS synchronized_at
            FROM service_integrations
            """
        )
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS watchlist_pins (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                media_type TEXT NOT NULL,
                title TEXT NOT NULL,
                created_at REAL NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_watchlist_pins_user ON watchlist_pins(user_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_watchlist_pins_identity ON watchlist_pins(
                COALESCE(user_id, ''),
                media_type,
                COALESCE(tmdb_id, -1),
                COALESCE(tvdb_id, -1)
            );

            CREATE TABLE IF NOT EXISTS purge_dismissals (
                rating_key TEXT PRIMARY KEY,
                dismissed_at REAL NOT NULL
            );
            """
        )

    def _migrate_persona_templates(self, conn: sqlite3.Connection) -> None:
        """Create persona_templates table, add persona_id to threads, default_persona_id to users.

        This migration enables per-conversation persona selection:
        - persona_templates holds reusable persona configurations (builtin presets,
          shared templates created by the owner, private per-user templates).
        - chat_sessions.persona_id links each conversation to a specific persona.
        - users.default_persona_id lets each user set their preferred default.
        - Existing curator_persona_metrics slider values are migrated to a shared
          template so they aren't lost.
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS persona_templates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                nickname TEXT,
                visibility TEXT NOT NULL CHECK (visibility IN ('builtin', 'shared', 'private')),
                owner_user_id TEXT,
                val_bro_prof REAL DEFAULT 0.5,
                val_dipl_snark REAL DEFAULT 0.5,
                val_pass_auto REAL DEFAULT 0.5,
                val_depth REAL DEFAULT 0.5,
                val_obscurity REAL DEFAULT 0.5,
                val_verbosity REAL DEFAULT 0.5,
                val_formality REAL DEFAULT 0.5,
                system_prompt_override TEXT,
                accent_color TEXT,
                is_default INTEGER DEFAULT 0,
                created_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            """
        )
        session_cols = self._table_columns(conn, "chat_sessions")
        if "persona_id" not in session_cols:
            conn.execute("ALTER TABLE chat_sessions ADD COLUMN persona_id TEXT")
        user_cols = self._table_columns(conn, "users")
        if user_cols and "default_persona_id" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN default_persona_id TEXT")

        self._seed_builtin_persona_templates(conn)
        self._migrate_legacy_persona_to_template(conn)

    def _migrate_recommendations(self, conn: sqlite3.Connection) -> None:
        """Per-user UI font size + household title recommendations inbox."""
        user_cols = self._table_columns(conn, "users")
        if user_cols and "ui_font_size" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN ui_font_size TEXT NOT NULL DEFAULT 'medium'"
            )
        if user_cols and "ui_theme" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN ui_theme TEXT NOT NULL DEFAULT 'system'"
            )
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_recommendations (
                id TEXT PRIMARY KEY,
                from_user_id TEXT NOT NULL,
                to_user_id TEXT NOT NULL,
                media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'show')),
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                rating_key TEXT,
                title TEXT NOT NULL,
                year INTEGER,
                poster_url TEXT,
                message TEXT,
                created_at REAL NOT NULL,
                seen_at REAL,
                FOREIGN KEY (from_user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (to_user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_user_recommendations_to
                ON user_recommendations(to_user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_user_recommendations_unread
                ON user_recommendations(to_user_id, seen_at);
            """
        )

    def _migrate_notifications(self, conn: sqlite3.Connection) -> None:
        """Generalized notification inbox + per-user mail/channel prefs."""
        user_cols = self._table_columns(conn, "users")
        if user_cols:
            notify_cols = {
                "notification_email": "TEXT",
                "notify_channel_inbox": "INTEGER NOT NULL DEFAULT 1",
                "notify_channel_email": "INTEGER NOT NULL DEFAULT 0",
                "newsletter_opt_in": "INTEGER NOT NULL DEFAULT 0",
                "nudge_opt_in": "INTEGER NOT NULL DEFAULT 0",
                "notify_channel_apprise": "INTEGER NOT NULL DEFAULT 0",
                "apprise_urls": "TEXT",
            }
            for name, typedef in notify_cols.items():
                if name not in user_cols:
                    conn.execute(f"ALTER TABLE users ADD COLUMN {name} {typedef}")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_notifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (
                    kind IN (
                        'recommendation',
                        'arrival',
                        'access-request',
                        'digest',
                        'nudge',
                        'library-share'
                    )
                ),
                title TEXT NOT NULL,
                body TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}',
                media_type TEXT,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                rating_key TEXT,
                year INTEGER,
                poster_url TEXT,
                from_user_id TEXT,
                related_id TEXT,
                created_at REAL NOT NULL,
                seen_at REAL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (from_user_id) REFERENCES users(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_user_notifications_user
                ON user_notifications(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_user_notifications_unread
                ON user_notifications(user_id, seen_at);
            CREATE INDEX IF NOT EXISTS idx_user_notifications_related
                ON user_notifications(user_id, kind, related_id);
            """
        )

    def _migrate_notification_library_share_kind(self, conn: sqlite3.Connection) -> None:
        """Widen user_notifications.kind CHECK to allow library-share (SQLite rebuild)."""
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='user_notifications'"
        ).fetchone()
        ddl = str(row["sql"] or "") if row else ""
        if "library-share" in ddl:
            return
        if not ddl:
            # Fresh installs get the widened CHECK from _migrate_notifications CREATE.
            return
        conn.executescript(
            """
            CREATE TABLE user_notifications_v2 (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (
                    kind IN (
                        'recommendation',
                        'arrival',
                        'access-request',
                        'digest',
                        'nudge',
                        'library-share'
                    )
                ),
                title TEXT NOT NULL,
                body TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}',
                media_type TEXT,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                rating_key TEXT,
                year INTEGER,
                poster_url TEXT,
                from_user_id TEXT,
                related_id TEXT,
                created_at REAL NOT NULL,
                seen_at REAL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (from_user_id) REFERENCES users(id) ON DELETE SET NULL
            );
            INSERT INTO user_notifications_v2 (
                id, user_id, kind, title, body, payload_json,
                media_type, tmdb_id, tvdb_id, rating_key, year, poster_url,
                from_user_id, related_id, created_at, seen_at
            )
            SELECT
                id, user_id, kind, title, body, payload_json,
                media_type, tmdb_id, tvdb_id, rating_key, year, poster_url,
                from_user_id, related_id, created_at, seen_at
            FROM user_notifications;
            DROP TABLE user_notifications;
            ALTER TABLE user_notifications_v2 RENAME TO user_notifications;
            CREATE INDEX IF NOT EXISTS idx_user_notifications_user
                ON user_notifications(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_user_notifications_unread
                ON user_notifications(user_id, seen_at);
            CREATE INDEX IF NOT EXISTS idx_user_notifications_related
                ON user_notifications(user_id, kind, related_id);
            """
        )

    def _migrate_taste_engagement(self, conn: sqlite3.Connection) -> None:
        """Member taste overrides, weekly rails, and engagement substrate (P3c)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_taste_profile (
                user_id TEXT NOT NULL,
                cluster_tag TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 0.5,
                explicit_lock INTEGER NOT NULL DEFAULT 0,
                last_updated REAL NOT NULL,
                PRIMARY KEY (user_id, cluster_tag),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_user_taste_profile_user
                ON user_taste_profile(user_id, weight DESC);

            CREATE TABLE IF NOT EXISTS user_weekly_rails (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                week_bucket INTEGER NOT NULL,
                title TEXT NOT NULL,
                voice_line TEXT,
                items_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                UNIQUE (user_id, week_bucket),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_user_weekly_rails_user
                ON user_weekly_rails(user_id, week_bucket DESC);

            CREATE TABLE IF NOT EXISTS engagement_badges (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                criteria_json TEXT NOT NULL DEFAULT '{}',
                youth_safe INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_badges (
                user_id TEXT NOT NULL,
                badge_id TEXT NOT NULL,
                earned_at REAL NOT NULL,
                PRIMARY KEY (user_id, badge_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (badge_id) REFERENCES engagement_badges(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS user_streaks (
                user_id TEXT NOT NULL,
                streak_kind TEXT NOT NULL,
                current_count INTEGER NOT NULL DEFAULT 0,
                best_count INTEGER NOT NULL DEFAULT 0,
                last_event_at REAL,
                PRIMARY KEY (user_id, streak_kind),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS engagement_challenges (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                target_count INTEGER NOT NULL DEFAULT 5,
                youth_safe INTEGER NOT NULL DEFAULT 1,
                active INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_challenge_progress (
                user_id TEXT NOT NULL,
                challenge_id TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                completed_at REAL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (user_id, challenge_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (challenge_id) REFERENCES engagement_challenges(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS engagement_explainers (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                body_md TEXT NOT NULL DEFAULT '',
                related_tag TEXT,
                youth_safe INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_course_progress (
                user_id TEXT NOT NULL,
                list_id TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0,
                completed_at REAL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (user_id, list_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )
        self._seed_engagement_defaults(conn)

    def _seed_engagement_defaults(self, conn: sqlite3.Connection) -> None:
        """Insert default badges, challenges, and explainers (idempotent)."""
        import time as _time

        now = _time.time()
        badges = (
            (
                "badge-first-review",
                "first-review",
                "First review",
                "You rated a title — taste starts here.",
                '{"event":"review","min_count":1}',
                1,
            ),
            (
                "badge-rate-5",
                "rate-5",
                "Five stars of opinions",
                "Rated five titles. Your lens is sharpening.",
                '{"event":"review","min_count":5}',
                1,
            ),
            (
                "badge-genre-explorer",
                "genre-explorer",
                "Genre explorer",
                "Touched three different genres in reviews.",
                '{"event":"genre_diversity","min_count":3}',
                1,
            ),
            (
                "badge-course-starter",
                "course-starter",
                "Course starter",
                "Began a curated cinema course.",
                '{"event":"course_progress","min_count":1}',
                1,
            ),
            (
                "badge-family-picks",
                "family-picks",
                "Family picks starter",
                "Rated three age-friendly titles.",
                '{"event":"review","min_count":3}',
                1,
            ),
        )
        for badge_id, slug, name, description, criteria, youth_safe in badges:
            conn.execute(
                """
                INSERT OR IGNORE INTO engagement_badges (
                    id, slug, name, description, criteria_json, youth_safe, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (badge_id, slug, name, description, criteria, youth_safe, now),
            )
        challenges = (
            (
                "challenge-rate-3",
                "rate-3-films",
                "rate_n",
                "Rate 3 films",
                "Share stars on three titles you liked.",
                3,
                1,
            ),
            (
                "challenge-rate-5",
                "rate-5-films",
                "rate_n",
                "Rate 5 films",
                "Leave a star rating on five titles you have watched.",
                5,
                1,
            ),
            (
                "challenge-rate-10",
                "rate-10-films",
                "rate_n",
                "Rate 10 films",
                "A deeper pass — ten ratings to tune your taste profile.",
                10,
                0,
            ),
        )
        # Adult-only challenge: flip youth_safe if an older seed already inserted it.
        conn.execute(
            "UPDATE engagement_challenges SET youth_safe = 0 WHERE slug = 'rate-10-films'"
        )
        for challenge_id, slug, kind, title, description, target, youth_safe in challenges:
            conn.execute(
                """
                INSERT OR IGNORE INTO engagement_challenges (
                    id, slug, kind, title, description, target_count, youth_safe, active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (challenge_id, slug, kind, title, description, target, youth_safe, now),
            )
        explainers = (
            (
                "explainer-taste-weights",
                "taste-weights",
                "How taste weights work",
                (
                    "CuratorX learns cluster tags (genres, moods, eras) from your reviews "
                    "and chat feedback. **Locked** weights stay put when the scheduler "
                    "refreshes — unlock to let telemetry drift again."
                ),
                "taste",
                1,
            ),
            (
                "explainer-cinema-courses",
                "cinema-courses",
                "What is a cinema course?",
                (
                    "A **course** is a curated list your owner published in order, with a "
                    "short note on each step — like a film-school syllabus for your shelves."
                ),
                "course",
                1,
            ),
            (
                "explainer-weekly-rail",
                "weekly-for-you",
                "Your weekly For you rail",
                (
                    "Once a week CuratorX picks unwatched titles that match your taste "
                    "clusters and writes a short persona-voiced *why* for each pick."
                ),
                "rail",
                1,
            ),
            (
                "explainer-ask-curator",
                "ask-the-curator",
                "Ask the curator (Youth)",
                (
                    "You can ask for something fun to watch, a movie like one you loved, "
                    "or a gentle surprise. The curator only suggests titles that fit your "
                    "household's Youth rating rules."
                ),
                "youth",
                1,
            ),
            (
                "explainer-youth-ratings",
                "youth-content-ratings",
                "Why some titles stay hidden",
                (
                    "Youth mode hides titles without a content rating and anything above "
                    "the max rating your owner set — so Explore and Chat stay age-friendly."
                ),
                "youth",
                1,
            ),
        )
        for explainer_id, slug, title, body, tag, youth_safe in explainers:
            conn.execute(
                """
                INSERT OR IGNORE INTO engagement_explainers (
                    id, slug, title, body_md, related_tag, youth_safe, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (explainer_id, slug, title, body, tag, youth_safe, now),
            )

    def _migrate_access_requests(self, conn: sqlite3.Connection) -> None:
        """CuratorX-owned guest request-access queue (Delight Phase 4)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS access_requests (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                email TEXT,
                message TEXT,
                status TEXT NOT NULL CHECK (
                    status IN ('pending', 'approved', 'denied')
                ),
                created_at REAL NOT NULL,
                resolved_at REAL,
                resolved_by TEXT,
                created_user_id TEXT,
                FOREIGN KEY (resolved_by) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY (created_user_id) REFERENCES users(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_access_requests_status
                ON access_requests(status, created_at DESC);
            """
        )

    def _migrate_invites(self, conn: sqlite3.Connection) -> None:
        """Invite-only household join tokens (1.26)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS invites (
                id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at REAL NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('pending', 'redeemed', 'revoked')
                ),
                email TEXT,
                expected_plex_user_id TEXT,
                expected_oidc_sub TEXT,
                role TEXT NOT NULL CHECK (role IN ('member', 'guest')),
                is_youth INTEGER NOT NULL DEFAULT 0,
                allowed_methods TEXT NOT NULL DEFAULT '["plex","oidc","local"]',
                created_by TEXT,
                created_at REAL NOT NULL,
                redeemed_at REAL,
                redeemed_user_id TEXT,
                access_request_id TEXT,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY (redeemed_user_id) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY (access_request_id) REFERENCES access_requests(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_invites_status
                ON invites(status, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_invites_token_hash
                ON invites(token_hash);
            """
        )

    def _migrate_saved_library(self, conn: sqlite3.Connection) -> None:
        """Saved curator responses, private to the user who saved them."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS saved_library_pages (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                name TEXT NOT NULL,
                source_session_id TEXT,
                source_message_id TEXT,
                persona_id TEXT,
                summary TEXT,
                searchable_text TEXT NOT NULL DEFAULT '',
                content_json TEXT NOT NULL,
                created_at REAL NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_saved_library_pages_user_created
                ON saved_library_pages(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_saved_library_pages_user_name
                ON saved_library_pages(user_id, name);
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(saved_library_pages)").fetchall()}
        if "persona_id" not in columns:
            conn.execute("ALTER TABLE saved_library_pages ADD COLUMN persona_id TEXT")
        if "summary" not in columns:
            conn.execute("ALTER TABLE saved_library_pages ADD COLUMN summary TEXT")

    def _seed_builtin_persona_templates(self, conn: sqlite3.Connection) -> None:
        """Insert the 5 built-in persona presets into persona_templates if absent.

        Also repairs nickname (and name) on existing builtin rows — INSERT OR IGNORE
        alone would leave stale values after seed updates.
        """
        cols = self._table_columns(conn, "persona_templates")
        has_nickname = "nickname" in cols
        for seed in BUILTIN_PERSONA_SEEDS:
            nickname = str(seed.get("nickname") or "") or None
            if has_nickname:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO persona_templates (
                        id, name, nickname, visibility, owner_user_id,
                        val_bro_prof, val_dipl_snark, val_pass_auto,
                        val_depth, val_obscurity, val_verbosity, val_formality,
                        accent_color
                    ) VALUES (?, ?, ?, 'builtin', NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        seed["id"],
                        seed["name"],
                        nickname,
                        seed["val_bro_prof"],
                        seed["val_dipl_snark"],
                        seed["val_pass_auto"],
                        seed["val_depth"],
                        seed["val_obscurity"],
                        seed["val_verbosity"],
                        seed["val_formality"],
                        seed.get("accent_color"),
                    ),
                )
                conn.execute(
                    """
                    UPDATE persona_templates
                    SET name = ?, nickname = ?
                    WHERE id = ? AND visibility = 'builtin'
                    """,
                    (seed["name"], nickname, seed["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO persona_templates (
                        id, name, visibility, owner_user_id,
                        val_bro_prof, val_dipl_snark, val_pass_auto,
                        val_depth, val_obscurity, val_verbosity, val_formality,
                        accent_color
                    ) VALUES (?, ?, 'builtin', NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        seed["id"],
                        seed["name"],
                        seed["val_bro_prof"],
                        seed["val_dipl_snark"],
                        seed["val_pass_auto"],
                        seed["val_depth"],
                        seed["val_obscurity"],
                        seed["val_verbosity"],
                        seed["val_formality"],
                        seed.get("accent_color"),
                    ),
                )

    def _migrate_persona_nicknames(self, conn: sqlite3.Connection) -> None:
        """Add nickname column to persona_templates and backfill builtin seeds."""
        cols = self._table_columns(conn, "persona_templates")
        if not cols:
            return
        if "nickname" not in cols:
            conn.execute("ALTER TABLE persona_templates ADD COLUMN nickname TEXT")
        self._seed_builtin_persona_templates(conn)

    def _migrate_legacy_persona_to_template(self, conn: sqlite3.Connection) -> None:
        """Copy existing singleton persona metrics into a shared persona template.

        If the user has customized the server-wide persona (non-default slider
        values or a custom prompt override), those values are preserved as a
        shared template owned by the bootstrap user.
        """
        row = conn.execute(
            "SELECT * FROM curator_persona_metrics WHERE metric_id = ?",
            (DEFAULT_PERSONA_ID,),
        ).fetchone()
        if row is None:
            return
        bro = float(row["val_bro_prof"])
        snark = float(row["val_dipl_snark"])
        auto = float(row["val_pass_auto"])
        override = row["persona_prompt_override"] if "persona_prompt_override" in row.keys() else None
        is_default = bro == 0.5 and snark == 0.5 and auto == 0.5 and not override
        if is_default:
            return
        migrated_id = "migrated-persona"
        existing = conn.execute(
            "SELECT id FROM persona_templates WHERE id = ?", (migrated_id,)
        ).fetchone()
        if existing:
            return
        name = str(row["curator_name"]) if "curator_name" in row.keys() else "Curator"
        # GRO-009: member-facing persona copy shows one curator speaking name.
        # A migration-artifact suffix like "Curator (migrated)" must never
        # leak into the persona picker — the shared template keeps the exact
        # name the owner already set for their curator.
        conn.execute(
            """
            INSERT INTO persona_templates (
                id, name, visibility, owner_user_id,
                val_bro_prof, val_dipl_snark, val_pass_auto,
                val_depth, val_obscurity, val_verbosity, val_formality,
                system_prompt_override, is_default
            ) VALUES (?, ?, 'shared', ?, ?, ?, ?, 0.5, 0.5, 0.5, 0.5, ?, 1)
            """,
            (migrated_id, name, BOOTSTRAP_OWNER_ID, bro, snark, auto, override),
        )

    def _migrate_acquisition_exclusions(self, conn: sqlite3.Connection) -> None:
        """Titles removed via full-remove / *arr exclusion stay blocked from re-add.

        The Radarr/Sonarr import exclusion only stops list syncs. Projectionist can still
        recommend and API-add the same TMDB/TVDB id once the library row is gone —
        this table is the local companion so acquisition tools honor the delete.
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS acquisition_exclusions (
                id TEXT PRIMARY KEY,
                media_type TEXT NOT NULL,
                tmdb_id INTEGER,
                tvdb_id INTEGER,
                title TEXT DEFAULT '',
                source TEXT NOT NULL DEFAULT 'full_remove',
                excluded_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_acquisition_exclusions_tmdb
                ON acquisition_exclusions(tmdb_id, media_type);
            CREATE INDEX IF NOT EXISTS idx_acquisition_exclusions_tvdb
                ON acquisition_exclusions(tvdb_id, media_type);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_acquisition_exclusions_identity
                ON acquisition_exclusions(
                    media_type,
                    COALESCE(tmdb_id, -1),
                    COALESCE(tvdb_id, -1)
                );
            """
        )

    def _migrate_llm_usage(self, conn: sqlite3.Connection) -> None:
        """Owner BI table for per-call LLM tokens / estimated cost."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS llm_usage (
                id TEXT PRIMARY KEY,
                created_at REAL NOT NULL,
                purpose TEXT NOT NULL,
                model TEXT NOT NULL DEFAULT '',
                provider TEXT NOT NULL DEFAULT '',
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                total_tokens INTEGER,
                latency_ms INTEGER,
                estimated_usd REAL,
                persona_id TEXT,
                session_id TEXT,
                user_id TEXT,
                meta_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_llm_usage_created ON llm_usage(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_llm_usage_purpose ON llm_usage(purpose, created_at);
            CREATE INDEX IF NOT EXISTS idx_llm_usage_model ON llm_usage(model, created_at);
            CREATE INDEX IF NOT EXISTS idx_llm_usage_persona ON llm_usage(persona_id, created_at);
            """
        )

    def _migrate_closed_loop_augmentation(self, conn: sqlite3.Connection) -> None:
        """Unified closed-loop tables: telemetry_events + staged_augmentations.

        Distinct from interaction stream ``system_telemetry_stream``. Used by
        BaseAugmentationTask observe → stage → promote (SPEC-2026-AUG-001).
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS telemetry_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                priority_tier TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_key TEXT NOT NULL,
                payload_json TEXT,
                hit_count INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_event_entity UNIQUE (event_type, entity_type, entity_key)
            );
            CREATE INDEX IF NOT EXISTS idx_telemetry_priority
                ON telemetry_events(priority_tier, hit_count DESC);
            CREATE INDEX IF NOT EXISTS idx_telemetry_updated
                ON telemetry_events(updated_at DESC);

            CREATE TABLE IF NOT EXISTS staged_augmentations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_name TEXT NOT NULL,
                priority_tier TEXT NOT NULL,
                target_entity_type TEXT NOT NULL,
                target_entity_id TEXT NOT NULL,
                candidate_data_json TEXT NOT NULL,
                confidence_score REAL NOT NULL,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_staged_status_conf
                ON staged_augmentations(status, confidence_score DESC);
            """
        )

    def _migrate_watch_event_ledger(self, conn: sqlite3.Connection) -> None:
        """Append-only watch events + ingest cursors + source identity map."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS watch_ingest_cursors (
                source TEXT NOT NULL,
                server_machine_id TEXT NOT NULL,
                cursor_value TEXT,
                high_watermark_ms INTEGER,
                last_success_at REAL,
                last_error_at REAL,
                last_error TEXT,
                updated_at REAL NOT NULL,
                PRIMARY KEY (source, server_machine_id)
            );

            CREATE TABLE IF NOT EXISTS watch_source_identities (
                source TEXT NOT NULL,
                server_machine_id TEXT NOT NULL,
                source_user_key TEXT NOT NULL,
                user_id TEXT,
                display_name TEXT,
                mapping_method TEXT NOT NULL DEFAULT 'unmapped',
                first_seen_at REAL NOT NULL,
                last_seen_at REAL NOT NULL,
                PRIMARY KEY (source, server_machine_id, source_user_key),
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS watch_events (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                source_event_id TEXT,
                source_event_kind TEXT NOT NULL,
                server_machine_id TEXT NOT NULL,
                source_user_key TEXT NOT NULL,
                user_id TEXT,
                rating_key TEXT NOT NULL,
                parent_rating_key TEXT,
                media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'episode')),
                occurred_at_ms INTEGER NOT NULL,
                client_key TEXT,
                session_key TEXT,
                progress_ms INTEGER,
                duration_ms INTEGER,
                completion_pct REAL,
                terminal INTEGER NOT NULL DEFAULT 0,
                manual INTEGER NOT NULL DEFAULT 0,
                payload_hash TEXT NOT NULL,
                duplicate_of_event_id TEXT,
                ingested_at REAL NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY(duplicate_of_event_id) REFERENCES watch_events(id) ON DELETE SET NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_watch_events_source_id
                ON watch_events(source, server_machine_id, source_event_id)
                WHERE source_event_id IS NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS idx_watch_events_fingerprint
                ON watch_events(source, server_machine_id, payload_hash);
            CREATE INDEX IF NOT EXISTS idx_watch_events_correlation
                ON watch_events(source_user_key, rating_key, occurred_at_ms);
            CREATE INDEX IF NOT EXISTS idx_watch_events_user_time
                ON watch_events(user_id, occurred_at_ms DESC);
            """
        )

    def _migrate_watch_sessions_completions(self, conn: sqlite3.Connection) -> None:
        """Derived logical sessions and accepted completions."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS watch_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT,
                source_user_key TEXT NOT NULL,
                rating_key TEXT NOT NULL,
                parent_rating_key TEXT,
                media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'episode')),
                started_at_ms INTEGER NOT NULL,
                ended_at_ms INTEGER,
                start_progress_ms INTEGER,
                max_progress_ms INTEGER,
                duration_ms INTEGER,
                first_event_id TEXT NOT NULL,
                last_event_id TEXT NOT NULL,
                primary_client_key TEXT,
                client_count INTEGER NOT NULL DEFAULT 1,
                event_count INTEGER NOT NULL DEFAULT 1,
                terminal_reason TEXT,
                algorithm_version INTEGER NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY(first_event_id) REFERENCES watch_events(id),
                FOREIGN KEY(last_event_id) REFERENCES watch_events(id)
            );
            CREATE INDEX IF NOT EXISTS idx_watch_sessions_user_title
                ON watch_sessions(user_id, rating_key, started_at_ms DESC);

            CREATE TABLE IF NOT EXISTS watch_session_events (
                session_id TEXT NOT NULL,
                event_id TEXT NOT NULL UNIQUE,
                ordinal INTEGER NOT NULL,
                PRIMARY KEY(session_id, event_id),
                FOREIGN KEY(session_id) REFERENCES watch_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY(event_id) REFERENCES watch_events(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS watch_completions (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL UNIQUE,
                user_id TEXT,
                rating_key TEXT NOT NULL,
                parent_rating_key TEXT,
                media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'episode')),
                completed_at_ms INTEGER NOT NULL,
                confidence TEXT NOT NULL CHECK (
                    confidence IN ('certain', 'likely', 'plex_event_only')
                ),
                basis TEXT NOT NULL,
                threshold_pct REAL,
                evidence_event_id TEXT NOT NULL,
                superseded_by_completion_id TEXT,
                algorithm_version INTEGER NOT NULL,
                created_at REAL NOT NULL,
                FOREIGN KEY(session_id) REFERENCES watch_sessions(id) ON DELETE CASCADE,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY(evidence_event_id) REFERENCES watch_events(id),
                FOREIGN KEY(superseded_by_completion_id) REFERENCES watch_completions(id)
            );
            CREATE INDEX IF NOT EXISTS idx_watch_completions_user_title
                ON watch_completions(user_id, rating_key, completed_at_ms DESC);
            CREATE INDEX IF NOT EXISTS idx_watch_completions_user_time
                ON watch_completions(user_id, completed_at_ms DESC);
            """
        )

    def _migrate_year_in_review(self, conn: sqlite3.Connection) -> None:
        """Year in Review snapshots, opt-in pref, and notification kind."""
        user_cols = self._table_columns(conn, "users")
        if "year_in_review_opt_in" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN year_in_review_opt_in INTEGER NOT NULL DEFAULT 0"
            )
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS year_in_review_snapshots (
                user_id TEXT NOT NULL,
                year INTEGER NOT NULL,
                schema_version INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('ready', 'tease', 'empty', 'error')),
                reel_json TEXT NOT NULL,
                generated_at REAL NOT NULL,
                notified_at REAL,
                PRIMARY KEY (user_id, year),
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_yir_snapshots_year
                ON year_in_review_snapshots(year, status);
            """
        )
        # Widen notification kind CHECK for year-in-review.
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='user_notifications'"
        ).fetchone()
        ddl = str(row["sql"] or "") if row else ""
        if ddl and "year-in-review" not in ddl:
            conn.executescript(
                """
                CREATE TABLE user_notifications_v3 (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (
                        kind IN (
                            'recommendation',
                            'arrival',
                            'access-request',
                            'digest',
                            'nudge',
                            'library-share',
                            'year-in-review'
                        )
                    ),
                    title TEXT NOT NULL,
                    body TEXT,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    media_type TEXT,
                    tmdb_id INTEGER,
                    tvdb_id INTEGER,
                    rating_key TEXT,
                    year INTEGER,
                    poster_url TEXT,
                    from_user_id TEXT,
                    related_id TEXT,
                    created_at REAL NOT NULL,
                    seen_at REAL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (from_user_id) REFERENCES users(id) ON DELETE SET NULL
                );
                INSERT INTO user_notifications_v3 (
                    id, user_id, kind, title, body, payload_json,
                    media_type, tmdb_id, tvdb_id, rating_key, year, poster_url,
                    from_user_id, related_id, created_at, seen_at
                )
                SELECT
                    id, user_id, kind, title, body, payload_json,
                    media_type, tmdb_id, tvdb_id, rating_key, year, poster_url,
                    from_user_id, related_id, created_at, seen_at
                FROM user_notifications;
                DROP TABLE user_notifications;
                ALTER TABLE user_notifications_v3 RENAME TO user_notifications;
                CREATE INDEX IF NOT EXISTS idx_user_notifications_user
                    ON user_notifications(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_user_notifications_unread
                    ON user_notifications(user_id, seen_at);
                CREATE INDEX IF NOT EXISTS idx_user_notifications_related
                    ON user_notifications(user_id, kind, related_id);
                """
            )

    def _migrate_holiday_calendar(self, conn: sqlite3.Connection) -> None:
        """Owner-editable holiday calendar + seasonal rail curation (Phase B1/B1b/B2)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS holiday_observances (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'fixed',
                month INTEGER,
                day INTEGER,
                movable_rule TEXT,
                pre_shoulder_days INTEGER NOT NULL DEFAULT 7,
                post_shoulder_days INTEGER NOT NULL DEFAULT 7,
                search_terms_json TEXT NOT NULL DEFAULT '[]',
                enabled INTEGER NOT NULL DEFAULT 1,
                is_builtin INTEGER NOT NULL DEFAULT 0,
                schedule_publish INTEGER NOT NULL DEFAULT 1,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_holiday_observances_enabled
                ON holiday_observances(enabled, sort_order);

            CREATE TABLE IF NOT EXISTS holiday_rail_titles (
                scope_id TEXT NOT NULL,
                library_item_id INTEGER NOT NULL,
                curation TEXT NOT NULL,
                pin_position INTEGER,
                curator_note TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                PRIMARY KEY (scope_id, library_item_id)
            );
            CREATE INDEX IF NOT EXISTS idx_holiday_rail_titles_scope
                ON holiday_rail_titles(scope_id, curation, pin_position);

            CREATE TABLE IF NOT EXISTS holiday_rail_shelf_mode (
                scope_id TEXT PRIMARY KEY,
                replaces_matches INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS seasonal_rail_snapshots (
                snapshot_date TEXT PRIMARY KEY,
                scope_id TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL DEFAULT '',
                items_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL
            );
            """
        )
        # Seed builtins on migrate so Explore reads the store immediately.
        from projectionist.library.holidays import DEFAULT_OBSERVANCES
        import json
        import time as _time

        now = _time.time()
        for index, seed in enumerate(DEFAULT_OBSERVANCES):
            conn.execute(
                """
                INSERT OR IGNORE INTO holiday_observances (
                    id, name, kind, month, day, movable_rule,
                    pre_shoulder_days, post_shoulder_days, search_terms_json,
                    enabled, is_builtin, schedule_publish, sort_order,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?)
                """,
                (
                    seed["id"],
                    seed["name"],
                    seed["kind"],
                    seed.get("month"),
                    seed.get("day"),
                    seed.get("movable_rule"),
                    int(seed["pre_shoulder_days"]),
                    int(seed["post_shoulder_days"]),
                    json.dumps(list(seed["search_terms"])),
                    1 if seed.get("schedule_publish", True) else 0,
                    index,
                    now,
                    now,
                ),
            )

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            INSERT OR IGNORE INTO curation_lenses (lens_id, lens_name, description)
            VALUES (?, 'General', 'Default curation lens for general conversation and discovery.')
            """,
            (DEFAULT_LENS_ID,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO derived_contexts (
                context_hash, inferred_label, thematic_centroid_json, interaction_density
            ) VALUES (?, 'General Exploration', NULL, 1)
            """,
            (DEFAULT_CONTEXT_HASH,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO curator_system_config (config_key, config_value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            """,
            (ACTIVE_CONTEXT_CONFIG_KEY, DEFAULT_CONTEXT_HASH),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO curator_persona_metrics (
                metric_id, curator_name, val_bro_prof, val_dipl_snark, val_pass_auto
            ) VALUES (?, 'Curator', 0.5, 0.5, 0.5)
            """,
            (DEFAULT_PERSONA_ID,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO curator_system_config (config_key, config_value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            """,
            (ACTIVE_LENS_CONFIG_KEY, DEFAULT_LENS_ID),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO curator_system_config (config_key, config_value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            """,
            (CURATOR_NAME_CONFIG_KEY, "Curator"),
        )
        self.ensure_bootstrap_owner(conn)

    def ensure_bootstrap_owner(self, conn: Optional[sqlite3.Connection] = None) -> None:
        """Ensure the bootstrap owner row exists.

        When ``conn`` is omitted this opens a managed connection (one-level
        re-entry into the ``conn``-provided path — not unbounded recursion).
        After the owner is known to exist, subsequent no-arg calls are no-ops.
        """
        if conn is None and self._bootstrap_owner_ready:
            return

        def _ensure(active: sqlite3.Connection) -> None:
            existing = active.execute(
                "SELECT 1 AS ok FROM users WHERE id = ? LIMIT 1",
                (BOOTSTRAP_OWNER_ID,),
            ).fetchone()
            if existing is not None:
                return
            now = time.time()
            active.execute(
                """
                INSERT OR IGNORE INTO users (id, display_name, email, role, created_at)
                VALUES (?, 'Owner', NULL, 'owner', ?)
                """,
                (BOOTSTRAP_OWNER_ID, now),
            )

        if conn is not None:
            _ensure(conn)
            self._bootstrap_owner_ready = True
            return

        def _managed() -> None:
            with self.connect() as managed:
                _ensure(managed)

        self.run_write(_managed, label="ensure_bootstrap_owner")
        self._bootstrap_owner_ready = True

    def _migrate_drop_guest_role(self, conn: sqlite3.Connection) -> None:
        """Map legacy role=guest to member (youth flag unchanged)."""
        user_cols = self._table_columns(conn, "users")
        if "role" in user_cols:
            conn.execute("UPDATE users SET role = 'member' WHERE role = 'guest'")
        invite_cols = self._table_columns(conn, "invites")
        if "role" in invite_cols:
            conn.execute("UPDATE invites SET role = 'member' WHERE role = 'guest'")

    def _migrate_user_default_page(self, conn: sqlite3.Connection) -> None:
        """Per-user default landing page preference (BD-5)."""
        user_cols = self._table_columns(conn, "users")
        if "default_page" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN default_page TEXT NOT NULL DEFAULT 'auto'"
            )

    def _migrate_explore_default_home(self, conn: sqlite3.Connection) -> None:
        """EXP-013: Explore is the product default home; rewrite legacy auto → explore.

        SQLite cannot cheaply change the column DEFAULT from migration 59
        (``DEFAULT 'auto'``). New inserts that omit the column may still land as
        ``auto``; read/write paths coerce ``auto`` to ``explore``.
        """
        user_cols = self._table_columns(conn, "users")
        if "default_page" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN default_page TEXT NOT NULL DEFAULT 'explore'"
            )
            return
        conn.execute(
            """
            UPDATE users
            SET default_page = 'explore'
            WHERE lower(trim(default_page)) = 'auto'
            """
        )

    def _migrate_session_revocation(self, conn: sqlite3.Connection) -> None:
        """Session epoch + jti denylist so logout / password rotate invalidate cookies."""
        user_cols = self._table_columns(conn, "users")
        if "session_epoch" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN session_epoch INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS session_revocations (
                jti_hash TEXT PRIMARY KEY,
                expires_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_session_revocations_expires
            ON session_revocations(expires_at)
            """
        )

    def _migrate_weather_location(self, conn: sqlite3.Connection) -> None:
        """Per-user Weather Channel place (label + coordinates) on the profile."""
        user_cols = self._table_columns(conn, "users")
        if "weather_place" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN weather_place TEXT")
        if "weather_lat" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN weather_lat REAL")
        if "weather_lon" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN weather_lon REAL")

    def _migrate_knowledge_fetch_state(self, conn: sqlite3.Connection) -> None:
        """Per-title retry/backoff ledger for automatic knowledge retrieval.

        A missing plot/metadata/embedding is *work to do*, not an exception. The
        scheduled trickle tasks record failed attempts here so they can back off
        and only escalate to Admin → Library knowledge once retries are exhausted.
        """
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS knowledge_fetch_state (
                item_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_outcome TEXT NOT NULL DEFAULT '',
                last_detail TEXT,
                last_attempt_at REAL NOT NULL DEFAULT 0,
                next_retry_at REAL NOT NULL DEFAULT 0,
                exhausted INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (item_id, kind)
            );
            CREATE INDEX IF NOT EXISTS idx_knowledge_fetch_kind
                ON knowledge_fetch_state(kind, exhausted, next_retry_at);
            """
        )

    def _migrate_library_episodes_added_at(self, conn: sqlite3.Connection) -> None:
        """Ensure ``library_episodes.added_at`` exists on DBs that already ran phase4.

        1.37.11 added ``added_at`` to ``_migrate_phase4_tables`` after migration 10
        had already applied on long-lived installs, so Explore's fresh-episodes rail
        (and the whole ``/api/library/feeds/hub`` aggregate) 500'd with
        ``no such column: e.added_at``.
        """
        episode_cols = self._table_columns(conn, "library_episodes")
        if not episode_cols:
            return
        if "added_at" not in episode_cols:
            conn.execute("ALTER TABLE library_episodes ADD COLUMN added_at INTEGER")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_episodes_added_at ON library_episodes(added_at)"
        )

    def _migrate_holiday_rail_curator_notes(self, conn: sqlite3.Connection) -> None:
        """Staff-pick curator notes on seasonal shelf titles (Admin Live Channels)."""
        cols = self._table_columns(conn, "holiday_rail_titles")
        if not cols:
            return
        if "curator_note" not in cols:
            conn.execute(
                "ALTER TABLE holiday_rail_titles ADD COLUMN curator_note TEXT NOT NULL DEFAULT ''"
            )

    def _migrate_totp_secrets(self, conn: sqlite3.Connection) -> None:
        """Sign-in code secret and recovery-code hashes on the account (SEC-019)."""
        user_cols = self._table_columns(conn, "users")
        if "totp_secret" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN totp_secret TEXT")
        if "totp_pending_secret" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN totp_pending_secret TEXT")
        if "totp_confirmed" not in user_cols:
            conn.execute(
                "ALTER TABLE users ADD COLUMN totp_confirmed INTEGER NOT NULL DEFAULT 0"
            )
        if "totp_recovery_hashes" not in user_cols:
            conn.execute("ALTER TABLE users ADD COLUMN totp_recovery_hashes TEXT")

    def _migrate_owner_ops(self, conn: sqlite3.Connection) -> None:
        """Owner security audit trail + stewardship checklist marks (Phase 6)."""
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS security_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                event TEXT NOT NULL,
                actor_id TEXT,
                target_id TEXT,
                outcome TEXT NOT NULL DEFAULT 'ok',
                detail_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_security_audit_created
                ON security_audit_log(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_security_audit_event
                ON security_audit_log(event, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_security_audit_actor
                ON security_audit_log(actor_id);
            CREATE INDEX IF NOT EXISTS idx_security_audit_target
                ON security_audit_log(target_id);

            CREATE TABLE IF NOT EXISTS owner_checklist_marks (
                scope TEXT NOT NULL,
                item_id TEXT NOT NULL,
                period TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                updated_at REAL NOT NULL,
                updated_by TEXT,
                PRIMARY KEY (scope, item_id, period)
            );
            CREATE INDEX IF NOT EXISTS idx_telemetry_stream_class_ts
                ON system_telemetry_stream(event_class, timestamp);
            """
        )

    def _migrate_holiday_shelf_theme(self, conn: sqlite3.Connection) -> None:
        """Theme, role mix, and why-it-matched on a curated seasonal shelf."""
        title_cols = self._table_columns(conn, "holiday_rail_titles")
        if title_cols:
            if "shelf_role" not in title_cols:
                conn.execute(
                    "ALTER TABLE holiday_rail_titles ADD COLUMN shelf_role TEXT NOT NULL DEFAULT ''"
                )
            if "matched_because" not in title_cols:
                conn.execute(
                    "ALTER TABLE holiday_rail_titles ADD COLUMN matched_because TEXT NOT NULL DEFAULT ''"
                )
        mode_cols = self._table_columns(conn, "holiday_rail_shelf_mode")
        if not mode_cols:
            return
        if "theme" not in mode_cols:
            conn.execute(
                "ALTER TABLE holiday_rail_shelf_mode ADD COLUMN theme TEXT NOT NULL DEFAULT ''"
            )
        if "role_mix_json" not in mode_cols:
            conn.execute(
                "ALTER TABLE holiday_rail_shelf_mode ADD COLUMN role_mix_json TEXT NOT NULL DEFAULT ''"
            )

    def _migrate_holiday_rail_shelf_mode(self, conn: sqlite3.Connection) -> None:
        """Per-scope flag: a professor curate replaces the keyword dump."""
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS holiday_rail_shelf_mode (
                scope_id TEXT PRIMARY KEY,
                replaces_matches INTEGER NOT NULL DEFAULT 0
            )
            """
        )

