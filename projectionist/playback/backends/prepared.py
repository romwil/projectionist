"""A prepared file played as it is: a playlist from its index, and no ffmpeg.

The run folder holds the whole film's playlist and the header for the chosen
language. A note beside the folder says which file they are for. It is enough to
serve every segment, so a player goes on fetching across a restart of the app.
It names files on the server, and everything in the folder can be fetched, so it
stays outside.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from projectionist.engine import beside_copies
from projectionist.engine.prepared_file import PreparedIndex
from projectionist.engine.quality import ORIGINAL_QUALITY
from projectionist.engine.source import MediaAsset
from projectionist.playback.backends.base import (
    INIT_NAME,
    PLAYLIST_NAME,
    BackendStart,
    HealthState,
    SegmentResponse,
    content_type_for,
    safe_child,
)


class TrackNotHere(ValueError):
    """The prepared file doesn't carry the asked language. The original does."""

    reason = "audio_unavailable"


class PreparedFileGone(ValueError):
    """The file or its index went away. The original may still be there."""

    reason = "backend_dead"


def prepared_choice(asset: Any) -> Optional[dict[str, Any]]:
    """``{"index": …, "audio": {original's track: its number here}}`` for a prepared copy."""
    found = (getattr(asset, "identity", None) or {}).get("prepared")
    return found if isinstance(found, dict) else None


def audio_number(asset: Any, audio_id: Optional[str]) -> int:
    """The language's number in the file. None asks for the original's default, the first."""
    if not audio_id:
        return 0
    found = ((prepared_choice(asset) or {}).get("audio") or {}).get(str(audio_id))
    if found is None:
        raise TrackNotHere("the prepared file doesn't carry this sound track")
    return int(found)


@lru_cache(maxsize=16)
def _load(index: str, file: str, _index_changed: int, _file_changed: int) -> Optional[PreparedIndex]:
    return PreparedIndex.load(Path(index), Path(file))


def load_index(index: Path, file: Path) -> Optional[PreparedIndex]:
    """The index while both files are there and belong together. Read from disk once."""
    try:
        return _load(str(index), str(file), Path(index).stat().st_mtime_ns, Path(file).stat().st_mtime_ns)
    except OSError:
        return None


def _made(file: Path) -> list[int]:
    """Tells this copy from one made again at the same place."""
    stat = Path(file).stat()
    return [stat.st_size, stat.st_mtime_ns]


def _note_path(directory: Path) -> Path:
    return Path(directory).with_suffix(".json")


def _read_note(directory: Path) -> Optional[tuple[PreparedIndex, int]]:
    try:
        note = json.loads(_note_path(directory).read_text(encoding="utf-8"))
        file = Path(note["file"])
        if note["made"] != _made(file):
            return None  # the playlist and header the player holds are for another copy
        index = load_index(Path(note["index"]), file)
        return (index, int(note["audio"])) if index is not None else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def prepared_segment(directory: Path, name: str) -> Optional[tuple[Path, list[tuple[int, int]]]]:
    """``(file, stretches to read)`` for one segment of a prepared run, else None."""
    found = _read_note(directory)
    if found is None:
        return None
    index, audio = found
    try:
        return index.file, index.pieces(name, audio)
    except KeyError:
        return None


def prepared_peak_bps(directory: Path) -> int:
    """The highest bitrate of any segment, or 0 for a run that isn't a prepared one."""
    found = _read_note(directory)
    return found[0].peak_bps(found[1]) if found is not None else 0


class PreparedBackend:
    """The copy tier's quick way: every run is the whole film, ready at once."""

    kind = "copy"
    # The playlist is finished from the start: its end says nothing about where the viewer is.
    complete = True

    def __init__(self, asset: MediaAsset, *, workdir: Path, holder: str) -> None:
        choice = prepared_choice(asset)
        if choice is None or not asset.local_path:
            raise ValueError("this copy has no index")
        self.asset = asset
        self.workdir = Path(workdir)
        self.holder = str(holder)
        self.file = Path(asset.local_path)
        self.index = Path(str(choice["index"]))
        self.audio_id: Optional[str] = None
        self.quality = ORIGINAL_QUALITY
        self._run_dir: Optional[Path] = None

    @property
    def run_directory(self) -> Optional[Path]:
        return self._run_dir

    def configure(self, *, quality: str = ORIGINAL_QUALITY, audio_id: Optional[str] = None) -> None:
        self._own_quality(quality)
        audio_number(self.asset, audio_id)
        self.audio_id = str(audio_id or "") or None

    def start(self, at_ms: int) -> BackendStart:
        """The run always begins at the film's start; the session says where the viewer is in it."""
        del at_ms
        audio = audio_number(self.asset, self.audio_id)
        index = load_index(self.index, self.file)
        if index is None:
            raise PreparedFileGone("the prepared file is gone")
        try:
            header, made = index.init(audio), _made(self.file)
        except OSError as error:
            raise PreparedFileGone("the prepared file can't be read") from error
        self.workdir.mkdir(parents=True, exist_ok=True)
        number = 1
        while True:
            directory = self.workdir / f"{self.kind}-{number:03d}"
            try:
                directory.mkdir()
                break
            except FileExistsError:
                number += 1
        (directory / INIT_NAME).write_bytes(header)
        _note_path(directory).write_text(
            json.dumps({"index": str(self.index), "file": str(self.file), "made": made, "audio": audio}),
            encoding="utf-8",
        )
        (directory / PLAYLIST_NAME).write_text(index.playlist(), encoding="utf-8")
        self._use(directory)
        return BackendStart(actual_start_ms=0, init_name=INIT_NAME, directory=directory)

    def attach(self, directory: Path) -> bool:
        """Take up a run from before the app restarted. False when it can't go on."""
        found = _read_note(directory)
        if found is None or found[0].file != self.file or not (Path(directory) / PLAYLIST_NAME).is_file():
            return False
        self._use(Path(directory))
        return True

    def _use(self, directory: Path) -> None:
        self._run_dir = directory
        beside_copies.hold(self.holder, self.asset.rating_key)

    def seek(self, at_ms: int) -> BackendStart:
        return self.start(at_ms)

    @staticmethod
    def _own_quality(step: str) -> None:
        if str(step or ORIGINAL_QUALITY) != ORIGINAL_QUALITY:
            raise ValueError("a copy plays at its own quality")

    def set_quality(self, step: str) -> BackendStart:
        self._own_quality(step)
        return self.start(0)

    def set_audio(self, track_id: str) -> None:
        # A track this file lacks is refused when the run starts, so the next step takes over.
        self.audio_id = str(track_id or "") or None

    def media_playlist(self) -> Optional[str]:
        if self._run_dir is None:
            return None
        try:
            return (self._run_dir / PLAYLIST_NAME).read_text(encoding="utf-8")
        except OSError:
            return None

    def segment(self, name: str) -> SegmentResponse:
        if self._run_dir is None:
            raise FileNotFoundError(name)
        path = safe_child(self._run_dir, name)
        if not path.is_file():
            raise FileNotFoundError(name)
        return SegmentResponse(path=path, content_type=content_type_for(name))

    def health(self) -> HealthState:
        return "ok" if self._run_dir is not None and _read_note(self._run_dir) is not None else "dead"

    def stop(self) -> None:
        beside_copies.release(self.holder)

    def pids(self) -> list[int]:
        return []
