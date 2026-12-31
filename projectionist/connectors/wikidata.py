"""Wikidata lookups: which Wikipedia page belongs to a film or series.

Free, no API key. Titles are often everyday words, so a page is found by the
title's IMDb or TMDB number, which Wikidata keeps beside the page's name.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Optional

from projectionist.connectors.http import request_json

USER_AGENT = "Projectionist/1.0 (homelab media curator; https://github.com/romwil/projectionist)"
API = "https://www.wikidata.org/w/api.php"
_IMDB, _TMDB_FILM, _TMDB_SERIES = "P345", "P4947", "P4983"


def _get(timeout: int, **params: str) -> Any:
    url = f"{API}?{urllib.parse.urlencode({'format': 'json', **params})}"
    payload = request_json(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=timeout
    )
    return payload if isinstance(payload, dict) else {}


def film_page(
    *,
    imdb_id: str = "",
    tmdb_id: Optional[int] = None,
    media_type: str = "movie",
    timeout: int = 20,
) -> str:
    """The English Wikipedia page name for this title, or "" when there is none.

    Raises ``RuntimeError`` when Wikidata can't be reached."""
    numbers = []
    if re.fullmatch(r"tt\d+", str(imdb_id or "").strip()):
        numbers.append((_IMDB, str(imdb_id).strip()))
    if str(tmdb_id or "").isdigit():
        prop = _TMDB_SERIES if str(media_type or "").strip().lower() == "show" else _TMDB_FILM
        numbers.append((prop, str(tmdb_id)))
    for prop, number in numbers:
        found = _get(timeout, action="query", list="search", srsearch=f"haswbstatement:{prop}={number}")
        hits = (found.get("query") or {}).get("search") or []
        if not hits:
            continue
        entity = str(hits[0].get("title") or "")
        payload = _get(
            timeout, action="wbgetentities", ids=entity, props="sitelinks", sitefilter="enwiki"
        )
        links = ((payload.get("entities") or {}).get(entity) or {}).get("sitelinks") or {}
        page = str((links.get("enwiki") or {}).get("title") or "") if isinstance(links, dict) else ""
        if page:
            return page
    return ""
