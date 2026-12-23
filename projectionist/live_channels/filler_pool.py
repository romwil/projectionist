"""Local filler pool: the owner's short clips, owned by Projectionist.

A flex pad between two programmes plays short clips (commercials, bumpers)
from the folders in ``live.filler_binds``. This module walks those folders
as seen **inside this container**, keeps the video files that are 1 s to 15
min long, probes each once (size + mtime keyed, cached in the data dir), and
hands out clips in a seeded rotation with a per-station repeat cooldown.

Clients only ever see an opaque pool id. The id is resolved here, and a file
that is not under a filler root is refused.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import subprocess
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set

from projectionist.live_channels.filler import (
    _MAX_FILLER_DURATION_MS,
    _MIN_FILLER_DURATION_MS,
    DEFAULT_FILLER_COOLDOWN_SECONDS,
    filler_container_paths,
    resolve_filler_binds,
)

logger = logging.getLogger(__name__)

POOL_CACHE_NAME = "live_filler_pool.json"
POOL_CACHE_VERSION = 1
# A rescan costs a directory walk plus a probe for new or changed files only.
POOL_REFRESH_SECONDS = 300.0
_VIDEO_SUFFIXES = {".mp4", ".m4v", ".mkv", ".mov", ".avi", ".webm", ".ts", ".mpg", ".mpeg", ".wmv"}
_PROBE_WORKERS = 6
# A file ffprobe could not read is looked at again after this long (a file still
# being copied in is the usual reason), not on every scan and not never.
PROBE_RETRY_SECONDS = 3600.0
_HISTORY_LIMIT = 400

ProbeDuration = Callable[[Path], Optional[int]]

_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {"loaded_at": 0.0, "key": "", "entries": []}
# station id -> OrderedDict(pool_id -> last played epoch seconds)
_PLAYED: Dict[str, "OrderedDict[str, float]"] = {}


@dataclass(frozen=True)
class FillerClip:
    pool_id: str
    root: str
    relative: str
    duration_ms: int
    size: int
    mtime_ns: int

    @property
    def path(self) -> Path:
        return Path(self.root) / self.relative


def reset_filler_pool() -> None:
    """Forget the in-memory pool and rotation history (tests, settings change)."""
    with _LOCK:
        _STATE.update({"loaded_at": 0.0, "key": "", "entries": []})
        _PLAYED.clear()


def pool_id_for(root: str, relative: str) -> str:
    digest = hashlib.sha256(f"{root}\0{relative}".encode("utf-8")).hexdigest()
    return digest[:20]


def filler_roots(settings: Any = None) -> List[Path]:
    """Filler folders as this container sees them."""
    paths = filler_container_paths(resolve_filler_binds(settings))
    return [Path(p) for p in paths]


def trailer_root() -> Optional[Path]:
    """The household's preroll trailers folder, a filler choice for Live Studio channels."""
    from projectionist.theater.preroll import resolve_preroll_root

    try:
        root = resolve_preroll_root()
    except Exception:  # noqa: BLE001 - no trailers folder is not an error
        return None
    return Path(root) if root is not None else None


def _scan_roots(settings: Any) -> List[Path]:
    roots = filler_roots(settings)
    trailers = trailer_root()
    if trailers is not None and trailers.is_dir() and trailers not in roots:
        roots.append(trailers)
    return roots


def _real(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def clips_for_channel(
    clips: Sequence[FillerClip],
    settings: Any,
    *,
    folders: Optional[Sequence[str]] = None,
    trailers: bool = False,
) -> List[FillerClip]:
    """A channel's share of the pool: chosen filler folders (by name; None = all) and,
    if it asked for them, the trailers folder. Trailers are never filler otherwise."""
    trailer = trailer_root()
    trailer_real = _real(trailer) if trailer is not None else None
    wanted = None if folders is None else {str(f) for f in folders}
    allowed: Set[str] = set()
    for root in filler_roots(settings):
        real = _real(root)
        if real == trailer_real:
            continue
        if wanted is None or root.name in wanted:
            allowed.add(real)
    if trailers and trailer_real:
        allowed.add(trailer_real)
    return [c for c in clips if c.root in allowed]


def _cache_path(data_dir: Path) -> Path:
    return Path(data_dir) / "live" / POOL_CACHE_NAME


def _load_cache(data_dir: Path) -> Dict[str, Dict[str, Any]]:
    path = _cache_path(data_dir)
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(blob, Mapping) or blob.get("version") != POOL_CACHE_VERSION:
        return {}
    rows = blob.get("files")
    return {str(k): dict(v) for k, v in rows.items()} if isinstance(rows, Mapping) else {}


def _save_cache(data_dir: Path, files: Mapping[str, Mapping[str, Any]]) -> None:
    path = _cache_path(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"version": POOL_CACHE_VERSION, "files": files}, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError:
        logger.debug("filler pool cache could not be stored", exc_info=True)


def probe_duration_ms(path: Path) -> Optional[int]:
    """Duration of one file through ffprobe, or None when it cannot be read."""
    from projectionist.library.episode_investigate.capabilities import resolve_ffprobe

    binary = resolve_ffprobe()
    if not binary:
        return None
    try:
        result = subprocess.run(
            [
                binary,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        seconds = float((result.stdout or "").strip().splitlines()[0])
    except (ValueError, IndexError):
        return None
    return int(round(seconds * 1000)) if seconds > 0 else None


def _walk(root: Path) -> List[Path]:
    out: List[Path] = []
    if not root.is_dir():
        return out
    for dirpath, _dirs, names in os.walk(root, followlinks=False):
        for name in sorted(names):
            if name.startswith("."):
                continue
            if Path(name).suffix.lower() in _VIDEO_SUFFIXES:
                out.append(Path(dirpath) / name)
    return out


def scan_filler_pool(
    roots: Sequence[Path],
    data_dir: Path,
    *,
    probe: Optional[ProbeDuration] = None,
    now: Optional[float] = None,
) -> List[FillerClip]:
    """Walk ``roots`` and return every clip from 1 s to 15 min. Probes only what changed."""
    probe_fn = probe or probe_duration_ms
    ts = time.time() if now is None else float(now)
    cache = _load_cache(data_dir)
    jobs: List[tuple[str, str, Path, int, int]] = []
    keep: Dict[str, Dict[str, Any]] = {}
    clips: List[FillerClip] = []
    for root in roots:
        try:
            real_root = root.resolve()
        except OSError:
            continue
        for file in _walk(real_root):
            try:
                stat = file.stat()
                rel = file.relative_to(real_root).as_posix()
            except (OSError, ValueError):
                continue
            pid = pool_id_for(str(real_root), rel)
            hit = cache.get(pid)
            if (
                hit
                and hit.get("root") == str(real_root)
                and hit.get("relative") == rel
                and int(hit.get("size") or -1) == stat.st_size
                and int(hit.get("mtime_ns") or -1) == stat.st_mtime_ns
                and (
                    int(hit.get("duration_ms") or 0) > 0
                    or ts - float(hit.get("failed_at") or 0) < PROBE_RETRY_SECONDS
                )
            ):
                keep[pid] = hit
            else:
                jobs.append((pid, rel, file, stat.st_size, stat.st_mtime_ns))
                keep[pid] = {
                    "root": str(real_root),
                    "relative": rel,
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "duration_ms": None,
                }
    if jobs:
        with ThreadPoolExecutor(max_workers=_PROBE_WORKERS) as pool:
            durations = list(pool.map(lambda job: probe_fn(job[2]), jobs))
        for job, duration in zip(jobs, durations):
            if duration:
                keep[job[0]]["duration_ms"] = int(duration)
            else:
                keep[job[0]]["duration_ms"] = 0
                keep[job[0]]["failed_at"] = ts
    for pid, row in keep.items():
        duration = int(row.get("duration_ms") or 0)
        if duration < _MIN_FILLER_DURATION_MS or duration > _MAX_FILLER_DURATION_MS:
            continue
        clips.append(
            FillerClip(
                pool_id=pid,
                root=str(row["root"]),
                relative=str(row["relative"]),
                duration_ms=duration,
                size=int(row.get("size") or 0),
                mtime_ns=int(row.get("mtime_ns") or 0),
            )
        )
    _save_cache(data_dir, keep)
    clips.sort(key=lambda c: c.pool_id)
    return clips


def get_filler_pool(
    settings: Any,
    data_dir: Path,
    *,
    probe: Optional[ProbeDuration] = None,
    now: Optional[float] = None,
    force: bool = False,
) -> List[FillerClip]:
    """The pool (filler folders and the trailers folder), rescanned at most every five minutes."""
    roots = _scan_roots(settings)
    key = "|".join(str(r) for r in roots)
    ts = time.time() if now is None else float(now)
    with _LOCK:
        fresh = (
            not force
            and _STATE["key"] == key
            and ts - float(_STATE["loaded_at"]) < POOL_REFRESH_SECONDS
        )
        if fresh:
            return list(_STATE["entries"])
    entries = scan_filler_pool(roots, data_dir, probe=probe) if roots else []
    with _LOCK:
        _STATE.update({"loaded_at": ts, "key": key, "entries": entries})
    return list(entries)


def resolve_clip(pool_id: str, settings: Any, data_dir: Path) -> Optional[FillerClip]:
    """Look up a pool id. Refuses anything whose file is not under a filler root."""
    wanted = str(pool_id or "").strip()
    if not wanted:
        return None
    roots = []
    for root in _scan_roots(settings):
        try:
            roots.append(root.resolve())
        except OSError:
            continue
    for clip in get_filler_pool(settings, data_dir):
        if clip.pool_id != wanted:
            continue
        try:
            real = clip.path.resolve()
        except OSError:
            return None
        if not real.is_file():
            return None
        if not any(real == r or r in real.parents for r in roots):
            return None
        return clip
    return None


def pick_clips(
    clips: Sequence[FillerClip],
    *,
    channel_id: str,
    pad_seed: float,
    now: float,
    cooldown_seconds: float = DEFAULT_FILLER_COOLDOWN_SECONDS,
    max_duration_ms: Optional[int] = None,
) -> List[FillerClip]:
    """Clips in play order for this pad: seeded shuffle, cooled-down clips last.

    The order is stable for a ``(channel, pad_seed)`` pair. A clip played on this
    station within the cooldown goes after every clip that was not, oldest first.
    """
    pool = list(clips)
    if max_duration_ms is not None:
        short = [c for c in pool if c.duration_ms <= max_duration_ms]
        pool = short or pool
    if not pool:
        return []
    pool.sort(key=lambda c: c.pool_id)
    rng = random.Random(f"{channel_id}:{int(float(pad_seed))}")
    rng.shuffle(pool)
    with _LOCK:
        played = dict(_PLAYED.get(str(channel_id), {}))
    ready: List[FillerClip] = []
    cooling: List[FillerClip] = []
    for clip in pool:
        last = played.get(clip.pool_id)
        if last is not None and now - last < float(cooldown_seconds):
            cooling.append(clip)
        else:
            ready.append(clip)
    cooling.sort(key=lambda c: played.get(c.pool_id, 0.0))
    return ready + cooling


def note_played(channel_id: str, pool_id: str, *, now: float) -> None:
    with _LOCK:
        history = _PLAYED.setdefault(str(channel_id), OrderedDict())
        history.pop(pool_id, None)
        history[pool_id] = float(now)
        while len(history) > _HISTORY_LIMIT:
            history.popitem(last=False)


def filler_pool_health(settings: Any, data_dir: Path) -> Dict[str, Any]:
    """Counts and one sentence for Admin → Live status. No file names."""
    roots = filler_roots(settings)
    if not roots:
        return {
            "ok": False,
            "configured": False,
            "mounted": 0,
            "clips": 0,
            "message": "No filler folder is configured.",
        }
    missing = [str(r) for r in roots if not r.is_dir()]
    mounted = len(roots) - len(missing)
    clips = clips_for_channel(get_filler_pool(settings, data_dir), settings) if mounted else []
    total_ms = sum(c.duration_ms for c in clips)
    if missing and not clips:
        message = (
            "Filler pool empty or not mounted: Projectionist cannot see "
            + ", ".join(missing)
            + ". Mount that folder into this container."
        )
    elif not clips:
        message = "Filler pool empty: the folder has no video of 1 second to 15 minutes."
    else:
        message = f"{len(clips)} clip(s), {round(total_ms / 60000)} min in the filler pool."
    return {
        "ok": bool(clips),
        "configured": True,
        "mounted": mounted,
        "missing": missing,
        "clips": len(clips),
        "total_duration_ms": total_ms,
        "message": message,
    }
