"""Chat replies as one reader may see them.

Replies are saved without play IDs (``rating_key``). They are added here, on the
way out, by the rule title pages use (``library_privacy``): owners and members get
them, a Youth member only for titles they may open or ask for, guests never.
Looking them up each time also means a changed limit or grant counts at once.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

from projectionist.config_store import Settings
from projectionist.web.library_privacy import library_audience
from projectionist.youth.scrub import scrub_youth_history_messages


def _play_key(db: Any, card: Mapping[str, Any]) -> str:
    kind = str(card.get("media_type") or "movie")
    row = None
    if card.get("tmdb_id"):
        row = db.library_item_by_tmdb(int(card["tmdb_id"]), kind)
    if row is None and kind == "show" and card.get("tvdb_id"):
        row = db.library_item_by_tvdb(int(card["tvdb_id"]))
    if row is None and card.get("locked") and card.get("year"):
        # A locked card is saved with its title and year only.
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT rating_key FROM library_items WHERE media_type = ? AND title = ? AND year = ? LIMIT 2",
                (kind, str(card.get("title") or ""), card["year"]),
            ).fetchall()
        row = rows[0] if len(rows) == 1 else None
    return str(row["rating_key"] or "") if row is not None else ""


def messages_for(
    messages: Iterable[Mapping[str, Any]], *, db: Any, settings: Settings, user: Any
) -> List[Dict[str, Any]]:
    """Copies of ``messages`` with play IDs this reader may have, behind the Youth gate."""
    may_play = library_audience(settings, user) == "owner" or getattr(user, "role", "") == "member"
    found: Dict[Any, str] = {}

    def with_key(card: Any) -> Any:
        if not isinstance(card, Mapping):
            return card
        out = {k: v for k, v in card.items() if k != "rating_key"}
        if may_play and (card.get("in_library") or card.get("locked")):
            same = tuple(card.get(k) for k in ("media_type", "tmdb_id", "tvdb_id", "title", "year"))
            if same not in found:
                found[same] = _play_key(db, card)
            if found[same]:
                out["rating_key"] = found[same]
        return out

    def with_keys(block: Any) -> Any:
        if not isinstance(block, Mapping):
            return block
        if block.get("type") == "title_cards":
            return {**block, "items": [with_key(card) for card in block.get("items") or []]}
        payload = block.get("payload")
        if block.get("type") == "action_prompt" and isinstance(payload, Mapping) and payload.get("items"):
            return {**block, "payload": {**payload, "items": [with_key(c) for c in payload["items"]]}}
        return block

    filled = [
        {**m, "blocks": [with_keys(b) for b in m["blocks"]]} if isinstance(m.get("blocks"), list) else dict(m)
        for m in messages
    ]
    # Last, so a card the reader may not open leaves with its ID.
    return scrub_youth_history_messages(filled, user=user, settings=settings, db=db)


def message_for(message: Any, *, db: Any, settings: Settings, user: Any) -> Optional[Any]:
    """One new answer, as its reader may see it."""
    if not isinstance(message, Mapping):
        return message
    return messages_for([message], db=db, settings=settings, user=user)[0]
