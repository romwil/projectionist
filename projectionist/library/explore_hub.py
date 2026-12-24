"""Explore hub aggregate with stale-while-revalidate caching.

Explore used to fire a dozen feed requests (plus overview/health) on every visit.
The hub endpoint returns one payload. Recompute is intentionally **off the request
path** after the first successful build:

* Soft TTL — payload is considered fresh.
* After soft TTL — serve the last payload immediately and refresh in the background.
* Process restart — hydrate from durable ``sync_state`` and refresh in the background.
* True cold miss — return local SQL shelves on this response (slow rails stay
  pending). A single-flight background build fills Plex, spotlights, and the
  seasonal snapshot for the next poll. Do not wait on those before first paint.
* Slow rails (Plex on-deck, full-library spotlights, the seasonal snapshot) must not
  hold the fast rails. The builder publishes the local rails first, then fills the
  slow ones in. A poll during that window returns whatever is already ready.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
import time
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Set

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexClient
from projectionist.library.db import Database
from projectionist.library.feeds import (
    EXPLORE_RAIL_LIMIT,
    feed_afterglow,
    feed_continue_watching,
    feed_director_spotlight,
    feed_for_you,
    feed_genre_spotlight,
    feed_on_this_day,
    feed_recent_releases,
    feed_recently_added,
    feed_recently_added_episodes,
    feed_revisit_these,
    feed_seasonal_spotlight,
    feed_unfinished,
    member_plex_client,
)
from projectionist.library.health import compute_library_health
from projectionist.library.query import library_overview

logger = logging.getLogger(__name__)

# Fresh window — after this, still serve cache but kick a background recompute.
HUB_CACHE_SOFT_TTL_SECONDS = 120.0
# Keep memory/disk entries this long for SWR (revalidate asynchronously).
HUB_CACHE_HARD_TTL_SECONDS = 6 * 3600.0
# Bump the version when "why" rules change so a stored rail cannot replay old reasons.
HUB_DISK_KEY_PREFIX = "explore_hub:v2:"

HUB_CACHE_TTL_SECONDS = HUB_CACHE_SOFT_TTL_SECONDS  # back-compat alias for tests/stats
# Continue Watching may ask Plex. Cap it so a sleeping server cannot stall the
# rest of the hub; the rail falls back to local progress when the probe fails.
HUB_PLEX_TIMEOUT_SECONDS = 3

_LOCK = threading.Lock()
# key -> (soft_expires_at, hard_expires_at, payload)
_CACHE: Dict[str, tuple[float, float, Dict[str, Any]]] = {}
# Single-flight background refresh keys.
_REFRESHING: set[str] = set()
_REFRESH_LOCK = threading.Lock()
# Continue Watching-only refresh after in-app playback. Does not republish a
# warming hub, so local rails stay on screen.
_CW_REFRESHING: set[str] = set()
_CW_REFRESH_LOCK = threading.Lock()
# cache key -> build context for a background on-deck refresh
_CONTEXTS: Dict[str, Dict[str, Any]] = {}
_CONTEXT_LOCK = threading.Lock()

_RAIL_KEYS = (
    "continue_watching",
    "for_you",
    "unfinished",
    "recently_added",
    "recently_added_episodes",
    "recent_releases",
    "revisit_these",
    "on_this_day",
    "director_spotlight",
    "genre_spotlight",
    "seasonal_spotlight",
    "afterglow",
)


def _cap_rail_limit(rail_limit: int) -> int:
    """Explore shelf length. Matches the Plex on-deck window, not the old short cap."""
    return max(1, min(int(rail_limit or EXPLORE_RAIL_LIMIT), EXPLORE_RAIL_LIMIT))


def _remember_hub_context(
    cache_key: str,
    db: Database,
    settings: Settings,
    *,
    rail_limit: int,
    user_id: Optional[str] = None,
) -> None:
    with _CONTEXT_LOCK:
        _CONTEXTS[cache_key] = {
            "db_path": str(getattr(db, "path", "") or ""),
            "settings": settings,
            "rail_limit": _cap_rail_limit(rail_limit),
            "user_id": str(user_id or ""),
        }


def invalidate_explore_hub_cache() -> None:
    """Mark hub entries stale so the next request serves SWR + background refresh.

    Does **not** drop payloads — wiping would force a cold hang on the next visit
    right after library sync.
    """
    now = time.monotonic()
    with _LOCK:
        for key, (_soft, hard, payload) in list(_CACHE.items()):
            _CACHE[key] = (now, hard, payload)


def _item_matches_deleted_keys(item: Any, deleted_keys: Set[str]) -> bool:
    if not isinstance(item, Mapping):
        return False
    for field in ("rating_key", "plex_rating_key", "play_rating_key", "show_rating_key"):
        val = str(item.get(field) or "").strip()
        if val and val in deleted_keys:
            return True
    return False


def _strip_keys_from_hub_payload(
    payload: Dict[str, Any],
    deleted_keys: Set[str],
) -> tuple[Dict[str, Any], bool]:
    rails = payload.get("rails")
    if not isinstance(rails, dict):
        return payload, False
    changed = False
    next_rails = dict(rails)
    for rail_key, rail in rails.items():
        if not isinstance(rail, dict):
            continue
        items = rail.get("items")
        if not isinstance(items, list) or not items:
            continue
        kept = [item for item in items if not _item_matches_deleted_keys(item, deleted_keys)]
        if len(kept) == len(items):
            continue
        changed = True
        removed_count = len(items) - len(kept)
        updated_rail = dict(rail)
        updated_rail["items"] = kept
        if "total" in updated_rail and isinstance(updated_rail.get("total"), (int, float)):
            updated_rail["total"] = max(len(kept), int(updated_rail["total"]) - removed_count)
        else:
            updated_rail["total"] = len(kept)
        next_rails[rail_key] = updated_rail
    if not changed:
        return payload, False
    updated = dict(payload)
    updated["rails"] = next_rails
    return updated, True


def evict_items_from_explore_hub_cache(
    db: Optional[Database],
    rating_keys: Sequence[str],
) -> int:
    """Immediately strip deleted items from in-memory and persisted Explore hub caches.

    Marks cached entries soft-stale so the next visit omits the deleted titles
    immediately while refreshing in the background to backfill rail limits.
    """
    deleted = {str(key or "").strip() for key in rating_keys if str(key or "").strip()}
    if not deleted:
        return 0
    now = time.monotonic()
    updated_entries = 0
    with _LOCK:
        for key, (_soft, hard, payload) in list(_CACHE.items()):
            stripped, changed = _strip_keys_from_hub_payload(payload, deleted)
            _CACHE[key] = (now, hard, stripped)
            if changed:
                updated_entries += 1

    if db is not None:
        try:
            prefix_like = f"{HUB_DISK_KEY_PREFIX}%"
            with db.connect() as conn:
                rows = conn.execute(
                    "SELECT key, value FROM sync_state WHERE key LIKE ?",
                    (prefix_like,),
                ).fetchall()
            for row in rows:
                state_key = str(row["key"])
                raw = row["value"]
                if not raw:
                    continue
                try:
                    parsed = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(parsed, dict):
                    continue
                stripped, changed = _strip_keys_from_hub_payload(parsed, deleted)
                if changed:
                    db.set_sync_state(state_key, json.dumps(stripped))
                    updated_entries += 1
        except Exception:  # noqa: BLE001 — disk cache cleanup must not fail deletion
            logger.debug("explore hub disk eviction failed", exc_info=True)

    return updated_entries


def _empty_rail(feed_name: str, *, pending: bool = False) -> Dict[str, Any]:
    rail: Dict[str, Any] = {"feed": feed_name, "items": [], "total": 0, "note": None}
    if pending:
        rail["pending"] = True
    return rail


def _warming_payload(*, rail_limit: int, is_youth: bool) -> Dict[str, Any]:
    rails: Dict[str, Any] = {
        "continue_watching": _empty_rail("continue-watching", pending=True),
        "for_you": _empty_rail("for-you", pending=True),
        "unfinished": _empty_rail("unfinished", pending=True),
        "recently_added": _empty_rail("recently-added", pending=True),
        "recently_added_episodes": _empty_rail("recently-added-episodes", pending=True),
        "recent_releases": _empty_rail("recent-releases", pending=True),
        "revisit_these": _empty_rail("revisit-these", pending=True),
        "on_this_day": _empty_rail("on-this-day", pending=True),
        "director_spotlight": _empty_rail("director-spotlight", pending=True),
        "genre_spotlight": _empty_rail("genre-spotlight", pending=True),
        "seasonal_spotlight": _empty_rail("seasonal-spotlight", pending=True),
        "afterglow": _empty_rail("afterglow", pending=True),
    }
    if is_youth:
        rails["pick_for_me"] = None
    return {
        "feed": "explore-hub",
        "generated_at": int(time.time()),
        "cached": False,
        "stale": False,
        "warming": True,
        "rails": rails,
        "overview": {},
        "health": {},
        "rail_limit": _cap_rail_limit(rail_limit),
    }


def _cache_get_entry(
    key: str,
) -> Optional[tuple[bool, bool, Dict[str, Any]]]:
    """Return (fresh, within_hard, payload) or None if missing/hard-expired."""
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
        if not hit:
            return None
        soft_expires, hard_expires, payload = hit
        if now >= hard_expires:
            _CACHE.pop(key, None)
            return None
        fresh = now < soft_expires
        return fresh, True, payload


def _cache_set(key: str, payload: Dict[str, Any], *, soft_ttl: float = HUB_CACHE_SOFT_TTL_SECONDS) -> None:
    soft = max(0.0, float(soft_ttl))
    hard = max(soft if soft > 0 else 1.0, HUB_CACHE_HARD_TTL_SECONDS)
    now = time.monotonic()
    with _LOCK:
        # soft_ttl=0 → immediately soft-stale (SWR from disk / post-invalidate).
        _CACHE[key] = (now + soft, now + hard, payload)


def _disk_key(cache_key: str) -> str:
    return f"{HUB_DISK_KEY_PREFIX}{cache_key}"


def _disk_load(db: Database, cache_key: str) -> Optional[Dict[str, Any]]:
    raw = db.get_sync_state(_disk_key(cache_key))
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("rails"), dict):
        return None
    generated_at = parsed.get("generated_at")
    try:
        age = time.time() - float(generated_at or 0)
    except (TypeError, ValueError):
        age = HUB_CACHE_HARD_TTL_SECONDS + 1
    if age > HUB_CACHE_HARD_TTL_SECONDS:
        return None
    return parsed


def _disk_store(db: Database, cache_key: str, payload: Dict[str, Any]) -> None:
    try:
        to_store = {
            "feed": payload.get("feed"),
            "generated_at": payload.get("generated_at"),
            "rails": payload.get("rails") or {},
            "overview": payload.get("overview") or {},
            "health": payload.get("health") or {},
            "rail_limit": payload.get("rail_limit"),
        }
        db.set_sync_state(_disk_key(cache_key), json.dumps(to_store))
    except Exception:  # noqa: BLE001 — disk cache must never break Explore
        logger.debug("explore hub disk store failed", exc_info=True)


def _coerce_rail(existing: Mapping[str, Any], builder: Callable[[], Any], *, key: str) -> Dict[str, Any]:
    """Run one rail. A failure becomes an honest empty rail, not a hung hub."""
    try:
        rail = builder()
    except Exception:  # noqa: BLE001 — one rail must not drop the rest of Explore
        logger.exception("explore hub rail failed key=%s", key)
        rail = None
    if not isinstance(rail, dict):
        return _empty_rail(str(existing.get("feed") or key))
    settled = dict(rail)
    settled.pop("pending", None)
    return settled


def _emit_partial(
    payload: Dict[str, Any],
    on_partial: Optional[Callable[[Dict[str, Any]], None]],
) -> None:
    if on_partial is None:
        return
    on_partial(copy.deepcopy(payload))


def _read_cached_overview(db: Database) -> Dict[str, Any]:
    """Overview already on disk. Never recomputes — a miss stays empty for this paint."""
    from projectionist.library.query import OVERVIEW_CACHE_KEY

    raw = db.get_sync_state(OVERVIEW_CACHE_KEY)
    if not raw:
        return {}
    try:
        cached = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return {}
    if isinstance(cached, dict) and "by_media_type" in cached:
        return cached
    return {}


def _fast_rail_builders(
    db: Database,
    *,
    capped: int,
    user_id: Optional[str],
    multi_user_enabled: bool = False,
    youth_max_rating: Optional[str] = None,
) -> tuple[tuple[str, Callable[[], Any]], ...]:
    return (
        (
            "for_you",
            lambda: feed_for_you(
                db,
                limit=capped,
                user_id=user_id,
                multi_user_enabled=multi_user_enabled,
                youth_max_rating=youth_max_rating,
            ),
        ),
        ("unfinished", lambda: feed_unfinished(db, limit=capped, idle_days=60)),
        ("recently_added", lambda: feed_recently_added(db, limit=capped, days=30)),
        ("recently_added_episodes", lambda: feed_recently_added_episodes(db, limit=capped, days=30)),
        ("recent_releases", lambda: feed_recent_releases(db, limit=capped, days=90)),
        ("revisit_these", lambda: feed_revisit_these(db, limit=capped, idle_days=60)),
        ("afterglow", lambda: feed_afterglow(db, limit=capped, days=14, user_id=user_id)),
    )


def _fill_fast_rails(
    payload: Dict[str, Any],
    db: Database,
    *,
    capped: int,
    user_id: Optional[str],
    multi_user_enabled: bool = False,
    youth_max_rating: Optional[str] = None,
) -> None:
    """Local SQL shelves only. No Plex, no full-library scan, no overview rebuild."""
    rails = payload["rails"]
    for key, builder in _fast_rail_builders(
        db,
        capped=capped,
        user_id=user_id,
        multi_user_enabled=multi_user_enabled,
        youth_max_rating=youth_max_rating,
    ):
        rails[key] = _coerce_rail(rails[key], builder, key=key)
    payload["overview"] = _read_cached_overview(db)
    payload["generated_at"] = int(time.time())


def _slow_rail_builders(
    db: Database,
    *,
    capped: int,
    member_plex: Optional[PlexClient],
    user_id: Optional[str] = None,
    is_youth: bool = False,
) -> tuple[tuple[str, Callable[[], Any]], ...]:
    # Continue Watching is this member's own progress; Plex on-deck only on their
    # own Plex account (never the server token), and never for Youth.
    on_deck = None if is_youth else member_plex
    return (
        (
            "continue_watching",
            lambda: feed_continue_watching(db, user_id=user_id, limit=capped, plex_client=on_deck),
        ),
        ("on_this_day", lambda: feed_on_this_day(db, limit=capped)),
        ("director_spotlight", lambda: feed_director_spotlight(db, limit=capped)),
        ("genre_spotlight", lambda: feed_genre_spotlight(db, limit=capped)),
        ("seasonal_spotlight", lambda: feed_seasonal_spotlight(db, limit=capped)),
    )


def _fast_partial(
    db: Database,
    *,
    is_youth: bool,
    user_id: Optional[str],
    rail_limit: int,
    multi_user_enabled: bool = False,
    youth_max_rating: Optional[str] = None,
) -> Dict[str, Any]:
    """First paint: local shelves, slow rails still pending."""
    capped = _cap_rail_limit(rail_limit)
    payload = _warming_payload(rail_limit=capped, is_youth=is_youth)
    _fill_fast_rails(
        payload,
        db,
        capped=capped,
        user_id=user_id,
        multi_user_enabled=multi_user_enabled,
        youth_max_rating=youth_max_rating,
    )
    payload["warming"] = True
    return payload


def build_explore_hub(
    db: Database,
    settings: Settings,
    *,
    is_youth: bool = False,
    user_id: Optional[str] = None,
    rail_limit: int = EXPLORE_RAIL_LIMIT,
    on_partial: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Assemble every Explore home rail + pulse in one payload.

    Local rails are published through ``on_partial`` before Plex, the full-library
    spotlights, the seasonal snapshot, and the library-wide pulse scan. Callers
    that omit ``on_partial`` (explicit refresh) still receive the finished payload.
    """
    capped = _cap_rail_limit(rail_limit)
    member_plex = member_plex_client(db, settings, user_id, timeout=HUB_PLEX_TIMEOUT_SECONDS)
    multi_user = bool(getattr(getattr(settings, "features", None), "multi_user_enabled", False))
    youth_max_rating = None
    if is_youth:
        from projectionist.youth.rating_gate import resolve_youth_max_rating

        youth_max_rating = resolve_youth_max_rating(settings)
    payload = _warming_payload(rail_limit=capped, is_youth=is_youth)
    rails = payload["rails"]

    # Publish local shelves before any full-library pulse or slow rail.
    _fill_fast_rails(
        payload,
        db,
        capped=capped,
        user_id=user_id,
        multi_user_enabled=multi_user,
        youth_max_rating=youth_max_rating,
    )
    _emit_partial(payload, on_partial)

    payload["overview"] = library_overview(db, use_cache=True)
    try:
        payload["health"] = compute_library_health(db)
    except Exception:  # noqa: BLE001 — pulse degrades gracefully
        payload["health"] = {}
    payload["generated_at"] = int(time.time())
    _emit_partial(payload, on_partial)

    for key, builder in _slow_rail_builders(
        db, capped=capped, member_plex=member_plex, user_id=user_id, is_youth=is_youth
    ):
        rails[key] = _coerce_rail(rails[key], builder, key=key)
        payload["generated_at"] = int(time.time())
        _emit_partial(payload, on_partial)

    payload["warming"] = False
    payload["generated_at"] = int(time.time())
    return payload


def _public_copy(
    payload: Dict[str, Any],
    *,
    cached: bool,
    stale: bool,
    warming: bool = False,
    db: Optional[Database] = None,
    youth_settings: Optional[Settings] = None,
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    out["cached"] = cached
    out["stale"] = stale
    out["warming"] = warming
    if db is not None:
        from projectionist.library.continue_watching_progress import apply_known_continue_watching

        rails = out.get("rails")
        rail = rails.get("continue_watching") if isinstance(rails, dict) else None
        if isinstance(rail, dict):
            # In-app progress wins over a fresh hub snapshot so Continue Watching
            # does not sit on the on-deck row from before this play.
            rail = apply_known_continue_watching(db, rail, user_id=user_id)
            if youth_settings is not None:
                rail = _youth_gate_rail(rail, youth_settings)
            rails["continue_watching"] = rail
    return out


def _youth_gate_rail(rail: Dict[str, Any], settings: Settings) -> Dict[str, Any]:
    """Apply the shared youth rating gate to one rail's items (Play uses the same ceiling)."""
    from projectionist.youth.rating_gate import youth_visible_rows

    items = rail.get("items") or []
    kept = youth_visible_rows(items, user={"is_youth": True}, settings=settings)
    if len(kept) == len(items):
        return rail
    gated = dict(rail)
    gated["items"] = kept
    gated["total"] = len(kept)
    return gated


def _schedule_refresh(
    cache_key: str,
    db: Database,
    settings: Settings,
    *,
    is_youth: bool,
    user_id: Optional[str],
    rail_limit: int,
) -> None:
    with _REFRESH_LOCK:
        if cache_key in _REFRESHING:
            return
        _REFRESHING.add(cache_key)

    def _run() -> None:
        try:
            def _on_partial(snapshot: Dict[str, Any]) -> None:
                # Soft TTL 0 keeps the partial stale so clients keep polling
                # while slower rails are still pending. Disk stores the finish only.
                _cache_set(cache_key, snapshot, soft_ttl=0.0)

            payload = build_explore_hub(
                db,
                settings,
                is_youth=is_youth,
                user_id=user_id,
                rail_limit=rail_limit,
                on_partial=_on_partial,
            )
            _cache_set(cache_key, payload)
            _disk_store(db, cache_key, payload)
        except Exception:  # noqa: BLE001 — background refresh must not crash the worker
            logger.exception("explore hub background refresh failed key=%s", cache_key)
        finally:
            with _REFRESH_LOCK:
                _REFRESHING.discard(cache_key)

    thread = threading.Thread(
        target=_run,
        name=f"explore-hub-refresh:{cache_key[:48]}",
        daemon=True,
    )
    thread.start()


def _refresh_continue_watching_cache(cache_key: str, db: Database, ctx: Mapping[str, Any]) -> None:
    """Replace only the Continue Watching rail. Other shelves stay as they are."""
    from projectionist.library.continue_watching_progress import apply_known_continue_watching
    from projectionist.library.feeds import feed_continue_watching

    settings = ctx.get("settings")
    if not isinstance(settings, Settings):
        return
    rail_limit = _cap_rail_limit(int(ctx.get("rail_limit") or EXPLORE_RAIL_LIMIT))
    is_youth = cache_key.startswith("youth=1|")
    user_id = str(ctx.get("user_id") or "") or None
    plex = None if is_youth else member_plex_client(db, settings, user_id, timeout=HUB_PLEX_TIMEOUT_SECONDS)
    rail = feed_continue_watching(db, user_id=user_id, limit=rail_limit, plex_client=plex)
    rail = apply_known_continue_watching(db, rail, user_id=user_id)
    if is_youth:
        rail = _youth_gate_rail(rail, settings)
    with _LOCK:
        hit = _CACHE.get(cache_key)
        if not hit:
            return
        soft_expires, hard_expires, payload = hit
        updated = copy.deepcopy(payload)
        rails = updated.get("rails")
        if not isinstance(rails, dict):
            return
        rails["continue_watching"] = rail
        updated["generated_at"] = int(time.time())
        # Keep the existing soft expiry. A playback update must not mark the
        # whole hub warming or force Explore to wait on a cold rebuild.
        _CACHE[cache_key] = (soft_expires, hard_expires, updated)
    _disk_store(db, cache_key, updated)


def refresh_continue_watching_after_playback(db: Database) -> None:
    """Background on-deck refresh after this process recorded play progress."""
    path = str(getattr(db, "path", "") or "")
    with _CONTEXT_LOCK:
        jobs = [(key, dict(ctx)) for key, ctx in _CONTEXTS.items() if ctx.get("db_path") == path]
    for cache_key, ctx in jobs:
        with _CW_REFRESH_LOCK:
            if cache_key in _CW_REFRESHING:
                continue
            _CW_REFRESHING.add(cache_key)

        def _run(cache_key: str = cache_key, ctx: Dict[str, Any] = ctx) -> None:
            try:
                _refresh_continue_watching_cache(cache_key, db, ctx)
            except Exception:  # noqa: BLE001 — on-deck refresh must not surface to playback
                logger.exception("continue watching refresh failed key=%s", cache_key)
            finally:
                with _CW_REFRESH_LOCK:
                    _CW_REFRESHING.discard(cache_key)

        threading.Thread(
            target=_run,
            name=f"continue-watching-refresh:{cache_key[:48]}",
            daemon=True,
        ).start()


def get_explore_hub(
    db: Database,
    settings: Settings,
    *,
    is_youth: bool = False,
    user_id: Optional[str] = None,
    rail_limit: int = EXPLORE_RAIL_LIMIT,
    bypass_cache: bool = False,
) -> Dict[str, Any]:
    """Return Explore hub via stale-while-revalidate (never block on soft-expired)."""
    cache_key = f"youth={int(bool(is_youth))}|uid={user_id or ''}|limit={rail_limit}"
    youth_settings = settings if is_youth else None
    _remember_hub_context(cache_key, db, settings, rail_limit=rail_limit, user_id=user_id)

    if bypass_cache:
        payload = build_explore_hub(
            db,
            settings,
            is_youth=is_youth,
            user_id=user_id,
            rail_limit=rail_limit,
        )
        _cache_set(cache_key, payload)
        _disk_store(db, cache_key, payload)
        return _public_copy(payload, cached=False, stale=False, warming=False, db=db, youth_settings=youth_settings, user_id=user_id)

    entry = _cache_get_entry(cache_key)
    if entry is not None:
        fresh, _within_hard, payload = entry
        if fresh and not payload.get("warming"):
            return _public_copy(payload, cached=True, stale=False, warming=False, db=db, youth_settings=youth_settings, user_id=user_id)
        _schedule_refresh(
            cache_key,
            db,
            settings,
            is_youth=is_youth,
            user_id=user_id,
            rail_limit=rail_limit,
        )
        return _public_copy(
            payload,
            cached=True,
            stale=True,
            warming=bool(payload.get("warming")),
            db=db,
            youth_settings=youth_settings,
            user_id=user_id,
        )

    disk = _disk_load(db, cache_key)
    if disk is not None:
        _cache_set(cache_key, disk, soft_ttl=0.0)  # immediately soft-stale
        _schedule_refresh(
            cache_key,
            db,
            settings,
            is_youth=is_youth,
            user_id=user_id,
            rail_limit=rail_limit,
        )
        return _public_copy(disk, cached=True, stale=True, warming=False, db=db, youth_settings=youth_settings, user_id=user_id)

    # Cold miss — local shelves go out on this response. Plex, spotlights, and
    # the seasonal scan fill the same cache entry in the background.
    youth_max_rating = None
    if is_youth:
        from projectionist.youth.rating_gate import resolve_youth_max_rating

        youth_max_rating = resolve_youth_max_rating(settings)
    partial = _fast_partial(
        db,
        is_youth=is_youth,
        user_id=user_id,
        rail_limit=rail_limit,
        multi_user_enabled=bool(
            getattr(getattr(settings, "features", None), "multi_user_enabled", False)
        ),
        youth_max_rating=youth_max_rating,
    )
    _cache_set(cache_key, partial, soft_ttl=0.0)
    _schedule_refresh(
        cache_key,
        db,
        settings,
        is_youth=is_youth,
        user_id=user_id,
        rail_limit=rail_limit,
    )
    return _public_copy(partial, cached=False, stale=True, warming=True, db=db, youth_settings=youth_settings, user_id=user_id)


def explore_hub_cache_stats() -> Mapping[str, Any]:
    """Test/debug helper."""
    with _LOCK:
        entries = len(_CACHE)
    with _REFRESH_LOCK:
        refreshing = len(_REFRESHING)
    return {
        "entries": entries,
        "ttl_seconds": HUB_CACHE_SOFT_TTL_SECONDS,
        "soft_ttl_seconds": HUB_CACHE_SOFT_TTL_SECONDS,
        "hard_ttl_seconds": HUB_CACHE_HARD_TTL_SECONDS,
        "refreshing": refreshing,
        "rail_keys": list(_RAIL_KEYS),
    }


from projectionist.library.continue_watching_progress import (  # noqa: E402
    register_continue_watching_refresh,
)

register_continue_watching_refresh(refresh_continue_watching_after_playback)
