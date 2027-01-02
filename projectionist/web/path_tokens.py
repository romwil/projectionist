"""Path tokens so a player that cannot send a bearer can still fetch media.

Opening a play still needs a signed-in member. The playlist and segment URLs
then carry a token derived from the session secret and a stored nonce, with
the Native Play / SEC-027 lifetime. A missing or wrong token is 404.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from projectionist.engine.session import MEDIA_TOKEN_TTL_SECONDS

_lock = threading.Lock()
# (kind, subject) -> (nonce, last_seen)
_issued: Dict[Tuple[str, str], Tuple[str, float]] = {}


def derive_path_token(kind: str, subject: str, nonce: str) -> str:
    from projectionist.web.session_tokens import resolve_session_secret

    digest = hmac.new(
        resolve_session_secret().encode("utf-8"),
        f"{kind}:{subject}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def issue_path_token(kind: str, subject: str, *, nonce: Optional[str] = None) -> str:
    """Return the current token for this media subject, minting a nonce if needed."""
    key = (str(kind), str(subject))
    now = time.time()
    with _lock:
        current = _issued.get(key)
        if current is None or nonce:
            stored = str(nonce or secrets.token_urlsafe(16))
            _issued[key] = (stored, now)
        else:
            stored, _seen = current
            _issued[key] = (stored, now)
        return derive_path_token(kind, subject, stored)


def tokens_match(expected: str, given: str) -> bool:
    """Compare path tokens. A non-ASCII token is a mismatch, never a server error."""
    left = str(expected or "")
    right = str(given or "")
    try:
        return hmac.compare_digest(left.encode("ascii"), right.encode("ascii"))
    except UnicodeEncodeError:
        return False


def token_matches(kind: str, subject: str, token: str) -> bool:
    key = (str(kind), str(subject))
    now = time.time()
    with _lock:
        current = _issued.get(key)
        if current is None:
            return False
        nonce, seen = current
        if now - float(seen) >= float(MEDIA_TOKEN_TTL_SECONDS):
            _issued.pop(key, None)
            return False
        expected = derive_path_token(kind, subject, nonce)
        if not tokens_match(expected, token):
            return False
        _issued[key] = (nonce, now)
        return True


def library_token_url(session_id: str, nonce: str) -> str:
    token = issue_path_token("library", session_id, nonce=nonce)
    return f"/api/library/playback/{session_id}/t/{token}/index.m3u8"


def live_token_url(channel_id: str) -> str:
    token = issue_path_token("live", channel_id)
    return f"/api/live-channels/stream/{channel_id}/t/{token}/index.m3u8"


def weather_token_for(user_id: str) -> str:
    return issue_path_token("weather", user_id or "household")


def weather_token_matches(token: str) -> bool:
    with _lock:
        subjects = [subject for kind, subject in _issued if kind == "weather"]
    return any(token_matches("weather", subject, token) for subject in subjects)


def rewrite_weather_urls(payload: dict, token: str) -> dict:
    """Keep cookie weather URLs for the web player; add token URLs for a player."""

    def _token_url(url: object) -> Optional[str]:
        text = str(url or "")
        if text.startswith("/api/live/weather/audio/"):
            name = text.rsplit("/", 1)[-1]
            return f"/api/live/weather/t/{token}/audio/{name}"
        if text.startswith("/api/live/weather/image/"):
            image_id = text.rsplit("/", 1)[-1]
            return f"/api/live/weather/t/{token}/image/{image_id}"
        return None

    def _walk(node: object) -> object:
        if isinstance(node, dict):
            out = {key: _walk(value) for key, value in node.items()}
            audio = _token_url(node.get("audio_url"))
            if audio:
                out["token_audio_url"] = audio
            image = _token_url(node.get("url"))
            if image:
                out["token_url"] = image
            return out
        if isinstance(node, list):
            return [_walk(item) for item in node]
        return node

    walked = _walk(payload)
    if isinstance(walked, dict):
        walked["media_token"] = token
        return walked
    return payload


def reset_path_tokens() -> None:
    with _lock:
        _issued.clear()
