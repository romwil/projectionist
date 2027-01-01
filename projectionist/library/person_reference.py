"""Who a person in the library is on Wikidata: their life, and what else they made."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

from projectionist.connectors.film_reference import FilmReference
from projectionist.library import in_time

_NAMESAKES = 3


def _works(details: Mapping[str, Any]) -> set[tuple[str, int]]:
    credits = details.get("combined_credits") or {}
    return {
        ("show" if entry.get("media_type") == "tv" else "movie", int(entry.get("id") or 0))
        for part in ("cast", "crew")
        for entry in credits.get(part) or []
    }


def filmography_total(details: Mapping[str, Any]) -> Optional[int]:
    return len(_works(details)) if details else None


def person_facts(db: Any, person_id: int, reference: FilmReference) -> Mapping[str, Any]:
    """Their Wikidata details, or nothing when it isn't certain who they are.

    Many people share a name, so a name alone is not enough: the person must
    have worked on a title this library links to them."""
    with db.connect() as conn:
        person = conn.execute("SELECT name, tmdb_person_id FROM people WHERE id = ?", (int(person_id),)).fetchone()
    if person is None:
        return {}
    known = str(db.external_ids("person", person_id).get("wikidata") or "").lstrip("Q")
    if known.isdigit():
        return reference.person_details(int(known))
    number = reference.person_by_tmdb(int(person["tmdb_person_id"])) if person["tmdb_person_id"] else 0
    details: Mapping[str, Any] = reference.person_details(number) if number else {}
    if not details:
        ours = {
            (str(row["media_type"]), int(row["tmdb_id"] or 0))
            for row in db.list_library_titles_for_person(person_id=int(person_id))
            if row["tmdb_id"]
        }
        name = str(person["name"]).casefold()
        same_name = [p for p in reference.search_person(str(person["name"])) if str(p["name"]).casefold() == name]
        for candidate in same_name[:_NAMESAKES]:
            found = reference.person_details(int(candidate["id"]))
            if ours & _works(found):
                details = found
                break
    if details:
        with db.connect() as conn:
            db._set_external_ids_on_conn(conn, "person", int(person_id), {"wikidata": str(details["wikidata_id"])})
    return details


def find_person(db: Any, person_ref: str) -> Dict[str, Any]:
    """Our row for ``p12`` (our own number) or ``34`` (an older, TMDB one)."""
    own = person_ref[1:] if person_ref.startswith("p") else ""
    number = own or person_ref
    if not number.isdigit():
        return {}
    column = "id" if own else "tmdb_person_id"
    with db.connect() as conn:
        row = conn.execute(
            f"SELECT id, name, profile_url, tmdb_person_id FROM people WHERE {column} = ? LIMIT 1", (int(number),)
        ).fetchone()
    return dict(row) if row else {}


def outside_facts(db: Any, person: Mapping[str, Any]) -> Tuple[Mapping[str, Any], bool]:
    """``(person_facts, still on their way)``. The page opens without them when Wikidata is slow or busy."""
    number = int(person["id"])
    try:
        facts, here = in_time.ask(f"person:{number}", lambda: person_facts(db, number, FilmReference(timeout=8)))
    except RuntimeError:
        return {}, True
    return facts or {}, not here
