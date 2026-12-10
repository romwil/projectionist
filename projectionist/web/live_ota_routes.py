"""Live Antenna admin routes (owner only): discover, adopt, scan, lineup, settings.

Everything answers 404 while ``features.live_ota_enabled`` is off. Device URLs,
stream paths and secrets never appear in a response.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from projectionist.config_store import Settings, save_settings
from projectionist.live_ota import store
from projectionist.live_ota.discovery import DiscoveryBusy, get_discovery
from projectionist.live_ota.addresses import AddressNotAllowed
from projectionist.live_ota.drivers import DriverError
from projectionist.live_ota.service import AdoptError, TunerNotFound, get_service
from projectionist.security_audit import audit
from projectionist.web.auth import get_current_user_dep, require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["live-ota"])

_settings_factory: Optional[Callable[[], Settings]] = None
_db_factory: Optional[Callable[[], Any]] = None
DATA_DIR: Optional[Path] = None


def _settings() -> Settings:
    if _settings_factory is None:
        raise RuntimeError("live_ota routes not registered")
    return _settings_factory()


def _db():
    if _db_factory is None:
        raise RuntimeError("live_ota routes not registered")
    return _db_factory()


def _data_dir() -> Path:
    if DATA_DIR is None:
        raise RuntimeError("live_ota routes not registered")
    return Path(DATA_DIR)


def _require_enabled() -> Settings:
    settings = _settings()
    if not settings.features.live_ota_enabled:
        raise HTTPException(status_code=404, detail="Live Antenna is off.")
    return settings


# ── Discovery ──────────────────────────────────────────────────────────────


class DiscoverPayload(BaseModel):
    methods: List[Literal["broadcast", "ssdp", "sweep", "cloud"]] = Field(default_factory=list)
    cidrs: List[str] = Field(default_factory=list, max_length=4)


@router.post("/api/admin/live-ota/discover")
def live_ota_discover(payload: DiscoverPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    cidrs = payload.cidrs or list(settings.live_ota.discovery_cidrs)
    try:
        job = get_discovery().start(
            payload.methods, cidrs, cloud_allowed=bool(settings.live_ota.cloud_discovery)
        )
    except AddressNotAllowed as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except DiscoveryBusy as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    if payload.cidrs and job.cidrs and job.cidrs != settings.live_ota.discovery_cidrs:
        live_ota = asdict(settings.live_ota)
        live_ota["discovery_cidrs"] = job.cidrs
        save_settings(_data_dir(), Settings.from_mapping({**asdict(settings), "live_ota": live_ota}))
    audit(_db(), "live_ota.discover", actor_id=user.id, methods=",".join(job.methods), cidrs=",".join(job.cidrs))
    return {"job_id": job.id, **job.as_dict()}


@router.get("/api/admin/live-ota/discover/{job_id}")
def live_ota_discover_status(job_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    job = get_discovery().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="That search has ended.")
    adopted = {
        (str(t.get("device_id") or "").upper()) for t in store.list_tuners(_db()) if t.get("device_id")
    }
    data = job.as_dict()
    for device in data["devices"]:
        device["adopted"] = bool(device.get("device_id")) and device["device_id"].upper() in adopted
    return data


# ── Tuners ─────────────────────────────────────────────────────────────────


class AdoptPayload(BaseModel):
    address: str = Field(default="", max_length=255)
    driver: Literal["", "hdhomerun", "hdhr_compatible", "m3u", "tvheadend"] = ""
    lineup_url: str = Field(default="", max_length=2048)
    epg_url: str = Field(default="", max_length=2048)
    name: str = Field(default="", max_length=80)
    # Tvheadend login. Stored encrypted; never returned (``has_secret`` instead).
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=256)


class TunerPatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=80)
    enabled: Optional[bool] = None


def _tuner_or_404(tuner_id: str) -> Dict[str, Any]:
    row = store.get_tuner(_db(), tuner_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such tuner.")
    return row


@router.get("/api/admin/live-ota/tuners")
def live_ota_tuners(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    service = get_service()
    tuners = []
    for row in store.list_tuners(_db()):
        item = store.public_tuner(row)
        scan = service.scan_job(str(row["id"]))
        item["scan"] = scan.as_dict() if scan else None
        tuners.append(item)
    return {"tuners": tuners}


@router.post("/api/admin/live-ota/tuners")
def live_ota_adopt(payload: AdoptPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    if not payload.address and payload.driver != "m3u":
        raise HTTPException(status_code=400, detail="Enter the tuner's address.")
    try:
        result = get_service().adopt(
            _db(),
            address=payload.address,
            driver=payload.driver,
            lineup_url=payload.lineup_url,
            epg_url=payload.epg_url,
            name=payload.name,
            username=payload.username,
            password=payload.password,
            allow_public=bool(settings.live_ota.allow_public_addresses),
            data_dir=DATA_DIR,
        )
    except AdoptError as error:
        audit(_db(), "live_ota.adopt", actor_id=user.id, outcome="refused")
        raise HTTPException(status_code=400, detail=str(error)) from error
    tuner: Dict[str, Any] = result["tuner"]
    audit(_db(), "live_ota.adopt", actor_id=user.id, target_id=str(tuner.get("id")), driver=tuner.get("driver"))
    return result


@router.patch("/api/admin/live-ota/tuners/{tuner_id}")
def live_ota_patch_tuner(tuner_id: str, payload: TunerPatch, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    _tuner_or_404(tuner_id)
    try:
        store.update_tuner(_db(), tuner_id, name=payload.name, enabled=payload.enabled)
    except store.LineupError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(_db(), "live_ota.tuner_update", actor_id=user.id, target_id=tuner_id)
    return {"tuner": store.public_tuner(_tuner_or_404(tuner_id))}


@router.delete("/api/admin/live-ota/tuners/{tuner_id}")
def live_ota_delete_tuner(tuner_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    if not store.delete_tuner(_db(), tuner_id):
        raise HTTPException(status_code=404, detail="No such tuner.")
    audit(_db(), "live_ota.tuner_remove", actor_id=user.id, target_id=tuner_id)
    return {"ok": True}


@router.post("/api/admin/live-ota/tuners/{tuner_id}/scan")
def live_ota_start_scan(tuner_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    _tuner_or_404(tuner_id)
    try:
        from projectionist.live_ota.hub import peek_hub

        hub = peek_hub()
        job = get_service().start_scan(
            _db(),
            tuner_id,
            data_dir=DATA_DIR,
            on_start=(lambda: hub.stop_for_tuner(tuner_id)) if hub else None,
        )
        from projectionist.live_ota.sweep import peek_sweeper

        sweeper = peek_sweeper()
        if sweeper is not None:
            sweeper.request_full_pass(tuner_id)  # the station list may have changed
    except (DriverError, TunerNotFound) as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(_db(), "live_ota.scan", actor_id=user.id, target_id=tuner_id)
    return job.as_dict()


@router.get("/api/admin/live-ota/tuners/{tuner_id}/scan")
def live_ota_scan_status(tuner_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    _tuner_or_404(tuner_id)
    job = get_service().scan_job(tuner_id)
    if job is None:
        return {"tuner_id": tuner_id, "running": False, "progress": 0, "found": 0, "result": None, "error": ""}
    return job.as_dict()


@router.post("/api/admin/live-ota/tuners/{tuner_id}/refresh-lineup")
def live_ota_refresh_lineup(tuner_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    _tuner_or_404(tuner_id)
    try:
        counts = get_service().refresh_lineup(
            _db(),
            tuner_id,
            data_dir=DATA_DIR,
            allow_public=bool(settings.live_ota.allow_public_addresses),
        )
    except DriverError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    audit(_db(), "live_ota.lineup_refresh", actor_id=user.id, target_id=tuner_id)
    return {"lineup": counts}


# ── Lineup ─────────────────────────────────────────────────────────────────


class ChannelEdit(BaseModel):
    id: str = Field(max_length=120)
    enabled: Optional[bool] = None
    name: Optional[str] = Field(default=None, max_length=80)
    display_number: Optional[str] = Field(default=None, max_length=16)
    logo_url: Optional[str] = Field(default=None, max_length=500)
    custom_order: Optional[int] = None
    guide_channel_id: Optional[str] = Field(default=None, max_length=200)


def _admin_channel(channel: Dict[str, Any]) -> Dict[str, Any]:
    """Lineup row for Admin. Tuner stream paths are never included.

    ``logo_src`` is the cached copy to show; ``logo_url`` is what the owner set.
    """
    from projectionist.live_ota.logos import UPLOAD_PREFIX, public_logo_path

    logo = str(channel.get("logo_url") or "")
    channel["logo_src"] = public_logo_path(channel["id"], logo) if logo else None
    channel["logo_uploaded"] = logo.startswith(UPLOAD_PREFIX)
    return channel


@router.get("/api/admin/live-ota/channels")
def live_ota_channels(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    channels = [_admin_channel(c) for c in store.list_channels(_db())]
    _attach_guide(channels)
    return {
        "channels": channels,
        "number_clashes": _number_clashes(channels),
        "counts": {
            "total": len(channels),
            "on": sum(1 for c in channels if c["enabled"] and c["state"] == "ok"),
            "missing": sum(1 for c in channels if c["state"] == "missing"),
            "unavailable": sum(1 for c in channels if c["state"] == "unavailable"),
            "no_guide": sum(1 for c in channels if c.get("guide") is None),
        },
    }


def _attach_guide(channels: List[Dict[str, Any]]) -> None:
    """Each channel's guide as viewers see it: its mapped provider first, else PSIP by number."""
    import time

    from projectionist.live_ota.psip_store import PSIP_PROVIDER_ID, psip_channel_id

    coverage = store.guide_coverage(_db(), now=time.time())
    for channel in channels:
        mapped = coverage.get(str(channel.get("guide_channel_id") or ""))
        psip = coverage.get(psip_channel_id(str(channel.get("display_number") or "")))
        hit = mapped or psip
        channel["guide"] = (
            {
                "provider_id": hit["provider_id"],
                "until": hit["until"],
                "via": "psip" if hit["provider_id"] == PSIP_PROVIDER_ID else str(channel.get("match_method") or ""),
            }
            if hit
            else None
        )


def _number_clashes(channels: List[Dict[str, Any]]) -> List[str]:
    """Antenna numbers a Projectionist station also uses (shown as a warning in the editor)."""
    settings = _settings()
    if not settings.features.live_channels_enabled:
        return []
    try:
        from projectionist.live_channels.guide_cache import get_on_now_snapshot
        from projectionist.live_ota.guide import number_clashes

        stations = get_on_now_snapshot(settings, youth_max_rating=None, db=_db()).get("channels") or []
        enabled = [c for c in channels if c.get("enabled")]
        return number_clashes(stations, [{"number_display": c["display_number"]} for c in enabled])
    except Exception:  # noqa: BLE001 - a warning only
        logger.debug("number clash check skipped", exc_info=True)
        return []


@router.patch("/api/admin/live-ota/channels")
def live_ota_patch_channels(edits: List[ChannelEdit], user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    if len(edits) > 500:
        raise HTTPException(status_code=400, detail="Edit at most 500 channels at once.")
    rows = [e.model_dump(exclude_unset=True) for e in edits]
    try:
        changed = store.patch_channels(_db(), rows)
    except store.LineupError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(_db(), "live_ota.lineup_edit", actor_id=user.id, channels=len(rows))
    return {"changed": changed}


# ── Logos ──────────────────────────────────────────────────────────────────


@router.get("/api/live-ota/logos/{channel_id}")
def live_ota_logo(channel_id: str, user=Depends(get_current_user_dep)) -> FileResponse:
    """A channel's logo from the server's cache; the device URL never reaches the browser."""
    del user
    settings = _require_enabled()
    from projectionist.live_ota.logos import LogoError, logo_file, media_type

    channel = store.get_channel(_db(), channel_id)
    if channel is None or not channel.get("logo_url"):
        raise HTTPException(status_code=404, detail="No logo.")
    try:
        path = logo_file(
            _db(), channel, _data_dir(), allow_public=bool(settings.live_ota.allow_public_addresses)
        )
    except LogoError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return FileResponse(
        path,
        media_type=media_type(path),
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/api/admin/live-ota/channels/{channel_id}/logo")
async def live_ota_upload_logo(
    channel_id: str, file: UploadFile = File(...), user=Depends(require_role("owner"))
) -> Dict[str, Any]:
    """Upload a channel logo (PNG, JPEG, GIF or WebP, up to 512 KB). A scan never replaces it."""
    _require_enabled()
    from projectionist.live_ota.logos import MAX_UPLOAD_BYTES, LogoError, public_logo_path, save_upload

    if store.get_channel(_db(), channel_id) is None:
        raise HTTPException(status_code=404, detail="No such channel.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        value = save_upload(_data_dir(), channel_id, data)
    except LogoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    store.patch_channels(_db(), [{"id": channel_id, "logo_url": value}])
    audit(_db(), "live_ota.logo_upload", actor_id=user.id, target_id=channel_id)
    return {"ok": True, "logo_src": public_logo_path(channel_id, value)}


# ── Streams (viewer media + owner panel) ───────────────────────────────────

_MEDIA_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".m4s": "video/iso.segment", ".mp4": "video/mp4"}


@router.get("/api/live-ota/streams/{stream_id}/{token}/{name}")
def live_ota_stream_media(stream_id: str, token: str, name: str) -> FileResponse:
    """Playlist, init and segments. The per-viewer token in the path is the credential."""
    from projectionist.live_ota.hub import HubError, peek_hub

    hub = peek_hub()
    if hub is None or not _settings().features.live_ota_enabled:
        raise HTTPException(status_code=404, detail="Not found.")
    try:
        path = hub.resolve_file(stream_id, token, name)
    except HubError as error:
        raise HTTPException(status_code=404, detail="Not found.") from error
    if path.suffix == ".m3u8":
        cache = "no-store"
    else:
        cache = "private, max-age=60, immutable"
    return FileResponse(path, media_type=_MEDIA_TYPES.get(path.suffix, "application/octet-stream"), headers={"Cache-Control": cache})


class LeavePayload(BaseModel):
    token: str = Field(max_length=64)


@router.post("/api/live-ota/streams/{stream_id}/leave")
def live_ota_leave(stream_id: str, payload: LeavePayload, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Idempotent. Only the viewer who owns the token can end it."""
    from projectionist.live_ota.hub import peek_hub

    hub = peek_hub()
    if hub is None:
        return {"ok": True, "left": False}
    viewer = hub.viewer(stream_id, payload.token)
    if viewer is None or viewer.user_id != str(user.id):
        return {"ok": True, "left": False}
    return {"ok": True, "left": hub.leave(stream_id, payload.token)}


@router.get("/api/admin/live-ota/streams")
def live_ota_streams(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    from projectionist.live_ota.hub import peek_hub

    hub = peek_hub()
    streams = hub.snapshot() if hub else []
    names: Dict[str, str] = {}
    try:
        for row in _db().list_users():
            names[str(row.get("id"))] = str(row.get("display_name") or "")
    except Exception:  # noqa: BLE001 - names are a nicety
        names = {}
    channels = {c["id"]: c for c in store.list_channels(_db())}
    tuners = {str(t["id"]): str(t.get("name") or "") for t in store.list_tuners(_db())}
    for stream in streams:
        for viewer in stream["viewers"]:
            viewer["name"] = names.get(str(viewer["user_id"]), "")
        channel = channels.get(stream["channel_id"]) or {}
        stream["channel_name"] = channel.get("name") or ""
        stream["display_number"] = channel.get("display_number") or stream["guide_number"]
        stream["tuner_name"] = tuners.get(str(stream["tuner_id"]), "")
        uptime = max(1, int(stream.get("uptime_s") or 0))
        stream["mbps_in"] = round(int(stream.get("bytes_in") or 0) * 8 / uptime / 1_000_000, 1)
    from projectionist.live_ota.sweep import peek_sweeper

    sweeper = peek_sweeper()
    settings = _settings()
    return {
        "streams": streams,
        "encoders": sum(len(s["qualities"]) for s in streams),
        "max_encoders": settings.live_ota.max_concurrent_streams,
        "profile": settings.live_ota.profile,
        "psip_sweep": sweeper.status() if sweeper else None,
    }


@router.post("/api/admin/live-ota/psip/sweep")
def live_ota_psip_sweep_now(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Run the PSIP sweep now, in the background. Viewers still pre-empt it."""
    import threading

    _require_enabled()
    sweeper = _sweeper()
    if sweeper.running_tuner is not None:
        raise HTTPException(status_code=429, detail="A guide sweep is already running.")
    threading.Thread(target=lambda: sweeper.run_once(force=True), daemon=True, name="live-ota-psip-now").start()
    audit(_db(), "live_ota.psip_sweep", actor_id=user.id)
    return {"ok": True, "started": True}


def _sweeper():
    from projectionist.live_ota.hub import get_hub
    from projectionist.live_ota.sweep import get_sweeper

    return get_sweeper(
        data_dir=_data_dir(),
        db_factory=_db,
        settings_factory=_settings,
        hub_factory=lambda: get_hub(_data_dir()),
    )


def start_psip_sweeper() -> None:
    """Called from the app lifespan. The loop idles while Antenna or the sweep is off."""
    _sweeper().start()


def stop_psip_sweeper() -> None:
    from projectionist.live_ota.sweep import peek_sweeper

    sweeper = peek_sweeper()
    if sweeper is not None:
        sweeper.stop()


@router.delete("/api/admin/live-ota/streams/{stream_id}")
def live_ota_stop_stream(stream_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    from projectionist.live_ota.hub import peek_hub

    hub = peek_hub()
    if hub is None or not hub.stop_stream(stream_id, reason="stopped by owner"):
        raise HTTPException(status_code=404, detail="No such stream.")
    audit(_db(), "live_ota.stream_stop", actor_id=user.id, target_id=stream_id)
    return {"ok": True}


# ── Health (owner card) and the Live guide's tuner strip ──────────────────


def _monitor():
    from projectionist.live_ota.health import get_monitor, notify_owners

    return get_monitor(
        db_factory=_db,
        settings_factory=_settings,
        notify=notify_owners(_db, _settings),
        data_dir=DATA_DIR,
    )


def start_health_monitor() -> None:
    """Called from the app lifespan: tuner checks every 5 min, hub and scan events to owners."""
    from projectionist.live_ota.hub import get_hub

    monitor = _monitor()
    get_hub(_data_dir()).on_event = monitor.on_hub_event
    get_service().on_scan_done = monitor.on_scan_done
    monitor.start()


def stop_health_monitor() -> None:
    from projectionist.live_ota.health import peek_monitor

    monitor = peek_monitor()
    if monitor is not None:
        monitor.stop()


def _hub_channels() -> Dict[str, List[str]]:
    from projectionist.live_ota.hub import peek_hub

    hub = peek_hub()
    out: Dict[str, List[str]] = {}
    for stream in hub.snapshot() if hub else []:
        out.setdefault(str(stream["tuner_id"]), []).append(str(stream["guide_number"]))
    return out


@router.get("/api/admin/live-ota/health")
def live_ota_health(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Per tuner: online, last seen, offline since, firmware update, live slots and signal."""
    del user
    _require_enabled()
    from projectionist.live_ota.hub import peek_hub

    return {"tuners": _monitor().live_status(hub=peek_hub()), "hub_channels": _hub_channels()}


@router.post("/api/admin/live-ota/tuners/{tuner_id}/check")
def live_ota_check_tuner(tuner_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Check one tuner now (the card's Check now)."""
    _require_enabled()
    row = _tuner_or_404(tuner_id)
    entry = _monitor().check_tuner(row)
    audit(_db(), "live_ota.tuner_check", actor_id=user.id, target_id=tuner_id, online=entry.online)
    return {"ok": True, "online": entry.online, "error": entry.error}


def tuner_strip_payload(user: Any) -> Optional[Dict[str, Any]]:
    """The Live guide's tuner strip for a member, or None when there's no Antenna to show."""
    from projectionist.live_ota.antenna import youth_blocked
    from projectionist.live_ota.health import tuner_strip

    settings = _settings()
    if not settings.features.live_ota_enabled or youth_blocked(user, settings):
        return None
    db = _db()
    channels = store.list_channels(db, viewer=True)
    if not channels:
        return None
    rows = store.list_tuners(db)
    status = _monitor().live_status(rows)
    _attach_guide(channels)
    untils = [float(c["guide"]["until"]) for c in channels if c.get("guide")]
    without = sum(1 for c in channels if not c.get("guide"))
    return tuner_strip(
        rows,
        status,
        hub_channels=_hub_channels(),
        guide_until=min(untils) if untils else None,
        without_guide=without,
    )


@router.get("/api/live/tuners")
def live_tuners(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Tuner use for the Live guide's strip. Members see counts and channel numbers, never names of viewers."""
    return {"strip": tuner_strip_payload(user)}


# ── Settings ───────────────────────────────────────────────────────────────


class LiveOtaSettingsPatch(BaseModel):
    max_concurrent_streams: Optional[int] = Field(default=None, ge=1, le=16)
    profile: Optional[Literal["balanced", "full_motion"]] = None
    remote_default_quality: Optional[Literal["high", "medium", "low"]] = None
    remote_upload_budget_mbps: Optional[int] = Field(default=None, ge=1, le=1000)
    remote_streams_per_member: Optional[int] = Field(default=None, ge=0, le=8)
    lan_cidrs: Optional[List[str]] = Field(default=None, max_length=16)
    idle_stop_seconds: Optional[int] = Field(default=None, ge=10, le=600)
    guide_order: Optional[Literal["by_number", "antenna_first", "projectionist_first"]] = None
    psip_sweep: Optional[bool] = None
    discovery_cidrs: Optional[List[str]] = Field(default=None, max_length=4)
    cloud_discovery: Optional[bool] = None
    youth_unrated: Optional[Literal["allow", "block"]] = None
    allow_public_addresses: Optional[bool] = None


@router.get("/api/admin/live-ota/settings")
def live_ota_get_settings(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    return {"live_ota": asdict(_require_enabled().live_ota)}


@router.patch("/api/admin/live-ota/settings")
def live_ota_patch_settings(payload: LiveOtaSettingsPatch, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _require_enabled()
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    live_ota = {**asdict(settings.live_ota), **changes}
    updated = Settings.from_mapping({**asdict(settings), "live_ota": live_ota})
    save_settings(_data_dir(), updated)
    audit(_db(), "live_ota.settings", actor_id=user.id, fields=",".join(sorted(changes)))
    return {"live_ota": asdict(updated.live_ota)}


def register_live_ota_routes(app, *, settings_factory, db_factory, data_dir) -> None:
    global _settings_factory, _db_factory, DATA_DIR
    _settings_factory = settings_factory
    _db_factory = db_factory
    DATA_DIR = data_dir
    app.include_router(router)
