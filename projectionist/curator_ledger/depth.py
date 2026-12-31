"""How far people go into film with the curator: totals only, no names and no titles.

The pick ledger says whether picks were good. This says whether anyone learned to
love more: courses kept up, films talked over, a director followed. Worked out from
what was watched and asked, since nobody marks a step by hand.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from typing import Any, Dict, List, Set, Tuple

DAY = 86400
TALK_WINDOW_SECONDS = 3 * DAY
THREAD_WINDOW_SECONDS = 60 * DAY
THREAD_FILMS = 3

# (when, the title and its show)
Finish = Tuple[float, Tuple[str, ...]]


def _day(at: float) -> Tuple[int, int]:
    local = time.localtime(at)
    return local.tm_year, local.tm_yday


def _finishes(conn: Any, until: float) -> Dict[str, List[Finish]]:
    out: Dict[str, List[Finish]] = defaultdict(list)
    for row in conn.execute(
        """
        SELECT user_id, rating_key, parent_rating_key, completed_at_ms FROM watch_completions
        WHERE superseded_by_completion_id IS NULL AND user_id IS NOT NULL AND completed_at_ms < ?
        ORDER BY completed_at_ms
        """,
        (int(until * 1000),),
    ):
        keys = tuple(str(k) for k in (row["rating_key"], row["parent_rating_key"]) if k)
        out[str(row["user_id"])].append((row["completed_at_ms"] / 1000.0, keys))
    return out


def _talks(conn: Any, until: float) -> Dict[str, List[Tuple[float, str]]]:
    """When each person asked from a title's page, or was shown its card."""
    out: Dict[str, List[Tuple[float, str]]] = defaultdict(list)
    for row in conn.execute(
        """
        SELECT user_id, started_at AS at, about_key AS title FROM curator_turns
        WHERE about_key IS NOT NULL AND user_id IS NOT NULL AND started_at < ?
        UNION SELECT user_id, shown_at, rating_key FROM curator_picks
        WHERE user_id IS NOT NULL AND shown_at < ?
        """,
        (until, until),
    ):
        out[str(row["user_id"])].append((float(row["at"]), str(row["title"])))
    return out


def _course_counts(conn: Any, finishes: Dict[str, List[Finish]], since: float) -> Dict[str, int]:
    courses: Dict[str, Dict[str, Any]] = {}
    for row in conn.execute(
        """
        SELECT l.id, l.user_id, l.created_at, l.visibility, l.published_at, s.id AS step, i.rating_key
        FROM curated_lists l JOIN curated_list_items s ON s.list_id = l.id
        LEFT JOIN library_items i ON i.id = s.library_item_id
             OR (i.media_type = s.media_type AND i.tmdb_id = s.tmdb_id)
        WHERE l.list_kind = 'course'
        """
    ):
        course = courses.setdefault(row["id"], {"row": row, "steps": defaultdict(set)})
        course["steps"][row["step"]].add(row["rating_key"])
    counts = {"courses_started": 0, "courses_continued": 0, "courses_finished": 0}
    for course in courses.values():
        row = course["row"]
        for user, done in finishes.items():
            if row["user_id"] == user:
                begins = row["created_at"]
            elif row["visibility"] == "published" and row["published_at"]:
                begins = row["published_at"]
            else:
                continue
            steps = [
                next((at for at, keys in done if at >= begins and wanted.intersection(keys)), None)
                for wanted in course["steps"].values()
            ]
            seen = sorted(at for at in steps if at is not None)
            if not seen:
                continue
            counts["courses_started"] += seen[0] >= since
            counts["courses_continued"] += any(at >= since and _day(at) != _day(seen[0]) for at in seen)
            counts["courses_finished"] += len(seen) == len(steps) and seen[-1] >= since
    return counts


def _talked_after(finishes: Dict[str, List[Finish]], talks: Dict[str, List[Tuple[float, str]]], since: float) -> int:
    found: Set[Tuple[str, str]] = set()
    for user, said in talks.items():
        for at, title in said:
            if at >= since and any(
                title in keys and 0 <= at - ended <= TALK_WINDOW_SECONDS for ended, keys in finishes.get(user, [])
            ):
                found.add((user, title))
    return len(found)


def _picked_up_again(conn: Any, since: float, until: float) -> int:
    chats: Dict[str, List[float]] = defaultdict(list)
    for row in conn.execute(
        "SELECT session_id, created_at FROM chat_messages WHERE role = 'user' AND created_at < ? ORDER BY created_at",
        (until,),
    ):
        chats[row["session_id"]].append(float(row["created_at"]))
    return sum(any(at >= since and _day(at) != _day(times[0]) for at in times) for times in chats.values())


def _threads_followed(
    conn: Any, finishes: Dict[str, List[Finish]], talks: Dict[str, List[Tuple[float, str]]], since: float
) -> int:
    films: Dict[str, Set[str]] = defaultdict(set)
    for row in conn.execute("SELECT rating_key, directors FROM library_items WHERE media_type = 'movie'"):
        try:
            names = json.loads(row["directors"] or "[]")
        except ValueError:
            continue
        for name in names if isinstance(names, list) else []:
            films[str(name).strip().casefold()].add(str(row["rating_key"]))
    films.pop("", None)
    total = 0
    for user, done in finishes.items():
        said = talks.get(user, [])
        for theirs in films.values():
            if len(theirs) < THREAD_FILMS:
                continue
            seen = [(at, keys[0]) for at, keys in done if keys[0] in theirs]
            total += any(
                at >= since
                and len({key for t, key in seen if at - THREAD_WINDOW_SECONDS <= t <= at}) >= THREAD_FILMS
                and any(title in theirs and at - THREAD_WINDOW_SECONDS <= t < at for t, title in said)
                for at, _ in seen
            )
    return total


def depth_counts(db: Any, *, since: float, until: float) -> Dict[str, int]:
    """Totals for what happened from ``since`` up to ``until``.

    Questions asked from a title's page are kept 30 days, so a longer window
    counts only the ones that also showed the title's card.
    """
    with db.connect() as conn:
        finishes, talks = _finishes(conn, until), _talks(conn, until)
        return {
            **_course_counts(conn, finishes, since),
            "talked_after": _talked_after(finishes, talks, since),
            "picked_up_again": _picked_up_again(conn, since, until),
            "threads_followed": _threads_followed(conn, finishes, talks, since),
        }
