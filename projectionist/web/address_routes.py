"""Owner settings for the way in: the away address and the proxy in front."""

from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from projectionist.config_store import Settings, save_settings
from projectionist.public_url import PublicBaseUrlError, normalize_public_base_url
from projectionist.web.addresses import stored_public_base_url
from projectionist.web.auth import require_role
from projectionist.web.rate_limit import configured_trusted_proxies, normalize_trusted_proxies
from projectionist.web.visitor import PROXY_KINDS, proxy_kind, unrecognised_proxy

router = APIRouter(tags=["network"])

_settings_factory: Callable[[], Settings] | None = None
_data_dir_factory: Callable[[], Path] | None = None


class PublicBaseUrlPayload(BaseModel):
    public_base_url: str = Field(default="", max_length=2000)


def _settings() -> Settings:
    if _settings_factory is None:
        raise RuntimeError("address routes not registered")
    return _settings_factory()


def _dir() -> Path:
    if _data_dir_factory is None:
        raise RuntimeError("address routes not registered")
    return Path(_data_dir_factory())


class ProxyPayload(BaseModel):
    kind: str = Field(max_length=20)
    addresses: list[str] = Field(default_factory=list, max_length=20)


def _save_network(**values: Any) -> Settings:
    from dataclasses import asdict

    existing = _settings()
    current = asdict(existing)
    current["network"] = {**dict(current.get("network") or {}), **values}
    updated = Settings.from_mapping(current)
    save_settings(_dir(), updated)
    return updated


def _save_public_base_url(value: str) -> str:
    return stored_public_base_url(_save_network(public_base_url=value))


def _proxy_state() -> dict[str, Any]:
    from projectionist.envcompat import branded_env

    from_env = branded_env("TRUSTED_PROXIES") is not None or bool((branded_env("PROXY_KIND") or "").strip())
    return {
        "kind": proxy_kind(),
        "addresses": configured_trusted_proxies(),
        "from_env": from_env,
        "unrecognised": unrecognised_proxy(),
    }


def _checked_addresses(raw: list[str]) -> list[str]:
    """One IP or range per entry. A range wide enough to hold strangers is refused."""
    wanted = [part.strip() for item in raw for part in str(item).split(",") if part.strip()]
    cleaned = normalize_trusted_proxies(wanted)
    if len(cleaned) != len(set(wanted)):
        raise HTTPException(status_code=400, detail="Enter each proxy as an IP address or a range like 172.18.0.0/16.")
    for token in cleaned:
        network = ipaddress.ip_network(token, strict=False)
        if network.prefixlen < (8 if network.version == 4 else 20):
            raise HTTPException(status_code=400, detail=f"{token} is too wide. Enter only the proxy's own address.")
    return cleaned


@router.get("/api/network/public-base-url")
def get_public_base_url(user=Depends(require_role("owner"))) -> dict[str, Any]:
    """The away address. Empty until the owner sets one."""
    del user
    return {"public_base_url": stored_public_base_url(_settings())}


@router.put("/api/network/public-base-url")
def put_public_base_url(
    payload: PublicBaseUrlPayload,
    user=Depends(require_role("owner")),
) -> dict[str, Any]:
    """Set or clear the away address. The next features response picks it up."""
    del user
    try:
        cleaned = normalize_public_base_url(payload.public_base_url)
    except PublicBaseUrlError as error:
        raise HTTPException(status_code=400, detail=error.detail) from error
    return {"public_base_url": _save_public_base_url(cleaned)}


@router.get("/api/network/proxy")
def get_proxy(user=Depends(require_role("owner"))) -> dict[str, Any]:
    """The proxy in front, and one that is passing visitors on without being named."""
    del user
    return _proxy_state()


@router.put("/api/network/proxy")
def put_proxy(payload: ProxyPayload, user=Depends(require_role("owner"))) -> dict[str, Any]:
    """Name the proxy in front, so visitors behind it are told apart."""
    del user
    if _proxy_state()["from_env"]:
        raise HTTPException(status_code=409, detail="This is set in the container's environment. Change it there.")
    if payload.kind not in PROXY_KINDS:
        raise HTTPException(status_code=400, detail="Choose none, cloudflare or forwarded.")
    addresses = _checked_addresses(payload.addresses)
    if payload.kind == "none":
        addresses = []
    elif not addresses:
        raise HTTPException(status_code=400, detail="Enter the proxy's address.")
    _save_network(proxy_kind=payload.kind, trusted_proxies=addresses)
    return _proxy_state()


@router.get("/api/network/exposure")
def get_exposure(request: Request, user=Depends(require_role("owner"))) -> dict[str, Any]:
    """How exposed this server is. Owner cookie only."""
    del user
    from projectionist.web.exposure import exposure_payload

    return exposure_payload(request, _settings())


def register_address_routes(
    app,
    *,
    settings_factory: Callable[[], Settings],
    data_dir_factory: Callable[[], Path],
) -> None:
    """Attach the away-address routes. Call once from the app factory."""
    global _settings_factory, _data_dir_factory
    _settings_factory = settings_factory
    _data_dir_factory = data_dir_factory
    app.include_router(router)
