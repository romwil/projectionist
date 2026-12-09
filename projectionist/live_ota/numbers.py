"""Channel numbers: ``6.1`` / ``6-1`` / ``106`` → display string, sort key and stable ids."""

from __future__ import annotations

import re
from typing import Tuple

from projectionist.live_ota import OTA_ID_PREFIX

_NUMBER = re.compile(r"^\s*(\d{1,5})(?:\s*[.\-_ ]\s*(\d{1,4}))?\s*$")
_SLUG_BAD = re.compile(r"[^a-z0-9]+")


def parse_number(value: object) -> Tuple[int, int]:
    """Sort key for a display number. ``6.1`` → (6, 1); ``106`` → (106, 0).

    Anything that isn't a number sorts after every real number, keeping input order stable.
    """
    match = _NUMBER.match(str(value or ""))
    if not match:
        return (99999, 0)
    return (int(match.group(1)), int(match.group(2) or 0))


def display_number(value: object) -> str:
    """Normalise ``6-1`` / ``6 1`` to ``6.1``; leave free text the owner typed alone."""
    text = str(value or "").strip()
    match = _NUMBER.match(text)
    if not match:
        return text[:16]
    return f"{int(match.group(1))}.{int(match.group(2))}" if match.group(2) else str(int(match.group(1)))


def _slug(text: object) -> str:
    return _SLUG_BAD.sub("-", str(text or "").lower()).strip("-")[:32]


def channel_id_for(number: object, name: object) -> str:
    """Stable antenna channel id, for example ``ota:6-1-wpvi-hd``."""
    major, minor = parse_number(number)
    head = f"{major}-{minor}" if major != 99999 else _slug(number) or "x"
    tail = _slug(name)
    return f"{OTA_ID_PREFIX}{head}-{tail}" if tail else f"{OTA_ID_PREFIX}{head}"


def is_main_channel(number: object) -> bool:
    major, minor = parse_number(number)
    return major != 99999 and minor in (0, 1)
