"""File and copy backends: the engine's own producers, behind one interface.

Nothing here re-implements a producer. The ffmpeg command lines are today's
engine builders (``remux_command``, the copied-HLS packer the audio plan
uses, ``quality_transcode_command``) and the keyframe anchor is today's
``probe_copy_seek_anchor``. The backend adds a run directory per (re)start,
process tracking and health.

The media path is ``asset.local_path``: the one path the shared resolver
(``describe_title`` → Plex part path → ``pathmap`` + media roots) produced.
A backend never builds a media path itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from projectionist.engine import beside_copies
from projectionist.engine.audio import audio_encode_codec
from projectionist.engine.late_sound import sound_is_late
from projectionist.engine.planner import canonical_codec
from projectionist.engine.profiles import DeviceProfile, transcode_profile_for_quality
from projectionist.engine.quality import DEFAULT_CONVERT_QUALITY, ORIGINAL_QUALITY, quality_step_by_id
from projectionist.engine.source import MediaAsset
from projectionist.playback.backends.base import BackendStart, RunBackend, Spawner
from projectionist.playback.backends.prepared import TrackNotHere
from projectionist.playback.encode_cap import acquire_encode_slot, held_encodes, release_encode_slot

PLANS = ("direct", "remux", "try", "audio", "transcode")
# Software transcode output is 1080p H.264 at most (playback tiers doc).
MAX_TRANSCODE_LINES = 1080
_HDR = {"hdr10", "hdr", "hlg", "pq", "dolby-vision", "dv"}

AnchorProbe = Callable[[Path, float], Optional[float]]


def video_stream(asset: MediaAsset) -> Any:
    probe = asset.probe
    for stream in probe.streams if probe is not None else []:
        if stream.codec_type == "video":
            return stream
    return None


def is_4k_or_hdr(asset: MediaAsset) -> bool:
    stream = video_stream(asset)
    if stream is None:
        return False
    height = int(getattr(stream, "height", 0) or 0)
    width = int(getattr(stream, "width", 0) or 0)
    hdr = str(getattr(stream, "hdr", "") or "").strip().lower()
    return height >= 2000 or width >= 3200 or hdr in _HDR


def guard_software_transcode(asset: MediaAsset) -> None:
    """The planner never software-transcodes 4K or HDR (tiers doc). Raise instead."""
    if is_4k_or_hdr(asset):
        raise ValueError("This server never software-transcodes 4K or HDR video.")


def _audio_streams(asset: MediaAsset) -> list[Any]:
    probe = asset.probe
    return [s for s in (probe.streams if probe is not None else []) if s.codec_type == "audio"]


def delivered_audio(probe: Any, audio_id: Optional[str]) -> Any:
    """The audio track a run carries: the chosen one, else the file's first."""
    streams = [s for s in (getattr(probe, "streams", None) or []) if s.codec_type == "audio"]
    return next((s for s in streams if str(s.index) == str(audio_id or "")), streams[0] if streams else None)


def delivered_plan(plan: str, stream: Any, profile: Any, path: Any = None) -> str:
    """``plan``, or ``audio`` when it would copy a track this device can't play,
    or one in ``path`` that starts late: a copy would lose the wait.

    The run and the playlist that describes it both ask here, so they agree.
    """
    codec = canonical_codec(getattr(stream, "codec", "") or "")
    if plan not in {"direct", "remux", "try"} or not codec or profile is None:
        return plan
    if codec not in {canonical_codec(name) for name in profile.audio}:
        return "audio"
    return "audio" if sound_is_late(path, stream.index) and audio_encode_codec(profile) else plan


def _map_audio(argv: list[str], index: Optional[int]) -> list[str]:
    """Point the builder's ``-map 0:a:0`` (or ``0:a:0?``) at stream ``index`` of the file."""
    if index is None:
        return argv
    out = list(argv)
    for i, item in enumerate(out):
        if item in {"0:a:0", "0:a:0?"} and i > 0 and out[i - 1] == "-map":
            out[i] = f"0:{int(index)}"
    return out


class FileBackend(RunBackend):
    """Direct, remux (and ``try``), audio-only and software transcode from the original file."""

    kind = "file"

    def __init__(
        self,
        asset: MediaAsset,
        profile: DeviceProfile,
        plan: str,
        *,
        ffmpeg: str,
        workdir: Path,
        audio_codec: str = "",
        spawner: Optional[Spawner] = None,
        anchor_probe: Optional[AnchorProbe] = None,
        clock: Any = None,
        convert_quality: str = DEFAULT_CONVERT_QUALITY,
    ) -> None:
        if plan not in PLANS:
            raise ValueError(f"unknown file plan: {plan}")
        if not asset.local_path:
            raise ValueError("this title has no readable file")
        if plan == "transcode":
            guard_software_transcode(asset)
        kwargs: dict[str, Any] = {"workdir": workdir, "spawner": spawner}
        if clock is not None:
            kwargs["clock"] = clock
        super().__init__(**kwargs)
        self.asset = asset
        self.profile = profile
        self.plan = plan
        self.base_plan = plan
        self.ffmpeg = ffmpeg
        self.audio_codec = audio_codec
        self.convert_quality = convert_quality
        self._anchor_probe = anchor_probe
        self._encode_starting = False
        # Where a copied picture starts, from the place asked for. None when that is unknown.
        self._lead_s: Optional[float] = 0.0

    @property
    def source(self) -> Path:
        return Path(str(self.asset.local_path))

    # --- Backend -----------------------------------------------------------
    def configure(self, *, quality: str = ORIGINAL_QUALITY, audio_id: Optional[str] = None) -> None:
        super().configure(quality=quality, audio_id=audio_id)
        if self.quality != ORIGINAL_QUALITY:
            guard_software_transcode(self.asset)
            self.plan = "transcode"

    def set_quality(self, step: str):
        wanted = str(step or ORIGINAL_QUALITY)
        if wanted != ORIGINAL_QUALITY:
            guard_software_transcode(self.asset)
            self.plan = "transcode"
        else:
            self.plan = self.base_plan
        return super().set_quality(wanted)

    # --- RunBackend hooks ----------------------------------------------------
    def _anchor_ms(self, at_ms: int) -> int:
        target = max(0, int(at_ms))
        self._lead_s = 0.0
        if target <= 0 or self.plan == "transcode":
            # A transcode seeks accurately: it starts where it was asked to.
            return target
        probe = self._anchor_probe
        if probe is None:
            from projectionist.engine.remux import probe_copy_seek_anchor

            def probe(path: Path, offset_s: float) -> Optional[float]:
                return probe_copy_seek_anchor(path, offset_s, ffmpeg=self.ffmpeg)

        anchor_s = probe(self.source, target / 1000.0)
        if anchor_s is None:
            self._lead_s = None
            return target
        # A copy starts on the keyframe at or before the target, never after it.
        self._lead_s = min(0.0, anchor_s - target / 1000.0)
        return max(0, min(target, int(round(anchor_s * 1000))))

    def _audio_index(self) -> Optional[int]:
        if not self.audio_id:
            return None
        for stream in _audio_streams(self.asset):
            if str(stream.index) == str(self.audio_id):
                return int(stream.index)
        return None

    def _audio_stream(self) -> Any:
        return delivered_audio(self.asset.probe, self.audio_id)

    def _source_channels(self) -> int:
        return int(getattr(self._audio_stream(), "channels", 0) or 0)

    def _argv(self, at_ms: int) -> list[str]:
        offset_s = max(0, int(at_ms)) / 1000.0
        sound = self._audio_stream()
        plan = delivered_plan(self.plan, sound, self.profile, self.source)
        if plan in {"direct", "remux", "try"}:
            from projectionist.engine.remux import remux_command

            return _map_audio(remux_command(self.ffmpeg, self.source, offset_s=offset_s), self._audio_index())
        if plan == "audio":
            from projectionist.engine.copied_hls import copied_hls_command

            codec = self.audio_codec or audio_encode_codec(self.profile)
            if not codec:
                raise ValueError(f"{self.profile.id} has no audio codec this server can encode")
            stream = video_stream(self.asset)
            return copied_hls_command(
                self.ffmpeg,
                self.source,
                codec,
                channels=self._source_channels(),
                max_channels=int(self.profile.max_channels or 0),
                video_codec=canonical_codec(getattr(stream, "codec", "") or "h264") or "h264",
                offset_s=offset_s,
                audio_index=self._audio_index(),
                silence_from_s=self._lead_s if sound_is_late(self.source, getattr(sound, "index", None)) else None,
            )
        return self._transcode_argv(offset_s)

    def _transcode_argv(self, offset_s: float) -> list[str]:
        from projectionist.engine.remux import quality_transcode_command

        guard_software_transcode(self.asset)
        step = quality_step_by_id(self.quality)
        if step is None:
            # A second film converting at once must not make both fall behind.
            alone = held_encodes() <= 1
            step = quality_step_by_id(self.convert_quality if alone else DEFAULT_CONVERT_QUALITY)
        assert step is not None
        target = transcode_profile_for_quality(self.profile, step)
        argv = quality_transcode_command(
            self.ffmpeg,
            self.source,
            max_width=min(target.max_width, 1920),
            max_height=min(target.max_height, MAX_TRANSCODE_LINES),
            max_bitrate_kbps=target.max_bitrate_kbps,
            audio_codec=target.audio_codec,
            audio_channels=self._source_channels(),
            max_channels=target.max_channels,
            offset_s=offset_s,
        )
        return _map_audio(argv, self._audio_index())

    def start(self, at_ms: int) -> BackendStart:
        if self.plan != "transcode":
            return super().start(at_ms)
        # The old ffmpeg ends first, so a seek never counts this film twice.
        self._end_process()
        self._encode_starting = True
        try:
            acquire_encode_slot(self, self._is_encoding)
            return super().start(at_ms)
        except Exception:
            release_encode_slot(self)
            raise
        finally:
            self._encode_starting = False

    def stop(self) -> None:
        try:
            super().stop()
        finally:
            release_encode_slot(self)

    def _is_encoding(self) -> bool:
        return self._encode_starting or bool(self.pids())


class CopyBackend(FileBackend):
    """A ready copy made ahead of time: it direct-plays or remuxes, never transcodes live."""

    kind = "copy"
    _refused = False

    def __init__(
        self,
        copy_asset: MediaAsset,
        profile: DeviceProfile,
        *,
        workdir: Path,
        ffmpeg: str,
        plan: str = "remux",
        spawner: Optional[Spawner] = None,
        anchor_probe: Optional[AnchorProbe] = None,
        clock: Any = None,
        holder: str = "",
    ) -> None:
        if plan not in {"direct", "remux"}:
            raise ValueError("a copy only direct-plays or remuxes")
        self.holder = str(holder or "")
        super().__init__(
            copy_asset,
            profile,
            plan,
            ffmpeg=ffmpeg,
            workdir=workdir,
            spawner=spawner,
            anchor_probe=anchor_probe,
            clock=clock,
        )

    def configure(self, *, quality: str = ORIGINAL_QUALITY, audio_id: Optional[str] = None) -> None:
        if str(quality or ORIGINAL_QUALITY) != ORIGINAL_QUALITY:
            raise ValueError("a copy plays at its own quality")
        identity = getattr(self.asset, "identity", None) or {}
        if identity.get("beside_copy") and audio_id is not None:
            # A copy beside the original carries one audio track: the original's default.
            # Another track is the next step's job.
            if str(audio_id) != str(identity.get("source_audio_index")):
                raise TrackNotHere("this copy carries one audio track")
            audio_id = None
        super().configure(quality=quality, audio_id=audio_id)

    def set_audio(self, track_id: str) -> None:
        # Asked by the original's track numbers. Another language starts the next step.
        identity = getattr(self.asset, "identity", None) or {}
        self._refused = bool(identity.get("beside_copy")) and str(track_id) != str(identity.get("source_audio_index"))
        super().set_audio("" if identity.get("beside_copy") else track_id)

    def start(self, at_ms: int) -> BackendStart:
        if self._refused:
            raise TrackNotHere("this copy carries one audio track")
        started = super().start(at_ms)
        if self.holder:
            beside_copies.hold(self.holder, self.asset.rating_key)
        return started

    def stop(self) -> None:
        super().stop()
        if self.holder:
            beside_copies.release(self.holder)

    def set_quality(self, step: str):
        # A copy is already the cheap tier. A lower quality is the next step's job.
        if str(step or ORIGINAL_QUALITY) != ORIGINAL_QUALITY:
            raise ValueError("a copy plays at its own quality")
        return super().set_quality(step)
