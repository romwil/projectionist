"""One check for "is anyone watching?", and nobody builds a second one."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist import watching
from projectionist.config_store import Settings
from projectionist.engine import media_slot
from projectionist.watching import (
    PAUSED_AFTER_S,
    QUIET_AFTER_S,
    Watching,
    anyone_watching,
    hold_heavy_work,
    reset_watching,
    who_is_watching,
)

ROOT = Path(__file__).resolve().parents[1] / "projectionist"
NOW = 1_000_000.0
PLEX = "projectionist.connectors.plex.PlexClient.active_sessions"
NATIVE = "projectionist.playback.routes.open_native_sessions"
LIBRARY = "projectionist.library.playback.active_library_sessions"


def _with_plex() -> Settings:
    return Settings(plex_url="http://example.invalid:32400", plex_token="tok-placeholder")


def _native(state: str = "playing", *, kind: str = "file", seen: float = NOW):
    return SimpleNamespace(id="n1", state=state, last_seen_at=seen, step=SimpleNamespace(kind=kind))


def _plex(state: str = "playing"):
    return SimpleNamespace(session_key="p1", source_user_key="1", rating_key="100001", state=state)


class WhoIsWatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_watching()
        self.addCleanup(reset_watching)

    def test_an_empty_house(self) -> None:
        self.assertFalse(who_is_watching(Settings()).anyone)

    def test_a_native_play_counts(self) -> None:
        with patch(NATIVE, return_value=[_native()]):
            self.assertEqual(who_is_watching(Settings(), now=NOW).here, 1)

    def test_a_player_that_went_away_does_not(self) -> None:
        with patch(NATIVE, return_value=[_native(seen=NOW - 900)]):
            self.assertFalse(who_is_watching(Settings(), now=NOW).anyone)

    def test_a_film_in_a_plex_app_counts(self) -> None:
        with patch(PLEX, return_value=[_plex()]):
            self.assertEqual(who_is_watching(_with_plex(), now=NOW), Watching(plex=1))

    def test_plex_that_does_not_answer_counts_as_someone(self) -> None:
        with patch(PLEX, side_effect=RuntimeError("down")):
            found = who_is_watching(_with_plex(), now=NOW)
        self.assertIsNone(found.plex)
        self.assertTrue(found.anyone)

    def test_a_native_play_through_plex_is_counted_once(self) -> None:
        with patch(NATIVE, return_value=[_native(kind="plex")]):
            with patch(PLEX, return_value=[_plex()]):
                found = who_is_watching(_with_plex(), now=NOW)
                self.assertEqual((found.here, found.plex), (0, 1))
            with patch(PLEX, return_value=[]):
                self.assertEqual(who_is_watching(_with_plex(), now=NOW).here, 1)

    def test_a_closed_tab_stops_counting_once_plex_says_so(self) -> None:
        with patch(PLEX, return_value=[]):
            for age, anyone in ((5, True), (3_600, False)):
                with patch(LIBRARY, return_value=[SimpleNamespace(created_at=NOW - age)]):
                    self.assertIs(who_is_watching(_with_plex(), now=NOW).anyone, anyone)

    def test_a_long_pause_stops_counting_and_play_counts_again(self) -> None:
        for source, settings in ((NATIVE, Settings()), (PLEX, _with_plex())):
            reset_watching()
            row = _native if source == NATIVE else (lambda state, seen: _plex(state))

            def look(state: str, at: float) -> bool:
                with patch(source, return_value=[row(state, seen=at)]):
                    return who_is_watching(settings, now=at).anyone

            with self.subTest(source=source):
                self.assertTrue(look("paused", NOW))
                self.assertTrue(look("paused", NOW + PAUSED_AFTER_S - 1))
                self.assertFalse(look("paused", NOW + PAUSED_AFTER_S))
                self.assertTrue(look("playing", NOW + PAUSED_AFTER_S + 1))
                self.assertTrue(look("paused", NOW + PAUSED_AFTER_S + 2))

    def test_a_plex_hiccup_does_not_restart_a_long_pause(self) -> None:
        with patch(PLEX, return_value=[_plex("paused")]):
            who_is_watching(_with_plex(), now=NOW)
        with patch(PLEX, side_effect=RuntimeError("down")):
            who_is_watching(_with_plex(), now=NOW + 300)
        with patch(PLEX, return_value=[_plex("paused")]):
            self.assertFalse(who_is_watching(_with_plex(), now=NOW + PAUSED_AFTER_S + 1).anyone)

    def test_antenna_viewers_and_a_waiting_conversion_count(self) -> None:
        hub = SimpleNamespace(watching_counts=lambda: {"7.1": 2})
        with patch("projectionist.live_ota.hub.peek_hub", return_value=hub):
            self.assertEqual(who_is_watching(Settings()).antenna, 2)
        media_slot._PLAY.set()
        self.addCleanup(media_slot._PLAY.clear)
        self.assertTrue(who_is_watching(Settings()).anyone)

    def test_a_source_that_breaks_counts_as_someone(self) -> None:
        with patch(NATIVE, side_effect=RuntimeError("locked")), self.assertLogs("projectionist.watching", "WARNING"):
            self.assertTrue(anyone_watching(Settings()))


class HoldHeavyWorkTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_watching()
        self.addCleanup(reset_watching)

    def test_the_gap_between_two_episodes_still_holds(self) -> None:
        with patch("projectionist.watching.time.time") as clock:
            clock.return_value = NOW
            with patch(NATIVE, return_value=[_native()]):
                self.assertTrue(hold_heavy_work(Settings(), wait=True))
            clock.return_value = NOW + QUIET_AFTER_S - 1
            self.assertTrue(hold_heavy_work(Settings(), wait=True))
            clock.return_value = NOW + QUIET_AFTER_S + 1
            self.assertFalse(hold_heavy_work(Settings(), wait=True))

    def test_asking_between_small_steps_does_not_ask_plex_each_time(self) -> None:
        with patch(PLEX, return_value=[]) as asked:
            for _ in range(50):
                self.assertFalse(hold_heavy_work(_with_plex()))
        self.assertEqual(asked.call_count, 1)

    def test_an_old_answer_is_renewed_in_the_background(self) -> None:
        self.assertFalse(hold_heavy_work(Settings(), wait=True))
        stale = watching._last
        assert stale is not None
        watching._last = (stale[0] - 3_600, stale[1])
        with patch("projectionist.watching._refresh_later") as later:
            self.assertFalse(hold_heavy_work(Settings()))
        later.assert_called_once()


class LibrarySyncWaitTests(unittest.TestCase):
    def test_a_sync_run_by_hand_clears_the_wait(self) -> None:
        import tempfile

        from projectionist.web import jobs

        with tempfile.TemporaryDirectory() as tmp:
            sync = jobs.SyncScheduler(Path(tmp))
            due = iter([True, False])
            waits = []

            def pause(timeout: float) -> None:
                waits.append(sync._deferred_since)
                if len(waits) == 3:
                    sync._stop.set()

            manager = SimpleNamespace(db=SimpleNamespace(get_sync_state=lambda _k: None), list_jobs=lambda: [])
            with (
                patch.object(sync._stop, "wait", side_effect=pause),
                patch.object(jobs, "load_merged_settings", return_value=_with_plex()),
                patch.object(jobs, "get_job_manager", return_value=manager),
                patch.object(jobs, "hold_heavy_work", return_value=True),
                patch.object(jobs, "should_run_scheduled_library_sync", side_effect=lambda **_k: next(due)),
            ):
                sync._loop()
        self.assertIsNotNone(waits[1])
        self.assertIsNone(waits[2])


class OneCheckOnlyTests(unittest.TestCase):
    """The parts of the check may be used outside it only where listed, for the reason given."""

    PARTS = {"is_play_active", "active_library_sessions", "active_engine_sessions", "open_native_sessions"}
    ALLOWED = {
        # Admin lists each open play with its processes; it doesn't ask whether anyone watches.
        "playback/routes.py": {"active_engine_sessions"},
    }
    # These need what is playing, not whether something is.
    PLEX_LIST_ALLOWED = {"watching.py", "theater/hub.py", "theater/snapshot.py", "watch_tracker/live_sessions.py"}

    def test_nothing_builds_its_own_check(self) -> None:
        found = []
        for path in sorted(ROOT.rglob("*.py")):
            name = path.relative_to(ROOT).as_posix()
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                used = set()
                if isinstance(node, ast.ImportFrom):
                    used = {alias.name for alias in node.names}
                elif isinstance(node, ast.Attribute):
                    used = {node.attr}
                elif isinstance(node, ast.Name):
                    used = {node.id}
                parts = (used & self.PARTS) - self.ALLOWED.get(name, set())
                if parts and name != "watching.py":
                    found.append(f"{name}:{getattr(node, 'lineno', 0)} {sorted(parts)}")
                if "active_sessions" in used and name not in self.PLEX_LIST_ALLOWED:
                    found.append(f"{name}:{getattr(node, 'lineno', 0)} Plex active_sessions")
        self.assertEqual(found, [], "ask projectionist.watching instead of building another check")


if __name__ == "__main__":
    unittest.main()
