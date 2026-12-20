"""Local filler pool: folders of short clips play during a flex pad."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.live_channels import filler_pool, filler_session
from projectionist.live_channels.filler_pool import (
    filler_pool_health,
    get_filler_pool,
    note_played,
    pick_clips,
    reset_filler_pool,
    resolve_clip,
    scan_filler_pool,
)
from projectionist.live_channels.native_schedule import play_source_for_channel, save_schedule

NOW = 1_700_000_000.0
HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _settings(data_dir: Path, filler_root: Path | None) -> SimpleNamespace:
    binds = [f"{filler_root}:{filler_root}:ro"] if filler_root is not None else []
    return SimpleNamespace(
        data_dir=str(data_dir),
        features=SimpleNamespace(live_channels_enabled=True),
        tunarr=SimpleNamespace(url="", station_meta={}),
        live=SimpleNamespace(filler_binds=binds),
    )


def _lineup(now: float) -> dict:
    start_ms = int(now * 1000) - 5_000
    return {
        "version": 1,
        "imported_from": "test",
        "channels": {
            "ch-a": {
                "id": "ch-a",
                "name": "A",
                "number": 100,
                "guide_flex_title": "A · Up next",
                "icon_url": "",
                "start_time_ms": start_ms,
                "items": [
                    {
                        "type": "content",
                        "duration_ms": 120_000,
                        "program_id": "p1",
                        "title": "First",
                        "show_title": "A",
                        "media_type": "episode",
                        "plex_rating_key": "1001",
                    },
                    {"type": "flex", "duration_ms": 120_000},
                    {
                        "type": "content",
                        "duration_ms": 90_000,
                        "program_id": "p2",
                        "title": "Second",
                        "show_title": "A",
                        "media_type": "episode",
                        "plex_rating_key": "1002",
                    },
                ],
            }
        },
    }


FLEX_NOW = NOW + 115 + 1


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        reset_filler_pool()
        filler_session.reset_filler_sessions()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.filler = self.root / "filler"
        self.filler.mkdir()

    def _clip(self, name: str, content: bytes = b"x") -> Path:
        path = self.filler / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path


class ScanTests(_Base):
    def test_keeps_one_second_to_fifteen_minutes_and_probes_once(self) -> None:
        self._clip("ok.mp4")
        self._clip("sub/also.mkv")
        self._clip("too-short.mp4")
        self._clip("too-long.mp4")
        self._clip("notes.txt")
        durations = {
            "ok.mp4": 30_000,
            "also.mkv": 14 * 60_000,
            "too-short.mp4": 400,
            "too-long.mp4": 16 * 60_000,
        }
        calls: list[str] = []

        def probe(path: Path):
            calls.append(path.name)
            return durations[path.name]

        clips = scan_filler_pool([self.filler], self.data, probe=probe)
        self.assertEqual(sorted(c.relative for c in clips), ["ok.mp4", "sub/also.mkv"])
        self.assertEqual(len(calls), 4)
        again = scan_filler_pool([self.filler], self.data, probe=probe)
        self.assertEqual(len(again), 2)
        self.assertEqual(len(calls), 4, "unchanged files are not probed again")

    def test_changed_file_is_probed_again(self) -> None:
        path = self._clip("a.mp4", b"1")
        calls: list[int] = []

        def probe(p: Path):
            calls.append(1)
            return 10_000

        scan_filler_pool([self.filler], self.data, probe=probe)
        path.write_bytes(b"22222")
        scan_filler_pool([self.filler], self.data, probe=probe)
        self.assertEqual(len(calls), 2)

    def test_failed_probe_is_retried_after_an_hour_not_never(self) -> None:
        self._clip("late.mp4")
        answers = [None]
        calls: list[int] = []

        def probe(path: Path):
            calls.append(1)
            return answers[-1]

        self.assertEqual(scan_filler_pool([self.filler], self.data, probe=probe, now=1000.0), [])
        self.assertEqual(len(calls), 1)
        answers.append(9000)
        self.assertEqual(scan_filler_pool([self.filler], self.data, probe=probe, now=1060.0), [])
        self.assertEqual(len(calls), 1, "not probed again straight away")
        clips = scan_filler_pool([self.filler], self.data, probe=probe, now=1000.0 + 3700)
        self.assertEqual([c.relative for c in clips], ["late.mp4"])
        self.assertEqual(len(calls), 2)

    def test_missing_folder_is_an_empty_pool_and_named_in_health(self) -> None:
        missing = self.root / "not-mounted"
        settings = _settings(self.data, missing)
        self.assertEqual(get_filler_pool(settings, self.data, probe=lambda p: 5000), [])
        health = filler_pool_health(settings, self.data)
        self.assertFalse(health["ok"])
        self.assertIn("not mounted", health["message"])
        self.assertIn(str(missing), health["message"])

    def test_no_folder_configured_says_so(self) -> None:
        health = filler_pool_health(_settings(self.data, None), self.data)
        self.assertFalse(health["ok"])
        self.assertFalse(health["configured"])


class ResolveTests(_Base):
    def test_resolves_a_pool_id_and_refuses_unknown_ids(self) -> None:
        self._clip("a.mp4")
        settings = _settings(self.data, self.filler)
        clips = get_filler_pool(settings, self.data, probe=lambda p: 8000)
        self.assertEqual(len(clips), 1)
        self.assertEqual(resolve_clip(clips[0].pool_id, settings, self.data).relative, "a.mp4")
        self.assertIsNone(resolve_clip("../../etc/passwd", settings, self.data))
        self.assertIsNone(resolve_clip("deadbeef", settings, self.data))
        self.assertIsNone(resolve_clip("", settings, self.data))

    def test_a_link_pointing_outside_the_roots_is_refused(self) -> None:
        outside = self.root / "outside.mp4"
        outside.write_bytes(b"secret")
        try:
            os.symlink(outside, self.filler / "link.mp4")
        except OSError:
            self.skipTest("symlinks are not available")
        settings = _settings(self.data, self.filler)
        clips = get_filler_pool(settings, self.data, probe=lambda p: 8000)
        self.assertEqual(len(clips), 1)
        self.assertIsNone(resolve_clip(clips[0].pool_id, settings, self.data))


class RotationTests(_Base):
    def _pool(self, n: int = 6):
        for i in range(n):
            self._clip(f"c{i}.mp4", bytes([i]) * (i + 1))
        return scan_filler_pool([self.filler], self.data, probe=lambda p: 20_000)

    def test_order_is_stable_for_a_pad_seed_and_differs_between_pads(self) -> None:
        clips = self._pool()
        a1 = [c.pool_id for c in pick_clips(clips, channel_id="s", pad_seed=100, now=NOW)]
        a2 = [c.pool_id for c in pick_clips(clips, channel_id="s", pad_seed=100, now=NOW)]
        self.assertEqual(a1, a2)
        others = {
            tuple(c.pool_id for c in pick_clips(clips, channel_id="s", pad_seed=seed, now=NOW))
            for seed in range(200, 220)
        }
        self.assertGreater(len(others), 1)

    def test_a_clip_played_inside_the_cooldown_goes_last(self) -> None:
        clips = self._pool()
        first = pick_clips(clips, channel_id="s", pad_seed=7, now=NOW)[0]
        note_played("s", first.pool_id, now=NOW)
        after = pick_clips(clips, channel_id="s", pad_seed=7, now=NOW + 60)
        self.assertEqual(after[-1].pool_id, first.pool_id)
        self.assertNotEqual(after[0].pool_id, first.pool_id)
        later = pick_clips(clips, channel_id="s", pad_seed=7, now=NOW + 31 * 60)
        self.assertEqual(later[0].pool_id, first.pool_id)

    def test_cooldown_is_per_station(self) -> None:
        clips = self._pool()
        first = pick_clips(clips, channel_id="one", pad_seed=7, now=NOW)[0]
        note_played("one", first.pool_id, now=NOW)
        other = pick_clips(clips, channel_id="one", pad_seed=7, now=NOW + 60)
        self.assertNotEqual(other[0].pool_id, first.pool_id)
        same_seed_other_station = pick_clips(clips, channel_id="two", pad_seed=7, now=NOW + 60)
        self.assertEqual(len(same_seed_other_station), len(clips))

    def test_all_cooling_still_returns_clips_oldest_first(self) -> None:
        clips = self._pool(3)
        for i, clip in enumerate(clips):
            note_played("s", clip.pool_id, now=NOW + i)
        ordered = pick_clips(clips, channel_id="s", pad_seed=1, now=NOW + 100)
        self.assertEqual([c.pool_id for c in ordered], [c.pool_id for c in clips])


class PadSourceTests(_Base):
    def _source(self, settings, *, now: float = FLEX_NOW, **kw):
        save_schedule(_lineup(NOW), data_dir=self.data)
        return play_source_for_channel(
            None,
            settings,
            SimpleNamespace(id="owner"),
            "ch-a",
            now=now,
            start_playback_fn=kw.get("start_playback_fn", self._fail),
        )

    @staticmethod
    def _fail(*args, **kwargs):  # pragma: no cover - must not be called
        raise AssertionError("Plex playback must not be asked for local filler")

    def _fake_session(self, calls: list[str]):
        def open_clip(clip, **kwargs):
            calls.append(clip.pool_id)
            return SimpleNamespace(
                playable=True,
                session_id=f"sess-{len(calls)}",
                master_url=lambda: f"/api/playback/sessions/sess-{len(calls)}/tok/master.m3u8",
                rating_key=f"filler:{clip.pool_id}",
                directory=None,
            )

        return open_clip

    def test_a_pad_with_only_local_filler_is_playable_not_no_filler(self) -> None:
        for i in range(3):
            self._clip(f"c{i}.mp4", bytes([i]) * (i + 1))
        settings = _settings(self.data, self.filler)
        calls: list[str] = []
        with patch.object(filler_pool, "probe_duration_ms", return_value=20_000), patch.object(
            filler_session, "_open_clip", side_effect=self._fake_session(calls)
        ), patch("projectionist.engine.session.get_engine_session", side_effect=Exception("n/a")):
            source = self._source(settings)
        self.assertTrue(source["is_flex"])
        self.assertTrue(source["filler"])
        self.assertTrue(source["engine_session"])
        self.assertNotIn("reason", source)
        self.assertTrue(source["stream_url"].endswith("master.m3u8"))
        self.assertEqual(source["offset_ms"], 0)
        self.assertGreater(source["ends_at"], FLEX_NOW)
        self.assertNotIn(str(self.filler), str(source))

    def test_the_next_ask_gives_a_different_clip(self) -> None:
        for i in range(3):
            self._clip(f"c{i}.mp4", bytes([i]) * (i + 1))
        settings = _settings(self.data, self.filler)
        calls: list[str] = []
        with patch.object(filler_pool, "probe_duration_ms", return_value=20_000), patch.object(
            filler_session, "_open_clip", side_effect=self._fake_session(calls)
        ), patch.object(filler_session, "_stop_session_id", return_value=True):
            self._source(settings, now=FLEX_NOW)
            self._source(settings, now=FLEX_NOW + 20)
            self._source(settings, now=FLEX_NOW + 40)
        self.assertEqual(len(set(calls)), 3)

    def test_one_open_session_per_viewer_and_station(self) -> None:
        self._clip("c0.mp4")
        self._clip("c1.mp4", b"yy")
        settings = _settings(self.data, self.filler)
        stopped: list[str] = []
        calls: list[str] = []
        with patch.object(filler_pool, "probe_duration_ms", return_value=20_000), patch.object(
            filler_session, "_open_clip", side_effect=self._fake_session(calls)
        ), patch.object(
            filler_session, "_stop_session_id", side_effect=lambda sid, directory=None: stopped.append(sid) or True
        ):
            self._source(settings, now=FLEX_NOW)
            self._source(settings, now=FLEX_NOW + 20)
            programme_now = NOW + 120 + 120 + 1
            self._source(settings, now=programme_now, start_playback_fn=lambda *a, **k: {"stream_url": "x"})
        self.assertEqual(stopped, ["sess-1", "sess-2"])
        self.assertEqual(len(filler_session._OPEN), 0)

    def test_two_overlapping_tunes_leave_one_open_session(self) -> None:
        import threading

        for i in range(3):
            self._clip(f"c{i}.mp4", bytes([i]) * (i + 1))
        settings = _settings(self.data, self.filler)
        stopped: list[str] = []
        opened: list[str] = []
        counter = iter(range(1, 100))

        def slow_open(clip, **kwargs):
            time.sleep(0.2)
            n = next(counter)
            opened.append(f"sess-{n}")
            return SimpleNamespace(
                playable=True,
                session_id=f"sess-{n}",
                master_url=lambda: f"/api/playback/sessions/sess-{n}/t/master.m3u8",
                rating_key=f"filler:{clip.pool_id}",
                directory=None,
            )

        def ask(at: float) -> None:
            filler_session.start_filler_clip(
                settings, SimpleNamespace(id="owner"), "ch-a", pad_seed=3, remaining_ms=None,
                now=at, data_dir=self.data,
            )

        with patch.object(filler_pool, "probe_duration_ms", return_value=20_000), patch.object(
            filler_session, "_open_clip", side_effect=slow_open
        ), patch.object(
            filler_session, "_stop_session_id", side_effect=lambda sid, directory=None: stopped.append(sid) or True
        ):
            threads = [threading.Thread(target=ask, args=(FLEX_NOW + i,)) for i in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(opened), 2)
        self.assertEqual(len(stopped), 1, "the second start stopped the first")
        self.assertEqual(len(filler_session._OPEN), 1)

    def test_an_empty_pool_gets_the_slate(self) -> None:
        settings = _settings(self.data, self.filler)
        source = self._source(settings)
        self.assertTrue(source["slate"])
        self.assertEqual(source["reason"], "no_filler")
        self.assertEqual(source["stream_url"], "")

    def test_a_folder_that_is_not_mounted_gets_the_slate(self) -> None:
        settings = _settings(self.data, self.root / "nope")
        source = self._source(settings)
        self.assertEqual(source["reason"], "no_filler")

    def test_plex_keys_still_work_when_there_is_no_local_pool(self) -> None:
        lineup = _lineup(NOW)
        lineup["channels"]["ch-a"]["filler_rating_keys"] = ["filler-9"]
        save_schedule(lineup, data_dir=self.data)
        settings = _settings(self.data, None)
        seen: list[str] = []

        def fake(db, settings, *, rating_key, user, start_over, offset_ms, fetch=None):
            seen.append(rating_key)
            return {"session_id": "s", "stream_url": "/api/library/playback/s/index.m3u8", "duration_ms": 1}

        source = play_source_for_channel(
            None, settings, SimpleNamespace(id="o"), "ch-a", now=FLEX_NOW, start_playback_fn=fake
        )
        self.assertEqual(seen, ["filler-9"])
        self.assertTrue(source["filler"])
        self.assertNotIn("engine_session", source)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg is not installed")
class RealEngineTests(_Base):
    def _make(self, name: str, seconds: int = 2, *, vcodec: str = "libx264") -> Path:
        out = self.filler / name
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=10:duration={seconds}",
                "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                "-c:v", vcodec, "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out),
            ],
            check=True,
        )
        return out

    def test_a_real_clip_opens_a_playable_engine_session_and_stop_cleans_up(self) -> None:
        self._make("one.mp4")
        self._make("two.mp4")
        settings = _settings(self.data, self.filler)
        user = SimpleNamespace(id="owner")
        first = filler_session.start_filler_clip(
            settings, user, "ch-a", pad_seed=1, remaining_ms=60_000, now=NOW, data_dir=self.data
        )
        self.assertIsNotNone(first)
        assert first is not None
        self.assertTrue(first["stream_url"].startswith("/api/playback/sessions/"))
        self.assertTrue(first["engine_session"])
        from projectionist.engine.session import get_engine_session

        session = get_engine_session(first["session_id"])
        self.assertTrue(session.playable)
        directory = session.directory
        deadline = time.time() + 20
        playlist = directory / "av" / "stream.m3u8"
        while time.time() < deadline and not playlist.is_file():
            time.sleep(0.2)
        self.assertTrue(playlist.is_file(), "the engine wrote a media playlist")
        second = filler_session.start_filler_clip(
            settings, user, "ch-a", pad_seed=1, remaining_ms=60_000, now=NOW + 3, data_dir=self.data
        )
        assert second is not None
        self.assertNotEqual(first["session_id"], second["session_id"])
        self.assertFalse(directory.exists(), "the first clip's scratch space is removed")
        with self.assertRaises(Exception):
            get_engine_session(first["session_id"])
        self.assertEqual(filler_session.stop_filler_sessions("owner", "ch-a"), 1)
        self.assertEqual(filler_session.stop_filler_sessions("owner", "ch-a"), 0)

    def test_scratch_files_go_even_when_the_player_already_stopped_the_session(self) -> None:
        self._make("one.mp4")
        self._make("two.mp4")
        settings = _settings(self.data, self.filler)
        user = SimpleNamespace(id="owner")
        first = filler_session.start_filler_clip(
            settings, user, "ch-c", pad_seed=1, remaining_ms=None, now=NOW, data_dir=self.data
        )
        assert first is not None
        from projectionist.engine.session import get_engine_session, stop_engine_session

        session = get_engine_session(first["session_id"])
        directory = session.directory
        deadline = time.time() + 20
        while time.time() < deadline and not (directory / "av" / "stream.m3u8").is_file():
            time.sleep(0.2)
        # What POST /api/playback/sessions/<id>/stop does: forget it and, since
        # engine stops delete their scratch folder, remove the files too.
        stop_engine_session(session)
        self.assertFalse(directory.exists(), "the stop removes the clip's files")
        filler_session.start_filler_clip(
            settings, user, "ch-c", pad_seed=1, remaining_ms=None, now=NOW + 3, data_dir=self.data
        )
        self.assertFalse(directory.exists(), "the next start finds nothing left to remove")
        filler_session.stop_filler_sessions("owner", "ch-c")

    def test_a_clip_that_cannot_play_leaves_no_session_behind(self) -> None:
        bad = self.filler / "bad.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=2",
                "-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(bad),
            ],
            check=True,
        )
        from projectionist.engine import session as engine_session

        before = set(engine_session._SESSIONS)
        started = filler_session.start_filler_clip(
            _settings(self.data, self.filler),
            SimpleNamespace(id="owner"),
            "ch-d",
            pad_seed=1,
            remaining_ms=None,
            now=NOW,
            data_dir=self.data,
        )
        self.assertIsNone(started)
        self.assertEqual(set(engine_session._SESSIONS), before)

    def test_a_clip_the_browser_cannot_decode_is_skipped(self) -> None:
        self._make("good.mp4")
        bad = self.filler / "bad.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y",
                "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=2",
                "-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(bad),
            ],
            check=True,
        )
        settings = _settings(self.data, self.filler)
        user = SimpleNamespace(id="owner")
        bad_id = filler_pool.pool_id_for(str(self.filler.resolve()), "bad.mp4")
        for i in range(4):
            started = filler_session.start_filler_clip(
                settings, user, "ch-b", pad_seed=i, remaining_ms=None, now=NOW + i * 5, data_dir=self.data
            )
            self.assertIsNotNone(started)
            self.assertNotEqual(started["rating_key"], f"filler:{bad_id}")
        filler_session.stop_filler_sessions("owner", "ch-b")


class UnplayableMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        filler_session.reset_filler_sessions()

    def _clip(self, mtime_ns: int = 1, size: int = 10) -> filler_pool.FillerClip:
        return filler_pool.FillerClip(
            pool_id="abc", root="/r", relative="a.mp4", duration_ms=5000, size=size, mtime_ns=mtime_ns
        )

    def test_a_clip_that_failed_is_skipped_for_now(self) -> None:
        filler_session._mark_unplayable(self._clip(), 100.0)
        self.assertTrue(filler_session._is_unplayable(self._clip(), 101.0))

    def test_a_clip_replaced_in_place_is_tried_again(self) -> None:
        filler_session._mark_unplayable(self._clip(mtime_ns=1), 100.0)
        self.assertFalse(filler_session._is_unplayable(self._clip(mtime_ns=2), 101.0))
        self.assertFalse(filler_session._is_unplayable(self._clip(size=11), 101.0))

    def test_a_failure_is_forgotten_after_the_retry_window(self) -> None:
        filler_session._mark_unplayable(self._clip(), 100.0)
        later = 100.0 + filler_session.UNPLAYABLE_RETRY_SECONDS + 1
        self.assertFalse(filler_session._is_unplayable(self._clip(), later))


if __name__ == "__main__":
    unittest.main()
