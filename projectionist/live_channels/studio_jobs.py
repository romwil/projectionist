"""Live Studio background work: one rebuild job per channel, and the nightly upkeep loop.

Two channels can rebuild at once; the same channel can't (``ChannelBusy``).
This replaces the single global Live job slot for Live Studio channels.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Optional

from projectionist.live_channels import studio_store as store

logger = logging.getLogger(__name__)

DEFAULT_REBUILD_AT = "04:00"
_TICK_SECONDS = 600
_TOP_UP_MS = 13 * 24 * 3600 * 1000


class ChannelBusy(RuntimeError):
    """That channel already has a rebuild running."""


class StudioJobs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: Dict[str, Dict[str, Any]] = {}
        self._last: Dict[str, Dict[str, Any]] = {}
        self._pending: Dict[str, Callable[[], Any]] = {}

    def busy(self, channel_id: str) -> bool:
        with self._lock:
            return channel_id in self._running

    def status(self, channel_id: str) -> Dict[str, Any]:
        with self._lock:
            running = self._running.get(channel_id)
            last = self._last.get(channel_id)
        if running is not None:
            return {"state": "running", "kind": running["kind"], "started_at": running["started_at"]}
        if last is not None:
            return dict(last)
        return {"state": "idle"}

    def _claim(self, channel_id: str, kind: str) -> None:
        with self._lock:
            if channel_id in self._running:
                raise ChannelBusy(channel_id)
            self._running[channel_id] = {"kind": kind, "started_at": time.time()}

    def _finish(self, channel_id: str, kind: str, result: Any, error: Optional[str]) -> None:
        with self._lock:
            self._running.pop(channel_id, None)
            self._last[channel_id] = {
                "state": "failed" if error else "done",
                "kind": kind,
                "finished_at": time.time(),
                "error": error or "",
                "result": result if isinstance(result, dict) else {},
            }

    def run(self, channel_id: str, fn: Callable[[], Any], *, kind: str = "rebuild") -> Any:
        """Run ``fn`` now on this thread, holding the channel's slot."""
        self._claim(channel_id, kind)
        result: Any = None
        error: Optional[str] = None
        try:
            result = fn()
            return result
        except Exception as exc:  # noqa: BLE001 - recorded for the owner's status
            error = str(exc) or exc.__class__.__name__
            raise
        finally:
            self._finish(channel_id, kind, result, error)

    def start(
        self,
        channel_id: str,
        fn: Callable[[], Any],
        *,
        kind: str = "rebuild",
        coalesce: bool = False,
    ) -> Dict[str, Any]:
        """Run ``fn`` in the background, holding the channel's slot.

        With ``coalesce``, a channel that is already rebuilding runs ``fn`` once
        more when it finishes (an edit made mid-rebuild isn't lost).
        """
        try:
            self._claim(channel_id, kind)
        except ChannelBusy:
            if not coalesce:
                raise
            with self._lock:
                self._pending[channel_id] = fn
            return {"state": "queued", "kind": kind, "channel_id": channel_id}

        def _target() -> None:
            work: Optional[Callable[[], Any]] = fn
            while work is not None:
                result: Any = None
                error: Optional[str] = None
                try:
                    result = work()
                except Exception as exc:  # noqa: BLE001
                    error = str(exc) or exc.__class__.__name__
                    logger.exception("Live Studio %s failed for %s", kind, channel_id)
                with self._lock:
                    work = self._pending.pop(channel_id, None)
                if work is None:
                    self._finish(channel_id, kind, result, error)

        threading.Thread(target=_target, name=f"live-studio-{kind}-{channel_id[:8]}", daemon=True).start()
        return {"state": "running", "kind": kind, "channel_id": channel_id}


_JOBS = StudioJobs()


def get_jobs() -> StudioJobs:
    return _JOBS


def rebuild_channel(db: Any, settings: Any, channel_id: str, *, now_ms: Optional[int] = None) -> Dict[str, Any]:
    from projectionist.live_channels.programme import build_programme

    with store.connect(settings, db=db) as conn:
        if conn is None:
            return {"ok": False, "reason": "no_database"}
        return build_programme(conn, channel_id, settings=settings, db=db, now_ms=now_ms)


def _rebuild_due(channel: Dict[str, Any], now: datetime, until_ms: int) -> bool:
    """Never built, the horizon is running short, or tonight's rebuild time has passed."""
    built = channel.get("programme_built_at")
    if not built:
        return True
    if until_ms < now.timestamp() * 1000 + _TOP_UP_MS:
        return True
    raw = str((channel.get("rules") or {}).get("rebuild_at") or DEFAULT_REBUILD_AT)
    try:
        hour, minute = (int(part) for part in raw.split(":", 1))
    except ValueError:
        hour, minute = 4, 0
    due = now.replace(hour=hour % 24, minute=minute % 60, second=0, microsecond=0)
    if due > now:
        due -= timedelta(days=1)
    return float(built) < due.timestamp()


def upkeep(db: Any, settings: Any, *, now_ms: Optional[int] = None) -> Dict[str, Any]:
    """One pass: import new lineup channels, then rebuild what's due. No-op while the flag is off."""
    from projectionist.live_channels.native_schedule import studio_enabled
    from projectionist.live_channels.studio_import import import_lineup

    if not studio_enabled(settings):
        return {"skipped": "live_studio_off"}
    now = int(now_ms if now_ms is not None else time.time() * 1000)
    report: Dict[str, Any] = {"imported": 0, "rebuilt": [], "busy": []}
    with store.connect(settings, db=db) as conn:
        if conn is None or not store.tables_ready(conn):
            return {"skipped": "no_tables"}
        imported = import_lineup(conn, settings, db=db, now_ms=now)
        report["imported"] = len(imported["imported"])
        channels = store.list_channels(conn, enabled_only=True)
        horizons = {
            str(row[0]): int(row[1] or 0)
            for row in conn.execute("SELECT channel_id, MAX(ends_at_ms) FROM live_airings GROUP BY channel_id")
        }
    local_now = datetime.fromtimestamp(now / 1000).astimezone()
    for channel in channels:
        cid = str(channel["id"])
        if not _rebuild_due(channel, local_now, horizons.get(cid, 0)):
            continue
        try:
            get_jobs().run(cid, lambda cid=cid: rebuild_channel(db, settings, cid, now_ms=now), kind="nightly")
            report["rebuilt"].append(cid)
        except ChannelBusy:
            report["busy"].append(cid)
        except Exception:  # noqa: BLE001 - one channel never stops the others
            logger.exception("Live Studio nightly rebuild failed for %s", cid)
    return report


class StudioMaintainer:
    def __init__(self, db_factory: Callable[[], Any], settings_factory: Callable[[], Any], tick_seconds: int = _TICK_SECONDS):
        self._db_factory = db_factory
        self._settings_factory = settings_factory
        self._tick = tick_seconds
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="live-studio-upkeep", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        delay = 30.0  # let start-up finish first
        while not self._stop.wait(delay):
            delay = float(self._tick)
            try:
                upkeep(self._db_factory(), self._settings_factory())
            except Exception:  # noqa: BLE001 - the loop keeps going
                logger.exception("Live Studio upkeep failed")


_MAINTAINER: Optional[StudioMaintainer] = None


def start_maintainer(db_factory: Callable[[], Any], settings_factory: Callable[[], Any]) -> None:
    global _MAINTAINER
    if _MAINTAINER is None:
        _MAINTAINER = StudioMaintainer(db_factory, settings_factory)
    _MAINTAINER.start()


def stop_maintainer() -> None:
    if _MAINTAINER is not None:
        _MAINTAINER.stop()
