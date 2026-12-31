"""Weekly member newsletter + owner monthly curation digests."""

from __future__ import annotations

import logging
import time
from calendar import monthrange
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from projectionist.config_store import Settings
from projectionist.digest.service import build_weekly_digest
from projectionist.library.db import Database
from projectionist.library.feeds import feed_recently_added
from projectionist.mail.kit.build import (
    member_letter_email,
    monthly_curation_email,
    visible_continue_rows,
    youth_item_visible,
)
from projectionist.notifications.recommendation_reasons import (
    library_row_for_ref,
    specific_bridge,
    tracker_watched_item_ids,
    watched_library_rows,
)
from projectionist.notifications.good_news import persona_from_db
from projectionist.notifications.service import deliver_notification
from projectionist.persona.display import GENERIC_CURATOR_NAME, curator_display_name, voice_label
from projectionist.youth.rating_gate import youth_gate_active, youth_visible_rows

logger = logging.getLogger(__name__)

# Cap pick strip for inbox cards; email body may list the same titles in prose.
DIGEST_PICK_CAP = 8


def _household_voice(db: Database, *, for_guest: bool = False) -> Optional[Dict[str, Any]]:
    """The household default voice (or the guest-oriented one for guests)."""
    try:
        personas = db.list_persona_templates()
    except Exception:  # noqa: BLE001
        personas = []
    default = None
    guest = None
    for persona in personas or []:
        if not isinstance(persona, dict):
            continue
        if persona.get("is_default"):
            default = persona
        name = str(persona.get("name") or "").lower()
        if "guest" in name or "host" in name or "concierge" in name:
            guest = persona
    return guest if for_guest and guest else default or (personas[0] if personas else None)


def _member_voice(db: Database, user: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The member's own chosen voice (``users.default_persona_id``), when set and readable."""
    user_id = str((user or {}).get("id") or "").strip()
    persona_id = str((user or {}).get("default_persona_id") or "").strip()
    if not persona_id and user_id:
        try:
            persona_id = str(db.get_user_default_persona_id(user_id) or "").strip()
        except Exception:  # noqa: BLE001
            persona_id = ""
    if not persona_id:
        return None
    try:
        persona = db.get_persona_template(persona_id)
    except Exception:  # noqa: BLE001
        return None
    return persona if isinstance(persona, dict) else None


def member_curator(
    db: Database,
    user: Optional[Mapping[str, Any]] = None,
    *,
    for_guest: bool = False,
) -> Dict[str, Any]:
    """Who speaks to this member: their own voice, else the household's.

    A member who picked their own voice hears that voice by its picker label.
    Otherwise the household rule applies (the owner's curator name, else the
    default voice, else "Your curator").
    """
    own = _member_voice(db, user)
    household = _household_voice(db, for_guest=for_guest)
    if own is not None and household is not None and own.get("id") == household.get("id"):
        own = None  # The household voice keeps the household name (the owner's curator name).
    if own is not None:
        name = voice_label(own) or GENERIC_CURATOR_NAME
        voice: Optional[Dict[str, Any]] = own
    else:
        voice = household
        name = curator_display_name(persona_from_db(db)[0], voice)
    tagline = str((voice or {}).get("tagline") or (voice or {}).get("description") or "").strip()
    return {"name": name, "tagline": tagline, "voice": voice}


def _persona_voice_line(
    db: Database,
    *,
    for_guest: bool = False,
    user: Optional[Mapping[str, Any]] = None,
) -> str:
    """Short voice line from the member's curator (their own voice, else the household's)."""
    curator = member_curator(db, user, for_guest=for_guest)
    if curator["voice"] is None:
        return "Your curator picked a few for you this week."
    if curator["tagline"]:
        return f"{curator['name']} here — {curator['tagline']}"
    return f"{curator['name']} picked a few for you this week."


def _pick_line(item: Mapping[str, Any]) -> str:
    """One pick in the letter body: its title (and year) next to its reason."""
    title = str(item.get("title") or "").strip() or "Untitled"
    year = item.get("year")
    try:
        label = f"{title} ({int(year)})" if year else title
    except (TypeError, ValueError):
        label = title
    return f"{label}: {item['why']}"


QUIET_WEEK_LINE = (
    "Quiet week — nothing new connects to what you've watched yet. "
    "We'll write when something does."
)


def _show_key(row: Mapping[str, Any]) -> str:
    """Group episodes under the show so one series is one pick."""
    media = str(row.get("media_type") or "").strip().casefold()
    if media == "episode":
        for field in ("show_title", "grandparent_title", "series_title"):
            show = str(row.get(field) or "").strip().casefold()
            if show:
                return show
    return str(row.get("title") or "").strip().casefold()

# Plain-text footer: members need a way back in and a way out of every lifecycle note.
NEWSLETTER_FOOTER = (
    "Open Projectionist to see these picks in your inbox. "
    "To change or stop these notes, go to Settings → Notifications."
)


def _format_title_lines(titles: List[Dict[str, Any]], *, limit: int = 6) -> str:
    lines: List[str] = []
    for item in titles[:limit]:
        title = str(item.get("title") or "Untitled").strip()
        year = item.get("year")
        bit = f"{title} ({year})" if year else title
        lines.append(f"• {bit}")
    return "\n".join(lines)


def structured_digest_picks(
    titles: Sequence[Dict[str, Any]],
    *,
    limit: int = DIGEST_PICK_CAP,
) -> List[Dict[str, Any]]:
    """Normalize digest titles into inbox pick rows (fail-closed without an id).

    Prefer ``tmdb_id``; accept ``rating_key`` / ``tvdb_id`` as fallback identity so
    library-only titles still dig in. Skip id-less junk (same spirit as saved rails).
    """
    picks: List[Dict[str, Any]] = []
    cap = max(1, min(int(limit), DIGEST_PICK_CAP))
    for item in titles or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        tmdb_raw = item.get("tmdb_id")
        tmdb_id: Optional[int] = None
        if tmdb_raw is not None and str(tmdb_raw).strip() != "":
            try:
                tmdb_id = int(tmdb_raw)
            except (TypeError, ValueError):
                tmdb_id = None
        rating_key = str(item.get("rating_key") or item.get("plex_rating_key") or "").strip() or None
        tvdb_raw = item.get("tvdb_id")
        tvdb_id: Optional[int] = None
        if tvdb_raw is not None and str(tvdb_raw).strip() != "":
            try:
                tvdb_id = int(tvdb_raw)
            except (TypeError, ValueError):
                tvdb_id = None
        if tmdb_id is None and not rating_key and tvdb_id is None:
            continue
        media_type = str(item.get("media_type") or "movie").strip().lower()
        if media_type not in {"movie", "show"}:
            media_type = "movie"
        year = item.get("year")
        year_int: Optional[int] = None
        if year is not None and str(year).strip() != "":
            try:
                year_int = int(year)
            except (TypeError, ValueError):
                year_int = None
        poster = (
            str(item.get("poster_url") or item.get("poster_path") or "").strip() or None
        )
        pick: Dict[str, Any] = {
            "title": title,
            "media_type": media_type,
        }
        if year_int is not None:
            pick["year"] = year_int
        if tmdb_id is not None:
            pick["tmdb_id"] = tmdb_id
        if rating_key:
            pick["rating_key"] = rating_key
        if tvdb_id is not None:
            pick["tvdb_id"] = tvdb_id
        if poster:
            pick["poster_url"] = poster
            # Alias for clients that expect TMDB-style naming.
            pick["poster_path"] = poster
        why = str(item.get("why") or "").strip()
        if why:
            pick["why"] = why
        explanation = item.get("explanation")
        if isinstance(explanation, dict) and explanation.get("kind"):
            pick["explanation"] = explanation
        picks.append(pick)
        if len(picks) >= cap:
            break
    return picks


def build_member_newsletter(
    db: Database,
    settings: Optional[Settings] = None,
    *,
    user: Dict[str, Any],
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Build a personalized weekly newsletter subject + body for one member."""
    multi_user = bool(
        getattr(getattr(settings, "features", None), "multi_user_enabled", False)
    ) if settings is not None else False
    member_id = str(user.get("id") or "").strip() or None
    digest = build_weekly_digest(db, now=now)
    preferred = str(user.get("preferred_name") or user.get("display_name") or "there").strip()
    role = str(user.get("role") or "member")
    for_guest = role == "guest"
    voice = _persona_voice_line(db, for_guest=for_guest, user=user)
    new_block = digest.get("new_this_week") or {}
    titles = list(new_block.get("titles") or [])
    watched = youth_visible_rows(
        watched_library_rows(db, user_id=member_id, multi_user_enabled=multi_user),
        user=user,
        settings=settings,
        db=db,
    )
    tracker_watched = tracker_watched_item_ids(db)
    linked: List[Dict[str, Any]] = []
    # One pick per watched show per issue. Episode seeds share the show title.
    used_seed_shows: set[str] = set()
    used_candidate_shows: set[str] = set()
    for item in titles:
        if not isinstance(item, dict):
            continue
        row = library_row_for_ref(db, item)
        if row is None:
            continue
        if not youth_visible_rows([row], user=user, settings=settings, db=db):
            continue
        try:
            if int(row.get("view_count") or 0) > 0:
                continue
        except (TypeError, ValueError):
            continue
        try:
            if int(row.get("id") or 0) in tracker_watched:
                continue
        except (TypeError, ValueError):
            continue
        candidate_key = _show_key(row)
        if candidate_key and candidate_key in used_candidate_shows:
            continue
        open_seeds = [
            seed for seed in watched if _show_key(seed) not in used_seed_shows
        ]
        if watched and not open_seeds:
            break
        explanation = specific_bridge(db, row, open_seeds)
        why = str(explanation.get("sentence") or "") if explanation else ""
        if not why or "both stories turn on" in why.casefold():
            continue
        evidence = explanation.get("evidence") if isinstance(explanation, dict) else {}
        seed_key = str((evidence or {}).get("seed_title") or "").strip().casefold()
        if not seed_key:
            for seed_id in (explanation.get("seed_ids") or []) if explanation else []:
                for seed in open_seeds:
                    try:
                        if int(seed.get("id") or 0) == int(seed_id):
                            seed_key = _show_key(seed)
                            break
                    except (TypeError, ValueError):
                        continue
                if seed_key:
                    break
        if seed_key and seed_key in used_seed_shows:
            continue
        if seed_key:
            used_seed_shows.add(seed_key)
        if candidate_key:
            used_candidate_shows.add(candidate_key)
        # Body line is the shared watched_bridge sentence (same object as For you).
        linked.append({**item, "why": why, "explanation": explanation})
        if len(linked) >= DIGEST_PICK_CAP:
            break
    picks = structured_digest_picks(linked)
    if linked:
        reason_block = "\n".join(_pick_line(item) for item in linked)
    else:
        reason_block = QUIET_WEEK_LINE
    subject = f"This week for you, {preferred}"
    message = f"Hi {preferred},\n\n{voice}\n\n{reason_block}"
    body = f"{message}\n\n{NEWSLETTER_FOOTER}\n"
    if youth_gate_active(user):
        visible_new_titles: List[Dict[str, Any]] = []
        for item in titles:
            if not isinstance(item, dict):
                continue
            row = library_row_for_ref(db, item)
            if row is None or not youth_visible_rows([row], user=user, settings=settings, db=db):
                continue
            visible_new_titles.append(item)
        new_count = len(visible_new_titles)
    else:
        visible_new_titles = [t for t in titles if isinstance(t, dict)]
        new_count = int(new_block.get("count") or len(visible_new_titles))
    return {
        "quiet": not linked,
        "subject": subject,
        "body": body,
        # Email and Apprise get the linked footer from deliver_notification instead.
        "outbound_body": message,
        "title": subject,
        "blurb": reason_block.split("\n", 1)[0],
        "picks": picks,
        # The kit letter is built from these (lazily, only when the member is emailed).
        "linked": linked,
        "new_titles": visible_new_titles,
        "new_count": new_count,
    }


def member_letter_has_content(
    db: Database,
    user: Mapping[str, Any],
    content: Mapping[str, Any],
    *,
    settings: Optional[Settings] = None,
) -> bool:
    """A quiet week still sends when there is something to pick up or something new."""
    for item in content.get("linked") or ():
        if isinstance(item, Mapping) and youth_item_visible(db, settings, user, item):
            return True
    for item in content.get("new_titles") or ():
        if isinstance(item, Mapping) and youth_item_visible(db, settings, user, item):
            return True
    return bool(visible_continue_rows(db, settings, user, limit=1))


def deliver_weekly_newsletters(
    db: Database,
    settings: Settings,
    *,
    now: Optional[float] = None,
    user_ids: Optional[Sequence[str]] = None,
    heartbeat: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """Fan out opt-in weekly newsletters (inbox + email prefs).

    When ``user_ids`` is provided, only those accounts are considered; otherwise
    every non-disabled user is eligible. Opt-in and channel prefs still apply —
    opted-out users are skipped (counted in ``skipped_opt_out``), and members with
    no linked picks this week get nothing (counted in ``skipped_empty``).

    ``heartbeat`` is called before each member, so a scheduled run isn't timed out while
    the curator writes. It can't stop the run: a second one would send letters twice.
    """
    skipped_disabled = 0
    skipped_opt_out = 0
    skipped_missing = 0
    skipped_empty = 0
    candidates: List[Dict[str, Any]] = []

    if user_ids is None:
        candidates = list(db.list_users(limit=500))
    else:
        seen: set[str] = set()
        for raw_id in user_ids:
            uid = str(raw_id or "").strip()
            if not uid or uid in seen:
                continue
            seen.add(uid)
            row = db.get_user(uid)
            if row is None:
                skipped_missing += 1
                continue
            candidates.append(db._row_to_user(row))

    delivered = 0
    emailed = 0
    targeted = 0
    for user in candidates:
        if heartbeat is not None:
            heartbeat()
        if user.get("disabled"):
            skipped_disabled += 1
            continue
        targeted += 1
        if not user.get("newsletter_opt_in"):
            skipped_opt_out += 1
            continue
        content = build_member_newsletter(db, settings, user=user, now=now)
        if not member_letter_has_content(db, user, content, settings=settings):
            # Nothing to say at all (no picks, nothing to pick up, nothing new): send nothing.
            skipped_empty += 1
            continue

        def render_letter(user=user, content=content) -> Any:
            return member_letter_email(
                db,
                settings,
                user,
                linked=content.get("linked") or [],
                new_titles=content.get("new_titles") or [],
                new_count=int(content.get("new_count") or 0),
                now=now,
            )

        result = deliver_notification(
            db,
            settings,
            user_id=str(user["id"]),
            kind="digest",
            title=content["title"],
            body=content["body"],
            payload={
                "newsletter": "weekly",
                "picks": content.get("picks") or [],
                "blurb": content.get("blurb") or "",
            },
            related_id=f"weekly-{int((now or time.time()) // (7 * 86400))}",
            email_subject=content["subject"],
            outbound_body=content["outbound_body"],
            render=render_letter,
        )
        if result.get("notification"):
            delivered += 1
        if result.get("emailed"):
            emailed += 1
    return {
        "delivered": delivered,
        "emailed": emailed,
        "targeted": targeted,
        "skipped_opt_out": skipped_opt_out,
        "skipped_disabled": skipped_disabled,
        "skipped_missing": skipped_missing,
        "skipped_empty": skipped_empty,
    }


def _month_bucket(now: Optional[float] = None) -> str:
    ts = time.time() if now is None else float(now)
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    return f"{dt.year:04d}-{dt.month:02d}"


def build_owner_monthly_curation(
    db: Database,
    settings: Optional[Settings] = None,
    *,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Owner monthly collection / curation update body."""
    del settings
    ts = time.time() if now is None else float(now)
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    month_label = dt.strftime("%B %Y")
    days = monthrange(dt.year, dt.month)[1]
    try:
        recent = feed_recently_added(db, limit=12, days=min(days, 31))
    except Exception:  # noqa: BLE001
        recent = {"items": [], "total": 0}
    titles: List[Dict[str, Any]] = []
    for item in list(recent.get("items") or [])[:10]:
        entry: Dict[str, Any] = {
            "title": str(item.get("title") or "Untitled"),
            "year": item.get("year"),
            "media_type": item.get("media_type"),
        }
        if item.get("tmdb_id") is not None:
            entry["tmdb_id"] = item.get("tmdb_id")
        rating_key = item.get("rating_key") or item.get("plex_rating_key")
        if rating_key:
            entry["rating_key"] = rating_key
        if item.get("tvdb_id") is not None:
            entry["tvdb_id"] = item.get("tvdb_id")
        if item.get("poster_url"):
            entry["poster_url"] = item.get("poster_url")
        titles.append(entry)
    picks = structured_digest_picks(titles)
    list_count = 0
    try:
        if hasattr(db, "list_curated_lists"):
            lists = db.list_curated_lists() or []
            list_count = len(lists)
    except Exception:  # noqa: BLE001
        list_count = 0
    title_lines = _format_title_lines(titles, limit=10) or "• No new arrivals logged this month."
    blurb = f"Monthly curation pulse for {month_label}."
    subject = f"Monthly collection update — {month_label}"
    body = (
        f"Here's your monthly curation pulse for {month_label}.\n\n"
        f"Curated lists on hand: {list_count}\n"
        f"Recent arrivals:\n{title_lines}\n\n"
        "Review collections, courses, and gaps in Admin when you're ready.\n"
    )
    return {
        "subject": subject,
        "body": body,
        "title": subject,
        "blurb": blurb,
        "picks": picks,
        "month_label": month_label,
        "list_count": list_count,
        "arrivals": titles,
    }


def deliver_owner_monthly_curation(
    db: Database,
    settings: Settings,
    *,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Deliver the monthly curation digest to owners."""
    owners = [u for u in db.list_users(limit=100) if u.get("role") == "owner" and not u.get("disabled")]
    if not owners:
        # Single-user / bootstrap: still try bootstrap owner via list
        owners = [u for u in db.list_users(limit=20) if not u.get("disabled")][:1]
    bucket = _month_bucket(now)
    delivered = 0
    emailed = 0
    content = build_owner_monthly_curation(db, settings, now=now)
    for owner in owners:
        result = deliver_notification(
            db,
            settings,
            user_id=str(owner["id"]),
            kind="digest",
            title=content["title"],
            body=content["body"],
            payload={
                "newsletter": "monthly-owner",
                "month": bucket,
                "picks": content.get("picks") or [],
                "blurb": content.get("blurb") or "",
            },
            related_id=f"monthly-owner-{bucket}",
            email_subject=content["subject"],
            render=lambda owner=owner: monthly_curation_email(
                db,
                settings,
                owner,
                month_label=content["month_label"],
                titles=content["arrivals"],
                list_count=content["list_count"],
            ),
        )
        if result.get("notification"):
            delivered += 1
        if result.get("emailed"):
            emailed += 1
    return {"delivered": delivered, "emailed": emailed, "month": bucket}
