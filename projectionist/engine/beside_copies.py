"""Copies kept beside their original.

A copy is one visible file next to its original, with the same name and a
``.projectionist`` extension (``Show - S01E01 - Title.projectionist``), so
anyone browsing the drive sees what it is, which app made it and how big it is.
Inside it is an MP4 the player gets piece by piece with no ffmpeg
(``engine.prepared_file``), and renaming it to ``.mp4`` plays it anywhere. Two
things make them: the next-episode pre-warm (video copied as it is, audio in a
format every client plays) and the overnight pass (``engine.copies``: a 1080p
H.264 encode of a title some screens can't decode).

Media servers only scan known video extensions, so none list it; the folder's
``.plexignore`` also gets a ``*.projectionist`` line (added to an existing file,
never replacing it, and taken out again once the folder has no copies left).

Notes live under ``DATA_DIR/engine/beside-copies/<rating_key>.json``: where the
copy is, what it holds, and the original's size and modified time. ``<rating_key>.idx``
beside the note says where each piece of the file is. When the original changes or
goes away, the copy is deleted, but never while someone is playing it. Copies count against the
owner's copy budget. When room is needed the least recently played go first,
and an overnight encode, which takes hours to remake, goes after the others.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from projectionist.engine.caption_on_demand import SubtitlesOnTheWay
from projectionist.engine.planner import canonical_codec
from projectionist.engine.late_sound import silence_until_sound, sound_is_late
from projectionist.engine.prepared_file import MOVFLAGS, PreparedIndex, cuts_are_known, pack_command
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.remux import SEGMENT_SECONDS
from projectionist.engine.source import MediaAsset

logger = logging.getLogger(__name__)

SUFFIX = ".projectionist"
PART_SUFFIX = ".projectionist.part"
IGNORE_MARK = "# Projectionist copies (safe to delete with their .projectionist files)"
IGNORE_LINES = ("*.projectionist", "*.projectionist.part")
# Audio an MP4 carries and the planner can pass through untouched.
_MP4_AUDIO = {"aac", "ac3", "eac3", "mp3", "alac", "flac", "opus"}
_LOCK = threading.RLock()
# Copies on someone's screen: session id -> rating key. They are not deleted or replaced.
_HELD: dict[str, str] = {}
# A copy that fails this soon after it began may have failed on a subtitle: worth one more go.
_RETRY_WITHIN_S = 120.0
_MAX_SUBTITLES = 12
_FRAGMENT_US = 2_000_000
# Copies being made now, and the space each may need: partial file -> bytes.
_MAKING: dict[Path, int] = {}

Runner = Callable[[list[str], Path], str]


def copy_path_for(source: Path) -> Path:
    source = Path(source)
    return source.with_name(source.stem + SUFFIX)


def part_path_for(source: Path) -> Path:
    source = Path(source)
    return source.with_name(source.stem + PART_SUFFIX)


def _valid_key(rating_key: Any) -> str:
    key = str(rating_key or "").strip()
    if not key or "/" in key or "\\" in key or key in {".", ".."}:
        raise ValueError("rating_key is required")
    return key


def _notes_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "engine" / "beside-copies"


def _note_path(data_dir: Path, rating_key: str) -> Path:
    return _notes_dir(data_dir) / f"{_valid_key(rating_key)}.json"


def index_path(data_dir: Path, rating_key: str) -> Path:
    return _notes_dir(data_dir) / f"{_valid_key(rating_key)}.idx"


def hold(holder: str, rating_key: str) -> None:
    """``holder`` (a play) is using this title's copy until ``release``."""
    with _LOCK:
        _HELD[str(holder)] = str(rating_key)


def release(holder: str) -> None:
    with _LOCK:
        _HELD.pop(str(holder), None)


def _held(rating_key: str) -> bool:
    return str(rating_key) in _HELD.values()


def _read_note(path: Path) -> Optional[dict[str, Any]]:
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return blob if isinstance(blob, dict) else None


def _write_note(path: Path, note: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(note, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def _source_stamp(source: Path) -> Optional[tuple[int, int]]:
    try:
        stat = Path(source).stat()
    except OSError:
        return None
    return int(stat.st_size), int(stat.st_mtime_ns)


def _stream(raw: Any) -> Optional[MediaStream]:
    if not isinstance(raw, dict):
        return None
    known = {f.name for f in fields(MediaStream)}
    try:
        return MediaStream(**{k: v for k, v in raw.items() if k in known})
    except TypeError:
        return None


def audio_plan(stream: Optional[MediaStream], plan: str) -> tuple[str, int]:
    """What the copy's audio is: ``("copy", channels)`` or ``("aac", channels)``.

    A plan of ``audio`` means this client can't play the original's audio, so
    the copy carries AAC stereo, which every client plays. Otherwise the audio
    passes through when an MP4 can carry it.
    """
    if stream is None:
        return "none", 0
    channels = int(stream.channels or 2)
    if plan != "audio" and str(stream.codec or "").lower() in _MP4_AUDIO:
        return "copy", channels
    return "aac", min(channels, 2)


def encoded_size(video: MediaStream) -> tuple[int, int]:
    """The picture size of an encode: the original's, held inside 1920x1080, even."""
    width, height = int(video.width or 0), int(video.height or 0)
    if width <= 0 or height <= 0:
        return 0, 0
    ratio = min(1.0, 1920 / width, 1080 / height)
    return max(2, int(width * ratio / 2) * 2), max(2, int(height * ratio / 2) * 2)


def ffmpeg_args(
    source: Path,
    *,
    video: MediaStream,
    encode: bool = False,
    audio: list[tuple[MediaStream, str, int]],
    subtitles: Optional[dict[int, Path]] = None,
) -> list[str]:
    """ffmpeg's half of the work: fragments on stdout for ``prepared_file`` to pack.

    The picture is copied, or made 1080p H.264 when ``encode``. ``audio`` is each
    language with what to do with it. ``subtitles`` are text tracks written as
    WebVTT on the way past, so the original is read once.
    """
    argv = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source)]
    argv += ["-map", f"0:{int(video.index)}"]
    for stream, _mode, _channels in audio:
        argv += ["-map", f"0:{int(stream.index)}"]
    if encode:
        # ffmpeg measures the picture itself: a rotated one has its sides swapped by now.
        argv += [
            "-vf",
            "scale=w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
        ]
        argv += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
        # The copy is cut without encoding, so its keyframes decide the segment length.
        argv += ["-force_key_frames", f"expr:gte(t,n_forced*{SEGMENT_SECONDS})"]
        argv += ["-profile:v", "high", "-pix_fmt", "yuv420p"]
    else:
        argv += ["-c:v", "copy"]
        if str(video.codec or "").lower() in {"hevc", "h265"}:
            argv += ["-tag:v", "hvc1"]
    for number, (_stream_, mode, channels) in enumerate(audio):
        if mode == "copy":
            argv += [f"-c:a:{number}", "copy"]
        else:
            argv += [f"-c:a:{number}", "aac", f"-ac:a:{number}", str(max(1, int(channels or 2)))]
            argv += [f"-b:a:{number}", "192k"]
            # Sound that starts long after the picture would lose its wait.
            argv += [f"-filter:a:{number}", silence_until_sound()[1]]
    # Chapters and timecodes would each become a track of their own.
    argv += ["-sn", "-dn", "-map_chapters", "-1", "-write_tmcd", "0", "-f", "mp4", "-movflags", MOVFLAGS]
    if encode or cuts_are_known(video.codec):
        # Hand fragments over as they are read, so a long stretch isn't held in memory.
        argv += ["-frag_duration", str(_FRAGMENT_US)]
    argv += ["pipe:1"]
    for index, path in (subtitles or {}).items():
        argv += ["-map", f"0:{int(index)}", "-f", "webvtt", str(path)]
    return argv


def _pick_audio(probe: ProbeResult, audio_id: Optional[str] = None) -> Optional[MediaStream]:
    audio = [s for s in probe.streams if s.codec_type == "audio"]
    if audio_id is not None:
        for stream in audio:
            if str(stream.index) == str(audio_id):
                return stream
    for stream in audio:
        if stream.default:
            return stream
    return audio[0] if audio else None


def _other_languages(
    probe: ProbeResult, first: Optional[MediaStream], languages: Iterable[str]
) -> list[MediaStream]:
    """One more track for each language someone prefers that the first track isn't in."""
    from projectionist.engine.caption_prep import caption_language

    if first is None:
        return []
    have = {caption_language(first.language or "")}
    found: list[MediaStream] = []
    for language in sorted({caption_language(str(raw or "")) for raw in languages}):
        if not language or language in have:
            continue
        for stream in probe.streams:
            if (
                stream.codec_type == "audio"
                and caption_language(stream.language or "") == language
                and "commentary" not in str(stream.title or "").lower()
            ):
                found.append(stream)
                have.add(language)
                break
    return found


def make_copy(
    data_dir: Path,
    rating_key: str,
    source: Path,
    probe: ProbeResult,
    *,
    plan: str,
    budget_bytes: int,
    runner: Runner,
    now: Callable[[], float] = time.time,
    evict: str = "any",
    languages: Iterable[str] = (),
) -> str:
    """Make one copy beside ``source``. Returns ready, made, budget, skipped, in_use or failed.

    ``plan`` ``"transcode"`` encodes the picture to 1080p H.264 with AAC stereo.
    Any other plan copies the picture. An encode takes the place of a copy that kept
    the original's picture. ``evict`` is passed to ``make_room``. ``languages`` are
    kept beside the original's default when the original has them.
    """
    key = _valid_key(rating_key)
    source = Path(source)
    with _LOCK:
        encode = plan == "transcode"
        if is_ready(data_dir, key, encoded=True) if encode else not needs_preparing(data_dir, key):
            return "ready"
        if _held(key):
            return "in_use"
        part = part_path_for(source)
        if part in _MAKING:
            return "failed"  # the same file is being copied right now
        stamp = _source_stamp(source)
        video = next((s for s in probe.streams if s.codec_type == "video"), None)
        if stamp is None or video is None:
            return "skipped"
        if not make_room(data_dir, stamp[0], budget_bytes, evict=evict):
            return "budget"
        final = copy_path_for(source)
        try:
            ensure_plexignore(source.parent)
        except OSError as error:
            logger.info("copy for %s: the folder is not writable (%s)", key, error)
            return "skipped"
        _MAKING[part] = stamp[0]
    first = _pick_audio(probe)
    tracks: list[tuple[MediaStream, str, int]] = []
    if first is not None:
        late = sound_is_late(source, first.index)  # a copied track would lose its wait
        tracks.append((first, *audio_plan(first, "audio" if encode or late else plan)))
    for stream in _other_languages(probe, first, languages):
        # Every client plays AAC stereo, whichever one asks for this language.
        same = str(stream.codec or "").lower() == "aac" and int(stream.channels or 2) <= 2
        same = same and not sound_is_late(source, stream.index)
        tracks.append((stream, *audio_plan(stream, "remux" if same else "audio")))
    index = index_path(data_dir, key)
    index_part = index.with_suffix(".idx.part")
    asset = MediaAsset(rating_key=key, local_path=str(source), readable=True, probe=probe)

    def run(subtitles: dict[int, Path]) -> bool:
        argv = ffmpeg_args(source, video=video, encode=encode, audio=tracks, subtitles=subtitles)
        codec = "h264" if encode else canonical_codec(video.codec)
        try:
            index_part.parent.mkdir(parents=True, exist_ok=True)
            index_part.unlink(missing_ok=True)
            command = pack_command(argv, part, index_part, video_codec=codec, audio_tracks=len(tracks))
            outcome = runner(command, part)
        except Exception as error:  # noqa: BLE001 - a failed copy only means no copy
            logger.info("copy for %s failed: %s", key, error)
            return False
        return outcome == "complete" and PreparedIndex.load(index_part, part) is not None

    try:
        with SubtitlesOnTheWay(asset, data_dir=data_dir, limit=_MAX_SUBTITLES) as subtitles:
            began = time.monotonic()
            made = run(subtitles.paths)
            if made:
                subtitles.keep()
            elif subtitles.paths and time.monotonic() - began < _RETRY_WITHIN_S:
                made = run({})
    except BaseException:
        with _LOCK:
            _MAKING.pop(part, None)
        raise
    with _LOCK:
        # Given up in the same step as the copy goes in place, so nothing else writes `part` between.
        _MAKING.pop(part, None)
        if not made or _held(key):
            part.unlink(missing_ok=True)
            index_part.unlink(missing_ok=True)
            release_plexignore(source.parent)
            return "in_use" if made else "failed"
        part.replace(final)
        index_part.replace(index)
        copy_tracks = [
            MediaStream(
                index=number,
                codec_type="audio",
                codec=stream.codec if mode == "copy" else "aac",
                language=stream.language,
                channels=channels,
                channel_layout=stream.channel_layout if mode == "copy" else ("stereo" if channels == 2 else ""),
                sample_rate=stream.sample_rate,
                default=number == 1,
                title=stream.title,
            )
            for number, (stream, mode, channels) in enumerate(tracks, start=1)
        ]
        if encode:
            width, height = encoded_size(video)
            copy_video = MediaStream(
                index=0,
                codec_type="video",
                codec="h264",
                profile="High",
                level="41",
                width=width,
                height=height,
                frame_rate=video.frame_rate,
                bit_depth=8,
                pix_fmt="yuv420p",
                hdr_known=True,
                default=True,
            )
        else:
            copy_video = MediaStream(**{**asdict(video), "index": 0, "default": True})
        _write_note(
            _note_path(data_dir, key),
            {
                "rating_key": key,
                "path": str(final),
                "source_path": str(source),
                "source_size": stamp[0],
                "source_mtime_ns": stamp[1],
                "duration_s": float(probe.duration_s or 0),
                "video": asdict(copy_video),
                "prepared": True,
                "audio": asdict(copy_tracks[0]) if copy_tracks else None,
                "source_audio_index": int(tracks[0][0].index) if tracks else None,
                "audio_tracks": [
                    {**asdict(copied), "source_index": int(stream.index)}
                    for copied, (stream, _mode, _channels) in zip(copy_tracks, tracks)
                ],
                "encoded": encode,
                "made_at": float(now()),
                "last_used_at": float(now()),
            },
        )
        return "made"


def is_ready(data_dir: Path, rating_key: str, *, encoded: bool = False) -> bool:
    """Whether a copy is there. ``encoded`` asks for one with a 1080p H.264 picture."""
    if ready_asset(data_dir, rating_key, touch=False) is None:
        return False
    return not encoded or bool((_read_note(_note_path(data_dir, rating_key)) or {}).get("encoded"))


def needs_preparing(data_dir: Path, rating_key: str) -> bool:
    """No copy yet, or one from before copies played without ffmpeg.

    An old overnight encode is left as it is: it plays, and takes hours to make.
    """
    if ready_asset(data_dir, rating_key, touch=False) is None:
        return True
    note = _read_note(_note_path(data_dir, rating_key)) or {}
    return not note.get("prepared") and not note.get("encoded")


def ready_asset(data_dir: Path, rating_key: str, *, touch: bool = True) -> Optional[MediaAsset]:
    """The copy as a file the planner can play, or None. A stale copy is deleted."""
    try:
        path = _note_path(data_dir, rating_key)
    except ValueError:
        return None
    with _LOCK:
        note = _read_note(path)
        if note is None:
            return None
        final = Path(str(note.get("path") or ""))
        source = Path(str(note.get("source_path") or ""))
        stamp = _source_stamp(source)
        fresh = (
            stamp is not None
            and stamp == (int(note.get("source_size") or -1), int(note.get("source_mtime_ns") or -1))
            and final.is_file()
            and final.stat().st_size > 0
        )
        video = _stream(note.get("video"))
        index = index_path(data_dir, rating_key)
        if fresh and note.get("prepared"):
            fresh = PreparedIndex.load(index, final) is not None
        if not fresh or video is None:
            remove(data_dir, rating_key)
            return None
        if touch:
            note["last_used_at"] = time.time()
            try:
                _write_note(path, note)
            except OSError:
                pass
        streams = [video]
        identity: dict[str, Any] = {"beside_copy": True, "source_audio_index": note.get("source_audio_index")}
        rows: list[Any] = list(note.get("audio_tracks") or []) if note.get("prepared") else [note.get("audio")]
        streams += [track for track in map(_stream, rows) if track is not None]
        if note.get("prepared"):
            identity["prepared"] = {
                "index": str(index),
                # Which of the original's tracks each language is: the client asks by those.
                "audio": {str(row.get("source_index")): at for at, row in enumerate(rows)},
            }
        size = final.stat().st_size
        duration = float(note.get("duration_s") or 0)
        return MediaAsset(
            rating_key=str(note.get("rating_key") or rating_key),
            local_path=str(final),
            readable=True,
            identity=identity,
            probe=ProbeResult(
                container="mp4",
                format_name="mov,mp4,m4a,3gp,3g2,mj2",
                duration_s=duration,
                bitrate=int(size * 8 / duration) if duration > 0 else 0,
                size=size,
                streams=streams,
            ),
        )


def remove(data_dir: Path, rating_key: str, *, even_in_use: bool = False) -> None:
    """Delete one copy, its partial, index and note; tidy the folder's .plexignore.

    One that is on a screen stays, unless the owner asked (``even_in_use``).
    """
    path = _note_path(data_dir, rating_key)
    with _LOCK:
        if _held(rating_key) and not even_in_use:
            return
        note = _read_note(path) or {}
        final = Path(str(note.get("path") or "")) if note.get("path") else None
        source = Path(str(note.get("source_path") or "")) if note.get("source_path") else None
        for target in (final, part_path_for(source) if source else None):
            if target is not None:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    logger.info("could not delete %s", target.name)
        path.unlink(missing_ok=True)
        index_path(data_dir, rating_key).unlink(missing_ok=True)
        anchor = final if final is not None else source
        if anchor is not None:
            release_plexignore(anchor.parent)


def list_copies(data_dir: Path) -> list[dict[str, Any]]:
    """Each copy's rating key, file name, size and when it was last played. No folders."""
    rows: list[dict[str, Any]] = []
    folder = _notes_dir(data_dir)
    if not folder.is_dir():
        return rows
    for path in sorted(folder.glob("*.json")):
        note = _read_note(path)
        if not note:
            continue
        final = Path(str(note.get("path") or ""))
        try:
            size = final.stat().st_size
        except OSError:
            size = 0
        rows.append(
            {
                "rating_key": str(note.get("rating_key") or path.stem),
                "file_name": final.name,
                "size_bytes": int(size),
                "encoded": bool(note.get("encoded")),
                "made_at": float(note.get("made_at") or 0),
                "last_used_at": float(note.get("last_used_at") or 0),
            }
        )
    return rows


def used_bytes(data_dir: Path) -> int:
    return sum(int(row["size_bytes"]) for row in list_copies(data_dir))


def make_room(data_dir: Path, needed_bytes: int, budget_bytes: int, *, evict: str = "any") -> bool:
    """Whether ``needed_bytes`` fits the budget, deleting copies when allowed.

    ``evict`` is ``"any"`` (quick copies first, then encodes, each least recently
    played first), ``"quick"`` (never an encode) or ``"none"``.
    """
    budget = max(0, int(budget_bytes or 0))
    needed = max(0, int(needed_bytes or 0))
    if needed > budget:
        return False
    with _LOCK:
        rows = list_copies(data_dir)
        used = sum(int(row["size_bytes"]) for row in rows) + sum(_MAKING.values())
        rows = [row for row in rows if not _held(row["rating_key"])]
        if evict == "none":
            rows = []
        elif evict == "quick":
            rows = [row for row in rows if not row["encoded"]]
        rows.sort(key=lambda row: (row["encoded"], row["last_used_at"]))
        if used - sum(int(row["size_bytes"]) for row in rows) + needed > budget:
            return False  # nothing we may delete makes enough room, so delete nothing
        while rows and used + needed > budget:
            oldest = rows.pop(0)
            remove(data_dir, oldest["rating_key"])
            used -= int(oldest["size_bytes"])
        return used + needed <= budget


def ensure_plexignore(folder: Path) -> None:
    """Add the ``*.projectionist`` lines to the folder's .plexignore (never replacing it)."""
    path = Path(folder) / ".plexignore"
    existing = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    missing = [line for line in IGNORE_LINES if line not in existing]
    if not missing:
        return
    lines = list(existing)
    if lines and lines[-1].strip():
        lines.append("")
    if IGNORE_MARK not in lines:
        lines.append(IGNORE_MARK)
    lines.extend(missing)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def release_plexignore(folder: Path) -> None:
    """Take our lines out once the folder has no copies; delete a file that was only ours."""
    folder = Path(folder)
    path = folder / ".plexignore"
    if not path.is_file():
        return
    if any(folder.glob(f"*{SUFFIX}")) or any(folder.glob(f"*{PART_SUFFIX}")):
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        kept = [line for line in lines if line not in IGNORE_LINES and line != IGNORE_MARK]
        while kept and not kept[-1].strip():
            kept.pop()
        if any(line.strip() for line in kept):
            path.write_text("\n".join(kept) + "\n", encoding="utf-8")
        else:
            path.unlink()
    except OSError:
        logger.info("could not tidy %s", path)


def warm_read(path: Path, limit_bytes: int = 64 * 1024 * 1024) -> int:
    """Read the start of a file so its first segments come from memory, not the disk."""
    read = 0
    try:
        with open(path, "rb", buffering=0) as handle:
            advise = getattr(os, "posix_fadvise", None)
            if advise is not None:
                try:
                    advise(handle.fileno(), 0, limit_bytes, getattr(os, "POSIX_FADV_WILLNEED", 3))
                except OSError:
                    pass
            while read < limit_bytes:
                chunk = handle.read(min(4 * 1024 * 1024, limit_bytes - read))
                if not chunk:
                    break
                read += len(chunk)
    except OSError:
        return read
    return read
