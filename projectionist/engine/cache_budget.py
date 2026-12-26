"""Keep the probe, location, and preview caches from growing without bound.

The ceilings are there for leftovers, not for a library in use: a probe that is
dropped means waking a disk at the next play, so they sit well above what a
large library needs. Subtitles are left alone. A file someone picked by hand
looks the same as any other, and getting one back costs a download.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

PROBE_FILE_LIMIT = 150_000
LOCATION_FILE_LIMIT = 150_000
TRICKPLAY_BUDGET_BYTES = 8 * 1024 * 1024 * 1024


def _files_by_mtime(root: Path) -> list[tuple[float, int, Path]]:
    """``(mtime, size, path)`` for every file under ``root``, oldest first."""
    found: list[tuple[float, int, Path]] = []
    try:
        for path in root.rglob("*"):
            try:
                if path.is_file():
                    info = path.stat()
                    found.append((info.st_mtime, int(info.st_size), path))
            except OSError:
                continue
    except OSError:
        return found
    found.sort(key=lambda item: item[0])
    return found


def prune_file_count(root: Path, limit: int) -> int:
    """Delete the oldest files until ``root`` holds at most ``limit``. Returns how many went."""
    files = _files_by_mtime(root)
    removed = 0
    for _mtime, _size, path in files[: max(0, len(files) - max(0, int(limit)))]:
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed


def prune_title_folders(root: Path, budget_bytes: int) -> int:
    """Delete whole title folders, oldest first, until ``root`` fits the budget.

    A title's previews are several files that only work together.
    """
    folders: list[tuple[float, int, Path]] = []
    try:
        children = [child for child in root.iterdir() if child.is_dir() and not child.is_symlink()]
    except OSError:
        return 0
    for child in children:
        files = _files_by_mtime(child)
        if files:
            folders.append((files[-1][0], sum(size for _mtime, size, _path in files), child))
    folders.sort(key=lambda item: item[0])
    total = sum(size for _mtime, size, _child in folders)
    removed = 0
    for _mtime, size, child in folders:
        if total <= max(0, int(budget_bytes)):
            break
        try:
            shutil.rmtree(child)
        except OSError:
            continue
        total -= size
        removed += 1
    return removed


def enforce_cache_budgets(data_dir: Path) -> dict[str, int]:
    """Apply the cache ceilings. Called from the daily retention task."""
    root = Path(data_dir)
    removed = {
        "probes": prune_file_count(root / "engine" / "probes", PROBE_FILE_LIMIT),
        "locations": prune_file_count(root / "engine" / "locations", LOCATION_FILE_LIMIT),
        "trickplay": prune_title_folders(root / "trickplay", TRICKPLAY_BUDGET_BYTES),
    }
    if any(removed.values()):
        logger.info(
            "Cache budget: removed probes=%s locations=%s trickplay=%s",
            removed["probes"],
            removed["locations"],
            removed["trickplay"],
        )
    return removed
