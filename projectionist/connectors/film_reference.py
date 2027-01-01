"""Films, series and people beyond the library, from Wikidata and Wikipedia.

Wikidata's facts are CC0. Wikipedia's text is CC BY-SA: show it with its page's
address. Neither needs a key, and both may be used with a language model, which
TMDB's terms do not allow.

Answers have the shape of the TMDB client's. ``id`` is the title's TMDB number,
because Radarr and Sonarr know titles by it; a person, genre, subject or company
is known by its Wikidata number. A title with no such number is left out.
"""

from __future__ import annotations

import re
import threading
import time
import urllib.parse
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from projectionist.connectors.http import request_json
from projectionist.connectors.wikidata import API as WIKIDATA, USER_AGENT
from projectionist.connectors.wikipedia import API as WIKIPEDIA

_PAUSE_S = 0.15
_KEEP_S = 6 * 3600.0
_KEEP_MAX = 3000
_PAGE = 50

_NUMBER = {"movie": "P4947", "show": "P4983"}
# Wikidata property, job, department.
_CREW = (
    ("P57", "Director", "Directing"),
    ("P58", "Writer", "Writing"),
    ("P344", "Director of Photography", "Camera"),
    ("P86", "Original Music Composer", "Sound"),
    ("P162", "Producer", "Production"),
    ("P170", "Creator", "Creator"),
)
_CAST = "P161"
_ADDED_CREW = frozenset({"P344", "P86"})
_FILM_JOBS = frozenset(
    "Q2526255 Q28389 Q33999 Q10800557 Q10798782 Q2259451 Q3282637 Q222344 Q1415090 Q36834 Q7042855 Q69423232 Q578109"
    " Q245068 Q2405480 Q3455803 Q947873 Q1053574".split()
)
_KEEP_CLAIMS = frozenset(
    "P17 P19 P31 P106 P136 P144 P159 P161 P166 P179 P218 P272 P345 P364 P449 P495 P569 P570 P577 P580 P737 P856 P921"
    " P1476 P1657 P4835 P4947 P4983 P4985 P8600".split()
) | {prop for prop, _job, _dept in _CREW}

# Name: Wikidata numbers, the film genre first. Series use the television ones too.
_GENRES: Dict[str, Tuple[Tuple[int, ...], Tuple[int, ...]]] = {
    "Action": ((188473,), (343782, 188473)),
    "Action & Adventure": ((), (343782, 56064758)),
    "Adventure": ((319221,), (56064758, 319221)),
    "Animation": ((202866,), (117467246, 202866)),
    "Comedy": ((157443,), (9335576, 170238, 157443)),
    "Crime": ((959790,), (9335577, 959790)),
    "Documentary": ((93204,), (133731271, 93204)),
    "Drama": ((130232,), (1366112, 130232)),
    "Family": ((1361932,), (1361932,)),
    "Fantasy": ((157394,), (98526245, 157394)),
    "Film Noir": ((185867,), (185867,)),
    "History": ((17013749,), (20267837, 17013749)),
    "Horror": ((200092,), (20220309, 200092)),
    "Kids": ((), (1273568,)),
    "Musical": ((842256,), (842256,)),
    "Mystery": ((1200678,), (101898470, 1200678)),
    "News": ((), (1358344,)),
    "Reality": ((), (182415,)),
    "Romance": ((1054574,), (84270297, 1054574)),
    "Sci-Fi & Fantasy": ((), (140472311, 98526245)),
    "Science Fiction": ((471839,), (140472311, 471839)),
    "Soap": ((), (23739,)),
    "Talk": ((), (622812,)),
    "Thriller": ((2484376,), (67175872, 2484376)),
    "War": ((369747,), (102245189, 369747)),
    "War & Politics": ((), (102245189, 369747)),
    "Western": ((172980,), (172980,)),
}
_SAME_GENRE = {
    numbers[0]: numbers for pair in _GENRES.values() for numbers in pair if numbers
}
# The genres a title's own genre counts as: a "crime film" answers to both crime entries.
_COUNTS_AS: Dict[int, List[int]] = {}
for _listed, _numbers in _SAME_GENRE.items():
    for _one in _numbers:
        _COUNTS_AS.setdefault(_one, []).append(_listed)
_MINISERIES = 1259759

_lock = threading.Lock()
_pace = threading.Lock()
_last_ask = 0.0
_kept: Dict[str, Tuple[float, Any]] = {}


def forget() -> None:
    with _lock:
        _kept.clear()


def _remembered(key: str) -> Any:
    with _lock:
        found = _kept.get(key)
    return found[1] if found and time.monotonic() - found[0] < _KEEP_S else None


def _remember(key: str, value: Any) -> Any:
    with _lock:
        if len(_kept) >= _KEEP_MAX:
            for old in sorted(_kept, key=lambda k: _kept[k][0])[: _KEEP_MAX // 4]:
                del _kept[old]
        _kept[key] = (time.monotonic(), value)
    return value


def _values(entity: Mapping[str, Any], prop: str) -> List[str]:
    """A property's values, preferred ones first and withdrawn ones left out."""
    found = []
    for claim in (entity.get("claims") or {}).get(prop) or []:
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if claim.get("rank") == "deprecated" or value is None:
            continue
        if isinstance(value, Mapping):
            value = value.get("id") or value.get("time") or value.get("text") or value.get("amount")
        found.append((claim.get("rank") != "preferred", str(value or "")))
    return [value for _, value in sorted(found, key=lambda pair: pair[0]) if value]


def _first(entity: Mapping[str, Any], prop: str) -> str:
    return next(iter(_values(entity, prop)), "")


def _day(value: str) -> str:
    """``+1949-00-00T00:00:00Z`` is a year only: ``1949``."""
    found = re.match(r"\+?(\d{4})-(\d\d)-(\d\d)", value)
    return "-".join(part for part in found.groups() if part != "00") if found else ""


def _first_day(entity: Mapping[str, Any], *props: str) -> str:
    return min((d for prop in props for d in map(_day, _values(entity, prop)) if d), default="")


def _name(entity: Mapping[str, Any]) -> str:
    labels = entity.get("labels") or {}
    for language in ("en", "mul"):
        if (labels.get(language) or {}).get("value"):
            return str(labels[language]["value"])
    return _first(entity, "P1476")


def _address(entity: Mapping[str, Any]) -> str:
    """Its Wikipedia page: the credit that page's text needs."""
    page = str(entity.get("page") or "").replace(" ", "_")
    return f"https://en.wikipedia.org/wiki/{urllib.parse.quote(page)}" if page else ""


def _number(value: Any) -> int:
    text = str(value or "").lstrip("Q")
    return int(text) if text.isdigit() else 0


def _split(ids: Any) -> List[List[int]]:
    """``"1,2|3"``: every group must match, any number within a group may."""
    groups = [[_number(one) for one in group.split("|")] for group in str(ids or "").split(",")]
    return [[n for n in group if n] for group in groups if any(group)]


class FilmReference:
    def __init__(self, timeout: int = 15) -> None:
        self.timeout = timeout

    # -- asking ---------------------------------------------------------------

    def _ask(self, api: str, **params: Any) -> Mapping[str, Any]:
        global _last_ask
        with _pace:
            wait = _last_ask + _PAUSE_S - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_ask = time.monotonic()
        payload = request_json(
            f"{api}?{urllib.parse.urlencode({'format': 'json', **params})}",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=self.timeout,
        )
        if not isinstance(payload, dict) or payload.get("error"):
            # "Too busy" arrives as an ordinary answer.
            problem = payload.get("error") if isinstance(payload, dict) else None
            raise RuntimeError(f"Wikidata: {(problem or {}).get('info') or 'no answer'}")
        return payload

    def _search(
        self, query: str, *, limit: int = _PAGE, offset: int = 0, popular: bool = False
    ) -> Tuple[List[str], int]:
        key = f"search:{query}:{limit}:{offset}:{popular}"
        kept = _remembered(key)
        if kept is not None:
            return kept
        order = {"srsort": "incoming_links_desc"} if popular else {}
        found = self._ask(
            WIKIDATA, action="query", list="search", srsearch=query, srlimit=limit, sroffset=offset, srprop="", **order
        ).get("query") or {}
        ids = [str(hit["title"]) for hit in found.get("search") or []]
        return _remember(key, (ids, int((found.get("searchinfo") or {}).get("totalhits") or len(ids))))

    def _entities(self, ids: Iterable[str]) -> Dict[str, Mapping[str, Any]]:
        wanted = list(dict.fromkeys(i for i in ids if re.fullmatch(r"Q\d+", i)))
        found = {i: kept for i in wanted if (kept := _remembered(f"entity:{i}")) is not None}
        missing = [i for i in wanted if i not in found]
        for start in range(0, len(missing), _PAGE):
            payload = self._ask(
                WIKIDATA,
                action="wbgetentities",
                ids="|".join(missing[start : start + _PAGE]),
                props="labels|aliases|claims|sitelinks",
                languages="en|mul",
            )
            for key, raw in (payload.get("entities") or {}).items():
                if "missing" in raw:
                    continue
                links = raw.get("sitelinks") or {}
                found[key] = _remember(
                    f"entity:{key}",
                    {
                        "id": key,
                        "labels": raw.get("labels") or {},
                        "aliases": [a["value"] for a in (raw.get("aliases") or {}).get("en") or []],
                        "claims": {p: c for p, c in (raw.get("claims") or {}).items() if p in _KEEP_CLAIMS},
                        "fame": len(links),
                        "page": str((links.get("enwiki") or {}).get("title") or ""),
                    },
                )
        return {i: found[i] for i in wanted if i in found}

    def _names(self, ids: Sequence[str]) -> Dict[str, str]:
        return {key: name for key, entity in self._entities(ids).items() if (name := _name(entity))}

    def _openings(self, entities: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
        """The first paragraphs of each one's Wikipedia page, by Wikidata number."""
        pages = {str(e["id"]): str(e["page"]) for e in entities if e.get("page")}
        found = {i: kept for i in pages if (kept := _remembered(f"opening:{i}")) is not None}
        missing = [i for i in pages if i not in found]
        for start in range(0, len(missing), 20):
            group = missing[start : start + 20]
            try:
                payload = self._ask(
                    WIKIPEDIA,
                    action="query",
                    prop="extracts|pageprops",
                    ppprop="wikibase_item",
                    exintro=1,
                    explaintext=1,
                    exlimit=20,
                    redirects=1,
                    titles="|".join(pages[i] for i in group),
                )
            except RuntimeError:
                # The facts are still good without the paragraph.
                break
            for page in ((payload.get("query") or {}).get("pages") or {}).values():
                key = str((page.get("pageprops") or {}).get("wikibase_item") or "")
                if key in pages:
                    found[key] = _remember(f"opening:{key}", str(page.get("extract") or "").strip())
        return found

    # -- shaping --------------------------------------------------------------

    def _work(self, entity: Mapping[str, Any], kind: str, opening: str = "") -> Optional[Dict[str, Any]]:
        number, name = _number(_first(entity, _NUMBER[kind])), _name(entity)
        if not number or not name:
            return None
        released = _first_day(entity, "P577", "P580") if kind == "movie" else _first_day(entity, "P580", "P577")
        return {
            "id": number,
            "wikidata_id": entity["id"],
            "media_type": "movie" if kind == "movie" else "tv",
            "title" if kind == "movie" else "name": name,
            "release_date" if kind == "movie" else "first_air_date": released,
            "overview": opening,
            "source_url": _address(entity),
            "genre_ids": list(
                dict.fromkeys(m for g in map(_number, _values(entity, "P136")) for m in (g, *_COUNTS_AS.get(g, ())))
            ),
            "external_ids": {
                "imdb_id": _first(entity, "P345"),
                "tvdb_id": _number(_first(entity, "P4835")) or None,
            },
            "fame": int(entity.get("fame") or 0),
            "popularity": int(entity.get("fame") or 0),
            "awards": len(_values(entity, "P166")),
        }

    def _works(self, ids: Sequence[str], kind: str, *, openings: bool = True) -> List[Dict[str, Any]]:
        entities = list(self._entities(ids).values())
        text = self._openings(entities[:20]) if openings else {}
        works = (self._work(e, kind, text.get(str(e["id"]), "")) for e in entities)
        return [work for work in works if work]

    def _by_number(self, kind: str, number: int) -> Optional[Mapping[str, Any]]:
        ids, _ = self._search(f"haswbstatement:{_NUMBER[kind]}={int(number)}", limit=1)
        return next(iter(self._entities(ids).values()), None)

    # -- titles ---------------------------------------------------------------

    def poster_url(self, path: Optional[str], size: str = "") -> str:
        """Wikidata has no posters. See ``library/outside_art.py`` for where a card's comes from."""
        return ""

    backdrop_url = profile_url = poster_url

    @staticmethod
    def us_content_rating(payload: Mapping[str, Any]) -> Optional[str]:
        return str(payload.get("content_rating") or "") or None

    @staticmethod
    def youtube_trailer_key(payload: Mapping[str, Any]) -> str:
        return ""

    def _title_page(self, query: str, kind: str) -> Dict[str, Any]:
        words = " ".join(re.findall(r"[\w'’]+", str(query or "")))[:200]
        if not words:
            return {"results": [], "total_results": 0}
        ids, total = self._search(f"{words} haswbstatement:{_NUMBER[kind]}", limit=20)
        return {"results": self._works(ids, kind), "total_results": total}

    def search_movie_page(self, query: str, *, page: int = 1, year: Optional[int] = None) -> Mapping[str, Any]:
        return self._title_page(query, "movie")

    def search_tv_page(self, query: str, *, page: int = 1) -> Mapping[str, Any]:
        return self._title_page(query, "show")

    def search_movie(self, query: str, *, page: int = 1, year: Optional[int] = None) -> List[Mapping[str, Any]]:
        return self._title_page(query, "movie")["results"]

    def search_tv(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        return self._title_page(query, "show")["results"]

    def title_names(self, media_type: str, tmdb_id: int) -> List[str]:
        entity = self._by_number("movie" if media_type == "movie" else "show", tmdb_id)
        if entity is None:
            # Wikidata doesn't know every title, so this is no proof the number is wrong.
            raise RuntimeError("Wikidata has no title with this number")
        names = [_name(entity), *_values(entity, "P1476"), *entity["aliases"]]
        return list(dict.fromkeys(name for name in names if name))

    def _details(self, kind: str, number: int) -> Dict[str, Any]:
        entity = self._by_number(kind, number)
        if entity is None:
            return {}
        work = self._work(entity, kind, self._openings([entity]).get(str(entity["id"]), ""))
        if work is None:
            return {}
        crew = [(person, job) for prop, job, _ in _CREW for person in _values(entity, prop)[:8]]
        cast = _values(entity, _CAST)[:20]
        facts = {prop: _values(entity, prop)[:6] for prop in ("P136", "P364", "P495", "P272", "P449", "P921", "P179", "P1657")}
        names = self._names([p for p, _ in crew] + cast + [v for values in facts.values() for v in values])

        def named(prop: str) -> List[Dict[str, Any]]:
            return [{"id": _number(v), "name": names[v]} for v in facts[prop] if v in names]

        work.update(
            {
                "genres": named("P136"),
                "content_rating": next((n["name"] for n in named("P1657")), ""),
                "original_language": next((n["name"] for n in named("P364")), ""),
                "production_countries": named("P495"),
                "production_companies": named("P272"),
                "networks": named("P449"),
                "keywords": {"keywords": named("P921")},
                "belongs_to_collection": next(iter(named("P179")), None),
                "credits": {
                    "cast": [{"wikidata_id": p, "name": names[p], "character": ""} for p in cast if p in names],
                    "crew": [{"wikidata_id": p, "name": names[p], "job": job} for p, job in crew if p in names],
                },
            }
        )
        return work

    def library_facts(self, media_type: str, *, tmdb_id: Any = None, imdb_id: str = "") -> Dict[str, Any]:
        """What a media server rarely knows about a title: language, composer, camera, series, subjects."""
        kind = "show" if media_type == "show" else "movie"
        entity = self._by_number(kind, _number(tmdb_id)) if _number(tmdb_id) else None
        if entity is None and re.fullmatch(r"tt\d+", imdb_id):
            ids, _ = self._search(f"haswbstatement:P345={imdb_id}", limit=1)
            entity = next(iter(self._entities(ids).values()), None)
        if entity is None:
            return {}
        language, series, page = _first(entity, "P364"), _first(entity, "P179"), str(entity.get("page") or "")
        subjects = _values(entity, "P921")[:10]
        crew = [(p, job, dept) for prop, job, dept in _CREW if prop in _ADDED_CREW for p in _values(entity, prop)[:4]]
        known = self._entities([language, series, *subjects, *(p for p, _, _ in crew)])
        names = {key: _name(one) for key, one in known.items()}
        return {
            "wikidata_id": str(entity["id"]),
            "page": page,
            "language": _first(known.get(language) or {}, "P218"),
            "series": names.get(series, ""),
            "subjects": [names[s] for s in subjects if names.get(s)],
            "categories": self._categories(page) if page else [],
            "people": [
                {
                    "source_id": person,
                    "tmdb_person_id": _number(_first(known[person], "P4985")) or None,
                    "name": names[person],
                    "department": department,
                    "job": job,
                }
                for person, job, department in crew
                if names.get(person)
            ],
        }

    def _categories(self, page: str) -> List[str]:
        found = self._ask(
            WIKIPEDIA, action="query", prop="categories", clshow="!hidden", cllimit="max", redirects=1, titles=page
        )
        return [
            str(one["title"]).partition(":")[2]
            for answer in ((found.get("query") or {}).get("pages") or {}).values()
            for one in answer.get("categories") or []
        ]

    def movie_details(self, tmdb_id: int) -> Mapping[str, Any]:
        return self._details("movie", int(tmdb_id))

    def tv_details(self, tmdb_id: int) -> Mapping[str, Any]:
        return self._details("show", int(tmdb_id))

    # -- finding --------------------------------------------------------------

    def _discover(
        self,
        kind: str,
        *,
        year_from: Any = None,
        year_to: Any = None,
        with_genres: Any = None,
        without_genres: Any = None,
        with_keywords: Any = None,
        without_keywords: Any = None,
        with_companies: Any = None,
        with_type: Any = None,
        page: int = 1,
        awarded: bool = False,
    ) -> List[Dict[str, Any]]:
        def any_of(props: Sequence[str], numbers: Iterable[int]) -> str:
            return "haswbstatement:" + "|".join(f"{p}=Q{n}" for n in numbers for p in props)

        def genre(numbers: Iterable[int]) -> List[int]:
            return list(dict.fromkeys(m for n in numbers for m in _SAME_GENRE.get(n, (n,))))

        terms = [f"haswbstatement:{_NUMBER[kind]}"]
        terms += [any_of(["P136"], genre(group)) for group in _split(with_genres)]
        terms += ["-" + any_of(["P136"], genre(group)) for group in _split(without_genres)]
        terms += [any_of(["P921", "P136"], group) for group in _split(with_keywords)]
        terms += ["-" + any_of(["P921", "P136"], group) for group in _split(without_keywords)]
        terms += [any_of(["P272", "P449"], group) for group in _split(with_companies)]
        if with_type is not None and str(with_type) == "2":
            terms.append(any_of(["P31"], [_MINISERIES]))
        if awarded:
            terms.append("haswbstatement:P166")
        start = int(year_from) if year_from else None
        end = int(year_to) if year_to else None
        if start and not end:
            end = date.today().year
        if start and end and 0 <= end - start <= 12:
            # Descriptions read "1949 film by ...": this narrows the search, the dates below decide.
            terms.append("(" + " OR ".join(str(y) for y in range(start, end + 1)) + ")")
        ids, _ = self._search(" ".join(terms)[:300], offset=(page - 1) * _PAGE, popular=True)
        kept = []
        for work in self._works(ids, kind, openings=False):
            year = _number(str(work.get("release_date") or work.get("first_air_date") or "")[:4])
            if (start or end) and not (year and (start or 0) <= year <= (end or 9999)):
                continue
            kept.append(work)
        text = self._openings(list(self._entities([w["wikidata_id"] for w in kept[:20]]).values()))
        return [{**work, "overview": text.get(work["wikidata_id"], "")} for work in kept]

    def discover_movies(self, *, sort_by: str = "", **filters: Any) -> List[Dict[str, Any]]:
        return self._discover("movie", **filters)

    def discover_tv(self, *, sort_by: str = "", **filters: Any) -> List[Dict[str, Any]]:
        return self._discover("show", **filters)

    def acclaimed(self, media_type: str, *, with_genres: Any = None) -> List[Dict[str, Any]]:
        """Awarded titles that few people write about. A different set each day."""
        kind = "movie" if media_type == "movie" else "show"
        page = 3 + date.today().toordinal() % 8 if not with_genres else 1
        found = self._discover(kind, awarded=True, with_genres=with_genres, page=page)
        if not found and page > 1:
            found = self._discover(kind, awarded=True, with_genres=with_genres)
        return sorted((w for w in found if w["awards"] >= 2), key=lambda w: w["fame"])

    def genre_list_movies(self) -> List[Mapping[str, Any]]:
        return [{"id": films[0], "name": name} for name, (films, _) in _GENRES.items() if films]

    def genre_list_tv(self) -> List[Mapping[str, Any]]:
        return [{"id": series[0], "name": name} for name, (_, series) in _GENRES.items() if series]

    def _lookup(self, name: str) -> List[str]:
        words = str(name or "").strip()[:100]
        if not words:
            return []
        kept = _remembered(f"name:{words.casefold()}")
        if kept is not None:
            return kept
        payload = self._ask(
            WIKIDATA, action="wbsearchentities", search=words, language="en", type="item", limit=10
        )
        return _remember(f"name:{words.casefold()}", [str(hit["id"]) for hit in payload.get("search") or []])

    def _named(self, query: str) -> List[Mapping[str, Any]]:
        return [{"id": _number(i), "name": name} for i, name in self._names(self._lookup(query)).items()]

    def search_keywords(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        return self._named(query)

    def search_company(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        return self._named(query)

    def company_details(self, company_id: int) -> Mapping[str, Any]:
        entity = self._entities([f"Q{int(company_id)}"]).get(f"Q{int(company_id)}")
        if entity is None:
            return {}
        places = self._names([_first(entity, "P159"), _first(entity, "P17")])
        return {
            "id": int(company_id),
            "name": _name(entity),
            "description": self._openings([entity]).get(str(entity["id"]), ""),
            "headquarters": places.get(_first(entity, "P159"), ""),
            "homepage": _first(entity, "P856"),
            "origin_country": places.get(_first(entity, "P17"), ""),
        }

    # -- people ---------------------------------------------------------------

    def search_person(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        people = [
            entity
            for entity in self._entities(self._lookup(query)).values()
            if _values(entity, "P4985") or _FILM_JOBS.intersection(_values(entity, "P106"))
        ]
        people.sort(key=lambda e: -int(e.get("fame") or 0))
        return [{"id": _number(e["id"]), "name": _name(e)} for e in people]

    def person_by_tmdb(self, tmdb_person_id: int) -> int:
        ids, _ = self._search(f"haswbstatement:P4985={int(tmdb_person_id)}", limit=1)
        return _number(ids[0]) if ids else 0

    def person_details(
        self, person_id: int, *, append_to_response: Optional[str] = None
    ) -> Mapping[str, Any]:
        me = f"Q{int(person_id)}"
        entity = self._entities([me]).get(me)
        if entity is None:
            return {}
        cast: List[Dict[str, Any]] = []
        crew: List[Dict[str, Any]] = []
        parts = "|".join(f"{prop}={me}" for prop in (_CAST, *(prop for prop, _, _ in _CREW)))
        weight: Dict[str, int] = {}
        for kind in ("movie", "show"):
            ids, _ = self._search(f"haswbstatement:{_NUMBER[kind]} haswbstatement:{parts}", popular=True)
            for work_id, found in self._entities(ids).items():
                work = self._work(found, kind)
                if work is None:
                    continue
                if me in _values(found, _CAST):
                    cast.append({**work, "character": ""})
                    weight["Acting"] = weight.get("Acting", 0) + 1
                for prop, job, department in _CREW:
                    if me in _values(found, prop):
                        crew.append({**work, "job": job})
                        weight[department] = weight.get(department, 0) + 1
        return {
            "id": int(person_id),
            "wikidata_id": me,
            "name": _name(entity),
            "biography": self._openings([entity]).get(me, ""),
            "source_url": _address(entity),
            "birthday": _first_day(entity, "P569"),
            "deathday": _first_day(entity, "P570") or None,
            "place_of_birth": self._names([_first(entity, "P19")]).get(_first(entity, "P19"), ""),
            "known_for_department": max(weight, key=lambda d: weight[d]) if weight else "",
            "combined_credits": {"cast": cast, "crew": crew},
        }
