"""Getting the next episode ready while this one plays (Native Play).

When a member starts an episode, the next one in order is planned for the same
device profile, one title at a time, at idle CPU and disk priority:

- it plays as it is (direct): the start of the file is read ahead, so its
  first segments come from memory;
- it needs only a new container or new audio (remux, audio, try): a copy is
  made beside the original (``engine.beside_copies``), video copied as it is,
  so the next play needs no ffmpeg at all and starts at once;
- it needs a video transcode or Plex: nothing is done now. A live transcode
  ahead of time would hold CPU for the whole episode.

A movie that stays paused gets the same treatment for itself (the service asks).

Nothing here starts under tests unless a test asks for it.
"""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

COPY_TIMEOUT_S = 45 * 60
_COPY_PLANS = {"remux", "audio", "try"}


def run_copy_command(command: list[str], destination: Path) -> str:
    """Run one copy at idle priority. Not through the heavy-job slot: that slot
    refuses work while anything plays, and this runs exactly then."""
    from projectionist.engine.media_slot import media_command

    try:
        completed = subprocess.run(
            media_command(command),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=COPY_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        logger.info("prewarm copy did not finish: %s", error)
        return "failed"
    if completed.returncode == 0 and destination.is_file() and destination.stat().st_size > 0:
        return "complete"
    return "failed"


class Prewarmer:
    def __init__(
        self,
        *,
        data_dir: Path,
        settings_factory: Callable[[], Any],
        db_factory: Callable[[], Any],
        runner: Callable[[list[str], Path], str] = run_copy_command,
        enabled: Optional[bool] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self._settings = settings_factory
        self._db = db_factory
        self._runner = runner
        self.enabled = (not os.environ.get("PYTEST_CURRENT_TEST")) if enabled is None else bool(enabled)
        self._queue: "queue.Queue[tuple[str, Any]]" = queue.Queue()
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self.last: dict[str, str] = {}

    def request(self, rating_key: str, profile: Any) -> bool:
        """Queue the title; False when off, already queued, or without a key."""
        key = str(rating_key or "").strip()
        if not self.enabled or not key or profile is None:
            return False
        with self._lock:
            if key in self._pending:
                return False
            self._pending.add(key)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="native-play-prewarm", daemon=True)
                self._thread.start()
        self._queue.put((key, profile))
        return True

    def _work(self) -> None:
        while True:
            try:
                key, profile = self._queue.get(timeout=60)
            except queue.Empty:
                with self._lock:
                    if self._queue.empty():
                        self._thread = None
                        return
                continue
            try:
                outcome = self.prepare(key, profile)
                logger.info("prewarm %s: %s", key, outcome)
            except Exception:  # noqa: BLE001 - pre-warm never disturbs playback
                logger.info("prewarm %s failed", key, exc_info=True)
                outcome = "failed"
            finally:
                with self._lock:
                    self._pending.discard(key)
            self.last[key] = outcome

    def prepare(self, rating_key: str, profile: Any) -> str:
        """Get one title ready for ``profile``. Returns what was done."""
        from projectionist.engine import beside_copies
        from projectionist.engine.routes import describe_title, household_media_source
        from projectionist.engine.tries import failed_try_keys
        from projectionist.playback.chain import build_chain
        from projectionist.web.playback_prefs import preferred_audio_languages

        settings, db = self._settings(), self._db()
        if not beside_copies.needs_preparing(self.data_dir, rating_key):
            return "ready"
        source = household_media_source(settings, db)
        asset = describe_title(settings, db, self.data_dir, rating_key, background=True, source=source)
        if not (asset.readable and asset.local_path and asset.probe is not None):
            return "no_file"
        chain = build_chain(asset, profile, failed_tries=failed_try_keys(self.data_dir), source=source)
        first = chain[0] if chain else None
        if first is None or first.kind != "file":
            return "needs_transcode"
        if first.plan == "direct":
            beside_copies.warm_read(Path(asset.local_path))
            return "warm"
        if first.plan in _COPY_PLANS:
            return beside_copies.make_copy(
                self.data_dir,
                rating_key,
                Path(asset.local_path),
                asset.probe,
                plan=first.plan,
                budget_bytes=int(getattr(settings.engine, "copy_budget_bytes", 0) or 0),
                runner=self._runner,
                languages=preferred_audio_languages(db),
            )
        return "needs_transcode"
