"""Web Push for the installed web app (RFC 8030, 8291, 8292).

VAPID keys are made on first use and kept encrypted under the data folder.
Payloads are content-free: a kind and an opaque id. Titles, names, and counts
never go in the push.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

VAPID_FILE = "web-push-vapid.json"
VAPID_SUB = "mailto:push@localhost"
TTL_SECONDS = 12 * 3600
PUSH_COPY = {
    "approval_needed": "Someone needs your OK",
    "something_ready": "Something you asked for is here",
    "security_notice": "New sign-in on your account",
    "owner_alert": "Something needs a look",
}


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    padded = str(text or "") + "=" * ((4 - len(str(text or "")) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/config"))


def _vapid_path(root: Optional[Path] = None) -> Path:
    return Path(root or data_dir()) / VAPID_FILE


def _load_keys(root: Optional[Path] = None) -> dict[str, str]:
    path = _vapid_path(root)
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    public = str(parsed.get("public_key") or "").strip()
    private = str(parsed.get("private_key") or "").strip()
    if public and private:
        return {"public_key": public, "private_key": private}
    return {}


def _generate_keys() -> dict[str, str]:
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    private = ec.generate_private_key(ec.SECP256R1())
    public_bytes = private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    private_bytes = private.private_numbers().private_value.to_bytes(32, "big")
    return {"public_key": _b64url(public_bytes), "private_key": _b64url(private_bytes)}


def ensure_vapid_keys(root: Optional[Path] = None) -> dict[str, str]:
    """Return the household VAPID pair, making and keeping it on first use."""
    from projectionist.secrets_crypto import decrypt_secret, encrypt_secret

    folder = Path(root or data_dir())
    existing = _load_keys(folder)
    if existing:
        private = decrypt_secret(existing["private_key"], data_dir=folder)
        if private:
            return {"public_key": existing["public_key"], "private_key": private}
    made = _generate_keys()
    stored = {
        "public_key": made["public_key"],
        "private_key": encrypt_secret(made["private_key"], data_dir=folder),
    }
    folder.mkdir(parents=True, exist_ok=True)
    path = _vapid_path(folder)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(stored), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return made


def public_vapid_key(root: Optional[Path] = None) -> str:
    return ensure_vapid_keys(root)["public_key"]


def payload_for(kind: str, opaque_id: str, href: str) -> dict[str, str]:
    """Content-free body the service worker turns into a notification."""
    cleaned = str(kind or "").strip()
    if cleaned not in PUSH_COPY:
        cleaned = "something_ready"
    path = str(href or "/inbox").strip() or "/inbox"
    if not path.startswith("/") or path.startswith("//"):
        path = "/inbox"
    return {"kind": cleaned, "id": str(opaque_id or "")[:80], "href": path}


ALLOWED_PUSH_HOSTS = frozenset(
    {
        "fcm.googleapis.com",
        "android.googleapis.com",
        "updates.push.services.mozilla.com",
        "web.push.apple.com",
    }
)


def payload_has_content(payload: Mapping[str, Any]) -> bool:
    """True when a payload names a title, person, or count."""
    allowed = {"kind", "id", "href"}
    if set(payload) - allowed:
        return True
    kind = str(payload.get("kind") or "")
    if kind and kind not in PUSH_COPY:
        return True
    href = str(payload.get("href") or "")
    if href and (not href.startswith("/") or href.startswith("//")):
        return True
    return False


def endpoint_allowed(endpoint: str) -> bool:
    parsed = urlparse(str(endpoint or "").strip())
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if host in ALLOWED_PUSH_HOSTS:
        return True
    return host.endswith(".notify.windows.com")


def _vapid_headers(endpoint: str, keys: Mapping[str, str]) -> dict[str, str]:
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.ec import ECDSA

    parsed = urlparse(endpoint)
    audience = f"{parsed.scheme}://{parsed.netloc}"
    header = _b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = _b64url(
        json.dumps(
            {"aud": audience, "exp": int(time.time()) + TTL_SECONDS, "sub": VAPID_SUB},
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode("ascii")
    private_value = int.from_bytes(_b64url_decode(keys["private_key"]), "big")
    private = ec.derive_private_key(private_value, ec.SECP256R1())
    der = private.sign(signing_input, ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    signature = _b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    token = f"{header}.{claims}.{signature}"
    return {
        "Authorization": f"vapid t={token}, k={keys['public_key']}",
        "Crypto-Key": f"p256ecdsa={keys['public_key']}",
        "TTL": str(TTL_SECONDS),
        "Urgency": "normal",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
    }


def encrypt_payload(plaintext: bytes, *, p256dh: str, auth: str) -> bytes:
    """Encrypt one Web Push body (RFC 8291 aes128gcm)."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    ua_public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _b64url_decode(p256dh))
    auth_secret = _b64url_decode(auth)
    as_private = ec.generate_private_key(ec.SECP256R1())
    as_public = as_private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    ua_public_bytes = ua_public.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    shared = as_private.exchange(ec.ECDH(), ua_public)
    salt = os.urandom(16)
    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_secret,
        info=b"WebPush: info\x00" + ua_public_bytes + as_public,
    ).derive(shared)
    content_key = HKDF(
        algorithm=hashes.SHA256(),
        length=16,
        salt=salt,
        info=b"Content-Encoding: aes128gcm\x00",
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(),
        length=12,
        salt=salt,
        info=b"Content-Encoding: nonce\x00",
    ).derive(ikm)
    padded = plaintext + b"\x02"
    ciphertext = AESGCM(content_key).encrypt(nonce, padded, None)
    record_size = (4096).to_bytes(4, "big")
    return salt + record_size + bytes([len(as_public)]) + as_public + ciphertext


def send_web_push(
    subscription: Mapping[str, Any],
    payload: Mapping[str, str],
    *,
    root: Optional[Path] = None,
) -> int:
    """POST one encrypted payload. Returns the HTTP status, or 0 on a transport error."""
    import httpx

    endpoint = str(subscription.get("endpoint") or "").strip()
    p256dh = str(subscription.get("p256dh") or "").strip()
    auth = str(subscription.get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        return 0
    if not endpoint_allowed(endpoint):
        logger.warning("Web Push endpoint was refused")
        return 0
    if payload_has_content(payload):
        logger.warning("Web Push payload was refused")
        return 0
    from projectionist.connectors.outbound_guard import public_only_outbound

    keys = ensure_vapid_keys(root)
    body = encrypt_payload(json.dumps(dict(payload), separators=(",", ":")).encode("utf-8"), p256dh=p256dh, auth=auth)
    headers = _vapid_headers(endpoint, keys)
    try:
        with public_only_outbound():
            response = httpx.post(endpoint, content=body, headers=headers, timeout=10.0)
    except Exception:  # noqa: BLE001
        logger.warning("Web Push could not be sent")
        return 0
    return int(response.status_code)
