"""Keep probe, location, trickplay, and subtitle caches from growing without bound."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

PROBE_FILE_LIMIT = 12_000
LOCATION_FILE_LIMIT = 12_000
TRICKPLAY_BUDGET_BYTES = 512 * 1024 * 1024
SUBTITLE_BUDGET_BYTES = 512 * 1024 * 1024


def _files_by_mtime(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    found: list[tuple[float, Path]] = []
    try:
        paths = list(root.rglob("*"))
    except OSError:
        return []
    for path in paths:
        if not path.is_file():
            continue
        try:
            found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    found.sort(key=lambda item: item[0])
    return [path for _mtime, path in found]


def _drop(path: Path) -> int:
    try:
        size = path.stat().st_size
        path.unlink()
        return int(size)
    except OSError:
        return 0


def prune_file_count(root: Path, limit: int) -> int:
    """Delete the oldest files until ``root`` holds at most ``limit`` files."""
    files = _files_by_mtime(root)
    extra = max(0, len(files) - max(0, int(limit)))
    removed = 0
    for path in files[:extra]:
        if _drop(path):
            removed += 1
        else:
            removed += 1
    return removed


def prune_byte_budget(root: Path, budget_bytes: int) -> int:
    """Delete the oldest files until ``root`` is at or under ``budget_bytes``."""
    files = _files_by_mtime(root)
    total = 0
    sizes: list[tuple[Path, int]] = []
    for path in files:
        try:
            size = int(path.stat().st_size)
        except OSError:
            size = 0
        sizes.append((path, size))
        total += size
    removed = 0
    budget = max(0, int(budget_bytes))
    for path, size in sizes:
        if total <= budget:
            break
        _drop(path)
        total -= size
        removed += 1
    return removed


def prune_empty_dirs(root: Path) -> None:
    if not root.is_dir():
        return
    try:
        dirs = sorted((path for path in root.rglob("*") if path.is_dir()), reverse=True)
    except OSError:
        return
    for path in dirs:
        try:
            next(path.iterdir())
        except StopIteration:
            try:
                path.rmdir()
            except OSError:
                continue
        except OSError:
            continue


def enforce_cache_budgets(data_dir: Path) -> dict[str, int]:
    """Apply the cache ceilings. Safe to call from the daily retention task."""
    root = Path(data_dir)
    probes = root / "engine" / "probes"
    locations = root / "engine" / "locations"
    trickplay = root / "trickplay"
    subtitles = root / "subtitles"
    removed = {
        "probes": prune_file_count(probes, PROBE_FILE_LIMIT),
        "locations": prune_file_count(locations, LOCATION_FILE_LIMIT),
        "trickplay": prune_byte_budget(trickplay, TRICKPLAY_BUDGET_BYTES),
        "subtitles": prune_byte_budget(subtitles, SUBTITLE_BUDGET_BYTES),
    }
    for folder in (trickplay, subtitles, probes, locations):
        prune_empty_dirs(folder)
    if any(removed.values()):
        logger.info(
            "Cache budget: removed probes=%s locations=%s trickplay=%s subtitles=%s",
            removed["probes"],
            removed["locations"],
            removed["trickplay"],
            removed["subtitles"],
        )
    return removed


def cache_sizes(data_dir: Path) -> dict[str, int]:
    """File counts for tests and the retention log."""
    root = Path(data_dir)
    out: dict[str, int] = {}
    for name, folder in (
        ("probes", root / "engine" / "probes"),
        ("locations", root / "engine" / "locations"),
        ("trickplay", root / "trickplay"),
        ("subtitles", root / "subtitles"),
    ):
        out[name] = len(_files_by_mtime(folder))
    return out


def iter_cache_roots(data_dir: Path) -> Iterable[Path]:
    root = Path(data_dir)
    yield root / "engine" / "probes"
    yield root / "engine" / "locations"
    yield root / "trickplay"
    yield root / "subtitles"
