"""Curator replies that hit the model's output ceiling are flagged for Continue."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from projectionist.agent.providers import (
    ANTHROPIC_MAX_OUTPUT_TOKENS,
    _normalize_anthropic_response,
)
from projectionist.config_store import Settings
from projectionist.library.db import Database

SETTINGS = dict(
    llm_provider="openai",
    llm_base_url="https://api.openai.com/v1",
    llm_api_key="sk-test",
    llm_model="gpt-4o-mini",
)


def _stream(chunks):
    async def _gen(*_args, **_kwargs):
        for chunk in chunks:
            yield chunk

    return _gen


def _token(text):
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}


def _finish(reason):
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}


class AnthropicLengthStopTests(unittest.TestCase):
    def test_max_tokens_stop_maps_to_length(self) -> None:
        normalized = _normalize_anthropic_response(
            {"content": [{"type": "text", "text": "Part one…"}], "stop_reason": "max_tokens"}
        )
        self.assertEqual(normalized["choices"][0]["finish_reason"], "length")

    def test_end_turn_is_not_length(self) -> None:
        normalized = _normalize_anthropic_response(
            {"content": [{"type": "text", "text": "Done."}], "stop_reason": "end_turn"}
        )
        self.assertNotEqual(normalized["choices"][0]["finish_reason"], "length")

    def test_output_ceiling_is_above_old_cap(self) -> None:
        self.assertGreater(ANTHROPIC_MAX_OUTPUT_TOKENS, 4096)


class StreamTruncationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "t.db")
        self.db.create_local_user(
            user_id="adult", display_name="Adult", password_hash="x", role="member"
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    async def _run(self, chunks):
        from projectionist.agent import curator

        settings = Settings(**SETTINGS)
        with mock.patch.object(curator, "get_chat_provider"), mock.patch.object(
            curator, "tracked_stream", side_effect=_stream(chunks)
        ):
            events = [
                json.loads(line)
                async for line in curator.stream_agent(
                    self.db, settings, "trunc-s1", "write a long course", user_id="adult",
                    user_role="member",
                )
            ]
        return next(e for e in events if e["type"] == "done")

    async def test_length_stop_marks_text_block_truncated(self) -> None:
        done = await self._run([_token("## Module 1\nThe first title is"), _finish("length")])
        block = done["message"]["blocks"][0]
        self.assertEqual(block["type"], "text")
        self.assertTrue(block.get("truncated"))

    async def test_normal_stop_is_not_truncated(self) -> None:
        done = await self._run([_token("A short answer."), _finish("stop")])
        self.assertNotIn("truncated", done["message"]["blocks"][0])

    async def test_running_out_of_tool_rounds_still_ends_with_an_answer(self) -> None:
        from projectionist.agent import curator

        calls = []

        def stream(*_args, tools=None, **_kwargs):
            calls.append(tools)

            async def _gen():
                if tools is None:
                    yield _token("I couldn't draft it: the tool refused.")
                    yield _finish("stop")
                    return
                call = {"index": 0, "id": f"c{len(calls)}", "function": {"name": "list_lists", "arguments": "{}"}}
                yield _token(f"Let me try again {len(calls)}:")
                yield {"choices": [{"index": 0, "delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]}

            return _gen()

        settings = Settings(**SETTINGS)
        with mock.patch.object(curator, "get_chat_provider"), mock.patch.object(
            curator, "tracked_stream", side_effect=stream
        ):
            events = [
                json.loads(line)
                async for line in curator.stream_agent(
                    self.db, settings, "rounds-s1", "make a channel", user_id="adult", user_role="member"
                )
            ]
        done = next(e for e in events if e["type"] == "done")
        self.assertTrue(done["message"]["blocks"][0]["content"].endswith("the tool refused."))
        self.assertEqual(len(calls), curator.MAX_TOOL_ROUNDS + 1)


if __name__ == "__main__":
    unittest.main()
