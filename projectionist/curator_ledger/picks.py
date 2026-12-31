"""The pick ledger: one row per library title an answer showed.

Two counts, never added together:

* **verified**: the person pressed Play on the pick and finished it.
* **likely**: it was shown, and the same person started it within seven days and
  finished it. Someone already part-way through a title was not sent there by the
  curator, so that is no finish.

One finish credits one pick. Every write is best effort: a failure here must
never reach the answer.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

RETENTION_DAYS = 180
DAY = 86400
LIKELY_WINDOW_SECONDS = 7 * DAY
PLAYED_WINDOW_SECONDS = 30 * DAY
ALREADY_STARTED_SECONDS = 30 * DAY
# A pick can be shown, started a week later and finished a while after that.
_LOOK_BACK_SECONDS = 45 * DAY

_EVENT_COLUMNS = {
    "opened": "opened_at",
    "played": "played_at",
    "rated": "rated_at",
    "dismissed": "dismissed_at",
}


def surface_for(page_context: Any) -> str:
    """``player`` when asked over a film, ``panel`` beside a page, else ``chat``."""
    if page_context is None:
        return "chat"
    get = page_context.get if isinstance(page_context, Mapping) else lambda k: getattr(page_context, k, None)
    return "player" if get("position_s") is not None else "panel"


def _identities(card: Any) -> List[Tuple[Any, ...]]:
    """Ways to recognise the same title, surest first."""
    get = card.get if isinstance(card, Mapping) else lambda k: getattr(card, k, None)
    kind = get("media_type")
    out: List[Tuple[Any, ...]] = [(kind, name, get(name)) for name in ("tmdb_id", "tvdb_id") if get(name)]
    out.append((kind, "title", str(get("title") or "").casefold(), get("year")))
    return out


def _shown_items(blocks: List[Dict[str, Any]], cards: Sequence[Any]) -> List[Tuple[str, Dict[str, Any]]]:
    """``(play key, card)`` for each library title in the finished answer, in order.

    The privacy filter takes play keys out of what is saved and sent, so they are
    looked up in the server's own cards. Only titles still in the answer count.
    """
    keys: Dict[Tuple[Any, ...], str] = {}
    for card in cards:
        if getattr(card, "rating_key", None):
            for identity in _identities(card):
                keys.setdefault(identity, str(card.rating_key))
    seen: set[str] = set()
    out: List[Tuple[str, Dict[str, Any]]] = []
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "title_cards":
            continue
        for item in block.get("items") or []:
            if not isinstance(item, dict) or item.get("locked"):
                continue
            key = str(item.get("rating_key") or "").strip() or next(
                (keys[i] for i in _identities(item) if i in keys), ""
            )
            if key and key not in seen:
                seen.add(key)
                out.append((key, item))
    return out


def record_shown(
    db: Any,
    *,
    user_id: Optional[str],
    session_id: str,
    message_id: str,
    surface: str,
    blocks: List[Dict[str, Any]],
    cards: Sequence[Any] = (),
) -> int:
    """Remember the library titles in a finished answer. Returns rows added; never raises."""
    try:
        items = _shown_items(blocks, cards)
        if not items:
            return 0
        now = time.time()
        added = 0
        with db.connect() as conn:
            for position, (key, item) in enumerate(items):
                cur = conn.execute(
                    """
                    INSERT INTO curator_picks (user_id, session_id, message_id, surface, position,
                                               rating_key, media_type, tmdb_id, reason, shown_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(message_id, rating_key) DO NOTHING
                    """,
                    (
                        user_id,
                        session_id,
                        message_id,
                        surface,
                        position,
                        key,
                        item.get("media_type"),
                        item.get("tmdb_id"),
                        str(item.get("recommendation_reason") or "")[:500],
                        now,
                    ),
                )
                added += int(cur.rowcount or 0)
        return added
    except Exception:  # noqa: BLE001
        logger.debug("curator picks not recorded", exc_info=True)
        return 0


def picked_key(db: Any, *, message_id: str, rating_key: str, user_id: Optional[str]) -> Optional[str]:
    """The pick in this answer that ``rating_key`` belongs to: itself, or its show.

    ``user_id`` must own the chat; None on single-owner installs. None when it was no pick.
    """
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT p.rating_key FROM curator_picks p JOIN chat_sessions s ON s.id = p.session_id
            WHERE p.message_id = ? AND (? IS NULL OR s.user_id = ?)
              AND p.rating_key IN (?, (SELECT i.rating_key FROM library_episodes e
                                       JOIN library_items i ON i.id = e.show_item_id
                                       WHERE e.rating_key = ?))
            LIMIT 1
            """,
            (message_id, user_id, user_id, str(rating_key), str(rating_key)),
        ).fetchone()
    return str(row["rating_key"]) if row is not None else None


def mark(db: Any, *, message_id: str, rating_key: str, event: str, at: Optional[float] = None) -> bool:
    """Note the first time a pick was opened, played, rated or dismissed. Never raises."""
    column = _EVENT_COLUMNS[event]
    try:
        with db.connect() as conn:
            cur = conn.execute(
                f"UPDATE curator_picks SET {column} = COALESCE({column}, ?) WHERE message_id = ? AND rating_key = ?",
                (time.time() if at is None else at, message_id, str(rating_key)),
            )
        return bool(cur.rowcount)
    except Exception:  # noqa: BLE001
        logger.debug("curator pick not marked %s", event, exc_info=True)
        return False


def dismiss_answer(db: Any, *, message_id: str, dismissed: bool) -> None:
    """The person said "not for me" to a whole answer, or took that back. Never raises."""
    try:
        with db.connect() as conn:
            conn.execute(
                "UPDATE curator_picks SET dismissed_at = ? WHERE message_id = ?",
                (time.time() if dismissed else None, message_id),
            )
    except Exception:  # noqa: BLE001
        logger.debug("curator picks not marked dismissed", exc_info=True)


def _credited_pick(conn: Any, done: Mapping[str, Any]) -> Optional[tuple[Mapping[str, Any], str]]:
    """The one pick this finish belongs to, finished already or not."""
    started, ended = done["started_at_ms"] / 1000.0, done["completed_at_ms"] / 1000.0
    keys = (done["rating_key"], done["parent_rating_key"] or done["rating_key"])
    played = conn.execute(
        """
        SELECT * FROM curator_picks
        WHERE rating_key IN (?, ?) AND (user_id = ? OR user_id IS NULL)
          AND played_at BETWEEN ? AND ?
        ORDER BY played_at DESC LIMIT 1
        """,
        (*keys, done["user_id"], ended - PLAYED_WINDOW_SECONDS, ended),
    ).fetchone()
    if played is not None:
        return played, "verified"
    shown = conn.execute(
        """
        SELECT * FROM curator_picks
        WHERE rating_key IN (?, ?) AND user_id = ? AND shown_at BETWEEN ? AND ?
        ORDER BY shown_at DESC
        """,
        (*keys, done["user_id"], started - LIKELY_WINDOW_SECONDS, started),
    ).fetchall()
    for pick in shown:
        before = conn.execute(
            """
            SELECT 1 FROM watch_sessions
            WHERE user_id = ? AND (rating_key = ? OR parent_rating_key = ?)
              AND started_at_ms >= ? AND started_at_ms < ? LIMIT 1
            """,
            (
                done["user_id"],
                pick["rating_key"],
                pick["rating_key"],
                int((pick["shown_at"] - ALREADY_STARTED_SECONDS) * 1000),
                int(pick["shown_at"] * 1000),
            ),
        ).fetchone()
        if before is None:
            return pick, "likely"
    return None


def match_finishes(db: Any, *, now: Optional[float] = None) -> Dict[str, int]:
    """Credit finished watches to the pick that led to them. Safe to run again and again."""
    current = time.time() if now is None else float(now)
    counts = {"verified": 0, "likely": 0}
    with db.connect() as conn:
        finishes = conn.execute(
            """
            SELECT c.user_id, c.rating_key, c.parent_rating_key, c.completed_at_ms, s.started_at_ms
            FROM watch_completions c JOIN watch_sessions s ON s.id = c.session_id
            WHERE c.superseded_by_completion_id IS NULL AND c.completed_at_ms >= ?
              AND EXISTS (SELECT 1 FROM curator_picks p
                          WHERE p.rating_key IN (c.rating_key, c.parent_rating_key))
            ORDER BY c.completed_at_ms
            """,
            (int((current - _LOOK_BACK_SECONDS) * 1000),),
        ).fetchall()
        for done in finishes:
            credited = _credited_pick(conn, done)
            if credited is None:
                continue
            pick, kind = credited
            cur = conn.execute(
                "UPDATE curator_picks SET finished_at = ?, finish_kind = ? WHERE id = ? AND finished_at IS NULL",
                (done["completed_at_ms"] / 1000.0, kind, pick["id"]),
            )
            counts[kind] += int(cur.rowcount or 0)
    return counts


def prune(db: Any, *, now: Optional[float] = None) -> int:
    cutoff = (time.time() if now is None else float(now)) - RETENTION_DAYS * DAY
    with db.connect() as conn:
        return int(conn.execute("DELETE FROM curator_picks WHERE shown_at < ?", (cutoff,)).rowcount or 0)
