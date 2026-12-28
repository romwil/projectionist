"""Theater poster proxy — never emit tokenized Plex URLs on the wire."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional, Tuple

from fastapi import HTTPException, Response

from projectionist.config_store import Settings
from projectionist.library.art_egress import (
    ArtBlocked,
    ArtUnavailable,
    ArtUpstream,
    fetch_art,
    plan_art_fetch,
)
from projectionist.library.db import Database
from projectionist.theater import POSTER_CACHE_CONTROL
from projectionist.theater.poster_cache import (
    CachedPoster,
    get_poster_cache,
)

logger = logging.getLogger(__name__)

def resolve_library_poster_url(db: Database, rating_key: str) -> Optional[str]:
    key = str(rating_key or "").strip()
    if not key:
        return None
    try:
        row = db.library_item_by_rating_key(key)
    except Exception:  # noqa: BLE001
        return None
    if row is None:
        return None
    raw = row["poster_url"] if "poster_url" in row.keys() else ""
    url = str(raw or "").strip()
    return url or None


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Poster not found")


async def _upstream_fetch(
    db: Database,
    settings: Settings,
    *,
    rating_key: str,
) -> Tuple[bytes, str, str]:
    """Fetch by the same rules as library art (SEC-013, SEC-047): the known art hosts or
    this household's Plex, each redirect checked, and only bytes that are an image."""
    plan = plan_art_fetch(resolve_library_poster_url(db, rating_key) or "", settings)
    if plan is None:
        raise _not_found()
    try:
        body, content_type = await fetch_art(plan, settings)
    except ArtUpstream as exc:
        logger.debug("theater poster fetch failed: %s", exc)
        raise HTTPException(status_code=502, detail="Poster upstream failed") from exc
    except (ArtBlocked, ArtUnavailable) as exc:
        logger.debug("theater poster not used: %s", exc)
        raise _not_found() from exc
    return body, content_type, plan.url


def _upstream_fetch_sync(
    db: Database,
    settings: Settings,
    *,
    rating_key: str,
) -> Tuple[bytes, str, str]:
    """For the prefetch thread, which has no event loop."""
    return asyncio.run(_upstream_fetch(db, settings, rating_key=rating_key))


async def fetch_poster_bytes(
    db: Database,
    settings: Settings,
    *,
    rating_key: str,
    data_dir: Optional[Path] = None,
) -> Tuple[bytes, str, str]:
    """Return (body, content_type, etag) for a library poster, with shared cache."""
    key = str(rating_key or "").strip()
    if not key:
        raise _not_found()

    cache = get_poster_cache(data_dir) if data_dir is not None else None
    if cache is not None:
        if cache.is_negative(key):
            raise _not_found()
        # Disk reads and writes stay off the event loop: one slow file would hold up everyone.
        hit = await asyncio.to_thread(cache.get, key)
        if hit is not None:
            return hit.body, hit.content_type, hit.etag

        async def _load() -> CachedPoster:
            # Re-check after winning single-flight.
            again = await asyncio.to_thread(cache.get, key)
            if again is not None:
                return again
            try:
                body, content_type, source = await _upstream_fetch(
                    db, settings, rating_key=key
                )
            except HTTPException as exc:
                if exc.status_code == 404:
                    cache.remember_miss(key)
                raise
            return await asyncio.to_thread(cache.put, key, body, content_type, source=source)

        poster = await cache.single_flight(key, _load)
        return poster.body, poster.content_type, poster.etag

    body, content_type, _source = await _upstream_fetch(db, settings, rating_key=key)
    from projectionist.theater.poster_cache import content_etag

    return body, content_type, content_etag(body)


def fetch_poster_bytes_sync(
    db: Database,
    settings: Settings,
    *,
    rating_key: str,
    data_dir: Optional[Path] = None,
) -> Tuple[bytes, str, str]:
    """Sync variant for background prefetch threads."""
    key = str(rating_key or "").strip()
    if not key:
        raise _not_found()

    cache = get_poster_cache(data_dir) if data_dir is not None else None
    if cache is not None:
        if cache.is_negative(key):
            raise _not_found()
        hit = cache.get(key)
        if hit is not None:
            return hit.body, hit.content_type, hit.etag
        try:
            body, content_type, source = _upstream_fetch_sync(
                db, settings, rating_key=key
            )
        except HTTPException as exc:
            if exc.status_code == 404:
                cache.remember_miss(key)
            raise
        poster = cache.put(key, body, content_type, source=source)
        return poster.body, poster.content_type, poster.etag

    body, content_type, _source = _upstream_fetch_sync(db, settings, rating_key=key)
    from projectionist.theater.poster_cache import content_etag

    return body, content_type, content_etag(body)


def poster_response(
    body: bytes,
    content_type: str,
    *,
    etag: str = "",
) -> Response:
    headers = {
        "Cache-Control": POSTER_CACHE_CONTROL,
        "X-Content-Type-Options": "nosniff",
    }
    if etag:
        headers["ETag"] = etag
    return Response(
        content=body,
        media_type=content_type,
        headers=headers,
    )
