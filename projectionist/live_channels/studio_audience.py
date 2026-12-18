"""Live Studio · who can watch a channel (phase 4), beyond youth-safe.

A channel's ``rules.audience`` is ``{"user_ids": [...]}`` when the owner chose
members; with no rule, everyone in the household can watch. Owners always see
every channel. Youth members still need a youth-safe channel on top of this.
Hidden channels leave the guide and on-now rows, and tuning, streaming,
captions and "why" answer 404 as if the channel weren't there.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any, Mapping, Optional, Set

logger = logging.getLogger(__name__)


def audience_ids(rules: Any) -> Optional[Set[str]]:
    """The chosen members, or None when everyone can watch."""
    raw = rules.get("audience") if isinstance(rules, Mapping) else None
    if not isinstance(raw, Mapping) or not isinstance(raw.get("user_ids"), list):
        return None
    return {str(u) for u in raw["user_ids"] if str(u)}


def _field(user: Any, key: str) -> str:
    value = user.get(key) if isinstance(user, Mapping) else getattr(user, key, "")
    return str(value or "")


def is_owner(user: Any) -> bool:
    return _field(user, "role") == "owner"


def can_watch(channel: Mapping[str, Any], user: Any) -> bool:
    if user is None or is_owner(user):
        return True
    chosen = audience_ids(channel.get("rules"))
    return chosen is None or _field(user, "id") in chosen


def hidden_channel_ids(settings: Any, user: Any) -> Set[str]:
    """Live Studio channels this member can't watch (empty for owners, or with Live Studio off)."""
    from projectionist.live_channels import studio_store
    from projectionist.live_channels.native_schedule import studio_enabled

    if user is None or is_owner(user) or not studio_enabled(settings):
        return set()
    try:
        with studio_store.connect_ro(settings) as conn:
            if conn is None or not studio_store.tables_ready(conn):
                return set()
            rows = studio_store.list_channels(conn)
    except sqlite3.Error as error:
        logger.warning("Live Studio audience unreadable: %s", error)
        return set()
    return {str(row["id"]) for row in rows if not can_watch(row, user)}
