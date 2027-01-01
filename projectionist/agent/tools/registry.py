"""Thin ToolRegistry: execute dispatch + youth/card state."""

from __future__ import annotations

import asyncio

from projectionist.agent.tools._helpers import (
    Any,
    Callable,
    Database,
    Dict,
    LibraryFilters,
    List,
    Mapping,
    Optional,
    Sequence,
    Settings,
    TitleCard,
    json,
    logger,
)
from projectionist.agent.tools._definitions import tool_policy_denial
from projectionist.agent.tools.library import LibraryToolsMixin
from projectionist.agent.tools.research import ResearchToolsMixin
from projectionist.agent.tools.memory import MemoryToolsMixin
from projectionist.agent.tools.acquire import AcquireToolsMixin
from projectionist.agent.tools.plex import PlexToolsMixin
from projectionist.agent.tools.reviews import ReviewsToolsMixin
from projectionist.agent.tools.watchlist import WatchlistToolsMixin
from projectionist.agent.tools.lists import ListsToolsMixin
from projectionist.agent.tools.live_channels import LiveChannelsToolsMixin
from projectionist.agent.tools.tonight import TonightToolsMixin

_ASKS_OUTSIDE = frozenset(
    {
        "compare_filmographies",
        "explore_genre",
        "find_collection_gaps",
        "get_title_detail",
        "read_about_film",
        "read_about_subject",
        "recommend_hidden_gems",
        "research_company",
        "research_person",
        "research_title",
        "search_beyond_library",
        "upcoming_premieres",
    }
)


class ToolRegistry(
    LibraryToolsMixin,
    ResearchToolsMixin,
    MemoryToolsMixin,
    AcquireToolsMixin,
    PlexToolsMixin,
    ReviewsToolsMixin,
    WatchlistToolsMixin,
    ListsToolsMixin,
    LiveChannelsToolsMixin,
    TonightToolsMixin,
):
    def __init__(
        self,
        db: Database,
        settings: Settings,
        lens_id: str,
        *,
        user_id: Optional[str] = None,
        seerr_user_id: Optional[int] = None,
        user_role: Optional[str] = None,
        is_youth: bool = False,
        persona_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.lens_id = lens_id
        self.user_id = user_id
        self.seerr_user_id = seerr_user_id
        self.user_role = user_role
        self.is_youth = bool(is_youth)
        self.persona_id = persona_id
        self.session_id = session_id
        self._watch_db: Any = None
        self._cards: List[TitleCard] = []
        # Pages read this turn, shown under the answer.
        self.sources: List[Dict[str, str]] = []
        # (kind, TMDB id) -> title for everything the tools returned this turn.
        self.known_titles: Dict[tuple[str, int], str] = {}
        self._discussed_cards: List[TitleCard] = []
        self._pending_token_entries: List[Dict[str, str]] = []
        self._recommendation_context = False
        self._cleared_discussed_for_targeted_search = False
        self._suggested_replies: List[str] = []
        self._review_conflicts: List[Dict[str, Any]] = []
        self._review_prompts: List[Dict[str, Any]] = []
        # Titles stripped from Youth tool JSON this turn — for post-generation scrub.
        self._youth_blocked_titles: set[str] = set()
        # Year-slice audit label set by query/summarize tools this turn (sticky clear).
        self._turn_audit_label: Optional[str] = None
        # Curator village: at most one sibling consult per user turn.
        self._consult_used = False
        self._persona_consults: List[Dict[str, Any]] = []
        # Structured outcomes for mutating curator actions (e.g. watchlist / list / play).
        self._action_results: List[Dict[str, Any]] = []

    @property
    def watch_db(self) -> Any:
        """The database for anything that reads what was watched: this member's own view.

        ``self.db`` holds the owner's Plex marks. Use it for the collection itself,
        for writes and for shared caches."""
        if self._watch_db is None:
            from projectionist.library.member_library import member_library, reads_as_member

            scoped = reads_as_member(self.settings, self.user_id)
            self._watch_db = member_library(self.db, self.user_id) if scoped else self.db
        return self._watch_db

    def _put_own_marks(self, payload: Any) -> Any:
        if self.watch_db is self.db:
            return payload
        from projectionist.library.member_library import put_own_marks

        return put_own_marks(self.watch_db, payload, [*self._cards, *self._discussed_cards])

    def _deny_personal_mutation_if_gated(self) -> Optional[str]:
        """H5: under multi-user, block personal writes unless the household opts in.

        Single-owner (multi-user off) keeps immediate writes. *arr / Seerr /
        collections stay on the confirm-token path regardless.
        """
        if not self.settings.features.multi_user_enabled:
            return None
        if self.settings.features.agent_may_mutate_personal_data:
            return None
        return json.dumps(
            {
                "error": (
                    "Personal data writes via chat are disabled while multi-user is on. "
                    "An owner can enable “Agent may mutate personal data” in Settings → "
                    "Household, or make the change in the UI."
                ),
                "code": "agent_personal_mutation_gated",
            }
        )

    def _autoconfirms_adds(self) -> bool:
        """Owner let this adult member's Radarr/Sonarr adds skip the confirm."""
        from projectionist import authz

        return authz.caller_autoconfirms_adds(
            self.db,
            self.settings,
            user_id=self.user_id,
            role=self.user_role,
            is_youth=self.is_youth,
        )

    def _youth_memory_paused(self) -> bool:
        from projectionist.youth.memory_policy import curator_memory_paused

        return curator_memory_paused(self.settings, is_youth=self.is_youth)

    def _deny_if_youth_memory_paused(self) -> Optional[str]:
        if not self._youth_memory_paused():
            return None
        from projectionist.youth.memory_policy import YOUTH_MEMORY_OFF_ERROR

        return json.dumps({"error": YOUTH_MEMORY_OFF_ERROR, "code": "youth_memory_off"})

    def _apply_youth_filters(self, filters: LibraryFilters) -> LibraryFilters:
        if not self.is_youth:
            return filters
        from projectionist.youth.apply import apply_youth_gate_to_filters

        class _YouthUser:
            is_youth = True
            id = self.user_id

        from projectionist.youth.grants import above_limit_locked

        return apply_youth_gate_to_filters(
            filters,
            user=_YouthUser(),
            settings=self.settings,
            locked_discovery=above_limit_locked(self.settings),
        )

    def _note_youth_blocked_title(self, title: Any) -> None:
        if not self.is_youth:
            return
        text = str(title or "").strip()
        if text:
            self._youth_blocked_titles.add(text)

    def _title_open_to_youth(self, detail: Any) -> bool:
        """True only when this Youth member may open the title itself."""
        if not self.is_youth:
            return True
        from projectionist.youth.apply import title_allowed_for_user

        if isinstance(detail, Mapping):
            payload = detail
        else:
            payload = {
                "content_rating": getattr(detail, "content_rating", "") or "",
                "rating_key": getattr(detail, "rating_key", "") or "",
            }
        return title_allowed_for_user(
            payload, user=_youth_user(self), settings=self.settings, db=self.db
        )

    def _card_allowed(self, card: TitleCard) -> bool:
        if not self.is_youth:
            return True
        from projectionist.youth.grants import above_limit_locked
        from projectionist.youth.rating_gate import rating_rank

        if self._title_open_to_youth(card):
            return True
        rating = getattr(card, "content_rating", "") or ""
        if above_limit_locked(self.settings) and rating_rank(rating) is not None:
            return True
        return False

    def _lock_card(self, card: TitleCard) -> TitleCard:
        return _maybe_lock_card(self, card)

    def _youth_discovery_items(self, items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Keep allowed titles; turn over-limit rated titles into locked stubs."""
        if not self.is_youth:
            return [dict(item) for item in items if isinstance(item, Mapping)]
        from projectionist.youth.apply import filter_cards_for_youth
        from projectionist.youth.grants import above_limit_locked

        return filter_cards_for_youth(
            [item for item in items if isinstance(item, Mapping)],
            user=_youth_user(self),
            settings=self.settings,
            db=self.db,
            locked_discovery=above_limit_locked(self.settings),
        )

    def _allowed_cards(self, cards: Sequence[TitleCard]) -> List[TitleCard]:
        """Youth-safe subset of ``cards`` — also used to build tool JSON items.

        Tool payloads must be filtered too, not just the rendered cards: an
        over-ceiling title left in the JSON is a title the model can name in prose.
        Locked discovery keeps a stub the member can ask about.
        """
        if not self.is_youth:
            return list(cards)
        allowed: List[TitleCard] = []
        for card in cards:
            if self._card_allowed(card):
                allowed.append(_maybe_lock_card(self, card))
            else:
                self._note_youth_blocked_title(getattr(card, "title", ""))
        return allowed

    def _youth_filter_tool_items(
        self,
        items: Sequence[Mapping[str, Any]],
        *,
        cards: Optional[Sequence[TitleCard]] = None,
    ) -> List[Dict[str, Any]]:
        """Fail-closed Youth filter for external discovery tool JSON items.

        Prefers ``content_rating`` on the item when present; otherwise matches
        ``tmdb_id`` against allowed cards. Unrated / unmatched titles are omitted
        and recorded for the post-generation scrub.
        """
        if not self.is_youth:
            return [dict(item) for item in items if isinstance(item, Mapping)]

        from projectionist.youth.rating_gate import resolve_youth_max_rating

        max_rating = resolve_youth_max_rating(self.settings)
        cards_by_tmdb: Dict[int, TitleCard] = {}
        if cards is not None:
            for card in cards:
                tmdb_id = int(getattr(card, "tmdb_id", 0) or 0)
                if tmdb_id:
                    cards_by_tmdb[tmdb_id] = card

        from projectionist.youth.grants import above_limit_locked, locked_stub
        from projectionist.youth.rating_gate import rating_rank

        kept: List[Dict[str, Any]] = []
        locked = above_limit_locked(self.settings)
        for item in items:
            if not isinstance(item, Mapping):
                continue
            rating = item.get("content_rating")
            if rating is not None and str(rating).strip() != "":
                if self._title_open_to_youth(item):
                    kept.append(dict(item))
                elif locked and rating_rank(rating) is not None:
                    kept.append(locked_stub(item, ceiling=max_rating))
                else:
                    self._note_youth_blocked_title(item.get("title"))
                continue
            tmdb_id = int(item.get("tmdb_id") or 0)
            card = cards_by_tmdb.get(tmdb_id) if tmdb_id else None
            if card is not None and self._card_allowed(card):
                if self._title_open_to_youth(card) or self._title_open_to_youth(item):
                    kept.append(dict(item))
                else:
                    stub_src = dict(item)
                    if not str(stub_src.get("content_rating") or "").strip():
                        stub_src["content_rating"] = getattr(card, "content_rating", "") or ""
                    if not str(stub_src.get("title") or "").strip():
                        stub_src["title"] = getattr(card, "title", "") or ""
                    kept.append(locked_stub(stub_src, ceiling=max_rating))
                continue
            # Unrated / no matching allowed card → fail closed.
            self._note_youth_blocked_title(item.get("title"))
        return kept

    def _offer_card(self, card: TitleCard) -> None:
        if self._card_allowed(card):
            self._cards.append(_maybe_lock_card(self, card))
        else:
            self._note_youth_blocked_title(getattr(card, "title", ""))

    def _register_pending_token(self, token: str, action: str) -> None:
        self._pending_token_entries.append({"token": token, "action": action})

    @property
    def cards(self) -> List[TitleCard]:
        return self._cards

    @property
    def youth_blocked_titles(self) -> List[str]:
        return sorted(self._youth_blocked_titles)

    @property
    def recommendation_context(self) -> bool:
        return self._recommendation_context

    @property
    def discussed_cards(self) -> List[TitleCard]:
        return self._discussed_cards

    @property
    def suggested_replies(self) -> List[str]:
        return self._suggested_replies

    @property
    def pending_tokens(self) -> List[Dict[str, str]]:
        return self._pending_token_entries

    @property
    def review_conflicts(self) -> List[Dict[str, Any]]:
        return self._review_conflicts

    @property
    def review_prompts(self) -> List[Dict[str, Any]]:
        return self._review_prompts

    @property
    def turn_audit_label(self) -> Optional[str]:
        return self._turn_audit_label

    @property
    def persona_consults(self) -> List[Dict[str, Any]]:
        return self._persona_consults

    @property
    def action_results(self) -> List[Dict[str, Any]]:
        return self._action_results

    def record_action_result(
        self,
        *,
        action_type: str,
        status: str = "ok",
        label: str,
        target: Optional[Mapping[str, Any]] = None,
    ) -> None:
        entry: Dict[str, Any] = {
            "type": str(action_type),
            "status": str(status),
            "label": str(label),
        }
        if target:
            entry["target"] = dict(target)
        self._action_results.append(entry)

    def note_turn_audit_label(self, label: Optional[str]) -> None:
        cleaned = str(label or "").strip()
        if cleaned:
            self._turn_audit_label = cleaned

    async def execute(self, name: str, arguments: Mapping[str, Any]) -> str:
        handler: Optional[Callable] = getattr(self, f"_tool_{name}", None)
        if handler is None:
            logger.warning("Unknown agent tool requested: %s", name)
            return json.dumps({"error": f"Unknown tool {name}"})
        denial = tool_policy_denial(
            name,
            self.settings,
            role=self.user_role,
            is_youth=self.is_youth,
            autoconfirm_adds=self._autoconfirms_adds(),
        )
        if denial:
            logger.warning("Agent tool %s refused by policy (role=%s)", name, self.user_role)
            return json.dumps({"error": denial, "code": "agent_tool_not_permitted"})
        logger.debug("Executing tool %s", name)
        try:
            if name in _ASKS_OUTSIDE:
                # These wait on other services. In a thread, they hold up only this reply.
                result = await asyncio.to_thread(lambda: asyncio.run(handler(arguments)))
            else:
                result = await handler(arguments)
            try:
                parsed = json.loads(result)
            except (TypeError, json.JSONDecodeError):
                return result
            from projectionist.agent.title_links import remember_titles

            remember_titles(self.known_titles, parsed)
            if not self.user_id:
                return result
            from projectionist.watch_tracker.store import attach_user_watch_summaries

            adopted = attach_user_watch_summaries(
                self.db,
                parsed,
                user_id=self.user_id,
            )
            return json.dumps(self._put_own_marks(adopted))
        except Exception:
            logger.exception("Tool %s failed", name)
            raise


def _youth_user(registry: Any) -> Any:
    class _YouthUser:
        is_youth = True
        id = getattr(registry, "user_id", "") or ""

    return _YouthUser()


def _maybe_lock_card(registry: Any, card: TitleCard) -> TitleCard:
    if not getattr(registry, "is_youth", False):
        return card
    from projectionist.youth.apply import title_allowed_for_user
    from projectionist.youth.grants import above_limit_locked
    from projectionist.youth.rating_gate import resolve_youth_max_rating

    payload = {
        "content_rating": getattr(card, "content_rating", "") or "",
        "rating_key": getattr(card, "rating_key", "") or "",
        "title": getattr(card, "title", "") or "",
        "year": getattr(card, "year", None),
        "media_type": getattr(card, "media_type", "") or "movie",
        "poster_url": getattr(card, "poster_url", "") or "",
        "backdrop_url": getattr(card, "backdrop_url", "") or "",
    }
    if title_allowed_for_user(
        payload, user=_youth_user(registry), settings=registry.settings, db=registry.db
    ):
        return card
    if not above_limit_locked(registry.settings):
        return card
    ceiling = resolve_youth_max_rating(registry.settings)
    return card.model_copy(
        update={
            "overview": "",
            "genres": [],
            "rating": None,
            "runtime_minutes": None,
            "view_count": 0,
            "view_offset_ms": None,
            "duration_ms": None,
            "tmdb_id": None,
            "tvdb_id": None,
            "in_radarr": False,
            "in_sonarr": False,
            "locked": True,
            "youth_ask": True,
            "above_limit_label": f"above your limit ({ceiling})",
            "recommendation_reason": "",
        }
    )

