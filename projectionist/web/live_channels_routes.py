"""Live Channels HTTP routes (admin craft + household on-now/stream).

Extracted from web/app.py (H1/M8 incremental carve). Registered via
``register_live_channels_routes`` so app.py stays the composition root.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Literal, Mapping, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from projectionist.config_store import Settings, save_settings
from projectionist.live_channels.stream_warm import get_stream_warm_scheduler
from projectionist.live_channels.studio_audience import hidden_channel_ids
from projectionist.web.auth import get_current_user_dep, require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["live-channels"])

_settings_factory: Optional[Callable[[], Settings]] = None
_db_factory: Optional[Callable[[], Any]] = None
_safe_error_detail_fn: Optional[Callable[..., str]] = None
DATA_DIR = None


def _settings() -> Settings:
    if _settings_factory is None:
        raise RuntimeError("live_channels routes not registered")
    return _settings_factory()


def _raise_if_live_job_busy() -> None:
    from projectionist.live_channels.job import conflicting_live_job, live_job_busy_detail

    if conflicting_live_job():
        raise HTTPException(status_code=409, detail=live_job_busy_detail())


def _db():
    if _db_factory is None:
        raise RuntimeError("live_channels routes not registered")
    return _db_factory()


def _safe_error_detail(error: Exception, context: str = "") -> str:
    if _safe_error_detail_fn is None:
        raise RuntimeError("live_channels routes not registered")
    return _safe_error_detail_fn(error, context)



@router.get("/api/admin/live-channels/status")
def live_channels_status_endpoint(
    fresh: bool = False,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner-only Live Channels flag + Tunarr reachability snapshot.

    Stale-while-revalidate: Admin paints from the last good status (durable across
    restarts) while Tunarr / Plex / XMLTV probes run in the background. ``stale`` or
    ``warming`` in the body means the client should re-poll shortly. ``?fresh=1``
    forces a synchronous probe (diagnostics only).
    """
    del user
    from projectionist.live_channels.status_cache import get_live_channels_status

    return get_live_channels_status(_settings(), _db(), fresh=bool(fresh))


@router.get("/api/admin/live-channels/starter-pack")
def live_channels_starter_pack_endpoint(
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner-only library-aware starter channel proposals."""
    from projectionist.live_channels.starter_pack import propose_starter_pack_from_db

    settings = _settings()
    return propose_starter_pack_from_db(
        _db(),
        settings=settings,
        owner_user_id=str(user.id),
    )


class LiveChannelsPreflightPayload(BaseModel):
    plex_pass_confirmed: Optional[bool] = None


class LiveChannelsLifecyclePayload(BaseModel):
    action: Literal["start", "stop", "pull", "ensure_running"] = "ensure_running"


class LiveChannelsPublishStartersPayload(BaseModel):
    recipes: List[Dict[str, Any]] = Field(default_factory=list)
    wire_plex: bool = True
    # Default true: enable Tunarr libraries, scan, and fill existing empty
    # stations with scanned program IDs (flex-only shells cannot play in Plex).
    fill_programming: bool = True
    confirm: bool = False


class LiveChannelsFromCollectionPayload(BaseModel):
    collection_id: str = ""
    collection_title: str = ""
    channel_number: int = 0
    name: str = ""
    programming_mode: str = "sequential"
    media_scope: str = "both"
    craft_filters: Dict[str, Any] = Field(default_factory=dict)
    # Rotational queue padding {"up_to": 1-5, "feed": recently_added|recently_released}.
    queue_pad: Optional[Dict[str, Any]] = None
    confirm: bool = False
    # sync=true only for tests / diagnostics (default = background job).
    sync: bool = False


class LiveChannelsFromShowPayload(BaseModel):
    """Create one nonstop station from a single TV show."""

    show_rating_key: str = ""
    show_title: str = ""
    # Projectionist library item id — resolves rating_key + title server-side.
    show_item_id: int = 0
    channel_number: int = 0
    name: str = ""
    programming_mode: str = "sequential"
    queue_pad: Optional[Dict[str, Any]] = None
    confirm: bool = False
    # sync=true only for tests / diagnostics (default = background job).
    sync: bool = False


class LiveChannelsPublishChannelPayload(BaseModel):
    """Craft-form publish: one ChannelRecipe-shaped body."""

    recipe: Dict[str, Any] = Field(default_factory=dict)
    name: str = ""
    number: int = 0
    source: str = "motif"
    programming_mode: str = ""
    media_scope: str = "both"
    motif: str = ""
    cluster_tag: str = ""
    collection_id: str = ""
    collection_title: str = ""
    youth_safe: bool = False
    summary: str = ""
    craft_filters: Dict[str, Any] = Field(default_factory=dict)
    queue_pad: Optional[Dict[str, Any]] = None
    wire_plex: bool = True
    fill_programming: bool = True
    confirm: bool = False
    sync: bool = False


class LiveChannelsCraftPreviewPayload(BaseModel):
    media_scope: str = "both"
    collection_id: str = ""
    source: str = ""
    craft_filters: Dict[str, Any] = Field(default_factory=dict)
    filters: Dict[str, Any] = Field(default_factory=dict)


class LiveChannelsEngineSettingsPayload(BaseModel):
    pad_flex_max_minutes: Optional[int] = None
    exclusion_collection_name: Optional[str] = None
    exclusion_collection_id: Optional[str] = None
    auto_refresh_stations_after_sync: Optional[bool] = None
    subtitles_enabled_default: Optional[bool] = None
    subtitle_language_primary: Optional[str] = None
    subtitle_language_fallback: Optional[str] = None
    confirm: bool = False


class LiveChannelsRefillChannelPayload(BaseModel):
    recipe: Dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False


class LiveChannelsStationSettingsPayload(BaseModel):
    media_scope: Optional[str] = None
    subtitles_enabled: Optional[bool] = None
    # Display name on Tunarr / Plex Live TV (max 48). Omit to leave unchanged.
    name: Optional[str] = None
    # Craft definition (optional). When present, replaces stored station_meta fields.
    # Empty craft_filters clears decade/genre/theme/rating. Refill applies the lineup.
    motif: Optional[str] = None
    cluster_tag: Optional[str] = None
    craft_filters: Optional[Dict[str, Any]] = None
    # Rotational queue padding. Omit to leave unchanged; {} clears it.
    queue_pad: Optional[Dict[str, Any]] = None
    # Per-channel curator LLM fill (PRD-007 lifted). Default off.
    llm_fill: Optional[bool] = None
    llm_fill_intent: Optional[str] = None
    # Channel number on the dial (1–9999). Omit to leave unchanged.
    number: Optional[int] = None
    # Swap the channel's list / Plex collection. Omit to leave unchanged.
    collection_id: Optional[str] = None
    collection_title: Optional[str] = None
    # "sequential" or "shuffle". Omit to leave unchanged.
    programming_mode: Optional[str] = None
    youth_safe: Optional[bool] = None
    confirm: bool = False


class LiveChannelsRefillAllPayload(BaseModel):
    confirm: bool = False


class LiveChannelsDownloadSubtitlesPayload(BaseModel):
    language: str = ""
    confirm: bool = False


class LiveChannelsContinuityPayload(BaseModel):
    confirm: bool = False
    rescan: bool = True
    repair: bool = True
    refill_lineups: bool = True
    sync: bool = False  # tests / diagnostics only — default is background job


@router.post("/api/admin/live-channels/preflight")
def live_channels_preflight_endpoint(
    payload: Optional[LiveChannelsPreflightPayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner preflight checklist for the Live Channels enable flow."""
    del user
    from projectionist.live_channels.preflight import run_preflight

    body = payload or LiveChannelsPreflightPayload()
    settings = _settings()
    if body.plex_pass_confirmed is not None:
        tunarr = asdict(settings.tunarr)
        tunarr["plex_pass_confirmed"] = bool(body.plex_pass_confirmed)
        updated = Settings.from_mapping({**asdict(settings), "tunarr": tunarr})
        save_settings(DATA_DIR, updated)
        settings = updated
    return run_preflight(
        settings,
        data_dir=DATA_DIR,
        owner_confirmed_plex_pass=body.plex_pass_confirmed,
    )


@router.get("/api/admin/live-channels/lifecycle-status")
def live_channels_lifecycle_status_endpoint(
    fresh: bool = False,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner progress + ready probe for Step 2 (Start the broadcast engine).

    Docker inspect + Tunarr HTTP run via SWR so Admin first paint never waits on
    them. The cheap in-process progress store is always overlaid live. ``?fresh=1``
    forces a synchronous probe (diagnostics only).
    """
    del user
    from projectionist.live_channels.lifecycle_progress import get_lifecycle_status

    return get_lifecycle_status(_settings(), fresh=bool(fresh))


@router.post("/api/admin/live-channels/lifecycle")
def live_channels_lifecycle_endpoint(
    payload: LiveChannelsLifecyclePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Live has no broadcast container to start or stop."""
    del user, payload
    return {
        "ok": True,
        "action": "not_used",
        "status": "not_used",
        "message": "Live channels run from Projectionist's lineup. There is no broadcast container to start.",
    }


@router.post("/api/admin/live-channels/starters/publish")
def live_channels_publish_starters_endpoint(
    payload: LiveChannelsPublishStartersPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Publish selected starter recipes to Tunarr (owner confirm-gated)."""
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Publishing starters requires confirm=true",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.publish import (
        publish_recipes,
        tunarr_client_from_settings,
        wire_plex_media_source,
    )
    from projectionist.live_channels.starter_pack import propose_starter_pack_from_db

    try:
        client = tunarr_client_from_settings(settings)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    wire: Dict[str, Any] = {"ok": False, "skipped": True}
    if payload.wire_plex and settings.plex_url and settings.plex_token:
        try:
            wire = wire_plex_media_source(
                client,
                plex_url=settings.plex_url,
                plex_token=settings.plex_token,
                settings=settings,
            )
        except Exception as error:  # noqa: BLE001
            wire = {"ok": False, "message": str(error)[:240]}

    recipes = list(payload.recipes or [])
    if not recipes:
        pack = propose_starter_pack_from_db(
            _db(),
            settings=settings,
            owner_user_id=str(user.id),
        )
        recipes = list(pack.get("proposals") or [])

    try:
        result = publish_recipes(
            client,
            recipes,
            fill_programming=bool(payload.fill_programming),
            settings=settings,
        )
    except Exception as error:  # noqa: BLE001
        tunarr = asdict(settings.tunarr)
        tunarr["last_error"] = str(error)[:240]
        save_settings(
            DATA_DIR,
            Settings.from_mapping({**asdict(settings), "tunarr": tunarr}),
        )
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not create the starter channels"),
        ) from error

    result["media_source"] = wire
    return _finalize_live_channels_publish(settings, result)


def _finalize_live_channels_publish(
    settings: Settings,
    result: Dict[str, Any],
    *,
    on_phase: Any = None,
) -> Dict[str, Any]:
    """Persist publish timestamps and the station recipes written during publish."""
    del on_phase
    tunarr = asdict(settings.tunarr)
    if result.get("ok") or result.get("count_published") or result.get("count_programming_updated"):
        tunarr["last_publish_at"] = str(result.get("published_at") or "")
        tunarr["last_error"] = ""
    elif result.get("errors"):
        first = result["errors"][0] if result["errors"] else {}
        tunarr["last_error"] = str(
            (first.get("error") if isinstance(first, dict) else "") or "publish failed"
        )[:240]

    # Live plays in Projectionist; publishing no longer touches Plex's own Live TV / DVR.
    # Persist station_meta (collection_id / programming_mode) written during publish.
    tunarr["station_meta"] = dict(getattr(settings.tunarr, "station_meta", None) or {})
    save_settings(DATA_DIR, Settings.from_mapping({**asdict(settings), "tunarr": tunarr}))
    try:
        from projectionist.live_channels.guide_cache import invalidate_live_guide_cache
        from projectionist.live_channels.status_cache import CRAFT_CACHE, invalidate_live_status_cache

        invalidate_live_guide_cache()
        invalidate_live_status_cache()
        CRAFT_CACHE.invalidate()
    except Exception:  # noqa: BLE001
        pass
    result["plex_sync"] = {"ok": True, "skipped": True}
    return result


@router.get("/api/admin/live-channels/publish/status")
def live_channels_publish_status_endpoint(
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner progress poll for collection / craft publish jobs."""
    del user
    from projectionist.live_channels.publish_progress import build_publish_job_status

    return build_publish_job_status()


@router.post("/api/admin/live-channels/channels/from-collection")
def live_channels_from_collection_endpoint(
    payload: LiveChannelsFromCollectionPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Publish a collection/list as a Tunarr channel (async by default)."""
    del user
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Creating a channel from a collection requires confirm=true",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.publish import (
        publish_collection_channel,
        tunarr_client_from_settings,
    )
    from projectionist.live_channels.publish_progress import (
        make_phase_callback,
        progress_store,
        start_publish_job,
    )

    def _run(settings_obj: Settings, on_phase: Any) -> Dict[str, Any]:
        on_phase("matching", "Loading collection rating keys…")
        client = tunarr_client_from_settings(settings_obj)
        on_phase("publishing", "Publishing collection station…")
        result = publish_collection_channel(
            client,
            collection_id=payload.collection_id,
            collection_title=payload.collection_title,
            channel_number=payload.channel_number,
            name=payload.name,
            programming_mode=payload.programming_mode,
            craft_filters=payload.craft_filters or {},
            media_scope=payload.media_scope or "both",
            queue_pad=payload.queue_pad,
            settings=settings_obj,
        )
        on_phase("warming", "Preparing streams…")
        return _finalize_live_channels_publish(settings_obj, result, on_phase=on_phase)

    if payload.sync:
        from projectionist.live_channels.job import conflicting_live_job, live_job_busy_detail

        store = progress_store()
        if conflicting_live_job() or not store.begin(mode="collection"):
            raise HTTPException(
                status_code=409,
                detail=live_job_busy_detail() if conflicting_live_job() else "Publish already running.",
            )
        on_phase = make_phase_callback(store)
        try:
            result = _run(settings, on_phase)
        except ValueError as error:
            store.set_error(str(error))
            raise HTTPException(status_code=400, detail=str(error)) from error
        except Exception as error:  # noqa: BLE001
            store.set_error(str(error)[:400])
            raise HTTPException(
                status_code=502,
                detail=_safe_error_detail(error, "Could not create channel from collection"),
            ) from error
        store.set_done(str(result.get("note") or "Publish finished."), result=result)
        return {**result, "accepted": True, "async": False}

    settings_snapshot = Settings.from_mapping(asdict(settings))

    def _runner() -> None:
        store = progress_store()
        on_phase = make_phase_callback(store)
        try:
            result = _run(settings_snapshot, on_phase)
        except Exception as error:  # noqa: BLE001
            store.set_error(str(error)[:400] or "Publish failed.")
            return
        store.set_done(str(result.get("note") or "Publish finished."), result=result)

    accepted = start_publish_job(_runner, mode="collection")
    if not accepted.get("accepted"):
        raise HTTPException(
            status_code=409,
            detail=str(accepted.get("message") or "Publish already running."),
        )
    return {
        "ok": True,
        "accepted": True,
        "async": True,
        "busy": True,
        "phase": accepted.get("phase"),
        "percent": accepted.get("percent"),
        "message": accepted.get("message")
        or "Publish started — progress updates below.",
        "mode": "collection",
    }


@router.post("/api/admin/live-channels/channels/from-show")
def live_channels_from_show_endpoint(
    payload: LiveChannelsFromShowPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Publish one TV show as a nonstop Tunarr channel (async by default)."""
    del user
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Creating a channel from a show requires confirm=true",
        )
    if not str(payload.show_rating_key or "").strip() and int(payload.show_item_id or 0) <= 0:
        raise HTTPException(
            status_code=400,
            detail="A show ratingKey or library item id is required",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.publish import (
        publish_show_channel,
        tunarr_client_from_settings,
    )
    from projectionist.live_channels.publish_progress import (
        make_phase_callback,
        progress_store,
        start_publish_job,
    )

    def _run(settings_obj: Settings, on_phase: Any) -> Dict[str, Any]:
        on_phase("matching", "Resolving show episodes…")
        client = tunarr_client_from_settings(settings_obj)
        on_phase("publishing", "Publishing show station…")
        result = publish_show_channel(
            client,
            show_rating_key=payload.show_rating_key,
            show_title=payload.show_title,
            show_item_id=payload.show_item_id,
            channel_number=payload.channel_number,
            name=payload.name,
            programming_mode=payload.programming_mode,
            queue_pad=payload.queue_pad,
            settings=settings_obj,
        )
        on_phase("warming", "Preparing streams…")
        return _finalize_live_channels_publish(settings_obj, result, on_phase=on_phase)

    if payload.sync:
        _raise_if_live_job_busy()
        store = progress_store()
        if not store.begin(mode="show"):
            raise HTTPException(status_code=409, detail="Publish already running.")
        on_phase = make_phase_callback(store)
        try:
            result = _run(settings, on_phase)
        except ValueError as error:
            store.set_error(str(error))
            raise HTTPException(status_code=400, detail=str(error)) from error
        except Exception as error:  # noqa: BLE001
            store.set_error(str(error)[:400])
            raise HTTPException(
                status_code=502,
                detail=_safe_error_detail(error, "Could not create channel from show"),
            ) from error
        store.set_done(str(result.get("note") or "Publish finished."), result=result)
        return {**result, "accepted": True, "async": False}

    settings_snapshot = Settings.from_mapping(asdict(settings))

    def _runner() -> None:
        store = progress_store()
        on_phase = make_phase_callback(store)
        try:
            result = _run(settings_snapshot, on_phase)
        except Exception as error:  # noqa: BLE001
            store.set_error(str(error)[:400] or "Publish failed.")
            return
        store.set_done(str(result.get("note") or "Publish finished."), result=result)

    accepted = start_publish_job(_runner, mode="show")
    if not accepted.get("accepted"):
        raise HTTPException(
            status_code=409,
            detail=str(accepted.get("message") or "Publish already running."),
        )
    return {
        "ok": True,
        "accepted": True,
        "async": True,
        "busy": True,
        "phase": accepted.get("phase"),
        "percent": accepted.get("percent"),
        "message": accepted.get("message")
        or "Publish started — progress updates below.",
        "mode": "show",
    }


class LiveChannelsFromDescriptionPayload(BaseModel):
    description: str = ""
    name: str = ""
    channel_number: int = 0
    programming_mode: str = ""
    media_scope: str = ""
    confirm: bool = False


@router.post("/api/admin/live-channels/channels/from-description")
def live_channels_from_description_endpoint(
    payload: LiveChannelsFromDescriptionPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Preview or create a native Live channel from a plain-text description."""
    del user
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    description = str(payload.description or "").strip()
    if not description:
        raise HTTPException(status_code=400, detail="Please describe the channel you want to create.")

    from projectionist.live_channels.curator_channel import (
        create_channel_from_description,
        propose_channel_from_description,
    )

    try:
        if not payload.confirm:
            proposal = propose_channel_from_description(
                _db(),
                settings,
                description,
                preferred_name=payload.name,
                channel_number=payload.channel_number,
                programming_mode=payload.programming_mode,
                media_scope=payload.media_scope,
            )
            return {
                "ok": True,
                "preview": True,
                "name": proposal["name"],
                "number": proposal["number"],
                "description": proposal["description"],
                "media_scope": proposal["media_scope"],
                "programming_mode": proposal["programming_mode"],
                "youth_safe": proposal["youth_safe"],
                "matched_count": proposal["matched_count"],
                "program_count": proposal["program_count"],
                "sample_titles": proposal["sample_titles"],
            }
        result = create_channel_from_description(
            _db(),
            settings,
            description,
            name=payload.name,
            channel_number=payload.channel_number,
            programming_mode=payload.programming_mode,
            media_scope=payload.media_scope,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if result.get("ok"):
        tunarr = asdict(settings.tunarr)
        tunarr["station_meta"] = dict(getattr(settings.tunarr, "station_meta", None) or {})
        save_settings(DATA_DIR, Settings.from_mapping({**asdict(settings), "tunarr": tunarr}))
    return result


@router.post("/api/admin/live-channels/craft-preview")
def live_channels_craft_preview_endpoint(
    payload: LiveChannelsCraftPreviewPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Preview match count for additive craft filters before publish."""
    del user
    from projectionist.live_channels.filters import preview_craft_match_count

    filters = payload.craft_filters or payload.filters or {}
    return preview_craft_match_count(
        _db(),
        filters=filters,
        media_scope=payload.media_scope or "both",
        collection_id=payload.collection_id or "",
        source=payload.source or "",
        settings=_settings(),
    )


@router.patch("/api/admin/live-channels/engine-settings")
def live_channels_engine_settings_endpoint(
    payload: LiveChannelsEngineSettingsPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner pad / exclusion / auto-refresh settings for Live Channels."""
    del user
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Updating Live Channels engine settings requires confirm=true",
        )
    settings = _settings()
    tunarr = asdict(settings.tunarr)
    if payload.pad_flex_max_minutes is not None:
        try:
            minutes = int(payload.pad_flex_max_minutes)
        except (TypeError, ValueError) as error:
            raise HTTPException(status_code=400, detail="pad_flex_max_minutes must be an integer") from error
        tunarr["pad_flex_max_minutes"] = max(0, min(minutes, 30))
    if payload.exclusion_collection_name is not None:
        tunarr["exclusion_collection_name"] = str(
            payload.exclusion_collection_name or "NoLive"
        ).strip() or "NoLive"
    if payload.exclusion_collection_id is not None:
        tunarr["exclusion_collection_id"] = str(payload.exclusion_collection_id or "").strip()
    if payload.auto_refresh_stations_after_sync is not None:
        tunarr["auto_refresh_stations_after_sync"] = bool(
            payload.auto_refresh_stations_after_sync
        )
    if payload.subtitles_enabled_default is not None:
        tunarr["subtitles_enabled_default"] = bool(payload.subtitles_enabled_default)
    if payload.subtitle_language_primary is not None:
        from projectionist.library.subtitles import normalize_subtitle_language

        tunarr["subtitle_language_primary"] = normalize_subtitle_language(
            payload.subtitle_language_primary, default="en"
        )
    if payload.subtitle_language_fallback is not None:
        from projectionist.library.subtitles import normalize_subtitle_language

        raw = str(payload.subtitle_language_fallback or "").strip()
        tunarr["subtitle_language_fallback"] = (
            normalize_subtitle_language(raw, default="") if raw else ""
        )
    updated = Settings.from_mapping({**asdict(settings), "tunarr": tunarr})
    save_settings(DATA_DIR, updated)
    return {
        "ok": True,
        "pad_flex_max_minutes": int(updated.tunarr.pad_flex_max_minutes),
        "exclusion_collection_name": str(updated.tunarr.exclusion_collection_name or "NoLive"),
        "exclusion_collection_id": str(updated.tunarr.exclusion_collection_id or ""),
        "auto_refresh_stations_after_sync": bool(
            updated.tunarr.auto_refresh_stations_after_sync
        ),
        "subtitles_enabled_default": bool(
            getattr(updated.tunarr, "subtitles_enabled_default", False)
        ),
        "subtitle_language_primary": str(
            getattr(updated.tunarr, "subtitle_language_primary", "en") or "en"
        ),
        "subtitle_language_fallback": str(
            getattr(updated.tunarr, "subtitle_language_fallback", "") or ""
        ),
    }


@router.get("/api/admin/live-channels/craft-options")
def live_channels_craft_options_endpoint(
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Motifs / taste / collections + next channel number for the craft form.

    SWR: Tunarr channel numbers and Plex occupied numbers are gathered in the
    background; ``warming`` means the numbers are provisional.
    """
    from projectionist.live_channels.status_cache import get_craft_options

    return get_craft_options(_settings(), _db(), owner_user_id=str(user.id))


@router.post("/api/admin/live-channels/channels/publish")
def live_channels_publish_channel_endpoint(
    payload: LiveChannelsPublishChannelPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Craft + publish one custom station to Tunarr (async by default)."""
    del user
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Publishing a channel requires confirm=true",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.publish import (
        publish_custom_channel,
        tunarr_client_from_settings,
        wire_plex_media_source,
    )
    from projectionist.live_channels.publish_progress import (
        make_phase_callback,
        progress_store,
        start_publish_job,
    )

    recipe_body = dict(payload.recipe or {})
    if not recipe_body:
        recipe_body = {
            "name": payload.name,
            "number": payload.number,
            "source": payload.source,
            "programming_mode": payload.programming_mode,
            "media_scope": payload.media_scope or "both",
            "motif": payload.motif,
            "cluster_tag": payload.cluster_tag,
            "collection_id": payload.collection_id,
            "collection_title": payload.collection_title,
            "youth_safe": payload.youth_safe,
            "summary": payload.summary,
            "craft_filters": payload.craft_filters or {},
            "queue_pad": payload.queue_pad or {},
        }
    elif payload.media_scope and not recipe_body.get("media_scope"):
        recipe_body["media_scope"] = payload.media_scope
    if payload.craft_filters and not recipe_body.get("craft_filters"):
        recipe_body["craft_filters"] = payload.craft_filters
    if payload.queue_pad and not recipe_body.get("queue_pad"):
        recipe_body["queue_pad"] = payload.queue_pad

    def _run(settings_obj: Settings, on_phase: Any) -> Dict[str, Any]:
        client = tunarr_client_from_settings(settings_obj)
        wire: Dict[str, Any] = {"ok": False, "skipped": True}
        if payload.wire_plex and settings_obj.plex_url and settings_obj.plex_token:
            on_phase("wiring", "Wiring Plex media source…")
            try:
                wire = wire_plex_media_source(
                    client,
                    plex_url=settings_obj.plex_url,
                    plex_token=settings_obj.plex_token,
                    settings=settings_obj,
                )
            except Exception as error:  # noqa: BLE001
                wire = {"ok": False, "message": str(error)[:240]}
        on_phase("publishing", "Publishing station…")
        result = publish_custom_channel(
            client,
            recipe_body,
            fill_programming=bool(payload.fill_programming),
            channel_number_base=int(
                getattr(settings_obj.tunarr, "channel_number_base", 100) or 100
            ),
            settings=settings_obj,
        )
        result["media_source"] = wire
        on_phase("warming", "Preparing streams…")
        return _finalize_live_channels_publish(settings_obj, result, on_phase=on_phase)

    if payload.sync:
        try:
            tunarr_client_from_settings(settings)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        _raise_if_live_job_busy()
        store = progress_store()
        if not store.begin(mode="craft"):
            raise HTTPException(status_code=409, detail="Publish already running.")
        on_phase = make_phase_callback(store)
        try:
            result = _run(settings, on_phase)
        except Exception as error:  # noqa: BLE001
            store.set_error(str(error)[:400])
            tunarr = asdict(settings.tunarr)
            tunarr["last_error"] = str(error)[:240]
            save_settings(
                DATA_DIR,
                Settings.from_mapping({**asdict(settings), "tunarr": tunarr}),
            )
            raise HTTPException(
                status_code=502,
                detail=_safe_error_detail(error, "Could not create the channel"),
            ) from error
        store.set_done(str(result.get("note") or "Publish finished."), result=result)
        return {**result, "accepted": True, "async": False}

    settings_snapshot = Settings.from_mapping(asdict(settings))

    def _runner() -> None:
        store = progress_store()
        on_phase = make_phase_callback(store)
        try:
            result = _run(settings_snapshot, on_phase)
        except Exception as error:  # noqa: BLE001
            store.set_error(str(error)[:400] or "Publish failed.")
            return
        store.set_done(str(result.get("note") or "Publish finished."), result=result)

    accepted = start_publish_job(_runner, mode="craft")
    if not accepted.get("accepted"):
        raise HTTPException(
            status_code=409,
            detail=str(accepted.get("message") or "Publish already running."),
        )
    return {
        "ok": True,
        "accepted": True,
        "async": True,
        "busy": True,
        "phase": accepted.get("phase"),
        "percent": accepted.get("percent"),
        "message": accepted.get("message")
        or "Publish started — progress updates below.",
        "mode": "craft",
    }


@router.post("/api/admin/live-channels/refill-all")
def live_channels_refill_all_endpoint(
    payload: Optional[LiveChannelsRefillAllPayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Rebuild every channel that has a saved recipe, one after another."""
    del user
    body = payload or LiveChannelsRefillAllPayload()
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Rebuilding all channels requires confirm=true")
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.job import (
        KIND_REFILL,
        begin_owned_job,
        live_job_busy_detail,
        owned_store,
    )
    from projectionist.live_channels.publish import (
        refresh_stations_with_stored_recipes,
        tunarr_client_from_settings,
    )

    if not begin_owned_job(KIND_REFILL):
        raise HTTPException(status_code=409, detail=live_job_busy_detail())
    store = owned_store()
    store.set_phase("refilling", "Rebuilding every channel…")
    try:
        result = refresh_stations_with_stored_recipes(
            tunarr_client_from_settings(settings),
            settings=settings,
            limit=80,
            force=True,
        )
    except Exception as error:  # noqa: BLE001
        store.set_error(str(error)[:400])
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not rebuild channels"),
        ) from error
    refreshed = list(result.get("refreshed") or [])
    errors = list(result.get("errors") or [])
    ok_count = sum(1 for row in refreshed if row.get("ok"))
    total = len(refreshed) + len(errors)
    message = (
        f"Rebuilt {ok_count} of {total} channels."
        if total
        else "No channels with a saved recipe to rebuild."
    )
    tunarr = asdict(settings.tunarr)
    if ok_count:
        tunarr["last_publish_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save_settings(DATA_DIR, Settings.from_mapping({**asdict(settings), "tunarr": tunarr}))
    store.set_done(message, result=result)
    return {
        "ok": not errors,
        "rebuilt": ok_count,
        "total": total,
        "refreshed": refreshed,
        "errors": errors,
        "message": message,
    }


@router.post("/api/admin/live-channels/channels/{channel_id}/refill")
def live_channels_refill_channel_endpoint(
    channel_id: str,
    payload: Optional[LiveChannelsRefillChannelPayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Re-fill an existing station lineup from the library (confirm-gated)."""
    del user
    body = payload or LiveChannelsRefillChannelPayload()
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Refilling a channel requires confirm=true",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.job import (
        KIND_REFILL,
        begin_owned_job,
        live_job_busy_detail,
        owned_store,
    )
    from projectionist.live_channels.publish import (
        refill_channel_lineup,
        tunarr_client_from_settings,
    )

    if not begin_owned_job(KIND_REFILL):
        raise HTTPException(status_code=409, detail=live_job_busy_detail())
    store = owned_store()
    store.set_phase("refilling", "Refilling station lineup…")
    try:
        client = tunarr_client_from_settings(settings)
        result = refill_channel_lineup(
            client,
            channel_id,
            recipe_payload=body.recipe or None,
            settings=settings,
        )
    except ValueError as error:
        store.set_error(str(error))
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001
        store.set_error(str(error)[:400])
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not refill channel lineup"),
        ) from error

    tunarr = asdict(settings.tunarr)
    if result.get("ok"):
        tunarr["last_publish_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tunarr["last_error"] = ""
        store.set_done(str(result.get("message") or "Station refilled."), result=result)
    else:
        store.set_error(str(result.get("message") or "Refill failed."))
    # Persist station_meta / continuity id mutations from refill.
    save_settings(DATA_DIR, Settings.from_mapping({**asdict(settings), "tunarr": tunarr}))
    return result


@router.patch("/api/admin/live-channels/channels/{channel_id}/settings")
def live_channels_station_settings_endpoint(
    channel_id: str,
    payload: LiveChannelsStationSettingsPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Update station settings (name, scope, captions, craft filters).

    Name is written to Tunarr immediately. Craft/scope lands in ``station_meta``
    only — owner should Refill after changing decade/genre/theme/scope so the
    guide matches.
    """
    del user
    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Updating station settings requires confirm=true",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.filters import normalize_craft_filters
    from projectionist.live_channels.publish import (
        apply_channel_name,
        apply_channel_subtitles_enabled,
        resolve_media_scope,
        resolve_subtitles_enabled,
        set_station_meta,
        set_station_media_scope,
        station_craft_snapshot,
        tunarr_client_from_settings,
    )
    from projectionist.live_channels.recipes import normalize_media_scope

    cid = str(channel_id or "").strip()
    if not cid:
        raise HTTPException(status_code=400, detail="channel_id is required")
    rename_to = (
        str(payload.name).strip()[:48] if payload.name is not None else ""
    )
    if payload.name is not None and not rename_to:
        raise HTTPException(status_code=400, detail="Station name cannot be empty")
    notes: List[str] = []
    if payload.media_scope is not None:
        scope = normalize_media_scope(payload.media_scope)
        set_station_media_scope(settings, cid, scope)
        notes.append(f"Station media scope set to {scope}.")
    craft_touched = (
        payload.craft_filters is not None
        or payload.motif is not None
        or payload.cluster_tag is not None
    )
    if craft_touched:
        craft_payload = (
            normalize_craft_filters(payload.craft_filters or {}).to_dict()
            if payload.craft_filters is not None
            else None
        )
        set_station_meta(
            settings,
            cid,
            craft_filters=craft_payload,
            motif=payload.motif,
            cluster_tag=payload.cluster_tag,
        )
        notes.append("Craft filters saved.")
    if payload.queue_pad is not None:
        set_station_meta(settings, cid, queue_pad=payload.queue_pad)
        notes.append("Queue padding saved.")
    if payload.programming_mode is not None:
        mode = str(payload.programming_mode or "").strip().lower()
        if mode not in {"sequential", "shuffle"}:
            raise HTTPException(status_code=400, detail="programming_mode must be sequential or shuffle")
        set_station_meta(settings, cid, programming_mode=mode)
        notes.append("Plays in order." if mode == "sequential" else "Plays shuffled.")
    if payload.youth_safe is not None:
        set_station_meta(settings, cid, youth_safe=bool(payload.youth_safe))
        notes.append("Youth-safe on." if payload.youth_safe else "Youth-safe off.")
    if payload.collection_id is not None:
        new_collection = str(payload.collection_id or "").strip()
        if not new_collection:
            raise HTTPException(status_code=400, detail="Choose a list or collection")
        rating_keys: List[str] = []
        hints: List[str] = []
        try:
            from projectionist.live_channels.publish import (
                _FULL_RUN_FILL_CAP,
                plex_collection_children,
            )

            for row in plex_collection_children(settings, new_collection, limit=_FULL_RUN_FILL_CAP) or []:
                if row.get("rating_key"):
                    rating_keys.append(str(row["rating_key"]))
                if row.get("title"):
                    hints.append(str(row["title"]))
        except Exception:  # noqa: BLE001
            rating_keys, hints = [], []
        # A Projectionist list resolves by id at refill; a Plex collection by its children.
        set_station_meta(
            settings,
            cid,
            source="collection",
            collection_id=new_collection,
            collection_title=str(payload.collection_title or "").strip(),
            item_rating_keys=rating_keys,
            item_hints=hints,
        )
        notes.append("Source changed.")
    if payload.llm_fill is not None or payload.llm_fill_intent is not None:
        set_station_meta(
            settings,
            cid,
            llm_fill=payload.llm_fill,
            llm_fill_intent=payload.llm_fill_intent,
        )
        if payload.llm_fill:
            notes.append("Curator LLM fill on — set intent in Chat, then publish.")
        elif payload.llm_fill is False:
            notes.append("Curator LLM fill off — heuristic craft applies.")
    notes.append("Refill to apply filters and scope to the lineup.")
    subtitles_enabled = None
    if payload.subtitles_enabled is not None:
        subtitles_enabled = bool(payload.subtitles_enabled)
        set_station_meta(settings, cid, subtitles_enabled=subtitles_enabled)
    channel_name = ""
    # Verify channel exists on Tunarr when reachable; push name / captions when set.
    try:
        client = tunarr_client_from_settings(settings)
        found = any(
            str(ch.get("id") or ch.get("uuid") or "") == cid
            for ch in client.list_channels()
            if isinstance(ch, Mapping)
        )
        if not found:
            raise HTTPException(status_code=404, detail="Channel not found")
        if payload.number is not None:
            number = int(payload.number or 0)
            if not 1 <= number <= 9999:
                raise HTTPException(status_code=400, detail="Channel number must be 1–9999")
            taken = any(
                int(ch.get("number") or 0) == number
                and str(ch.get("id") or ch.get("uuid") or "") != cid
                for ch in client.list_channels()
                if isinstance(ch, Mapping)
            )
            if taken:
                raise HTTPException(status_code=409, detail=f"Channel {number} is already in use")
            client.update_channel(cid, {"number": number})
            notes.insert(0, f"Now on channel {number}.")
        if rename_to:
            renamed = apply_channel_name(client, cid, name=rename_to)
            channel_name = str(renamed.get("name") or rename_to)
            notes.insert(0, f"Station renamed to “{channel_name}”.")
        if subtitles_enabled is not None:
            apply_channel_subtitles_enabled(client, cid, enabled=subtitles_enabled)
            notes.append(
                "Show captions when the station has them."
                if subtitles_enabled
                else "Station captions off — Live encode won’t carry subtitle tracks."
            )
        if not channel_name:
            try:
                channel_name = str(
                    (client.get_channel(cid) or {}).get("name") or ""
                ).strip()
            except Exception:  # noqa: BLE001
                channel_name = ""
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not update the channel"),
        ) from error

    tunarr = asdict(settings.tunarr)
    save_settings(DATA_DIR, Settings.from_mapping({**asdict(settings), "tunarr": tunarr}))
    craft = station_craft_snapshot(settings, cid)
    return {
        "ok": True,
        "channel_id": cid,
        "name": channel_name or rename_to,
        "media_scope": resolve_media_scope(settings, channel_id=cid),
        "subtitles_enabled": resolve_subtitles_enabled(settings, channel_id=cid),
        "motif": craft.get("motif") or "",
        "cluster_tag": craft.get("cluster_tag") or "",
        "craft_filters": dict(craft.get("craft_filters") or {}),
        "source": craft.get("source") or "",
        "queue_pad": dict(craft.get("queue_pad") or {}),
        "llm_fill": bool(craft.get("llm_fill")),
        "llm_fill_intent": str(craft.get("llm_fill_intent") or ""),
        "programming_mode": str(craft.get("programming_mode") or ""),
        "collection_id": str(craft.get("collection_id") or ""),
        "youth_safe": bool(craft.get("youth_safe")),
        "refill_required": True,
        "message": " ".join(notes),
    }


@router.get("/api/admin/live-channels/continuity/status")
def live_channels_continuity_status_endpoint(
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner progress poll for Repair continuity / Rescan filler."""
    del user
    from projectionist.live_channels.continuity_progress import (
        build_continuity_job_status,
    )

    return build_continuity_job_status()


@router.post("/api/admin/live-channels/continuity/repair")
def live_channels_continuity_repair_endpoint(
    payload: Optional[LiveChannelsContinuityPayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Start rescan + continuity repair as a background job (confirm-gated).

    Remount / force-scan / attach / refill / warm often exceeds reverse-proxy
    timeouts when run synchronously. The owner UI polls
    ``GET …/continuity/status`` for stage progress.

    Pass ``sync=true`` in the JSON body only for tests / diagnostics.
    """
    del user
    body = payload or LiveChannelsContinuityPayload()
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Continuity repair requires confirm=true",
        )
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.continuity_progress import (
        ContinuityRepairError,
        execute_continuity_repair,
        make_phase_callback,
        progress_store,
        start_continuity_repair_job,
    )

    mode = "rescan" if body.rescan and not body.repair else "repair"
    if body.rescan and body.repair:
        mode = "repair"

    # Optional sync path for unit tests / curl diagnostics.
    sync = bool(getattr(body, "sync", False))
    if sync:
        _raise_if_live_job_busy()
        store = progress_store()
        if not store.begin(mode=mode):
            raise HTTPException(
                status_code=409,
                detail="Continuity repair already running.",
            )
        on_phase = make_phase_callback(store)
        try:
            result = execute_continuity_repair(
                settings,
                data_dir=DATA_DIR,
                rescan=bool(body.rescan),
                repair=bool(body.repair),
                refill_lineups=bool(body.refill_lineups),
                on_phase=on_phase,
                save_settings_fn=save_settings,
            )
        except ContinuityRepairError as error:
            store.set_error(error.message)
            raise HTTPException(status_code=error.status_code, detail=error.message) from error
        except Exception as error:  # noqa: BLE001 — clear busy; avoid stuck 409
            store.set_error(str(error)[:400] or "Continuity repair failed.")
            raise HTTPException(
                status_code=500,
                detail=_safe_error_detail(error, "Continuity repair failed"),
            ) from error
        store.set_done(str(result.get("message") or "Continuity update finished."), result=result)
        return {**result, "accepted": True, "async": False}

    settings_snapshot = Settings.from_mapping(asdict(settings))

    def _runner() -> None:
        store = progress_store()
        on_phase = make_phase_callback(store)
        try:
            result = execute_continuity_repair(
                settings_snapshot,
                data_dir=DATA_DIR,
                rescan=bool(body.rescan),
                repair=bool(body.repair),
                refill_lineups=bool(body.refill_lineups),
                on_phase=on_phase,
                save_settings_fn=save_settings,
            )
        except ContinuityRepairError as error:
            store.set_error(error.message)
            return
        store.set_done(
            str(result.get("message") or "Continuity update finished."),
            result=result,
        )

    accepted = start_continuity_repair_job(_runner, mode=mode)
    if not accepted.get("accepted"):
        raise HTTPException(
            status_code=409,
            detail=str(accepted.get("message") or "Continuity repair already running."),
        )
    return {
        "ok": True,
        "accepted": True,
        "async": True,
        "busy": True,
        "phase": accepted.get("phase"),
        "percent": accepted.get("percent"),
        "message": accepted.get("message")
        or "Continuity repair started — progress updates below.",
        "mode": mode,
    }


@router.delete("/api/admin/live-channels/channels/{channel_id}")
def live_channels_delete_channel_endpoint(
    channel_id: str,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Delete a Tunarr station (owner manage path)."""
    del user
    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    from projectionist.live_channels.publish import (
        delete_published_channel,
        tunarr_client_from_settings,
    )

    try:
        client = tunarr_client_from_settings(settings)
        return delete_published_channel(client, channel_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not delete channel"),
        ) from error


@router.get("/api/admin/live-channels/plex-attach")
def live_channels_plex_attach_endpoint(
    request: Request,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Plex Live TV attach checklist — add Tunarr as an *additional* tuner."""
    del user
    from projectionist.live_channels.plex_attach import (
        build_plex_attach,
        probe_existing_plex_livetv,
        probe_tuner_discovery,
    )

    settings = _settings()
    api_url = str(settings.tunarr.url or "")
    discovery = probe_tuner_discovery(api_url)
    existing = probe_existing_plex_livetv(settings)
    forwarded = str(request.headers.get("x-forwarded-host") or "").strip()
    request_host = forwarded or str(request.headers.get("host") or "").strip()
    attach = build_plex_attach(
        settings,
        request_host=request_host,
        discovery_ok=bool(discovery.get("ok")) if discovery else None,
        existing_livetv=existing,
        discovery_base_url=api_url,
    )
    attach["discovery"] = {
        "ok": discovery.get("ok"),
        "message": discovery.get("message") or "",
        "probed_base": api_url,
    }
    return attach


def _persist_plex_guide_attach(settings: Settings, result: Dict[str, Any]) -> None:
    tunarr = asdict(settings.tunarr)
    tunarr["last_guide_attach_at"] = datetime.now(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    tunarr["last_guide_attach_ok"] = bool(result.get("ok"))
    tunarr["last_guide_attach_message"] = str(
        result.get("message") or result.get("error") or ""
    )[:240]
    tunarr["last_guide_attach_dvr_key"] = str(result.get("dvr_key") or "")
    tunarr["last_plex_mapped"] = int(result.get("mapped") or 0)
    tunarr["last_plex_expected"] = int(result.get("expected") or 0)
    tunarr["last_plex_sync_ok"] = bool(result.get("ok"))
    tunarr["last_plex_sync_message"] = tunarr["last_guide_attach_message"]
    save_settings(
        DATA_DIR,
        Settings.from_mapping({**asdict(settings), "tunarr": tunarr}),
    )


@router.post("/api/admin/live-channels/plex-attach-guide")
def live_channels_plex_attach_guide_endpoint(
    request: Request,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Refresh Plex map — Attach path, never DELETE the Tunarr XMLTV DVR."""
    del user
    from projectionist.live_channels.job import (
        KIND_PLEX_REFRESH,
        begin_owned_job,
        live_job_busy_detail,
        owned_store,
    )
    from projectionist.live_channels.plex_attach import attach_tunarr_xmltv_to_plex
    from projectionist.live_channels.publish import (
        prepare_channels_for_playback,
        resolve_channel_icon_url,
        tunarr_client_from_settings,
    )

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    if not begin_owned_job(KIND_PLEX_REFRESH):
        raise HTTPException(status_code=409, detail=live_job_busy_detail())
    store = owned_store()
    forwarded = str(request.headers.get("x-forwarded-host") or "").strip()
    request_host = forwarded or str(request.headers.get("host") or "").strip()
    prepare: Dict[str, Any] = {"ok": False, "skipped": True}
    try:
        store.set_phase("preparing", "Preparing stations…")
        prepare = prepare_channels_for_playback(
            tunarr_client_from_settings(settings),
            settings=settings,
            icon_url=resolve_channel_icon_url(settings),
        )
    except Exception:  # noqa: BLE001 — attach can still proceed
        prepare = {"ok": False, "skipped": True}
    try:
        result = attach_tunarr_xmltv_to_plex(
            settings, request_host=request_host, on_phase=store.set_phase
        )
        result["labels"] = prepare.get("labels") or {}
        result["prepare"] = prepare
        _persist_plex_guide_attach(settings, result)
    except Exception as error:  # noqa: BLE001 — must clear owned-job busy
        store.set_error(str(error)[:400] or "Could not refresh the Plex map")
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not refresh the Plex map"),
        ) from error
    if not result.get("ok"):
        detail = str(
            result.get("error")
            or result.get("message")
            or "Could not refresh the Plex map"
        )
        mapped = result.get("mapped")
        expected = result.get("expected")
        if expected and mapped is not None:
            detail = f"{detail} (Mapped {mapped}/{expected})"
        store.set_error(detail)
        raise HTTPException(status_code=400, detail=detail)
    store.set_done(str(result.get("message") or "Plex map refreshed."), result=result)
    return result


@router.post("/api/admin/live-channels/plex-repair")
def live_channels_plex_repair_endpoint(
    request: Request,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Rebuild tuner in Plex — the only path that DELETEs the Tunarr XMLTV DVR."""
    del user
    from projectionist.live_channels.job import (
        KIND_PLEX_REBUILD,
        begin_owned_job,
        live_job_busy_detail,
        owned_store,
    )
    from projectionist.live_channels.plex_attach import repair_plex_tunarr_livetv
    from projectionist.live_channels.publish import (
        prepare_channels_for_playback,
        resolve_channel_icon_url,
        tunarr_client_from_settings,
    )

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    if not begin_owned_job(KIND_PLEX_REBUILD):
        raise HTTPException(status_code=409, detail=live_job_busy_detail())
    store = owned_store()
    forwarded = str(request.headers.get("x-forwarded-host") or "").strip()
    request_host = forwarded or str(request.headers.get("host") or "").strip()
    try:
        store.set_phase("preparing", "Preparing stations…")
        prepare_channels_for_playback(
            tunarr_client_from_settings(settings),
            settings=settings,
            icon_url=resolve_channel_icon_url(settings),
        )
    except Exception:  # noqa: BLE001
        pass
    try:
        result = repair_plex_tunarr_livetv(
            settings, request_host=request_host, on_phase=store.set_phase
        )
        _persist_plex_guide_attach(settings, result)
    except Exception as error:  # noqa: BLE001 — must clear owned-job busy
        store.set_error(str(error)[:400] or "Could not rebuild the Plex tuner")
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not rebuild the Plex tuner"),
        ) from error
    if not result.get("ok"):
        detail = str(
            result.get("error")
            or result.get("message")
            or "Could not rebuild the Plex tuner"
        )
        mapped = result.get("mapped")
        expected = result.get("expected")
        if expected and mapped is not None:
            detail = f"{detail} (Mapped {mapped}/{expected})"
        store.set_error(detail)
        raise HTTPException(status_code=400, detail=detail)
    store.set_done(str(result.get("message") or "Plex tuner rebuilt."), result=result)
    return result


@router.post("/api/admin/live-channels/prepare-playback")
def live_channels_prepare_playback_endpoint(
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Start-over deep playheads + warm HLS/MPEG-TS so Plex Live TV can tune."""
    del user
    from projectionist.live_channels.publish import (
        prepare_channels_for_playback,
        resolve_channel_icon_url,
        tunarr_client_from_settings,
    )

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    try:
        client = tunarr_client_from_settings(settings)
        result = prepare_channels_for_playback(
            client,
            settings=settings,
            icon_url=resolve_channel_icon_url(settings),
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=502,
            detail=_safe_error_detail(error, "Could not prepare Live Channels playback"),
        ) from error
    result["scheduler"] = get_stream_warm_scheduler().last_status()
    return result


@router.get("/api/admin/live-channels/tunarr-logs")
def live_channels_tunarr_logs_endpoint(
    lines: int = 200,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Recent Tunarr / broadcast-engine logs for the Admin Live Channels panel."""
    del user
    from projectionist.live_channels.logs import fetch_tunarr_logs

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    return fetch_tunarr_logs(settings, lines=lines)


@router.get("/api/live-channels/on-now")
def live_channels_on_now_endpoint(
    sources: Optional[str] = None,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Household-readable guide snapshot (channel name + now/next). Empty-safe.

    Owners and members may call this. Youth accounts filter rated titles via the
    existing rating gate when Tunarr programs carry content ratings. Dual-watch
    CTA: Projectionist /live primary, Plex Live TV secondary.
    """
    from projectionist.live_channels.guide_cache import get_on_now_snapshot
    from projectionist.live_channels.nudges import maybe_deliver_live_channels_ready_nudge
    from projectionist.youth.rating_gate import resolve_youth_max_rating, youth_gate_active

    settings = _settings()
    youth_ceiling = None
    if youth_gate_active(user):
        youth_ceiling = resolve_youth_max_rating(settings)
    # SWR: last good snapshot paints immediately; Tunarr is only asked in the background.
    from projectionist.library.cached_art import serialize_live_guide

    snapshot = serialize_live_guide(
        get_on_now_snapshot(settings, youth_max_rating=youth_ceiling, db=_db()),
        _db(),
        settings,
    )
    snapshot = _blend_sources(
        snapshot, settings, user, sources=sources, youth_ceiling=youth_ceiling, include_programs=False
    )
    # Soft, deduped ready nudge for opt-in members (never blocks the response).
    try:
        maybe_deliver_live_channels_ready_nudge(
            _db(),
            settings,
            ready=bool(snapshot.get("ready")),
            channel_count=int(snapshot.get("count") or 0),
        )
    except Exception:  # noqa: BLE001
        logger.debug("Live Channels ready nudge skipped", exc_info=True)
    return snapshot


@router.get("/api/live-channels/guide")
def live_channels_guide_endpoint(
    hours: float = 6.0,
    sources: Optional[str] = None,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Wider channel × time guide for the Projectionist `/live` EPG (1–12 hours).

    Stale-while-revalidate: the last good guide (including the copy kept across
    a restart) is served immediately and Tunarr is refreshed in the background.
    A true cold start returns ``warming: true`` without waiting on Tunarr.
    """
    from projectionist.live_channels.guide_cache import get_guide_snapshot
    from projectionist.youth.rating_gate import resolve_youth_max_rating, youth_gate_active

    settings = _settings()
    youth_ceiling = None
    if youth_gate_active(user):
        youth_ceiling = resolve_youth_max_rating(settings)
    from projectionist.library.cached_art import serialize_live_guide

    snapshot = serialize_live_guide(
        get_guide_snapshot(
            settings,
            youth_max_rating=youth_ceiling,
            hours=hours,
            db=_db(),
        ),
        _db(),
        settings,
    )
    return _blend_sources(
        snapshot,
        settings,
        user,
        sources=sources,
        youth_ceiling=youth_ceiling,
        include_programs=True,
        hours=float(snapshot.get("hours") or hours or 6.0),
    )


def _blend_sources(
    snapshot: Dict[str, Any],
    settings: Settings,
    user,
    *,
    sources: Optional[str],
    youth_ceiling: Optional[str],
    include_programs: bool,
    hours: float = 3.0,
) -> Dict[str, Any]:
    """Merge antenna rows into a station snapshot (LiveSource facade, blended guide).

    Every row gains ``number_display``, ``sort_key``, ``source`` and ``affiliate``.
    With Antenna off, or no antenna channels, the station rows keep today's order.
    ``?sources=`` limits the rows to the named sources.
    """
    from projectionist.live_ota.antenna import youth_blocked
    from projectionist.live_ota.guide import (
        SOURCE_OTA,
        SOURCE_PROJECTIONIST,
        antenna_rows,
        merge_rows,
        parse_sources,
    )

    if not isinstance(snapshot, dict):
        return snapshot
    wanted = parse_sources(sources)
    stations = list(snapshot.get("channels") or [])
    hidden = hidden_channel_ids(settings, user)
    if hidden:
        # Live Studio channels the owner didn't choose this member for.
        stations = [row for row in stations if str(row.get("id")) not in hidden]
    if wanted is not None and SOURCE_PROJECTIONIST not in wanted:
        stations = []
    ota_rows: List[Dict[str, Any]] = []
    if settings.features.live_ota_enabled and (wanted is None or SOURCE_OTA in wanted):
        try:
            ota_rows = antenna_rows(
                _db(),
                window_seconds=int(max(1.0, min(hours, 12.0)) * 3600),
                include_programs=include_programs,
                youth_max_rating=youth_ceiling,
                youth_unrated_blocked=youth_blocked(user, settings),
            )
        except Exception:  # noqa: BLE001 - a broken antenna lineup never hides the stations
            logger.exception("Live Antenna guide rows failed")
            ota_rows = []
    out = dict(snapshot)
    out["channels"] = merge_rows(stations, ota_rows, order=settings.live_ota.guide_order)
    out["count"] = len(out["channels"])
    projectionist_warming = (
        bool(snapshot.get("warming"))
        and not stations
        and bool(settings.features.live_channels_enabled)
        and (wanted is None or SOURCE_PROJECTIONIST in wanted)
    )
    out["projectionist_warming"] = projectionist_warming
    present = []
    if stations or (wanted is None and snapshot.get("enabled") and not projectionist_warming):
        present.append(SOURCE_PROJECTIONIST)
    if ota_rows:
        present.append(SOURCE_OTA)
        out["enabled"] = True
        out["ready"] = True
    if projectionist_warming:
        out["warming"] = True
    out["sources"] = present
    return out


def _visible_count(snap: Mapping[str, Any], hidden: set) -> int:
    if not hidden:
        return int(snap.get("count") or 0)
    return len([c for c in snap.get("channels") or [] if str(c.get("id")) not in hidden])


def _refuse_hidden_channel(settings: Settings, user, channel_id: str) -> None:
    """A Live Studio channel this member can't watch answers like a channel that isn't there."""
    if str(channel_id) in hidden_channel_ids(settings, user):
        raise HTTPException(status_code=404, detail="That channel is not in the lineup.")


@router.get("/api/live/sources")
def live_sources_endpoint(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Which Live sources this household has, for the guide filter and its counts.

    Antenna appears only when the flag is on and at least one channel is enabled.
    """
    from projectionist.live_channels.guide_cache import get_on_now_snapshot
    from projectionist.live_ota import store as ota_store
    from projectionist.live_ota.antenna import youth_blocked

    settings = _settings()
    out: List[Dict[str, Any]] = []
    if settings.features.live_channels_enabled:
        snap = get_on_now_snapshot(settings, youth_max_rating=None, db=_db())
        out.append(
            {
                "id": "projectionist",
                "label": "Projectionist",
                "icon": "live_tv",
                "ready": bool(snap.get("ready")),
                "channel_count": _visible_count(snap, hidden_channel_ids(settings, user)),
            }
        )
    if settings.features.live_ota_enabled and not youth_blocked(user, settings):
        count = len(ota_store.list_channels(_db(), viewer=True))
        if count:
            out.append(
                {
                    "id": "ota",
                    "label": "Antenna",
                    "icon": "settings_input_antenna",
                    "ready": True,
                    "channel_count": count,
                }
            )
    return {"sources": out}


@router.get("/api/live-channels/channels/{channel_id}/subtitles")
def live_channels_channel_subtitles_endpoint(
    channel_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Richer `/live` CC metadata for the now-playing airing (Plex tracks when mapped)."""
    from projectionist.live_channels.guide import build_on_now_snapshot
    from projectionist.library.subtitles import live_subtitles_payload
    from projectionist.youth.rating_gate import resolve_youth_max_rating, youth_gate_active

    settings = _settings()
    cid = str(channel_id or "").strip()
    from projectionist.live_ota import is_ota_channel_id

    if is_ota_channel_id(cid):
        if not settings.features.live_ota_enabled:
            raise HTTPException(status_code=404, detail="That channel is not in the lineup.")
        # Broadcast captions ride in the video (CEA-608/708 in H.264 SEI); no sidecar files.
        return {"channel_id": cid, "embedded_cea608": True, "tracks": []}
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    if not cid:
        raise HTTPException(status_code=400, detail="channel_id is required")
    _refuse_hidden_channel(settings, user, cid)
    youth_ceiling = None
    if youth_gate_active(user):
        youth_ceiling = resolve_youth_max_rating(settings)
    # Read the schedule, like tune does. A saved on-now list can name the programme
    # that just ended, and its captions would play over the next one.
    snap = build_on_now_snapshot(settings, youth_max_rating=youth_ceiling)
    channel = next(
        (c for c in snap.get("channels") or [] if str(c.get("id")) == cid),
        None,
    )
    now = channel.get("now") if isinstance(channel, Mapping) else None
    # proxy_url is our /api/library/.../file (decorate_subtitle_row). Never
    # re-attach a raw Plex stream key — overlay/PGS sidecars 404 there.
    return live_subtitles_payload(settings, channel_id=cid, now_program=now, db=_db())


@router.post("/api/live-channels/channels/{channel_id}/subtitles/download")
def live_channels_channel_subtitles_download_endpoint(
    channel_id: str,
    payload: LiveChannelsDownloadSubtitlesPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Cache the household file for the now-playing title (same helper as Play).

    Falls back to asking Plex only when ``confirm`` is set. Flex and filler never fetch.
    """
    from projectionist.live_channels.guide import build_on_now_snapshot
    from projectionist.library.subtitles import fetch_household_subtitles
    from projectionist.youth.rating_gate import resolve_youth_max_rating, youth_gate_active

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    cid = str(channel_id or "").strip()
    if not cid:
        raise HTTPException(status_code=400, detail="channel_id is required")
    _refuse_hidden_channel(settings, user, cid)
    youth_ceiling = None
    if youth_gate_active(user):
        youth_ceiling = resolve_youth_max_rating(settings)
    snap = build_on_now_snapshot(settings, youth_max_rating=youth_ceiling)
    channel = next(
        (c for c in snap.get("channels") or [] if str(c.get("id")) == cid),
        None,
    )
    now = channel.get("now") if isinstance(channel, Mapping) else None
    if isinstance(now, Mapping) and now.get("is_flex"):
        return {
            "ok": False,
            "downloaded": False,
            "message": "Nothing to caption between programs.",
            "reason": "flex",
        }
    rating_key = str((now or {}).get("plex_rating_key") or "").strip()
    if not rating_key:
        return {
            "ok": False,
            "downloaded": False,
            "message": "This airing isn’t mapped to a Plex library title, so Projectionist can’t find subtitles for it.",
            "reason": "no_plex_mapping",
        }
    prefer_sdh = bool(getattr(user, "is_youth", False))
    return fetch_household_subtitles(
        settings,
        rating_key,
        db=_db(),
        language=str(payload.language or ""),
        prefer_sdh=prefer_sdh,
        ask_plex=bool(payload.confirm),
    )


class LiveChannelsTunePayload(BaseModel):
    channel_id: str = ""
    # Antenna only: high | medium | low. Omitted → by home/away.
    quality: Optional[str] = None


def _tune_antenna(settings: Settings, user, channel_id: str, *, request: Request, quality: Optional[str]) -> Dict[str, Any]:
    """Antenna channels: the stream hub, never a library Play session."""
    from projectionist.live_ota.antenna import tune_antenna
    from projectionist.live_ota.hub import HubError
    from projectionist.web.rate_limit import client_ip

    if not settings.features.live_ota_enabled:
        raise HTTPException(status_code=404, detail="That channel is not in the lineup.")
    try:
        return tune_antenna(
            _db(),
            settings,
            user,
            channel_id,
            client_ip=client_ip(request),
            quality=quality,
            data_dir=DATA_DIR,
        )
    except HubError as error:
        from projectionist.live_ota.hub import peek_hub

        hub = peek_hub()
        watching = hub.watching_counts() if hub is not None and error.on_now else {}
        raise HTTPException(
            status_code=error.status_code,
            detail={
                "code": error.code,
                "message": error.message,
                "on_now": error.on_now,
                "watching": {cid: watching.get(cid, 0) for cid in error.on_now},
            },
        ) from error


@router.post("/api/live-channels/tune")
def live_channels_tune_endpoint(
    payload: LiveChannelsTunePayload,
    request: Request,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Warm a station for Projectionist `/live` at the live edge (no start-over).

    Channel leave→rejoin must not shift ``startTime`` / force-align into flex.
    Background start-over after surfing away was landing Continuity filler while
    the OSD still showed the mid-episode guide slot.
    """
    from projectionist.live_channels.guide import (
        build_on_now_snapshot,
        youth_allows_channel_now,
    )
    from projectionist.youth.rating_gate import resolve_youth_max_rating, youth_gate_active

    settings = _settings()
    channel_id = str(payload.channel_id or "").strip()
    from projectionist.live_channels.sources import source_for_channel

    if source_for_channel(channel_id) == "ota":
        return _tune_antenna(settings, user, channel_id, request=request, quality=payload.quality)
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    if not channel_id:
        raise HTTPException(status_code=400, detail="channel_id is required")
    _refuse_hidden_channel(settings, user, channel_id)

    youth_ceiling = None
    if youth_gate_active(user):
        youth_ceiling = resolve_youth_max_rating(settings)
        snap = build_on_now_snapshot(settings, youth_max_rating=None)
        target = next(
            (c for c in snap.get("channels") or [] if str(c.get("id")) == channel_id),
            None,
        )
        if target and not youth_allows_channel_now(target, max_rating=youth_ceiling or ""):
            raise HTTPException(
                status_code=403,
                detail="This channel’s current program is above your youth rating limit.",
            )

    from projectionist.library.playback import PlaybackError
    from projectionist.live_channels.native_schedule import play_source_for_channel

    try:
        native_source = play_source_for_channel(
            _db(),
            settings,
            user,
            channel_id,
        )
    except PlaybackError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    if native_source is None:
        raise HTTPException(
            status_code=404,
            detail="That channel is not in the lineup.",
        )
    from projectionist.web.path_tokens import live_token_url

    if isinstance(native_source, dict):
        native_source = dict(native_source)
        if not native_source.get("token_stream_url"):
            stream = str(native_source.get("stream_url") or "")
            if "/api/live-channels/stream/" in stream or not native_source.get("session_id"):
                native_source["token_stream_url"] = live_token_url(channel_id)
    return native_source


@router.get("/api/live-channels/stream/{channel_id}/index.m3u8")
@router.get("/api/live-channels/stream/{channel_id}/master.m3u8")
def live_channels_stream_master(
    channel_id: str,
    user=Depends(get_current_user_dep),
) -> Response:
    """Auth’d HLS master playlist proxy (session required; no Tunarr LAN leak)."""
    return _live_channels_stream_response(channel_id, "index.m3u8", user=user)


@router.get("/api/live-channels/stream/{channel_id}/t/{token}/{path:path}")
def live_channels_stream_token_path(channel_id: str, token: str, path: str) -> Response:
    """HLS under a channel. The path token is the credential."""
    from projectionist.web.path_tokens import token_matches

    if not token_matches("live", str(channel_id or "").strip(), token):
        raise HTTPException(status_code=404, detail="Not Found")
    from projectionist.library.playback import token_media_path_allowed

    if path and not token_media_path_allowed(path):
        raise HTTPException(status_code=404, detail="Not Found")
    return _live_channels_stream_response(channel_id, path, user=None)


@router.get("/api/live-channels/stream/{channel_id}/{path:path}")
def live_channels_stream_path(
    channel_id: str,
    path: str,
    user=Depends(get_current_user_dep),
) -> Response:
    """Auth’d HLS media playlist / segment proxy under a channel."""
    return _live_channels_stream_response(channel_id, path, user=user)


def _live_channels_stream_response(
    channel_id: str,
    relative_path: str,
    *,
    user,
) -> Response:
    from projectionist.live_channels.guide import (
        build_on_now_snapshot,
        youth_allows_channel_now,
    )
    from projectionist.youth.rating_gate import resolve_youth_max_rating, youth_gate_active

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    cid = str(channel_id or "").strip()
    if not cid:
        raise HTTPException(status_code=400, detail="channel_id is required")
    if user is not None:
        _refuse_hidden_channel(settings, user, cid)

    if user is not None and youth_gate_active(user):
        ceiling = resolve_youth_max_rating(settings)
        # Only gate the master/media playlist entry — segment fetches reuse the same
        # session after the viewer passed the program check.
        if str(relative_path or "").endswith(".m3u8"):
            snap = build_on_now_snapshot(settings, youth_max_rating=None)
            target = next(
                (c for c in snap.get("channels") or [] if str(c.get("id")) == cid),
                None,
            )
            if target and not youth_allows_channel_now(target, max_rating=ceiling or ""):
                raise HTTPException(
                    status_code=403,
                    detail="This channel’s current program is above your youth rating limit.",
                )

    from projectionist.live_channels.native_schedule import schedule_has_channels

    if schedule_has_channels(settings):
        raise HTTPException(
            status_code=404,
            detail="This channel plays from a library Play session. Tune the channel again.",
        )

    raise HTTPException(
        status_code=404,
        detail="This channel plays from a library Play session. Tune the channel again.",
    )



def register_live_channels_routes(
    app,
    *,
    settings_factory: Callable[[], Settings],
    db_factory: Callable[[], Any],
    safe_error_detail: Callable[..., str],
    data_dir,
) -> None:
    """Attach Live Channels routes to the FastAPI app."""
    global _settings_factory, _db_factory, _safe_error_detail_fn, DATA_DIR
    _settings_factory = settings_factory
    _db_factory = db_factory
    _safe_error_detail_fn = safe_error_detail
    DATA_DIR = data_dir
    app.include_router(router)
