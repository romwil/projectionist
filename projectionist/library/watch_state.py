"""Mark library titles watched/unwatched in CuratorX and optionally on Plex."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional, Set

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexClient, cached_machine_identifier
from projectionist.library.db import Database
from projectionist.watch_tracker.models import WatchEventInput
from projectionist.watch_tracker.store import ingest_watch_events
from projectionist.watchlist.plex_sync import resolve_account_token

logger = logging.getLogger(__name__)

PLEX_WATCHED_SYNC_TIMEOUT_S = 5
PLEX_WATCHED_SYNC_RETRY_DELAY_S = 0.5

_SYNC_EXECUTOR = ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="plex-watched-sync",
)
_SYNC_FUTURES_LOCK = threading.Lock()
_SYNC_FUTURES: Set[Future[Dict[str, Any]]] = set()


def _episode_by_rating_key(db: Database, rating_key: str):
    with db.connect() as conn:
        return conn.execute(
            "SELECT * FROM library_episodes WHERE rating_key = ?",
            (rating_key,),
        ).fetchone()


def set_library_item_watched(
    db: Database,
    rating_key: str,
    *,
    watched: bool,
) -> Dict[str, Any]:
    """Update local watch state for a movie, show, or episode rating key.

    Continue Watching show cards scrobble the in-progress episode key, which
    lives on ``library_episodes`` rather than ``library_items``.
    """
    key = str(rating_key or "").strip()
    if not key:
        raise ValueError("rating_key is required")
    row = db.library_item_by_rating_key(key)
    episode = None if row is not None else _episode_by_rating_key(db, key)
    if row is None and episode is None:
        raise ValueError("Library item not found")

    # Match the library DB conventions: last_viewed_at is INTEGER epoch seconds
    # (like added_at), updated_at is a REAL epoch timestamp (like _library_item_params).
    now = time.time()
    last_viewed_at = int(now)
    if episode is not None:
        show_item_id = int(episode["show_item_id"])
        with db.connect() as conn:
            if watched:
                conn.execute(
                    """
                    UPDATE library_episodes
                    SET view_count = CASE
                            WHEN COALESCE(view_count, 0) < 1 THEN 1
                            ELSE view_count
                        END,
                        last_viewed_at = ?,
                        view_offset_ms = 0
                    WHERE rating_key = ?
                    """,
                    (last_viewed_at, key),
                )
            else:
                conn.execute(
                    """
                    UPDATE library_episodes
                    SET view_count = 0,
                        last_viewed_at = NULL,
                        view_offset_ms = 0
                    WHERE rating_key = ?
                    """,
                    (key,),
                )
            db._update_show_episode_rollups_on_conn(conn, show_item_id)
        updated_episode = _episode_by_rating_key(db, key)
        if updated_episode is None:
            raise ValueError("Library item not found")
        return {
            "rating_key": key,
            "media_type": "episode",
            "title": str(updated_episode["title"] or ""),
            "watched": bool(watched),
            "view_count": int(updated_episode["view_count"] or 0),
            "last_viewed_at": (
                int(updated_episode["last_viewed_at"])
                if updated_episode["last_viewed_at"] is not None
                else None
            ),
        }

    with db.connect() as conn:
        if watched:
            conn.execute(
                """
                UPDATE library_items
                SET view_count = CASE
                        WHEN COALESCE(view_count, 0) < 1 THEN 1
                        ELSE view_count
                    END,
                    last_viewed_at = ?,
                    view_offset_ms = 0,
                    updated_at = ?
                WHERE rating_key = ?
                """,
                (last_viewed_at, now, key),
            )
        else:
            conn.execute(
                """
                UPDATE library_items
                SET view_count = 0,
                    last_viewed_at = NULL,
                    view_offset_ms = 0,
                    updated_at = ?
                WHERE rating_key = ?
                """,
                (now, key),
            )

    updated = db.library_item_by_rating_key(key)
    if updated is None:
        raise ValueError("Library item not found")
    return {
        "rating_key": key,
        "media_type": str(updated["media_type"] or ""),
        "title": str(updated["title"] or ""),
        "watched": bool(watched),
        "view_count": int(updated["view_count"] or 0),
        "last_viewed_at": (
            int(updated["last_viewed_at"])
            if updated["last_viewed_at"] is not None
            else None
        ),
    }


def resolve_plex_watch_token(
    db: Database,
    settings: Settings,
    *,
    user_id: Optional[str],
) -> Dict[str, Any]:
    """Prefer Sign-in-with-Plex account token; else server ``plex_token``.

    Server-token writes apply to the Plex admin/account that owns the server
    token (household-wide), not a specific household member.
    """
    resolved = resolve_account_token(db, settings, user_id=user_id)
    token = str(resolved.get("token") or "").strip()
    source = resolved.get("source")
    if not token:
        fallback = str(settings.plex_token or "").strip()
        if fallback:
            token = fallback
            source = "server_plex_token"
    return {
        "token": token or None,
        "source": source,
        "has_account_token": source == "plex_token_enc",
        "user_id": resolved.get("user_id"),
    }


def record_manual_watch_observation(
    db: Database,
    rating_key: str,
    *,
    watched: bool,
    user_id: Optional[str],
    token_source: Optional[str],
    server_machine_id: str,
    occurred_at_ms: Optional[int] = None,
) -> bool:
    """Append a mapped manual scrobble correction without retaining credentials."""
    key = str(rating_key or "").strip()
    actor_id = str(user_id or "").strip()
    if not key or not actor_id:
        return False
    user = db.get_user(actor_id)
    if user is None:
        return False
    source_user_key = str(user["plex_user_id"] or "").strip()
    if not source_user_key:
        # Local/OIDC identities must not be guessed into a Plex account.
        return False
    item = db.library_item_by_rating_key(key)
    if item is not None:
        media_type = str(item["media_type"] or "").strip().lower()
    else:
        episode = _episode_by_rating_key(db, key)
        media_type = "episode" if episode is not None else ""
    if media_type not in {"movie", "episode"}:
        return False

    stamp = int(occurred_at_ms if occurred_at_ms is not None else time.time() * 1000)
    kind = "manual_scrobble" if watched else "manual_unscrobble"
    source = (
        "plex_manual_account"
        if token_source == "plex_token_enc"
        else "plex_manual_server"
    )
    event = WatchEventInput(
        source=source,
        source_event_id=f"{kind}:{source_user_key}:{key}:{stamp}",
        source_event_kind=kind,
        server_machine_id=str(server_machine_id or "").strip() or "unknown",
        source_user_key=source_user_key,
        rating_key=key,
        media_type=media_type,  # type: ignore[arg-type]
        occurred_at_ms=stamp,
        terminal=True,
        manual=True,
    )
    return ingest_watch_events(db, [event]).inserted == 1


def sync_watched_to_plex(
    db: Database,
    settings: Settings,
    rating_key: str,
    *,
    watched: bool,
    user_id: Optional[str] = None,
    timeout: int = PLEX_WATCHED_SYNC_TIMEOUT_S,
) -> Dict[str, Any]:
    """Push watched state to Plex. Never raises — returns sync status flags."""
    key = str(rating_key or "").strip()
    if not key:
        return {"plex_synced": False, "plex_reason": "missing_rating_key"}

    if not settings.plex_url:
        return {"plex_synced": False, "plex_reason": "plex_not_configured"}

    resolved = resolve_plex_watch_token(db, settings, user_id=user_id)
    token = resolved.get("token")
    if not token:
        return {"plex_synced": False, "plex_reason": "plex_not_configured"}

    try:
        client = PlexClient(
            settings.plex_url,
            str(token),
            movie_section=settings.plex_movie_section or None,
            tv_section=settings.plex_tv_section or None,
            timeout=timeout,
        )
        if watched:
            client.scrobble(key)
        else:
            client.unscrobble(key)
        machine_id = cached_machine_identifier(
            settings.plex_url,
            str(token),
            timeout=min(timeout, 5),
        )
        observation_recorded = record_manual_watch_observation(
            db,
            key,
            watched=watched,
            user_id=(
                str(resolved.get("user_id"))
                if resolved.get("user_id") is not None
                else user_id
            ),
            token_source=(
                str(resolved.get("source"))
                if resolved.get("source") is not None
                else None
            ),
            server_machine_id=machine_id or "unknown",
        )
    except Exception as error:
        logger.exception(
            "Failed to sync Plex watched state rating_key=%s watched=%s",
            key,
            watched,
        )
        return {
            "plex_synced": False,
            "plex_reason": "plex_error",
            "plex_error_detail": str(error)[:200],
            "plex_token_source": resolved.get("source"),
        }

    return {
        "plex_synced": True,
        "plex_reason": None,
        "plex_token_source": resolved.get("source"),
        "watch_observation_recorded": observation_recorded,
    }


def sync_watched_to_plex_with_retry(
    db: Database,
    settings: Settings,
    rating_key: str,
    *,
    watched: bool,
    user_id: Optional[str] = None,
    timeout: int = PLEX_WATCHED_SYNC_TIMEOUT_S,
    retry_delay_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Sync watched state to Plex with a short timeout and one retry on error."""
    delay = (
        PLEX_WATCHED_SYNC_RETRY_DELAY_S
        if retry_delay_s is None
        else float(retry_delay_s)
    )
    result = sync_watched_to_plex(
        db,
        settings,
        rating_key,
        watched=watched,
        user_id=user_id,
        timeout=timeout,
    )
    if result.get("plex_reason") != "plex_error":
        return result
    if delay > 0:
        time.sleep(delay)
    return sync_watched_to_plex(
        db,
        settings,
        rating_key,
        watched=watched,
        user_id=user_id,
        timeout=timeout,
    )


def schedule_watched_plex_sync(
    db: Database,
    settings: Settings,
    rating_key: str,
    *,
    watched: bool,
    user_id: Optional[str] = None,
    timeout: int = PLEX_WATCHED_SYNC_TIMEOUT_S,
    retry_delay_s: Optional[float] = None,
    on_success: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_failure: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Future[Dict[str, Any]]:
    """Run Plex watched sync on a background worker thread without blocking HTTP."""

    def _run() -> Dict[str, Any]:
        result = sync_watched_to_plex_with_retry(
            db,
            settings,
            rating_key,
            watched=watched,
            user_id=user_id,
            timeout=timeout,
            retry_delay_s=retry_delay_s,
        )
        try:
            if result.get("plex_synced"):
                if on_success is not None:
                    on_success(result)
            elif result.get("plex_reason") == "plex_error":
                if on_failure is not None:
                    on_failure(result)
        except Exception:
            logger.exception(
                "Post-sync hook failed rating_key=%s watched=%s",
                rating_key,
                watched,
            )
        return result

    future = _SYNC_EXECUTOR.submit(_run)
    with _SYNC_FUTURES_LOCK:
        _SYNC_FUTURES.add(future)

    def _cleanup(done: Future[Dict[str, Any]]) -> None:
        with _SYNC_FUTURES_LOCK:
            _SYNC_FUTURES.discard(done)

    future.add_done_callback(_cleanup)
    return future


def wait_for_watched_sync_tasks(timeout: float = 5.0) -> None:
    """Block until currently scheduled Plex watched sync tasks complete (tests)."""
    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        with _SYNC_FUTURES_LOCK:
            pending = list(_SYNC_FUTURES)
        if not pending:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        for fut in pending:
            wait_s = max(0.0, deadline - time.monotonic())
            if wait_s <= 0:
                return
            try:
                fut.result(timeout=wait_s)
            except Exception:
                pass
