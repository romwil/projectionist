"""Inbound webhooks for real-time watch completion detection."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from projectionist.config_store import Settings, save_settings
from projectionist.connectors.plex_account import (
    fetch_plex_account,
    is_projectionist_webhook_url,
    list_plex_webhooks,
    plex_account_has_webhooks,
    register_plex_webhook,
    unregister_plex_webhook,
    webhook_url_origin,
)
from projectionist.library.arrival_pipeline import ArrivalEvent, process_arrivals
from projectionist.library.db import Database
from projectionist.library.db_io import run_db
from projectionist.logging_config import sanitize_log_message
from projectionist.reviews.store import COMPLETION_THRESHOLD, queue_rating_prompt
from projectionist.web.addresses import (
    host_is_reachable_lan,
    normalize_webhook_base_url,
    observed_home,
    request_lan_origin,
    sanitize_stored_webhook_base_url,
    suggested_webhook_base_url,
)
from projectionist.web.auth import require_role

logger = logging.getLogger(__name__)

router = APIRouter(tags=["webhooks"])


class PlexWebhookRegisterPayload(BaseModel):
    base_url: Optional[str] = Field(default=None, max_length=256)


def webhook_secrets_match(provided: str, secret: str) -> bool:
    """Length-stable compare. Empty secret or header is always a miss."""
    if not secret or not provided:
        return False
    left = hashlib.sha256(provided.encode("utf-8")).digest()
    right = hashlib.sha256(secret.encode("utf-8")).digest()
    return secrets.compare_digest(left, right)

SUPPORTED_EVENTS = frozenset({"media.stop", "media.scrobble", "media.pause", "library.new"})
SUPPORTED_MEDIA_TYPES = frozenset({"movie", "episode"})
ARRIVAL_MEDIA_TYPES = frozenset({"movie", "show", "season", "episode"})


def completion_from_plex_metadata(metadata: Mapping[str, Any]) -> Optional[float]:
    view_offset = metadata.get("viewOffset")
    duration = metadata.get("duration")
    if view_offset is None or duration is None:
        return None
    try:
        view_ms = int(view_offset)
        duration_ms = int(duration)
    except (TypeError, ValueError):
        return None
    if duration_ms <= 0:
        return None
    return min(100.0, (float(view_ms) / float(duration_ms)) * 100.0)


def title_from_plex_metadata(metadata: Mapping[str, Any]) -> str:
    media_type = str(metadata.get("type") or "").strip().lower()
    if media_type == "episode":
        show_title = str(metadata.get("grandparentTitle") or metadata.get("title") or "Unknown")
        season = int(metadata.get("parentIndex") or 0)
        episode = int(metadata.get("index") or 0)
        return f"{show_title} — S{season:02d}E{episode:02d}"
    return str(metadata.get("title") or "Unknown")


def media_type_from_plex_metadata(metadata: Mapping[str, Any]) -> str:
    media_type = str(metadata.get("type") or "").strip().lower()
    if media_type == "episode":
        return "show"
    return "movie"


async def parse_plex_webhook_payload(request: Request) -> Dict[str, Any]:
    content_type = str(request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        payload = await request.json()
        if isinstance(payload, dict):
            return payload
        raise HTTPException(status_code=400, detail="Invalid Plex webhook JSON payload")

    form = await request.form()
    raw_payload = form.get("payload")
    if raw_payload is None:
        raise HTTPException(status_code=400, detail="Missing Plex webhook payload")
    try:
        payload = json.loads(str(raw_payload))
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=400, detail="Invalid Plex webhook payload JSON") from error
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid Plex webhook payload")
    return payload


def _float_or_zero(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def arrival_event_from_plex_webhook(
    payload: Mapping[str, Any],
) -> tuple[Optional[ArrivalEvent], Optional[str]]:
    """Build an :class:`ArrivalEvent` from a Plex ``library.new`` webhook payload."""
    metadata = payload.get("Metadata")
    if not isinstance(metadata, dict):
        return None, "missing_metadata"

    plex_type = str(metadata.get("type") or "").strip().lower()
    if plex_type not in ARRIVAL_MEDIA_TYPES:
        return None, "unsupported_media_type"

    rating_key = str(metadata.get("ratingKey") or "").strip()
    if not rating_key or rating_key.lower() == "unknown":
        return None, "missing_rating_key"

    ids: Dict[str, Any] = {"rating_key": rating_key}
    grandparent_key = str(metadata.get("grandparentRatingKey") or "").strip()
    parent_key = str(metadata.get("parentRatingKey") or "").strip()
    section_id = str(metadata.get("librarySectionID") or "").strip()
    if grandparent_key:
        ids["grandparent_rating_key"] = grandparent_key
        if plex_type == "episode":
            ids["show_rating_key"] = grandparent_key
    if parent_key:
        ids["parent_rating_key"] = parent_key
        if plex_type == "season":
            ids["show_rating_key"] = parent_key
    if section_id:
        ids["section_id"] = section_id

    return (
        ArrivalEvent(
            source="plex-webhook",
            platform="plex",
            kind="added",
            media_type=plex_type,
            ids=ids,
            occurred_at=_float_or_zero(metadata.get("addedAt")),
        ),
        None,
    )


def _handle_library_new_webhook(
    db: Database,
    payload: Mapping[str, Any],
    *,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    arrival_event, reason = arrival_event_from_plex_webhook(payload)
    if arrival_event is None:
        response: Dict[str, Any] = {
            "handled": False,
            "reason": reason or "invalid_payload",
            "event": "library.new",
        }
        if reason == "unsupported_media_type":
            metadata = payload.get("Metadata")
            if isinstance(metadata, dict):
                response["type"] = str(metadata.get("type") or "").strip().lower()
        return response

    summary = process_arrivals(db, settings or Settings(), [arrival_event])
    upserted = int(summary.get("upserted") or 0)
    deduped = int(summary.get("deduped") or 0)
    errors = int(summary.get("errors") or 0)
    skipped = int(summary.get("skipped") or 0)

    if skipped > 0 and upserted == 0 and deduped == 0:
        return {
            "handled": False,
            "reason": "plex_not_configured",
            "event": "library.new",
            "rating_key": arrival_event.item_key,
            "media_type": arrival_event.media_type,
        }
    if errors > 0 and upserted == 0 and deduped == 0:
        return {
            "handled": False,
            "reason": "unknown_rating_key",
            "event": "library.new",
            "rating_key": arrival_event.item_key,
            "media_type": arrival_event.media_type,
        }
    return {
        "handled": True,
        "event": "library.new",
        "rating_key": arrival_event.item_key,
        "media_type": arrival_event.media_type,
        "upserted": upserted,
        "deduped": deduped,
    }


def handle_plex_webhook(
    db: Database,
    payload: Mapping[str, Any],
    *,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    event = str(payload.get("event") or "").strip().lower()
    if event not in SUPPORTED_EVENTS:
        return {"handled": False, "reason": "ignored_event", "event": event}

    if event == "library.new":
        return _handle_library_new_webhook(db, payload, settings=settings)

    metadata = payload.get("Metadata")
    if not isinstance(metadata, dict):
        return {"handled": False, "reason": "missing_metadata", "event": event}

    plex_type = str(metadata.get("type") or "").strip().lower()
    if plex_type not in SUPPORTED_MEDIA_TYPES:
        return {"handled": False, "reason": "unsupported_media_type", "event": event, "type": plex_type}

    rating_key = str(metadata.get("ratingKey") or "").strip()
    if not rating_key:
        return {"handled": False, "reason": "missing_rating_key", "event": event}

    # Always attempt watch-tracker ingest for supported playback events (even below prompt gate).
    tracker_ingested = False
    try:
        from projectionist.watch_tracker.store import ingest_watch_events
        from projectionist.watch_tracker.webhook_adapter import webhook_to_watch_event

        server = payload.get("Server") if isinstance(payload.get("Server"), Mapping) else {}
        server_machine_id = str(
            server.get("uuid") or server.get("machineIdentifier") or "unknown"
        ).strip()
        watch_event = webhook_to_watch_event(payload, server_machine_id=server_machine_id)
        if watch_event is not None:
            ingest_result = ingest_watch_events(db, [watch_event])
            tracker_ingested = ingest_result.inserted > 0 or ingest_result.deduped > 0
    except Exception:  # noqa: BLE001
        logger.debug("Watch tracker webhook ingest failed", exc_info=True)

    # Rating prompts require observed progress at 85%+. Scrobble is not a fake 90%.
    completion_pct = completion_from_plex_metadata(metadata)
    if completion_pct is None or completion_pct < COMPLETION_THRESHOLD:
        return {
            "handled": False,
            "reason": "below_threshold",
            "event": event,
            "completion_pct": completion_pct,
            "tracker_ingested": tracker_ingested,
        }

    title = title_from_plex_metadata(metadata)
    media_type = media_type_from_plex_metadata(metadata)

    account = payload.get("Account") if isinstance(payload.get("Account"), Mapping) else {}
    plex_account_id = account.get("id")
    user_id: Optional[str] = None
    if plex_account_id is not None:
        row = db.get_user_by_plex_id(str(plex_account_id))
        if row is not None:
            user_id = str(row["id"])
    if not user_id:
        # Fail closed: never queue server-token / anonymous watches as personal nudges.
        return {
            "handled": True,
            "queued": False,
            "reason": "unattributed_account",
            "event": event,
            "rating_key": rating_key,
            "title": title,
            "completion_pct": completion_pct,
            "tracker_ingested": tracker_ingested,
        }

    queued = queue_rating_prompt(
        db,
        rating_key=rating_key,
        media_type=media_type,
        title=title,
        completion_pct=completion_pct,
        user_id=user_id,
    )
    return {
        "handled": True,
        "queued": queued,
        "event": event,
        "rating_key": rating_key,
        "title": title,
        "completion_pct": completion_pct,
        "user_id": user_id,
        "tracker_ingested": tracker_ingested,
    }


def _last_webhook_arrival_at(db: Database) -> Optional[float]:
    try:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT MAX(processed_at) AS last_at FROM arrival_events WHERE source = ?",
                ("plex-webhook",),
            ).fetchone()
            if row is not None and row["last_at"] is not None:
                return float(row["last_at"])
    except Exception:  # noqa: BLE001
        logger.debug("Could not read last plex-webhook arrival timestamp", exc_info=True)
    return None


def _build_webhook_target_url(base_url: str, secret: str) -> str:
    return f"{base_url.rstrip('/')}/api/webhooks/plex/{secret}"


def _find_matching_registered_origin(
    urls: list[str],
    *,
    webhook_secret: str,
) -> str:
    """Return the origin of a live Plex webhook matching our current secret, else empty."""
    secret = str(webhook_secret or "").strip()
    if not secret:
        return ""
    for url in urls:
        if is_projectionist_webhook_url(url, webhook_secret=secret):
            origin = webhook_url_origin(url)
            if origin:
                return origin
    return ""


def _resolve_auto_lan_origin(settings: Settings, request: Optional[Request]) -> str:
    """Verified non-loopback LAN origin for automatic webhook setup (never public_base_url)."""
    lan = request_lan_origin(request)
    if lan:
        return lan
    saved = sanitize_stored_webhook_base_url(getattr(settings, "webhook_base_url", ""))
    if saved:
        return saved
    home = observed_home()
    if home and "://" in home and host_is_reachable_lan(home.split("://", 1)[1]):
        return home
    return ""


def build_plex_webhook_status(
    settings: Settings,
    db: Database,
    *,
    request: Optional[Request] = None,
    check_plex: bool = True,
) -> Dict[str, Any]:
    """Compute owner-facing Plex webhook status without exposing any secret token."""
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    plex_token = str(getattr(settings, "plex_token", "") or "").strip()
    plex_connected = bool(plex_url and plex_token)
    secret = str(getattr(settings, "webhook_secret", "") or "").strip()
    has_secret = bool(secret)
    suggested = suggested_webhook_base_url(settings, request)
    saved_origin = sanitize_stored_webhook_base_url(
        getattr(settings, "plex_webhook_registered_origin", "")
    )
    registered_at_raw = float(getattr(settings, "plex_webhook_registered_at", 0.0) or 0.0)
    registered_at: Optional[float] = registered_at_raw if registered_at_raw > 0 else None
    last_seen_at = _last_webhook_arrival_at(db)

    registered = bool(has_secret and saved_origin)
    registered_origin = saved_origin if registered else ""
    plex_pass_webhooks: Optional[bool] = None
    error: Optional[str] = None

    if plex_connected and check_plex:
        try:
            account = fetch_plex_account(plex_token, timeout=5)
            plex_pass_webhooks = plex_account_has_webhooks(account)
            if plex_pass_webhooks:
                live_urls = list_plex_webhooks(plex_token, timeout=5)
                matched_origin = _find_matching_registered_origin(
                    live_urls, webhook_secret=secret
                )
                registered = bool(matched_origin)
                registered_origin = matched_origin
            else:
                registered = False
                registered_origin = ""
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "Plex webhook status check could not reach Plex.tv: %s",
                sanitize_log_message(str(exc)),
            )
            error = "Could not reach Plex.tv right now."

    return {
        "plex_connected": plex_connected,
        "plex_pass_webhooks": plex_pass_webhooks,
        "registered": registered,
        "registered_origin": registered_origin,
        "suggested_base_url": suggested,
        "has_secret": has_secret,
        "last_seen_at": last_seen_at,
        "registered_at": registered_at if registered else None,
        "error": error,
    }


def auto_configure_plex_webhook(
    settings: Settings,
    data_dir: Path,
    *,
    request: Optional[Request] = None,
) -> Dict[str, Any]:
    """Best-effort Plex webhook setup after Plex settings are saved.

    Never raises or blocks saving Plex settings. Only runs when a verified
    non-loopback LAN origin (or saved ``webhook_base_url``) is available and
    the Plex account has an active Plex Pass with webhooks.
    """
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    plex_token = str(getattr(settings, "plex_token", "") or "").strip()
    if not plex_url or not plex_token:
        return {"ok": False, "reason": "plex_not_configured"}

    base_url = _resolve_auto_lan_origin(settings, request)
    if not base_url:
        return {"ok": False, "reason": "no_lan_origin"}

    learned_new_base = not sanitize_stored_webhook_base_url(
        getattr(settings, "webhook_base_url", "")
    )
    try:
        account = fetch_plex_account(plex_token, timeout=5)
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "Skipping auto Plex webhook setup (Plex.tv unreachable): %s",
            sanitize_log_message(str(exc)),
        )
        if learned_new_base:
            try:
                updated = Settings.from_mapping({**asdict(settings), "webhook_base_url": base_url})
                save_settings(data_dir, updated)
            except Exception:  # noqa: BLE001
                logger.debug("Could not persist discovered webhook_base_url", exc_info=True)
        return {"ok": False, "reason": "plex_tv_unreachable"}

    if not plex_account_has_webhooks(account):
        if learned_new_base:
            try:
                updated = Settings.from_mapping({**asdict(settings), "webhook_base_url": base_url})
                save_settings(data_dir, updated)
            except Exception:  # noqa: BLE001
                logger.debug("Could not persist discovered webhook_base_url", exc_info=True)
        logger.info("Skipping auto Plex webhook setup (Plex Pass webhooks not active)")
        return {"ok": False, "reason": "no_plex_pass"}

    secret = str(getattr(settings, "webhook_secret", "") or "").strip()
    if not secret:
        secret = secrets.token_urlsafe(32)
    target_url = _build_webhook_target_url(base_url, secret)
    prior_origin = sanitize_stored_webhook_base_url(
        getattr(settings, "plex_webhook_registered_origin", "")
    )
    prior_secret = str(getattr(settings, "webhook_secret", "") or "").strip()
    previous_url = (
        _build_webhook_target_url(prior_origin, prior_secret)
        if prior_origin and prior_secret
        else None
    )

    try:
        reg = register_plex_webhook(
            plex_token,
            target_url,
            previous_url=previous_url,
            webhook_secret=secret,
            timeout=5,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Auto Plex webhook registration failed for %s: %s",
            base_url,
            sanitize_log_message(str(exc)),
        )
        return {"ok": False, "reason": "plex_tv_error"}

    try:
        updated = Settings.from_mapping(
            {
                **asdict(settings),
                "webhook_secret": secret,
                "webhook_base_url": base_url,
                "plex_webhook_registered_origin": base_url,
                "plex_webhook_registered_at": time.time(),
            }
        )
        save_settings(data_dir, updated)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Auto Plex webhook registered on Plex.tv but could not persist settings: %s",
            sanitize_log_message(str(exc)),
        )
        return {"ok": False, "reason": "settings_save_failed"}

    logger.info(
        "Auto-configured Plex webhook for %s (changed=%s)",
        base_url,
        bool(reg.get("changed")),
    )
    return {
        "ok": True,
        "changed": bool(reg.get("changed")),
        "registered_origin": base_url,
    }


def _default_data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR", "/config"))


def register_webhook_routes(
    app,
    *,
    db_factory: Callable[[], Database],
    settings_factory: Callable[[], Settings],
    data_dir_factory: Optional[Callable[[], Path]] = None,
) -> None:
    local_router = APIRouter(tags=["webhooks"])
    resolve_dir = data_dir_factory or _default_data_dir

    async def _ingest_plex_webhook(request: Request, provided_secret: str) -> Dict[str, Any]:
        settings = settings_factory()
        secret = str(settings.webhook_secret or "").strip()
        # Unconfigured and invalid both fail closed as generic 401 — no env names.
        if not webhook_secrets_match(provided_secret, secret):
            raise HTTPException(status_code=401, detail="Unauthorized")
        payload = await parse_plex_webhook_payload(request)
        # Offload sync sqlite (user lookup + prompt enqueue / arrivals) from the event loop.
        result = await run_db(handle_plex_webhook, db_factory(), payload, settings=settings)
        logger.info(
            "Plex webhook event=%s handled=%s queued=%s rating_key=%s",
            result.get("event") or payload.get("event"),
            result.get("handled"),
            result.get("queued"),
            result.get("rating_key"),
        )
        if result.get("handled") and result.get("event") != "library.new":
            try:
                from projectionist.telemetry import TelemetryIngester

                TelemetryIngester(db_factory()).record_playback_event(
                    event=str(result.get("event") or ""),
                    rating_key=str(result.get("rating_key") or ""),
                    completion_pct=result.get("completion_pct"),
                    media_type=result.get("media_type"),
                )
            except Exception:
                logger.debug("Telemetry playback record failed", exc_info=True)
        return result

    @local_router.post("/api/webhooks/plex")
    async def plex_webhook(request: Request) -> Dict[str, Any]:
        provided = str(request.headers.get("X-Projectionist-Webhook-Secret") or "").strip()
        return await _ingest_plex_webhook(request, provided)

    @local_router.post("/api/webhooks/plex/{token}")
    async def plex_webhook_with_token(token: str, request: Request) -> Dict[str, Any]:
        return await _ingest_plex_webhook(request, str(token or "").strip())

    @local_router.get("/api/admin/plex-webhook/status")
    def admin_plex_webhook_status(
        request: Request,
        check_plex: bool = True,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        del user
        return build_plex_webhook_status(
            settings_factory(),
            db_factory(),
            request=request,
            check_plex=check_plex,
        )

    @local_router.post("/api/admin/plex-webhook/register")
    def admin_plex_webhook_register(
        request: Request,
        payload: Optional[PlexWebhookRegisterPayload] = None,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        del user
        settings = settings_factory()
        plex_url = str(getattr(settings, "plex_url", "") or "").strip()
        plex_token = str(getattr(settings, "plex_token", "") or "").strip()
        if not plex_url or not plex_token:
            raise HTTPException(
                status_code=400,
                detail="Connect Plex first before setting up the webhook.",
            )

        explicit_base = str((payload.base_url if payload else "") or "").strip()
        if explicit_base:
            try:
                resolved_base_url = normalize_webhook_base_url(explicit_base)
            except ValueError as err:
                raise HTTPException(status_code=400, detail=str(err)) from err
        else:
            resolved_base_url = suggested_webhook_base_url(settings, request)
            if not resolved_base_url:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Enter your Projectionist LAN address (for example "
                        "http://192.0.2.10:8788) so Plex can reach it."
                    ),
                )

        try:
            account = fetch_plex_account(plex_token, timeout=10)
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "Plex account check failed during webhook setup: %s",
                sanitize_log_message(str(err)),
            )
            raise HTTPException(
                status_code=502,
                detail="Could not reach Plex.tv to verify your Plex account.",
            ) from err

        if not plex_account_has_webhooks(account):
            raise HTTPException(
                status_code=422,
                detail=(
                    "Plex webhooks require an active Plex Pass. "
                    "Plex event stream and polling already track new arrivals."
                ),
            )

        prior_secret = str(getattr(settings, "webhook_secret", "") or "").strip()
        secret = prior_secret or secrets.token_urlsafe(32)
        prior_origin = sanitize_stored_webhook_base_url(
            getattr(settings, "plex_webhook_registered_origin", "")
        )
        previous_url = (
            _build_webhook_target_url(prior_origin, prior_secret)
            if prior_origin and prior_secret
            else None
        )
        target_url = _build_webhook_target_url(resolved_base_url, secret)

        try:
            reg = register_plex_webhook(
                plex_token,
                target_url,
                previous_url=previous_url,
                webhook_secret=secret,
                timeout=10,
            )
        except Exception as err:  # noqa: BLE001
            logger.warning(
                "Plex webhook registration failed for %s: %s",
                resolved_base_url,
                sanitize_log_message(str(err)),
            )
            raise HTTPException(
                status_code=502,
                detail="Could not update webhooks on Plex.tv.",
            ) from err

        registered_at = time.time()
        updated = Settings.from_mapping(
            {
                **asdict(settings),
                "webhook_secret": secret,
                "webhook_base_url": resolved_base_url,
                "plex_webhook_registered_origin": resolved_base_url,
                "plex_webhook_registered_at": registered_at,
            }
        )
        save_settings(resolve_dir(), updated)
        logger.info(
            "Registered Plex webhook for %s (changed=%s)",
            resolved_base_url,
            bool(reg.get("changed")),
        )
        return {
            "plex_connected": True,
            "plex_pass_webhooks": True,
            "registered": True,
            "registered_origin": resolved_base_url,
            "suggested_base_url": resolved_base_url,
            "has_secret": True,
            "last_seen_at": _last_webhook_arrival_at(db_factory()),
            "registered_at": registered_at,
            "error": None,
            "changed": bool(reg.get("changed")),
        }

    @local_router.delete("/api/admin/plex-webhook")
    def admin_plex_webhook_delete(
        request: Request,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        del user
        settings = settings_factory()
        plex_token = str(getattr(settings, "plex_token", "") or "").strip()
        secret = str(getattr(settings, "webhook_secret", "") or "").strip()
        prior_origin = sanitize_stored_webhook_base_url(
            getattr(settings, "plex_webhook_registered_origin", "")
        )
        saved_base = sanitize_stored_webhook_base_url(
            getattr(settings, "webhook_base_url", "")
        )
        previous_url = (
            _build_webhook_target_url(prior_origin, secret)
            if prior_origin and secret
            else None
        )
        removed = 0
        if plex_token:
            try:
                result = unregister_plex_webhook(
                    plex_token,
                    previous_url=previous_url,
                    webhook_secret=secret or None,
                    target_origin=prior_origin or saved_base or None,
                    timeout=10,
                )
                removed = int(result.get("removed") or 0)
            except Exception as err:  # noqa: BLE001
                logger.warning(
                    "Plex webhook removal failed: %s",
                    sanitize_log_message(str(err)),
                )
                raise HTTPException(
                    status_code=502,
                    detail="Could not update webhooks on Plex.tv.",
                ) from err

        updated = Settings.from_mapping(
            {
                **asdict(settings),
                "plex_webhook_registered_origin": "",
                "plex_webhook_registered_at": 0.0,
            }
        )
        save_settings(resolve_dir(), updated)
        logger.info("Disconnected Plex webhook (removed=%s)", removed)
        status = build_plex_webhook_status(
            updated,
            db_factory(),
            request=request,
            check_plex=False,
        )
        status["removed"] = removed
        return status

    app.include_router(local_router)
