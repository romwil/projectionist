"""FastAPI application for CuratorX."""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
import asyncio
from typing import Any, Dict, List, Literal, Mapping, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from starlette.middleware.gzip import GZipMiddleware

from projectionist import __version__, authz
from projectionist.agent.providers import LLMProviderError
from projectionist.agent.tools import (
    check_radarr_already_exists,
    check_sonarr_already_exists,
    execute_confirmed_action,
    mark_in_radarr,
    mark_in_sonarr,
    resolve_radarr_search_for_movie,
)
from projectionist.config_store import (
    ANTHROPIC_MODEL_OPTIONS,
    LLM_MODEL_DEFAULTS,
    LLM_PROVIDER_DEFAULTS,
    Settings,
    SettingsCorruptError,
    load_dotenv_file,
    load_merged_settings,
    normalize_path_settings,
    normalize_settings_llm,
    plex_configuration_error,
    radarr_add_configuration_error,
    resolve_llm_model,
    resolve_plex_section,
    resolve_radarr_root_folder,
    resolve_sonarr_root_folder,
    save_settings,
    secret_field_sources,
    sonarr_add_configuration_error,
    seerr_configuration_error,
    plex_collections_configuration_error,
    uses_seerr_request_path,
    validate_arr_root_folder,
)
from projectionist.connectors.arr_errors import ArrTitleExistsError
from projectionist.connectors.plex import PlexClient, cached_machine_identifier
from projectionist.connectors.plex_collections import list_collections as list_plex_collections
from projectionist.connectors.radarr import RadarrClient
from projectionist.connectors.seerr import SeerrClient
from projectionist.connectors.sonarr import SonarrClient
from projectionist.connectors.tmdb import TMDBClient
from projectionist.library.db import DEFAULT_LENS_ID, InviteConflict
from projectionist.memory import MemoryAccessError, UserMemoryService
from projectionist.library.facets import ensure_library_facet_index
from projectionist.library.feeds import neighbors_payload
from projectionist.library.query import (
    filters_from_mapping,
    query_library,
)
from projectionist.library.relations import list_relations_for_item, walk_relations
from projectionist.library.search import row_to_title_card
from projectionist.library.titles import get_title_detail
from projectionist.watch_tracker.api import register_watch_tracker_routes
from projectionist.watch_tracker.live_sessions import LiveSessionPoller
from projectionist.web.server_pictures import ServerPictures
from projectionist.web.playback_prefs import PlaybackPrefsPayload
from projectionist.models.schemas import (
    ActionConfirmRequest,
    ActiveLensPayload,
    CuratedList,
    CuratedListCollectionResponse,
    CuratedListCreate,
    CuratedListItem,
    CuratedListItemCreate,
    CuratedListItemUpdate,
    CuratedListUpdate,
    CourseProgressUpdate,
    Lens,
    LensCreate,
    LensUpdate,
    MediaIssue,
    MediaIssueCreate,
    MediaIssueUpdate,
    PersonaMetrics,
    PersonaMetricsUpdate,
    PersonaPresetSummary,
    PersonaPreviewResponse,
    PersonaTemplate,
    PersonaTemplateCreate,
    PersonaTemplateUpdate,
    PersonaUiCopy,
    PreferenceSignal,
    RatingPrompt,
    SystemConfigUpdate,
    TasteClusterPatch,
    UserReview,
    UserReviewCreate,
    WatchlistCreate,
    WatchlistListResponse,
    WatchlistPin,
    WatchlistSyncRequest,
    WatchlistSyncSettingsUpdate,
)
from projectionist.persona import (
    build_assembled_persona_prompt,
    build_rendered_behavioral_prompt,
    derive_persona_mode,
    get_preset,
    list_presets,
    persona_row_to_dict,
)
from projectionist.persona.presets import persona_ui_for, typing_phrases_for
from projectionist.preferences.store import remember_preference
from projectionist.reviews.store import (
    dismiss_prompt,
    get_reviews,
    list_pending_prompts,
    list_titles_to_rate,
    mark_prompts_surfaced,
    save_review,
)
from projectionist.reviews.plex_sync import sync_review_rating_to_plex
from projectionist.web.auth import (
    SETTINGS_CORRUPT_DETAIL,
    _hash_password,
    _verify_password,
    authenticate_local_user,
    authenticate_plex_user,
    available_auth_methods,
    sign_in_public,
    bootstrap_owner,
    clear_pin_nonce_cookie,
    clear_session_cookie,
    get_current_user_dep,
    handle_oidc_callback,
    link_plex_identity,
    MultiUserApiAuthMiddleware,
    multi_user_api_auth_middleware,
    peek_plex_pin_authorized,
    poll_plex_pin_login,
    register_local_user,
    require_role,
    set_session_cookie,
    start_oidc_authorize,
    start_plex_pin_login,
    sync_user_seerr_from_token,
    try_get_current_user,
)
from projectionist.web.rate_limit import enforce_rate_limit
from projectionist.live_channels.stream_warm import get_stream_warm_scheduler
from projectionist.web.jobs import get_job_manager, get_sync_scheduler
from projectionist.scheduler import IdleScheduler
from projectionist.scheduler.tasks import register_all as register_scheduler_tasks
from projectionist.web.session_tokens import (
    DEFAULT_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    ensure_session_secret,
    has_usable_session_secret,
)
from projectionist.web.library_privacy import sanitize_library_payload
from projectionist.web.webhooks import register_webhook_routes
from projectionist.web.augmentation_routes import register_augmentation_routes
from projectionist.web.knowledge_ops_routes import register_knowledge_ops_routes
from projectionist.web.email_preview_routes import register_email_preview_routes
from projectionist.web.lists_routes import register_lists_routes
from projectionist.web.notification_prefs_routes import register_notification_prefs_routes
from projectionist.web.push_routes import register_push_routes
from projectionist.web.youth_ask_routes import register_youth_ask_routes
from projectionist.web.held_request_routes import register_held_request_routes
from projectionist.web.curator_ledger_routes import register_curator_ledger_routes
from projectionist.web.household_messages_routes import register_household_message_routes
from projectionist.web.weekly_letter_routes import register_weekly_letter_routes
from projectionist.web.mail_unsubscribe_routes import register_mail_unsubscribe_routes
from projectionist.web.holidays_routes import register_holidays_routes
from projectionist.web.live_channels_routes import register_live_channels_routes
from projectionist.web.live_ota_routes import register_live_ota_routes
from projectionist.web.live_studio_routes import register_live_studio_routes
from projectionist.engine.routes import register_engine_routes
from projectionist.playback_log.routes import register_play_events_routes
from projectionist.web.address_routes import register_address_routes
from projectionist.web.room_routes import register_room_routes
from projectionist.web.shared_session_routes import register_shared_session_routes
from projectionist.web.timeline_routes import register_timeline_routes
from projectionist.web.playback_routes import register_playback_routes
from projectionist.web.theater_delight_routes import register_theater_delight_routes
from projectionist.web.investigate_routes import register_investigate_routes
from projectionist.web.rematch_routes import register_rematch_routes
from projectionist.web.spa_routes import register_spa_routes
from projectionist.web.auth_routes import register_auth_routes
from projectionist.web.owner_ops_routes import register_owner_ops_routes
from projectionist.web.runtime_routes import register_runtime_routes
from projectionist.web import runtime_metrics
from projectionist.web.setup_routes import register_setup_routes
from projectionist.web.whisper_routes import register_whisper_routes
from projectionist.web.device_routes import register_device_routes
from projectionist.web.me_routes import register_me_routes
from projectionist.web.library_routes import register_library_routes
from projectionist.web.chat_routes import register_chat_routes
from projectionist.web.setup import (
    REVEALABLE_SECRET_FIELDS,
    SECRET_FIELDS,
    build_certifications_status,
    build_setup_status,
    build_wizard_status,
    invalidate_certifications_on_settings_change,
    merge_secret_fields,
    merge_theater_settings_payload,
    preserve_omitted_ask_delete_confirmation,
    complete_service_test,
    record_service_integration,
    resolve_test_payload,
    sync_settings_to_db,
    normalize_plex_type,
    test_fanart,
    test_opensubtitles,
    test_llm,
    test_plex,
    test_radarr,
    test_seerr,
    test_sonarr,
    test_tautulli,
    test_tmdb,
    test_tunarr,
)

DATA_DIR = Path(os.environ.get("DATA_DIR", "/config"))
STATIC_DIR = Path(__file__).resolve().parent / "static"
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

from projectionist.envcompat import skip_dotenv

if not skip_dotenv():
    load_dotenv_file()

from projectionist.logging_config import configure_logging

configure_logging()

logger = logging.getLogger(__name__)


def _safe_error_detail(error: Exception, context: str = "") -> str:
    """Return a sanitized, user-safe error message for HTTP responses.

    Security rationale: raw ``str(error)`` can leak internal file paths,
    stack traces, LLM provider API-key fragments, database connection
    strings, or other implementation details.  This helper logs the *full*
    error (with traceback) at ``logger.error`` level for server-side
    debugging, then returns a generic, context-specific message that never
    exposes internals to the client.
    """
    logger.error(
        "Request error (%s): %s",
        context or type(error).__name__,
        error,
        exc_info=True,
    )

    if isinstance(error, LLMProviderError):
        return "LLM provider error \u2014 check your API key and provider settings"

    if isinstance(error, (ConnectionError, OSError)):
        service = context or "the service"
        return f"Unable to reach {service} \u2014 check connection settings"

    if context:
        return context

    return "An error occurred while processing your request"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _app.state.ready = False
    build_info = "unknown"
    try:
        with open("/app/.build-info") as f:
            build_info = f.read().strip()
    except FileNotFoundError:
        pass
    logger.info("Projectionist startup (version %s, build %s, data_dir=%s)", __version__, build_info, DATA_DIR)

    logger.info("Startup: ensuring session secret…")
    try:
        ensure_session_secret(DATA_DIR)
        logger.info("Startup: session secret ready")
    except Exception:  # noqa: BLE001
        logger.exception("Startup: session secret bootstrap failed (continuing)")

    logger.info("Startup: migrating plaintext settings secrets (H4)…")
    try:
        from projectionist.config_store import migrate_plaintext_settings_secrets

        if migrate_plaintext_settings_secrets(DATA_DIR):
            logger.info("Startup: settings secrets migrated to encrypted-at-rest")
        else:
            logger.info("Startup: settings secrets already encrypted or empty")
    except Exception:  # noqa: BLE001
        logger.exception("Startup: settings secret migration failed (continuing)")

    logger.info("Startup: initializing job manager…")
    manager = get_job_manager()
    logger.info("Startup: job manager ready")

    try:
        from projectionist.web.owner_code import seal_stored

        sealed = seal_stored(manager.db)
        if sealed:
            logger.info("Startup: %s sign-in code secrets encrypted", sealed)
    except Exception:  # noqa: BLE001
        logger.exception("Startup: could not encrypt sign-in code secrets (continuing)")

    try:
        import threading

        from projectionist.library.title_member_context import warm_playability_badge_index

        threading.Thread(
            target=warm_playability_badge_index,
            args=(DATA_DIR,),
            name="playability-badge-warm",
            daemon=True,
        ).start()
    except Exception:  # noqa: BLE001
        logger.exception("Startup: playability badge warm failed to start (continuing)")

    logger.info("Startup: ensuring seed data…")
    try:
        manager.db.ensure_seed_data()
        logger.info("Startup: seed data done")
    except Exception:  # noqa: BLE001
        logger.exception("Startup: seed data failed (continuing)")

    # Seed the env-injected owner (PROJECTIONIST_OWNER_PASSWORD) so the
    # first-login ownership race is closed for multi-user deployments (H2).
    try:
        if _settings().features.multi_user_enabled:
            from projectionist.web.auth import seed_env_owner

            seed_env_owner(manager.db)
    except Exception:  # noqa: BLE001
        logger.exception("Startup: owner seeding failed (continuing)")

    try:
        from projectionist.web.setup_mode import resolve_setup_state

        resolve_setup_state(manager.db)
    except Exception:  # noqa: BLE001
        logger.exception("Startup: setup-state migrate failed (continuing)")

    def _warm_library_facets() -> None:
        try:
            logger.info("Startup: background library facet index check…")
            rebuilt = ensure_library_facet_index(manager.db)
            logger.info("Startup: library facet index check done (rebuilt=%s)", rebuilt)
        except Exception:  # noqa: BLE001
            logger.exception("Startup: library facet index warm-up failed (non-fatal)")

    # Facet rebuild can block for a long time on large libraries — never await it here.
    threading.Thread(
        target=_warm_library_facets,
        daemon=True,
        name="library-facet-warmup",
    ).start()

    logger.info("Startup: starting sync scheduler…")
    get_sync_scheduler().start()
    logger.info("Job manager and sync scheduler ready")

    plex_event_listener = None
    try:
        startup_settings = _settings()
        if (
            getattr(startup_settings, "arrivals_event_stream", True)
            and str(startup_settings.plex_url or "").strip()
            and str(startup_settings.plex_token or "").strip()
        ):
            from projectionist.library.arrival_sources.plex_events import (
                PlexEventStreamListener,
                set_plex_event_listener,
            )

            plex_event_listener = PlexEventStreamListener(
                db_factory=lambda: manager.db,
                settings_factory=_settings,
            )
            plex_event_listener.start()
            set_plex_event_listener(plex_event_listener)
            app.state.plex_event_listener = plex_event_listener
            logger.info("Startup: Plex event stream listener started")
    except Exception:  # noqa: BLE001
        logger.exception("Startup: Plex event stream listener failed (continuing)")

    logger.info("Startup: starting Live Channels stream-warm scheduler…")
    get_stream_warm_scheduler().start()
    logger.info("Live Channels stream-warm scheduler ready")

    logger.info("Startup: initializing idle task scheduler…")
    idle_scheduler = IdleScheduler(manager.db, DATA_DIR)
    register_scheduler_tasks(idle_scheduler)
    idle_scheduler.start(asyncio.get_event_loop())
    app.state.idle_scheduler = idle_scheduler
    from projectionist.engine.caption_prep import install_caption_prep_kicker, note_caption_titles
    from projectionist.engine.trickplay import install_trickplay_kicker
    from projectionist.library.continue_watching_progress import register_continue_watching_candidate

    install_caption_prep_kicker(idle_scheduler, asyncio.get_event_loop())
    install_trickplay_kicker(idle_scheduler, asyncio.get_event_loop())

    def _queue_continue_watching_captions(rating_key: str) -> None:
        note_caption_titles([rating_key], data_dir=DATA_DIR, reason="continue-watching")

    register_continue_watching_candidate(_queue_continue_watching_captions)
    logger.info("Startup: idle task scheduler ready (%d tasks)", len(idle_scheduler._definitions))

    from projectionist.playback.routes import boot_native_play

    boot_native_play()

    logger.info("Startup: starting watch live-session poller…")
    live_session_poller = LiveSessionPoller(
        db_factory=lambda: manager.db,
        settings_factory=_settings,
    )
    live_session_poller.start()
    app.state.live_session_poller = live_session_poller
    try:
        from projectionist.web.live_ota_routes import start_psip_sweeper

        start_psip_sweeper()
    except Exception:  # noqa: BLE001 - Live Antenna never blocks start-up
        logger.exception("Startup: Live Antenna guide sweep did not start")
    try:
        from projectionist.web.live_ota_routes import start_health_monitor

        start_health_monitor()
    except Exception:  # noqa: BLE001 - Live Antenna never blocks start-up
        logger.exception("Startup: Live Antenna tuner health did not start")
    try:
        from projectionist.live_channels.studio_jobs import start_maintainer

        start_maintainer(lambda: manager.db, _settings)
    except Exception:  # noqa: BLE001 - Live Studio never blocks start-up
        logger.exception("Startup: Live Studio upkeep did not start")
    logger.info("Startup: watch live-session poller ready")

    def _repair_watch_identities() -> None:
        try:
            settings = _settings()
            if not str(settings.plex_url or "").strip() or not str(
                settings.plex_token or ""
            ).strip():
                logger.info("Startup: watch identity repair skipped (plex not configured)")
                return
            from projectionist.watch_tracker.identity import sync_plex_watch_identities

            logger.info("Startup: background watch identity alias + attribution repair…")
            result = sync_plex_watch_identities(
                manager.db,
                plex_url=str(settings.plex_url or ""),
                plex_token=str(settings.plex_token or ""),
                repair=True,
            )
            logger.info("Startup: watch identity repair done (%s)", result)
        except Exception:  # noqa: BLE001
            logger.exception("Startup: watch identity repair failed (non-fatal)")

    threading.Thread(
        target=_repair_watch_identities,
        daemon=True,
        name="watch-identity-repair",
    ).start()

    def _prewarm_first_paint_caches() -> None:
        """Precompute SWR payloads off the request path (Live, Journey, Admin)."""
        try:
            from projectionist.library.derived_caches import rebuild_after_library_change

            # Durable payloads from before the restart already paint instantly;
            # this refreshes them (and seeds a brand-new install) in the background.
            rebuild_after_library_change(manager.db)
        except Exception:  # noqa: BLE001
            logger.debug("Startup: library dashboard prewarm skipped", exc_info=True)
        try:
            settings = _settings()
            from projectionist.live_channels.guide_cache import prewarm_live_guide
            from projectionist.live_channels.status_cache import prewarm_live_channels_status

            prewarm_live_guide(settings, manager.db)
            prewarm_live_channels_status(settings, manager.db)
            logger.info("Startup: first-paint caches prewarmed")
            from projectionist.live_channels.guide_horizon import maintain_guide_week

            week = maintain_guide_week(settings, manager.db)
            logger.info(
                "Startup: live guide week extended=%s hours_ahead=%s",
                week.get("extended"),
                week.get("hours_ahead"),
            )
        except Exception:  # noqa: BLE001
            logger.debug("Startup: live prewarm skipped", exc_info=True)

    threading.Thread(
        target=_prewarm_first_paint_caches,
        daemon=True,
        name="first-paint-prewarm",
    ).start()

    # Bind closed-loop miss telemetry so facet resolve can fire-and-forget P1 events.
    try:
        from projectionist.facets.closed_loop import bind_closed_loop_database

        bind_closed_loop_database(lambda: manager.db)
    except Exception:  # noqa: BLE001
        logger.exception("Startup: closed-loop facet telemetry bind failed (continuing)")

    try:
        from projectionist.engine.fixture_source import install_fixture_library

        installed = install_fixture_library(manager.db, DATA_DIR)
        if installed:
            logger.info("Startup: fixture media library ready (%s titles)", installed)
    except Exception:
        logger.exception("Startup: fixture media library failed")
        raise

    # This flips only after synchronous startup work is complete. Background
    # library warm-ups intentionally continue after readiness so they never
    # hold the probe hostage to a Movies query.
    _app.state.ready = True
    yield
    _app.state.ready = False
    try:
        from projectionist.facets.closed_loop import bind_closed_loop_database

        bind_closed_loop_database(None)
    except Exception:  # noqa: BLE001
        pass
    live_session_poller.stop()
    try:
        from projectionist.web.live_ota_routes import stop_psip_sweeper

        stop_psip_sweeper()
    except Exception:  # noqa: BLE001
        pass
    try:
        from projectionist.web.live_ota_routes import stop_health_monitor

        stop_health_monitor()
    except Exception:  # noqa: BLE001
        pass
    try:
        from projectionist.live_channels.studio_jobs import stop_maintainer

        stop_maintainer()
    except Exception:  # noqa: BLE001
        pass
    idle_scheduler.stop()
    get_stream_warm_scheduler().stop()
    if plex_event_listener is not None:
        plex_event_listener.stop()
        from projectionist.library.arrival_sources.plex_events import set_plex_event_listener

        set_plex_event_listener(None)
    get_sync_scheduler().stop()
    try:
        manager.db.close()
    except Exception:  # noqa: BLE001
        logger.exception("Startup: database write serializer shutdown failed")
    logger.info("CuratorX shutdown complete")


def _openapi_exposed() -> bool:
    """Expose Swagger/ReDoc only when explicitly enabled (pentest / dev)."""
    from projectionist.envcompat import branded_env

    return (branded_env("EXPOSE_OPENAPI") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


_openapi_url = "/openapi.json" if _openapi_exposed() else None
_docs_url = "/docs" if _openapi_exposed() else None
_redoc_url = "/redoc" if _openapi_exposed() else None

app = FastAPI(
    title="Projectionist",
    version=__version__,
    lifespan=lifespan,
    openapi_url=_openapi_url,
    docs_url=_docs_url,
    redoc_url=_redoc_url,
)
app.add_middleware(ServerPictures)
app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=5)
app.add_middleware(MultiUserApiAuthMiddleware)


@app.exception_handler(SettingsCorruptError)
async def _settings_corrupt_handler(_request: Request, _error: SettingsCorruptError) -> JSONResponse:
    return JSONResponse({"detail": SETTINGS_CORRUPT_DETAIL}, status_code=503)


_SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "X-XSS-Protection": "0",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "img-src 'self' https://image.tmdb.org https://metadata-static.plex.tv https://artworks.thetvdb.com "
        "https://assets.fanart.tv data:; "
        # VIS-014 / PRIV-009: fonts are self-hosted — no fonts.googleapis.com /
        # fonts.gstatic.com origin needed in style-src or font-src anymore.
        "style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; "
        "connect-src 'self'; "
        # hls.js MSE attaches a blob: Object URL to <video src>; without media-src,
        # default-src 'self' blocks it → /live black screen despite healthy .ts fetches.
        "media-src 'self' blob:; "
        "worker-src 'self' blob:; "
        "frame-src https://www.youtube.com https://www.youtube-nocookie.com; "
        "frame-ancestors 'none'"
    ),
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
}


class _SecurityHeadersMiddleware:
    """Inject browser-security headers into every response (pure ASGI).

    Pure ASGI avoids Starlette BaseHTTPMiddleware's EndOfStream/RuntimeError
    crash when a streaming media client disconnects mid-response.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from starlette.datastructures import MutableHeaders

        from projectionist.web.ingress import request_is_trusted_https
        from projectionist.web.private_cache import apply_private_api_cache

        request = Request(scope)
        is_https = request_is_trusted_https(request)
        path = str(scope.get("path") or "")

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for header, value in _SECURITY_HEADERS.items():
                    headers.setdefault(header, value)
                if is_https:
                    headers.setdefault(
                        "Strict-Transport-Security",
                        "max-age=31536000; includeSubDomains",
                    )
                apply_private_api_cache(path, headers)
            await send(message)

        await self.app(scope, receive, _send)


class _CookieOriginMiddleware:
    """A browser on another site cannot spend the household cookie (SEC-023)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from fastapi.responses import JSONResponse

        from projectionist.web.origin_check import ORIGIN_REJECTED, cookie_origin_rejected

        request = Request(scope)
        if cookie_origin_rejected(request):
            resp = JSONResponse(
                {"detail": ORIGIN_REJECTED},
                status_code=403,
                headers={"Cache-Control": "private, no-store"},
            )
            await resp(scope, receive, send)
            return
        await self.app(scope, receive, send)


_SWR_INVALIDATING_PREFIXES = ("/api/admin/live-channels", "/api/live-channels", "/api/settings")


class _SwrInvalidationMiddleware:
    """Mark Live / Admin SWR snapshots soft-stale after a successful mutation."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method") or "").upper()
        path = str(scope.get("path") or "")
        should_check = method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith(
            _SWR_INVALIDATING_PREFIXES
        )
        status_code = 500

        async def _send(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
            await send(message)

        await self.app(scope, receive, _send)
        if should_check and status_code < 400:
            try:
                from projectionist.live_channels.guide_cache import invalidate_live_guide_cache
                from projectionist.live_channels.status_cache import (
                    CRAFT_CACHE,
                    invalidate_live_status_cache,
                )

                invalidate_live_guide_cache()
                invalidate_live_status_cache()
                CRAFT_CACHE.invalidate()
            except Exception:  # noqa: BLE001
                logger.debug("SWR invalidation skipped", exc_info=True)


app.add_middleware(_SecurityHeadersMiddleware)
app.add_middleware(_CookieOriginMiddleware)
app.add_middleware(_SwrInvalidationMiddleware)


from projectionist.mcp.http import install_mcp_parent_auth
from projectionist.web.public_body_limit import PublicBodyLimitMiddleware
from projectionist.web.visitor import PeerMiddleware

install_mcp_parent_auth(app)
try:
    from projectionist.mcp.http import mount_mcp_http
    from projectionist.mcp.server import mcp as _mcp_server

    mount_mcp_http(app, _mcp_server)
except Exception:  # noqa: BLE001
    # Optional [mcp] extra may be absent in slim installs.
    pass
app.add_middleware(PublicBodyLimitMiddleware)
# Last added runs first: everything inside sees who really connected.
app.add_middleware(PeerMiddleware)


def _row_to_lens(row: Any) -> Lens:
    return Lens(
        lens_id=str(row["lens_id"]),
        lens_name=str(row["lens_name"]),
        description=str(row["description"] or ""),
        created_at=str(row["created_at"]) if row["created_at"] is not None else None,
    )


def _persona_dict(row: Any) -> dict[str, Any]:
    data = persona_row_to_dict(row)
    mode = derive_persona_mode(data)
    behavioral = build_rendered_behavioral_prompt(data)
    assembled = build_assembled_persona_prompt(data)
    return {
        **data,
        "persona_mode": mode,
        "behavioral_prompt": behavioral,
        "assembled_prompt": assembled,
    }


def _row_to_persona(row: Any) -> PersonaMetrics:
    data = _persona_dict(row)
    curator_name = str(data.get("curator_name") or "Curator")
    preset_id = str(data["persona_preset_id"]) if data.get("persona_preset_id") else None
    ui = persona_ui_for(preset_id, curator_name)
    return PersonaMetrics(
        metric_id=str(data.get("metric_id") or "current_profile"),
        curator_name=curator_name,
        persona_identity=str(data.get("persona_identity") or ""),
        val_bro_prof=float(data.get("val_bro_prof") or 0.5),
        val_dipl_snark=float(data.get("val_dipl_snark") or 0.5),
        val_pass_auto=float(data.get("val_pass_auto") or 0.5),
        persona_preset_id=preset_id,
        persona_prompt_override=str(data["persona_prompt_override"])
        if data.get("persona_prompt_override") is not None
        else None,
        persona_mode=str(data.get("persona_mode") or "sliders"),
        behavioral_prompt=str(data.get("behavioral_prompt") or ""),
        assembled_prompt=str(data.get("assembled_prompt") or ""),
        persona_ui=PersonaUiCopy(**ui),
        last_modified=str(data["last_modified"]) if data.get("last_modified") is not None else None,
    )


def _resolve_lens_id(lens_id: Optional[str]) -> str:
    db = _db()
    resolved = (lens_id or db.get_active_lens_id() or DEFAULT_LENS_ID).strip() or DEFAULT_LENS_ID
    if not db.get_lens(resolved):
        raise HTTPException(status_code=404, detail=f"Unknown lens_id: {resolved}")
    return resolved


if FRONTEND_DIST.exists():
    from projectionist.web.static_assets import ImmutableAssetStaticFiles

    app.mount(
        "/assets",
        ImmutableAssetStaticFiles(directory=FRONTEND_DIST / "assets"),
        name="assets",
    )
elif STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class FeatureFlagsPayload(BaseModel):
    multi_user_enabled: bool = False
    seerr_enabled: bool = False
    plex_collections_enabled: bool = False
    invite_only: bool = True
    open_auto_provision: bool = False
    ephemeral_collection_gc_enabled: bool = True
    ephemeral_collection_gc_dry_run: bool = False
    agent_may_mutate_personal_data: bool = False
    live_channels_enabled: bool = False
    live_ota_enabled: bool = False
    live_studio: bool = False
    native_play: bool = False
    household_profile: str = "private"
    trust_proxy_headers: bool = False
    access_requests_enabled: bool = True


class AuthSettingsPayload(BaseModel):
    mode: str = "disabled"
    plex_login_enabled: bool = True
    oidc_enabled: bool = False
    local_login_enabled: bool = False
    require_totp: bool = False
    oidc_issuer_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    oidc_provider_name: str = "SSO"


class LocalRegisterPayload(BaseModel):
    username: str = Field(min_length=2, max_length=80)
    password: str = Field(min_length=8, max_length=256)
    client: Optional[Dict[str, Any]] = None


class LocalLoginPayload(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)
    code: Optional[str] = Field(default=None, max_length=64)
    reset_sign_in_code: bool = False
    client: Optional[Dict[str, Any]] = None


class InviteCreatePayload(BaseModel):
    role: str = Field(default="member", pattern="^member$")
    is_youth: bool = False
    allowed_methods: Optional[List[str]] = None
    email: Optional[str] = Field(default=None, max_length=320)
    expected_plex_user_id: Optional[str] = None
    expected_oidc_sub: Optional[str] = None
    curator_id: Optional[str] = Field(default=None, max_length=64)
    expires_in_seconds: Optional[int] = Field(default=None, ge=3600, le=30 * 24 * 3600)


class InviteRedeemLocalPayload(BaseModel):
    token: str = Field(min_length=8)
    username: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=200)
    preferred_name: Optional[str] = Field(default=None, max_length=80)
    curator_id: Optional[str] = Field(default=None, max_length=64)
    ui_theme: Optional[str] = Field(
        default=None, pattern="^(lights_up|lights_down|system)$"
    )
    client: Optional[Dict[str, Any]] = None


class AccessRequestApprovePayload(BaseModel):
    role: str = Field(default="member", pattern="^member$")
    is_youth: bool = False
    allowed_methods: Optional[List[str]] = None
    expires_in_seconds: Optional[int] = Field(default=None, ge=3600, le=30 * 24 * 3600)


class UserUpdatePayload(BaseModel):
    role: Optional[str] = Field(default=None, pattern="^(owner|member)$")
    disabled: Optional[bool] = None
    is_youth: Optional[bool] = None
    # Required to turn Youth mode on for an account that is not Youth yet.
    confirm_youth: bool = False
    # Owner-only: this adult member's Radarr/Sonarr adds skip the owner's confirm.
    autoconfirm_adds: Optional[bool] = None


class PasswordChangePayload(BaseModel):
    """Self-service password change — requires the current password (SEC-011)."""

    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=256)


class OwnerPasswordResetPayload(BaseModel):
    """Owner resets a member's local password without knowing the old one (OPS-016)."""

    new_password: str = Field(min_length=8, max_length=256)


class AuthMeUpdatePayload(BaseModel):
    preferred_name: Optional[str] = Field(default=None, max_length=80)
    ui_font_size: Optional[str] = Field(default=None, pattern="^(small|medium|large)$")
    ui_theme: Optional[str] = Field(default=None, pattern="^(lights_up|lights_down|system)$")
    notification_email: Optional[str] = Field(default=None, max_length=320)
    notify_channel_inbox: Optional[bool] = None
    notify_channel_email: Optional[bool] = None
    newsletter_opt_in: Optional[bool] = None
    nudge_opt_in: Optional[bool] = None
    year_in_review_opt_in: Optional[bool] = None
    notify_channel_apprise: Optional[bool] = None
    apprise_urls: Optional[str] = Field(default=None, max_length=4000)
    weather_place: Optional[str] = Field(default=None, max_length=160)
    weather_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    weather_lon: Optional[float] = Field(default=None, ge=-180, le=180)
    clear_weather_location: Optional[bool] = None
    default_page: Optional[str] = Field(default=None, pattern="^(auto|chat|explore)$")
    email_muted_kinds: Optional[List[str]] = Field(default=None, max_length=16)
    play_through_just_for_me: Optional[bool] = None
    playback: Optional[PlaybackPrefsPayload] = None
    curator_id: Optional[str] = Field(default=None, max_length=64)
    default_persona_id: Optional[str] = Field(default=None, max_length=64)


class RecommendPayload(BaseModel):
    to_user_ids: List[str] = Field(min_length=1)
    media_type: str = Field(pattern="^(movie|show)$")
    title: str = Field(min_length=1, max_length=300)
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    rating_key: Optional[str] = Field(default=None, max_length=64)
    year: Optional[int] = None
    poster_url: Optional[str] = Field(default=None, max_length=1000)
    message: Optional[str] = Field(default=None, max_length=280)
    # recommend = classic household pick; watch_party = "watch together" flourish.
    intent: Literal["recommend", "watch_party"] = "recommend"


class RecommendationsSeenPayload(BaseModel):
    ids: List[str] = Field(default_factory=list)
    all_unread: bool = False


class NotificationsSeenPayload(BaseModel):
    ids: List[str] = Field(default_factory=list)
    all_unread: bool = False


class NotificationsReadPayload(BaseModel):
    ids: List[str] = Field(default_factory=list)


class NotificationThreadPayload(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class MailTestPayload(BaseModel):
    to_email: Optional[str] = Field(default=None, max_length=320)


class AppriseTestPayload(BaseModel):
    """Optional override URLs for an owner Apprise test (newline / comma separated)."""

    urls: Optional[str] = Field(default=None, max_length=4000)


class MyAppriseTestPayload(BaseModel):
    """Single Apprise URL for a member self-serve test notification."""

    url: str = Field(min_length=3, max_length=2000)


class WeeklyNewsletterGeneratePayload(BaseModel):
    """Owner on-demand weekly newsletter fan-out."""

    scope: Literal["self", "users", "all"] = "all"
    user_ids: List[str] = Field(default_factory=list)


class YearInReviewGeneratePayload(BaseModel):
    """Owner on-demand Year in Review generate/notify (v1: self scope)."""

    scope: Literal["self"] = "self"
    year: Optional[int] = None
    notify: bool = True
    status_hint: Literal["ready", "tease"] = "ready"


class SeerrSyncPayload(BaseModel):
    auth_token: str = Field(min_length=1)


class SeerrSettingsPayload(BaseModel):
    url: str = ""
    api_key: str = ""
    link_on_login: bool = True
    require_linked_user_for_requests: bool = False


class LiveSettingsPayload(BaseModel):
    filler_binds: List[str] = Field(default_factory=list)


class TunarrSettingsPayload(BaseModel):
    # Deprecated: filler folders moved to ``live.filler_binds``. Still accepted
    # from older clients (see merge_live_settings_payload).
    filler_binds: List[str] = Field(default_factory=list)
    continuity_filler_list_id: str = ""
    pad_flex_max_minutes: int = 15
    exclusion_collection_name: str = "NoLive"
    exclusion_collection_id: str = ""
    auto_refresh_stations_after_sync: bool = True
    station_meta: Dict[str, Any] = Field(default_factory=dict)
    channel_number_base: int = 100
    plex_pass_confirmed: bool = False
    last_publish_at: str = ""
    last_error: str = ""
    last_guide_attach_at: str = ""
    last_guide_attach_ok: bool = False
    last_guide_attach_message: str = ""
    last_guide_attach_dvr_key: str = ""


class MailSettingsPayload(BaseModel):
    enabled: bool = False
    provider: str = "off"
    from_email: str = ""
    from_name: str = "Projectionist"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    resend_api_key: str = ""
    subject_prefix: str = "[Projectionist]"
    footer_text: str = ""
    logo_url: str = ""


class AppriseSettingsPayload(BaseModel):
    enabled: bool = False
    urls: str = ""
    config: str = ""
    tag: str = ""
    security_notices: bool = False
    security_notices_channel: str = ""


class YouthSettingsPayload(BaseModel):
    max_content_rating: str = "PG-13"
    memory_enabled: bool = False
    chat_route: Literal["none", "local"] = "none"
    local_base_url: str = Field(default="", max_length=500)
    local_model: str = Field(default="", max_length=200)
    above_limit: str = "hidden"
    exception_hours: str = "24"


class RequestSettingsPayload(BaseModel):
    adults: str = "direct"
    monthly_limit: int = 0
    youth: str = "hold"


class TheaterSettingsPayload(BaseModel):
    enabled: bool = False
    orientation: str = "landscape"
    audience: str = "everyone"
    idle_mode: str = "empty"
    multi_mode: str = "rotator"
    header_mode: str = "dynamic"
    static_label: str = ""
    rotate_seconds: int = Field(default=12, ge=8, le=60)


class SettingsPayload(BaseModel):
    plex_url: str = ""
    plex_token: str = ""
    plex_movie_section: str = ""
    plex_tv_section: str = ""
    radarr_url: str = ""
    radarr_api_key: str = ""
    sonarr_url: str = ""
    sonarr_api_key: str = ""
    movies_root: str = ""
    tv_root: str = ""
    radarr_root_folder: str = ""
    sonarr_root_folder: str = ""
    radarr_quality_profile_id: int = 1
    sonarr_quality_profile_id: int = 1
    tmdb_api_key: str = ""
    tvdb_api_key: str = ""
    fanart_api_key: str = ""
    opensubtitles_api_key: str = ""
    opensubtitles_username: str = ""
    opensubtitles_password: str = ""
    omdb_api_key: str = ""
    long_synopsis_source: str = "wikipedia"
    tautulli_url: str = ""
    tautulli_api_key: str = ""
    llm_provider: str = "openai"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_embedding_model: str = ""
    llm_embedding_base_url: str = ""
    onboarding_complete: bool = False
    library_sync_interval_hours: int = Field(default=24, ge=1, le=168)
    library_sync_hour: Optional[int] = Field(default=None, ge=0, le=23)
    arrivals_poll_minutes: int = Field(default=15, ge=5, le=60)
    arrivals_poll_enabled: bool = True
    arrivals_event_stream: bool = True
    arrivals_arr_poll_enabled: bool = True
    arrivals_new_episode_cards: bool = True
    tv_page_size: int = Field(default=500, ge=50, le=2000)
    library_enrich_workers: int = Field(default=6, ge=1, le=16)
    sync_reviews_to_plex: bool = True
    ask_delete_confirmation: bool = True
    auto_repair_issue_codes: List[str] = Field(default_factory=list)
    mcp_api_key: str = ""
    mcp_full_api_key: str = ""
    mcp_full_confirm_enabled: bool = False
    mcp_remote_enabled: bool = False
    mcp_tmdb_poster_size: str = "w500"
    mcp_tmdb_backdrop_size: str = "w1280"
    features: FeatureFlagsPayload = Field(default_factory=FeatureFlagsPayload)
    auth: AuthSettingsPayload = Field(default_factory=AuthSettingsPayload)
    seerr: SeerrSettingsPayload = Field(default_factory=SeerrSettingsPayload)
    tunarr: TunarrSettingsPayload = Field(default_factory=TunarrSettingsPayload)
    live: LiveSettingsPayload = Field(default_factory=LiveSettingsPayload)
    mail: MailSettingsPayload = Field(default_factory=MailSettingsPayload)
    apprise: AppriseSettingsPayload = Field(default_factory=AppriseSettingsPayload)
    youth: YouthSettingsPayload = Field(default_factory=YouthSettingsPayload)
    requests: RequestSettingsPayload = Field(default_factory=RequestSettingsPayload)
    theater: TheaterSettingsPayload = Field(default_factory=TheaterSettingsPayload)


class McpKeyWhichPayload(BaseModel):
    which: Literal["privacy", "full"]
    # Active-curation scope for a newly issued full key (H3). Only meaningful
    # when which == "full"; None leaves the current scope unchanged.
    confirm_scope: Optional[bool] = None


class RevealSecretPayload(BaseModel):
    field: str = Field(min_length=1)


class PlexCollectionProposePayload(BaseModel):
    title: str = Field(min_length=1)
    media_type: str
    rating_keys: List[str] = Field(default_factory=list)


class PlexCollectionItemsProposePayload(BaseModel):
    media_type: str
    rating_keys: List[str] = Field(min_length=1)
    collection_title: Optional[str] = None
    collection_rating_key: Optional[str] = None


class TestPayload(BaseModel):
    plex_url: str = ""
    plex_token: str = ""
    radarr_url: str = ""
    radarr_api_key: str = ""
    sonarr_url: str = ""
    sonarr_api_key: str = ""
    tmdb_api_key: str = ""
    fanart_api_key: str = ""
    opensubtitles_api_key: str = ""
    opensubtitles_username: str = ""
    opensubtitles_password: str = ""
    tautulli_url: str = ""
    tautulli_api_key: str = ""
    llm_provider: str = "openai"
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    seerr_url: str = ""
    seerr_api_key: str = ""
    tunarr_url: str = ""


def _settings() -> Settings:
    return load_merged_settings(DATA_DIR)


def _resolve_test_payload(payload: TestPayload) -> Dict[str, Any]:
    try:
        return resolve_test_payload(payload.model_dump(), _settings())
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=_safe_error_detail(error, "Invalid test configuration"),
        ) from error


def _scoped_user_id(user) -> Optional[str]:
    """Return user.id when multi-user partitioning is active, else None."""
    if _settings().features.multi_user_enabled:
        return user.id
    return None


def _youth_memory_paused(user) -> bool:
    from projectionist.youth.memory_policy import curator_memory_paused

    return curator_memory_paused(_settings(), is_youth=bool(getattr(user, "is_youth", False)))


def _include_orphan_threads(user) -> bool:
    """Only owners may see/act on legacy NULL-owner (orphan) chat threads.

    In single-workspace mode scoping is off (all threads visible); in multi-user
    mode members are strictly limited to their own threads while the owner can
    still review/clean up pre-multi-user orphan threads.
    """
    return _settings().features.multi_user_enabled and getattr(user, "role", None) == "owner"


def _secret_hint(value: str) -> str:
    """Last-4 hint for owner UI; never a reversible echo of the secret."""
    cleaned = str(value or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 4:
        return "••••"
    return f"…{cleaned[-4:]}"


def _normalize_mcp_image_sizes(settings: Settings) -> Settings:
    from projectionist.privacy.schema import BACKDROP_SIZES, POSTER_SIZES

    poster = settings.mcp_tmdb_poster_size if settings.mcp_tmdb_poster_size in POSTER_SIZES else "w500"
    backdrop = (
        settings.mcp_tmdb_backdrop_size if settings.mcp_tmdb_backdrop_size in BACKDROP_SIZES else "w1280"
    )
    if poster == settings.mcp_tmdb_poster_size and backdrop == settings.mcp_tmdb_backdrop_size:
        return settings
    return Settings.from_mapping(
        {
            **asdict(settings),
            "mcp_tmdb_poster_size": poster,
            "mcp_tmdb_backdrop_size": backdrop,
        }
    )


def _validate_distinct_mcp_keys(settings: Settings) -> None:
    privacy = str(settings.mcp_api_key or "").strip()
    full = str(settings.mcp_full_api_key or "").strip()
    if privacy and full and privacy == full:
        raise HTTPException(
            status_code=400,
            detail=(
                "Privacy and full MCP keys must differ. "
                "Use separate secrets for PROJECTIONIST_MCP_API_KEY and "
                "PROJECTIONIST_MCP_FULL_API_KEY."
            ),
        )


def _mask_settings(settings: Settings) -> Dict[str, Any]:
    payload = asdict(settings)
    sources = secret_field_sources(DATA_DIR)
    for field in SECRET_FIELDS:
        raw = getattr(settings, field)
        payload[f"{field}_set"] = bool(raw)
        payload[f"{field}_source"] = sources.get(field, "")
        if field in {"mcp_api_key", "mcp_full_api_key"}:
            payload[f"{field}_hint"] = _secret_hint(str(raw or ""))
        payload[field] = ""
    payload["llm_configured"] = bool(
        str(settings.llm_api_key or "").strip()
        or str(settings.llm_provider or "").strip().lower() == "ollama"
    )
    seerr_payload = dict(payload.get("seerr") or {})
    seerr_payload["api_key_set"] = bool(settings.seerr.api_key)
    seerr_payload["api_key"] = ""
    payload["seerr"] = seerr_payload
    auth_payload = dict(payload.get("auth") or {})
    auth_payload["oidc_client_secret_set"] = bool(settings.auth.oidc_client_secret)
    auth_payload["oidc_client_secret"] = ""
    payload["auth"] = auth_payload
    mail_payload = dict(payload.get("mail") or {})
    mail_payload["smtp_password_set"] = bool(settings.mail.smtp_password)
    mail_payload["smtp_password"] = ""
    mail_payload["resend_api_key_set"] = bool(settings.mail.resend_api_key)
    mail_payload["resend_api_key"] = ""
    mail_payload["configured"] = bool(
        settings.mail.enabled
        and str(settings.mail.provider or "off").lower() in {"smtp", "resend"}
        and str(settings.mail.from_email or "").strip()
    )
    payload["mail"] = mail_payload
    from projectionist.notifications.apprise_transport import (
        apprise_available,
        apprise_install_configured,
        split_apprise_urls,
    )

    apprise_payload = dict(payload.get("apprise") or {})
    url_count = len(split_apprise_urls(settings.apprise.urls))
    config_set = bool(str(settings.apprise.config or "").strip())
    apprise_payload["urls_set"] = url_count > 0
    apprise_payload["url_count"] = url_count
    apprise_payload["urls"] = ""
    apprise_payload["config_set"] = config_set
    apprise_payload["config"] = ""
    apprise_payload["configured"] = apprise_install_configured(settings)
    apprise_payload["package_available"] = apprise_available()
    payload["apprise"] = apprise_payload
    acrcloud = getattr(settings, "acrcloud", None)
    acr_payload = dict(payload.get("acrcloud") or {})
    acr_payload["access_key_set"] = bool(getattr(acrcloud, "access_key", ""))
    acr_payload["access_secret_set"] = bool(getattr(acrcloud, "access_secret", ""))
    acr_payload["access_key"] = ""
    acr_payload["access_secret"] = ""
    payload["acrcloud"] = acr_payload
    weather_payload = dict(payload.get("weather") or {})
    weather_payload["windy_api_key_set"] = bool(getattr(getattr(settings, "weather", None), "windy_api_key", ""))
    weather_payload["windy_api_key"] = ""
    payload["weather"] = weather_payload
    from projectionist.theater.normalize import normalize_theater_settings, theater_host_port_hint

    theater = normalize_theater_settings(getattr(settings, "theater", None))
    theater_payload = {
        "enabled": bool(theater.enabled),
        "orientation": theater.orientation,
        "audience": theater.audience,
        "idle_mode": theater.idle_mode,
        "multi_mode": theater.multi_mode,
        "header_mode": theater.header_mode,
        "static_label": theater.static_label,
        "rotate_seconds": theater.rotate_seconds,
        "host_port": theater_host_port_hint(),
    }
    payload["theater"] = theater_payload
    return payload


def _db():
    return get_job_manager().db


def _telemetry():
    from projectionist.telemetry import TelemetryIngester

    return TelemetryIngester(_db())


def _idle_scheduler() -> Optional[IdleScheduler]:
    return getattr(app.state, "idle_scheduler", None)


def _maybe_emit_explore_miss(payload: Any) -> None:
    """Fire-and-forget telemetry when Explore feeds or neighbors return empty."""
    if not isinstance(payload, dict):
        return
    if payload.get("items"):
        return
    note = payload.get("note")
    if not note:
        return
    feed_id = str(payload.get("feed") or "")
    if not feed_id and "item_id" in payload:
        feed_id = f"neighbors:{payload.get('mode', 'similar')}"
    if not feed_id:
        feed_id = str(payload.get("scope_id") or "explore")
    try:
        from projectionist.telemetry.explore import schedule_explore_miss

        schedule_explore_miss(
            feed_id=feed_id,
            entity_key=feed_id,
            context_source="explore_feed",
            extra={"note": str(note)[:200]},
        )
    except Exception:  # noqa: BLE001 — never break feed responses
        pass


def _sanitize_library_payload(payload: Any, user, *, attach_watch: bool = True) -> Any:
    settings = _settings()
    if attach_watch:
        from projectionist.watch_tracker.store import attach_user_watch_summaries

        # One connection per poster. Fine for a title page; the Explore hub
        # carries every rail at once and must not wait on that walk.
        tracker_adopted = attach_user_watch_summaries(
            _db(),
            payload,
            user_id=str(getattr(user, "id", "") or ""),
        )
    else:
        tracker_adopted = payload
    from projectionist.library.cached_art import serialize_library_art

    from projectionist.youth.apply import filter_payload_for_youth

    filtered = filter_payload_for_youth(
        serialize_library_art(tracker_adopted, settings),
        user=user,
        settings=settings,
        db=_db(),
    )
    sanitized = sanitize_library_payload(
        filtered,
        settings=settings,
        user=user,
    )
    _maybe_emit_explore_miss(sanitized)
    return sanitized


def _apply_youth_filters(filters, user):
    from projectionist.youth.apply import apply_youth_gate_to_filters

    return apply_youth_gate_to_filters(filters, user=user, settings=_settings())


register_webhook_routes(
    app,
    db_factory=_db,
    settings_factory=_settings,
    data_dir_factory=lambda: DATA_DIR,
)


def _with_client_contract(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Attach the public capability manifest. No household secrets."""
    from projectionist.web.capabilities import API_CONTRACT, client_capabilities

    payload["api_contract"] = API_CONTRACT
    payload["capabilities"] = client_capabilities(_settings())
    return payload


def _features_payload(
    user=None, *, authenticated: bool = True, request: Optional[Request] = None
) -> Dict[str, Any]:
    settings = _settings()
    from projectionist.web.capabilities import CACHED_ART_ENABLED
    from projectionist.web.setup_mode import resolve_setup_state

    setup_state = resolve_setup_state(_db(), request)
    if not authenticated:
        methods = available_auth_methods(settings)
        public: Dict[str, Any] = {
            "features": {
                "multi_user_enabled": settings.features.multi_user_enabled,
                "access_requests_enabled": bool(
                    getattr(settings.features, "access_requests_enabled", True)
                ),
            },
            "auth_methods": methods,
            "sign_in": sign_in_public(settings),
            "setup_state": setup_state,
            "authenticated": False,
            "user": None,
        }
        if "oidc" in methods:
            public["oidc_provider_name"] = settings.auth.oidc_provider_name or "SSO"
        return _with_client_contract(public)
    if user is None:
        user = bootstrap_owner(_db())
    request_path = "seerr" if uses_seerr_request_path(settings, role=user.role) else "arr"
    from projectionist.config_store import household_profile_name
    from projectionist.notifications.service import notification_channel_offerings
    from projectionist.web.nav_bootstrap import live_channels_nav_ready

    profile = household_profile_name(settings)
    payload: Dict[str, Any] = {
        "features": {
            "multi_user_enabled": settings.features.multi_user_enabled,
            "seerr_enabled": settings.features.seerr_enabled,
            "plex_collections_enabled": settings.features.plex_collections_enabled,
            "invite_only": bool(getattr(settings.features, "invite_only", True)),
            "open_auto_provision": bool(
                getattr(settings.features, "open_auto_provision", False)
            ),
            "live_channels_enabled": bool(
                getattr(settings.features, "live_channels_enabled", False)
            ),
            # Ready for /live nav: feature on and at least one native station.
            # A Tunarr URL is not part of this.
            "live_channels_ready": live_channels_nav_ready(settings),
            # Live Studio channels (rules, layout, logos); capabilities.live_studio is the contract.
            "live_studio": bool(getattr(settings.features, "live_studio", False)),
            "household_profile": profile,
            "access_requests_enabled": bool(
                getattr(settings.features, "access_requests_enabled", True)
            ),
            "trust_proxy_headers": bool(
                getattr(settings.features, "trust_proxy_headers", False)
            ),
            # BD-5 / UX-010: honest default-page and chat-honesty copy depend
            # on knowing whether a language model is actually wired up, not
            # just whether onboarding is "complete" (Plex alone can finish it).
            "llm_configured": bool(
                settings.llm_api_key or settings.llm_provider == "ollama"
            ),
            "llm_provider": str(settings.llm_provider or ""),
            # EXP-006: hub, title, and search art URLs point at the cache route.
            # Same fact as capabilities.cached_art (1 when this is true).
            "cached_art": CACHED_ART_ENABLED,
            # ENG-007. Off until the owner turns on Play through Projectionist.
            "play_through_projectionist": bool(
                getattr(getattr(settings, "engine", None), "play_through_projectionist", False)
            ),
            # This member only. The household switch stays separate.
            "play_through_just_for_me": bool(
                getattr(user, "play_through_just_for_me", False)
            ),
        },
        "setup_state": setup_state,
        "household_domain": str(getattr(settings, "household_domain", "") or ""),
        "auth": {
            "mode": settings.auth.mode,
            "plex_login_enabled": settings.auth.plex_login_enabled,
            "oidc_enabled": settings.auth.oidc_enabled,
            "local_login_enabled": settings.auth.local_login_enabled,
            "oidc_provider_name": settings.auth.oidc_provider_name or "SSO",
        },
        "auth_methods": available_auth_methods(settings),
        "sign_in": sign_in_public(settings),
        "seerr": {
            "link_on_login": settings.seerr.link_on_login,
            "require_linked_user_for_requests": settings.seerr.require_linked_user_for_requests,
        },
        "request_path": request_path,
        "arr": {
            "radarr_configured": bool(
                str(getattr(settings, "radarr_url", "") or "").strip()
                and str(getattr(settings, "radarr_api_key", "") or "").strip()
            ),
            "sonarr_configured": bool(
                str(getattr(settings, "sonarr_url", "") or "").strip()
                and str(getattr(settings, "sonarr_api_key", "") or "").strip()
            ),
        },
        "authenticated": authenticated,
        "notifications": {
            "channels": notification_channel_offerings(settings),
            "mail_configured": bool(
                settings.mail.enabled
                and str(settings.mail.provider or "off").lower() in {"smtp", "resend"}
                and str(settings.mail.from_email or "").strip()
            ),
        },
    }
    if authenticated and user is not None:
        payload["user"] = {
            "id": user.id,
            "display_name": user.display_name,
            "preferred_name": user.preferred_name,
            "role": user.role,
            "is_youth": bool(getattr(user, "is_youth", False)),
            "seerr_user_id": user.seerr_user_id,
            "avatar_url": user.avatar_url,
            "default_page": str(getattr(user, "default_page", "explore") or "explore"),
            "play_through_just_for_me": bool(getattr(user, "play_through_just_for_me", False)),
        }
        payload["youth"] = {
            "max_content_rating": str(
                getattr(getattr(settings, "youth", None), "max_content_rating", None)
                or "PG-13"
            ),
            "gate_active": bool(getattr(user, "is_youth", False)),
        }
    else:
        payload["user"] = None
        payload["youth"] = {
            "max_content_rating": str(
                getattr(getattr(settings, "youth", None), "max_content_rating", None)
                or "PG-13"
            ),
            "gate_active": False,
        }
    if authenticated:
        from projectionist.web.addresses import addresses_payload
        from projectionist.web.first_run_setup import owner_setup_reminder
        from projectionist.web.owner_code import owner_code_reminder

        payload["addresses"] = addresses_payload(request, settings)
        payload["setup_reminder"] = owner_setup_reminder(settings, _db(), user)
        payload["owner_code_reminder"] = owner_code_reminder(settings, _db(), user)
    return _with_client_contract(payload)


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/api/ready")
def ready() -> Dict[str, str]:
    """Readiness: startup finished, settings load, and the database answers.

    Never reads the movie library. ``/api/health`` stays a liveness check.
    A settings file or database the app user cannot read and write is not ready.
    """
    if not bool(getattr(app.state, "ready", False)):
        raise HTTPException(status_code=503, detail="Starting")
    from projectionist.config_store import database_file_readiness, settings_file_readiness

    settings_problem = settings_file_readiness(DATA_DIR)
    if settings_problem:
        raise HTTPException(status_code=503, detail=settings_problem)
    db_path = _db().path
    database_access = database_file_readiness(db_path)
    if database_access:
        raise HTTPException(status_code=503, detail=database_access)
    database = runtime_metrics.probe_database(db_path)
    if database != "ok":
        raise HTTPException(status_code=503, detail=f"Database {database}")
    return {"status": "ready", "version": __version__, "database": database}


@app.get("/api/features")
def get_features(request: Request) -> Dict[str, Any]:
    settings = _settings()
    db = _db()
    if settings.features.multi_user_enabled:
        user = try_get_current_user(request, db)
        if user is None:
            return _features_payload(None, authenticated=False, request=request)
        return _features_payload(user, authenticated=True, request=request)
    return _features_payload(bootstrap_owner(db), authenticated=True, request=request)


@app.get("/api/plex/machine-id")
def plex_machine_id(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Return the cached/fetched Plex machineIdentifier for Watch on Plex deep links."""
    settings = _settings()
    machine_id = cached_machine_identifier(settings.plex_url, settings.plex_token, timeout=5)
    return {"machine_id": machine_id}


# Do not add @app routes to this file; tests/test_admin_routes_extract.py caps the count.
# New /api/admin/* routes go in owner_ops_routes.py; other areas use their *_routes.py module.
register_spa_routes(app, frontend_dist=FRONTEND_DIST, static_dir=STATIC_DIR)
register_auth_routes(app)
register_setup_routes(app)
register_owner_ops_routes(app)
register_runtime_routes(app)

register_live_channels_routes(
    app,
    settings_factory=_settings,
    db_factory=_db,
    safe_error_detail=_safe_error_detail,
    data_dir=DATA_DIR,
)
register_live_ota_routes(
    app,
    settings_factory=_settings,
    db_factory=_db,
    data_dir=DATA_DIR,
)
register_live_studio_routes(
    app,
    settings_factory=_settings,
    db_factory=_db,
    data_dir=DATA_DIR,
)
register_playback_routes(
    app,
    settings_factory=_settings,
    db_factory=_db,
    safe_error_detail=_safe_error_detail,
    data_dir=DATA_DIR,
)
register_engine_routes(
    app,
    settings_factory=_settings,
    db_factory=_db,
    data_dir=DATA_DIR,
)
register_play_events_routes(app, db_factory=_db)
register_address_routes(
    app,
    settings_factory=_settings,
    data_dir_factory=lambda: DATA_DIR,
)
register_theater_delight_routes(
    app,
    settings_factory=_settings,
    db_factory=_db,
)
register_investigate_routes(app)
register_rematch_routes(app)
register_whisper_routes(app)
register_device_routes(app)
register_me_routes(app)
register_room_routes(app)
register_shared_session_routes(app)
register_timeline_routes(app)


def _scheduler_trigger_background(name: str) -> Dict[str, Any]:
    scheduler = _idle_scheduler()
    if scheduler is None:
        return {"error": "Scheduler not available"}
    return scheduler.trigger_task_background(name)


register_holidays_routes(
    app,
    db_factory=_db,
    settings_factory=_settings,
    data_dir_factory=lambda: DATA_DIR,
)
register_weekly_letter_routes(app, db_factory=_db, settings_factory=_settings)
register_household_message_routes(app, db_factory=_db, settings_factory=_settings)
register_email_preview_routes(app, db_factory=_db, settings_factory=_settings)
register_lists_routes(app, db_factory=_db, settings_factory=_settings)
register_notification_prefs_routes(app, db_factory=_db, settings_factory=_settings)
register_push_routes(app, db_factory=_db, data_dir_factory=lambda: DATA_DIR)
register_youth_ask_routes(app, db_factory=_db, settings_factory=_settings)
register_held_request_routes(app, db_factory=_db, settings_factory=_settings)
register_curator_ledger_routes(app, db_factory=_db, settings_factory=_settings)
register_mail_unsubscribe_routes(app, db_factory=_db)
register_augmentation_routes(
    app,
    db_factory=_db,
    data_dir=DATA_DIR,
    settings_factory=_settings,
    scheduler_trigger=_scheduler_trigger_background,
)
register_knowledge_ops_routes(
    app,
    db_factory=_db,
    data_dir=DATA_DIR,
    settings_factory=_settings,
    scheduler_factory=_idle_scheduler,
)
register_library_routes(
    app,
    db_factory=_db,
    settings_factory=_settings,
    safe_error_detail=_safe_error_detail,
)
register_chat_routes(
    app,
    db_factory=_db,
    settings_factory=_settings,
    safe_error_detail=_safe_error_detail,
)


@app.get("/api/context/active")
def active_derived_context() -> Dict[str, Any]:
    row = _db().get_active_derived_context()
    return {
        "context_hash": str(row["context_hash"]),
        "inferred_label": str(row["inferred_label"] or "General Exploration"),
    }


@app.get("/api/jobs")
def list_jobs(user=Depends(require_role("owner"))) -> List[Dict[str, Any]]:
    del user
    return [job.to_dict() for job in get_job_manager().list_jobs()]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    job = get_job_manager().get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job.to_dict()


@app.get("/api/admin/weekly-digest")
def get_weekly_digest(
    limit: int = 8,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Return the latest weekly digest snapshot plus recent history."""
    del user
    db = _db()
    latest = db.get_latest_weekly_digest()
    history = db.list_weekly_digests(limit=limit)
    return {"latest": latest, "history": history}


@app.post("/api/admin/weekly-digest/generate")
def generate_weekly_digest(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Assemble and store the digest for the current week on demand."""
    del user
    from projectionist.library.admin_batch_jobs import start_digest_job

    return _admin_job_or_409(start_digest_job(_db(), _settings()))


@app.get("/api/admin/weekly-digest/status")
def admin_weekly_digest_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import DIGEST_KIND, build_status

    return build_status(DIGEST_KIND, idle_message="Ready to generate")


@app.post("/api/admin/weekly-digest/cancel")
def admin_weekly_digest_cancel(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import DIGEST_KIND, cancel_job

    return cancel_job(DIGEST_KIND)


@app.get("/api/me/taste-export")
def export_my_taste(user=Depends(get_current_user_dep)) -> JSONResponse:
    settings = _settings()
    is_owner = not settings.features.multi_user_enabled or user.role == "owner"
    payload = _db().export_user_taste(user.id, include_unowned=is_owner)
    stamp = time.strftime("%Y-%m-%d", time.gmtime(payload["exported_at"]))
    filename = f"projectionist-my-taste-{stamp}.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/lenses", response_model=List[Lens])
def list_lenses() -> List[Lens]:
    return [_row_to_lens(row) for row in _db().list_lenses()]


@app.get("/api/lenses/active", response_model=Lens)
def get_active_lens() -> Lens:
    lens_id = _db().get_active_lens_id()
    row = _db().get_lens(lens_id)
    if not row:
        raise HTTPException(status_code=404, detail="Active lens not found")
    return _row_to_lens(row)


@app.put("/api/lenses/active", response_model=Lens)
def set_active_lens(payload: ActiveLensPayload, user=Depends(require_role("owner"))) -> Lens:
    del user
    try:
        _db().set_active_lens_id(payload.lens_id)
    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=_safe_error_detail(error, "Lens not found"),
        ) from error
    row = _db().get_lens(payload.lens_id)
    assert row is not None
    return _row_to_lens(row)


@app.post("/api/lenses", response_model=Lens)
def create_lens(payload: LensCreate, user=Depends(require_role("owner"))) -> Lens:
    del user
    lens_id = re.sub(r"[^a-z0-9_-]+", "-", payload.lens_id.strip().lower()).strip("-")
    if not lens_id:
        raise HTTPException(status_code=400, detail="Invalid lens_id")
    if _db().get_lens(lens_id):
        raise HTTPException(status_code=409, detail="Lens already exists")
    return _row_to_lens(_db().create_lens(lens_id, payload.lens_name.strip(), payload.description.strip()))


@app.put("/api/lenses/{lens_id}", response_model=Lens)
def update_lens(lens_id: str, payload: LensUpdate, user=Depends(require_role("owner"))) -> Lens:
    del user
    if not _db().get_lens(lens_id):
        raise HTTPException(status_code=404, detail="Lens not found")
    try:
        row = _db().update_lens(
            lens_id,
            lens_name=payload.lens_name,
            description=payload.description,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=_safe_error_detail(error, "Lens not found"),
        ) from error
    return _row_to_lens(row)


@app.get("/api/persona/presets", response_model=List[PersonaPresetSummary])
def get_persona_presets() -> List[PersonaPresetSummary]:
    return [
        PersonaPresetSummary(
            id=preset.id,
            name=preset.name,
            nickname=preset.nickname or None,
            description=preset.description,
            tagline=preset.tagline,
            val_bro_prof=preset.val_bro_prof,
            val_dipl_snark=preset.val_dipl_snark,
            val_pass_auto=preset.val_pass_auto,
            identity_blurb=preset.identity_blurb,
            behavioral_anchor=preset.behavioral_anchor,
            typing_phrases=list(preset.typing_phrases),
            composer_placeholders=list(preset.composer_placeholders),
            welcome_greeting=preset.welcome_greeting,
            welcome_starters=list(preset.welcome_starters),
            review_prompt_templates=dict(preset.review_prompt_templates),
            accent_hue=preset.accent_hue,
        )
        for preset in list_presets()
    ]


@app.get("/api/persona/preview", response_model=PersonaPreviewResponse)
def get_persona_preview(
    persona_identity: Optional[str] = None,
    val_bro_prof: Optional[float] = None,
    val_dipl_snark: Optional[float] = None,
    val_pass_auto: Optional[float] = None,
    persona_preset_id: Optional[str] = None,
    persona_prompt_override: Optional[str] = None,
    curator_name: Optional[str] = None,
) -> PersonaPreviewResponse:
    row = _db().get_persona()
    if not row:
        _db().ensure_seed_data()
        row = _db().get_persona()
    base = persona_row_to_dict(row)
    draft = {
        **base,
        "curator_name": curator_name if curator_name is not None else base.get("curator_name"),
        "persona_identity": persona_identity if persona_identity is not None else base.get("persona_identity"),
        "val_bro_prof": val_bro_prof if val_bro_prof is not None else base.get("val_bro_prof"),
        "val_dipl_snark": val_dipl_snark if val_dipl_snark is not None else base.get("val_dipl_snark"),
        "val_pass_auto": val_pass_auto if val_pass_auto is not None else base.get("val_pass_auto"),
        "persona_preset_id": persona_preset_id if persona_preset_id is not None else base.get("persona_preset_id"),
        "persona_prompt_override": (
            persona_prompt_override
            if persona_prompt_override is not None
            else base.get("persona_prompt_override")
        ),
    }
    mode = derive_persona_mode(draft)
    behavioral = build_rendered_behavioral_prompt(draft)
    assembled = build_assembled_persona_prompt(draft)
    return PersonaPreviewResponse(
        persona_mode=mode,
        behavioral_prompt=behavioral,
        assembled_prompt=assembled,
    )


@app.get("/api/persona", response_model=PersonaMetrics)
def get_persona() -> PersonaMetrics:
    row = _db().get_persona()
    if not row:
        _db().ensure_seed_data()
        row = _db().get_persona()
    if not row:
        raise HTTPException(status_code=500, detail="Persona seed failed")
    return _row_to_persona(row)


@app.put("/api/persona", response_model=PersonaMetrics)
def put_persona(payload: PersonaMetricsUpdate, user=Depends(require_role("owner"))) -> PersonaMetrics:
    del user
    db = _db()
    provided = payload.model_fields_set
    clear_override = payload.clear_persona_override
    override = payload.persona_prompt_override

    if override is not None and not str(override).strip():
        clear_override = True
        override = None

    identity = payload.persona_identity if "persona_identity" in provided else None
    bro = payload.val_bro_prof if "val_bro_prof" in provided else None
    snark = payload.val_dipl_snark if "val_dipl_snark" in provided else None
    auto = payload.val_pass_auto if "val_pass_auto" in provided else None
    preset_id = payload.persona_preset_id if "persona_preset_id" in provided else None

    if payload.apply_preset:
        preset = get_preset(payload.apply_preset)
        if not preset:
            raise HTTPException(status_code=400, detail=f"Unknown persona preset: {payload.apply_preset}")
        preset_id = preset.id
        bro = preset.val_bro_prof
        snark = preset.val_dipl_snark
        auto = preset.val_pass_auto
        current = db.get_persona()
        if identity is None and current and not str(current["persona_identity"] or "").strip():
            identity = preset.identity_blurb
        clear_override = True

    slider_changed = any(value is not None for value in (bro, snark, auto))
    if slider_changed and not clear_override:
        current = db.get_persona()
        if current and str(current["persona_prompt_override"] or "").strip():
            raise HTTPException(
                status_code=409,
                detail="Custom behavioral prompt is active. Confirm slider change with clear_persona_override=true.",
            )

    upsert_kwargs: dict[str, Any] = {}
    if payload.curator_name is not None:
        upsert_kwargs["curator_name"] = payload.curator_name
    if identity is not None:
        upsert_kwargs["persona_identity"] = identity
    if bro is not None:
        upsert_kwargs["val_bro_prof"] = bro
    if snark is not None:
        upsert_kwargs["val_dipl_snark"] = snark
    if auto is not None:
        upsert_kwargs["val_pass_auto"] = auto
    if preset_id is not None or "persona_preset_id" in provided or payload.apply_preset:
        upsert_kwargs["persona_preset_id"] = preset_id
    if clear_override:
        upsert_kwargs["clear_persona_override"] = True
    elif "persona_prompt_override" in provided:
        upsert_kwargs["persona_prompt_override"] = override

    row = db.upsert_persona(**upsert_kwargs)
    return _row_to_persona(row)


# --- Persona Templates (per-conversation persona selection) ---


@app.get("/api/personas", response_model=List[PersonaTemplate])
def list_personas(user=Depends(get_current_user_dep)) -> List[PersonaTemplate]:
    """List persona templates visible to the current user.

    Returns all builtin presets, all shared templates, and the user's own
    private templates.  The persona_id on each conversation thread references
    one of these templates.
    """
    templates = _db().list_persona_templates(user_id=user.id)
    user_default = _db().get_user_default_persona_id(user.id)
    return [
        PersonaTemplate(**{**t, "is_default": t["id"] == user_default})
        for t in templates
    ]


@app.post("/api/personas", response_model=PersonaTemplate)
def create_persona(
    payload: PersonaTemplateCreate,
    user=Depends(get_current_user_dep),
) -> PersonaTemplate:
    """Create a custom persona template.

    Owner-created templates are ``shared`` (visible to everyone);
    member-created templates are ``private`` (visible only to the creator).
    """
    visibility = "shared" if user.role == "owner" else "private"
    template = _db().create_persona_template(
        template_id=uuid.uuid4().hex,
        name=payload.name.strip(),
        visibility=visibility,
        owner_user_id=user.id,
        val_bro_prof=payload.val_bro_prof,
        val_dipl_snark=payload.val_dipl_snark,
        val_pass_auto=payload.val_pass_auto,
        val_depth=payload.val_depth,
        val_obscurity=payload.val_obscurity,
        val_verbosity=payload.val_verbosity,
        val_formality=payload.val_formality,
        system_prompt_override=payload.system_prompt_override,
        accent_color=payload.accent_color,
    )
    return PersonaTemplate(**template)


@app.put("/api/personas/{persona_id}", response_model=PersonaTemplate)
def update_persona_template(
    persona_id: str,
    payload: PersonaTemplateUpdate,
    user=Depends(get_current_user_dep),
) -> PersonaTemplate:
    """Update a custom persona template (owner of that persona only; builtins immutable)."""
    db = _db()
    existing = db.get_persona_template(persona_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Persona not found")
    if existing["visibility"] == "builtin":
        raise HTTPException(status_code=403, detail="Built-in personas are immutable")
    if existing["owner_user_id"] != user.id and user.role != "owner":
        raise HTTPException(status_code=403, detail="Only the persona owner can edit this persona")
    try:
        updated = db.update_persona_template(
            persona_id,
            name=payload.name,
            val_bro_prof=payload.val_bro_prof,
            val_dipl_snark=payload.val_dipl_snark,
            val_pass_auto=payload.val_pass_auto,
            val_depth=payload.val_depth,
            val_obscurity=payload.val_obscurity,
            val_verbosity=payload.val_verbosity,
            val_formality=payload.val_formality,
            system_prompt_override=payload.system_prompt_override,
            accent_color=payload.accent_color,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=_safe_error_detail(error, "Persona update failed")) from error
    return PersonaTemplate(**updated)


@app.delete("/api/personas/{persona_id}")
def delete_persona(
    persona_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, bool]:
    """Delete a custom persona template (owner only; builtins cannot be deleted)."""
    db = _db()
    existing = db.get_persona_template(persona_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Persona not found")
    if existing["visibility"] == "builtin":
        raise HTTPException(status_code=403, detail="Built-in personas cannot be deleted")
    if existing["owner_user_id"] != user.id and user.role != "owner":
        raise HTTPException(status_code=403, detail="Only the persona owner can delete this persona")
    try:
        db.delete_persona_template(persona_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=_safe_error_detail(error, "Persona deletion failed")) from error
    return {"deleted": True}


@app.put("/api/personas/{persona_id}/default")
def set_default_persona(
    persona_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Set a persona template as the user's default for new conversations."""
    from projectionist.persona.curators import is_youth_friendly_curator

    db = _db()
    if getattr(user, "is_youth", False) and not is_youth_friendly_curator(persona_id):
        raise HTTPException(
            status_code=403,
            detail="Youth accounts use a youth-friendly curator set by the household owner.",
        )
    template = db.get_persona_template(persona_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Persona not found")
    db.set_user_default_persona(user.id, persona_id)
    return {"default_persona_id": persona_id, "persona": PersonaTemplate(**{**template, "is_default": True})}


@app.get("/api/system-config")
def get_system_config(user=Depends(require_role("owner"))) -> Dict[str, str]:
    del user
    return _db().get_all_config()


@app.put("/api/system-config")
def put_system_config(
    payload: SystemConfigUpdate,
    user=Depends(require_role("owner")),
) -> Dict[str, str]:
    del user
    if not payload.values:
        raise HTTPException(status_code=400, detail="No config values provided")
    db = _db()
    for key, value in payload.values.items():
        key_clean = str(key).strip()
        if not key_clean:
            continue
        db.set_config(key_clean, str(value))
        if key_clean == "curator_name":
            db.upsert_persona(curator_name=str(value))
        if key_clean == "active_lens_id":
            try:
                db.set_active_lens_id(str(value))
            except ValueError as error:
                raise HTTPException(
                    status_code=404,
                    detail=_safe_error_detail(error, "Lens not found"),
                ) from error
    return db.get_all_config()


@app.get("/api/title/{media_type}/{item_id}")
def title_detail(
    media_type: str,
    item_id: str,
    id_type: str = "tmdb",
    enrich: bool = True,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    settings = _settings()
    db = _db()
    kwargs: Dict[str, Any] = {"media_type": media_type, "enrich": enrich}
    if id_type == "rating_key":
        kwargs["rating_key"] = item_id
    elif media_type == "show" and id_type == "tvdb":
        kwargs["tvdb_id"] = int(item_id)
    else:
        kwargs["tmdb_id"] = int(item_id)
    detail = get_title_detail(db, settings, **kwargs)
    dumped = detail.model_dump()
    from projectionist.youth.apply import title_allowed_for_user

    if not title_allowed_for_user(dumped, user=user, settings=settings, db=db):
        raise HTTPException(status_code=404, detail="Title not available")
    from projectionist.engine.caption_prep import note_caption_titles

    rating_key = str(dumped.get("rating_key") or "").strip()
    if rating_key:
        note_caption_titles([rating_key], data_dir=DATA_DIR, reason="title")
    from projectionist.library.title_member_context import attach_title_member_context

    attach_title_member_context(
        db,
        settings,
        dumped,
        user=user,
        data_dir=DATA_DIR,
    )
    payload = _sanitize_library_payload(dumped, user)
    from projectionist.library.tonight_programme import attach_title_accent

    return attach_title_accent(payload, DATA_DIR)


def _relation_seed_row(db, media_type: str, item_id: str, id_type: str):
    try:
        if id_type == "rating_key":
            row = db.library_item_by_rating_key(item_id)
        elif media_type == "show" and id_type == "tvdb":
            row = db.library_item_by_tvdb(int(item_id))
        else:
            row = db.library_item_by_tmdb(int(item_id), media_type)
    except (TypeError, ValueError):
        raise HTTPException(status_code=404, detail="Title not found") from None
    if row is None or str(row["media_type"] or "") != media_type:
        raise HTTPException(status_code=404, detail="Title not found")
    return row


def _member_relation_payload(payload: Dict[str, Any], *, user, settings: Settings) -> Dict[str, Any]:
    from projectionist.youth.apply import title_allowed_for_user

    items = [
        edge
        for edge in payload.get("items", [])
        if title_allowed_for_user(edge.get("peer", {}), user=user, settings=settings, db=_db())
    ]
    return _sanitize_library_payload(
        {
            **payload,
            "items": items,
            "returned": len(items),
        },
        user,
    )


@app.get("/api/title/{media_type}/{item_id}/relations")
def title_relations(
    media_type: str,
    item_id: str,
    id_type: str = "tmdb",
    relation: Optional[
        Literal["collection", "shared_crew", "neighbor", "directed_by", "written_by"]
    ] = None,
    limit: int = Query(default=25, ge=1, le=50),
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    db = _db()
    settings = _settings()
    seed = _relation_seed_row(db, media_type, item_id, id_type)
    from projectionist.youth.apply import title_allowed_for_user

    if not title_allowed_for_user(dict(seed), user=user, settings=settings, db=db):
        raise HTTPException(status_code=404, detail="Title not found")
    payload = list_relations_for_item(
        db,
        int(seed["id"]),
        relation=relation,
        limit=limit,
    )
    return _member_relation_payload(payload, user=user, settings=settings)


@app.get("/api/title/{media_type}/{item_id}/relations/walk")
def title_relations_walk(
    media_type: str,
    item_id: str,
    id_type: str = "tmdb",
    relation: Optional[
        Literal["collection", "shared_crew", "neighbor", "directed_by", "written_by"]
    ] = None,
    depth: int = Query(default=1, ge=1, le=2),
    limit: int = Query(default=25, ge=1, le=50),
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    db = _db()
    settings = _settings()
    seed = _relation_seed_row(db, media_type, item_id, id_type)
    from projectionist.youth.apply import title_allowed_for_user

    if not title_allowed_for_user(dict(seed), user=user, settings=settings, db=db):
        raise HTTPException(status_code=404, detail="Title not found")
    payload = walk_relations(
        db,
        int(seed["id"]),
        relation=relation,
        depth=depth,
        limit=limit,
    )
    return _member_relation_payload(payload, user=user, settings=settings)


def _library_titles_for_person_payload(
    db,
    *,
    person_id: Optional[int] = None,
    tmdb_person_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    rows = db.list_library_titles_for_person(
        person_id=person_id,
        tmdb_person_id=tmdb_person_id,
    )
    items: List[Dict[str, Any]] = []
    for row in rows:
        card = row_to_title_card(row)
        payload = card.model_dump()
        payload["id"] = int(row["id"]) if row["id"] is not None else None
        payload["department"] = str(row["department"] or "") if "department" in row.keys() else ""
        payload["job"] = str(row["job"] or "") if "job" in row.keys() else ""
        payload["character"] = str(row["character"] or "") if "character" in row.keys() else ""
        items.append(payload)
    return items


def _find_person_by_name(db, name: str):
    pattern = f"%{name.lower()}%"
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT id, tmdb_person_id, name, profile_url FROM people
            WHERE lower(name) LIKE ?
              AND EXISTS (SELECT 1 FROM credits WHERE person_id = people.id)
            ORDER BY CASE WHEN lower(name) = ? THEN 0 ELSE 1 END, name
            LIMIT 1
            """,
            (pattern, name.lower()),
        ).fetchone()


@app.get("/api/person/resolve")
def person_resolve(
    name: str = "",
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    cleaned = str(name or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="name is required")
    db = _db()
    person = _find_person_by_name(db, cleaned)
    if person is not None and person["tmdb_person_id"] is not None:
        return _sanitize_library_payload(
            {
                "name": str(person["name"] or cleaned),
                "tmdb_person_id": int(person["tmdb_person_id"]),
                "person_id": int(person["id"]),
                "library_only": False,
            },
            user,
        )

    titles: List[Dict[str, Any]] = []
    person_id = int(person["id"]) if person is not None else None
    person_name = str(person["name"] or cleaned) if person is not None else cleaned
    if person_id is not None:
        titles = _library_titles_for_person_payload(db, person_id=person_id)
    if not titles:
        # Fall back to facet cast/directors query when no credit rows / no people match.
        for facet_key in ("cast", "directors"):
            result = query_library(
                db,
                _apply_youth_filters(
                    filters_from_mapping({facet_key: cleaned, "limit": 50}),
                    user,
                ),
            )
            items = list(result.get("items") or [])
            if items:
                titles = items
                break

    if person is None and not titles:
        raise HTTPException(status_code=404, detail="Person not found")

    return _sanitize_library_payload(
        {
            "name": person_name,
            "tmdb_person_id": None,
            "person_id": person_id,
            "library_only": True,
            "titles": titles,
            "returned": len(titles),
        },
        user,
    )


def _person_by_own_number(db, person_id: int, user) -> Dict[str, Any]:
    """A person page from the library alone: name, photo and the titles owned."""
    with db.connect() as conn:
        person = conn.execute(
            "SELECT id, name, profile_url FROM people WHERE id = ?", (person_id,)
        ).fetchone()
    titles = _library_titles_for_person_payload(db, person_id=person_id) if person else []
    if not titles:
        raise HTTPException(status_code=404, detail="Person not found")
    jobs = [str(item.get("department") or "") for item in titles]
    owned = {(i.get("media_type"), i.get("rating_key") or i.get("title")) for i in titles}
    payload = {
        "tmdb_person_id": None,
        "person_id": person_id,
        "name": str(person["name"]),
        "biography": "",
        "birthday": None,
        "deathday": None,
        "place_of_birth": None,
        "profile_url": str(person["profile_url"] or ""),
        "known_for_department": max(set(jobs), key=jobs.count),
        "titles": titles,
        "returned": len(titles),
        "filmography_total": None,
        "library_owned_pct": None,
        "beyond_count": None,
        "in_library_count": len(owned),
    }
    from projectionist.library.person_member import attach_person_member_context

    attach_person_member_context(db, _settings(), user, payload)
    return _sanitize_library_payload(payload, user)


@app.get("/api/person/{person_ref}")
def person_detail(
    person_ref: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """``p12`` is our own number for a person. A bare number is an older, TMDB one."""
    settings = _settings()
    db = _db()
    own = person_ref[1:] if person_ref.startswith("p") else ""
    if own.isdigit():
        return _person_by_own_number(db, int(own), user)
    if not person_ref.isdigit():
        raise HTTPException(status_code=404, detail="Person not found")
    tmdb_person_id = int(person_ref)
    tmdb_payload: Dict[str, Any] = {}
    filmography_total: Optional[int] = None
    beyond_total: Optional[int] = None
    if settings.tmdb_api_key:
        try:
            client = TMDBClient(settings.tmdb_api_key)
            raw = client.person_details(
                tmdb_person_id,
                append_to_response="combined_credits",
            )
            if isinstance(raw, dict) and raw.get("id"):
                tmdb_payload = {
                    "tmdb_person_id": int(raw.get("id") or tmdb_person_id),
                    "name": str(raw.get("name") or "").strip(),
                    "biography": str(raw.get("biography") or "").strip(),
                    "birthday": str(raw.get("birthday") or "").strip() or None,
                    "deathday": str(raw.get("deathday") or "").strip() or None,
                    "place_of_birth": str(raw.get("place_of_birth") or "").strip() or None,
                    "profile_url": client.profile_url(raw.get("profile_path"), size="w342"),
                    "known_for_department": str(raw.get("known_for_department") or "").strip(),
                }
                filmography_total = TMDBClient.filmography_total_from_combined_credits(raw)
                from projectionist.library.person_beyond import beyond_count

                beyond_total = beyond_count(
                    raw.get("combined_credits"),
                    owned_movies=db.owned_tmdb_ids("movie"),
                    owned_shows=db.owned_tmdb_ids("show"),
                )
        except RuntimeError:
            tmdb_payload = {}

    titles = _library_titles_for_person_payload(db, tmdb_person_id=tmdb_person_id)
    if not tmdb_payload and not titles:
        raise HTTPException(status_code=404, detail="Person not found")

    if not tmdb_payload:
        # Local-only person known via credits.
        with db.connect() as conn:
            local = conn.execute(
                """
                SELECT id, name, profile_url FROM people
                WHERE tmdb_person_id = ?
                LIMIT 1
                """,
                (int(tmdb_person_id),),
            ).fetchone()
        tmdb_payload = {
            "tmdb_person_id": int(tmdb_person_id),
            "name": str(local["name"] or "Unknown") if local else "Unknown",
            "biography": "",
            "birthday": None,
            "deathday": None,
            "place_of_birth": None,
            "profile_url": str(local["profile_url"] or "") if local else "",
            "known_for_department": "",
        }

    # Dedupe library titles that appear under multiple credit roles.
    unique_library = {
        (item.get("media_type"), item.get("tmdb_id") or item.get("rating_key") or item.get("title"))
        for item in titles
    }
    in_library_count = len(unique_library)
    library_owned_pct = None
    if filmography_total and filmography_total > 0:
        library_owned_pct = min(100, round((in_library_count / filmography_total) * 100))

    payload = {
        **tmdb_payload,
        "titles": titles,
        "returned": len(titles),
        "in_library_count": in_library_count,
        "filmography_total": filmography_total,
        "library_owned_pct": library_owned_pct,
        # Credits TMDB lists that the library does not have. None: TMDB is not
        # connected, so the page offers no Search beyond.
        "beyond_count": beyond_total,
    }
    from projectionist.library.person_member import attach_person_member_context

    attach_person_member_context(db, settings, user, payload)
    return _sanitize_library_payload(payload, user)


def _resolve_library_row_for_title(
    db,
    *,
    media_type: str,
    item_id: str,
    id_type: str = "tmdb",
):
    if id_type == "rating_key":
        return db.library_item_by_rating_key(str(item_id))
    if media_type == "show" and id_type == "tvdb":
        return db.library_item_by_tvdb(int(item_id))
    return db.library_item_by_tmdb(int(item_id), media_type)


@app.get("/api/title/{media_type}/{item_id}/neighbors")
def title_neighbors(
    media_type: str,
    item_id: str,
    id_type: str = "tmdb",
    mode: str = "similar",
    limit: int = 12,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Return cached plot neighbors for a library title, or an empty list."""
    db = _db()
    row = _resolve_library_row_for_title(
        db, media_type=media_type, item_id=item_id, id_type=id_type
    )
    if row is None:
        return _sanitize_library_payload({"items": [], "total": 0}, user)
    from projectionist.youth.apply import title_allowed_for_user

    if not title_allowed_for_user(dict(row), user=user, settings=_settings(), db=db):
        raise HTTPException(status_code=404, detail="Title not available")
    seed_id = int(row["id"])
    capped = min(max(1, int(limit or 12)), 24)
    payload = neighbors_payload(db, seed_id, mode=mode, limit=capped)
    items: List[Dict[str, Any]] = []
    for item in payload.get("items") or []:
        genres = item.get("genres") or []
        if not isinstance(genres, list):
            genres = []
        score = float(item.get("score") or 0)
        year = item.get("year")
        tmdb_id = item.get("tmdb_id")
        tvdb_id = item.get("tvdb_id")
        entry: Dict[str, Any] = {
            "media_type": str(item.get("media_type") or media_type),
            "title": str(item.get("title") or ""),
            "year": int(year) if year is not None else None,
            "tmdb_id": int(tmdb_id) if tmdb_id is not None else None,
            "tvdb_id": int(tvdb_id) if tvdb_id is not None else None,
            "rating_key": str(item.get("rating_key") or ""),
            "poster_url": str(item.get("poster_url") or ""),
            "overview": str(item.get("overview") or item.get("summary") or ""),
            "genres": [str(genre) for genre in genres if genre],
            "in_library": True,
            "score": score,
            "match_score": float(item.get("match_score") or score),
        }
        if item.get("plot_link"):
            entry["plot_link"] = str(item["plot_link"])
        items.append(entry)
    return _sanitize_library_payload({"items": items, "total": len(items)}, user)


def _caller_autoconfirms_adds(user: Any) -> bool:
    return authz.caller_autoconfirms_adds(
        _db(),
        _settings(),
        user_id=getattr(user, "id", None),
        role=getattr(user, "role", None),
        is_youth=bool(getattr(user, "is_youth", False)),
    )


@app.post("/api/actions/propose")
def propose_action(payload: Dict[str, Any], user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    import uuid as uuid_mod

    scoped = _scoped_user_id(user)
    action = payload.get("action")
    denial = authz.pending_action_denial(
        str(action or ""),
        is_owner=authz.acts_as_owner(_settings(), user.role),
        is_youth=bool(getattr(user, "is_youth", False)),
        autoconfirm_adds=_caller_autoconfirms_adds(user),
    )
    if denial:
        raise HTTPException(status_code=403, detail=denial)
    if action == "add_radarr":
        settings = _settings()
        config_error = radarr_add_configuration_error(settings)
        if config_error:
            raise HTTPException(status_code=400, detail=config_error)
        client = RadarrClient(settings.radarr_url, settings.radarr_api_key)
        root_error = validate_arr_root_folder(
            "Radarr",
            resolve_radarr_root_folder(settings),
            client.root_folders(),
        )
        if root_error:
            raise HTTPException(status_code=400, detail=root_error)
        tmdb_id = int(payload["tmdb_id"])
        if _db().is_acquisition_excluded(media_type="movie", tmdb_id=tmdb_id):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{payload.get('title') or 'This title'} was removed with an "
                    "acquisition exclusion and will not be re-added"
                ),
            )
        existing = check_radarr_already_exists(
            client,
            tmdb_id,
            title=str(payload.get("title") or ""),
        )
        if existing:
            mark_in_radarr(_db(), tmdb_id, title=str(payload.get("title") or ""))
            logger.info(
                "Skipped add_radarr tmdb_id=%s title=%r — already in Radarr",
                tmdb_id,
                payload.get("title", ""),
            )
            return existing
        token = uuid_mod.uuid4().hex
        explicit_search = payload.get("search_for_movie")
        search_for_movie = resolve_radarr_search_for_movie(
            _db(),
            tmdb_id,
            explicit=None if explicit_search is None else bool(explicit_search),
        )
        _db().save_pending_action(
            token,
            "add_radarr",
            {
                "action": "add_radarr",
                "tmdb_id": tmdb_id,
                "title": payload.get("title", ""),
                "search_for_movie": search_for_movie,
            },
            user_id=scoped,
        )
        logger.info(
            "Proposed add_radarr tmdb_id=%s title=%r search_for_movie=%s token=%s",
            payload["tmdb_id"],
            payload.get("title", ""),
            search_for_movie,
            token[:8],
        )
        return {"confirmation_token": token, "search_for_movie": search_for_movie}
    if action == "add_sonarr":
        settings = _settings()
        config_error = sonarr_add_configuration_error(settings)
        if config_error:
            raise HTTPException(status_code=400, detail=config_error)
        client = SonarrClient(settings.sonarr_url, settings.sonarr_api_key)
        root_error = validate_arr_root_folder(
            "Sonarr",
            resolve_sonarr_root_folder(settings),
            client.root_folders(),
        )
        if root_error:
            raise HTTPException(status_code=400, detail=root_error)
        tvdb_id = int(payload["tvdb_id"])
        if _db().is_acquisition_excluded(media_type="show", tvdb_id=tvdb_id):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{payload.get('title') or 'This title'} was removed with an "
                    "acquisition exclusion and will not be re-added"
                ),
            )
        existing = check_sonarr_already_exists(
            client,
            tvdb_id,
            title=str(payload.get("title") or ""),
        )
        if existing:
            mark_in_sonarr(_db(), tvdb_id, title=str(payload.get("title") or ""))
            logger.info(
                "Skipped add_sonarr tvdb_id=%s title=%r — already in Sonarr",
                tvdb_id,
                payload.get("title", ""),
            )
            return existing
        token = uuid_mod.uuid4().hex
        _db().save_pending_action(
            token,
            "add_sonarr",
            {"action": "add_sonarr", "tvdb_id": tvdb_id, "title": payload.get("title", "")},
            user_id=scoped,
        )
        logger.info(
            "Proposed add_sonarr tvdb_id=%s title=%r token=%s",
            payload["tvdb_id"],
            payload.get("title", ""),
            token[:8],
        )
        return {"confirmation_token": token}
    if action == "request_seerr":
        settings = _settings()
        config_error = seerr_configuration_error(settings)
        if config_error:
            raise HTTPException(status_code=400, detail=config_error)
        media_type = str(payload.get("media_type") or "movie")
        tmdb_id = int(payload["tmdb_id"])
        token = uuid_mod.uuid4().hex
        pending = {
            "action": "request_seerr",
            "media_type": media_type,
            "tmdb_id": tmdb_id,
            "title": payload.get("title", ""),
        }
        if payload.get("tvdb_id") is not None:
            pending["tvdb_id"] = int(payload["tvdb_id"])
        rating = str(payload.get("content_rating") or "").strip()
        if rating:
            pending["content_rating"] = rating[:20]
        if settings.seerr.require_linked_user_for_requests and user.seerr_user_id is None:
            raise HTTPException(status_code=403, detail="Seerr account not linked for this user")
        if user.seerr_user_id is not None:
            pending["seerr_user_id"] = int(user.seerr_user_id)
        _db().save_pending_action(token, "request_seerr", pending, user_id=scoped)
        logger.info(
            "Proposed request_seerr tmdb_id=%s media_type=%s title=%r token=%s",
            tmdb_id,
            media_type,
            payload.get("title", ""),
            token[:8],
        )
        return {"confirmation_token": token}
    raise HTTPException(status_code=400, detail="Unknown action")


@app.get("/api/requests")
def list_seerr_requests(
    take: int = 20,
    skip: int = 0,
    filter: Optional[str] = None,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    settings = _settings()
    config_error = seerr_configuration_error(settings)
    if config_error:
        raise HTTPException(status_code=400, detail=config_error)
    client = SeerrClient(settings.seerr.url, settings.seerr.api_key)
    requested_by = None
    if settings.features.multi_user_enabled and user.role != "owner":
        if user.seerr_user_id is None:
            raise HTTPException(status_code=403, detail="Seerr account not linked for this user")
        requested_by = user.seerr_user_id
    try:
        return client.list_requests(take=take, skip=skip, filter=filter, requested_by=requested_by)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=_safe_error_detail(error, "Unable to reach Seerr \u2014 check connection settings"),
        ) from error


@app.post("/api/actions/confirm")
async def confirm_action(
    payload: ActionConfirmRequest,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    scoped = _scoped_user_id(user)
    if not payload.confirmed:
        _db().pop_pending_action(payload.token, user_id=scoped)
        logger.info("Action cancelled token=%s", payload.token[:8])
        return {"cancelled": True}
    try:
        settings = _settings()
        result = await execute_confirmed_action(
            _db(),
            settings,
            payload.token,
            user_id=scoped,
            actor_is_owner=authz.acts_as_owner(settings, user.role),
            actor_is_youth=bool(getattr(user, "is_youth", False)),
            actor_autoconfirms_adds=_caller_autoconfirms_adds(user),
        )
        logger.info("Action confirmed token=%s action=%s", payload.token[:8], result.get("action"))
        return {"ok": True, **result}
    except PermissionError as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=400,
            detail=_safe_error_detail(error, "Action confirmation failed"),
        ) from error


@app.get("/api/persona/typing-phrases")
def get_persona_typing_phrases() -> Dict[str, List[str]]:
    row = _db().get_persona()
    if not row:
        _db().ensure_seed_data()
        row = _db().get_persona()
    data = persona_row_to_dict(row)
    curator_name = str(data.get("curator_name") or "Curator")
    preset_id = str(data["persona_preset_id"]) if data.get("persona_preset_id") else None
    return {"phrases": typing_phrases_for(preset_id, curator_name)}


@app.get("/api/persona/ui-copy", response_model=PersonaUiCopy)
def get_persona_ui_copy() -> PersonaUiCopy:
    row = _db().get_persona()
    if not row:
        _db().ensure_seed_data()
        row = _db().get_persona()
    data = persona_row_to_dict(row)
    curator_name = str(data.get("curator_name") or "Curator")
    preset_id = str(data["persona_preset_id"]) if data.get("persona_preset_id") else None
    return PersonaUiCopy(**persona_ui_for(preset_id, curator_name))


@app.get("/api/engagement/summary")
def get_engagement_summary(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.engagement import engagement_summary

    youth = bool(getattr(user, "is_youth", False))
    return engagement_summary(_db(), user_id=str(user.id), youth_safe_only=youth)


@app.get("/api/journey/exploration")
def get_journey_exploration(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.journey.exploration import get_journey_exploration

    youth = bool(getattr(user, "is_youth", False))
    # SWR: library rails come from cache (durable); recompute runs in the background.
    return get_journey_exploration(_db(), user_id=str(user.id), youth_safe_only=youth)


@app.post("/api/engagement/courses/{list_id}/progress")
def post_course_progress(
    list_id: str,
    payload: CourseProgressUpdate,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    db = _db()
    progress = db.set_course_progress(
        str(user.id),
        list_id,
        payload.position,
        completed=payload.completed,
    )
    if payload.position > 0 or payload.completed:
        for badge in db.list_engagement_badges():
            criteria = badge.get("criteria") or {}
            if criteria.get("event") == "course_progress":
                db.award_badge(str(user.id), badge["id"])
    return progress


class SyllabusSessionUpdate(BaseModel):
    chat_session_id: Optional[str] = Field(default=None, max_length=64)
    completed: bool = False


@app.post("/api/syllabus/courses/{list_id}")
def start_course_syllabus(
    list_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Build (or return) a multi-session Scholar syllabus for a published course."""
    from projectionist.syllabus import build_syllabus_for_course

    try:
        return build_syllabus_for_course(_db(), user_id=str(user.id), list_id=list_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.get("/api/syllabus/courses/{list_id}")
def get_course_syllabus(
    list_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.syllabus import list_syllabus_sessions

    sessions = list_syllabus_sessions(_db(), user_id=str(user.id), list_id=list_id)
    return {"list_id": list_id, "sessions": sessions}


@app.post("/api/syllabus/sessions/{session_id}")
def update_syllabus_session(
    session_id: str,
    payload: SyllabusSessionUpdate,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.syllabus import mark_syllabus_session, syllabus_chat_prompt

    session = mark_syllabus_session(
        _db(),
        user_id=str(user.id),
        session_id=session_id,
        chat_session_id=payload.chat_session_id,
        completed=payload.completed,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Syllabus session not found")
    return {
        "session": session,
        "chat_prompt": syllabus_chat_prompt(session),
    }


class SyllabusPublishHandoffPayload(BaseModel):
    confirm: bool = False
    target: str = "plex"


@app.post("/api/syllabus/courses/{list_id}/publish-handoff")
def syllabus_publish_handoff_endpoint(
    list_id: str,
    payload: SyllabusPublishHandoffPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Confirm-gated syllabus → Plex or Projectionist collection publish."""
    from projectionist.syllabus.handoff import syllabus_publish_handoff

    try:
        return syllabus_publish_handoff(
            _db(),
            user_id=str(user.id),
            list_id=list_id,
            settings=_settings(),
            confirm=bool(payload.confirm),
            target=str(payload.target or "plex"),
            scoped_user_id=_scoped_user_id(user),
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


class AnniversaryLiveStarterPayload(BaseModel):
    confirm: bool = False
    motif_hint: str = ""


@app.post("/api/admin/live-channels/anniversary-starter")
def anniversary_live_starter_endpoint(
    payload: AnniversaryLiveStarterPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """On This Day → optional Live starter suggest (confirm-gated)."""
    from projectionist.syllabus.handoff import anniversary_live_starter_suggest

    settings = _settings()
    if not settings.features.live_channels_enabled:
        raise HTTPException(status_code=400, detail="Live Channels is not enabled")
    return anniversary_live_starter_suggest(
        _db(),
        settings=settings,
        owner_user_id=str(user.id),
        confirm=bool(payload.confirm),
        motif_hint=str(payload.motif_hint or ""),
    )


@app.get("/api/admin/backup/snapshot")
def admin_backup_snapshot_endpoint(
    user=Depends(require_role("owner")),
) -> Response:
    """WAL-safe settings.json + SQLite snapshot zip: every member's personal data."""
    from projectionist.web.backup import build_admin_snapshot_zip, record_household_backup

    body, filename, _meta = build_admin_snapshot_zip(DATA_DIR)
    record_household_backup(_db(), actor_id=str(user.id))
    return Response(
        content=body,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/taste")
def get_member_taste(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.taste import build_member_taste_payload

    user_id = str(user.id) if _settings().features.multi_user_enabled else str(user.id)
    return build_member_taste_payload(_db(), user_id=user_id)


@app.patch("/api/taste")
def patch_member_taste(
    payload: TasteClusterPatch,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.taste import build_member_taste_payload

    db = _db()
    user_id = str(user.id)
    updated = []
    for cluster in payload.clusters:
        try:
            updated.append(
                db.set_user_taste_weight(
                    user_id,
                    cluster.cluster_tag,
                    cluster.weight,
                    explicit_lock=cluster.explicit_lock if cluster.explicit_lock is not None else False,
                )
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Invalid taste cluster"),
            ) from error
    result = build_member_taste_payload(db, user_id=user_id)
    result["updated"] = updated
    return result


@app.delete("/api/taste/{cluster_tag}")
def delete_member_taste_cluster(
    cluster_tag: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    deleted = _db().delete_user_taste_weight(str(user.id), cluster_tag)
    if not deleted:
        raise HTTPException(status_code=404, detail="Taste cluster not found")
    from projectionist.taste import build_member_taste_payload

    return build_member_taste_payload(_db(), user_id=str(user.id))


class TasteQuizPayload(BaseModel):
    likes: List[str] = Field(default_factory=list, max_length=20)
    dislikes: List[str] = Field(default_factory=list, max_length=20)


@app.post("/api/taste/quiz")
def submit_taste_quiz(
    payload: TasteQuizPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Seed Phase 3 taste weights from a short genre/mood quiz."""
    from projectionist.taste import build_member_taste_payload

    db = _db()
    user_id = str(user.id)
    updated = []
    for tag in payload.likes:
        cleaned = str(tag or "").strip().lower()
        if not cleaned:
            continue
        try:
            # Quiz seeds are member overrides. Lock stays off unless they
            # check it on Taste settings — never a silent lens lock.
            updated.append(db.set_user_taste_weight(user_id, cleaned, 0.85, explicit_lock=False))
        except ValueError:
            continue
    for tag in payload.dislikes:
        cleaned = str(tag or "").strip().lower()
        if not cleaned:
            continue
        try:
            updated.append(db.set_user_taste_weight(user_id, cleaned, 0.15, explicit_lock=False))
        except ValueError:
            continue
    result = build_member_taste_payload(db, user_id=user_id)
    result["updated"] = updated
    return result


def _admin_job_or_409(snap: Dict[str, Any]) -> Dict[str, Any]:
    if snap.get("accepted") is False:
        raise HTTPException(
            status_code=409,
            detail=str(snap.get("message") or "That admin job is already running."),
        )
    return snap


@app.post("/api/admin/weekly-rail/generate")
def generate_member_weekly_rails(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Owner on-demand rebuild of member weekly For-you rails (background job)."""
    del user
    from projectionist.library.admin_batch_jobs import start_weekly_rail_job

    return _admin_job_or_409(start_weekly_rail_job(_db(), _settings()))


@app.get("/api/admin/weekly-rail/status")
def admin_weekly_rail_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import RAIL_KIND, build_status

    return build_status(RAIL_KIND, idle_message="Ready to rebuild")


@app.post("/api/admin/weekly-rail/cancel")
def admin_weekly_rail_cancel(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import RAIL_KIND, cancel_job

    return cancel_job(RAIL_KIND)


@app.post("/api/admin/weekly-newsletter/generate")
def generate_weekly_newsletters(
    payload: WeeklyNewsletterGeneratePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner on-demand weekly newsletter for self, selected members, or all opt-ins."""
    from projectionist.library.admin_batch_jobs import start_newsletter_job

    scope = payload.scope
    target_ids: Optional[List[str]]
    if scope == "self":
        target_ids = [str(user.id)]
    elif scope == "users":
        cleaned = [str(uid or "").strip() for uid in payload.user_ids if str(uid or "").strip()]
        if not cleaned:
            raise HTTPException(status_code=400, detail="Choose at least one member")
        db = _db()
        for uid in cleaned:
            if db.get_user(uid) is None:
                raise HTTPException(status_code=404, detail=f"User not found: {uid}")
        target_ids = cleaned
    elif scope == "all":
        target_ids = None
    else:
        raise HTTPException(status_code=400, detail=f"Unknown scope: {scope}")

    return _admin_job_or_409(
        start_newsletter_job(
            _db(),
            _settings(),
            scope=scope,
            user_ids=target_ids,
            owner_id=str(user.id),
        )
    )


@app.get("/api/admin/weekly-newsletter/status")
def admin_weekly_newsletter_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import NEWSLETTER_KIND, build_status

    return build_status(NEWSLETTER_KIND, idle_message="Ready to send")


@app.post("/api/admin/weekly-newsletter/cancel")
def admin_weekly_newsletter_cancel(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import NEWSLETTER_KIND, cancel_job

    return cancel_job(NEWSLETTER_KIND)


@app.get("/api/admin/watch-tracker/status")
def admin_watch_tracker_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Owner health for the watch ledger — no titles or identity keys."""
    del user
    from projectionist.watch_tracker.store import watch_tracker_status

    return watch_tracker_status(_db())


@app.post("/api/admin/watch-tracker/repair-identities")
def admin_repair_watch_identities(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Refresh Plex server-owner account aliases and attribute NULL ledger rows."""
    del user
    settings = _settings()
    if not str(settings.plex_url or "").strip() or not str(settings.plex_token or "").strip():
        return {"status": "skipped", "reason": "plex_not_configured"}
    from projectionist.watch_tracker.identity import sync_plex_watch_identities

    return sync_plex_watch_identities(
        _db(),
        plex_url=str(settings.plex_url or ""),
        plex_token=str(settings.plex_token or ""),
        repair=True,
    )

@app.get("/api/year-in-review/{year}")
def get_year_in_review(year: int, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Return the signed-in member's Year in Review (6-card contract + reel)."""
    if year < 2000 or year > 2100:
        raise HTTPException(status_code=400, detail="Invalid year")
    if str(getattr(user, "role", "") or "") == "guest":
        raise HTTPException(status_code=403, detail="Year in Review is for household members.")
    from projectionist.watch_tracker.rollups import build_year_rollup
    from projectionist.year_in_review import CONFIDENCE_NOTE, HONESTY_FOOTNOTE, REEL_SCHEMA_VERSION
    from projectionist.year_in_review.cards import (
        build_year_in_review_cards,
        scrub_reel_for_youth,
        year_availability,
    )
    from projectionist.year_in_review.chapters import assemble_chapters
    from projectionist.year_in_review.recap import build_recap
    from projectionist.year_in_review.signals import collect_social_signals
    from projectionist.year_in_review.snapshot import get_snapshot

    db = _db()
    settings = _settings()
    user_id = str(user.id)
    user_row = db.get_user(user_id)
    user_dict = db._row_to_user(user_row) if user_row is not None else {}
    member_name = (
        str(
            user_dict.get("preferred_name")
            or user_dict.get("display_name")
            or getattr(user, "preferred_name", None)
            or getattr(user, "display_name", None)
            or "Member"
        ).strip()
        or "Member"
    )
    availability = year_availability(year)
    snap = get_snapshot(db, user_id=user_id, year=year)
    if snap is not None and snap.get("status") == "empty":
        raise HTTPException(status_code=404, detail="Year in Review not available yet")

    if snap is None:
        if not availability["available"]:
            return {
                "year": year,
                "status": "not_open_yet",
                "available": False,
                "window_open": False,
                "opens_on": availability["opens_on"],
                "availability_reason": availability["reason"],
                "member_name": member_name,
                "generated_at": None,
                "cards": None,
                "reel": None,
            }
        rollup = build_year_rollup(db, user_id=user_id, year=year)
        if rollup.completion_count <= 0:
            return {
                "year": year,
                "status": "empty",
                "available": True,
                "window_open": True,
                "opens_on": availability["opens_on"],
                "availability_reason": None,
                "member_name": member_name,
                "generated_at": None,
                "cards": None,
                "reel": None,
            }
        signals = collect_social_signals(db, user_id=user_id, year=year)
        ctx = {"display_name": member_name, **signals}
        cards = build_year_in_review_cards(
            db,
            user=user,
            year=year,
            rollup=rollup,
            signals=signals,
            settings=settings,
        )
        reel = {
            "schema_version": REEL_SCHEMA_VERSION,
            "year": int(year),
            "user_id": user_id,
            "display_name": member_name,
            "status": "ready",
            "honesty": {
                "footnote": HONESTY_FOOTNOTE,
                "confidence_note": CONFIDENCE_NOTE,
            },
            "rollup": rollup.as_dict(),
            "recap": build_recap(rollup, ctx),
            "chapters": assemble_chapters(rollup, ctx),
            "path": f"/year-in-review/{int(year)}",
        }
        reel = scrub_reel_for_youth(db, reel, user=user, settings=settings)
        return {
            "year": year,
            "status": "ready",
            "available": True,
            "window_open": True,
            "opens_on": availability["opens_on"],
            "availability_reason": None,
            "member_name": member_name,
            "generated_at": None,
            "cards": cards,
            "reel": reel,
        }

    reel = dict(snap.get("reel") or {})
    rollup = build_year_rollup(db, user_id=user_id, year=year)
    signals = collect_social_signals(db, user_id=user_id, year=year)
    voice_meta = reel.get("voice") if isinstance(reel.get("voice"), dict) else {}
    recap_meta = reel.get("recap") if isinstance(reel.get("recap"), dict) else {}
    cards = build_year_in_review_cards(
        db,
        user=user,
        year=year,
        rollup=rollup,
        signals=signals,
        settings=settings,
        curator_name=str(voice_meta.get("curator_name") or "") or None,
        curator_quote=str(recap_meta.get("curator_note") or "") or None,
    )
    reel = scrub_reel_for_youth(db, reel, user=user, settings=settings)
    return {
        "year": year,
        "status": snap.get("status"),
        "available": True,
        "window_open": bool(availability["available"]),
        "opens_on": availability["opens_on"],
        "availability_reason": availability["reason"],
        "member_name": member_name,
        "generated_at": snap.get("generated_at"),
        "cards": cards,
        "reel": reel,
    }


@app.post("/api/admin/year-in-review/generate")
def generate_year_in_review(
    payload: YearInReviewGeneratePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Owner self-generate (and optionally notify) Year in Review for testing.

    Defaults to the current calendar year (YTD) so mid-year test sends have data;
    scheduled Jan drop still uses the prior year via the idle task.
    """
    from projectionist.library.admin_batch_jobs import start_year_in_review_job
    from projectionist.year_in_review.delivery import current_calendar_year

    year = int(payload.year) if payload.year else current_calendar_year()
    if payload.scope != "self":
        raise HTTPException(status_code=400, detail="v1 only supports scope=self")
    return _admin_job_or_409(
        start_year_in_review_job(
            _db(),
            _settings(),
            user_id=str(user.id),
            year=year,
            notify=bool(payload.notify),
            status_hint=payload.status_hint,
        )
    )


@app.get("/api/admin/year-in-review/status")
def admin_year_in_review_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import YIR_KIND, build_status

    return build_status(YIR_KIND, idle_message="Ready to generate")


@app.post("/api/admin/year-in-review/cancel")
def admin_year_in_review_cancel(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.admin_batch_jobs import YIR_KIND, cancel_job

    return cancel_job(YIR_KIND)


@app.get("/api/admin/radarr/owned-not-indexed")
def admin_radarr_owned_not_indexed(
    limit: int = 50,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """List Plex-owned movies missing from Radarr (in_radarr=false with a TMDB id)."""
    del user
    from projectionist.library.radarr_register import list_owned_not_indexed

    return list_owned_not_indexed(_db(), limit=limit)


@app.post("/api/admin/radarr/register-existing")
def admin_radarr_register_existing(
    payload: Optional[Dict[str, Any]] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Register Plex-owned movies into Radarr without starting download searches."""
    del user
    from projectionist.library.radarr_register import start_register_job

    body = payload or {}
    try:
        snap = start_register_job(
            _db(),
            _settings(),
            limit=int(body.get("limit") or 25),
            dry_run=bool(body.get("dry_run")),
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if snap.get("dry_run"):
        return snap
    return _admin_job_or_409(snap)


@app.get("/api/admin/radarr/register-existing/status")
def admin_radarr_register_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.radarr_register import build_status

    return build_status()


@app.post("/api/admin/radarr/register-existing/cancel")
def admin_radarr_register_cancel(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    del user
    from projectionist.library.radarr_register import cancel_register_job

    return cancel_register_job()


class SonarrMissingScanPayload(BaseModel):
    include_specials: bool = False


class SonarrMissingSearchPayload(BaseModel):
    episode_ids: Optional[List[int]] = None
    search_all: bool = False


def _require_sonarr_client() -> SonarrClient:
    settings = _settings()
    if not str(settings.sonarr_url or "").strip() or not str(settings.sonarr_api_key or "").strip():
        raise HTTPException(status_code=400, detail="Sonarr is not configured")
    return SonarrClient(settings.sonarr_url, settings.sonarr_api_key)


def _optional_sonarr_client() -> Optional[SonarrClient]:
    try:
        return _require_sonarr_client()
    except HTTPException:
        return None


@app.post("/api/admin/sonarr/missing/scan")
def admin_sonarr_missing_scan(
    payload: Optional[SonarrMissingScanPayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Start a background scan of aired+monitored Sonarr episodes with no file."""
    del user
    from projectionist.library.sonarr_missing import start_scan_job

    body = payload or SonarrMissingScanPayload()
    client = _require_sonarr_client()
    snap = start_scan_job(
        client,
        include_specials=bool(body.include_specials),
        data_dir=DATA_DIR,
    )
    if not snap.get("accepted"):
        raise HTTPException(
            status_code=409,
            detail=str(snap.get("message") or "A Sonarr missing job is already running."),
        )
    return snap


@app.get("/api/admin/sonarr/missing/status")
def admin_sonarr_missing_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Progress plus last scan summary (scan found M; Wanted lists N)."""
    del user
    from projectionist.library.sonarr_missing import build_status

    return build_status(data_dir=DATA_DIR, client=_optional_sonarr_client())


@app.post("/api/admin/sonarr/missing/search")
def admin_sonarr_missing_search(
    payload: Optional[SonarrMissingSearchPayload] = None,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Queue EpisodeSearch batches for scanned (or supplied) episode ids."""
    del user
    from projectionist.library.sonarr_missing import start_search_job

    body = payload or SonarrMissingSearchPayload()
    client = _require_sonarr_client()
    snap = start_search_job(
        client,
        episode_ids=body.episode_ids or [],
        search_all=bool(body.search_all),
        data_dir=DATA_DIR,
    )
    if not snap.get("accepted"):
        detail = str(snap.get("message") or "Could not start EpisodeSearch.")
        status = 409 if snap.get("busy") else 400
        raise HTTPException(status_code=status, detail=detail)
    return snap


@app.post("/api/admin/sonarr/missing/cancel")
def admin_sonarr_missing_cancel(user=Depends(require_role("owner"))) -> Dict[str, Any]:
    """Cancel remaining queued EpisodeSearch commands; leave started ones running."""
    del user
    from projectionist.library.sonarr_missing import cancel_remaining_searches

    client = _require_sonarr_client()
    return cancel_remaining_searches(client, data_dir=DATA_DIR)


@app.get("/api/watchlist", response_model=WatchlistListResponse)
def list_watchlist(
    enrich: bool = False,
    user=Depends(get_current_user_dep),
) -> WatchlistListResponse:
    from projectionist.web.lists_helpers import filter_watchlist_for_youth

    settings = _settings()
    user_id = user.id if settings.features.multi_user_enabled else None
    db = _db()
    items = db.list_watchlist_pins(user_id=user_id)
    if enrich and items:
        from projectionist.watchlist.curate import attach_watchlist_posters, enrich_watchlist_pins

        items = enrich_watchlist_pins(db, items)
        attach_watchlist_posters(db, items)
    items = filter_watchlist_for_youth(db, items, user=user, settings=settings)
    return WatchlistListResponse(
        items=[WatchlistPin(**item) for item in items],
        count=len(items),
    )


def _attach_watchlist_posters(db, items: List[Dict[str, Any]]) -> None:
    """Fill poster_url + year for enriched watchlist pins from the library index."""
    from projectionist.watchlist.curate import attach_watchlist_posters

    attach_watchlist_posters(db, items)


@app.get("/api/watchlist/sync")
def get_watchlist_sync(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    from projectionist.watchlist.plex_sync import get_watchlist_sync_status

    return get_watchlist_sync_status(_db(), _settings(), user_id=user.id)


@app.put("/api/watchlist/sync")
def put_watchlist_sync(
    payload: WatchlistSyncSettingsUpdate,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.watchlist.plex_sync import get_watchlist_sync_status, update_watchlist_sync_settings

    if payload.enabled is None and payload.pull_on_login is None and payload.push_on_pin is None:
        raise HTTPException(status_code=400, detail="No sync settings provided")
    try:
        update_watchlist_sync_settings(
            _db(),
            user_id=user.id,
            enabled=payload.enabled,
            pull_on_login=payload.pull_on_login,
            push_on_pin=payload.push_on_pin,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=_safe_error_detail(error, "Watchlist sync settings not found"),
        ) from error
    return get_watchlist_sync_status(_db(), _settings(), user_id=user.id)


@app.post("/api/watchlist/sync")
def run_watchlist_sync(
    payload: Optional[WatchlistSyncRequest] = None,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.watchlist.plex_sync import sync_watchlist_with_plex

    direction = (payload.direction if payload else "both") or "both"
    if direction not in {"both", "pull", "push"}:
        raise HTTPException(status_code=400, detail="direction must be both, pull, or push")
    return sync_watchlist_with_plex(
        _db(),
        _settings(),
        user_id=user.id,
        direction=direction,
    )


@app.post("/api/watchlist", response_model=WatchlistPin)
def add_watchlist_pin(
    payload: WatchlistCreate,
    background_tasks: BackgroundTasks,
    user=Depends(get_current_user_dep),
) -> WatchlistPin:
    from projectionist.watchlist.plex_sync import push_pin_to_plex

    if not payload.tmdb_id and not payload.tvdb_id:
        raise HTTPException(status_code=400, detail="tmdb_id or tvdb_id is required")
    settings = _settings()
    user_id = user.id if settings.features.multi_user_enabled else None
    try:
        pin = _db().add_watchlist_pin(
            pin_id=str(uuid.uuid4()),
            user_id=user_id,
            tmdb_id=payload.tmdb_id,
            tvdb_id=payload.tvdb_id,
            media_type=payload.media_type,
            title=payload.title.strip(),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=_safe_error_detail(error, "Invalid watchlist pin"),
        ) from error

    # Return the local pin immediately; reconcile with Plex Discover in the background.
    pin_snapshot = dict(pin)
    actor_user_id = user.id

    def _reconcile_push() -> None:
        try:
            push_result = push_pin_to_plex(_db(), _settings(), pin_snapshot, user_id=actor_user_id)
            plex_key = push_result.get("plex_rating_key")
            if plex_key and pin_snapshot.get("id"):
                _db().set_watchlist_pin_plex_rating_key(str(pin_snapshot["id"]), str(plex_key))
        except Exception:
            logger.debug("Watchlist background push-on-pin failed", exc_info=True)

    background_tasks.add_task(_reconcile_push)
    return WatchlistPin(**pin)


@app.delete("/api/watchlist/{pin_id}")
def delete_watchlist_pin(
    pin_id: str,
    background_tasks: BackgroundTasks,
    user=Depends(get_current_user_dep),
) -> Dict[str, bool]:
    from projectionist.watchlist.plex_sync import remove_pin_from_plex

    settings = _settings()
    user_id = user.id if settings.features.multi_user_enabled else None
    existing = _db().get_watchlist_pin(pin_id, user_id=user_id)
    if existing is None and user_id is not None:
        # Fallback for single-scope pins created before multi-user.
        existing = _db().get_watchlist_pin(pin_id)
    removed = _db().delete_watchlist_pin(pin_id, user_id=user_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Watchlist pin not found")
    if existing is not None:
        existing_snapshot = dict(existing)
        actor_user_id = user.id

        def _reconcile_remove() -> None:
            try:
                remove_pin_from_plex(_db(), _settings(), existing_snapshot, user_id=actor_user_id)
            except Exception:
                logger.debug("Watchlist background remove-from-plex failed", exc_info=True)

        background_tasks.add_task(_reconcile_remove)
    return {"removed": True}


@app.get("/api/lists", response_model=CuratedListCollectionResponse)
def list_curated_lists(
    source: Optional[str] = None,
    user=Depends(get_current_user_dep),
) -> CuratedListCollectionResponse:
    from projectionist.web.lists_helpers import enrich_curated_lists

    settings = _settings()
    user_id = user.id if settings.features.multi_user_enabled else None
    db = _db()
    raw = db.list_visible_curated_lists(user_id=user_id)
    items = enrich_curated_lists(db, raw, user=user, settings=settings, include_items=False)
    if source in {"mine", "shared", "curator"}:
        items = [item for item in items if item.get("source") == source]
    return CuratedListCollectionResponse(
        items=[CuratedList(**item) for item in items],
        count=len(items),
    )


@app.post("/api/lists", response_model=CuratedList)
def create_curated_list(
    payload: CuratedListCreate,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    from projectionist.web.lists_helpers import enrich_curated_lists

    settings = _settings()
    user_id = user.id if settings.features.multi_user_enabled else None
    curator_name = ""
    if payload.curator_name:
        if settings.features.multi_user_enabled and user.role != "owner":
            raise HTTPException(
                status_code=403, detail="Only the owner can create a curator list"
            )
        curator_name = payload.curator_name.strip()
    db = _db()
    try:
        created = db.create_curated_list(
            list_id=str(uuid.uuid4()),
            user_id=user_id,
            name=payload.name,
            description=payload.description or "",
            list_kind=payload.list_kind,
            curator_name=curator_name,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=_safe_error_detail(error, "Invalid list data"),
        ) from error
    enriched = enrich_curated_lists(db, [created], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


@app.get("/api/lists/{list_id}", response_model=CuratedList)
def get_curated_list(
    list_id: str,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    from projectionist.web.lists_helpers import enrich_curated_lists, resolve_list_access

    settings = _settings()
    db = _db()
    found = db.get_curated_list_by_id(list_id, include_items=True)
    if found is None:
        raise HTTPException(status_code=404, detail="List not found")
    access = resolve_list_access(
        db, found, user=user, multi_user=bool(settings.features.multi_user_enabled)
    )
    if not access["visible"]:
        raise HTTPException(status_code=404, detail="List not found")
    enriched = enrich_curated_lists(db, [found], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


@app.patch("/api/lists/{list_id}", response_model=CuratedList)
def update_curated_list(
    list_id: str,
    payload: CuratedListUpdate,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    from projectionist.web.lists_helpers import enrich_curated_lists, require_editable_list

    settings = _settings()
    if (
        payload.name is None
        and payload.description is None
        and payload.list_kind is None
        and payload.visibility is None
    ):
        raise HTTPException(status_code=400, detail="No list fields to update")
    db = _db()
    updated: Optional[Dict[str, Any]] = None
    # Publishing a list exposes it to household members — owner-only.
    if payload.visibility is not None:
        if settings.features.multi_user_enabled and user.role != "owner":
            raise HTTPException(
                status_code=403, detail="Only the owner can publish or unpublish a collection"
            )
        user_id = user.id if settings.features.multi_user_enabled else None
        try:
            updated = db.set_curated_list_visibility(
                list_id, user_id=user_id, visibility=payload.visibility
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400, detail=_safe_error_detail(error, "Invalid visibility")
            ) from error
        if updated is None:
            raise HTTPException(status_code=404, detail="List not found")
    target_id = list_id
    if payload.name is not None or payload.description is not None or payload.list_kind is not None:
        target, _access, _id_map = require_editable_list(
            db, list_id, user=user, settings=settings
        )
        target_id = str(target["id"])
        try:
            updated = db.update_curated_list(
                target_id,
                name=payload.name,
                description=payload.description,
                list_kind=payload.list_kind,
                skip_owner_check=True,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Invalid list update"),
            ) from error
        if updated is None:
            raise HTTPException(status_code=404, detail="List not found")
    assert updated is not None
    full = db.get_curated_list_by_id(target_id, include_items=True) or updated
    enriched = enrich_curated_lists(db, [full], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


@app.patch("/api/lists/{list_id}/items/{item_id}", response_model=CuratedListItem)
def update_curated_list_item(
    list_id: str,
    item_id: str,
    payload: CuratedListItemUpdate,
    user=Depends(get_current_user_dep),
) -> CuratedListItem:
    """Set an item's note and/or ordering position (owner or editor; curator lists copy on edit)."""
    from projectionist.web.lists_helpers import enrich_curated_lists, require_editable_list

    settings = _settings()
    if (
        payload.note is None
        and payload.position is None
        and payload.group_title is None
        and payload.group_subtitle is None
    ):
        raise HTTPException(status_code=400, detail="No item fields to update")
    db = _db()
    target, _access, id_map = require_editable_list(db, list_id, user=user, settings=settings)
    target_id = str(target["id"])
    resolved_item_id = id_map.get(item_id, item_id)
    try:
        item = db.update_curated_list_item(
            target_id,
            resolved_item_id,
            note=payload.note,
            position=payload.position,
            group_title=payload.group_title,
            group_subtitle=payload.group_subtitle,
            skip_owner_check=True,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400, detail=_safe_error_detail(error, "Invalid list item update")
        ) from error
    if item is None:
        raise HTTPException(status_code=404, detail="List item not found")
    full = db.get_curated_list_by_id(target_id, include_items=True)
    if full is not None:
        enriched = enrich_curated_lists(db, [full], user=user, settings=settings, include_items=True)[0]
        for candidate in enriched.get("items") or []:
            if candidate["id"] == item["id"]:
                return CuratedListItem(**candidate)
    return CuratedListItem(**item)


@app.get("/api/collections", response_model=CuratedListCollectionResponse)
def list_published_collections(
    user=Depends(get_current_user_dep),
) -> CuratedListCollectionResponse:
    """Household-visible published collections/courses (any signed-in member)."""
    from projectionist.web.lists_helpers import enrich_curated_lists

    settings = _settings()
    db = _db()
    raw = db.list_published_lists()
    items = enrich_curated_lists(db, raw, user=user, settings=settings, include_items=False)
    return CuratedListCollectionResponse(
        items=[CuratedList(**item) for item in items],
        count=len(items),
    )


@app.get("/api/collections/{list_id}", response_model=CuratedList)
def get_published_collection(
    list_id: str,
    user=Depends(get_current_user_dep),
) -> CuratedList:
    from projectionist.web.lists_helpers import enrich_curated_lists

    settings = _settings()
    db = _db()
    found = db.get_published_list(list_id, include_items=True)
    if found is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    enriched = enrich_curated_lists(db, [found], user=user, settings=settings, include_items=True)[0]
    return CuratedList(**enriched)


@app.delete("/api/lists/{list_id}")
def delete_curated_list(
    list_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, bool]:
    from projectionist.web.lists_helpers import resolve_list_access

    settings = _settings()
    multi_user = bool(settings.features.multi_user_enabled)
    db = _db()
    raw = db.get_curated_list_by_id(list_id, include_items=False)
    if raw is None:
        raise HTTPException(status_code=404, detail="List not found")
    access = resolve_list_access(db, raw, user=user, multi_user=multi_user)
    if not access["visible"]:
        raise HTTPException(status_code=404, detail="List not found")
    can_delete = access["owns_row"] or (
        access["is_uncopied_curator"] and (not multi_user or user.role == "owner")
    )
    if not can_delete:
        raise HTTPException(status_code=403, detail="Only the list owner can delete this list")
    owner_uid = str(raw["user_id"]) if raw.get("user_id") is not None else None
    removed = db.delete_curated_list(list_id, user_id=owner_uid)
    if not removed:
        raise HTTPException(status_code=404, detail="List not found")
    return {"removed": True}


@app.post("/api/lists/{list_id}/items", response_model=CuratedListItem)
def add_curated_list_item(
    list_id: str,
    payload: CuratedListItemCreate,
    user=Depends(get_current_user_dep),
) -> CuratedListItem:
    from projectionist.web.lists_helpers import enrich_curated_lists, require_editable_list

    if not payload.tmdb_id and not payload.tvdb_id:
        raise HTTPException(status_code=400, detail="tmdb_id or tvdb_id is required")
    settings = _settings()
    db = _db()
    target, _access, _id_map = require_editable_list(db, list_id, user=user, settings=settings)
    target_id = str(target["id"])
    actor_uid = str(user.id) if settings.features.multi_user_enabled else None
    try:
        item = db.add_curated_list_item(
            item_id=str(uuid.uuid4()),
            list_id=target_id,
            user_id=actor_uid,
            tmdb_id=payload.tmdb_id,
            tvdb_id=payload.tvdb_id,
            media_type=payload.media_type,
            title=payload.title.strip(),
            library_item_id=payload.library_item_id,
            note=payload.note or "",
            added_by_user_id=actor_uid,
            skip_owner_check=True,
        )
    except ValueError as error:
        is_not_found = "not found" in str(error).lower()
        status = 404 if is_not_found else 400
        context = "List not found" if is_not_found else "Invalid list item"
        raise HTTPException(
            status_code=status,
            detail=_safe_error_detail(error, context),
        ) from error
    full = db.get_curated_list_by_id(target_id, include_items=True)
    if full is not None:
        enriched = enrich_curated_lists(db, [full], user=user, settings=settings, include_items=True)[0]
        for candidate in enriched.get("items") or []:
            if candidate["id"] == item["id"]:
                return CuratedListItem(**candidate)
    return CuratedListItem(**item)


_AUTO_REPAIR_CODES = {"wrong_language", "bad_video", "bad_audio"}


def _run_media_issue_repair(issue: Dict[str, Any]) -> Dict[str, Any]:
    """Execute only documented, identity-bound *arr actions and persist an honest outcome."""
    from projectionist.library.bad_media import BadMediaError, mark_bad_media_for_issue

    db = _db()
    now = time.time()
    code = str(issue["code"])
    if code not in _AUTO_REPAIR_CODES:
        updated = db.update_media_issue(
            issue["id"], status="approved", repair_action="skipped",
            repair_log_entry={"at": now, "outcome": "skipped", "reason": "No safe repair playbook for this issue code."},
        )
        assert updated is not None
        return updated
    settings = _settings()
    try:
        result = mark_bad_media_for_issue(db, settings, issue)
        updated = db.update_media_issue(
            issue["id"], status="resolved", repair_action=str(result.get("action") or "replace"),
            repair_log_entry={
                "at": now,
                "outcome": "started",
                "action": result.get("action"),
                "command": result.get("command"),
                "files_removed": result.get("files_removed"),
            },
        )
    except BadMediaError as error:
        updated = db.update_media_issue(
            issue["id"], status="approved", repair_action="skipped",
            repair_log_entry={"at": now, "outcome": "skipped", "reason": str(error)},
        )
    except Exception as error:
        logger.warning("Media issue repair failed for %s", issue["id"], exc_info=True)
        updated = db.update_media_issue(
            issue["id"], status="approved", repair_action="failed",
            repair_log_entry={"at": now, "outcome": "failed", "reason": _safe_error_detail(error, "Repair request failed")},
        )
    assert updated is not None
    return updated


@app.post("/api/media-issues", response_model=MediaIssue)
def create_media_issue(payload: MediaIssueCreate, user=Depends(get_current_user_dep)) -> MediaIssue:
    reporter_user_id = user.id if _settings().features.multi_user_enabled else None
    try:
        issue = _db().create_media_issue(
            issue_id=str(uuid.uuid4()), reporter_user_id=reporter_user_id,
            rating_key=payload.rating_key, tmdb_id=payload.tmdb_id, tvdb_id=payload.tvdb_id,
            media_type=payload.media_type, title=payload.title, code=payload.code, note=payload.note,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=_safe_error_detail(error, "Invalid media issue")) from error
    configured = {str(code).strip() for code in _settings().auto_repair_issue_codes}
    if payload.code in _AUTO_REPAIR_CODES and payload.code in configured:
        issue = _run_media_issue_repair(issue)
    return MediaIssue(**issue)


@app.get("/api/media-issues")
def list_media_issues(
    status: Optional[str] = None, code: Optional[str] = None, limit: int = 100,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    del user
    items = _db().list_media_issues(status=status, code=code, limit=limit)
    return {"items": [MediaIssue(**item) for item in items], "count": len(items)}


@app.patch("/api/media-issues/{issue_id}", response_model=MediaIssue)
def update_media_issue(
    issue_id: str, payload: MediaIssueUpdate, user=Depends(require_role("owner")),
) -> MediaIssue:
    del user
    issue = _db().update_media_issue(issue_id, status=payload.status)
    if issue is None:
        raise HTTPException(status_code=404, detail="Media issue not found")
    return MediaIssue(**issue)


@app.post("/api/media-issues/{issue_id}/repair", response_model=MediaIssue)
def repair_media_issue(issue_id: str, user=Depends(require_role("owner"))) -> MediaIssue:
    del user
    issue = _db().get_media_issue(issue_id)
    if issue is None:
        raise HTTPException(status_code=404, detail="Media issue not found")
    return MediaIssue(**_run_media_issue_repair(issue))


@app.delete("/api/lists/{list_id}/items/{item_id}")
def delete_curated_list_item(
    list_id: str,
    item_id: str,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    from projectionist.web.lists_helpers import require_editable_list

    settings = _settings()
    db = _db()
    target, access, id_map = require_editable_list(db, list_id, user=user, settings=settings)
    target_id = str(target["id"])
    resolved_item_id = id_map.get(item_id, item_id)
    removed = db.delete_curated_list_item(target_id, resolved_item_id, skip_owner_check=True)
    if not removed:
        raise HTTPException(status_code=404, detail="List item not found")
    resp: Dict[str, Any] = {"removed": True, "list_id": target_id}
    if access["is_uncopied_curator"]:
        resp["copied_from_list_id"] = list_id
    return resp


@app.post("/api/preferences")
def add_preference(
    payload: PreferenceSignal,
    user=Depends(get_current_user_dep),
) -> Dict[str, bool]:
    remember_preference(
        _db(),
        payload,
        user_id=_scoped_user_id(user),
        memory_paused=_youth_memory_paused(user),
    )
    _telemetry().record_preference_signal(
        signal_type=payload.signal_type,
        user_id=_scoped_user_id(user),
    )
    if payload.signal_type in {"dismiss", "negative"}:
        from projectionist.library.explore_hub import invalidate_explore_hub_cache

        invalidate_explore_hub_cache()
    return {"saved": True}


@app.get("/api/household/peers")
def list_household_peers(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
    """Sanitized household directory for recommending titles to other users."""
    if not _settings().features.multi_user_enabled:
        return {"items": [], "count": 0}
    peers = []
    for item in _db().list_users(limit=200):
        if item.get("disabled"):
            continue
        if str(item["id"]) == str(user.id):
            continue
        peers.append(
            {
                "id": item["id"],
                "display_name": item.get("preferred_name") or item.get("display_name"),
                "avatar_url": item.get("avatar_url"),
                "role": item.get("role"),
            }
        )
    return {"items": peers, "count": len(peers)}


@app.get("/api/recommendations")
def list_recommendations(
    unread_only: bool = False,
    limit: int = 20,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    if not _settings().features.multi_user_enabled:
        return {"items": [], "count": 0, "unread_count": 0}
    items = _db().list_recommendations_for_user(
        user.id,
        unread_only=unread_only,
        limit=min(max(1, limit), 50),
    )
    unread_count = _db().count_unread_recommendations(user.id)
    return {"items": items, "count": len(items), "unread_count": unread_count}


@app.post("/api/recommendations")
def create_recommendations(
    payload: RecommendPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    if not _settings().features.multi_user_enabled:
        raise HTTPException(status_code=400, detail="Multi-user mode is required for recommendations")
    if not payload.tmdb_id and not payload.tvdb_id and not payload.rating_key:
        raise HTTPException(status_code=400, detail="Provide tmdb_id, tvdb_id, or rating_key")
    db = _db()
    settings = _settings()
    recipient_ids = []
    for raw_id in payload.to_user_ids:
        rid = str(raw_id or "").strip()
        if not rid or rid == user.id:
            continue
        target = db.get_user(rid)
        if target is None:
            raise HTTPException(status_code=404, detail=f"User not found: {rid}")
        if bool(int(target["disabled"] or 0)):
            raise HTTPException(status_code=400, detail=f"User is disabled: {rid}")
        recipient_ids.append(rid)
    if not recipient_ids:
        raise HTTPException(status_code=400, detail="Choose at least one recipient")
    from projectionist.notifications import deliver_notification

    created = []
    for rid in recipient_ids:
        rec = db.create_recommendation(
            recommendation_id=str(uuid.uuid4()),
            from_user_id=user.id,
            to_user_id=rid,
            media_type=payload.media_type,
            title=payload.title.strip(),
            tmdb_id=payload.tmdb_id,
            tvdb_id=payload.tvdb_id,
            rating_key=(payload.rating_key or "").strip() or None,
            year=payload.year,
            poster_url=(payload.poster_url or "").strip() or None,
            message=(payload.message or "").strip() or None,
        )
        from_name = user.preferred_name or user.display_name or "Someone"
        title_bit = payload.title.strip()
        intent = (
            "watch_party"
            if str(getattr(payload, "intent", "") or "").strip().lower() == "watch_party"
            else "recommend"
        )
        # Store the media title only — inbox cardLead composes "{name} recommended {title}".
        # Precomposed titles previously double-wrapped in the UI.
        try:
            email_subject = (
                f"{from_name} invited you to watch {title_bit}"
                if intent == "watch_party"
                else f"{from_name} recommended {title_bit}"
            )
            deliver_notification(
                db,
                settings,
                user_id=rid,
                kind="recommendation",
                title=title_bit,
                body=(payload.message or "").strip() or None,
                payload={"intent": intent},
                media_type=payload.media_type,
                tmdb_id=payload.tmdb_id,
                tvdb_id=payload.tvdb_id,
                rating_key=(payload.rating_key or "").strip() or None,
                year=payload.year,
                poster_url=(payload.poster_url or "").strip() or None,
                from_user_id=user.id,
                related_id=rec["id"],
                email_subject=email_subject,
                render=lambda rid=rid, rec=rec, from_name=from_name, intent=intent, email_subject=email_subject: _recommendation_email(
                    db, settings, rid, rec, from_name=from_name, intent=intent, subject=email_subject
                ),
            )
        except Exception:  # noqa: BLE001
            logger.exception("Failed to fan out recommendation notification to %s", rid)
        created.append(rec)
    return {"items": created, "count": len(created)}


@app.post("/api/recommendations/seen")
def mark_recommendations_seen(
    payload: RecommendationsSeenPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    if not _settings().features.multi_user_enabled:
        return {"updated": 0}
    updated = _db().mark_recommendations_seen(
        user.id,
        recommendation_ids=payload.ids or None,
        all_unread=payload.all_unread,
    )
    # Keep the generalized inbox in sync when recommendations are dismissed.
    try:
        if payload.all_unread:
            notifs = _db().list_notifications_for_user(
                user.id, unread_only=True, kinds=["recommendation"], limit=50
            )
            if notifs:
                _db().mark_notifications_seen(
                    user.id, notification_ids=[n["id"] for n in notifs]
                )
        elif payload.ids:
            related = []
            for rid in payload.ids:
                match = _db().find_notification_by_related(
                    user.id, kind="recommendation", related_id=str(rid)
                )
                if match:
                    related.append(match["id"])
            if related:
                _db().mark_notifications_seen(user.id, notification_ids=related)
    except Exception:  # noqa: BLE001
        logger.debug("Could not sync notification seen state for recommendations", exc_info=True)
    return {"updated": updated}


@app.get("/api/notifications")
def list_notifications(
    unread_only: bool = False,
    limit: int = 20,
    offset: int = 0,
    kind: Optional[str] = None,
    status: Optional[str] = None,
    sort: str = "newest",
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Mailbox page. ``status`` is unread, read, or all (not dismissed).

    One SQLite connection returns the page, the filter total, and the unread
    badge. The inbox paints one modest page; older rows use ``offset``.
    """
    kinds = None
    if kind:
        kinds = [k.strip() for k in str(kind).split(",") if k.strip()]
    mailbox = str(status or "").strip().lower() or None
    if mailbox not in {None, "all", "unread", "read"}:
        mailbox = None
    order = "oldest" if str(sort or "").strip().lower() == "oldest" else "newest"
    return _db().notification_inbox_page(
        user.id,
        unread_only=unread_only,
        status=mailbox,
        sort=order,
        kinds=kinds,
        limit=min(max(1, limit), 50),
        offset=min(max(0, offset), 5000),
    )


@app.post("/api/notifications/seen")
def mark_notifications_seen(
    payload: NotificationsSeenPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    updated = _db().mark_notifications_seen(
        user.id,
        notification_ids=payload.ids or None,
        all_unread=payload.all_unread,
    )
    # Also mark related recommendations seen when dismissing recommendation notifs.
    try:
        if payload.all_unread:
            _db().mark_recommendations_seen(user.id, all_unread=True)
        elif payload.ids:
            id_set = {str(i) for i in payload.ids}
            rec_ids = []
            rows = _db().list_notifications_for_user(user.id, limit=50)
            for row in rows:
                if row["id"] in id_set and row.get("kind") == "recommendation" and row.get("related_id"):
                    rec_ids.append(row["related_id"])
            if rec_ids:
                _db().mark_recommendations_seen(user.id, recommendation_ids=rec_ids)
    except Exception:  # noqa: BLE001
        logger.debug("Could not sync recommendation seen state", exc_info=True)
    return {"updated": updated}


@app.post("/api/notifications/read")
def mark_notifications_read(
    payload: NotificationsReadPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Reading a note keeps it in the mailbox. Dismiss is a separate action."""
    updated = _db().mark_notifications_read(user.id, payload.ids or [])
    return {"updated": updated}


@app.post("/api/notifications/{notification_id}/thread")
def bind_notification_thread(
    notification_id: str,
    payload: NotificationThreadPayload,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Attach the existing chat thread that continues this note."""
    row = _db().set_notification_chat_session(user.id, notification_id, payload.session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"notification": row, "session_id": payload.session_id}


def _recommendation_email(
    db: Any, settings: Any, recipient_id: str, rec: Dict[str, Any], *, from_name: str, intent: str, subject: str
) -> Any:
    from projectionist.mail.kit.build import one_title_email, user_for

    return one_title_email(
        db,
        settings,
        user_for(db, recipient_id),
        kind="recommendation",
        eyebrow=f"{from_name} wants to watch this with you" if intent == "watch_party" else f"{from_name} recommends",
        item=rec,
        subject=subject,
        quote=str(rec.get("message") or "").strip(),
        from_person=from_name,
        footer_why="You are getting this because a member of your household sent it to you.",
    )


@app.post("/api/admin/mail/test")
def test_mail_send(
    payload: MailTestPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Send a test email using the configured SMTP or Resend transport."""
    from projectionist.mail import MailSendError, mail_configured, send_mail
    from projectionist.mail.kit.build import mail_test_email
    from projectionist.notifications.service import resolve_notification_email

    settings = _settings()
    if not mail_configured(settings):
        raise HTTPException(
            status_code=400,
            detail="Configure and enable SMTP or Resend under Admin → Letters & alerts → Email & push first.",
        )
    to_email = str(payload.to_email or "").strip()
    if not to_email:
        owner_row = _db().get_user(user.id)
        owner = _db()._row_to_user(owner_row) if owner_row is not None else user.to_dict()
        to_email = resolve_notification_email(owner) or ""
    if not to_email or "@" not in to_email:
        raise HTTPException(
            status_code=400,
            detail="Provide to_email or set a notification email on your account.",
        )
    try:
        result = send_mail(
            settings,
            to_email=to_email,
            rendered=mail_test_email(settings),
        )
    except MailSendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "ok": True,
        "provider": result.provider,
        "message_id": result.message_id,
        "to_email": to_email,
    }


@app.post("/api/admin/apprise/test")
def test_apprise_send(
    payload: AppriseTestPayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    """Send a test notification via install Apprise URLs/config (optional override)."""
    del user
    from projectionist.notifications.apprise_transport import (
        AppriseSendError,
        apprise_available,
        apprise_install_configured,
        send_apprise,
        split_apprise_urls,
    )

    settings = _settings()
    if not apprise_available():
        raise HTTPException(
            status_code=400,
            detail="Apprise is not installed. Reinstall Projectionist with the web extras.",
        )
    override_urls = split_apprise_urls(payload.urls)
    if not override_urls and not apprise_install_configured(settings):
        raise HTTPException(
            status_code=400,
            detail="Enable push and add URLs (or config) under Admin → Letters & alerts → Email & push, or pass test urls.",
        )
    try:
        result = send_apprise(
            settings,
            title="Projectionist Apprise test",
            body=(
                "This is a test notification from Projectionist.\n\n"
                "If you received it, your Apprise settings are working."
            ),
            urls=override_urls or None,
        )
    except AppriseSendError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "ok": True,
        "notified": result.notified,
        "detail": result.detail,
    }


@app.get("/api/reviews")
def list_reviews(
    rating_key: Optional[str] = None,
    tmdb_id: Optional[int] = None,
    media_type: Optional[str] = None,
    title: Optional[str] = None,
    min_stars: Optional[int] = None,
    limit: int = 50,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    items = get_reviews(
        _db(),
        rating_key=rating_key,
        tmdb_id=tmdb_id,
        media_type=media_type,
        title=title,
        min_stars=min_stars,
        limit=limit,
        user_id=_scoped_user_id(user),
    )
    return {"items": items, "count": len(items)}


@app.post("/api/reviews")
def create_review(
    payload: UserReviewCreate,
    user=Depends(get_current_user_dep),
):
    try:
        saved = save_review(
            _db(),
            stars=payload.stars,
            title=payload.title,
            media_type=payload.media_type,
            rating_key=payload.rating_key,
            tmdb_id=payload.tmdb_id,
            tvdb_id=payload.tvdb_id,
            review_text=payload.review_text,
            review_tags=payload.review_tags,
            prompted_by=payload.prompted_by,
            session_id=payload.session_id,
            lens_id=payload.lens_id,
            prompt_id=payload.prompt_id,
            user_id=_scoped_user_id(user),
            memory_paused=_youth_memory_paused(user),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=_safe_error_detail(error, "Invalid review data"),
        ) from error

    _telemetry().record_review_saved(
        rating_key=payload.rating_key,
        stars=payload.stars,
        prompted_by=payload.prompted_by,
        user_id=_scoped_user_id(user),
    )
    settings = _settings()
    saved = sync_review_rating_to_plex(
        _db(),
        settings,
        saved,
        replace_plex_rating=payload.replace_plex_rating,
    )
    if saved.get("reason") == "plex_rating_conflict":
        plex_stars = float(saved["plex_stars"])
        submitted_stars = float(saved["submitted_stars"])
        plex_label = (
            str(int(plex_stars)) if plex_stars == int(plex_stars) else str(plex_stars)
        )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "plex_rating_conflict",
                "plex_stars": plex_stars,
                "submitted_stars": submitted_stars,
                "message": f"Plex has {plex_label}★ — keep or replace?",
                "review": saved,
            },
        )
    return UserReview(**saved)


@app.get("/api/plex/collections")
def api_list_plex_collections(
    media_type: str = "movie",
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    del user
    settings = _settings()
    config_error = plex_collections_configuration_error(settings)
    if config_error:
        raise HTTPException(status_code=400, detail=config_error)
    section_id = resolve_plex_section(settings, media_type)
    if not section_id:
        raise HTTPException(status_code=400, detail=f"Plex {media_type} library section is not configured")
    client = PlexClient(settings.plex_url, settings.plex_token)
    items = list_plex_collections(client, section_id)
    return {
        "items": [
            {
                "rating_key": item.rating_key,
                "title": item.title,
                "section_id": item.section_id,
                "media_type": item.media_type,
            }
            for item in items
        ],
        "count": len(items),
    }


@app.post("/api/plex/collections/propose")
def propose_plex_collection(
    payload: PlexCollectionProposePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    settings = _settings()
    config_error = plex_collections_configuration_error(settings)
    if config_error:
        raise HTTPException(status_code=400, detail=config_error)
    media_type = payload.media_type.strip().lower()
    if media_type not in {"movie", "show"}:
        raise HTTPException(status_code=400, detail="media_type must be movie or show")
    section_id = resolve_plex_section(settings, media_type)
    if not section_id:
        raise HTTPException(status_code=400, detail=f"Plex {media_type} library section is not configured")
    token = uuid.uuid4().hex
    _db().save_pending_action(
        token,
        "create_plex_collection",
        {
            "action": "create_plex_collection",
            "title": payload.title,
            "media_type": media_type,
            "section_id": section_id,
            "rating_keys": list(payload.rating_keys),
        },
        user_id=_scoped_user_id(user),
    )
    return {"confirmation_token": token}


@app.post("/api/plex/collections/{collection_key}/items/propose")
def propose_plex_collection_items(
    collection_key: str,
    payload: PlexCollectionItemsProposePayload,
    user=Depends(require_role("owner")),
) -> Dict[str, Any]:
    settings = _settings()
    config_error = plex_collections_configuration_error(settings)
    if config_error:
        raise HTTPException(status_code=400, detail=config_error)
    media_type = payload.media_type.strip().lower()
    if media_type not in {"movie", "show"}:
        raise HTTPException(status_code=400, detail="media_type must be movie or show")
    section_id = resolve_plex_section(settings, media_type)
    if not section_id:
        raise HTTPException(status_code=400, detail=f"Plex {media_type} library section is not configured")
    if not payload.collection_rating_key and not payload.collection_title:
        raise HTTPException(
            status_code=400,
            detail="collection_rating_key or collection_title is required",
        )
    token = uuid.uuid4().hex
    _db().save_pending_action(
        token,
        "add_to_plex_collection",
        {
            "action": "add_to_plex_collection",
            "media_type": media_type,
            "section_id": section_id,
            "rating_keys": list(payload.rating_keys),
            "collection_rating_key": str(payload.collection_rating_key or collection_key or "").strip(),
            "collection_title": str(payload.collection_title or "").strip(),
        },
        user_id=_scoped_user_id(user),
    )
    return {"confirmation_token": token}


@app.get("/api/reviews/prompts")
def list_review_prompts(
    limit: int = 10,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    db = _db()
    scoped = user.id
    items = list_pending_prompts(db, user_id=scoped, limit=limit)
    mark_prompts_surfaced(db, [str(item["id"]) for item in items], user_id=scoped)
    items = list_pending_prompts(db, user_id=scoped, limit=limit)
    return {
        "items": [RatingPrompt(**item) for item in items],
        "count": len(items),
    }


@app.get("/api/reviews/to-rate")
def list_titles_for_rating(
    limit: int = 10,
    user=Depends(get_current_user_dep),
) -> Dict[str, Any]:
    """Last ~N near-complete titles without a personal review (batch rate UI)."""
    settings = _settings()
    # Household library view counts are only safe when multi-user is off.
    include_household = not settings.features.multi_user_enabled
    items = list_titles_to_rate(
        _db(),
        user_id=user.id,
        limit=limit,
        include_household_viewed=include_household,
    )
    near_complete_ids = [
        str(item["id"])
        for item in items
        if item.get("reason") == "near_complete" and not str(item.get("id", "")).startswith("viewed-")
    ]
    if near_complete_ids:
        mark_prompts_surfaced(_db(), near_complete_ids, user_id=user.id)
    return {"items": items, "count": len(items)}


@app.post("/api/reviews/prompts/{prompt_id}/dismiss", response_model=RatingPrompt)
def dismiss_review_prompt(
    prompt_id: str,
    user=Depends(get_current_user_dep),
) -> RatingPrompt:
    try:
        saved = dismiss_prompt(_db(), prompt_id, user_id=user.id)
    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=_safe_error_detail(error, "Prompt not found"),
        ) from error
    return RatingPrompt(**saved)


register_watch_tracker_routes(app, db_factory=_db)

# NAT-003: tag client routes only after every router is mounted.
from projectionist.web.client_contract import tag_client_routes

tag_client_routes(app)
