"""Admin Holidays calendar + rail curation routes (Phase B1 / B1b / B2)."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from projectionist.library.feeds import build_seasonal_rail_snapshot, feed_seasonal_spotlight
from projectionist.library.query import LibraryFilters, query_library
from projectionist.web.auth import require_role

router = APIRouter(tags=["holidays"])
logger = logging.getLogger(__name__)

_MISSING_HOLIDAY = "Holiday not found"
_CURATOR_FAILED = "The curator could not finish this request."


def _curation_http_error(exc: BaseException) -> HTTPException:
    """Map curator failures. Only a missing holiday is a 404.

    Any other error, including a ``KeyError`` whose key is not the holiday,
    is a 502 with a plain message. The key name must not become the response.
    ``ValueError`` stays 400: those messages are written for the owner.
    """
    if isinstance(exc, KeyError) and exc.args == (_MISSING_HOLIDAY,):
        return HTTPException(status_code=404, detail=_MISSING_HOLIDAY)
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    logger.exception("Holiday curator request failed")
    return HTTPException(status_code=502, detail=_CURATOR_FAILED)


_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None
_data_dir_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("holidays routes not registered")
    return _db_factory()


def _settings():
    if _settings_factory is None:
        from pathlib import Path

        from projectionist.config_store import load_merged_settings
        from projectionist.web.jobs import get_job_manager

        return load_merged_settings(Path(get_job_manager().data_dir))
    return _settings_factory()


def _data_dir():
    if _data_dir_factory is None:
        return None
    from pathlib import Path

    raw = _data_dir_factory()
    return Path(raw) if raw is not None else None


def _sync_holiday_outputs(db: Any, *, refresh_explore: bool = True) -> Dict[str, Any]:
    """Immediately sync holiday Live channels and today's Explore rail snapshot."""
    from projectionist.live_channels.holiday_channel import sync_holiday_live_channels

    live_sync: Dict[str, Any] = {
        "ok": False,
        "skipped": True,
        "created": [],
        "updated": [],
        "retired": [],
        "active": [],
    }
    try:
        live_sync = sync_holiday_live_channels(db, _settings(), data_dir=_data_dir())
    except Exception:  # noqa: BLE001
        logger.warning("Holiday Live channel sync failed", exc_info=True)
    if refresh_explore:
        try:
            from projectionist.library.explore_hub import invalidate_explore_hub_cache

            build_seasonal_rail_snapshot(db, limit=12)
            invalidate_explore_hub_cache()
        except Exception:  # noqa: BLE001
            logger.debug("Holiday Explore rail refresh skipped", exc_info=True)
    return live_sync


def _rail_with_art(payload: Dict[str, Any]) -> Dict[str, Any]:
    from projectionist.library.cached_art import serialize_library_art

    return serialize_library_art(payload, _settings())


class HolidayCreatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["fixed", "movable"] = "fixed"
    month: Optional[int] = Field(default=None, ge=1, le=12)
    day: Optional[int] = Field(default=None, ge=1, le=31)
    movable_rule: Optional[Literal["arbor_day", "labor_day", "thanksgiving"]] = None
    pre_shoulder_days: int = Field(default=7, ge=0, le=90)
    post_shoulder_days: int = Field(default=7, ge=0, le=90)
    search_terms: List[str] = Field(default_factory=list)
    enabled: bool = True
    schedule_publish: bool = True
    id: Optional[str] = Field(default=None, max_length=64)


class HolidayUpdatePayload(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    kind: Optional[Literal["fixed", "movable"]] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    day: Optional[int] = Field(default=None, ge=1, le=31)
    movable_rule: Optional[Literal["arbor_day", "labor_day", "thanksgiving"]] = None
    pre_shoulder_days: Optional[int] = Field(default=None, ge=0, le=90)
    post_shoulder_days: Optional[int] = Field(default=None, ge=0, le=90)
    search_terms: Optional[List[str]] = None
    enabled: Optional[bool] = None
    schedule_publish: Optional[bool] = None


class RailTitlePayload(BaseModel):
    library_item_id: int = Field(ge=1)
    curation: Literal["pin", "include", "exclude"]
    pin_position: Optional[int] = Field(default=None, ge=0, le=500)
    curator_note: Optional[str] = Field(default=None, max_length=280)


class RailPinOrderPayload(BaseModel):
    library_item_ids: List[int] = Field(default_factory=list)


class RailCuratorNotePayload(BaseModel):
    curator_note: str = Field(default="", max_length=280)


class RailCurateProposePayload(BaseModel):
    limit: int = Field(default=10, ge=6, le=16)
    role_mix: Optional[Dict[str, int]] = None


class RailCuratePick(BaseModel):
    library_item_id: int = Field(ge=1)
    curator_note: str = Field(default="", max_length=280)
    role: str = Field(default="", max_length=40)
    matched_because: str = Field(default="", max_length=180)


class RailCurateApplyPayload(BaseModel):
    picks: List[RailCuratePick] = Field(default_factory=list)
    theme: Optional[str] = Field(default=None, max_length=180)


class RailRoleMixPayload(BaseModel):
    role_mix: Dict[str, int] = Field(default_factory=dict)


@router.get("/api/admin/holidays")
def list_holidays(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.live_channels.holiday_channel import holiday_channel_map

    db = _db()
    settings = _settings()
    items = db.list_holiday_observances(include_disabled=True)
    schedule = db.list_holiday_schedule(horizon_days=60)
    live_enabled = bool(
        getattr(getattr(settings, "features", None), "live_channels_enabled", False)
    )
    live_channels = holiday_channel_map(settings, db=db, data_dir=_data_dir()) if live_enabled else {}
    return {
        "items": items,
        "schedule": schedule,
        "total": len(items),
        "live_channels": live_channels,
        "live_channels_enabled": live_enabled,
    }


@router.post("/api/admin/holidays")
def create_holiday(
    payload: HolidayCreatePayload, user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    del user
    db = _db()
    try:
        item = db.create_holiday_observance(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    live_sync = _sync_holiday_outputs(db)
    return {"item": item, "live_sync": live_sync}


@router.post("/api/admin/holidays/restore-defaults")
def restore_holiday_defaults(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    db = _db()
    result = db.restore_holiday_defaults()
    live_sync = _sync_holiday_outputs(db)
    items = db.list_holiday_observances(include_disabled=True)
    return {"ok": True, **result, "items": items, "live_sync": live_sync}


@router.get("/api/admin/holidays/{observance_id}")
def get_holiday(observance_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    item = _db().get_holiday_observance(observance_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Holiday not found")
    return {"item": item}


@router.patch("/api/admin/holidays/{observance_id}")
def update_holiday(
    observance_id: str,
    payload: HolidayUpdatePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    del user
    patch = {key: value for key, value in payload.model_dump().items() if value is not None}
    if not patch:
        raise HTTPException(status_code=400, detail="No fields to update")
    db = _db()
    try:
        item = db.update_holiday_observance(observance_id, patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if item is None:
        raise HTTPException(status_code=404, detail="Holiday not found")
    live_sync = _sync_holiday_outputs(db)
    return {"item": item, "live_sync": live_sync}


@router.delete("/api/admin/holidays/{observance_id}")
def delete_holiday(observance_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    db = _db()
    deleted = db.delete_holiday_observance(observance_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Holiday not found")
    live_sync = _sync_holiday_outputs(db)
    return {"ok": True, "id": observance_id, "live_sync": live_sync}


@router.get("/api/admin/holidays/{observance_id}/rail")
def holiday_rail_preview(
    observance_id: str,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Preview the rail for one observance/season scope with curation applied."""
    del user
    from projectionist.library.feeds import preview_holiday_rail

    try:
        return _rail_with_art(preview_holiday_rail(_db(), observance_id, limit=12))
    except KeyError as exc:
        raise _curation_http_error(exc) from exc


@router.put("/api/admin/holidays/{observance_id}/rail/titles")
def set_holiday_rail_title(
    observance_id: str,
    payload: RailTitlePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    del user
    db = _db()
    if db.get_holiday_observance(observance_id) is None and not observance_id.startswith(
        "season:"
    ):
        raise HTTPException(status_code=404, detail="Holiday not found")
    try:
        title = db.set_holiday_rail_title(
            observance_id,
            payload.library_item_id,
            curation=payload.curation,
            pin_position=payload.pin_position,
            curator_note=payload.curator_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _sync_holiday_outputs(db)
    return {"item": title, "curation": db.list_holiday_rail_titles(observance_id)}


@router.delete("/api/admin/holidays/{observance_id}/rail/titles/{library_item_id}")
def clear_holiday_rail_title(
    observance_id: str,
    library_item_id: int,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    del user
    db = _db()
    cleared = db.clear_holiday_rail_title(observance_id, library_item_id)
    if not cleared:
        raise HTTPException(status_code=404, detail="Curation entry not found")
    _sync_holiday_outputs(db)
    return {"ok": True, "curation": db.list_holiday_rail_titles(observance_id)}


@router.patch("/api/admin/holidays/{observance_id}/rail/titles/{library_item_id}/note")
def set_holiday_rail_title_note(
    observance_id: str,
    library_item_id: int,
    payload: RailCuratorNotePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Save a staff-pick curator note for one shelf title."""
    del user
    db = _db()
    if db.get_holiday_observance(observance_id) is None and not observance_id.startswith(
        "season:"
    ):
        raise HTTPException(status_code=404, detail="Holiday not found")
    try:
        title = db.set_holiday_rail_curator_note(
            observance_id, library_item_id, payload.curator_note
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from projectionist.library.explore_hub import invalidate_explore_hub_cache
    from projectionist.library.feeds import preview_holiday_rail

    invalidate_explore_hub_cache()
    return {
        "item": title,
        "curation": db.list_holiday_rail_titles(observance_id),
        "preview": _rail_with_art(preview_holiday_rail(db, observance_id, limit=12)),
    }


@router.put("/api/admin/holidays/{observance_id}/rail/pins")
def reorder_holiday_rail_pins(
    observance_id: str,
    payload: RailPinOrderPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    del user
    db = _db()
    curation = db.reorder_holiday_rail_pins(observance_id, payload.library_item_ids)
    _sync_holiday_outputs(db)
    return {"curation": curation}


@router.put("/api/admin/holidays/{observance_id}/rail/order")
def set_holiday_rail_order(
    observance_id: str,
    payload: RailPinOrderPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Order the shelf: pin these titles to the front, in this exact order.

    Used by the Live setup's seasonal shelf editor. Works for titles that were
    only keyword matches (they become pins), unlike ``rail/pins`` which only
    renumbers titles that are already pinned. Returns the refreshed preview.
    """
    del user
    db = _db()
    if db.get_holiday_observance(observance_id) is None and not observance_id.startswith(
        "season:"
    ):
        raise HTTPException(status_code=404, detail="Holiday not found")
    try:
        curation = db.set_holiday_rail_order(observance_id, payload.library_item_ids)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    from projectionist.library.explore_hub import invalidate_explore_hub_cache
    from projectionist.library.feeds import preview_holiday_rail

    invalidate_explore_hub_cache()
    live_sync = _sync_holiday_outputs(db, refresh_explore=True)
    preview = _rail_with_art(preview_holiday_rail(db, observance_id, limit=12))
    return {"curation": curation, "preview": preview, "live_sync": live_sync}


@router.put("/api/admin/holidays/{observance_id}/rail/mix")
def set_holiday_rail_mix(
    observance_id: str,
    payload: RailRoleMixPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner override for the curator's role balance. The next proposal uses it."""
    del user
    from projectionist.library.seasonal_curation import SHELF_ROLES

    db = _db()
    if db.get_holiday_observance(observance_id) is None and not observance_id.startswith(
        "season:"
    ):
        raise HTTPException(status_code=404, detail="Holiday not found")
    mix = {
        role: max(0, min(int(payload.role_mix.get(role) or 0), 16))
        for role in SHELF_ROLES
    }
    if sum(mix.values()) < 1:
        raise HTTPException(status_code=400, detail="Choose at least one pick.")
    return {"role_mix": db.set_holiday_rail_role_mix(observance_id, mix)}


@router.post("/api/admin/holidays/{observance_id}/rail/curate")
async def propose_holiday_rail_curation(
    observance_id: str,
    payload: Optional[RailCurateProposePayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Ask the professor to propose ordered shelf picks + staff-pick notes.

    Does not write until ``POST …/rail/curate/apply``.
    """
    del user
    from projectionist.library.seasonal_curation import propose_seasonal_shelf

    body = payload or RailCurateProposePayload()
    try:
        return await propose_seasonal_shelf(
            _db(),
            _settings(),
            observance_id,
            limit=body.limit,
            role_mix=body.role_mix,
        )
    except Exception as exc:  # noqa: BLE001
        raise _curation_http_error(exc) from exc


@router.post("/api/admin/holidays/{observance_id}/rail/curate/apply")
def apply_holiday_rail_curation(
    observance_id: str,
    payload: RailCurateApplyPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Confirm a professor proposal: replace shelf order and curator notes."""
    del user
    from projectionist.library.seasonal_curation import apply_seasonal_shelf_proposal

    db = _db()
    try:
        applied = apply_seasonal_shelf_proposal(
            db,
            observance_id,
            [pick.model_dump() for pick in payload.picks],
            theme=payload.theme,
        )
    except Exception as exc:  # noqa: BLE001
        raise _curation_http_error(exc) from exc
    applied["live_sync"] = _sync_holiday_outputs(db, refresh_explore=True)
    return applied


@router.get("/api/admin/holidays-library-search")
def holiday_library_search(
    q: str = "",
    limit: int = 12,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Search owned library titles for the rail curation panel."""
    del user
    query = (q or "").strip()
    if not query:
        return {"items": [], "total": 0}
    filters = LibraryFilters(query=query, limit=max(1, min(int(limit or 12), 48)))
    result = query_library(_db(), filters)
    return _rail_with_art(
        {"items": result.get("items") or [], "total": int(result.get("total") or 0)}
    )


@router.get("/api/admin/holidays-schedule")
def holiday_schedule(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    db = _db()
    return {
        "schedule": db.list_holiday_schedule(horizon_days=90),
        "today": _rail_with_art(feed_seasonal_spotlight(db, limit=12)),
    }


@router.post("/api/admin/holidays-schedule/refresh")
async def refresh_seasonal_rail_schedule(
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Force B2 materialization of today's seasonal Explore rail and holiday Live channels."""
    del user
    from projectionist.live_channels.holiday_channel import (
        sync_holiday_live_channels_async,
    )

    db = _db()
    live_sync: Dict[str, Any] = {
        "ok": False,
        "skipped": True,
        "created": [],
        "updated": [],
        "retired": [],
        "active": [],
    }
    try:
        live_sync = await sync_holiday_live_channels_async(
            db,
            _settings(),
            data_dir=_data_dir(),
            allow_llm_curate=True,
        )
    except Exception:  # noqa: BLE001
        logger.warning("Holiday Live channel refresh failed", exc_info=True)
    result = _rail_with_art(build_seasonal_rail_snapshot(db, limit=12))
    result["live_sync"] = live_sync
    return result


def register_holidays_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Optional[Callable[[], Any]] = None,
    data_dir_factory: Optional[Callable[[], Any]] = None,
) -> None:
    global _db_factory, _settings_factory, _data_dir_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    _data_dir_factory = data_dir_factory
    app.include_router(router)
