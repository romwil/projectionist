"""Chat full-page contract tests: thread isolation, rename, action results, Youth scrub."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.agent.curator import _append_action_result_blocks, _finalize_chat_blocks
from projectionist.agent.tools.registry import ToolRegistry
from projectionist.config_store import Settings
from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from projectionist.youth.scrub import scrub_youth_chat_blocks
from tests.totp_login import finish_sign_in_code


class ChatFullContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._env_backup = {
            key: os.environ.get(key)
            for key in (
                "DATA_DIR",
                "PROJECTIONIST_SKIP_DOTENV",
                "LLM_PROVIDER",
                "PROJECTIONIST_SESSION_SECRET",
                "PROJECTIONIST_SETUP_STATE",
            )
        }
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-chat-full-contract-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()

        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {
                        "multi_user_enabled": True,
                        "agent_may_mutate_personal_data": True,
                    },
                    "auth": {
                        "mode": "local",
                        "local_login_enabled": True,
                        "plex_login_enabled": False,
                    },
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app = app_mod.app
        self.db = jobs.get_job_manager().db

        password = _hash_password("correct-horse-battery")
        self.db.create_local_user(
            user_id="chat-owner",
            display_name="Owner Account",
            password_hash=password,
            role="owner",
            email="owner@example.test",
        )
        self.db.create_local_user(
            user_id="chat-member-a",
            display_name="Member Alpha",
            password_hash=password,
            role="member",
            email="alpha@example.test",
        )
        self.db.create_local_user(
            user_id="chat-member-b",
            display_name="Member Beta",
            password_hash=password,
            role="member",
            email="beta@example.test",
        )
        self.db.create_local_user(
            user_id="chat-youth",
            display_name="Youth Reader",
            password_hash=password,
            role="member",
            email="youth@example.test",
        )
        self.db.set_user_youth("chat-youth", True)

    def tearDown(self) -> None:
        clear_rate_limits()
        clear_session_secret_cache()
        for key, value in self._env_backup.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _signed_in_client(self, username: str) -> TestClient:
        client = TestClient(self.app)
        resp = client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse-battery"},
        )
        resp = finish_sign_in_code(client, resp, username, "correct-horse-battery")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn(SESSION_COOKIE_NAME, client.cookies)
        return client

    def test_thread_list_rename_and_strict_member_isolation(self) -> None:
        owner = self._signed_in_client("Owner Account")
        member_a = self._signed_in_client("Member Alpha")
        member_b = self._signed_in_client("Member Beta")

        # Seed a legacy orphan thread (NULL owner) — only owner should see it.
        self.db.create_chat_thread(
            "orphan-thread-1",
            thread_title="Legacy orphan chat",
            user_id=None,
        )

        # Member A creates a thread using the new `{ title }` field.
        create_a = member_a.post("/api/chat/threads", json={"title": "Rainy evening picks"})
        self.assertEqual(create_a.status_code, 200, create_a.text)
        created_a = create_a.json()
        sid_a = created_a["session_id"]
        self.assertEqual(created_a["title"], "Rainy evening picks")
        self.assertEqual(created_a["thread_title"], "Rainy evening picks")

        # Member B creates a thread using `{ thread_title }`.
        create_b = member_b.post("/api/chat/threads", json={"thread_title": "Weekend comedy queue"})
        self.assertEqual(create_b.status_code, 200, create_b.text)
        sid_b = create_b.json()["session_id"]

        # Member A only sees Member A's thread (never Member B's or orphan).
        list_a = member_a.get("/api/chat/threads").json()
        self.assertEqual([t["id"] for t in list_a], [sid_a])
        self.assertEqual(list_a[0]["title"], "Rainy evening picks")
        self.assertEqual(list_a[0]["thread_title"], "Rainy evening picks")
        self.assertIn("updated_at", list_a[0])
        self.assertIn("preview", list_a[0])

        # Member B only sees Member B's thread.
        list_b = member_b.get("/api/chat/threads").json()
        self.assertEqual([t["id"] for t in list_b], [sid_b])

        # Owner sees orphan thread, not Member A/B private threads.
        list_owner = owner.get("/api/chat/threads").json()
        owner_ids = {t["id"] for t in list_owner}
        self.assertIn("orphan-thread-1", owner_ids)
        self.assertNotIn(sid_a, owner_ids)
        self.assertNotIn(sid_b, owner_ids)

        # Rename with `{ title }` succeeds and keeps `title` and `thread_title` aligned.
        renamed = member_a.patch(
            f"/api/chat/threads/{sid_a}",
            json={"title": "Short thrillers under 100 min"},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        body = renamed.json()
        self.assertEqual(body["title"], "Short thrillers under 100 min")
        self.assertEqual(body["thread_title"], "Short thrillers under 100 min")

        # Blank rename fails validation (422).
        blank = member_a.patch(f"/api/chat/threads/{sid_a}", json={"title": "   "})
        self.assertEqual(blank.status_code, 422)

        # Member B cannot inspect, rename, delete, or read feedback on Member A's thread.
        self.assertEqual(member_b.get(f"/api/chat/threads/{sid_a}/messages").status_code, 404)
        self.assertEqual(
            member_b.patch(f"/api/chat/threads/{sid_a}", json={"title": "Stolen"}).status_code,
            404,
        )
        self.assertEqual(member_b.delete(f"/api/chat/threads/{sid_a}").status_code, 404)
        self.assertEqual(member_b.get(f"/api/chat/threads/{sid_a}/feedback").status_code, 404)

        # Member A can delete their own thread.
        deleted = member_a.delete(f"/api/chat/threads/{sid_a}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json(), {"deleted": True})
        self.assertEqual(member_a.get("/api/chat/threads").json(), [])

    def test_structured_action_results_recorded_and_persisted(self) -> None:
        settings = Settings()
        settings.features.multi_user_enabled = True
        settings.features.agent_may_mutate_personal_data = True
        registry = ToolRegistry(
            self.db,
            settings,
            "general",
            user_id="chat-member-a",
            user_role="member",
        )

        with patch("projectionist.watchlist.plex_sync.push_pin_to_plex", return_value={"skipped": True}):
            asyncio.run(
                registry.execute(
                    "add_to_watchlist",
                    {"title": "Harbor Signal", "media_type": "movie", "tmdb_id": 910001},
                )
            )

        asyncio.run(
            registry.execute(
                "create_list",
                {"name": "Friday Vault", "list_kind": "list", "items": []},
            )
        )
        asyncio.run(
            registry.execute(
                "add_to_list",
                {
                    "list_name": "Friday Vault",
                    "title": "Late Tram",
                    "media_type": "movie",
                    "tmdb_id": 910002,
                },
            )
        )

        self.assertEqual(len(registry.action_results), 3)
        self.assertEqual(registry.action_results[0]["type"], "add_to_watchlist")
        self.assertEqual(registry.action_results[0]["status"], "ok")
        self.assertEqual(registry.action_results[0]["target"]["url"], "/lists?tab=watchlist")
        self.assertEqual(registry.action_results[1]["type"], "create_list")
        self.assertTrue(registry.action_results[1]["target"]["url"].startswith("/lists?list="))
        self.assertEqual(registry.action_results[2]["type"], "add_to_list")
        self.assertIn("Friday Vault", registry.action_results[2]["label"])

        blocks = [{"type": "text", "content": "Done — added both titles for you."}]
        _append_action_result_blocks(blocks, registry)
        blocks = _finalize_chat_blocks(blocks, registry)

        member_a = self._signed_in_client("Member Alpha")
        sid = member_a.post("/api/chat/threads", json={"title": "Action test"}).json()["session_id"]
        self.db.save_chat_message(sid, "assistant-action-1", "assistant", blocks, lens_id="general")

        resp = member_a.get(f"/api/chat/threads/{sid}/messages")
        self.assertEqual(resp.status_code, 200)
        messages = resp.json()["messages"]
        self.assertEqual(len(messages), 1)
        msg = messages[0]
        self.assertIn("actions", msg)
        self.assertEqual(len(msg["actions"]), 3)
        self.assertEqual(msg["action"]["type"], "add_to_watchlist")
        self.assertEqual(msg["action"]["target"]["label"], "Open list")
        self.assertEqual(
            [b["type"] for b in msg["blocks"]],
            ["text", "action_result", "action_result", "action_result"],
        )

    def test_youth_scrubs_inline_cards_and_action_labels(self) -> None:
        youth = self._signed_in_client("Youth Reader")
        sid = youth.post("/api/chat/threads", json={"title": "Youth movie chat"}).json()["session_id"]

        self.db.save_chat_message(
            sid,
            "assistant-youth-1",
            "assistant",
            [
                {"type": "text", "content": "Here are two options."},
                {
                    "type": "title_cards",
                    "items": [
                        {"title": "Glass Lantern", "media_type": "movie", "content_rating": "PG"},
                        {"title": "Midnight Vault", "media_type": "movie", "content_rating": "R"},
                        {"title": "Unrated Sketch", "media_type": "movie", "content_rating": ""},
                    ],
                },
            ],
            lens_id="general",
        )

        resp = youth.get(f"/api/chat/threads/{sid}/messages")
        self.assertEqual(resp.status_code, 200)
        msg = resp.json()["messages"][0]
        card_blocks = [b for b in msg["blocks"] if b["type"] == "title_cards"]
        self.assertEqual(len(card_blocks), 1)
        self.assertEqual([i["title"] for i in card_blocks[0]["items"]], ["Glass Lantern"])

        # Action result labels referencing blocked titles are also scrubbed for Youth.
        scrubbed = scrub_youth_chat_blocks(
            [
                {
                    "type": "action_result",
                    "action": {
                        "type": "add_to_watchlist",
                        "status": "ok",
                        "label": "Added Midnight Vault to Watchlist",
                        "target": {"type": "watchlist", "label": "Open list", "url": "/lists?tab=watchlist"},
                    },
                }
            ],
            settings=Settings(),
            blocked_titles=["Midnight Vault"],
        )
        self.assertNotIn("Midnight Vault", scrubbed[0]["action"]["label"])
        self.assertIn("[unavailable under Youth rules]", scrubbed[0]["action"]["label"])


if __name__ == "__main__":
    unittest.main()
