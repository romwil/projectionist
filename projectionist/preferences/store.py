"""Preference storage and retrieval."""

from __future__ import annotations

from typing import Any, List, Optional

from projectionist.library.db import DEFAULT_LENS_ID, Database
from projectionist.models.schemas import PreferenceSignal
from projectionist.taste.clusters import (
    clamp_cluster_weight,
    cluster_tokens_from_text,
    is_valid_cluster_tag,
    normalize_cluster_tag,
)


def remember_preference(
    db: Database,
    signal: PreferenceSignal,
    *,
    user_id: Optional[str] = None,
    memory_paused: bool = False,
) -> None:
    """Fold a signal into the lens taste profile and (unless paused) the account's memory.

    ``memory_paused`` is set for Youth accounts while Youth memory is off: the
    shared lens profile still learns, but no per-account note or fact is stored.
    """
    weight = signal.weight
    if weight is None:
        weight = {
            "explicit": 2.0,
            "positive": 1.5,
            "negative": -1.5,
            "add": 1.0,
            "dismiss": -0.5,
        }.get(signal.signal_type, 1.0)

    lens_id = signal.lens_id or db.get_active_lens_id() or DEFAULT_LENS_ID
    # Prefer an explicit cluster_tag. Otherwise extract contentful tokens from
    # free text so sentences never become cluster labels.
    tags: List[str] = []
    raw_tag = (signal.cluster_tag or "").strip()
    if raw_tag and is_valid_cluster_tag(raw_tag):
        tags = [normalize_cluster_tag(raw_tag)]
    else:
        candidate = (signal.text or "").strip()
        if candidate and " " not in candidate and is_valid_cluster_tag(candidate):
            tags = [normalize_cluster_tag(candidate)]
        elif candidate:
            tags = cluster_tokens_from_text(candidate)[:8]
    for tag in tags:
        # Keep raw ``weight`` on the preference fact (signal strength). The
        # taste profile slider is 0–1, and lock is opt-in only — library/lens
        # ingest never silently locks a cluster.
        db.set_lens_taste_weight(
            lens_id,
            tag[:120],
            clamp_cluster_weight(weight),
            explicit_lock=bool(signal.explicit_lock) if signal.explicit_lock is not None else False,
            respect_lock=signal.explicit_lock is None,
        )

    if memory_paused:
        # Youth memory off still keeps a dismiss so Explore can hide the title.
        if signal.signal_type in {"dismiss", "negative"} and (
            signal.tmdb_id is not None or signal.tvdb_id is not None
        ):
            db.add_preference(
                signal.signal_type,
                signal.text,
                weight=weight,
                tmdb_id=signal.tmdb_id,
                tvdb_id=signal.tvdb_id,
                media_type=signal.media_type,
                user_id=user_id,
                record_memory=False,
            )
        return
    db.add_preference(
        signal.signal_type,
        signal.text,
        weight=weight,
        tmdb_id=signal.tmdb_id,
        tvdb_id=signal.tvdb_id,
        media_type=signal.media_type,
        user_id=user_id,
    )


def dismissed_title_ids(
    db: Database,
    user_id: Optional[str],
) -> tuple[set[int], set[int]]:
    """TMDB and TVDB ids this member marked Not for me."""
    if not user_id:
        return set(), set()
    tmdb_ids: set[int] = set()
    tvdb_ids: set[int] = set()
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT tmdb_id, tvdb_id
            FROM preference_facts
            WHERE user_id = ? AND signal_type IN ('dismiss', 'negative')
            """,
            (str(user_id),),
        ).fetchall()
    for row in rows:
        if row["tmdb_id"] is not None:
            tmdb_ids.add(int(row["tmdb_id"]))
        if row["tvdb_id"] is not None:
            tvdb_ids.add(int(row["tvdb_id"]))
    return tmdb_ids, tvdb_ids


def title_is_dismissed(item: Any, tmdb_ids: set[int], tvdb_ids: set[int]) -> bool:
    if not isinstance(item, dict) and not hasattr(item, "get"):
        return False
    raw = item.get("item") if isinstance(item.get("item"), dict) else item
    try:
        tmdb_id = raw.get("tmdb_id")
        if tmdb_id is not None and int(tmdb_id) in tmdb_ids:
            return True
    except (TypeError, ValueError):
        pass
    try:
        tvdb_id = raw.get("tvdb_id")
        if tvdb_id is not None and int(tvdb_id) in tvdb_ids:
            return True
    except (TypeError, ValueError):
        pass
    return False


def preference_context(
    db: Database,
    limit: int = 20,
    lens_id: Optional[str] = None,
    *,
    user_id: Optional[str] = None,
    include_personal: bool = True,
) -> str:
    from projectionist.taste.clusters import is_valid_cluster_tag

    resolved = lens_id or db.get_active_lens_id() or DEFAULT_LENS_ID
    taste_rows = db.get_lens_taste_profile(resolved)
    lines: List[str] = []
    if taste_rows:
        clean_rows = [row for row in taste_rows if is_valid_cluster_tag(str(row["cluster_tag"]))]
        if clean_rows:
            lines.append(f"Lens taste profile ({resolved}):")
            for row in clean_rows[:limit]:
                lock = " [locked]" if int(row["explicit_lock"]) else ""
                lines.append(f"- {row['cluster_tag']} (weight={row['weight']}){lock}")
            return "\n".join(lines)

    if not include_personal:
        return "No personal preferences are used for this account."

    # v1.8.29 unified memory is the source of truth for account-scoped
    # preferences.  Legacy facts remain only for pre-migration installations.
    notes = db.list_user_memory_notes(user_id, limit=limit) if user_id else []
    facts = [note for note in notes if note.get("kind") == "preference"]
    if not facts:
        facts = db.preference_facts(limit=limit, user_id=user_id)
    if not facts:
        return "No explicit preferences recorded yet."
    for fact in facts:
        if isinstance(fact, dict):
            signal_type = fact.get("metadata", {}).get("signal_type", "explicit")
            lines.append(f"- [{signal_type}] {fact['text']}")
        else:
            lines.append(f"- [{fact['signal_type']}] {fact['text']}")
    return "User preferences:\n" + "\n".join(lines)
