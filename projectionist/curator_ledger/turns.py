"""The turn log: what one answer looked up, how long it took and what it cost.

Arguments can hold the person's own words, so they are kept only here, cut short,
and for 30 days. Saved with the answer; an answer nobody received leaves no row.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

from projectionist.telemetry.llm_usage import estimate_usd, parse_token_usage

logger = logging.getLogger(__name__)

RETENTION_DAYS = 30
_MAX_ARGS_CHARS = 1000

ANSWERED = "answered"
OUT_OF_ROUNDS = "out_of_rounds"
STOPPED = "stopped"  # a tool said not to try again


@dataclass
class TurnRecorder:
    user_id: Optional[str]
    session_id: str
    model: str
    started_at: float = field(default_factory=time.time)
    first_token_ms: Optional[int] = None
    rounds: int = 0
    tools: List[Dict[str, Any]] = field(default_factory=list)
    finish: str = ANSWERED
    tokens: Dict[str, Optional[int]] = field(default_factory=dict)
    usd: Optional[float] = 0.0
    _clock: float = field(default_factory=time.monotonic)

    def _elapsed_ms(self) -> int:
        return int((time.monotonic() - self._clock) * 1000)

    def tool(self, name: str, args: Any, ms: int, ok: bool, count: Optional[int]) -> None:
        text = json.dumps(args, default=str, ensure_ascii=False)
        kept = args if len(text) <= _MAX_ARGS_CHARS else {"cut": text[:_MAX_ARGS_CHARS]}
        self.tools.append({"name": name, "args": kept, "ms": ms, "ok": ok, "count": count})

    def first_token(self) -> None:
        if self.first_token_ms is None:
            self.first_token_ms = self._elapsed_ms()

    def usage(self, usage: Optional[Mapping[str, Any]]) -> None:
        """One model call finished. Priced call by call: a long prompt can cost more."""
        self.rounds += 1
        parsed = parse_token_usage(usage)
        for key, value in parsed.items():
            if value is not None:
                self.tokens[key] = (self.tokens.get(key) or 0) + value
        cost = None
        if parsed["prompt_tokens"] is not None:
            cost = estimate_usd(self.model, **parsed)
        # One call without a price makes the whole sum unknown, not smaller.
        self.usd = None if cost is None or self.usd is None else self.usd + cost

    def save(self, db: Any, *, message_id: str, page_context: Any = None) -> None:
        """Never raises."""
        try:
            with db.connect() as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO curator_turns
                        (message_id, user_id, session_id, model, started_at, first_token_ms, total_ms, rounds,
                         tools_json, input_tokens, cached_tokens, cache_write_tokens, output_tokens, usd, finish,
                         about_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        message_id,
                        self.user_id,
                        self.session_id,
                        self.model,
                        self.started_at,
                        self.first_token_ms,
                        self._elapsed_ms(),
                        self.rounds,
                        json.dumps(self.tools, default=str, ensure_ascii=False),
                        self.tokens.get("prompt_tokens"),
                        self.tokens.get("cached_tokens"),
                        self.tokens.get("cache_write_tokens"),
                        self.tokens.get("completion_tokens"),
                        self.usd if self.rounds else None,
                        self.finish,
                        _about_key(conn, page_context),
                    ),
                )
        except Exception:  # noqa: BLE001
            logger.debug("curator turn not recorded", exc_info=True)


def _about_key(conn: Any, page_context: Any) -> Optional[str]:
    """The film, show or episode whose page or player the question was asked from."""
    get = page_context.get if isinstance(page_context, Mapping) else lambda k: getattr(page_context, k, None)
    key = str(get("id") or "").strip()
    if get("type") not in ("title", "episode") or not key:
        return None
    row = conn.execute(
        """
        SELECT rating_key FROM library_items WHERE rating_key = ?
        UNION SELECT rating_key FROM library_episodes WHERE rating_key = ?
        """,
        (key, key),
    ).fetchone()
    return str(row["rating_key"]) if row is not None else None


def start_turn(*, user_id: Optional[str], session_id: str, model: str) -> TurnRecorder:
    return TurnRecorder(user_id=user_id, session_id=session_id, model=str(model or ""))


def prune(db: Any, *, now: Optional[float] = None) -> int:
    cutoff = (time.time() if now is None else float(now)) - RETENTION_DAYS * 86400
    with db.connect() as conn:
        return int(conn.execute("DELETE FROM curator_turns WHERE started_at < ?", (cutoff,)).rowcount or 0)
