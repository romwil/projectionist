"""Apple TV sign-in codes, device credentials, and one throw intent per TV.

JSON the Apple TV client must match
------------------------------------
``POST /api/devices/pair/issue`` and ``POST /api/devices/pair/rotate`` (unsigned).
Rotate body is ``{"pending_id": "<id>"}``. Success::

    {"pending_id", "code", "expires_in_minutes", "expires_at", "status": "pending"}

``code`` is ``XXXX-XXXX`` from an alphabet with no 0, O, 1, or I.
``expires_in_minutes`` is the full lifetime (5). ``expires_at`` is unix seconds.
No ``credential`` field.

``GET /api/devices/pair/pending/{pending_id}`` (unsigned). Waiting::

    {"status": "pending", "pending_id", "expires_in_minutes", "expires_at"}

First poll after claim::

    {"status": "claimed", "pending_id", "device_id", "credential", "member"}

``member`` is ``{"id", "display_name", "role", "is_youth"}``.
``credential`` is returned once. Later polls are HTTP 410::

    {"status": "issue_again", "detail": ISSUE_AGAIN_DETAIL}

Unknown pending ids use that same 410 body. Rotate of an unknown or
already-claimed pending id does too. Rotate of an expired, still-unclaimed
pending id mints a new code on the same id.

``POST /api/devices/pair/claim`` (cookie session). Body ``{"code": "..."}``.
Success has ``status``, ``device_id``, ``label``, ``pending_id`` and no
credential. The browser keeps ``curatorx_session``.

Later member calls send ``Authorization: Bearer <credential>``.
A revoked credential is HTTP 401 ``{"detail": DEVICE_REVOKED_DETAIL}``.

``POST /api/devices/{id}/throw`` (cookie session). One intent, replaced by
the next throw. Title body::

    {"kind": "title", "media_type": "movie"|"show", "item_id", "id_type": "rating_key"}

Station body: ``{"kind": "station", "station_id": "..."}``.

``GET /api/devices/me/intent`` (device bearer) returns ``{"intent": null}`` or
the intent once, then null. Title intent fields: ``id``, ``kind``,
``media_type``, ``item_id``, ``id_type``. Station intent fields: ``id``,
``kind``, ``station_id``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from typing import Any, Dict, Optional

from projectionist.library.db._shared import begin_immediate

PAIR_CODE_TTL_SECONDS = 5 * 60
PAIR_CODE_TTL_MINUTES = 5
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
BROWSER_CODE_LENGTH = 6
DEFAULT_LABEL = "Apple TV"
BROWSER_DEFAULT_LABEL = "Browser"
CREDENTIAL_PREFIX = "cxd_"

ISSUE_AGAIN_DETAIL = "This code is no longer valid. Show a new one."
CLAIM_INVALID_DETAIL = "That code isn’t right. Check the device and try again."
CLAIM_EXPIRED_DETAIL = "That code ran out. Ask the device for a new one."
CLAIM_USED_DETAIL = "That code was already used."
COOKIE_ONLY_DETAIL = "Approving needs a browser sign-in. Open this on the web."
CLAIM_LOCK_FAILURES = 5
BROWSER_EXPIRED_DETAIL = "This sign-in code has expired. Request a new code."
BROWSER_INVALID_DETAIL = (
    "That code is not valid. Check the code on the other screen or request a new one."
)
BROWSER_USED_DETAIL = "That code was already used."
DEVICE_REVOKED_DETAIL = "This Apple TV was removed. Enter a new code in Projectionist."
THROW_UNPAIRED_DETAIL = "That Apple TV is not paired."
THROW_REVOKED_DETAIL = (
    "That Apple TV was removed. It needs a new code before you can send something to it."
)
YOUTH_TITLE_DETAIL = "That title is above this Apple TV's rating limit."
YOUTH_STATION_DETAIL = "That station is above this Apple TV's rating limit."
TITLE_MISSING_DETAIL = "That title is not in the library."
TITLE_HIDDEN_DETAIL = "Title not available"
INTENT_NOT_TV_DETAIL = "Sign in from the Apple TV to read what was sent to it."
REVOKE_FORBIDDEN_DETAIL = (
    "Only the household owner, or the person this TV is signed in as, can remove it."
)
ALREADY_REVOKED_DETAIL = "That Apple TV was already removed."

_PENDING_ID = re.compile(r"^[A-Za-z0-9_-]{16,80}$")
_BROWSER_POLL_TOKEN = re.compile(r"^[A-Za-z0-9_-]{24,80}$")
_DEVICE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class DevicePairError(Exception):
    """Plain-language pairing or throw failure."""

    def __init__(self, detail: str, *, status_code: int = 400) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = int(status_code)


def _now() -> float:
    return time.time()


def hash_secret_legacy(value: str) -> str:
    """Unsalted SHA-256, kept for one release so existing device rows still match."""
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def hash_secret(value: str) -> str:
    """HMAC-SHA256 of a device, pair, or poll secret, keyed by the session secret (SEC-048)."""
    from projectionist.web.session_tokens import resolve_session_secret

    return hmac.new(
        resolve_session_secret().encode("utf-8"),
        str(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def secret_hash_candidates(value: str) -> tuple[str, ...]:
    current = hash_secret(value)
    legacy = hash_secret_legacy(value)
    if current == legacy:
        return (current,)
    return (current, legacy)


def hashes_match(stored: str, value: str) -> bool:
    stored_text = str(stored or "")
    return any(hmac.compare_digest(stored_text, candidate) for candidate in secret_hash_candidates(value))


PAIR_KINDS = frozenset({"tv", "iphone", "ipad", "mac"})
_KIND_DEFAULT_LABEL = {
    "tv": DEFAULT_LABEL,
    "iphone": "iPhone",
    "ipad": "iPad",
    "mac": "Mac",
}


def clean_kind(raw: Optional[str], *, default: str = "tv") -> str:
    kind = str(raw or "").strip().lower()
    if kind in PAIR_KINDS:
        return kind
    return default


def _pending_by_id(conn: Any, raw_id: str, purpose: Optional[str] = None) -> Any:
    for digest in secret_hash_candidates(raw_id):
        if purpose:
            row = conn.execute(
                "SELECT * FROM device_pair_pending WHERE id = ? AND purpose = ?",
                (digest, purpose),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM device_pair_pending WHERE id = ?",
                (digest,),
            ).fetchone()
        if row is not None:
            return row
    return None


def _pending_by_code(conn: Any, normalized: str, purpose: str) -> Any:
    for digest in secret_hash_candidates(normalized):
        row = conn.execute(
            "SELECT * FROM device_pair_pending WHERE code_hash = ? AND purpose = ?",
            (digest, purpose),
        ).fetchone()
        if row is not None:
            return row
    return None


def _device_by_credential(conn: Any, secret: str, columns: str) -> Any:
    for digest in secret_hash_candidates(secret):
        row = conn.execute(
            f"SELECT {columns} FROM paired_devices WHERE credential_hash = ?",
            (digest,),
        ).fetchone()
        if row is not None:
            if digest != hash_secret(secret):
                conn.execute(
                    "UPDATE paired_devices SET credential_hash = ? WHERE credential_hash = ?",
                    (hash_secret(secret), digest),
                )
            return row
    return None


def _device_credential(row_id: str, device_id: str) -> str:
    """The credential for one approved sign-in, made again when the TV collects it.

    It is worked out from the household's session secret, which is not in the
    database, so nothing usable is stored in between (SEC-049).
    """
    from projectionist.web.session_tokens import resolve_session_secret

    digest = hmac.new(
        resolve_session_secret().encode("utf-8"),
        f"device-credential:{row_id}:{device_id}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return CREDENTIAL_PREFIX + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def normalize_code(raw: str) -> str:
    return "".join(ch for ch in str(raw or "").upper() if ch.isalnum())


def code_is_well_formed(normalized: str) -> bool:
    if len(normalized) != CODE_LENGTH:
        return False
    return all(ch in CODE_ALPHABET for ch in normalized)


def format_code(normalized: str) -> str:
    return f"{normalized[:4]}-{normalized[4:]}"


def browser_code_is_well_formed(normalized: str) -> bool:
    if len(normalized) != BROWSER_CODE_LENGTH:
        return False
    return all(ch in CODE_ALPHABET for ch in normalized)


def format_browser_code(normalized: str) -> str:
    return f"{normalized[:3]}-{normalized[3:]}"


def clean_label(raw: Optional[str], *, default: str = DEFAULT_LABEL) -> str:
    text = " ".join(str(raw or "").split())
    if not text:
        return default
    return text[:40]


def _issue_again() -> Dict[str, Any]:
    return {"http": 410, "body": {"status": "issue_again", "detail": ISSUE_AGAIN_DETAIL}}


def _browser_expired() -> Dict[str, Any]:
    return {"http": 410, "body": {"status": "expired", "detail": BROWSER_EXPIRED_DETAIL}}


def _new_code(conn: Any, length: int = CODE_LENGTH) -> str:
    for _ in range(8):
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))
        taken = False
        for digest in secret_hash_candidates(raw):
            if conn.execute(
                "SELECT 1 FROM device_pair_pending WHERE code_hash = ?",
                (digest,),
            ).fetchone():
                taken = True
                break
        if not taken:
            return raw
    raise DevicePairError("Could not make a sign-in code. Try again.", status_code=503)


def _purge_stale_pending(conn: Any, now: float) -> None:
    cutoff = now - 3600
    conn.execute(
        """
        DELETE FROM device_pair_pending
        WHERE (claimed_at IS NULL AND expires_at < ?)
           OR (claimed_at IS NOT NULL AND claimed_at < ?)
        """,
        (cutoff, cutoff),
    )


def issue_pair(
    db: Any,
    *,
    label: Optional[str] = None,
    asked_from: Optional[str] = None,
    kind: Optional[str] = None,
) -> Dict[str, Any]:
    """Start an unsigned sign-in. The response never includes a credential."""
    device_kind = clean_kind(kind)
    cleaned = clean_label(label, default=_KIND_DEFAULT_LABEL.get(device_kind, DEFAULT_LABEL))
    now = _now()
    expires_at = now + PAIR_CODE_TTL_SECONDS
    pending_id = secrets.token_urlsafe(18)

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            _purge_stale_pending(conn, now)
            raw = _new_code(conn)
            conn.execute(
                """
                INSERT INTO device_pair_pending (
                    id, code_hash, expires_at, created_at, label, asked_from, kind
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    hash_secret(pending_id),
                    hash_secret(raw),
                    expires_at,
                    now,
                    cleaned,
                    asked_from,
                    device_kind,
                ),
            )
            return {
                "pending_id": pending_id,
                "code": format_code(raw),
                "expires_in_minutes": PAIR_CODE_TTL_MINUTES,
                "expires_at": int(expires_at),
                "status": "pending",
            }

    return db.run_write(_write, label="device_pair_issue")


def rotate_pair(db: Any, pending_id: str, *, asked_from: Optional[str] = None) -> Dict[str, Any]:
    """Replace the code on an unclaimed pending sign-in, including an expired one."""
    pending = str(pending_id or "").strip()
    if not _PENDING_ID.match(pending):
        return _issue_again()
    now = _now()
    expires_at = now + PAIR_CODE_TTL_SECONDS

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _pending_by_id(conn, pending, "tv")
            if row is None or row["claimed_at"] is not None:
                return _issue_again()
            row_id = str(row["id"])
            raw = _new_code(conn)
            conn.execute(
                """
                UPDATE device_pair_pending
                SET code_hash = ?, expires_at = ?, created_at = ?, asked_from = ?
                WHERE id = ? AND purpose = 'tv' AND claimed_at IS NULL
                """,
                (hash_secret(raw), expires_at, now, asked_from, row_id),
            )
            return {
                "http": 200,
                "body": {
                    "pending_id": pending,
                    "code": format_code(raw),
                    "expires_in_minutes": PAIR_CODE_TTL_MINUTES,
                    "expires_at": int(expires_at),
                    "status": "pending",
                },
            }

    return db.run_write(_write, label="device_pair_rotate")


def poll_pending(db: Any, pending_id: str) -> Dict[str, Any]:
    """Waiting, the credential once, or issue-again."""
    pending = str(pending_id or "").strip()
    if not _PENDING_ID.match(pending):
        return _issue_again()
    now = _now()

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _pending_by_id(conn, pending, "tv")
            if row is None or row["consumed_at"] is not None:
                return _issue_again()
            row_id = str(row["id"])
            if row["claimed_at"] is None:
                if float(row["expires_at"]) <= now:
                    return _issue_again()
                remaining = float(row["expires_at"]) - now
                minutes = max(1, int((remaining + 59) // 60))
                return {
                    "http": 200,
                    "body": {
                        "status": "pending",
                        "pending_id": pending,
                        "expires_in_minutes": minutes,
                        "expires_at": int(row["expires_at"]),
                    },
                }
            # The TV asks every two seconds. One that comes back later starts again.
            if now > float(row["claimed_at"]) + PAIR_CODE_TTL_SECONDS:
                return _issue_again()
            credential = _device_credential(row_id, str(row["device_id"]))
            if not hashes_match(str(row["credential_hash"] or ""), credential):
                return _issue_again()
            member = conn.execute(
                "SELECT 1 FROM users WHERE id = ?", (str(row["user_id"]),)
            ).fetchone()
            if member is None:
                return _issue_again()
            cursor = conn.execute(
                """
                UPDATE device_pair_pending
                SET consumed_at = ?
                WHERE id = ? AND consumed_at IS NULL
                """,
                (now, row_id),
            )
            if int(cursor.rowcount or 0) != 1:
                return _issue_again()
            # Paired only now: an approved TV that never comes is not a device.
            device_kind = clean_kind(row["kind"] if "kind" in row.keys() else None)
            conn.execute(
                """
                INSERT INTO paired_devices (
                    id, user_id, label, credential_hash, created_at, kind
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    str(row["device_id"]),
                    str(row["user_id"]),
                    str(row["label"] or DEFAULT_LABEL),
                    hash_secret(credential),
                    now,
                    device_kind,
                ),
            )
            return {
                "http": 200,
                "label": str(row["label"] or DEFAULT_LABEL),
                "body": {
                    "status": "claimed",
                    "pending_id": pending,
                    "device_id": str(row["device_id"]),
                    "credential": credential,
                    "user_id": str(row["user_id"]),
                },
            }

    return db.run_write(_write, label="device_pair_poll")


def claim_pair(db: Any, *, code: str, user_id: str, label: Optional[str] = None) -> Dict[str, Any]:
    """Approve a waiting code once for ``user_id``. The TV is paired when it collects."""
    normalized = normalize_code(code)
    if not code_is_well_formed(normalized):
        raise DevicePairError(CLAIM_INVALID_DETAIL, status_code=400)
    now = _now()
    device_id = str(uuid.uuid4())
    override = clean_label(label) if label else None

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _pending_by_code(conn, normalized, "tv")
            if row is None:
                raise DevicePairError(CLAIM_INVALID_DETAIL, status_code=400)
            failures = int(row["claim_failures"] or 0) if "claim_failures" in row.keys() else 0
            if failures >= CLAIM_LOCK_FAILURES:
                raise DevicePairError(CLAIM_INVALID_DETAIL, status_code=400)
            if row["claimed_at"] is not None:
                raise DevicePairError(CLAIM_USED_DETAIL, status_code=409)
            if float(row["expires_at"]) <= now:
                raise DevicePairError(CLAIM_EXPIRED_DETAIL, status_code=400)
            device_label = override or str(row["label"] or DEFAULT_LABEL)
            credential_hash = hash_secret(_device_credential(str(row["id"]), device_id))
            cursor = conn.execute(
                """
                UPDATE device_pair_pending
                SET claimed_at = ?, user_id = ?, device_id = ?,
                    credential_hash = ?, label = ?
                WHERE id = ? AND claimed_at IS NULL AND expires_at > ?
                """,
                (
                    now,
                    user_id,
                    device_id,
                    credential_hash,
                    device_label,
                    str(row["id"]),
                    now,
                ),
            )
            if int(cursor.rowcount or 0) != 1:
                raise DevicePairError(CLAIM_USED_DETAIL, status_code=409)
            return {
                "status": "claimed",
                "device_id": device_id,
                "label": device_label,
                "pending_id": str(row["id"]),
            }

    return db.run_write(_write, label="device_pair_claim")


def issue_browser_code(
    db: Any, *, label: Optional[str] = None, asked_from: Optional[str] = None
) -> Dict[str, Any]:
    """Start an unsigned browser code sign-in.

    Returns a short 6-character code (``XXX-XXX``) to display and an
    unguessable 192-bit ``poll_token`` for polling status. Never returns
    a session token or user information.
    """
    cleaned = clean_label(label, default=BROWSER_DEFAULT_LABEL)
    now = _now()
    expires_at = now + PAIR_CODE_TTL_SECONDS
    poll_token = secrets.token_urlsafe(24)

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            _purge_stale_pending(conn, now)
            raw = _new_code(conn, length=BROWSER_CODE_LENGTH)
            formatted = format_browser_code(raw)
            conn.execute(
                """
                INSERT INTO device_pair_pending (
                    id, code_hash, expires_at, created_at, label, asked_from, purpose
                ) VALUES (?, ?, ?, ?, ?, ?, 'browser')
                """,
                (hash_secret(poll_token), hash_secret(raw), expires_at, now, cleaned, asked_from),
            )
            return {
                "poll_token": poll_token,
                "code": formatted,
                "qr_url": f"/link?code={formatted}",
                "expires_in_seconds": PAIR_CODE_TTL_SECONDS,
                "expires_at": int(expires_at),
                "status": "pending",
            }

    return db.run_write(_write, label="browser_code_issue")


def approve_browser_code(db: Any, *, code: str, user_id: str) -> Dict[str, Any]:
    """Approve a waiting browser code for ``user_id``. Single-use, 5-minute TTL."""
    normalized = normalize_code(code)
    if not browser_code_is_well_formed(normalized):
        raise DevicePairError(BROWSER_INVALID_DETAIL, status_code=400)
    now = _now()

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _pending_by_code(conn, normalized, "browser")
            if row is None:
                raise DevicePairError(BROWSER_INVALID_DETAIL, status_code=400)
            if row["claimed_at"] is not None:
                raise DevicePairError(BROWSER_USED_DETAIL, status_code=409)
            if float(row["expires_at"]) <= now:
                raise DevicePairError(BROWSER_EXPIRED_DETAIL, status_code=400)
            cursor = conn.execute(
                """
                UPDATE device_pair_pending
                SET claimed_at = ?, user_id = ?
                WHERE id = ? AND purpose = 'browser' AND claimed_at IS NULL AND expires_at > ?
                """,
                (now, user_id, str(row["id"]), now),
            )
            if int(cursor.rowcount or 0) != 1:
                raise DevicePairError(BROWSER_USED_DETAIL, status_code=409)
            return {
                "status": "approved",
                "label": str(row["label"] or BROWSER_DEFAULT_LABEL),
            }

    return db.run_write(_write, label="browser_code_approve")


def poll_browser_code(db: Any, poll_token: str) -> Dict[str, Any]:
    """Poll a browser code using its high-entropy ``poll_token``.

    Consumes an approved row atomically once so a session cookie can only
    be issued to the single caller holding ``poll_token``. Unknown, expired,
    malformed, and already-consumed tokens all return the same 410 body.
    """
    token = str(poll_token or "").strip()
    if not _BROWSER_POLL_TOKEN.match(token):
        return _browser_expired()
    now = _now()

    def _write() -> Dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _pending_by_id(conn, token, "browser")
            if row is None or row["consumed_at"] is not None:
                return _browser_expired()
            row_id = str(row["id"])
            if row["claimed_at"] is None:
                if float(row["expires_at"]) <= now:
                    return _browser_expired()
                remaining = max(1, int(float(row["expires_at"]) - now))
                return {
                    "http": 200,
                    "body": {
                        "status": "pending",
                        "expires_at": int(row["expires_at"]),
                        "expires_in_seconds": remaining,
                    },
                }
            # Allow a short grace window if approval landed just before expiry.
            claim_deadline = max(float(row["expires_at"]), float(row["claimed_at"]) + 60.0)
            if now > claim_deadline:
                return _browser_expired()
            cursor = conn.execute(
                """
                UPDATE device_pair_pending
                SET consumed_at = ?
                WHERE id = ? AND purpose = 'browser' AND consumed_at IS NULL
                """,
                (now, row_id),
            )
            if int(cursor.rowcount or 0) != 1:
                return _browser_expired()
            return {
                "http": 200,
                "body": {
                    "status": "approved",
                    "user_id": str(row["user_id"] or ""),
                },
            }

    return db.run_write(_write, label="browser_code_poll")


def _waiting(conn: Any, code: str, now: float) -> Any:
    """The unanswered request behind a TV or browser code. Raises when there is none."""
    normalized = normalize_code(code)
    tv = len(normalized) == CODE_LENGTH
    if not (code_is_well_formed(normalized) or browser_code_is_well_formed(normalized)):
        raise DevicePairError(BROWSER_INVALID_DETAIL, status_code=400)
    row = _pending_by_code(conn, normalized, "tv" if tv else "browser")
    if row is None:
        raise DevicePairError(
            CLAIM_INVALID_DETAIL if tv else BROWSER_INVALID_DETAIL, status_code=400
        )
    failures = int(row["claim_failures"] or 0) if "claim_failures" in row.keys() else 0
    if failures >= CLAIM_LOCK_FAILURES:
        raise DevicePairError(
            CLAIM_INVALID_DETAIL if tv else BROWSER_INVALID_DETAIL, status_code=400
        )
    if row["claimed_at"] is not None:
        raise DevicePairError(CLAIM_USED_DETAIL, status_code=409)
    if float(row["expires_at"]) <= now:
        raise DevicePairError(
            CLAIM_EXPIRED_DETAIL if tv else BROWSER_EXPIRED_DETAIL, status_code=400
        )
    return row


def look_up_code(db: Any, code: str) -> Dict[str, Any]:
    """What is asking to sign in, for the person about to approve it. Changes nothing.

    ``asked_from`` is ``home``, ``outside`` or ``unknown``. ``label`` was chosen by
    whoever is asking, so a page shows it as their words.
    """
    with db.connect() as conn:
        row = _waiting(conn, code, _now())
    tv = str(row["purpose"]) == "tv"
    normalized = normalize_code(code)
    device_kind = "browser"
    if tv:
        device_kind = clean_kind(row["kind"] if "kind" in row.keys() else None)
    return {
        "kind": device_kind,
        "label": str(row["label"] or (DEFAULT_LABEL if tv else BROWSER_DEFAULT_LABEL)),
        "code": format_code(normalized) if tv else format_browser_code(normalized),
        "asked_from": str(row["asked_from"] or "unknown"),
        "asked_at": int(row["created_at"]),
        "expires_at": int(row["expires_at"]),
    }


def refuse_code(db: Any, code: str) -> None:
    """Not me: the code stops working, and the screen that shows it says it expired."""
    now = _now()

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _waiting(conn, code, now)
            conn.execute(
                "UPDATE device_pair_pending SET expires_at = ? WHERE id = ? AND claimed_at IS NULL",
                (now, str(row["id"])),
            )

    db.run_write(_write, label="device_code_refuse")


def credential_status(db: Any, token: str) -> tuple[str, Optional[str]]:
    """``(active|revoked|unknown, user_id)``. Unknown tokens are not members."""
    secret = str(token or "").strip()
    if not secret.startswith(CREDENTIAL_PREFIX):
        return "unknown", None
    with db.connect() as conn:
        row = _device_by_credential(conn, secret, "user_id, revoked_at")
    if row is None:
        return "unknown", None
    user_id = str(row["user_id"] or "")
    if row["revoked_at"] is not None:
        return "revoked", user_id or None
    if not user_id:
        return "unknown", None
    return "active", user_id


def device_for_credential(db: Any, token: str) -> Optional[Dict[str, Any]]:
    """Active device bound to this credential, or None when missing or revoked."""
    secret = str(token or "").strip()
    if not secret.startswith(CREDENTIAL_PREFIX):
        return None
    with db.connect() as conn:
        row = _device_by_credential(conn, secret, "id, user_id, label, revoked_at")
    if row is None or row["revoked_at"] is not None:
        return None
    return {
        "id": str(row["id"]),
        "user_id": str(row["user_id"]),
        "label": str(row["label"] or DEFAULT_LABEL),
    }


def list_devices(db: Any) -> list[Dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT d.id, d.user_id, d.label, d.kind, d.created_at,
                   d.last_used_at, d.last_from,
                   u.display_name, u.role, u.is_youth
            FROM paired_devices d
            LEFT JOIN users u ON u.id = d.user_id
            WHERE d.revoked_at IS NULL
            ORDER BY d.created_at DESC
            """
        ).fetchall()
    devices = []
    for row in rows:
        devices.append(
            {
                "id": str(row["id"]),
                "label": str(row["label"] or DEFAULT_LABEL),
                "kind": str(row["kind"] or "tv"),
                "user_id": str(row["user_id"] or ""),
                "display_name": str(row["display_name"] or ""),
                "role": str(row["role"] or "member"),
                "is_youth": bool(int(row["is_youth"] or 0))
                if row["is_youth"] is not None
                else False,
                "created_at": float(row["created_at"] or 0),
                "last_used_at": float(row["last_used_at"] or row["created_at"] or 0)
                if "last_used_at" in row.keys()
                else float(row["created_at"] or 0),
                "last_from": str(row["last_from"] or "unknown")
                if "last_from" in row.keys()
                else "unknown",
                "shared_screen": str(row["kind"] or "tv") == "tv",
            }
        )
    return devices


def get_device(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    device = str(device_id or "").strip().lower()
    if not _DEVICE_ID.match(device):
        return None
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, label, revoked_at
            FROM paired_devices
            WHERE id = ?
            """,
            (device,),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": str(row["id"]),
        "user_id": str(row["user_id"] or ""),
        "label": str(row["label"] or DEFAULT_LABEL),
        "revoked": row["revoked_at"] is not None,
    }


def get_approval(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    """A TV that was approved and has not collected its sign-in yet."""
    device = str(device_id or "").strip().lower()
    if not _DEVICE_ID.match(device):
        return None
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT device_id, user_id FROM device_pair_pending
            WHERE device_id = ? AND purpose = 'tv'
              AND consumed_at IS NULL AND claimed_at >= ?
            """,
            (device, _now() - PAIR_CODE_TTL_SECONDS),
        ).fetchone()
    if row is None:
        return None
    return {"id": str(row["device_id"]), "user_id": str(row["user_id"] or "")}


def cancel_approval(db: Any, device_id: str) -> None:
    """Take an approval back. A TV that collected in the meantime is removed instead."""
    now = _now()

    def _write() -> bool:
        with db.connect() as conn:
            begin_immediate(conn)
            cursor = conn.execute(
                """
                UPDATE device_pair_pending SET consumed_at = ?
                WHERE device_id = ? AND purpose = 'tv' AND consumed_at IS NULL
                """,
                (now, device_id),
            )
            return int(cursor.rowcount or 0) == 1

    if not db.run_write(_write, label="device_pair_cancel"):
        revoke_device(db, device_id)


def revoke_device(db: Any, device_id: str) -> None:
    device = get_device(db, device_id)
    if device is None:
        raise DevicePairError(THROW_UNPAIRED_DETAIL, status_code=404)
    if device["revoked"]:
        raise DevicePairError(ALREADY_REVOKED_DETAIL, status_code=409)
    now = _now()

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            cursor = conn.execute(
                """
                UPDATE paired_devices
                SET revoked_at = ?
                WHERE id = ? AND revoked_at IS NULL
                """,
                (now, device["id"]),
            )
            if int(cursor.rowcount or 0) != 1:
                raise DevicePairError(ALREADY_REVOKED_DETAIL, status_code=409)
            conn.execute(
                "DELETE FROM device_throw_intents WHERE device_id = ?",
                (device["id"],),
            )

    db.run_write(_write, label="device_revoke")


def store_intent(db: Any, device_id: str, *, kind: str, payload: Dict[str, Any]) -> str:
    intent_id = str(uuid.uuid4())
    now = _now()
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute(
                """
                INSERT INTO device_throw_intents (
                    device_id, intent_id, kind, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    intent_id = excluded.intent_id,
                    kind = excluded.kind,
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at
                """,
                (device_id, intent_id, kind, body, now),
            )

    db.run_write(_write, label="device_throw")
    return intent_id


def take_intent(db: Any, device_id: str) -> Optional[Dict[str, Any]]:
    """Return the current intent and remove it so the TV navigates once."""

    def _write() -> Optional[Dict[str, Any]]:
        with db.connect() as conn:
            begin_immediate(conn)
            row = conn.execute(
                """
                DELETE FROM device_throw_intents
                WHERE device_id = ?
                RETURNING intent_id, kind, payload_json
                """,
                (device_id,),
            ).fetchone()
            if row is None:
                return None
            try:
                payload = json.loads(str(row["payload_json"] or "{}"))
            except json.JSONDecodeError:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            intent = {"id": str(row["intent_id"]), "kind": str(row["kind"])}
            intent.update(payload)
            return intent

    return db.run_write(_write, label="device_intent_take")


def note_claim_failure(db: Any, code: str) -> None:
    """A matching code that then fails approval may lock that pending row (SEC-054)."""
    normalized = normalize_code(code)
    if not (code_is_well_formed(normalized) or browser_code_is_well_formed(normalized)):
        return
    purpose = "tv" if len(normalized) == CODE_LENGTH else "browser"

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            row = _pending_by_code(conn, normalized, purpose)
            if row is None or row["claimed_at"] is not None:
                return
            if "claim_failures" not in row.keys():
                return
            conn.execute(
                """
                UPDATE device_pair_pending
                SET claim_failures = COALESCE(claim_failures, 0) + 1
                WHERE id = ? AND claimed_at IS NULL
                """,
                (str(row["id"]),),
            )

    db.run_write(_write, label="device_claim_failure")


def touch_device_seen(db: Any, token: str, *, asked_from: str = "unknown") -> None:
    """Remember when this credential last asked, and whether that was at home."""
    secret = str(token or "").strip()
    if not secret.startswith(CREDENTIAL_PREFIX):
        return
    where = asked_from if asked_from in {"home", "outside", "unknown"} else "unknown"
    now = _now()

    def _write() -> None:
        with db.connect() as conn:
            row = _device_by_credential(conn, secret, "id, revoked_at")
            if row is None or row["revoked_at"] is not None:
                return
            cols = {str(item[1]) for item in conn.execute("PRAGMA table_info(paired_devices)")}
            if "last_used_at" not in cols:
                return
            conn.execute(
                "UPDATE paired_devices SET last_used_at = ?, last_from = ? WHERE id = ?",
                (now, where, str(row["id"])),
            )

    try:
        db.run_write(_write, label="device_seen")
    except Exception:
        return
