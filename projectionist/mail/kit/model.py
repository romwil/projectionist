"""Plain data for the email kit: what a layout takes and what it returns."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from typing import List, Optional, Sequence, Tuple

# Email can't read CSS tokens. This fixed map is Brand v2 (design/brand/tokens-v2.css):
# Lights Down (smoked espresso) is inline for every mail client; Lights Up (neutral
# daylight booth) rides in a prefers-color-scheme: light media query. This is the only
# place colour literals live: when the brand palette changes, swap this map.
PAGE = "#15110E"
CARD = "#1C1713"
PANEL = "#241E19"
RAISED = "#2D2620"
HAIRLINE = "#342B24"
BORDER = "#4A3F36"
TEXT = "#EFE6DA"
MUTED = "#A89887"
QUIET = "#75685B"
ACCENT = "#FF843D"
ACCENT_INK = "#FFA066"
ACCENT_RGB = "255,132,61"
ON_ACCENT = "#2B1204"
ACCENT_PANEL = "#2E2017"
LIVE = "#FF4F45"
SUCCESS = "#7DBA98"
WARN = "#E8B44C"

# Lights Up (neutral daylight booth) overrides for @media (prefers-color-scheme: light).
LIGHT_PAGE = "#F2F2F1"
LIGHT_CARD = "#FFFFFF"
LIGHT_PANEL = "#E9E8E6"
LIGHT_RAISED = "#DCDAD6"
LIGHT_HAIRLINE = "#DCDAD6"
LIGHT_BORDER = "#B9B5AE"
LIGHT_TEXT = "#1A1612"
LIGHT_MUTED = "#5F5850"
LIGHT_QUIET = "#8C857D"
LIGHT_ACCENT = "#F26A1B"
LIGHT_ACCENT_INK = "#B04A0C"
LIGHT_ACCENT_RGB = "176,74,12"
LIGHT_ON_ACCENT = "#1F0D03"
LIGHT_ACCENT_PANEL = "#FBF0E8"
LIGHT_LIVE = "#C8231B"
LIGHT_SUCCESS = "#1F7A4F"
LIGHT_WARN = "#8A5E00"

# Brand v2 shape radii (--pj-r1 / --pj-r2 / --pj-r3).
R_SM = 3
R_MD = 6
R_LG = 10

# The brand header (design/brand/email-header.png, 1200x300 shown at 600x150),
# attached to every kit email as a cid: image.
BRAND_HEADER_CID = "brand-header@projectionist"

# Web-safe font stacks (Brand v2): Instrument Sans for UI/headings, IBM Plex Mono for
# metadata/counts/dates, IBM Plex Serif italic (Georgia fallback) only for curator voice.
SANS = "'Instrument Sans',Arial,sans-serif"
MONO = "'IBM Plex Mono',Menlo,Consolas,monospace"
VOICE = "'IBM Plex Serif',Georgia,serif"

# Inline image budget (design/specs/email.md, "Posters").
IMAGE_MAX_BYTES = 60 * 1024
EMAIL_MAX_BYTES = 1024 * 1024

HOUSE = "house"
PERSONAL = "personal"


@dataclass(frozen=True)
class InlineImage:
    """An image attached to the email and shown by ``cid:`` (nothing loads remotely)."""

    cid: str
    data: bytes
    content_type: str = "image/jpeg"
    filename: str = ""
    # Lower numbers are dropped first when the email is over budget.
    priority: int = 1


@lru_cache(maxsize=1)
def brand_header_image() -> InlineImage:
    """The brand header picture, attached to every kit email (never dropped for budget)."""
    data = resources.files("projectionist.mail.kit").joinpath("email-header.png").read_bytes()
    return InlineImage(
        cid=BRAND_HEADER_CID, data=data, content_type="image/png", filename="projectionist.png", priority=10
    )


@dataclass(frozen=True)
class Curator:
    """Who signs a personal-tier email."""

    name: str
    tagline: str = ""
    accent: str = ACCENT
    opener: str = ""
    sign_off: str = ""
    chat_url: str = ""

    @property
    def monogram(self) -> str:
        cleaned = (self.name or "").strip()
        if cleaned.lower().startswith("the ") and len(cleaned) > 4:
            cleaned = cleaned[4:]
        return (cleaned[:1] or "?").upper()


@dataclass(frozen=True)
class Title:
    """A title as an email shows it. ``poster_cid`` is set once its image is attached."""

    title: str
    year: Optional[int] = None
    facts: str = ""
    reason: str = ""
    synopsis: str = ""
    url: str = ""
    play_url: str = ""
    poster_cid: str = ""
    rating_key: str = ""
    detail: str = ""
    aside: str = ""

    @property
    def label(self) -> str:
        return f"{self.title} ({self.year})" if self.year else self.title


@dataclass(frozen=True)
class Footer:
    """Why you got it, then the links. ``security`` emails have no unsubscribe."""

    why: str
    links: Sequence[Tuple[str, str]] = ()
    unsubscribe_url: str = ""
    one_click: bool = False
    security: bool = False


@dataclass(frozen=True)
class Stat:
    value: str
    label: str


@dataclass(frozen=True)
class HealthLine:
    text: str
    ok: bool = True
    link_label: str = ""
    link_url: str = ""


@dataclass(frozen=True)
class LiveLine:
    channel: str
    when: str
    note: str = ""


@dataclass
class RenderedEmail:
    """One finished email: what the transport sends and what Apprise borrows."""

    subject: str
    preheader: str
    html: str
    text: str
    images: List[InlineImage] = field(default_factory=list)
    tier: str = HOUSE
    list_unsubscribe: str = ""
    one_click: bool = False
    # Apprise (push, Discord, Telegram): a title and at most three short lines.
    push_title: str = ""
    push_lines: List[str] = field(default_factory=list)
    push_link: str = ""
    security: bool = False

    def total_bytes(self) -> int:
        return len(self.html.encode("utf-8")) + len(self.text.encode("utf-8")) + sum(
            len(image.data) for image in self.images
        )
