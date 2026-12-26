"""Copies made overnight (ENG-014).

With the owner's switch on, the job takes the playability ranking — titles above
1080p first, then the most-watched — and makes one 1080p H.264 copy at a time
beside the original, as a ``.projectionist`` file (``engine.beside_copies``),
until the disk budget. It runs only from 01:00 to 06:00 household time. This
module does not start an encode on import.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from projectionist.engine import beside_copies
from projectionist.engine.media_slot import media_command
from projectionist.engine.source import MediaAsset

logger = logging.getLogger(__name__)

DEFAULT_BUDGET_BYTES = 200 * 1024 * 1024 * 1024
# The overnight pass leaves this much of the budget for next-episode copies.
_OVERNIGHT_SHARE = 0.9
_MAX_FAILURES = 3
# Titles looked up in one pass before giving up until the next one.
_MAX_LOOKUPS = 20
# A quick copy played this recently may still be on screen, so an encode leaves it alone.
_RECENT_PLAY_S = 6 * 60 * 60

Runner = Callable[[list[str], Path], str]
AssetFn = Callable[[str], MediaAsset]


def in_copy_window(moment: datetime) -> bool:
    """True from 01:00 inclusive until 06:00 exclusive, in that clock's zone."""
    local = moment.astimezone(moment.tzinfo) if moment.tzinfo is not None else moment
    return 1 <= local.hour < 6


def titles_within_budget(
    titles: Sequence[Mapping[str, Any]],
    *,
    budget_bytes: int,
    used_bytes: int = 0,
) -> list[Mapping[str, Any]]:
    """Titles that still fit, above 1080p first, then most-watched.

    The walk stops at the first title that would pass the budget. A later
    smaller title does not skip ahead.
    """
    used = max(0, int(used_bytes or 0))
    budget = max(0, int(budget_bytes or 0))
    chosen: list[Mapping[str, Any]] = []
    for row in sorted(titles, key=_sort_key):
        if not isinstance(row, Mapping):
            continue
        size = _size(row.get("file_size"))
        if used + size > budget:
            break
        chosen.append(row)
        used += size
    return chosen


def run_copy_pass(
    titles: Sequence[Mapping[str, Any]],
    data_dir: Path,
    *,
    budget_bytes: int,
    now: datetime,
    runner: Runner,
    asset_for: AssetFn,
    failures: Optional[dict[str, int]] = None,
    languages: Iterable[str] = (),
    watching: Callable[[], bool],
) -> dict[str, Any]:
    """Encode at most one title. Outside the window, do not call ``runner``.

    ``failures`` counts titles that did not work, so one bad file or a folder
    we can't write to does not hold up the rest.
    """
    if not in_copy_window(now):
        return _outcome("asleep")
    if watching():
        return _outcome("waiting")
    misses = failures if failures is not None else {}
    budget = max(0, int(budget_bytes or 0))
    lookups = 0
    recent = {
        row["rating_key"]
        for row in beside_copies.list_copies(data_dir)
        if now.timestamp() - row["last_used_at"] < _RECENT_PLAY_S
    }
    for row in sorted(titles, key=_sort_key):
        key = str(row.get("rating_key") or "").strip()
        if not key or "/" in key or key in {".", ".."} or misses.get(key, 0) >= _MAX_FAILURES:
            continue
        if beside_copies.is_ready(data_dir, key, encoded=True) or key in recent:
            continue
        requested = bool(row.get("requested"))
        limit = budget if requested else int(budget * _OVERNIGHT_SHARE)
        if not requested and beside_copies.used_bytes(data_dir) + _size(row.get("file_size")) > limit:
            return _outcome("budget")
        if lookups >= _MAX_LOOKUPS:
            break
        lookups += 1
        try:
            asset = asset_for(key)
        except Exception:  # noqa: BLE001 - one title we can't find must not stop the pass
            logger.info("overnight copy: could not look up %s", key, exc_info=True)
            misses[key] = misses.get(key, 0) + 1
            continue
        if not (asset.readable and asset.local_path and asset.probe is not None):
            misses[key] = _MAX_FAILURES
            continue
        result = beside_copies.make_copy(
            data_dir,
            key,
            Path(asset.local_path),
            asset.probe,
            plan="transcode",
            budget_bytes=limit,
            runner=lambda command, part: runner(media_command(command), part),
            evict="quick" if requested else "none",
            languages=languages,
        )
        if result == "skipped":
            misses[key] = _MAX_FAILURES
            continue
        if result == "budget":
            if requested:
                continue
            return _outcome("budget")
        if result == "in_use":
            continue
        if result == "failed" and not watching():
            misses[key] = misses.get(key, 0) + 1
        return _outcome("ready" if result in {"made", "ready"} else "failed", key)
    return _outcome("idle")


def _outcome(status: str, rating_key: str = "") -> dict[str, Any]:
    return {"status": status, "ready": status == "ready", "rating_key": rating_key}


def describe_copies(
    titles: Sequence[Mapping[str, Any]],
    data_dir: Path,
    *,
    budget_bytes: int,
) -> dict[str, Any]:
    """Used bytes, and the titles still to copy that fit the budget. No source paths."""
    copies = beside_copies.list_copies(data_dir)
    made = {row["rating_key"] for row in copies if row["encoded"]}
    used = sum(int(row["size_bytes"]) for row in copies)
    remaining = int(max(0, int(budget_bytes or 0)) * _OVERNIGHT_SHARE) - used
    queue: list[dict[str, Any]] = []
    for row in sorted(titles, key=_sort_key):
        key = str(row.get("rating_key") or "").strip()
        if not key or key in made:
            continue
        size = _size(row.get("file_size"))
        # A title someone asked for may use the whole budget, so it is always listed.
        if size > remaining and not row.get("requested"):
            break
        remaining -= size
        queue.append(
            {
                "rating_key": key,
                "title": str(row.get("title") or ""),
                "status": "queued",
                "file_size": size,
                "above_1080p": bool(row.get("above_1080p")),
                "watch_count": _size(row.get("watch_count")),
            }
        )
    return {"used_bytes": used, "budget_bytes": int(budget_bytes or 0), "queue": queue}


def _size(value: Any) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def remember_copy_request(data_dir: Path, rating_key: str, *, first: bool = False) -> list[str]:
    """Remember one title for the overnight copy pass. Does not start an encode.

    ``first`` puts it at the front (a title nothing could play right now).
    """
    key = str(rating_key or "").strip()
    if not key or "/" in key or key in {".", ".."}:
        raise ValueError("rating_key is required")
    folder = Path(data_dir) / "engine"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "copy-requests.json"
    keys = load_copy_requests(data_dir)
    if first:
        keys = [key] + [k for k in keys if k != key]
    elif key not in keys:
        keys.append(key)
    path.write_text(json.dumps({"rating_keys": keys}), encoding="utf-8")
    return keys


def load_copy_requests(data_dir: Path) -> list[str]:
    path = Path(data_dir) / "engine" / "copy-requests.json"
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw = blob.get("rating_keys") if isinstance(blob, dict) else None
    keys: list[str] = []
    for item in raw or []:
        key = str(item or "").strip()
        if key and "/" not in key and key not in keys:
            keys.append(key)
    return keys


def apply_copy_requests(
    titles: Sequence[Mapping[str, Any]],
    rating_keys: Sequence[str],
) -> list[dict[str, Any]]:
    """Put a member's requested titles on the existing overnight list."""
    merged: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    for row in titles:
        if not isinstance(row, Mapping):
            continue
        key = str(row.get("rating_key") or "").strip()
        if not key or key in index:
            continue
        index[key] = len(merged)
        merged.append(dict(row))
    for key in rating_keys:
        clean = str(key or "").strip()
        if not clean:
            continue
        if clean in index:
            merged[index[clean]]["requested"] = True
            continue
        index[clean] = len(merged)
        merged.append({"rating_key": clean, "requested": True, "file_size": 0})
    return merged


def _sort_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        0 if row.get("requested") else 1,
        0 if row.get("above_1080p") else 1,
        -_size(row.get("watch_count")),
        str(row.get("title") or ""),
        str(row.get("rating_key") or ""),
    )
