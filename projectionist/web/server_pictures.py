"""Pictures kept on the media server leave as our own picture route.

Library rows hold ``plex:/library/metadata/11/thumb/5``: which server, which picture,
no address and no key. A browser can't load that. Doing this once, where answers leave,
covers every page, saved row and chat stream; the route checks who may see the title.
"""

from __future__ import annotations

import re
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from projectionist.library.cached_art import art_route
from projectionist.media_server import SERVERS, picture_owner

_ADDRESS = re.compile(rb"\b(" + "|".join(sorted(SERVERS)).encode() + rb"):(/library/[\w/.\-]*)")
_TEXT = ("application/json", "text/event-stream")


def _route(found: "re.Match[bytes]") -> bytes:
    owner = picture_owner(found[1].decode(), found[2].decode())
    if owner is None:
        return b""
    server_id, kind, version = owner
    return art_route("title", "rating_key", server_id, kind, version=version).encode()


def with_picture_routes(body: bytes) -> bytes:
    return _ADDRESS.sub(_route, body) if b":/library/" in body else body


class ServerPictures:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start: Any = None
        ours = False

        async def rewrite(message: Message) -> None:
            nonlocal start, ours
            if message["type"] == "http.response.start":
                kind = MutableHeaders(scope=message).get("content-type", "")
                ours = kind.startswith(_TEXT)
                if ours:
                    # Its length isn't known until the body is.
                    start = message
                    return
            elif ours and message["type"] == "http.response.body":
                body = with_picture_routes(message.get("body", b""))
                if start is not None:
                    headers = MutableHeaders(scope=start)
                    if "content-length" in headers and not message.get("more_body"):
                        if scope["method"] != "HEAD":
                            headers["content-length"] = str(len(body))
                    await send(start)
                    start = None
                message = {**message, "body": body}
            await send(message)

        await self.app(scope, receive, rewrite)
