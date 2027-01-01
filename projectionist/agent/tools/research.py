"""Research-domain agent tools (title / person / company / filmography)."""

from __future__ import annotations

from typing import Callable
from urllib.parse import unquote

from projectionist.agent.tools._helpers import (
    Any,
    List,
    Mapping,
    Optional,
    TitleCard,
    _append_recommendation_cards,
    compare_filmographies,
    json,
    logger,
    research_company,
    research_person,
    research_title,
)
from projectionist.library.shelf import read_film, read_subject, source


class ResearchToolsMixin:
    async def _tool_research_title(self, args: Mapping[str, Any]) -> str:
        """Return source-attributed enrichment without exposing local file metadata."""
        film = self._film_asked_about(args)
        if "error" in film:
            return json.dumps(film)
        result = research_title(
            self.settings,
            db=self.db,
            library_item_id=film["item_id"],
            **{key: film[key] for key in ("title", "year", "media_type", "tmdb_id", "tvdb_id", "imdb_id")},
        )
        self._note_research_activity(result)
        self._credit(result.get("plot") or {})
        return json.dumps(result)

    def _film_asked_about(self, args: Mapping[str, Any]) -> dict[str, Any]:
        """The title a call names, filled in from the library when we own it, or an ``error``."""
        row = self._resolve_seed_library_row(args)
        title = str(args.get("title") or "").strip()
        year = args.get("year")
        media_type = str(args.get("media_type") or "movie").strip().lower()
        tmdb_id = args.get("tmdb_id")
        tvdb_id = args.get("tvdb_id")
        imdb_id = str(args.get("imdb_id") or "").strip()
        if row is not None:
            title = str(row["title"] or title)
            year = row["year"] if row["year"] is not None else year
            media_type = str(row["media_type"] or media_type)
            tmdb_id = row["tmdb_id"] if row["tmdb_id"] is not None else tmdb_id
            tvdb_id = row["tvdb_id"] if row["tvdb_id"] is not None else tvdb_id
            imdb_id = str(row["imdb_id"] or imdb_id)
        if not title:
            return {"error": "Provide a library item_id or title"}
        try:
            year_int = int(year) if year is not None else None
            tmdb_int = int(tmdb_id) if tmdb_id is not None else None
            tvdb_int = int(tvdb_id) if tvdb_id is not None else None
        except (TypeError, ValueError):
            return {"error": "year, tmdb_id, and tvdb_id must be integers"}
        return {
            "item_id": int(row["id"]) if row is not None else None,
            "title": title,
            "year": year_int,
            "media_type": media_type,
            "tmdb_id": tmdb_int,
            "tvdb_id": tvdb_int,
            "imdb_id": imdb_id,
            "rating_key": str(row["rating_key"] or "") if row is not None else "",
            "content_rating": str(row["content_rating"] or "") if row is not None else "",
        }

    def _may_read_about(self, film: dict[str, Any]) -> bool:
        if not self.is_youth:
            return True
        from projectionist.library.outside_art import outside_rating
        from projectionist.youth.apply import title_allowed_for_user

        if film["item_id"] is None and film["tmdb_id"]:
            film["content_rating"] = outside_rating(self.settings, film["media_type"], film["tmdb_id"])
        user = {"is_youth": True, "id": self.user_id or ""}
        return title_allowed_for_user(film, user=user, settings=self.settings, db=self.db)

    def _reading(self, read: Callable[[], Optional[dict[str, Any]]]) -> str:
        """One lookup on the shelf. What was read is credited under the answer."""
        try:
            found = read()
        except RuntimeError:
            return json.dumps({"error": "Wikipedia can't be reached right now. Say so; don't answer from memory as fact."})
        if not found:
            return json.dumps({"error": "No page found. Say you have no source for this."})
        self._credit({"source_url": found["source"]["url"]})
        return json.dumps(found)

    def _credit(self, text: Mapping[str, Any]) -> None:
        """Wikipedia's words may be used only with a link to the page they came from."""
        page = str(text.get("source_url") or "").partition("en.wikipedia.org/wiki/")[2]
        if page and (credit := source(unquote(page).replace("_", " "))) not in self.sources:
            self.sources.append(credit)

    async def _tool_read_about_film(self, args: Mapping[str, Any]) -> str:
        film = self._film_asked_about(args)
        if "error" in film:
            return json.dumps(film)
        if not self._may_read_about(film):
            return json.dumps({"error": "This title is above this member's limit."})
        return self._reading(lambda: read_film(self.db, film, str(args.get("about") or "")))

    async def _tool_read_about_subject(self, args: Mapping[str, Any]) -> str:
        return self._reading(lambda: read_subject(self.db, str(args.get("subject") or "")))

    async def _tool_research_person(self, args: Mapping[str, Any]) -> str:
        name = str(args.get("name") or "").strip()
        if not name:
            return json.dumps({"error": "Provide a person name"})
        try:
            tmdb_id = int(args["tmdb_id"]) if args.get("tmdb_id") is not None else None
        except (TypeError, ValueError):
            return json.dumps({"error": "tmdb_id must be an integer"})
        result = research_person(self.settings, name=name, tmdb_id=tmdb_id, db=self.db)
        self._note_research_activity(result)
        self._register_filmography_gap_cards(result)
        self._credit(result.get("profile") or {})
        return json.dumps(result)

    async def _tool_research_company(self, args: Mapping[str, Any]) -> str:
        name = str(args.get("name") or "").strip()
        if not name:
            return json.dumps({"error": "Provide a company name"})
        result = research_company(self.settings, name=name, db=self.db)
        self._note_research_activity(result)
        return json.dumps(result)

    async def _tool_compare_filmographies(self, args: Mapping[str, Any]) -> str:
        def resolve(prefix: str) -> tuple[str, Optional[int]]:
            raw = args.get(f"{prefix}_tmdb_id")
            return str(args.get(f"{prefix}_name") or "").strip(), int(raw) if raw is not None else None
        try:
            left_name, left_id = resolve("left")
            right_name, right_id = resolve("right")
        except (TypeError, ValueError):
            return json.dumps({"error": "person TMDB ids must be integers"})
        if not left_name or not right_name:
            return json.dumps({"error": "Provide both person names"})
        left = research_person(self.settings, name=left_name, tmdb_id=left_id, db=self.db)
        right = research_person(self.settings, name=right_name, tmdb_id=right_id, db=self.db)
        self._note_research_activity(left)
        self._note_research_activity(right)
        return json.dumps(compare_filmographies(left, right))

    def _note_research_activity(self, result: Optional[Mapping[str, Any]]) -> None:
        """Best-effort: mark a just-researched entity as discussed. Never raises."""
        if not isinstance(result, Mapping):
            return
        memory = result.get("memory") if isinstance(result.get("memory"), Mapping) else None
        entity_id = str((memory or {}).get("entity_id") or "").strip()
        try:
            if entity_id:
                self.db.record_entity_discussion(entity_id)
        except Exception:
            logger.debug("Could not record research activity", exc_info=True)

    def _register_filmography_gap_cards(self, result: Mapping[str, Any]) -> None:
        """Push missing filmography titles into discussed cards for section-aware rails."""
        filmography = result.get("filmography") if isinstance(result.get("filmography"), list) else []
        gap_cards: List[TitleCard] = []
        for entry in filmography:
            if not isinstance(entry, Mapping):
                continue
            if entry.get("in_library"):
                continue
            tmdb_id = entry.get("tmdb_id")
            if tmdb_id is None:
                continue
            year_raw = str(entry.get("year") or "").strip()
            year = int(year_raw) if year_raw.isdigit() else None
            media_type = "show" if str(entry.get("media_type") or "") == "show" else "movie"
            gap_cards.append(
                TitleCard(
                    media_type=media_type,
                    title=str(entry.get("title") or "Untitled"),
                    year=year,
                    tmdb_id=int(tmdb_id),
                    in_library=False,
                    in_radarr=bool(entry.get("in_radarr")),
                    in_sonarr=bool(entry.get("in_sonarr")),
                )
            )
            if len(gap_cards) >= 40:
                break
        if gap_cards:
            _append_recommendation_cards(self, gap_cards)

