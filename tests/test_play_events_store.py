"""Tests for the play_events table and its summary maths."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.library.db import Database
from projectionist.library.db.migrations import CURRENT_SCHEMA_VERSION, _play_events
from projectionist.playback_log.store import (
    PlayEvent,
    RETENTION_DAYS,
    play_summary,
    prune_play_events,
    record_play_events,
)

_COUNTER = {"n": 0}


def make_event(**overrides) -> PlayEvent:
    _COUNTER["n"] += 1
    fields = dict(
        event_id=f"evt-{_COUNTER['n']}",
        session_id="sess-1",
        user_id="member-1",
        client="web",
        profile_id="profile-a",
        rating_key="rk-1",
        path="engine",
        kind="first_frame",
        at=1_000.0,
        value_ms=None,
        detail={},
    )
    fields.update(overrides)
    return PlayEvent(**fields)


class PlayEventsStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "play.db")

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_migration_creates_table_and_is_idempotent(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 92)
        with self.db.connect() as conn:
            _play_events(self.db, conn)
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info('play_events')")}
        self.assertTrue({"event_id", "session_id", "user_id", "client", "at", "detail_json"} <= cols)

    def test_duplicate_event_ids_are_ignored(self) -> None:
        e = make_event(event_id="e1", kind="first_frame", value_ms=1800)
        self.assertEqual(record_play_events(self.db, [e, e]), 1)
        self.assertEqual(record_play_events(self.db, [e]), 0)

    def test_summary_percentiles_per_client(self) -> None:
        record_play_events(
            self.db,
            [make_event(client="web", kind="first_frame", value_ms=v) for v in (1000, 2000, 3000, 4000)],
        )
        s = play_summary(self.db, 0, 2e9)
        self.assertEqual(s.clients["web"].ttff_p50_ms, 2500)
        self.assertEqual(s.clients["web"].ttff_p95_ms, 3850)

    def test_seek_percentiles_and_missing_data(self) -> None:
        record_play_events(
            self.db,
            [make_event(client="mac", kind="seek", value_ms=v) for v in (100, 300)],
        )
        c = play_summary(self.db, 0, 2e9).clients["mac"]
        self.assertEqual(c.seek_p50_ms, 200)
        self.assertIsNone(c.ttff_p50_ms)

    def test_plex_share_counts_sessions_not_events(self) -> None:
        events = []
        for i in range(3):
            events.append(make_event(session_id=f"s{i}", kind="open", path="engine"))
            events.append(make_event(session_id=f"s{i}", kind="stall", value_ms=500))
        for _ in range(5):
            events.append(make_event(session_id="s9", kind="open", path="plex"))
            events.append(make_event(session_id="s9", kind="stall", value_ms=500))
        record_play_events(self.db, events)
        c = play_summary(self.db, 0, 2e9).clients["web"]
        self.assertEqual(c.plays, 4)
        self.assertEqual(c.plex_share, 0.25)

    def test_stalls_per_hour_uses_played_time(self) -> None:
        record_play_events(
            self.db,
            [
                make_event(session_id="a", kind="open"),
                make_event(session_id="a", kind="stall", value_ms=400),
                make_event(session_id="a", kind="stall", value_ms=400),
                make_event(session_id="a", kind="stop", detail={"played_ms": 3_600_000}),
            ],
        )
        self.assertEqual(play_summary(self.db, 0, 2e9).clients["web"].stalls_per_hour, 2.0)

    def test_wrong_start_count(self) -> None:
        record_play_events(
            self.db,
            [
                make_event(kind="error", detail={"wrong_start": True}),
                make_event(kind="error", detail={"reason": "other"}),
            ],
        )
        self.assertEqual(play_summary(self.db, 0, 2e9).clients["web"].wrong_start_count, 1)

    def test_server_open_plus_apple_first_frame_counts_for_apple(self) -> None:
        record_play_events(
            self.db,
            [
                make_event(session_id="s1", client="server", kind="open", path="engine"),
                make_event(session_id="s1", client="appletv", kind="first_frame", value_ms=900),
                make_event(session_id="s1", client="server", kind="stop", detail={"played_ms": 60_000}),
            ],
        )
        clients = play_summary(self.db, 0, 2e9).clients
        self.assertEqual(clients["appletv"].plays, 1)
        self.assertNotIn("web", clients)
        self.assertNotIn("server", clients)

    def test_server_only_play_is_unknown(self) -> None:
        record_play_events(self.db, [make_event(session_id="s2", client="server", kind="open")])
        clients = play_summary(self.db, 0, 2e9).clients
        self.assertEqual(clients["unknown"].plays, 1)

    def test_server_fallback_only_play_adds_no_empty_client(self) -> None:
        record_play_events(
            self.db,
            [make_event(session_id="s3", client="server", kind="fallback", detail={"reason": "other"})],
        )
        self.assertEqual(play_summary(self.db, 0, 2e9).clients, {})

    def test_fallback_reason_codes_come_from_the_vocabulary(self) -> None:
        from projectionist.engine.captions import CAPTION_FALLBACK_REASON, CAPTION_PENDING_REASON
        from projectionist.engine.session import OPT_IN_REASON
        from projectionist.engine.source import plex_lookup_reason
        from projectionist.playback_log.events import FALLBACK_REASONS, fallback_reason_code

        for sentence, code in (
            (OPT_IN_REASON, "not_opted_in"),
            (CAPTION_FALLBACK_REASON, "captions_not_ready"),
            (CAPTION_PENDING_REASON, "captions_not_ready"),
            ("No video stream to play", "no_video"),
            ("p cannot take an fMP4 remux of this MKV", "container_unsupported"),
            ("ffmpeg is not available, so this title stays on the Plex path", "ffmpeg_unavailable"),
            ("No path mapping for this file", "no_path_mapping"),
            (plex_lookup_reason(RuntimeError("boom")), "plex_no_file"),
            (plex_lookup_reason(TimeoutError("timed out")), "plex_timeout"),
            ("something unforeseen", "other"),
        ):
            self.assertEqual(fallback_reason_code(sentence), code)
            self.assertIn(code, FALLBACK_REASONS)

    def test_top_fallback_titles(self) -> None:
        events = [make_event(kind="fallback", rating_key="rk-a", detail={"reason": "codec"}) for _ in range(3)]
        events.append(make_event(kind="fallback", rating_key="rk-a", detail={"reason": "slow"}))
        events.append(make_event(kind="fallback", rating_key="rk-b", detail={"reason": "slow"}))
        record_play_events(self.db, events)
        top = play_summary(self.db, 0, 2e9).top_fallback_titles
        self.assertEqual(top[0], ("rk-a", 4, "codec"))
        self.assertEqual(top[1], ("rk-b", 1, "slow"))

    def test_late_event_keeps_its_own_time(self) -> None:
        record_play_events(self.db, [make_event(event_id="late", kind="first_frame", value_ms=900, at=500.0)])
        inside = play_summary(self.db, 400, 600)
        outside = play_summary(self.db, 1_000, 2_000)
        self.assertIn("web", inside.clients)
        self.assertNotIn("web", outside.clients)

    def test_prune_removes_rows_older_than_retention(self) -> None:
        now = 1_000_000_000.0
        old = now - (RETENTION_DAYS + 1) * 86400
        fresh = now - 86400
        record_play_events(
            self.db, [make_event(event_id="old", at=old), make_event(event_id="new", at=fresh)]
        )
        self.assertEqual(prune_play_events(self.db, now), 1)
        with self.db.connect() as conn:
            ids = [r[0] for r in conn.execute("SELECT event_id FROM play_events")]
        self.assertEqual(ids, ["new"])


if __name__ == "__main__":
    unittest.main()
