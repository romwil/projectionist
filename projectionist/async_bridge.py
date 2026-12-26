"""Run a coroutine to the end from synchronous code."""

from __future__ import annotations

import asyncio
import contextvars
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")


def run_sync(coro: Coroutine[Any, Any, T]) -> T:
    """``asyncio.run`` that also works where this thread already runs an event loop.

    Scheduled tasks are coroutines on a worker thread, so ``asyncio.run`` refuses to
    start inside the synchronous code they call. There the coroutine gets its own
    thread. The caller blocks either way: don't use this on the server's main loop.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    context = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="run-sync") as pool:
        return pool.submit(context.run, asyncio.run, coro).result()
