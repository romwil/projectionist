"""Plex as a backend: today's library transcode, re-muxed into the session's fMP4.

The Plex side is the existing library playback code, unchanged: a fresh
transcode session per seek (``seek_playback``), ``offset=0`` on a fresh start
or Start over, the pause keep-alive (``ping_plex_session``), audio and quality
switches, and stop. Plex answers with MPEG-TS HLS. hls.js cannot cross from
TS to fMP4 (Task 7 spike), so our ffmpeg reads Plex's media playlist and
re-muxes it (``-c copy``, no re-encode) into fMP4 with timestamps from zero,
the same shape every other backend serves.

Plex's playlist lists the whole film in pieces, and its transcoder begins at the
piece that holds the place asked for. A copied piece starts on the keyframe
before it, so the picture can begin many seconds early. Only the stream itself
says where, and reading it twice sends Plex back to the start of the film, so
the answer is taken from what our ffmpeg says as it opens it.

The member's Plex token stays on the server: it goes to ffmpeg as a request
header and never appears in a playlist, a segment name or a response.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urljoin

from projectionist.engine.late_sound import silence_until_sound
from projectionist.playback.backends.base import BackendStart, RunBackend, Spawner

logger = logging.getLogger(__name__)

_URI_LINE = re.compile(r"^[^#\s].*$")

# "Duration: 01:42:53.00, start: 28.018978, bitrate: 0 kb/s": the time our output calls zero.
_INPUT_START = re.compile(r"^\s*Duration: .*?\bstart: (-?\d+(?:\.\d+)?)", re.MULTILINE)
# Plex's stream (copyts=1) runs this far ahead of the film.
_PLEX_CLOCK_AHEAD_S = 10.0
# Read within 0.4 to 1.9 seconds on a real server. The player waits for the first piece anyway.
_START_KNOWN_WITHIN_S = 5.0
# Further than this before the film, or after the place asked for, is a misreading.
_BEFORE_FILM_MS = -1_000  # sound may begin a moment before the first picture
_AFTER_TARGET_MS = 10_000

# Plex hands us a TS playlist that grows; read it as live and keep the output an EVENT playlist.
_HLS_OUT = [
    "-f",
    "hls",
    "-hls_time",
    "4",
    "-hls_playlist_type",
    "event",
    "-hls_segment_type",
    "fmp4",
    "-hls_fmp4_init_filename",
    "init.mp4",
    "-hls_segment_filename",
    "seg_%04d.m4s",
    "stream.m3u8",
]


def variant_url(master_body: bytes | str, master_url: str) -> str:
    """The first variant (media playlist) URL in a Plex master playlist, absolute."""
    text = master_body.decode("utf-8", "replace") if isinstance(master_body, (bytes, bytearray)) else str(master_body or "")
    for line in text.splitlines():
        line = line.strip()
        if _URI_LINE.match(line):
            return urljoin(master_url, line)
    return master_url


def header_block(headers: dict[str, str]) -> str:
    return "".join(f"{key}: {value}\r\n" for key, value in headers.items() if value)


def rewrap_command(ffmpeg: str, playlist_url: str, headers: dict[str, str], *, video_codec: str = "") -> list[str]:
    """Re-mux Plex's TS HLS into fMP4 HLS with zero-based timestamps. The picture is copied;
    the sound becomes AAC, because Plex may send MP3, which some browsers refuse in MP4."""
    command = [
        ffmpeg,
        "-nostats",
        "-loglevel",
        "info",  # says where the input begins (see _INPUT_START)
        "-y",
        "-headers",
        header_block(headers),
        "-live_start_index",
        "0",
        "-i",
        playlist_url,
        "-map",
        "0:v:0?",
        "-map",
        "0:a:0?",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        # Sound that starts after the picture waits its turn (see engine/late_sound.py).
        # The layouts are those AAC can name; players refuse 5.1(side) and 7.1 as they come.
        "-af",
        f"{silence_until_sound()[1]},aformat=channel_layouts=5.1|stereo|mono",
    ]
    if video_codec.lower() in {"hevc", "h265"}:
        command += ["-tag:v", "hvc1"]
    return command + _HLS_OUT


class PlexBackend(RunBackend):
    kind = "plex"

    def __init__(
        self,
        item: dict[str, Any],
        user: Any,
        profile: Any,
        *,
        quality: str = "original",
        db: Any = None,
        settings: Any = None,
        workdir: Path,
        ffmpeg: str = "ffmpeg",
        parent_session_id: str = "",
        fetch: Optional[Callable[..., Any]] = None,
        spawner: Optional[Spawner] = None,
        clock: Any = None,
    ) -> None:
        kwargs: dict[str, Any] = {"workdir": workdir, "spawner": spawner}
        if clock is not None:
            kwargs["clock"] = clock
        super().__init__(**kwargs)
        self.item = dict(item)
        self.user = user
        self.profile = profile
        self.quality = str(quality or "original")
        self.db = db
        self.settings = settings
        self.ffmpeg = ffmpeg
        self.parent_session_id = parent_session_id
        self._fetch = fetch
        self.library: Any = None  # projectionist.library.playback.PlaybackSession
        self._pause: Callable[[float], None] = time.sleep

    # --- Plex side (existing library code) ---------------------------------
    def _open_library(self, at_ms: int) -> None:
        from projectionist.library.playback import get_session, start_playback

        rating_key = str(self.item.get("rating_key") or "")
        kwargs: dict[str, Any] = {
            "rating_key": rating_key,
            "user": self.user,
            "profile": self.profile,
            "parent_session_id": self.parent_session_id or None,
            "audio_file_index": self.audio_id,
        }
        if self._fetch is not None:
            kwargs["fetch"] = self._fetch
        if int(at_ms) <= 0:
            kwargs["start_over"] = True
        else:
            kwargs["offset_ms"] = int(at_ms)
        started = start_playback(self.db, self.settings, **kwargs)
        self.library = get_session(str(started.get("session_id") or ""), user_id=str(getattr(self.user, "id", "") or ""))
        if self.quality != "original":
            self._library_call("change", at_ms)

    def _library_call(self, what: str, at_ms: int) -> None:
        from projectionist.library.playback import change_playback_quality, seek_playback

        kwargs: dict[str, Any] = {"db": self.db}
        if self._fetch is not None:
            kwargs["fetch"] = self._fetch
        if what == "seek":
            seek_playback(self.library, int(at_ms), **kwargs)
        elif what == "change":
            change_playback_quality(self.library, self.quality, int(at_ms), **kwargs)

    def _plex_media_url(self) -> str:
        from projectionist.library.playback import UNIVERSAL_HLS_MASTER

        library = self.library
        body = getattr(library, "initial_master_body", b"") or b""
        url = str(getattr(library, "initial_master_url", "") or "")
        if not url:
            url = f"{library.plex_base}{UNIVERSAL_HLS_MASTER}"
        return variant_url(body, url) if body else url

    def _headers(self) -> dict[str, str]:
        from projectionist.library.playback import plex_identity_headers

        return dict(plex_identity_headers(self.library.token))

    # --- RunBackend ---------------------------------------------------------
    def start(self, at_ms: int) -> BackendStart:
        target = max(0, int(at_ms))
        if self.library is None:
            self._open_library(target)
        else:
            self._library_call("seek", target)
        return self._begin(target)

    def _begin(self, target: int) -> BackendStart:
        """Start re-muxing, and say where in the film Plex's stream really begins."""
        started = super().start(target)
        if target <= 0:
            return started
        began = self._began_ms(started.directory)
        if began is None or not _BEFORE_FILM_MS <= began <= target + _AFTER_TARGET_MS:
            logger.warning("Plex's stream did not say where it begins (asked for %s ms, read %s)", target, began)
            return started
        return replace(started, actual_start_ms=max(0, began))

    def _began_ms(self, directory: Optional[Path]) -> Optional[int]:
        if directory is None:
            return None
        deadline = self._clock() + _START_KNOWN_WITHIN_S
        while True:
            ended = not self.pids()  # looked at first: what it said last still counts
            try:
                said = (directory / "ffmpeg.log").read_text(encoding="utf-8", errors="replace")
            except OSError:
                said = ""
            found = _INPUT_START.search(said)
            if found:
                return int(round((float(found.group(1)) - _PLEX_CLOCK_AHEAD_S) * 1000))
            if ended or self._clock() >= deadline:
                return None
            self._pause(0.05)

    def seek(self, at_ms: int) -> BackendStart:
        return self.start(at_ms)

    def set_quality(self, step: str) -> BackendStart:
        self.quality = str(step or "original")
        if self.library is None:
            return self.start(self._position_ms)
        self._library_call("change", self._position_ms)
        return self._begin(self._position_ms)

    def set_audio(self, track_id: str) -> None:
        """Choose the track in Plex. The seek that follows starts the stream with it."""
        from projectionist.library.playback import select_file_audio

        if self.library is not None and track_id:
            select_file_audio(self.library, track_id, fetch=self._fetch)
        super().set_audio(track_id)

    def playing_audio_id(self) -> Optional[str]:
        """The track Plex is playing, by its position in the file. None when Plex didn't say."""
        ids = getattr(self.library, "audio_ids_by_file_index", None) or {}
        playing = str(getattr(self.library, "selected_audio_stream_id", "") or "")
        return next((index for index, stream_id in ids.items() if stream_id == playing), None)

    def _argv(self, at_ms: int) -> list[str]:
        del at_ms  # Plex already started at the position; our ffmpeg only re-muxes.
        codec = str(getattr(self.library, "video_codec", "") or "") if getattr(self.library, "copy_video", False) else "h264"
        return rewrap_command(self.ffmpeg, self._plex_media_url(), self._headers(), video_codec=codec)

    def ping(self) -> None:
        """Keep Plex's transcode alive while the player is paused."""
        if self.library is None:
            return
        from projectionist.library.playback import ping_plex_session

        if self._fetch is not None:
            ping_plex_session(self.library, fetch=self._fetch)
        else:
            ping_plex_session(self.library)

    def stop(self) -> None:
        super().stop()
        library, self.library = self.library, None
        if library is None:
            return
        from projectionist.library.playback import PlaybackError, forget_session, stop_playback

        try:
            kwargs: dict[str, Any] = {}
            if self._fetch is not None:
                kwargs["fetch"] = self._fetch
            stop_playback(self.db, library, **kwargs)
        except (PlaybackError, OSError):
            pass
        forget_session(library.session_id)
