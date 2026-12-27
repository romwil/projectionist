"""Saving a picture must never hold up other requests, however full the folder is."""

from __future__ import annotations

import asyncio
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from projectionist.library.cached_art import load_cached_art
from projectionist.theater.poster import fetch_poster_bytes
from projectionist.theater.poster_cache import (
    TheaterPosterCache,
    get_poster_cache,
    reset_poster_caches_for_tests,
)

BODY = b"\xff\xd8\xff" + b"\x00" * 1000


class PosterCacheSaveTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data_dir = Path(folder.name)
        reset_poster_caches_for_tests()
        self.addCleanup(reset_poster_caches_for_tests)

    def _files(self, cache: TheaterPosterCache) -> int:
        return sum(path.stat().st_size for path in cache.cache_dir.iterdir())

    def _where_saves_run(self, load) -> list[bool]:
        """Load one picture; was each save on the event loop's own thread?"""
        seen: list[bool] = []
        real = TheaterPosterCache._write_disk

        async def run() -> None:
            loop_thread = threading.get_ident()

            def spy(cache, key, poster):
                seen.append(threading.get_ident() == loop_thread)
                return real(cache, key, poster)

            with patch.object(TheaterPosterCache, "_write_disk", spy):
                await load()

        asyncio.run(run())
        return seen

    def test_library_art_is_saved_off_the_event_loop(self) -> None:
        row = {"media_type": "movie", "rating_key": "5", "poster_url": "/library/metadata/5/thumb/9"}
        db = SimpleNamespace(library_item_by_rating_key=lambda _key: row)
        settings = SimpleNamespace(plex_url="http://plex.household:32400", plex_token="t", tmdb_api_key="", youth=None)

        async def load() -> None:
            with patch(
                "projectionist.library.cached_art.fetch_art", AsyncMock(return_value=(BODY, "image/jpeg"))
            ):
                await load_cached_art(
                    db, settings, media_type="movie", item_id="5", id_type="rating_key",
                    kind="poster", user=None, data_dir=self.data_dir,
                )

        self.assertEqual(self._where_saves_run(load), [False])

    def test_a_lobby_poster_is_saved_off_the_event_loop(self) -> None:
        async def load() -> None:
            with patch(
                "projectionist.theater.poster._upstream_fetch",
                AsyncMock(return_value=(BODY, "image/jpeg", "source")),
            ):
                await fetch_poster_bytes(None, None, rating_key="5", data_dir=self.data_dir)

        self.assertEqual(self._where_saves_run(load), [False])

    def test_the_folder_is_scanned_once_not_after_every_picture(self) -> None:
        cache = TheaterPosterCache(self.data_dir)
        scans = 0
        real = TheaterPosterCache._enforce_disk_cap

        def counted(self_):
            nonlocal scans
            scans += 1
            return real(self_)

        with patch.object(TheaterPosterCache, "_enforce_disk_cap", counted):
            for number in range(30):
                cache.put(str(number), BODY, "image/jpeg")
                cache.wait_for_sweep()
        self.assertEqual(scans, 1)

    def test_a_picture_does_not_wait_for_a_slow_scan(self) -> None:
        cache = TheaterPosterCache(self.data_dir)
        release = threading.Event()
        self.addCleanup(release.set)

        with patch.object(TheaterPosterCache, "_enforce_disk_cap", lambda _cache: release.wait(10)):
            started = time.monotonic()
            cache.put("1", BODY, "image/jpeg")
            cache.put("2", BODY, "image/jpeg")
            self.assertLess(time.monotonic() - started, 5)
            release.set()
            cache.wait_for_sweep()

    def test_the_folder_stays_under_its_cap_and_drops_the_oldest(self) -> None:
        cache = TheaterPosterCache(self.data_dir, disk_max_bytes=20_000)
        for number in range(60):
            cache.put(str(number), BODY, "image/jpeg")
            # A clear order of age, on file systems with coarse times too.
            for path in cache.cache_dir.glob(f"{number}.*"):
                os.utime(path, (1_000_000 + number, 1_000_000 + number))
            cache.wait_for_sweep()
            self.assertLessEqual(self._files(cache), 20_000)
        kept = {path.name for path in cache.cache_dir.glob("*.jpg")}
        self.assertIn("59.jpg", kept)
        self.assertNotIn("0.jpg", kept)

    def test_saving_a_picture_again_is_not_counted_twice(self) -> None:
        cache = TheaterPosterCache(self.data_dir, disk_max_bytes=20_000)
        cache.put("other", BODY, "image/jpeg")
        cache.wait_for_sweep()
        with patch.object(TheaterPosterCache, "_enforce_disk_cap") as scan:
            for _ in range(50):
                cache.put("same", BODY, "image/jpeg")
                cache.wait_for_sweep()
        scan.assert_not_called()

    def test_files_from_before_a_restart_count(self) -> None:
        before = TheaterPosterCache(self.data_dir)
        for number in range(30):
            before.put(str(number), BODY, "image/jpeg")
        before.wait_for_sweep()
        after = TheaterPosterCache(self.data_dir, disk_max_bytes=20_000)
        after.put("new", BODY, "image/jpeg")
        after.wait_for_sweep()
        self.assertLessEqual(self._files(after), 20_000)
        self.assertIsNotNone(TheaterPosterCache(self.data_dir).get("new"))

    def test_a_failed_scan_is_tried_again(self) -> None:
        cache = TheaterPosterCache(self.data_dir, disk_max_bytes=20_000)
        with patch("pathlib.Path.iterdir", side_effect=OSError("unreadable")):
            for number in range(30):
                cache.put(str(number), BODY, "image/jpeg")
                cache.wait_for_sweep()
        self.assertGreater(self._files(cache), 20_000)
        cache.put("next", BODY, "image/jpeg")
        cache.wait_for_sweep()
        self.assertLessEqual(self._files(cache), 20_000)

    def test_a_file_that_cannot_be_deleted_still_counts(self) -> None:
        cache = TheaterPosterCache(self.data_dir, disk_max_bytes=20_000)
        with patch.object(TheaterPosterCache, "_unlink_quiet", return_value=False):
            for number in range(30):
                cache.put(str(number), BODY, "image/jpeg")
                cache.wait_for_sweep()
        self.assertEqual(cache._disk_bytes, self._files(cache))

    def test_pictures_saved_during_a_sweep_do_not_leave_the_folder_over_its_cap(self) -> None:
        cache = TheaterPosterCache(self.data_dir, disk_max_bytes=20_000)
        real = TheaterPosterCache._enforce_disk_cap
        burst = [True]

        def sweep(self_):
            total = real(self_)
            if burst.pop() if burst else False:
                for number in range(40):
                    self_.put(f"burst{number}", BODY, "image/jpeg")
            return total

        with patch.object(TheaterPosterCache, "_enforce_disk_cap", sweep):
            cache.put("first", BODY, "image/jpeg")
            cache.wait_for_sweep()
        self.assertLessEqual(self._files(cache), 20_000)

    def test_a_picture_saved_smaller_during_a_sweep_is_not_taken_off_twice(self) -> None:
        cache = TheaterPosterCache(self.data_dir)
        cache.put("same", BODY * 10, "image/jpeg")
        cache.wait_for_sweep()
        cache._disk_bytes = None
        real = TheaterPosterCache._enforce_disk_cap

        def sweep(self_):
            self_.put("same", BODY, "image/jpeg")
            return real(self_)

        with patch.object(TheaterPosterCache, "_enforce_disk_cap", sweep):
            cache.put("other", BODY, "image/jpeg")
            cache.wait_for_sweep()
        self.assertGreaterEqual(cache._disk_bytes, self._files(cache))

    def test_a_picture_that_changes_type_replaces_the_old_file(self) -> None:
        cache = TheaterPosterCache(self.data_dir)
        cache.put("5", BODY, "image/png")
        cache.wait_for_sweep()
        cache.put("5", BODY, "image/jpeg")
        self.assertEqual({p.name for p in cache.cache_dir.iterdir()}, {"5.jpg", "5.meta.json"})
        self.assertEqual(cache._disk_bytes, self._files(cache))

    def test_pictures_saved_at_the_same_time_are_all_kept(self) -> None:
        async def run() -> None:
            cache = get_poster_cache(self.data_dir)
            await asyncio.gather(
                *(asyncio.to_thread(cache.put, str(n), BODY, "image/jpeg") for n in range(40))
            )
            cache.wait_for_sweep()

        asyncio.run(run())
        fresh = TheaterPosterCache(self.data_dir)
        self.assertTrue(all(fresh.get(str(n)) for n in range(40)))


if __name__ == "__main__":
    unittest.main()
