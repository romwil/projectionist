"""Scrubber preview thumbnails (trickplay): Plex BIF cache + ffmpeg sprite sheets.

Two sources, one playback API:

1. **Plex BIF:** when a Plex part has preview thumbnails (``/library/parts/{partId}/indexes/sd``),
   download once, parse and validate the BIF binary index server-side, and cache
   ``source.bif`` + ``manifest.json`` under ``<data_dir>/trickplay/<slug>/``.
   Frames are served on demand by byte range without exploding thousands of tiny
   files onto disk.
2. **Engine / no-BIF sprite sheets:** a low-priority idle scheduler task runs
   ``ffmpeg`` through the shared background media slot to render 10×10 JPEG
   sprite sheets (one 240 px wide frame every 10 s, q≈70, ~1–3 MB per film)
   whenever a title is first played or added — and **never** while anyone is
   watching or transcoding.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

from projectionist.library.playback import PlaybackError, validate_rating_key

logger = logging.getLogger(__name__)

TASK_NAME = "trickplay_thumbs"
TRICKPLAY_DIRNAME = "trickplay"
MANIFEST_NAME = "manifest.json"
BIF_FILENAME = "source.bif"
NO_BIF_MARKER = ".no_bif"
QUEUE_NAME = "queue.json"

BIF_MAGIC = b"\x89BIF\r\n\x1a\n"
BIF_HEADER_SIZE = 64
BIF_SENTINEL = 0xFFFFFFFF
BIF_DEFAULT_MULTIPLIER_MS = 1000
BIF_MAX_FRAMES = 100_000

SPRITE_INTERVAL_S = 10
SPRITE_INTERVAL_MS = SPRITE_INTERVAL_S * 1000
SPRITE_TILE_WIDTH = 240
SPRITE_DEFAULT_HEIGHT = 135
SPRITE_COLS = 10
SPRITE_ROWS = 10
SPRITE_FRAMES_PER_SHEET = SPRITE_COLS * SPRITE_ROWS
SPRITE_JPEG_QSCALE = 6  # ffmpeg MJPEG qscale 6 ≈ JPEG quality 70 (~1–3 MB/film)
SPRITE_TIMEOUT_S = 14 * 60

NO_BIF_TTL_S = 24 * 60 * 60
QUEUE_LIMIT = 500
_ARRIVAL_LOOKBACK_S = 14 * 24 * 3600
_ARRIVAL_SCAN = 200
_PRIORITY_REASONS = frozenset({"play"})
_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SHEET_FILE_RE = re.compile(r"^sheet_(\d{4})\.jpg$")

_LOCK = threading.Lock()
_kicker: Optional[Callable[[], None]] = None


class BifParseError(ValueError):
    """Raised when a BIF archive is malformed, truncated, or out of bounds."""


@dataclass(frozen=True)
class ParsedBif:
    """Validated Roku/Plex BIF index."""

    version: int
    multiplier_ms: int
    interval_ms: int
    timestamps_ms: Tuple[int, ...]
    offsets: Tuple[Tuple[int, int], ...]  # (byte_offset, byte_length)
    width: int
    height: int

    @property
    def count(self) -> int:
        return len(self.offsets)


def _jpeg_dimensions(data: bytes) -> Tuple[int, int]:
    """Read (width, height) from a JPEG SOF marker without external libraries."""
    if len(data) < 4 or data[0] != 0xFF or data[1] != 0xD8:
        return SPRITE_TILE_WIDTH, SPRITE_DEFAULT_HEIGHT
    pos = 2
    end = len(data)
    sof_markers = {
        0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
    }
    while pos + 3 < end:
        while pos < end and data[pos] != 0xFF:
            pos += 1
        while pos < end and data[pos] == 0xFF:
            pos += 1
        if pos >= end:
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if pos + 2 > end:
            break
        seg_len = struct.unpack_from(">H", data, pos)[0]
        if seg_len < 2 or pos + seg_len > end:
            break
        if marker in sof_markers and seg_len >= 7:
            height, width = struct.unpack_from(">HH", data, pos + 3)
            if width > 0 and height > 0:
                return int(width), int(height)
            break
        pos += seg_len
    return SPRITE_TILE_WIDTH, SPRITE_DEFAULT_HEIGHT


def parse_bif(data: bytes) -> ParsedBif:
    """Parse and strictly validate a Roku/Plex BIF binary buffer."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise BifParseError("BIF payload must be bytes")
    buf = bytes(data)
    total_len = len(buf)
    if total_len < BIF_HEADER_SIZE:
        raise BifParseError("BIF file is smaller than the 64-byte header")
    if buf[:8] != BIF_MAGIC:
        raise BifParseError("Invalid BIF magic header")

    version, count, raw_multiplier = struct.unpack_from("<III", buf, 8)
    if version != 0:
        raise BifParseError(f"Unsupported BIF version: {version}")
    if count == 0:
        raise BifParseError("BIF archive contains zero images")
    if count > BIF_MAX_FRAMES:
        raise BifParseError(f"BIF image count exceeds limit ({count})")

    multiplier_ms = int(raw_multiplier) if raw_multiplier > 0 else BIF_DEFAULT_MULTIPLIER_MS
    index_bytes = (count + 1) * 8
    index_end = BIF_HEADER_SIZE + index_bytes
    if index_end > total_len:
        raise BifParseError("BIF index table is truncated")

    entries: List[Tuple[int, int]] = []
    for i in range(count + 1):
        ts, offset = struct.unpack_from("<II", buf, BIF_HEADER_SIZE + i * 8)
        entries.append((int(ts), int(offset)))

    sentinel_ts, sentinel_offset = entries[count]
    if sentinel_ts != BIF_SENTINEL:
        raise BifParseError("BIF index is missing the 0xFFFFFFFF sentinel entry")
    if sentinel_offset > total_len:
        raise BifParseError("BIF sentinel offset exceeds file length")

    timestamps_ms: List[int] = []
    offsets: List[Tuple[int, int]] = []
    for i in range(count):
        ts, start = entries[i]
        next_start = entries[i + 1][1]
        if start < index_end:
            raise BifParseError(f"BIF frame {i} offset {start} overlaps header/index")
        if next_start <= start:
            raise BifParseError(f"BIF frame {i} has non-increasing offset ({start} -> {next_start})")
        if next_start > total_len:
            raise BifParseError(f"BIF frame {i} end offset {next_start} exceeds file length")
        timestamps_ms.append(ts * multiplier_ms)
        offsets.append((start, next_start - start))

    deltas = [
        timestamps_ms[i + 1] - timestamps_ms[i]
        for i in range(count - 1)
        if timestamps_ms[i + 1] > timestamps_ms[i]
    ]
    if deltas:
        deltas_sorted = sorted(deltas)
        interval_ms = int(deltas_sorted[len(deltas_sorted) // 2])
    else:
        interval_ms = multiplier_ms

    first_off, first_len = offsets[0]
    width, height = _jpeg_dimensions(buf[first_off : first_off + first_len])
    return ParsedBif(
        version=int(version),
        multiplier_ms=multiplier_ms,
        interval_ms=max(1, interval_ms),
        timestamps_ms=tuple(timestamps_ms),
        offsets=tuple(offsets),
        width=width,
        height=height,
    )


def build_bif(
    frames: Sequence[bytes],
    *,
    multiplier_ms: int = 1000,
    step: int = 1,
    timestamps: Optional[Sequence[int]] = None,
    version: int = 0,
) -> bytes:
    """Build a spec-compliant BIF binary archive from raw JPEG frames."""
    frame_list = [bytes(frame) for frame in frames]
    count = len(frame_list)
    header = bytearray(BIF_HEADER_SIZE)
    header[0:8] = BIF_MAGIC
    struct.pack_into("<III", header, 8, int(version), count, int(multiplier_ms))

    index_end = BIF_HEADER_SIZE + (count + 1) * 8
    offset = index_end
    index = bytearray()
    for i, frame in enumerate(frame_list):
        ts = int(timestamps[i]) if timestamps is not None else i * max(1, int(step))
        index.extend(struct.pack("<II", ts, offset))
        offset += len(frame)
    index.extend(struct.pack("<II", BIF_SENTINEL, offset))
    return bytes(header) + bytes(index) + b"".join(frame_list)


def trickplay_root(data_dir: Path) -> Path:
    return Path(data_dir) / TRICKPLAY_DIRNAME


def _safe_key_slug(rating_key: str) -> str:
    raw = str(rating_key or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw or raw in {".", ".."}:
        raise PlaybackError("That library key is not valid.", status_code=400)
    key = validate_rating_key(raw)
    if _SAFE_SLUG_RE.fullmatch(key):
        return key
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return f"k-{digest}"


def title_trickplay_dir(data_dir: Path, rating_key: str) -> Path:
    """Return a path strictly contained within ``<data_dir>/trickplay/``."""
    slug = _safe_key_slug(rating_key)
    root = trickplay_root(data_dir).resolve()
    target = (root / slug).resolve()
    try:
        inside = target.is_relative_to(root)
    except AttributeError:
        inside = str(target).startswith(str(root) + os.sep)
    if not inside or target == root:
        raise PlaybackError("Invalid trickplay path.", status_code=400)
    return target


def _write_atomic_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _write_atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    encoded = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    _write_atomic_bytes(path, encoded)


def _is_uniform_timestamps(timestamps_ms: Sequence[int], interval_ms: int) -> bool:
    if len(timestamps_ms) <= 1:
        return True
    start = int(timestamps_ms[0])
    for idx, ts in enumerate(timestamps_ms):
        if abs(int(ts) - (start + idx * interval_ms)) > max(50, interval_ms // 20):
            return False
    return True


def save_bif_cache(data_dir: Path, rating_key: str, raw_bif: bytes) -> Dict[str, Any]:
    """Validate, cache, and index a Plex BIF archive under ``<data_dir>/trickplay/``."""
    parsed = parse_bif(raw_bif)
    target_dir = title_trickplay_dir(data_dir, rating_key)
    target_dir.mkdir(parents=True, exist_ok=True)
    _write_atomic_bytes(target_dir / BIF_FILENAME, bytes(raw_bif))

    uniform = _is_uniform_timestamps(parsed.timestamps_ms, parsed.interval_ms)
    manifest: Dict[str, Any] = {
        "version": 1,
        "rating_key": validate_rating_key(rating_key),
        "kind": "bif",
        "mode": "frames",
        "interval_ms": parsed.interval_ms,
        "start_ms": int(parsed.timestamps_ms[0]) if parsed.timestamps_ms else 0,
        "count": parsed.count,
        "width": parsed.width,
        "height": parsed.height,
        "cols": 1,
        "rows": 1,
        "sheet_count": 0,
        "frames_per_sheet": 1,
        "uniform": uniform,
        "timestamps_ms": [] if uniform else list(parsed.timestamps_ms),
        "offsets": [[off, length] for off, length in parsed.offsets],
        "updated_at": time.time(),
    }
    _write_atomic_json(target_dir / MANIFEST_NAME, manifest)
    no_bif = target_dir / NO_BIF_MARKER
    if no_bif.exists():
        try:
            no_bif.unlink()
        except OSError:
            pass
    return manifest


def load_trickplay_manifest(data_dir: Path, rating_key: str) -> Optional[Dict[str, Any]]:
    """Load the validated manifest for ``rating_key``, or ``None`` if absent/corrupt."""
    try:
        target_dir = title_trickplay_dir(data_dir, rating_key)
    except PlaybackError:
        return None
    manifest_path = target_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    kind = str(data.get("kind") or "")
    count = int(data.get("count") or 0)
    if kind not in {"bif", "sprite"} or count <= 0:
        return None
    if kind == "bif" and not (target_dir / BIF_FILENAME).is_file():
        return None
    if kind == "sprite":
        sheets = data.get("sheets")
        if not isinstance(sheets, list) or not sheets:
            return None
        first_sheet = target_dir / str(sheets[0])
        if not first_sheet.is_file():
            return None
    return data


def public_thumbs_index(
    manifest: Optional[Mapping[str, Any]],
    session_id: str,
) -> Dict[str, Any]:
    """Client-safe index payload for ``GET /api/playback/{session}/thumbs``."""
    sid = quote(str(session_id or ""), safe="")
    if not manifest:
        return {
            "available": False,
            "kind": None,
            "mode": None,
            "interval_ms": 0,
            "start_ms": 0,
            "count": 0,
            "width": 0,
            "height": 0,
            "cols": 0,
            "rows": 0,
            "sheet_count": 0,
            "frames_per_sheet": 0,
            "frame_url_template": "",
            "sheet_url_template": "",
        }

    kind = str(manifest.get("kind") or "")
    mode = "sprite" if kind == "sprite" else "frames"
    payload: Dict[str, Any] = {
        "available": True,
        "kind": kind,
        "mode": mode,
        "interval_ms": int(manifest.get("interval_ms") or 0),
        "start_ms": int(manifest.get("start_ms") or 0),
        "count": int(manifest.get("count") or 0),
        "width": int(manifest.get("width") or SPRITE_TILE_WIDTH),
        "height": int(manifest.get("height") or SPRITE_DEFAULT_HEIGHT),
        "cols": int(manifest.get("cols") or (SPRITE_COLS if mode == "sprite" else 1)),
        "rows": int(manifest.get("rows") or (SPRITE_ROWS if mode == "sprite" else 1)),
        "sheet_count": int(manifest.get("sheet_count") or 0),
        "frames_per_sheet": int(manifest.get("frames_per_sheet") or 1),
        "frame_url_template": f"/api/playback/{sid}/thumbs/{{n}}.jpg" if mode == "frames" else "",
        "sheet_url_template": (
            f"/api/playback/{sid}/thumbs/sheet/{{s}}.jpg" if mode == "sprite" else ""
        ),
    }
    timestamps = manifest.get("timestamps_ms")
    if isinstance(timestamps, list) and timestamps:
        payload["timestamps_ms"] = [int(ts) for ts in timestamps]
    return payload


def read_bif_frame(data_dir: Path, rating_key: str, frame_index: int) -> Optional[bytes]:
    """Read one JPEG frame by index from a cached BIF archive."""
    if not isinstance(frame_index, int) or isinstance(frame_index, bool) or frame_index < 0:
        return None
    manifest = load_trickplay_manifest(data_dir, rating_key)
    if not manifest or manifest.get("kind") != "bif":
        return None
    offsets = manifest.get("offsets")
    if not isinstance(offsets, list) or frame_index >= len(offsets):
        return None
    entry = offsets[frame_index]
    if not isinstance(entry, list) or len(entry) != 2:
        return None
    start, length = int(entry[0]), int(entry[1])
    if start < BIF_HEADER_SIZE or length <= 0:
        return None
    bif_path = title_trickplay_dir(data_dir, rating_key) / BIF_FILENAME
    try:
        with bif_path.open("rb") as handle:
            handle.seek(start)
            chunk = handle.read(length)
            return chunk if len(chunk) == length else None
    except OSError:
        return None


def read_sprite_sheet(data_dir: Path, rating_key: str, sheet_index: int) -> Optional[Path]:
    """Return the validated filesystem path for sprite sheet ``sheet_index``."""
    if not isinstance(sheet_index, int) or isinstance(sheet_index, bool) or sheet_index < 0:
        return None
    manifest = load_trickplay_manifest(data_dir, rating_key)
    if not manifest or manifest.get("kind") != "sprite":
        return None
    sheets = manifest.get("sheets")
    if not isinstance(sheets, list) or sheet_index >= len(sheets):
        return None
    filename = str(sheets[sheet_index] or "")
    if not _SHEET_FILE_RE.fullmatch(filename):
        return None
    target_dir = title_trickplay_dir(data_dir, rating_key)
    sheet_path = (target_dir / filename).resolve()
    try:
        inside = sheet_path.is_relative_to(target_dir.resolve())
    except AttributeError:
        inside = str(sheet_path).startswith(str(target_dir.resolve()) + os.sep)
    if not inside or not sheet_path.is_file():
        return None
    return sheet_path


def _has_fresh_no_bif_marker(target_dir: Path, *, now: Optional[float] = None) -> bool:
    marker = target_dir / NO_BIF_MARKER
    if not marker.is_file():
        return False
    stamp = time.time() if now is None else float(now)
    try:
        age = stamp - marker.stat().st_mtime
    except OSError:
        return False
    return age < NO_BIF_TTL_S


def _mark_no_bif(target_dir: Path) -> None:
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / NO_BIF_MARKER).write_text("0\n", encoding="utf-8")
    except OSError:
        logger.debug("trickplay could not write no-bif marker", exc_info=True)


def ensure_plex_bif(
    settings: Any,
    data_dir: Path,
    rating_key: str,
    *,
    part_id: str = "",
    plex_indexes: str = "",
    fetch_bif: Optional[Callable[[str], Optional[bytes]]] = None,
    lookup_part: Optional[Callable[[str], Optional[Dict[str, str]]]] = None,
) -> Optional[Dict[str, Any]]:
    """Return cached trickplay manifest or fetch and cache a Plex BIF if present."""
    existing = load_trickplay_manifest(data_dir, rating_key)
    if existing is not None:
        return existing

    try:
        target_dir = title_trickplay_dir(data_dir, rating_key)
    except PlaybackError:
        return None

    if _has_fresh_no_bif_marker(target_dir):
        return None

    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    plex_token = str(getattr(settings, "plex_token", "") or "").strip()
    if fetch_bif is None and (not plex_url or not plex_token):
        return None

    resolved_part_id = str(part_id or "").strip()
    resolved_indexes = str(plex_indexes or "").strip().lower()

    if not resolved_part_id:
        try:
            if lookup_part is not None:
                info = lookup_part(rating_key)
            else:
                from projectionist.circuit_breaker import is_host_circuit_open
                from projectionist.connectors.plex import PlexClient

                if is_host_circuit_open(plex_url):
                    return None
                info = PlexClient(plex_url, plex_token, timeout=10).part_index_info(rating_key)
        except Exception:  # noqa: BLE001
            logger.debug("trickplay part lookup failed for %s", rating_key, exc_info=True)
            return None
        if not isinstance(info, dict):
            _mark_no_bif(target_dir)
            return None
        resolved_part_id = str(info.get("part_id") or "").strip()
        resolved_indexes = str(info.get("indexes") or "").strip().lower()

    if not resolved_part_id or not resolved_part_id.isdigit():
        _mark_no_bif(target_dir)
        return None
    if resolved_indexes in {"none", "0", "false"}:
        _mark_no_bif(target_dir)
        return None

    try:
        if fetch_bif is not None:
            raw = fetch_bif(resolved_part_id)
        else:
            from projectionist.circuit_breaker import is_host_circuit_open
            from projectionist.connectors.plex import PlexClient

            if is_host_circuit_open(plex_url):
                return None
            raw = PlexClient(plex_url, plex_token, timeout=20).fetch_part_bif(resolved_part_id)
    except Exception:  # noqa: BLE001
        logger.debug("trickplay BIF fetch failed for %s part=%s", rating_key, resolved_part_id, exc_info=True)
        return None

    if not raw:
        _mark_no_bif(target_dir)
        return None

    try:
        return save_bif_cache(data_dir, rating_key, raw)
    except BifParseError as error:
        logger.warning("trickplay ignored malformed Plex BIF for %s: %s", rating_key, error)
        _mark_no_bif(target_dir)
        return None


def sprite_ffmpeg_command(source_path: Path, output_pattern: Path, *, ffmpeg: str = "ffmpeg") -> List[str]:
    """Build the ffmpeg command for 10×10 240 px sprite sheets at 1 frame / 10 s."""
    vf = (
        f"fps=1/{SPRITE_INTERVAL_S},"
        f"scale={SPRITE_TILE_WIDTH}:-2:flags=fast_bilinear,"
        f"tile={SPRITE_COLS}x{SPRITE_ROWS}"
    )
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-y",
        # Decode keyframes only: 20-50x faster on 4K HEVC/10-bit files while
        # producing crisp 10-second preview frames without 840s timeouts.
        "-skip_frame",
        "nokey",
        "-i",
        str(source_path),
        "-an",
        "-sn",
        "-dn",
        "-vf",
        vf,
        "-q:v",
        str(SPRITE_JPEG_QSCALE),
        "-start_number",
        "0",
        str(output_pattern),
    ]


def generate_sprite_sheets(
    source_path: Path,
    data_dir: Path,
    rating_key: str,
    *,
    duration_ms: int = 0,
    runner: Callable[..., Any] = subprocess.run,
    ffmpeg: str = "ffmpeg",
) -> Dict[str, Any]:
    """Generate 10×10 JPEG sprite sheets via ``ffmpeg`` on the shared low-priority slot."""
    from projectionist.engine.media_slot import run_media_tool

    src = Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"Media file not found for trickplay: {src}")

    target_dir = title_trickplay_dir(data_dir, rating_key)
    target_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix=".work-", dir=str(target_dir)))
    try:
        pattern = work_dir / "sheet_%04d.jpg"
        argv = sprite_ffmpeg_command(src, pattern, ffmpeg=ffmpeg)
        result = run_media_tool(
            argv,
            runner,
            capture_output=True,
            text=True,
            timeout=SPRITE_TIMEOUT_S,
            check=False,
        )
        returncode = int(getattr(result, "returncode", 1))
        if returncode != 0:
            raise RuntimeError(f"ffmpeg sprite generation failed (exit {returncode})")

        produced = sorted(
            p for p in work_dir.iterdir() if p.is_file() and _SHEET_FILE_RE.fullmatch(p.name)
        )
        if not produced:
            raise RuntimeError("ffmpeg sprite generation produced no sheets")

        sheet_w, sheet_h = _jpeg_dimensions(produced[0].read_bytes())
        tile_w = max(1, sheet_w // SPRITE_COLS) if sheet_w >= SPRITE_COLS else SPRITE_TILE_WIDTH
        tile_h = max(1, sheet_h // SPRITE_ROWS) if sheet_h >= SPRITE_ROWS else SPRITE_DEFAULT_HEIGHT

        # Remove any stale sheets from a previous run before moving new ones in.
        for old in list(target_dir.iterdir()):
            if old.is_file() and _SHEET_FILE_RE.fullmatch(old.name):
                try:
                    old.unlink()
                except OSError:
                    pass

        sheet_names: List[str] = []
        for sheet_file in produced:
            dest = target_dir / sheet_file.name
            os.replace(sheet_file, dest)
            sheet_names.append(sheet_file.name)

        max_frames = len(sheet_names) * SPRITE_FRAMES_PER_SHEET
        if int(duration_ms or 0) > 0:
            expected = max(1, math.ceil(int(duration_ms) / SPRITE_INTERVAL_MS))
            frame_count = min(max_frames, expected)
        else:
            frame_count = max_frames

        manifest: Dict[str, Any] = {
            "version": 1,
            "rating_key": validate_rating_key(rating_key),
            "kind": "sprite",
            "mode": "sprite",
            "interval_ms": SPRITE_INTERVAL_MS,
            "start_ms": 0,
            "count": int(frame_count),
            "width": int(tile_w),
            "height": int(tile_h),
            "cols": SPRITE_COLS,
            "rows": SPRITE_ROWS,
            "sheet_count": len(sheet_names),
            "frames_per_sheet": SPRITE_FRAMES_PER_SHEET,
            "sheets": sheet_names,
            "updated_at": time.time(),
        }
        _write_atomic_json(target_dir / MANIFEST_NAME, manifest)
        return manifest
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _default_plex_active_sessions(settings: Any) -> Optional[int]:
    """Return active Plex session count, or ``None`` if Plex is configured but unreachable."""
    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    token = str(getattr(settings, "plex_token", "") or "").strip()
    if not plex_url or not token:
        return 0
    from projectionist.circuit_breaker import is_host_circuit_open
    from projectionist.connectors.plex import PlexClient

    if is_host_circuit_open(plex_url):
        return None
    try:
        return len(PlexClient(plex_url, token, timeout=5).active_sessions())
    except Exception:  # noqa: BLE001
        logger.debug("trickplay watching guard: Plex active_sessions unavailable", exc_info=True)
        return None


def anyone_watching_or_transcoding(
    settings: Any,
    *,
    plex_sessions_fn: Optional[Callable[[Any], Optional[int]]] = None,
    engine_sessions_fn: Optional[Callable[[], Sequence[Any]]] = None,
    library_sessions_fn: Optional[Callable[[], Sequence[Any]]] = None,
    play_active_fn: Optional[Callable[[], bool]] = None,
) -> bool:
    """True when anyone is watching or transcoding on Plex, Engine, or Library Play.

    Heavy background jobs (like ffmpeg sprite generation) must skip whenever
    this returns True. When Plex is configured and its session check errors out,
    this conservatively returns True so background work does not compete with
    an already-busy media server.
    """
    from projectionist.engine.media_slot import is_play_active
    from projectionist.engine.session import active_engine_sessions
    from projectionist.library.playback import active_library_sessions

    check_play = play_active_fn or is_play_active
    if check_play():
        return True

    check_engine = engine_sessions_fn or active_engine_sessions
    if len(check_engine()) > 0:
        return True

    check_library = library_sessions_fn or active_library_sessions
    if len(check_library()) > 0:
        return True

    check_plex = plex_sessions_fn or _default_plex_active_sessions
    plex_count = check_plex(settings)
    if plex_count is None:
        return True
    return int(plex_count) > 0


# ---------------------------------------------------------------------------
# Queue & scheduler helpers
# ---------------------------------------------------------------------------


def _queue_path(data_dir: Path) -> Path:
    return trickplay_root(data_dir) / QUEUE_NAME


def _read_queue_locked(data_dir: Path) -> List[str]:
    path = _queue_path(data_dir)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    for entry in raw:
        try:
            key = validate_rating_key(entry)
        except PlaybackError:
            continue
        if key not in out:
            out.append(key)
    return out[:QUEUE_LIMIT]


def _write_queue_locked(data_dir: Path, keys: Sequence[str]) -> None:
    path = _queue_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(list(keys)[:QUEUE_LIMIT]).encode("utf-8")
    _write_atomic_bytes(path, payload)


def enqueue_trickplay_titles(
    rating_keys: Sequence[str],
    *,
    data_dir: Path,
    reason: str = "play",
) -> List[str]:
    """Queue titles that do not yet have cached thumbnails. ``play`` goes to the front."""
    added: List[str] = []
    priority = reason in _PRIORITY_REASONS
    with _LOCK:
        queue = _read_queue_locked(data_dir)
        changed = False
        for raw_key in rating_keys:
            try:
                key = validate_rating_key(raw_key)
            except PlaybackError:
                continue
            if load_trickplay_manifest(data_dir, key) is not None:
                if key in queue:
                    queue.remove(key)
                    changed = True
                continue
            if key in queue:
                if priority and queue[0] != key:
                    queue.remove(key)
                    queue.insert(0, key)
                    changed = True
                continue
            if priority:
                queue.insert(0, key)
            else:
                queue.append(key)
            added.append(key)
            changed = True
        if len(queue) > QUEUE_LIMIT:
            queue = queue[:QUEUE_LIMIT]
            changed = True
        if changed:
            _write_queue_locked(data_dir, queue)
    return added


def install_trickplay_kicker(scheduler: Any, loop: Any) -> None:
    """Wire a non-blocking scheduler nudge when the trickplay queue gains work."""

    def kick() -> None:
        if loop is None or not getattr(loop, "is_running", lambda: False)():
            return

        def _start() -> None:
            try:
                scheduler.trigger_task_background(TASK_NAME)
            except Exception:  # noqa: BLE001
                logger.debug("trickplay kick failed", exc_info=True)

        try:
            loop.call_soon_threadsafe(_start)
        except RuntimeError:
            logger.debug("trickplay kick missed scheduler loop", exc_info=True)

    global _kicker
    _kicker = kick


def kick_trickplay() -> None:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    kicker = _kicker
    if kicker is None:
        return
    try:
        kicker()
    except Exception:  # noqa: BLE001
        logger.debug("trickplay kick failed", exc_info=True)


def note_trickplay_titles(
    rating_keys: Sequence[str],
    *,
    data_dir: Path,
    reason: str = "play",
    enabled: bool = True,
) -> List[str]:
    """Queue titles for background trickplay generation if enabled. Never raises."""
    if not enabled:
        return []
    try:
        return enqueue_trickplay_titles(rating_keys, data_dir=data_dir, reason=reason)
    except Exception:  # noqa: BLE001
        logger.debug("trickplay enqueue failed", exc_info=True)
        return []


def enqueue_recent_arrivals(
    db: Any,
    *,
    data_dir: Path,
    enabled: bool = True,
    limit: int = 40,
) -> List[str]:
    """Queue recently added movies and episodes for trickplay generation."""
    if not enabled or db is None or not hasattr(db, "connect"):
        return []
    cutoff = int(time.time()) - _ARRIVAL_LOOKBACK_S
    keys: List[str] = []
    try:
        with db.connect() as conn:
            movie_rows = conn.execute(
                """
                SELECT rating_key FROM library_items
                WHERE media_type = 'movie'
                  AND rating_key IS NOT NULL AND rating_key != ''
                  AND added_at IS NOT NULL AND added_at >= ?
                ORDER BY added_at DESC
                LIMIT ?
                """,
                (cutoff, _ARRIVAL_SCAN),
            ).fetchall()
            episode_rows = conn.execute(
                """
                SELECT rating_key FROM library_episodes
                WHERE rating_key IS NOT NULL AND rating_key != ''
                  AND added_at IS NOT NULL AND added_at >= ?
                ORDER BY added_at DESC
                LIMIT ?
                """,
                (cutoff, _ARRIVAL_SCAN),
            ).fetchall()
    except Exception:  # noqa: BLE001
        logger.debug("trickplay could not read recent arrivals", exc_info=True)
        return []
    for row in list(movie_rows) + list(episode_rows):
        try:
            raw = row["rating_key"]
        except (KeyError, IndexError, TypeError):
            raw = row[0] if row else ""
        try:
            key = validate_rating_key(raw)
        except PlaybackError:
            continue
        if key not in keys:
            keys.append(key)
    room = max(0, int(limit))
    candidates = [key for key in keys if load_trickplay_manifest(data_dir, key) is None][:room]
    return enqueue_trickplay_titles(candidates, data_dir=data_dir, reason="arrival")


def drain_trickplay_queue(
    *,
    db: Any,
    settings: Any,
    data_dir: Path,
    locate: Callable[[str], Any],
    should_stop: Callable[[], bool],
    limit: int = 1,
    is_watching: Optional[Callable[[Any], bool]] = None,
    runner: Callable[..., Any] = subprocess.run,
    ffmpeg: str = "ffmpeg",
    fetch_bif: Optional[Callable[[str], Optional[bytes]]] = None,
    lookup_part: Optional[Callable[[str], Optional[Dict[str, str]]]] = None,
) -> Dict[str, Any]:
    """Process up to ``limit`` queued titles, skipping whenever anyone is watching."""
    if not bool(getattr(getattr(settings, "engine", None), "trickplay_enabled", True)):
        return {"status": "disabled", "processed": 0, "has_more": False}

    watching_check = is_watching or anyone_watching_or_transcoding
    if should_stop():
        return {"status": "interrupted", "processed": 0, "has_more": True}
    if watching_check(settings):
        return {
            "status": "deferred",
            "reason": "active_playback",
            "processed": 0,
            "has_more": True,
        }

    with _LOCK:
        queue = _read_queue_locked(data_dir)
    if not queue:
        return {"status": "idle", "processed": 0, "has_more": False}

    processed = 0
    remaining = list(queue)
    for key in list(queue):
        if processed >= max(1, int(limit)):
            break
        if should_stop():
            return {"status": "interrupted", "processed": processed, "has_more": bool(remaining)}
        if watching_check(settings):
            return {
                "status": "deferred",
                "reason": "active_playback",
                "processed": processed,
                "has_more": bool(remaining),
            }

        if load_trickplay_manifest(data_dir, key) is not None:
            remaining = [k for k in remaining if k != key]
            continue

        # Prefer Plex BIF if already available (no ffmpeg needed).
        bif_manifest = ensure_plex_bif(
            settings,
            data_dir,
            key,
            fetch_bif=fetch_bif,
            lookup_part=lookup_part,
        )
        if bif_manifest is not None:
            remaining = [k for k in remaining if k != key]
            processed += 1
            continue

        # Otherwise generate sprite sheets from local media file.
        try:
            asset = locate(key)
        except Exception:  # noqa: BLE001
            logger.debug("trickplay locate failed for %s", key, exc_info=True)
            remaining = [k for k in remaining if k != key]
            continue

        local_path = str(getattr(asset, "local_path", "") or "").strip()
        if not local_path or not Path(local_path).is_file():
            remaining = [k for k in remaining if k != key]
            continue

        duration_ms = 0
        probe = getattr(asset, "probe", None)
        if probe is not None and getattr(probe, "duration_ms", None):
            duration_ms = int(probe.duration_ms)
        elif db is not None and hasattr(db, "library_item_by_rating_key"):
            try:
                row = db.library_item_by_rating_key(key)
                if row is not None and row["duration_ms"]:
                    duration_ms = int(row["duration_ms"])
            except Exception:  # noqa: BLE001
                duration_ms = 0

        # Re-check right before spawning ffmpeg.
        if should_stop():
            return {"status": "interrupted", "processed": processed, "has_more": bool(remaining)}
        if watching_check(settings):
            return {
                "status": "deferred",
                "reason": "active_playback",
                "processed": processed,
                "has_more": bool(remaining),
            }

        try:
            generate_sprite_sheets(
                Path(local_path),
                data_dir,
                key,
                duration_ms=duration_ms,
                runner=runner,
                ffmpeg=ffmpeg,
            )
            processed += 1
        except Exception:  # noqa: BLE001
            logger.warning("trickplay sprite generation failed for %s", key, exc_info=True)
        finally:
            remaining = [k for k in remaining if k != key]

    with _LOCK:
        _write_queue_locked(data_dir, remaining)

    return {
        "status": "ok" if processed > 0 else "idle",
        "processed": processed,
        "has_more": bool(remaining),
    }


def _count_playable_titles(db: Any) -> int:
    if db is None or not hasattr(db, "connect"):
        return 0
    try:
        with db.connect() as conn:
            movies = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM library_items WHERE media_type = 'movie'"
                ).fetchone()["cnt"]
            )
            episodes = 0
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            if "library_episodes" in tables:
                episodes = int(
                    conn.execute("SELECT COUNT(*) AS cnt FROM library_episodes").fetchone()["cnt"]
                )
            total = movies + episodes
            if total == 0:
                total = int(
                    conn.execute("SELECT COUNT(*) AS cnt FROM library_items").fetchone()["cnt"]
                )
            return total
    except Exception:  # noqa: BLE001
        return 0


def trickplay_coverage_summary(
    db: Any,
    *,
    data_dir: Path,
    enabled: bool = True,
) -> Dict[str, Any]:
    """Compute trickplay title coverage, counts, queue depth, and disk usage."""
    root = trickplay_root(data_dir)
    covered = 0
    bif_count = 0
    sprite_count = 0
    total_bytes = 0

    if root.is_dir():
        for entry in root.iterdir():
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            manifest_path = entry / MANIFEST_NAME
            manifest: Optional[Dict[str, Any]] = None
            if manifest_path.is_file():
                try:
                    loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict) and int(loaded.get("count") or 0) > 0:
                        manifest = loaded
                except (OSError, json.JSONDecodeError):
                    manifest = None
            if manifest is not None:
                kind = str(manifest.get("kind") or "")
                if kind == "bif":
                    covered += 1
                    bif_count += 1
                elif kind == "sprite":
                    covered += 1
                    sprite_count += 1
            for child in entry.rglob("*"):
                if child.is_file() and not child.name.startswith(".tmp-"):
                    try:
                        total_bytes += int(child.stat().st_size)
                    except OSError:
                        pass

    with _LOCK:
        queued_count = len(_read_queue_locked(data_dir))

    total_titles = _count_playable_titles(db)
    coverage_pct = (
        round(min(100.0, (covered / total_titles) * 100.0), 1) if total_titles > 0 else 0.0
    )
    return {
        "enabled": bool(enabled),
        "covered_titles": covered,
        "total_titles": total_titles,
        "coverage_pct": coverage_pct,
        "total_bytes": total_bytes,
        "bif_count": bif_count,
        "sprite_count": sprite_count,
        "queued_count": queued_count,
    }
