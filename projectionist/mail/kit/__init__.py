"""The email kit: one renderer, five layouts, used by every email (design/specs/email.md).

Python functions with ``html.escape`` (no template engine). Layouts take plain
data and return a ``RenderedEmail`` the transport sends as
``multipart/alternative`` with inline (cid:) images.
"""

from projectionist.mail.kit.layouts import (
    HouseLetterData,
    LetterData,
    NoticeData,
    OneTitleData,
    house_letter,
    letter,
    letter_is_empty,
    notice,
    one_title,
    year_in_review,
)
from projectionist.mail.kit.model import (
    Curator,
    Footer,
    HealthLine,
    InlineImage,
    LiveLine,
    RenderedEmail,
    Stat,
    Title,
)

__all__ = [
    "Curator",
    "Footer",
    "HealthLine",
    "HouseLetterData",
    "InlineImage",
    "LetterData",
    "LiveLine",
    "NoticeData",
    "OneTitleData",
    "RenderedEmail",
    "Stat",
    "Title",
    "house_letter",
    "letter",
    "letter_is_empty",
    "notice",
    "one_title",
    "year_in_review",
]
