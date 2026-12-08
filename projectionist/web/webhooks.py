"""Inbound webhooks for real-time watch completion detection."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from typing import Any, Callable, Dict, Mapping, Optional

from fastapi import APIRouter, HTTPException, Request

from projectionist.config_store import Settings
from projectionist.library.arrival_pipeline import ArrivalEvent, process_arrivals
from projectionist.library.db import Database
from projectionist.library.db_io import run_db
from projectionist.reviews.store import COMPLETION_THRESHOLD, queue_rating_prompt

logger = logging.getLogger(__name__)

router = APIRouter(tags=["webhooks"])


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


def register_webhook_routes(
    app,
    *,
    db_factory: Callable[[], Database],
    settings_factory: Callable[[], Settings],
) -> None:
    @router.post("/api/webhooks/plex")
    async def plex_webhook(request: Request) -> Dict[str, Any]:
        settings = settings_factory()
        secret = str(settings.webhook_secret or "").strip()
        provided = str(request.headers.get("X-Projectionist-Webhook-Secret") or "").strip()
        # Unconfigured and invalid both fail closed as generic 401 — no env names.
        if not webhook_secrets_match(provided, secret):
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

    app.include_router(router)
