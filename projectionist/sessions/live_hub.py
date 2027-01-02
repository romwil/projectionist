"""Fan-out for the shared-session live channel.

A command used to answer only the socket that sent it, so a host screen never
heard a guest pause. Every joined socket now gets the event.
"""

from __future__ import annotations

import asyncio
from typing import Any

_LOCK = asyncio.Lock()
_ROOMS: dict[str, set[Any]] = {}


async def join_live(session_id: str, websocket: Any) -> None:
    key = str(session_id or "")
    async with _LOCK:
        _ROOMS.setdefault(key, set()).add(websocket)


async def leave_live(session_id: str, websocket: Any) -> None:
    key = str(session_id or "")
    async with _LOCK:
        sockets = _ROOMS.get(key)
        if not sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            _ROOMS.pop(key, None)


async def fanout(session_id: str, event: dict[str, Any], *, skip: Any = None) -> None:
    key = str(session_id or "")
    async with _LOCK:
        sockets = list(_ROOMS.get(key) or ())
    stale: list[Any] = []
    for socket in sockets:
        if skip is not None and socket is skip:
            continue
        try:
            await socket.send_json(event)
        except Exception:  # noqa: BLE001
            stale.append(socket)
    for socket in stale:
        await leave_live(key, socket)


def reset_live_hub() -> None:
    _ROOMS.clear()
