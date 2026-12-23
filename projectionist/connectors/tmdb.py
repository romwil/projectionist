"""TMDB API client for discovery and metadata."""

from __future__ import annotations

import urllib.parse
from typing import Any, List, Mapping, Optional

from projectionist.connectors.http import request_json


class TMDBClient:
    BASE = "https://api.themoviedb.org/3"
    IMAGE_BASE = "https://image.tmdb.org/t/p"

    def __init__(self, api_key: str, timeout: int = 30) -> None:
        self.api_key = api_key
        self.timeout = timeout

    def _url(self, path: str, **params: Any) -> str:
        query = {"api_key": self.api_key, **params}
        encoded = urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        return f"{self.BASE}{path}?{encoded}"

    def poster_url(self, path: Optional[str], size: str = "w500") -> str:
        if not path:
            return ""
        return f"{self.IMAGE_BASE}/{size}{path}"

    def backdrop_url(self, path: Optional[str], size: str = "w1280") -> str:
        if not path:
            return ""
        return f"{self.IMAGE_BASE}/{size}{path}"

    def _search(self, path: str, query: str, *, page: int = 1, year: Optional[int] = None) -> Mapping[str, Any]:
        params: dict[str, Any] = {"query": query, "page": page}
        if year is not None:
            params["year"] = year
        payload = request_json(self._url(path, **params), timeout=self.timeout)
        return payload if isinstance(payload, dict) else {}

    def search_movie(self, query: str, *, page: int = 1, year: Optional[int] = None) -> List[Mapping[str, Any]]:
        return self._search("/search/movie", query, page=page, year=year).get("results", [])

    def search_movie_page(self, query: str, *, page: int = 1, year: Optional[int] = None) -> Mapping[str, Any]:
        return self._search("/search/movie", query, page=page, year=year)

    def search_tv(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        return self._search("/search/tv", query, page=page).get("results", [])

    def search_tv_page(self, query: str, *, page: int = 1) -> Mapping[str, Any]:
        return self._search("/search/tv", query, page=page)

    def search_person(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        return self._search("/search/person", query, page=page).get("results", [])

    def title_names(self, media_type: str, tmdb_id: int) -> List[str]:
        """Every name an id goes by: its title, original title and alternatives."""
        path = "tv" if media_type == "show" else "movie"
        payload = request_json(
            self._url(f"/{path}/{int(tmdb_id)}", append_to_response="alternative_titles"), timeout=self.timeout
        )
        if not isinstance(payload, dict):
            return []
        names = [payload.get(key) for key in ("title", "original_title", "name", "original_name")]
        other = payload.get("alternative_titles") or {}
        names += [row.get("title") for row in (other.get("titles") or other.get("results") or [])]
        return [str(name) for name in names if name]

    def movie_details(self, tmdb_id: int) -> Mapping[str, Any]:
        payload = request_json(
            self._url(
                f"/movie/{tmdb_id}",
                append_to_response="credits,keywords,external_ids,videos,release_dates",
            ),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def tv_details(self, tmdb_id: int) -> Mapping[str, Any]:
        payload = request_json(
            self._url(
                f"/tv/{tmdb_id}",
                append_to_response="credits,keywords,external_ids,videos,content_ratings",
            ),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def tv_season_details(self, tmdb_id: int, season_number: int) -> Mapping[str, Any]:
        """One season: each episode's still, overview, guest stars and crew."""
        payload = request_json(
            self._url(f"/tv/{int(tmdb_id)}/season/{int(season_number)}"),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def person_details(
        self,
        person_id: int,
        *,
        append_to_response: Optional[str] = None,
    ) -> Mapping[str, Any]:
        params: dict[str, Any] = {}
        if append_to_response:
            params["append_to_response"] = append_to_response
        payload = request_json(
            self._url(f"/person/{int(person_id)}", **params),
            timeout=self.timeout,
        )
        return payload if isinstance(payload, dict) else {}

    def company_details(self, company_id: int) -> Mapping[str, Any]:
        payload = request_json(self._url(f"/company/{int(company_id)}"), timeout=self.timeout)
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def filmography_total_from_combined_credits(payload: Mapping[str, Any]) -> Optional[int]:
        """Count unique movie+TV credits from a person payload with combined_credits."""
        block = payload.get("combined_credits") if isinstance(payload, dict) else None
        if not isinstance(block, dict):
            return None
        seen: set[str] = set()
        for key in ("cast", "crew"):
            entries = block.get(key)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                media = str(entry.get("media_type") or "").strip().lower()
                credit_id = entry.get("id")
                if credit_id is None:
                    continue
                seen.add(f"{media}:{int(credit_id)}")
        return len(seen) if seen else 0

    def profile_url(self, path: Optional[str], size: str = "w185") -> str:
        return self.poster_url(path, size=size)

    @staticmethod
    def youtube_trailer_key(payload: Mapping[str, Any]) -> str:
        """Pick the best YouTube trailer key from a TMDB details/videos payload."""
        videos = payload.get("videos") if isinstance(payload, dict) else None
        results = videos.get("results") if isinstance(videos, dict) else None
        if not isinstance(results, list):
            return ""
        candidates: List[Mapping[str, Any]] = []
        for entry in results:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("site") or "").lower() != "youtube":
                continue
            key = str(entry.get("key") or "").strip()
            if not key:
                continue
            candidates.append(entry)
        if not candidates:
            return ""

        def rank(entry: Mapping[str, Any]) -> tuple:
            kind = str(entry.get("type") or "").lower()
            official = 1 if entry.get("official") else 0
            type_score = 3 if kind == "trailer" else 2 if kind == "teaser" else 1
            lang = str(entry.get("iso_639_1") or "").lower()
            lang_score = 2 if lang == "en" else 1 if lang else 0
            return (type_score, official, lang_score)

        best = max(candidates, key=rank)
        return str(best.get("key") or "").strip()

    @staticmethod
    def us_content_rating(payload: Mapping[str, Any]) -> str:
        """US MPAA / TV parental rating from a TMDB details payload.

        Movies use ``release_dates`` (prefer theatrical); TV uses ``content_ratings``.
        """
        if not isinstance(payload, dict):
            return ""

        release_dates = payload.get("release_dates")
        if isinstance(release_dates, dict):
            results = release_dates.get("results")
            if isinstance(results, list):
                for country in results:
                    if not isinstance(country, dict):
                        continue
                    if str(country.get("iso_3166_1") or "").upper() != "US":
                        continue
                    releases = country.get("release_dates")
                    if not isinstance(releases, list):
                        break
                    theatrical = ""
                    any_cert = ""
                    for entry in releases:
                        if not isinstance(entry, dict):
                            continue
                        cert = str(entry.get("certification") or "").strip()
                        if not cert:
                            continue
                        if not any_cert:
                            any_cert = cert
                        # TMDB type 3 = theatrical
                        try:
                            release_type = int(entry.get("type") or 0)
                        except (TypeError, ValueError):
                            release_type = 0
                        if release_type == 3:
                            theatrical = cert
                            break
                    return theatrical or any_cert

        content_ratings = payload.get("content_ratings")
        if isinstance(content_ratings, dict):
            results = content_ratings.get("results")
            if isinstance(results, list):
                for entry in results:
                    if not isinstance(entry, dict):
                        continue
                    if str(entry.get("iso_3166_1") or "").upper() != "US":
                        continue
                    return str(entry.get("rating") or "").strip()

        return str(payload.get("content_rating") or "").strip()

    def discover_movies(
        self,
        *,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        with_genres: Optional[str] = None,
        without_genres: Optional[str] = None,
        with_keywords: Optional[str] = None,
        without_keywords: Optional[str] = None,
        with_companies: Optional[str] = None,
        sort_by: str = "popularity.desc",
        page: int = 1,
    ) -> List[Mapping[str, Any]]:
        params: dict[str, Any] = {"sort_by": sort_by, "page": page}
        if year_from:
            params["primary_release_date.gte"] = f"{year_from}-01-01"
        if year_to:
            params["primary_release_date.lte"] = f"{year_to}-12-31"
        if with_genres:
            params["with_genres"] = with_genres
        if without_genres:
            params["without_genres"] = without_genres
        if with_keywords:
            params["with_keywords"] = with_keywords
        if without_keywords:
            params["without_keywords"] = without_keywords
        if with_companies:
            params["with_companies"] = with_companies
        payload = request_json(self._url("/discover/movie", **params), timeout=self.timeout)
        return payload.get("results", []) if isinstance(payload, dict) else []

    def discover_tv(
        self,
        *,
        year_from: Optional[int] = None,
        year_to: Optional[int] = None,
        with_genres: Optional[str] = None,
        without_genres: Optional[str] = None,
        with_keywords: Optional[str] = None,
        without_keywords: Optional[str] = None,
        with_companies: Optional[str] = None,
        with_networks: Optional[str] = None,
        with_type: Optional[str] = None,
        sort_by: str = "popularity.desc",
        page: int = 1,
    ) -> List[Mapping[str, Any]]:
        params: dict[str, Any] = {"sort_by": sort_by, "page": page}
        if year_from:
            params["first_air_date.gte"] = f"{year_from}-01-01"
        if year_to:
            params["first_air_date.lte"] = f"{year_to}-12-31"
        if with_genres:
            params["with_genres"] = with_genres
        if without_genres:
            params["without_genres"] = without_genres
        if with_keywords:
            params["with_keywords"] = with_keywords
        if without_keywords:
            params["without_keywords"] = without_keywords
        if with_companies:
            params["with_companies"] = with_companies
        if with_networks:
            params["with_networks"] = with_networks
        if with_type:
            params["with_type"] = with_type
        payload = request_json(self._url("/discover/tv", **params), timeout=self.timeout)
        return payload.get("results", []) if isinstance(payload, dict) else []

    def search_company(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        """Search TMDB production companies by text. Returns list of {id, name} dicts."""
        payload = request_json(
            self._url("/search/company", query=query, page=page), timeout=self.timeout
        )
        return payload.get("results", []) if isinstance(payload, dict) else []

    def movie_keywords(self, tmdb_id: int) -> List[str]:
        payload = request_json(self._url(f"/movie/{tmdb_id}/keywords"), timeout=self.timeout)
        if not isinstance(payload, dict):
            return []
        return [k.get("name", "") for k in payload.get("keywords", []) if k.get("name")]

    def search_keywords(self, query: str, *, page: int = 1) -> List[Mapping[str, Any]]:
        """Search TMDB keywords by text. Returns list of {id, name} dicts."""
        payload = request_json(
            self._url("/search/keyword", query=query, page=page), timeout=self.timeout
        )
        return payload.get("results", []) if isinstance(payload, dict) else []

    def genre_list_movies(self) -> List[Mapping[str, Any]]:
        payload = request_json(self._url("/genre/movie/list"), timeout=self.timeout)
        return payload.get("genres", []) if isinstance(payload, dict) else []

    def genre_list_tv(self) -> List[Mapping[str, Any]]:
        payload = request_json(self._url("/genre/tv/list"), timeout=self.timeout)
        return payload.get("genres", []) if isinstance(payload, dict) else []
