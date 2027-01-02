"""Users, auth, watchlist-sync prefs, message feedback, connection.

Behavior-preserving split of the original ``projectionist.library.db`` module: this
mixin carries a verbatim cluster of ``Database`` methods. Composed back into the
single ``Database`` class in ``projectionist/library/db/__init__.py``.
"""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import (
    Any,
    Dict,
    Generator,
    List,
    Optional,
)

from ._connection_pool import PooledConnection, file_id
from ._shared import (
    SQLITE_BUSY_TIMEOUT_MS,
    SQLITE_SYNCHRONOUS,
    _optional_int_col,
    run_with_db_lock_retry,
)


class UsersAuthMixin:
    def get_user(self, user_id: str) -> Optional[sqlite3.Row]:
        def _read() -> Optional[sqlite3.Row]:
            with self.connect() as conn:
                return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()

        return run_with_db_lock_retry(_read, label="get_user")

    def get_user_by_plex_id(self, plex_user_id: str) -> Optional[sqlite3.Row]:
        cleaned = str(plex_user_id or "").strip()
        if not cleaned:
            return None
        with self.connect() as conn:
            linked = conn.execute(
                """
                SELECT user_id FROM linked_accounts
                WHERE provider = 'plex' AND server_user_id = ?
                """,
                (cleaned,),
            ).fetchone()
            if linked is not None:
                return conn.execute(
                    "SELECT * FROM users WHERE id = ?",
                    (str(linked["user_id"]),),
                ).fetchone()
            return conn.execute(
                "SELECT * FROM users WHERE plex_user_id = ?",
                (cleaned,),
            ).fetchone()

    def count_users_with_role(self, role: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM users WHERE role = ?",
                (role,),
            ).fetchone()
            return int(row["count"] or 0) if row else 0

    def list_users_with_role(self, role: str) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM users WHERE role = ? ORDER BY created_at ASC",
                (role,),
            ).fetchall()
        return [self._row_to_user(row) for row in rows]

    def count_users_with_plex_id(self) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM users WHERE plex_user_id IS NOT NULL",
            ).fetchone()
            return int(row["count"] or 0) if row else 0

    def upsert_plex_user(
        self,
        *,
        user_id: str,
        display_name: str,
        email: Optional[str],
        plex_user_id: str,
        role: str,
        avatar_url: Optional[str] = None,
        seerr_user_id: Optional[int] = None,
        seerr_permissions: Optional[int] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    id, display_name, email, role, plex_user_id, avatar_url,
                    seerr_user_id, seerr_permissions, created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(plex_user_id) DO UPDATE SET
                    display_name = CASE
                        WHEN users.auth_method IN ('local', 'oidc') THEN users.display_name
                        ELSE excluded.display_name
                    END,
                    email = excluded.email,
                    avatar_url = excluded.avatar_url,
                    seerr_user_id = COALESCE(excluded.seerr_user_id, users.seerr_user_id),
                    seerr_permissions = COALESCE(excluded.seerr_permissions, users.seerr_permissions),
                    last_login_at = excluded.last_login_at
                """,
                (
                    user_id,
                    display_name,
                    email,
                    role,
                    plex_user_id,
                    avatar_url,
                    seerr_user_id,
                    seerr_permissions,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM users WHERE plex_user_id = ?", (plex_user_id,)).fetchone()
        assert row is not None
        user = self._row_to_user(row)
        self.upsert_linked_account(
            user_id=str(user["id"]),
            provider="plex",
            server_user_id=str(plex_user_id),
            account_id=str(plex_user_id),
        )
        if seerr_user_id is not None:
            try:
                self.upsert_linked_account(
                    user_id=str(user["id"]),
                    provider="seerr",
                    server_user_id=str(int(seerr_user_id)),
                )
            except ValueError:
                pass
        return user

    def list_users(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM users ORDER BY created_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_user(row) for row in rows]

    def update_user_role(self, user_id: str, role: str) -> Dict[str, Any]:
        cleaned = str(role or "").strip().lower()
        if cleaned not in {"owner", "member"}:
            raise ValueError("role must be owner or member")
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            # A member's add-without-confirm never survives a role change, so a
            # later demotion can't quietly bring it back.
            conn.execute(
                "UPDATE users SET role = ?, autoconfirm_adds = 0 WHERE id = ? AND role != ?",
                (cleaned, user_id, cleaned),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def update_user_password(self, user_id: str, password_hash: str) -> Dict[str, Any]:
        """Reset a local user's password hash (env-seeded owner credential)."""
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            conn.execute(
                "UPDATE users SET password_hash = ?, session_epoch = COALESCE(session_epoch, 0) + 1 WHERE id = ?",
                (password_hash, user_id),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def set_user_totp_pending(
        self,
        user_id: str,
        *,
        secret: str,
        recovery_hashes_json: str,
    ) -> None:
        """Store a sign-in code that is not active until the person confirms it."""
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET totp_pending_secret = ?, totp_recovery_hashes = ?
                WHERE id = ?
                """,
                (secret, recovery_hashes_json, user_id),
            )

    def confirm_user_totp(self, user_id: str, *, step: int) -> None:
        """Make the pending sign-in code the one local login accepts. ``step`` is then used."""
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET totp_secret = totp_pending_secret,
                    totp_confirmed = 1,
                    totp_pending_secret = NULL,
                    totp_last_step = ?,
                    totp_set_at = ?
                WHERE id = ? AND totp_pending_secret IS NOT NULL
                """,
                (int(step), time.time(), user_id),
            )

    def reset_user_totp(self, user_id: str) -> None:
        """Forget the sign-in code and its recovery codes, and end every session."""
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET totp_secret = NULL, totp_pending_secret = NULL,
                    totp_confirmed = 0, totp_recovery_hashes = NULL,
                    totp_setup = NULL, totp_set_at = NULL,
                    session_epoch = COALESCE(session_epoch, 0) + 1
                WHERE id = ?
                """,
                (user_id,),
            )

    def swap_user_recovery_hashes(self, user_id: str, *, old: str, new: str) -> bool:
        """Spend a recovery code. False when another request spent one first."""
        with self.connect() as conn:
            cursor = conn.execute(
                "UPDATE users SET totp_recovery_hashes = ? WHERE id = ? AND totp_recovery_hashes = ?",
                (new, user_id, old),
            )
            return cursor.rowcount == 1

    def use_user_totp_step(self, user_id: str, step: int) -> bool:
        """Spend a sign-in code. False when that one, or a later one, was already used."""
        with self.connect() as conn:
            cursor = conn.execute(
                """
                UPDATE users SET totp_last_step = ?
                WHERE id = ? AND (totp_last_step IS NULL OR totp_last_step < ?)
                """,
                (int(step), user_id, int(step)),
            )
            return cursor.rowcount == 1

    def set_user_totp_setup(self, user_id: str, sealed: str) -> None:
        """A code being set up from Settings. It never touches the one in use."""
        with self.connect() as conn:
            conn.execute("UPDATE users SET totp_setup = ? WHERE id = ?", (sealed, user_id))

    def activate_user_totp(
        self, user_id: str, *, secret: str, recovery_hashes_json: str, step: int
    ) -> None:
        """Make the code set up in Settings the one this account uses.

        Replacing a working code took that code, so the new one keeps its age.
        """
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET totp_secret = ?, totp_recovery_hashes = ?, totp_last_step = ?,
                    totp_set_at = CASE WHEN totp_confirmed = 1 THEN totp_set_at ELSE ? END,
                    totp_confirmed = 1, totp_pending_secret = NULL, totp_setup = NULL
                WHERE id = ?
                """,
                (secret, recovery_hashes_json, int(step), time.time(), user_id),
            )

    def list_user_totp_secrets(self) -> List[tuple[str, str, str]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, totp_secret, totp_pending_secret FROM users"
                " WHERE totp_secret IS NOT NULL OR totp_pending_secret IS NOT NULL"
            ).fetchall()
        return [
            (str(row["id"]), column, str(row[column] or ""))
            for row in rows
            for column in ("totp_secret", "totp_pending_secret")
        ]

    def replace_user_totp_secret(self, user_id: str, column: str, *, old: str, new: str) -> bool:
        if column not in {"totp_secret", "totp_pending_secret"}:
            raise ValueError("Unknown sign-in code column")
        with self.connect() as conn:
            cursor = conn.execute(
                f"UPDATE users SET {column} = ? WHERE id = ? AND {column} = ?",
                (new, user_id, old),
            )
            return cursor.rowcount == 1

    def bump_session_epoch(self, user_id: str) -> Dict[str, Any]:
        """Invalidate every existing session token for a user ("sign out everywhere").

        Does not touch the password hash — distinct from ``update_user_password``,
        which bumps the epoch as a side effect of a credential change. Call this
        directly for an explicit "sign out everywhere" action.
        """
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            conn.execute(
                "UPDATE users SET session_epoch = COALESCE(session_epoch, 0) + 1 WHERE id = ?",
                (user_id,),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def revoke_session_jti(self, jti_hash: str, *, expires_at: float) -> None:
        """Record a hashed session jti so the cookie cannot be replayed."""
        digest = str(jti_hash or "").strip()
        if not digest:
            return
        now = time.time()

        def _write() -> None:
            with self.connect() as conn:
                conn.execute(
                    "DELETE FROM session_revocations WHERE expires_at < ?",
                    (now,),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO session_revocations (jti_hash, expires_at)
                    VALUES (?, ?)
                    """,
                    (digest, float(expires_at)),
                )

        self.run_write(_write, label="revoke_session_jti")

    def is_session_jti_revoked(self, jti_hash: str) -> bool:
        digest = str(jti_hash or "").strip()
        if not digest:
            return False
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM session_revocations WHERE jti_hash = ? AND expires_at >= ?",
                (digest, time.time()),
            ).fetchone()
        return row is not None

    def set_user_disabled(self, user_id: str, disabled: bool) -> Dict[str, Any]:
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            conn.execute(
                "UPDATE users SET disabled = ? WHERE id = ?",
                (1 if disabled else 0, user_id),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def delete_user(self, user_id: str) -> Dict[str, int]:
        """Remove the account and every registry store in one transaction.

        Rows are deleted or anonymized per ``projectionist.privacy.registry``;
        a failure part-way rolls back, so a retry never meets half an account.
        The avatar file is the caller's to remove (it lives outside the DB).
        """
        return self._erase_account_rows(user_id, account=True)

    def update_user_seerr(
        self,
        user_id: str,
        *,
        seerr_user_id: int,
        seerr_permissions: Optional[int] = None,
    ) -> Dict[str, Any]:
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            conn.execute(
                """
                UPDATE users
                SET seerr_user_id = ?, seerr_permissions = ?
                WHERE id = ?
                """,
                (seerr_user_id, seerr_permissions, user_id),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def update_user_profile(
        self,
        user_id: str,
        *,
        preferred_name: Any = ...,
        ui_font_size: Any = ...,
        ui_theme: Any = ...,
        avatar_url: Any = ...,
        notification_email: Any = ...,
        notify_channel_inbox: Any = ...,
        notify_channel_email: Any = ...,
        newsletter_opt_in: Any = ...,
        nudge_opt_in: Any = ...,
        year_in_review_opt_in: Any = ...,
        notify_channel_apprise: Any = ...,
        apprise_urls: Any = ...,
        weather_location: Any = ...,
        default_page: Any = ...,
        email_muted_kinds: Any = ...,
        play_through_just_for_me: Any = ...,
        playback: Any = ...,
        default_persona_id: Any = ...,
    ) -> Dict[str, Any]:
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            cols = self._table_columns(conn, "users")
            updates: List[str] = []
            params: List[Any] = []
            if preferred_name is not ...:
                cleaned = (preferred_name or "").strip() or None
                updates.append("preferred_name = ?")
                params.append(cleaned)
            if ui_font_size is not ...:
                cleaned_font = str(ui_font_size or "medium").strip().lower()
                if cleaned_font not in {"small", "medium", "large"}:
                    cleaned_font = "medium"
                if "ui_font_size" in cols:
                    updates.append("ui_font_size = ?")
                    params.append(cleaned_font)
            if ui_theme is not ...:
                cleaned_theme = str(ui_theme or "system").strip().lower()
                if cleaned_theme not in {"lights_up", "lights_down", "system"}:
                    cleaned_theme = "system"
                if "ui_theme" in cols:
                    updates.append("ui_theme = ?")
                    params.append(cleaned_theme)
            if avatar_url is not ... and "avatar_url" in cols:
                cleaned_avatar = (avatar_url or "").strip() or None
                updates.append("avatar_url = ?")
                params.append(cleaned_avatar)
            if notification_email is not ... and "notification_email" in cols:
                cleaned_email = (notification_email or "").strip() or None
                if cleaned_email and "@" not in cleaned_email:
                    cleaned_email = None
                updates.append("notification_email = ?")
                params.append(cleaned_email)
            if notify_channel_inbox is not ... and "notify_channel_inbox" in cols:
                updates.append("notify_channel_inbox = ?")
                params.append(1 if notify_channel_inbox else 0)
            if notify_channel_email is not ... and "notify_channel_email" in cols:
                updates.append("notify_channel_email = ?")
                params.append(1 if notify_channel_email else 0)
            if newsletter_opt_in is not ... and "newsletter_opt_in" in cols:
                updates.append("newsletter_opt_in = ?")
                params.append(1 if newsletter_opt_in else 0)
            if nudge_opt_in is not ... and "nudge_opt_in" in cols:
                updates.append("nudge_opt_in = ?")
                params.append(1 if nudge_opt_in else 0)
            if year_in_review_opt_in is not ... and "year_in_review_opt_in" in cols:
                updates.append("year_in_review_opt_in = ?")
                params.append(1 if year_in_review_opt_in else 0)
            if notify_channel_apprise is not ... and "notify_channel_apprise" in cols:
                updates.append("notify_channel_apprise = ?")
                params.append(1 if notify_channel_apprise else 0)
            if apprise_urls is not ... and "apprise_urls" in cols:
                cleaned_urls = (apprise_urls or "").strip() or None
                updates.append("apprise_urls = ?")
                params.append(cleaned_urls)
            if weather_location is not ... and "weather_place" in cols:
                if weather_location is None:
                    updates.extend(
                        ["weather_place = ?", "weather_lat = ?", "weather_lon = ?"]
                    )
                    params.extend([None, None, None])
                else:
                    place, lat, lon = weather_location
                    updates.extend(
                        ["weather_place = ?", "weather_lat = ?", "weather_lon = ?"]
                    )
                    params.extend([str(place), float(lat), float(lon)])
            if default_page is not ... and "default_page" in cols:
                # EXP-013: normalize auto/empty/invalid → explore; keep chat/explore.
                cleaned_default_page = str(default_page or "explore").strip().lower()
                if cleaned_default_page == "chat":
                    cleaned_default_page = "chat"
                elif cleaned_default_page in {"auto", "explore"}:
                    cleaned_default_page = "explore"
                else:
                    cleaned_default_page = "explore"
                updates.append("default_page = ?")
                params.append(cleaned_default_page)
            if play_through_just_for_me is not ... and "play_through_just_for_me" in cols:
                updates.append("play_through_just_for_me = ?")
                params.append(1 if play_through_just_for_me else 0)
            if playback is not ... and "playback_prefs_json" in cols:
                from projectionist.web.playback_prefs import merge_playback_prefs

                existing_keys = set(existing.keys()) if hasattr(existing, "keys") else set()
                current_raw = (
                    existing["playback_prefs_json"] if "playback_prefs_json" in existing_keys else None
                )
                merged_pb = merge_playback_prefs(current_raw, playback or {})
                updates.append("playback_prefs_json = ?")
                params.append(json.dumps(merged_pb, sort_keys=True) if merged_pb else None)
            if default_persona_id is not ... and "default_persona_id" in cols:
                cleaned_persona = str(default_persona_id or "").strip() or None
                updates.append("default_persona_id = ?")
                params.append(cleaned_persona)
            if email_muted_kinds is not ... and "email_muted_kinds" in cols:
                from projectionist.mail.unsubscribe import PROGRAM_LABELS

                kept = sorted({str(k) for k in (email_muted_kinds or []) if str(k) in PROGRAM_LABELS})
                updates.append("email_muted_kinds = ?")
                params.append(json.dumps(kept) if kept else None)
            if updates:
                params.append(user_id)
                conn.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE id = ?",
                    tuple(params),
                )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def bind_plex_user_id(
        self,
        user_id: str,
        *,
        plex_user_id: str,
        email: Optional[str] = None,
        avatar_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach a Plex identity to an existing local user. No display-name matching."""
        plex_clean = str(plex_user_id or "").strip()
        if not plex_clean:
            raise ValueError("plex_user_id is required")
        now = time.time()
        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            claimed = conn.execute(
                "SELECT id FROM users WHERE plex_user_id = ? AND id != ?",
                (plex_clean, user_id),
            ).fetchone()
            if claimed is not None:
                raise ValueError("This Plex account is already linked to another member")
            linked = conn.execute(
                """
                SELECT user_id FROM linked_accounts
                WHERE provider = 'plex' AND server_user_id = ? AND user_id != ?
                """,
                (plex_clean, user_id),
            ).fetchone()
            if linked is not None:
                raise ValueError("This Plex account is already linked to another member")
            try:
                conn.execute(
                    """
                    UPDATE users
                    SET plex_user_id = ?,
                        email = COALESCE(?, email),
                        avatar_url = COALESCE(?, avatar_url),
                        last_login_at = ?
                    WHERE id = ?
                    """,
                    (plex_clean, email, avatar_url, now, user_id),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError("This Plex account is already linked to another member") from error
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        self.upsert_linked_account(
            user_id=user_id,
            provider="plex",
            server_user_id=plex_clean,
            account_id=plex_clean,
        )
        return self._row_to_user(row)

    def create_local_user(
        self,
        *,
        user_id: str,
        display_name: str,
        password_hash: str,
        role: str = "member",
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a user who authenticates via local password."""
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    id, display_name, email, role, password_hash, auth_method,
                    created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, 'local', ?, ?)
                """,
                (user_id, display_name, email, role, password_hash, now, now),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def get_user_by_display_name(self, display_name: str) -> Optional[sqlite3.Row]:
        """Look up a local user by display_name (used as username for local auth)."""
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM users WHERE display_name = ? AND auth_method = 'local'",
                (display_name,),
            ).fetchone()

    def upsert_oidc_user(
        self,
        *,
        oidc_sub: str,
        display_name: str,
        email: Optional[str] = None,
        role: str = "member",
    ) -> Dict[str, Any]:
        """Create or update a user identified by OIDC subject claim."""
        now = time.time()
        user_id = f"oidc-{oidc_sub}"
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    id, display_name, email, role, oidc_sub, auth_method,
                    created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, 'oidc', ?, ?)
                ON CONFLICT(oidc_sub) DO UPDATE SET
                    display_name = excluded.display_name,
                    email = excluded.email,
                    last_login_at = excluded.last_login_at
                """,
                (user_id, display_name, email, role, oidc_sub, now, now),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE oidc_sub = ?", (oidc_sub,)
            ).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def get_user_by_oidc_sub(self, oidc_sub: str) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM users WHERE oidc_sub = ?", (oidc_sub,)
            ).fetchone()

    def set_user_plex_token_enc(self, user_id: str, token_enc: str) -> None:
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            conn.execute(
                "UPDATE users SET plex_token_enc = ? WHERE id = ?",
                (token_enc, user_id),
            )
            plex_id = conn.execute(
                "SELECT plex_user_id FROM users WHERE id = ?", (user_id,)
            ).fetchone()
        plex_clean = str(plex_id["plex_user_id"] or "").strip() if plex_id is not None else ""
        if plex_clean:
            self.upsert_linked_account(
                user_id=user_id,
                provider="plex",
                server_user_id=plex_clean,
                account_id=plex_clean,
                token_enc=token_enc,
            )

    def get_user_plex_token_enc(self, user_id: str) -> Optional[str]:
        linked = self.get_linked_account(user_id, "plex")
        if linked is not None and linked.get("token_enc"):
            return str(linked["token_enc"])
        with self.connect() as conn:
            row = conn.execute(
                "SELECT plex_token_enc FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if row is None or row["plex_token_enc"] is None:
            return None
        return str(row["plex_token_enc"])

    def get_watchlist_sync_prefs(self, user_id: str) -> Dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            return {
                "watchlist_sync_enabled": True,
                "watchlist_pull_on_login": True,
                "watchlist_push_on_pin": True,
                "watchlist_last_synced_at": None,
            }
        keys = set(row.keys())
        return {
            "watchlist_sync_enabled": (
                bool(int(row["watchlist_sync_enabled"]))
                if "watchlist_sync_enabled" in keys and row["watchlist_sync_enabled"] is not None
                else True
            ),
            "watchlist_pull_on_login": (
                bool(int(row["watchlist_pull_on_login"]))
                if "watchlist_pull_on_login" in keys and row["watchlist_pull_on_login"] is not None
                else True
            ),
            "watchlist_push_on_pin": (
                bool(int(row["watchlist_push_on_pin"]))
                if "watchlist_push_on_pin" in keys and row["watchlist_push_on_pin"] is not None
                else True
            ),
            "watchlist_last_synced_at": (
                float(row["watchlist_last_synced_at"])
                if "watchlist_last_synced_at" in keys and row["watchlist_last_synced_at"] is not None
                else None
            ),
            "watchlist_last_pull_total": _optional_int_col(row, keys, "watchlist_last_pull_total"),
            "watchlist_last_pull_added": _optional_int_col(row, keys, "watchlist_last_pull_added"),
            "watchlist_last_pull_updated": _optional_int_col(row, keys, "watchlist_last_pull_updated"),
            "watchlist_last_pull_unresolved": _optional_int_col(
                row, keys, "watchlist_last_pull_unresolved"
            ),
        }

    def update_watchlist_sync_prefs(
        self,
        user_id: str,
        *,
        enabled: Optional[bool] = None,
        pull_on_login: Optional[bool] = None,
        push_on_pin: Optional[bool] = None,
    ) -> Dict[str, Any]:
        with self.connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
            if existing is None:
                raise ValueError("User not found")
            if enabled is not None:
                conn.execute(
                    "UPDATE users SET watchlist_sync_enabled = ? WHERE id = ?",
                    (1 if enabled else 0, user_id),
                )
            if pull_on_login is not None:
                conn.execute(
                    "UPDATE users SET watchlist_pull_on_login = ? WHERE id = ?",
                    (1 if pull_on_login else 0, user_id),
                )
            if push_on_pin is not None:
                conn.execute(
                    "UPDATE users SET watchlist_push_on_pin = ? WHERE id = ?",
                    (1 if push_on_pin else 0, user_id),
                )
        return self.get_watchlist_sync_prefs(user_id)

    def mark_watchlist_synced(
        self,
        user_id: str,
        *,
        synced_at: Optional[float] = None,
        pull_total: Optional[int] = None,
        pull_added: Optional[int] = None,
        pull_updated: Optional[int] = None,
        pull_unresolved: Optional[int] = None,
    ) -> None:
        stamp = time.time() if synced_at is None else float(synced_at)
        with self.connect() as conn:
            cols = self._table_columns(conn, "users")
            conn.execute(
                "UPDATE users SET watchlist_last_synced_at = ? WHERE id = ?",
                (stamp, user_id),
            )
            stat_updates = {
                "watchlist_last_pull_total": pull_total,
                "watchlist_last_pull_added": pull_added,
                "watchlist_last_pull_updated": pull_updated,
                "watchlist_last_pull_unresolved": pull_unresolved,
            }
            for column, value in stat_updates.items():
                if value is not None and column in cols:
                    conn.execute(
                        f"UPDATE users SET {column} = ? WHERE id = ?",
                        (int(value), user_id),
                    )

    def _row_to_user(self, row: sqlite3.Row) -> Dict[str, Any]:
        keys = set(row.keys()) if hasattr(row, "keys") else set()
        preferred_name = None
        if "preferred_name" in keys and row["preferred_name"] is not None:
            preferred_name = str(row["preferred_name"])
        ui_font_size = "medium"
        if "ui_font_size" in keys and row["ui_font_size"] is not None:
            cleaned = str(row["ui_font_size"]).strip().lower()
            if cleaned in {"small", "medium", "large"}:
                ui_font_size = cleaned
        ui_theme = "system"
        if "ui_theme" in keys and row["ui_theme"] is not None:
            cleaned_theme = str(row["ui_theme"]).strip().lower()
            if cleaned_theme in {"lights_up", "lights_down", "system"}:
                ui_theme = cleaned_theme
        disabled = False
        if "disabled" in keys and row["disabled"] is not None:
            disabled = bool(int(row["disabled"]))
        is_youth = bool(int(row["is_youth"])) if "is_youth" in keys and row["is_youth"] is not None else False
        autoconfirm_adds = (
            not is_youth
            and "autoconfirm_adds" in keys
            and bool(int(row["autoconfirm_adds"] or 0))
        )
        seerr_user_id = int(row["seerr_user_id"]) if row["seerr_user_id"] is not None else None
        notification_email = None
        if "notification_email" in keys and row["notification_email"] is not None:
            notification_email = str(row["notification_email"])
        notify_channel_inbox = True
        if "notify_channel_inbox" in keys and row["notify_channel_inbox"] is not None:
            notify_channel_inbox = bool(int(row["notify_channel_inbox"]))
        notify_channel_email = False
        if "notify_channel_email" in keys and row["notify_channel_email"] is not None:
            notify_channel_email = bool(int(row["notify_channel_email"]))
        newsletter_opt_in = False
        if "newsletter_opt_in" in keys and row["newsletter_opt_in"] is not None:
            newsletter_opt_in = bool(int(row["newsletter_opt_in"]))
        nudge_opt_in = False
        if "nudge_opt_in" in keys and row["nudge_opt_in"] is not None:
            nudge_opt_in = bool(int(row["nudge_opt_in"]))
        year_in_review_opt_in = False
        if "year_in_review_opt_in" in keys and row["year_in_review_opt_in"] is not None:
            year_in_review_opt_in = bool(int(row["year_in_review_opt_in"]))
        notify_channel_apprise = False
        if "notify_channel_apprise" in keys and row["notify_channel_apprise"] is not None:
            notify_channel_apprise = bool(int(row["notify_channel_apprise"]))
        apprise_urls = None
        if "apprise_urls" in keys and row["apprise_urls"] is not None:
            apprise_urls = str(row["apprise_urls"]).strip() or None
        weather_place = None
        weather_lat = None
        weather_lon = None
        if "weather_place" in keys and row["weather_place"] is not None:
            weather_place = str(row["weather_place"]).strip() or None
        if "weather_lat" in keys and row["weather_lat"] is not None:
            weather_lat = float(row["weather_lat"])
        if "weather_lon" in keys and row["weather_lon"] is not None:
            weather_lon = float(row["weather_lon"])
        # EXP-013: Explore is home; legacy "auto" surfaces as explore.
        default_page = "explore"
        if "default_page" in keys and row["default_page"] is not None:
            cleaned_default_page = str(row["default_page"]).strip().lower()
            if cleaned_default_page == "chat":
                default_page = "chat"
            elif cleaned_default_page in {"auto", "explore"}:
                default_page = "explore"
        from projectionist.mail.unsubscribe import email_muted_kinds
        from projectionist.web.playback_prefs import resolve_playback_prefs

        playback = resolve_playback_prefs(
            row["playback_prefs_json"] if "playback_prefs_json" in keys else None,
            is_youth=is_youth,
        )
        default_persona_id = None
        if "default_persona_id" in keys and row["default_persona_id"] is not None:
            default_persona_id = str(row["default_persona_id"]).strip() or None

        return {
            "id": str(row["id"]),
            "display_name": str(row["display_name"]),
            "preferred_name": preferred_name,
            "default_persona_id": default_persona_id,
            "curator_id": default_persona_id,
            "email_muted_kinds": sorted(email_muted_kinds(row if "email_muted_kinds" in keys else None)),
            "ui_font_size": ui_font_size,
            "ui_theme": ui_theme,
            "email": str(row["email"]) if row["email"] is not None else None,
            "notification_email": notification_email,
            "notify_channel_inbox": notify_channel_inbox,
            "notify_channel_email": notify_channel_email,
            "newsletter_opt_in": newsletter_opt_in,
            "nudge_opt_in": nudge_opt_in,
            "year_in_review_opt_in": year_in_review_opt_in,
            "notify_channel_apprise": notify_channel_apprise,
            "apprise_urls": apprise_urls,
            "weather_place": weather_place,
            "weather_lat": weather_lat,
            "weather_lon": weather_lon,
            "default_page": default_page,
            "role": str(row["role"]),
            "disabled": disabled,
            "is_youth": is_youth,
            "autoconfirm_adds": autoconfirm_adds,
            "plex_user_id": str(row["plex_user_id"]) if row["plex_user_id"] is not None else None,
            "seerr_user_id": seerr_user_id,
            "seerr_linked": seerr_user_id is not None,
            "seerr_permissions": int(row["seerr_permissions"]) if row["seerr_permissions"] is not None else None,
            "avatar_url": str(row["avatar_url"]) if row["avatar_url"] is not None else None,
            "has_plex_token": bool(
                ("plex_token_enc" in keys and row["plex_token_enc"])
            ),
            "auth_method": str(row["auth_method"]) if "auth_method" in keys and row["auth_method"] is not None else "plex",
            "play_through_just_for_me": (
                "play_through_just_for_me" in keys and bool(int(row["play_through_just_for_me"] or 0))
            ),
            "playback": playback,
            "session_epoch": (
                int(row["session_epoch"])
                if "session_epoch" in keys and row["session_epoch"] is not None
                else 0
            ),
            "created_at": float(row["created_at"]),
            "last_login_at": float(row["last_login_at"]) if row["last_login_at"] is not None else None,
        }

    def get_chat_message(self, message_id: str) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute("SELECT * FROM chat_messages WHERE id = ?", (message_id,)).fetchone()

    def upsert_message_feedback(
        self,
        *,
        feedback_id: str,
        message_id: str,
        session_id: str,
        user_id: Optional[str],
        feedback_type: str,
        excerpt: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO message_feedback (
                    id, message_id, session_id, user_id, feedback_type, excerpt, created_at, reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id, user_id) DO UPDATE SET
                    feedback_type = excluded.feedback_type,
                    excerpt = excluded.excerpt,
                    created_at = excluded.created_at,
                    reason = excluded.reason
                """,
                (feedback_id, message_id, session_id, user_id, feedback_type, excerpt, now, reason),
            )
            row = conn.execute(
                """
                SELECT * FROM message_feedback
                WHERE message_id = ? AND (
                    (user_id IS NULL AND ? IS NULL) OR user_id = ?
                )
                """,
                (message_id, user_id, user_id),
            ).fetchone()
        assert row is not None
        return {
            "id": str(row["id"]),
            "message_id": str(row["message_id"]),
            "session_id": str(row["session_id"]),
            "user_id": str(row["user_id"]) if row["user_id"] is not None else None,
            "feedback": str(row["feedback_type"]),
            "excerpt": str(row["excerpt"] or ""),
            "reason": row["reason"],
            "created_at": float(row["created_at"]),
        }

    def list_message_feedback(
        self,
        session_id: str,
        *,
        user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    """
                    SELECT * FROM message_feedback
                    WHERE session_id = ? AND user_id IS NULL
                    ORDER BY created_at ASC
                    """,
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM message_feedback
                    WHERE session_id = ? AND user_id = ?
                    ORDER BY created_at ASC
                    """,
                    (session_id, user_id),
                ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "message_id": str(row["message_id"]),
                "session_id": str(row["session_id"]),
                "user_id": str(row["user_id"]) if row["user_id"] is not None else None,
                "feedback": str(row["feedback_type"]),
                "excerpt": str(row["excerpt"] or ""),
                "reason": row["reason"],
                "created_at": float(row["created_at"]),
            }
            for row in rows
        ]

    def delete_message_feedback(
        self,
        message_id: str,
        *,
        user_id: Optional[str] = None,
    ) -> bool:
        with self.connect() as conn:
            if user_id is None:
                cursor = conn.execute(
                    """
                    DELETE FROM message_feedback
                    WHERE message_id = ? AND user_id IS NULL
                    """,
                    (message_id,),
                )
            else:
                cursor = conn.execute(
                    """
                    DELETE FROM message_feedback
                    WHERE message_id = ? AND user_id = ?
                    """,
                    (message_id, user_id),
                )
            return cursor.rowcount > 0

    def ensure_seed_data(self) -> None:
        with self.connect() as conn:
            self._seed_builtin_persona_templates(conn)
            self._seed_defaults(conn)

    def _open_connection(self) -> sqlite3.Connection:
        # timeout is seconds; check_same_thread=False allows FastAPI worker threads
        # to share Database instances (each call still gets its own connection).
        # A missing path is a new install only while the schema is first built:
        # this connect creates the file, and migration writes it immediately.
        # After that, a missing file stays missing. Recreating it would hide a
        # renamed or deleted database behind an empty one. An existing file is
        # opened with mode=rw so a diagnostic-style reopen cannot create a sibling.
        if self.path.is_file():
            from projectionist.dbfiles import open_existing_database

            conn = open_existing_database(
                self.path,
                timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                check_same_thread=False,
                factory=PooledConnection,
            )
        elif getattr(self, "_connection_pool", None) is None:
            conn = sqlite3.connect(
                self.path,
                timeout=SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                check_same_thread=False,
                factory=PooledConnection,
            )
        else:
            raise FileNotFoundError(self.path)
        conn.file_id = file_id(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {int(SQLITE_BUSY_TIMEOUT_MS)}")
        # WAL lets readers proceed while a writer commits; persistent on the DB file.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=1000")
        # NORMAL with WAL is a common Unraid/NAS tradeoff: much less fsync cost than
        # FULL, with only a small window of loss on abrupt power failure mid-commit.
        conn.execute(f"PRAGMA synchronous={SQLITE_SYNCHRONOUS}")
        # Enforce declared FOREIGN KEY clauses (M1). Orphan cleanup runs in migrations.
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    @contextmanager
    def connect(self, *, reuse: bool = True) -> Generator[sqlite3.Connection, None, None]:
        """A WAL connection of the caller's own, for as long as the block runs.

        Concurrent reads stay on the caller thread. Mutating hot paths should use
        ``run_write`` so commits are owned by the dedicated write serializer.
        Connections are kept open between callers (see ``_connection_pool``); pass
        ``reuse=False`` when the block changes a setting that outlives it, such as
        ``PRAGMA secure_delete``.
        """
        pool = self._connection_pool if reuse else None
        conn = (pool.take() if pool is not None else None) or self._open_connection()
        clean = False
        try:
            yield conn
            conn.commit()
            clean = True
        except Exception:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            if clean and pool is not None:
                pool.give_back(conn)
            else:
                conn.close()

