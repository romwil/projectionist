"""Held-request routes: member allowance and owner Send / Decline."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from projectionist.web.auth import get_current_user_dep, require_role

router = APIRouter(tags=["held-requests"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("held request routes not registered")
    return _db_factory()


def _settings():
    if _settings_factory is None:
        raise RuntimeError("held request routes not registered")
    return _settings_factory()


class HeldAnswerPayload(BaseModel):
    decision: str = Field(min_length=1, max_length=20)


@router.get("/api/me/request-rules")
def get_my_request_rules(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.requests.held import allowance_for, remaining_copy

    owner = str(getattr(user, "role", "") or "") == "owner"
    youth = bool(getattr(user, "is_youth", False))
    allowance = allowance_for(
        _db(),
        _settings(),
        user_id=str(user.id),
        is_owner=owner,
        is_youth=youth,
    )
    allowance["remaining_copy"] = remaining_copy(allowance)
    return allowance


@router.get("/api/requests/held")
def get_held_requests(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.requests.held import list_owner_held

    return list_owner_held(_db(), _settings())


@router.post("/api/requests/held/{held_id}")
def post_held_answer(
    held_id: str,
    payload: HeldAnswerPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    from projectionist.requests.held import answer_held

    try:
        return answer_held(
            _db(),
            _settings(),
            held_id=held_id,
            actor_id=str(user.id),
            decision=payload.decision,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Choose Send to Seerr or Decline.") from None
    except LookupError:
        raise HTTPException(status_code=404, detail="That request is gone.") from None
    except RuntimeError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


def register_held_request_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Callable[[], Any],
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
