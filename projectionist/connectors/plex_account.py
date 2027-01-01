"""Plex account validation and Overseerr-style PIN login helpers."""

from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlencode, urlsplit

from projectionist.connectors.http import request_form, request_json

PLEX_PRODUCT = "Projectionist"
PLEX_VERSION = "Plex OAuth"
CLIENT_ID_FILENAME = "plex_oauth_client_id"
# Status polls run while the Plex window is open. A 20s socket timeout holds
# the in-flight check for the whole window, so Projectionist stays on "waiting"
# long after Plex has linked the PIN. Cap the check and retry; do not hammer.
PLEX_PIN_POLL_TIMEOUT_SECONDS = 2
# One-shot confirm (Link Plex) is not a poll. Keep a normal plex.tv budget.
PLEX_PIN_CONFIRM_TIMEOUT_SECONDS = 20


def _data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/config"))


def get_or_create_client_id(data_dir: Optional[Path] = None) -> str:
    """Stable per-install client identifier for plex.tv PIN auth."""
    root = data_dir or _data_dir()
    root.mkdir(parents=True, exist_ok=True)
    path = root / CLIENT_ID_FILENAME
    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    client_id = str(uuid.uuid4())
    path.write_text(client_id + "\n", encoding="utf-8")
    return client_id


def plex_oauth_headers(client_id: str) -> Dict[str, str]:
    return {
        "Accept": "application/json",
        "X-Plex-Product": PLEX_PRODUCT,
        "X-Plex-Version": PLEX_VERSION,
        "X-Plex-Client-Identifier": client_id,
        "X-Plex-Model": "Plex OAuth",
        "X-Plex-Platform": "Web",
        "X-Plex-Platform-Version": "Unknown",
        "X-Plex-Device": "Web",
        "X-Plex-Device-Name": f"Web ({PLEX_PRODUCT})",
        "X-Plex-Language": "en",
    }


def build_plex_auth_url(client_id: str, code: str) -> str:
    params = {
        "clientID": client_id,
        "code": code,
        "context[device][product]": PLEX_PRODUCT,
        "context[device][version]": PLEX_VERSION,
        "context[device][platform]": "Web",
        "context[device][platformVersion]": "Unknown",
        "context[device][device]": "Web",
        "context[device][deviceName]": f"Web ({PLEX_PRODUCT})",
        "context[device][model]": "Plex OAuth",
        "context[device][layout]": "desktop",
    }
    return f"https://app.plex.tv/auth/#!?{urlencode(params)}"


def fetch_plex_account(auth_token: str, *, timeout: int = 20) -> Dict[str, Any]:
    payload = request_json(
        "https://plex.tv/api/v2/user",
        headers={
            "Accept": "application/json",
            "X-Plex-Token": auth_token.strip(),
        },
        timeout=timeout,
    )
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected Plex account response")
    return payload


def fetch_plex_household_users(auth_token: str, *, timeout: int = 10) -> List[Dict[str, str]]:
    """Plex Home and shared users the owner's token can see.

    Each row is ``id`` (plex.tv account id), ``name``, and ``source`` (``home`` or
    ``shared``). Failures return an empty list so the invite picker can still
    offer "No Plex user".
    """
    token = str(auth_token or "").strip()
    if not token:
        return []
    headers = {
        **plex_oauth_headers(get_or_create_client_id()),
        "X-Plex-Token": token,
    }
    seen: Dict[str, Dict[str, str]] = {}

    def _add(user_id: str, name: str, source: str) -> None:
        cleaned_id = str(user_id or "").strip()
        cleaned_name = str(name or "").strip() or cleaned_id
        if not cleaned_id or cleaned_id in seen:
            return
        seen[cleaned_id] = {"id": cleaned_id, "name": cleaned_name, "source": source}

    try:
        home = request_json(
            "https://plex.tv/api/v2/home/users",
            headers=headers,
            timeout=timeout,
        )
        rows = home if isinstance(home, list) else (home.get("users") if isinstance(home, dict) else [])
        if isinstance(rows, list):
            for item in rows:
                if not isinstance(item, dict):
                    continue
                _add(
                    str(item.get("id") or item.get("uuid") or ""),
                    str(item.get("title") or item.get("username") or item.get("friendlyName") or ""),
                    "home",
                )
    except Exception:  # noqa: BLE001
        pass

    try:
        shared = request_json(
            "https://plex.tv/api/v2/shared_servers/owned",
            headers=headers,
            timeout=timeout,
        )
        rows = shared if isinstance(shared, list) else []
        if isinstance(rows, list):
            for item in rows:
                if not isinstance(item, dict):
                    continue
                invited = item.get("invited") if isinstance(item.get("invited"), dict) else item
                if not isinstance(invited, dict):
                    invited = item
                _add(
                    str(
                        invited.get("id")
                        or item.get("userID")
                        or item.get("userId")
                        or ""
                    ),
                    str(
                        invited.get("title")
                        or invited.get("username")
                        or item.get("username")
                        or item.get("email")
                        or ""
                    ),
                    "shared",
                )
    except Exception:  # noqa: BLE001
        pass

    try:
        owner = fetch_plex_account(token, timeout=timeout)
        _add(
            str(owner.get("id") or ""),
            str(owner.get("username") or owner.get("title") or owner.get("email") or ""),
            "home",
        )
    except Exception:  # noqa: BLE001
        pass

    return list(seen.values())


def fetch_plex_server_token(auth_token: str, machine_id: str, *, timeout: int = 5) -> str:
    """The token Plex gives this account for one server; empty when the server isn't shared with it.

    The server's owner gets their account token back. Everyone else gets a different one, and
    the server's transcoder refuses their account token.
    """
    token = auth_token.strip()
    payload = request_json(
        "https://plex.tv/api/v2/resources?includeHttps=1",
        headers={**plex_oauth_headers(get_or_create_client_id()), "X-Plex-Token": token},
        timeout=timeout,
    )
    if not isinstance(payload, list):
        raise RuntimeError("Unexpected Plex resources response")
    for resource in payload:
        if isinstance(resource, dict) and str(resource.get("clientIdentifier") or "") == machine_id:
            return str(resource.get("accessToken") or "").strip()
    return ""


def create_plex_pin(
    client_id: Optional[str] = None,
    *,
    timeout: int = 20,
) -> Dict[str, Any]:
    """Create a plex.tv PIN for Overseerr-style link login."""
    resolved_client_id = (client_id or get_or_create_client_id()).strip()
    if not resolved_client_id:
        raise RuntimeError("Plex client identifier is required")

    payload = request_json(
        "https://plex.tv/api/v2/pins?strong=true",
        method="POST",
        headers=plex_oauth_headers(resolved_client_id),
        timeout=timeout,
    )
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected Plex PIN create response")

    pin_id = payload.get("id")
    code = str(payload.get("code") or "").strip()
    if pin_id is None or not code:
        raise RuntimeError("Plex PIN response missing id or code")

    return {
        "id": int(pin_id),
        "code": code,
        "client_id": resolved_client_id,
        "auth_url": build_plex_auth_url(resolved_client_id, code),
        "expires_in": payload.get("expiresIn"),
        "expires_at": payload.get("expiresAt"),
    }


def fetch_plex_pin(
    pin_id: int,
    client_id: str,
    *,
    timeout: int = PLEX_PIN_POLL_TIMEOUT_SECONDS,
) -> Dict[str, Any]:
    """Poll a plex.tv PIN; authToken is set once the user authorizes.

    Uses a short socket timeout so a hung status read cannot block the next
    check for the old 20s budget. Callers treat that timeout as "still waiting".
    """
    headers = plex_oauth_headers(client_id)
    headers["Cache-Control"] = "no-cache"
    payload = request_json(
        f"https://plex.tv/api/v2/pins/{int(pin_id)}",
        headers=headers,
        timeout=timeout,
    )
    if not isinstance(payload, dict):
        raise RuntimeError("Unexpected Plex PIN poll response")
    return payload


PLEX_WEBHOOKS_API_URL = "https://plex.tv/api/v2/user/webhooks"
_PLEX_WEBHOOK_PATH_PREFIX = "/api/webhooks/plex"


def plex_account_has_webhooks(account_payload: Mapping[str, Any]) -> bool:
    """Return True when the Plex account has an active subscription with webhooks."""
    if not isinstance(account_payload, Mapping):
        return False
    subscription = account_payload.get("subscription")
    if not isinstance(subscription, Mapping) or not bool(subscription.get("active")):
        return False
    raw_features = subscription.get("features")
    if isinstance(raw_features, (list, tuple, set)):
        features = {str(item).strip().lower() for item in raw_features if str(item or "").strip()}
        if "webhooks" in features:
            return True
    raw_roles = account_payload.get("roles")
    if isinstance(raw_roles, Mapping):
        raw_roles = raw_roles.get("roles")
    if isinstance(raw_roles, (list, tuple, set)):
        roles = {str(item).strip().lower() for item in raw_roles if str(item or "").strip()}
        if "plexpass" in roles:
            return True
    return False


def _resolve_webhook_client_id(client_id: Optional[str] = None) -> str:
    cleaned = str(client_id or "").strip()
    if cleaned:
        return cleaned
    try:
        return get_or_create_client_id().strip()
    except OSError:
        return str(uuid.uuid4())


def _plex_webhook_headers(auth_token: str, client_id: Optional[str] = None) -> Dict[str, str]:
    token = str(auth_token or "").strip()
    if not token:
        raise ValueError("Plex auth token is required")
    return {
        "Accept": "application/json",
        "X-Plex-Token": token,
        "X-Plex-Client-Identifier": _resolve_webhook_client_id(client_id),
        "X-Plex-Product": PLEX_PRODUCT,
    }


def _extract_webhook_urls(payload: Any) -> List[str]:
    if isinstance(payload, Mapping):
        for key in ("webhooks", "urls"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
    if not isinstance(payload, list):
        return []
    urls: List[str] = []
    for entry in payload:
        raw_url = ""
        if isinstance(entry, Mapping):
            raw_url = str(entry.get("url") or "").strip()
        elif isinstance(entry, str):
            raw_url = entry.strip()
        if raw_url:
            urls.append(raw_url)
    return urls


def webhook_url_origin(url: str) -> str:
    """Return normalized ``scheme://host[:port]`` with path/token stripped."""
    text = str(url or "").strip()
    if not text:
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in {"http", "https"} or not host:
        return ""
    display_host = f"[{host}]" if ":" in host else host
    try:
        port = parts.port
    except ValueError:
        return ""
    port_suffix = f":{port}" if port else ""
    return f"{scheme}://{display_host}{port_suffix}"


def _token_equals(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return secrets.compare_digest(
        hashlib.sha256(left.encode("utf-8")).digest(),
        hashlib.sha256(right.encode("utf-8")).digest(),
    )


def is_projectionist_webhook_url(
    url: str,
    *,
    target_url: str = "",
    previous_url: Optional[str] = None,
    webhook_secret: Optional[str] = None,
    target_origin: Optional[str] = None,
) -> bool:
    """True only when ``url`` belongs to this Projectionist instance."""
    cleaned = str(url or "").strip()
    if not cleaned:
        return False
    normalized = cleaned.rstrip("/")
    if target_url and normalized == str(target_url).strip().rstrip("/"):
        return True
    if previous_url and normalized == str(previous_url).strip().rstrip("/"):
        return True

    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return False
    path = (parts.path or "").rstrip("/")
    if path != _PLEX_WEBHOOK_PATH_PREFIX and not path.startswith(f"{_PLEX_WEBHOOK_PATH_PREFIX}/"):
        return False

    # Match current secret suffix even if host/port changed.
    secret = str(webhook_secret or "").strip()
    if secret and path.startswith(f"{_PLEX_WEBHOOK_PATH_PREFIX}/"):
        suffix = path[len(_PLEX_WEBHOOK_PATH_PREFIX) + 1 :]
        if "/" not in suffix and _token_equals(suffix, secret):
            return True

    candidate_origin = webhook_url_origin(cleaned)
    known_origins = {
        origin
        for origin in (
            webhook_url_origin(target_origin or ""),
            webhook_url_origin(target_url),
            webhook_url_origin(previous_url or ""),
        )
        if origin
    }
    return bool(candidate_origin and candidate_origin in known_origins)


def list_plex_webhooks(
    auth_token: str,
    client_id: Optional[str] = None,
    *,
    timeout: int = 15,
) -> List[str]:
    """Fetch the Plex account's currently registered webhook URLs."""
    payload = request_json(
        PLEX_WEBHOOKS_API_URL,
        method="GET",
        headers=_plex_webhook_headers(auth_token, client_id),
        timeout=timeout,
    )
    return _extract_webhook_urls(payload)


def set_plex_webhooks(
    auth_token: str,
    urls: Sequence[str],
    client_id: Optional[str] = None,
    *,
    timeout: int = 15,
) -> List[str]:
    """Overwrite the Plex account's webhook list via form-encoded POST."""
    cleaned = [str(u).strip() for u in urls if str(u or "").strip()]
    fields = [("urls[]", u) for u in cleaned] if cleaned else [("urls", "")]
    payload = request_form(
        PLEX_WEBHOOKS_API_URL,
        method="POST",
        headers=_plex_webhook_headers(auth_token, client_id),
        fields=fields,
        timeout=timeout,
    )
    parsed = _extract_webhook_urls(payload)
    if payload is not None and (parsed or not cleaned):
        return parsed
    return cleaned


def register_plex_webhook(
    auth_token: str,
    target_url: str,
    *,
    previous_url: Optional[str] = None,
    webhook_secret: Optional[str] = None,
    client_id: Optional[str] = None,
    timeout: int = 15,
) -> Dict[str, Any]:
    """Strict read-merge-write: preserve third-party webhooks, upsert Projectionist's."""
    cleaned_target = str(target_url or "").strip()
    if not cleaned_target:
        raise ValueError("Webhook target URL is required")
    current = list_plex_webhooks(auth_token, client_id=client_id, timeout=timeout)
    target_origin = webhook_url_origin(cleaned_target)

    updated: List[str] = []
    inserted = False
    for existing in current:
        if is_projectionist_webhook_url(
            existing,
            target_url=cleaned_target,
            previous_url=previous_url,
            webhook_secret=webhook_secret,
            target_origin=target_origin,
        ):
            if not inserted:
                updated.append(cleaned_target)
                inserted = True
            continue
        updated.append(existing)
    if not inserted:
        updated.append(cleaned_target)

    if updated == current:
        return {"changed": False, "urls": current, "target_url": cleaned_target}

    saved = set_plex_webhooks(auth_token, updated, client_id=client_id, timeout=timeout)
    return {"changed": True, "urls": saved, "target_url": cleaned_target}


def unregister_plex_webhook(
    auth_token: str,
    *,
    target_url: Optional[str] = None,
    previous_url: Optional[str] = None,
    webhook_secret: Optional[str] = None,
    target_origin: Optional[str] = None,
    client_id: Optional[str] = None,
    timeout: int = 15,
) -> Dict[str, Any]:
    """Strict read-merge-write: remove only Projectionist's webhook URLs."""
    current = list_plex_webhooks(auth_token, client_id=client_id, timeout=timeout)
    updated = [
        existing
        for existing in current
        if not is_projectionist_webhook_url(
            existing,
            target_url=target_url or "",
            previous_url=previous_url,
            webhook_secret=webhook_secret,
            target_origin=target_origin,
        )
    ]
    removed = len(current) - len(updated)
    if removed == 0:
        return {"changed": False, "removed": 0, "urls": current}

    saved = set_plex_webhooks(auth_token, updated, client_id=client_id, timeout=timeout)
    return {"changed": True, "removed": removed, "urls": saved}
