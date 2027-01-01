"""The member's curator for personal-tier email (design/specs/email.md).

Who: the member's own voice (``users.default_persona_id``), else the
household default, else "Your curator" (``notifications.newsletters.member_curator``).
Accent: the voice's ``accent_color`` or its preset hue, used for the rule and
the monogram only when it reaches 3:1 against the card; otherwise the brand accent.
Voice: an opener (at most two sentences) and a sign-off (at most eight words)
from the curator's own prompt, checked so they name only titles in this email
or the member's week; a template per preset when there is no LLM or the check
fails. One LLM call per member per week, cached.
"""

from __future__ import annotations

from collections import OrderedDict
import json
import logging
import re
import threading
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

from projectionist.async_bridge import run_sync
from projectionist.llm_reply import reply_text
from projectionist.mail.kit.model import ACCENT, CARD, Curator

logger = logging.getLogger(__name__)

MIN_ACCENT_CONTRAST = 3.0
MAX_OPENER_SENTENCES = 2
MAX_SIGN_OFF_WORDS = 8

# Template voice per preset when there is no LLM, or its lines fail the check.
TEMPLATE_SIGN_OFFS: Dict[str, str] = {
    "classic-curator": "Lights low, sound up.",
    "blunt-archivist": "That's the list. Press play.",
    "enthusiastic-scout": "Go on, you'll love it.",
    "academic-critic": "Watch closely; notes welcome.",
    "night-owl-host": "Stay up late with these.",
}
DEFAULT_SIGN_OFF = "Enjoy the show."
QUIET_OPENER = "A quiet week: nothing new connected to what you watched, so here's what's waiting."

_CACHE_MAX = 256
_VoiceCacheKey = Tuple[str, int, str, str, bool, Tuple[str, ...], Tuple[str, ...]]
_cache: "OrderedDict[_VoiceCacheKey, Tuple[str, str]]" = OrderedDict()
_cache_lock = threading.Lock()


def clear_voice_cache() -> None:
    with _cache_lock:
        _cache.clear()


# ---- accent -----------------------------------------------------------------


def _hsl_to_hex(value: str) -> Optional[str]:
    match = re.match(r"\s*hsla?\(\s*([\d.]+)(?:deg)?[\s,]+([\d.]+)%[\s,]+([\d.]+)%", value or "")
    if not match:
        return None
    h, s, lum = (float(match.group(1)) % 360) / 360.0, float(match.group(2)) / 100.0, float(match.group(3)) / 100.0
    import colorsys

    r, g, b = colorsys.hls_to_rgb(h, lum, s)
    return "#{:02X}{:02X}{:02X}".format(round(r * 255), round(g * 255), round(b * 255))


def _hex(value: str) -> Optional[str]:
    cleaned = str(value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", cleaned):
        return cleaned.upper()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", cleaned):
        return "#" + "".join(ch * 2 for ch in cleaned[1:]).upper()
    if cleaned.lower().startswith("hsl"):
        return _hsl_to_hex(cleaned)
    return None


def _luminance(hex_color: str) -> float:
    channels = [int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(a: str, b: str) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def safe_accent(raw: Optional[str], preset_id: Optional[str] = None) -> str:
    """The curator's accent when it reaches 3:1 on the card; else the brand accent."""
    candidate = _hex(raw or "")
    if candidate is None and preset_id:
        try:
            from projectionist.persona.presets import accent_hue_for, get_preset

            if get_preset(preset_id) is not None:
                candidate = _hex(accent_hue_for(preset_id))
        except Exception:  # noqa: BLE001
            candidate = None
    if candidate is None:
        return ACCENT
    return candidate if contrast_ratio(candidate, CARD) >= MIN_ACCENT_CONTRAST else ACCENT


# ---- voice -------------------------------------------------------------------


def _preset_id(voice: Optional[Mapping[str, Any]]) -> str:
    voice = voice or {}
    for key in ("preset_id", "persona_preset_id", "id"):
        value = str(voice.get(key) or "").strip()
        if value:
            return value
    return ""


def template_opener(name: str, tagline: str, *, quiet: bool) -> str:
    if quiet:
        return QUIET_OPENER
    if tagline:
        return f"{name} here. {tagline.rstrip('.')}."
    return f"{name} here, with this week's picks."


def template_sign_off(preset_id: str) -> str:
    return TEMPLATE_SIGN_OFFS.get(preset_id, DEFAULT_SIGN_OFF)


def _sentences(text: str) -> int:
    return len([part for part in re.split(r"(?<=[.!?])\s+", text.strip()) if part])


def _fold(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()


def lines_are_grounded(
    opener: str,
    sign_off: str,
    *,
    allowed_titles: Iterable[str],
    known_titles: Iterable[str],
) -> bool:
    """True when both lines fit their length and name no title outside this email."""
    opener = opener.strip()
    sign_off = sign_off.strip()
    if not opener or not sign_off:
        return False
    if _sentences(opener) > MAX_OPENER_SENTENCES or len(sign_off.split()) > MAX_SIGN_OFF_WORDS:
        return False
    joined = f" {_fold(opener)} {_fold(sign_off)} "
    if "reply to this email" in joined or " reply " in joined:
        return False
    allowed = {_fold(t) for t in allowed_titles if _fold(t)}
    for title in known_titles:
        folded = _fold(title)
        if len(folded) < 4 or folded in allowed:
            continue
        if f" {folded} " in joined:
            return False
    return True


def _known_titles(db: Any) -> Sequence[str]:
    try:
        with db.connect() as conn:
            rows = conn.execute("SELECT DISTINCT title FROM library_items WHERE title IS NOT NULL").fetchall()
        return [str(row[0]) for row in rows]
    except Exception:  # noqa: BLE001
        return []


async def _generate(
    db: Any,
    settings: Any,
    *,
    name: str,
    voice: Mapping[str, Any],
    member_name: str,
    allowed_titles: Sequence[str],
    week_facts: Sequence[str],
    quiet: bool,
    user_id: str,
) -> Dict[str, Any]:
    from projectionist.agent.providers import get_chat_provider
    from projectionist.persona.prompt import build_assembled_persona_prompt
    from projectionist.telemetry import PURPOSE_PERSONA_CONSULT
    from projectionist.telemetry.llm_track import tracked_chat

    provider = get_chat_provider(settings)
    try:
        persona_prompt = build_assembled_persona_prompt(dict(voice))
    except Exception:  # noqa: BLE001
        persona_prompt = ""
    system = (
        f"You are {name}, this member's personal Projectionist curator, writing the top and the end of "
        "their weekly letter. Write in your own voice. Mention only titles from the lists you are given; "
        "never invent a title, a viewing, or a fact. Never ask them to reply to the email. "
        'Return ONLY JSON: {"opener": "...", "sign_off": "..."}. '
        "The opener is one or two sentences. The sign-off is at most eight words, with no name."
    )
    if persona_prompt:
        system += f"\n\nPersona guidance:\n{persona_prompt[:2000]}"
    user_prompt = (
        f"Member: {member_name}\n"
        f"Quiet week (no new picks): {'yes' if quiet else 'no'}\n"
        "Titles in this letter:\n" + "\n".join(f"- {t}" for t in allowed_titles[:12]) + "\n"
    )
    if week_facts:
        user_prompt += "Their week:\n" + "\n".join(f"- {f}" for f in week_facts[:8]) + "\n"
    response = await tracked_chat(
        db,
        provider,
        [{"role": "system", "content": system}, {"role": "user", "content": user_prompt}],
        purpose=PURPOSE_PERSONA_CONSULT,
        meta={"user_id": user_id, "surface": "weekly_letter"},
    )
    from projectionist.year_in_review.voice import _extract_json_object

    return _extract_json_object(reply_text(response))


def letter_voice(
    db: Any,
    settings: Any,
    *,
    user_id: str,
    week: int,
    name: str,
    tagline: str,
    voice: Optional[Mapping[str, Any]],
    member_name: str,
    allowed_titles: Sequence[str],
    week_facts: Sequence[str] = (),
    quiet: bool = False,
) -> Tuple[str, str, str]:
    """``(opener, sign_off, source)`` for one member's letter this week."""
    preset = _preset_id(voice)
    norm_titles = tuple(str(t).strip() for t in allowed_titles if str(t).strip())
    norm_facts = tuple(str(f).strip() for f in week_facts if str(f).strip())
    allowed = list(norm_titles) + list(norm_facts)
    key: _VoiceCacheKey = (
        str(user_id),
        int(week),
        str(name),
        preset,
        bool(quiet),
        norm_titles,
        norm_facts,
    )
    with _cache_lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
    if cached is not None:
        if lines_are_grounded(cached[0], cached[1], allowed_titles=allowed, known_titles=_known_titles(db)):
            return cached[0], cached[1], "cache"
        with _cache_lock:
            _cache.pop(key, None)
    opener = template_opener(name, tagline, quiet=quiet)
    sign_off = template_sign_off(preset)
    source = "template"
    try:
        from projectionist.config_store import validate_llm_settings

        llm_ready = settings is not None and voice is not None and not validate_llm_settings(settings)
    except Exception:  # noqa: BLE001
        llm_ready = False
    if llm_ready:
        try:
            payload = run_sync(
                _generate(
                    db,
                    settings,
                    name=name,
                    voice=voice or {},
                    member_name=member_name,
                    allowed_titles=norm_titles,
                    week_facts=norm_facts,
                    quiet=quiet,
                    user_id=user_id,
                )
            )
            got_opener = " ".join(str(payload.get("opener") or "").split())
            got_sign_off = " ".join(str(payload.get("sign_off") or "").split()).strip("—- ")
            if lines_are_grounded(got_opener, got_sign_off, allowed_titles=allowed, known_titles=_known_titles(db)):
                opener, sign_off, source = got_opener, got_sign_off, "llm"
        except Exception:  # noqa: BLE001
            logger.info("Weekly letter voice fell back to the template for %s", user_id, exc_info=True)
    if source == "llm":
        with _cache_lock:
            _cache[key] = (opener, sign_off)
            _cache.move_to_end(key)
            while len(_cache) > _CACHE_MAX:
                _cache.popitem(last=False)
    return opener, sign_off, source


def _preset_tagline(preset_id: str) -> str:
    try:
        from projectionist.persona.presets import get_preset

        preset = get_preset(preset_id) if preset_id else None
        return str(getattr(preset, "tagline", "") or "") if preset is not None else ""
    except Exception:  # noqa: BLE001
        return ""


def curator_for(
    db: Any,
    settings: Any,
    user: Optional[Mapping[str, Any]],
    *,
    chat_url: str = "",
    opener: str = "",
    sign_off: str = "",
) -> Tuple[Curator, Optional[Mapping[str, Any]]]:
    """The member's curator card data (no LLM). Returns the voice row too."""
    from projectionist.notifications.newsletters import member_curator

    role = str((user or {}).get("role") or "member")
    who = member_curator(db, user, for_guest=role == "guest")
    voice = who.get("voice")
    accent = safe_accent((voice or {}).get("accent_color"), _preset_id(voice))
    tagline = str(who.get("tagline") or "").strip()
    if not tagline:
        tagline = _preset_tagline(_preset_id(voice))
    curator = Curator(
        name=str(who.get("name") or "Your curator"),
        tagline=tagline,
        accent=accent,
        opener=opener,
        sign_off=sign_off or template_sign_off(_preset_id(voice)),
        chat_url=chat_url,
    )
    return curator, voice


def as_json(curator: Curator) -> str:
    return json.dumps({"name": curator.name, "accent": curator.accent})
