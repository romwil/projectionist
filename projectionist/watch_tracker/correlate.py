"""Deterministic session merge and completion derivation."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

from projectionist.library.db import Database
from projectionist.watch_tracker import (
    ALGORITHM_VERSION,
    CLIENT_HANDOFF_GAP_MS,
    COMPLETION_THRESHOLD_PCT,
    IMPLAUSIBLE_RECOMPLETE_MS,
    RESTART_PROGRESS_PCT,
    SCROBBLE_DEDUPE_WINDOW_MS,
    SESSION_GAP_MS,
)

logger = logging.getLogger(__name__)

# Plex history, scrobble, and optional Tautulli history are played events
# (viewedAt / Tautulli date), not credits-roll proof.
PLAYED_EVENT_KINDS = frozenset({"history_played", "plex_scrobble", "tautulli_history"})

# Correlation never reads hashes, payload ids, or completion_pct.
_EVENT_SELECT = """
    SELECT id, user_id, source_user_key, rating_key, parent_rating_key, media_type,
           server_machine_id, occurred_at_ms, progress_ms, duration_ms, client_key,
           source_event_kind, terminal, manual, ingested_at
    FROM watch_events
    WHERE duplicate_of_event_id IS NULL
"""


def _progress_pct(progress_ms: Optional[int], duration_ms: Optional[int]) -> Optional[float]:
    if progress_ms is None or duration_ms is None or int(duration_ms) <= 0:
        return None
    return min(100.0, (float(progress_ms) / float(duration_ms)) * 100.0)


def _rewind_tolerance_ms(duration_ms: Optional[int]) -> int:
    base = 60_000
    if duration_ms and int(duration_ms) > 0:
        return max(base, int(float(duration_ms) * 0.02))
    return base


def _event_sort_key(row: Any) -> Tuple[Any, ...]:
    return (
        str(row["source_user_key"]),
        str(row["rating_key"]),
        int(row["occurred_at_ms"]),
        str(row["id"]),
    )


_DERIVATION_NAMESPACE = uuid.UUID("dc472216-ceec-4acd-853b-b47de69bad12")


def _stable_id(kind: str, *parts: object) -> str:
    material = "\x1f".join([kind, *(str(part) for part in parts)])
    return str(uuid.uuid5(_DERIVATION_NAMESPACE, material))


def rebuild_watch_derivations(
    db: Database,
    *,
    user_id: Optional[str] = None,
    source_user_key: Optional[str] = None,
    rating_key: Optional[str] = None,
    since_ms: Optional[int] = None,
    algorithm_version: int = ALGORITHM_VERSION,
    checkpoint: bool = True,
    sync_progress: bool = True,
) -> Dict[str, Any]:
    """Regenerate sessions/completions for a scoped window from immutable events."""

    if not user_id and not source_user_key and not rating_key and since_ms is None:
        return _rebuild_full_ledger(
            db,
            algorithm_version=algorithm_version,
            checkpoint=checkpoint,
            sync_progress=sync_progress,
        )
    if rating_key:
        result = _rebuild_title(
            db,
            user_id=user_id,
            source_user_key=source_user_key,
            rating_key=str(rating_key),
            since_ms=since_ms,
            algorithm_version=algorithm_version,
        )
    else:
        result = _rebuild_scope_by_title(
            db,
            user_id=user_id,
            source_user_key=source_user_key,
            since_ms=since_ms,
            algorithm_version=algorithm_version,
        )
    if checkpoint and not result.get("skipped"):
        _checkpoint_after_rebuild(db)
    if sync_progress and not result.get("skipped"):
        _sync_member_progress(db, user_id=user_id)
    return result


def _derivations_unchanged(
    conn: Any,
    *,
    session_rows: Sequence[Tuple[Any, ...]],
    completion_rows: Sequence[Tuple[Any, ...]],
    user_id: Optional[str],
    source_user_key: Optional[str],
    since_ms: Optional[int],
    algorithm_version: int,
    rating_key: Optional[str] = None,
) -> bool:
    """True when the stored sessions and completions already match this rebuild."""
    session_sql = "SELECT id, last_event_id, event_count, algorithm_version FROM watch_sessions WHERE 1=1"
    completion_sql = "SELECT id FROM watch_completions WHERE 1=1"
    params: List[Any] = []
    completion_params: List[Any] = []
    if user_id:
        session_sql += " AND user_id = ?"
        completion_sql += " AND user_id = ?"
        params.append(user_id)
        completion_params.append(user_id)
    if source_user_key:
        session_sql += " AND source_user_key = ?"
        params.append(source_user_key)
        # Completions have no source_user_key; compare by session ids below.
    if rating_key:
        session_sql += " AND rating_key = ?"
        completion_sql += " AND rating_key = ?"
        params.append(rating_key)
        completion_params.append(rating_key)
    if since_ms is not None:
        session_sql += " AND started_at_ms >= ?"
        params.append(int(since_ms))
    stored_sessions = {
        (
            str(row["id"]),
            str(row["last_event_id"]),
            int(row["event_count"] or 0),
            int(row["algorithm_version"] or 0),
        )
        for row in conn.execute(session_sql, tuple(params)).fetchall()
    }
    built_sessions = {
        (str(row[0]), str(row[12]), int(row[15]), int(row[17] or algorithm_version))
        for row in session_rows
    }
    if stored_sessions != built_sessions:
        return False
    if source_user_key and not user_id:
        session_ids = [str(row[0]) for row in session_rows]
        if not session_ids:
            stored_completions = set()
        else:
            placeholders = ",".join("?" for _ in session_ids)
            stored_completions = {
                str(row["id"])
                for row in conn.execute(
                    f"SELECT id FROM watch_completions WHERE session_id IN ({placeholders})",
                    tuple(session_ids),
                ).fetchall()
            }
    else:
        stored_completions = {
            str(row["id"]) for row in conn.execute(completion_sql, tuple(completion_params)).fetchall()
        }
        if since_ms is not None:
            stored_completions = {
                str(row["id"])
                for row in conn.execute(
                    """
                    SELECT c.id FROM watch_completions c
                    JOIN watch_sessions s ON s.id = c.session_id
                    WHERE s.started_at_ms >= ?
                    """
                    + (" AND c.user_id = ?" if user_id else "")
                    + (" AND s.rating_key = ?" if rating_key else "")
                    + (" AND s.source_user_key = ?" if source_user_key else ""),
                    tuple(
                        [int(since_ms)]
                        + ([user_id] if user_id else [])
                        + ([rating_key] if rating_key else [])
                        + ([source_user_key] if source_user_key else [])
                    ),
                ).fetchall()
            }
    built_completions = {str(row[0]) for row in completion_rows}
    return stored_completions == built_completions


def _new_session_state(row: Any) -> Dict[str, Any]:
    clients = {str(row["client_key"])} if row["client_key"] else set()
    return {
        "user_id": row["user_id"],
        "source_user_key": str(row["source_user_key"]),
        "rating_key": str(row["rating_key"]),
        "parent_rating_key": row["parent_rating_key"],
        "media_type": str(row["media_type"]),
        "server_machine_id": str(row["server_machine_id"]),
        "started_at_ms": int(row["occurred_at_ms"]),
        "ended_at_ms": int(row["occurred_at_ms"]),
        "start_progress_ms": row["progress_ms"],
        "max_progress_ms": row["progress_ms"],
        "duration_ms": row["duration_ms"],
        "primary_client_key": row["client_key"],
        "clients": clients,
        "client_count": max(1, len(clients)),
        "terminal_reason": str(row["source_event_kind"]) if row["terminal"] else None,
        "saw_below_threshold": (
            (_progress_pct(row["progress_ms"], row["duration_ms"]) or 100) < COMPLETION_THRESHOLD_PCT
        ),
        "saw_at_or_above_threshold": (
            (_progress_pct(row["progress_ms"], row["duration_ms"]) or 0) >= COMPLETION_THRESHOLD_PCT
        ),
        "has_progress": row["progress_ms"] is not None,
        "manual_only": bool(row["manual"]) and str(row["source_event_kind"]) == "manual_scrobble",
        "kinds": {str(row["source_event_kind"])},
        "crossing_event_id": None,
        "crossing_at_ms": None,
    }


def _merge_into(current: Dict[str, Any], row: Any) -> None:
    current["ended_at_ms"] = int(row["occurred_at_ms"])
    if row["progress_ms"] is not None:
        max_p = current.get("max_progress_ms")
        if max_p is None or int(row["progress_ms"]) > int(max_p):
            current["max_progress_ms"] = row["progress_ms"]
        current["has_progress"] = True
    if row["duration_ms"] is not None:
        current["duration_ms"] = row["duration_ms"]
    if row["client_key"]:
        current["clients"].add(str(row["client_key"]))
        current["client_count"] = len(current["clients"])
        if not current.get("primary_client_key"):
            current["primary_client_key"] = row["client_key"]
    if row["terminal"]:
        current["terminal_reason"] = str(row["source_event_kind"])
    pct = _progress_pct(row["progress_ms"], row["duration_ms"])
    if pct is not None:
        if pct < COMPLETION_THRESHOLD_PCT:
            current["saw_below_threshold"] = True
        if pct >= COMPLETION_THRESHOLD_PCT:
            if current.get("saw_below_threshold") and not current.get("crossing_event_id"):
                current["crossing_event_id"] = str(row["id"])
                current["crossing_at_ms"] = int(row["occurred_at_ms"])
            current["saw_at_or_above_threshold"] = True
    current["kinds"].add(str(row["source_event_kind"]))
    if not (bool(row["manual"]) and str(row["source_event_kind"]) == "manual_scrobble"):
        current["manual_only"] = False


def _can_merge(
    current: Dict[str, Any],
    row: Any,
) -> bool:
    if str(row["server_machine_id"]) != current["server_machine_id"]:
        return False
    if str(row["source_user_key"]) != current["source_user_key"]:
        return False
    if str(row["rating_key"]) != current["rating_key"]:
        return False
    if str(row["media_type"]) != current["media_type"]:
        return False
    gap = int(row["occurred_at_ms"]) - int(current["ended_at_ms"])
    if gap > SESSION_GAP_MS:
        return False
    pct = _progress_pct(row["progress_ms"], row["duration_ms"] or current.get("duration_ms"))
    if current.get("saw_at_or_above_threshold") and pct is not None and pct <= RESTART_PROGRESS_PCT:
        return False
    # Progress monotonicity (skip for pure terminal history/scrobble without progress).
    if row["progress_ms"] is not None and current.get("max_progress_ms") is not None:
        tol = _rewind_tolerance_ms(row["duration_ms"] or current.get("duration_ms"))
        if int(row["progress_ms"]) + tol < int(current["max_progress_ms"]):
            kind = str(row["source_event_kind"])
            if kind not in {*PLAYED_EVENT_KINDS, "manual_scrobble"}:
                return False
    # Client handoff
    if (
        row["client_key"]
        and current.get("primary_client_key")
        and str(row["client_key"]) != str(current["primary_client_key"])
        and gap > CLIENT_HANDOFF_GAP_MS
    ):
        return False
    # Near-duplicate scrobbles / played events
    if str(row["source_event_kind"]) in PLAYED_EVENT_KINDS:
        if gap <= SCROBBLE_DEDUPE_WINDOW_MS:
            return True
    return True


def _derive_completion(
    current: Dict[str, Any], events: Sequence[Any]
) -> Optional[Dict[str, Any]]:
    last = events[-1]
    kinds = current.get("kinds") or set()
    completed_at = int(current.get("ended_at_ms") or last["occurred_at_ms"])
    evidence_id = str(last["id"])

    if (
        "manual_unscrobble" in kinds
        and "manual_scrobble" in kinds
        and not (kinds & PLAYED_EVENT_KINDS)
        and not current.get("saw_at_or_above_threshold")
    ):
        return None

    if "manual_scrobble" in kinds:
        return {
            "completed_at_ms": completed_at,
            "confidence": "plex_event_only",
            "basis": "manual_scrobble",
            "evidence_event_id": evidence_id,
        }

    if (
        current.get("user_id")
        and current.get("saw_below_threshold")
        and current.get("saw_at_or_above_threshold")
    ):
        return {
            "completed_at_ms": int(current.get("crossing_at_ms") or completed_at),
            "confidence": "certain",
            "basis": "observed_threshold_crossing",
            "evidence_event_id": str(current.get("crossing_event_id") or evidence_id),
        }

    max_pct = _progress_pct(current.get("max_progress_ms"), current.get("duration_ms"))
    terminal_kinds = kinds & ({"session_stop"} | PLAYED_EVENT_KINDS)
    if max_pct is not None and max_pct >= COMPLETION_THRESHOLD_PCT and terminal_kinds:
        return {
            "completed_at_ms": completed_at,
            "confidence": "likely",
            "basis": "terminal_near_complete",
            "evidence_event_id": evidence_id,
        }

    if (kinds & PLAYED_EVENT_KINDS) and current.get("has_progress"):
        return {
            "completed_at_ms": completed_at,
            "confidence": "likely",
            "basis": "history_linked_progress",
            "evidence_event_id": evidence_id,
        }

    if kinds & PLAYED_EVENT_KINDS:
        return {
            "completed_at_ms": completed_at,
            "confidence": "plex_event_only",
            "basis": "plex_played_event",
            "evidence_event_id": evidence_id,
        }

    return None


def _is_implausible_recompletion(
    current: Dict[str, Any],
    completion: Dict[str, Any],
    prior: Dict[str, Any],
) -> bool:
    if completion["confidence"] != "plex_event_only":
        return False
    start_pct = _progress_pct(current.get("start_progress_ms"), current.get("duration_ms"))
    if start_pct is not None and start_pct <= RESTART_PROGRESS_PCT:
        return False
    elapsed = int(completion["completed_at_ms"]) - int(prior["completed_at_ms"])
    duration = current.get("duration_ms") or prior.get("duration_ms") or 0
    floor = max(IMPLAUSIBLE_RECOMPLETE_MS, int(float(duration) * 0.75))
    return elapsed < floor


def correlate_after_ingest(
    db: Database,
    *,
    user_ids: Optional[Sequence[str]] = None,
    source_user_keys: Optional[Sequence[str]] = None,
    affected: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Rebuild only the titles that just received events.

    A call with no scope is a no-op. Full-ledger repair stays on
    ``rebuild_watch_derivations(db)``.
    """
    totals = {"sessions": 0, "completions": 0, "events": 0, "skipped": True}
    wrote = False
    progress_users: List[str] = []
    if affected:
        grouped: Dict[Tuple[Optional[str], str, str], int] = {}
        for item in affected:
            rating_key = str(item.get("rating_key") or "").strip()
            source_key = str(item.get("source_user_key") or "").strip()
            if not rating_key or not source_key:
                continue
            uid = str(item["user_id"]).strip() if item.get("user_id") else None
            occurred = int(item.get("occurred_at_ms") or 0)
            key = (uid, source_key, rating_key)
            prior = grouped.get(key)
            grouped[key] = occurred if prior is None else min(prior, occurred)
        for (uid, source_key, rating_key), earliest in grouped.items():
            part = _rebuild_title(
                db,
                user_id=uid,
                source_user_key=None if uid else source_key,
                rating_key=rating_key,
                earliest_ms=earliest,
                algorithm_version=ALGORITHM_VERSION,
            )
            totals["sessions"] += int(part.get("sessions") or 0)
            totals["completions"] += int(part.get("completions") or 0)
            totals["events"] += int(part.get("events") or 0)
            if not part.get("skipped"):
                wrote = True
                totals["skipped"] = False
            if uid:
                progress_users.append(uid)
        if wrote:
            _checkpoint_after_rebuild(db)
            for uid in sorted(set(progress_users)):
                _sync_member_progress(db, user_id=uid)
        return totals
    if not user_ids and not source_user_keys:
        return totals
    for uid in user_ids or ():
        if not uid:
            continue
        part = rebuild_watch_derivations(
            db,
            user_id=str(uid),
            checkpoint=False,
            sync_progress=False,
        )
        totals["sessions"] += int(part.get("sessions") or 0)
        totals["completions"] += int(part.get("completions") or 0)
        totals["events"] += int(part.get("events") or 0)
        if not part.get("skipped"):
            wrote = True
            totals["skipped"] = False
            progress_users.append(str(uid))
    for source_key in source_user_keys or ():
        if not source_key:
            continue
        part = rebuild_watch_derivations(
            db,
            source_user_key=str(source_key),
            checkpoint=False,
            sync_progress=False,
        )
        totals["sessions"] += int(part.get("sessions") or 0)
        totals["completions"] += int(part.get("completions") or 0)
        totals["events"] += int(part.get("events") or 0)
        if not part.get("skipped"):
            wrote = True
            totals["skipped"] = False
    if wrote:
        _checkpoint_after_rebuild(db)
        for uid in sorted(set(progress_users)):
            _sync_member_progress(db, user_id=uid)
    return totals


def _rebuild_full_ledger(
    db: Database,
    *,
    algorithm_version: int,
    checkpoint: bool,
    sync_progress: bool,
) -> Dict[str, Any]:
    with db.connect() as conn:
        user_ids = [
            str(row["user_id"])
            for row in conn.execute(
                """
                SELECT DISTINCT user_id FROM watch_events
                WHERE user_id IS NOT NULL AND user_id != ''
                UNION
                SELECT DISTINCT user_id FROM watch_sessions
                WHERE user_id IS NOT NULL AND user_id != ''
                """
            ).fetchall()
        ]
        source_keys = [
            str(row["source_user_key"])
            for row in conn.execute(
                """
                SELECT DISTINCT source_user_key FROM watch_events
                WHERE user_id IS NULL
                UNION
                SELECT DISTINCT source_user_key FROM watch_sessions
                WHERE user_id IS NULL
                """
            ).fetchall()
        ]
    totals = {
        "sessions": 0,
        "completions": 0,
        "events": 0,
        "algorithm_version": algorithm_version,
        "skipped": True,
    }
    wrote = False
    for uid in user_ids:
        part = rebuild_watch_derivations(
            db,
            user_id=uid,
            algorithm_version=algorithm_version,
            checkpoint=False,
            sync_progress=False,
        )
        totals["sessions"] += int(part.get("sessions") or 0)
        totals["completions"] += int(part.get("completions") or 0)
        totals["events"] += int(part.get("events") or 0)
        if not part.get("skipped"):
            wrote = True
            totals["skipped"] = False
    for source_key in source_keys:
        part = rebuild_watch_derivations(
            db,
            source_user_key=source_key,
            algorithm_version=algorithm_version,
            checkpoint=False,
            sync_progress=False,
        )
        totals["sessions"] += int(part.get("sessions") or 0)
        totals["completions"] += int(part.get("completions") or 0)
        totals["events"] += int(part.get("events") or 0)
        if not part.get("skipped"):
            wrote = True
            totals["skipped"] = False
    if checkpoint and wrote:
        _checkpoint_after_rebuild(db)
    if sync_progress and wrote:
        _sync_member_progress(db, user_id=None)
    return totals


def _rebuild_scope_by_title(
    db: Database,
    *,
    user_id: Optional[str],
    source_user_key: Optional[str],
    since_ms: Optional[int],
    algorithm_version: int,
) -> Dict[str, Any]:
    with db.connect() as conn:
        title_sql = """
            SELECT DISTINCT rating_key FROM watch_events
            WHERE duplicate_of_event_id IS NULL
        """
        session_sql = "SELECT DISTINCT rating_key FROM watch_sessions WHERE 1=1"
        params: List[Any] = []
        session_params: List[Any] = []
        if user_id:
            title_sql += " AND user_id = ?"
            session_sql += " AND user_id = ?"
            params.append(user_id)
            session_params.append(user_id)
        if source_user_key:
            title_sql += " AND source_user_key = ?"
            session_sql += " AND source_user_key = ?"
            params.append(source_user_key)
            session_params.append(source_user_key)
        titles = {
            str(row["rating_key"])
            for row in conn.execute(title_sql, tuple(params)).fetchall()
        }
        titles.update(
            str(row["rating_key"])
            for row in conn.execute(session_sql, tuple(session_params)).fetchall()
        )
    totals = {
        "sessions": 0,
        "completions": 0,
        "events": 0,
        "algorithm_version": algorithm_version,
        "skipped": True,
    }
    for rating_key in sorted(titles):
        part = _rebuild_title(
            db,
            user_id=user_id,
            source_user_key=source_user_key,
            rating_key=rating_key,
            since_ms=since_ms,
            algorithm_version=algorithm_version,
        )
        totals["sessions"] += int(part.get("sessions") or 0)
        totals["completions"] += int(part.get("completions") or 0)
        totals["events"] += int(part.get("events") or 0)
        if not part.get("skipped"):
            totals["skipped"] = False
    return totals


def _rebuild_title(
    db: Database,
    *,
    user_id: Optional[str],
    source_user_key: Optional[str],
    rating_key: str,
    algorithm_version: int,
    since_ms: Optional[int] = None,
    earliest_ms: Optional[int] = None,
) -> Dict[str, Any]:
    """Rebuild one title, optionally from the sitting a new event can join."""

    with db.connect() as conn:
        rebuild_from = since_ms
        prior_completion: Optional[Dict[str, Any]] = None
        if earliest_ms is not None:
            rebuild_from, prior_completion = _incremental_window(
                conn,
                user_id=user_id,
                source_user_key=source_user_key,
                rating_key=rating_key,
                earliest_ms=int(earliest_ms),
            )
        query = _EVENT_SELECT + " AND rating_key = ?"
        params: List[Any] = [rating_key]
        if user_id:
            query += " AND user_id = ?"
            params.append(user_id)
        if source_user_key:
            query += " AND source_user_key = ?"
            params.append(source_user_key)
        if rebuild_from is not None:
            query += " AND occurred_at_ms >= ?"
            params.append(int(rebuild_from))
        rows = list(conn.execute(query, tuple(params)).fetchall())
        rows.sort(key=_event_sort_key)
        session_rows, event_rows, completion_rows = _materialize_sessions(
            rows,
            algorithm_version=algorithm_version,
            prior_completion=prior_completion,
        )
        if _derivations_unchanged(
            conn,
            session_rows=session_rows,
            completion_rows=completion_rows,
            user_id=user_id,
            source_user_key=source_user_key,
            rating_key=rating_key,
            since_ms=rebuild_from,
            algorithm_version=algorithm_version,
        ):
            return {
                "sessions": len(session_rows),
                "completions": len(completion_rows),
                "events": len(rows),
                "algorithm_version": algorithm_version,
                "skipped": True,
            }

    def _write() -> None:
        with db.connect() as conn:
            _replace_title_derivations(
                conn,
                session_rows=session_rows,
                event_rows=event_rows,
                completion_rows=completion_rows,
                user_id=user_id,
                source_user_key=source_user_key,
                rating_key=rating_key,
                since_ms=rebuild_from,
            )

    db.run_write(_write, label="rebuild_watch_derivations")
    return {
        "sessions": len(session_rows),
        "completions": len(completion_rows),
        "events": len(rows),
        "algorithm_version": algorithm_version,
        "skipped": False,
    }


def _incremental_window(
    conn: Any,
    *,
    user_id: Optional[str],
    source_user_key: Optional[str],
    rating_key: str,
    earliest_ms: int,
) -> Tuple[Optional[int], Optional[Dict[str, Any]]]:
    """Return the first sitting a new event can join, plus the prior completion."""

    sql = """
        SELECT id, started_at_ms, ended_at_ms, duration_ms
        FROM watch_sessions
        WHERE rating_key = ?
    """
    params: List[Any] = [rating_key]
    if user_id:
        sql += " AND user_id = ?"
        params.append(user_id)
    if source_user_key:
        sql += " AND source_user_key = ?"
        params.append(source_user_key)
    sql += " ORDER BY started_at_ms ASC, id ASC"
    sessions = list(conn.execute(sql, tuple(params)).fetchall())
    rebuild_from = int(earliest_ms)
    prior_session_ids: List[str] = []
    for session in sessions:
        ended = int(session["ended_at_ms"] or session["started_at_ms"])
        if ended < int(earliest_ms) - SESSION_GAP_MS:
            prior_session_ids.append(str(session["id"]))
            continue
        rebuild_from = min(int(earliest_ms), int(session["started_at_ms"]))
        break
    prior_completion = None
    # The last sitting may have ended early; the completion that counts is the latest one before it.
    for prior_session_id in reversed(prior_session_ids):
        row = conn.execute(
            """
            SELECT completed_at_ms, s.duration_ms
            FROM watch_completions c
            JOIN watch_sessions s ON s.id = c.session_id
            WHERE c.session_id = ? AND c.superseded_by_completion_id IS NULL
            """,
            (prior_session_id,),
        ).fetchone()
        if row is not None:
            prior_completion = {
                "completed_at_ms": int(row["completed_at_ms"]),
                "duration_ms": row["duration_ms"],
            }
            break
    return rebuild_from, prior_completion


def _materialize_sessions(
    rows: Sequence[Any],
    *,
    algorithm_version: int,
    prior_completion: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Tuple[Any, ...]], List[Tuple[Any, ...]], List[Tuple[Any, ...]]]:
    built_sessions: List[Tuple[Dict[str, Any], List[Any]]] = []
    current: Optional[Dict[str, Any]] = None
    current_events: List[Any] = []

    def flush() -> None:
        nonlocal current, current_events
        if current is None or not current_events:
            current = None
            current_events = []
            return
        built_sessions.append((current, list(current_events)))
        current = None
        current_events = []

    for row in rows:
        if current is None:
            current = _new_session_state(row)
            current_events = [row]
            continue
        if _can_merge(current, row):
            _merge_into(current, row)
            current_events.append(row)
        else:
            flush()
            current = _new_session_state(row)
            current_events = [row]
    flush()

    session_rows: List[Tuple[Any, ...]] = []
    event_rows: List[Tuple[Any, ...]] = []
    completion_rows: List[Tuple[Any, ...]] = []
    last_completion: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    if prior_completion and rows:
        first = rows[0]
        last_completion[
            (
                str(first["server_machine_id"]),
                str(first["source_user_key"]),
                str(first["rating_key"]),
            )
        ] = prior_completion
    for state, session_events in built_sessions:
        first = session_events[0]
        last = session_events[-1]
        session_id = _stable_id(
            "session",
            algorithm_version,
            state["server_machine_id"],
            state["source_user_key"],
            state["rating_key"],
            first["id"],
            last["id"],
        )
        created_at = min(float(event["ingested_at"]) for event in session_events)
        updated_at = max(float(event["ingested_at"]) for event in session_events)
        session_rows.append(
            (
                session_id,
                state.get("user_id"),
                state["source_user_key"],
                state["rating_key"],
                state.get("parent_rating_key"),
                state["media_type"],
                state["started_at_ms"],
                state.get("ended_at_ms"),
                state.get("start_progress_ms"),
                state.get("max_progress_ms"),
                state.get("duration_ms"),
                str(first["id"]),
                str(last["id"]),
                state.get("primary_client_key"),
                state.get("client_count", 1),
                len(session_events),
                state.get("terminal_reason"),
                algorithm_version,
                created_at,
                updated_at,
            )
        )
        for ordinal, ev in enumerate(session_events):
            event_rows.append((session_id, str(ev["id"]), ordinal))
        completion = _derive_completion(state, session_events)
        completion_key = (
            state["server_machine_id"],
            state["source_user_key"],
            state["rating_key"],
        )
        prior = last_completion.get(completion_key)
        if completion and prior and _is_implausible_recompletion(state, completion, prior):
            completion = None
        if completion:
            completion_id = _stable_id(
                "completion", algorithm_version, session_id, completion["evidence_event_id"]
            )
            completion_rows.append(
                (
                    completion_id,
                    session_id,
                    state.get("user_id"),
                    state["rating_key"],
                    state.get("parent_rating_key"),
                    state["media_type"],
                    completion["completed_at_ms"],
                    completion["confidence"],
                    completion["basis"],
                    COMPLETION_THRESHOLD_PCT,
                    completion["evidence_event_id"],
                    algorithm_version,
                    updated_at,
                )
            )
            last_completion[completion_key] = {
                "completed_at_ms": completion["completed_at_ms"],
                "duration_ms": state.get("duration_ms"),
            }
    return session_rows, event_rows, completion_rows


def _replace_title_derivations(
    conn: Any,
    *,
    session_rows: Sequence[Tuple[Any, ...]],
    event_rows: Sequence[Tuple[Any, ...]],
    completion_rows: Sequence[Tuple[Any, ...]],
    user_id: Optional[str],
    source_user_key: Optional[str],
    rating_key: str,
    since_ms: Optional[int],
) -> None:
    del_sessions = "DELETE FROM watch_sessions WHERE rating_key = ?"
    del_params: List[Any] = [rating_key]
    if user_id:
        del_sessions += " AND user_id = ?"
        del_params.append(user_id)
    if source_user_key:
        del_sessions += " AND source_user_key = ?"
        del_params.append(source_user_key)
    if since_ms is not None:
        del_sessions += " AND started_at_ms >= ?"
        del_params.append(int(since_ms))
    conn.execute(del_sessions, tuple(del_params))
    if session_rows:
        conn.executemany(
            """
            INSERT INTO watch_sessions (
                id, user_id, source_user_key, rating_key, parent_rating_key,
                media_type, started_at_ms, ended_at_ms, start_progress_ms,
                max_progress_ms, duration_ms, first_event_id, last_event_id,
                primary_client_key, client_count, event_count, terminal_reason,
                algorithm_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            session_rows,
        )
    if event_rows:
        conn.executemany(
            "INSERT INTO watch_session_events (session_id, event_id, ordinal) VALUES (?, ?, ?)",
            event_rows,
        )
    if completion_rows:
        conn.executemany(
            """
            INSERT INTO watch_completions (
                id, session_id, user_id, rating_key, parent_rating_key,
                media_type, completed_at_ms, confidence, basis, threshold_pct,
                evidence_event_id, superseded_by_completion_id,
                algorithm_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            completion_rows,
        )


def _checkpoint_after_rebuild(db: Database) -> None:
    try:
        db.checkpoint_wal()
    except Exception:  # noqa: BLE001 — a missed checkpoint must not fail the rebuild
        logger.debug("WAL checkpoint after watch rebuild skipped", exc_info=True)


def _sync_member_progress(db: Database, *, user_id: Optional[str]) -> None:
    try:
        from projectionist.library.member_progress import sync_from_watch_sessions

        sync_from_watch_sessions(db, user_ids=[user_id] if user_id else None)
    except Exception:  # noqa: BLE001 — derivations must still finish
        logger.warning("Member progress sync from watch sessions failed", exc_info=True)
