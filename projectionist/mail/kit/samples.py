"""Sample emails for the previews and the golden renders.

Placeholder titles only, never real library data. Every layout is built from
fixed data, so the output is the same on every run (the golden tests rely on it).
"""

from __future__ import annotations

import base64
import re
from typing import Any, Callable, Dict, List, Optional

from projectionist.mail.kit import layouts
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

# No dot in the host on purpose: the privacy contract test scans source for outbound hosts.
SAMPLE_BASE = "https://projectionist-sample"

# A 1x1 JPEG: enough to prove the inline (cid:) path without shipping artwork.
_TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////"
    "wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
)

LAYOUTS = ("letter", "house_letter", "one_title", "notice", "year_in_review")

LAYOUT_LABELS: Dict[str, str] = {
    "letter": "Member weekly letter",
    "house_letter": "Owner house letter",
    "one_title": "One title (whisper, share, nudge, arrival)",
    "notice": "Notice (sign-in, access request, invite, test)",
    "year_in_review": "Year in review",
}


def _url(path: str) -> str:
    return f"{SAMPLE_BASE}{path}"


def _poster(name: str) -> InlineImage:
    return InlineImage(cid=f"poster-{name}@projectionist", data=_TINY_JPEG, filename=f"{name}.jpg")


def _title(
    name: str,
    year: int,
    *,
    reason: str = "",
    facts: str = "Film · 1h 40m",
    cid: str = "",
    detail: str = "",
    aside: str = "",
) -> Title:
    return Title(
        title=name,
        year=year,
        facts=facts,
        reason=reason,
        synopsis=f"A short synopsis for {name}.",
        url=_url(f"/title/movie/{year}"),
        play_url=_url(f"/watch/{year}"),
        poster_cid=cid,
        detail=detail,
        aside=aside,
    )


def sample_curator(*, name: str = "Jefferson", accent: str = "#C9A227", opener: str = "", sign_off: str = "") -> Curator:
    return Curator(
        name=name,
        tagline="Slow cinema, strong coffee.",
        accent=accent,
        opener=opener or f"{name} here. Three films for a quiet week.",
        sign_off=sign_off or "Lights low, sound up.",
        chat_url=_url("/chat"),
    )


def sample_footer(*, security: bool = False, why: str = "") -> Footer:
    if security:
        return Footer(
            why=why or "Security notices can't be turned off.",
            links=(("Open Projectionist", _url("/")),),
            security=True,
        )
    return Footer(
        why=why or "You are getting this because of your notification settings.",
        links=(("Open Projectionist", _url("/")), ("Email settings", _url("/settings/notifications"))),
        unsubscribe_url=_url("/api/mail/unsubscribe/sample-token"),
        one_click=True,
    )


def sample_letter(*, curator: Optional[Curator] = None, quiet: bool = False) -> RenderedEmail:
    images = [_poster(n) for n in ("a", "b", "c", "d", "e", "f")]
    tonight = _title("Sample Film One", 1999, reason="Because you watched Sample Film Zero.", cid=images[0].cid)
    more = [
        _title("Sample Film Two", 2004, reason="Same director as a film you finished.", cid=images[1].cid),
        _title("Sample Film Three", 1987, reason="A quiet one for a Sunday.", cid=images[2].cid),
    ]
    data = layouts.LetterData(
        subject="Ada, this week's picks from Jefferson",
        preheader="Sample Film One and 2 more picked for you",
        greeting="Hi Ada",
        curator=curator or sample_curator(),
        footer=sample_footer(why="You are getting this weekly letter because you opted in to newsletters."),
        week_label="Week of December 1",
        tonight=None if quiet else tonight,
        more=[] if quiet else more,
        continue_items=[_title("Sample Film Four", 2011, detail="38 min left", cid=images[3].cid)],
        new_items=[
            _title("Sample Film Five", 2020, cid=images[4].cid),
            _title("Sample Film Six", 2021, cid=images[5].cid),
        ],
        new_summary="2 new in the collection this week.",
        new_url=_url("/explore"),
        live=[LiveLine(channel="Channel One", when="On now", note="Sample Programme")],
        images=images,
        push_link=_url("/inbox"),
    )
    email = layouts.letter(data)
    assert email is not None
    return email


def sample_house_letter() -> RenderedEmail:
    return layouts.house_letter(
        layouts.HouseLetterData(
            subject="A letter about the house — 2026-W49",
            preheader="The house watched 14 hours this week.",
            headline="A letter about the house",
            summary="The house watched 14 hours this week, most of it on weekends.",
            footer=sample_footer(why="You turned on the weekly house letter. Change it in Admin → Letters & alerts → Letters."),
            aside="2026-W49",
            stats=[
                Stat(value="14", label="hours watched"),
                Stat(value="3", label="members active"),
                Stat(value="6", label="new arrivals"),
            ],
            most_watched=[
                Title(title="Sample Film One", year=1999, detail="4 plays"),
                Title(title="Sample Film Two", year=2004, detail="3 plays"),
            ],
            storage_sentence="The library uses 62% of its disk, about 3 TB free.",
            storage_percent=62.0,
            health=[
                HealthLine(text="Library sync ran last night.", ok=True),
                HealthLine(text="2 open issues to look at.", ok=False, link_label="Open Health →", link_url=_url("/admin/health")),
            ],
            push_link=_url("/admin"),
        )
    )


def sample_one_title(*, whisper: bool = False) -> RenderedEmail:
    image = _poster("one")
    item = _title("Sample Film One", 1999, reason="Because you watched Sample Film Zero.", cid=image.cid)
    if whisper:
        return layouts.one_title(
            layouts.OneTitleData(
                subject="A whisper from Ada",
                preheader="Ada thinks you will like Sample Film One",
                eyebrow="A whisper from Ada",
                item=item,
                footer=sample_footer(why="You are getting this because a member of your household sent it to you."),
                quote="You have to see this one.",
                lead="Ada thought you'd like this.",
                images=[image],
                from_person="Ada",
            )
        )
    return layouts.one_title(
        layouts.OneTitleData(
            subject="Jefferson: Sample Film One for tonight",
            preheader="Because you watched Sample Film Zero.",
            eyebrow="You have to see this",
            item=item,
            footer=sample_footer(),
            curator=sample_curator(),
            images=[image],
        )
    )


def sample_notice(*, security: bool = True) -> RenderedEmail:
    if security:
        return layouts.notice(
            layouts.NoticeData(
                subject="New sign-in to your account",
                preheader="A new device signed in to your account.",
                eyebrow="Security",
                headline="New sign-in to your account",
                sentence="A new device signed in to your account.",
                footer=sample_footer(security=True),
                facts=[("Device", "Sample Browser on Sample OS"), ("When", "Wednesday, December 2, 9:14 PM")],
                button_label="Review sign-ins",
                button_url=_url("/settings/profile"),
                second_line="If this was you, nothing to do.",
            )
        )
    return layouts.notice(
        layouts.NoticeData(
            subject="Ada wants to join your household",
            preheader="Approve or decline the request.",
            eyebrow="Access request",
            headline="Ada wants to join",
            sentence="Ada asked for access to your Projectionist.",
            footer=sample_footer(),
            facts=[("Name", "Ada Sample"), ("Email", "ada@example.com")],
            button_label="Approve",
            button_url=_url("/admin/access-requests"),
            second_label="Decline",
            second_url=_url("/admin/access-requests"),
        )
    )


def sample_year_in_review() -> RenderedEmail:
    curator = sample_curator(opener="Jefferson here. Your year at the pictures is ready to look back on.")
    email = layouts.year_in_review(
        layouts.LetterData(
            subject="Your 2026 Year in Review is ready",
            preheader="Your private 2026 cinema reel is ready.",
            greeting="Hi Ada",
            curator=curator,
            footer=sample_footer(why="You are getting this because Year in Review is on for your account."),
            week_label="2026",
            extra_sections=[("Your 2026", ["Your private 2026 cinema reel is ready."])],
            cta_label="Watch your reel",
            cta_url=_url("/year-in-review/2026"),
            push_link=_url("/year-in-review/2026"),
        )
    )
    assert email is not None
    return email


_BUILDERS: Dict[str, Callable[[], RenderedEmail]] = {
    "letter": sample_letter,
    "house_letter": sample_house_letter,
    "one_title": sample_one_title,
    "notice": sample_notice,
    "year_in_review": sample_year_in_review,
}


def sample_email(layout: str) -> RenderedEmail:
    builder = _BUILDERS.get(layout)
    if builder is None:
        raise KeyError(layout)
    return builder()


def with_inline_images(html: str, images: List[InlineImage]) -> str:
    """The email's HTML with each ``cid:`` image as a ``data:`` URL (browser preview only)."""
    by_cid = {image.cid: image for image in images}

    def swap(match: "re.Match[str]") -> str:
        image = by_cid.get(match.group(1))
        if image is None:
            return match.group(0)
        encoded = base64.b64encode(image.data).decode("ascii")
        return f"data:{image.content_type};base64,{encoded}"

    return re.sub(r"cid:([^\"')\s]+)", swap, html)


def preview_payload(email: RenderedEmail) -> Dict[str, Any]:
    """What a preview route returns: subject, preheader, browser HTML and the text part."""
    return {
        "subject": email.subject,
        "preheader": email.preheader,
        "html": with_inline_images(email.html, email.images),
        "text": email.text,
        "tier": email.tier,
        "bytes": email.total_bytes(),
        "images": len(email.images),
    }
