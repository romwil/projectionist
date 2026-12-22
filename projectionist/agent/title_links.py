"""Check the title links in a Curator's reply.

A model sometimes writes ``[A Title](/title/movie/123)`` with an id it made up, and 123 is
another film. Every link is checked against the library and the titles the tools returned,
then TMDB for the rest. A wrong one is pointed at the owned title of that name, or at a
search for it when the household doesn't have it.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import parse_qs, quote

logger = logging.getLogger(__name__)

Lookup = Callable[[str, int], Optional[List[str]]]

_LINK_RE = re.compile(r"\[((?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\(\s*/title/(movie|show|tv)/(\d+)(\?[^)\s]*)?\s*\)")
_YEAR_IN_LABEL_RE = re.compile(r"\s*\((\d{4})\)\s*$")
_YEAR_AFTER_RE = re.compile(r"^[*_\s]*[(\[—–,:-]?\s*((?:19|20)\d{2})\b")
_NOT_TITLES = {"here", "this", "link", "open", "open it", "view", "see", "see it", "details", "more", "dig in", "watch", "title"}
_LOOKUP_CAP = 12
_NAMES: Dict[Tuple[str, int], List[str]] = {}
_NAMES_LOCK = threading.Lock()


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).casefold().replace("&", " and ")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w]+", " ", text.replace("'", "").replace("’", "")).strip()
    return re.sub(r"^(?:the|a|an) (?=\S)", "", text)


def remember_titles(known: Dict[Tuple[str, int], str], value: Any) -> None:
    """Collect every (kind, TMDB id) → title a tool result names."""
    if isinstance(value, Mapping):
        kind = str(value.get("media_type") or "").lower()
        title = value.get("title")
        try:
            tmdb_id = int(value.get("tmdb_id") or 0)
        except (TypeError, ValueError):
            tmdb_id = 0
        if tmdb_id > 0 and title and kind in {"movie", "show"} and value.get("in_library") is not None:
            known[(kind, tmdb_id)] = str(title)
        for child in value.values():
            if isinstance(child, (Mapping, list)):
                remember_titles(known, child)
    elif isinstance(value, list):
        for child in value:
            remember_titles(known, child)


class _Library:
    def __init__(self, db: Any) -> None:
        self.by_id: Dict[Tuple[str, str, str], str] = {}
        self.by_name: Dict[Tuple[str, str], List[Tuple[int, Optional[int]]]] = {}
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT media_type, title, year, tmdb_id, tvdb_id, rating_key FROM library_items"
                " WHERE media_type IN ('movie', 'show')"
            ).fetchall()
        for row in rows:
            kind, title = str(row["media_type"]), str(row["title"] or "")
            for id_type in ("tmdb_id", "tvdb_id", "rating_key"):
                if row[id_type]:
                    self.by_id[(kind, id_type.removesuffix("_id"), str(row[id_type]))] = title
            if row["tmdb_id"]:
                self.by_name.setdefault((kind, _norm(title)), []).append((int(row["tmdb_id"]), row["year"]))

    def named(self, kind: str, name: str, year: Optional[int]) -> Optional[int]:
        """The one owned title of this name (and year, when the reply gives one)."""
        found = self.by_name.get((kind, name)) or []
        if year is not None and len(found) > 1:
            found = [f for f in found if f[1] is not None and abs(int(f[1]) - year) <= 1]
        ids = {tmdb_id for tmdb_id, _ in found}
        return ids.pop() if len(ids) == 1 else None


def tmdb_lookup(settings: Any, *, deadline_s: float = 4.0) -> Lookup:
    """Every name TMDB has for an id. ``[]`` when the id doesn't exist, ``None`` when unsure."""
    api_key = str(getattr(settings, "tmdb_api_key", "") or "").strip()
    ends = time.monotonic() + deadline_s
    asked = 0

    def lookup(kind: str, tmdb_id: int) -> Optional[List[str]]:
        nonlocal asked
        key = (kind, tmdb_id)
        with _NAMES_LOCK:
            if key in _NAMES:
                return _NAMES[key]
        left = ends - time.monotonic()
        if not api_key or asked >= _LOOKUP_CAP or left <= 0.2:
            return None
        asked += 1
        from projectionist.connectors.tmdb import TMDBClient

        try:
            names = TMDBClient(api_key, timeout=max(1, int(left))).title_names(kind, tmdb_id)
        except Exception as error:  # noqa: BLE001 - an unchecked link is left as written
            if "404" not in str(error)[:60]:
                return None
            names = []
        with _NAMES_LOCK:
            if len(_NAMES) >= 5000:
                _NAMES.clear()
            _NAMES[key] = names
        return names

    return lookup


def repair_title_links(
    text: str,
    db: Any,
    *,
    lookup: Lookup,
    known: Optional[Mapping[Tuple[str, int], str]] = None,
) -> str:
    text = str(text or "")
    if "/title/" not in text:
        return text
    library: Optional[_Library] = None

    def fix(match: re.Match[str]) -> str:
        nonlocal library
        label = re.sub(r"[*_`]+", "", match.group(1)).strip()
        kind = "movie" if match.group(2) == "movie" else "show"
        ident = match.group(3)
        id_type = (parse_qs((match.group(4) or "").lstrip("?")).get("id_type") or ["tmdb"])[0]
        year_match = _YEAR_IN_LABEL_RE.search(label) or _YEAR_AFTER_RE.match(text[match.end() : match.end() + 16])
        year = int(year_match.group(1)) if year_match else None
        title = _YEAR_IN_LABEL_RE.sub("", label)
        name = _norm(title)
        if not name or title.casefold() in _NOT_TITLES:
            return match.group(0)
        if library is None:
            library = _Library(db)
        here = library.by_id.get((kind, id_type, ident))
        if here is None and id_type == "tmdb":
            here = (known or {}).get((kind, int(ident)))
        owned = library.named(kind, name, year)
        if here is not None and _norm(here) == name and (owned is None or year is None or id_type != "tmdb"):
            return match.group(0)
        if owned is not None:
            return match.group(0) if id_type == "tmdb" and str(owned) == ident else f"[{match.group(1)}](/title/{kind}/{owned})"
        if here is not None and (name in _norm(here) or _norm(here) in name):
            return match.group(0)
        if id_type != "tmdb" or not (title[0].isupper() or title[0].isdigit()):
            return match.group(0)
        names = lookup(kind, int(ident))
        if names is None:
            return match.group(0)
        found = {_norm(n) for n in names}
        if name in found or any(len(n) > 3 and (n in name or name in n) for n in found):
            return match.group(0)
        return f"[{match.group(1)}](/search?q={quote(title)})"

    return _LINK_RE.sub(fix, text)


def repair_blocks(
    blocks: List[Dict[str, Any]],
    db: Any,
    *,
    lookup: Lookup,
    known: Optional[Mapping[Tuple[str, int], str]] = None,
) -> List[Dict[str, Any]]:
    """Repair the text blocks of one message. A failure leaves them as they are."""
    out: List[Dict[str, Any]] = []
    for block in blocks:
        if isinstance(block, Mapping) and block.get("type") == "text" and "/title/" in str(block.get("content") or ""):
            try:
                fixed = repair_title_links(str(block["content"]), db, lookup=lookup, known=known)
            except Exception:  # noqa: BLE001 - a reply is never lost over a link
                logger.warning("title link check failed", exc_info=True)
            else:
                if fixed != block["content"]:
                    block = {**block, "content": fixed}
        out.append(block)  # type: ignore[arg-type]
    return out
