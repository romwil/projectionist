"""Wikipedia extract client for long-synopsis enrichment.

Uses the free MediaWiki Action API (no API key). Default ``long_synopsis_source``
is ``wikipedia``; set ``off`` to disable. We never invent plot text.
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from typing import Any, Mapping, Optional

from projectionist.connectors.http import request_json
from projectionist.connectors.wikidata import film_page

logger = logging.getLogger(__name__)

USER_AGENT = "Projectionist/1.0 (homelab media curator; https://github.com/romwil/projectionist)"
API = "https://en.wikipedia.org/w/api.php"


# How a page about a film or a series introduces itself.
_KIND_WORDS = {
    "movie": re.compile(r"\b(films?|movies?|documentary|featurette)\b", re.I),
    "show": re.compile(
        r"\b(series|miniseries|television|tv|sitcom|anime|web ?series|show|docuseries)\b", re.I
    ),
}
_OPENING_CHARS = 600


def is_about_title(text: str, *, year: Optional[int] = None, media_type: str = "movie") -> bool:
    """Whether a page's opening introduces a film (or series) from about that year.

    A year either way is allowed: festival and release years often differ. A page
    that names no year is given the benefit of the doubt."""
    opening = str(text or "")[:_OPENING_CHARS]
    if re.search(r"\bmay (also )?refer to\b", opening[:200], re.I):
        return False
    kind = "show" if str(media_type or "").strip().lower() == "show" else "movie"
    if not _KIND_WORDS[kind].search(opening):
        return False
    if year is None:
        return True
    years = [int(found) for found in re.findall(r"(?<!\d)\d{4}(?!\d)", opening)]
    return not years or any(abs(found - int(year)) <= 1 for found in years)


def _extract_from_payload(payload: Mapping[str, Any]) -> str:
    pages = (payload.get("query") or {}).get("pages") or {}
    if not isinstance(pages, dict):
        return ""
    for page in pages.values():
        if not isinstance(page, dict):
            continue
        if page.get("missing") is not None:
            continue
        if "disambiguation" in (page.get("pageprops") or {}):
            continue
        extract = str(page.get("extract") or "").strip()
        if extract:
            return extract
    return ""


def _opening(page: str, timeout: int) -> str:
    params = {
        "action": "query",
        "format": "json",
        "prop": "extracts|pageprops",
        "ppprop": "disambiguation",
        "exintro": "1",
        "explaintext": "1",
        "redirects": "1",
        "titles": page,
    }
    payload = request_json(
        f"{API}?{urllib.parse.urlencode(params)}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=timeout,
    )
    return _extract_from_payload(payload) if isinstance(payload, dict) else ""


def _ask(timeout: int, **params: str) -> Mapping[str, Any]:
    payload = request_json(
        f"{API}?{urllib.parse.urlencode({'action': 'query', 'format': 'json', **params})}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=timeout,
    )
    found = payload.get("query") if isinstance(payload, dict) else None
    if not isinstance(found, dict):
        raise RuntimeError("Wikipedia gave no answer")
    return found


def fetch_page(title: str, *, timeout: int = 20) -> Optional[dict[str, Any]]:
    """A whole page as plain text with ``== Heading ==`` lines, or None when there is no such
    page or it only lists meanings. Raises ``RuntimeError`` when Wikipedia can't be reached."""
    found = _ask(
        timeout,
        prop="extracts|pageprops|revisions",
        ppprop="disambiguation",
        rvprop="ids",
        explaintext="1",
        exsectionformat="wiki",
        redirects="1",
        titles=title,
    )
    for page in (found.get("pages") or {}).values():
        if "missing" in page or "disambiguation" in (page.get("pageprops") or {}) or not page.get("extract"):
            continue
        revisions = page.get("revisions") or [{}]
        revision = int(revisions[0].get("revid") or 0)
        return {"title": str(page["title"]), "revision": revision, "text": str(page["extract"])}
    return None


def search_pages(words: str, *, limit: int = 4, timeout: int = 20) -> list[str]:
    found = _ask(timeout, list="search", srsearch=words, srlimit=str(limit), srprop="")
    return [str(hit["title"]) for hit in found.get("search") or []]


def fetch_extract(
    title: str,
    *,
    year: Optional[int] = None,
    media_type: str = "movie",
    imdb_id: str = "",
    tmdb_id: Optional[int] = None,
    timeout: int = 20,
    strict: bool = False,
) -> str:
    """Return the plain-text opening of this title's page, or empty string.

    The page is found by the title's IMDb or TMDB number first. Without one, or
    when that finds nothing, pages are tried by name, and only one that says it is
    a film (or series) of that year counts: many titles are everyday words.

    With ``strict=True`` a title that could not be looked up at all (every request
    failed) raises ``RuntimeError`` instead of looking like "Wikipedia has no
    page" — the retrieval task needs to tell an outage from a genuine miss.
    """
    cleaned = str(title or "").strip()
    if not cleaned:
        return ""

    answered = False
    last_error: Optional[RuntimeError] = None
    try:
        page = film_page(imdb_id=imdb_id, tmdb_id=tmdb_id, media_type=media_type, timeout=timeout)
        if page:
            extract = _opening(page, timeout)
            answered = True
            if extract:
                return extract
    except RuntimeError as error:
        logger.debug("Page lookup by number failed: %s", error)
        last_error = error

    is_show = str(media_type or "").strip().lower() == "show"
    kind = "TV series" if is_show else "film"
    candidates = [f"{cleaned} ({int(year)} {kind})"] if year is not None else []
    candidates += [f"{cleaned} ({kind})", cleaned]
    for candidate in candidates:
        try:
            extract = _opening(candidate, timeout)
        except RuntimeError as error:
            last_error = error
            continue
        answered = True
        if extract and is_about_title(extract, year=year, media_type=media_type):
            return extract
    if strict and not answered and last_error is not None:
        raise last_error
    return ""
