"""Host preroll bumpers for Play movies and Live movie starts.

Media lives on the host (Unraid default ``/mnt/user/data/media/preroll``),
bind-mounted into the container at ``/preroll``. Every movie play draws a
**random** trailer from that library. Live draws one only when the guide says
a movie is starting or about to air — not on every tune, and not before a
show. Each client picks on its own. There is no shared preroll clock.
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

_VIDEO_EXTS = frozenset({".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi"})
_AUDIO_EXTS = frozenset({".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac"})
_SAFE_ID = re.compile(r"^[a-f0-9]{8,64}$")
_CACHE_TTL_S = 30.0
_LOG_EVERY_S = 3600.0

_cache_lock = threading.Lock()
_clip_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
_refreshing: set = set()
_last_204_log: Dict[str, float] = {}

# Container + common host-path fallbacks when the bind is missing in tests.
_DEFAULT_CANDIDATES = (
    "/preroll",
    "/mnt/user/data/media/preroll",
    "/data/media/preroll",
)


def preroll_roots_from_env(environ: Optional[Any] = None) -> List[Path]:
    """Resolve searchable preroll roots (env first, then defaults that exist)."""
    env = environ if environ is not None else os.environ
    roots: List[Path] = []
    raw = str(env.get("PROJECTIONIST_PREROLL_MEDIA") or "").strip()
    if raw:
        roots.append(Path(raw))
    for candidate in _DEFAULT_CANDIDATES:
        path = Path(candidate)
        if path not in roots:
            roots.append(path)
    return roots


def resolve_preroll_root(environ: Optional[Any] = None) -> Optional[Path]:
    for root in preroll_roots_from_env(environ):
        try:
            if root.is_dir():
                return root.resolve()
        except OSError:
            continue
    return None


def _iter_media_files(root: Path, *, exts: frozenset) -> Iterable[Path]:
    try:
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.name.startswith("."):
                continue
            if path.suffix.lower() in exts:
                yield path
    except OSError as exc:
        logger.warning("preroll scan failed under %s: %s", root, exc)


def _clip_root(base: Path, clips: str) -> Tuple[Optional[Path], str]:
    """Resolve the folder this block draws from. Missing subfolder is empty."""
    choice = str(clips or "").strip()
    if not choice:
        return base, ""
    try:
        chosen = (base / choice).resolve()
        chosen.relative_to(base.resolve())
    except (OSError, ValueError):
        return None, "unreadable"
    try:
        if not chosen.is_dir():
            return chosen, "empty"
    except OSError:
        return None, "unreadable"
    return chosen, ""


def _scan_videos(scan_root: Path, *, id_root: Optional[Path] = None) -> Dict[str, Any]:
    found = 0
    readable = 0
    error = ""
    items: List[Dict[str, Any]] = []
    id_base = id_root if id_root is not None else scan_root
    try:
        for path in sorted(scan_root.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            if path.suffix.lower() not in _VIDEO_EXTS:
                continue
            found += 1
            try:
                if not os.access(path, os.R_OK):
                    continue
                with path.open("rb") as handle:
                    handle.read(1)
            except OSError:
                continue
            readable += 1
            items.append(
                {
                    "id": asset_id_for_path(path, root=id_base),
                    "path": path,
                    "title": path.stem.replace("_", " ").replace("-", " ").strip() or "Preroll",
                    "media_type": "video",
                    "content_type": mimetypes.guess_type(str(path))[0] or "video/mp4",
                }
            )
    except OSError as exc:
        error = str(exc)[:200]
        logger.warning("preroll scan failed under %s: %s", scan_root, exc)
    return {
        "items": items,
        "files_found": found,
        "files_readable": readable,
        "error": error,
        "scanned_at": time.time(),
    }


def _cache_key(root: Path, clips: str) -> Tuple[str, str]:
    return (str(root), str(clips or ""))


def _refresh_cache(root: Path, clips: str, scan_root: Path) -> None:
    key = _cache_key(root, clips)
    try:
        scanned = _scan_videos(scan_root, id_root=root)
        with _cache_lock:
            _clip_cache[key] = scanned
    finally:
        with _cache_lock:
            _refreshing.discard(key)


def cached_preroll_videos(
    root: Path,
    *,
    clips: str = "",
    wait: bool = False,
) -> Dict[str, Any]:
    """Clip list for this folder. A waiting film uses the last scan."""
    scan_root, miss = _clip_root(root, clips)
    if scan_root is None:
        return {
            "items": [],
            "files_found": 0,
            "files_readable": 0,
            "error": "unreadable",
            "scanned_at": time.time(),
            "reason": miss or "unreadable",
        }
    if miss == "empty":
        return {
            "items": [],
            "files_found": 0,
            "files_readable": 0,
            "error": "",
            "scanned_at": time.time(),
            "reason": "empty",
        }
    key = _cache_key(root, clips)
    now = time.time()
    with _cache_lock:
        cached = _clip_cache.get(key)
        stale = cached is None or (now - float(cached.get("scanned_at") or 0)) > _CACHE_TTL_S
        already = key in _refreshing
    if cached is None or wait:
        scanned = _scan_videos(scan_root, id_root=root)
        with _cache_lock:
            _clip_cache[key] = scanned
        return scanned
    if stale and not already:
        with _cache_lock:
            _refreshing.add(key)
        thread = threading.Thread(
            target=_refresh_cache,
            args=(root, clips, scan_root),
            name="preroll-scan",
            daemon=True,
        )
        thread.start()
    return cached


def list_preroll_subfolders(root: Optional[Path] = None) -> List[str]:
    base = root or resolve_preroll_root()
    if base is None:
        return []
    names: List[str] = []
    try:
        for path in sorted(base.iterdir()):
            if path.is_dir() and not path.name.startswith("."):
                names.append(path.name)
    except OSError:
        return []
    return names


def preroll_folder_status(*, clips: str = "", root: Optional[Path] = None) -> Dict[str, Any]:
    """Resolved folder, clip counts, last scan, and the last error."""
    base = root if root is not None else resolve_preroll_root()
    if base is None:
        return {
            "folder": "",
            "files_found": 0,
            "files_readable": 0,
            "last_scan_at": 0.0,
            "last_scan_error": "no folder",
            "subfolders": [],
        }
    scanned = cached_preroll_videos(base, clips=clips, wait=True)
    return {
        "folder": str(base),
        "files_found": int(scanned.get("files_found") or 0),
        "files_readable": int(scanned.get("files_readable") or 0),
        "last_scan_at": float(scanned.get("scanned_at") or 0.0),
        "last_scan_error": str(scanned.get("error") or ""),
        "subfolders": list_preroll_subfolders(base),
    }


def log_preroll_204(reason: str, *, context: str) -> None:
    """One INFO line per hour for each 204 reason."""
    key = f"{context}:{reason}"
    now = time.time()
    last = _last_204_log.get(key, 0.0)
    if now - last < _LOG_EVERY_S:
        return
    _last_204_log[key] = now
    logger.info("preroll next 204 context=%s reason=%s", context, reason)


def preroll_needs_attention(settings: Any) -> bool:
    """Play is on and no clip is readable."""
    play = getattr(getattr(settings, "preroll", None), "play", None)
    if play is None or not bool(getattr(play, "enabled", True)):
        return False
    status = preroll_folder_status(clips=str(getattr(play, "clips", "") or ""))
    return int(status.get("files_readable") or 0) <= 0


def clear_preroll_cache() -> None:
    with _cache_lock:
        _clip_cache.clear()
        _refreshing.clear()
    _last_204_log.clear()


def asset_id_for_path(path: Path, *, root: Path) -> str:
    try:
        rel = str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        rel = str(path.resolve())
    return hashlib.sha256(rel.encode("utf-8")).hexdigest()[:24]


def list_preroll_videos(root: Optional[Path] = None) -> List[Dict[str, Any]]:
    base = root or resolve_preroll_root()
    if base is None:
        return []
    out: List[Dict[str, Any]] = []
    for path in _iter_media_files(base, exts=_VIDEO_EXTS):
        aid = asset_id_for_path(path, root=base)
        out.append(
            {
                "id": aid,
                "path": path,
                "title": path.stem.replace("_", " ").replace("-", " ").strip() or "Preroll",
                "media_type": "video",
                "content_type": mimetypes.guess_type(str(path))[0] or "video/mp4",
            }
        )
    return out


def list_preroll_audio(root: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Audio under preroll (muzak / weather beds), including weather/ subfolders."""
    base = root or resolve_preroll_root()
    if base is None:
        return []
    out: List[Dict[str, Any]] = []
    for path in _iter_media_files(base, exts=_AUDIO_EXTS):
        aid = asset_id_for_path(path, root=base)
        out.append(
            {
                "id": aid,
                "path": path,
                "title": path.stem.replace("_", " ").replace("-", " ").strip() or "Bed",
                "media_type": "audio",
                "content_type": mimetypes.guess_type(str(path))[0] or "audio/mpeg",
            }
        )
    return out


def choose_preroll_video(
    items: Sequence[Dict[str, Any]],
    *,
    rng: Optional[random.Random] = None,
    exclude_ids: Optional[Sequence[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Uniform random bumper. Never pinned to the first file or a shared clock."""
    pool_src = [item for item in items if item.get("id")]
    if not pool_src:
        return None
    exclude = {str(x) for x in (exclude_ids or []) if x}
    pool = [item for item in pool_src if str(item["id"]) not in exclude] or list(pool_src)
    picker = rng if rng is not None else random.SystemRandom()
    chosen = picker.choice(pool)
    return {
        "id": chosen["id"],
        "title": chosen.get("title") or "Preroll",
        "media_type": "video",
        "url": f"/api/preroll/asset/{chosen['id']}",
        "content_type": chosen.get("content_type") or "video/mp4",
    }


def _block_for_context(settings: Any, context: str) -> Any:
    preroll = getattr(settings, "preroll", None) if settings is not None else None
    if preroll is None:
        return None
    if context == "live":
        return getattr(preroll, "live", None)
    return getattr(preroll, "play", None)


def pick_preroll(
    *,
    context: str = "movie",
    root: Optional[Path] = None,
    rng: Optional[random.Random] = None,
    exclude_ids: Optional[Sequence[str]] = None,
    settings: Any = None,
    clips: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Random video bumper for this client.

    ``movie`` and ``live`` draw from the matching block's clip choice.
    Callers decide whether Live should ask: only when a movie is starting.
    Each call is independent — a later play of the same title can lead with
    a different trailer.
    """
    item, _reason = choose_preroll(
        context=context,
        root=root,
        rng=rng,
        exclude_ids=exclude_ids,
        settings=settings,
        clips=clips,
    )
    return item


def choose_preroll(
    *,
    context: str = "movie",
    root: Optional[Path] = None,
    rng: Optional[random.Random] = None,
    exclude_ids: Optional[Sequence[str]] = None,
    settings: Any = None,
    clips: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Pick a clip, or name why there is none: off, no_folder, empty, unreadable."""
    ctx = str(context or "movie").strip().lower()
    block = _block_for_context(settings, ctx)
    if block is not None and not bool(getattr(block, "enabled", True)):
        return None, "off"
    clip_choice = clips if clips is not None else str(getattr(block, "clips", "") or "")
    base = root if root is not None else resolve_preroll_root()
    if base is None:
        return None, "no_folder"
    if root is not None and settings is None and clips is None:
        videos = list_preroll_videos(root)
        item = choose_preroll_video(videos, rng=rng, exclude_ids=exclude_ids)
        return (item, None) if item is not None else (None, "empty")
    scanned = cached_preroll_videos(base, clips=clip_choice, wait=False)
    if scanned.get("reason") in {"empty", "unreadable"} and not scanned.get("items"):
        if scanned.get("reason") == "unreadable" or scanned.get("error"):
            return None, "unreadable"
        return None, "empty"
    if scanned.get("error") and not scanned.get("items"):
        return None, "unreadable"
    found = int(scanned.get("files_found") or 0)
    readable = int(scanned.get("files_readable") or 0)
    if found and not readable:
        return None, "unreadable"
    if not readable:
        return None, "empty"
    item = choose_preroll_video(scanned.get("items") or [], rng=rng, exclude_ids=exclude_ids)
    if item is None:
        return None, "empty"
    if block is not None and ctx != "live":
        item = dict(item)
        item["can_skip"] = bool(getattr(block, "members_can_skip", False))
    return item, None


def resolve_asset(
    asset_id: str,
    *,
    root: Optional[Path] = None,
    extra_roots: Optional[Sequence[Path]] = None,
) -> Optional[Dict[str, Any]]:
    aid = str(asset_id or "").strip().lower()
    if not _SAFE_ID.match(aid):
        return None
    bases: List[Path] = []
    base = root or resolve_preroll_root()
    if base is not None:
        bases.append(base)
    for extra in extra_roots or []:
        if extra is None:
            continue
        try:
            resolved = Path(extra).resolve()
        except OSError:
            continue
        if resolved.is_dir() and resolved not in bases:
            bases.append(resolved)
    if not bases:
        return None
    for scan_root in bases:
        for collection in (list_preroll_videos(scan_root), list_preroll_audio(scan_root)):
            for item in collection:
                if item["id"] == aid:
                    return item
    return None
