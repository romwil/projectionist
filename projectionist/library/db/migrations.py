"""Ordered SQLite schema migrations (Architecture A — M2).

Historical ``_migrate_*`` helpers remain the implementation bodies; this module
is the source of truth for *order* and *applied versions* via ``schema_version``.
New integrity steps (orphan cleanup, FK readiness, stub drops) land here as
numbered migrations rather than more ad-hoc boot calls.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import uuid
from typing import TYPE_CHECKING, Callable, List, Sequence, Tuple

from ._shared import SCHEMA

if TYPE_CHECKING:
    from ._schema import SchemaMigrationsMixin

logger = logging.getLogger(__name__)

MigrationFn = Callable[["SchemaMigrationsMixin", sqlite3.Connection], None]
Migration = Tuple[int, str, MigrationFn]


def _ensure_schema_version_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at REAL NOT NULL
        )
        """
    )


def _applied_versions(conn: sqlite3.Connection) -> set[int]:
    rows = conn.execute("SELECT version FROM schema_version").fetchall()
    return {int(row[0]) for row in rows}


def _record_version(conn: sqlite3.Connection, version: int, name: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO schema_version (version, name, applied_at)
        VALUES (?, ?, ?)
        """,
        (version, name, time.time()),
    )


def _cleanup_fk_orphans(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Delete rows that would violate declared FOREIGN KEY clauses (M1 audit)."""
    del db
    statements: Sequence[str] = (
        "DELETE FROM chat_messages WHERE session_id NOT IN (SELECT id FROM chat_sessions)",
        "DELETE FROM message_feedback WHERE message_id NOT IN (SELECT id FROM chat_messages)",
        "DELETE FROM message_feedback WHERE session_id NOT IN (SELECT id FROM chat_sessions)",
        "DELETE FROM message_feedback WHERE user_id IS NOT NULL AND user_id NOT IN (SELECT id FROM users)",
        "DELETE FROM lens_taste_profile WHERE lens_id NOT IN (SELECT lens_id FROM curation_lenses)",
        "DELETE FROM system_telemetry_stream WHERE associated_context_hash IS NOT NULL "
        "AND associated_context_hash NOT IN (SELECT context_hash FROM derived_contexts)",
        "DELETE FROM memory_snapshots WHERE entity_id NOT IN (SELECT id FROM memory_entities)",
        "DELETE FROM memory_relations WHERE source_entity_id NOT IN (SELECT id FROM memory_entities)",
        "DELETE FROM memory_relations WHERE target_entity_id NOT IN (SELECT id FROM memory_entities)",
        "DELETE FROM memory_insights WHERE entity_id NOT IN (SELECT id FROM memory_entities)",
        "DELETE FROM memory_entity_activity WHERE entity_id NOT IN (SELECT id FROM memory_entities)",
        "DELETE FROM user_memory_notes WHERE user_id NOT IN (SELECT id FROM users)",
        "DELETE FROM library_episodes WHERE item_id NOT IN (SELECT id FROM library_items)",
    )
    _run_orphan_deletes(conn, statements)


def _cleanup_library_graph_fk_orphans(
    db: "SchemaMigrationsMixin", conn: sqlite3.Connection
) -> None:
    """Remove library-graph orphans that break title_relations rebuild under FK ON.

    Migration 34 cleaned chat/memory/episodes but not item_neighbors / credits /
    title_relations / embeddings. Legacy rows (written before PRAGMA foreign_keys=ON)
    made ``title_relations_refresh`` fail with FOREIGN KEY constraint failed.
    """
    del db
    statements: Sequence[str] = (
        "DELETE FROM item_neighbors WHERE item_id NOT IN (SELECT id FROM library_items)",
        "DELETE FROM item_neighbors WHERE neighbor_id NOT IN (SELECT id FROM library_items)",
        "DELETE FROM title_relations WHERE from_id NOT IN (SELECT id FROM library_items)",
        "DELETE FROM title_relations WHERE to_id NOT IN (SELECT id FROM library_items)",
        "DELETE FROM credits WHERE item_id NOT IN (SELECT id FROM library_items)",
        "DELETE FROM credits WHERE person_id NOT IN (SELECT id FROM people)",
        "DELETE FROM embeddings WHERE item_id NOT IN (SELECT id FROM library_items)",
    )
    _run_orphan_deletes(conn, statements)


def _run_orphan_deletes(conn: sqlite3.Connection, statements: Sequence[str]) -> None:
    for sql in statements:
        try:
            cursor = conn.execute(sql)
            if cursor.rowcount:
                logger.info(
                    "FK orphan cleanup: %s → removed %s row(s)",
                    sql.split()[2],
                    cursor.rowcount,
                )
        except sqlite3.Error as error:
            logger.debug("FK orphan cleanup skipped (%s): %s", sql.split()[2], error)


def _rename_credential_marker(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Rename service_integrations.api_token_encrypted → credential_marker."""
    cols = db._table_columns(conn, "service_integrations")
    if "api_token_encrypted" in cols and "credential_marker" not in cols:
        conn.execute(
            "ALTER TABLE service_integrations RENAME COLUMN api_token_encrypted TO credential_marker"
        )
        logger.info("Renamed service_integrations.api_token_encrypted → credential_marker")
    elif "credential_marker" not in cols and "api_token_encrypted" not in cols:
        conn.execute("ALTER TABLE service_integrations ADD COLUMN credential_marker TEXT")
    # Recreate view so it references credential_marker (CREATE VIEW IF NOT EXISTS is sticky).
    conn.execute("DROP VIEW IF EXISTS integration_profiles")
    conn.execute(
        """
        CREATE VIEW integration_profiles AS
        SELECT
            service_name AS service_id,
            base_url AS endpoint_url,
            credential_marker AS credential_encrypted,
            connection_status AS verification_state,
            last_tested_at AS synchronized_at
        FROM service_integrations
        """
    )

def _drop_agent_blueprints(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    del db
    conn.execute("DROP TABLE IF EXISTS agent_blueprints")
    logger.info("Dropped unused agent_blueprints table")


def _drop_interaction_telemetry(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    del db
    conn.execute("DROP TABLE IF EXISTS interaction_telemetry")
    logger.info("Dropped unused interaction_telemetry table")


def _backfill_show_file_size_rollups(
    db: "SchemaMigrationsMixin", conn: sqlite3.Connection
) -> None:
    """Roll episode sizes (and counts) up onto show library_items rows.

    Storage Intelligence and browse/sort by size need show ``file_size``; episode
    sync already stored per-episode bytes but never summed them onto the show.
    """
    del db
    show_ids = [
        int(row[0])
        for row in conn.execute(
            "SELECT id FROM library_items WHERE media_type = 'show'"
        ).fetchall()
    ]
    now = time.time()
    for show_id in show_ids:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN view_count IS NULL OR view_count = 0 THEN 1 ELSE 0 END)
                    AS unwatched,
                MAX(last_viewed_at) AS last_watched,
                COALESCE(SUM(COALESCE(file_size, 0)), 0) AS bytes_on_disk
            FROM library_episodes
            WHERE show_item_id = ?
            """,
            (show_id,),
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
                int(row[0] or 0),
                int(row[1] or 0),
                row[2],
                now,
                int(row[3] or 0),
                show_id,
            ),
        )
    logger.info("Backfilled show file_size rollups for %s shows", len(show_ids))


def _library_media_added_index(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Browse movies by date added without sorting the whole title list.

    Migration 7 already ran on existing libraries, so the composite index is
    applied again here. ``added_at`` exists by the time this version runs.
    """
    del db
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_library_media_added "
        "ON library_items(media_type, added_at DESC, title)"
    )


def _notification_read_at(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Separate \"read\" from dismiss so opening a note does not remove it."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(user_notifications)")}
    if "read_at" not in columns:
        conn.execute("ALTER TABLE user_notifications ADD COLUMN read_at REAL")


def _item_neighbors_explainable(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Materialize whether each neighbor row has a named plot link (Release 1)."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(item_neighbors)")}
    if "explainable" not in columns:
        conn.execute(
            "ALTER TABLE item_neighbors ADD COLUMN explainable INTEGER NOT NULL DEFAULT 0"
        )
    if "plot_link_json" not in columns:
        conn.execute("ALTER TABLE item_neighbors ADD COLUMN plot_link_json TEXT")
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_neighbors_item_explainable
            ON item_neighbors(item_id, explainable, score DESC)
        """
    )


def _library_episodes_summary(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Store Plex episode plot text for TV seed overlays (no episode KG)."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(library_episodes)")}
    if not columns:
        return
    if "summary" not in columns:
        conn.execute(
            "ALTER TABLE library_episodes ADD COLUMN summary TEXT NOT NULL DEFAULT ''"
        )


def _library_episodes_markers_and_thumb(
    db: "SchemaMigrationsMixin", conn: sqlite3.Connection
) -> None:
    """Cache episode still paths and Plex intro/credits markers on episode rows."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(library_episodes)")}
    if not columns:
        return
    if "thumb_url" not in columns:
        conn.execute(
            "ALTER TABLE library_episodes ADD COLUMN thumb_url TEXT NOT NULL DEFAULT ''"
        )
    if "markers_json" not in columns:
        conn.execute(
            "ALTER TABLE library_episodes ADD COLUMN markers_json TEXT NOT NULL DEFAULT ''"
        )


def _library_episodes_season_rating_key(
    db: "SchemaMigrationsMixin", conn: sqlite3.Connection
) -> None:
    """Store Plex parentRatingKey (season key) so whole-season watched syncs in one call."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(library_episodes)")}
    if not columns:
        return
    if "season_rating_key" not in columns:
        conn.execute(
            "ALTER TABLE library_episodes ADD COLUMN season_rating_key TEXT NOT NULL DEFAULT ''"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_episodes_season_rating_key "
        "ON library_episodes(season_rating_key)"
    )


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (name,)
        ).fetchone()
        is not None
    )


def _widen_notification_kind(conn: sqlite3.Connection, kind: str) -> None:
    """Add ``kind`` to the user_notifications CHECK list (SQLite table rebuild).

    Rebuilds from the live DDL so every column added by later ALTERs survives.
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='user_notifications'"
    ).fetchone()
    ddl = str(row[0] or "") if row else ""
    anchor = "'recommendation',"
    if not ddl or f"'{kind}'" in ddl or anchor not in ddl:
        return
    widened = ddl.replace(anchor, f"{anchor} '{kind}',", 1)
    widened = re.sub(
        r'^CREATE TABLE\s+"?user_notifications"?',
        "CREATE TABLE user_notifications_widened",
        widened,
        count=1,
    )
    index_sql = [
        str(r[0])
        for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' "
            "AND tbl_name='user_notifications' AND sql IS NOT NULL"
        ).fetchall()
    ]
    conn.execute("DROP TABLE IF EXISTS user_notifications_widened")
    conn.execute(widened)
    conn.execute("INSERT INTO user_notifications_widened SELECT * FROM user_notifications")
    conn.execute("DROP TABLE user_notifications")
    conn.execute("ALTER TABLE user_notifications_widened RENAME TO user_notifications")
    for sql in index_sql:
        conn.execute(sql)


def _notification_kinds(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Accept ``approval`` and ``live-antenna`` notices, which the table refused until now."""
    del db
    for kind in ("approval", "live-antenna"):
        _widen_notification_kind(conn, kind)


def _passkeys(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Passkeys belong to the person. The private key never leaves the device (SEC-031)."""
    del db
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS passkeys (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            credential_id BLOB NOT NULL UNIQUE,
            public_key BLOB NOT NULL,
            sign_count INTEGER NOT NULL DEFAULT 0,
            rp_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            last_used_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_passkeys_user ON passkeys(user_id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recovery_practice (
            user_id TEXT PRIMARY KEY,
            last_practised_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )


def _method_reminder(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """A Plex-only member can skip the reminder until the owner's deadline (SEC-033)."""
    del db
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS method_reminder_skip (
            user_id TEXT PRIMARY KEY,
            skipped_at REAL NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )


def _linked_accounts(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Plex and Seerr live on the person as linked accounts, not as a second identity (SEC-029)."""
    del db
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS linked_accounts (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            server_user_id TEXT NOT NULL,
            account_id TEXT,
            token_enc TEXT,
            created_at REAL NOT NULL,
            UNIQUE(provider, server_user_id),
            UNIQUE(user_id, provider),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_linked_accounts_user ON linked_accounts(user_id)"
    )
    now = time.time()
    users = conn.execute(
        """
        SELECT id, plex_user_id, plex_token_enc, seerr_user_id
        FROM users
        """
    ).fetchall()
    for row in users:
        user_id = str(row["id"])
        plex_id = str(row["plex_user_id"] or "").strip()
        if plex_id:
            taken = conn.execute(
                """
                SELECT user_id FROM linked_accounts
                WHERE provider = 'plex' AND server_user_id = ?
                """,
                (plex_id,),
            ).fetchone()
            if taken is None:
                conn.execute(
                    """
                    INSERT INTO linked_accounts (
                        id, user_id, provider, server_user_id, account_id, token_enc, created_at
                    ) VALUES (?, ?, 'plex', ?, ?, ?, ?)
                    """,
                    (
                        uuid.uuid4().hex,
                        user_id,
                        plex_id,
                        plex_id,
                        row["plex_token_enc"],
                        now,
                    ),
                )
        seerr_id = row["seerr_user_id"]
        if seerr_id is not None and str(seerr_id).strip():
            seerr_clean = str(int(seerr_id))
            taken = conn.execute(
                """
                SELECT user_id FROM linked_accounts
                WHERE provider = 'seerr' AND server_user_id = ?
                """,
                (seerr_clean,),
            ).fetchone()
            if taken is None:
                conn.execute(
                    """
                    INSERT INTO linked_accounts (
                        id, user_id, provider, server_user_id, account_id, token_enc, created_at
                    ) VALUES (?, ?, 'seerr', ?, NULL, NULL, ?)
                    """,
                    (uuid.uuid4().hex, user_id, seerr_clean, now),
                )


def _screens_and_rooms(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Send consent, intent expiry, and a browser tab that can host a room."""
    del db
    devices = {str(row[1]) for row in conn.execute("PRAGMA table_info(paired_devices)")}
    if "receive_sends" not in devices:
        conn.execute(
            "ALTER TABLE paired_devices ADD COLUMN receive_sends INTEGER NOT NULL DEFAULT 0"
        )
    if "shared_screen" not in devices:
        conn.execute(
            "ALTER TABLE paired_devices ADD COLUMN shared_screen INTEGER NOT NULL DEFAULT 0"
        )
        # TVs already in the house were set up as shared screens. Kind alone
        # does not make a later device shared.
        conn.execute("UPDATE paired_devices SET shared_screen = 1 WHERE kind = 'tv'")
    intents = {str(row[1]) for row in conn.execute("PRAGMA table_info(device_throw_intents)")}
    if "expires_at" not in intents:
        conn.execute("ALTER TABLE device_throw_intents ADD COLUMN expires_at REAL")
    if "sender_id" not in intents:
        conn.execute("ALTER TABLE device_throw_intents ADD COLUMN sender_id TEXT")
    if "needs_accept" not in intents:
        conn.execute(
            "ALTER TABLE device_throw_intents ADD COLUMN needs_accept INTEGER NOT NULL DEFAULT 0"
        )
    if "accepted_at" not in intents:
        conn.execute("ALTER TABLE device_throw_intents ADD COLUMN accepted_at REAL")
    if "held_for_youth" not in intents:
        conn.execute(
            "ALTER TABLE device_throw_intents ADD COLUMN held_for_youth INTEGER NOT NULL DEFAULT 0"
        )
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS browser_tab_screens (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            session_jti TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT 'This browser',
            created_at REAL NOT NULL,
            last_heartbeat_at REAL NOT NULL,
            ended_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_browser_tab_screens_user
            ON browser_tab_screens(user_id, ended_at);
        """
    )


def _credential_hardening(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Store the kind of a pairing code, lock a matching code after failures, and
    remember when a device last asked (SEC-048, SEC-054, SEC-064)."""
    del db
    pending = {str(row[1]) for row in conn.execute("PRAGMA table_info(device_pair_pending)")}
    if "kind" not in pending:
        conn.execute(
            "ALTER TABLE device_pair_pending ADD COLUMN kind TEXT NOT NULL DEFAULT 'tv'"
        )
    if "claim_failures" not in pending:
        conn.execute(
            "ALTER TABLE device_pair_pending ADD COLUMN claim_failures INTEGER NOT NULL DEFAULT 0"
        )
    devices = {str(row[1]) for row in conn.execute("PRAGMA table_info(paired_devices)")}
    if "last_used_at" not in devices:
        conn.execute("ALTER TABLE paired_devices ADD COLUMN last_used_at REAL")
    if "last_from" not in devices:
        conn.execute("ALTER TABLE paired_devices ADD COLUMN last_from TEXT")


def _youth_guardrails(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Record when each account entered Youth mode; allow ``account`` inbox notices."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "youth_since" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN youth_since REAL")
    # Owner memory review only covers notes written since youth_since. An account
    # that joined through a Youth invite and was never toggled has been Youth since
    # it was created. Every other existing Youth account fails closed to "now", so
    # notes from a possible adult period are never opened by this upgrade.
    joined_youth = "0"
    if _table_exists(conn, "invites"):
        joined_youth = (
            "EXISTS (SELECT 1 FROM invites i WHERE i.redeemed_user_id = users.id "
            "AND i.is_youth = 1)"
        )
    never_toggled = "1"
    if _table_exists(conn, "security_audit_log"):
        never_toggled = (
            "NOT EXISTS (SELECT 1 FROM security_audit_log s WHERE s.target_id = users.id "
            "AND s.event = 'youth_change')"
        )
    conn.execute(
        f"""
        UPDATE users
        SET youth_since = CASE
            WHEN {joined_youth} AND {never_toggled} THEN created_at
            ELSE ?
        END
        WHERE is_youth = 1 AND youth_since IS NULL
        """,
        (time.time(),),
    )
    _widen_notification_kind(conn, "account")


def _member_autoconfirm_adds(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Owner-set flag letting an adult member's Radarr/Sonarr adds skip the owner confirm."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "autoconfirm_adds" not in columns:
        conn.execute(
            "ALTER TABLE users ADD COLUMN autoconfirm_adds INTEGER NOT NULL DEFAULT 0"
        )


def _user_title_progress(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Per-member progress (Continue Watching, resume, next episode), backfilled from
    member-attributed watch sessions only. Never from the shared view_offset_ms columns."""
    del db
    from projectionist.library.member_progress import sync_with_connection

    sync_with_connection(conn)


def _household_messages(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Owner notes to the household (design/specs/system.md §3): the message, who
    closed its banner, and the ``household-message`` inbox kind."""
    del db
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS household_messages (
            id TEXT PRIMARY KEY,
            body TEXT NOT NULL,
            from_user_id TEXT,
            audience TEXT NOT NULL DEFAULT 'everyone',
            member_ids_json TEXT NOT NULL DEFAULT '[]',
            banner INTEGER NOT NULL DEFAULT 1,
            via_mail INTEGER NOT NULL DEFAULT 0,
            via_push INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            withdrawn_at REAL,
            FOREIGN KEY (from_user_id) REFERENCES users(id) ON DELETE SET NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_household_messages_created ON household_messages(created_at DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS household_message_dismissals (
            message_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            dismissed_at REAL NOT NULL,
            PRIMARY KEY (message_id, user_id),
            FOREIGN KEY (message_id) REFERENCES household_messages(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    _widen_notification_kind(conn, "household-message")


def _user_notification_prefs(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Per-member notification matrix (design/specs/settings-admin.md)."""
    del db
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_notification_prefs (
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            app INTEGER NOT NULL DEFAULT 1,
            email INTEGER NOT NULL DEFAULT 0,
            push INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL,
            PRIMARY KEY (user_id, kind),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_user_notification_prefs_user "
        "ON user_notification_prefs(user_id)"
    )


def _ui_new_look(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Legacy per-profile "New look" switch column; unused since 1.50.0 (drop in a later cleanup migration)."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "ui_new_look" not in columns:
        # Column kept for now (no destructive migration); unused since 1.50.0.
        conn.execute("ALTER TABLE users ADD COLUMN ui_new_look INTEGER NOT NULL DEFAULT 0")


def _play_through_just_for_me(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Per-member engine opt-in. The household switch stays a separate flag."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "play_through_just_for_me" not in columns:
        conn.execute(
            "ALTER TABLE users ADD COLUMN play_through_just_for_me INTEGER NOT NULL DEFAULT 0"
        )


def _playback_prefs(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Per-member playback defaults (Settings -> Playback)."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "playback_prefs_json" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN playback_prefs_json TEXT")


def _curated_list_sharing(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """11j Lists & Watchlist: sharing, curator attribution, copy-on-edit, item author."""
    del db
    list_cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(curated_lists)")}
    if "curator_name" not in list_cols:
        conn.execute(
            "ALTER TABLE curated_lists ADD COLUMN curator_name TEXT NOT NULL DEFAULT ''"
        )
    if "copied_from_list_id" not in list_cols:
        conn.execute("ALTER TABLE curated_lists ADD COLUMN copied_from_list_id TEXT")
    item_cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(curated_list_items)")}
    if "added_by_user_id" not in item_cols:
        conn.execute("ALTER TABLE curated_list_items ADD COLUMN added_by_user_id TEXT")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS curated_list_shares (
            id TEXT NOT NULL DEFAULT '',
            list_id TEXT NOT NULL,
            member_id TEXT NOT NULL,
            can_edit INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            PRIMARY KEY (list_id, member_id),
            FOREIGN KEY (list_id) REFERENCES curated_lists(id) ON DELETE CASCADE,
            FOREIGN KEY (member_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_curated_list_shares_member
            ON curated_list_shares(member_id);
        """
    )


def _subtitle_state(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Per-title household subtitle ledger so a backfill resumes after a restart."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS subtitle_state (
            rating_key TEXT NOT NULL,
            language TEXT NOT NULL,
            status TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT '',
            failures INTEGER NOT NULL DEFAULT 0,
            retry_after REAL NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            updated_at REAL NOT NULL,
            PRIMARY KEY (rating_key, language)
        );
        CREATE INDEX IF NOT EXISTS idx_subtitle_state_status
            ON subtitle_state(language, status, retry_after);
        """
    )


def _release2_highs(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Per-program email mutes and unsubscribe nonces (GRO-008); likely pick watches (GRO-010)."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "email_muted_kinds" not in columns:
        conn.execute("ALTER TABLE users ADD COLUMN email_muted_kinds TEXT")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS mail_unsubscribe_nonces (
            user_id TEXT PRIMARY KEY,
            nonce TEXT NOT NULL,
            created_at REAL NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS pick_watched_likely (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            rating_key TEXT NOT NULL,
            surface TEXT NOT NULL,
            surfaced_at REAL NOT NULL,
            watched_at REAL NOT NULL,
            lag_hours REAL NOT NULL,
            watch_event_id TEXT NOT NULL,
            app_version TEXT,
            created_at REAL NOT NULL,
            UNIQUE (user_id, watch_event_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_pick_watched_likely_watched
            ON pick_watched_likely(watched_at DESC);
        """
    )


def _apple_tv_devices(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Apple TV sign-in codes, paired devices, and one throw intent per TV."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS device_pair_pending (
            id TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL UNIQUE,
            expires_at REAL NOT NULL,
            created_at REAL NOT NULL,
            claimed_at REAL,
            user_id TEXT,
            device_id TEXT,
            credential_hash TEXT,
            credential_secret TEXT,
            label TEXT NOT NULL DEFAULT 'Apple TV'
        );
        CREATE TABLE IF NOT EXISTS paired_devices (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            label TEXT NOT NULL,
            credential_hash TEXT NOT NULL UNIQUE,
            created_at REAL NOT NULL,
            revoked_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_paired_devices_user
            ON paired_devices(user_id, revoked_at);
        CREATE TABLE IF NOT EXISTS device_throw_intents (
            device_id TEXT PRIMARY KEY,
            intent_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            FOREIGN KEY (device_id) REFERENCES paired_devices(id) ON DELETE CASCADE
        );
        """
    )


def _paired_device_kind(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """NAT-002 stores which kind of device holds a credential. Pair-code rows stay tv."""
    del db
    cols = {row[1] for row in conn.execute("PRAGMA table_info(paired_devices)")}
    if "kind" in cols:
        return
    conn.execute(
        "ALTER TABLE paired_devices ADD COLUMN kind TEXT NOT NULL DEFAULT 'tv'"
    )


def _session_approvals(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Youth join approvals. Delivery waits. The row is the record."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS session_approvals (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            session_id TEXT NOT NULL,
            requester_id TEXT NOT NULL,
            requester_name TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            ceiling TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            content_rating TEXT NOT NULL DEFAULT '',
            title_above INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            acted_at REAL,
            acted_by TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_session_approvals_owner
            ON session_approvals(owner_id, status, created_at);
        """
    )


def _sign_in_clients(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Browsers that have signed in, so a new one can be noticed and revoked."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sign_in_clients (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            label TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            session_jti_hashes TEXT NOT NULL DEFAULT '[]',
            created_at REAL NOT NULL,
            revoked_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_sign_in_clients_user
            ON sign_in_clients(user_id, revoked_at);
        """
    )


def _timeline_files(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """One row per media-file version, and the events that sit on its clock."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS timeline_files (
            id INTEGER PRIMARY KEY,
            rating_key TEXT NOT NULL,
            tmdb_id INTEGER,
            season INTEGER,
            episode INTEGER,
            file_fingerprint TEXT NOT NULL,
            duration_ms INTEGER NOT NULL,
            built_at REAL,
            build_version INTEGER NOT NULL DEFAULT 1,
            UNIQUE (rating_key, file_fingerprint)
        );
        CREATE TABLE IF NOT EXISTS timeline_events (
            id INTEGER PRIMARY KEY,
            file_id INTEGER NOT NULL REFERENCES timeline_files(id),
            kind TEXT NOT NULL,
            start_ms INTEGER NOT NULL,
            end_ms INTEGER,
            payload TEXT NOT NULL,
            source TEXT NOT NULL,
            confidence REAL
        );
        CREATE INDEX IF NOT EXISTS timeline_events_at
            ON timeline_events(file_id, start_ms);
        """
    )


def _device_code_sign_in(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """11h browser code sign-in shares device_pair_pending with purpose + consumed_at."""
    del db
    cols = {row[1] for row in conn.execute("PRAGMA table_info(device_pair_pending)")}
    if "purpose" not in cols:
        conn.execute(
            "ALTER TABLE device_pair_pending ADD COLUMN purpose TEXT NOT NULL DEFAULT 'tv'"
        )
    if "consumed_at" not in cols:
        conn.execute(
            "ALTER TABLE device_pair_pending ADD COLUMN consumed_at REAL"
        )


def _invite_curator(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """11h Join: optional curator preset stored on household invites (locks Youth invites)."""
    del db
    cols = {row[1] for row in conn.execute("PRAGMA table_info(invites)")}
    if "curator_id" not in cols:
        conn.execute("ALTER TABLE invites ADD COLUMN curator_id TEXT")


def _arrival_events(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Dedupe log for arrival monitoring across poll, webhook, and event sources."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS arrival_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            item_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            source TEXT NOT NULL,
            occurred_at REAL NOT NULL,
            processed_at REAL NOT NULL,
            UNIQUE (platform, item_key, kind)
        );
        CREATE INDEX IF NOT EXISTS idx_arrival_events_processed_at
            ON arrival_events(processed_at);
        CREATE INDEX IF NOT EXISTS idx_arrival_events_source_processed
            ON arrival_events(source, processed_at);
        """
    )


def _play_events(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Client player events (time to first frame, seeks, stalls, fallbacks)."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS play_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            client TEXT NOT NULL,
            profile_id TEXT NOT NULL DEFAULT '',
            rating_key TEXT NOT NULL DEFAULT '',
            path TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL,
            at REAL NOT NULL,
            value_ms INTEGER,
            detail_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE (event_id)
        );
        CREATE INDEX IF NOT EXISTS idx_play_events_at ON play_events(at);
        CREATE INDEX IF NOT EXISTS idx_play_events_session ON play_events(session_id);
        """
    )


def _live_block_labels(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Studio blocks get a name and an optional feature source (phase 2 Schedule)."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(live_blocks)")}
    if "label" not in columns:
        conn.execute("ALTER TABLE live_blocks ADD COLUMN label TEXT NOT NULL DEFAULT ''")
    if "feature_source_id" not in columns:
        conn.execute("ALTER TABLE live_blocks ADD COLUMN feature_source_id TEXT NOT NULL DEFAULT ''")


def _live_curator(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Studio phase 3: Curator suggestions (restock, tune-ups) and their bell kind."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS live_curator_suggestions (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('restock', 'tuneup')),
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'applied', 'dismissed')),
            payload_json TEXT NOT NULL DEFAULT '{}',
            created_at REAL NOT NULL,
            resolved_at REAL
        );
        CREATE INDEX IF NOT EXISTS idx_live_curator_suggestions_channel
            ON live_curator_suggestions(channel_id, kind, created_at DESC);
        """
    )
    _widen_notification_kind(conn, "live-studio")


def _live_airing_layout(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Studio phase 4: an airing's station ID and mid-programme breaks."""
    del db
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(live_airings)")}
    if "layout_json" not in columns:
        conn.execute("ALTER TABLE live_airings ADD COLUMN layout_json TEXT NOT NULL DEFAULT '{}'")


def _live_tunes(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Studio phase 4: who tuned in to which airing, for the channel's viewing insights (kept 90 days)."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS live_tunes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL,
            airing_id TEXT NOT NULL,
            at_ms INTEGER NOT NULL,
            UNIQUE (user_id, airing_id)
        );
        CREATE INDEX IF NOT EXISTS idx_live_tunes_channel_at ON live_tunes(channel_id, at_ms);
        """
    )


def _playback_sessions(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Native Play phase 1: sessions that survive a restart, and the processes behind them."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS playback_sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            client TEXT NOT NULL DEFAULT '',
            profile_id TEXT NOT NULL DEFAULT '',
            rating_key TEXT NOT NULL DEFAULT '',
            position_ms INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT 'starting',
            data_json TEXT NOT NULL DEFAULT '{}',
            opened_at REAL NOT NULL,
            last_seen_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_playback_sessions_state ON playback_sessions(state, last_seen_at);
        CREATE INDEX IF NOT EXISTS idx_playback_sessions_user ON playback_sessions(user_id);
        CREATE TABLE IF NOT EXISTS playback_processes (
            pid INTEGER NOT NULL,
            session_id TEXT NOT NULL,
            started_at REAL NOT NULL,
            PRIMARY KEY (pid, session_id)
        );
        CREATE INDEX IF NOT EXISTS idx_playback_processes_session ON playback_processes(session_id);
        """
    )


def _chat_messages_session_created(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Chat threads load by session and time."""
    del db
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_chat_messages_session_created
        ON chat_messages (session_id, created_at)
        """
    )


def _notification_new_episode_kind(
    db: "SchemaMigrationsMixin", conn: sqlite3.Connection
) -> None:
    """Allow the ``new-episode`` bell-only inbox notification kind."""
    del db
    _widen_notification_kind(conn, "new-episode")


def _live_ota(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Antenna: tuners, their scanned channels, the antenna lineup, guide providers and programmes."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS ota_tuners (
            id TEXT PRIMARY KEY,
            driver TEXT NOT NULL,
            device_id TEXT,
            name TEXT NOT NULL,
            model TEXT,
            firmware TEXT,
            base_url TEXT NOT NULL,
            lineup_url TEXT,
            epg_url TEXT,
            tuner_count INTEGER NOT NULL DEFAULT 1,
            source_type TEXT,
            atsc3 INTEGER NOT NULL DEFAULT 0,
            secret_enc TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'online',
            last_seen_at REAL,
            last_scan_at REAL,
            adopted_at REAL NOT NULL,
            UNIQUE (driver, device_id)
        );
        CREATE TABLE IF NOT EXISTS ota_tuner_channels (
            tuner_id TEXT NOT NULL REFERENCES ota_tuners(id) ON DELETE CASCADE,
            guide_number TEXT NOT NULL,
            guide_name TEXT,
            stream_path TEXT NOT NULL,
            video_codec TEXT,
            audio_codec TEXT,
            is_hd INTEGER,
            encrypted INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL DEFAULT 'present',
            last_signal INTEGER,
            last_snr INTEGER,
            last_checked_at REAL,
            PRIMARY KEY (tuner_id, guide_number)
        );
        CREATE TABLE IF NOT EXISTS ota_channels (
            id TEXT PRIMARY KEY,
            display_number TEXT NOT NULL,
            sort_major INTEGER NOT NULL,
            sort_minor INTEGER NOT NULL DEFAULT 0,
            custom_order INTEGER,
            name TEXT NOT NULL,
            callsign TEXT,
            affiliate TEXT,
            logo_url TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            sources_json TEXT NOT NULL,
            guide_provider_id TEXT,
            guide_channel_id TEXT,
            match_method TEXT,
            match_confidence REAL,
            match_locked INTEGER NOT NULL DEFAULT 0,
            edited_fields TEXT NOT NULL DEFAULT '[]',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ota_guide_providers (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 100,
            config_json TEXT NOT NULL DEFAULT '{}',
            secret_enc TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            last_refresh_at REAL,
            last_status TEXT,
            last_error TEXT,
            guide_until REAL
        );
        CREATE TABLE IF NOT EXISTS ota_programs (
            provider_id TEXT NOT NULL,
            guide_channel_id TEXT NOT NULL,
            start REAL NOT NULL,
            stop REAL NOT NULL,
            title TEXT NOT NULL,
            subtitle TEXT,
            description TEXT,
            episode_ns TEXT,
            episode_onscreen TEXT,
            categories_json TEXT,
            rating_system TEXT,
            rating TEXT,
            icon_url TEXT,
            is_new INTEGER,
            is_premiere INTEGER,
            PRIMARY KEY (provider_id, guide_channel_id, start)
        );
        CREATE INDEX IF NOT EXISTS ota_programs_window
            ON ota_programs (guide_channel_id, stop, start);
        """
    )


def _live_ota_guide(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Antenna guide: each provider's channel list, and per-provider matches to antenna channels."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS ota_guide_channels (
            provider_id TEXT NOT NULL,
            guide_channel_id TEXT NOT NULL,
            display_names_json TEXT NOT NULL DEFAULT '[]',
            number TEXT,
            callsign TEXT,
            icon_url TEXT,
            updated_at REAL NOT NULL,
            PRIMARY KEY (provider_id, guide_channel_id)
        );
        CREATE TABLE IF NOT EXISTS ota_guide_matches (
            channel_id TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            guide_channel_id TEXT,
            method TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0,
            locked INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL,
            PRIMARY KEY (channel_id, provider_id)
        );
        CREATE INDEX IF NOT EXISTS ota_programs_provider_stop ON ota_programs (provider_id, stop);
        """
    )


def _curated_list_item_modules(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Course modules: each list item can carry a module title and subtitle."""
    del db
    cols = {str(row[1]) for row in conn.execute("PRAGMA table_info(curated_list_items)")}
    if "group_title" not in cols:
        conn.execute(
            "ALTER TABLE curated_list_items ADD COLUMN group_title TEXT NOT NULL DEFAULT ''"
        )
    if "group_subtitle" not in cols:
        conn.execute(
            "ALTER TABLE curated_list_items ADD COLUMN group_subtitle TEXT NOT NULL DEFAULT ''"
        )


def _curated_list_item_identity_repair(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Reconcile curated_list_items rows with missing tmdb_id or library_item_id against library_items.

    Fixes legacy rows where an LLM stored a show's TMDB id in tvdb_id or left
    library_item_id NULL for owned titles.
    """
    del db
    tables = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "curated_list_items" not in tables or "library_items" not in tables:
        return
    rows = conn.execute(
        """
        SELECT id, list_id, tmdb_id, tvdb_id, media_type, title, library_item_id
        FROM curated_list_items
        WHERE tmdb_id IS NULL OR library_item_id IS NULL
        """
    ).fetchall()
    for row in rows:
        item_id = str(row["id"])
        media_type = str(row["media_type"] or "movie").strip().lower()
        title = str(row["title"] or "").strip()
        tmdb_id = row["tmdb_id"]
        tvdb_id = row["tvdb_id"]
        lib = None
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
                if swapped is not None and str(swapped["title"] or "").strip().casefold() == title.casefold():
                    lib = swapped
        if lib is None and title:
            matches = conn.execute(
                "SELECT id, title, tmdb_id, tvdb_id FROM library_items WHERE media_type = ? AND lower(trim(title)) = lower(?) LIMIT 2",
                (media_type, title),
            ).fetchall()
            if len(matches) == 1:
                lib = matches[0]
        if lib is None:
            continue
        new_tmdb = int(lib["tmdb_id"]) if lib["tmdb_id"] is not None else tmdb_id
        new_tvdb = int(lib["tvdb_id"]) if lib["tvdb_id"] is not None else (None if new_tmdb == tvdb_id else tvdb_id)
        new_lib_id = int(lib["id"])
        try:
            conn.execute(
                """
                UPDATE curated_list_items
                SET tmdb_id = ?, tvdb_id = ?, library_item_id = ?
                WHERE id = ?
                """,
                (new_tmdb, new_tvdb, new_lib_id, item_id),
            )
        except sqlite3.IntegrityError:
            # Duplicate identity already exists in the same list — leave intact.
            continue


def _live_studio(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Live Studio phase 1: channels, a pool of sources, week blocks, cursors and a materialised programme.

    Read only while ``features.live_studio`` is on; ``live_lineup.json`` stays untouched.
    """
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS live_channels (
            id TEXT PRIMARY KEY,
            number INTEGER UNIQUE,
            name TEXT NOT NULL DEFAULT '',
            icon_url TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER NOT NULL DEFAULT 0,
            youth_safe INTEGER NOT NULL DEFAULT 0,
            rules_json TEXT NOT NULL DEFAULT '{}',
            look_json TEXT NOT NULL DEFAULT '{}',
            programme_built_at REAL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS live_sources (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            ref TEXT NOT NULL DEFAULT '',
            label TEXT NOT NULL DEFAULT '',
            weight INTEGER NOT NULL DEFAULT 2,
            rules_json TEXT NOT NULL DEFAULT '{}',
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS live_sources_channel ON live_sources (channel_id, position);
        CREATE TABLE IF NOT EXISTS live_blocks (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            days TEXT NOT NULL DEFAULT '1111111',
            start_min INTEGER NOT NULL,
            end_min INTEGER NOT NULL,
            pattern TEXT NOT NULL DEFAULT 'mix',
            source_ids_json TEXT NOT NULL DEFAULT '[]',
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS live_blocks_channel ON live_blocks (channel_id, position);
        CREATE TABLE IF NOT EXISTS live_cursors (
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            source_id TEXT NOT NULL,
            show_key TEXT NOT NULL DEFAULT '',
            next_season INTEGER,
            next_episode INTEGER,
            state_json TEXT NOT NULL DEFAULT '{}',
            updated_at REAL NOT NULL,
            PRIMARY KEY (channel_id, source_id, show_key)
        );
        CREATE TABLE IF NOT EXISTS live_airings (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            starts_at_ms INTEGER NOT NULL,
            ends_at_ms INTEGER NOT NULL,
            kind TEXT NOT NULL DEFAULT 'content',
            rating_key TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            show_title TEXT NOT NULL DEFAULT '',
            season INTEGER,
            episode INTEGER,
            media_type TEXT NOT NULL DEFAULT '',
            content_rating TEXT NOT NULL DEFAULT '',
            year INTEGER,
            summary TEXT NOT NULL DEFAULT '',
            source_id TEXT,
            block_id TEXT,
            pinned INTEGER NOT NULL DEFAULT 0,
            why TEXT NOT NULL DEFAULT '',
            show_key TEXT NOT NULL DEFAULT '',
            cursor_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS live_airings_channel_start ON live_airings (channel_id, starts_at_ms);
        CREATE TABLE IF NOT EXISTS live_specials (
            id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL REFERENCES live_channels(id) ON DELETE CASCADE,
            starts_at_ms INTEGER NOT NULL,
            ends_at_ms INTEGER NOT NULL,
            kind TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            notify INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS live_specials_channel ON live_specials (channel_id, starts_at_ms);
        """
    )


def _pairing_secrets_cleared(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Drop waiting sign-in codes from before they were stored unreadable (SEC-049).

    A code lasts five minutes. A TV that was waiting shows a new one. Paired TVs
    are in ``paired_devices`` and are not touched.
    """
    del db
    conn.execute("DELETE FROM device_pair_pending")


def _attention_dismissals(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Home can hide a Needs you row until that cause gets worse."""
    del db
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attention_dismissals (
            key TEXT PRIMARY KEY,
            fingerprint TEXT NOT NULL,
            dismissed_at REAL NOT NULL
        )
        """
    )


def _you_server(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Title prefs, Profile notes, and last-seen times for signed-in browsers."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS user_title_prefs (
            user_id TEXT NOT NULL,
            rating_key TEXT NOT NULL,
            audio_track TEXT,
            subtitle_delay_s REAL NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL,
            PRIMARY KEY (user_id, rating_key),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS user_profile_notes (
            user_id TEXT PRIMARY KEY,
            note TEXT NOT NULL DEFAULT '',
            generated_at REAL NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(sign_in_clients)")}
    if "last_seen_at" not in columns:
        conn.execute("ALTER TABLE sign_in_clients ADD COLUMN last_seen_at REAL")
        conn.execute(
            "UPDATE sign_in_clients SET last_seen_at = created_at WHERE last_seen_at IS NULL"
        )


def _push_and_approvals(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Web Push subscriptions, a missed-push flag, and one approvals table."""
    del db
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS approvals (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            requester_id TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            status TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            acted_at REAL,
            acted_by TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_approvals_actor
            ON approvals(actor_id, status, created_at);
        CREATE INDEX IF NOT EXISTS idx_approvals_requester
            ON approvals(requester_id, status, created_at);
        CREATE TABLE IF NOT EXISTS web_push_subscriptions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            endpoint TEXT NOT NULL UNIQUE,
            p256dh TEXT NOT NULL,
            auth TEXT NOT NULL,
            created_at REAL NOT NULL,
            last_ok_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_web_push_subscriptions_user
            ON web_push_subscriptions(user_id);
        CREATE TABLE IF NOT EXISTS user_push_state (
            user_id TEXT PRIMARY KEY,
            missed_at REAL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    try:
        rows = conn.execute("SELECT * FROM session_approvals").fetchall()
    except sqlite3.OperationalError:
        rows = []
    for row in rows:
        payload = {
            "session_id": str(row["session_id"] or ""),
            "requester_name": str(row["requester_name"] or "Someone"),
            "ceiling": str(row["ceiling"] or ""),
            "title": str(row["title"] or ""),
            "content_rating": str(row["content_rating"] or ""),
            "title_above": bool(row["title_above"]),
        }
        conn.execute(
            """
            INSERT OR IGNORE INTO approvals (
                id, kind, requester_id, actor_id, payload_json, status,
                created_at, expires_at, acted_at, acted_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(row["id"]),
                str(row["kind"] or "youth_join"),
                str(row["requester_id"]),
                str(row["owner_id"]),
                json.dumps(payload, sort_keys=True),
                str(row["status"]),
                float(row["created_at"] or 0),
                float(row["expires_at"] or 0),
                row["acted_at"],
                str(row["acted_by"] or ""),
            ),
        )


def _owner_code_step(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """A code being set up, the last one used, and where a sign-in code was asked from."""
    del db
    users = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "totp_setup" not in users:
        conn.execute("ALTER TABLE users ADD COLUMN totp_setup TEXT")
    if "totp_last_step" not in users:
        conn.execute("ALTER TABLE users ADD COLUMN totp_last_step INTEGER")
    pending = {str(row[1]) for row in conn.execute("PRAGMA table_info(device_pair_pending)")}
    if "asked_from" not in pending:
        conn.execute("ALTER TABLE device_pair_pending ADD COLUMN asked_from TEXT")


def _owner_code_set_at(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """When a sign-in code was first turned on. Empty for one from before this."""
    del db
    users = {str(row[1]) for row in conn.execute("PRAGMA table_info(users)")}
    if "totp_set_at" not in users:
        conn.execute("ALTER TABLE users ADD COLUMN totp_set_at REAL")


def _youth_grants(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Allow-once rows: one member, one title, an expiry, who granted it."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS youth_grants (
            id TEXT PRIMARY KEY,
            member_id TEXT NOT NULL,
            rating_key TEXT NOT NULL,
            granted_by TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL,
            until_watched INTEGER NOT NULL DEFAULT 0,
            watched_at REAL,
            revoked_at REAL,
            revoked_by TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (member_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_youth_grants_member
            ON youth_grants(member_id, rating_key);
        """
    )


def _held_requests(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Member requests that wait for an owner, plus sent and declined rows for the monthly count."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS held_requests (
            id TEXT PRIMARY KEY,
            member_id TEXT NOT NULL,
            media_type TEXT NOT NULL,
            tmdb_id INTEGER NOT NULL,
            tvdb_id INTEGER,
            title TEXT NOT NULL DEFAULT '',
            content_rating TEXT NOT NULL DEFAULT '',
            seerr_user_id INTEGER,
            status TEXT NOT NULL,
            approval_id TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            acted_at REAL,
            acted_by TEXT NOT NULL DEFAULT '',
            seerr_request_id INTEGER,
            FOREIGN KEY (member_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_held_requests_member_month
            ON held_requests(member_id, created_at, status);
        CREATE INDEX IF NOT EXISTS idx_held_requests_status
            ON held_requests(status, created_at);
        """
    )


def _curator_picks(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Library titles the curator's answers showed, and what became of each."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS curator_picks (
            id INTEGER PRIMARY KEY,
            user_id TEXT,
            session_id TEXT NOT NULL,
            message_id TEXT NOT NULL,
            surface TEXT NOT NULL,
            position INTEGER NOT NULL,
            rating_key TEXT NOT NULL,
            media_type TEXT,
            tmdb_id INTEGER,
            reason TEXT NOT NULL DEFAULT '',
            shown_at REAL NOT NULL,
            opened_at REAL,
            played_at REAL,
            rated_at REAL,
            dismissed_at REAL,
            finished_at REAL,
            finish_kind TEXT,
            UNIQUE (message_id, rating_key),
            FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_curator_picks_title
            ON curator_picks(rating_key, user_id, shown_at);
        CREATE INDEX IF NOT EXISTS idx_curator_picks_shown ON curator_picks(shown_at);
        CREATE INDEX IF NOT EXISTS idx_curator_picks_session ON curator_picks(session_id);
        """
    )


def _curator_turns(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """What each of the curator's answers looked up, how long it took and what it cost."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS curator_turns (
            message_id TEXT PRIMARY KEY,
            user_id TEXT,
            session_id TEXT NOT NULL,
            model TEXT NOT NULL DEFAULT '',
            started_at REAL NOT NULL,
            first_token_ms INTEGER,
            total_ms INTEGER NOT NULL,
            rounds INTEGER NOT NULL,
            tools_json TEXT NOT NULL DEFAULT '[]',
            input_tokens INTEGER,
            cached_tokens INTEGER,
            cache_write_tokens INTEGER,
            output_tokens INTEGER,
            usd REAL,
            finish TEXT NOT NULL,
            about_key TEXT,
            FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_curator_turns_started ON curator_turns(started_at);
        CREATE INDEX IF NOT EXISTS idx_curator_turns_session ON curator_turns(session_id);
        """
    )


def _feedback_reason(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Why an answer was not helpful, when the person said."""
    if "reason" not in db._table_columns(conn, "message_feedback"):
        conn.execute("ALTER TABLE message_feedback ADD COLUMN reason TEXT")


def _clear_wrong_synopses(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Drop Wikipedia text that isn't about the title, and look again.

    Pages used to be found by bare title, so a film named after an everyday word
    got the page about the word. The nightly job fills the gaps by film number."""
    from projectionist.connectors.wikipedia import is_about_title

    wrong = [
        (row["id"],)
        for row in conn.execute(
            "SELECT id, year, media_type, long_synopsis FROM library_items "
            "WHERE synopsis_source = 'wikipedia' AND COALESCE(long_synopsis, '') != ''"
        ).fetchall()
        if not is_about_title(row["long_synopsis"], year=row["year"], media_type=row["media_type"])
    ]
    conn.executemany(
        "UPDATE library_items SET long_synopsis = '', synopsis_source = '' WHERE id = ?", wrong
    )
    # Titles given up on get another try, now that they can be found by number.
    conn.execute("DELETE FROM knowledge_fetch_state WHERE kind = 'synopsis'")


_PEOPLE_REBUILD = (
    """
    CREATE TABLE people_new (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tmdb_person_id INTEGER UNIQUE,
        name TEXT NOT NULL,
        profile_url TEXT DEFAULT '',
        created_at REAL NOT NULL
    )
    """,
    "INSERT INTO people_new SELECT id, tmdb_person_id, name, profile_url, created_at FROM people",
    "CREATE TABLE credits_kept AS SELECT * FROM credits",
    "DROP TABLE credits",
    "DROP TABLE people",
    "ALTER TABLE people_new RENAME TO people",
    """
    CREATE TABLE credits (
        item_id INTEGER NOT NULL,
        person_id INTEGER NOT NULL,
        department TEXT NOT NULL DEFAULT '',
        job TEXT NOT NULL DEFAULT '',
        character TEXT NOT NULL DEFAULT '',
        billing_order INTEGER DEFAULT 0,
        PRIMARY KEY (item_id, person_id, department, job, character),
        FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE,
        FOREIGN KEY(person_id) REFERENCES people(id) ON DELETE CASCADE
    )
    """,
    "INSERT INTO credits SELECT item_id, person_id, department, job, character, billing_order FROM credits_kept",
    "DROP TABLE credits_kept",
    "CREATE INDEX idx_people_name ON people(name)",
    "CREATE INDEX idx_credits_person ON credits(person_id)",
    "CREATE INDEX idx_credits_item ON credits(item_id)",
)


def _people_from_plex(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Our own numbers for titles and people, with each service's id beside them.

    People no longer need a TMDB number. ``credits`` is set aside while ``people`` is
    rebuilt: dropping ``people`` under it would delete every credit."""
    if "facts_from" not in db._table_columns(conn, "library_items"):
        conn.execute("ALTER TABLE library_items ADD COLUMN facts_from TEXT NOT NULL DEFAULT ''")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS external_ids (
            kind TEXT NOT NULL CHECK (kind IN ('title', 'person')),
            entity_id INTEGER NOT NULL,
            source TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (kind, entity_id, source)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_external_ids_value ON external_ids(kind, source, value)")
    conn.execute(
        """
        INSERT OR IGNORE INTO external_ids (kind, entity_id, source, value)
        SELECT 'title', id, 'plex', rating_key FROM library_items WHERE COALESCE(rating_key, '') != ''
        UNION ALL SELECT 'title', id, 'imdb', imdb_id FROM library_items WHERE COALESCE(imdb_id, '') != ''
        UNION ALL SELECT 'title', id, 'tmdb', tmdb_id FROM library_items WHERE tmdb_id IS NOT NULL
        UNION ALL SELECT 'title', id, 'tvdb', tvdb_id FROM library_items WHERE tvdb_id IS NOT NULL
        """
    )
    needs_number = any(
        row["name"] == "tmdb_person_id" and row["notnull"] for row in conn.execute("PRAGMA table_info(people)")
    )
    if needs_number:
        # One transaction: stopped halfway, the old tables are still there.
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        for statement in _PEOPLE_REBUILD:
            conn.execute(statement)
    for table, kind in (("library_items", "title"), ("people", "person")):
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS external_ids_{kind}_gone AFTER DELETE ON {table} "
            f"BEGIN DELETE FROM external_ids WHERE kind = '{kind}' AND entity_id = OLD.id; END"
        )


def _shelf(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Pages the curator has read, and when each title's Wikidata facts were read."""
    del db
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS shelf_pages (
            page TEXT PRIMARY KEY,
            revision INTEGER NOT NULL DEFAULT 0,
            sections TEXT NOT NULL,
            read_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reference_facts (
            item_id INTEGER PRIMARY KEY REFERENCES library_items(id) ON DELETE CASCADE,
            series TEXT NOT NULL DEFAULT '',
            read_at REAL NOT NULL
        );
        """
    )


def _tmdb_leftovers(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """A library filled by an older version holds TMDB's data. Note the moment, so that the
    clean-up knows what is old, and the plot lines a model wrote from it."""
    del db
    conn.execute("CREATE TABLE IF NOT EXISTS tmdb_loglines (item_id INTEGER PRIMARY KEY)")
    if conn.execute("SELECT 1 FROM library_items LIMIT 1").fetchone() is None:
        return
    conn.execute(
        "INSERT OR IGNORE INTO curator_system_config (config_key, config_value) VALUES ('tmdb_leftovers', ?)",
        (json.dumps({"since": time.time()}),),
    )
    conn.execute(
        "INSERT OR IGNORE INTO tmdb_loglines SELECT id FROM library_items WHERE COALESCE(llm_logline, '') != ''"
    )


def _build_migrations() -> List[Migration]:
    def wrap(method_name: str) -> MigrationFn:
        def _run(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
            getattr(db, method_name)(conn)

        return _run

    return [
        (1, "chat_lens_columns", wrap("_migrate_chat_lens_columns")),
        (2, "chat_thread_columns", wrap("_migrate_chat_thread_columns")),
        (3, "service_integrations_certified", wrap("_migrate_service_integrations_certified")),
        (4, "context_tables", wrap("_migrate_context_tables")),
        (5, "persona_columns", wrap("_migrate_persona_columns")),
        (6, "library_intelligence", wrap("_migrate_library_intelligence")),
        (7, "library_indexes", wrap("_migrate_library_indexes")),
        (8, "phase0_tables", wrap("_migrate_phase0_tables")),
        (9, "multi_user_columns_pre_phase4", wrap("_migrate_multi_user_columns")),
        (10, "phase4_tables", wrap("_migrate_phase4_tables")),
        (11, "multi_user_columns_post_phase4", wrap("_migrate_multi_user_columns")),
        (12, "rating_prompt_user_scope", wrap("_migrate_rating_prompt_user_scope")),
        (13, "embeddings_content_hash", wrap("_migrate_embeddings_content_hash")),
        (14, "curated_lists", wrap("_migrate_curated_lists")),
        (15, "grooming_action_log", wrap("_migrate_grooming_action_log")),
        (16, "weekly_digests", wrap("_migrate_weekly_digests")),
        (17, "media_issues", wrap("_migrate_media_issues")),
        (18, "persona_templates", wrap("_migrate_persona_templates")),
        (19, "recommendations", wrap("_migrate_recommendations")),
        (20, "notifications", wrap("_migrate_notifications")),
        (21, "taste_engagement", wrap("_migrate_taste_engagement")),
        (22, "access_requests", wrap("_migrate_access_requests")),
        (23, "invites", wrap("_migrate_invites")),
        (24, "saved_library", wrap("_migrate_saved_library")),
        (25, "library_metadata_enrichment", wrap("_migrate_library_metadata_enrichment")),
        (26, "people_credits", wrap("_migrate_people_credits")),
        (27, "plot_text_columns", wrap("_migrate_plot_text_columns")),
        (28, "long_synopsis_columns", wrap("_migrate_long_synopsis_columns")),
        (29, "embeddings_model", wrap("_migrate_embeddings_model")),
        (30, "item_neighbors", wrap("_migrate_item_neighbors")),
        (31, "title_relations", wrap("_migrate_title_relations")),
        (32, "curator_memory", wrap("_migrate_curator_memory")),
        (33, "ephemeral_plex_collections", wrap("_migrate_ephemeral_plex_collections")),
        (34, "fk_orphan_cleanup", _cleanup_fk_orphans),
        (35, "credential_marker_rename", _rename_credential_marker),
        (36, "drop_agent_blueprints", _drop_agent_blueprints),
        (37, "library_graph_fk_orphan_cleanup", _cleanup_library_graph_fk_orphans),
        (38, "acquisition_exclusions", wrap("_migrate_acquisition_exclusions")),
        (39, "show_file_size_rollups", _backfill_show_file_size_rollups),
        (40, "llm_usage", wrap("_migrate_llm_usage")),
        (41, "holiday_calendar", wrap("_migrate_holiday_calendar")),
        (42, "notification_library_share_kind", wrap("_migrate_notification_library_share_kind")),
        (43, "closed_loop_augmentation", wrap("_migrate_closed_loop_augmentation")),
        (44, "watch_event_ledger", wrap("_migrate_watch_event_ledger")),
        (45, "watch_sessions_completions", wrap("_migrate_watch_sessions_completions")),
        (46, "year_in_review", wrap("_migrate_year_in_review")),
        (47, "persona_nicknames", wrap("_migrate_persona_nicknames")),
        (48, "drop_guest_role", wrap("_migrate_drop_guest_role")),
        (49, "session_revocation", wrap("_migrate_session_revocation")),
        (50, "library_episodes_added_at", wrap("_migrate_library_episodes_added_at")),
        (51, "weather_location", wrap("_migrate_weather_location")),
        (52, "knowledge_fetch_state", wrap("_migrate_knowledge_fetch_state")),
        (53, "holiday_rail_curator_notes", wrap("_migrate_holiday_rail_curator_notes")),
        (54, "holiday_rail_shelf_mode", wrap("_migrate_holiday_rail_shelf_mode")),
        (55, "library_media_added_index", _library_media_added_index),
        (56, "notification_read_at", _notification_read_at),
        (57, "item_neighbors_explainable", _item_neighbors_explainable),
        (58, "library_episodes_summary", _library_episodes_summary),
        (59, "user_default_page", wrap("_migrate_user_default_page")),
        (60, "owner_ops", wrap("_migrate_owner_ops")),
        (61, "youth_guardrails", _youth_guardrails),
        (62, "member_autoconfirm_adds", _member_autoconfirm_adds),
        (63, "drop_interaction_telemetry", _drop_interaction_telemetry),
        (64, "subtitle_state", _subtitle_state),
        (65, "release2_highs", _release2_highs),
        (66, "apple_tv_devices", _apple_tv_devices),
        (67, "explore_default_home", wrap("_migrate_explore_default_home")),
        (68, "paired_device_kind", _paired_device_kind),
        (69, "session_approvals", _session_approvals),
        (70, "timeline_files", _timeline_files),
        (71, "totp_secrets", wrap("_migrate_totp_secrets")),
        (72, "sign_in_clients", _sign_in_clients),
        (73, "holiday_shelf_theme", wrap("_migrate_holiday_shelf_theme")),
        (74, "play_through_just_for_me", _play_through_just_for_me),
        (75, "ui_new_look", _ui_new_look),
        (76, "user_title_progress", _user_title_progress),
        (77, "household_messages", _household_messages),
        (78, "device_code_sign_in", _device_code_sign_in),
        (79, "user_notification_prefs", _user_notification_prefs),
        (80, "playback_prefs", _playback_prefs),
        (81, "invite_curator", _invite_curator),
        (82, "curated_list_sharing", _curated_list_sharing),
        (83, "library_episodes_markers_and_thumb", _library_episodes_markers_and_thumb),
        (84, "arrival_events", _arrival_events),
        (85, "notification_new_episode_kind", _notification_new_episode_kind),
        (86, "library_episodes_season_rating_key", _library_episodes_season_rating_key),
        (87, "live_ota", _live_ota),
        (88, "live_ota_guide", _live_ota_guide),
        (89, "curated_list_item_identity_repair", _curated_list_item_identity_repair),
        (90, "curated_list_item_modules", _curated_list_item_modules),
        (91, "live_studio", _live_studio),
        (92, "play_events", _play_events),
        (93, "live_block_labels", _live_block_labels),
        (94, "live_curator", _live_curator),
        (95, "live_airing_layout", _live_airing_layout),
        (96, "live_tunes", _live_tunes),
        (97, "playback_sessions", _playback_sessions),
        (98, "chat_messages_session_created", _chat_messages_session_created),
        (99, "pairing_secrets_cleared", _pairing_secrets_cleared),
        (100, "attention_dismissals", _attention_dismissals),
        (101, "you_server", _you_server),
        (102, "push_and_approvals", _push_and_approvals),
        (103, "owner_code_step", _owner_code_step),
        (104, "youth_grants", _youth_grants),
        (105, "held_requests", _held_requests),
        (106, "owner_code_set_at", _owner_code_set_at),
        (107, "curator_picks", _curator_picks),
        (108, "curator_turns", _curator_turns),
        (109, "feedback_reason", _feedback_reason),
        (110, "clear_wrong_synopses", _clear_wrong_synopses),
        (111, "people_from_plex", _people_from_plex),
        (112, "shelf", _shelf),
        (113, "tmdb_leftovers", _tmdb_leftovers),
        (114, "notification_kinds", _notification_kinds),
        (115, "credential_hardening", _credential_hardening),
        (116, "linked_accounts", _linked_accounts),
        (117, "screens_and_rooms", _screens_and_rooms),
        (118, "passkeys", _passkeys),
        (119, "method_reminder", _method_reminder),
    ]


MIGRATIONS: List[Migration] = _build_migrations()
CURRENT_SCHEMA_VERSION = MIGRATIONS[-1][0] if MIGRATIONS else 0


def run_migrations(db: "SchemaMigrationsMixin", conn: sqlite3.Connection) -> None:
    """Apply SCHEMA bootstrap + ordered migrations; record versions."""
    _ensure_schema_version_table(conn)
    conn.executescript(SCHEMA)
    applied = _applied_versions(conn)
    for version, name, fn in MIGRATIONS:
        if version in applied:
            continue
        logger.debug("Applying schema migration %s: %s", version, name)
        fn(db, conn)
        _record_version(conn, version, name)
        applied.add(version)
    db._seed_defaults(conn)
    # Idempotent: insert missing builtins and repair nickname/name from seeds.
    # INSERT OR IGNORE alone leaves stale nicknames after seed updates.
    db._seed_builtin_persona_templates(conn)
    # Idempotent data backfill: custom singleton persona → shared template.
    # Must run every boot (not only migration 18) so values written after the
    # first open still migrate on the next Database() open.
    db._migrate_legacy_persona_to_template(conn)
