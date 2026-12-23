"""Curated list ordering and household sharing routes (11j Lists & Watchlist)."""

from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException

from projectionist.models.schemas import (
    CuratedList,
    CuratedListReorderRequest,
    CuratedListShareRequest,
)
from projectionist.web.auth import get_current_user_dep
from projectionist.web.lists_helpers import (
    enrich_curated_lists,
    require_editable_list,
    require_owned_list,
)

router = APIRouter(tags=["lists"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


def _db() -> Any:
    if _db_factory is None:
        raise RuntimeError("lists routes not registered")
    return _db_factory()


def _settings() -> Any:
    if _settings_factory is None:
        raise RuntimeError("lists routes not registered")
    return _settings_factory()


@router.patch("/api/lists/{list_id}/items/order", response_model=CuratedList)
def reorder_curated_list_items(
    list_id: str,
    payload: CuratedListReorderRequest,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    """Reorder items in a list (owner or shared editor; curator lists copy on edit)."""
    settings = _settings()
    db = _db()
    target, _access, id_map = require_editable_list(db, list_id, user=user, settings=settings)
    target_id = str(target["id"])
    mapped_ids = [id_map.get(str(iid), str(iid)) for iid in payload.item_ids]
    db.reorder_curated_list_items(target_id, mapped_ids)
    full = db.get_curated_list_by_id(target_id, include_items=True)
    if full is None:
        raise HTTPException(status_code=404, detail="List not found")
    enriched = enrich_curated_lists(db, [full], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


@router.post("/api/lists/{list_id}/share", response_model=CuratedList)
def share_curated_list(
    list_id: str,
    payload: CuratedListShareRequest,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    """Share a list with a household member or update their can_edit permission (list owner only)."""
    settings = _settings()
    db = _db()
    require_owned_list(db, list_id, user=user, settings=settings)
    target_member_id = payload.member_id.strip()
    if settings.features.multi_user_enabled and target_member_id == str(user.id):
        raise HTTPException(status_code=400, detail="You already own this list")
    member = db.get_user(target_member_id)
    if member is None or bool(dict(member).get("disabled")):
        raise HTTPException(status_code=404, detail="Household member not found")
    db.upsert_curated_list_share(
        list_id, member_id=target_member_id, can_edit=bool(payload.can_edit)
    )
    full = db.get_curated_list_by_id(list_id, include_items=True)
    if full is None:
        raise HTTPException(status_code=404, detail="List not found")
    enriched = enrich_curated_lists(db, [full], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


@router.delete("/api/lists/{list_id}/share/{member_id}", response_model=CuratedList)
def unshare_curated_list(
    list_id: str,
    member_id: str,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    """Remove a household member's access to a shared list (list owner only)."""
    settings = _settings()
    db = _db()
    require_owned_list(db, list_id, user=user, settings=settings)
    db.delete_curated_list_share(list_id, member_id=member_id)
    full = db.get_curated_list_by_id(list_id, include_items=True)
    if full is None:
        raise HTTPException(status_code=404, detail="List not found")
    enriched = enrich_curated_lists(db, [full], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


def register_lists_routes(
    app: Any,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Callable[[], Any],
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
