"""What to call a member."""

from __future__ import annotations

import re
from typing import Any, Mapping

_USERNAME = re.compile(r"\S*[\d@_]\S*|\S+\.\S+")


def greeting_name(user: Mapping[str, Any]) -> str:
    """The name they chose, or their account's name when it reads like one. Empty for a
    username such as ``first.last``: no name is better than that, and a guess may be wrong."""
    chosen = str(user.get("preferred_name") or "").strip()
    if chosen:
        return chosen
    name = str(user.get("display_name") or "").strip()
    return "" if _USERNAME.fullmatch(name) else name
