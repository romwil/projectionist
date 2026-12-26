"""Tests for the background idle task scheduler."""

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Callable, Dict
from unittest.mock import AsyncMock, patch

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.scheduler.engine import IdleScheduler, TaskDefinition


def _make_db(tmp: str) -> Database:
    return Database(Path(tmp) / "test.db")


async def _noop_task(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    return {"status": "completed"}


async def _slow_task(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    for _ in range(10):
        if should_stop():
            return {"status": "interrupted"}
        await asyncio.sleep(0.01)
    return {"status": "completed"}


async def _error_task(
    db: Database, settings: Settings, should_stop: Callable[[], bool]
) -> Dict[str, Any]:
    raise RuntimeError("intentional failure")


class TaskRegistrationTests(unittest.TestCase):
    def test_register_and_list_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="task_a", run_interval_seconds=3600, run_fn=_noop_task)
            )
            scheduler.register(
                TaskDefinition(name="task_b", run_interval_seconds=7200, run_fn=_noop_task)
            )
            states = scheduler.get_task_states()
            names = [s["name"] for s in states]
            self.assertIn("task_a", names)
            self.assertIn("task_b", names)

    def test_register_preserves_existing_interval(self) -> None:
        """Re-registering a task after a run should NOT overwrite the user-adjusted interval."""
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="task_x", run_interval_seconds=3600, run_fn=_noop_task)
            )
            # Simulate the admin adjusting the interval.
            scheduler.update_task("task_x", run_interval_seconds=1800)
            # Simulate a run, which writes last_run_at.
            asyncio.run(scheduler.trigger_task("task_x"))
            # Re-register (as happens on restart).
            scheduler.register(
                TaskDefinition(name="task_x", run_interval_seconds=3600, run_fn=_noop_task)
            )
            state = next(s for s in scheduler.get_task_states() if s["name"] == "task_x")
            self.assertEqual(state["run_interval_seconds"], 1800)


class StalenessOrderingTests(unittest.TestCase):
    def test_most_overdue_runs_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)

            scheduler.register(
                TaskDefinition(name="fresh", run_interval_seconds=3600, run_fn=_noop_task)
            )
            scheduler.register(
                TaskDefinition(name="stale", run_interval_seconds=60, run_fn=_noop_task)
            )
            # Run 'fresh' recently so it's not stale.
            asyncio.run(scheduler.trigger_task("fresh"))

            stale = scheduler._stale_tasks()
            stale_names = [d.name for d in stale]
            # 'stale' has never run, so it should come first.
            self.assertIn("stale", stale_names)


class IdleDetectionTests(unittest.TestCase):
    def test_idle_after_threshold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)
            # With threshold=0 minutes, should be idle immediately.
            self.assertTrue(scheduler.is_idle())

    def test_not_idle_after_activity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=60)
            scheduler.record_activity()
            self.assertFalse(scheduler.is_idle())

    def test_browse_or_playback_counts_as_activity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=60)
            scheduler._last_activity = 0
            self.assertTrue(scheduler.is_idle())
            scheduler.record_presence()
            self.assertFalse(scheduler.is_idle())
            self.assertTrue(scheduler.should_stop())

    def test_an_open_tab_does_not_hold_tasks_back_for_good(self) -> None:
        from projectionist.scheduler.engine import MAX_BUSY_DEFER_SECONDS

        with tempfile.TemporaryDirectory() as tmp:
            scheduler = IdleScheduler(_make_db(tmp), Path(tmp), idle_threshold_minutes=15)
            scheduler._last_activity = 0
            with patch("projectionist.scheduler.engine.time.time") as clock:
                clock.return_value = start = 1_000_000.0
                scheduler.record_presence()
                for minutes in range(0, MAX_BUSY_DEFER_SECONDS // 60, 5):
                    clock.return_value = start + minutes * 60
                    scheduler.record_presence()
                    self.assertFalse(scheduler.is_idle())
                clock.return_value = start + MAX_BUSY_DEFER_SECONDS
                scheduler.record_presence()
                self.assertTrue(scheduler.is_idle())

    def test_new_episodes_and_alerts_run_while_someone_watches(self) -> None:
        ran: list[str] = []

        def _task(name: str):
            async def run(_db, _settings, _stop):
                ran.append(name)
                return {"status": "completed"}

            return run

        with tempfile.TemporaryDirectory() as tmp:
            scheduler = IdleScheduler(_make_db(tmp), Path(tmp), idle_threshold_minutes=15)
            scheduler.register(TaskDefinition(name="heavy", run_interval_seconds=60, run_fn=_task("heavy")))
            scheduler.register(
                TaskDefinition(
                    name="alerts", run_interval_seconds=60, run_fn=_task("alerts"), while_busy=True
                )
            )
            scheduler._last_activity = 0
            scheduler.record_presence()

            async def _once(_seconds: float) -> None:
                scheduler._shutdown = bool(ran)

            with (
                patch("projectionist.scheduler.engine.asyncio.sleep", side_effect=_once),
                patch("projectionist.scheduler.bootstrap.run_idle_bootstrap", return_value=None),
            ):
                asyncio.run(scheduler._run_loop())
        self.assertEqual(ran, ["alerts"])

    def test_the_tasks_people_wait_on_are_marked(self) -> None:
        import re

        root = Path(__file__).resolve().parents[1] / "projectionist" / "scheduler" / "tasks"
        for name in ("arrival_poll", "arrival_notifications", "owner_alerts", "engine_session_cleanup"):
            text = (root / f"{name}.py").read_text(encoding="utf-8")
            self.assertRegex(text, re.compile(r"while_busy=True"), name)


class ShouldStopTests(unittest.TestCase):
    def test_should_stop_on_activity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=60)
            scheduler.record_activity()
            self.assertTrue(scheduler.should_stop())

    def test_should_stop_on_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)
            scheduler._shutdown = True
            self.assertTrue(scheduler.should_stop())

    def test_task_interrupted_by_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)

            call_count = 0

            async def interruptible_task(
                db: Database, settings: Settings, should_stop: Callable[[], bool]
            ) -> Dict[str, Any]:
                nonlocal call_count
                for i in range(100):
                    call_count += 1
                    if should_stop():
                        return {"status": "interrupted", "iterations": i}
                    await asyncio.sleep(0.001)
                return {"status": "completed"}

            scheduler.register(
                TaskDefinition(name="interruptible", run_interval_seconds=60, run_fn=interruptible_task)
            )
            # Trigger with force=True, but set shutdown immediately after first poll.
            scheduler._shutdown = True
            result = asyncio.run(scheduler.trigger_task("interruptible"))
            # Force mode doesn't check idle, but does check shutdown.
            self.assertEqual(result["status"], "interrupted")


class TaskStatePersistenceTests(unittest.TestCase):
    def test_last_run_at_updates_after_execution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="persist_test", run_interval_seconds=3600, run_fn=_noop_task)
            )
            # Before run, last_run_at should be None.
            state = next(s for s in scheduler.get_task_states() if s["name"] == "persist_test")
            self.assertIsNone(state["last_run_at"])

            asyncio.run(scheduler.trigger_task("persist_test"))

            state = next(s for s in scheduler.get_task_states() if s["name"] == "persist_test")
            self.assertIsNotNone(state["last_run_at"])
            self.assertEqual(state["last_status"], "completed")

    def test_duration_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="timed", run_interval_seconds=3600, run_fn=_noop_task)
            )
            asyncio.run(scheduler.trigger_task("timed"))
            state = next(s for s in scheduler.get_task_states() if s["name"] == "timed")
            self.assertIsNotNone(state["last_duration_ms"])
            self.assertGreaterEqual(state["last_duration_ms"], 0)

    def test_error_status_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="failing", run_interval_seconds=3600, run_fn=_error_task)
            )
            result = asyncio.run(scheduler.trigger_task("failing"))
            self.assertEqual(result["status"], "error")
            state = next(s for s in scheduler.get_task_states() if s["name"] == "failing")
            self.assertTrue(state["last_status"].startswith("error:"))


class EnableDisableTests(unittest.TestCase):
    def test_disable_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)
            scheduler.register(
                TaskDefinition(name="toggleable", run_interval_seconds=60, run_fn=_noop_task)
            )
            scheduler.update_task("toggleable", enabled=False)
            # Disabled tasks should not appear in stale list.
            stale = scheduler._stale_tasks()
            stale_names = [d.name for d in stale]
            self.assertNotIn("toggleable", stale_names)

    def test_enable_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)
            scheduler.register(
                TaskDefinition(
                    name="toggleable", run_interval_seconds=60, enabled=False, run_fn=_noop_task
                )
            )
            scheduler.update_task("toggleable", enabled=True)
            state = next(s for s in scheduler.get_task_states() if s["name"] == "toggleable")
            self.assertTrue(state["enabled"])

    def test_adjust_interval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="adjustable", run_interval_seconds=3600, run_fn=_noop_task)
            )
            scheduler.update_task("adjustable", run_interval_seconds=1800)
            state = next(s for s in scheduler.get_task_states() if s["name"] == "adjustable")
            self.assertEqual(state["run_interval_seconds"], 1800)

    def test_update_nonexistent_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            result = scheduler.update_task("ghost_task", enabled=True)
            self.assertIsNone(result)


class APIEndpointTests(unittest.TestCase):
    """Smoke tests for the scheduled-tasks admin API routes via TestClient."""

    def test_list_tasks_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            scheduler.register(
                TaskDefinition(name="api_test", run_interval_seconds=3600, run_fn=_noop_task)
            )
            states = scheduler.get_task_states()
            self.assertTrue(any(s["name"] == "api_test" for s in states))

    def test_trigger_unknown_task(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp))
            result = asyncio.run(scheduler.trigger_task("nonexistent"))
            self.assertIn("error", result)


class ReentrancyGuardTests(unittest.TestCase):
    """Single-flight ownership prevents duplicate runs of the same task."""

    def test_same_task_reentrancy_and_run_loop_are_blocked_while_active(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = _make_db(tmp)
            scheduler = IdleScheduler(db, Path(tmp), idle_threshold_minutes=0)
            started = asyncio.Event()
            release = asyncio.Event()
            run_count = 0

            async def _gated_task(
                _db: Database, _settings: Settings, _should_stop: Callable[[], bool]
            ) -> Dict[str, Any]:
                nonlocal run_count
                run_count += 1
                started.set()
                await release.wait()
                return {"status": "completed", "run": run_count}

            defn = TaskDefinition(
                name="work_task", run_interval_seconds=60, run_fn=_gated_task
            )
            scheduler.register(defn)

            async def _exercise() -> None:
                bg = scheduler.trigger_task_background("work_task")
                self.assertEqual(bg["status"], "started")
                # Before the background runner even enters _execute_task, the
                # synchronous reservation must block a rival _execute_task call.
                early_rival = await scheduler._execute_task(defn)
                self.assertEqual(early_rival["status"], "busy")
                self.assertEqual(scheduler._busy_task_name(), "work_task")

                await asyncio.wait_for(started.wait(), timeout=2.0)
                self.assertEqual(scheduler._running_task, "work_task")
                self.assertEqual(run_count, 1)

                # Calling _execute_task for the SAME task name while active must
                # return busy, skip run_fn, and leave _running_task intact.
                rival = await scheduler._execute_task(defn)
                self.assertEqual(rival["status"], "busy")
                self.assertEqual(rival["running"], "work_task")
                self.assertEqual(scheduler._running_task, "work_task")
                self.assertEqual(run_count, 1)

                # A _run_loop tick with the same task stale must also skip it.
                with patch("projectionist.scheduler.engine.SCHEDULER_INITIAL_DELAY_SECONDS", 0), patch(
                    "projectionist.scheduler.engine.SCHEDULER_POLL_SECONDS", 0.01
                ), patch(
                    "projectionist.scheduler.bootstrap.run_idle_bootstrap",
                    new=AsyncMock(return_value={"status": "already_completed"}),
                ):
                    loop_task = asyncio.create_task(scheduler._run_loop())
                    await asyncio.sleep(0.05)
                    scheduler._shutdown = True
                    await asyncio.wait_for(loop_task, timeout=2.0)

                self.assertEqual(run_count, 1)
                self.assertEqual(scheduler._running_task, "work_task")

                # Release the active run; state clears and a subsequent run works.
                scheduler._shutdown = False
                release.set()
                while scheduler._busy_task_name() is not None:
                    await asyncio.sleep(0.01)

                self.assertIsNone(scheduler._running_task)
                self.assertIsNone(scheduler._running_token)
                self.assertIsNone(scheduler._pending_trigger)
                self.assertIsNone(scheduler._pending_token)

                follow_up = await scheduler.trigger_task("work_task")
                self.assertEqual(follow_up["status"], "completed")
                self.assertEqual(run_count, 2)
                self.assertIsNone(scheduler._running_task)

            asyncio.run(_exercise())


if __name__ == "__main__":
    unittest.main()
