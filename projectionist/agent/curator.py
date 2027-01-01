"""Curator agent orchestration."""

from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any, AsyncIterator, Dict, List, Mapping, Optional

from projectionist.agent.providers import get_chat_provider
from projectionist.agent.tools import (
    ToolRegistry,
    build_system_prompt,
    build_tool_definitions,
    fence_tool_result,
)
from projectionist.config_store import Settings, uses_seerr_request_path
from projectionist.curator_ledger import picks, turns
from projectionist.library.db import DEFAULT_LENS_ID, Database
from projectionist.library.db_io import run_db
from projectionist.library.query import resolve_thread_ambient_context_label
from projectionist.models.schemas import TitleCard
from projectionist.privacy.schema import sanitize
from projectionist.telemetry import (
    PURPOSE_CHAT,
    PURPOSE_CHAT_TOOL,
    PURPOSE_WRAP_UP,
)
from projectionist.telemetry.llm_track import tracked_chat, tracked_stream
from projectionist.youth.memory_policy import curator_memory_paused

logger = logging.getLogger(__name__)

# Separates multi-round streamed narration so "…once!Let me…" never glues.
_STREAM_SEGMENT_SEP = "\n\n"


def join_assistant_text_segments(segments: List[str]) -> str:
    """Join multi-round assistant prose with blank lines (never concatenate bare)."""
    parts = [str(part or "").strip() for part in segments if str(part or "").strip()]
    return _STREAM_SEGMENT_SEP.join(parts)


def household_tool_summary(raw: Any, *, limit: int = 160) -> str:
    """Short, household-safe tool activity blurb — no raw JSON dumps or self-talk."""
    text = str(raw or "").strip()
    if not text:
        return ""
    lowered = text.casefold()
    if any(
        needle in lowered
        for needle in (
            "useless junk",
            "inventing ids",
            "wrong id",
            "tracebacks",
            "stack trace",
        )
    ):
        return "Checked results"
    if text.startswith("{") or text.startswith("["):
        try:
            payload = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            payload = None
        if isinstance(payload, list):
            n = len(payload)
            return f"Found {n} title{'s' if n != 1 else ''}"
        if isinstance(payload, dict):
            if payload.get("quote_ok") and payload.get("persona"):
                name = str(payload.get("persona") or "sibling").strip() or "sibling"
                return f"Asked {name}"
            if payload.get("pending") and payload.get("persona"):
                name = str(payload.get("persona") or "sibling").strip() or "sibling"
                return f"Left {name} a message"
            if payload.get("code") == "consult_timeout" or payload.get("busy"):
                return "Sibling busy"
            if str(payload.get("code") or "").startswith("consult_"):
                return "Consult skipped"
            if payload.get("error"):
                return "No confident match"
            count = payload.get("returned")
            if count is None and isinstance(payload.get("items"), list):
                count = len(payload["items"])
            if count is not None:
                try:
                    n = int(count)
                except (TypeError, ValueError):
                    n = None
                if n is not None:
                    return f"Found {n} title{'s' if n != 1 else ''}"
            if payload.get("ok") is True or payload.get("status") == "ok":
                return "Done"
        return "Updated results"
    cleaned = " ".join(text.split())
    if len(cleaned) > limit:
        return cleaned[: max(0, limit - 3)] + "..."
    return cleaned


def _displayable_cards(cards: List[TitleCard]) -> List[TitleCard]:
    """Skip placeholders and collapse duplicate cards by stable media identity."""
    displayable: List[TitleCard] = []
    positions: Dict[str, int] = {}
    for card in cards:
        if not (card.title or card.tmdb_id or card.tvdb_id or card.rating_key):
            continue
        identity = (
            f"{card.media_type}:tmdb:{card.tmdb_id}"
            if card.tmdb_id
            else f"{card.media_type}:tvdb:{card.tvdb_id}"
            if card.tvdb_id
            else f"{card.media_type}:rating:{card.rating_key}"
            if card.rating_key
            else f"{card.media_type}:title:{card.title.strip().casefold()}:{card.year or ''}"
        )
        existing_index = positions.get(identity)
        if existing_index is None:
            positions[identity] = len(displayable)
            displayable.append(card)
        elif card.recommendation_reason and not displayable[existing_index].recommendation_reason:
            displayable[existing_index] = card
    return displayable


def _actionable_recommendation_card(card: TitleCard, registry: ToolRegistry) -> bool:
    """Keep only titles that can actually be added/requested (matches UI add gates)."""
    if card.in_library or card.in_radarr or card.in_sonarr:
        return False
    seerr_path = uses_seerr_request_path(registry.settings, role=registry.user_role or "owner")
    if seerr_path:
        return bool(card.tmdb_id) and card.media_type in {"movie", "show"}
    if card.media_type == "movie":
        return bool(card.tmdb_id)
    if card.media_type == "show":
        # Sonarr add requires tvdb_id — drop TMDB-only shows so Confirm/Expand counts match.
        return bool(card.tvdb_id)
    return False


def _cards_for_response(registry: ToolRegistry) -> List[TitleCard]:
    """Cards shown in title_cards blocks — drop owned/queued titles during add/recommend flows."""
    cards = registry.cards
    if registry.recommendation_context:
        discussed = registry.discussed_cards
        if discussed:
            # Gap/recommendation tools explicitly identify the titles under discussion.
            # Keep actionable adds, plus shows that are true gaps but cannot be added
            # yet (missing TVDB) so the UI can explain instead of silently omitting Add.
            kept: List[TitleCard] = []
            for card in discussed:
                if card.in_library or card.in_radarr or card.in_sonarr:
                    continue
                if _actionable_recommendation_card(card, registry):
                    kept.append(card)
                    continue
                if (
                    card.media_type == "show"
                    and card.tmdb_id
                    and not card.tvdb_id
                    and not uses_seerr_request_path(registry.settings, role=registry.user_role or "owner")
                ):
                    if not str(getattr(card, "add_blocked_reason", "") or "").strip():
                        card.add_blocked_reason = "Can't add — no TVDB id yet"
                    kept.append(card)
            cards = kept
        else:
            # Compatibility for recommendation tools that have not yet been migrated
            # to the discussed-card channel.
            cards = [card for card in cards if _actionable_recommendation_card(card, registry)]
    return _displayable_cards(cards)


def _title_card_blocks(registry: ToolRegistry) -> List[Dict[str, Any]]:
    """Emit one or more title_cards blocks, section-scoped when gaps and owned both appear."""
    displayable = _displayable_cards(registry.cards)
    response_cards = _cards_for_response(registry)
    if not response_cards and not displayable:
        return []

    if registry.recommendation_context and response_cards:
        return [
            {
                "type": "title_cards",
                "heading": "Notable gaps (not in the library)",
                "items": [card.model_dump() for card in response_cards],
            }
        ]

    gaps = [card for card in displayable if not card.in_library]
    owned = [card for card in displayable if card.in_library]
    if gaps and owned:
        return [
            {
                "type": "title_cards",
                "heading": "Notable gaps (not in the library)",
                "items": [card.model_dump() for card in gaps],
            },
            {
                "type": "title_cards",
                "heading": "Already in library",
                "items": [card.model_dump() for card in owned],
            },
        ]
    items = response_cards or displayable
    if not items:
        return []
    return [{"type": "title_cards", "items": [card.model_dump() for card in items]}]


_PICK_NOUN = r"(?:movie|film|show|series|title|pick|documentary|doc|cartoon|episode)"
_PICK_ADJ = r"(?:\w+\s+){0,3}?"
_SINGLE_PICK_RE = re.compile(
    rf"\b(?:just|only)\s+one\b"
    rf"|\ba\s+single\b"
    rf"|\bone\s+{_PICK_ADJ}{_PICK_NOUN}\b"
    rf"|\b(?:pick|recommend|suggest|choose|give|find)\s+(?:me\s+|us\s+)?(?:one|a|an)\s+{_PICK_ADJ}{_PICK_NOUN}\b"
    rf"|\bwhat\s+(?:{_PICK_NOUN}\s+)?should\s+(?:i|we)\s+watch\b",
    re.IGNORECASE,
)
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*|__(.+?)__")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]*)\)")
_TITLE_PATH_RE = re.compile(r"/title/([A-Za-z0-9_:.-]+)")


def is_single_pick_request(user_message: str) -> bool:
    """True when the ask is for one title ("pick a movie", "one show for tonight")."""
    text = str(user_message or "")
    if re.search(r"\b(?:some|few|several|list|options|ideas|\d+)\b", text, re.IGNORECASE):
        return False
    return bool(_SINGLE_PICK_RE.search(text))


def _title_position(haystack: str, title: str) -> Optional[int]:
    cleaned = str(title or "").strip()
    if not cleaned:
        return None
    match = re.search(rf"(?<!\w){re.escape(cleaned)}(?!\w)", haystack, re.IGNORECASE)
    return match.start() if match else None


def _named_card_order(cards: List[Dict[str, Any]], final_text: str) -> List[int]:
    """Indexes of ``cards`` the final text names, in mention order.

    Bold or linked titles win: when the answer marks any title that way, plain
    mentions (often a rejected candidate in the narration) do not count.
    """
    text = str(final_text or "")
    if not text or not cards:
        return []
    emphasised: List[tuple[int, str]] = []
    for match in _BOLD_RE.finditer(text):
        emphasised.append((match.start(), match.group(1) or match.group(2) or ""))
    linked_keys: List[tuple[int, str]] = []
    for match in _LINK_RE.finditer(text):
        emphasised.append((match.start(), match.group(1)))
        path = _TITLE_PATH_RE.search(match.group(2) or "")
        if path:
            linked_keys.append((match.start(), path.group(1)))
    for match in _TITLE_PATH_RE.finditer(text):
        linked_keys.append((match.start(), match.group(1)))

    def positions(source: List[tuple[int, str]]) -> Dict[int, int]:
        found: Dict[int, int] = {}
        for index, card in enumerate(cards):
            title = str(card.get("title") or "")
            key = str(card.get("rating_key") or "")
            for pos, chunk in source:
                if (title and _title_position(chunk, title) is not None) or (key and chunk == key):
                    if index not in found or pos < found[index]:
                        found[index] = pos
        return found

    found = positions(emphasised + linked_keys)
    if not found:
        for index, card in enumerate(cards):
            pos = _title_position(text, str(card.get("title") or ""))
            if pos is not None:
                found[index] = pos
    return [index for index, _ in sorted(found.items(), key=lambda item: item[1])]


def bind_cards_to_answer(
    card_blocks: List[Dict[str, Any]],
    *,
    final_text: str = "",
    user_message: str = "",
) -> List[Dict[str, Any]]:
    """PRD-004: the card strip follows the answer, not the search trace.

    Titles the final text names lead, in mention order. A single-pick ask
    emits exactly one card, the pick, so a discarded candidate never shows.
    """
    if not card_blocks:
        return card_blocks
    flat: List[tuple[int, Dict[str, Any]]] = [
        (block_index, item)
        for block_index, block in enumerate(card_blocks)
        for item in (block.get("items") or [])
    ]
    order = _named_card_order([item for _, item in flat], final_text)
    if not order:
        return card_blocks
    if is_single_pick_request(user_message):
        block_index, pick = flat[order[0]]
        block = {key: value for key, value in card_blocks[block_index].items() if key != "items"}
        block["items"] = [pick]
        block["primary_count"] = 1
        return [block]
    named = set(order)
    lead_block = flat[order[0]][0]
    rebuilt: List[Dict[str, Any]] = []
    for block_index in [lead_block] + [i for i in range(len(card_blocks)) if i != lead_block]:
        block = card_blocks[block_index]
        positions = [i for i, (owner, _) in enumerate(flat) if owner == block_index]
        lead = [i for i in order if i in positions]
        rest = [i for i in positions if i not in named]
        rebuilt.append({**block, "items": [flat[i][1] for i in lead + rest]})
    return rebuilt


def _append_title_card_response_blocks(
    blocks: List[Dict[str, Any]],
    registry: ToolRegistry,
    *,
    default_viewport_title: str = "Results",
    final_text: str = "",
    user_message: str = "",
) -> None:
    card_blocks = bind_cards_to_answer(
        _title_card_blocks(registry), final_text=final_text, user_message=user_message
    )
    if not card_blocks:
        return
    blocks.extend(card_blocks)
    first_items = card_blocks[0].get("items") or []
    viewport_title = (
        str(card_blocks[0].get("heading") or "").strip()
        or ("Recommendations" if registry.recommendation_context else default_viewport_title)
    )
    blocks.append(
        {
            "type": "action_prompt",
            "action": "open_viewport",
            "payload": {"title": viewport_title, "items": first_items},
        }
    )


def _extract_tool_calls(response: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    if "choices" in response:
        message = response["choices"][0]["message"]
        return list(message.get("tool_calls") or [])
    if "content" in response:
        tool_uses = []
        for block in response.get("content") or []:
            if block.get("type") == "tool_use":
                tool_uses.append(
                    {
                        "id": block.get("id"),
                        "function": {
                            "name": block.get("name"),
                            "arguments": json.dumps(block.get("input") or {}),
                        },
                    }
                )
        return tool_uses
    return []


def _assistant_message_from_response(response: Mapping[str, Any]) -> Dict[str, Any]:
    if "choices" in response:
        return dict(response["choices"][0]["message"])
    return {"role": "assistant", "content": response.get("content") or []}


def _extract_text(response: Mapping[str, Any]) -> str:
    if "choices" in response:
        message = response["choices"][0]["message"]
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
            return "".join(parts)
        return str(content or "")
    if "content" in response:
        parts = []
        for block in response.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return ""


# Cap tool↔LLM loops so a bad gap/discover retry spiral cannot leave the UI on
# "Jefferson is thinking" for many minutes (each provider call can take ≤120s).
MAX_TOOL_ROUNDS = 6


def _tool_result_requests_stop(result: str) -> bool:
    """True when a tool JSON payload asks the agent to stop retrying tools."""
    try:
        parsed = json.loads(result)
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(parsed, dict) and bool(parsed.get("stop_retrying"))


def _append_review_prompt_blocks(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> None:
    prompts = registry.review_prompts
    if not prompts:
        return
    if len(prompts) == 1:
        blocks.append({"type": "review_prompt", "content": "", "payload": {"prompt": prompts[0]}})
        return
    blocks.append({"type": "review_batch", "content": "", "payload": {"prompts": prompts}})


def _append_review_conflict_blocks(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> None:
    for conflict in registry.review_conflicts:
        blocks.append({"type": "plex_rating_conflict", "payload": conflict})


def _suggested_reply_block(registry: ToolRegistry) -> Optional[Dict[str, Any]]:
    replies = registry.suggested_replies
    if not isinstance(replies, list):
        replies = []
    replies = [reply for reply in replies if isinstance(reply, str) and reply][:4]
    if not replies and registry.recommendation_context and registry.discussed_cards:
        replies = [
            "Dive deeper into the gaps",
            "Show me where to watch these",
            "Add these to a list",
        ]
    if not replies:
        return None
    return {"type": "suggested_replies", "payload": {"replies": replies}}


def _append_sources_block(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> None:
    """The pages read for this answer. Wikipedia's text asks for this credit."""
    sources = getattr(registry, "sources", None)
    if isinstance(sources, list) and sources:
        blocks.append({"type": "sources", "items": [dict(one) for one in sources[:6]]})


def _append_suggested_reply_block(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> None:
    block = _suggested_reply_block(registry)
    if block:
        blocks.append(block)


def _append_persona_consult_blocks(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> None:
    """Surface quoted village handoffs as structured chat blocks."""
    from projectionist.agent.village import quote_block_from_consult

    for payload in getattr(registry, "persona_consults", ()) or ():
        block = quote_block_from_consult(payload)
        if block:
            blocks.append(block)


def _append_action_result_blocks(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> None:
    """Surface structured curator tool outcomes as persisted ``action_result`` blocks."""
    actions = getattr(registry, "action_results", None)
    if not isinstance(actions, list) or not actions:
        return
    for action in actions:
        if isinstance(action, Mapping) and action.get("type"):
            blocks.append({"type": "action_result", "action": dict(action)})


def _attach_action_results(
    message: Dict[str, Any],
    envelope: Dict[str, Any],
    blocks: List[Dict[str, Any]],
) -> None:
    """Attach structured ``actions`` / ``action`` on both the message and outer payload."""
    from projectionist.library.db._chat import extract_action_results_from_blocks

    actions = extract_action_results_from_blocks(blocks)
    if actions:
        message["actions"] = actions
        message["action"] = actions[0]
        envelope["actions"] = actions
        envelope["action"] = actions[0]


def _sanitize_chat_blocks(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> List[Dict[str, Any]]:
    """Persist and return member-safe message blocks without local media metadata."""
    return sanitize(blocks, audience="member", settings=registry.settings)


async def _check_title_links(blocks: List[Dict[str, Any]], registry: ToolRegistry, db: Database) -> List[Dict[str, Any]]:
    """Point every title link at the title it names (models invent ids)."""
    from projectionist.agent.title_links import remember_titles, repair_blocks, title_lookup

    known = dict(registry.known_titles)
    remember_titles(known, [card.model_dump() for card in registry.cards])
    return await run_db(repair_blocks, blocks, db, lookup=title_lookup(registry.settings), known=known)


def _finalize_chat_blocks(blocks: List[Dict[str, Any]], registry: ToolRegistry) -> List[Dict[str, Any]]:
    """Youth scrub (cards + known blocked titles) then privacy sanitize."""
    # Require an explicit True — MagicMock attributes are truthy and must not
    # trip the Youth scrub in unit tests that stub the registry.
    if getattr(registry, "is_youth", False) is True:
        from projectionist.youth.scrub import scrub_youth_chat_blocks

        blocks = scrub_youth_chat_blocks(
            blocks,
            settings=registry.settings,
            blocked_titles=getattr(registry, "youth_blocked_titles", ()) or (),
            user={"is_youth": True, "id": getattr(registry, "user_id", "") or ""},
            db=getattr(registry, "db", None),
        )
    return _sanitize_chat_blocks(blocks, registry)


class CuratorAgent:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        lens_id: Optional[str] = None,
        *,
        user_id: Optional[str] = None,
        seerr_user_id: Optional[int] = None,
        user_role: Optional[str] = None,
        is_youth: bool = False,
    ) -> None:
        self.db = db
        self.lens_id = lens_id or db.get_active_lens_id() or DEFAULT_LENS_ID
        self.user_id = user_id
        self.seerr_user_id = seerr_user_id
        self.user_role = user_role
        self.is_youth = bool(is_youth)
        # Youth chats never fall through to the household model: either the
        # owner's local route replaces the LLM settings, or no model is called.
        self.youth_chat_notice: Optional[str] = None
        if self.is_youth:
            from projectionist.youth.chat_route import resolve_youth_chat_route

            route = resolve_youth_chat_route(settings)
            if route.settings is not None:
                settings = route.settings
            else:
                self.youth_chat_notice = route.notice
        self.settings = settings
        if self.youth_chat_notice is not None:
            self.provider = None
        else:
            self.provider = (
                get_chat_provider(settings)
                if settings.llm_api_key or settings.llm_provider == "ollama"
                else None
            )

    async def _fallback_run(self, registry: ToolRegistry, user_message: str) -> str:
        lowered = user_message.lower()
        if any(word in lowered for word in ("purge", "remove", "clunker", "space", "delete")):
            await registry.execute("suggest_purge_candidates", {"limit": 10})
            return "Here are titles that may not be worth the drive space based on play history and taste fit."
        if any(word in lowered for word in ("add", "missing", "gap", "recommend", "gem", "70s", "80s", "genre")):
            # Pass the NL ask as query so find_collection_gaps can structure
            # History/miniseries/negations via facets.augment_gaps_args_from_query.
            # Bare media_type=movie dumps popular theatrical discover junk.
            gaps_args: Dict[str, Any] = {"query": user_message}
            if "70s" in lowered:
                gaps_args.update(
                    {"media_type": "movie", "year_from": 1970, "year_to": 1979}
                )
            await registry.execute("find_collection_gaps", gaps_args)
            if registry.cards or registry.discussed_cards:
                return (
                    "I searched for missing titles that fit what you described. "
                    "Review the cards below."
                )
            return (
                "I could not find confident missing titles that match that ask. "
                "Try a more specific genre or brand, or configure an LLM provider "
                "for richer conversation."
            )
        if "watch" in lowered or "tonight" in lowered:
            await registry.execute("search_library", {"query": user_message, "media_type": "movie"})
            return "Based on your library, here are some options worth revisiting tonight."
        await registry.execute("search_library", {"query": user_message})
        return "Here's what I found in your library. Configure an LLM provider for richer conversation."

    def _registry(
        self,
        *,
        persona_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> ToolRegistry:
        return ToolRegistry(
            self.db,
            self.settings,
            self.lens_id,
            user_id=self.user_id,
            seerr_user_id=self.seerr_user_id,
            user_role=self.user_role,
            is_youth=self.is_youth,
            persona_id=persona_id,
            session_id=session_id,
        )

    def _note_answer(
        self,
        session_id: str,
        message_id: str,
        blocks: List[Dict[str, Any]],
        page_context: Optional[Any],
        registry: ToolRegistry,
        turn: Optional[turns.TurnRecorder] = None,
    ) -> None:
        """Tell the ledger about a finished, saved answer. Never raises."""
        if not self.settings.features.curator_ledger:
            return
        if turn is not None:
            turn.save(self.db, message_id=message_id, page_context=page_context)
        picks.record_shown(
            self.db,
            user_id=self.user_id,
            session_id=session_id,
            message_id=message_id,
            surface=picks.surface_for(page_context),
            blocks=blocks,
            cards=registry.cards,
        )

    async def run(
        self,
        session_id: str,
        user_message: str,
        *,
        page_context: Optional[Any] = None,
    ) -> Dict[str, Any]:
        self.db.ensure_chat_session(session_id, self.lens_id, user_id=self.user_id)
        thread_persona_id = self.db.get_thread_persona_id(session_id)
        registry = self._registry(persona_id=thread_persona_id, session_id=session_id)

        if not self.provider:
            if self.youth_chat_notice is not None:
                text = self.youth_chat_notice
            else:
                text = await self._fallback_run(registry, user_message)
            blocks: List[Dict[str, Any]] = [{"type": "text", "content": text}]
            if registry.cards:
                _append_title_card_response_blocks(
                    blocks, registry, final_text=text, user_message=user_message
                )
            _append_sources_block(blocks, registry)
            _append_persona_consult_blocks(blocks, registry)
            _append_review_prompt_blocks(blocks, registry)
            _append_review_conflict_blocks(blocks, registry)
            _append_suggested_reply_block(blocks, registry)
            blocks = _finalize_chat_blocks(blocks, registry)
            user_id = uuid.uuid4().hex
            assistant_id = uuid.uuid4().hex
            self.db.save_chat_message(
                session_id, user_id, "user", [{"type": "text", "content": user_message}], lens_id=self.lens_id
            )
            self.db.maybe_auto_title_thread(session_id, user_message)
            self.db.save_chat_message(session_id, assistant_id, "assistant", blocks, lens_id=self.lens_id)
            self._note_answer(session_id, assistant_id, blocks, page_context, registry)
            from projectionist.agent.village import mark_persona_consults_promised

            mark_persona_consults_promised(session_id, blocks)
            context_label = _sync_thread_context_label(self.db, session_id, registry.turn_audit_label)
            return {
                "session_id": session_id,
                "lens_id": self.lens_id,
                "message": {"id": assistant_id, "role": "assistant", "blocks": blocks, "lens_id": self.lens_id},
                "pending_tokens": registry.pending_tokens,
                "context_label": context_label,
            }

        turn = turns.start_turn(user_id=self.user_id, session_id=session_id, model=self.settings.llm_model)
        history = self.db.chat_history(session_id, limit=20, lens_id=self.lens_id)
        thread_persona_id = self.db.get_thread_persona_id(session_id)
        messages: List[Dict[str, Any]] = [
            {
                "role": "system",
                "content": build_system_prompt(
                    self.db,
                    self.lens_id,
                    persona_id=thread_persona_id,
                    user_id=self.user_id,
                    user_role=self.user_role,
                    is_youth=self.is_youth,
                    memory_paused=curator_memory_paused(self.settings, is_youth=self.is_youth),
                    page_context=page_context,
                    settings=self.settings,
                ),
            }
        ]
        for entry in history:
            text = " ".join(
                block.get("content", "")
                for block in entry.get("blocks", [])
                if block.get("type") == "text"
            )
            if text:
                messages.append({"role": entry["role"], "content": text})
        messages.append({"role": "user", "content": user_message})

        registry = self._registry(persona_id=thread_persona_id, session_id=session_id)
        use_tools = bool(self.settings.llm_api_key or self.settings.llm_provider == "ollama")
        tool_defs = (
            build_tool_definitions(
                self.settings,
                role=self.user_role,
                is_youth=self.is_youth,
                autoconfirm_adds=registry._autoconfirms_adds(),
            )
            if use_tools
            else None
        )
        response = await tracked_chat(
            self.db,
            self.provider,
            messages,
            tools=tool_defs,
            purpose=PURPOSE_CHAT,
            persona_id=thread_persona_id,
            session_id=session_id,
            user_id=self.user_id,
            on_usage=turn.usage,
        )

        # Accumulate prose from the initial response and every tool round so
        # the final text block preserves earlier-round narration instead of
        # keeping only the last response (which is often cards with no text).
        text_segments: List[str] = []

        def _accumulate_response_text(resp: Any) -> None:
            seg = (_extract_text(resp) or "").strip()
            if seg and (not text_segments or text_segments[-1] != seg):
                text_segments.append(seg)

        _accumulate_response_text(response)

        for tool_round in range(MAX_TOOL_ROUNDS):
            tool_calls = _extract_tool_calls(response)
            if not tool_calls:
                break
            messages.append(_assistant_message_from_response(response))
            stop_retrying = False
            for call in tool_calls:
                fn = call.get("function") or {}
                name = fn.get("name")
                args, args_error = _parse_tool_arguments(fn.get("arguments"))
                logger.debug("Agent tool call name=%s args=%s", name, args)
                _t0 = __import__("time").time()
                result = await _execute_tool_safely(registry, str(name), args, args_error)
                _duration_ms = int((__import__("time").time() - _t0) * 1000)
                if _tool_result_requests_stop(result):
                    stop_retrying = True
                try:
                    from projectionist.telemetry import TelemetryIngester

                    result_count = _tool_result_count(result)
                    turn.tool(str(name), args, _duration_ms, not _tool_failed(result), result_count)
                    TelemetryIngester(self.db).record_tool_invocation(
                        tool_name=str(name),
                        duration_ms=_duration_ms,
                        result_count=result_count,
                        session_id=session_id,
                    )
                except Exception:
                    logger.debug("Failed to record tool-invocation telemetry", exc_info=True)
                tool_content = fence_tool_result(str(name), result)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id"),
                        "content": tool_content,
                    }
                )
            # Force a prose wrap-up without tools after fail-closed gap/discover, and
            # when the rounds run out: a reply never ends on "let me try again".
            if stop_retrying:
                turn.finish = turns.STOPPED
            elif tool_round == MAX_TOOL_ROUNDS - 1:
                stop_retrying = True
                turn.finish = turns.OUT_OF_ROUNDS
            next_tools = None if stop_retrying else tool_defs
            response = await tracked_chat(
                self.db,
                self.provider,
                messages,
                tools=next_tools,
                purpose=PURPOSE_WRAP_UP if stop_retrying else PURPOSE_CHAT_TOOL,
                persona_id=thread_persona_id,
                session_id=session_id,
                user_id=self.user_id,
                on_usage=turn.usage,
            )
            _accumulate_response_text(response)
            if stop_retrying:
                break

        text = join_assistant_text_segments(text_segments)
        blocks: List[Dict[str, Any]] = []
        if text:
            blocks.append({"type": "text", "content": text})
        elif registry.cards:
            blocks.append({"type": "text", "content": "Here are the results I found."})
        elif _extract_tool_calls(response):
            blocks.append(
                {
                    "type": "text",
                    "content": (
                        "I looked for matches but could not finish a confident answer. "
                        "Try a more specific title, genre, or brand (for example BBC + Documentary)."
                    ),
                }
            )
        else:
            blocks.append(
                {
                    "type": "text",
                    "content": (
                        "The curator returned an empty response. "
                        "Check your LLM provider, API key, and model ID in Settings."
                    ),
                }
            )
        if registry.cards:
            _append_title_card_response_blocks(
                blocks, registry, final_text=text, user_message=user_message
            )
        _append_sources_block(blocks, registry)
        _append_persona_consult_blocks(blocks, registry)
        _append_action_result_blocks(blocks, registry)
        _append_review_prompt_blocks(blocks, registry)
        _append_review_conflict_blocks(blocks, registry)
        _append_suggested_reply_block(blocks, registry)
        blocks = _finalize_chat_blocks(await _check_title_links(blocks, registry, self.db), registry)

        user_id = uuid.uuid4().hex
        assistant_id = uuid.uuid4().hex
        self.db.save_chat_message(
            session_id, user_id, "user", [{"type": "text", "content": user_message}], lens_id=self.lens_id
        )
        self.db.maybe_auto_title_thread(session_id, user_message)
        self.db.save_chat_message(session_id, assistant_id, "assistant", blocks, lens_id=self.lens_id)
        self._note_answer(session_id, assistant_id, blocks, page_context, registry, turn)
        from projectionist.agent.village import mark_persona_consults_promised

        mark_persona_consults_promised(session_id, blocks)
        context_label = _sync_thread_context_label(self.db, session_id, registry.turn_audit_label)

        message_payload: Dict[str, Any] = {
            "id": assistant_id,
            "role": "assistant",
            "blocks": blocks,
            "lens_id": self.lens_id,
        }
        result_payload: Dict[str, Any] = {
            "session_id": session_id,
            "lens_id": self.lens_id,
            "message": message_payload,
            "pending_tokens": registry.pending_tokens,
            "context_label": context_label,
        }
        _attach_action_results(message_payload, result_payload, blocks)
        return result_payload


def _parse_tool_arguments(raw: Any) -> tuple[Dict[str, Any], Optional[str]]:
    """Parse model-supplied tool arguments without ever raising.

    Truncated / malformed JSON (long ``rating_keys`` lists are a classic) must
    surface as a tool error the model can report — not abort the whole turn.
    """
    try:
        parsed = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}, "Tool arguments were not valid JSON; retry with a smaller, well-formed call."
    if not isinstance(parsed, dict):
        return {}, "Tool arguments must be a JSON object."
    return parsed, None


def _tool_failed(result: str) -> bool:
    try:
        parsed = json.loads(result)
    except (TypeError, ValueError):
        return False
    return isinstance(parsed, dict) and bool(parsed.get("error"))


def _tool_result_count(result: str) -> Optional[int]:
    """How many things a tool found, when its result says or shows it."""
    try:
        parsed = json.loads(result)
        if isinstance(parsed, dict) and "count" in parsed:
            return int(parsed["count"])
    except (TypeError, ValueError):
        return None
    found = parsed.get("items") if isinstance(parsed, dict) else parsed
    return len(found) if isinstance(found, list) else None


async def _execute_tool_safely(
    registry: Any,
    name: str,
    args: Dict[str, Any],
    args_error: Optional[str] = None,
) -> str:
    """Run one tool call; any failure becomes an ``{"error": …}`` tool result.

    An escaped exception used to kill the stream/turn, leaving the chat blank
    after side effects (e.g. a Plex collection) had already happened.
    """
    if args_error:
        return json.dumps({"error": args_error, "ok": False})
    try:
        return await registry.execute(name, args)
    except Exception as error:  # noqa: BLE001
        logger.exception("Agent tool %s raised", name)
        return json.dumps(
            {
                "error": f"{name} failed: {str(error)[:300] or type(error).__name__}",
                "ok": False,
            }
        )


async def stream_agent(
    db: Database,
    settings: Settings,
    session_id: str,
    user_message: str,
    lens_id: Optional[str] = None,
    *,
    user_id: Optional[str] = None,
    seerr_user_id: Optional[int] = None,
    user_role: Optional[str] = None,
    persona_id: Optional[str] = None,
    is_youth: bool = False,
    page_context: Optional[Any] = None,
) -> AsyncIterator[str]:
    """Stream agent responses with true token-by-token LLM streaming.

    Yields newline-delimited JSON events:

    - ``{"type": "token", "content": "…"}`` — incremental text token from the LLM
    - ``{"type": "tool_start", "name": "…", "args": {…}}`` — tool execution begins
    - ``{"type": "tool_result", "name": "…", "summary": "…"}`` — tool execution completed
    - ``{"type": "done", "message": {…}, …}`` — final assembled message

    Tool calls are fully buffered (the agent needs complete results before
    the next LLM turn).  Text responses stream token-by-token.  If the
    provider does not support streaming, the function falls back to the
    buffered ``CuratorAgent.run`` path and simulates token events.
    """
    agent = CuratorAgent(
        db,
        settings,
        lens_id=lens_id,
        user_id=user_id,
        seerr_user_id=seerr_user_id,
        user_role=user_role,
        is_youth=is_youth,
    )
    # A Youth route may have swapped the model config; use the agent's copy.
    settings = agent.settings
    resolved_lens = agent.lens_id

    turn = turns.start_turn(user_id=user_id, session_id=session_id, model=settings.llm_model)

    def _prepare_session() -> None:
        db.ensure_chat_session(session_id, resolved_lens, user_id=user_id, persona_id=persona_id)
        if persona_id:
            db.set_thread_persona(session_id, persona_id)

    await run_db(_prepare_session)

    # --- Build conversation history (sync sqlite off the event loop) ---
    def _load_history() -> tuple:
        return (
            db.chat_history(session_id, limit=20, lens_id=resolved_lens),
            db.get_thread_persona_id(session_id),
        )

    history, thread_persona_id = await run_db(_load_history)
    registry = agent._registry(persona_id=thread_persona_id, session_id=session_id)

    # --- No LLM configured: keyword fallback with simulated streaming ---
    if not agent.provider:
        if agent.youth_chat_notice is not None:
            text = agent.youth_chat_notice
        else:
            text = await agent._fallback_run(registry, user_message)
        async for event in _emit_buffered(
            db, registry, agent, session_id, user_message, text, resolved_lens, page_context,
        ):
            yield event
        return
    messages: List[Dict[str, Any]] = [
        {
            "role": "system",
            "content": build_system_prompt(
                db,
                resolved_lens,
                persona_id=thread_persona_id,
                user_id=user_id,
                user_role=user_role,
                is_youth=is_youth,
                memory_paused=curator_memory_paused(settings, is_youth=is_youth),
                page_context=page_context,
                settings=settings,
            ),
        },
    ]
    for entry in history:
        text = " ".join(
            block.get("content", "")
            for block in entry.get("blocks", [])
            if block.get("type") == "text"
        )
        if text:
            messages.append({"role": entry["role"], "content": text})
    messages.append({"role": "user", "content": user_message})

    tool_defs = (
        build_tool_definitions(
            settings,
            role=user_role,
            is_youth=is_youth,
            autoconfirm_adds=registry._autoconfirms_adds(),
        )
        if (settings.llm_api_key or settings.llm_provider == "ollama")
        else None
    )
    text_segments: List[str] = []
    pending_segment_sep = False
    stream_round = 0
    last_finish_reason = ""

    for tool_round in range(MAX_TOOL_ROUNDS):
        round_text = ""
        last_finish_reason = ""
        current_tool_calls: Dict[int, Dict[str, Any]] = {}
        streamed_any_token = False
        purpose = PURPOSE_CHAT if stream_round == 0 else PURPOSE_CHAT_TOOL
        stream_round += 1

        try:
            async for chunk in tracked_stream(
                db,
                agent.provider,
                messages,
                tools=tool_defs,
                purpose=purpose,
                persona_id=thread_persona_id,
                session_id=session_id,
                user_id=user_id,
                on_usage=turn.usage,
            ):
                choice = (chunk.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                if choice.get("finish_reason"):
                    last_finish_reason = str(choice.get("finish_reason"))

                content = delta.get("content")
                if content:
                    if pending_segment_sep and text_segments:
                        # Live UI concatenates tokens; insert the same separator
                        # final assembly uses so rounds never glue ("once!Let").
                        yield json.dumps({"type": "token", "content": _STREAM_SEGMENT_SEP}) + "\n"
                        pending_segment_sep = False
                    round_text += content
                    streamed_any_token = True
                    turn.first_token()
                    yield json.dumps({"type": "token", "content": content}) + "\n"

                for tc_delta in delta.get("tool_calls") or []:
                    idx = tc_delta.get("index", 0)
                    if idx not in current_tool_calls:
                        current_tool_calls[idx] = {
                            "id": tc_delta.get("id", ""),
                            "name": (tc_delta.get("function") or {}).get("name", ""),
                            "arguments": "",
                        }
                    else:
                        if tc_delta.get("id"):
                            current_tool_calls[idx]["id"] = tc_delta["id"]
                        fn = tc_delta.get("function") or {}
                        if fn.get("name"):
                            current_tool_calls[idx]["name"] = fn["name"]
                    args_frag = (tc_delta.get("function") or {}).get("arguments", "")
                    if args_frag:
                        current_tool_calls[idx]["arguments"] += args_frag
        except Exception as exc:
            if streamed_any_token:
                raise
            logger.warning("Streaming failed, falling back to buffered: %s", exc)
            response = await tracked_chat(
                db,
                agent.provider,
                messages,
                tools=tool_defs,
                purpose=purpose,
                persona_id=thread_persona_id,
                session_id=session_id,
                user_id=user_id,
                on_usage=turn.usage,
                meta={"fallback": "buffered"},
            )
            round_text = _extract_text(response)
            last_finish_reason = str(
                ((response.get("choices") or [{}])[0] or {}).get("finish_reason") or ""
            )
            if round_text:
                if pending_segment_sep and text_segments:
                    yield json.dumps({"type": "token", "content": _STREAM_SEGMENT_SEP}) + "\n"
                    pending_segment_sep = False
                turn.first_token()
                yield json.dumps({"type": "token", "content": round_text}) + "\n"
            for tc in _extract_tool_calls(response):
                fn = tc.get("function") or {}
                idx = len(current_tool_calls)
                current_tool_calls[idx] = {
                    "id": tc.get("id", ""),
                    "name": fn.get("name", ""),
                    "arguments": fn.get("arguments", "{}"),
                }

        # Accumulate prose across every tool round so the persisted/returned
        # text matches what the user actually watched stream. Earlier rounds
        # often narrate ("Let me look…") before a tool call, and a later round
        # may return only cards; keeping just the last round would drop that
        # prose and fall back to the generic placeholder.
        # Guard like _accumulate_response_text: buffered fallback / odd payloads
        # must not AttributeError if round_text is unexpectedly None.
        stripped = (round_text or "").strip()
        if stripped and (not text_segments or text_segments[-1] != stripped):
            text_segments.append(stripped)

        if current_tool_calls:
            tool_calls_list = []
            for idx in sorted(current_tool_calls):
                tc = current_tool_calls[idx]
                tool_calls_list.append({
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["arguments"]},
                })

            assistant_msg: Dict[str, Any] = {"role": "assistant", "content": round_text or None}
            assistant_msg["tool_calls"] = tool_calls_list
            messages.append(assistant_msg)

            stop_retrying = False
            for call in tool_calls_list:
                fn = call.get("function") or {}
                name = fn.get("name", "")
                args, args_error = _parse_tool_arguments(fn.get("arguments"))
                logger.debug("Stream agent tool call name=%s args=%s", name, args)

                brief_args = args if isinstance(args, dict) else {"value": args}
                yield json.dumps({"type": "tool_start", "name": name, "args": brief_args}) + "\n"
                _t0 = __import__("time").time()
                # Tool handlers that hit sqlite/cosine already offload via run_db.
                result = await _execute_tool_safely(registry, str(name), args, args_error)
                _duration_ms = int((__import__("time").time() - _t0) * 1000)
                if _tool_result_requests_stop(result):
                    stop_retrying = True
                try:
                    from projectionist.telemetry import TelemetryIngester

                    result_count = _tool_result_count(result)
                    turn.tool(str(name), args, _duration_ms, not _tool_failed(result), result_count)
                    TelemetryIngester(db).record_tool_invocation(
                        tool_name=str(name),
                        duration_ms=_duration_ms,
                        result_count=result_count,
                        session_id=session_id,
                    )
                except Exception:
                    logger.debug("Failed to record stream tool-invocation telemetry", exc_info=True)
                tool_content = fence_tool_result(str(name), result)
                messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": tool_content})
                summary = household_tool_summary(result)
                yield json.dumps({"type": "tool_result", "name": name, "summary": summary}) + "\n"
            # Next LLM round's tokens need a separator after tool work.
            if text_segments:
                pending_segment_sep = True
            if stop_retrying or tool_round == MAX_TOOL_ROUNDS - 1:
                turn.finish = turns.STOPPED if stop_retrying else turns.OUT_OF_ROUNDS
                # One final prose turn without tools, then end the stream loop.
                # Skip a second paid call when the wrap-up stream already produced
                # a final completion (partial stream + buffered chat was double-pay).
                round_text = ""
                wrap_streamed = False
                try:
                    async for chunk in tracked_stream(
                        db,
                        agent.provider,
                        messages,
                        tools=None,
                        purpose=PURPOSE_WRAP_UP,
                        persona_id=thread_persona_id,
                        session_id=session_id,
                        user_id=user_id,
                        on_usage=turn.usage,
                    ):
                        choice = (chunk.get("choices") or [{}])[0]
                        delta = choice.get("delta") or {}
                        if choice.get("finish_reason"):
                            last_finish_reason = str(choice.get("finish_reason"))
                        content = delta.get("content")
                        if content:
                            if pending_segment_sep and text_segments:
                                yield json.dumps({"type": "token", "content": _STREAM_SEGMENT_SEP}) + "\n"
                                pending_segment_sep = False
                            round_text += content
                            wrap_streamed = True
                            turn.first_token()
                            yield json.dumps({"type": "token", "content": content}) + "\n"
                except Exception as exc:
                    if (round_text or "").strip() or wrap_streamed:
                        logger.warning(
                            "Streaming wrap-up interrupted after tokens; skipping buffered fallback: %s",
                            exc,
                        )
                    else:
                        logger.warning("Streaming wrap-up failed, falling back to buffered: %s", exc)
                        response = await tracked_chat(
                            db,
                            agent.provider,
                            messages,
                            tools=None,
                            purpose=PURPOSE_WRAP_UP,
                            persona_id=thread_persona_id,
                            session_id=session_id,
                            user_id=user_id,
                            on_usage=turn.usage,
                            meta={"fallback": "buffered_wrap_up"},
                        )
                        round_text = _extract_text(response) or ""
                        if round_text:
                            if pending_segment_sep and text_segments:
                                yield json.dumps({"type": "token", "content": _STREAM_SEGMENT_SEP}) + "\n"
                                pending_segment_sep = False
                            turn.first_token()
                            yield json.dumps({"type": "token", "content": round_text}) + "\n"
                stripped = (round_text or "").strip()
                if stripped and (not text_segments or text_segments[-1] != stripped):
                    text_segments.append(stripped)
                break
        else:
            break

    # --- Assemble final message ---
    final_text = join_assistant_text_segments(text_segments)
    blocks: List[Dict[str, Any]] = []
    if final_text:
        text_block: Dict[str, Any] = {"type": "text", "content": final_text}
        if last_finish_reason == "length":
            # The model hit its output ceiling mid-answer; the client offers Continue.
            text_block["truncated"] = True
        blocks.append(text_block)
    elif registry.cards:
        blocks.append({"type": "text", "content": "Here are the results I found."})
    else:
        blocks.append(
            {
                "type": "text",
                "content": (
                    "I looked for matches but could not finish a confident answer. "
                    "Try a more specific title, genre, or brand (for example BBC + Documentary)."
                ),
            }
        )

    if registry.cards:
        _append_title_card_response_blocks(
            blocks, registry, final_text=final_text, user_message=user_message
        )

    _append_sources_block(blocks, registry)
    _append_persona_consult_blocks(blocks, registry)
    _append_action_result_blocks(blocks, registry)
    _append_review_prompt_blocks(blocks, registry)
    _append_review_conflict_blocks(blocks, registry)
    _append_suggested_reply_block(blocks, registry)
    blocks = _finalize_chat_blocks(await _check_title_links(blocks, registry, db), registry)

    user_msg_id = uuid.uuid4().hex
    assistant_id = uuid.uuid4().hex
    context_label = await run_db(
        _persist_stream_turn,
        db,
        session_id,
        user_message,
        user_msg_id,
        assistant_id,
        blocks,
        resolved_lens,
        registry.turn_audit_label,
    )
    from projectionist.agent.village import mark_persona_consults_promised

    mark_persona_consults_promised(session_id, blocks)

    stream_message: Dict[str, Any] = {
        "id": assistant_id,
        "role": "assistant",
        "blocks": blocks,
        "lens_id": resolved_lens,
    }
    done_payload: Dict[str, Any] = {
        "type": "done",
        "message": stream_message,
        "pending_tokens": registry.pending_tokens,
        "lens_id": resolved_lens,
        "context_label": context_label,
    }
    _attach_action_results(stream_message, done_payload, blocks)
    await run_db(agent._note_answer, session_id, assistant_id, blocks, page_context, registry, turn)
    yield json.dumps(done_payload) + "\n"


def _sync_thread_context_label(
    db: Database,
    session_id: str,
    turn_audit_label: Optional[str] = None,
) -> str:
    """Best-effort ambient label sync; never fail the chat turn."""
    try:
        return resolve_thread_ambient_context_label(
            db,
            session_id,
            turn_audit_label=turn_audit_label,
        )
    except Exception:
        logger.debug("Failed to update thread derived-context label", exc_info=True)
        return "General Exploration"


def _persist_stream_turn(
    db: Database,
    session_id: str,
    user_message: str,
    user_msg_id: str,
    assistant_id: str,
    blocks: List[Dict[str, Any]],
    lens_id: str,
    turn_audit_label: Optional[str] = None,
) -> str:
    """Persist a streamed chat turn (runs in a worker thread via ``run_db``)."""
    db.save_chat_message(
        session_id,
        user_msg_id,
        "user",
        [{"type": "text", "content": user_message}],
        lens_id=lens_id,
    )
    db.maybe_auto_title_thread(session_id, user_message)
    db.save_chat_message(session_id, assistant_id, "assistant", blocks, lens_id=lens_id)
    return _sync_thread_context_label(db, session_id, turn_audit_label)


async def _emit_buffered(
    db: Database,
    registry: "ToolRegistry",
    agent: CuratorAgent,
    session_id: str,
    user_message: str,
    text: str,
    lens_id: str,
    page_context: Optional[Any] = None,
) -> AsyncIterator[str]:
    """Simulate token events from a fully-buffered text response."""
    chunk_size = 40
    for i in range(0, len(text), chunk_size):
        yield json.dumps({"type": "token", "content": text[i : i + chunk_size]}) + "\n"

    blocks: List[Dict[str, Any]] = [{"type": "text", "content": text}]
    if registry.cards:
        _append_title_card_response_blocks(
            blocks, registry, final_text=text, user_message=user_message
        )
    _append_sources_block(blocks, registry)
    _append_persona_consult_blocks(blocks, registry)
    _append_action_result_blocks(blocks, registry)
    _append_review_prompt_blocks(blocks, registry)
    _append_review_conflict_blocks(blocks, registry)
    _append_suggested_reply_block(blocks, registry)
    blocks = _finalize_chat_blocks(await _check_title_links(blocks, registry, db), registry)

    user_msg_id = uuid.uuid4().hex
    assistant_id = uuid.uuid4().hex
    context_label = await run_db(
        _persist_stream_turn,
        db,
        session_id,
        user_message,
        user_msg_id,
        assistant_id,
        blocks,
        lens_id,
        registry.turn_audit_label,
    )
    from projectionist.agent.village import mark_persona_consults_promised

    mark_persona_consults_promised(session_id, blocks)

    buffered_message: Dict[str, Any] = {
        "id": assistant_id,
        "role": "assistant",
        "blocks": blocks,
        "lens_id": lens_id,
    }
    buffered_done: Dict[str, Any] = {
        "type": "done",
        "message": buffered_message,
        "pending_tokens": registry.pending_tokens,
        "lens_id": lens_id,
        "context_label": context_label,
    }
    _attach_action_results(buffered_message, buffered_done, blocks)
    await run_db(agent._note_answer, session_id, assistant_id, blocks, page_context, registry)
    yield json.dumps(buffered_done) + "\n"
