"""Apply Youth content-rating gate to library filters and payloads."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist.config_store import Settings
from projectionist.library.query import LibraryFilters
from projectionist.youth.grants import (
    above_limit_locked,
    grant_allows,
    locked_stub,
)
from projectionist.youth.rating_gate import (
    content_rating_allowed,
    rating_rank,
    resolve_youth_max_rating,
    youth_gate_active,
)


def apply_youth_gate_to_filters(
    filters: LibraryFilters,
    *,
    user: Any,
    settings: Settings,
    locked_discovery: bool = False,
) -> LibraryFilters:
    """Stamp youth_max_content_rating onto filters when the viewer is Youth."""
    if not youth_gate_active(user):
        return filters
    max_rating = resolve_youth_max_rating(settings)
    filters.youth_max_content_rating = max_rating
    filters.youth_member_id = str(getattr(user, "id", "") or "")
    filters.youth_locked_search = bool(locked_discovery and above_limit_locked(settings))
    return filters


def youth_max_for_user(user: Any, settings: Settings) -> Optional[str]:
    if not youth_gate_active(user):
        return None
    return resolve_youth_max_rating(settings)


def filter_payload_for_youth(
    payload: Any,
    *,
    user: Any,
    settings: Settings,
    db: Any = None,
    locked_discovery: bool = False,
) -> Any:
    """Recursively filter item lists in feed/query payloads for Youth viewers."""
    max_rating = youth_max_for_user(user, settings)
    if max_rating is None:
        return payload
    locked = bool(locked_discovery and above_limit_locked(settings))
    return _filter_value(
        payload,
        max_rating=max_rating,
        user=user,
        settings=settings,
        db=db,
        locked_discovery=locked,
    )


def title_allowed_for_user(
    detail: Mapping[str, Any] | Any,
    *,
    user: Any,
    settings: Settings,
    db: Any = None,
) -> bool:
    max_rating = youth_max_for_user(user, settings)
    if max_rating is None:
        return True
    rating = (
        detail.get("content_rating")
        if isinstance(detail, Mapping)
        else getattr(detail, "content_rating", "")
    )
    if content_rating_allowed(rating, max_rating=max_rating):
        return True
    return grant_allows(db, user, detail if isinstance(detail, Mapping) else {"rating_key": getattr(detail, "rating_key", "")})


def art_allowed_for_user(
    detail: Mapping[str, Any] | Any,
    *,
    user: Any,
    settings: Settings,
    db: Any = None,
) -> bool:
    """Posters for a locked stub may load. Title pages still use title_allowed_for_user."""
    if title_allowed_for_user(detail, user=user, settings=settings, db=db):
        return True
    if not youth_gate_active(user) or not above_limit_locked(settings):
        return False
    rating = (
        detail.get("content_rating")
        if isinstance(detail, Mapping)
        else getattr(detail, "content_rating", "")
    )
    return rating_rank(rating) is not None


_AFTER_BEDTIME = "After bedtime"


def _keep_or_stub(
    item: Mapping[str, Any],
    *,
    max_rating: str,
    user: Any,
    db: Any,
    locked_discovery: bool,
) -> Optional[Dict[str, Any]]:
    if str(item.get("shelf_role") or "") == _AFTER_BEDTIME:
        return None
    if content_rating_allowed(item.get("content_rating"), max_rating=max_rating):
        return dict(item)
    if grant_allows(db, user, item):
        kept = dict(item)
        kept["youth_granted"] = True
        return kept
    if locked_discovery and rating_rank(item.get("content_rating")) is not None:
        return locked_stub(item, ceiling=max_rating)
    return None


def _items_for_youth(
    items: Sequence[Mapping[str, Any]],
    *,
    max_rating: str,
    user: Any,
    db: Any,
    locked_discovery: bool,
) -> List[Mapping[str, Any]]:
    """Youth viewers never see an After bedtime pick, even when the rating would pass."""
    out: List[Mapping[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        kept = _keep_or_stub(
            item,
            max_rating=max_rating,
            user=user,
            db=db,
            locked_discovery=locked_discovery,
        )
        if kept is not None:
            out.append(kept)
    return out


def _filter_value(
    value: Any,
    *,
    max_rating: str,
    user: Any,
    settings: Settings,
    db: Any,
    locked_discovery: bool,
) -> Any:
    del settings
    if isinstance(value, list):
        if value and all(isinstance(item, Mapping) for item in value):
            # Prefer content_rating key when present; otherwise leave list alone
            # (not every list is a title list).
            if any("content_rating" in item or "rating_key" in item for item in value):
                return _items_for_youth(
                    value,
                    max_rating=max_rating,
                    user=user,
                    db=db,
                    locked_discovery=locked_discovery,
                )
        return [
            _filter_value(
                item,
                max_rating=max_rating,
                user=user,
                settings=None,  # type: ignore[arg-type]
                db=db,
                locked_discovery=locked_discovery,
            )
            for item in value
        ]
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, child in value.items():
            if key in {"items", "results", "titles", "cards"} and isinstance(child, list):
                out[key] = _items_for_youth(
                    child,
                    max_rating=max_rating,
                    user=user,
                    db=db,
                    locked_discovery=locked_discovery,
                )
                if key == "items" and "total" in value and isinstance(value.get("total"), int):
                    out["total"] = len(out[key])
            else:
                out[key] = _filter_value(
                    child,
                    max_rating=max_rating,
                    user=user,
                    settings=None,  # type: ignore[arg-type]
                    db=db,
                    locked_discovery=locked_discovery,
                )
        items = out.get("items")
        if (
            isinstance(items, list)
            and not items
            and (
                str(out.get("feed") or value.get("feed") or "") == "for-you"
                or str(out.get("mode") or value.get("mode") or "") == "watched_bridge"
            )
        ):
            out["empty"] = True
            if not str(out.get("note") or "").strip():
                out["note"] = (
                    "No named link to something you finished yet. "
                    "Finish a title, or give the household a bit more time to learn links."
                )
        return out
    return value


def filter_cards_for_youth(
    cards: Sequence[Mapping[str, Any]],
    *,
    user: Any,
    settings: Settings,
    db: Any = None,
    locked_discovery: bool = False,
) -> List[Dict[str, Any]]:
    max_rating = youth_max_for_user(user, settings)
    if max_rating is None:
        return [dict(c) for c in cards]
    locked = bool(locked_discovery and above_limit_locked(settings))
    return [
        dict(item)
        for item in _items_for_youth(
            cards,
            max_rating=max_rating,
            user=user,
            db=db,
            locked_discovery=locked,
        )
    ]
