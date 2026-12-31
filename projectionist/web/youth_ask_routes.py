"""Youth ask and owner grant routes."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from projectionist.web.auth import get_current_user_dep, require_role
from projectionist.web.rate_limit import enforce_rate_limit

router = APIRouter(tags=["youth-asks"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


def _db():
    if _db_factory is None:
        raise RuntimeError("youth ask routes not registered")
    return _db_factory()


def _settings():
    if _settings_factory is None:
        raise RuntimeError("youth ask routes not registered")
    return _settings_factory()


class YouthAskPayload(BaseModel):
    rating_key: str = Field(min_length=1, max_length=64)


class YouthAskAnswerPayload(BaseModel):
    decision: str = Field(min_length=1, max_length=20)


@router.post("/api/youth/asks")
def post_youth_ask(
    request: Request,
    payload: YouthAskPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """A Youth member asks an owner about one title above their limit."""
    from projectionist.youth.asks import create_ask
    from projectionist.youth.rating_gate import youth_gate_active

    enforce_rate_limit(request, bucket="youth_ask", limit=8, window_seconds=600.0)
    if not youth_gate_active(user):
        raise HTTPException(status_code=403, detail="Only a Youth account can ask.")
    try:
        return create_ask(_db(), _settings(), user=user, rating_key=payload.rating_key)
    except PermissionError:
        raise HTTPException(status_code=403, detail="Only a Youth account can ask.") from None
    except LookupError:
        raise HTTPException(status_code=404, detail="Title not found") from None
    except ValueError:
        raise HTTPException(status_code=400, detail="Cannot ask about that title.") from None


@router.get("/api/youth/asks")
def get_youth_asks(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.youth.asks import list_asks

    owner = str(getattr(user, "role", "") or "") == "owner"
    return list_asks(_db(), viewer_id=str(user.id), owner=owner)


@router.post("/api/youth/asks/{approval_id}")
def post_youth_ask_answer(
    approval_id: str,
    payload: YouthAskAnswerPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    from projectionist.youth.asks import answer_ask

    try:
        return answer_ask(
            _db(),
            _settings(),
            approval_id=approval_id,
            actor_id=str(user.id),
            decision=payload.decision,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Choose Allow once, Not this one, or Ask me later.") from None
    except LookupError:
        raise HTTPException(status_code=404, detail="That ask is gone.") from None


@router.get("/api/youth/grants")
def get_youth_grants(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.youth.grants import list_grants

    return {"grants": list_grants(_db())}


@router.delete("/api/youth/grants/{grant_id}")
def delete_youth_grant(grant_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    from projectionist.youth.grants import revoke_grant

    if not revoke_grant(_db(), grant_id, actor_id=str(user.id)):
        raise HTTPException(status_code=404, detail="That grant is gone.")
    return {"ok": True}


def register_youth_ask_routes(
    app,
    *,
    db_factory: Callable[[], Any],
    settings_factory: Callable[[], Any],
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
