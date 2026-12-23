"""Native library-backed channel resolution and plain-text Curator channel builder.

Resolves real playable titles directly from Projectionist's SQLite library
database so creating or refilling channels never depends on external catalog
stubs, and lets owners describe a channel in plain text.
"""

from __future__ import annotations

from contextlib import contextmanager
import logging
import random
import re
import sqlite3
import time
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from projectionist.live_channels.cycle_rebuild import (
    _collection_movies,
    _duration_ms,
    _episodes_for_show,
    _filtered_movies,
    _find_show,
    _items_with_quarter_hour_flex,
    _open_library,
    _show_by_id,
    _table_exists,
)
from projectionist.live_channels.filters import normalize_craft_filters
from projectionist.live_channels.lineup_client import LocalLineupClient
from projectionist.live_channels.native_schedule import resolve_data_dir
from projectionist.live_channels.publish_programming import pad_flex_max_ms
from projectionist.live_channels.recipes import (
    ChannelRecipe,
    MediaScope,
    ProgrammingMode,
    normalize_media_scope,
    normalize_programming_mode,
)

logger = logging.getLogger(__name__)

_FILL_CAP = 2000
# Mood channels spread across up to 10 shows; keep their per-show share as it was.
_MOOD_SHOW_BUDGET = 200
_MIN_DURATION_MS = 60_000

_GENRE_ALIASES: Dict[str, str] = {
    "sci-fi": "Science Fiction",
    "scifi": "Science Fiction",
    "science fiction": "Science Fiction",
    "kaiju": "Science Fiction",
    "monster": "Horror",
    "horror": "Horror",
    "slasher": "Horror",
    "creature": "Horror",
    "comedy": "Comedy",
    "comedies": "Comedy",
    "funny": "Comedy",
    "sitcom": "Comedy",
    "action": "Action",
    "kung fu": "Action",
    "martial arts": "Action",
    "thriller": "Thriller",
    "suspense": "Thriller",
    "mystery": "Mystery",
    "mysteries": "Mystery",
    "whodunit": "Mystery",
    "noir": "Crime",
    "crime": "Crime",
    "detective": "Crime",
    "drama": "Drama",
    "romance": "Romance",
    "romantic": "Romance",
    "romcom": "Romance",
    "rom-com": "Romance",
    "fantasy": "Fantasy",
    "animation": "Animation",
    "animated": "Animation",
    "anime": "Animation",
    "documentary": "Documentary",
    "documentaries": "Documentary",
    "doc": "Documentary",
    "western": "Western",
    "westerns": "Western",
    "war": "War",
    "history": "History",
    "historical": "History",
    "family": "Family",
    "kids": "Family",
    "adventure": "Adventure",
    "music": "Music",
    "musical": "Music",
    "cooking": "Reality",
    "baking": "Reality",
    "reality": "Reality",
}

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "for",
        "with",
        "from",
        "that",
        "this",
        "channel",
        "station",
        "live",
        "tv",
        "show",
        "shows",
        "series",
        "movie",
        "movies",
        "film",
        "films",
        "watch",
        "create",
        "make",
        "build",
        "me",
        "my",
        "all",
        "just",
        "only",
        "some",
        "good",
        "great",
        "best",
        "classic",
        "night",
        "late",
        "marathon",
        "nonstop",
        "double",
        "feature",
        "features",
        "vibe",
        "vibes",
        "like",
        "about",
        "into",
        "playing",
        "stream",
        "shuffle",
        "shuffled",
        "sequential",
        "order",
    }
)


@contextmanager
def _library_connection(settings: Any, db: Any = None) -> Iterator[Optional[sqlite3.Connection]]:
    """Yield a sqlite3.Connection for library lookup without leaking handles."""
    if db is not None and hasattr(db, "connect"):
        with db.connect() as conn:
            conn.row_factory = sqlite3.Row
            yield conn
            return
    data_dir = resolve_data_dir(settings)
    conn = _open_library(data_dir)
    if conn is not None:
        try:
            yield conn
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        return
    try:
        from projectionist.web.jobs import get_job_manager

        jm_db = get_job_manager().db
        if jm_db is not None and hasattr(jm_db, "connect"):
            with jm_db.connect() as jm_conn:
                jm_conn.row_factory = sqlite3.Row
                yield jm_conn
                return
    except Exception:  # noqa: BLE001
        pass
    yield None


def _movie_program_from_row(row: sqlite3.Row) -> Optional[Dict[str, Any]]:
    keys = set(row.keys())
    rating_key = str(row["rating_key"] or "").strip() if "rating_key" in keys else ""
    if not rating_key:
        return None
    duration = _duration_ms(
        row["duration_ms"] if "duration_ms" in keys else None,
        row["runtime_minutes"] if "runtime_minutes" in keys else None,
    )
    if duration < _MIN_DURATION_MS:
        return None
    overview = ""
    for col in ("overview", "summary", "tmdb_overview", "llm_logline"):
        if col in keys and row[col]:
            overview = str(row[col]).strip()
            break
    return {
        "plex_rating_key": rating_key,
        "title": str(row["title"] or "").strip() or "Untitled",
        "show_title": "",
        "season": None,
        "episode": None,
        "year": row["year"] if "year" in keys else None,
        "overview": overview,
        "content_rating": str(row["content_rating"] or "") if "content_rating" in keys else "",
        "media_type": "movie",
        "duration_ms": duration,
    }


def _curated_list_programs(conn: sqlite3.Connection, list_id: str, scope: str) -> List[Dict[str, Any]]:
    if not list_id or not _table_exists(conn, "curated_list_items"):
        return []
    rows = conn.execute(
        """
        SELECT library_item_id, tmdb_id, tvdb_id, media_type, title
        FROM curated_list_items
        WHERE list_id = ?
        ORDER BY position ASC, created_at ASC
        """,
        (list_id,),
    ).fetchall()
    programs: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()
    for item in rows:
        lib_row = None
        if item["library_item_id"] is not None:
            lib_row = conn.execute(
                "SELECT * FROM library_items WHERE id = ? LIMIT 1",
                (int(item["library_item_id"]),),
            ).fetchone()
        if lib_row is None and item["tmdb_id"] is not None:
            lib_row = conn.execute(
                "SELECT * FROM library_items WHERE media_type = ? AND tmdb_id = ? LIMIT 1",
                (str(item["media_type"] or "movie"), int(item["tmdb_id"])),
            ).fetchone()
        if lib_row is None and item["tvdb_id"] is not None:
            lib_row = conn.execute(
                "SELECT * FROM library_items WHERE media_type = ? AND tvdb_id = ? LIMIT 1",
                (str(item["media_type"] or "show"), int(item["tvdb_id"])),
            ).fetchone()
        if lib_row is None:
            continue
        mtype = str(lib_row["media_type"] or "").strip().lower()
        if mtype == "movie" and scope != MediaScope.TV.value:
            prog = _movie_program_from_row(lib_row)
            if prog and prog["plex_rating_key"] not in seen_keys:
                seen_keys.add(prog["plex_rating_key"])
                programs.append(prog)
        elif mtype == "show" and scope != MediaScope.MOVIES.value:
            eps = _episodes_for_show(conn, int(lib_row["id"]), str(lib_row["title"] or ""))
            for ep in eps:
                if ep["plex_rating_key"] not in seen_keys:
                    seen_keys.add(ep["plex_rating_key"])
                    programs.append(ep)
    return programs[:_FILL_CAP]


def _explicit_rating_key_programs(
    conn: sqlite3.Connection,
    rating_keys: Sequence[str],
    scope: str,
) -> List[Dict[str, Any]]:
    programs: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for raw_key in rating_keys:
        key = str(raw_key or "").strip()
        if not key:
            continue
        item = conn.execute(
            "SELECT * FROM library_items WHERE rating_key = ? LIMIT 1",
            (key,),
        ).fetchone()
        if item is not None:
            mtype = str(item["media_type"] or "").strip().lower()
            if mtype == "movie" and scope != MediaScope.TV.value:
                prog = _movie_program_from_row(item)
                if prog and prog["plex_rating_key"] not in seen:
                    seen.add(prog["plex_rating_key"])
                    programs.append(prog)
            elif mtype == "show" and scope != MediaScope.MOVIES.value:
                for ep in _episodes_for_show(conn, int(item["id"]), str(item["title"] or "")):
                    if ep["plex_rating_key"] not in seen:
                        seen.add(ep["plex_rating_key"])
                        programs.append(ep)
            continue
        if _table_exists(conn, "library_episodes"):
            ep = conn.execute(
                "SELECT * FROM library_episodes WHERE rating_key = ? LIMIT 1",
                (key,),
            ).fetchone()
            if ep is not None and scope != MediaScope.MOVIES.value:
                show = _show_by_id(conn, int(ep["show_item_id"])) if ep["show_item_id"] else None
                dur = _duration_ms(
                    ep["duration_ms"] if "duration_ms" in ep.keys() else None,
                    ep["runtime_minutes"] if "runtime_minutes" in ep.keys() else None,
                )
                if dur >= _MIN_DURATION_MS and key not in seen:
                    seen.add(key)
                    programs.append(
                        {
                            "plex_rating_key": key,
                            "title": str(ep["title"] or "Untitled"),
                            "show_title": str(show["title"] or "") if show is not None else "",
                            "season": ep["season_number"],
                            "episode": ep["episode_number"],
                            "year": show["year"] if show is not None and "year" in show.keys() else None,
                            "overview": str(ep["summary"] or "") if "summary" in ep.keys() else "",
                            "content_rating": (
                                str(show["content_rating"] or "")
                                if show is not None and "content_rating" in show.keys()
                                else ""
                            ),
                            "media_type": "episode",
                            "duration_ms": dur,
                        }
                    )
    return programs[:_FILL_CAP]


def _filtered_shows(conn: sqlite3.Connection, recipe: ChannelRecipe) -> List[Dict[str, Any]]:
    """Expand matching TV shows into episodes when scope includes TV."""
    filters = normalize_craft_filters(getattr(recipe, "craft_filters", None))
    rows = conn.execute(
        "SELECT * FROM library_items WHERE media_type = 'show' ORDER BY title"
    ).fetchall()
    matched_shows: List[sqlite3.Row] = []
    wanted_genres = {g.casefold() for g in filters.genres}
    motif_terms = [
        t.casefold()
        for t in re.findall(r"[a-z0-9]+", f"{recipe.motif} {recipe.cluster_tag} {' '.join(filters.themes)}")
        if len(t) >= 3 and t.casefold() not in _STOPWORDS
    ]
    for row in rows:
        keys = set(row.keys())
        if wanted_genres:
            raw_genres = str(row["genres"] or "").casefold() if "genres" in keys else ""
            if not any(g in raw_genres for g in wanted_genres):
                continue
        if filters.decade:
            year = row["year"] if "year" in keys else None
            if year is None:
                continue
            dec = int(str(filters.decade).rstrip("s"))
            if not (dec <= int(year) < dec + 10):
                continue
        if motif_terms:
            hay = " ".join(
                str(row[c] or "")
                for c in ("title", "genres", "keywords", "tmdb_overview", "llm_logline")
                if c in keys
            ).casefold()
            if not any(t in hay for t in motif_terms):
                continue
        matched_shows.append(row)
    programs: List[Dict[str, Any]] = []
    per_show = max(8, _MOOD_SHOW_BUDGET // max(1, min(len(matched_shows), 10)))
    for show in matched_shows[:15]:
        eps = _episodes_for_show(conn, int(show["id"]), str(show["title"] or ""))
        programs.extend(eps[:per_show])
    return programs[:_FILL_CAP]


def resolve_native_programs_for_recipe(
    recipe: ChannelRecipe,
    *,
    settings: Any = None,
    db: Any = None,
) -> List[Dict[str, Any]]:
    """Resolve playable native-schedule programs from local SQLite for ``recipe``."""
    with _library_connection(settings, db=db) as conn:
        if conn is None or not _table_exists(conn, "library_items"):
            return []
        scope = normalize_media_scope(getattr(recipe, "media_scope", None))
        source = str(getattr(recipe, "source", "") or "").strip().lower()

        # 1. Single-show marathon.
        if source == "show":
            show = _find_show(conn, recipe, {})
            if show is not None:
                return _episodes_for_show(conn, int(show["id"]), str(show["title"] or ""))

        # 2. Explicit rating keys (collection children, curator picks, show key).
        if recipe.item_rating_keys:
            explicit = _explicit_rating_key_programs(conn, recipe.item_rating_keys, scope)
            if explicit:
                return explicit

        # 3. Curated Projectionist list or Plex collection.
        if source == "collection" or recipe.collection_id or recipe.collection_title:
            cid = str(recipe.collection_id or "").strip()
            if cid:
                curated = _curated_list_programs(conn, cid, scope)
                if curated:
                    return curated
            col_movies = _collection_movies(conn, recipe)
            if col_movies:
                return col_movies

        # 4. Filtered movies and/or TV shows (motif / taste / craft filters / youth).
        programs: List[Dict[str, Any]] = []
        if scope != MediaScope.TV.value:
            programs.extend(_filtered_movies(conn, recipe))
        if scope != MediaScope.MOVIES.value:
            programs.extend(_filtered_shows(conn, recipe))

        # 5. Broad fallback if a motif/taste had no strict filter match so the channel isn't blank.
        if not programs and scope != MediaScope.TV.value:
            rows = conn.execute(
                """
                SELECT * FROM library_items
                WHERE media_type = 'movie' AND rating_key IS NOT NULL AND rating_key != ''
                ORDER BY COALESCE(vote_average, 0) DESC, id DESC
                LIMIT 40
                """
            ).fetchall()
            for r in rows:
                prog = _movie_program_from_row(r)
                if prog:
                    programs.append(prog)
        return programs[:_FILL_CAP]


def build_native_lineup_body(
    programs: Sequence[Mapping[str, Any]],
    *,
    programming_mode: ProgrammingMode = ProgrammingMode.SHUFFLE,
    max_flex_ms: int = 15 * 60 * 1000,
    start_time_ms: Optional[int] = None,
    seed: Optional[int] = None,
) -> Dict[str, Any]:
    """Convert native library programs into a padded ``LocalLineupClient`` body."""
    ordered = [dict(p) for p in programs if isinstance(p, Mapping) and int(p.get("duration_ms") or 0) > 0]
    if programming_mode == ProgrammingMode.SHUFFLE and len(ordered) > 1:
        rng = random.Random(seed if seed is not None else int(time.time()))
        rng.shuffle(ordered)
    anchor_ms = int(start_time_ms) if start_time_ms else int(time.time() * 1000)
    padded = _items_with_quarter_hour_flex(
        ordered,
        start_time_ms=anchor_ms,
        max_flex_ms=max_flex_ms,
    )
    lineup: List[Dict[str, Any]] = []
    for item in padded:
        if item.get("type") == "flex":
            lineup.append({"type": "flex", "duration": int(item.get("duration_ms") or 0)})
        else:
            lineup.append(
                {
                    "type": "content",
                    "id": str(item.get("program_id") or item.get("plex_rating_key") or ""),
                    "plex_rating_key": str(item.get("plex_rating_key") or ""),
                    "title": str(item.get("title") or ""),
                    "show_title": str(item.get("show_title") or ""),
                    "media_type": str(item.get("media_type") or "movie"),
                    "season": item.get("season"),
                    "episode": item.get("episode"),
                    "year": item.get("year"),
                    "overview": str(item.get("overview") or ""),
                    "content_rating": str(item.get("content_rating") or ""),
                    "duration": int(item.get("duration_ms") or 0),
                }
            )
    return {"type": "manual", "lineup": lineup}


def _parse_description_intent(description: str) -> Dict[str, Any]:
    """Extract genres, decade, media scope, youth flag, mode, and search tokens from plain text."""
    text = str(description or "").strip()
    lower = text.casefold()

    genres: List[str] = []
    for alias, canonical in _GENRE_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower) and canonical not in genres:
            genres.append(canonical)

    decade = ""
    dec_match = re.search(r"\b(?:(19|20)(\d)0s|([5-9]0)s)\b", lower)
    if dec_match:
        if dec_match.group(1) and dec_match.group(2):
            decade = f"{dec_match.group(1)}{dec_match.group(2)}0s"
        elif dec_match.group(3):
            decade = f"19{dec_match.group(3)}s"

    wants_tv = bool(re.search(r"\b(tv|show|shows|series|episode|episodes|sitcom|sitcoms|cooking|baking)\b", lower))
    wants_movies = bool(re.search(r"\b(movie|movies|film|films|cinema|double feature|drive[- ]in)\b", lower))
    if wants_tv and not wants_movies:
        media_scope = MediaScope.TV.value
    elif wants_movies and not wants_tv:
        media_scope = MediaScope.MOVIES.value
    else:
        media_scope = MediaScope.BOTH.value

    youth_safe = bool(re.search(r"\b(family|kids|children|pg|g[- ]rated|all ages|youth)\b", lower))
    sequential = bool(re.search(r"\b(in order|sequential|chronological|marathon|from episode 1)\b", lower))
    programming_mode = ProgrammingMode.SEQUENTIAL.value if sequential else ProgrammingMode.SHUFFLE.value

    tokens = [
        t
        for t in re.findall(r"[a-z0-9]+", lower)
        if len(t) >= 3 and t not in _STOPWORDS and not re.fullmatch(r"(?:19|20)?\d0s", t)
    ]

    return {
        "genres": genres,
        "decade": decade,
        "media_scope": media_scope,
        "youth_safe": youth_safe,
        "programming_mode": programming_mode,
        "tokens": tokens,
    }


def _derive_channel_name(description: str, intent: Mapping[str, Any], matched_titles: Sequence[str]) -> str:
    clean = re.sub(r"^(create|make|build)\s+(me\s+)?(a\s+)?(live\s+)?(channel|station)\s*(for|of|with|about)?\s*", "", description.strip(), flags=re.I).strip(" .!?")
    if clean:
        words = clean.split()
        title = " ".join(words[:6]).strip(" ,.-:")
        if len(title) >= 3:
            return title[:44].title() if title.islower() else title[:44]
    parts: List[str] = []
    if intent.get("decade"):
        parts.append(str(intent["decade"]))
    if intent.get("genres"):
        parts.append(str(intent["genres"][0]))
    if parts:
        return (" ".join(parts) + " Channel")[:44]
    if matched_titles:
        return f"{matched_titles[0]} Channel"[:44]
    return "Curated Channel"


def _score_library_row(
    row: sqlite3.Row,
    *,
    description_lower: str,
    intent: Mapping[str, Any],
) -> float:
    keys = set(row.keys())
    title = str(row["title"] or "").strip()
    title_lower = title.casefold()
    genres_text = str(row["genres"] or "").casefold() if "genres" in keys else ""
    keywords_text = str(row["keywords"] or "").casefold() if "keywords" in keys else ""
    cast_text = str(row["cast"] or "").casefold() if "cast" in keys else ""
    directors_text = str(row["directors"] or "").casefold() if "directors" in keys else ""
    overview_text = " ".join(
        str(row[c] or "")
        for c in ("tmdb_overview", "llm_logline", "collection_name", "tagline")
        if c in keys
    ).casefold()

    score = 0.0
    # Direct title mention in the user's description is a strong signal.
    if len(title_lower) >= 4 and re.search(rf"\b{re.escape(title_lower)}\b", description_lower):
        score += 12.0

    # Genre match.
    wanted_genres = list(intent.get("genres") or [])
    genre_hits = sum(1 for g in wanted_genres if g.casefold() in genres_text)
    if wanted_genres:
        if genre_hits:
            score += 4.0 * genre_hits
        else:
            score -= 2.0

    # Decade match.
    decade = str(intent.get("decade") or "")
    if decade:
        year = row["year"] if "year" in keys else None
        if year is not None:
            dec = int(decade.rstrip("s"))
            if dec <= int(year) < dec + 10:
                score += 4.0
            else:
                score -= 3.0

    # Token matches across title, cast, director, keywords, and synopsis.
    for tok in intent.get("tokens") or []:
        if tok in title_lower:
            score += 3.0
        elif tok in directors_text or tok in cast_text:
            score += 2.5
        elif tok in keywords_text:
            score += 2.0
        elif tok in overview_text:
            score += 1.0

    # Youth-safe filter.
    if intent.get("youth_safe"):
        cr = str(row["content_rating"] or "").strip().upper() if "content_rating" in keys else ""
        if cr in {"R", "NC-17", "TV-MA", "X"}:
            return -100.0
        if cr in {"G", "PG", "TV-Y", "TV-Y7", "TV-G", "TV-PG"}:
            score += 1.5

    return score


def propose_channel_from_description(
    db: Any,
    settings: Any,
    description: str,
    *,
    preferred_name: str = "",
    channel_number: int = 0,
    programming_mode: str = "",
    media_scope: str = "",
) -> Dict[str, Any]:
    """Curate a real library lineup from a plain-text channel description."""
    text = str(description or "").strip()
    if not text:
        raise ValueError("Please describe the channel you want to create.")

    intent = _parse_description_intent(text)
    scope = normalize_media_scope(media_scope or intent["media_scope"])
    mode = normalize_programming_mode(
        programming_mode or intent["programming_mode"],
        default=ProgrammingMode.SHUFFLE,
    )

    with _library_connection(settings, db=db) as conn:
        if conn is None:
            raise ValueError("Library database is not available.")
        if not _table_exists(conn, "library_items"):
            raise ValueError("Library has not been indexed yet.")
        if scope == MediaScope.MOVIES.value:
            rows = conn.execute(
                "SELECT * FROM library_items WHERE media_type = 'movie' AND rating_key IS NOT NULL AND rating_key != ''"
            ).fetchall()
        elif scope == MediaScope.TV.value:
            rows = conn.execute(
                "SELECT * FROM library_items WHERE media_type = 'show' AND rating_key IS NOT NULL AND rating_key != ''"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM library_items WHERE media_type IN ('movie', 'show') AND rating_key IS NOT NULL AND rating_key != ''"
            ).fetchall()

        desc_lower = text.casefold()
        scored: List[Tuple[float, sqlite3.Row]] = []
        for row in rows:
            sc = _score_library_row(row, description_lower=desc_lower, intent=intent)
            if sc > 0:
                scored.append((sc, row))
        scored.sort(
            key=lambda pair: (
                pair[0],
                float(pair[1]["vote_average"] or 0.0) if "vote_average" in pair[1].keys() else 0.0,
            ),
            reverse=True,
        )

        # Keep top matched library items (movies + shows expanded to episodes).
        top_items = [row for _, row in scored[:40]]
        programs: List[Dict[str, Any]] = []
        matched_titles: List[str] = []
        rating_keys: List[str] = []
        seen_keys: Set[str] = set()
        shows_used = [r for r in top_items if str(r["media_type"] or "").lower() == "show"]
        per_show_cap = max(6, 60 // max(1, len(shows_used))) if shows_used else 0

        for row in top_items:
            mtype = str(row["media_type"] or "").lower()
            title = str(row["title"] or "").strip()
            rk = str(row["rating_key"] or "").strip()
            if mtype == "movie":
                prog = _movie_program_from_row(row)
                if prog and prog["plex_rating_key"] not in seen_keys:
                    seen_keys.add(prog["plex_rating_key"])
                    programs.append(prog)
                    if title and title not in matched_titles:
                        matched_titles.append(title)
                    if rk:
                        rating_keys.append(rk)
            elif mtype == "show":
                eps = _episodes_for_show(conn, int(row["id"]), title)
                added_for_show = 0
                for ep in eps[:per_show_cap]:
                    if ep["plex_rating_key"] not in seen_keys:
                        seen_keys.add(ep["plex_rating_key"])
                        programs.append(ep)
                        added_for_show += 1
                if added_for_show > 0:
                    if title and title not in matched_titles:
                        matched_titles.append(title)
                    if rk:
                        rating_keys.append(rk)

        client = LocalLineupClient(settings)
        existing = client.list_channels()
        used_numbers = {int(c.get("number") or 0) for c in existing if c.get("number") is not None}
        number = int(channel_number or 0)
        if number <= 0 or number in used_numbers:
            base = int(getattr(getattr(settings, "tunarr", None), "channel_number_base", 100) or 100)
            cand = base
            while cand in used_numbers:
                cand += 1
            number = cand

        name = str(preferred_name or "").strip() or _derive_channel_name(text, intent, matched_titles)
        craft_filters = normalize_craft_filters(
            {
                "genres": intent["genres"],
                "decade": intent["decade"],
                "theme": text[:120],
            }
        ).to_dict()
        recipe = ChannelRecipe(
            name=name[:48],
            number=number,
            source="curator",
            programming_mode=mode,
            media_scope=scope,
            summary=text[:180],
            craft_filters=craft_filters,
            youth_safe=bool(intent["youth_safe"]),
            item_hints=tuple(matched_titles[:24]),
            item_rating_keys=tuple(rating_keys[:60]),
        )
        return {
            "ok": True,
            "preview": True,
            "name": recipe.name,
            "number": recipe.number,
            "description": text,
            "media_scope": scope,
            "programming_mode": mode.value,
            "youth_safe": bool(intent["youth_safe"]),
            "craft_filters": craft_filters,
            "matched_count": len(matched_titles),
            "program_count": len(programs),
            "sample_titles": matched_titles[:12],
            "programs": programs,
            "recipe": recipe,
        }


def create_channel_from_description(
    db: Any,
    settings: Any,
    description: str,
    *,
    name: str = "",
    channel_number: int = 0,
    programming_mode: str = "",
    media_scope: str = "",
) -> Dict[str, Any]:
    """Create and publish a live channel directly into ``live_lineup.json`` from plain text."""
    from projectionist.live_channels.guide_cache import invalidate_live_guide_cache
    from projectionist.live_channels.publish import set_station_meta
    from projectionist.live_channels.status_cache import CRAFT_CACHE, invalidate_live_status_cache

    proposal = propose_channel_from_description(
        db,
        settings,
        description,
        preferred_name=name,
        channel_number=channel_number,
        programming_mode=programming_mode,
        media_scope=media_scope,
    )
    programs: List[Dict[str, Any]] = list(proposal["programs"])
    recipe: ChannelRecipe = proposal["recipe"]
    if not programs:
        return {
            "ok": False,
            "error": (
                "No playable titles in your library matched that description. "
                "Try broadening the genre, decade, or title names."
            ),
            "name": recipe.name,
            "number": recipe.number,
            "matched_count": 0,
            "program_count": 0,
            "sample_titles": [],
        }

    client = LocalLineupClient(settings)
    created = client.create_channel(
        {
            "name": recipe.name,
            "number": recipe.number,
            "guideFlexTitle": f"{recipe.name} · Up next",
        }
    )
    channel_id = str(created.get("id") or "")
    body = build_native_lineup_body(
        programs,
        programming_mode=recipe.programming_mode,
        max_flex_ms=pad_flex_max_ms(settings),
    )
    client.set_channel_programming(channel_id, body)

    if settings is not None:
        set_station_meta(
            settings,
            channel_id,
            media_scope=recipe.media_scope,
            programming_mode=recipe.programming_mode.value,
            source="curator",
            craft_filters=recipe.craft_filters,
            youth_safe=bool(recipe.youth_safe),
            item_rating_keys=list(recipe.item_rating_keys),
            item_hints=list(recipe.item_hints),
        )

    invalidate_live_guide_cache()
    invalidate_live_status_cache()
    CRAFT_CACHE.invalidate()

    return {
        "ok": True,
        "preview": False,
        "channel_id": channel_id,
        "name": recipe.name,
        "number": int(created.get("number") or recipe.number),
        "media_scope": recipe.media_scope,
        "programming_mode": recipe.programming_mode.value,
        "matched_count": int(proposal["matched_count"]),
        "program_count": len(programs),
        "titles": list(proposal["sample_titles"]),
        "sample_titles": list(proposal["sample_titles"]),
        "count_published": 1,
        "count_content_filled": 1,
        "lineup_programs": len(programs),
        "note": (
            f"Created channel {created.get('number') or recipe.number} “{recipe.name}” "
            f"with {len(programs)} scheduled program(s) from {proposal['matched_count']} library title(s)."
        ),
    }
