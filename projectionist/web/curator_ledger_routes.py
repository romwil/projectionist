"""What became of the curator's picks."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from projectionist.web.auth import get_current_user_dep
from projectionist.web.rate_limit import enforce_rate_limit

router = APIRouter(tags=["curator"])

_db_factory: Optional[Callable[[], Any]] = None
_settings_factory: Optional[Callable[[], Any]] = None


class PickOpenedPayload(BaseModel):
    rec: str = Field(min_length=1, max_length=128)
    rating_key: str = Field(min_length=1, max_length=64)


@router.post("/api/curator/picks/opened")
def post_pick_opened(
    request: Request, payload: PickOpenedPayload, user=Depends(get_current_user_dep)
) -> Dict[str, bool]:
    """Someone opened a title from an answer. Says ok either way, so it can't be used to look for chats."""
    from projectionist.telemetry.attribution import mark_pick

    enforce_rate_limit(request, bucket="curator_pick", limit=60, window_seconds=60)
    if _db_factory is None or _settings_factory is None:
        raise RuntimeError("curator ledger routes not registered")
    scoped = str(user.id) if _settings_factory().features.multi_user_enabled else None
    mark_pick(_db_factory(), rec=payload.rec, rating_key=payload.rating_key, event="opened", scoped_user_id=scoped)
    return {"ok": True}


def register_curator_ledger_routes(
    app, *, db_factory: Callable[[], Any], settings_factory: Callable[[], Any]
) -> None:
    global _db_factory, _settings_factory
    _db_factory = db_factory
    _settings_factory = settings_factory
    app.include_router(router)
