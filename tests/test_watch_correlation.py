"""Focused Phase 3 session/completion correlation tests."""

from __future__ import annotations

import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from projectionist.library.db import Database
from projectionist.watch_tracker.correlate import (
    correlate_after_ingest,
    rebuild_watch_derivations,
)
from projectionist.watch_tracker.models import WatchEventInput
from projectionist.watch_tracker import store
from projectionist.watch_tracker.store import ingest_watch_events


class WatchCorrelationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        self.db.upsert_plex_user(
            user_id="user-a",
            display_name="Ada",
            email=None,
            plex_user_id="4242",
            role="owner",
        )
        self.db.upsert_plex_user(
            user_id="user-b",
            display_name="Bea",
            email=None,
            plex_user_id="9999",
            role="member",
        )

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _event(
        self,
        event_id: str,
        *,
        at: int,
        progress: int | None,
        kind: str = "session_progress",
        title: str = "movie-1",
        user_key: str = "4242",
        client: str | None = "living-room",
        media_type: str = "movie",
        parent: str | None = None,
        terminal: bool = False,
        manual: bool = False,
        source: str = "plex_session",
    ) -> WatchEventInput:
        return WatchEventInput(
            source=source,
            source_event_id=event_id,
            source_event_kind=kind,
            server_machine_id="server-1",
            source_user_key=user_key,
            rating_key=title,
            parent_rating_key=parent,
            media_type=media_type,  # type: ignore[arg-type]
            occurred_at_ms=at,
            client_key=client,
            progress_ms=progress,
            duration_ms=6_000_000,
            terminal=terminal,
            manual=manual,
        )

    def test_ingest_materializes_pause_resume_threshold_crossing(self) -> None:
        start = 1_700_000_000_000
        result = ingest_watch_events(
            self.db,
            [
                self._event("a", at=start, progress=300_000),
                self._event("b", at=start + 900_000, progress=2_000_000, kind="session_pause"),
                self._event("c", at=start + 2_000_000, progress=4_000_000),
                self._event(
                    "d",
                    at=start + 3_500_000,
                    progress=5_500_000,
                    kind="session_stop",
                    terminal=True,
                ),
            ],
        )

        self.assertEqual(result.inserted, 4)
        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["logical_viewings"], 1)
        self.assertEqual(summary["tracked_completions"], 1)
        self.assertEqual(summary["sittings_observed"], 4)
        self.assertEqual(summary["completion_confidence"]["certain"], 1)

    def test_reconnect_scrobbles_link_duplicate_evidence(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event(
                    "scrobble-1",
                    at=start,
                    progress=None,
                    kind="plex_scrobble",
                    terminal=True,
                    source="plex_webhook",
                ),
                self._event(
                    "scrobble-2",
                    at=start + 60_000,
                    progress=None,
                    kind="history_played",
                    terminal=True,
                    source="plex_history",
                ),
            ],
        )

        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT duplicate_of_event_id FROM watch_events ORDER BY occurred_at_ms"
            ).fetchall()
        self.assertIsNone(rows[0]["duplicate_of_event_id"])
        self.assertIsNotNone(rows[1]["duplicate_of_event_id"])
        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["tracked_completions"], 1)
        self.assertEqual(summary["completion_confidence"]["plex_event_only"], 1)

    def test_exact_fingerprint_ignores_provider_event_id(self) -> None:
        start = 1_700_000_000_000
        first = self._event(
            "provider-a",
            at=start,
            progress=None,
            kind="history_played",
            terminal=True,
            source="plex_history",
        )
        second = self._event(
            "provider-b",
            at=start,
            progress=None,
            kind="history_played",
            terminal=True,
            source="plex_history",
        )

        result = ingest_watch_events(self.db, [first, second])

        self.assertEqual(result.inserted, 1)
        self.assertEqual(result.deduped, 1)

    def test_clear_restart_allows_next_day_rewatch(self) -> None:
        start = 1_700_000_000_000
        day = 24 * 60 * 60 * 1000
        ingest_watch_events(
            self.db,
            [
                self._event("first-low", at=start, progress=200_000),
                self._event(
                    "first-done",
                    at=start + 3_000_000,
                    progress=5_500_000,
                    kind="session_stop",
                    terminal=True,
                ),
                self._event("second-low", at=start + day, progress=100_000),
                self._event(
                    "second-done",
                    at=start + day + 3_000_000,
                    progress=5_600_000,
                    kind="session_stop",
                    terminal=True,
                ),
            ],
        )

        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["logical_viewings"], 2)
        self.assertEqual(summary["tracked_completions"], 2)
        self.assertEqual(summary["completion_confidence"]["certain"], 2)

    def test_manual_unscrobble_supersedes_manual_only_completion(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event(
                    "mark",
                    at=start,
                    progress=None,
                    kind="manual_scrobble",
                    terminal=True,
                    manual=True,
                    client=None,
                    source="manual",
                ),
                self._event(
                    "unmark",
                    at=start + 1_000,
                    progress=None,
                    kind="manual_unscrobble",
                    manual=True,
                    client=None,
                    source="manual",
                ),
            ],
        )

        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["tracked_completions"], 0)

    def test_manual_scrobble_never_exceeds_plex_event_only_confidence(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event("progress", at=start, progress=4_000_000),
                self._event(
                    "mark",
                    at=start + 1_000,
                    progress=None,
                    kind="manual_scrobble",
                    terminal=True,
                    manual=True,
                    source="manual",
                ),
            ],
        )

        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["tracked_completions"], 1)
        self.assertEqual(summary["completion_confidence"]["plex_event_only"], 1)
        self.assertEqual(summary["completion_confidence"]["likely"], 0)

    def test_history_completion_linked_to_progress_is_likely(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event("progress", at=start, progress=4_500_000),
                self._event(
                    "history",
                    at=start + 1_000,
                    progress=None,
                    kind="history_played",
                    terminal=True,
                    source="plex_history",
                ),
            ],
        )

        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["tracked_completions"], 1)
        self.assertEqual(summary["completion_confidence"]["likely"], 1)

    def test_implausible_terminal_recompletion_without_restart_is_suppressed(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event(
                    "played-1",
                    at=start,
                    progress=None,
                    kind="history_played",
                    terminal=True,
                    source="plex_history",
                ),
                self._event(
                    "played-2",
                    at=start + 5 * 60 * 60 * 1000,
                    progress=None,
                    kind="history_played",
                    terminal=True,
                    source="plex_history",
                ),
            ],
        )

        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["logical_viewings"], 2)
        self.assertEqual(summary["tracked_completions"], 1)

    def test_client_handoff_merges_only_within_thirty_minutes(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event("a", at=start, progress=100_000, client="tv"),
                self._event("b", at=start + 20 * 60_000, progress=1_000_000, client="tablet"),
                self._event("c", at=start + 60 * 60_000, progress=2_000_000, client="browser"),
            ],
        )

        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["logical_viewings"], 2)

    def test_episode_units_roll_up_to_show_without_cross_user_leakage(self) -> None:
        start = 1_700_000_000_000
        events = [
            self._event(
                "a-low",
                at=start,
                progress=100_000,
                title="episode-1",
                media_type="episode",
                parent="show-1",
            ),
            self._event(
                "a-done",
                at=start + 2_000_000,
                progress=5_500_000,
                kind="session_stop",
                title="episode-1",
                media_type="episode",
                parent="show-1",
                terminal=True,
            ),
            self._event(
                "b-played",
                at=start + 3_000_000,
                progress=None,
                kind="history_played",
                title="episode-2",
                user_key="9999",
                media_type="episode",
                parent="show-1",
                terminal=True,
                source="plex_history",
            ),
        ]
        ingest_watch_events(self.db, events)

        show_a = store.list_user_show_watch_summary(self.db, user_id="user-a", rating_key="show-1")
        show_b = store.list_user_show_watch_summary(self.db, user_id="user-b", rating_key="show-1")
        self.assertEqual(show_a["unique_episodes_completed"], 1)
        self.assertEqual(show_a["total_episode_completions"], 1)
        self.assertEqual(show_b["unique_episodes_completed"], 1)
        self.assertEqual(show_b["total_episode_completions"], 1)

    def test_rebuild_is_stable(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event("a", at=start, progress=100_000),
                self._event(
                    "b",
                    at=start + 2_000_000,
                    progress=5_500_000,
                    kind="session_stop",
                    terminal=True,
                ),
            ],
        )
        with self.db.connect() as conn:
            before = [
                tuple(row)
                for row in conn.execute(
                    "SELECT id, rating_key, started_at_ms, ended_at_ms FROM watch_sessions"
                ).fetchall()
            ]
        rebuild_watch_derivations(self.db, user_id="user-a")
        with self.db.connect() as conn:
            after = [
                tuple(row)
                for row in conn.execute(
                    "SELECT id, rating_key, started_at_ms, ended_at_ms FROM watch_sessions"
                ).fetchall()
            ]
        self.assertEqual(after, before)

    def test_a_second_rebuild_skips_the_write_when_nothing_changed(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event("one", at=start, progress=1_000, kind="session_progress"),
                self._event("two", at=start + 30_000, progress=5_000, kind="session_stop", terminal=True),
            ],
        )
        first = rebuild_watch_derivations(self.db, user_id="user-a")
        before = self.db.write_queue_stats()["jobs_done"]
        second = rebuild_watch_derivations(self.db, user_id="user-a")
        after = self.db.write_queue_stats()["jobs_done"]
        self.assertTrue(second.get("skipped"))
        self.assertEqual(second["sessions"], first["sessions"])
        self.assertEqual(after, before)

    def _watch_session_deletes(self) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS session_deletes (rating_key TEXT NOT NULL, started_at_ms INTEGER NOT NULL)"
            )
            conn.execute("DELETE FROM session_deletes")
            conn.execute("DROP TRIGGER IF EXISTS watch_sessions_deleted")
            conn.execute(
                """
                CREATE TRIGGER watch_sessions_deleted
                AFTER DELETE ON watch_sessions
                BEGIN
                    INSERT INTO session_deletes (rating_key, started_at_ms)
                    VALUES (OLD.rating_key, OLD.started_at_ms);
                END
                """
            )

    def _deleted_sessions(self, rating_key: str | None = None) -> int:
        with self.db.connect() as conn:
            if rating_key is None:
                row = conn.execute("SELECT COUNT(*) AS n FROM session_deletes").fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM session_deletes WHERE rating_key = ?",
                    (rating_key,),
                ).fetchone()
        return int(row["n"] if row else 0)

    def test_ingest_rewrites_only_the_title_that_moved(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [
                self._event("keep-a", at=start, progress=100_000, title="movie-keep"),
                self._event(
                    "keep-b",
                    at=start + 2_000_000,
                    progress=5_500_000,
                    kind="session_stop",
                    title="movie-keep",
                    terminal=True,
                ),
            ],
        )
        self._watch_session_deletes()
        ingest_watch_events(
            self.db,
            [
                self._event("new-a", at=start + 10_000, progress=200_000, title="movie-new"),
                self._event(
                    "new-b",
                    at=start + 2_010_000,
                    progress=5_400_000,
                    kind="session_stop",
                    title="movie-new",
                    terminal=True,
                ),
            ],
        )
        self.assertEqual(self._deleted_sessions("movie-keep"), 0)
        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-new")
        self.assertEqual(summary["logical_viewings"], 1)
        self.assertEqual(summary["tracked_completions"], 1)

    def test_a_later_sitting_leaves_the_earlier_session_in_place(self) -> None:
        start = 1_700_000_000_000
        day = 24 * 60 * 60 * 1000
        ingest_watch_events(
            self.db,
            [
                self._event("first-low", at=start, progress=200_000),
                self._event(
                    "first-done",
                    at=start + 3_000_000,
                    progress=5_500_000,
                    kind="session_stop",
                    terminal=True,
                ),
                self._event("second-low", at=start + day, progress=100_000),
            ],
        )
        self._watch_session_deletes()
        ingest_watch_events(
            self.db,
            [
                self._event(
                    "second-done",
                    at=start + day + 3_000_000,
                    progress=5_600_000,
                    kind="session_stop",
                    terminal=True,
                ),
            ],
        )
        with self.db.connect() as conn:
            first_deleted = conn.execute(
                """
                SELECT COUNT(*) AS n FROM session_deletes
                WHERE rating_key = 'movie-1' AND started_at_ms = ?
                """,
                (start,),
            ).fetchone()
        self.assertEqual(int(first_deleted["n"]), 0)
        summary = store.list_user_watch_summary(self.db, user_id="user-a", rating_key="movie-1")
        self.assertEqual(summary["logical_viewings"], 2)
        self.assertEqual(summary["tracked_completions"], 2)

    def test_a_late_event_rebuilds_the_sittings_it_can_join(self) -> None:
        start = 1_700_000_000_000
        hour = 60 * 60 * 1000
        ingest_watch_events(
            self.db,
            [
                self._event("keep", at=start, progress=100_000, title="movie-keep"),
                self._event("early", at=start, progress=400_000),
                self._event("late-sitting", at=start + 6 * hour, progress=2_000_000),
            ],
        )
        self._watch_session_deletes()
        ingest_watch_events(
            self.db,
            [self._event("bridge", at=start + 3 * hour, progress=1_200_000)],
        )
        self.assertEqual(self._deleted_sessions("movie-keep"), 0)
        with self.db.connect() as conn:
            incremental = [
                tuple(row)
                for row in conn.execute(
                    """
                    SELECT started_at_ms, ended_at_ms, event_count
                    FROM watch_sessions
                    WHERE rating_key = 'movie-1'
                    ORDER BY started_at_ms
                    """
                ).fetchall()
            ]
        rebuild_watch_derivations(self.db, user_id="user-a")
        with self.db.connect() as conn:
            repaired = [
                tuple(row)
                for row in conn.execute(
                    """
                    SELECT started_at_ms, ended_at_ms, event_count
                    FROM watch_sessions
                    WHERE rating_key = 'movie-1'
                    ORDER BY started_at_ms
                    """
                ).fetchall()
            ]
        self.assertEqual(incremental, repaired)
        self.assertEqual(len(incremental), 1)
        self.assertEqual(incremental[0][2], 3)

    def test_rebuild_reads_only_the_columns_correlation_uses(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [self._event("one", at=start, progress=1_000)],
            correlate=False,
        )
        seen: list[str] = []
        real_connect = self.db.connect

        @contextmanager
        def tracing_connect(*args, **kwargs):
            with real_connect(*args, **kwargs) as conn:
                conn.set_trace_callback(seen.append)
                try:
                    yield conn
                finally:
                    conn.set_trace_callback(None)

        self.db.connect = tracing_connect  # type: ignore[method-assign]
        try:
            rebuild_watch_derivations(self.db, user_id="user-a")
        finally:
            self.db.connect = real_connect  # type: ignore[method-assign]
        selects = [
            sql
            for sql in seen
            if "FROM watch_events" in sql and sql.lstrip().upper().startswith("SELECT")
        ]
        self.assertTrue(selects)
        for sql in selects:
            compact = " ".join(sql.split()).upper()
            self.assertNotIn("SELECT *", compact)
            self.assertNotIn("PAYLOAD_HASH", compact)

    def test_a_user_rebuild_writes_in_more_than_one_batch(self) -> None:
        start = 1_700_000_000_000
        events = []
        for index in range(3):
            events.append(
                self._event(
                    f"t{index}",
                    at=start + index * 1_000,
                    progress=1_000,
                    title=f"movie-{index}",
                )
            )
        ingest_watch_events(self.db, events, correlate=False)
        before = self.db.write_queue_stats()["jobs_done"]
        rebuild_watch_derivations(self.db, user_id="user-a")
        after = self.db.write_queue_stats()["jobs_done"]
        self.assertGreater(after - before, 2)

    def test_an_unscoped_correlate_does_not_rebuild_the_ledger(self) -> None:
        start = 1_700_000_000_000
        ingest_watch_events(
            self.db,
            [self._event("one", at=start, progress=1_000)],
            correlate=False,
        )
        correlate_after_ingest(self.db)
        with self.db.connect() as conn:
            sessions = conn.execute("SELECT COUNT(*) AS n FROM watch_sessions").fetchone()
        self.assertEqual(int(sessions["n"]), 0)

    def test_rebuilding_one_title_matches_a_full_rebuild(self) -> None:
        """Events arriving in any order must leave the same history as a full rebuild."""
        import random

        hour = 60 * 60 * 1000

        def ledger() -> tuple[list[tuple], list[tuple], list[tuple]]:
            with self.db.connect() as conn:
                return tuple(  # type: ignore[return-value]
                    [tuple(row) for row in conn.execute(sql).fetchall()]
                    for sql in (
                        "SELECT id, user_id, rating_key, started_at_ms, ended_at_ms, event_count"
                        " FROM watch_sessions ORDER BY id",
                        "SELECT id, session_id, completed_at_ms, confidence FROM watch_completions ORDER BY id",
                        "SELECT session_id, event_id, ordinal FROM watch_session_events"
                        " ORDER BY session_id, ordinal",
                    )
                )

        for seed in range(25):
            rng = random.Random(seed)
            title = f"movie-{seed}"
            events = []
            at = 1_700_000_000_000
            for number in range(rng.randint(4, 14)):
                at += rng.choice([30_000, 10 * 60_000, 45 * 60_000, 2 * hour, 5 * hour, 7 * hour])
                kind = rng.choice(["session_progress", "session_progress", "history_played", "plex_scrobble"])
                progress = None if kind != "session_progress" else rng.randint(0, 6_000_000)
                events.append(
                    self._event(
                        f"{seed}-{number}",
                        at=at,
                        progress=progress,
                        kind=kind,
                        title=title,
                        user_key=rng.choice(["4242", "4242", "unmapped"]),
                        client=rng.choice(["living-room", "phone"]),
                    )
                )
            if seed % 2:
                rng.shuffle(events)
            while events:
                size = rng.randint(1, 3)
                ingest_watch_events(self.db, events[:size])
                events = events[size:]
            stepwise = ledger()
            rebuild_watch_derivations(self.db)
            self.assertEqual(stepwise, ledger(), f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
