"""Play on the curator's cards: who gets a title's play ID in a chat reply."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from projectionist.config_store import Settings
from projectionist.web.chat_privacy import messages_for
from tests import test_member_play_id as base

CARDS = [
    {"media_type": "movie", "title": "Film family", "tmdb_id": 100, "content_rating": "PG", "in_library": True},
    {"media_type": "movie", "title": "Film adult", "tmdb_id": 101, "content_rating": "R", "in_library": True},
    {"media_type": "show", "title": "Show family", "tmdb_id": 200, "content_rating": "PG", "in_library": True},
    {"media_type": "movie", "title": "Not here", "tmdb_id": 100, "content_rating": "PG", "in_library": False},
]
ALL = {"film-family", "film-adult", "show-family"}


class ChatPlayKeyTests(base.PlayIdApiTests):
    def setUp(self) -> None:
        super().setUp()
        import projectionist.web.app as app_mod

        self.db = app_mod._db()
        with self.db.connect() as conn:
            conn.execute("UPDATE library_items SET year = 1999 WHERE rating_key = 'film-adult'")

    def blocks(self) -> list[dict]:
        return [{"type": "text", "content": "Try these."}, {"type": "title_cards", "items": [dict(c) for c in CARDS]}]

    def thread(self, user_id: str, blocks: list[dict] | None = None) -> str:
        sid = f"s-{user_id}"
        self.db.ensure_chat_session(sid, "general", user_id=user_id)
        self.db.save_chat_message(sid, uuid.uuid4().hex, "assistant", blocks or self.blocks(), lens_id="general")
        return sid

    def reopened(self, user_id: str, blocks: list[dict] | None = None) -> list[dict]:
        sid = self.thread(user_id, blocks)
        with patch("projectionist.agent.title_links.title_lookup", return_value=lambda *a, **k: None):
            response = self.client(user_id).get(f"/api/chat/threads/{sid}/messages")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["messages"]

    def test_an_old_chat_reopened(self) -> None:
        self.assertEqual(base.keys_in(self.reopened("own")), ALL)
        self.assertEqual(base.keys_in(self.reopened("adult")), ALL)
        self.assertEqual(base.keys_in(self.reopened("kid")), {"film-family", "show-family"})

    def test_a_guest_gets_none(self) -> None:
        saved = self.blocks()
        saved[1]["items"][0]["rating_key"] = "film-family"
        settings = Settings()
        settings.features.multi_user_enabled = True
        out = messages_for([{"blocks": saved}], db=self.db, settings=settings,
                           user=SimpleNamespace(id="visitor", role="guest", is_youth=False))
        self.assertEqual(base.keys_in(out), set())

    def test_the_saved_reply_holds_no_key(self) -> None:
        self.reopened("adult")
        with self.db.connect() as conn:
            saved = conn.execute("SELECT blocks_json FROM chat_messages").fetchall()
        self.assertNotIn("rating_key", "".join(str(row[0]) for row in saved))

    def test_a_locked_card_can_be_asked_for_and_a_grant_opens_it(self) -> None:
        locked = {"title": "Film adult", "year": 1999, "content_rating": "R", "media_type": "movie",
                  "locked": True, "youth_ask": True, "above_limit_label": "above your limit (PG-13)"}
        blocks = [{"type": "title_cards", "items": [locked]}]
        with patch("projectionist.youth.grants.above_limit_locked", return_value=True):
            messages = self.reopened("kid", blocks)
        item = messages[0]["blocks"][0]["items"][0]
        self.assertTrue(item["locked"])
        self.assertEqual(item["rating_key"], "film-adult")
        with patch("projectionist.youth.grants.grant_allows", return_value=True):
            self.assertEqual(base.keys_in(self.reopened("kid")), ALL)

    def test_a_new_answer_streamed_or_whole(self) -> None:
        for user_id, expected in (("own", ALL), ("adult", ALL), ("kid", {"film-family", "show-family"})):
            message = {"id": "a1", "role": "assistant", "blocks": self.blocks()}

            async def stream(*_args, **_kwargs):
                yield json.dumps({"type": "done", "message": message}) + "\n"

            with self.subTest(user=user_id), \
                 patch("projectionist.web.chat_routes.stream_agent", stream), \
                 patch("projectionist.web.chat_routes.validate_llm_settings", return_value=None), \
                 patch("projectionist.web.chat_routes.CuratorAgent") as agent:
                agent.return_value.run = AsyncMock(return_value={"session_id": "n", "message": dict(message)})
                client = self.client(user_id)
                headers = {"Origin": "http://testserver"}
                whole = client.post("/api/chat", json={"message": "hi"}, headers=headers)
                self.assertEqual(whole.status_code, 200, whole.text)
                self.assertEqual(base.keys_in(whole.json()), expected)
                streamed = client.post("/api/chat/stream", json={"message": "hi"}, headers=headers)
                done = next(line for line in streamed.text.splitlines() if line.startswith("data:"))
                self.assertEqual(base.keys_in(json.loads(done[5:])), expected)


# Only this file's tests: the shared base already runs in its own file.
for _name in [n for n in dir(base.PlayIdApiTests) if n.startswith("test_")]:
    setattr(ChatPlayKeyTests, _name, None)
