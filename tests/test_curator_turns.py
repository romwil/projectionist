"""What each answer looked up, how long it took and what it cost."""

from __future__ import annotations

import json
import time

from projectionist.agent.curator import CuratorAgent
from projectionist.curator_ledger import turns
from projectionist.telemetry.llm_usage import estimate_usd, merge_stream_usage, parse_token_usage
from tests.test_curator_ledger_hooks import SEARCH, AnswerFixture, text_chunks, tool_chunks


class TurnHookTests(AnswerFixture):
    async def test_streamed_answer_saves_its_turn(self) -> None:
        events = await self.ask(self.provider(tool_chunks(*SEARCH), text_chunks("Try **Placeholder Noir**.")))
        [turn] = self.table("curator_turns")
        self.assertEqual(turn["message_id"], events[-1]["message"]["id"])
        self.assertEqual((turn["user_id"], turn["model"], turn["finish"], turn["rounds"]),
                         ("u1", "claude-sonnet-4-6", "answered", 2))
        [tool] = json.loads(turn["tools_json"])
        self.assertEqual((tool["name"], tool["args"], tool["ok"], tool["count"]), (SEARCH[0], SEARCH[1], True, 1))
        self.assertEqual((turn["input_tokens"], turn["cached_tokens"], turn["output_tokens"]), (100, 900, 20))
        self.assertLessEqual(turn["first_token_ms"], turn["total_ms"])

    async def test_turn_knows_which_title_page_it_was_asked_from(self) -> None:
        for context in ({"type": "title", "id": "rk-1"}, {"type": "title", "id": "not-ours"},
                        {"type": "page", "id": "rk-1"}, None):
            await self.ask(self.provider(text_chunks("Hello.")), page_context=context)
        self.assertEqual([t["about_key"] for t in self.table("curator_turns")], ["rk-1", None, None, None])

    async def test_cancelled_stream_saves_nothing(self) -> None:
        await self.ask(self.provider(tool_chunks(*SEARCH), text_chunks("Try it.")), stop_at="tool_result")
        self.assertEqual(self.table("curator_turns"), [])

    async def test_running_out_of_rounds_is_marked(self) -> None:
        rounds = [tool_chunks(*SEARCH) for _ in range(6)]
        await self.ask(self.provider(*rounds, text_chunks("That is all I found.")))
        [turn] = self.table("curator_turns")
        self.assertEqual((turn["finish"], turn["rounds"], len(json.loads(turn["tools_json"]))), ("out_of_rounds", 7, 6))

    async def test_failed_tool_is_marked(self) -> None:
        await self.ask(self.provider(tool_chunks("no_such_tool", {}), text_chunks("Sorry.")))
        [turn] = self.table("curator_turns")
        self.assertFalse(json.loads(turn["tools_json"])[0]["ok"])

    async def test_switch_off_and_no_model_save_nothing(self) -> None:
        await self.ask(self.provider(text_chunks("Hello.")), self.settings(features={"curator_ledger": False}))
        await self.ask(None)
        self.assertEqual(self.table("curator_turns"), [])

    async def test_deleting_the_chat_or_the_memory_removes_the_turn(self) -> None:
        await self.ask(self.provider(text_chunks("Hello.")))
        self.db.delete_chat_thread("s1", user_id="u1")
        self.assertEqual(self.table("curator_turns"), [])
        await self.ask(self.provider(text_chunks("Hello.")))
        self.db.purge_user_memory_and_chats("u1")
        self.assertEqual(self.table("curator_turns"), [])

    async def test_old_turns_are_pruned(self) -> None:
        await self.ask(self.provider(text_chunks("Hello.")))
        self.assertEqual(turns.prune(self.db, now=time.time() + 29 * 86400), 0)
        self.assertEqual(turns.prune(self.db, now=time.time() + 31 * 86400), 1)

    async def test_whole_answer_saves_its_turn(self) -> None:
        from unittest.mock import AsyncMock, patch

        provider = self.provider()
        provider.chat = AsyncMock(return_value={
            "choices": [{"message": {"role": "assistant", "content": "Hello."}}],
            "usage": {"input_tokens": 10, "output_tokens": 5}})
        with patch("projectionist.agent.curator.get_chat_provider", return_value=provider):
            await CuratorAgent(self.db, self.settings(), user_id="u1").run("s1", "Hi")
        [turn] = self.table("curator_turns")
        self.assertEqual((turn["finish"], turn["input_tokens"], turn["first_token_ms"]), ("answered", 10, None))

    def test_turn_keeps_call_order_and_the_first_token_once(self) -> None:
        turn = turns.start_turn(user_id="u1", session_id="s1", model="claude-sonnet-5-6")
        turn.tool("b", {"q": "x" * 5000}, 5, True, None)
        turn.tool("a", {}, 6, False, 2)
        turn.first_token()
        first = turn.first_token_ms
        time.sleep(0.01)
        turn.first_token()
        self.assertEqual([t["name"] for t in turn.tools], ["b", "a"])
        self.assertLess(len(json.dumps(turn.tools)), 1500)
        self.assertEqual(turn.first_token_ms, first)


class CachedPriceTests(AnswerFixture):
    def test_cached_tokens_are_priced_apart(self) -> None:
        usage = parse_token_usage({"input_tokens": 1_000_000, "output_tokens": 0,
                                   "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 1_000_000})
        self.assertEqual((usage["prompt_tokens"], usage["cached_tokens"], usage["cache_write_tokens"]),
                         (1_000_000,) * 3)

        def cost(model: str) -> float | None:
            return estimate_usd(model, prompt_tokens=1_000_000, cached_tokens=1_000_000, cache_write_tokens=1_000_000)

        self.assertAlmostEqual(cost("claude-sonnet-5-6"), 2 + 0.10 + 2.50)
        self.assertAlmostEqual(cost("claude-opus-5-6"), 4 + 0.20 + 5)
        self.assertAlmostEqual(cost("claude-haiku-4-5"), 1 + 0.10 + 1.25)
        self.assertIsNone(cost("someone-elses-model"))

    def test_haiku_costs_more_past_a_hundred_thousand_tokens(self) -> None:
        self.assertAlmostEqual(estimate_usd("claude-haiku-5-5", prompt_tokens=100_000, completion_tokens=1000), 0.0105)
        self.assertAlmostEqual(estimate_usd("claude-haiku-5-5", prompt_tokens=1000, cached_tokens=100_000), 0.0055)

    def test_no_cache_figures_stay_unknown_and_streams_add_up(self) -> None:
        self.assertIsNone(parse_token_usage({"prompt_tokens": 5})["cached_tokens"])
        acc = merge_stream_usage({}, {"usage": {"input_tokens": 5, "cache_read_input_tokens": 7}})
        acc = merge_stream_usage(acc, {"usage": {"output_tokens": 3}})
        self.assertEqual((acc["prompt_tokens"], acc["cached_tokens"], acc["completion_tokens"]), (5, 7, 3))
