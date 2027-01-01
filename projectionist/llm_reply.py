"""Read the text out of a chat provider's reply."""

from __future__ import annotations

from typing import Any, Mapping


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, Mapping) and part.get("type", "text") == "text":
                parts.append(str(part.get("text") or ""))
        return "".join(parts)
    return ""


def reply_text(response: Any) -> str:
    """The reply's words, or "" when there are none.

    Providers return an OpenAI-style dictionary (``choices[0].message.content``).
    A reply of any other shape is empty, never its ``str()``: that once put raw
    reply code in front of members.
    """
    if isinstance(response, str):
        return response
    if isinstance(response, Mapping):
        choices = response.get("choices")
        if isinstance(choices, (list, tuple)) and choices and isinstance(choices[0], Mapping):
            message = choices[0].get("message")
            if isinstance(message, Mapping):
                return _content_text(message.get("content"))
            return ""
        return _content_text(response.get("content"))
    return _content_text(getattr(response, "content", None)) or _content_text(getattr(response, "text", None))
