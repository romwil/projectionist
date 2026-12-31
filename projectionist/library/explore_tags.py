"""Explore tag pages: mood, genre, decade, studio, and person tag queries.

Reuses ``projectionist.library.query`` (``LibraryFilters``, ``_build_where``,
``_order_for_filters``, ``_fetch_rows``, ``row_to_query_item``) so filtering,
sorting, pagination, and Youth rating gates share one SQL path.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from projectionist.library.db import Database
from projectionist.library.query import (
    LibraryFilters,
    SortField,
    _build_where,
    _fetch_rows,
    _order_for_filters,
    row_to_query_item,
    unseen_sql_for_user,
)

VALID_TAG_KINDS: Tuple[str, ...] = ("mood", "genre", "decade", "studio", "person")

VALID_TYPE_MAP: Dict[str, Optional[str]] = {
    "all": None,
    "movie": "movie",
    "movies": "movie",
    "show": "show",
    "shows": "show",
}

SORT_FIELD_MAP: Dict[str, SortField] = {
    "popular": "popular",
    "rating": "vote_average",
    "year": "year",
    "runtime": "runtime_minutes",
    "added": "added_at",
    "title": "title",
}

DEFAULT_TAG_PAGE_LIMIT = 28
MAX_TAG_PAGE_LIMIT = 100
UNDER_100_MINUTES = 100
MAX_NEARBY_TAGS = 8

_DECADE_RE = re.compile(r"^(\d{4})s$")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


class ExploreTagValidationError(ValueError):
    """Invalid tag kind or query parameter (maps to HTTP 400)."""


class ExploreTagNotFoundError(LookupError):
    """Unknown or empty tag slug (maps to HTTP 404)."""


@dataclass(frozen=True)
class CuratedMood:
    slug: str
    title: str
    description: str
    genres: Tuple[str, ...]
    terms: Tuple[str, ...]
    related: Tuple[str, ...]
    runtime_max: Optional[int] = None
    vote_min: Optional[float] = None
    year_to: Optional[int] = None


CURATED_MOODS: Tuple[CuratedMood, ...] = (
    CuratedMood(
        slug="rainy-day-comfort",
        title="Rainy-day comfort",
        description=(
            "Warm rooms, low stakes, and films that feel like a blanket over the sofa. "
            "Hand-picked from your library for nights when the weather does the pacing."
        ),
        genres=("Comedy", "Family", "Romance", "Animation", "Drama"),
        terms=("cozy", "comfort", "friendship", "heartwarming", "family", "warm", "home", "slice of life"),
        related=("sunday-matinee", "snowed-in", "cozy-mysteries", "smart-and-funny", "warm-nostalgia"),
    ),
    CuratedMood(
        slug="sunday-matinee",
        title="Sunday matinee",
        description=(
            "Easy-going adventures, classic craft, and crowd-pleasers built for a quiet afternoon."
        ),
        genres=("Adventure", "Comedy", "Family", "Fantasy"),
        terms=("adventure", "journey", "classic", "heist", "caper", "matinee"),
        related=("rainy-day-comfort", "two-hour-escapes", "warm-nostalgia", "smart-and-funny"),
    ),
    CuratedMood(
        slug="snowed-in",
        title="Snowed in",
        description=(
            "Atmospheric worlds, cozy interiors, and absorbing stories made for staying inside."
        ),
        genres=("Drama", "Mystery", "Fantasy", "Adventure"),
        terms=("winter", "snow", "cabin", "isolation", "mystery", "fireplace", "cozy"),
        related=("rainy-day-comfort", "quiet-masterpieces", "slow-burn", "cozy-mysteries"),
    ),
    CuratedMood(
        slug="late-night-thrill",
        title="Late-night thrill",
        description=(
            "Taut mysteries, sharp turns, and nocturnal stories that keep you awake past midnight."
        ),
        genres=("Thriller", "Crime", "Mystery", "Horror", "Science Fiction"),
        terms=("thriller", "suspense", "nocturnal", "noir", "chase", "heist", "twist", "conspiracy"),
        related=("slow-burn", "cozy-mysteries", "two-hour-escapes", "quiet-masterpieces"),
    ),
    CuratedMood(
        slug="two-hour-escapes",
        title="Two-hour escapes",
        description=(
            "Complete, self-contained worlds you can step into and finish in a single evening."
        ),
        genres=("Adventure", "Science Fiction", "Fantasy", "Comedy", "Action"),
        terms=("escape", "travel", "world", "expedition", "magic", "heist"),
        related=("sunday-matinee", "rainy-day-comfort", "smart-and-funny", "late-night-thrill"),
        runtime_max=125,
    ),
    CuratedMood(
        slug="quiet-masterpieces",
        title="Quiet masterpieces",
        description=(
            "Unrushed, deeply felt cinema that lingers long after the credits roll."
        ),
        genres=("Drama", "Romance", "Documentary", "History"),
        terms=("contemplative", "character study", "memory", "grief", "quiet", "poetic", "intimate"),
        related=("slow-burn", "rainy-day-comfort", "snowed-in", "warm-nostalgia"),
        vote_min=7.2,
    ),
    CuratedMood(
        slug="cozy-mysteries",
        title="Cozy mysteries",
        description=(
            "Clever puzzles, warm sleuths, and intrigue without the bleak edges."
        ),
        genres=("Mystery", "Crime", "Comedy"),
        terms=("detective", "whodunit", "puzzle", "sleuth", "clues", "murder mystery"),
        related=("rainy-day-comfort", "late-night-thrill", "smart-and-funny", "snowed-in"),
    ),
    CuratedMood(
        slug="smart-and-funny",
        title="Smart and funny",
        description=(
            "Sharp dialogue, generous wit, and comedies that reward paying attention."
        ),
        genres=("Comedy", "Romance"),
        terms=("satire", "wit", "banter", "ensemble", "clever", "dark comedy", "screwball"),
        related=("rainy-day-comfort", "sunday-matinee", "cozy-mysteries", "two-hour-escapes"),
    ),
    CuratedMood(
        slug="warm-nostalgia",
        title="Warm nostalgia",
        description=(
            "Familiar textures, coming-of-age stories, and classics worth revisiting."
        ),
        genres=("Drama", "Comedy", "Family", "Adventure"),
        terms=("coming of age", "nostalgia", "childhood", "summer", "hometown", "reunion"),
        related=("rainy-day-comfort", "sunday-matinee", "quiet-masterpieces", "snowed-in"),
    ),
    CuratedMood(
        slug="slow-burn",
        title="Slow burn",
        description=(
            "Patient tension and layered storytelling that earns every turn."
        ),
        genres=("Drama", "Thriller", "Mystery", "Science Fiction"),
        terms=("slow burn", "tension", "atmosphere", "paranoia", "investigation", "obsession"),
        related=("late-night-thrill", "quiet-masterpieces", "snowed-in", "cozy-mysteries"),
    ),
)

CURATED_MOODS_BY_SLUG: Dict[str, CuratedMood] = {m.slug: m for m in CURATED_MOODS}

_GENRE_DESCRIPTIONS: Dict[str, str] = {
    "action": "High-momentum set pieces, kinetic craft, and stories built to keep the room moving.",
    "adventure": "Expansive journeys, bold detours, and quests pulled straight from your collection.",
    "animation": "Hand-crafted worlds, expressive framing, and stories that play across every age.",
    "comedy": "Sharp timing, warm ensembles, and reliable laughs ready whenever the room needs air.",
    "crime": "Heists, investigations, and character-driven underworlds from across your shelves.",
    "documentary": "Real-world curiosity, vivid portraits, and non-fiction stories worth an evening.",
    "drama": "Character-led cinema and series anchored by performance, stakes, and staying power.",
    "family": "Shared-couch favorites with enough craft to hold every seat in the room.",
    "fantasy": "Invented realms, folklore, and mythic adventures curated from your library.",
    "history": "Period craft and turning-point stories grounded in real eras.",
    "horror": "Atmospheric chills, midnight tension, and genre craft for lights-down nights.",
    "music": "Rhythm-driven stories, concert films, and portraits of sound in motion.",
    "mystery": "Clues, red herrings, and slow-unfolding puzzles to lean into tonight.",
    "romance": "Chemistry, yearning, and human connection across every era in your collection.",
    "science-fiction": "Big ideas, speculative futures, and strange horizons drawn from your library.",
    "sci-fi": "Big ideas, speculative futures, and strange horizons drawn from your library.",
    "thriller": "Taut pacing, tight corners, and suspense that earns your full attention.",
    "war": "Human-scale stories and historical epics shaped by conflict and endurance.",
    "western": "Open landscapes, terse standoffs, and frontier storytelling across decades.",
}

_GENRE_SLUG_ALIASES: Dict[str, Tuple[str, ...]] = {
    "sci-fi": ("science-fiction", "sci-fi", "sci-fi-and-fantasy"),
    "science-fiction": ("science-fiction", "sci-fi"),
}


def slugify_tag(value: str) -> str:
    """Normalize a tag label into a URL-safe lowercase hyphenated slug."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    decomposed = unicodedata.normalize("NFKD", raw)
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    ascii_text = ascii_text.replace("&", " and ")
    return _NON_ALNUM_RE.sub("-", ascii_text).strip("-")


def _parse_json_strings(raw: Any) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(v).strip() for v in raw if str(v).strip()]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [str(v).strip() for v in parsed if str(v).strip()]
    return []


def _youth_where_fragment(
    youth_max_content_rating: Optional[str],
    *,
    db: Any = None,
    member_id: str = "",
    column: str = "content_rating",
    key_column: str = "rating_key",
) -> Tuple[str, List[Any]]:
    if not youth_max_content_rating:
        return "1=1", []
    from projectionist.youth.grants import youth_rating_sql

    return youth_rating_sql(
        db,
        max_rating=youth_max_content_rating,
        member_id=member_id,
        column=column,
        key_column=key_column,
    )


def _format_count_phrase(counts: Mapping[str, int]) -> str:
    movies = int(counts.get("movie") or 0)
    shows = int(counts.get("show") or 0)
    total = int(counts.get("all") or 0)
    if movies and shows:
        return f"{movies} {'film' if movies == 1 else 'films'} and {shows} {'series' if shows == 1 else 'series'}"
    if movies:
        return f"{movies} {'film' if movies == 1 else 'films'}"
    if shows:
        return f"{shows} {'series' if shows == 1 else 'series'}"
    return f"{total} {'title' if total == 1 else 'titles'}"


def _build_curator_description(
    kind: str,
    slug: str,
    title: str,
    counts: Mapping[str, int],
    *,
    curated: Optional[CuratedMood] = None,
) -> str:
    if curated is not None:
        return curated.description
    phrase = _format_count_phrase(counts)
    if kind == "genre":
        known = _GENRE_DESCRIPTIONS.get(slug)
        if known:
            return known
        return f"Everything shelved under {title} in your library — {phrase} ready to explore."
    if kind == "decade":
        return f"Cinema and television from the {title}, bringing together {phrase} across your collection."
    if kind == "studio":
        return f"Titles produced or aired by {title} in your library — {phrase} in one place."
    if kind == "person":
        return f"Work featuring or directed by {title} across your library — {phrase} to browse."
    return f"Titles in your library shaped by {title} — {phrase} tuned to this mood."


def _compute_tag_counts(
    db: Database,
    base_filters: LibraryFilters,
    *,
    user_id: Optional[str],
) -> Dict[str, int]:
    where_sql, where_params = _build_where(base_filters, db)
    unseen_sql, unseen_params = unseen_sql_for_user(user_id)
    sql = (
        "SELECT "
        "COUNT(*) AS all_count, "
        "COALESCE(SUM(CASE WHEN media_type = 'movie' THEN 1 ELSE 0 END), 0) AS movie_count, "
        "COALESCE(SUM(CASE WHEN media_type = 'show' THEN 1 ELSE 0 END), 0) AS show_count, "
        f"COALESCE(SUM(CASE WHEN runtime_minutes IS NOT NULL AND runtime_minutes > 0 AND runtime_minutes <= {UNDER_100_MINUTES} THEN 1 ELSE 0 END), 0) AS under_100_count, "
        f"COALESCE(SUM(CASE WHEN {unseen_sql} THEN 1 ELSE 0 END), 0) AS unseen_count "
        f"FROM library_items WHERE {where_sql}"
    )
    with db.connect() as conn:
        row = conn.execute(sql, [*unseen_params, *where_params]).fetchone()
    if row is None:
        return {"all": 0, "movie": 0, "show": 0, "under_100": 0, "unseen": 0}
    return {
        "all": int(row["all_count"] or 0),
        "movie": int(row["movie_count"] or 0),
        "show": int(row["show_count"] or 0),
        "under_100": int(row["under_100_count"] or 0),
        "unseen": int(row["unseen_count"] or 0),
    }


def _collect_genre_index(
    db: Database,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> Dict[str, Tuple[str, int]]:
    """Return slug -> (display_title, count) for genres in the Youth-filtered library."""
    youth_sql, youth_params = _youth_where_fragment(
        youth_max_content_rating, db=db, member_id=youth_member_id
    )
    counts_by_slug: Dict[str, int] = {}
    label_by_slug: Dict[str, str] = {}
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT id, genres FROM library_items WHERE {youth_sql}",
            youth_params,
        ).fetchall()
    for row in rows:
        seen_in_item: set[str] = set()
        for genre in _parse_json_strings(row["genres"]):
            slug = slugify_tag(genre)
            if not slug or slug in seen_in_item:
                continue
            seen_in_item.add(slug)
            counts_by_slug[slug] = counts_by_slug.get(slug, 0) + 1
            label_by_slug.setdefault(slug, genre)
    return {slug: (label_by_slug[slug], count) for slug, count in counts_by_slug.items()}


def _collect_decade_index(
    db: Database,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> Dict[str, Tuple[str, int, int]]:
    """Return slug -> (label, start_year, count) for decades in the Youth-filtered library."""
    youth_sql, youth_params = _youth_where_fragment(
        youth_max_content_rating, db=db, member_id=youth_member_id
    )
    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT (year / 10) * 10 AS decade_start, COUNT(*) AS cnt
            FROM library_items
            WHERE year IS NOT NULL AND year >= 1900 AND {youth_sql}
            GROUP BY decade_start
            ORDER BY decade_start DESC
            """,
            youth_params,
        ).fetchall()
    result: Dict[str, Tuple[str, int, int]] = {}
    for row in rows:
        start = int(row["decade_start"])
        label = f"{start}s"
        result[label] = (label, start, int(row["cnt"] or 0))
    return result


def _collect_studio_index(
    db: Database,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> Dict[str, Tuple[str, int]]:
    """Return slug -> (display_title, count) across production_companies & networks."""
    youth_sql, youth_params = _youth_where_fragment(
        youth_max_content_rating, db=db, member_id=youth_member_id
    )
    counts_by_slug: Dict[str, int] = {}
    label_by_slug: Dict[str, str] = {}
    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT production_companies, networks FROM library_items WHERE {youth_sql}",
            youth_params,
        ).fetchall()
    for row in rows:
        seen_in_item: set[str] = set()
        for studio in (
            _parse_json_strings(row["production_companies"])
            + _parse_json_strings(row["networks"])
        ):
            slug = slugify_tag(studio)
            if not slug or slug in seen_in_item:
                continue
            seen_in_item.add(slug)
            counts_by_slug[slug] = counts_by_slug.get(slug, 0) + 1
            label_by_slug.setdefault(slug, studio)
    return {slug: (label_by_slug[slug], count) for slug, count in counts_by_slug.items()}


def _collect_person_index(
    db: Database,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> Tuple[Dict[str, Tuple[str, int, Optional[int]]], Dict[int, str]]:
    """Return (slug -> (name, count, tmdb_person_id), tmdb_id -> slug) within Youth gate."""
    youth_sql, youth_params = _youth_where_fragment(
        youth_max_content_rating, db=db, member_id=youth_member_id
    )
    join_sql, join_params = _youth_where_fragment(
        youth_max_content_rating,
        db=db,
        member_id=youth_member_id,
        column="li.content_rating",
        key_column="li.rating_key",
    )
    item_sets: Dict[str, set[int]] = {}
    label_by_slug: Dict[str, str] = {}
    tmdb_by_slug: Dict[str, Optional[int]] = {}
    slug_by_tmdb: Dict[int, str] = {}

    with db.connect() as conn:
        rows = conn.execute(
            f'SELECT id, directors, "cast" FROM library_items WHERE {youth_sql}',
            youth_params,
        ).fetchall()
        for row in rows:
            item_id = int(row["id"])
            for name in _parse_json_strings(row["directors"]) + _parse_json_strings(row["cast"]):
                slug = slugify_tag(name)
                if not slug:
                    continue
                item_sets.setdefault(slug, set()).add(item_id)
                label_by_slug.setdefault(slug, name)

        credit_rows = conn.execute(
            f"""
            SELECT c.item_id, p.name, p.tmdb_person_id
            FROM credits c
            JOIN people p ON p.id = c.person_id
            JOIN library_items li ON li.id = c.item_id
            WHERE {join_sql}
            """,
            join_params,
        ).fetchall()
        for row in credit_rows:
            name = str(row["name"] or "").strip()
            slug = slugify_tag(name)
            if not slug:
                continue
            item_sets.setdefault(slug, set()).add(int(row["item_id"]))
            label_by_slug.setdefault(slug, name)
            tmdb_id = int(row["tmdb_person_id"]) if row["tmdb_person_id"] is not None else None
            if tmdb_id is not None:
                tmdb_by_slug.setdefault(slug, tmdb_id)
                slug_by_tmdb.setdefault(tmdb_id, slug)

    result = {
        slug: (label_by_slug[slug], len(ids), tmdb_by_slug.get(slug))
        for slug, ids in item_sets.items()
    }
    return result, slug_by_tmdb


def _collect_mood_facet_index(
    db: Database,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> Dict[str, Tuple[str, int]]:
    """Return slug -> (display_title, count) for motif/theme/keyword facets in Youth scope."""
    youth_sql, youth_params = _youth_where_fragment(
        youth_max_content_rating,
        db=db,
        member_id=youth_member_id,
        column="li.content_rating",
        key_column="li.rating_key",
    )
    item_sets: Dict[str, set[int]] = {}
    label_by_slug: Dict[str, str] = {}

    with db.connect() as conn:
        facet_rows = conn.execute(
            f"""
            SELECT f.item_id, f.facet_value
            FROM library_facets f
            JOIN library_items li ON li.id = f.item_id
            WHERE f.facet_type IN ('motif', 'theme', 'keyword')
              AND {youth_sql}
            """,
            youth_params,
        ).fetchall()
        for row in facet_rows:
            val = str(row["facet_value"] or "").strip()
            slug = slugify_tag(val)
            if not slug:
                continue
            item_sets.setdefault(slug, set()).add(int(row["item_id"]))
            label_by_slug.setdefault(slug, val)

        kw_rows = conn.execute(
            f"SELECT id, keywords FROM library_items WHERE {youth_sql}",
            youth_params,
        ).fetchall()
        for row in kw_rows:
            item_id = int(row["id"])
            for kw in _parse_json_strings(row["keywords"]):
                slug = slugify_tag(kw)
                if not slug:
                    continue
                item_sets.setdefault(slug, set()).add(item_id)
                label_by_slug.setdefault(slug, kw)

    return {
        slug: (label_by_slug[slug], len(ids))
        for slug, ids in item_sets.items()
    }


def _curated_mood_filters(
    mood: CuratedMood,
    *,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> LibraryFilters:
    return LibraryFilters(
        mood_genres=list(mood.genres),
        mood_terms=list(mood.terms),
        runtime_max=mood.runtime_max,
        vote_min=mood.vote_min,
        year_to=mood.year_to,
        youth_max_content_rating=youth_max_content_rating,
        youth_member_id=youth_member_id,
    )


def _format_facet_title(raw: str) -> str:
    text = str(raw or "").strip().replace("-", " ")
    if not text:
        return ""
    if text == text.lower():
        return text[:1].upper() + text[1:]
    return text


def _build_nearby_moods(
    db: Database,
    current_slug: str,
    *,
    curated: Optional[CuratedMood],
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> List[Dict[str, Any]]:
    nearby: List[Dict[str, Any]] = []
    seen: set[str] = {current_slug}

    candidate_slugs: List[str] = []
    if curated is not None:
        candidate_slugs.extend(curated.related)
    for m in CURATED_MOODS:
        if m.slug not in candidate_slugs and m.slug != current_slug:
            candidate_slugs.append(m.slug)

    for cand_slug in candidate_slugs:
        if len(nearby) >= MAX_NEARBY_TAGS:
            break
        if cand_slug in seen:
            continue
        mood = CURATED_MOODS_BY_SLUG.get(cand_slug)
        if mood is None:
            continue
        filters = _curated_mood_filters(
            mood,
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        where_sql, where_params = _build_where(filters, db)
        with db.connect() as conn:
            cnt = int(
                conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM library_items WHERE {where_sql}",
                    where_params,
                ).fetchone()["cnt"]
                or 0
            )
        if cnt > 0:
            seen.add(cand_slug)
            nearby.append(
                {
                    "kind": "mood",
                    "slug": mood.slug,
                    "title": mood.title,
                    "count": cnt,
                }
            )

    if len(nearby) < MAX_NEARBY_TAGS:
        facet_index = _collect_mood_facet_index(db, youth_max_content_rating, youth_member_id)
        ranked_facets = sorted(
            facet_index.items(),
            key=lambda kv: (-kv[1][1], kv[1][0].lower()),
        )
        for f_slug, (f_label, cnt) in ranked_facets:
            if len(nearby) >= MAX_NEARBY_TAGS:
                break
            if f_slug in seen or cnt <= 0:
                continue
            seen.add(f_slug)
            nearby.append(
                {
                    "kind": "mood",
                    "slug": f_slug,
                    "title": _format_facet_title(f_label),
                    "count": cnt,
                }
            )

    return nearby


def _build_nearby_genres(
    genre_index: Mapping[str, Tuple[str, int]],
    current_slug: str,
) -> List[Dict[str, Any]]:
    ranked = sorted(
        (
            (slug, label, cnt)
            for slug, (label, cnt) in genre_index.items()
            if slug != current_slug and cnt > 0
        ),
        key=lambda row: (-row[2], row[1].lower()),
    )
    return [
        {"kind": "genre", "slug": slug, "title": label, "count": cnt}
        for slug, label, cnt in ranked[:MAX_NEARBY_TAGS]
    ]


def _build_nearby_decades(
    decade_index: Mapping[str, Tuple[str, int, int]],
    current_start: int,
) -> List[Dict[str, Any]]:
    ordered = sorted(
        (
            (slug, label, start, cnt)
            for slug, (label, start, cnt) in decade_index.items()
            if start != current_start and cnt > 0
        ),
        key=lambda row: (abs(row[2] - current_start), -row[2]),
    )
    return [
        {"kind": "decade", "slug": slug, "title": label, "count": cnt}
        for slug, label, _start, cnt in ordered[:MAX_NEARBY_TAGS]
    ]


def _build_nearby_studios(
    studio_index: Mapping[str, Tuple[str, int]],
    current_slug: str,
) -> List[Dict[str, Any]]:
    ranked = sorted(
        (
            (slug, label, cnt)
            for slug, (label, cnt) in studio_index.items()
            if slug != current_slug and cnt > 0
        ),
        key=lambda row: (-row[2], row[1].lower()),
    )
    return [
        {"kind": "studio", "slug": slug, "title": label, "count": cnt}
        for slug, label, cnt in ranked[:MAX_NEARBY_TAGS]
    ]


def _build_nearby_people(
    person_index: Mapping[str, Tuple[str, int, Optional[int]]],
    current_slug: str,
) -> List[Dict[str, Any]]:
    ranked = sorted(
        (
            (slug, name, cnt)
            for slug, (name, cnt, _tmdb_id) in person_index.items()
            if slug != current_slug and cnt > 0
        ),
        key=lambda row: (-row[2], row[1].lower()),
    )
    return [
        {"kind": "person", "slug": slug, "title": name, "count": cnt}
        for slug, name, cnt in ranked[:MAX_NEARBY_TAGS]
    ]


def _resolve_tag(
    db: Database,
    kind: str,
    raw_slug: str,
    *,
    youth_max_content_rating: Optional[str],
    youth_member_id: str = "",
) -> Tuple[str, str, LibraryFilters, Optional[CuratedMood], List[Dict[str, Any]]]:
    """Resolve ``(kind, slug)`` to ``(canonical_slug, title, base_filters, curated, nearby)``."""
    slug = slugify_tag(raw_slug)
    if not slug:
        raise ExploreTagValidationError("Tag slug must not be empty.")

    if kind == "mood":
        curated = CURATED_MOODS_BY_SLUG.get(slug)
        if curated is not None:
            base = _curated_mood_filters(
                curated,
                youth_max_content_rating=youth_max_content_rating,
                youth_member_id=youth_member_id,
            )
            nearby = _build_nearby_moods(
                db,
                curated.slug,
                curated=curated,
                youth_max_content_rating=youth_max_content_rating,
                youth_member_id=youth_member_id,
            )
            return curated.slug, curated.title, base, curated, nearby

        facet_index = _collect_mood_facet_index(db, youth_max_content_rating, youth_member_id)
        hit = facet_index.get(slug)
        if hit is None:
            raise ExploreTagNotFoundError(f"Unknown mood tag: {slug}")
        facet_label, _count = hit
        base = LibraryFilters(
            mood_terms=[facet_label],
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        nearby = _build_nearby_moods(
            db,
            slug,
            curated=None,
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        return slug, _format_facet_title(facet_label), base, None, nearby

    if kind == "genre":
        genre_index = _collect_genre_index(db, youth_max_content_rating, youth_member_id)
        matched_slug = slug if slug in genre_index else None
        if matched_slug is None:
            for alias in _GENRE_SLUG_ALIASES.get(slug, ()):
                if alias in genre_index:
                    matched_slug = alias
                    break
        if matched_slug is None:
            raise ExploreTagNotFoundError(f"Unknown genre tag: {slug}")
        genre_label, _count = genre_index[matched_slug]
        base = LibraryFilters(
            genres=[genre_label],
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        nearby = _build_nearby_genres(genre_index, matched_slug)
        return matched_slug, genre_label, base, None, nearby

    if kind == "decade":
        match = _DECADE_RE.match(slug)
        if not match:
            raise ExploreTagNotFoundError(f"Invalid decade tag: {slug}")
        start = int(match.group(1))
        if start < 1900 or start > 2090 or start % 10 != 0:
            raise ExploreTagNotFoundError(f"Invalid decade tag: {slug}")
        decade_index = _collect_decade_index(db, youth_max_content_rating, youth_member_id)
        if slug not in decade_index:
            raise ExploreTagNotFoundError(f"No titles found for decade: {slug}")
        label, _s, _cnt = decade_index[slug]
        base = LibraryFilters(
            year_from=start,
            year_to=start + 9,
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        nearby = _build_nearby_decades(decade_index, start)
        return slug, label, base, None, nearby

    if kind == "studio":
        studio_index = _collect_studio_index(db, youth_max_content_rating, youth_member_id)
        hit = studio_index.get(slug)
        if hit is None:
            raise ExploreTagNotFoundError(f"Unknown studio tag: {slug}")
        studio_label, _count = hit
        base = LibraryFilters(
            studios=[studio_label],
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        nearby = _build_nearby_studios(studio_index, slug)
        return slug, studio_label, base, None, nearby

    if kind == "person":
        person_index, slug_by_tmdb = _collect_person_index(
            db, youth_max_content_rating, youth_member_id
        )
        person_slug: Optional[str] = None
        if slug in person_index:
            person_slug = slug
        elif slug.isdigit():
            person_slug = slug_by_tmdb.get(int(slug))
        if person_slug is None:
            raise ExploreTagNotFoundError(f"Unknown person tag: {slug}")
        person_name, _count, tmdb_id = person_index[person_slug]
        base = LibraryFilters(
            person_name=person_name,
            person_tmdb_id=tmdb_id,
            youth_max_content_rating=youth_max_content_rating,
            youth_member_id=youth_member_id,
        )
        nearby = _build_nearby_people(person_index, person_slug)
        return person_slug, person_name, base, None, nearby

    raise ExploreTagValidationError(
        "Unsupported tag kind. Use mood, genre, decade, studio, or person."
    )


def _is_item_watched(item: Mapping[str, Any]) -> bool:
    tracked = int(item.get("tracked_completions") or 0)
    if tracked > 0:
        return True
    total_eps = int(item.get("total_episode_count") or 0)
    if total_eps > 0:
        unwatched_eps = item.get("unwatched_episode_count")
        return unwatched_eps is not None and int(unwatched_eps) == 0
    return int(item.get("view_count") or 0) > 0


def enrich_explore_tag_items(items: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Add stable convenience keys alongside the shared serializer fields."""
    out: List[Dict[str, Any]] = []
    for raw in items:
        item = dict(raw)
        item.setdefault("kind", str(item.get("media_type") or "movie"))
        if "runtime_min" not in item:
            item["runtime_min"] = item.get("runtime_minutes")
        item["watched"] = _is_item_watched(item)
        out.append(item)
    return out


def query_explore_tag(
    db: Database,
    *,
    kind: str,
    slug: str,
    media_type: str = "all",
    max_runtime: Optional[int] = None,
    unseen: bool = False,
    sort: str = "popular",
    limit: int = DEFAULT_TAG_PAGE_LIMIT,
    offset: int = 0,
    user_id: Optional[str] = None,
    youth_max_content_rating: Optional[str] = None,
) -> Dict[str, Any]:
    """Query one Explore tag page with accurate chip counts, paging, and nearby tags."""
    norm_kind = str(kind or "").strip().lower()
    if norm_kind not in VALID_TAG_KINDS:
        raise ExploreTagValidationError(
            "Unsupported tag kind. Use mood, genre, decade, studio, or person."
        )

    norm_type_key = str(media_type or "all").strip().lower()
    if norm_type_key not in VALID_TYPE_MAP:
        raise ExploreTagValidationError(
            "Unsupported type filter. Use all, movie, or show."
        )
    resolved_media_type = VALID_TYPE_MAP[norm_type_key]

    norm_sort_key = str(sort or "popular").strip().lower()
    if norm_sort_key not in SORT_FIELD_MAP:
        raise ExploreTagValidationError(
            "Unsupported sort. Use popular, rating, year, runtime, added, or title."
        )
    query_sort = SORT_FIELD_MAP[norm_sort_key]

    if max_runtime is not None and int(max_runtime) <= 0:
        raise ExploreTagValidationError("max_runtime must be a positive integer.")

    safe_limit = min(max(1, int(limit or DEFAULT_TAG_PAGE_LIMIT)), MAX_TAG_PAGE_LIMIT)
    safe_offset = max(0, int(offset or 0))

    canonical_slug, title, base_filters, curated, nearby = _resolve_tag(
        db,
        norm_kind,
        slug,
        youth_max_content_rating=youth_max_content_rating,
        youth_member_id=str(user_id or ""),
    )
    if youth_max_content_rating and user_id:
        base_filters.youth_member_id = str(user_id)

    counts = _compute_tag_counts(db, base_filters, user_id=user_id)
    description = _build_curator_description(
        norm_kind, canonical_slug, title, counts, curated=curated
    )

    effective_runtime_max = base_filters.runtime_max
    if max_runtime is not None:
        req_max = int(max_runtime)
        effective_runtime_max = (
            min(effective_runtime_max, req_max)
            if effective_runtime_max is not None
            else req_max
        )

    page_filters = LibraryFilters(
        media_type=resolved_media_type,
        year_from=base_filters.year_from,
        year_to=base_filters.year_to,
        genres=list(base_filters.genres),
        studios=list(base_filters.studios),
        person_name=base_filters.person_name,
        person_tmdb_id=base_filters.person_tmdb_id,
        mood_genres=list(base_filters.mood_genres),
        mood_terms=list(base_filters.mood_terms),
        youth_max_content_rating=base_filters.youth_max_content_rating,
        youth_member_id=base_filters.youth_member_id,
        runtime_min=1 if max_runtime is not None else base_filters.runtime_min,
        runtime_max=effective_runtime_max,
        vote_min=base_filters.vote_min,
        unwatched_only=bool(unseen),
        unseen_user_id=user_id if unseen else None,
        sort=query_sort,
        offset=safe_offset,
        limit=safe_limit,
    )

    where_sql, where_params = _build_where(page_filters, db)
    sort_sql, sort_params = _order_for_filters(page_filters)
    total, rows = _fetch_rows(
        db,
        where_sql,
        where_params,
        sort_sql=sort_sql,
        limit=safe_limit,
        offset=safe_offset,
        sort_params=sort_params,
    )
    items = [row_to_query_item(row) for row in rows]

    return {
        "kind": norm_kind,
        "slug": canonical_slug,
        "title": title,
        "description": description,
        "counts": counts,
        "items": items,
        "total": int(total),
        "limit": safe_limit,
        "offset": safe_offset,
        "has_more": safe_offset + len(items) < int(total),
        "nearby": nearby,
    }
