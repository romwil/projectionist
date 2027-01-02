"""Shared fakes for the Native Play session tests: a backend that writes run playlists by hand."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Optional

from projectionist.library.db import Database
from projectionist.playback.backends.base import Backend, BackendStart, SegmentResponse
from projectionist.playback.session import PlanStep, SessionRuntime, new_session
from projectionist.playback.store import SessionStore

CHAIN = [
    PlanStep("copy", "remux", "a ready copy plays here"),
    PlanStep("file", "transcode", "software transcode to 1080p H.264"),
    PlanStep("plex", "transcode", "Plex as overflow"),
]

_PIDS = {"next": 4000}


class FakeBackend:
    """Writes a run playlist on start; tests flip health and growth by hand."""

    def __init__(self, kind: str, workdir: Path, *, fail_start: bool = False, early_ms: int = 0) -> None:
        self.kind = kind
        self.workdir = workdir
        self.fail_start = fail_start
        self.early_ms = early_ms  # how far before the place asked for its stream begins
        self.started_at: list[int] = []
        self.stopped = False
        self.state = "ok"
        self.runs = 0
        self.run_dir: Optional[Path] = None
        self.pid = 0
        self.quality = "original"
        self.audio: Optional[str] = None

    def start(self, at_ms: int) -> BackendStart:
        if self.fail_start:
            raise RuntimeError("cannot start")
        self.runs += 1
        self.started_at.append(at_ms)
        _PIDS["next"] += 1
        self.pid = _PIDS["next"]
        self.stopped = False
        self.run_dir = self.workdir / f"{self.kind}-{self.runs}-{at_ms}"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        return BackendStart(actual_start_ms=max(0, at_ms - self.early_ms), init_name="init.mp4", directory=self.run_dir)

    def produce(self, seconds: float, segments: int = 1, *, finished: bool = False, files: bool = False) -> None:
        assert self.run_dir is not None
        lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-TARGETDURATION:6", '#EXT-X-MAP:URI="init.mp4"']
        for i in range(segments):
            lines += [f"#EXTINF:{seconds:.3f},", f"seg_{i:04d}.m4s"]
        if finished:
            lines.append("#EXT-X-ENDLIST")
        (self.run_dir / "stream.m3u8").write_text("\n".join(lines) + "\n")
        if not files:
            return
        (self.run_dir / "init.mp4").write_bytes(b"init")
        for i in range(segments):
            (self.run_dir / f"seg_{i:04d}.m4s").write_bytes(b"seg")

    def seek(self, at_ms: int) -> BackendStart:
        return self.start(at_ms)

    def set_quality(self, step: str) -> BackendStart:
        self.quality = step
        return self.start(self.started_at[-1] if self.started_at else 0)

    def set_audio(self, track_id: str) -> None:
        self.audio = track_id

    def media_playlist(self) -> Optional[str]:
        if self.run_dir is None or not (self.run_dir / "stream.m3u8").is_file():
            return None
        return (self.run_dir / "stream.m3u8").read_text()

    def segment(self, name: str) -> SegmentResponse:
        return SegmentResponse(body=b"x")

    def health(self):
        return self.state

    def stop(self) -> None:
        self.stopped = True

    def pids(self) -> list[int]:
        return [] if self.stopped else [self.pid]


class Harness:
    def __init__(self, root: Path, db: Database, clock_start: float = 1_000.0) -> None:
        self.root = root
        self.now = clock_start
        self.made: list[FakeBackend] = []
        self.failing: set[str] = set()
        self.early: dict[str, int] = {}
        self.events: list[tuple[str, dict]] = []
        self.ended: list[str] = []
        self.store = SessionStore(db)
        self.runtime = SessionRuntime(
            self.store,
            self.factory,
            emit=lambda session, kind, **detail: self.events.append((kind, detail)),
            on_end_of_chain=lambda session: self.ended.append(session.rating_key),
            clock=lambda: self.now,
        )

    def factory(self, session, step: PlanStep) -> Backend:
        backend = FakeBackend(
            step.kind,
            self.root / session.id,
            fail_start=step.kind in self.failing,
            early_ms=self.early.get(step.kind, 0),
        )
        self.made.append(backend)
        return backend  # type: ignore[return-value]


def _ensure_playback_secret() -> None:
    """Native Play and library path tokens derive from the session secret (SEC-046)."""
    if not (os.environ.get("DATA_DIR") or "").strip():
        root = Path(tempfile.gettempdir()) / "projectionist-playback-tests"
        root.mkdir(parents=True, exist_ok=True)
        os.environ["DATA_DIR"] = str(root)
    if not (os.environ.get("PROJECTIONIST_SESSION_SECRET") or "").strip():
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "playback-unit-session-secret"


def make(rating_key: str = "rk-1", user_id: str = "member-1", position_ms: int = 0, now: float = 1_000.0):
    _ensure_playback_secret()
    return new_session(
        user_id=user_id,
        client="web",
        profile_id="chrome",
        rating_key=rating_key,
        position_ms=position_ms,
        chain=list(CHAIN),
        duration_ms=7_200_000,
        profile={"id": "chrome"},
        info={"title": "Placeholder Film"},
        now=now,
    )


def write_prepared(command: list[str], destination: Path, body: bytes) -> str:
    """What packing leaves behind, without ffmpeg: ``body`` and an index that fits it."""
    index = Path(command[command.index("--index") + 1])
    tracks = int(command[command.index("--audio-tracks") + 1])
    destination.write_bytes(body)
    parts = {str(track): [0, len(body)] for track in range(1, tracks + 2)}
    index.write_text(
        json.dumps(
            {"version": 1, "size": len(body), "header": 0, "segments": [{"start": 0, "seconds": 6.0, "parts": parts}]}
        ),
        encoding="utf-8",
    )
    return "complete"
