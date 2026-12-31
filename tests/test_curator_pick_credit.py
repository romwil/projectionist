"""A Play that began with a curator's pick is credited to that pick, and only that one."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from projectionist.curator_ledger import picks
from projectionist.library.db import Database
from projectionist.telemetry.attribution import record_play
from projectionist.web.auth import get_current_user_dep
from projectionist.web.curator_ledger_routes import register_curator_ledger_routes
from projectionist.web.rate_limit import clear_rate_limits

SETTINGS = SimpleNamespace(features=SimpleNamespace(multi_user_enabled=True))


class PickCreditTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limits()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Database(Path(self._tmp.name) / "test.db")
        for user in ("local-alex", "local-sam"):
            self.db.create_local_user(user_id=user, display_name=user, password_hash="x", role="member")
            self.db.ensure_chat_session(f"s-{user}", "general", user_id=user)
            picks.record_shown(
                self.db, user_id=user, session_id=f"s-{user}", message_id=f"m-{user}", surface="chat",
                blocks=[{"type": "title_cards", "items": [
                    {"rating_key": "rk-film", "title": "Film", "media_type": "movie"},
                    {"rating_key": "rk-show", "title": "Show", "media_type": "show"},
                ]}],
            )
        now = time.time()
        with self.db.connect() as conn:
            show = conn.execute(
                "INSERT INTO library_items (rating_key, media_type, title, updated_at) VALUES ('rk-show', 'show', 'Show', ?)",
                (now,),
            ).lastrowid
            conn.execute("INSERT INTO library_episodes (show_item_id, rating_key) VALUES (?, 'rk-ep')", (show,))
        app = FastAPI()
        register_curator_ledger_routes(app, db_factory=lambda: self.db, settings_factory=lambda: SETTINGS)
        app.dependency_overrides[get_current_user_dep] = lambda: SimpleNamespace(id="local-alex", role="member")
        self.client = TestClient(app)

    def play(self, rating_key: str, rec: str) -> dict:
        record_play(lambda: self.db, lambda: SETTINGS, rating_key=rating_key, rec=rec, user_id="local-alex")
        for thread in threading.enumerate():  # the play is written in the background
            if thread.name.startswith("telemetry-"):
                thread.join(5)
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM system_telemetry_stream WHERE event_class = 'play_start' ORDER BY id DESC"
            ).fetchone()
        return json.loads(row[0])

    def marked(self, column: str) -> list:
        with self.db.connect() as conn:
            return [
                (r["message_id"], r["rating_key"])
                for r in conn.execute(f"SELECT * FROM curator_picks WHERE {column} IS NOT NULL")
            ]

    def test_verified_play_marks_the_pick(self) -> None:
        self.assertEqual(self.play("rk-film", "chat:m-local-alex")["rec_source"], "chat")
        self.assertEqual(self.marked("played_at"), [("m-local-alex", "rk-film")])

    def test_an_episode_counts_for_the_show_that_was_picked(self) -> None:
        self.assertEqual(self.play("rk-ep", "chat:m-local-alex")["rec_source"], "chat")
        self.assertEqual(self.marked("played_at"), [("m-local-alex", "rk-show")])

    def test_false_claim_marks_nothing(self) -> None:
        for key, rec in (("rk-film", "chat:m-local-sam"), ("rk-other", "chat:m-local-alex"), ("rk-film", "chat:none")):
            self.assertIsNone(self.play(key, rec)["rec_source"])
        self.assertEqual(self.marked("played_at"), [])

    def test_opened_marks_only_the_callers_own_pick(self) -> None:
        def opened(rec: str):
            return self.client.post("/api/curator/picks/opened", json={"rec": rec, "rating_key": "rk-film"})

        self.assertEqual(opened("chat:m-local-sam").json(), {"ok": True})
        self.assertEqual(self.marked("opened_at"), [])
        self.assertEqual(opened("chat:m-local-alex").json(), {"ok": True})
        self.assertEqual(self.marked("opened_at"), [("m-local-alex", "rk-film")])


if __name__ == "__main__":
    unittest.main()
