"""Server-side play events. Recording one must never break playback."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Optional

from projectionist.playback_log.store import PlayEvent, record_play_events

logger = logging.getLogger(__name__)


def emit_server_event(
    db: Any,
    session_id: str,
    user_id: str,
    kind: str,
    *,
    client: str = "server",
    path: str = "",
    rating_key: str = "",
    profile_id: str = "",
    value_ms: Optional[int] = None,
    **detail: Any,
) -> None:
    """Record an event the server saw (open, fallback, stop). Any failure is logged and swallowed."""
    try:
        record_play_events(
            db,
            [
                PlayEvent(
                    event_id=uuid.uuid4().hex,
                    session_id=str(session_id or "") or uuid.uuid4().hex,
                    user_id=str(user_id or ""),
                    client=client,
                    profile_id=str(profile_id or ""),
                    rating_key=str(rating_key or ""),
                    path=path,
                    kind=kind,
                    at=time.time(),
                    value_ms=value_ms,
                    detail=dict(detail),
                )
            ],
        )
    except Exception:  # noqa: BLE001
        logger.warning("could not record server play event %s", kind, exc_info=True)
