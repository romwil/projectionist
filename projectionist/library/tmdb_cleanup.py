"""Takes out what versions before this one kept from TMDB.

TMDB's terms allow keeping its data for six months at most. Everything such a version wrote
is older than ``since``, the moment migration 113 ran. Nothing goes until the owner says yes
once; after that the daily task finishes the rest: a title waits for the media server to
describe it, and a picture kept later goes after five months. TMDB's numbers may stay.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Set, Tuple

from projectionist.library.cached_art import ART_CACHE_NAME, art_route
from projectionist.library.db import Database
from projectionist.library.db._library_items import ADDED_JOBS
from projectionist.theater.poster_cache import CACHE_DIR_NAME

STATE_KEY = "tmdb_leftovers"
LONGEST_KEPT_SECONDS = 150 * 86400
_BATCH = 1000
_HOST = "image.tmdb.org"
_ADDRESS = re.compile(r"(?:https?:)?//image\.tmdb\.org/[^\s\"'<>)\]\\]*")
# (media type, TMDB number) of every title in the library.
Owned = Set[Tuple[str, str]]
_KINDS = {"poster_url": "poster", "thumb": "poster", "backdrop_url": "backdrop"}
# Saved pages, answers and lists that hold whole cards.
_PAGES = (
    ("chat_messages", "blocks_json"),
    ("sync_state", "value"),
    ("curator_system_config", "config_value"),
    ("saved_library_pages", "content_json"),
    ("grooming_action_log", "snapshot_json"),
    ("weekly_digests", "payload_json"),
    ("user_weekly_rails", "items_json"),
    ("seasonal_rail_snapshots", "items_json"),
    ("year_in_review_snapshots", "reel_json"),
    ("user_notifications", "payload_json"),
    ("playback_sessions", "data_json"),
)
_PICTURE_COLUMNS = (("user_notifications", "poster_url"), ("user_recommendations", "poster_url"))
_UNREAD_TITLE = """
    COALESCE(facts_from, '') = '' AND (
        COALESCE(tmdb_overview, '') != '' OR vote_average IS NOT NULL
        OR COALESCE(keywords, '') NOT IN ('', '[]')
        OR poster_url LIKE '%image.tmdb.org%' OR backdrop_url LIKE '%image.tmdb.org%'
    )
"""
_ADDED = ",".join(f"'{job}'" for job in ADDED_JOBS)
# The media server has described it, Wikidata hasn't been asked yet: what it will replace is still old.
_NOT_ASKED_YET = f"""
    COALESCE(facts_from, '') != '' AND (
        COALESCE(keywords, '') NOT IN ('', '[]') OR COALESCE(original_language, '') != ''
        OR EXISTS (SELECT 1 FROM credits c WHERE c.item_id = library_items.id AND c.job IN ({_ADDED}))
    )
    AND NOT EXISTS (SELECT 1 FROM reference_facts rf WHERE rf.item_id = library_items.id)
"""
_UNUSED_PERSON = """
    tmdb_person_id IS NOT NULL AND created_at < :since
    AND NOT EXISTS (SELECT 1 FROM credits c WHERE c.person_id = people.id)
"""
_OLD_NOTE = "fetched_at < :since AND (sources_json LIKE '%tmdb%' OR payload_json LIKE '%tmdb%')"


def state(db: Database) -> Dict[str, Any]:
    """``since`` and, once the owner has said yes, ``approved_at``. Empty: nothing was ever kept."""
    try:
        kept = json.loads(db.get_config(STATE_KEY) or "{}")
    except ValueError:
        return {}
    return kept if isinstance(kept, dict) else {}


def needs_owner(db: Database) -> bool:
    kept = state(db)
    return bool(kept.get("since")) and not kept.get("approved_at")


def approve(db: Database) -> None:
    kept = state(db)
    if kept.get("since") and not kept.get("approved_at"):
        db.set_config(STATE_KEY, json.dumps({**kept, "approved_at": time.time()}))


def holdings(db: Database, data_dir: Path) -> Dict[str, Any]:
    """How much is left, by kind, and when the oldest of it was fetched."""
    since = float(state(db).get("since") or 0)
    if not since:
        return {"needs_owner": False, "since": None, "oldest": None, "kinds": []}
    args = {"since": since}
    with db.connect() as conn:

        def one(sql: str) -> Any:
            return conn.execute(sql, args).fetchone()[0]

        pages = sum(
            one(f"SELECT COUNT(*) FROM {table} WHERE {column} LIKE '%{_HOST}%'")
            for table, column in _PAGES + _PICTURE_COLUMNS
        )
        counts = [
            ("titles", "Titles still to be read again",
             one(f"SELECT COUNT(*) FROM library_items WHERE ({_UNREAD_TITLE}) OR ({_NOT_ASKED_YET})")),
            ("people", "People no title names any more", one(f"SELECT COUNT(*) FROM people WHERE {_UNUSED_PERSON}")),
            ("photos", "Addresses of people's photos",
             one(f"SELECT COUNT(*) FROM people WHERE profile_url LIKE '%{_HOST}%'")),
            ("notes", "Research notes", one(f"SELECT COUNT(*) FROM memory_snapshots WHERE {_OLD_NOTE}")),
            ("loglines", "One-line plots written from TMDB's text", one("SELECT COUNT(*) FROM tmdb_loglines")),
            ("pages", "Saved answers, lists and messages with its pictures", pages),
        ]
        oldest = one(
            f"SELECT MIN(at) FROM (SELECT MIN(created_at) AS at FROM people WHERE {_UNUSED_PERSON} "
            f"OR (created_at < :since AND profile_url LIKE '%{_HOST}%') "
            f"UNION ALL SELECT MIN(fetched_at) FROM memory_snapshots WHERE {_OLD_NOTE})"
        )
    counts.append(("pictures", "Kept pictures", sum(1 for _ in _old_pictures(data_dir, since))))
    return {
        "needs_owner": needs_owner(db),
        "since": since,
        "oldest": oldest,
        "kinds": [{"id": key, "label": label, "count": int(count)} for key, label, count in counts],
    }


def clean(db: Database, data_dir: Path, *, now: Optional[float] = None) -> Dict[str, int]:
    """Take out everything that may go today. Small writes, so a film can start in between."""
    now = time.time() if now is None else now
    kept = state(db)
    since = float(kept.get("since") or 0)
    gone: Dict[str, int] = {"pictures": _delete_pictures(data_dir, since, now)}
    if not since or not kept.get("approved_at"):
        return gone
    args = {"since": since, "too_old": now - LONGEST_KEPT_SECONDS, "batch": _BATCH}
    late = "(updated_at < :too_old OR :since < :too_old)"
    gone["titles"] = _repeat(
        db, args,
        f"SELECT id FROM library_items WHERE {_UNREAD_TITLE} AND {late} LIMIT :batch",
        "DELETE FROM credits WHERE item_id = ?",
        """
        UPDATE library_items SET summary = '', genres = '[]', "cast" = '[]', directors = '[]', keywords = '[]',
            vote_average = NULL, original_language = '', countries = '[]', release_date = NULL,
            first_air_date = NULL, last_air_date = NULL, tmdb_collection_id = NULL, collection_name = '',
            status = '', networks = '[]', production_companies = '[]', tmdb_overview = '', tagline = '',
            poster_url = CASE WHEN poster_url LIKE '%image.tmdb.org%' THEN '' ELSE poster_url END,
            backdrop_url = CASE WHEN backdrop_url LIKE '%image.tmdb.org%' THEN '' ELSE backdrop_url END
        WHERE id = ?
        """,
    )
    gone["not_asked_yet"] = _repeat(
        db, args,
        f"SELECT id FROM library_items WHERE {_NOT_ASKED_YET} AND :since < :too_old LIMIT :batch",
        f"DELETE FROM credits WHERE item_id = ? AND job IN ({_ADDED})",
        "UPDATE library_items SET keywords = '[]', original_language = '' WHERE id = ?",
    )
    gone["people"] = _repeat(
        db, args, f"SELECT id FROM people WHERE {_UNUSED_PERSON} LIMIT :batch", "DELETE FROM people WHERE id = ?"
    )
    gone["photos"] = _repeat(
        db, args, f"SELECT id FROM people WHERE profile_url LIKE '%{_HOST}%' LIMIT :batch",
        "UPDATE people SET profile_url = '' WHERE id = ?",
    )
    gone["notes"] = _repeat(
        db, args, f"SELECT id FROM memory_snapshots WHERE {_OLD_NOTE} LIMIT :batch",
        "UPDATE memory_relations SET snapshot_id = NULL WHERE snapshot_id = ?",
        "DELETE FROM memory_snapshots WHERE id = ?",
    )
    gone["loglines"] = _repeat(
        db, args, "SELECT item_id FROM tmdb_loglines LIMIT :batch",
        "UPDATE library_items SET llm_logline = '' WHERE id = ?",
        "DELETE FROM tmdb_loglines WHERE item_id = ?",
    )
    gone["pages"] = _clean_pages(db)
    return gone


def _repeat(db: Database, args: Mapping[str, Any], find: str, *writes: str) -> int:
    """Run ``writes`` for every id ``find`` names, a batch at a time, until it names none."""
    total = 0
    while True:

        def _write() -> int:
            with db.connect() as conn:
                ids = [(row[0],) for row in conn.execute(find, args)]
                for write in writes:
                    conn.executemany(write, ids)
                return len(ids)

        done = db.run_write(_write, label="tmdb_cleanup")
        total += done
        if done < int(args["batch"]):
            return total


def _clean_pages(db: Database) -> int:
    total = 0
    with db.connect() as conn:
        owned = {
            (str(row["media_type"]), str(row["tmdb_id"]))
            for row in conn.execute("SELECT media_type, tmdb_id FROM library_items WHERE tmdb_id IS NOT NULL")
        }
    for table, column in _PAGES:
        with db.connect() as conn:
            rows = [
                row[0] for row in conn.execute(f"SELECT rowid FROM {table} WHERE {column} LIKE '%{_HOST}%'")
            ]
        for number in rows:
            total += db.run_write(lambda: _clean_page(db, table, column, number, owned), label="tmdb_cleanup")
    for table, column in _PICTURE_COLUMNS:

        def _write() -> int:
            with db.connect() as conn:
                found = conn.execute(
                    f"SELECT rowid AS number, media_type, tmdb_id FROM {table} WHERE {column} LIKE '%{_HOST}%'"
                ).fetchall()
                conn.executemany(
                    f"UPDATE {table} SET {column} = ? WHERE rowid = ?",
                    [(_our_picture(dict(row), "poster", owned), row["number"]) for row in found],
                )
                return len(found)

        total += db.run_write(_write, label="tmdb_cleanup")
    return total


def _clean_page(db: Database, table: str, column: str, number: int, owned: Owned) -> int:
    with db.connect() as conn:
        row = conn.execute(f"SELECT {column} FROM {table} WHERE rowid = ?", (number,)).fetchone()
        if row is None or _HOST not in str(row[0]):
            return 0
        try:
            text = json.dumps(_without_tmdb(json.loads(row[0]), owned))
        except ValueError:
            text = _ADDRESS.sub("", str(row[0]))
        conn.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (text, number))
    return 1


def _our_picture(card: Mapping[str, Any], kind: str, owned: Owned) -> str:
    """The same picture through our own address: the media server's, or for a title nobody
    here owns, one looked up when a browser asks."""
    media_type = {"movie": "movie", "show": "show", "tv": "show"}.get(str(card.get("media_type") or "").lower())
    number = str(card.get("tmdb_id") or "")
    if not media_type or not number.isdigit():
        return ""
    return art_route(media_type, "tmdb" if (media_type, number) in owned else "outside", number, kind)


def _without_tmdb(value: Any, owned: Owned) -> Any:
    if isinstance(value, list):
        return [_without_tmdb(entry, owned) for entry in value]
    if isinstance(value, str):
        return _ADDRESS.sub("", value) if _HOST in value else value
    if not isinstance(value, dict):
        return value
    cleaned = {key: _without_tmdb(entry, owned) for key, entry in value.items()}
    pictured = [key for key, entry in value.items() if isinstance(entry, str) and _ADDRESS.fullmatch(entry.strip())]
    for key in pictured:
        cleaned[key] = _our_picture(value, _KINDS[key], owned) if key in _KINDS else ""
    if pictured:
        # A card with TMDB's picture has TMDB's words too.
        cleaned.update({key: "" for key in ("overview", "tagline", "tmdb_overview") if cleaned.get(key)})
        cleaned.update({key: None for key in ("vote_average", "vote_count", "popularity") if cleaned.get(key)})
    return cleaned


def _pictures(data_dir: Path) -> Iterator[Tuple[float, List[Path]]]:
    """Every kept picture: when it was fetched, and its files."""
    for name in (ART_CACHE_NAME, CACHE_DIR_NAME):
        folder = Path(data_dir) / name
        files: Dict[str, List[Path]] = {}
        for path in folder.iterdir() if folder.is_dir() else ():
            files.setdefault(path.name.split(".", 1)[0], []).append(path)
        for group in files.values():
            try:
                about = next((path for path in group if path.name.endswith(".json")), None)
                fetched = json.loads(about.read_text(encoding="utf-8")).get("stored_at") if about else None
                yield float(fetched or min(path.stat().st_mtime for path in group)), group
            except (OSError, ValueError, AttributeError):
                # Replaced or removed by the cache at this moment.
                continue


def _old_pictures(data_dir: Path, before: float) -> Iterator[List[Path]]:
    return (group for fetched, group in _pictures(data_dir) if fetched < before)


def _delete_pictures(data_dir: Path, before: float, now: float) -> int:
    count = 0
    for group in list(_old_pictures(data_dir, max(before, now - LONGEST_KEPT_SECONDS))):
        for path in group:
            path.unlink(missing_ok=True)
        count += 1
    return count
