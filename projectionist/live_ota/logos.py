"""Antenna channel logos, cached on the server.

A logo URL from a device (Tvheadend's image cache, an M3U ``tvg-logo``, the
owner's link) names a LAN host and may need the tuner's login, so browsers
never load it directly. Viewers get ``/api/live-ota/logos/<channel>?v=<hash>``;
the server fetches the image once, checks it really is an image, and keeps it
under ``DATA_DIR/live_ota/logos/`` for a week. Owners can upload a logo too
(``upload:<file>``). SVG is refused: it can carry script.
"""

from __future__ import annotations

import hashlib
import logging
import time
from pathlib import Path
from typing import Any, Optional, Tuple
from urllib.parse import quote, urlsplit

import httpx

from projectionist.live_ota.addresses import AddressNotAllowed, check_address

logger = logging.getLogger(__name__)

MAX_LOGO_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 512 * 1024
CACHE_S = 7 * 86400
FAILED_RETRY_S = 3600
UPLOAD_PREFIX = "upload:"

_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"GIF87a", "gif", "image/gif"),
    (b"GIF89a", "gif", "image/gif"),
)


class LogoError(ValueError):
    pass


def sniff(data: bytes) -> Optional[Tuple[str, str]]:
    """(extension, media type) for PNG, JPEG, GIF and WebP; None otherwise."""
    for magic, ext, media in _MAGIC:
        if data.startswith(magic):
            return ext, media
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def logo_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "live_ota" / "logos"


def public_logo_path(channel_id: str, logo_url: str) -> str:
    version = hashlib.sha1(logo_url.encode()).hexdigest()[:10]
    return f"/api/live-ota/logos/{quote(channel_id, safe=':')}?v={version}"


def _key(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()


def _cached(folder: Path, key: str) -> Optional[Path]:
    for path in folder.glob(f"{key}.*"):
        if path.suffix == ".fail":
            continue
        return path
    return None


def save_upload(data_dir: Path, channel_id: str, data: bytes) -> str:
    """Store an owner's logo; return the ``upload:`` value for ``logo_url``."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise LogoError("Logos can be up to 512 KB.")
    kind = sniff(data)
    if kind is None:
        raise LogoError("Use a PNG, JPEG, GIF or WebP image.")
    folder = logo_dir(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"upload-{hashlib.sha1(channel_id.encode()).hexdigest()[:12]}-{hashlib.sha1(data).hexdigest()[:8]}.{kind[0]}"
    (folder / name).write_bytes(data)
    return f"{UPLOAD_PREFIX}{name}"


def _auth_for(db: Any, url: str, data_dir: Optional[Path]) -> Optional[httpx.Auth]:
    """A Tvheadend icon on the adopted server's host uses that server's login."""
    from projectionist.live_ota import store
    from projectionist.live_ota.drivers.base import ChallengeAuth
    from projectionist.live_ota.drivers.tvheadend import unpack_secret

    host = urlsplit(url).hostname
    for row in store.list_tuners(db):
        if row.get("driver") != "tvheadend" or urlsplit(str(row.get("base_url") or "")).hostname != host:
            continue
        username, password = unpack_secret(store.device_info(row, data_dir=data_dir).secret)
        if username:
            return ChallengeAuth(username, password)
    return None


def fetch_logo(
    url: str,
    folder: Path,
    *,
    allow_public: bool = False,
    auth: Optional[httpx.Auth] = None,
    client_factory=None,
    now: Optional[float] = None,
) -> Path:
    """The cached file for ``url``, fetching it when missing or a week old."""
    now = time.time() if now is None else now
    key = _key(url)
    folder.mkdir(parents=True, exist_ok=True)
    cached = _cached(folder, key)
    if cached is not None and now - cached.stat().st_mtime < CACHE_S:
        return cached
    failed = folder / f"{key}.fail"
    if failed.exists() and now - failed.stat().st_mtime < FAILED_RETRY_S and cached is None:
        raise LogoError("That logo didn't load recently.")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise LogoError("Logos need an http(s) address.")
    try:
        check_address(f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}", allow_public=allow_public)
    except AddressNotAllowed as error:
        raise LogoError(str(error)) from error
    factory = client_factory or (lambda: httpx.Client(timeout=httpx.Timeout(5.0, connect=2.0), follow_redirects=False))
    try:
        with factory() as client:
            if auth is not None:
                client.auth = auth
            with client.stream("GET", url) as response:
                response.raise_for_status()
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_LOGO_BYTES:
                        raise LogoError("That logo is larger than 1 MB.")
                    chunks.append(chunk)
        data = b"".join(chunks)
        kind = sniff(data)
        if kind is None:
            raise LogoError("That address didn't return a PNG, JPEG, GIF or WebP image.")
    except (httpx.HTTPError, LogoError) as error:
        failed.touch()
        if cached is not None:
            return cached  # keep serving the old copy
        raise LogoError(str(error) or "That logo didn't load.") from error
    if cached is not None:
        cached.unlink(missing_ok=True)
    failed.unlink(missing_ok=True)
    path = folder / f"{key}.{kind[0]}"
    path.write_bytes(data)
    return path


def logo_file(db: Any, channel: dict, data_dir: Path, *, allow_public: bool = False, client_factory=None) -> Path:
    url = str(channel.get("logo_url") or "")
    if not url:
        raise LogoError("This channel has no logo.")
    folder = logo_dir(data_dir)
    if url.startswith(UPLOAD_PREFIX):
        name = url[len(UPLOAD_PREFIX):]
        if "/" in name or "\\" in name or name.startswith("."):
            raise LogoError("Bad logo name.")
        path = folder / name
        if not path.is_file():
            raise LogoError("That logo is gone.")
        return path
    return fetch_logo(
        url,
        folder,
        allow_public=allow_public,
        auth=_auth_for(db, url, data_dir),
        client_factory=client_factory,
    )


def media_type(path: Path) -> str:
    return {".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}.get(
        path.suffix, "application/octet-stream"
    )
