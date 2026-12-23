"""Email building blocks: tables and inline styles only (design/specs/email.md).

Each component returns a ``Part``: the HTML for the email and the matching
plain text. Every value from outside is escaped here, so layouts pass raw
strings. No template engine, no CSS variables, no layout ``<style>``.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple

from projectionist.mail.kit.model import (
    ACCENT,
    ACCENT_INK,
    ACCENT_PANEL,
    ACCENT_RGB,
    BRAND_HEADER_CID,
    CARD,
    HAIRLINE,
    LIGHT_ACCENT,
    LIGHT_ACCENT_INK,
    LIGHT_ACCENT_PANEL,
    LIGHT_ACCENT_RGB,
    LIGHT_CARD,
    LIGHT_HAIRLINE,
    LIGHT_MUTED,
    LIGHT_ON_ACCENT,
    LIGHT_PAGE,
    LIGHT_PANEL,
    LIGHT_RAISED,
    LIGHT_SUCCESS,
    LIGHT_TEXT,
    MONO,
    MUTED,
    ON_ACCENT,
    PAGE,
    PANEL,
    R_LG,
    R_MD,
    R_SM,
    RAISED,
    SANS,
    SUCCESS,
    TEXT,
    VOICE,
    Curator,
    Footer,
    HealthLine,
    LiveLine,
    Stat,
    Title,
)


@dataclass(frozen=True)
class Part:
    html: str
    text: str = ""


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _tone_class(color: str) -> str:
    if color == TEXT:
        return "pj-text"
    if color == MUTED:
        return "pj-muted"
    if color in (ACCENT_INK, ACCENT):
        return "pj-ink"
    return ""


def _class_attr(cls: str) -> str:
    return f' class="{cls}"' if cls else ""


def _font(
    size: int,
    *,
    color: str = TEXT,
    weight: int = 400,
    mono: bool = False,
    voice: bool = False,
    margin: str = "0",
) -> str:
    if voice:
        family = VOICE
        style = "font-style:italic;"
    elif mono:
        family = MONO
        style = ""
    else:
        family = SANS
        style = ""
    return (
        f"font-family:{family};{style}font-size:{size}px;line-height:1.55;color:{color};"
        f"font-weight:{weight};margin:{margin}"
    )


def row(inner: str, *, padding: str = "28px 32px 0") -> str:
    """One section of the card."""
    return f'<tr><td class="pj-pad" style="padding:{padding}">{inner}</td></tr>'


def text_link(label: str, url: str, *, color: str = ACCENT_INK, size: int = 14) -> Part:
    cls = _class_attr(_tone_class(color))
    if not url:
        return Part(
            f'<span{cls} style="color:{color};font-family:{SANS};font-weight:600;font-size:{size}px">{esc(label)}</span>',
            label,
        )
    markup = (
        f'<a href="{esc(url)}"{cls} style="color:{color};font-family:{SANS};font-weight:600;'
        f'font-size:{size}px;text-decoration:none">{esc(label)}</a>'
    )
    return Part(markup, f"{label.rstrip(' →')}: {url}")


def button(label: str, url: str, *, large: bool = False) -> Part:
    padding = "12px 22px" if large else "9px 16px"
    size = 15 if large else 14
    style = (
        f"display:inline-block;background:{ACCENT};color:{ON_ACCENT};font-family:{SANS};"
        f"font-weight:700;font-size:{size}px;text-decoration:none;padding:{padding};border-radius:{R_MD}px"
    )
    if not url:
        return Part(f'<span class="pj-btn" style="{style}">{esc(label)}</span>', "")
    return Part(f'<a class="pj-btn" href="{esc(url)}" style="{style}">{esc(label)}</a>', f"{label}: {url}")


def brand_header(*, aside: str = "", logo_cid: str = "") -> Part:
    """The brand header picture (projector + wordmark). ``logo_cid`` replaces it with the owner's logo."""
    if logo_cid:
        mark = (
            f'<img src="cid:{esc(logo_cid)}" alt="Projectionist" height="28" '
            'style="height:28px;max-width:200px;border:0;vertical-align:middle">'
        )
        markup = (
            f'<tr><td class="pj-pad pj-rule" style="padding:24px 32px;border-bottom:1px solid {HAIRLINE}">'
            '<table width="100%" role="presentation" cellpadding="0" cellspacing="0"><tr>'
            f'<td class="pj-text" style="font-family:{SANS};font-weight:700;font-size:20px;color:{TEXT}">{mark}</td>'
            f'<td class="pj-muted" align="right" style="font-family:{MONO};font-size:12px;color:{MUTED}">{esc(aside)}</td>'
            "</tr></table></td></tr>"
        )
    else:
        aside_row = (
            f'<tr><td class="pj-pad pj-muted" align="right" style="padding:10px 32px 12px;font-family:{MONO};font-size:12px;'
            f'color:{MUTED}">{esc(aside)}</td></tr>'
            if aside
            else ""
        )
        markup = (
            f'<tr><td style="padding:0;background:{PAGE};font-family:{SANS};font-weight:700;font-size:20px;color:{TEXT}">'
            f'<!--pj-mark--><img src="cid:{BRAND_HEADER_CID}" width="600" height="150" alt="Projectionist" '
            'style="display:block;width:100%;max-width:600px;height:auto;border:0"><!--/pj-mark--></td></tr>'
            f"{aside_row}"
            f'<tr><td class="pj-rule" style="font-size:0;line-height:0;border-bottom:1px solid {HAIRLINE}">&nbsp;</td></tr>'
        )
    return Part(markup, f"PROJECTIONIST{(' · ' + aside) if aside else ''}")


def eyebrow(label: str) -> Part:
    style = (
        f"font-family:{MONO};font-size:11px;letter-spacing:.14em;text-transform:uppercase;"
        f"font-weight:700;color:{ACCENT_INK};margin:0 0 12px"
    )
    return Part(f'<div class="pj-ink" style="{style}">{esc(label)}</div>', label.upper())


def heading(value: str, *, size: int = 24, year: Optional[int] = None, margin: str = "0 0 8px") -> Part:
    year_markup = f' <span class="pj-muted" style="font-weight:400;color:{MUTED}">({esc(year)})</span>' if year else ""
    style = f"font-family:{SANS};font-weight:700;font-size:{size}px;line-height:1.15;color:{TEXT};margin:{margin}"
    text = f"{value} ({year})" if year else value
    return Part(f'<div class="pj-text" style="{style}">{esc(value)}{year_markup}</div>', text)


def paragraph(
    value: str,
    *,
    size: int = 15,
    color: str = TEXT,
    margin: str = "0",
    mono: bool = False,
    voice: bool = False,
) -> Part:
    escaped = esc(value).replace("\n", "<br>")
    cls = _class_attr(_tone_class(color))
    return Part(f'<div{cls} style="{_font(size, color=color, margin=margin, mono=mono, voice=voice)}">{escaped}</div>', value)


def rich(markup: str, text: str, *, size: int = 15, color: str = TEXT, margin: str = "0") -> Part:
    """A paragraph whose markup the caller already escaped (for <b> inside a line)."""
    cls = _class_attr(_tone_class(color))
    return Part(f'<div{cls} style="{_font(size, color=color, margin=margin)}">{markup}</div>', text)


def poster(item: Title, *, width: int, height: int, radius: int = R_MD) -> Part:
    """An inline (cid:) poster, or a quiet block with the title when there is none."""
    if item.poster_cid:
        markup = (
            f'<img src="cid:{esc(item.poster_cid)}" width="{width}" height="{height}" alt="{esc(item.label)}" '
            f'class="pj-panel pj-muted" style="display:block;width:{width}px;height:{height}px;border-radius:{radius}px;border:0;'
            f'background:{PANEL};color:{MUTED};font-family:{SANS};font-size:12px">'
        )
    else:
        markup = (
            f'<table class="pj-panel" role="presentation" cellpadding="0" cellspacing="0" width="{width}" '
            f'style="width:{width}px;height:{height}px;background:{PANEL};border:1px solid {HAIRLINE};border-radius:{radius}px">'
            f'<tr><td class="pj-muted" valign="bottom" style="padding:8px;font-family:{SANS};font-weight:700;'
            f'font-size:{12 if width < 120 else 14}px;line-height:1.2;color:{MUTED};height:{height - 16}px">'
            f"{esc(item.title) if width >= 60 else ''}</td></tr></table>"
        )
    return Part(markup, "")


def curator_card(curator: Curator) -> Part:
    monogram = (
        f'<div style="width:40px;height:40px;border-radius:50%;background:{esc(curator.accent)};color:{ON_ACCENT};'
        f'font-family:{SANS};font-weight:700;font-size:18px;line-height:40px;text-align:center">'
        f"{esc(curator.monogram)}</div>"
    )
    tagline = (
        f'<div class="pj-muted" style="{_font(12, color=MUTED)}">{esc(curator.tagline)}</div>' if curator.tagline else ""
    )
    markup = (
        '<table role="presentation" cellpadding="0" cellspacing="0"><tr>'
        f'<td valign="middle">{monogram}</td>'
        f'<td valign="middle" style="padding-left:12px"><div class="pj-text" style="{_font(14)}"><b>{esc(curator.name)}</b> '
        f'<span class="pj-muted" style="color:{MUTED}">· your curator</span></div>{tagline}</td></tr></table>'
        f'<div style="height:3px;width:56px;border-radius:2px;background:{esc(curator.accent)};margin:18px 0 18px"></div>'
    )
    text = f"{curator.name} · your curator" + (f"\n{curator.tagline}" if curator.tagline else "")
    return Part(markup, text)


def sign_off(curator: Curator) -> Part:
    line = curator.sign_off.strip()
    talk = text_link(f"Talk to {curator.name} →", curator.chat_url)
    monogram = (
        f'<div style="width:32px;height:32px;border-radius:50%;background:{esc(curator.accent)};color:{ON_ACCENT};'
        f'font-family:{SANS};font-weight:700;font-size:14px;line-height:32px;text-align:center">'
        f"{esc(curator.monogram)}</div>"
    )
    markup = (
        f'<table class="pj-rule" role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-top:1px solid {HAIRLINE}"><tr>'
        f'<td style="padding-top:22px" width="40" valign="top">{monogram}</td>'
        f'<td style="padding:22px 0 0 12px" valign="top">'
        + (f'<div class="pj-text" style="{_font(15, voice=True, margin="0 0 2px")}">{esc(line)}</div>' if line else "")
        + f'<div class="pj-muted" style="{_font(13, color=MUTED)}">— {esc(curator.name)}. Tell me what you thought: {talk.html}</div>'
        "</td></tr></table>"
    )
    text_lines = [line] if line else []
    text_lines.append(f"— {curator.name}. Tell me what you thought: {curator.chat_url or 'in chat'}")
    return Part(markup, "\n".join(text_lines))


def panel(inner: str, *, accent: bool = False) -> str:
    cls = "pj-accent-panel" if accent else "pj-panel"
    background = ACCENT_PANEL if accent else PANEL
    border = f"1px solid rgba({ACCENT_RGB},.28)" if accent else f"1px solid {HAIRLINE}"
    return (
        f'<table class="{cls}" role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:{background};border:{border};border-radius:{R_MD}px"><tr><td style="padding:18px 20px">{inner}</td></tr></table>'
    )


def facts_panel(rows: Sequence[Tuple[str, str]]) -> Part:
    cells = "".join(
        f'<tr><td class="pj-muted" style="padding:7px 0;font-family:{MONO};font-size:12px;color:{MUTED};width:120px">{esc(k)}</td>'
        f'<td class="pj-text" style="padding:7px 0;font-family:{SANS};font-size:14px;color:{TEXT}">{esc(v)}</td></tr>'
        for k, v in rows
    )
    markup = (
        f'<table class="pj-panel" role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:{PANEL};border:1px solid {HAIRLINE};border-radius:{R_MD}px">'
        f'<tr><td style="padding:10px 20px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{cells}'
        "</table></td></tr></table>"
    )
    return Part(markup, "\n".join(f"{k}: {v}" for k, v in rows))


def stat_tiles(stats: Sequence[Stat]) -> Part:
    cells = []
    for index, stat in enumerate(stats):
        pad = "0" if index == len(stats) - 1 else "10px"
        cells.append(
            f'<td class="pj-stack" width="33%" style="padding-right:{pad}">'
            f'<table class="pj-panel" role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="background:{PANEL};border:1px solid {HAIRLINE};border-radius:{R_MD}px">'
            f'<tr><td style="padding:16px 18px"><div class="pj-text" style="{_font(26, weight=700, mono=True)}">{esc(stat.value)}</div>'
            f'<div class="pj-muted" style="{_font(12, color=MUTED)}">{esc(stat.label)}</div></td></tr></table></td>'
        )
    markup = f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{"".join(cells)}</tr></table>'
    return Part(markup, " · ".join(f"{s.value} {s.label}" for s in stats))


def storage_bar(sentence: str, percent: Optional[float]) -> Part:
    bar = ""
    if percent is not None:
        width = max(0, min(100, int(round(percent))))
        bar = (
            f'<div class="pj-raised" style="height:8px;border-radius:{R_SM}px;background:{RAISED};overflow:hidden">'
            f'<div class="pj-bar" style="width:{width}%;height:8px;background:{ACCENT}"></div></div>'
        )
    return Part(f'<div class="pj-text" style="{_font(14, margin="0 0 10px")}">{esc(sentence)}</div>{bar}', sentence)


def health_lines(lines: Sequence[HealthLine]) -> Part:
    parts = []
    texts = []
    for index, line in enumerate(lines):
        dot = SUCCESS if line.ok else ACCENT
        dot_cls = "pj-dot-ok" if line.ok else "pj-dot-warn"
        margin = "0" if index == len(lines) - 1 else "0 0 6px"
        link = ""
        if line.link_label:
            link = " " + text_link(line.link_label, line.link_url).html
        parts.append(
            f'<div class="pj-text" style="{_font(14, margin=margin)}"><span class="{dot_cls}" style="display:inline-block;width:8px;height:8px;'
            f'border-radius:50%;background:{dot}"></span>&nbsp; {esc(line.text)}{link}</div>'
        )
        texts.append(("✓ " if line.ok else "! ") + line.text + (f" {line.link_url}" if line.link_url else ""))
    return Part("".join(parts), "\n".join(texts))


def live_lines(lines: Sequence[LiveLine]) -> Part:
    parts = []
    for index, line in enumerate(lines):
        margin = "0" if index == len(lines) - 1 else "0"
        note = f" · {esc(line.note)}" if line.note else ""
        parts.append(
            f'<div class="pj-text" style="{_font(14, margin=margin)}"><b>{esc(line.channel)}</b> · '
            f'<span class="pj-muted" style="font-family:{MONO};font-size:12px;color:{MUTED}">{esc(line.when)}</span>{note}</div>'
        )
    text = "\n".join(f"{ln.channel} · {ln.when}" + (f" · {ln.note}" if ln.note else "") for ln in lines)
    return Part("".join(parts), text)


def footer(info: Footer) -> Part:
    links = list(info.links)
    if info.unsubscribe_url and not info.security:
        links.append(("Unsubscribe", info.unsubscribe_url))
    link_markup = " · ".join(
        (f'<a class="pj-muted" href="{esc(url)}" style="color:{MUTED}">{esc(label)}</a>' if url else esc(label)) for label, url in links
    )
    why = info.why.strip()
    if info.security and "can't be turned off" not in why:
        why = (why + " " if why else "") + "Security emails are always sent; they can't be turned off."
    markup = (
        f'<tr><td style="padding:24px 0 0"></td></tr>'
        f'<tr><td class="pj-pad pj-rule pj-muted" style="padding:22px 32px 26px;border-top:1px solid {HAIRLINE};font-family:{SANS};'
        f'font-size:12px;line-height:1.6;color:{MUTED}">{esc(why)}'
        + "<!--pj-footer-extra-->"
        + (f"<br>{link_markup}" if link_markup else "")
        + "</td></tr>"
    )
    text_links = "\n".join(f"{label}: {url}" for label, url in links if url)
    return Part(markup, why + ("\n" + text_links if text_links else ""))


STACK_CSS = (
    "@media only screen and (max-width:480px){"
    ".pj-card{width:100%!important;border-radius:0!important;border-left:0!important;border-right:0!important}"
    ".pj-pad{padding-left:20px!important;padding-right:20px!important}"
    ".pj-stack{display:block!important;width:100%!important;padding:0 0 18px 0!important}"
    ".pj-hide{display:none!important}"
    "}"
)

LIGHT_CSS = (
    "@media (prefers-color-scheme:light){"
    f".pj-page{{background-color:{LIGHT_PAGE}!important;background:{LIGHT_PAGE}!important}}"
    f".pj-preheader{{color:{LIGHT_PAGE}!important}}"
    f".pj-card{{background-color:{LIGHT_CARD}!important;background:{LIGHT_CARD}!important;border-color:{LIGHT_HAIRLINE}!important}}"
    f".pj-panel{{background-color:{LIGHT_PANEL}!important;background:{LIGHT_PANEL}!important;border-color:{LIGHT_HAIRLINE}!important}}"
    f".pj-accent-panel{{background-color:{LIGHT_ACCENT_PANEL}!important;background:{LIGHT_ACCENT_PANEL}!important;border-color:rgba({LIGHT_ACCENT_RGB},.28)!important}}"
    f".pj-raised{{background-color:{LIGHT_RAISED}!important;background:{LIGHT_RAISED}!important}}"
    f".pj-rule{{border-color:{LIGHT_HAIRLINE}!important}}"
    f".pj-text{{color:{LIGHT_TEXT}!important}}"
    f".pj-muted{{color:{LIGHT_MUTED}!important}}"
    f".pj-ink{{color:{LIGHT_ACCENT_INK}!important}}"
    f".pj-btn{{background-color:{LIGHT_ACCENT}!important;background:{LIGHT_ACCENT}!important;color:{LIGHT_ON_ACCENT}!important}}"
    f".pj-bar{{background-color:{LIGHT_ACCENT}!important;background:{LIGHT_ACCENT}!important}}"
    f".pj-dot-ok{{background-color:{LIGHT_SUCCESS}!important;background:{LIGHT_SUCCESS}!important}}"
    f".pj-dot-warn{{background-color:{LIGHT_ACCENT}!important;background:{LIGHT_ACCENT}!important}}"
    "}"
)


def document(*, subject: str, preheader: str, rows: Iterable[str]) -> str:
    """The full email: Lights Down inline, Lights Up via prefers-color-scheme: light."""
    filler = "&zwnj;&nbsp;" * 40
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="dark light"><meta name="supported-color-schemes" content="dark light">'
        f"<title>{esc(subject)}</title><style>{STACK_CSS}{LIGHT_CSS}</style></head>"
        f'<body class="pj-page" style="margin:0;padding:0;background:{PAGE}">'
        f'<div class="pj-preheader" style="display:none;max-height:0;overflow:hidden;opacity:0;color:{PAGE}">{esc(preheader)}{filler}</div>'
        f'<table class="pj-page" role="presentation" width="100%" cellpadding="0" cellspacing="0" bgcolor="{PAGE}" style="background:{PAGE}">'
        '<tr><td align="center" style="padding:24px 0">'
        f'<table class="pj-card" role="presentation" width="600" cellpadding="0" cellspacing="0" '
        f'style="width:600px;max-width:600px;background:{CARD};border:1px solid {HAIRLINE};border-radius:{R_LG}px;overflow:hidden;border-collapse:separate">'
        + "".join(rows)
        + "</table></td></tr></table></body></html>"
    )
