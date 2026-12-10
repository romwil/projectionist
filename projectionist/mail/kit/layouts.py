"""The five email layouts (design/specs/email.md, "The five layouts").

Each takes plain data and returns a ``RenderedEmail``: subject, preheader,
HTML, a real plain-text part, inline images, and the Apprise title and lines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from projectionist.mail.kit import components as c
from projectionist.mail.kit.model import (
    BRAND_HEADER_CID,
    HOUSE,
    MUTED,
    PERSONAL,
    R_MD,
    R_SM,
    Curator,
    Footer,
    HealthLine,
    InlineImage,
    LiveLine,
    RenderedEmail,
    Stat,
    Title,
    brand_header_image,
)


def _finish(
    *,
    subject: str,
    preheader: str,
    rows: List[str],
    text_blocks: List[str],
    images: Sequence[InlineImage],
    tier: str,
    footer: Footer,
    push_title: str,
    push_lines: Sequence[str],
    push_link: str,
) -> RenderedEmail:
    html = c.document(subject=subject, preheader=preheader, rows=rows)
    text = "\n\n".join(block.strip() for block in text_blocks if block and block.strip()) + "\n"
    used = [image for image in images if f"cid:{image.cid}" in html]
    if f"cid:{BRAND_HEADER_CID}" in html:
        used.insert(0, brand_header_image())
    return RenderedEmail(
        subject=subject,
        preheader=preheader,
        html=html,
        text=text,
        images=used,
        tier=tier,
        list_unsubscribe="" if footer.security else footer.unsubscribe_url,
        one_click=bool(footer.one_click and footer.unsubscribe_url and not footer.security),
        push_title=push_title,
        push_lines=[line for line in push_lines if line][:3],
        push_link=push_link,
        security=footer.security,
    )


def _push_title(curator: Optional[Curator], headline: str) -> str:
    speaker = curator.name if curator else "Projectionist"
    return f"{speaker}: {headline}"


# ---- 1. Letter --------------------------------------------------------------


@dataclass
class LetterData:
    subject: str
    preheader: str
    greeting: str
    curator: Curator
    footer: Footer
    week_label: str = ""
    tonight: Optional[Title] = None
    more: List[Title] = field(default_factory=list)
    continue_items: List[Title] = field(default_factory=list)
    new_items: List[Title] = field(default_factory=list)
    new_summary: str = ""
    new_url: str = ""
    season_heading: str = ""
    season_items: List[Title] = field(default_factory=list)
    live: List[LiveLine] = field(default_factory=list)
    extra_sections: List[Tuple[str, List[str]]] = field(default_factory=list)
    cta_label: str = ""
    cta_url: str = ""
    images: List[InlineImage] = field(default_factory=list)
    logo_cid: str = ""
    push_link: str = ""
    push_headline: str = ""


def letter_is_empty(data: LetterData) -> bool:
    return not (
        data.tonight
        or data.more
        or data.continue_items
        or data.new_items
        or data.season_items
        or data.live
        or data.extra_sections
    )


def _title_cell(item: Title, *, last: bool) -> c.Part:
    pad = "0px" if last else "12px"
    poster = c.poster(item, width=170, height=255)
    reason = c.rich(f"{c.esc(item.reason)}", item.reason, size=13, color=MUTED, margin="0 0 8px") if item.reason else c.Part("")
    watch = c.text_link("Watch →", item.url)
    markup = (
        f'<td class="pj-stack" width="33%" valign="top" style="padding-right:{pad}">{poster.html}'
        f'<div class="pj-text" style="font-family:{c.SANS};font-size:15px;line-height:1.4;color:{c.TEXT};font-weight:700;margin:10px 0 0">'
        f"{c.esc(item.title)}</div>"
        + (f'<div class="pj-muted" style="font-family:{c.MONO};font-size:12px;line-height:1.55;color:{MUTED};margin:2px 0 6px">{c.esc(item.year)}</div>' if item.year else "")
        + reason.html
        + watch.html
        + "</td>"
    )
    text = f"{item.label}: {item.reason}" if item.reason else item.label
    if item.url:
        text += f"\n  {item.url}"
    return c.Part(markup, text)


def _compact_row(item: Title, *, poster_w: int = 44, poster_h: int = 66) -> c.Part:
    poster = c.poster(item, width=poster_w, height=poster_h, radius=R_SM)
    detail = c.paragraph(item.detail, size=13, color=MUTED) if item.detail else c.Part("")
    aside = (
        f'<td align="right" valign="middle"><div class="pj-muted" style="font-family:{c.MONO};font-size:12px;color:{MUTED}">{c.esc(item.aside)}</div></td>'
        if item.aside
        else ""
    )
    name = f"<b>{c.esc(item.label)}</b>"
    if item.url:
        name = f'<a class="pj-text" href="{c.esc(item.url)}" style="color:{c.TEXT};text-decoration:none"><b>{c.esc(item.label)}</b></a>'
    markup = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:10px"><tr>'
        f'<td width="{poster_w + 8}" valign="middle">{poster.html}</td>'
        f'<td style="padding-left:12px" valign="middle"><div class="pj-text" style="font-family:{c.SANS};font-size:15px;line-height:1.55;color:{c.TEXT}">{name}</div>{detail.html}</td>'
        f"{aside}</tr></table>"
    )
    text = item.label + (f" · {item.detail}" if item.detail else "") + (f" · {item.aside}" if item.aside else "")
    if item.url:
        text += f"\n  {item.url}"
    return c.Part(markup, text)


def letter(data: LetterData) -> Optional[RenderedEmail]:
    """Member weekly letter (personal tier). ``None`` when every section is empty."""
    if letter_is_empty(data):
        return None
    rows: List[str] = []
    text: List[str] = []
    header = c.brand_header(aside=data.week_label, logo_cid=data.logo_cid)
    rows.append(header.html)
    text.append(header.text)

    card = c.curator_card(data.curator)
    greet = c.heading(data.greeting, size=30)
    opener = c.paragraph(data.curator.opener, color=MUTED, voice=True) if data.curator.opener else c.Part("")
    rows.append(c.row(card.html + greet.html + opener.html))
    text.append("\n".join(x for x in (card.text, "", greet.text, opener.text) if x is not None))

    if data.tonight:
        item = data.tonight
        poster = c.poster(item, width=180, height=270)
        facts = c.paragraph(item.facts, size=13, color=MUTED, margin="0 0 10px") if item.facts else c.Part("")
        reason = c.paragraph(item.reason, margin="0 0 16px") if item.reason else c.Part("")
        play = c.button("Play in Projectionist", item.play_url or item.url, large=True)
        tonight_label = c.eyebrow("Tonight's pick").html
        rows.append(
            c.row(
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                f'<td class="pj-stack" width="200" valign="top">{poster.html}</td>'
                f'<td class="pj-stack" valign="top" style="padding-left:24px">{tonight_label}'
                f"{c.heading(item.title, size=26, year=item.year).html}{facts.html}{reason.html}{play.html}</td>"
                "</tr></table>"
            )
        )
        text.append("\n".join(x for x in ("TONIGHT'S PICK", item.label, item.facts, item.reason, play.text) if x))

    if data.more:
        items = data.more[:3]
        cells = [_title_cell(item, last=i == len(items) - 1) for i, item in enumerate(items)]
        rows.append(
            c.row(
                c.eyebrow("More for you").html
                + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                + "".join(cell.html for cell in cells)
                + "</tr></table>"
            )
        )
        text.append("MORE FOR YOU\n" + "\n".join(cell.text for cell in cells))

    if data.continue_items:
        lines = [_compact_row(item) for item in data.continue_items[:2]]
        rows.append(c.row(c.panel(c.eyebrow("Pick up where you left off").html + "".join(ln.html for ln in lines))))
        text.append("PICK UP WHERE YOU LEFT OFF\n" + "\n".join(ln.text for ln in lines))

    if data.new_items or data.new_summary:
        strip = "".join(
            f'<td style="padding-right:8px">{c.poster(item, width=96, height=144, radius=R_SM).html}</td>'
            for item in data.new_items[:5]
        )
        see = c.text_link("See them all →", data.new_url) if data.new_url else c.Part("")
        summary = (
            f'<div class="pj-muted" style="font-family:{c.SANS};font-size:13px;line-height:1.55;color:{MUTED};margin:10px 0 0">'
            f"{c.esc(data.new_summary)} {see.html}</div>"
            if data.new_summary
            else ""
        )
        rows.append(
            c.row(
                c.eyebrow("New in the collection").html
                + (f'<table role="presentation" cellpadding="0" cellspacing="0"><tr>{strip}</tr></table>' if strip else "")
                + summary
            )
        )
        names = ", ".join(item.label for item in data.new_items[:5])
        text.append("\n".join(x for x in ("NEW IN THE COLLECTION", names, data.new_summary, see.text) if x))

    if data.season_items:
        cells = [_title_cell(item, last=i == len(data.season_items[:3]) - 1) for i, item in enumerate(data.season_items[:3])]
        rows.append(
            c.row(
                c.eyebrow(data.season_heading or "For the season").html
                + '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                + "".join(cell.html for cell in cells)
                + "</tr></table>"
            )
        )
        text.append((data.season_heading or "For the season").upper() + "\n" + "\n".join(cell.text for cell in cells))

    for heading_text, lines in data.extra_sections:
        body = "".join(c.paragraph(line, size=14, margin="0 0 6px").html for line in lines)
        rows.append(c.row(c.eyebrow(heading_text).html + body))
        text.append(heading_text.upper() + "\n" + "\n".join(lines))

    if data.cta_label and data.cta_url:
        cta = c.button(data.cta_label, data.cta_url, large=True)
        rows.append(c.row(cta.html))
        text.append(cta.text)

    if data.live:
        live = c.live_lines(data.live[:3])
        rows.append(c.row(c.panel(c.eyebrow("On Live this week").html + live.html, accent=True)))
        text.append("ON LIVE THIS WEEK\n" + live.text)

    closing = c.sign_off(data.curator)
    rows.append(c.row(closing.html))
    text.append(closing.text)

    foot = c.footer(data.footer)
    rows.append(foot.html)
    text.append(foot.text)

    first = data.tonight or (data.more[0] if data.more else None)
    push_lines: List[str] = []
    if first:
        push_lines.append(first.label)
        if first.reason:
            push_lines.append(first.reason)
    elif data.curator.opener:
        push_lines.append(data.curator.opener)
    headline = data.push_headline.strip() or (f"{first.title} for tonight" if first else "this week's letter")
    return _finish(
        subject=data.subject,
        preheader=data.preheader,
        rows=rows,
        text_blocks=text,
        images=data.images,
        tier=PERSONAL,
        footer=data.footer,
        push_title=_push_title(data.curator, headline),
        push_lines=push_lines,
        push_link=data.push_link,
    )


def year_in_review(data: LetterData) -> Optional[RenderedEmail]:
    """Year in review uses the Letter layout with its own reel push title."""
    if not data.push_headline:
        from dataclasses import replace

        headline = data.subject.strip() or (
            f"Your {data.week_label} Year in Review" if data.week_label else "Your Year in Review"
        )
        data = replace(data, push_headline=headline)
    return letter(data)


# ---- 2. House letter ----------------------------------------------------------


@dataclass
class HouseLetterData:
    subject: str
    preheader: str
    headline: str
    summary: str
    footer: Footer
    aside: str = ""
    stats: List[Stat] = field(default_factory=list)
    most_watched: List[Title] = field(default_factory=list)
    storage_sentence: str = ""
    storage_percent: Optional[float] = None
    health: List[HealthLine] = field(default_factory=list)
    sections: List[Tuple[str, List[str]]] = field(default_factory=list)
    images: List[InlineImage] = field(default_factory=list)
    logo_cid: str = ""
    push_link: str = ""


def house_letter(data: HouseLetterData) -> RenderedEmail:
    """The owner's house letter (house tier) and the owner's monthly curation."""
    rows: List[str] = []
    text: List[str] = []
    header = c.brand_header(aside=data.aside, logo_cid=data.logo_cid)
    rows.append(header.html)
    text.append(header.text)
    head = c.heading(data.headline, size=28)
    summary = c.paragraph(data.summary, color=MUTED) if data.summary else c.Part("")
    rows.append(c.row(head.html + summary.html))
    text.append("\n".join(x for x in (head.text, summary.text) if x))
    if data.stats:
        tiles = c.stat_tiles(data.stats[:3])
        rows.append(c.row(tiles.html))
        text.append(tiles.text)
    if data.most_watched:
        lines = [_compact_row(item, poster_w=36, poster_h=54) for item in data.most_watched[:3]]
        rows.append(c.row(c.eyebrow("Most watched").html + "".join(ln.html for ln in lines)))
        text.append("MOST WATCHED\n" + "\n".join(ln.text for ln in lines))
    for heading_text, lines_text in data.sections:
        body = "".join(c.paragraph(line, size=14, margin="0 0 6px").html for line in lines_text)
        rows.append(c.row(c.eyebrow(heading_text).html + body))
        text.append(heading_text.upper() + "\n" + "\n".join(lines_text))
    if data.storage_sentence:
        bar = c.storage_bar(data.storage_sentence, data.storage_percent)
        rows.append(c.row(c.eyebrow("Storage").html + bar.html))
        text.append("STORAGE\n" + bar.text)
    if data.health:
        health = c.health_lines(data.health)
        rows.append(c.row(c.eyebrow("Health").html + health.html))
        text.append("HEALTH\n" + health.text)
    foot = c.footer(data.footer)
    rows.append(foot.html)
    text.append(foot.text)
    return _finish(
        subject=data.subject,
        preheader=data.preheader,
        rows=rows,
        text_blocks=text,
        images=data.images,
        tier=HOUSE,
        footer=data.footer,
        push_title=_push_title(None, data.headline),
        push_lines=[data.summary] if data.summary else [],
        push_link=data.push_link,
    )


# ---- 3. One title ----------------------------------------------------------------


@dataclass
class OneTitleData:
    subject: str
    preheader: str
    eyebrow: str
    item: Title
    footer: Footer
    quote: str = ""
    lead: str = ""
    backdrop_cid: str = ""
    curator: Optional[Curator] = None
    images: List[InlineImage] = field(default_factory=list)
    logo_cid: str = ""
    push_link: str = ""
    # A person (a whisper or a share) speaks instead of a curator.
    from_person: str = ""


def one_title(data: OneTitleData) -> RenderedEmail:
    """Whispers, shares, nudges, single arrivals and member recommendations."""
    rows: List[str] = []
    text: List[str] = []
    header = c.brand_header(logo_cid=data.logo_cid)
    rows.append(header.html)
    text.append(header.text)

    top = ""
    top_text: List[str] = []
    if data.curator and not data.from_person:
        card = c.curator_card(data.curator)
        top += card.html
        top_text.append(card.text)
    eb = c.eyebrow(data.eyebrow)
    top += eb.html
    top_text.append(eb.text)
    if data.quote:
        quote = c.heading(f"“{data.quote}”", size=24)
        top += quote.html
        top_text.append(quote.text)
    if data.lead:
        lead = c.paragraph(data.lead, size=14, color=MUTED)
        top += lead.html
        top_text.append(lead.text)
    rows.append(c.row(top))
    text.append("\n".join(top_text))

    if data.backdrop_cid:
        rows.append(
            c.row(
                f'<img src="cid:{c.esc(data.backdrop_cid)}" width="536" alt="" '
                f'style="display:block;width:100%;max-width:536px;height:auto;border-radius:{R_MD}px;border:0">'
            )
        )

    item = data.item
    poster = c.poster(item, width=84, height=126, radius=R_SM)
    facts = c.paragraph(item.facts, size=13, color=MUTED, margin="0 0 10px") if item.facts else c.Part("")
    synopsis = c.paragraph(item.synopsis or item.reason, size=14, margin="0 0 16px") if (item.synopsis or item.reason) else c.Part("")
    play = c.button("Play in Projectionist", item.play_url or item.url)
    rows.append(
        c.row(
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            f'<td width="96" valign="top">{poster.html}</td>'
            f'<td valign="top" style="padding-left:18px">{c.heading(item.title, size=22, year=item.year).html}'
            f"{facts.html}{synopsis.html}{play.html}</td></tr></table>"
        )
    )
    text.append("\n".join(x for x in (item.label, item.facts, item.synopsis or item.reason, play.text) if x))

    if data.curator and not data.from_person and data.curator.sign_off:
        closing = c.sign_off(data.curator)
        rows.append(c.row(closing.html))
        text.append(closing.text)

    foot = c.footer(data.footer)
    rows.append(foot.html)
    text.append(foot.text)

    speaker = data.from_person or (data.curator.name if data.curator else "Projectionist")
    push_lines = [item.label]
    if data.quote:
        push_lines.append(f"“{data.quote}”")
    elif item.reason:
        push_lines.append(item.reason)
    return _finish(
        subject=data.subject,
        preheader=data.preheader,
        rows=rows,
        text_blocks=text,
        images=data.images,
        tier=PERSONAL if (data.curator or data.from_person) else HOUSE,
        footer=data.footer,
        push_title=f"{speaker}: {data.eyebrow if data.from_person else item.title}",
        push_lines=push_lines,
        push_link=data.push_link or item.url,
    )


# ---- 4. Notice ----------------------------------------------------------------------


@dataclass
class NoticeData:
    subject: str
    preheader: str
    eyebrow: str
    headline: str
    sentence: str
    footer: Footer
    facts: List[Tuple[str, str]] = field(default_factory=list)
    button_label: str = ""
    button_url: str = ""
    second_line: str = ""
    second_label: str = ""
    second_url: str = ""
    body_lines: List[str] = field(default_factory=list)
    logo_cid: str = ""
    images: List[InlineImage] = field(default_factory=list)


def notice(data: NoticeData) -> RenderedEmail:
    """Sign-in notices, access requests, invites, the mail test and owner alerts."""
    rows: List[str] = []
    text: List[str] = []
    header = c.brand_header(logo_cid=data.logo_cid)
    rows.append(header.html)
    text.append(header.text)
    eb = c.eyebrow(data.eyebrow) if data.eyebrow else c.Part("")
    head = c.heading(data.headline)
    sentence = c.paragraph(data.sentence, color=MUTED) if data.sentence else c.Part("")
    extra = "".join(c.paragraph(line, size=14, color=MUTED, margin="10px 0 0").html for line in data.body_lines)
    rows.append(c.row(eb.html + head.html + sentence.html + extra))
    text.append("\n".join(x for x in (eb.text, head.text, sentence.text, *data.body_lines) if x))
    if data.facts:
        facts = c.facts_panel(data.facts)
        rows.append(c.row(facts.html))
        text.append(facts.text)
    action_html = ""
    action_text: List[str] = []
    if data.button_label:
        btn = c.button(data.button_label, data.button_url)
        action_html += btn.html
        if btn.text:
            action_text.append(btn.text)
    if data.second_label:
        second = c.text_link(data.second_label, data.second_url)
        action_html += ("&nbsp;&nbsp;" if action_html else "") + second.html
        action_text.append(second.text)
    if data.second_line:
        action_html += (
            ("&nbsp;&nbsp;" if action_html else "")
            + f'<span class="pj-muted" style="font-family:{c.SANS};font-size:13px;color:{MUTED}">{c.esc(data.second_line)}</span>'
        )
        action_text.append(data.second_line)
    if action_html:
        rows.append(c.row(action_html))
        text.append("\n".join(action_text))
    foot = c.footer(data.footer)
    rows.append(foot.html)
    text.append(foot.text)
    return _finish(
        subject=data.subject,
        preheader=data.preheader,
        rows=rows,
        text_blocks=text,
        images=data.images,
        tier=HOUSE,
        footer=data.footer,
        push_title=_push_title(None, data.headline),
        push_lines=[data.sentence] if data.sentence else [],
        push_link=data.button_url,
    )


# ---- plain message (no dedicated layout) -----------------------------------------


def plain_message(
    *,
    subject: str,
    text: str,
    eyebrow_label: str = "",
    why: str = "",
    links: Sequence[Tuple[str, str]] = (),
    unsubscribe_url: str = "",
    one_click: bool = False,
    security: bool = False,
) -> RenderedEmail:
    """Brand header, the paragraphs, footer. For account notices without their own layout."""
    rows: List[str] = []
    blocks = [block.strip() for block in str(text or "").strip().split("\n\n") if block.strip()]
    header = c.brand_header()
    rows.append(header.html)
    eb = c.eyebrow(eyebrow_label) if eyebrow_label else c.Part("")
    head = c.heading(subject)
    body = "".join(c.paragraph(block, margin="0 0 12px").html for block in blocks)
    rows.append(c.row(eb.html + head.html + body))
    info = Footer(why=why, links=links, unsubscribe_url=unsubscribe_url, one_click=one_click, security=security)
    foot = c.footer(info)
    rows.append(foot.html)
    text_blocks = [header.text, "\n".join(x for x in (eb.text, head.text) if x), *blocks, foot.text]
    preheader = blocks[0][:140] if blocks else subject
    return _finish(
        subject=subject,
        preheader=preheader,
        rows=rows,
        text_blocks=text_blocks,
        images=(),
        tier=HOUSE,
        footer=info,
        push_title=_push_title(None, subject),
        push_lines=blocks[:1],
        push_link=links[0][1] if links else "",
    )
