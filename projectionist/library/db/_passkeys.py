"""Stored passkeys. The private key never leaves the person's device."""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional


class PasskeysMixin:
    def list_passkeys(self, user_id: str) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, name, credential_id, rp_id, created_at, last_used_at
                FROM passkeys
                WHERE user_id = ?
                ORDER BY created_at ASC
                """,
                (user_id,),
            ).fetchall()
        return [self._row_to_passkey(row) for row in rows]

    def get_passkey_by_credential(self, credential_id: bytes) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, user_id, name, credential_id, public_key, sign_count, rp_id,
                       created_at, last_used_at
                FROM passkeys
                WHERE credential_id = ?
                """,
                (credential_id,),
            ).fetchone()
        return self._row_to_passkey(row, secrets=True) if row is not None else None

    def insert_passkey(
        self,
        *,
        user_id: str,
        name: str,
        credential_id: bytes,
        public_key: bytes,
        sign_count: int,
        rp_id: str,
    ) -> Dict[str, Any]:
        passkey_id = str(uuid.uuid4())
        now = time.time()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO passkeys (
                    id, user_id, name, credential_id, public_key, sign_count, rp_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (passkey_id, user_id, name, credential_id, public_key, int(sign_count), rp_id, now),
            )
        return {
            "id": passkey_id,
            "user_id": user_id,
            "name": name,
            "rp_id": rp_id,
            "created_at": now,
        }

    def update_passkey_sign_count(self, passkey_id: str, sign_count: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE passkeys SET sign_count = ?, last_used_at = ? WHERE id = ? AND sign_count < ?",
                (int(sign_count), time.time(), passkey_id, int(sign_count)),
            )

    def delete_passkey(self, user_id: str, passkey_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM passkeys WHERE id = ? AND user_id = ?",
                (passkey_id, user_id),
            )
            return cur.rowcount > 0

    def user_has_passkey(self, user_id: str) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM passkeys WHERE user_id = ? LIMIT 1",
                (user_id,),
            ).fetchone()
        return row is not None

    def method_reminder_skipped(self, user_id: str) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM method_reminder_skip WHERE user_id = ? LIMIT 1",
                (user_id,),
            ).fetchone()
        return row is not None

    def skip_method_reminder(self, user_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO method_reminder_skip (user_id, skipped_at)
                VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET skipped_at = excluded.skipped_at
                """,
                (user_id, time.time()),
            )

    def _row_to_passkey(self, row: Any, *, secrets: bool = False) -> Dict[str, Any]:
        payload = {
            "id": str(row["id"]),
            "user_id": str(row["user_id"]),
            "name": str(row["name"] or "Passkey"),
            "rp_id": str(row["rp_id"] or ""),
            "created_at": float(row["created_at"] or 0),
            "last_used_at": float(row["last_used_at"] or 0) if row["last_used_at"] is not None else None,
        }
        if secrets:
            payload["credential_id"] = bytes(row["credential_id"])
            payload["public_key"] = bytes(row["public_key"])
            payload["sign_count"] = int(row["sign_count"] or 0)
        return payload
