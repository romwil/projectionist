"""Tests for the unified arrival pipeline (dedupe, targeted upsert, removal, fan-out)."""

from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Tuple
from unittest.mock import patch
from xml.etree import ElementTree as ET

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexClient, PlexEpisode, PlexLibraryItem
from projectionist.library.arrival_pipeline import (
    ARRIVAL_DEDUPE_WINDOW_SECONDS,
    ArrivalEvent,
    process_arrivals,
    summarize_arrivals_for_full_sync,
)
from projectionist.library.db import Database
from projectionist.library.db.migrations import CURRENT_SCHEMA_VERSION, _arrival_events


class _FakePlex:
    """In-memory fake Plex client implementing only the metadata methods arrivals use."""

    def __init__(self) -> None:
        self.items: Dict[str, PlexLibraryItem] = {}
        self.episodes_by_show: Dict[str, List[PlexEpisode]] = {}
        self.episodes_by_season: Dict[str, List[PlexEpisode]] = {}
        self.season_to_show: Dict[str, str] = {}
        self.episode_xml: Dict[str, str] = {}
        self.metadata_calls: List[str] = []
        self.episode_xml_calls: List[str] = []

    def thumb_url(self, path: str) -> str:
        return f"http://example.invalid{path}" if path else ""

    def get_metadata(self, rating_key: str) -> PlexLibraryItem:
        self.metadata_calls.append(rating_key)
        if rating_key not in self.items:
            raise RuntimeError(f"Unknown key {rating_key}")
        return self.items[rating_key]

    def show_all_episodes(self, show_rating_key: str) -> List[PlexEpisode]:
        return list(self.episodes_by_show.get(show_rating_key, []))

    def season_episodes(self, season_rating_key: str) -> List[PlexEpisode]:
        return list(self.episodes_by_season.get(season_rating_key, []))

    def get_season_show_key(self, season_rating_key: str) -> str:
        return self.season_to_show.get(season_rating_key, "")

    def _request_xml(self, path: str) -> ET.Element:
        self.episode_xml_calls.append(path)
        for key, raw_xml in self.episode_xml.items():
            if f"/library/metadata/{key}" in path:
                return ET.fromstring(raw_xml)
        raise RuntimeError(f"Unexpected XML request: {path}")

    def _parse_episode_elements(self, elements) -> List[PlexEpisode]:
        parser = PlexClient("http://example.invalid:32400", "fake-token")
        return parser._parse_episode_elements(elements)


class ArrivalPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "arrivals.db")
        self.settings = Settings(plex_url="http://example.invalid:32400", plex_token="fake-token")

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_migration_84_creates_arrival_events_and_is_idempotent(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 84)
        with self.db.connect() as conn:
            _arrival_events(self.db, conn)
            cols = {
                str(row[1]) for row in conn.execute("PRAGMA table_info('arrival_events')").fetchall()
            }
        self.assertTrue(
            {"platform", "item_key", "kind", "source", "occurred_at", "processed_at"}.issubset(cols)
        )

    def test_settings_arrivals_poll_minutes_default_and_bounds(self) -> None:
        self.assertEqual(Settings().arrivals_poll_minutes, 15)
        self.assertEqual(Settings.from_mapping({"arrivals_poll_minutes": 2}).arrivals_poll_minutes, 5)
        self.assertEqual(Settings.from_mapping({"arrivals_poll_minutes": 120}).arrivals_poll_minutes, 60)
        self.assertEqual(Settings.from_mapping({"arrivals_poll_minutes": 20}).arrivals_poll_minutes, 20)

    def test_movie_added_upserts_and_dedupes_within_one_hour(self) -> None:
        plex = _FakePlex()
        plex.items["rk-movie-1"] = PlexLibraryItem(
            rating_key="rk-movie-1",
            media_type="movie",
            title="Placeholder Movie Alpha",
            year=2025,
            added_at=1_700_000_100,
        )
        ev_stream = ArrivalEvent(
            source="plex-events",
            platform="plex",
            kind="added",
            media_type="movie",
            ids={"rating_key": "rk-movie-1"},
            occurred_at=1_700_000_100,
        )
        ev_poll = ArrivalEvent(
            source="plex-poll",
            platform="plex",
            kind="added",
            media_type="movie",
            ids={"rating_key": "rk-movie-1"},
            occurred_at=1_700_000_100,
        )

        with patch("projectionist.library.arrival_pipeline.notify_arrivals") as notify_mock:
            first = process_arrivals(
                self.db, self.settings, [ev_stream], plex=plex, now=1_700_000_200.0
            )
            second = process_arrivals(
                self.db, self.settings, [ev_poll], plex=plex, now=1_700_000_500.0
            )

        self.assertEqual(first["upserted"], 1)
        self.assertEqual(first["deduped"], 0)
        self.assertEqual(second["upserted"], 0)
        self.assertEqual(second["deduped"], 1)
        self.assertEqual(plex.metadata_calls, ["rk-movie-1"])
        notify_mock.assert_called_once()

        stored = self.db.library_item_by_rating_key("rk-movie-1")
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual(stored["title"], "Placeholder Movie Alpha")
        self.assertEqual(int(stored["added_at"]), 1_700_000_100)

        # Outside the 1-hour window, the same key is processed again.
        with patch("projectionist.library.arrival_pipeline.notify_arrivals") as notify_later:
            third = process_arrivals(
                self.db,
                self.settings,
                [ev_poll],
                plex=plex,
                now=1_700_000_200.0 + ARRIVAL_DEDUPE_WINDOW_SECONDS + 10,
            )
        self.assertEqual(third["upserted"], 1)
        self.assertEqual(len(plex.metadata_calls), 2)
        notify_later.assert_called_once()

    def test_episode_added_creates_parent_show_and_stores_aired_and_added_at(self) -> None:
        plex = _FakePlex()
        plex.items["rk-show-1"] = PlexLibraryItem(
            rating_key="rk-show-1",
            media_type="show",
            title="Placeholder Series Beta",
            year=2024,
            added_at=1_700_000_000,
        )
        plex.episode_xml["rk-ep-101"] = (
            '<MediaContainer>'
            '<Video ratingKey="rk-ep-101" type="episode" grandparentRatingKey="rk-show-1" '
            'parentRatingKey="rk-season-1" parentIndex="1" index="4" '
            'title="Placeholder Episode Four" originallyAvailableAt="2026-12-01" '
            'addedAt="1700000500" duration="2700000" />'
            '</MediaContainer>'
        )
        event = ArrivalEvent(
            source="plex-poll",
            platform="plex",
            kind="added",
            media_type="episode",
            ids={"rating_key": "rk-ep-101", "show_rating_key": "rk-show-1"},
            occurred_at=1_700_000_500,
        )

        with patch("projectionist.library.arrival_pipeline.notify_arrivals") as notify_mock:
            res = process_arrivals(
                self.db, self.settings, [event], plex=plex, now=1_700_000_600.0
            )

        self.assertEqual(res["upserted"], 1)
        self.assertEqual(len(res["affected_show_ids"]), 1)
        notify_mock.assert_called_once()

        show = self.db.library_item_by_rating_key("rk-show-1")
        self.assertIsNotNone(show)
        assert show is not None
        episodes = self.db.library_episodes_for_show(int(show["id"]))
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0]["rating_key"], "rk-ep-101")
        self.assertEqual(episodes[0]["aired_at"], "2026-12-01")
        self.assertEqual(int(episodes[0]["added_at"]), 1_700_000_500)
        self.assertEqual(int(episodes[0]["season_number"]), 1)
        self.assertEqual(int(episodes[0]["episode_number"]), 4)

    def test_show_and_season_added_upsert_their_episodes(self) -> None:
        plex = _FakePlex()
        plex.items["rk-show-2"] = PlexLibraryItem(
            rating_key="rk-show-2",
            media_type="show",
            title="Placeholder Series Gamma",
            year=2025,
            added_at=1_700_000_100,
        )
        plex.episodes_by_show["rk-show-2"] = [
            PlexEpisode(
                rating_key="rk-ep-201",
                title="Episode One",
                season_number=1,
                episode_number=1,
                added_at=1_700_000_110,
                aired_at="2025-01-10",
            ),
        ]
        plex.season_to_show["rk-season-2"] = "rk-show-2"
        plex.episodes_by_season["rk-season-2"] = [
            PlexEpisode(
                rating_key="rk-ep-202",
                title="Episode Two",
                season_number=2,
                episode_number=1,
                added_at=1_700_000_210,
                aired_at="2026-01-10",
            ),
        ]

        show_ev = ArrivalEvent(
            source="plex-events",
            platform="plex",
            kind="added",
            media_type="show",
            ids={"rating_key": "rk-show-2"},
            occurred_at=1_700_000_100,
        )
        season_ev = ArrivalEvent(
            source="plex-events",
            platform="plex",
            kind="added",
            media_type="season",
            ids={"rating_key": "rk-season-2"},
            occurred_at=1_700_000_210,
        )

        with patch("projectionist.library.arrival_pipeline.notify_arrivals"):
            res = process_arrivals(
                self.db, self.settings, [show_ev, season_ev], plex=plex, now=1_700_000_300.0
            )
        self.assertEqual(res["upserted"], 2)
        show = self.db.library_item_by_rating_key("rk-show-2")
        assert show is not None
        eps = self.db.library_episodes_for_show(int(show["id"]))
        self.assertEqual([e["rating_key"] for e in eps], ["rk-ep-201", "rk-ep-202"])

    def test_removed_events_delete_movie_and_episode(self) -> None:
        self.db.upsert_library_item(
            {
                "rating_key": "rk-movie-del",
                "media_type": "movie",
                "title": "Placeholder Delete Movie",
                "year": 2020,
            }
        )
        show_id = self.db.upsert_library_item(
            {
                "rating_key": "rk-show-del",
                "media_type": "show",
                "title": "Placeholder Delete Show",
                "year": 2020,
            }
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": "rk-ep-del",
                "season_number": 1,
                "episode_number": 1,
                "title": "Placeholder Delete Episode",
            }
        )

        events = [
            ArrivalEvent(
                source="plex-events",
                platform="plex",
                kind="removed",
                media_type="movie",
                ids={"rating_key": "rk-movie-del"},
                occurred_at=1_700_001_000,
            ),
            ArrivalEvent(
                source="plex-events",
                platform="plex",
                kind="removed",
                media_type="episode",
                ids={"rating_key": "rk-ep-del"},
                occurred_at=1_700_001_000,
            ),
        ]

        res = process_arrivals(self.db, self.settings, events, now=1_700_001_005.0)
        self.assertEqual(res["removed"], 2)
        self.assertIsNone(self.db.library_item_by_rating_key("rk-movie-del"))
        self.assertEqual(self.db.library_episodes_for_show(show_id), [])

    def test_info_log_has_no_titles_and_reports_source_count_ms(self) -> None:
        plex = _FakePlex()
        secret_title = "Placeholder Unique Sentinel Title"
        plex.items["rk-movie-log"] = PlexLibraryItem(
            rating_key="rk-movie-log",
            media_type="movie",
            title=secret_title,
            year=2025,
            added_at=1_700_000_100,
        )
        ev = ArrivalEvent(
            source="plex-poll",
            platform="plex",
            kind="added",
            media_type="movie",
            ids={"rating_key": "rk-movie-log"},
            occurred_at=1_700_000_100,
        )
        with (
            patch("projectionist.library.arrival_pipeline.notify_arrivals"),
            self.assertLogs("projectionist.library.arrival_pipeline", level=logging.INFO) as logs,
        ):
            process_arrivals(self.db, self.settings, [ev], plex=plex, now=1_700_000_200.0)

        joined = "\n".join(logs.output)
        self.assertIn("source=plex-poll", joined)
        self.assertIn("count=1", joined)
        self.assertIn("ms=", joined)
        self.assertNotIn(secret_title, joined)

    def test_summarize_arrivals_for_full_sync_counts_missed_keys(self) -> None:
        plex = _FakePlex()
        plex.items["rk-via-poll"] = PlexLibraryItem(
            rating_key="rk-via-poll",
            media_type="movie",
            title="Placeholder Poll Item",
            year=2025,
            added_at=1_700_000_100,
        )
        with patch("projectionist.library.arrival_pipeline.notify_arrivals"):
            process_arrivals(
                self.db,
                self.settings,
                [
                    ArrivalEvent(
                        source="plex-poll",
                        platform="plex",
                        kind="added",
                        media_type="movie",
                        ids={"rating_key": "rk-via-poll"},
                        occurred_at=1_700_000_100,
                    )
                ],
                plex=plex,
                now=1_700_000_200.0,
            )

        summary = summarize_arrivals_for_full_sync(
            self.db,
            newly_added_keys={"rk-via-poll", "rk-missed-1", "rk-missed-2"},
            since_ts=1_700_000_000.0,
        )
        self.assertEqual(summary["via_poll"], 1)
        self.assertEqual(summary["via_events"], 0)
        self.assertEqual(summary["found_only_by_full_sync"], 2)


if __name__ == "__main__":
    unittest.main()
