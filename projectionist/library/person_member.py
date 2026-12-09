"""Member-scoped parts of the Person page.

- ``watched`` on each library title: this member's own watch state, never the
  household's ``view_count`` (docs/roadmap/accepted/2026-12-02-continue-watching-per-member.md).
- ``watched_count``: how many of the person's library titles this member has seen.
- ``start_with``: the one library title the member's curator suggests starting
  with, plus a short line naming it. Deterministic (no language-model call on
  page load): an unwatched title where the person had the biggest part.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Set

from projectionist.library import member_progress


def _user_id(user: Any) -> str:
    if isinstance(user, Mapping):
        return str(user.get("id") or "").strip()
    return str(getattr(user, "id", "") or "").strip()


def watched_keys(db: Any, user: Any, titles: Iterable[Mapping[str, Any]]) -> Set[str]:
    """Rating keys of the given library titles this member has finished.

    A movie counts when its own progress row is completed. A show counts when the
    member has finished every episode the library holds for it.
    """
    uid = _user_id(user)
    if not uid:
        return set()
    movie_keys: Set[str] = set()
    show_ids: Dict[int, str] = {}
    for item in titles:
        key = str(item.get("rating_key") or "").strip()
        if not key:
            continue
        if item.get("media_type") == "show":
            try:
                show_ids[int(item.get("id") or 0)] = key
            except (TypeError, ValueError):
                continue
        else:
            movie_keys.add(key)
    show_ids.pop(0, None)
    done: Set[str] = set()
    with db.connect() as conn:
        member_progress.ensure_table(conn)
        if movie_keys:
            marks = ",".join("?" for _ in movie_keys)
            rows = conn.execute(
                f"SELECT rating_key FROM user_title_progress "
                f"WHERE user_id = ? AND completed = 1 AND rating_key IN ({marks})",
                (uid, *sorted(movie_keys)),
            ).fetchall()
            done.update(str(row["rating_key"]) for row in rows)
        if show_ids:
            marks = ",".join("?" for _ in show_ids)
            rows = conn.execute(
                f"""
                SELECT e.show_item_id AS show_id,
                       COUNT(*) AS total,
                       SUM(CASE WHEN p.completed = 1 THEN 1 ELSE 0 END) AS finished
                FROM library_episodes e
                LEFT JOIN user_title_progress p
                  ON p.rating_key = e.rating_key AND p.user_id = ?
                WHERE e.show_item_id IN ({marks})
                GROUP BY e.show_item_id
                """,
                (uid, *sorted(show_ids)),
            ).fetchall()
            for row in rows:
                total = int(row["total"] or 0)
                if total and int(row["finished"] or 0) >= total:
                    done.add(show_ids[int(row["show_id"])])
    return done


def _part_rank(item: Mapping[str, Any]) -> int:
    """Lower is a bigger part: directing, then a named character, then the rest."""
    job = str(item.get("job") or "").strip().lower()
    department = str(item.get("department") or "").strip().lower()
    if job == "director" or department == "directing":
        return 0
    if str(item.get("character") or "").strip():
        return 1
    if department == "writing":
        return 2
    return 3


def _role_phrase(item: Mapping[str, Any]) -> str:
    job = str(item.get("job") or "").strip().lower()
    department = str(item.get("department") or "").strip().lower()
    if job == "director" or department == "directing":
        return "which they directed"
    character = str(item.get("character") or "").strip()
    if character:
        return f"with them as {character}"
    if department == "writing":
        return "which they wrote"
    return ""


def start_with(
    titles: Sequence[Mapping[str, Any]],
    watched: Set[str],
) -> Optional[Dict[str, Any]]:
    """The library title to start with, or None when there is nothing unwatched."""
    best: Optional[Mapping[str, Any]] = None
    best_key: Optional[tuple] = None
    for item in titles:
        key = str(item.get("rating_key") or "").strip()
        if not key or key in watched:
            continue
        try:
            rating = float(item.get("rating") or 0)
        except (TypeError, ValueError):
            rating = 0.0
        rank = (_part_rank(item), -rating, str(item.get("title") or "").lower())
        if best_key is None or rank < best_key:
            best, best_key = item, rank
    if best is None:
        return None
    title = str(best.get("title") or "").strip()
    year = best.get("year")
    named = f"{title} ({year})" if year else title
    phrase = _role_phrase(best)
    sentence = f"Start with {named}, {phrase}." if phrase else f"Start with {named}."
    return {
        "rating_key": str(best.get("rating_key") or ""),
        "media_type": str(best.get("media_type") or "movie"),
        "tmdb_id": best.get("tmdb_id"),
        "title": title,
        "year": year,
        "sentence": sentence,
        "seed_title": title,
    }


def attach_person_member_context(
    db: Any,
    settings: Any,
    user: Any,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """Add ``watched`` per title, ``watched_count``, ``curator`` and ``start_with``."""
    from projectionist.library.title_member_context import resolve_member_curator

    titles = [t for t in payload.get("titles") or [] if isinstance(t, dict)]
    watched = watched_keys(db, user, titles)
    seen: Set[str] = set()
    for item in titles:
        key = str(item.get("rating_key") or "").strip()
        item["watched"] = bool(key and key in watched)
        if item["watched"]:
            seen.add(key)
    payload["watched_count"] = len(seen)
    payload["curator"] = resolve_member_curator(db, user, settings)
    payload["start_with"] = start_with(titles, watched)
    return payload
