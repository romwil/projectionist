"""Ask an outside site without making a page wait for it.

The question goes on in the background when the answer takes too long. Our clients keep what
they were told for a while, so asking again soon after is quick.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future
from concurrent.futures import TimeoutError as TooSlow
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

WAIT_SECONDS = 1.5
MOST_AT_ONCE = 8
_lock = threading.Lock()
_running: Dict[str, "Future[Any]"] = {}


def ask(key: str, question: Callable[[], Any], seconds: Optional[float] = None) -> Tuple[Any, bool]:
    """``(answer, True)``, or ``(None, False)`` when it isn't here yet. Errors reach the caller in time."""
    with _lock:
        job = _running.get(key)
        if job is None:
            if len(_running) >= MOST_AT_ONCE:
                return None, False
            job = _running[key] = Future()
            # A daemon, so a slow site can't hold up a restart.
            threading.Thread(target=_work, args=(key, question, job), name="outside-facts", daemon=True).start()
    try:
        return job.result(timeout=WAIT_SECONDS if seconds is None else seconds), True
    except TooSlow:
        # It can arrive just as the wait ends.
        return (job.result(), True) if job.done() else (None, False)


def _work(key: str, question: Callable[[], Any], job: "Future[Any]") -> None:
    try:
        answer = question()
    except Exception as error:  # noqa: BLE001 - handed to whoever is waiting
        logger.info("Nothing for %s: %s", key, error)
        job.set_exception(error)
    else:
        job.set_result(answer)
    finally:
        with _lock:
            _running.pop(key, None)
