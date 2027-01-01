"""Authenticated cached posters and backdrops (EXP-006).

Payloads point at ``/api/library/art/...``. The route reads the library row and
fetches under the SEC-013 policy. Clients never receive the upstream URL.
"""

from __future__ import annotations

import asyncio
from typing import Any, Mapping, Optional
from urllib.parse import quote, urlencode

from projectionist.library.art_egress import (
    ArtBlocked,
    ArtUnavailable,
    ArtUpstream,
    fetch_art,
    plan_art_fetch,
)
from projectionist.library.db_io import run_db
from projectionist.privacy.schema import strip_plex_token_from_url
from projectionist.theater.poster_cache import CachedPoster, get_poster_cache, source_fingerprint

ART_CACHE_NAME = "library-art-cache"
_KINDS = frozenset({"poster", "backdrop", "thumb"})
_MEDIA_TYPES = frozenset({"movie", "show"})
_ART_WIDTHS = (185, 342, 500, 780)


def clamp_art_width(width: int) -> int:
    """Nearest served poster width, or 0 for the original picture."""
    try:
        wanted = int(width)
    except (TypeError, ValueError):
        return 0
    if wanted <= 0:
        return 0
    for allowed in _ART_WIDTHS:
        if wanted <= allowed:
            return allowed
    return _ART_WIDTHS[-1]


def resize_art(body: bytes, content_type: str, width: int) -> tuple[bytes, str]:
    """A smaller copy of ``body`` at ``width``, or the original when it cannot be resized."""
    target = clamp_art_width(width)
    if target <= 0 or not body:
        return body, content_type
    try:
        from io import BytesIO

        from PIL import Image
    except ImportError:
        return body, content_type
    try:
        image = Image.open(BytesIO(body))
        image.load()
        if image.width <= target:
            return body, content_type
        height = max(1, round(image.height * (target / image.width)))
        resized = image.resize((target, height))
        out = BytesIO()
        fmt = "PNG" if "png" in str(content_type).lower() else "JPEG"
        if fmt == "JPEG" and resized.mode not in {"RGB", "L"}:
            resized = resized.convert("RGB")
        resized.save(out, format=fmt, quality=82)
        return out.getvalue(), "image/png" if fmt == "PNG" else "image/jpeg"
    except Exception:  # noqa: BLE001 - a bad picture still serves as stored
        return body, content_type


class ArtNotFound(Exception):
    """No art for this title, or this viewer may not see it."""


def art_route(media_type: str, id_type: str, item_id: str, kind: str, *, version: str = "") -> str:
    """Address of a title's art. ``version`` changes with the picture, so a browser that
    kept the old one asks again."""
    query = urlencode((("id_type", id_type), ("kind", kind), *((("v", version),) if version else ())))
    return f"/api/library/art/{quote(media_type, safe='')}/{quote(str(item_id), safe='')}?{query}"


def _positive_int(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _identity(item: Mapping[str, Any]) -> Optional[tuple[str, str, str]]:
    if item.get("in_library") is False:
        return None
    media_type = str(item.get("media_type") or "").strip().lower()
    if media_type == "episode":
        media_type = "show"
    if media_type not in _MEDIA_TYPES:
        return None
    tmdb_id = _positive_int(item.get("tmdb_id"))
    if tmdb_id:
        return media_type, "tmdb", str(tmdb_id)
    rating_key = str(item.get("rating_key") or "").strip()
    if rating_key:
        return media_type, "rating_key", rating_key
    if media_type == "show":
        tvdb_id = _positive_int(item.get("tvdb_id"))
        if tvdb_id:
            return media_type, "tvdb", str(tvdb_id)
    return None


def _store_backdrop_accent(cache: Any, miss_key: str, body: bytes) -> None:
    """Compute the room-light colour once, when the backdrop is cached."""
    from projectionist.library.art_accent import accent_from_image_bytes

    if cache.get_accent(miss_key):
        return
    accent = accent_from_image_bytes(body)
    if accent:
        cache.put_accent(miss_key, accent)


def serialize_library_art(payload: Any, settings: object) -> Any:
    """Set poster and backdrop addresses to the art route for library items.

    Hub, Continue Watching, Because you watched, related titles, search,
    holiday rails, and Live all use this. It has to run before the privacy
    sanitizer. That sanitizer keeps an art-route address and drops a tokenized
    Plex thumb, so a feed that sanitizes first cannot grow the picture back.
    """
    return point_cached_art(payload, settings)


def _row_cell(row: Mapping[str, Any], key: str) -> Any:
    try:
        keys = row.keys()
    except AttributeError:
        return None
    if key not in keys:
        return None
    return row[key]


def _program_from_library_row(program: dict[str, Any], row: Mapping[str, Any]) -> None:
    media_type = str(_row_cell(row, "media_type") or program.get("media_type") or program.get("type") or "")
    program["media_type"] = media_type.strip().lower()
    program["rating_key"] = str(_row_cell(row, "rating_key") or program.get("plexRatingKey") or "")
    program["in_library"] = True
    tmdb_id = _positive_int(_row_cell(row, "tmdb_id"))
    if tmdb_id:
        program["tmdb_id"] = tmdb_id
    tvdb_id = _positive_int(_row_cell(row, "tvdb_id"))
    if tvdb_id:
        program["tvdb_id"] = tvdb_id
    program["poster_url"] = str(_row_cell(row, "poster_url") or "")
    program["backdrop_url"] = str(_row_cell(row, "backdrop_url") or "")


def _fill_live_program_art(payload: Any, db: Any, cache: dict[str, Any]) -> Any:
    """Copy a guide payload and hang library art on programs we can name."""
    if isinstance(payload, Mapping):
        out = {key: _fill_live_program_art(value, db, cache) for key, value in payload.items()}
        key = str(out.get("plexRatingKey") or "").strip()
        if not key or str(out.get("poster_url") or "").strip():
            return out
        if key not in cache:
            try:
                cache[key] = db.library_item_by_rating_key(key)
            except Exception:  # noqa: BLE001 — a guide cell without a row keeps no art
                cache[key] = None
        row = cache[key]
        if isinstance(row, Mapping):
            _program_from_library_row(out, row)
        return out
    if isinstance(payload, list):
        return [_fill_live_program_art(item, db, cache) for item in payload]
    return payload


def serialize_live_guide(payload: Any, db: Any, settings: object) -> Any:
    """Live guide cells use the same art route as a library card."""
    filled = _fill_live_program_art(payload, db, {})
    return serialize_library_art(filled, settings)


def point_cached_art(payload: Any, settings: object) -> Any:
    """Replace servable poster and backdrop URLs with the art route.

    Copies the payload. Items that are not in the library keep a public CDN
    URL when they already have one.
    """
    if isinstance(payload, Mapping):
        out = {key: point_cached_art(value, settings) for key, value in payload.items()}
        identity = _identity(payload)
        if identity is None:
            return out
        media_type, id_type, item_id = identity
        for kind, field in (("poster", "poster_url"), ("backdrop", "backdrop_url")):
            raw = payload.get(field)
            plan = plan_art_fetch(raw, settings) if isinstance(raw, str) else None
            if plan is not None:
                version = source_fingerprint(plan.url)[:8]
                out[field] = art_route(media_type, id_type, item_id, kind, version=version)
        return out
    if isinstance(payload, list):
        return [point_cached_art(item, settings) for item in payload]
    return payload


def player_art(playable: Mapping[str, Any], settings: object) -> dict[str, Any]:
    """A title about to play, with its art on the art route.

    The library row holds Plex's own address, which carries the server's token.
    An episode shows its series' art. Art the route can't serve is left out.
    """
    episode = str(playable.get("media_type") or "") == "episode"
    pointed = point_cached_art(
        {
            "media_type": playable.get("media_type"),
            "rating_key": playable.get("show_rating_key") if episode else playable.get("rating_key"),
            "poster_url": playable.get("poster_url"),
            "backdrop_url": playable.get("backdrop_url"),
        },
        settings,
    )
    out = dict(playable)
    for field in ("poster_url", "backdrop_url"):
        out[field] = strip_plex_token_from_url(str(pointed.get(field) or ""))
    return out


def _row_dict(row: Any) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    if isinstance(row, Mapping):
        return dict(row)
    try:
        return {key: row[key] for key in row.keys()}
    except (AttributeError, TypeError):
        return None


def _episode_art_row(db: Any, rating_key: str) -> Optional[dict[str, Any]]:
    try:
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT e.rating_key, e.thumb_url, e.season_number, e.episode_number,
                       s.tmdb_id AS show_tmdb_id,
                       s.content_rating AS show_content_rating,
                       s.poster_url AS show_poster_url,
                       s.backdrop_url AS show_backdrop_url
                FROM library_episodes e
                LEFT JOIN library_items s ON s.id = e.show_item_id
                WHERE e.rating_key = ?
                LIMIT 1
                """,
                (rating_key,),
            ).fetchone()
    except Exception:  # noqa: BLE001 — older schemas or stubs without library_episodes
        return None
    found = _row_dict(row)
    if found is None:
        return None
    return {
        "media_type": "episode",
        "rating_key": str(found.get("rating_key") or rating_key),
        "thumb_url": str(found.get("thumb_url") or "").strip(),
        "season_number": found.get("season_number"),
        "episode_number": found.get("episode_number"),
        "show_tmdb_id": _positive_int(found.get("show_tmdb_id")) or None,
        "poster_url": str(found.get("show_poster_url") or "").strip(),
        "backdrop_url": str(found.get("show_backdrop_url") or "").strip(),
        "content_rating": str(found.get("show_content_rating") or "").strip(),
    }


def _tmdb_episode_still_url(
    settings: Any,
    show_tmdb_id: Any,
    season_number: Any,
    episode_number: Any,
) -> Optional[str]:
    """Best-effort TMDB episode still URL when Plex lacks an episode thumb."""
    tmdb_key = str(getattr(settings, "tmdb_api_key", "") or "").strip() if settings is not None else ""
    tmdb_id = _positive_int(show_tmdb_id)
    if not tmdb_key or not tmdb_id or season_number is None or episode_number is None:
        return None
    try:
        season_num = int(season_number)
        ep_num = int(episode_number)
    except (TypeError, ValueError):
        return None
    try:
        from projectionist.connectors.tmdb import TMDBClient

        payload = TMDBClient(tmdb_key, timeout=6).tv_season_details(tmdb_id, season_num)
    except Exception:  # noqa: BLE001 — fallback must never raise
        return None
    for entry in (payload or {}).get("episodes") or []:
        if not isinstance(entry, Mapping):
            continue
        try:
            if int(entry.get("episode_number")) != ep_num:
                continue
        except (TypeError, ValueError):
            continue
        still_path = str(entry.get("still_path") or "").strip()
        if still_path.startswith("/"):
            return f"https://image.tmdb.org/t/p/w500{still_path}"
    return None


def _safe_episode_thumb_fallback(rating_key: str) -> str:
    key = str(rating_key or "").strip()
    if not key or ".." in key or "/" in key or "\\" in key or "?" in key or "#" in key:
        return ""
    return f"/library/metadata/{quote(key, safe='')}/thumb"


def resolve_art_row(
    db: Any, media_type: str, item_id: str, id_type: str
) -> Optional[dict[str, Any]]:
    kind = str(media_type or "").strip().lower()
    ident = str(item_id or "").strip()
    which = str(id_type or "").strip().lower()
    if not ident:
        return None
    if kind == "episode":
        if which != "rating_key":
            return None
        return _episode_art_row(db, ident)
    if kind == "title" and which == "rating_key":
        # A picture's address names the title, not whether it's a film or a series.
        return _row_dict(db.library_item_by_rating_key(ident))
    if kind not in _MEDIA_TYPES:
        return None
    row = None
    if which == "rating_key":
        row = db.library_item_by_rating_key(ident)
    elif which == "tmdb":
        tmdb_id = _positive_int(ident)
        if tmdb_id:
            row = db.library_item_by_tmdb(tmdb_id, kind)
    elif which == "tvdb" and kind == "show":
        tvdb_id = _positive_int(ident)
        if tvdb_id:
            row = db.library_item_by_tvdb(tvdb_id)
    found = _row_dict(row)
    if found is None:
        return None
    if str(found.get("media_type") or "").strip().lower() not in {kind, ""}:
        return None
    return found


async def _outside_row(
    settings: Any, media_type: str, tmdb_id: int, kind: str, *, youth: bool, data_dir: Any
) -> dict[str, Any]:
    from projectionist.library import outside_art

    cache = get_poster_cache(data_dir, cache_name=ART_CACHE_NAME) if data_dir is not None else None
    if cache is not None and cache.is_negative(f"outside:{media_type}:{tmdb_id}:{kind}"):
        raise ArtNotFound()
    return await asyncio.to_thread(outside_art.outside_row, settings, media_type, tmdb_id, kind, youth=youth)


async def load_cached_art(
    db: Any,
    settings: Any,
    *,
    media_type: str,
    item_id: str,
    id_type: str,
    kind: str,
    user: Any,
    data_dir: Any,
    width: int = 0,
) -> tuple[bytes, str, str]:
    """Return ``(body, media_type, etag)`` for one poster, backdrop, or episode still."""
    art_kind = str(kind or "").strip().lower()
    if art_kind not in _KINDS:
        raise ArtNotFound()
    # A page asks for dozens at once: database and disk reads stay off the event loop.
    from projectionist.youth.apply import art_allowed_for_user, youth_gate_active

    if id_type == "outside":
        number = _positive_int(item_id)
        if media_type not in _MEDIA_TYPES or art_kind not in ("poster", "backdrop") or not number:
            raise ArtNotFound()
        row: Optional[dict[str, Any]] = await _outside_row(
            settings, media_type, number, art_kind, youth=youth_gate_active(user), data_dir=data_dir
        )
    else:
        row = await run_db(resolve_art_row, db, media_type, item_id, id_type)
    if row is None:
        raise ArtNotFound()

    if not art_allowed_for_user(row, user=user, settings=settings, db=db):
        raise ArtNotFound()
    if art_kind == "thumb":
        if str(media_type or "").strip().lower() != "episode":
            raise ArtNotFound()
        raw_url = str(row.get("thumb_url") or "").strip() or _safe_episode_thumb_fallback(
            str(row.get("rating_key") or item_id)
        )
    else:
        field = "poster_url" if art_kind == "poster" else "backdrop_url"
        raw_url = str(row.get(field) or "")
    plan = plan_art_fetch(raw_url, settings)
    can_try_tmdb_still = (
        art_kind == "thumb"
        and bool(str(getattr(settings, "tmdb_api_key", "") or "").strip())
        and row.get("show_tmdb_id") is not None
        and row.get("season_number") is not None
        and row.get("episode_number") is not None
    )
    if plan is None and not can_try_tmdb_still:
        raise ArtNotFound()

    async def _fetch_primary_or_fallback() -> tuple[bytes, str, str]:
        if plan is not None:
            try:
                body, media = await fetch_art(plan, settings)
                return body, media, plan.url
            except (ArtBlocked, ArtUnavailable):
                if not can_try_tmdb_still:
                    raise
        if can_try_tmdb_still:
            fallback_url = await asyncio.to_thread(
                _tmdb_episode_still_url,
                settings,
                row.get("show_tmdb_id"),
                row.get("season_number"),
                row.get("episode_number"),
            )
            fallback_plan = plan_art_fetch(fallback_url or "", settings)
            if fallback_plan is not None:
                body, media = await fetch_art(fallback_plan, settings)
                return body, media, fallback_plan.url
        raise ArtUnavailable("no art available")

    served_width = clamp_art_width(width)
    # A title without art has none at any width, so misses are kept under one key.
    miss_key = f"{id_type}:{media_type}:{item_id}:{art_kind}"
    cache_key = f"{miss_key}:w{served_width}" if served_width else miss_key
    cache = get_poster_cache(data_dir, cache_name=ART_CACHE_NAME) if data_dir is not None else None
    if cache is not None:
        if cache.is_negative(miss_key):
            raise ArtNotFound()
        # A picture kept from another address (a rematch, a new poster) is not this
        # title's any more. Episode stills may come from a fallback address, so they aren't compared.
        wanted = source_fingerprint(plan.url) if plan is not None and not can_try_tmdb_still else ""

        def _current(poster: Optional[CachedPoster]) -> bool:
            return poster is not None and wanted in ("", poster.source_fingerprint)

        hit = await run_db(cache.get, cache_key)
        if hit is not None and _current(hit):
            return hit.body, hit.content_type, hit.etag

        async def _load():
            again = await run_db(cache.get, cache_key)
            if _current(again):
                return again
            try:
                body, media, source_url = await _fetch_primary_or_fallback()
            except (ArtBlocked, ArtUnavailable) as exc:
                cache.remember_miss(miss_key)
                raise ArtNotFound() from exc
            except ArtUpstream:
                raise
            if served_width:
                body, media = await asyncio.to_thread(resize_art, body, media, served_width)
            stored_poster = await run_db(cache.put, cache_key, body, media, source=source_url)
            if art_kind == "backdrop":
                await run_db(_store_backdrop_accent, cache, miss_key, stored_poster.body)
            return stored_poster

        stored = await cache.single_flight(cache_key, _load)
        return stored.body, stored.content_type, stored.etag

    try:
        body, media, _source_url = await _fetch_primary_or_fallback()
    except (ArtBlocked, ArtUnavailable) as exc:
        raise ArtNotFound() from exc
    from projectionist.theater.poster_cache import content_etag

    if served_width:
        body, media = await asyncio.to_thread(resize_art, body, media, served_width)
    return body, media, content_etag(body)
