"""The ledger hears about every finished answer, by every way an answer is made."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from projectionist.agent.curator import CuratorAgent, stream_agent
from projectionist.config_store import Settings
from projectionist.library.db import Database


def text_chunks(text: str) -> list[dict]:
    return [
        {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
         "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 900}},
    ]


def tool_chunks(name: str, args: dict) -> list[dict]:
    return [
        {"choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "id": "c1", "function": {"name": name, "arguments": json.dumps(args)}}]},
            "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
    ]


class AnswerFixture(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")
        self.db.ensure_seed_data()
        self.db.create_local_user(user_id="u1", display_name="u1", password_hash="x", role="member")
        self.db.upsert_library_item(
            {"rating_key": "rk-1", "media_type": "movie", "title": "Placeholder Noir", "year": 1950,
             "genres": ["Noir"], "summary": "A noir in the rain."}
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def settings(self, **more: Any) -> Settings:
        return Settings.from_mapping(
            {"llm_provider": "openai", "llm_api_key": "k", "llm_model": "claude-sonnet-4-6", **more})

    def provider(self, *rounds: list[dict]) -> MagicMock:
        left = list(rounds)

        async def stream(_messages, tools=None):
            for chunk in left.pop(0):
                yield chunk

        provider = MagicMock()
        provider.stream = stream
        provider.model = "claude-sonnet-4-6"
        provider.last_usage = None
        return provider

    async def ask(self, provider: Any, settings: Settings | None = None, stop_at: str = "", **more: Any) -> list[dict]:
        events = []
        with patch("projectionist.agent.curator.get_chat_provider", return_value=provider):
            stream = stream_agent(self.db, settings or self.settings(), "s1", "Placeholder Noir",
                                  user_id="u1", **more)
            async for line in stream:
                events.append(json.loads(line))
                if stop_at and events[-1]["type"] == stop_at:
                    await stream.aclose()
                    break
        return events

    def table(self, name: str) -> list[dict]:
        with self.db.connect() as conn:
            return [dict(r) for r in conn.execute(f"SELECT * FROM {name}")]


SEARCH = ("search_library", {"query": "Placeholder Noir"})


class PickHookTests(AnswerFixture):
    async def test_streamed_answer_records_its_cards(self) -> None:
        events = await self.ask(self.provider(tool_chunks(*SEARCH), text_chunks("Try **Placeholder Noir**.")),
                                page_context={"type": "title", "id": "rk-9"})
        rows = self.table("curator_picks")
        self.assertEqual([(r["rating_key"], r["user_id"], r["surface"]) for r in rows], [("rk-1", "u1", "panel")])
        self.assertEqual(rows[0]["message_id"], events[-1]["message"]["id"])

    async def test_cut_off_answer_records_nothing(self) -> None:
        await self.ask(self.provider(tool_chunks(*SEARCH), text_chunks("Try **Placeholder Noir**.")),
                       stop_at="tool_result")
        self.assertEqual(self.table("curator_picks"), [])

    async def test_answer_without_a_model_records_its_cards(self) -> None:
        await self.ask(None)
        self.assertEqual([r["rating_key"] for r in self.table("curator_picks")], ["rk-1"])

    async def test_whole_answer_records_its_cards(self) -> None:
        for provider in (None, self.chat_provider()):
            with patch("projectionist.agent.curator.get_chat_provider", return_value=provider):
                result = await CuratorAgent(self.db, self.settings(), user_id="u1").run("s2", "Placeholder Noir")
            rows = [r for r in self.table("curator_picks") if r["message_id"] == result["message"]["id"]]
            self.assertEqual([r["rating_key"] for r in rows], ["rk-1"])

    async def test_switch_off_records_nothing(self) -> None:
        settings = self.settings()
        settings.features.curator_ledger = False
        await self.ask(None, settings)
        self.assertEqual(self.table("curator_picks"), [])

    def chat_provider(self) -> MagicMock:
        call = {"id": "c1", "type": "function",
                "function": {"name": SEARCH[0], "arguments": json.dumps(SEARCH[1])}}
        provider = MagicMock()
        provider.model = "claude-sonnet-4-6"
        provider.last_usage = None
        provider.chat = AsyncMock(side_effect=[
            {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}}]},
            {"choices": [{"message": {"role": "assistant", "content": "Try **Placeholder Noir**."}}]},
        ])
        return provider


if __name__ == "__main__":
    unittest.main()
