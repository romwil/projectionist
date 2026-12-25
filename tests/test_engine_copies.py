"""ENG-014: copies made ahead of time. The tests do not start a library encode."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from projectionist.engine import beside_copies
from projectionist.engine.copies import (
    DEFAULT_BUDGET_BYTES,
    describe_copies,
    in_copy_window,
    run_copy_pass,
    titles_within_budget,
)
from projectionist.engine.planner import plan_playback
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.profiles import SAFARI
from projectionist.engine.source import MediaAsset
from tests.playback_helpers import write_prepared

_ZONE = ZoneInfo("America/New_York")


def _when(hour: int, minute: int) -> datetime:
    return datetime(2026, 11, 22, hour, minute, tzinfo=_ZONE)


def _probe(container: str, video: str, audio: str, *, size: int = 1000) -> ProbeResult:
    return ProbeResult(
        container,
        container,
        600.0,
        4_000_000,
        size,
        [
            MediaStream(
                index=0,
                codec_type="video",
                codec=video,
                level="41",
                width=1920,
                height=1080,
            ),
            MediaStream(
                index=1,
                codec_type="audio",
                codec=audio,
                language="eng",
                channels=2,
            ),
        ],
    )


def _asset(key: str, container: str, video: str, audio: str, path: Path) -> MediaAsset:
    return MediaAsset(
        rating_key=key,
        local_path=str(path),
        readable=True,
        probe=_probe(container, video, audio),
    )


class CopyQueueTests(unittest.TestCase):
    def test_budget_stops_before_the_title_that_would_pass_it(self) -> None:
        titles = [
            {
                "rating_key": "wide",
                "title": "Wide",
                "above_1080p": True,
                "watch_count": 1,
                "file_size": 100,
            },
            {
                "rating_key": "often",
                "title": "Often",
                "above_1080p": False,
                "watch_count": 9,
                "file_size": 80,
            },
            {
                "rating_key": "later",
                "title": "Later",
                "above_1080p": False,
                "watch_count": 4,
                "file_size": 10,
            },
        ]
        chosen = titles_within_budget(titles, budget_bytes=150, used_bytes=0)
        self.assertEqual([row["rating_key"] for row in chosen], ["wide"])
        self.assertEqual(DEFAULT_BUDGET_BYTES, 200 * 1024 * 1024 * 1024)

    def test_overnight_window(self) -> None:
        self.assertTrue(in_copy_window(_when(1, 0)))
        self.assertTrue(in_copy_window(_when(5, 59)))
        self.assertFalse(in_copy_window(_when(0, 59)))
        self.assertFalse(in_copy_window(_when(6, 0)))


class OvernightPassTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = Path(self.tmp.name) / "config"
        self.movies = Path(self.tmp.name) / "movies"
        self.movies.mkdir()
        self.commands: list[list[str]] = []
        self.failures: dict[str, int] = {}

    def _source(self, key: str, size: int = 40) -> Path:
        path = self.movies / f"{key}.mkv"
        path.write_bytes(b"x" * size)
        return path

    def _run(self, titles, *, budget: int = 1000, hour: int = 2, outcome: str = "complete", asset_for=None):
        def runner(command: list[str], part: Path) -> str:
            self.commands.append(command)
            write_prepared(command, part, b"m" * 30)
            return outcome

        def default_asset(key: str) -> MediaAsset:
            return _asset(key, "mkv", "vp9", "opus", self.movies / f"{key}.mkv")

        return run_copy_pass(
            titles,
            self.data_dir,
            budget_bytes=budget,
            now=_when(hour, 0),
            runner=runner,
            asset_for=asset_for or default_asset,
            failures=self.failures,
        )

    @staticmethod
    def _row(key: str, **extra) -> dict:
        return {"rating_key": key, "title": key, "file_size": 40, **extra}

    def test_one_1080p_copy_is_made_beside_the_original(self) -> None:
        self._source("one")
        result = self._run([self._row("one")])
        self.assertEqual(result, {"status": "ready", "ready": True, "rating_key": "one"})
        self.assertTrue((self.movies / "one.projectionist").is_file())
        self.assertFalse((self.movies / "one.projectionist.part").exists())
        self.assertIn("*.projectionist", (self.movies / ".plexignore").read_text())
        command = self.commands[0]
        self.assertEqual(command[command.index("-c:v") + 1], "libx264")
        self.assertEqual(command[command.index("-pix_fmt") + 1], "yuv420p")
        self.assertEqual(command[command.index("-f") + 1], "mp4")
        ready = beside_copies.ready_asset(self.data_dir, "one")
        assert ready is not None
        source = _asset("one", "mkv", "vp9", "opus", self.movies / "one.mkv")
        self.assertEqual(plan_playback(source, SAFARI)["plan"], "source-transcode")
        self.assertIn(plan_playback(source, SAFARI, ready_copy=ready)["plan"], {"direct", "remux"})
        self.assertEqual(self._run([self._row("one")])["status"], "idle")
        self.assertEqual(len(self.commands), 1)

    def test_nothing_runs_outside_the_window_or_while_someone_watches(self) -> None:
        self._source("one")
        self.assertEqual(self._run([self._row("one")], hour=12)["status"], "asleep")
        with patch("projectionist.engine.copies.is_play_active", return_value=True):
            self.assertEqual(self._run([self._row("one")])["status"], "waiting")
        self.assertEqual(self.commands, [])

    def test_a_title_that_cannot_be_copied_does_not_hold_up_the_rest(self) -> None:
        self._source("good")

        def asset_for(key: str) -> MediaAsset:
            if key == "lost":
                raise FileNotFoundError(key)
            return _asset(key, "mkv", "vp9", "opus", self.movies / f"{key}.mkv")

        rows = [self._row("lost", watch_count=9), self._row("gone", watch_count=8), self._row("good")]
        self.assertEqual(self._run(rows, asset_for=asset_for)["rating_key"], "good")

    def test_a_failed_encode_leaves_nothing_and_is_given_up_after_three(self) -> None:
        self._source("one")
        for _ in range(3):
            self.assertEqual(self._run([self._row("one")], outcome="failed")["status"], "failed")
        self.assertEqual(self._run([self._row("one")])["status"], "idle")
        self.assertEqual([p.name for p in self.movies.iterdir()], ["one.mkv"])

    def test_an_encode_stopped_by_a_play_is_tried_again(self) -> None:
        self._source("one")
        with patch("projectionist.engine.copies.is_play_active", side_effect=[False, True]):
            self.assertEqual(self._run([self._row("one")], outcome="failed")["status"], "failed")
        self.assertEqual(self.failures, {})

    def test_overnight_leaves_room_for_next_episode_copies_and_deletes_nothing(self) -> None:
        for key in ("one", "two"):
            self._source(key)
        # 90 of a 100 budget: one copy of 30 bytes fits, then 30 + 70 does not.
        self.assertEqual(self._run([self._row("one")], budget=100)["status"], "ready")
        self.assertEqual(self._run([self._row("two", file_size=70)], budget=100)["status"], "budget")
        self.assertTrue((self.movies / "one.projectionist").is_file())

    def test_a_requested_title_never_replaces_another_encode(self) -> None:
        for key in ("one", "two"):
            self._source(key)
        self.assertEqual(self._run([self._row("one", requested=True)], budget=60)["status"], "ready")
        self.assertEqual(self._run([self._row("two", requested=True)], budget=60)["status"], "idle")
        self.assertTrue((self.movies / "one.projectionist").is_file())

    def test_the_queue_lists_what_is_left_within_the_budget(self) -> None:
        self._source("one")
        self._run([self._row("one")], budget=200)
        view = describe_copies(
            [self._row("one"), self._row("two", watch_count=2), self._row("three", file_size=500)], self.data_dir, budget_bytes=200
        )
        self.assertEqual(view["used_bytes"], 30)
        self.assertEqual([row["rating_key"] for row in view["queue"]], ["two"])

    def test_a_quick_copy_is_replaced_once_nobody_is_likely_to_be_playing_it(self) -> None:
        source = self._source("one")

        def runner(command: list[str], part: Path) -> str:
            return write_prepared(command, part, b"q" * 20)

        played = _when(1, 0).timestamp()
        beside_copies.make_copy(
            self.data_dir, "one", source, _probe("mkv", "vp9", "opus"),
            plan="audio", budget_bytes=1000, runner=runner, now=lambda: played,
        )
        self.assertEqual(self._run([self._row("one")], hour=2)["status"], "idle")
        view = describe_copies([self._row("one")], self.data_dir, budget_bytes=1000)
        self.assertEqual([row["rating_key"] for row in view["queue"]], ["one"])
        played -= 24 * 60 * 60
        beside_copies.remove(self.data_dir, "one")
        beside_copies.make_copy(
            self.data_dir, "one", source, _probe("mkv", "vp9", "opus"),
            plan="audio", budget_bytes=1000, runner=runner, now=lambda: played,
        )
        self.assertEqual(self._run([self._row("one")], hour=2)["status"], "ready")
        self.assertTrue(beside_copies.list_copies(self.data_dir)[0]["encoded"])

    def test_a_requested_title_is_always_in_the_queue(self) -> None:
        view = describe_copies([self._row("one", requested=True, file_size=95)], self.data_dir, budget_bytes=100)
        self.assertEqual([row["rating_key"] for row in view["queue"]], ["one"])

    def test_the_job_hands_ffmpeg_to_the_slot_so_a_play_can_stop_it(self) -> None:
        import asyncio
        import subprocess

        from projectionist.config_store import Settings
        from projectionist.scheduler.tasks import copies as task

        seen: list[object] = []

        def fake_pass(titles, data_dir, *, runner, **kwargs):
            runner(["ffmpeg"], data_dir / "x")
            return {"status": "failed", "rating_key": "one"}

        def fake_slot(command, runner):
            seen.append(runner)
            return subprocess.CompletedProcess(command, 1)

        settings = Settings.from_mapping({"engine": {"overnight_copies": True}})
        with patch.dict("os.environ"), patch("projectionist.engine.copies.in_copy_window", return_value=True), patch(
            "projectionist.engine.copies.run_copy_pass", side_effect=fake_pass
        ), patch("projectionist.engine.media_slot.run_prepared_command", side_effect=fake_slot), patch.object(
            task.run, "data_dir", self.data_dir, create=True
        ):
            import os

            os.environ.pop("PYTEST_CURRENT_TEST", None)
            asyncio.run(task.run(None, settings, lambda: False))
        self.assertEqual(seen, [subprocess.run])


class CopyPlannerTests(unittest.TestCase):
    def test_a_ready_copy_plays_instead_of_a_live_transcode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = _asset("wide", "mkv", "vp9", "aac", root / "wide.mkv")
            ready = _asset("wide", "mp4", "h264", "aac", root / "wide.mp4")
            without = plan_playback(source, SAFARI)
            with_copy = plan_playback(source, SAFARI, ready_copy=ready)
        self.assertEqual(without["plan"], "source-transcode")
        self.assertIn(with_copy["plan"], {"direct", "remux"})
        self.assertTrue(with_copy["from_copy"])

    def test_the_scheduled_task_does_not_encode_during_tests(self) -> None:
        import asyncio

        from projectionist.config_store import Settings
        from projectionist.scheduler.tasks.copies import run

        self.assertFalse(Settings().engine.overnight_copies)
        result = asyncio.run(run(None, Settings(), lambda: False))
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["processed"], 0)

    def test_a_requested_title_joins_the_overnight_list_first(self) -> None:
        from projectionist.engine.copies import (
            apply_copy_requests,
            load_copy_requests,
            remember_copy_request,
            titles_within_budget,
        )

        with tempfile.TemporaryDirectory() as tmp:
            saved = remember_copy_request(Path(tmp), "900002")
            self.assertEqual(saved, ["900002"])
            self.assertEqual(load_copy_requests(Path(tmp)), ["900002"])
        titles = apply_copy_requests(
            [{"rating_key": "other", "above_1080p": True, "watch_count": 9, "file_size": 10}],
            ["900002"],
        )
        ordered = titles_within_budget(titles, budget_bytes=1000)
        self.assertEqual(ordered[0]["rating_key"], "900002")
        self.assertTrue(ordered[0]["requested"])
