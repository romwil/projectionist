"""Engine session scratch folders are deleted when the play ends or goes stale."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from projectionist.engine import session as engine_session
from projectionist.engine.session import (
    EngineSession,
    prune_engine_session_folders,
    reset_engine_sessions,
    stop_engine_session,
)


def _session(data_dir: Path, session_id: str, *, created_at: float) -> EngineSession:
    directory = data_dir / "engine" / "sessions" / session_id
    (directory / "av").mkdir(parents=True)
    (directory / "av" / "seg_0000.m4s").write_bytes(b"x")
    session = EngineSession(
        session_id=session_id,
        token="t",
        rating_key="1",
        user_id="u",
        plan="direct",
        reason="",
        playable=True,
        title="Title",
        duration_ms=1000,
        view_offset_ms=0,
        profile_id="web",
        directory=directory,
        data_dir=data_dir,
        created_at=created_at,
    )
    with engine_session._LOCK:
        engine_session._SESSIONS[session_id] = session
    return session


def _orphan(data_dir: Path, name: str, *, age_s: float) -> Path:
    folder = data_dir / "engine" / "sessions" / name
    (folder / "av").mkdir(parents=True)
    (folder / "av" / "seg_0000.m4s").write_bytes(b"x")
    stamp = time.time() - age_s
    os.utime(folder, (stamp, stamp))
    return folder


class EngineSessionFolderTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_engine_sessions()
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        reset_engine_sessions()
        self._tmp.cleanup()

    def test_stop_removes_the_session_folder(self) -> None:
        session = _session(self.data_dir, "a1", created_at=time.time())
        stop_engine_session(session)
        self.assertFalse(session.directory.exists())
        self.assertTrue((self.data_dir / "engine" / "sessions").is_dir())

    def test_stop_never_removes_a_folder_outside_the_sessions_root(self) -> None:
        session = _session(self.data_dir, "a2", created_at=time.time())
        elsewhere = self.data_dir / "engine" / "probes"
        elsewhere.mkdir(parents=True)
        session.directory = elsewhere
        stop_engine_session(session)
        self.assertTrue(elsewhere.is_dir())

    def test_prune_keeps_live_sessions_and_new_orphans(self) -> None:
        live = _session(self.data_dir, "live", created_at=time.time())
        fresh = _orphan(self.data_dir, "fresh", age_s=60)
        result = prune_engine_session_folders(self.data_dir)
        self.assertEqual(result, {"stopped": 0, "removed": 0})
        self.assertTrue(live.directory.is_dir())
        self.assertTrue(fresh.is_dir())

    def test_prune_removes_old_orphans(self) -> None:
        old = _orphan(self.data_dir, "old", age_s=3600)
        stray_file = self.data_dir / "engine" / "sessions" / "note.txt"
        stray_file.write_text("x", encoding="utf-8")
        result = prune_engine_session_folders(self.data_dir)
        self.assertEqual(result["removed"], 1)
        self.assertFalse(old.exists())
        self.assertTrue(stray_file.exists())

    def test_prune_stops_a_session_idle_for_a_day(self) -> None:
        stale = _session(self.data_dir, "stale", created_at=time.time() - 25 * 3600)
        result = prune_engine_session_folders(self.data_dir)
        self.assertEqual(result["stopped"], 1)
        self.assertTrue(stale.cancelled)
        self.assertFalse(stale.directory.exists())
        with engine_session._LOCK:
            self.assertNotIn("stale", engine_session._SESSIONS)

    def test_recent_activity_keeps_an_old_session(self) -> None:
        session = _session(self.data_dir, "busy", created_at=time.time() - 25 * 3600)
        session.last_activity_at = time.time() - 60
        prune_engine_session_folders(self.data_dir)
        self.assertTrue(session.directory.is_dir())
        self.assertFalse(session.cancelled)

    def test_missing_root_is_a_no_op(self) -> None:
        self.assertEqual(
            prune_engine_session_folders(self.data_dir), {"stopped": 0, "removed": 0}
        )


if __name__ == "__main__":
    unittest.main()
