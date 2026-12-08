"""Tests for Sonarr / Radarr import arrival polling (offload 09)."""

from __future__ import annotations

import asyncio
import logging
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Mapping
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.connectors.radarr import RadarrClient
from projectionist.connectors.sonarr import SonarrClient
from projectionist.library.arrival_sources.arr_imports import (
    MAX_PENDING_ATTEMPTS,
    RADARR_CURSOR_KEY,
    SONARR_CURSOR_KEY,
    poll_arr_imports,
)
from projectionist.library.db import Database
from projectionist.scheduler.tasks import arrival_poll


class _FakeArrClient:
    def __init__(self, records: List[Mapping[str, Any]]) -> None:
        self.records = list(records)
        self.calls: List[str] = []

    def history_since(self, date: str | datetime, **_kwargs: Any) -> List[Mapping[str, Any]]:
        self.calls.append(str(date))
        return list(self.records)


class ArrConnectorHistorySinceTests(unittest.TestCase):
    def test_sonarr_history_since_uses_expected_endpoint_and_params(self) -> None:
        client = SonarrClient("http://sonarr.example.test:8989", "test-key")
        with patch("projectionist.connectors.sonarr.request_json", return_value=[]) as mock_req:
            dt = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)
            out = client.history_since(dt)
        self.assertEqual(out, [])
        url = mock_req.call_args.args[0]
        self.assertIn("/api/v3/history/since?", url)
        self.assertIn("date=2026-12-06T12%3A00%3A00Z", url)
        self.assertIn("eventType=downloadFolderImported", url)
        self.assertIn("includeSeries=true", url)
        self.assertIn("includeEpisode=true", url)

    def test_radarr_history_since_uses_expected_endpoint_and_params(self) -> None:
        client = RadarrClient("http://radarr.example.test:7878", "test-key")
        with patch("projectionist.connectors.radarr.request_json", return_value=[]) as mock_req:
            out = client.history_since("2026-12-06T12:00:00Z")
        self.assertEqual(out, [])
        url = mock_req.call_args.args[0]
        self.assertIn("/api/v3/history/since?", url)
        self.assertIn("date=2026-12-06T12%3A00%3A00Z", url)
        self.assertIn("eventType=downloadFolderImported", url)
        self.assertIn("includeMovie=true", url)


class ArrImportPollTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "arr_imports.db")
        self.settings = Settings(
            plex_url="http://plex.example.test:32400",
            plex_token="test-plex-token",
            sonarr_url="http://sonarr.example.test:8989",
            sonarr_api_key="test-sonarr-key",
            radarr_url="http://radarr.example.test:7878",
            radarr_api_key="test-radarr-key",
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _seed_show_and_episode(self) -> None:
        show_id = self.db.upsert_library_item(
            {
                "rating_key": "show-rk-1",
                "media_type": "show",
                "title": "Sample Show",
                "year": 2025,
                "tvdb_id": 10001,
                "tmdb_id": 20001,
            }
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": "ep-rk-104",
                "season_number": 2,
                "episode_number": 4,
                "title": "Sample Episode 4",
                "added_at": 1_700_000_200,
            }
        )

    def _seed_movie(self) -> None:
        self.db.upsert_library_item(
            {
                "rating_key": "movie-rk-42",
                "media_type": "movie",
                "title": "Sample Movie",
                "year": 2026,
                "tmdb_id": 30042,
            }
        )

    def test_mapped_sonarr_and_radarr_imports_emit_arrival_events_and_advance_cursors(self) -> None:
        self._seed_show_and_episode()
        self._seed_movie()

        sonarr = _FakeArrClient(
            [
                {
                    "id": 501,
                    "eventType": "downloadFolderImported",
                    "date": "2026-12-06T12:10:00Z",
                    "series": {"tvdbId": 10001, "tmdbId": 20001},
                    "episode": {"seasonNumber": 2, "episodeNumber": 4},
                    "data": {"importedPath": "/tv/sample-show/s02e04.mkv"},
                }
            ]
        )
        radarr = _FakeArrClient(
            [
                {
                    "id": 601,
                    "eventType": "downloadFolderImported",
                    "date": "2026-12-06T12:12:00Z",
                    "movie": {"tmdbId": 30042},
                    "data": {"importedPath": "/movies/sample-movie/movie.mkv"},
                }
            ]
        )

        captured = []

        def fake_process(_db: Database, _settings: Settings, events: List[Any], **_kwargs: Any) -> dict[str, int]:
            captured.extend(events)
            return {"processed": len(events), "upserted": len(events), "deduped": 0, "errors": 0}

        result = poll_arr_imports(
            self.db,
            self.settings,
            sonarr=sonarr,
            radarr=radarr,
            now=1_796_559_200.0,
            process_fn=fake_process,
        )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["events"], 2)
        self.assertEqual(result["pending"], 0)
        self.assertEqual(result["dropped"], 0)
        self.assertEqual(len(captured), 2)

        by_source = {ev.source: ev for ev in captured}
        self.assertEqual(by_source["sonarr"].platform, "plex")
        self.assertEqual(by_source["sonarr"].media_type, "episode")
        self.assertEqual(by_source["sonarr"].item_key, "ep-rk-104")
        self.assertEqual(by_source["sonarr"].ids["show_rating_key"], "show-rk-1")

        self.assertEqual(by_source["radarr"].platform, "plex")
        self.assertEqual(by_source["radarr"].media_type, "movie")
        self.assertEqual(by_source["radarr"].item_key, "movie-rk-42")
        self.assertEqual(by_source["radarr"].ids["tmdb_id"], 30042)

        # Cursors advanced to the newest seen dates.
        self.assertEqual(self.db.get_sync_state(SONARR_CURSOR_KEY), "2026-12-06T12:10:00Z")
        self.assertEqual(self.db.get_sync_state(RADARR_CURSOR_KEY), "2026-12-06T12:12:00Z")

        # Polling again with the same records skips them because date <= cursor.
        captured.clear()
        second = poll_arr_imports(
            self.db,
            self.settings,
            sonarr=sonarr,
            radarr=radarr,
            now=1_796_560_100.0,
            process_fn=fake_process,
        )
        self.assertEqual(second["events"], 0)
        self.assertEqual(captured, [])
        self.assertEqual(sonarr.calls[-1], "2026-12-06T12:10:00Z")
        self.assertEqual(radarr.calls[-1], "2026-12-06T12:12:00Z")

    def test_unscanned_import_retries_and_succeeds_once_scanned(self) -> None:
        radarr = _FakeArrClient(
            [
                {
                    "id": 701,
                    "eventType": "downloadFolderImported",
                    "date": "2026-12-06T13:00:00Z",
                    "movie": {"tmdbId": 30042},
                }
            ]
        )
        captured = []

        def fake_process(_db: Database, _settings: Settings, events: List[Any], **_kwargs: Any) -> dict[str, int]:
            captured.extend(events)
            return {"processed": len(events), "upserted": len(events), "deduped": 0, "errors": 0}

        # Poll 1: movie is not in DB yet -> queued in pending.
        first = poll_arr_imports(
            self.db,
            self.settings,
            sonarr=_FakeArrClient([]),
            radarr=radarr,
            now=1_796_562_100.0,
            process_fn=fake_process,
        )
        self.assertEqual(first["events"], 0)
        self.assertEqual(first["pending"], 1)
        self.assertEqual(first["dropped"], 0)

        # Now Plex scans the movie into library_items.
        self._seed_movie()
        radarr.records = []

        # Poll 2: pending item maps and emits one event.
        second = poll_arr_imports(
            self.db,
            self.settings,
            sonarr=_FakeArrClient([]),
            radarr=radarr,
            now=1_796_563_000.0,
            process_fn=fake_process,
        )
        self.assertEqual(second["events"], 1)
        self.assertEqual(second["pending"], 0)
        self.assertEqual(captured[0].item_key, "movie-rk-42")

    def test_unscanned_import_dropped_after_six_attempts_with_debug_log(self) -> None:
        sonarr = _FakeArrClient(
            [
                {
                    "id": 801,
                    "eventType": "downloadFolderImported",
                    "date": "2026-12-06T14:00:00Z",
                    "series": {"tvdbId": 99999},
                    "episode": {"seasonNumber": 1, "episodeNumber": 1},
                }
            ]
        )

        # Attempts 1..5 keep it pending.
        for attempt in range(1, MAX_PENDING_ATTEMPTS):
            res = poll_arr_imports(
                self.db,
                self.settings,
                sonarr=sonarr,
                radarr=_FakeArrClient([]),
                now=1_796_565_600.0 + attempt * 900.0,
            )
            self.assertEqual(res["pending"], 1)
            self.assertEqual(res["dropped"], 0)
            sonarr.records = []

        # Attempt 6 drops it with a DEBUG log.
        with self.assertLogs("projectionist.library.arrival_sources.arr_imports", level=logging.DEBUG) as logs:
            final = poll_arr_imports(
                self.db,
                self.settings,
                sonarr=sonarr,
                radarr=_FakeArrClient([]),
                now=1_796_571_000.0,
            )
        self.assertEqual(final["pending"], 0)
        self.assertEqual(final["dropped"], 1)
        self.assertTrue(any("Dropping unscanned sonarr import after 6 attempts" in line for line in logs.output))

    def test_arrival_poll_task_also_runs_arr_imports_when_configured(self) -> None:
        with (
            patch(
                "projectionist.scheduler.tasks.arrival_poll.poll_plex_arrivals",
                return_value={"status": "completed", "processed": 1},
            ) as mock_plex_poll,
            patch(
                "projectionist.scheduler.tasks.arrival_poll.poll_arr_imports",
                return_value={"status": "completed", "processed": 2},
            ) as mock_arr_poll,
        ):
            result = asyncio.run(arrival_poll.run(self.db, self.settings, lambda: False))

        mock_plex_poll.assert_called_once()
        mock_arr_poll.assert_called_once()
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["arr_imports"]["processed"], 2)


if __name__ == "__main__":
    unittest.main()
