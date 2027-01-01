"""Weekly curator line for Profile. Generated off the request path."""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from projectionist.async_bridge import run_sync
from projectionist.config_store import Settings, validate_llm_settings
from projectionist.llm_reply import reply_text
from projectionist.member_names import greeting_name
from projectionist.notifications.newsletters import member_curator
from projectionist.persona.prompt import build_assembled_persona_prompt
from projectionist.profile_summary import (
    build_profile_summary,
    note_is_fresh,
    readable_note,
    year_numbers,
    youth_chat_allowed,
)
from projectionist.year_in_review.voice import _default_persona
from projectionist.youth.chat_route import resolve_youth_chat_route

logger = logging.getLogger(__name__)

NOTE_MAX_CHARS = 220
# The line speaks to one member and names no one else, so any of these is a guess about them.
_GENDERED = re.compile(r"\b(he|she|him|her|his|hers|himself|herself)\b", re.I)
# Until April a year says too little about someone who was here last year.
_EARLY_MONTHS = 3
_ENOUGH_PLAYS = 3


def _fit(note: str) -> str:
    """Short enough to show, never cut inside a word."""
    text = " ".join(str(note or "").split())
    if len(text) <= NOTE_MAX_CHARS:
        return text
    head = text[:NOTE_MAX_CHARS]
    end = max(head.rfind(mark) for mark in (". ", "! ", "? "))
    if end > 0:
        return head[: end + 1]
    return head[: NOTE_MAX_CHARS - 1].rsplit(" ", 1)[0].rstrip(" ,;:—-") + "…"


def _store_note(db: Any, *, user_id: str, note: str, generated_at: float) -> None:
    cleaned = _fit(note)

    def _write() -> None:
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO user_profile_notes (user_id, note, generated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    note = excluded.note,
                    generated_at = excluded.generated_at
                """,
                (str(user_id), cleaned, float(generated_at)),
            )

    db.run_write(_write, label="user_profile_notes")


def _existing(db: Any, user_id: str) -> Optional[Dict[str, Any]]:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT note, generated_at FROM user_profile_notes WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()
    if row is None:
        return None
    note = readable_note(row["note"])
    if not note:
        return None
    return {"note": note, "generated_at": float(row["generated_at"] or 0)}


def _model_settings_for(user: Dict[str, Any], settings: Settings) -> Optional[Settings]:
    if bool(user.get("is_youth")):
        if not youth_chat_allowed(settings):
            return None
        routed = resolve_youth_chat_route(settings)
        return routed.settings
    if validate_llm_settings(settings):
        return None
    return settings


def _last_year(db: Any, *, user_id: str, summary: Dict[str, Any], now: float) -> Optional[Dict[str, Any]]:
    """Last year's numbers while this year is too young to go by. None when there are none."""
    this_year = int(summary["films"]) + int(summary["episodes"])
    if datetime.fromtimestamp(now, tz=timezone.utc).month > _EARLY_MONTHS and this_year >= _ENOUGH_PLAYS:
        return None
    last = year_numbers(db, user_id=user_id, year=int(summary["year"]) - 1)
    return last if last["films"] or last["episodes"] else None


def _numbers_line(label: str, numbers: Dict[str, Any]) -> str:
    return (
        f"{label} ({numbers.get('year')}): {numbers.get('films')} films, "
        f"{numbers.get('episodes')} episodes, {numbers.get('hours')} hours. "
        f"Most-watched genre: {numbers.get('top_genre') or 'none yet'}. "
        f"Longest streak: {numbers.get('longest_streak_days')} days."
    )


async def _generate_async(
    db: Any,
    settings: Settings,
    *,
    user: Dict[str, Any],
    summary: Dict[str, Any],
    last_year: Optional[Dict[str, Any]] = None,
) -> str:
    from projectionist.agent.providers import get_chat_provider
    from projectionist.telemetry import PURPOSE_PROFILE_NOTE
    from projectionist.telemetry.llm_track import tracked_chat

    provider = get_chat_provider(settings)
    persona = _default_persona(db, user_id=str(user.get("id") or ""))
    curator = str(member_curator(db, user)["name"])
    persona_prompt = ""
    try:
        if persona:
            persona_prompt = build_assembled_persona_prompt(dict(persona))
    except Exception:  # noqa: BLE001
        persona_prompt = ""
    lines = [f"Member: {greeting_name(user) or 'no name known, so write without one'}"]
    if last_year:
        lines.append(_numbers_line("Last year", last_year))
    lines.append(_numbers_line("This year so far", summary))
    lines.append(f"Badges: {summary.get('badges')}.")
    if last_year:
        lines.append("They are not new here. Go by last year, and don't remark on how little is in this one.")
    system = (
        f"You are {curator}, the household's Projectionist curator. "
        "Write one warm sentence about this member, in your voice, at most 30 words. "
        "Speak to them as you, and never guess their gender. "
        "Use only the facts given. Do not invent titles, hours, or other people. "
        "Never mention Youth. Return only the sentence."
    )
    if persona_prompt:
        system += f"\n\nPersona guidance:\n{persona_prompt[:2500]}"
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(lines)},
    ]
    response = await tracked_chat(
        db,
        provider,
        messages,
        purpose=PURPOSE_PROFILE_NOTE,
        user_id=str(user.get("id") or ""),
    )
    return " ".join(reply_text(response).split())


def refresh_profile_note(
    db: Any,
    settings: Settings,
    user: Dict[str, Any],
    *,
    now: Optional[float] = None,
    force: bool = False,
) -> str:
    """Generate and cache one note. Empty when no model, or Youth chat is off."""
    user_id = str(user.get("id") or "")
    stamp = float(now if now is not None else time.time())
    model_settings = _model_settings_for(user, settings)
    if model_settings is None:
        return ""
    existing = _existing(db, user_id)
    if existing and not force and note_is_fresh(existing.get("generated_at"), now=stamp):
        return str(existing.get("note") or "")
    summary = build_profile_summary(db, settings, user=_UserView(user), now=stamp)
    last_year = _last_year(db, user_id=user_id, summary=summary, now=stamp)
    try:
        note = ""
        for _attempt in range(2):
            try:
                line = run_sync(
                    _generate_async(db, model_settings, user=user, summary=summary, last_year=last_year)
                )
            except Exception:  # noqa: BLE001
                if not note:
                    raise
                break  # The first line was only too long, and can be shortened.
            if not line or _GENDERED.search(line):
                continue
            note = line
            if len(line) <= NOTE_MAX_CHARS:
                break
    except Exception:  # noqa: BLE001
        logger.warning("Profile curator note could not be generated")
        return str((existing or {}).get("note") or "")
    if not note:
        return str((existing or {}).get("note") or "")
    _store_note(db, user_id=user_id, note=note, generated_at=stamp)
    return _fit(note)


class _UserView:
    """Minimal user object for profile summary during the weekly task."""

    def __init__(self, row: Dict[str, Any]) -> None:
        self.id = str(row.get("id") or "")
        self.is_youth = bool(row.get("is_youth"))
        self.role = str(row.get("role") or "member")


def refresh_all_profile_notes(db: Any, settings: Settings, *, should_stop: Any = None) -> Dict[str, Any]:
    built = 0
    skipped = 0
    for user in db.list_users(limit=500):
        if callable(should_stop) and should_stop():
            return {"status": "interrupted", "built": built, "skipped": skipped}
        if _model_settings_for(user, settings) is None:
            skipped += 1
            continue
        existing = _existing(db, str(user.get("id") or ""))
        if existing and note_is_fresh(existing.get("generated_at")):
            skipped += 1
            continue
        refresh_profile_note(db, settings, user)
        built += 1
    return {"status": "completed", "built": built, "skipped": skipped}
