"""Read one text subtitle track out of a video file because someone just chose it.

Plex answers 501 for a track that is inside the file, so the player's subtitle
request is served from here. The caption prep queue is not enough on its own: it
keeps one track per language and waits while anything is playing.

The reader is outside the shared ffmpeg slot (``media_slot``). A play holds that
slot, and this work is for the person watching that play. It copies no picture
or sound, runs at idle priority, and stops when the player stops asking.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from projectionist.engine.caption_prep import (
    PREP_TIMEOUT_S,
    _discard_partial,
    _fingerprint,
    _prepared_dir,
    _usable_webvtt,
    extract_text_captions,
    prepared_tracks,
    text_streams,
    tracks_to_prepare,
)
from projectionist.engine.source import MediaAsset

logger = logging.getLogger(__name__)

# How long one request waits before it answers "preparing". Small files finish inside it.
WAIT_S = 2.0
# The player asks again after this many seconds.
RETRY_AFTER_S = 2
# Nobody has asked for this long: the player closed, or moved to another track.
# Longer than a minute, because a browser lets a hidden tab ask only once a minute.
ABANDONED_S = 90.0
# Files read at the same time. More wait their turn.
MAX_READERS = 2


@dataclass(frozen=True)
class EmbeddedCaption:
    """``ready`` with WebVTT, ``preparing``, or ``unavailable``."""

    status: str
    webvtt: str = ""


@dataclass
class _Read:
    asked_at: float
    done: threading.Event = field(default_factory=threading.Event)
    webvtt: str = ""
    given_up: bool = False


_LOCK = threading.Lock()
_READS: dict[Path, _Read] = {}
_READERS = threading.BoundedSemaphore(MAX_READERS)


def reset() -> None:
    """Forget reads in progress (tests)."""
    with _LOCK:
        for read in _READS.values():
            read.asked_at = float("-inf")
        _READS.clear()


def embedded_caption(asset: MediaAsset, index: int, *, data_dir: Path, wait_s: float) -> EmbeddedCaption:
    """The text track at ``index`` in the file, as WebVTT. ``index`` is ffprobe's stream index."""
    unavailable = EmbeddedCaption("unavailable")
    if not asset.readable or not asset.local_path:
        return unavailable
    if not any(int(getattr(stream, "index", -1)) == index for stream in text_streams(asset)):
        return unavailable
    for track in prepared_tracks(asset, data_dir=data_dir):
        if track.index == index:
            return EmbeddedCaption("ready", track.webvtt)
    source = Path(asset.local_path)
    fingerprint = _fingerprint(source)
    folder = _prepared_dir(data_dir, asset.rating_key)
    if fingerprint is None or folder is None:
        return unavailable
    kept = _kept_name(folder, index, fingerprint)

    with _LOCK:
        read = _READS.get(kept)
        if read is None:
            webvtt = _usable_webvtt(kept)
            if webvtt:
                return EmbeddedCaption("ready", webvtt)
            read = _Read(asked_at=time.monotonic())
            _READS[kept] = read
            threading.Thread(
                target=_work, args=(read, source, index, kept), name="projectionist-subtitle-read", daemon=True
            ).start()
        read.asked_at = time.monotonic()
    if not read.done.wait(max(0.0, wait_s)):
        return EmbeddedCaption("preparing")
    with _LOCK:
        # The next request starts from the kept file, or tries again after a failure.
        _forget(kept, read)
    return EmbeddedCaption("ready", read.webvtt) if read.webvtt else unavailable


class SubtitlesOnTheWay:
    """A copy is about to read this whole file: where it can leave the text tracks.

    ``paths`` is one WebVTT file to write for each track not kept yet. ``keep`` puts
    the good ones where ``embedded_caption`` looks, so choosing one later needs no read,
    and finishes the title's caption prep: a film in another language plays from here
    only once its subtitles are ready.
    """

    def __init__(self, asset: MediaAsset, *, data_dir: Path, limit: int) -> None:
        self.paths: dict[int, Path] = {}
        self._kept: dict[int, Path] = {}
        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._asset, self._data_dir, self._prep_covered = asset, data_dir, False
        folder = _prepared_dir(data_dir, asset.rating_key)
        fingerprint = _fingerprint(Path(asset.local_path)) if asset.local_path else None
        if folder is None or fingerprint is None:
            return
        have = {track.index for track in prepared_tracks(asset, data_dir=data_dir)}
        # What caption prep would read comes first, so a long list never leaves it out.
        first = tracks_to_prepare(asset, data_dir=data_dir)
        rest = [stream for stream in text_streams(asset) if stream not in first]
        self._prep_covered = len(first) <= limit
        for stream in (first + rest)[:limit]:
            index = int(stream.index)
            kept = _kept_name(folder, index, fingerprint)
            if index not in have and not kept.is_file():
                self._kept[index] = kept

    def __enter__(self) -> "SubtitlesOnTheWay":
        if self._kept:
            self._tmp = tempfile.TemporaryDirectory(prefix="eng-caption-")
            self.paths = {index: Path(self._tmp.name) / f"{index}.vtt" for index in self._kept}
        return self

    def __exit__(self, *_error: object) -> None:
        if self._tmp is not None:
            self._tmp.cleanup()

    def keep(self) -> None:
        for index, path in self.paths.items():
            webvtt = _usable_webvtt(path)
            if webvtt:
                _keep(self._kept[index], index, webvtt)
        if self._prep_covered:
            extract_text_captions(
                self._asset, data_dir=self._data_dir, extractor=self._from_kept, count_misses=False
            )

    def _from_kept(self, source: Path, index: int, dest: Path) -> None:
        for track in prepared_tracks(self._asset, data_dir=self._data_dir):
            if track.index == index:  # prepared before this copy, so it wasn't read again
                dest.write_text(track.webvtt, encoding="utf-8")
                return
        folder, fingerprint = _prepared_dir(self._data_dir, self._asset.rating_key), _fingerprint(source)
        if folder is not None and fingerprint is not None:
            kept = _kept_name(folder, index, fingerprint)
            if kept.is_file():
                dest.write_bytes(kept.read_bytes())


def _kept_name(folder: Path, index: int, fingerprint: tuple[int, int]) -> Path:
    # Size and time are in the name, so a replaced file never shows the old one's subtitles.
    return folder / f"t{index}-{fingerprint[0]}-{fingerprint[1]}.vtt"


def _work(read: _Read, source: Path, index: int, kept: Path) -> None:
    def wanted() -> bool:
        # A read that is given up leaves the table first, so the next request starts a new one.
        with _LOCK:
            if read.given_up or time.monotonic() - read.asked_at >= ABANDONED_S:
                read.given_up = True
                _forget(kept, read)
            return not read.given_up

    try:
        while not _READERS.acquire(timeout=0.5):
            if not wanted():
                return
        try:
            with tempfile.TemporaryDirectory(prefix="eng-caption-") as tmp:
                dest = Path(tmp) / "track.vtt"
                _run_ffmpeg(source, index, dest, wanted)
                read.webvtt = _usable_webvtt(dest)
        finally:
            _READERS.release()
        if read.webvtt and _keep(kept, index, read.webvtt):
            with _LOCK:
                _forget(kept, read)
    except Exception:  # noqa: BLE001 — a track that cannot be read is answered as unavailable
        logger.warning("Could not read subtitle track %s from the file", index, exc_info=True)
    finally:
        read.done.set()


def _forget(kept: Path, read: _Read) -> None:
    """Take a read out of the table. The caller holds the lock."""
    if _READS.get(kept) is read:
        del _READS[kept]


def _keep(kept: Path, index: int, webvtt: str) -> bool:
    try:
        kept.parent.mkdir(parents=True, exist_ok=True)
        # Its own name: a read that was given up can still finish beside the one that replaced it.
        tmp = kept.with_name(f"{kept.stem}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(webvtt, encoding="utf-8")
        tmp.replace(kept)
        for old in kept.parent.glob(f"t{index}-*.vtt"):
            if old != kept:
                old.unlink(missing_ok=True)
    except OSError:
        logger.debug("could not keep subtitle track %s", index, exc_info=True)
        return False
    return True


def _run_ffmpeg(source: Path, index: int, dest: Path, wanted: Callable[[], bool]) -> None:
    """Write the track to ``dest``. A read that is stopped early leaves nothing there."""
    from projectionist.engine.media_slot import _stop_quiet, media_command
    from projectionist.library.episode_investigate.capabilities import resolve_ffmpeg

    binary = resolve_ffmpeg()
    if not binary:
        return
    command = media_command(
        [binary, "-nostdin", "-y", "-i", str(source), "-map", f"0:{int(index)}", "-f", "webvtt", str(dest)]
    )
    process = subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    started = time.monotonic()
    while True:
        try:
            process.wait(timeout=0.25)
            return
        except subprocess.TimeoutExpired:
            if wanted() and time.monotonic() - started < PREP_TIMEOUT_S:
                continue
            _stop_quiet(process)
            _discard_partial(dest)
            return
