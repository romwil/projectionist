"""Facts about our titles that the media server doesn't have, from Wikidata and Wikipedia.

Language, composer, camera, the series a film belongs to, and what it is about. They are
kept beside the media server's facts and survive its next sync. See the idle task
``reference_facts``.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, List, Mapping, Sequence

from projectionist.library.db import Database
from projectionist.library.theme_map import KEYWORD_TO_THEME

READ_AGAIN_SECONDS = 180 * 86400
_MOST_KEYWORDS = 30
# "Films about time loops", "Television shows set in London"; years and decades say nothing new.
_ABOUT = re.compile(r"\b(?:films?|series|shows|fiction|works|documentaries|miniseries)\b.* about (?:the )?(.+)$", re.I)
_SET_IN = re.compile(r"\bset in (?:the )?(.+)$", re.I)
_PHRASES = [(phrase, re.compile(rf"\b{re.escape(phrase)}(?:s|es)?\b")) for phrase in KEYWORD_TO_THEME]


def keywords(subjects: Sequence[str], categories: Sequence[str]) -> List[str]:
    """What a title is about: Wikidata's subjects, then what its page is filed under."""
    filed = [str(name).replace("-", " ") for name in categories if " based on " not in str(name)]
    found = [str(subject) for subject in subjects]
    for pattern in (_ABOUT, _SET_IN):
        found += [match[1] for name in filed if (match := pattern.search(name)) and not re.search(r"\d", match[1])]
    text = " | ".join(filed).lower()
    found += [phrase for phrase, pattern in _PHRASES if pattern.search(text)]
    cleaned = (re.sub(r" \(.*?\)$", "", word).strip().lower() for word in found)
    return list(dict.fromkeys(word for word in cleaned if word))[:_MOST_KEYWORDS]


def due(db: Database, *, limit: int) -> List[Any]:
    """Titles not read yet, then the ones read longest ago. Until the media server has
    described a title, its next sync would wipe whatever is added here."""
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT li.id, li.media_type, li.tmdb_id, li.imdb_id FROM library_items li
            LEFT JOIN reference_facts rf ON rf.item_id = li.id
            WHERE COALESCE(li.facts_from, '') != '' AND COALESCE(rf.read_at, 0) < ?
            ORDER BY COALESCE(rf.read_at, 0), li.id LIMIT ?
            """,
            (time.time() - READ_AGAIN_SECONDS, int(limit)),
        ).fetchall()


def store(db: Database, item_id: int, facts: Mapping[str, Any]) -> None:
    """Keep what Wikidata says about a title. Empty facts are kept too, so it isn't asked each time."""
    ids = {"wikidata": facts.get("wikidata_id"), "wikipedia": facts.get("page")}

    def _write() -> None:
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO reference_facts (item_id, series, read_at) VALUES (?, ?, ?)",
                (item_id, facts.get("series") or "", time.time()),
            )
            if not facts:
                # Whatever is there came from TMDB.
                conn.execute("UPDATE library_items SET keywords = '[]' WHERE id = ?", (item_id,))
                return
            conn.execute(
                """
                UPDATE library_items SET keywords = ?,
                    original_language = COALESCE(NULLIF(?, ''), original_language),
                    collection_name = COALESCE(NULLIF(collection_name, ''), ?)
                WHERE id = ?
                """,
                (
                    json.dumps(keywords(facts.get("subjects") or [], facts.get("categories") or [])),
                    facts.get("language") or "",
                    facts.get("series") or "",
                    item_id,
                ),
            )
            db._replace_added_credits_on_conn(conn, item_id, facts.get("people") or [])
            db._set_external_ids_on_conn(conn, "title", item_id, {k: str(v) for k, v in ids.items() if v})

    db.run_write(_write, label="reference_facts")
