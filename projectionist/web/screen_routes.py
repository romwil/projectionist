"""Browser-tab screens that can host Watch together."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from projectionist.sessions.browser_tabs import create_tab, end_tab, heartbeat_tab
from projectionist.web.auth import get_current_user_dep, request_has_bearer
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, parse_session_claims

router = APIRouter(tags=["screens"])
_NO_STORE = {"Cache-Control": "no-store"}


class TabPayload(BaseModel):
    label: str = Field(default="This browser", max_length=40)


def _db():
    from projectionist.web.jobs import get_job_manager

    return get_job_manager().db


def _json(payload: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=_NO_STORE)


def _cookie_jti(request: Request) -> str:
    token = request.cookies.get(SESSION_COOKIE_NAME) or ""
    claims = parse_session_claims(token) if token else None
    if not claims:
        return ""
    return str(claims.get("jti") or "")


@router.post("/api/screens/tabs")
def open_tab(
    request: Request,
    payload: TabPayload | None = None,
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    """A browser sign-in starts a host for this tab. A device key cannot."""
    if request_has_bearer(request):
        raise HTTPException(
            status_code=403,
            detail="A browser tab hosts from a browser sign-in.",
        )
    body = payload or TabPayload()
    created = create_tab(
        _db(),
        user_id=str(user.id),
        session_jti=_cookie_jti(request),
        label=body.label,
    )
    return _json(created)


@router.post("/api/screens/tabs/{tab_id}/heartbeat")
def tab_heartbeat(
    tab_id: str,
    request: Request,
    user=Depends(get_current_user_dep),
) -> JSONResponse:
    live = heartbeat_tab(
        _db(), tab_id, user_id=str(user.id), session_jti=_cookie_jti(request)
    )
    if live is None:
        raise HTTPException(status_code=404, detail="That room has ended.")
    return _json({"id": live["id"], "status": "live"})


@router.delete("/api/screens/tabs/{tab_id}")
def close_tab(tab_id: str, user=Depends(get_current_user_dep)) -> JSONResponse:
    if not end_tab(_db(), tab_id, user_id=str(user.id)):
        raise HTTPException(status_code=404, detail="That room has ended.")
    return _json({"id": tab_id, "status": "ended"})


def register_screen_routes(app) -> None:
    app.include_router(router)
