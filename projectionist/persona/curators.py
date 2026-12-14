"""Public curator roster and invite-time curator rules (11h Join).

Exposes only the static built-in curator presets — never private or household-
customized templates, member names, or library data — so ``GET /api/curators``
is safe to call during unauthenticated invite onboarding.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from projectionist.persona.presets import PERSONA_PRESETS

DEFAULT_CURATOR_ID = "classic-curator"
DEFAULT_YOUTH_CURATOR_ID = "enthusiastic-scout"

# Warm, encouraging, low-snark voices appropriate for Youth accounts.
YOUTH_FRIENDLY_CURATOR_IDS = frozenset(
    {
        "classic-curator",
        "enthusiastic-scout",
    }
)

# Generic, title-free sample notes rendered in Fraunces italic on the Join picker.
_SAMPLE_NOTES: Dict[str, str] = {
    "classic-curator": (
        "Two crisp ninety-minute mysteries that pair like a rainy-Sunday double feature."
    ),
    "blunt-archivist": (
        "You finish tight sci-fi and stall on three-hour epics — start with the shorter cut."
    ),
    "enthusiastic-scout": (
        "Found an upbeat adventure tucked in the collection — bright, funny, and an easy crowd-pleaser."
    ),
    "academic-critic": (
        "Notice how the framing echoes mid-century chamber drama without wasting a single beat."
    ),
    "night-owl-host": (
        "Under ninety minutes, easy to sink into, credits rolling well before midnight."
    ),
}

# Semantic tone keys mapped to design tokens in CSS (never hard-coded hex).
_ACCENT_TONES: Dict[str, str] = {
    "classic-curator": "accent",
    "blunt-archivist": "slate",
    "enthusiastic-scout": "success",
    "academic-critic": "warning",
    "night-owl-host": "rose",
}


class CuratorSelectionError(ValueError):
    """Raised when a requested curator is unknown or disallowed for an invite."""


class CuratorLockedError(CuratorSelectionError):
    """Raised when a Youth member attempts to change their owner-assigned curator."""


def _avatar_initial(name: str) -> str:
    cleaned = str(name or "").strip()
    if cleaned.lower().startswith("the "):
        cleaned = cleaned[4:].strip()
    for ch in cleaned:
        if ch.isalnum():
            return ch.upper()
    return "C"


def is_known_curator(curator_id: Optional[str]) -> bool:
    cleaned = str(curator_id or "").strip()
    return bool(cleaned and cleaned in PERSONA_PRESETS)


def is_youth_friendly_curator(curator_id: Optional[str]) -> bool:
    cleaned = str(curator_id or "").strip()
    return cleaned in YOUTH_FRIENDLY_CURATOR_IDS


def public_curator_view(curator_id: str) -> Optional[Dict[str, Any]]:
    """Return the safe public representation of one built-in curator preset."""
    preset = PERSONA_PRESETS.get(str(curator_id or "").strip())
    if preset is None:
        return None
    display_name = (preset.nickname or preset.name).strip()
    return {
        "id": preset.id,
        "name": display_name,
        "preset_name": preset.name,
        "tagline": preset.tagline,
        "personality": preset.description,
        "voice": preset.description,
        "sample_note": _SAMPLE_NOTES.get(preset.id, preset.description),
        "youth_friendly": preset.id in YOUTH_FRIENDLY_CURATOR_IDS,
        "avatar": _avatar_initial(display_name),
        "avatar_key": preset.id,
        "accent_tone": _ACCENT_TONES.get(preset.id, "accent"),
    }


def list_public_curators(*, youth_only: bool = False) -> List[Dict[str, Any]]:
    """Return the static built-in curator roster for onboarding."""
    items: List[Dict[str, Any]] = []
    for preset_id in PERSONA_PRESETS:
        if youth_only and preset_id not in YOUTH_FRIENDLY_CURATOR_IDS:
            continue
        item = public_curator_view(preset_id)
        if item is not None:
            items.append(item)
    return items


def validate_invite_curator(
    curator_id: Optional[str],
    *,
    is_youth: bool,
) -> Optional[str]:
    """Validate an owner's curator choice when creating an invite.

    Youth invites always carry a youth-friendly curator (defaulting to
    ``DEFAULT_YOUTH_CURATOR_ID`` when the owner did not pick one explicitly).
    """
    cleaned = str(curator_id or "").strip() or None
    if cleaned is None:
        return DEFAULT_YOUTH_CURATOR_ID if is_youth else None
    if not is_known_curator(cleaned):
        raise CuratorSelectionError("Unknown curator selection")
    if is_youth and not is_youth_friendly_curator(cleaned):
        raise CuratorSelectionError("Youth invites require a youth-friendly curator")
    return cleaned


def resolve_curator_id_for_invite(
    *,
    is_youth: bool,
    invite_curator_id: Optional[str],
    requested_curator_id: Optional[str],
) -> str:
    """Resolve and enforce the member's starting curator on invite redemption.

    - Youth invites are strictly locked to the owner's youth-friendly curator
      (falling back to ``DEFAULT_YOUTH_CURATOR_ID`` if unset/invalid). Any
      attempt by the client to pick a different curator raises
      :class:`CuratorSelectionError`.
    - Adult invites accept any built-in curator id, falling back to the
      invite's suggested curator or ``DEFAULT_CURATOR_ID``.
    """
    requested = str(requested_curator_id or "").strip() or None
    owner_choice = str(invite_curator_id or "").strip() or None

    if is_youth:
        enforced = (
            owner_choice
            if (owner_choice and is_youth_friendly_curator(owner_choice))
            else DEFAULT_YOUTH_CURATOR_ID
        )
        if requested is not None and requested != enforced:
            raise CuratorSelectionError(
                "Youth invites use the curator chosen by the household owner"
            )
        return enforced

    if requested is not None:
        if not is_known_curator(requested):
            raise CuratorSelectionError("Unknown curator selection")
        return requested

    if owner_choice and is_known_curator(owner_choice):
        return owner_choice
    return DEFAULT_CURATOR_ID


def validate_member_curator_update(
    curator_id: Optional[str],
    *,
    is_youth: bool,
) -> str:
    """Validate a member's self-service curator update via ``PATCH /api/auth/me``.

    Youth accounts use the curator set by the household owner and cannot switch
    curators themselves. Adult/owner accounts may choose any built-in curator
    from the public roster exposed by ``GET /api/curators``.
    """
    if is_youth:
        raise CuratorLockedError(
            "Youth accounts use the curator set by the household owner."
        )
    cleaned = str(curator_id or "").strip()
    if not is_known_curator(cleaned):
        raise CuratorSelectionError("Unknown curator selection")
    return cleaned

