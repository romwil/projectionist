"""Native Play phase 1: the playback session, its SQLite store and the runtime lifecycle."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Optional

from projectionist.library.db import Database
from projectionist.library.db.migrations import CURRENT_SCHEMA_VERSION
from projectionist.playback.backends.base import Backend, BackendStart, SegmentResponse
from projectionist.playback.session import (
    EndOfChain,
    PlanStep,
    SessionRuntime,
    new_session,
    playlist_duration_ms,
)
from projectionist.playback.store import SessionNotFound, SessionStore

CHAIN = [
    PlanStep("copy", "remux", "a ready copy plays here"),
    PlanStep("file", "transcode", "software transcode to 1080p H.264"),
    PlanStep("plex", "transcode", "Plex as overflow"),
]

_PIDS = {"next": 4000}


class FakeBackend:
    """Writes a run playlist on start; tests flip health and growth by hand."""

    def __init__(self, kind: str, workdir: Path, *, fail_start: bool = False) -> None:
        self.kind = kind
        self.workdir = workdir
        self.fail_start = fail_start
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
        return BackendStart(actual_start_ms=at_ms, init_name="init.mp4", directory=self.run_dir)

    def produce(self, seconds: float, segments: int = 1, *, finished: bool = False) -> None:
        assert self.run_dir is not None
        lines = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-TARGETDURATION:6", '#EXT-X-MAP:URI="init.mp4"']
        for i in range(segments):
            lines += [f"#EXTINF:{seconds:.3f},", f"seg_{i:04d}.m4s"]
        if finished:
            lines.append("#EXT-X-ENDLIST")
        (self.run_dir / "stream.m3u8").write_text("\n".join(lines) + "\n")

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
        backend = FakeBackend(step.kind, self.root / session.id, fail_start=step.kind in self.failing)
        self.made.append(backend)
        return backend  # type: ignore[return-value]


def make(rating_key: str = "rk-1", user_id: str = "member-1", position_ms: int = 0, now: float = 1_000.0):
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


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = Database(self.root / "play.db")
        self.store = SessionStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_migration_number_is_current(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 97)

    def test_session_round_trips_through_sqlite(self) -> None:
        session = make(position_ms=12_345)
        session.swaps.append({"from": "copy:remux", "to": "plex:transcode", "at_ms": 1, "reason": "x"})
        session.audio_id = "a2"
        session.subtitle_id = "en"
        self.store.save(session)
        loaded = self.store.load(session.id)
        self.assertEqual(loaded.position_ms, 12_345)
        self.assertEqual(loaded.chain, CHAIN)
        self.assertEqual(loaded.media_token, session.media_token)
        self.assertEqual(loaded.swaps, session.swaps)
        self.assertEqual((loaded.audio_id, loaded.subtitle_id), ("a2", "en"))
        self.assertEqual(loaded.profile, {"id": "chrome"})
        self.assertEqual(loaded.info["title"], "Placeholder Film")

    def test_load_unknown_session_raises(self) -> None:
        with self.assertRaises(SessionNotFound):
            self.store.load("missing")

    def test_close_idle_closes_only_sessions_idle_over_2_minutes(self) -> None:
        fresh = make(now=1_000.0)
        fresh.last_seen_at = 1_000.0 - 119
        stale = make(now=1_000.0)
        stale.last_seen_at = 1_000.0 - 121
        self.store.save(fresh)
        self.store.save(stale)
        self.assertEqual(self.store.close_idle(now=1_000.0), [stale.id])
        self.assertEqual(self.store.load(stale.id).state, "stopped")
        self.assertEqual(self.store.load(fresh.id).state, "starting")
        self.assertEqual([s.id for s in self.store.active()], [fresh.id])

    def test_restart_marks_recent_sessions_for_respawn(self) -> None:
        recent = make(now=1_000.0, position_ms=600_000)
        recent.last_seen_at = 990.0
        old = make(now=1_000.0)
        old.last_seen_at = 700.0
        self.store.save(recent)
        self.store.save(old)
        self.store.record_pids(recent.id, [111])
        closed, respawn = self.store.recover_after_restart(now=1_000.0)
        self.assertEqual(closed, [old.id])
        self.assertEqual(respawn, [recent.id])
        loaded = self.store.load(recent.id)
        self.assertTrue(loaded.needs_respawn)
        self.assertEqual(loaded.position_ms, 600_000)
        self.assertEqual(self.store.pids_for(recent.id), [])

    def test_orphans_lists_pids_without_a_live_session(self) -> None:
        live = make()
        dead = make()
        self.store.save(live)
        dead.state = "stopped"
        self.store.save(dead)
        self.store.record_pids(live.id, [10, 11])
        self.store.record_pids(dead.id, [20])
        self.store.record_pids("gone", [30])
        self.assertEqual(self.store.orphans({10, 11, 20, 30, 99}), [20, 30])
        self.assertEqual(self.store.orphans(set()), [])


class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = Database(self.root / "play.db")
        self.h = Harness(self.root, self.db)

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_open_starts_first_step_and_records_its_pid(self) -> None:
        session = self.h.runtime.open(make(position_ms=90_000))
        self.assertEqual(session.step.kind, "copy")
        self.assertEqual(self.h.made[0].started_at, [90_000])
        self.assertEqual(self.h.store.pids_for(session.id), [self.h.made[0].pid])
        self.assertEqual(len(session.runs), 1)

    def test_open_moves_down_the_chain_when_a_step_cannot_start(self) -> None:
        self.h.failing = {"copy"}
        session = self.h.runtime.open(make())
        self.assertEqual(session.step.kind, "file")
        self.assertEqual(session.swaps[0]["reason"], "start_failed")

    def test_two_sessions_same_member_same_title_are_independent(self) -> None:
        a = self.h.runtime.open(make())
        b = self.h.runtime.open(make())
        self.assertNotEqual(a.id, b.id)
        self.assertNotEqual(a.media_token, b.media_token)
        a_backend, b_backend = self.h.made
        self.h.runtime.stop(a)
        self.assertTrue(a_backend.stopped)
        self.assertFalse(b_backend.stopped)
        self.assertEqual(self.h.store.pids_for(a.id), [])
        self.assertEqual(self.h.store.pids_for(b.id), [b_backend.pid])
        self.assertEqual(self.h.store.load(a.id).state, "stopped")

    def test_stop_returns_the_pids_that_were_running(self) -> None:
        session = self.h.runtime.open(make())
        pid = self.h.made[0].pid
        self.assertEqual(self.h.runtime.stop(session), [pid])

    def test_respawn_after_restart_starts_at_saved_position(self) -> None:
        session = make(position_ms=600_000)
        session.needs_respawn = True
        self.h.store.save(session)
        loaded = self.h.store.load(session.id)
        self.h.runtime.respawn(loaded)
        self.assertEqual(self.h.made[0].started_at, [600_000])
        self.assertFalse(loaded.needs_respawn)
        self.assertEqual(loaded.epoch, 2)

    def test_end_of_chain_is_honest(self) -> None:
        self.h.failing = {"copy", "file", "plex"}
        with self.assertRaises(EndOfChain) as caught:
            self.h.runtime.open(make(rating_key="rk-9"))
        self.assertIn("can't play this right now", caught.exception.message)
        self.assertEqual(self.h.ended, ["rk-9"])
        self.assertEqual(self.h.events[-1][0], "error")

    def test_playlist_duration(self) -> None:
        self.assertEqual(playlist_duration_ms("#EXTINF:6.006,\na\n#EXTINF:2.5,\nb\n"), 8506)
        self.assertEqual(playlist_duration_ms(None), 0)


if __name__ == "__main__":
    unittest.main()
