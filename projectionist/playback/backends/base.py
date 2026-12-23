"""The small interface every playback backend implements.

A backend produces fMP4 HLS for one title at one position. The session owns
position, the plan chain and the stable playlist the client sees; a backend
only knows how to start, restart and stop its producer, where its current run
writes, and whether that run is healthy.

Every backend serves fMP4 with timestamps that start at zero for each run
(Task 7 spike: hls.js cannot cross from MPEG-TS to fMP4, nor keep Plex's
``copyts`` timestamps across a discontinuity). Each run writes into its own
directory as ``stream.m3u8`` + ``init.mp4`` + segments, so the session can keep
serving a run's segments after the backend has moved on.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal, Optional, Protocol, runtime_checkable

HealthState = Literal["ok", "slow", "dead"]

PLAYLIST_NAME = "stream.m3u8"
INIT_NAME = "init.mp4"
# A run that has not published a playlist this long after it started is slow.
SLOW_AFTER_S = 8.0


@dataclass(frozen=True)
class BackendStart:
    """Where a (re)started run really begins, and where it writes.

    ``actual_start_ms`` is the keyframe the producer starts on (at or before
    the requested position for a copy, the requested position for a transcode).
    Captions and the session timeline use it, never the requested position.
    """

    actual_start_ms: int
    init_name: Optional[str]
    directory: Optional[Path] = None


@dataclass(frozen=True)
class SegmentResponse:
    """One file of a run: a local path to stream, or bytes already in memory."""

    path: Optional[Path] = None
    body: Optional[bytes] = None
    content_type: str = "video/mp4"


@runtime_checkable
class Backend(Protocol):
    kind: str  # file, copy, plex

    def start(self, at_ms: int) -> BackendStart: ...

    def seek(self, at_ms: int) -> BackendStart: ...

    def set_quality(self, step: str) -> BackendStart: ...

    def set_audio(self, track_id: str) -> None: ...

    def media_playlist(self) -> Optional[str]: ...

    def segment(self, name: str) -> SegmentResponse: ...

    def health(self) -> HealthState: ...

    def stop(self) -> None: ...

    def pids(self) -> list[int]: ...


class ProcessLike(Protocol):
    pid: int

    def poll(self) -> Optional[int]: ...

    def terminate(self) -> None: ...

    def wait(self, timeout: Optional[float] = None) -> Any: ...


Spawner = Callable[[list[str], Path], ProcessLike]


def default_spawner(argv: list[str], cwd: Path) -> ProcessLike:
    """Start ffmpeg in its own process group so a stop also ends any child."""
    log = open(cwd / "ffmpeg.log", "ab")
    try:
        return subprocess.Popen(
            argv,
            cwd=str(cwd),
            stdout=subprocess.DEVNULL,
            stderr=log,
            start_new_session=True,
        )
    finally:
        log.close()


def content_type_for(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".m3u8"):
        return "application/vnd.apple.mpegurl"
    if lower.endswith(".vtt"):
        return "text/vtt"
    return "video/mp4"


def safe_child(root: Path, name: str) -> Path:
    """``root/name`` when ``name`` is a plain file name inside ``root``; else ValueError."""
    raw = str(name or "").strip()
    if not raw or "/" in raw or "\\" in raw or raw in {".", ".."} or raw.startswith("."):
        raise ValueError("invalid segment name")
    candidate = (root / raw).resolve()
    candidate.relative_to(root.resolve())
    return candidate


def stop_process(process: Optional[ProcessLike], *, grace_s: float = 3.0) -> None:
    """Terminate ``process`` and wait for it, so no ffmpeg outlives its run."""
    if process is None:
        return
    try:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (OSError, AttributeError, TypeError):
            process.terminate()
        try:
            process.wait(timeout=grace_s)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (OSError, AttributeError, TypeError):
                pass
    except OSError:
        pass


class RunBackend:
    """Shared plumbing for a backend whose run is one local ffmpeg writing fMP4 HLS.

    Subclasses build the argv for a run (``_argv``) and may refine where the
    run really starts (``_anchor_ms``). Each start, seek, quality or audio
    change ends the old process and begins a fresh run directory.
    """

    kind = "file"

    def __init__(
        self,
        *,
        workdir: Path,
        spawner: Optional[Spawner] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.workdir = Path(workdir)
        self._spawn = spawner or default_spawner
        self._clock = clock
        self._process: Optional[ProcessLike] = None
        self._run_dir: Optional[Path] = None
        self._run_count = 0
        self._started_at = 0.0
        self._position_ms = 0
        self.quality = "original"
        self.audio_id: Optional[str] = None
        self.failed_fetches = 0

    # --- subclass hooks -------------------------------------------------
    def _argv(self, at_ms: int) -> list[str]:  # pragma: no cover - abstract
        raise NotImplementedError(f"{type(self).__name__} must build its ffmpeg argv ({at_ms})")

    def _anchor_ms(self, at_ms: int) -> int:
        return max(0, int(at_ms))

    # --- Backend ----------------------------------------------------------
    @property
    def run_directory(self) -> Optional[Path]:
        return self._run_dir

    def start(self, at_ms: int) -> BackendStart:
        self._end_process()
        anchor = self._anchor_ms(at_ms)
        # A failover or a restart makes a new backend of the same kind in the same
        # session folder: take the next unused run folder, never a previous run's.
        self.workdir.mkdir(parents=True, exist_ok=True)
        while True:
            self._run_count += 1
            run_dir = self.workdir / f"{self.kind}-{self._run_count:03d}"
            try:
                run_dir.mkdir()
                break
            except FileExistsError:
                continue
        self._run_dir = run_dir
        self._position_ms = int(at_ms)
        self.failed_fetches = 0
        self._started_at = self._clock()
        # ffmpeg gets the requested time (a copy lands on the keyframe at or
        # before it); the anchor is where that run really starts.
        self._process = self._spawn(self._argv(int(at_ms)), run_dir)
        return BackendStart(actual_start_ms=anchor, init_name=INIT_NAME, directory=run_dir)

    def seek(self, at_ms: int) -> BackendStart:
        return self.start(at_ms)

    def set_quality(self, step: str) -> BackendStart:
        self.quality = str(step or "original")
        return self.start(self._position_ms)

    def configure(self, *, quality: str = "original", audio_id: Optional[str] = None) -> None:
        """Set quality and audio before the first start (a new step inherits the session's choice)."""
        self.quality = str(quality or "original")
        self.audio_id = str(audio_id or "") or None

    def note_position(self, at_ms: int) -> None:
        """Where the player is now, so a quality change restarts there."""
        self._position_ms = max(0, int(at_ms))

    def set_audio(self, track_id: str) -> None:
        self.audio_id = str(track_id or "") or None

    def media_playlist(self) -> Optional[str]:
        if self._run_dir is None:
            return None
        path = self._run_dir / PLAYLIST_NAME
        if not path.is_file():
            return None
        text = path.read_text(encoding="utf-8", errors="replace")
        return text if "#EXTINF" in text else None

    def segment(self, name: str) -> SegmentResponse:
        if self._run_dir is None:
            raise FileNotFoundError(name)
        path = safe_child(self._run_dir, name)
        if not path.is_file():
            self.failed_fetches += 1
            raise FileNotFoundError(name)
        self.failed_fetches = 0
        return SegmentResponse(path=path, content_type=content_type_for(name))

    def health(self) -> HealthState:
        if self._run_dir is None:
            return "dead"
        if self.failed_fetches >= 2:
            return "dead"
        process = self._process
        exited = process is not None and process.poll() is not None
        playlist = self.media_playlist()
        if exited:
            code = process.poll() if process is not None else 0
            finished = playlist is not None and "#EXT-X-ENDLIST" in playlist
            if code == 0 and finished:
                return "ok"
            return "dead"
        if playlist is None and self._clock() - self._started_at > SLOW_AFTER_S:
            return "slow"
        return "ok"

    def stop(self) -> None:
        self._end_process()

    def pids(self) -> list[int]:
        process = self._process
        if process is None or process.poll() is not None:
            return []
        return [int(process.pid)]

    def _end_process(self) -> None:
        process, self._process = self._process, None
        stop_process(process)
