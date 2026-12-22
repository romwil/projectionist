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
from concurrent.futures import ThreadPoolExecutor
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


_LIBRARY_TTL_S = 60.0
_LIBRARIES: Dict[str, Tuple[Any, float, _Library]] = {}


def _library(db: Any) -> _Library:
    """The library's titles, shared by every message of a thread for a minute."""
    path = str(getattr(db, "path", "") or id(db))
    with db.connect() as conn:
        token = tuple(conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM library_items").fetchone())
    with _NAMES_LOCK:
        kept = _LIBRARIES.get(path)
    if kept and kept[0] == token and time.monotonic() - kept[1] < _LIBRARY_TTL_S:
        return kept[2]
    fresh = _Library(db)
    with _NAMES_LOCK:
        if len(_LIBRARIES) >= 4:
            _LIBRARIES.clear()
        _LIBRARIES[path] = (token, time.monotonic(), fresh)
    return fresh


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
            # The message also holds the address, so an id with 404 in it is not a 404.
            if not str(error).startswith("HTTP 404 "):
                return None
            names = []
        with _NAMES_LOCK:
            if len(_NAMES) >= 5000:
                _NAMES.clear()
            _NAMES[key] = names
        return names

    return lookup


def _close(name: str, other: str) -> bool:
    """Whether two names are the same title written differently (shortened, "Ch.1")."""
    ours, theirs = set(name.split()), set(other.split())
    if {t for t in ours if t.isdigit()} != {t for t in theirs if t.isdigit()}:
        return False
    # The part before a subtitle: "Doctor X" for "Doctor X, or How It Began".
    if len(min(name, other, key=len).split()) >= 2 and (other.startswith(f"{name} ") or name.startswith(f"{other} ")):
        return True
    return len(ours) >= 3 and len(ours & theirs) >= 0.75 * min(len(ours), len(theirs))


class _Link:
    """One title link: what it says and where it points."""

    def __init__(self, match: re.Match[str], text: str) -> None:
        self.raw = match.group(0)
        self.shown = match.group(1)
        self.kind = "movie" if match.group(2) == "movie" else "show"
        self.ident = match.group(3)
        self.id_type = (parse_qs((match.group(4) or "").lstrip("?")).get("id_type") or ["tmdb"])[0]
        label = re.sub(r"[*_`]+", "", self.shown).strip()
        year = _YEAR_IN_LABEL_RE.search(label) or _YEAR_AFTER_RE.match(text[match.end() : match.end() + 16])
        self.year = int(year.group(1)) if year else None
        self.title = _YEAR_IN_LABEL_RE.sub("", label)
        self.name = "" if self.title.casefold() in _NOT_TITLES else _norm(self.title)
        # "open it" is words, not a title.
        self.looks_like_title = bool(self.title) and (self.title[0].isupper() or self.title[0].isdigit())


def repair_title_links(
    text: str,
    db: Any,
    *,
    lookup: Lookup,
    known: Optional[Mapping[Tuple[str, int], str]] = None,
) -> str:
    text = str(text or "")
    links = [_Link(match, text) for match in _LINK_RE.finditer(text)] if "/title/" in text else []
    if not links:
        return text
    library = _library(db)

    def points_at(link: _Link) -> Optional[str]:
        here = library.by_id.get((link.kind, link.id_type, link.ident))
        if here is None and link.id_type == "tmdb":
            here = (known or {}).get((link.kind, int(link.ident)))
        return here

    # Ids neither the library nor the tools know are asked for together, not one by one.
    unknown = {
        (link.kind, int(link.ident)): None
        for link in links
        if link.name and link.looks_like_title and link.id_type == "tmdb" and _norm(points_at(link)) != link.name
    }
    names: Dict[Tuple[str, int], Optional[List[str]]] = {}
    if unknown:
        with ThreadPoolExecutor(max_workers=min(6, len(unknown))) as pool:
            names = dict(zip(unknown, pool.map(lambda key: lookup(*key), unknown)))

    def fix(link: _Link) -> str:
        if not link.name:
            return link.raw
        here = points_at(link)
        # A tool named this id this turn and it isn't an owned one: another real title, perhaps a remake.
        if here is not None and _norm(here) == link.name and (link.kind, link.id_type, link.ident) not in library.by_id:
            return link.raw
        owned = library.named(link.kind, link.name, link.year)
        if here is not None and _norm(here) == link.name and (owned is None or link.year is None or link.id_type != "tmdb"):
            return link.raw
        found = names.get((link.kind, int(link.ident))) if link.id_type == "tmdb" else None
        called = {_norm(name) for name in found or []}
        # Another real title of the same name (a remake the household doesn't own).
        if here is None and link.name in called:
            return link.raw
        if owned is not None:
            if link.id_type == "tmdb" and str(owned) == link.ident:
                return link.raw
            return f"[{link.shown}](/title/{link.kind}/{owned})"
        if found is None or link.name in called or any(_close(link.name, name) for name in called):
            return link.raw
        return f"[{link.shown}](/search?q={quote(link.title)})"

    fixed = iter([fix(link) for link in links])
    return _LINK_RE.sub(lambda _match: next(fixed), text)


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
