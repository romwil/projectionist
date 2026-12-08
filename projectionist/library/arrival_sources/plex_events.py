"""Near-real-time Plex notifications websocket listener for arrival monitoring.

Connects to Plex's ``/:/websockets/notifications`` endpoint with
``Accept: application/json`` and turns library ``timeline`` entries for newly
added movies and episodes into :class:`ArrivalEvent` objects, batched over a
short window (default 10 s) before calling :func:`process_arrivals`.

Observed Plex timeline state codes (2026-12-06, Sonarr episode import and
Radarr movie import; frame ``type == "timeline"``, list ``TimelineEntry``):

- Filter entries to ``identifier == "com.plexapp.plugins.library"``,
  ``int(sectionID) > 0``, and ``type`` in ``{1 (movie), 4 (episode)}``.
  Ignore ``type`` 2 (show), 3 (season), 12 (extras), and ``sectionID`` -1/-2.
- New item lifecycle (episode ~16 s, movie ~10 s):
    ``state 0, metadataState "created"``
    -> ``state 1, metadataState "created"`` (sometimes ``mediaState "analyzing"``)
    -> ``state 1, metadataState "processing"``
    -> ``state 4, metadataState "loading"`` (x2)
    -> ``state 5`` with no ``metadataState``
- Emit ``added`` only when an item previously observed with
  ``metadataState == "created"`` (state 0 or 1) reaches ``state 5`` with no
  ``metadataState``. Drop the item from the in-memory "seen created" set
  (1-hour TTL) once emitted so a later refresh (``5 "processing" -> 4 -> 5``)
  never emits a second ``added``.
- Existing sibling episodes refreshed during the same scan go
  ``5 "processing" -> 4 "loading" -> 5`` (never ``"created"``) and are
  dropped rather than emitted as ``added``.
- ``state 9`` (deleted) has not been observed yet; leave unmapped (DEBUG log
  only) and let nightly full sync handle removals.
- All other frame types (``activity``, ``status``, ``playing``,
  ``transcodeSession.*``, ``progress``, ``reachability``, ``preference``,
  ``account``) are ignored immediately without parsing further.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from projectionist.circuit_breaker import (
    circuit_remaining_seconds,
    host_circuits,
    is_host_circuit_open,
)
from projectionist.config_store import Settings
from projectionist.library.arrival_pipeline import ArrivalEvent, process_arrivals
from projectionist.library.db import Database

logger = logging.getLogger(__name__)

PLEX_LIBRARY_IDENTIFIER = "com.plexapp.plugins.library"
SUPPORTED_TIMELINE_TYPES: Dict[int, str] = {
    1: "movie",
    4: "episode",
}
CREATED_TTL_SECONDS = 3600.0
DEFAULT_BATCH_WINDOW_SECONDS = 10.0
DEFAULT_INITIAL_BACKOFF_SECONDS = 2.0
DEFAULT_MAX_BACKOFF_SECONDS = 300.0  # 5 minutes
_IDLE_RECHECK_SECONDS = 15.0

_TOKEN_QUERY_RE = re.compile(r"(?i)(X-Plex-Token=)[^&\s\"']+")


def redact_url_token(text: str) -> str:
    """Redact any ``X-Plex-Token`` query parameter from a URL or error message."""
    return _TOKEN_QUERY_RE.sub(r"\1REDACTED", str(text or ""))


def build_notifications_ws_url(plex_url: str, plex_token: str) -> str:
    """Build the Plex notifications websocket URL for ``plex_url``."""
    raw = str(plex_url or "").strip().rstrip("/")
    if not raw:
        return ""
    parsed = urllib.parse.urlparse(raw)
    scheme = "wss" if parsed.scheme.lower() == "https" else "ws"
    base_path = parsed.path.rstrip("/")
    ws_path = f"{base_path}/:/websockets/notifications"
    query = urllib.parse.urlencode({"X-Plex-Token": str(plex_token or "").strip()})
    return urllib.parse.urlunparse((scheme, parsed.netloc, ws_path, "", query, ""))


def _safe_int(value: Any) -> Optional[int]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any) -> float:
    if value is None or value == "" or isinstance(value, bool):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


class PlexTimelineParser:
    """Stateful parser for Plex websocket ``timeline`` notification frames."""

    def __init__(
        self,
        *,
        created_ttl_seconds: float = CREATED_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._created_ttl_seconds = float(created_ttl_seconds)
        self._clock = clock
        self._seen_created: Dict[str, float] = {}

    def _prune_expired(self, now: float) -> None:
        if not self._seen_created:
            return
        cutoff = now - self._created_ttl_seconds
        expired = [key for key, seen_at in self._seen_created.items() if seen_at < cutoff]
        for key in expired:
            self._seen_created.pop(key, None)

    @property
    def tracked_created_count(self) -> int:
        return len(self._seen_created)

    def parse_frame(
        self,
        frame: str | bytes | Mapping[str, Any],
        *,
        now: Optional[float] = None,
    ) -> List[ArrivalEvent]:
        """Parse one Plex websocket frame and return any emitted ``added`` events."""
        payload: Any
        if isinstance(frame, Mapping):
            payload = frame
        else:
            if isinstance(frame, bytes):
                try:
                    raw_text = frame.decode("utf-8", errors="replace")
                except Exception:  # noqa: BLE001
                    return []
            elif isinstance(frame, str):
                raw_text = frame
            else:
                return []

            # Fast drop for the thousands of non-timeline frames (e.g. activity).
            if '"timeline"' not in raw_text:
                return []
            try:
                payload = json.loads(raw_text)
            except (ValueError, TypeError):
                logger.debug("Ignoring malformed Plex websocket frame")
                return []

        if not isinstance(payload, Mapping):
            return []

        container = payload.get("NotificationContainer")
        if not isinstance(container, Mapping):
            container = payload

        frame_type = str(container.get("type") or "").strip().lower()
        if frame_type != "timeline":
            return []

        entries = container.get("TimelineEntry")
        if not isinstance(entries, list) or not entries:
            return []

        ts = self._clock() if now is None else float(now)
        self._prune_expired(ts)

        emitted: List[ArrivalEvent] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            if str(entry.get("identifier") or "").strip() != PLEX_LIBRARY_IDENTIFIER:
                continue

            section_id = _safe_int(entry.get("sectionID"))
            if section_id is None or section_id <= 0:
                continue

            entry_type = _safe_int(entry.get("type"))
            if entry_type is None or entry_type not in SUPPORTED_TIMELINE_TYPES:
                continue

            item_id = str(entry.get("itemID") or "").strip()
            if not item_id:
                continue

            state = _safe_int(entry.get("state"))
            if state is None:
                continue

            metadata_state = str(entry.get("metadataState") or "").strip().lower()

            if state == 9:
                logger.debug(
                    "Plex timeline state=9 (unmapped) item_id=%s type=%d",
                    item_id,
                    entry_type,
                )
                continue

            if state in (0, 1) and metadata_state == "created":
                self._seen_created[item_id] = ts
                continue

            if state == 5 and not metadata_state:
                created_at = self._seen_created.pop(item_id, None)
                if created_at is not None and (ts - created_at) <= self._created_ttl_seconds:
                    emitted.append(
                        ArrivalEvent(
                            source="plex-events",
                            platform="plex",
                            kind="added",
                            media_type=SUPPORTED_TIMELINE_TYPES[entry_type],
                            ids={
                                "rating_key": item_id,
                                "section_id": str(section_id),
                            },
                            occurred_at=_safe_float(entry.get("updatedAt")),
                        )
                    )
                else:
                    logger.debug(
                        "Plex timeline state=5 without prior created item_id=%s type=%d",
                        item_id,
                        entry_type,
                    )

        return emitted


class ExponentialBackoff:
    """Exponential reconnect backoff capped at ``max_seconds`` (default 5 min)."""

    def __init__(
        self,
        *,
        initial_seconds: float = DEFAULT_INITIAL_BACKOFF_SECONDS,
        max_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    ) -> None:
        self._initial = float(initial_seconds)
        self._max = float(max_seconds)
        self._attempt = 0

    @property
    def attempt(self) -> int:
        return self._attempt

    def next_delay(self, *, plex_url: str = "") -> float:
        delay = min(self._max, self._initial * (2.0 ** self._attempt))
        self._attempt += 1
        if plex_url:
            remaining = circuit_remaining_seconds(plex_url)
            if remaining is not None and remaining > delay:
                delay = min(self._max, float(remaining))
        return delay

    def reset(self) -> None:
        self._attempt = 0


def _default_ws_connect(ws_url: str, *, headers: Mapping[str, str]) -> Any:
    from websockets.sync.client import connect

    return connect(
        ws_url,
        additional_headers=dict(headers),
        open_timeout=10,
        ping_interval=20,
        ping_timeout=20,
        close_timeout=5,
    )


class PlexEventStreamListener:
    """Background daemon listener for Plex's notifications websocket."""

    name = "plex-events"
    platform = "plex"

    def __init__(
        self,
        *,
        db_factory: Callable[[], Database],
        settings_factory: Callable[[], Settings],
        batch_window_seconds: float = DEFAULT_BATCH_WINDOW_SECONDS,
        initial_backoff_seconds: float = DEFAULT_INITIAL_BACKOFF_SECONDS,
        max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        ws_connect: Optional[Callable[..., Any]] = None,
        process_fn: Callable[..., Any] = process_arrivals,
    ) -> None:
        self._db_factory = db_factory
        self._settings_factory = settings_factory
        self._batch_window_seconds = float(batch_window_seconds)
        self._clock = clock
        self._ws_connect = ws_connect or _default_ws_connect
        self._process_fn = process_fn
        self._parser = PlexTimelineParser(clock=clock)
        self._backoff = ExponentialBackoff(
            initial_seconds=initial_backoff_seconds,
            max_seconds=max_backoff_seconds,
        )
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._connected = False
        self._last_event_at: Optional[float] = None
        self._last_error: Optional[str] = None

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._connected

    def status_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": bool(self._thread and self._thread.is_alive()),
                "connected": self._connected,
                "last_event_at": self._last_event_at,
                "last_error": self._last_error,
            }

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="plex-event-stream",
        )
        self._thread.start()

    def stop(self, *, timeout: float = 5.0) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._connected = False

    def _flush_batch(self, events: Sequence[ArrivalEvent], settings: Settings) -> None:
        if not events:
            return
        try:
            self._process_fn(self._db_factory(), settings, list(events))
            with self._lock:
                self._last_event_at = time.time()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Plex event stream batch processing failed: %s", redact_url_token(str(exc)))

    def _run_once(self, settings: Settings) -> None:
        plex_url = str(settings.plex_url or "").strip()
        plex_token = str(settings.plex_token or "").strip()
        ws_url = build_notifications_ws_url(plex_url, plex_token)
        safe_url = redact_url_token(ws_url)
        headers = {
            "Accept": "application/json",
            "X-Plex-Token": plex_token,
        }

        pending: List[ArrivalEvent] = []
        batch_started_at: Optional[float] = None

        logger.info("Connecting Plex event stream: %s", safe_url)
        with self._ws_connect(ws_url, headers=headers) as conn:
            with self._lock:
                self._connected = True
                self._last_error = None
            self._backoff.reset()
            host_circuits.record_success(plex_url)

            while not self._stop_event.is_set():
                current_settings = self._settings_factory()
                if not getattr(current_settings, "arrivals_event_stream", True):
                    break

                try:
                    frame = conn.recv(timeout=1.0)
                except TimeoutError:
                    frame = None

                now = self._clock()
                if frame is not None:
                    new_events = self._parser.parse_frame(frame, now=now)
                    if new_events:
                        if not pending:
                            batch_started_at = now
                        pending.extend(new_events)

                if pending and batch_started_at is not None:
                    if (now - batch_started_at) >= self._batch_window_seconds:
                        batch = list(pending)
                        pending.clear()
                        batch_started_at = None
                        self._flush_batch(batch, current_settings)

        if pending:
            self._flush_batch(pending, self._settings_factory())

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            settings = self._settings_factory()
            plex_url = str(settings.plex_url or "").strip()
            plex_token = str(settings.plex_token or "").strip()
            enabled = bool(getattr(settings, "arrivals_event_stream", True))

            if not enabled or not plex_url or not plex_token:
                with self._lock:
                    self._connected = False
                self._stop_event.wait(_IDLE_RECHECK_SECONDS)
                continue

            if is_host_circuit_open(plex_url):
                with self._lock:
                    self._connected = False
                wait_s = min(
                    DEFAULT_MAX_BACKOFF_SECONDS,
                    max(1.0, float(circuit_remaining_seconds(plex_url) or 10.0)),
                )
                logger.debug("Plex event stream waiting for host circuit cooldown (%.1fs)", wait_s)
                self._stop_event.wait(wait_s)
                continue

            try:
                self._run_once(settings)
                if self._stop_event.is_set():
                    break
            except Exception as exc:  # noqa: BLE001
                safe_err = redact_url_token(str(exc))
                host_circuits.record_failure(plex_url, safe_err)
                with self._lock:
                    self._connected = False
                    self._last_error = safe_err
                delay = self._backoff.next_delay(plex_url=plex_url)
                logger.warning(
                    "Plex event stream disconnected (%s); retrying in %.0fs",
                    safe_err,
                    delay,
                )
                self._stop_event.wait(delay)
                continue

            with self._lock:
                self._connected = False
            delay = self._backoff.next_delay(plex_url=plex_url)
            self._stop_event.wait(delay)


_listener: Optional[PlexEventStreamListener] = None


def set_plex_event_listener(listener: Optional[PlexEventStreamListener]) -> None:
    global _listener
    _listener = listener


def get_plex_event_listener() -> Optional[PlexEventStreamListener]:
    return _listener
