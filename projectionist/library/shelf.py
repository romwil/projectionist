"""The shelf: Wikipedia pages about films and film subjects, kept whole for the household.

The curator reads sections from here instead of answering from memory. Each page is
kept with its address and licence, because its text is CC BY-SA and must be credited.
Nothing about a member is stored, and only a film's or a subject's name is ever asked.
"""

from __future__ import annotations

import itertools
import json
import re
import time
import urllib.parse
from typing import Any, Dict, List, Mapping, Optional, Tuple

from projectionist.connectors.wikidata import film_page
from projectionist.connectors.wikipedia import fetch_page, is_about_title, search_pages
from projectionist.library.db import Database

KEEP_SECONDS = 90 * 86400
LICENSE = "CC BY-SA 4.0"
_MOST = 7000
_MOST_A_SECTION = 2500

# Which sections answer which question, the most telling first.
ABOUT: Dict[str, Tuple[str, ...]] = {
    "why_it_matters": (
        r"re-?evaluat|reassess|retrospective", r"legacy|influence|impact|significance", r"theme|interpret|analysis",
        r"critical", r"reception",
    ),
    "themes": (r"theme|interpret|analysis|symbol|allegor|motif", r"style|genre"),
    "music": (r"music|score|soundtrack|sound",),
    "camera": (r"cinematograph|photograph|camera|visual", r"style|design", r"filming"),
    "making": (r"development|conception|origin", r"writing|script|screenplay", r"casting", r"production|filming|editing"),
    "reception": (r"reception|critical|response|review", r"box office", r"accolade|award"),
    "influence": (r"influence|legacy|impact", r"popular culture|derivative|remake|homage|adaptation"),
}
_LEFT_OUT = re.compile(
    r"^(references|notes|citations|sources|bibliography|further reading|external links|see also|footnotes|works cited|list of .*)$",
    re.I,
)
_ONE_TITLE = re.compile(r"\((\d{4} )?(film|tv series|miniseries)\)$", re.I)
_ABOUT_FILM = re.compile(r"\b(films?|cinema\w*|filmmak\w*|movies?|television|screenwrit\w*)\b", re.I)


def _now() -> float:
    return time.time()


def _sections(text: str) -> List[Dict[str, str]]:
    """A page's sections as ``{"heading": "Production: Music", "text": ...}``, in order."""
    parts = re.split(r"^(={2,6}) *(.+?) *\1 *$", text, flags=re.M)
    found = [{"heading": "Introduction", "text": parts[0].strip()}]
    path: List[str] = []
    for marks, name, body in zip(parts[1::3], parts[2::3], parts[3::3], strict=True):
        path = [*path[: len(marks) - 2], name]
        if body.strip() and not any(_LEFT_OUT.match(one) for one in path):
            found.append({"heading": ": ".join(path), "text": body.strip()})
    return found


def _cut(text: str, most: int) -> str:
    if len(text) <= most:
        return text
    kept = text[:most]
    return f"{kept[: kept.rfind(chr(10))] if chr(10) in kept else kept}".rstrip() + " …"


def _stored(db: Database, title: str) -> Optional[Dict[str, Any]]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM shelf_pages WHERE page = ?", (title,)).fetchone()
    return {"title": row["page"], "read_at": row["read_at"], "sections": json.loads(row["sections"])} if row else None


def _page(db: Database, title: str) -> Optional[Dict[str, Any]]:
    """This page from the shelf, or from Wikipedia when it isn't there or is old."""
    kept = _stored(db, title)
    if kept and _now() - kept["read_at"] < KEEP_SECONDS:
        return kept
    try:
        found = fetch_page(title)
    except RuntimeError:
        if kept:
            return kept
        raise
    if not found:
        return None
    read = {"title": found["title"], "read_at": _now(), "sections": _sections(found["text"])}

    def _write() -> None:
        with db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO shelf_pages (page, revision, sections, read_at) VALUES (?, ?, ?, ?)",
                (read["title"], found["revision"], json.dumps(read["sections"]), read["read_at"]),
            )

    db.run_write(_write, label="shelf_page")
    return read


def source(title: str) -> Dict[str, str]:
    address = urllib.parse.quote(title.replace(" ", "_"), safe="/:(),!'")
    return {"title": title, "url": f"https://en.wikipedia.org/wiki/{address}", "license": LICENSE}


def _answer(page: Mapping[str, Any], about: str) -> Dict[str, Any]:
    opening, *sections = page["sections"]
    chosen: List[Dict[str, str]] = []
    for pattern in ABOUT.get(about, ()):
        # A section's own name first: "Production: Music" is about music, not every part of Production.
        for only_name in (True, False):
            for section in sections:
                name = section["heading"].rsplit(": ", 1)[-1] if only_name else section["heading"]
                if section not in chosen and re.search(pattern, name, re.I):
                    chosen.append(section)
    passages = [{"heading": opening["heading"], "text": _cut(opening["text"], _MOST_A_SECTION)}]
    room = _MOST - len(passages[0]["text"])
    for section in chosen:
        if room < 300:
            break
        text = _cut(section["text"], min(room, _MOST_A_SECTION))
        passages.append({"heading": section["heading"], "text": text})
        room -= len(text)
    answer: Dict[str, Any] = {"passages": passages, "source": source(str(page["title"]))}
    read = {passage["heading"] for passage in passages}
    answer["other_sections"] = [s["heading"] for s in sections if s["heading"] not in read][:40]
    if about and len(passages) == 1:
        answer["note"] = f"The page has nothing on this ({about.replace('_', ' ')}). Say so rather than guess."
    return answer


def _film_page(db: Database, film: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    item_id, kind = film.get("item_id"), "show" if film.get("media_type") == "show" else "movie"
    known = db.external_ids("title", int(item_id)).get("wikipedia") if item_id else ""
    name = known or film_page(
        imdb_id=str(film.get("imdb_id") or ""), tmdb_id=film.get("tmdb_id"), media_type=kind
    )
    if name:
        found = _page(db, name)
        if found:
            return found
    title, year = str(film.get("title") or "").strip(), film.get("year")
    word = "TV series" if kind == "show" else "film"
    for name in [*([f"{title} ({year} {word})"] if year else []), f"{title} ({word})", title]:
        found = _page(db, name) if title else None
        if found and is_about_title(found["sections"][0]["text"], year=year, media_type=kind):
            return found
    return None


def read_film(db: Database, film: Mapping[str, Any], about: str = "") -> Optional[Dict[str, Any]]:
    """What the page about this film or series says, or None. RuntimeError when it can't be asked."""
    page = _film_page(db, film)
    return _answer(page, about) if page else None


def read_subject(db: Database, subject: str) -> Optional[Dict[str, Any]]:
    """What film history says about a subject: a technique, a movement, a genre, a composer."""
    words = " ".join(str(subject or "").split())[:80]
    if not words:
        return None
    found = (name for name in search_pages(f"{words} film") if not _ONE_TITLE.search(name))
    for name in itertools.chain([words], found):
        page = _page(db, name)
        if page and len(_ABOUT_FILM.findall(" ".join(s["text"] for s in page["sections"]))) >= 3:
            opening, *sections = page["sections"]
            # A subject has no one question: give the opening and the sections that speak of film.
            sections.sort(key=lambda s: -len(_ABOUT_FILM.findall(s["text"])))
            answer = _answer({**page, "sections": [opening]}, "")
            for section in sections[:2]:
                answer["passages"].append({"heading": section["heading"], "text": _cut(section["text"], 2000)})
            answer["other_sections"] = [s["heading"] for s in sections[2:]][:40]
            return answer
    return None
