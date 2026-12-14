"""Tests for the Plex incremental poll arrival source and scheduler task."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List
from unittest.mock import patch
from xml.etree import ElementTree as ET

from projectionist.config_store import Settings
from projectionist.connectors.plex import PlexClient, PlexLibraryItem, PlexSection
from projectionist.library.arrival_sources.plex_poll import (
    PLEX_POLL_CURSOR_KEY,
    PlexPollSource,
    poll_plex_arrivals,
)
from projectionist.library.db import Database
from projectionist.scheduler.engine import IdleScheduler
from projectionist.scheduler.tasks import register_all
from projectionist.scheduler.tasks import arrival_poll as arrival_poll_task


class _FakePollPlex:
    """Fake Plex client serving section listings + item XML without network."""

    def __init__(
        self,
        *,
        sections: List[PlexSection],
        section_videos: Dict[str, List[Dict[str, str]]],
        items: Dict[str, PlexLibraryItem],
        episode_xml: Dict[str, str],
    ) -> None:
        self.sections = sections
        self.section_videos = section_videos
        self.items = items
        self.episode_xml = episode_xml
        self.movie_section = None
        self.tv_section = None
        self.section_requests: List[str] = []
        self.metadata_calls: List[str] = []

    def thumb_url(self, path: str) -> str:
        return f"http://example.invalid{path}" if path else ""

    def list_sections(self) -> List[PlexSection]:
        return list(self.sections)

    def get_metadata(self, rating_key: str) -> PlexLibraryItem:
        self.metadata_calls.append(rating_key)
        return self.items[rating_key]

    def _request_xml(self, path: str) -> ET.Element:
        if path.startswith("/library/sections/"):
            self.section_requests.append(path)
            section_key = path.split("/")[3]
            start = 0
            size = 100
            if "X-Plex-Container-Start=" in path:
                start = int(path.split("X-Plex-Container-Start=")[1].split("&")[0])
            if "X-Plex-Container-Size=" in path:
                size = int(path.split("X-Plex-Container-Size=")[1].split("&")[0])
            entries = self.section_videos.get(section_key, [])
            page = entries[start : start + size]
            container = ET.Element("MediaContainer")
            for attrs in page:
                ET.SubElement(container, "Video", attrs)
            return container

        for key, raw_xml in self.episode_xml.items():
            if f"/library/metadata/{key}" in path:
                return ET.fromstring(raw_xml)
        raise RuntimeError(f"Unexpected path {path}")

    def _parse_episode_elements(self, elements):
        parser = PlexClient("http://example.invalid:32400", "fake-token")
        return parser._parse_episode_elements(elements)


def _build_two_episode_plex() -> _FakePollPlex:
    sections = [
        PlexSection(key="2", title="Placeholder TV", type="show"),
        PlexSection(key="9", title="Placeholder Music", type="artist"),
    ]
    # Sorted newest-first as Plex returns for sort=addedAt:desc.
    section_videos = {
        "2": [
            {
                "ratingKey": "rk-ep-new-2",
                "type": "episode",
                "grandparentRatingKey": "rk-show-1",
                "parentRatingKey": "rk-season-1",
                "parentIndex": "1",
                "index": "3",
                "addedAt": "1700001200",
            },
            {
                "ratingKey": "rk-ep-new-1",
                "type": "episode",
                "grandparentRatingKey": "rk-show-1",
                "parentRatingKey": "rk-season-1",
                "parentIndex": "1",
                "index": "2",
                "addedAt": "1700001100",
            },
            {
                "ratingKey": "rk-ep-old",
                "type": "episode",
                "grandparentRatingKey": "rk-show-1",
                "parentRatingKey": "rk-season-1",
                "parentIndex": "1",
                "index": "1",
                "addedAt": "1700000900",
            },
        ]
    }
    items = {
        "rk-show-1": PlexLibraryItem(
            rating_key="rk-show-1",
            media_type="show",
            title="Placeholder Series Delta",
            year=2025,
            added_at=1_700_000_800,
        )
    }
    episode_xml = {
        "rk-ep-new-1": (
            '<MediaContainer>'
            '<Video ratingKey="rk-ep-new-1" type="episode" grandparentRatingKey="rk-show-1" '
            'parentIndex="1" index="2" title="Placeholder Ep 2" '
            'originallyAvailableAt="2026-12-01" addedAt="1700001100" duration="2400000" />'
            '</MediaContainer>'
        ),
        "rk-ep-new-2": (
            '<MediaContainer>'
            '<Video ratingKey="rk-ep-new-2" type="episode" grandparentRatingKey="rk-show-1" '
            'parentIndex="1" index="3" title="Placeholder Ep 3" '
            'originallyAvailableAt="2026-12-05" addedAt="1700001200" duration="2400000" />'
            '</MediaContainer>'
        ),
    }
    return _FakePollPlex(
        sections=sections,
        section_videos=section_videos,
        items=items,
        episode_xml=episode_xml,
    )


class PlexPollSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "poll.db")
        self.settings = Settings(plex_url="http://example.invalid:32400", plex_token="fake-token")

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_poll_upserts_exact_two_new_episodes_dedupes_repeat_and_advances_cursor(self) -> None:
        plex = _build_two_episode_plex()
        self.db.set_sync_state(PLEX_POLL_CURSOR_KEY, "1700001000")

        with patch("projectionist.library.arrival_pipeline.notify_arrivals") as notify_mock:
            first = poll_plex_arrivals(self.db, self.settings, plex=plex, now=1_700_001_300.0)
            second = poll_plex_arrivals(self.db, self.settings, plex=plex, now=1_700_001_400.0)

        self.assertEqual(first["events"], 2)
        self.assertEqual(first["upserted"], 2)
        self.assertEqual(first["deduped"], 0)
        self.assertEqual(first["cursor"], "1700001200")
        self.assertEqual(self.db.get_sync_state(PLEX_POLL_CURSOR_KEY), "1700001200")

        # Second identical poll sees nothing newer than advanced cursor.
        self.assertEqual(second["events"], 0)
        self.assertEqual(second["upserted"], 0)
        notify_mock.assert_called_once()

        # Verify exactly the two new episodes (not rk-ep-old) were upserted with aired_at & added_at.
        show = self.db.library_item_by_rating_key("rk-show-1")
        self.assertIsNotNone(show)
        assert show is not None
        episodes = self.db.library_episodes_for_show(int(show["id"]))
        self.assertEqual([e["rating_key"] for e in episodes], ["rk-ep-new-1", "rk-ep-new-2"])
        self.assertEqual(episodes[0]["aired_at"], "2026-12-01")
        self.assertEqual(int(episodes[0]["added_at"]), 1_700_001_100)
        self.assertEqual(episodes[1]["aired_at"], "2026-12-05")
        self.assertEqual(int(episodes[1]["added_at"]), 1_700_001_200)

        # Even if the cursor were rewound, arrival_events dedupe prevents duplicate work.
        self.db.set_sync_state(PLEX_POLL_CURSOR_KEY, "1700001000")
        with patch("projectionist.library.arrival_pipeline.notify_arrivals") as notify_rewind:
            rewound = poll_plex_arrivals(self.db, self.settings, plex=plex, now=1_700_001_500.0)
        self.assertEqual(rewound["events"], 2)
        self.assertEqual(rewound["upserted"], 0)
        self.assertEqual(rewound["deduped"], 2)
        notify_rewind.assert_not_called()

    def test_poll_source_ignores_non_video_sections_and_stops_at_cursor(self) -> None:
        plex = _build_two_episode_plex()
        source = PlexPollSource(plex, page_size=10)
        events = source.poll(since_added_at=1_700_001_000)

        self.assertEqual([e.item_key for e in events], ["rk-ep-new-1", "rk-ep-new-2"])
        # Only section 2 (show) was queried; section 9 (artist) was ignored.
        self.assertEqual(len(plex.section_requests), 1)
        self.assertIn("/library/sections/2/all", plex.section_requests[0])

    def test_scheduler_registers_arrival_poll_with_configured_interval(self) -> None:
        Settings(arrivals_poll_minutes=20).save(self.data_dir / "settings.json")
        scheduler = IdleScheduler(self.db, self.data_dir)
        register_all(scheduler)

        self.assertIn("arrival_poll", scheduler._definitions)
        defn = scheduler._definitions["arrival_poll"]
        self.assertEqual(defn.run_interval_seconds, 20 * 60)
        self.assertTrue(defn.off_loop)

    def test_scheduler_task_skips_when_plex_unconfigured(self) -> None:
        result = asyncio.run(arrival_poll_task.run(self.db, Settings(), lambda: False))
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["count"], 0)


if __name__ == "__main__":
    unittest.main()
