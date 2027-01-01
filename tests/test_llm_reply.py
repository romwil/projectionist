"""Every feature that asks the model for a line reads the providers' real reply shape."""

from __future__ import annotations

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from projectionist.agent.providers import _normalize_anthropic_response
from projectionist.llm_reply import reply_text


def provider_reply(text: str) -> dict:
    """What a provider hands back: an OpenAI-style dictionary, never an object."""
    return {
        "id": "msg_1",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ],
        "model": "m",
        "usage": {},
    }


class ReplyTextTests(unittest.TestCase):
    def test_reads_the_shape_the_providers_return(self) -> None:
        self.assertEqual(reply_text(provider_reply("A good year.")), "A good year.")
        anthropic = _normalize_anthropic_response(
            {"id": "msg_1", "content": [{"type": "text", "text": "A good year."}], "stop_reason": "end_turn"}
        )
        self.assertEqual(reply_text(anthropic), "A good year.")

    def test_reads_plain_text_objects_and_parts(self) -> None:
        self.assertEqual(reply_text("Hello."), "Hello.")
        self.assertEqual(reply_text(SimpleNamespace(content="Hello.")), "Hello.")
        self.assertEqual(reply_text({"content": [{"type": "text", "text": "Hel"}, {"text": "lo."}]}), "Hello.")

    def test_an_unknown_reply_is_empty_never_its_code(self) -> None:
        for odd in (None, {}, {"id": "msg_1"}, {"choices": []}, {"choices": [{"message": None}]}, object(), 7):
            self.assertEqual(reply_text(odd), "")


class CallersReadTheReplyTests(unittest.TestCase):
    def test_year_in_review_profile_line_and_weekly_letter(self) -> None:
        from projectionist.mail.kit import curator as letter
        from projectionist.profile_note import _generate_async
        from projectionist.year_in_review import voice

        body = json.dumps({"chapters": [{"id": "hours", "body": "Written."}], "opener": "Hi."})
        with (
            patch("projectionist.agent.providers.get_chat_provider"),
            patch("projectionist.year_in_review.voice.member_curator", return_value={"name": "Ada"}),
            patch("projectionist.profile_note.member_curator", return_value={"name": "Ada"}),
            patch("projectionist.profile_note._default_persona", return_value={}),
            patch("projectionist.telemetry.llm_track.tracked_chat", AsyncMock(return_value=provider_reply(body))) as chat,
        ):
            reel = asyncio.run(
                voice._generate_voice_async(
                    None, None, {"chapters": []}, user_id="u", year=2026, persona={},
                    title_facts=[], memory_notes=[], chat_snippets=[],
                )
            )
            self.assertEqual(reel["chapters"][0]["body"], "Written.")
            chat.return_value = provider_reply("You had a\ngood year.")
            line = asyncio.run(_generate_async(None, None, user={"id": "u"}, summary={}))
            self.assertEqual(line, "You had a good year.")
        self.assertIs(letter.reply_text, reply_text)

    def test_live_studio(self) -> None:
        from projectionist.live_channels import studio_draft

        self.assertIs(studio_draft.reply_text, reply_text)


if __name__ == "__main__":
    unittest.main()
