"""Mark library titles watched/unwatched in CuratorX and optionally on Plex."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexClient, cached_machine_identifier
from projectionist.connectors.plex_account import fetch_plex_server_token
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


def _dedupe_keys(keys: Iterable[Any]) -> List[str]:
    out: List[str] = []
    seen: Set[str] = set()
    for raw in keys:
        key = str(raw or "").strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _plex_keys_for_episode_rows(
    all_show_rows: Sequence[Any],
    selected_rows: Sequence[Any],
    *,
    show_rating_key: str = "",
) -> List[str]:
    """Collapse selected episode rows into minimal Plex rating keys.

    - Whole show -> ``[show_rating_key]`` (1 Plex call) when ``show_rating_key`` is known.
    - Each complete season in ``selected_rows`` -> its ``season_rating_key`` (1 Plex call)
      when stored on the season's episodes.
    - Partial seasons or seasons without a stored ``season_rating_key`` -> episode keys.
    """
    selected_keys = _dedupe_keys(r["rating_key"] for r in selected_rows)
    if not selected_keys:
        return []
    all_keys = _dedupe_keys(r["rating_key"] for r in all_show_rows)
    if show_rating_key and all_keys and set(selected_keys) == set(all_keys):
        return [show_rating_key]

    by_season_all: Dict[Optional[int], List[str]] = {}
    season_rk_map: Dict[Optional[int], str] = {}
    for row in all_show_rows:
        sn = int(row["season_number"]) if row["season_number"] is not None else None
        rk = str(row["rating_key"] or "").strip()
        if rk:
            by_season_all.setdefault(sn, []).append(rk)
        if sn not in season_rk_map and "season_rating_key" in row.keys():
            srk = str(row["season_rating_key"] or "").strip()
            if srk:
                season_rk_map[sn] = srk

    by_season_sel: Dict[Optional[int], List[str]] = {}
    season_order: List[Optional[int]] = []
    for row in selected_rows:
        sn = int(row["season_number"]) if row["season_number"] is not None else None
        rk = str(row["rating_key"] or "").strip()
        if not rk:
            continue
        if sn not in by_season_sel:
            season_order.append(sn)
            by_season_sel[sn] = []
        by_season_sel[sn].append(rk)

    plex_keys: List[str] = []
    for sn in season_order:
        sel = _dedupe_keys(by_season_sel[sn])
        full = _dedupe_keys(by_season_all.get(sn) or [])
        srk = season_rk_map.get(sn, "")
        if srk and full and set(sel) == set(full):
            plex_keys.append(srk)
        else:
            plex_keys.extend(sel)
    return _dedupe_keys(plex_keys)


def resolve_watched_bulk_target(
    db: Database,
    *,
    rating_keys: Optional[Sequence[str]] = None,
    season_rating_key: Optional[str] = None,
    show_rating_key: Optional[str] = None,
    show_id: Optional[int] = None,
    season_number: Optional[int] = None,
    up_to_rating_key: Optional[str] = None,
    up_to_season_number: Optional[int] = None,
) -> Dict[str, Any]:
    """Expand a bulk mark-watched target into episode keys + minimal Plex sync keys."""
    srk = str(season_rating_key or "").strip()
    sh_rk = str(show_rating_key or "").strip()
    up_to_rk = str(up_to_rating_key or "").strip()
    explicit_keys = _dedupe_keys(rating_keys or [])

    if (
        not srk
        and not sh_rk
        and show_id is None
        and not up_to_rk
        and not explicit_keys
    ):
        raise ValueError("Provide rating_keys, season_rating_key, show_id, show_rating_key, or up_to_rating_key")

    with db.connect() as conn:
        # 1) "Mark watched up to here" from an episode key (S1E1 .. target episode).
        if up_to_rk:
            target = conn.execute(
                "SELECT * FROM library_episodes WHERE rating_key = ?",
                (up_to_rk,),
            ).fetchone()
            if target is None:
                raise ValueError("Library item not found")
            target_show_id = int(target["show_item_id"])
            target_season = int(target["season_number"]) if target["season_number"] is not None else 0
            target_ep = int(target["episode_number"]) if target["episode_number"] is not None else 0
            show_row = conn.execute(
                "SELECT id, title, rating_key FROM library_items WHERE id = ?",
                (target_show_id,),
            ).fetchone()
            all_rows = conn.execute(
                "SELECT * FROM library_episodes WHERE show_item_id = ? ORDER BY season_number ASC, episode_number ASC",
                (target_show_id,),
            ).fetchall()
            selected = [
                r
                for r in all_rows
                if r["season_number"] is not None
                and (
                    (target_season == 0 and int(r["season_number"]) == 0 and int(r["episode_number"] or 0) <= target_ep)
                    or (
                        target_season > 0
                        and int(r["season_number"]) > 0
                        and (
                            int(r["season_number"]) < target_season
                            or (int(r["season_number"]) == target_season and int(r["episode_number"] or 0) <= target_ep)
                        )
                    )
                )
            ]
            episode_keys = _dedupe_keys(r["rating_key"] for r in selected)
            if not episode_keys:
                raise ValueError("Library item not found")
            show_key = str(show_row["rating_key"] or "").strip() if show_row else ""
            show_title = str(show_row["title"] or "").strip() if show_row else ""
            plex_keys = _plex_keys_for_episode_rows(all_rows, selected, show_rating_key=show_key)
            return {
                "episode_rating_keys": episode_keys,
                "plex_sync_keys": plex_keys,
                "show_item_id": target_show_id,
                "label": f"{show_title} through S{target_season:02d}E{target_ep:02d}" if show_title else f"S{target_season:02d}E{target_ep:02d}",
            }

        # 2) Direct season rating key.
        if srk:
            rows = conn.execute(
                "SELECT * FROM library_episodes WHERE season_rating_key = ? ORDER BY season_number ASC, episode_number ASC",
                (srk,),
            ).fetchall()
            if not rows:
                raise ValueError("Season not found")
            target_show_id = int(rows[0]["show_item_id"])
            sn = rows[0]["season_number"]
            show_row = conn.execute(
                "SELECT title FROM library_items WHERE id = ?",
                (target_show_id,),
            ).fetchone()
            show_title = str(show_row["title"] or "").strip() if show_row else ""
            episode_keys = _dedupe_keys(r["rating_key"] for r in rows)
            label = f"{show_title} Season {sn}" if show_title and sn is not None else (f"Season {sn}" if sn is not None else "Season")
            return {
                "episode_rating_keys": episode_keys,
                "plex_sync_keys": [srk],
                "show_item_id": target_show_id,
                "label": label,
            }

        # 3) Show scope (whole show, one season_number, or up_to_season_number).
        if show_id is not None or sh_rk:
            if show_id is not None:
                show_row = conn.execute(
                    "SELECT id, title, rating_key, media_type FROM library_items WHERE id = ?",
                    (int(show_id),),
                ).fetchone()
            else:
                show_row = conn.execute(
                    "SELECT id, title, rating_key, media_type FROM library_items WHERE rating_key = ?",
                    (sh_rk,),
                ).fetchone()
            if show_row is None:
                raise ValueError("Show not found")
            target_show_id = int(show_row["id"])
            show_key = str(show_row["rating_key"] or "").strip()
            show_title = str(show_row["title"] or "").strip()
            all_rows = conn.execute(
                "SELECT * FROM library_episodes WHERE show_item_id = ? ORDER BY season_number ASC, episode_number ASC",
                (target_show_id,),
            ).fetchall()
            if season_number is not None:
                selected = [
                    r
                    for r in all_rows
                    if r["season_number"] is not None and int(r["season_number"]) == int(season_number)
                ]
                if not selected:
                    raise ValueError("Season not found")
                label = f"{show_title} Season {season_number}" if show_title else f"Season {season_number}"
            elif up_to_season_number is not None:
                cap_sn = int(up_to_season_number)
                selected = [
                    r
                    for r in all_rows
                    if r["season_number"] is not None
                    and (
                        (cap_sn == 0 and int(r["season_number"]) == 0)
                        or (cap_sn > 0 and 0 < int(r["season_number"]) <= cap_sn)
                    )
                ]
                if not selected:
                    raise ValueError("Season not found")
                label = f"{show_title} through Season {cap_sn}" if show_title else f"Through Season {cap_sn}"
            else:
                selected = list(all_rows)
                if not selected and not show_key:
                    raise ValueError("Show not found")
                label = show_title or "Show"
            episode_keys = _dedupe_keys(r["rating_key"] for r in selected)
            plex_keys = _plex_keys_for_episode_rows(all_rows, selected, show_rating_key=show_key)
            if not episode_keys and show_key:
                episode_keys = [show_key]
                plex_keys = [show_key]
            return {
                "episode_rating_keys": episode_keys,
                "plex_sync_keys": plex_keys,
                "show_item_id": target_show_id,
                "label": label,
            }

        # 4) Explicit list of rating_keys (movies, episodes, seasons, or shows).
        expanded_episodes: List[str] = []
        plex_keys_out: List[str] = []
        show_item_id_found: Optional[int] = None
        for key in explicit_keys:
            season_rows = conn.execute(
                "SELECT show_item_id, rating_key FROM library_episodes WHERE season_rating_key = ? ORDER BY season_number ASC, episode_number ASC",
                (key,),
            ).fetchall()
            if season_rows:
                show_item_id_found = show_item_id_found or int(season_rows[0]["show_item_id"])
                expanded_episodes.extend(str(r["rating_key"]) for r in season_rows)
                plex_keys_out.append(key)
                continue
            item_row = conn.execute(
                "SELECT id, media_type FROM library_items WHERE rating_key = ?",
                (key,),
            ).fetchone()
            if item_row is not None and str(item_row["media_type"] or "") == "show":
                sid = int(item_row["id"])
                show_item_id_found = show_item_id_found or sid
                show_eps = conn.execute(
                    "SELECT rating_key FROM library_episodes WHERE show_item_id = ? ORDER BY season_number ASC, episode_number ASC",
                    (sid,),
                ).fetchall()
                if show_eps:
                    expanded_episodes.extend(str(r["rating_key"]) for r in show_eps)
                else:
                    expanded_episodes.append(key)
                plex_keys_out.append(key)
                continue
            ep_row = conn.execute(
                "SELECT show_item_id, rating_key FROM library_episodes WHERE rating_key = ?",
                (key,),
            ).fetchone()
            if ep_row is not None:
                show_item_id_found = show_item_id_found or int(ep_row["show_item_id"])
                expanded_episodes.append(key)
                plex_keys_out.append(key)
                continue
            if item_row is not None:
                expanded_episodes.append(key)
                plex_keys_out.append(key)

        episode_keys = _dedupe_keys(expanded_episodes)
        plex_keys = _dedupe_keys(plex_keys_out)
        if not episode_keys:
            raise ValueError("Library item not found")
        return {
            "episode_rating_keys": episode_keys,
            "plex_sync_keys": plex_keys,
            "show_item_id": show_item_id_found,
            "label": f"{len(episode_keys)} item" + ("" if len(episode_keys) == 1 else "s"),
        }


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


# A member's token for this server lasts; asking again a few times a day notices a changed share.
_SERVER_TOKEN_TTL_S = 6 * 3600.0
_SERVER_TOKEN_RETRY_S = 60.0
_SERVER_TOKENS: Dict[str, tuple[str, float]] = {}  # hashed key -> (token, monotonic expiry)
_SERVER_TOKENS_LOCK = threading.Lock()


def member_server_token(settings: Any, account_token: str) -> str:
    """This member's token for the household's Plex server, or "" when Plex gives none.

    A plex.tv account token looks accepted on a home network, because Plex may trust any
    local address, but the server's transcoder refuses it for everyone except the owner.
    """
    account = str(account_token or "").strip()
    server = str(getattr(settings, "plex_token", "") or "").strip()
    if not account or account == server:
        return account
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    machine_id = cached_machine_identifier(plex_url, server or account, timeout=5)
    if not machine_id:
        return ""
    key = hashlib.sha256(f"{machine_id}:{account}".encode()).hexdigest()
    now = time.monotonic()
    with _SERVER_TOKENS_LOCK:
        kept = _SERVER_TOKENS.get(key)
    if kept and now < kept[1]:
        return kept[0]
    rejected = False
    try:
        token, ttl = fetch_plex_server_token(account, machine_id), _SERVER_TOKEN_TTL_S
        if not token:
            logger.warning("Plex doesn't list the household server for this member")
            ttl = _SERVER_TOKEN_RETRY_S
    except Exception as error:  # noqa: BLE001
        # Out of reach: the last answer still works on the server. Signed out: it no longer counts.
        rejected = getattr(error.__cause__, "code", None) in (401, 403)
        logger.warning(
            "Plex no longer accepts a member's sign-in" if rejected else "Could not ask Plex for a member's server token"
        )
        token, ttl = (kept[0] if kept and not rejected else ""), _SERVER_TOKEN_RETRY_S
    with _SERVER_TOKENS_LOCK:
        latest = _SERVER_TOKENS.get(key)
        if not token and not rejected and latest and latest[0] and time.monotonic() < latest[1]:
            return latest[0]  # another request got the token while this one failed
        _SERVER_TOKENS[key] = (token, now + ttl)
    return token


def _is_owner(db: Database, user_id: Any) -> bool:
    row = db.get_user(str(user_id or ""))
    return row is not None and str(row["role"] or "") == "owner"


def resolve_plex_watch_token(
    db: Database,
    settings: Settings,
    *,
    user_id: Optional[str],
) -> Dict[str, Any]:
    """This member's own token for the Plex server; else server ``plex_token``.

    A member signed in with Plex whose server token can't be had gets none: their account
    token would fail, and the server token would act as somebody else.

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
    elif source == "plex_token_enc":
        mine = member_server_token(settings, token)
        if mine or not _is_owner(db, resolved.get("user_id")):
            token = mine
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


def schedule_watched_bulk_plex_sync(
    db: Database,
    settings: Settings,
    rating_keys: Sequence[str],
    *,
    watched: bool,
    user_id: Optional[str] = None,
    timeout: int = PLEX_WATCHED_SYNC_TIMEOUT_S,
    retry_delay_s: Optional[float] = None,
    on_success: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_failure: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Future[Dict[str, Any]]:
    """Sync one or more compact Plex rating keys (season/show/episode) in the background."""
    keys = _dedupe_keys(rating_keys)

    def _run() -> Dict[str, Any]:
        last_result: Dict[str, Any] = {
            "plex_synced": False,
            "plex_reason": "missing_rating_key",
            "synced_keys": [],
            "failed_keys": [],
        }
        synced_keys: List[str] = []
        failed_keys: List[str] = []
        last_error_detail: Optional[str] = None
        for key in keys:
            result = sync_watched_to_plex_with_retry(
                db,
                settings,
                key,
                watched=watched,
                user_id=user_id,
                timeout=timeout,
                retry_delay_s=retry_delay_s,
            )
            last_result = result
            if result.get("plex_synced"):
                synced_keys.append(key)
            elif result.get("plex_reason") == "plex_error":
                failed_keys.append(key)
                last_error_detail = str(result.get("plex_error_detail") or "").strip() or last_error_detail
            elif result.get("plex_reason") == "plex_not_configured":
                break
        summary: Dict[str, Any] = {
            "plex_synced": bool(synced_keys) and not failed_keys,
            "plex_reason": "plex_error" if failed_keys else last_result.get("plex_reason"),
            "plex_error_detail": last_error_detail,
            "synced_keys": synced_keys,
            "failed_keys": failed_keys,
        }
        try:
            if summary["plex_synced"]:
                if on_success is not None:
                    on_success(summary)
            elif failed_keys:
                if on_failure is not None:
                    on_failure(summary)
        except Exception:
            logger.exception(
                "Post-sync bulk hook failed keys=%s watched=%s",
                keys,
                watched,
            )
        return summary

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
