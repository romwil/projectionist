"""Live Antenna admin routes (owner only): discover, adopt, scan, lineup, settings.

Most routes answer 404 while ``features.live_ota_enabled`` is off. Device URLs,
stream paths and secrets never appear in a response.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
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
    """Each channel's guide as viewers see it: the best provider with data, else PSIP by number.

    ``suggestion`` marks a match below high confidence (Accept or Change in the editor).
    """
    from projectionist.live_ota.matching import HIGH_CONFIDENCE, matches_for
    from projectionist.live_ota.providers import channel_coverage

    db = _db()
    coverage = channel_coverage(db)
    matches = matches_for(db)
    for channel in channels:
        hit = coverage.get(str(channel["id"]))
        channel["guide"] = (
            {"provider_id": hit["provider_id"], "until": hit["until"], "via": hit["via"]} if hit else None
        )
        pending = [
            m
            for m in matches.get(str(channel["id"]), [])
            if m["guide_channel_id"] and not m["locked"] and float(m["confidence"]) < HIGH_CONFIDENCE
        ]
        channel["guide_suggestion"] = (
            {
                "provider_id": pending[0]["provider_id"],
                "provider_name": pending[0]["provider_name"],
                "guide_channel_id": pending[0]["guide_channel_id"],
                "method": pending[0]["method"],
            }
            if pending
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
        _youth_playlist_check(hub, stream_id, token)
        cache = "no-store"
    else:
        cache = "private, max-age=60, immutable"
    return FileResponse(path, media_type=_MEDIA_TYPES.get(path.suffix, "application/octet-stream"), headers={"Cache-Control": cache})


_YOUTH_CHECKED: Dict[str, float] = {}
_YOUTH_RECHECK_S = 15.0


def _youth_playlist_check(hub, stream_id: str, token: str) -> None:
    """A youth viewer's stream stops at the next playlist once the programme is above their limit."""
    from projectionist.live_ota.youth import check_channel, youth_tokens

    import time

    rule = youth_tokens.get(token)
    if rule is None:
        return
    now = time.time()
    if now - _YOUTH_CHECKED.get(token, 0.0) < _YOUTH_RECHECK_S:
        return
    channel = store.get_channel(_db(), rule.channel_id)
    reason = (
        check_channel(_db(), channel, max_rating=rule.max_rating, block_unrated=rule.block_unrated)
        if channel
        else "That channel is not in the lineup."
    )
    if reason:
        hub.leave(stream_id, token)
        youth_tokens.forget(token)
        _YOUTH_CHECKED.pop(token, None)
        raise HTTPException(status_code=403, detail=reason)
    if len(_YOUTH_CHECKED) > 2000:
        _YOUTH_CHECKED.clear()
    _YOUTH_CHECKED[token] = now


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
    hub = get_hub(_data_dir())
    hub.on_event = monitor.on_hub_event
    hub.read_signal = monitor.channel_signal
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
    # Settings stay readable while Antenna is off, so Youth can keep its unrated rule.
    return {"live_ota": asdict(_settings().live_ota)}


@router.patch("/api/admin/live-ota/settings")
def live_ota_patch_settings(payload: LiveOtaSettingsPatch, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    settings = _settings()
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    live_ota = {**asdict(settings.live_ota), **changes}
    updated = Settings.from_mapping({**asdict(settings), "live_ota": live_ota})
    save_settings(_data_dir(), updated)
    audit(_db(), "live_ota.settings", actor_id=user.id, fields=",".join(sorted(changes)))
    return {"live_ota": asdict(updated.live_ota)}


# ── Guide providers ────────────────────────────────────────────────────────


class ProviderPayload(BaseModel):
    kind: Literal["schedules_direct", "hdhomerun", "xmltv_url", "xmltv_file"]
    name: str = Field(default="", max_length=80)
    url: str = Field(default="", max_length=2048)
    username: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=500)
    postal_code: str = Field(default="", max_length=12)
    country: str = Field(default="USA", max_length=3)
    lineup: str = Field(default="", max_length=120)
    lineup_name: str = Field(default="", max_length=200)
    path: str = Field(default="", max_length=500)
    priority: Optional[int] = Field(default=None, ge=1, le=9999)


class ProviderPatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=80)
    enabled: Optional[bool] = None
    priority: Optional[int] = Field(default=None, ge=1, le=9999)
    url: Optional[str] = Field(default=None, max_length=2048)
    username: Optional[str] = Field(default=None, max_length=200)
    password: Optional[str] = Field(default=None, max_length=500)
    lineup: Optional[str] = Field(default=None, max_length=120)
    lineup_name: Optional[str] = Field(default=None, max_length=200)


class LineupLookup(BaseModel):
    username: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=500)
    postal_code: str = Field(max_length=12)
    country: str = Field(default="USA", max_length=3)


class RefreshPayload(BaseModel):
    provider_id: Optional[str] = Field(default=None, max_length=120)


class MatchPayload(BaseModel):
    channel_id: str = Field(max_length=120)
    provider_id: str = Field(max_length=120)
    guide_channel_id: Optional[str] = Field(default=None, max_length=200)
    reset: bool = False


class _GuideJobs:
    """One guide refresh at a time, run in the background; the last result stays readable."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self.job: Optional[Dict[str, Any]] = None

    def start(self, provider_id: Optional[str]) -> Dict[str, Any]:
        import threading
        import time
        import uuid

        from projectionist.live_ota.providers import refresh_all

        with self._lock:
            if self.job and self.job.get("running"):
                return dict(self.job)
            job: Dict[str, Any] = {
                "id": uuid.uuid4().hex[:12],
                "running": True,
                "provider_id": provider_id,
                "started_at": time.time(),
                "results": [],
                "error": "",
            }
            self.job = job

        def run() -> None:
            try:
                result = refresh_all(_db(), data_dir=DATA_DIR, provider_id=provider_id, force=True)
                job["results"] = result.get("results") or []
                if result.get("status") == "busy":
                    job["error"] = "A guide refresh is already running."
            except Exception as error:  # noqa: BLE001 - shown on the Guide card
                logger.exception("live_ota guide refresh failed")
                job["error"] = type(error).__name__
            finally:
                job["running"] = False
                job["finished_at"] = time.time()

        if _guide_jobs_sync:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="live-ota-guide-refresh").start()
        return dict(job)


_guide_jobs = _GuideJobs()
_guide_jobs_sync = False  # tests run refreshes inline


def _provider_or_404(provider_id: str) -> Dict[str, Any]:
    from projectionist.live_ota.providers import get_provider

    row = get_provider(_db(), provider_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such guide source.")
    return row


def _split_url_credentials(url: str) -> tuple:
    """``https://user:pass@host/guide.xml`` → (clean url, user, pass), so the password is stored encrypted."""
    from urllib.parse import unquote, urlsplit

    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise HTTPException(status_code=400, detail="Enter an http or https address for the guide.")
    host = parts.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port else host
    return parts._replace(netloc=netloc).geturl(), unquote(parts.username or ""), unquote(parts.password or "")


@router.get("/api/admin/live-ota/guide/providers")
def live_ota_guide_providers(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    from projectionist.live_ota.providers import coverage_summary, hdhomerun_available, list_providers, public_provider

    db = _db()
    return {
        "providers": [public_provider(r) for r in list_providers(db)],
        "hdhomerun_available": hdhomerun_available(db),
        "coverage": coverage_summary(db),
        "refresh": _guide_jobs.job,
    }


@router.post("/api/admin/live-ota/guide/providers")
def live_ota_add_provider(payload: ProviderPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    from projectionist.live_ota import providers as prov

    db = _db()
    config: Dict[str, Any] = {}
    secret = ""
    if payload.kind == "xmltv_url":
        url, user_name, password = _split_url_credentials(payload.url)
        config = {"url": url}
        if payload.username or user_name:
            config["username"] = payload.username or user_name
        secret = payload.password or password
    elif payload.kind == "xmltv_file":
        if not payload.path:
            raise HTTPException(status_code=400, detail="Upload a file, or enter a path inside the data folder.")
        if prov._file_path(_data_dir(), payload.path) is None:
            raise HTTPException(status_code=400, detail="The path must be inside the data folder.")
        config = {"path": payload.path}
    elif payload.kind == "schedules_direct":
        if not (payload.username and payload.password and payload.lineup):
            raise HTTPException(status_code=400, detail="Enter your Schedules Direct username and password, and pick a lineup.")
        from projectionist.live_ota.schedules_direct import SchedulesDirectError, password_hash

        secret = password_hash(payload.password)
        try:
            prov._schedules_direct({"username": payload.username}, secret).add_lineup(payload.lineup)
        except SchedulesDirectError as error:
            audit(db, "live_ota.guide_provider_add", actor_id=user.id, kind=payload.kind, outcome="refused")
            raise HTTPException(status_code=400, detail=str(error)) from error
        config = {
            "username": payload.username,
            "postal_code": payload.postal_code,
            "country": payload.country,
            "lineup": payload.lineup,
            "lineup_name": payload.lineup_name,
        }
    elif payload.kind == "hdhomerun":
        if not prov.hdhomerun_available(db):
            raise HTTPException(status_code=400, detail="Adopt an HDHomeRun tuner first.")
    try:
        provider_id = prov.create_provider(
            db,
            payload.kind,
            name=payload.name,
            config=config,
            secret=secret,
            priority=payload.priority,
            data_dir=_data_dir(),
        )
    except prov.ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(db, "live_ota.guide_provider_add", actor_id=user.id, target_id=provider_id, kind=payload.kind)
    job = _guide_jobs.start(provider_id)
    return {"provider": prov.public_provider(_provider_or_404(provider_id)), "refresh": job}


@router.post("/api/admin/live-ota/guide/providers/xmltv-file")
async def live_ota_upload_xmltv(request: Request, name: str = "", user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Upload an XMLTV file (``.xml`` or ``.xml.gz``) as the request body."""
    from starlette.concurrency import run_in_threadpool

    _require_enabled()
    from projectionist.live_ota import providers as prov

    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > prov.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is larger than 200 MB.")
    import uuid

    provider_id = f"xmltv_file:{uuid.uuid4().hex[:8]}"
    chunks: List[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > prov.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="The file is larger than 200 MB.")
        chunks.append(chunk)
    if not total:
        raise HTTPException(status_code=400, detail="The file is empty.")
    try:
        relative = await run_in_threadpool(prov.save_upload, _data_dir(), provider_id, iter(chunks))
        await run_in_threadpool(
            lambda: prov.create_provider(
                _db(), "xmltv_file", name=name[:80], config={"path": relative}, provider_id=provider_id, data_dir=_data_dir()
            )
        )
    except prov.ProviderError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(_db(), "live_ota.guide_provider_add", actor_id=user.id, target_id=provider_id, kind="xmltv_file")
    job = await run_in_threadpool(_guide_jobs.start, provider_id)
    return {"provider": prov.public_provider(_provider_or_404(provider_id)), "refresh": job}


@router.patch("/api/admin/live-ota/guide/providers/{provider_id}")
def live_ota_patch_provider(provider_id: str, payload: ProviderPatch, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    from projectionist.live_ota import providers as prov

    row = _provider_or_404(provider_id)
    config: Dict[str, Any] = {}
    secret: Optional[str] = None
    if payload.url is not None and row["kind"] == "xmltv_url":
        url, user_name, password = _split_url_credentials(payload.url)
        config["url"] = url
        if user_name:
            config["username"] = user_name
            secret = password
    if payload.username is not None and row["kind"] in {"xmltv_url", "schedules_direct"}:
        config["username"] = payload.username
    if payload.password is not None and row["kind"] in {"xmltv_url", "schedules_direct"}:
        if row["kind"] == "schedules_direct":
            from projectionist.live_ota.schedules_direct import password_hash

            secret = password_hash(payload.password) if payload.password else None
        else:
            secret = payload.password
    if row["kind"] == "schedules_direct" and payload.lineup:
        config["lineup"] = payload.lineup
        config["lineup_name"] = payload.lineup_name or ""
    if row["kind"] == "psip" and (payload.enabled is not None or payload.name):
        raise HTTPException(status_code=400, detail="The broadcast guide is turned on and off with the guide sweep setting.")
    prov.update_provider(
        _db(),
        provider_id,
        name=payload.name,
        enabled=payload.enabled,
        priority=payload.priority,
        config=config or None,
        secret=secret,
        data_dir=_data_dir(),
    )
    audit(_db(), "live_ota.guide_provider_update", actor_id=user.id, target_id=provider_id)
    return {"provider": prov.public_provider(_provider_or_404(provider_id))}


@router.delete("/api/admin/live-ota/guide/providers/{provider_id}")
def live_ota_delete_provider(provider_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    from projectionist.live_ota.providers import delete_provider

    if not delete_provider(_db(), provider_id, data_dir=_data_dir()):
        raise HTTPException(status_code=404, detail="No such guide source.")
    audit(_db(), "live_ota.guide_provider_remove", actor_id=user.id, target_id=provider_id)
    return {"ok": True}


@router.post("/api/admin/live-ota/guide/providers/schedules-direct/lineups")
def live_ota_sd_lineups(payload: LineupLookup, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Look up antenna lineups for a postal code before saving. Uses the saved sign-in when none is given."""
    _require_enabled()
    from projectionist.live_ota import providers as prov
    from projectionist.live_ota.schedules_direct import SchedulesDirectError, password_hash
    from projectionist.secrets_crypto import decrypt_secret

    username, secret = payload.username, password_hash(payload.password) if payload.password else ""
    if not secret:
        saved = next((r for r in prov.list_providers(_db()) if r["kind"] == "schedules_direct"), None)
        if saved is None or not saved.get("secret_enc"):
            raise HTTPException(status_code=400, detail="Enter your Schedules Direct username and password.")
        username = username or str(prov._config(saved).get("username") or "")
        secret = decrypt_secret(saved["secret_enc"], data_dir=_data_dir())
    try:
        lineups = prov._schedules_direct({"username": username}, secret).antenna_lineups(
            payload.postal_code.strip(), payload.country.strip().upper() or "USA"
        )
    except SchedulesDirectError as error:
        audit(_db(), "live_ota.guide_sd_lookup", actor_id=user.id, outcome="refused")
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(_db(), "live_ota.guide_sd_lookup", actor_id=user.id)
    return {"lineups": lineups}


@router.post("/api/admin/live-ota/guide/refresh")
def live_ota_guide_refresh(payload: RefreshPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    _require_enabled()
    if payload.provider_id:
        _provider_or_404(payload.provider_id)
    job = _guide_jobs.start(payload.provider_id)
    audit(_db(), "live_ota.guide_refresh", actor_id=user.id, target_id=payload.provider_id or "")
    return {"job_id": job["id"], **job}


@router.get("/api/admin/live-ota/guide/refresh")
def live_ota_guide_refresh_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    _require_enabled()
    return {"job": _guide_jobs.job}


@router.get("/api/admin/live-ota/guide/matches")
def live_ota_guide_matches(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Every channel's matches per provider, plus each provider's channel list for the pick list."""
    del user
    _require_enabled()
    from projectionist.live_ota.guide_store import list_guide_channels
    from projectionist.live_ota.matching import HIGH_CONFIDENCE, matches_for

    db = _db()
    matches = matches_for(db)
    channels = []
    for channel in store.list_channels(db):
        own = matches.get(channel["id"], [])
        channels.append(
            {
                "id": channel["id"],
                "display_number": channel["display_number"],
                "name": channel["name"],
                "enabled": channel["enabled"],
                "matches": [
                    {
                        "provider_id": m["provider_id"],
                        "provider_name": m["provider_name"],
                        "guide_channel_id": m["guide_channel_id"],
                        "method": m["method"],
                        "confidence": m["confidence"],
                        "locked": bool(m["locked"]),
                        "suggestion": bool(m["guide_channel_id"]) and not m["locked"] and float(m["confidence"]) < HIGH_CONFIDENCE,
                    }
                    for m in own
                ],
            }
        )
    catalog: Dict[str, List[Dict[str, Any]]] = {}
    for row in list_guide_channels(db):
        catalog.setdefault(str(row["provider_id"]), []).append(
            {
                "guide_channel_id": row["guide_channel_id"],
                "number": row["number"],
                "callsign": row["callsign"],
                "label": " · ".join(n for n in row["display_names"][:3] if n) or row["guide_channel_id"],
            }
        )
    return {
        "channels": channels,
        "unmatched": [c["id"] for c in channels if not any(m["guide_channel_id"] for m in c["matches"])],
        "guide_channels": catalog,
    }


@router.put("/api/admin/live-ota/guide/matches")
def live_ota_set_match(payload: MatchPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Accept a suggestion, change it, say "no guide from this source", or reset to automatic."""
    _require_enabled()
    from projectionist.live_ota.matching import MatchError, clear_manual_match, set_manual_match

    try:
        if payload.reset:
            clear_manual_match(_db(), payload.channel_id, payload.provider_id)
        else:
            set_manual_match(_db(), payload.channel_id, payload.provider_id, payload.guide_channel_id or None)
    except MatchError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit(_db(), "live_ota.guide_match", actor_id=user.id, target_id=payload.channel_id, provider=payload.provider_id)
    return {"ok": True}


# ── Programme art (viewers) ────────────────────────────────────────────────

_ART_DIR = "live_ota/art"


@router.get("/api/live-ota/art/{provider_id}/{guide_channel_id}/{start}")
async def live_ota_program_art(
    request: Request, provider_id: str, guide_channel_id: str, start: int, user=Depends(get_current_user_dep)
) -> Response:
    """A programme's provider image, fetched by the server and cached. The upstream URL never reaches the browser."""
    del user
    from starlette.concurrency import run_in_threadpool

    from projectionist.web.rate_limit import enforce_rate_limit

    enforce_rate_limit(request, bucket="live_ota_art", limit=600, window_seconds=60.0)
    if not _settings().features.live_ota_enabled or len(provider_id) > 120 or len(guide_channel_id) > 200:
        raise HTTPException(status_code=404, detail="Art not found")
    found = await run_in_threadpool(_art_source, provider_id, guide_channel_id, start)
    if found is None:
        raise HTTPException(status_code=404, detail="Art not found")
    icon_url, provider = found
    body, media_type = await _art_bytes(icon_url, provider)
    if not body:
        raise HTTPException(status_code=404, detail="Art not found")
    return Response(
        content=body,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


def _art_source(provider_id: str, guide_channel_id: str, start: int):
    from projectionist.live_ota.providers import get_provider

    with _db().connect() as conn:
        row = conn.execute(
            "SELECT icon_url FROM ota_programs WHERE provider_id = ? AND guide_channel_id = ? AND start >= ? AND start < ?",
            (provider_id, guide_channel_id, float(start), float(start) + 1),
        ).fetchone()
    if row is None or not row["icon_url"]:
        return None
    provider = get_provider(_db(), provider_id)
    if provider is None:
        return None
    return str(row["icon_url"]), provider


async def _art_bytes(icon_url: str, provider: Dict[str, Any]) -> tuple:
    import hashlib

    from starlette.concurrency import run_in_threadpool

    from projectionist.library.art_egress import ArtBlocked, ArtUnavailable, ArtUpstream, sniff_image

    folder = _data_dir() / _ART_DIR
    key = hashlib.sha256(icon_url.encode("utf-8")).hexdigest()
    cached = folder / key
    if cached.is_file():
        body = cached.read_bytes()
        return body, sniff_image(body)
    try:
        if icon_url.startswith("sd:"):
            body = await run_in_threadpool(_sd_image, provider, icon_url[3:])
        else:
            body = await _fetch_public_art(icon_url, provider)
    except (ArtBlocked, ArtUnavailable, ArtUpstream):
        return b"", ""
    except Exception:  # noqa: BLE001 - a missing picture falls back to the channel logo
        logger.debug("live_ota art fetch failed", exc_info=True)
        return b"", ""
    media_type = sniff_image(body)
    if not media_type:
        return b"", ""
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{key}.tmp"
    tmp.write_bytes(body)
    tmp.replace(cached)
    return body, media_type


def _sd_image(provider: Dict[str, Any], uri: str) -> bytes:
    from projectionist.live_ota import providers as prov
    from projectionist.secrets_crypto import decrypt_secret

    secret = decrypt_secret(provider.get("secret_enc"), data_dir=_data_dir()) if provider.get("secret_enc") else ""
    body, _ = prov._schedules_direct(prov._config(provider), secret).image(uri)
    if len(body) > 8 * 1024 * 1024:
        return b""
    return body


async def _fetch_public_art(url: str, provider: Dict[str, Any]) -> bytes:
    """Public hosts only; a LAN host only when it is the provider's own guide host (a LAN grabber's icons)."""
    from urllib.parse import urljoin, urlsplit

    from projectionist.library.art_egress import MAX_REDIRECTS, ArtBlocked, request_art
    from projectionist.live_ota import providers as prov

    own_host = urlsplit(str(prov._config(provider).get("url") or "")).hostname
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(current)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ArtBlocked("not an http image")
        public = not (own_host and parts.hostname == own_host)
        response = await request_art(current, {"Accept": "image/*"}, public=public)
        if response.status_code in (301, 302, 303, 307, 308):
            current = urljoin(current, str(response.headers.get("location") or ""))
            continue
        if response.status_code >= 400:
            return b""
        return response.body
    raise ArtBlocked("too many redirects")


def register_live_ota_routes(app, *, settings_factory, db_factory, data_dir) -> None:
    global _settings_factory, _db_factory, DATA_DIR
    _settings_factory = settings_factory
    _db_factory = db_factory
    DATA_DIR = data_dir
    app.include_router(router)
