"""Inline posters for email: attached as cid: parts, nothing loads from the server.

Source order (design/specs/email.md, "Posters"): Plex's photo transcoder for a
sized JPEG at 2x the display size, then the art cache's bytes when they are
already small, else no poster (the layout shows a quiet block with the title).
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

from projectionist.mail.kit.model import EMAIL_MAX_BYTES, IMAGE_MAX_BYTES, InlineImage, Title

logger = logging.getLogger(__name__)

CACHE_FALLBACK_MAX_BYTES = 150 * 1024
# Room kept for the HTML and text parts when the image budget is counted.
BODY_ALLOWANCE = 120 * 1024

_LRU_MAX = 128
_lru: "OrderedDict[Tuple[str, int, int], Optional[Tuple[bytes, str]]]" = OrderedDict()
_lru_lock = threading.Lock()

Fetcher = Callable[[str, int, int], Optional[Tuple[bytes, str]]]


def clear_poster_lru() -> None:
    with _lru_lock:
        _lru.clear()


def _plex_transcode(settings: Any, rating_key: str, width: int, height: int) -> Optional[Tuple[bytes, str]]:
    base = str(getattr(settings, "plex_url", "") or "").strip().rstrip("/")
    token = str(getattr(settings, "plex_token", "") or "").strip()
    if not base or not token or not rating_key:
        return None
    query = urlencode(
        {
            "width": width,
            "height": height,
            "minSize": 1,
            "upscale": 1,
            "url": f"/library/metadata/{rating_key}/thumb",
            "X-Plex-Token": token,
        }
    )
    try:
        from projectionist.library.playback import fetch_plex_bytes

        body, content_type, status, _ = fetch_plex_bytes(
            f"{base}/photo/:/transcode?{query}", headers={"Accept": "image/jpeg"}, timeout=10
        )
    except Exception:  # noqa: BLE001
        logger.debug("Email poster transcode failed for %s", rating_key, exc_info=True)
        return None
    if status >= 400 or not body:
        return None
    return body, (content_type.split(";", 1)[0].strip() or "image/jpeg")


def _art_cache(settings: Any, rating_key: str) -> Optional[Tuple[bytes, str]]:
    if not rating_key:
        return None
    try:
        from projectionist.logging_config import resolve_data_dir
        from projectionist.theater.poster_cache import get_poster_cache

        hit = get_poster_cache(resolve_data_dir()).get(rating_key)
    except Exception:  # noqa: BLE001
        return None
    if hit is None or len(hit.body) > CACHE_FALLBACK_MAX_BYTES:
        return None
    return hit.body, hit.content_type or "image/jpeg"


def default_fetcher(settings: Any) -> Fetcher:
    """Plex transcode, then the poster cache; remembered per process."""

    def fetch(rating_key: str, width: int, height: int) -> Optional[Tuple[bytes, str]]:
        key = (str(rating_key), int(width), int(height))
        with _lru_lock:
            if key in _lru:
                _lru.move_to_end(key)
                return _lru[key]
        found = _plex_transcode(settings, rating_key, width, height) or _art_cache(settings, rating_key)
        with _lru_lock:
            _lru[key] = found
            _lru.move_to_end(key)
            while len(_lru) > _LRU_MAX:
                _lru.popitem(last=False)
        return found

    return fetch


def fetch_poster(settings: Any, rating_key: str, width: int, height: int) -> Optional[Tuple[bytes, str]]:
    """One poster's bytes at ``width`` x ``height`` (already 2x the display size), or ``None``."""
    return default_fetcher(settings)(rating_key, width, height)


class PosterSet:
    """Attaches posters to titles within the budget: 60 KB an image, 1 MB an email.

    Attach in order of importance. Once the budget is spent, later posters are
    left out, so the "New in the collection" strip (attached last) drops first.
    """

    def __init__(self, fetcher: Optional[Fetcher], *, budget: int = EMAIL_MAX_BYTES - BODY_ALLOWANCE) -> None:
        self._fetch = fetcher
        self.budget = int(budget)
        self.used = 0
        self.images: List[InlineImage] = []
        self._by_key: Dict[Tuple[str, int, int], str] = {}

    def attach(self, item: Title, width: int, height: int) -> Title:
        """``item`` with ``poster_cid`` set when its poster fits; else unchanged."""
        if self._fetch is None or not item.rating_key:
            return item
        size = (str(item.rating_key), int(width) * 2, int(height) * 2)
        cid = self._by_key.get(size)
        if cid is None:
            found = self._fetch(*size)
            if not found:
                return item
            data, content_type = found
            if len(data) > IMAGE_MAX_BYTES or self.used + len(data) > self.budget:
                return item
            digest = hashlib.sha1(f"{size}".encode()).hexdigest()[:12]
            cid = f"poster-{digest}@projectionist"
            ext = "png" if "png" in content_type else "jpg"
            self.images.append(InlineImage(cid=cid, data=data, content_type=content_type, filename=f"poster-{digest}.{ext}"))
            self.used += len(data)
            self._by_key[size] = cid
        from dataclasses import replace

        return replace(item, poster_cid=cid)
