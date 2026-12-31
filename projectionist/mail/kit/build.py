"""Builders: from what a sender knows to a finished kit email.

Each sender (weekly letter, nudges, whispers, notices, ...) hands plain facts to
one of these, and gets a ``RenderedEmail`` it passes to ``deliver_notification``
or ``send_mail``. Layout and voice live in the kit; links always go through the
household's front door.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from projectionist.mail.kit import layouts
from projectionist.mail.kit.curator import curator_for, letter_voice
from projectionist.mail.kit.images import PosterSet, default_fetcher
from projectionist.mail.kit.model import (
    Curator,
    HealthLine,
    LiveLine,
    RenderedEmail,
    Stat,
    Title,
)
from projectionist.mail.links import front_door, kit_footer, notification_footer
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    youth_ceiling_for,
    youth_gate_active,
    youth_visible_rows,
)

logger = logging.getLogger(__name__)

MEMBER_LETTER_NEW_CAP = 5
MEMBER_LETTER_MORE_CAP = 3
MEMBER_LETTER_CONTINUE_CAP = 2


def _clean_year(value: Any) -> Optional[int]:
    try:
        return int(value) if value not in (None, "", 0) else None
    except (TypeError, ValueError):
        return None


def _facts(row: Optional[Mapping[str, Any]]) -> str:
    if not row:
        return ""
    bits: List[str] = []
    year = _clean_year(row.get("year"))
    media = str(row.get("media_type") or "").lower()
    if media in {"show", "episode", "season"}:
        bits.append("Series")
    elif media == "movie":
        bits.append("Film")
    rating = str(row.get("content_rating") or "").strip()
    if rating:
        bits.append(rating)
    try:
        minutes = int(round(int(row.get("duration_ms") or 0) / 60000))
    except (TypeError, ValueError):
        minutes = 0
    if minutes > 0 and media != "show":
        bits.append(f"{minutes} min")
    # The year is already in the title's label; facts carry only what the label lacks.
    del year
    return " · ".join(bits)


def _library_row(db: Any, item: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        from projectionist.notifications.recommendation_reasons import library_row_for_ref

        return library_row_for_ref(db, item)
    except Exception:  # noqa: BLE001
        return None


def title_for(
    db: Any,
    settings: Any,
    item: Mapping[str, Any],
    *,
    reason: str = "",
    synopsis: str = "",
) -> Title:
    """A kit ``Title`` for a digest / notification item, linked through the front door."""
    row = _library_row(db, item) or {}
    rating_key = str(item.get("rating_key") or item.get("plex_rating_key") or row.get("rating_key") or "").strip()
    media = str(row.get("media_type") or item.get("media_type") or "movie").lower()
    item_id = row.get("id")
    if item_id and media in {"movie", "show"}:
        title_url = front_door(settings, f"/title/{media}/{int(item_id)}")
    elif rating_key:
        title_url = front_door(settings, f"/watch/{rating_key}")
    else:
        title_url = front_door(settings, "/")
    play_url = front_door(settings, f"/watch/{rating_key}") if rating_key and media != "show" else title_url
    overview = str(row.get("overview") or row.get("summary") or "").strip()
    if len(overview) > 220:
        overview = overview[:217].rstrip() + "…"
    return Title(
        title=str(item.get("title") or row.get("title") or "Untitled").strip() or "Untitled",
        year=_clean_year(item.get("year") or row.get("year")),
        facts=_facts(row) or _facts(item),
        reason=reason or str(item.get("why") or "").strip(),
        synopsis=synopsis or overview,
        url=title_url,
        play_url=play_url,
        rating_key=rating_key,
    )


def _posters(settings: Any, fetch: bool) -> PosterSet:
    return PosterSet(default_fetcher(settings) if fetch else None)


def user_for(db: Any, user_id: str) -> Dict[str, Any]:
    """The user's dict for footers and curator cards (a bare id when unreadable)."""
    try:
        row = db.get_user(user_id)
        if row is not None:
            return dict(db._row_to_user(row))
    except Exception:  # noqa: BLE001
        pass
    return {"id": user_id}


def _user_first_name(user: Mapping[str, Any]) -> str:
    return str(user.get("preferred_name") or user.get("display_name") or "there").strip() or "there"


# ---- one title ---------------------------------------------------------------------


def one_title_email(
    db: Any,
    settings: Any,
    user: Mapping[str, Any],
    *,
    kind: str,
    eyebrow: str,
    item: Mapping[str, Any],
    subject: str,
    why: str = "",
    quote: str = "",
    from_person: str = "",
    personal: bool = True,
    fetch_posters: bool = True,
    footer_why: str = "",
) -> RenderedEmail:
    """Whisper, shared title, nudge, arrival or member recommendation."""
    title = title_for(db, settings, item, reason=why)
    posters = _posters(settings, fetch_posters)
    title = posters.attach(title, 84, 126)
    curator: Optional[Curator] = None
    if personal and not from_person:
        curator, _voice = curator_for(db, settings, user, chat_url=front_door(settings, "/chat"))
    footer = notification_footer(
        db,
        settings,
        user_id=str(user.get("id") or ""),
        kind=kind,
        why=footer_why or "You are getting this because of your notification settings.",
    )
    preheader = (why or title.facts or title.label)[:140]
    return layouts.one_title(
        layouts.OneTitleData(
            subject=subject,
            preheader=preheader,
            eyebrow=eyebrow,
            item=title,
            footer=footer,
            quote=quote,
            lead=f"{from_person} thought you'd like this." if from_person else "",
            curator=curator,
            images=list(posters.images),
            from_person=from_person,
            push_link=title.url,
        )
    )


# ---- notice --------------------------------------------------------------------------


def notice_email(
    db: Any,
    settings: Any,
    user: Optional[Mapping[str, Any]],
    *,
    kind: str,
    subject: str,
    eyebrow: str,
    headline: str,
    sentence: str,
    facts: Sequence[Tuple[str, str]] = (),
    button_label: str = "",
    button_url: str = "",
    second_line: str = "",
    second_label: str = "",
    second_url: str = "",
    security: bool = False,
    allow_unsubscribe: bool = True,
    why: str = "",
    body_lines: Sequence[str] = (),
) -> RenderedEmail:
    """Sign-in notice, access request, invite or the mail test."""
    if security:
        footer = kit_footer(settings, why=why or "Security notices can't be turned off.", security=True)
    elif not allow_unsubscribe or user is None or not str(user.get("id") or ""):
        footer = kit_footer(
            settings,
            why=why or "Sent by your household's Projectionist.",
            allow_unsubscribe=allow_unsubscribe,
        )
    else:
        footer = notification_footer(
            db, settings, user_id=str(user.get("id")), kind=kind,
            why=why or "You are getting this because of your notification settings.",
        )
    return layouts.notice(
        layouts.NoticeData(
            subject=subject,
            preheader=sentence[:140],
            eyebrow=eyebrow,
            headline=headline,
            sentence=sentence,
            footer=footer,
            facts=list(facts),
            button_label=button_label,
            button_url=button_url,
            second_line=second_line,
            second_label=second_label,
            second_url=second_url,
            body_lines=list(body_lines),
        )
    )


def mail_test_email(settings: Any) -> RenderedEmail:
    """The Email & push test message."""
    return notice_email(
        None,
        settings,
        None,
        kind="account",
        subject="Projectionist mail test",
        eyebrow="Mail test",
        headline="Your mail settings are working",
        sentence="If you can read this, Projectionist can send email for your household.",
        button_label="Open Projectionist",
        button_url=front_door(settings, "/"),
        why="You pressed Send test in Admin → Letters & alerts → Email & push.",
    )


def year_in_review_email(
    db: Any,
    settings: Any,
    user: Mapping[str, Any],
    *,
    year: int,
    tease: bool,
) -> RenderedEmail:
    """Year in review: the Letter layout with the reel as its one section."""
    from dataclasses import replace

    member = _user_first_name(user)
    base, _voice = curator_for(db, settings, user, chat_url=front_door(settings, "/chat"))
    # The reel has its own copy; the opener is the curator's template line, not a weekly generation.
    opener = f"{base.name} here. Your year at the pictures is ready to look back on." if not tease else f"{base.name} here. Your year is almost ready."
    sign_off = base.sign_off
    curator = replace(base, opener=opener, sign_off=sign_off)
    if tease:
        subject = f"Your {year} reel is almost ready"
        lines = [
            f"A short Year in Review for {year} is being lined up. Peek early when you are ready; the full drop lands in January."
        ]
        cta = "Peek at your reel"
    else:
        subject = f"Your {year} Year in Review is ready"
        lines = [
            f"Your private {year} cinema reel is ready.",
            "It counts your own Plex plays this year, not the household's and not only titles played inside Projectionist.",
        ]
        cta = "Watch your reel"
    footer = notification_footer(
        db,
        settings,
        user_id=str(user.get("id") or ""),
        kind="year-in-review",
        why="You are getting this because Year in Review is on for your account.",
    )
    return layouts.year_in_review(
        layouts.LetterData(
            subject=subject,
            preheader=lines[0][:140],
            greeting=f"Hi {member}",
            curator=curator,
            footer=footer,
            week_label=str(year),
            extra_sections=[(f"Your {year}", lines)],
            cta_label=cta,
            cta_url=front_door(settings, f"/year-in-review/{int(year)}"),
            push_link=front_door(settings, f"/year-in-review/{int(year)}"),
        )
    )


# ---- member weekly letter ------------------------------------------------------------


def _week_number(now: Optional[float]) -> int:
    ts = time.time() if now is None else float(now)
    return int(ts // (7 * 86400))


def _week_label(now: Optional[float]) -> str:
    ts = time.time() if now is None else float(now)
    return "Week of " + datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%B %-d")


def youth_item_visible(
    db: Any,
    settings: Any,
    user: Mapping[str, Any],
    item: Mapping[str, Any],
) -> bool:
    """Fail-closed youth check for one letter item (checks DB row when available, else item)."""
    if not youth_gate_active(user):
        return True
    row = _library_row(db, item)
    candidate: Mapping[str, Any] = row if row is not None else item
    return bool(youth_visible_rows([candidate], user=user, settings=settings, db=db))


def visible_continue_rows(
    db: Any,
    settings: Any,
    user: Mapping[str, Any],
    *,
    limit: int = MEMBER_LETTER_CONTINUE_CAP,
) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """This member's unfinished titles that pass their youth rating gate."""
    from projectionist.library import member_progress

    gated = youth_gate_active(user)
    fetch_limit = max(limit * 4, 20) if gated else limit
    try:
        rows = member_progress.in_progress(db, str(user.get("id") or ""), limit=fetch_limit)
    except Exception:  # noqa: BLE001
        return []
    out: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for row in rows:
        rating_key = str(row.get("rating_key") or "")
        lookup_key = (
            str(row.get("show_rating_key") or "")
            if row.get("media_type") == "episode" and row.get("show_rating_key")
            else rating_key
        )
        item = _library_item(db, lookup_key)
        if gated:
            if item is None or not youth_visible_rows([item], user=user, settings=settings, db=db):
                continue
        elif item is None:
            item = {"rating_key": rating_key, "title": rating_key}
        out.append((row, item))
        if len(out) >= limit:
            break
    return out


def _continue_titles(
    db: Any,
    settings: Any,
    user: Mapping[str, Any],
    posters: PosterSet,
    rows: Optional[Sequence[Tuple[Dict[str, Any], Dict[str, Any]]]] = None,
) -> List[Title]:
    """Where this member left off. Only their own progress (and within any youth gate)."""
    from dataclasses import replace

    visible = list(rows) if rows is not None else visible_continue_rows(db, settings, user, limit=MEMBER_LETTER_CONTINUE_CAP)
    out: List[Title] = []
    for row, item in visible:
        title = title_for(db, settings, item)
        try:
            offset = int(row.get("offset_ms") or 0)
            duration = int(row.get("duration_ms") or 0)
        except (TypeError, ValueError):
            offset = duration = 0
        left = max(0, duration - offset) // 60000
        detail = f"{left} min left" if left else ""
        title = replace(title, detail=detail, facts="")
        out.append(posters.attach(title, 44, 66))
    return out


def _library_item(db: Any, rating_key: str) -> Optional[Dict[str, Any]]:
    if not rating_key:
        return None
    try:
        row = db.library_item_by_rating_key(rating_key)
    except Exception:  # noqa: BLE001
        return None
    return dict(row) if row is not None else None


def _live_lines(settings: Any, *, user: Optional[Mapping[str, Any]] = None) -> List[LiveLine]:
    ceiling = youth_ceiling_for(user, settings)
    try:
        from projectionist.live_channels.guide import build_on_now_snapshot

        snap = build_on_now_snapshot(settings, youth_max_rating=ceiling)
    except Exception:  # noqa: BLE001
        return []
    lines: List[LiveLine] = []
    for channel in list(snap.get("channels") or []):
        now = channel.get("now") or {}
        name = str(channel.get("name") or "").strip()
        title = str(now.get("title") or "").strip()
        if not name or not title or now.get("is_flex"):
            continue
        if ceiling and not content_rating_allowed(now.get("content_rating"), max_rating=ceiling):
            continue
        lines.append(LiveLine(channel=name, when="On now", note=title))
        if len(lines) >= 3:
            break
    return lines


def member_letter_email(
    db: Any,
    settings: Any,
    user: Mapping[str, Any],
    *,
    linked: Sequence[Mapping[str, Any]],
    new_titles: Sequence[Mapping[str, Any]],
    new_count: int,
    now: Optional[float] = None,
    fetch_posters: bool = True,
) -> Optional[RenderedEmail]:
    """The member's weekly letter, or ``None`` when there is nothing to put in it."""
    visible_linked = [item for item in linked if isinstance(item, Mapping) and youth_item_visible(db, settings, user, item)]
    visible_new = [entry for entry in new_titles if isinstance(entry, Mapping) and youth_item_visible(db, settings, user, entry)]
    continue_rows = visible_continue_rows(db, settings, user, limit=MEMBER_LETTER_CONTINUE_CAP)
    if not (visible_linked or continue_rows or visible_new):
        return None

    member = _user_first_name(user)
    posters = _posters(settings, fetch_posters)
    picks = [title_for(db, settings, item, reason=str(item.get("why") or "")) for item in visible_linked]
    tonight = posters.attach(picks[0], 180, 270) if picks else None
    more = [posters.attach(p, 96, 144) for p in picks[1 : 1 + MEMBER_LETTER_MORE_CAP]]
    continue_items = _continue_titles(db, settings, user, posters, rows=continue_rows)
    new_items: List[Title] = []
    for entry in visible_new[:MEMBER_LETTER_NEW_CAP]:
        new_items.append(posters.attach(title_for(db, settings, entry), 96, 144))
    live = _live_lines(settings, user=user)

    names = [p.title for p in picks]
    quiet = not picks
    base_curator, voice = curator_for(db, settings, user, chat_url=front_door(settings, "/chat"))
    opener, sign_off, _source = letter_voice(
        db,
        settings,
        user_id=str(user.get("id") or ""),
        week=_week_number(now),
        name=base_curator.name,
        tagline=base_curator.tagline,
        voice=voice,
        member_name=member,
        allowed_titles=names,
        week_facts=[t.title for t in new_items],
        quiet=quiet,
    )
    from dataclasses import replace

    curator = replace(base_curator, opener=opener, sign_off=sign_off)
    footer = notification_footer(
        db,
        settings,
        user_id=str(user.get("id") or ""),
        kind="digest",
        why="You are getting this weekly letter because you opted in to newsletters.",
    )
    if picks:
        subject = f"{member}, this week's picks from {curator.name}"
        preheader = names[0] + (f" and {len(picks) - 1} more picked for you" if len(picks) > 1 else " picked for you")
    else:
        subject = f"{member}, this week from {curator.name}"
        preheader = "A quiet week: here is where you left off and what is new."
    effective_new_count = len(visible_new) if youth_gate_active(user) else new_count
    new_summary = ""
    if effective_new_count > 0:
        new_summary = f"{effective_new_count} new in the collection this week."
    data = layouts.LetterData(
        subject=subject,
        preheader=preheader,
        greeting=f"Hi {member}",
        curator=curator,
        footer=footer,
        week_label=_week_label(now),
        tonight=tonight,
        more=more,
        continue_items=continue_items,
        new_items=new_items,
        new_summary=new_summary,
        new_url=front_door(settings, "/explore"),
        live=live,
        images=list(posters.images),
        push_link=front_door(settings, "/inbox"),
    )
    return layouts.letter(data)


# ---- house letter ------------------------------------------------------------------------


def _week_activity(db: Any, *, now: Optional[float]) -> Tuple[int, int, List[Tuple[str, int, Optional[int]]]]:
    """(titles played this week, members active, most watched ``[(title, plays, year)]``)."""
    ts = time.time() if now is None else float(now)
    since = int(ts - 7 * 86400)
    played = 0
    members = 0
    top: List[Tuple[str, int, Optional[int]]] = []
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n, COUNT(DISTINCT user_id) AS m FROM user_title_progress WHERE last_viewed_at >= ?",
                (since,),
            ).fetchone()
            if row:
                played, members = int(row["n"] or 0), int(row["m"] or 0)
            rows = conn.execute(
                """
                SELECT li.title AS title, li.year AS year, COUNT(*) AS plays
                FROM user_title_progress p
                JOIN library_items li ON li.rating_key = COALESCE(p.show_rating_key, p.rating_key)
                WHERE p.last_viewed_at >= ?
                GROUP BY li.id ORDER BY plays DESC, li.title ASC LIMIT 3
                """,
                (since,),
            ).fetchall()
            top = [(str(r["title"]), int(r["plays"]), _clean_year(r["year"])) for r in rows]
    except Exception:  # noqa: BLE001
        logger.debug("house letter activity unavailable", exc_info=True)
    return played, members, top


def house_letter_email(
    db: Any,
    settings: Any,
    owner: Mapping[str, Any],
    *,
    letter: Mapping[str, Any],
    bucket: str,
    now: Optional[float] = None,
    manage_label: str = "Admin → Letters & alerts → Letters",
) -> RenderedEmail:
    """The owner's house letter (stats, most watched, storage, health)."""
    stats = dict(letter.get("stats") or {})
    played, members, top = _week_activity(db, now=now)
    try:
        from projectionist.digest.service import build_weekly_digest

        digest = build_weekly_digest(db, now=now)
    except Exception:  # noqa: BLE001
        digest = {}
    arrivals = int(((digest.get("new_this_week") or {}).get("count")) or 0)
    tiles = [
        Stat(value=str(played), label="titles played"),
        Stat(value=str(members), label="members active"),
        Stat(value=str(arrivals), label="new arrivals"),
    ]
    most = [Title(title=name, year=year, detail=f"{plays} play{'s' if plays != 1 else ''}") for name, plays, year in top]
    capacity = int(stats.get("capacity_bytes") or 0)
    used = int(stats.get("library_used_bytes") or 0)
    percent = round(used / capacity * 100, 1) if capacity else None
    from projectionist.notifications.weekly_letter import disk_sentence

    health: List[HealthLine] = []
    total = int(stats.get("total") or 0)
    health.append(HealthLine(text=f"Library index holds {total} titles.", ok=total > 0))
    open_issues = int(((digest.get("issues") or {}).get("open")) or 0)
    if open_issues:
        health.append(
            HealthLine(
                text=f"{open_issues} open issue{'s' if open_issues != 1 else ''} to look at.",
                ok=False,
                link_label="Open Health →",
                link_url=front_door(settings, "/admin/health"),
            )
        )
    paragraphs = [str(p.get("text") or "") for p in (letter.get("paragraphs") or []) if p.get("kind") in {"hours", "dead_weight"}]
    footer = kit_footer(
        settings,
        why=f"You turned on the weekly house letter. Change it in {manage_label}.",
        settings_path="/admin/letters/letters",
        settings_label="Letter settings",
    )
    return layouts.house_letter(
        layouts.HouseLetterData(
            subject=f"{letter.get('title') or 'A letter about the house'} — {bucket}",
            preheader=paragraphs[0][:140] if paragraphs else "This week in the house.",
            headline=str(letter.get("title") or "A letter about the house"),
            summary=paragraphs[0] if paragraphs else "",
            footer=footer,
            aside=bucket,
            stats=tiles,
            most_watched=most,
            storage_sentence=disk_sentence(stats),
            storage_percent=percent,
            health=health,
            sections=[("This week", paragraphs[1:])] if len(paragraphs) > 1 else [],
            push_link=front_door(settings, "/admin"),
        )
    )


def monthly_curation_email(
    db: Any,
    settings: Any,
    owner: Mapping[str, Any],
    *,
    month_label: str,
    titles: Sequence[Mapping[str, Any]],
    list_count: int,
) -> RenderedEmail:
    """The owner's monthly curation: the house layout with its own sections."""
    items = [Title(title=str(t.get("title") or "Untitled"), year=_clean_year(t.get("year"))) for t in titles[:10]]
    footer = notification_footer(
        db,
        settings,
        user_id=str(owner.get("id") or ""),
        kind="digest",
        why="You are getting the monthly collection update.",
    )
    summary = f"Curated lists on hand: {list_count}. Review collections, courses and gaps in Admin when you are ready."
    return layouts.house_letter(
        layouts.HouseLetterData(
            subject=f"Monthly collection update — {month_label}",
            preheader=summary[:140],
            headline=f"Monthly collection update — {month_label}",
            summary=summary,
            footer=footer,
            aside=month_label,
            stats=[Stat(value=str(list_count), label="curated lists"), Stat(value=str(len(titles)), label="recent arrivals")],
            most_watched=[],
            sections=[("Recent arrivals", [i.label for i in items] or ["No new arrivals logged this month."])],
            push_link=front_door(settings, "/admin"),
        )
    )


__all__ = [
    "house_letter_email",
    "mail_test_email",
    "member_letter_email",
    "monthly_curation_email",
    "notice_email",
    "one_title_email",
    "title_for",
    "user_for",
    "year_in_review_email",
]
