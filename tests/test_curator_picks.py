"""The pick ledger: every title an answer showed, and what became of it."""

from __future__ import annotations

import tempfile
import time
import unittest
import uuid
from pathlib import Path

from projectionist.config_store import Settings
from projectionist.curator_ledger import picks
from projectionist.library.db import Database
from projectionist.models.schemas import TitleCard

DAY = 86400.0
HOUR = 3600.0


def cards(*keys: str | None) -> list[dict]:
    return [
        {"type": "text", "content": "Here."},
        {
            "type": "title_cards",
            "items": [
                {"rating_key": k, "media_type": "movie", "tmdb_id": i + 1, "title": f"T{i}",
                 "recommendation_reason": "slow and rainy"}
                for i, k in enumerate(keys)
            ],
        },
    ]


class LedgerFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")
        for name in ("alex", "sam"):
            self.db.create_local_user(
                user_id=f"local-{name}", display_name=name, password_hash="x", role="member"
            )
        self.now = time.time()

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def show(self, *keys: str | None, user: str | None = "local-alex", at: float | None = None,
             session: str | None = None) -> str:
        session = session or uuid.uuid4().hex
        message = uuid.uuid4().hex
        blocks = cards(*keys)
        self.db.ensure_chat_session(session, "general", user_id=user)
        self.db.save_chat_message(session, message, "assistant", blocks)
        picks.record_shown(self.db, user_id=user, session_id=session, message_id=message,
                           surface="chat", blocks=blocks)
        if at is not None:
            with self.db.connect() as conn:
                conn.execute("UPDATE curator_picks SET shown_at = ? WHERE message_id = ?", (at, message))
        return message

    def watch(self, key: str, *, start: float, end: float | None = None, user: str = "local-alex",
              parent: str | None = None, finished: bool = True) -> None:
        event, session = uuid.uuid4().hex, uuid.uuid4().hex
        kind = "episode" if parent else "movie"
        end = end or start + HOUR
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO watch_events (id, source, source_event_kind, server_machine_id, source_user_key,
                   user_id, rating_key, parent_rating_key, media_type, occurred_at_ms, payload_hash, ingested_at)
                   VALUES (?, 'plex_history', 'history', 'srv', 'a', ?, ?, ?, ?, ?, ?, ?)""",
                (event, user, key, parent, kind, int(start * 1000), event, end))
            conn.execute(
                """INSERT INTO watch_sessions (id, user_id, source_user_key, rating_key, parent_rating_key,
                   media_type, started_at_ms, first_event_id, last_event_id, algorithm_version, created_at,
                   updated_at) VALUES (?, ?, 'a', ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                (session, user, key, parent, kind, int(start * 1000), event, event, end, end))
            if finished:
                conn.execute(
                    """INSERT INTO watch_completions (id, session_id, user_id, rating_key, parent_rating_key,
                       media_type, completed_at_ms, confidence, basis, evidence_event_id, algorithm_version,
                       created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'certain', 'x', ?, 1, ?)""",
                    (uuid.uuid4().hex, session, user, key, parent, kind, int(end * 1000), event, end))

    def rows(self) -> list[dict]:
        with self.db.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM curator_picks ORDER BY shown_at, position")]

    def kinds(self) -> list[str | None]:
        return [r["finish_kind"] for r in self.rows()]


class RecordShownTests(LedgerFixture):
    def test_shown_cards_become_rows_in_order(self) -> None:
        self.show("rk-1", None, "rk-2")
        got = [(r["position"], r["rating_key"], r["reason"], r["surface"]) for r in self.rows()]
        self.assertEqual(got, [(0, "rk-1", "slow and rainy", "chat"), (1, "rk-2", "slow and rainy", "chat")])

    def test_keys_come_from_the_servers_cards_when_the_answer_has_none(self) -> None:
        """The privacy filter takes play keys out of what is sent and saved."""
        shown = [{"type": "title_cards", "items": [
            {"media_type": "movie", "tmdb_id": 7, "title": "Same"},
            {"media_type": "show", "tmdb_id": 7, "title": "Same"},
            {"media_type": "movie", "tmdb_id": None, "title": "No Id", "year": 1950},
            {"media_type": "movie", "tmdb_id": 8, "title": "Locked", "locked": True},
        ]}]
        server = [
            TitleCard(media_type="show", tmdb_id=7, title="Same", rating_key="rk-show"),
            TitleCard(media_type="movie", tmdb_id=7, title="Same", rating_key="rk-film"),
            TitleCard(media_type="movie", title="No Id", year=1950, rating_key="rk-noid"),
            TitleCard(media_type="movie", tmdb_id=8, title="Locked", rating_key="rk-locked"),
            TitleCard(media_type="movie", tmdb_id=9, title="Filtered out", rating_key="rk-hidden"),
        ]
        self.db.ensure_chat_session("s", "general", user_id="local-alex")
        picks.record_shown(self.db, user_id="local-alex", session_id="s", message_id="m", surface="chat",
                           blocks=shown, cards=server)
        self.assertEqual([r["rating_key"] for r in self.rows()], ["rk-film", "rk-show", "rk-noid"])

    def test_recording_twice_adds_nothing(self) -> None:
        message = self.show("rk-1")
        again = picks.record_shown(self.db, user_id="local-alex", session_id=self.rows()[0]["session_id"],
                                   message_id=message, surface="chat", blocks=cards("rk-1"))
        self.assertEqual(again, 0)
        self.assertEqual(len(self.rows()), 1)

    def test_a_failed_write_never_reaches_the_answer(self) -> None:
        added = picks.record_shown(self.db, user_id=None, session_id="no-such-chat", message_id="m",
                                   surface="chat", blocks=cards("rk-1"))
        self.assertEqual(added, 0)

    def test_surface_comes_from_where_the_question_was_asked(self) -> None:
        self.assertEqual(picks.surface_for(None), "chat")
        self.assertEqual(picks.surface_for({"type": "title", "id": "1"}), "panel")
        self.assertEqual(picks.surface_for({"type": "title", "id": "1", "position_s": 0}), "player")


class MarkTests(LedgerFixture):
    def test_mark_keeps_the_first_time_and_ignores_unknown_picks(self) -> None:
        message = self.show("rk-1")
        self.assertTrue(picks.mark(self.db, message_id=message, rating_key="rk-1", event="opened", at=10))
        picks.mark(self.db, message_id=message, rating_key="rk-1", event="opened", at=20)
        self.assertEqual(self.rows()[0]["opened_at"], 10)
        self.assertFalse(picks.mark(self.db, message_id=message, rating_key="rk-9", event="opened"))


class MatchFinishesTests(LedgerFixture):
    def test_finish_after_verified_play(self) -> None:
        shown = self.now - 2 * DAY
        message = self.show("rk-1", at=shown)
        picks.mark(self.db, message_id=message, rating_key="rk-1", event="played", at=shown + 60)
        self.watch("rk-1", start=shown + 90)
        self.assertEqual(picks.match_finishes(self.db, now=self.now), {"verified": 1, "likely": 0})
        self.assertEqual(self.kinds(), ["verified"])

    def test_shown_then_watched_is_likely(self) -> None:
        self.show("rk-1", at=self.now - 20 * DAY)
        self.watch("rk-1", start=self.now - 17 * DAY)
        self.assertEqual(picks.match_finishes(self.db, now=self.now), {"verified": 0, "likely": 1})

    def test_eight_days_later_is_not_a_finish(self) -> None:
        self.show("rk-1", at=self.now - 20 * DAY)
        self.watch("rk-1", start=self.now - 12 * DAY)
        picks.match_finishes(self.db, now=self.now)
        self.assertEqual(self.kinds(), [None])

    def test_show_pick_counts_an_episode_finish(self) -> None:
        self.show("rk-show", at=self.now - 3 * DAY)
        self.watch("rk-e1", parent="rk-show", start=self.now - 2 * DAY)
        self.watch("rk-e2", parent="rk-show", start=self.now - 1 * DAY)
        self.assertEqual(picks.match_finishes(self.db, now=self.now), {"verified": 0, "likely": 1})

    def test_latest_pick_wins_and_stays_the_winner(self) -> None:
        self.show("rk-1", at=self.now - 3 * DAY)
        self.show("rk-1", at=self.now - 2 * DAY)
        self.watch("rk-1", start=self.now - DAY)
        picks.match_finishes(self.db, now=self.now)
        picks.match_finishes(self.db, now=self.now)
        self.assertEqual(self.kinds(), [None, "likely"])

    def test_already_started_is_not_credited(self) -> None:
        self.show("rk-1", at=self.now - 2 * DAY)
        self.watch("rk-1", start=self.now - 5 * DAY, finished=False)
        self.watch("rk-1", start=self.now - DAY)
        picks.match_finishes(self.db, now=self.now)
        self.assertEqual(self.kinds(), [None])

    def test_pick_that_started_it_is_credited_when_shown_again_mid_film(self) -> None:
        self.show("rk-1", at=self.now - 5 * DAY)
        self.watch("rk-1", start=self.now - 4 * DAY, finished=False)
        self.show("rk-1", at=self.now - 3 * DAY)
        self.watch("rk-1", start=self.now - 2 * DAY)
        picks.match_finishes(self.db, now=self.now)
        self.assertEqual(self.kinds(), ["likely", None])

    def test_other_members_watch_is_not_credited(self) -> None:
        self.show("rk-1", at=self.now - 2 * DAY)
        self.watch("rk-1", start=self.now - DAY, user="local-sam")
        picks.match_finishes(self.db, now=self.now)
        self.assertEqual(self.kinds(), [None])

    def test_without_a_member_only_a_pressed_play_counts(self) -> None:
        shown = self.now - 2 * DAY
        self.show("rk-1", user=None, at=shown)
        played = self.show("rk-2", user=None, at=shown)
        picks.mark(self.db, message_id=played, rating_key="rk-2", event="played", at=shown + 60)
        self.watch("rk-1", start=shown + 90)
        self.watch("rk-2", start=shown + 90)
        self.assertEqual(picks.match_finishes(self.db, now=self.now), {"verified": 1, "likely": 0})


class RightsTests(LedgerFixture):
    def test_erase_and_chat_delete_remove_picks(self) -> None:
        self.show("rk-1", session="s-one")
        self.show("rk-2", session="s-two")
        self.show("rk-3", user="local-sam")
        self.db.delete_chat_thread("s-one", user_id="local-alex")
        self.assertEqual([r["rating_key"] for r in self.rows()], ["rk-2", "rk-3"])
        self.db.purge_user_memory_and_chats("local-alex")
        self.assertEqual([r["rating_key"] for r in self.rows()], ["rk-3"])

    def test_old_picks_are_pruned(self) -> None:
        self.show("rk-1", at=self.now - 181 * DAY)
        self.show("rk-2", at=self.now - 179 * DAY)
        self.assertEqual(picks.prune(self.db, now=self.now), 1)
        self.assertEqual([r["rating_key"] for r in self.rows()], ["rk-2"])


class SwitchTests(unittest.TestCase):
    def test_on_by_default(self) -> None:
        self.assertTrue(Settings().features.curator_ledger)
