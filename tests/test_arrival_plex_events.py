"""Tests for Plex notifications websocket arrival listener (offload 08)."""

from __future__ import annotations

import json
import logging
import tempfile
import unittest
from pathlib import Path
from typing import Any, List, Mapping, Optional

from projectionist.circuit_breaker import host_circuits, reset_host_circuits
from projectionist.config_store import Settings
from projectionist.library.arrival_sources.plex_events import (
    CREATED_TTL_SECONDS,
    DEFAULT_MAX_BACKOFF_SECONDS,
    ExponentialBackoff,
    PlexEventStreamListener,
    PlexTimelineParser,
    build_notifications_ws_url,
    redact_url_token,
)
from projectionist.library.db import Database


def _timeline_frame(entries: List[Mapping[str, Any]]) -> str:
    return json.dumps(
        {
            "NotificationContainer": {
                "type": "timeline",
                "size": len(entries),
                "TimelineEntry": entries,
            }
        }
    )


def _entry(
    *,
    item_id: str,
    entry_type: int,
    state: int,
    metadata_state: Optional[str] = None,
    media_state: Optional[str] = None,
    section_id: str = "2",
    identifier: str = "com.plexapp.plugins.library",
    updated_at: int = 1_700_000_600,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "identifier": identifier,
        "sectionID": section_id,
        "itemID": item_id,
        "type": entry_type,
        "state": state,
        "updatedAt": updated_at,
    }
    if metadata_state is not None:
        data["metadataState"] = metadata_state
    if media_state is not None:
        data["mediaState"] = media_state
    return data


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


class PlexTimelineParserTests(unittest.TestCase):
    def test_new_episode_sequence_yields_single_added_and_later_refresh_does_not(self) -> None:
        clock = FakeClock(1000.0)
        parser = PlexTimelineParser(clock=clock)

        frames = [
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=0, metadata_state="created")]),
            _timeline_frame(
                [
                    _entry(
                        item_id="ep-101",
                        entry_type=4,
                        state=1,
                        metadata_state="created",
                        media_state="analyzing",
                    )
                ]
            ),
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=1, metadata_state="processing")]),
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=4, metadata_state="loading")]),
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=4, metadata_state="loading")]),
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=5)]),
        ]

        collected = []
        for idx, frame in enumerate(frames):
            clock.advance(3.0)
            events = parser.parse_frame(frame)
            if idx < len(frames) - 1:
                self.assertEqual(events, [])
            collected.extend(events)

        self.assertEqual(len(collected), 1)
        event = collected[0]
        self.assertEqual(event.source, "plex-events")
        self.assertEqual(event.platform, "plex")
        self.assertEqual(event.kind, "added")
        self.assertEqual(event.media_type, "episode")
        self.assertEqual(event.item_key, "ep-101")
        self.assertEqual(event.ids.get("section_id"), "2")
        self.assertEqual(parser.tracked_created_count, 0)

        # Metadata refresh 5 minutes later (5 processing -> 4 loading -> 5) must NOT emit a second added.
        clock.advance(300.0)
        refresh_frames = [
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=5, metadata_state="processing")]),
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=4, metadata_state="loading")]),
            _timeline_frame([_entry(item_id="ep-101", entry_type=4, state=5)]),
        ]
        for frame in refresh_frames:
            self.assertEqual(parser.parse_frame(frame), [])

    def test_new_movie_sequence_yields_added_movie(self) -> None:
        clock = FakeClock(2000.0)
        parser = PlexTimelineParser(clock=clock)

        seq = [
            _timeline_frame(
                [_entry(item_id="movie-55", entry_type=1, state=0, metadata_state="created", section_id="1")]
            ),
            _timeline_frame(
                [
                    _entry(
                        item_id="movie-55",
                        entry_type=1,
                        state=1,
                        metadata_state="created",
                        media_state="analyzing",
                        section_id="1",
                    )
                ]
            ),
            _timeline_frame(
                [_entry(item_id="movie-55", entry_type=1, state=1, metadata_state="processing", section_id="1")]
            ),
            _timeline_frame(
                [_entry(item_id="movie-55", entry_type=1, state=4, metadata_state="loading", section_id="1")]
            ),
            _timeline_frame([_entry(item_id="movie-55", entry_type=1, state=5, section_id="1")]),
        ]
        events = []
        for frame in seq:
            clock.advance(2.0)
            events.extend(parser.parse_frame(frame))

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].media_type, "movie")
        self.assertEqual(events[0].item_key, "movie-55")

    def test_sibling_refresh_without_created_is_not_added(self) -> None:
        parser = PlexTimelineParser(clock=FakeClock(1000.0))
        frames = [
            _timeline_frame([_entry(item_id="ep-sibling-1", entry_type=4, state=5, metadata_state="processing")]),
            _timeline_frame([_entry(item_id="ep-sibling-1", entry_type=4, state=4, metadata_state="loading")]),
            _timeline_frame([_entry(item_id="ep-sibling-1", entry_type=4, state=5)]),
        ]
        for frame in frames:
            self.assertEqual(parser.parse_frame(frame), [])

    def test_show_season_extras_and_negative_sections_are_ignored(self) -> None:
        parser = PlexTimelineParser(clock=FakeClock(1000.0))
        ignored = [
            # Show (type 2)
            _entry(item_id="show-1", entry_type=2, state=0, metadata_state="created"),
            _entry(item_id="show-1", entry_type=2, state=5),
            # Season (type 3)
            _entry(item_id="season-1", entry_type=3, state=0, metadata_state="created"),
            _entry(item_id="season-1", entry_type=3, state=5),
            # Extra (type 12)
            _entry(item_id="extra-1", entry_type=12, state=0, metadata_state="created"),
            _entry(item_id="extra-1", entry_type=12, state=5),
            # Negative section IDs
            _entry(item_id="ep-neg-1", entry_type=4, state=0, metadata_state="created", section_id="-1"),
            _entry(item_id="ep-neg-1", entry_type=4, state=5, section_id="-1"),
            _entry(item_id="ep-neg-2", entry_type=4, state=0, metadata_state="created", section_id="-2"),
            _entry(item_id="ep-neg-2", entry_type=4, state=5, section_id="-2"),
            # Wrong identifier
            _entry(
                item_id="ep-other",
                entry_type=4,
                state=0,
                metadata_state="created",
                identifier="com.plexapp.plugins.other",
            ),
            _entry(
                item_id="ep-other",
                entry_type=4,
                state=5,
                identifier="com.plexapp.plugins.other",
            ),
        ]
        self.assertEqual(parser.parse_frame(_timeline_frame(ignored)), [])
        self.assertEqual(parser.tracked_created_count, 0)

    def test_state_9_is_unmapped_and_logged_at_debug(self) -> None:
        parser = PlexTimelineParser(clock=FakeClock(1000.0))
        frame = _timeline_frame([_entry(item_id="ep-del-1", entry_type=4, state=9)])
        with self.assertLogs("projectionist.library.arrival_sources.plex_events", level=logging.DEBUG) as logs:
            events = parser.parse_frame(frame)
        self.assertEqual(events, [])
        self.assertTrue(any("state=9" in line for line in logs.output))

    def test_non_timeline_and_malformed_frames_are_ignored(self) -> None:
        parser = PlexTimelineParser(clock=FakeClock(1000.0))
        non_timeline = [
            json.dumps({"NotificationContainer": {"type": "activity", "ActivityNotification": []}}),
            json.dumps({"NotificationContainer": {"type": "playing", "PlaySessionStateNotification": []}}),
            json.dumps({"NotificationContainer": {"type": "status"}}),
            json.dumps({"NotificationContainer": {"type": "transcodeSession.update"}}),
            json.dumps({"NotificationContainer": {"type": "progress"}}),
            json.dumps({"NotificationContainer": {"type": "reachability"}}),
            json.dumps({"NotificationContainer": {"type": "preference"}}),
            json.dumps({"NotificationContainer": {"type": "account"}}),
            "not valid json at all {{{",
            '{"NotificationContainer": {"type": "timeline", broken',
            '{"NotificationContainer": {"type": "timeline", "TimelineEntry": "not-a-list"}}',
            b"\xff\xfeinvalid-bytes",
        ]
        for frame in non_timeline:
            self.assertEqual(parser.parse_frame(frame), [])

    def test_created_tracking_expires_after_one_hour(self) -> None:
        clock = FakeClock(1000.0)
        parser = PlexTimelineParser(clock=clock)
        self.assertEqual(
            parser.parse_frame(
                _timeline_frame([_entry(item_id="ep-old", entry_type=4, state=0, metadata_state="created")])
            ),
            [],
        )
        self.assertEqual(parser.tracked_created_count, 1)

        clock.advance(CREATED_TTL_SECONDS + 10.0)
        self.assertEqual(
            parser.parse_frame(_timeline_frame([_entry(item_id="ep-old", entry_type=4, state=5)])),
            [],
        )
        self.assertEqual(parser.tracked_created_count, 0)


class BackoffAndRedactionTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_host_circuits()

    def tearDown(self) -> None:
        reset_host_circuits()

    def test_exponential_backoff_caps_at_five_minutes_and_resets(self) -> None:
        backoff = ExponentialBackoff(initial_seconds=2.0, max_seconds=DEFAULT_MAX_BACKOFF_SECONDS)
        delays = [backoff.next_delay() for _ in range(10)]
        self.assertEqual(delays, [2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0, 256.0, 300.0, 300.0])
        backoff.reset()
        self.assertEqual(backoff.next_delay(), 2.0)

    def test_backoff_respects_open_host_circuit_breaker(self) -> None:
        url = "http://plex.example.test:32400"
        for _ in range(3):
            host_circuits.record_failure(url, "connection refused")
        backoff = ExponentialBackoff(initial_seconds=2.0, max_seconds=300.0)
        delay = backoff.next_delay(plex_url=url)
        self.assertGreaterEqual(delay, 50.0)
        self.assertLessEqual(delay, 300.0)

    def test_token_is_redacted_from_urls_and_logs(self) -> None:
        secret = "super-secret-plex-token-xyz"
        ws_url = build_notifications_ws_url("http://plex.example.test:32400", secret)
        self.assertTrue(ws_url.startswith("ws://plex.example.test:32400/:/websockets/notifications?"))
        safe = redact_url_token(ws_url)
        self.assertNotIn(secret, safe)
        self.assertIn("X-Plex-Token=REDACTED", safe)

    def test_settings_arrivals_event_stream_default_and_toggle(self) -> None:
        self.assertTrue(Settings().arrivals_event_stream)
        self.assertFalse(Settings.from_mapping({"arrivals_event_stream": False}).arrivals_event_stream)
        self.assertFalse(Settings.from_mapping({"arrivals_event_stream": "false"}).arrivals_event_stream)
        self.assertTrue(Settings.from_mapping({"arrivals_event_stream": "1"}).arrivals_event_stream)


class _FakeWsConnection:
    def __init__(self, frames: List[Any], clock: FakeClock, listener: PlexEventStreamListener) -> None:
        self._frames = list(frames)
        self._clock = clock
        self._listener = listener

    def __enter__(self) -> "_FakeWsConnection":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def recv(self, timeout: float = 1.0) -> Any:
        if self._frames:
            item = self._frames.pop(0)
            if isinstance(item, tuple) and item[0] == "advance":
                self._clock.advance(float(item[1]))
                raise TimeoutError()
            return item
        self._listener._stop_event.set()
        raise TimeoutError()


class PlexEventStreamBatchingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "plex_events.db")
        reset_host_circuits()

    def tearDown(self) -> None:
        reset_host_circuits()
        self._tmpdir.cleanup()

    def test_events_are_batched_for_ten_seconds_then_flushed_once(self) -> None:
        clock = FakeClock(5000.0)
        batches: List[List[Any]] = []
        seen_headers: List[Mapping[str, str]] = []

        def fake_process(_db: Database, _settings: Settings, events: List[Any]) -> dict[str, int]:
            batches.append(list(events))
            return {"processed": len(events)}

        settings = Settings(
            plex_url="http://plex.example.test:32400",
            plex_token="test-token-value",
            arrivals_event_stream=True,
        )

        frames: List[Any] = [
            _timeline_frame([_entry(item_id="ep-1", entry_type=4, state=0, metadata_state="created")]),
            _timeline_frame([_entry(item_id="ep-1", entry_type=4, state=5)]),
            ("advance", 4.0),
            _timeline_frame([_entry(item_id="ep-2", entry_type=4, state=0, metadata_state="created")]),
            _timeline_frame([_entry(item_id="ep-2", entry_type=4, state=5)]),
            ("advance", 7.0),  # total 11s since ep-1 -> flushes both in one batch
        ]

        listener_holder: List[PlexEventStreamListener] = []

        def fake_connect(ws_url: str, *, headers: Mapping[str, str]) -> _FakeWsConnection:
            seen_headers.append(dict(headers))
            return _FakeWsConnection(frames, clock, listener_holder[0])

        listener = PlexEventStreamListener(
            db_factory=lambda: self.db,
            settings_factory=lambda: settings,
            batch_window_seconds=10.0,
            clock=clock,
            ws_connect=fake_connect,
            process_fn=fake_process,
        )
        listener_holder.append(listener)

        listener._run_once(settings)

        self.assertEqual(len(seen_headers), 1)
        self.assertEqual(seen_headers[0].get("Accept"), "application/json")
        self.assertEqual(len(batches), 1)
        self.assertEqual([e.item_key for e in batches[0]], ["ep-1", "ep-2"])


if __name__ == "__main__":
    unittest.main()
