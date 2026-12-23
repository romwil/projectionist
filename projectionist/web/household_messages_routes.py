"""Household messages (design/specs/system.md §3): the owner sends and withdraws;
each member reads what's live for them and closes the banner."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from projectionist.web.auth import get_current_user_dep, require_role

router = APIRouter(tags=["household-messages"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("household message routes not registered")
    return _db_factory()


def _settings():
    if _settings_factory is None:
        raise RuntimeError("household message routes not registered")
    return _settings_factory()


class HouseholdMessagePayload(BaseModel):
    body: str = Field(..., max_length=2000)
    audience: str = "everyone"
    member_ids: List[str] = Field(default_factory=list, max_length=100)
    banner: bool = True
    email: bool = False
    push: bool = False
    days: int = 7


@router.get("/api/household-messages")
def live_household_messages(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """What's live for this member: pinned in the bell, and as a banner until closed."""
    from projectionist.notifications.household_messages import live_messages_for_user

    return {"items": live_messages_for_user(_db(), user.id)}


@router.post("/api/household-messages/{message_id}/dismiss")
def dismiss_household_banner(message_id: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.notifications.household_messages import dismiss_banner

    if not dismiss_banner(_db(), user.id, message_id):
        raise HTTPException(status_code=404, detail="Message not found")
    return {"dismissed": True}


@router.get("/api/admin/household-messages")
def list_sent_household_messages(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.notifications.household_messages import list_household_messages

    return {"items": list_household_messages(_db())}


@router.post("/api/admin/household-messages")
def send_household_note(
    payload: HouseholdMessagePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    from projectionist.notifications.household_messages import (
        HouseholdMessageError,
        send_household_message,
    )

    try:
        message = send_household_message(
            _db(),
            _settings(),
            sender_id=user.id,
            body=payload.body,
            audience=payload.audience,
            member_ids=payload.member_ids,
            banner=payload.banner,
            email=payload.email,
            push=payload.push,
            days=payload.days,
        )
    except HouseholdMessageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"message": message}


@router.post("/api/admin/household-messages/{message_id}/withdraw")
def withdraw_household_note(message_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.notifications.household_messages import (
        get_household_message,
        withdraw_household_message,
    )

    db = _db()
    if not withdraw_household_message(db, message_id):
        raise HTTPException(status_code=404, detail="Message not found")
    return {"message": get_household_message(db, message_id)}


def register_household_message_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Callable[[], Any],
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
