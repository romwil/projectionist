"""Linked media accounts on a Projectionist person (SEC-029).

Plex, Seerr, and later Jellyfin say what a member can play. They are not a
sign-in. The person is the account; these rows hold the library identity and
the optional token used for watchlist and personal watch state.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional


class LinkedAccountsMixin:
    def list_linked_accounts(self, user_id: str) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, provider, server_user_id, account_id, token_enc, created_at
                FROM linked_accounts
                WHERE user_id = ?
                ORDER BY provider ASC, created_at ASC
                """,
                (user_id,),
            ).fetchall()
        return [self._row_to_linked_account(row) for row in rows]

    def get_linked_account(
        self, user_id: str, provider: str
    ) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, user_id, provider, server_user_id, account_id, token_enc, created_at
                FROM linked_accounts
                WHERE user_id = ? AND provider = ?
                """,
                (user_id, provider),
            ).fetchone()
        return self._row_to_linked_account(row) if row is not None else None

    def get_linked_account_by_server_user(
        self, provider: str, server_user_id: str
    ) -> Optional[Dict[str, Any]]:
        cleaned = str(server_user_id or "").strip()
        if not cleaned:
            return None
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, user_id, provider, server_user_id, account_id, token_enc, created_at
                FROM linked_accounts
                WHERE provider = ? AND server_user_id = ?
                """,
                (provider, cleaned),
            ).fetchone()
        return self._row_to_linked_account(row) if row is not None else None

    def upsert_linked_account(
        self,
        *,
        user_id: str,
        provider: str,
        server_user_id: str,
        account_id: Optional[str] = None,
        token_enc: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Attach a media identity to a person. One server user maps to one member."""
        provider_clean = str(provider or "").strip().lower()
        server_clean = str(server_user_id or "").strip()
        if provider_clean not in {"plex", "seerr", "jellyfin"}:
            raise ValueError("Unknown linked-account provider")
        if not server_clean:
            raise ValueError("server_user_id is required")
        existing_user = self.get_user(user_id)
        if existing_user is None:
            raise ValueError("User not found")
        claimed = self.get_linked_account_by_server_user(provider_clean, server_clean)
        if claimed is not None and str(claimed["user_id"]) != str(user_id):
            raise ValueError("This Plex account is already linked to another member")
        now = time.time()
        account_clean = str(account_id or "").strip() or None
        with self.connect() as conn:
            current = conn.execute(
                """
                SELECT id, token_enc FROM linked_accounts
                WHERE user_id = ? AND provider = ?
                """,
                (user_id, provider_clean),
            ).fetchone()
            if current is None:
                conn.execute(
                    """
                    INSERT INTO linked_accounts (
                        id, user_id, provider, server_user_id, account_id, token_enc, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid.uuid4().hex,
                        user_id,
                        provider_clean,
                        server_clean,
                        account_clean,
                        token_enc,
                        now,
                    ),
                )
            else:
                kept_token = token_enc if token_enc is not None else current["token_enc"]
                conn.execute(
                    """
                    UPDATE linked_accounts
                    SET server_user_id = ?,
                        account_id = COALESCE(?, account_id),
                        token_enc = ?
                    WHERE id = ?
                    """,
                    (server_clean, account_clean, kept_token, current["id"]),
                )
        row = self.get_linked_account(user_id, provider_clean)
        assert row is not None
        return row

    def clear_linked_account_token(self, user_id: str, provider: str) -> None:
        """Unlink: drop the stored token. The owner-picked identity stays."""
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE linked_accounts
                SET token_enc = NULL
                WHERE user_id = ? AND provider = ?
                """,
                (user_id, str(provider or "").strip().lower()),
            )

    def linked_plex_user_id(self, user_id: str) -> Optional[str]:
        row = self.get_linked_account(user_id, "plex")
        if row is None:
            return None
        return str(row["server_user_id"])

    def _row_to_linked_account(self, row: Any) -> Dict[str, Any]:
        return {
            "id": str(row["id"]),
            "user_id": str(row["user_id"]),
            "provider": str(row["provider"]),
            "server_user_id": str(row["server_user_id"]),
            "account_id": str(row["account_id"]) if row["account_id"] is not None else None,
            "token_enc": str(row["token_enc"]) if row["token_enc"] is not None else None,
            "has_token": bool(row["token_enc"]),
            "created_at": float(row["created_at"] or 0),
        }
