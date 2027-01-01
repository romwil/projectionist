"""Chapter builders for the Year in Review cinema reel."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from projectionist.watch_tracker.models import TitleRollup, YearRollup
from projectionist.watch_tracker.rollups import month_label, peak_month
from projectionist.year_in_review.recap import format_catalog_hours, ranked_names

ChapterBuilder = Callable[[YearRollup, Dict[str, Any]], Optional[Dict[str, Any]]]

MAX_CHAPTERS = 12
# Default visible posters before expand; binge shows a few more up front.
POSTER_PREVIEW = 4
BINGE_POSTER_PREVIEW = 6
BUSY_MONTH_TITLE_SHOW = 4


def _chapter(
    *,
    id: str,
    kind: str,
    title: str,
    body: str,
    stat_lines: Optional[List[str]] = None,
    posters: Optional[List[Dict[str, Any]]] = None,
    posters_preview: int = POSTER_PREVIEW,
    shareable: bool = True,
    duration_ms: int = 5500,
    hero: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    poster_list = list(posters or [])
    payload = {
        "id": id,
        "kind": kind,
        "title": title,
        "body": body,
        "stat_lines": list(stat_lines or []),
        "posters": poster_list,
        "posters_preview": max(1, int(posters_preview)),
        "shareable": shareable,
        "duration_ms": duration_ms,
    }
    if hero:
        payload["hero"] = hero
    return payload


def _poster_from_title(t: Any) -> Optional[Dict[str, Any]]:
    if not t:
        return None
    url = getattr(t, "poster_url", None) or (t.get("poster_url") if isinstance(t, dict) else None)
    title = getattr(t, "title", None) or (t.get("title") if isinstance(t, dict) else None)
    if not title:
        return None
    rating_key = getattr(t, "rating_key", None) if not isinstance(t, dict) else t.get("rating_key")
    return {
        "title": str(title),
        "poster_url": url,
        "year": getattr(t, "year", None) if not isinstance(t, dict) else t.get("year"),
        "rating_key": str(rating_key) if rating_key else None,
    }


def _poster_from_rating(row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    title = str(row.get("title") or "").strip()
    if not title:
        return None
    return {
        "title": title,
        "poster_url": row.get("poster_url"),
        "year": row.get("year"),
        "rating_key": str(row.get("rating_key") or "") or None,
        "stars": row.get("stars"),
        "source": row.get("source"),
    }


def _join_titles(titles: Sequence[str]) -> str:
    clean = [t for t in titles if t]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} and {clean[1]}"
    return ", ".join(clean[:-1]) + f", and {clean[-1]}"


def _hero_from_rollup(rollup: YearRollup) -> Dict[str, str]:
    if rollup.catalog_minutes > 0:
        return {
            "value": format_catalog_hours(rollup.catalog_minutes),
            "label": "hours in the catalog",
        }
    n = int(rollup.movie_completions or rollup.completion_count)
    return {
        "value": str(n),
        "label": "movies finished" if rollup.movie_completions else "finishes",
    }


def build_overture(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if rollup.completion_count <= 0:
        return None
    name = str(ctx.get("display_name") or "").strip()
    opening = f"{name}, this" if name else "This"
    year = rollup.year
    return _chapter(
        id="overture",
        kind="overture",
        title=f"Your {year}",
        body=f"{opening} is the year on your screen — the finishes we can put on you, not the household.",
        hero=_hero_from_rollup(rollup),
        duration_ms=6000,
    )


def build_volume(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if rollup.completion_count <= 0:
        return None
    movies = rollup.movie_completions
    episodes = rollup.unique_episodes or rollup.episode_completions
    shows = rollup.unique_shows
    lines = [
        f"{movies} movie{'s' if movies != 1 else ''}",
        f"{episodes} episode{'s' if episodes != 1 else ''}",
    ]
    if shows:
        lines.append(f"{shows} show{'s' if shows != 1 else ''}")
    if rollup.catalog_minutes > 0:
        lines.append(f"{format_catalog_hours(rollup.catalog_minutes)} catalog hours")
    body = f"You closed {movies} movie{'s' if movies != 1 else ''} and {episodes} episode{'s' if episodes != 1 else ''}."
    if shows:
        body += f" Across {shows} series."
    return _chapter(
        id="volume",
        kind="volume",
        title="The totals",
        body=body,
        stat_lines=lines,
        hero={
            "value": str(movies),
            "label": "movies finished",
        },
    )


def build_movie_genre(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ranked = ranked_names(rollup.movie_genre_counts, limit=2)
    if not ranked:
        return None
    top = ranked[0]
    body = f"Your movie year was {top['name']} — {top['count']} of your {rollup.movie_completions} film finishes."
    if len(ranked) > 1:
        body += f" Runner-up: {ranked[1]['name']}."
    return _chapter(
        id="movie-genre",
        kind="movie_genre",
        title=str(top["name"]),
        body=body,
        hero={"value": str(top["name"]), "label": "top movie genre"},
        stat_lines=[f"{top['count']} {top['name']} finishes"],
    )


def build_tv_genre(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ranked = ranked_names(rollup.tv_genre_counts, limit=2)
    if not ranked:
        return None
    top = ranked[0]
    body = f"On TV, {top['name']} led — {top['count']} of your {rollup.episode_completions} episode finishes."
    if len(ranked) > 1:
        body += f" Then {ranked[1]['name']}."
    return _chapter(
        id="tv-genre",
        kind="tv_genre",
        title=str(top["name"]),
        body=body,
        hero={"value": str(top["name"]), "label": "top TV genre"},
        stat_lines=[f"{top['count']} {top['name']} episodes"],
    )


def _match_rated_movies(
    rollup: YearRollup, ratings: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Prefer this-year ratings as the sticky-title signal."""
    by_key = {str(t.rating_key): t for t in rollup.top_movies}
    by_title = {str(t.title).strip().lower(): t for t in rollup.top_movies if t.title}
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for row in ratings:
        if str(row.get("source") or "") not in ("projectionist", "plex"):
            continue
        key = str(row.get("rating_key") or "").strip()
        title = str(row.get("title") or "").strip()
        matched = by_key.get(key) if key else None
        if matched is None and title:
            matched = by_title.get(title.lower())
        poster = _poster_from_title(matched) if matched else _poster_from_rating(dict(row))
        if not poster:
            continue
        identity = str(poster.get("rating_key") or poster.get("title") or "")
        if identity in seen:
            continue
        seen.add(identity)
        if row.get("stars") is not None:
            poster["stars"] = row.get("stars")
        poster["source"] = row.get("source")
        out.append(poster)
    return out


def build_top_movies(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not rollup.top_movies and not (ctx.get("ratings") or []):
        return None

    ratings = list(ctx.get("ratings") or [])
    rated_posters = _match_rated_movies(rollup, ratings)
    if rated_posters:
        top = rated_posters[0]
        stars = top.get("stars")
        star_bit = f" ({stars}★)" if stars is not None else ""
        body = (
            f"{top['title']}{star_bit} topped the ratings you left this year — "
            f"the clearest signal for movies that stuck."
        )
        extras = rated_posters[1:]
        if extras:
            body += f" Also in the favorites: {_join_titles([str(p['title']) for p in extras])}."
        return _chapter(
            id="top-movies",
            kind="top_movies",
            title="Movies that stuck",
            body=body,
            posters=rated_posters,
            posters_preview=POSTER_PREVIEW,
        )

    rewatched = [t for t in rollup.top_movies if t.is_rewatch]
    if rewatched:
        top = rewatched[0]
        extras = list(rewatched[1:])
        finishes = int(top.full_finish_count)
        body = (
            f"You finished {top.title} all the way through {finishes} separate times "
            f"this year — a real rewatch, not a multi-device resume or rewind."
        )
        if extras:
            body += f" Also revisited end-to-end: {_join_titles([t.title for t in extras])}."
        posters = [p for p in (_poster_from_title(t) for t in rewatched) if p]
        return _chapter(
            id="top-movies",
            kind="top_movies",
            title="Movies that stuck",
            body=body,
            posters=posters,
            posters_preview=POSTER_PREVIEW,
        )

    showcase = list(rollup.top_movies)
    names = _join_titles([t.title for t in showcase[:4]])
    body = f"Movies that defined the year: {names}."
    posters = [p for p in (_poster_from_title(t) for t in showcase) if p]
    return _chapter(
        id="top-movies",
        kind="top_movies",
        title="The movies",
        body=body,
        posters=posters,
        posters_preview=POSTER_PREVIEW,
    )


def build_tv_depth(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not rollup.top_shows or rollup.episode_completions <= 0:
        return None
    top = rollup.top_shows[0]
    body = f"{top.title} was the binge — {top.completions} episode finish{'es' if top.completions != 1 else ''}."
    if rollup.unique_episodes:
        body += f" {rollup.unique_episodes} unique episodes across everything."
    posters = [p for p in (_poster_from_title(t) for t in rollup.top_shows) if p]
    return _chapter(
        id="tv-depth",
        kind="tv_depth",
        title="The binge",
        body=body,
        posters=posters,
        posters_preview=BINGE_POSTER_PREVIEW,
        hero={"value": str(top.completions), "label": f"episodes of {top.title}"},
    )


def build_monthly_rhythm(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    peak = peak_month(dict(rollup.monthly_counts))
    if not peak:
        return None
    month, count = peak
    if count <= 0:
        return None
    highlights: Sequence[TitleRollup] = list(rollup.peak_month_titles or [])
    shown_names = list(highlights[:BUSY_MONTH_TITLE_SHOW])
    label = month_label(month)
    body = f"{label} was your busiest stretch — {count} finish{'es' if count != 1 else ''}."
    if shown_names:
        names = _join_titles([t.title for t in shown_names])
        body += f" In the mix: {names}."
        remaining = max(0, len(highlights) - len(shown_names))
        if remaining > 0:
            body += f" And {remaining} more."
    posters = [p for p in (_poster_from_title(t) for t in highlights) if p]
    return _chapter(
        id="monthly-rhythm",
        kind="monthly_rhythm",
        title=label,
        body=body,
        posters=posters,
        posters_preview=POSTER_PREVIEW,
        hero={"value": str(count), "label": f"finishes in {label}"},
        stat_lines=[f"{label}: {count} finishes"],
    )


def build_ratings(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ratings = ctx.get("ratings") or []
    if not ratings:
        return None
    sources = ctx.get("ratings_sources") or {}
    has_proj = bool(sources.get("projectionist"))
    has_plex = bool(sources.get("plex"))
    plex_available = bool(sources.get("plex_available"))

    top = ratings[0]
    title = str(top.get("title") or "a favorite")
    stars = top.get("stars")
    source = str(top.get("source") or "projectionist")
    if source == "plex":
        body = (
            f"Plex shows a {stars}-star rating on {title}."
            if stars is not None
            else f"Plex has a star rating on {title}."
        )
    else:
        body = (
            f"You left a {stars}-star note on {title} in Projectionist."
            if stars is not None
            else f"You rated {title} in Projectionist."
        )
    extra = len(ratings) - 1
    if extra > 0:
        body += f" Plus {extra} more this year."

    if has_proj and has_plex:
        body += " Mix of Projectionist notes and Plex stars on titles you finished."
    elif has_proj and not has_plex:
        if plex_available:
            body += " Projectionist notes only — Plex stars aren’t dated, so we skip undated ones."
        else:
            body += " Projectionist notes only (no Plex library stars synced yet)."
    elif has_plex and not has_proj:
        body += " Plex library stars on titles you finished (Plex doesn’t date ratings)."

    posters = [p for p in (_poster_from_rating(dict(r)) for r in ratings) if p]
    return _chapter(
        id="ratings",
        kind="ratings",
        title="Stars you meant",
        body=body,
        posters=posters,
        posters_preview=POSTER_PREVIEW,
        shareable=True,
    )


def build_shares(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    given = int(ctx.get("shares_given") or 0)
    received = int(ctx.get("shares_received") or 0)
    if given <= 0 and received <= 0:
        return None
    parts = []
    if given:
        parts.append(f"you passed along {given} title{'s' if given != 1 else ''}")
    if received:
        parts.append(f"friends sent you {received}")
    return _chapter(
        id="shares",
        kind="shares",
        title="Passed along",
        body="This year " + " and ".join(parts) + " — the household grapevine, quietly working.",
    )


def build_live(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    live_nights = int(ctx.get("live_nights") or 0)
    if live_nights <= 0:
        return None
    return _chapter(
        id="live",
        kind="live",
        title="Live nights",
        body=(
            f"You watched Live on {live_nights} evening"
            f"{'s' if live_nights != 1 else ''} — channels as a living room, not a queue."
        ),
    )


def build_honesty(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Kept for tests and recap reuse; not in the default reel (recap owns the footnote)."""
    if rollup.completion_count <= 0:
        return None
    from projectionist.year_in_review.recap import honesty_footnote

    return _chapter(
        id="honesty",
        kind="honesty",
        title="How we counted",
        body=honesty_footnote(rollup),
        shareable=False,
        duration_ms=5500,
    )


def build_closing(rollup: YearRollup, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if rollup.completion_count <= 0:
        return None
    name = str(ctx.get("display_name") or "").strip()
    return _chapter(
        id="closing",
        kind="closing",
        title="Your recap",
        body=f"That’s the reel{f', {name}' if name else ''}. Linger on the numbers — copy them, screenshot them, argue about the genre crown.",
        duration_ms=5000,
    )


CORE_BUILDERS: Sequence[ChapterBuilder] = (
    build_overture,
    build_volume,
    build_movie_genre,
    build_tv_genre,
    build_top_movies,
    build_tv_depth,
    build_monthly_rhythm,
)

OPTIONAL_BUILDERS: Sequence[ChapterBuilder] = (
    build_ratings,
    build_shares,
    build_live,
)

CLOSING_BUILDERS: Sequence[ChapterBuilder] = ()


def assemble_chapters(rollup: YearRollup, ctx: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Run the chapter registry; skip empties; cap length."""
    context = dict(ctx or {})
    chapters: List[Dict[str, Any]] = []
    for builder in CORE_BUILDERS:
        ch = builder(rollup, context)
        if ch:
            chapters.append(ch)
    for builder in OPTIONAL_BUILDERS:
        if len(chapters) >= MAX_CHAPTERS:
            break
        ch = builder(rollup, context)
        if ch:
            chapters.append(ch)
    for builder in CLOSING_BUILDERS:
        ch = builder(rollup, context)
        if ch:
            chapters.append(ch)
    return chapters[:MAX_CHAPTERS]
