"""Stream hub: one tuner read per antenna channel, one encoder per quality in use.

1. Tune joins the channel's ``LiveStream`` if one is running (no tuner, no CPU).
2. Otherwise it picks a tuner that carries the channel and has a free slot
   (strongest signal first), opens one read of the device's MPEG-TS, and fans
   the bytes out to an ffmpeg per quality, each writing live fMP4 HLS.
3. Every viewer gets their own path token. Viewers are tracked by playlist and
   segment fetches; an encoder with no viewer for ``idle_stop_seconds`` stops,
   and a stream with no encoder closes its read, which frees the tuner.
4. ``max_concurrent_streams`` caps encoders process-wide; away-from-home viewers
   share ``remote_upload_budget_mbps`` and a per-member stream cap.

Everything is in memory under one lock, like the engine's session registry.
"""

from __future__ import annotations

import collections
import logging
import queue
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Deque, Dict, Iterable, Iterator, List, Optional, Protocol

logger = logging.getLogger(__name__)

TS_PACKET = 188
READY_TIMEOUT_S = 10.0
NO_DATA_TIMEOUT_S = 5.0
REAP_INTERVAL_S = 5.0
HARD_STOP_S = 8 * 3600
BUSY_RETRY_DELAY_S = 0.5
MAX_FAILOVERS = 3
ENCODER_QUEUE_CHUNKS = 256


@dataclass(frozen=True)
class Quality:
    name: str
    height: int
    video_kbps: int
    audio_kbps: int

    @property
    def total_mbps(self) -> float:
        return round((self.video_kbps + self.audio_kbps) / 1000 * 1.05, 2)


QUALITIES: Dict[str, Quality] = {
    "high": Quality("high", 720, 5000, 160),
    "medium": Quality("medium", 540, 2500, 128),
    "low": Quality("low", 360, 1000, 96),
}
QUALITY_ORDER = ("high", "medium", "low")


# ── Errors the routes turn into 4xx/5xx ──────────────────────────────────────


class HubError(RuntimeError):
    status_code = 500
    code = "live_ota_error"

    def __init__(self, message: str, *, on_now: Optional[List[str]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.on_now = on_now or []


class TunersBusy(HubError):
    status_code = 409
    code = "tuners_busy"


class StreamsBusy(HubError):
    status_code = 409
    code = "streams_busy"


class RemoteLimit(HubError):
    status_code = 409
    code = "remote_limit"


class TunerOffline(HubError):
    status_code = 502
    code = "tuner_offline"


class NoSignalError(HubError):
    status_code = 502
    code = "no_signal"


class StreamNotFound(HubError):
    status_code = 404
    code = "not_found"


class StreamNotReady(HubError):
    status_code = 504
    code = "not_ready"


# ── Pluggable I/O (real by default, fakes in tests) ──────────────────────────


class DeviceBusy(Exception):
    """The device has no free tuner: ``X-HDHomeRun-Error: 805`` (or a bare 503)."""


class NoSignal(Exception):
    """The device tuned but found nothing to send (e.g. ``807 No Video Data``)."""


# Below these a tuner holds the channel but can't put a steady picture together.
WEAK_SIGNAL_QUALITY = 50
WEAK_SYMBOL_QUALITY = 90


def signal_is_weak(signal: Dict[str, object]) -> bool:
    """True when the tuner's own figures explain a missing picture."""

    def below(name: str, floor: int) -> bool:
        value = signal.get(name)
        return isinstance(value, int) and value < floor

    return below("signal_quality", WEAK_SIGNAL_QUALITY) or below("symbol_quality", WEAK_SYMBOL_QUALITY)


def no_signal_message(guide_number: str, *, weak: bool = False) -> str:
    why = "Its signal is too weak." if weak else "No signal is coming in for it."
    return f"{guide_number} isn't available right now. {why} Other channels may still work."


class SourceReader(Protocol):
    def chunks(self) -> Iterator[bytes]: ...

    def close(self) -> None: ...


class EncoderProcess(Protocol):
    def write(self, data: bytes) -> None: ...

    def alive(self) -> bool: ...

    def stop(self) -> None: ...

    def stderr_tail(self) -> List[str]: ...


OpenSource = Callable[[str], SourceReader]
SpawnEncoder = Callable[[List[str], Path], EncoderProcess]


class HttpSourceReader:
    """One HTTP read of a tuner stream. Raises ``DeviceBusy`` on 503 / 805."""

    def __init__(self, url: str) -> None:
        import httpx

        from projectionist.live_ota.drivers.base import split_url_auth

        # Tvheadend stream URLs carry the login; it becomes Digest/Basic auth here.
        url, auth = split_url_auth(url)
        self._client = httpx.Client(
            timeout=httpx.Timeout(NO_DATA_TIMEOUT_S, connect=3.0), follow_redirects=False, auth=auth
        )
        request = self._client.build_request("GET", url)
        try:
            self._response = self._client.send(request, stream=True)
        except httpx.ReadTimeout:
            # The tuner took the request and then sent nothing: it is there, the station isn't.
            self._client.close()
            raise NoSignal("nothing received") from None
        reason = self._response.headers.get("x-hdhomerun-error", "")
        if reason and not reason.startswith("805"):
            self.close()
            raise NoSignal(reason)
        if self._response.status_code == 503 or reason:
            self.close()
            raise DeviceBusy(reason or "503")
        if self._response.status_code != 200:
            status = self._response.status_code
            self.close()
            raise OSError(f"tuner answered HTTP {status}")

    def chunks(self) -> Iterator[bytes]:
        return self._response.iter_bytes(chunk_size=TS_PACKET * 348)

    def close(self) -> None:
        try:
            self._response.close()
        finally:
            self._client.close()


class FfmpegEncoder:
    """ffmpeg reading MPEG-TS on stdin. A writer thread keeps a slow encoder from stalling the read."""

    def __init__(self, args: List[str], out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        self._proc = subprocess.Popen(  # noqa: S603 - args are built here, never from input
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            cwd=str(out_dir),
        )
        self._queue: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=ENCODER_QUEUE_CHUNKS)
        self._stderr: Deque[str] = collections.deque(maxlen=200)
        self.dropped = 0
        threading.Thread(target=self._pump, daemon=True, name="live-ota-enc-in").start()
        threading.Thread(target=self._drain, daemon=True, name="live-ota-enc-err").start()

    def _pump(self) -> None:
        stdin = self._proc.stdin
        assert stdin is not None
        while True:
            data = self._queue.get()
            if data is None:
                break
            try:
                stdin.write(data)
            except (BrokenPipeError, ValueError, OSError):
                break
        try:
            stdin.close()
        except OSError:
            pass

    def _drain(self) -> None:
        stderr = self._proc.stderr
        assert stderr is not None
        for line in iter(stderr.readline, b""):
            self._stderr.append(line.decode("utf-8", errors="replace").rstrip())

    def write(self, data: bytes) -> None:
        try:
            self._queue.put_nowait(data)
        except queue.Full:
            self.dropped += 1

    def alive(self) -> bool:
        return self._proc.poll() is None

    def stop(self) -> None:
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    def stderr_tail(self) -> List[str]:
        return list(self._stderr)


def encoder_args(quality: Quality, *, profile: str = "balanced", ffmpeg: str = "ffmpeg") -> List[str]:
    """ffmpeg for one quality: MPEG-TS on stdin → live fMP4 HLS in the working directory.

    Balanced deinterlaces to 30p (``bwdif`` send_frame, ``-fpsmax 30``); Full motion
    keeps 60p. Keyframe every 2 s with scene-cut off so every segment starts clean.
    CEA-608/708 captions ride into H.264 SEI (``-a53cc 1``), which the phase 0 spike
    confirmed hls.js renders from fMP4.
    """
    full_motion = profile == "full_motion"
    fps = 60 if full_motion else 30
    deint = "send_field" if full_motion else "send_frame"
    video_filter = f"bwdif=mode={deint}:deint=interlaced,scale=-2:'min({quality.height},ih)'"
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-fflags",
        "+genpts+discardcorrupt",
        "-analyzeduration",
        "1M",
        "-probesize",
        "1M",
        "-f",
        "mpegts",
        "-i",
        "pipe:0",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        video_filter,
        "-fpsmax",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-crf",
        "22",
        "-maxrate",
        f"{quality.video_kbps}k",
        "-bufsize",
        f"{quality.video_kbps * 2}k",
        "-g",
        str(fps * 2),
        "-keyint_min",
        str(fps * 2),
        "-sc_threshold",
        "0",
        "-a53cc",
        "1",
        "-c:a",
        "aac",
        "-b:a",
        f"{quality.audio_kbps}k",
        "-ac",
        "2",
        "-f",
        "hls",
        # Cut at every keyframe: 1 s is under one GOP, so segments run one GOP (~2 s).
        # "2" would miss a 2.002 s keyframe at 29.97 fps and double every segment.
        "-hls_time",
        "1",
        "-hls_list_size",
        "8",
        "-hls_segment_type",
        "fmp4",
        "-hls_flags",
        "delete_segments+independent_segments",
        "-hls_fmp4_init_filename",
        "init.mp4",
        "-hls_segment_filename",
        "seg%06d.m4s",
        "index.m3u8",
    ]


# ── Registry ─────────────────────────────────────────────────────────────────


@dataclass
class TunerCandidate:
    """One way to receive a channel. ``url`` stays on the server."""

    tuner_id: str
    tuner_slots: int
    guide_number: str
    url: str
    signal: Optional[int] = None


@dataclass
class HubLimits:
    max_encoders: int = 2
    idle_stop_s: float = 30.0
    profile: str = "balanced"
    remote_budget_mbps: float = 10.0
    remote_streams_per_member: int = 2


@dataclass
class Viewer:
    token: str
    user_id: str
    quality: str
    remote: bool
    joined_at: float
    last_seen: float


@dataclass
class Encoder:
    quality: str
    out_dir: Path
    process: EncoderProcess
    started_at: float


@dataclass
class LiveStream:
    id: str
    channel_id: str
    tuner_id: str
    guide_number: str
    url: str
    folder: Path
    started_at: float
    reader: Optional[SourceReader] = None
    encoders: Dict[str, Encoder] = field(default_factory=dict)
    viewers: Dict[str, Viewer] = field(default_factory=dict)
    stopping: bool = False
    stop_reason: str = ""
    bytes_in: int = 0
    last_data_at: float = 0.0
    # Other tuners that carry the channel, for failover when this read dies.
    candidates: List["TunerCandidate"] = field(default_factory=list)
    failovers: int = 0
    failing_over: bool = False


@dataclass
class TuneTicket:
    stream_id: str
    token: str
    quality: str
    joined_existing: bool
    remote: bool
    tuner_id: str
    stepped_down: bool = False

    @property
    def playlist_path(self) -> str:
        return f"/api/live-ota/streams/{self.stream_id}/{self.token}/index.m3u8"


class StreamHub:
    def __init__(
        self,
        root: Path,
        *,
        open_source: OpenSource = HttpSourceReader,
        spawn_encoder: SpawnEncoder = FfmpegEncoder,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        ready_timeout_s: float = READY_TIMEOUT_S,
        start_threads: bool = True,
    ) -> None:
        self.root = root
        self._open_source = open_source
        self._spawn_encoder = spawn_encoder
        self._clock = clock
        self._sleep = sleep
        self._ready_timeout_s = ready_timeout_s
        self._start_threads = start_threads
        self._lock = threading.RLock()
        self._streams: Dict[str, LiveStream] = {}
        self._by_channel: Dict[str, str] = {}
        # Channels whose first viewer is opening a tuner; others wait and join that stream.
        self._opening: Dict[str, threading.Event] = {}
        # PSIP idle sweep: tuner_id -> cancel event. A viewer's tune always wins.
        self._sweeps: Dict[str, threading.Event] = {}
        self._reaper: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.limits = HubLimits()
        # Health hook: (event, info) for tuner_unreachable, no_signal, failover. Never names a member.
        self.on_event: Optional[Callable[[str, Dict[str, object]], None]] = None
        # (tuner_id, guide_number) -> the tuner slot on that channel, with its signal figures.
        self.read_signal: Optional[Callable[[str, str], Optional[Dict[str, object]]]] = None

    def _emit(self, event: str, **info: object) -> None:
        hook = self.on_event
        if hook is None:
            return
        try:
            hook(event, dict(info))
        except Exception:  # noqa: BLE001 - health never breaks playback
            logger.exception("live_ota hub event hook failed")

    def _signal_now(self, tuner_id: str, guide_number: str) -> Dict[str, object]:
        """What the tuner says about its signal on a channel; {} when it can't say."""
        if self.read_signal is None:
            return {}
        try:
            return self.read_signal(tuner_id, guide_number) or {}
        except Exception:  # noqa: BLE001 - a missing figure never hides the real failure
            logger.debug("live_ota signal read failed", exc_info=True)
            return {}

    def _why_not_ready(self, stream: LiveStream, encoder: Encoder) -> HubError:
        """Why a tuned channel gave no picture in time. Asked while the tuner is still on it."""
        number = stream.guide_number
        signal = self._signal_now(stream.tuner_id, number)
        weak = signal_is_weak(signal)
        logger.info(
            "live_ota: %s gave no picture via %s: strength=%s quality=%s symbols=%s received=%s bytes",
            number,
            stream.tuner_id,
            signal.get("signal_strength"),
            signal.get("signal_quality"),
            signal.get("symbol_quality"),
            stream.bytes_in,
        )
        if weak or (stream.bytes_in == 0 and encoder.process.alive()):
            self._emit("no_signal", tuner_id=stream.tuner_id, guide_number=number, signal=signal)
            return NoSignalError(no_signal_message(number, weak=weak))
        return StreamNotReady(f"{number} didn't start in time. Try again.")

    # ── housekeeping ─────────────────────────────────────────────────────

    def clean_stale_folders(self) -> int:
        """Remove session folders left by a previous process (streams are in memory)."""
        if not self.root.exists():
            return 0
        removed = 0
        with self._lock:
            live = {s.folder for s in self._streams.values()}
        for child in self.root.iterdir():
            if child.is_dir() and child not in live:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        return removed

    def _ensure_reaper(self) -> None:
        if not self._start_threads or (self._reaper and self._reaper.is_alive()):
            return
        self._stop_event.clear()
        self._reaper = threading.Thread(target=self._reap_loop, daemon=True, name="live-ota-reaper")
        self._reaper.start()

    def _reap_loop(self) -> None:
        while not self._stop_event.wait(REAP_INTERVAL_S):
            try:
                self.reap()
            except Exception:  # noqa: BLE001 - keep reaping
                logger.exception("live_ota reaper failed")

    def shutdown(self) -> None:
        self._stop_event.set()
        for stream_id in list(self._streams):
            self.stop_stream(stream_id, reason="shutdown")

    # ── counts ───────────────────────────────────────────────────────────

    def encoder_count(self) -> int:
        with self._lock:
            return sum(len(s.encoders) for s in self._streams.values() if not s.stopping)

    def tuner_in_use(self, tuner_id: str) -> int:
        with self._lock:
            return sum(1 for s in self._streams.values() if s.tuner_id == tuner_id and not s.stopping)

    def channels_on(self) -> List[str]:
        with self._lock:
            return sorted(s.channel_id for s in self._streams.values() if not s.stopping)

    def watching_counts(self) -> Dict[str, int]:
        """Viewers per channel that's on: the busy sheet's ``2 watching``."""
        with self._lock:
            counts: Dict[str, int] = {}
            for stream in self._streams.values():
                if stream.stopping:
                    continue
                counts[stream.channel_id] = counts.get(stream.channel_id, 0) + len(stream.viewers)
            return counts

    def _remote_load(self, *, exclude_token: str = "") -> float:
        total = 0.0
        for stream in self._streams.values():
            for viewer in stream.viewers.values():
                if viewer.remote and viewer.token != exclude_token:
                    total += QUALITIES[viewer.quality].total_mbps
        return total

    def _remote_streams_for(self, user_id: str) -> int:
        return sum(
            1
            for s in self._streams.values()
            for v in s.viewers.values()
            if v.remote and v.user_id == user_id
        )

    # ── PSIP idle sweep ──────────────────────────────────────────────────

    def begin_sweep(self, tuner_id: str) -> Optional[threading.Event]:
        """Reserve a tuner for a PSIP read. None while anyone is watching antenna TV."""
        with self._lock:
            if any(not s.stopping for s in self._streams.values()) or self._sweeps:
                return None
            event = threading.Event()
            self._sweeps[tuner_id] = event
            return event

    def end_sweep(self, tuner_id: str) -> None:
        with self._lock:
            self._sweeps.pop(tuner_id, None)

    def cancel_sweeps(self) -> int:
        with self._lock:
            events = list(self._sweeps.values())
        for event in events:
            event.set()
        return len(events)

    def sweeping(self) -> List[str]:
        with self._lock:
            return sorted(self._sweeps)

    # ── tune ─────────────────────────────────────────────────────────────

    def _pick_quality(self, wanted: str, *, remote: bool, user_id: str) -> tuple[str, bool]:
        if not remote:
            return wanted, False
        if self._remote_streams_for(user_id) >= self.limits.remote_streams_per_member:
            raise RemoteLimit(
                f"You can watch {self.limits.remote_streams_per_member} antenna channels at once away from home."
            )
        load = self._remote_load()
        start = QUALITY_ORDER.index(wanted)
        for name in QUALITY_ORDER[start:]:
            if load + QUALITIES[name].total_mbps <= self.limits.remote_budget_mbps:
                return name, name != wanted
        raise RemoteLimit("Your home internet upload is already in use by other antenna streams away from home.")

    def tune(
        self,
        channel_id: str,
        candidates: Iterable[TunerCandidate],
        *,
        user_id: str,
        quality: str = "high",
        remote: bool = False,
    ) -> TuneTicket:
        if quality not in QUALITIES:
            quality = "high"
        candidates = list(candidates)
        while True:
            with self._lock:
                opening = self._opening.get(channel_id)
                if opening is None:
                    self._opening[channel_id] = threading.Event()
                    break
            # A second read of the same channel would take another tuner, or be told
            # "tuners busy" about its own channel.
            opening.wait()
        try:
            stream, quality, stepped, joined = self._join_or_open(
                channel_id, candidates, user_id=user_id, quality=quality, remote=remote
            )
        finally:
            with self._lock:
                self._opening.pop(channel_id).set()
        with self._lock:
            if quality not in stream.encoders:
                if self.encoder_count() >= self.limits.max_encoders:
                    if not stream.encoders:
                        self.stop_stream(stream.id, reason="cap")
                    raise StreamsBusy(
                        "Antenna TV is already running as many streams as this server allows.",
                        on_now=self.channels_on(),
                    )
                self._start_encoder(stream, quality)
            now = self._clock()
            token = secrets.token_urlsafe(24)
            stream.viewers[token] = Viewer(token, user_id, quality, remote, now, now)
            encoder = stream.encoders[quality]
        if not self._wait_ready(stream, encoder):
            failure = self._why_not_ready(stream, encoder)
            self.leave(stream.id, token)
            raise failure
        self._ensure_reaper()
        logger.info(
            "live_ota tune: channel=%s tuner=%s quality=%s joined=%s remote=%s user=%s",
            channel_id,
            stream.tuner_id,
            quality,
            joined,
            remote,
            user_id,
        )
        return TuneTicket(stream.id, token, quality, joined, remote, stream.tuner_id, stepped)

    def _join_or_open(
        self,
        channel_id: str,
        candidates: List[TunerCandidate],
        *,
        user_id: str,
        quality: str,
        remote: bool,
    ) -> tuple[LiveStream, str, bool, bool]:
        """The channel's stream, opening a tuner if none is on: (stream, quality, stepped down, joined)."""
        with self._lock:
            quality, stepped = self._pick_quality(quality, remote=remote, user_id=user_id)
            stream = self._live_stream_for(channel_id)
            if stream is None and self.encoder_count() >= self.limits.max_encoders:
                raise StreamsBusy(
                    "Antenna TV is already running as many streams as this server allows.",
                    on_now=self.channels_on(),
                )
            options = [] if stream is not None else self._usable(candidates)
        joined = stream is not None
        if stream is None:
            if self.cancel_sweeps():
                # The sweep's read closes within one chunk; the 805 retry covers the overlap.
                logger.info("live_ota: PSIP sweep stopped for a viewer")
            # The device connect happens outside the lock so other viewers' fetches never wait on it.
            candidate, reader = self._connect(options, has_candidates=bool(candidates))
            with self._lock:
                stream = self._live_stream_for(channel_id)
                if stream is not None:
                    reader.close()  # someone else tuned it meanwhile; join theirs
                    joined = True
                else:
                    stream = self._register(channel_id, candidate, reader)
                    stream.candidates = candidates
        return stream, quality, stepped, joined

    def _live_stream_for(self, channel_id: str) -> Optional[LiveStream]:
        stream_id = self._by_channel.get(channel_id)
        stream = self._streams.get(stream_id or "")
        if stream is None or stream.stopping:
            return None
        return stream

    def _usable(self, candidates: List[TunerCandidate]) -> List[TunerCandidate]:
        if not candidates:
            raise TunerOffline("This channel isn't on any tuner right now.")
        usable = [c for c in candidates if self.tuner_in_use(c.tuner_id) < max(1, c.tuner_slots)]
        if not usable:
            raise TunersBusy("All antenna tuners are in use.", on_now=self.channels_on())
        usable.sort(key=lambda c: -(c.signal if c.signal is not None else -1))
        return usable

    def _connect(self, usable: List[TunerCandidate], *, has_candidates: bool) -> tuple[TunerCandidate, SourceReader]:
        busy = False
        no_signal = False
        for candidate in usable:
            for attempt in range(2):
                try:
                    return candidate, self._open_source(candidate.url)
                except DeviceBusy:
                    busy = True
                    if attempt == 0:
                        # A tuner that was just released can answer 805 for a moment.
                        self._sleep(BUSY_RETRY_DELAY_S)
                        continue
                    break
                except NoSignal as error:
                    no_signal = True
                    logger.info("live_ota: no signal on %s via %s: %s", candidate.guide_number, candidate.tuner_id, error)
                    self._emit("no_signal", tuner_id=candidate.tuner_id, guide_number=candidate.guide_number)
                    break
                except Exception as error:  # noqa: BLE001 - try the next tuner
                    logger.info("live_ota: tuner %s unreachable: %s", candidate.tuner_id, type(error).__name__)
                    self._emit("tuner_unreachable", tuner_id=candidate.tuner_id)
                    break
        if busy:
            raise TunersBusy("All antenna tuners are in use.", on_now=self.channels_on())
        if no_signal:
            raise NoSignalError(no_signal_message(usable[0].guide_number))
        raise TunerOffline("The antenna tuner isn't answering right now.")

    def _register(self, channel_id: str, candidate: TunerCandidate, reader: SourceReader) -> LiveStream:
        stream_id = secrets.token_hex(8)
        folder = self.root / stream_id
        folder.mkdir(parents=True, exist_ok=True)
        now = self._clock()
        stream = LiveStream(
            id=stream_id,
            channel_id=channel_id,
            tuner_id=candidate.tuner_id,
            guide_number=candidate.guide_number,
            url=candidate.url,
            folder=folder,
            started_at=now,
            reader=reader,
            last_data_at=now,
        )
        self._streams[stream_id] = stream
        self._by_channel[channel_id] = stream_id
        if self._start_threads:
            threading.Thread(target=self._pump, args=(stream,), daemon=True, name="live-ota-read").start()
        return stream

    def _start_encoder(self, stream: LiveStream, quality: str) -> None:
        out_dir = stream.folder / quality
        out_dir.mkdir(parents=True, exist_ok=True)
        process = self._spawn_encoder(encoder_args(QUALITIES[quality], profile=self.limits.profile), out_dir)
        stream.encoders[quality] = Encoder(quality, out_dir, process, self._clock())

    def _wait_ready(self, stream: LiveStream, encoder: Encoder) -> bool:
        """Wait until the playlist lists a segment, so the player can start at once."""
        playlist = encoder.out_dir / "index.m3u8"
        deadline = self._clock() + self._ready_timeout_s
        while self._clock() < deadline:
            if stream.stopping:
                raise NoSignalError(no_signal_message(stream.guide_number))
            try:
                if ".m4s" in playlist.read_text(encoding="utf-8", errors="ignore"):
                    return True
            except OSError:
                pass
            if not encoder.process.alive():
                return False
            self._sleep(0.1)
        return False

    # ── the read ─────────────────────────────────────────────────────────

    def feed(self, stream: LiveStream, data: bytes, remainder: bytes = b"") -> bytes:
        """Fan whole TS packets out to every encoder; return the partial packet left over."""
        buf = remainder + data
        cut = len(buf) - (len(buf) % TS_PACKET)
        if cut:
            whole = buf[:cut]
            with self._lock:
                encoders = list(stream.encoders.values())
            for encoder in encoders:
                encoder.process.write(whole)
            stream.bytes_in += cut
            stream.last_data_at = self._clock()
        return buf[cut:]

    def _pump(self, stream: LiveStream) -> None:
        while True:
            reader = stream.reader
            assert reader is not None
            remainder = b""
            reason = "ended"
            try:
                for chunk in reader.chunks():
                    if stream.stopping:
                        return
                    remainder = self.feed(stream, chunk, remainder)
            except Exception as error:  # noqa: BLE001 - signal loss, read timeout, device gone
                reason = f"signal lost ({type(error).__name__})"
            if stream.stopping:
                return
            logger.info("live_ota stream %s on %s via %s: %s", stream.id, stream.guide_number, stream.tuner_id, reason)
            try:
                reader.close()
            except Exception:  # noqa: BLE001
                pass
            self._emit("tuner_unreachable", tuner_id=stream.tuner_id)
            if self.failover(stream):
                continue
            self._emit("no_signal", tuner_id=stream.tuner_id, guide_number=stream.guide_number)
            self.stop_stream(stream.id, reason=reason)
            return

    def failover(self, stream: LiveStream) -> bool:
        """Move a stream's read to another tuner that carries the channel. Viewers and encoders stay.

        Tried when the read dies (signal loss, a tuner going offline). Up to
        ``MAX_FAILOVERS`` per stream; strongest signal first; tuners with no
        free slot are skipped. The encoders see one discontinuity.
        """
        with self._lock:
            if stream.stopping or stream.failovers >= MAX_FAILOVERS:
                return False
            failed = stream.tuner_id
            stream.failing_over = True
            others = [
                c
                for c in stream.candidates
                if c.tuner_id != failed and self.tuner_in_use(c.tuner_id) < max(1, c.tuner_slots)
            ]
        others.sort(key=lambda c: -(c.signal if c.signal is not None else -1))
        try:
            for candidate in others:
                try:
                    reader = self._open_source(candidate.url)
                except (DeviceBusy, NoSignal):
                    continue
                except Exception as error:  # noqa: BLE001
                    logger.info("live_ota failover: tuner %s unreachable: %s", candidate.tuner_id, type(error).__name__)
                    self._emit("tuner_unreachable", tuner_id=candidate.tuner_id)
                    continue
                with self._lock:
                    if stream.stopping:
                        reader.close()
                        return False
                    stream.reader = reader
                    stream.tuner_id = candidate.tuner_id
                    stream.guide_number = candidate.guide_number
                    stream.url = candidate.url
                    stream.failovers += 1
                    stream.last_data_at = self._clock()
                logger.info("live_ota failover: stream %s %s → %s", stream.id, failed, candidate.tuner_id)
                self._emit("failover", from_tuner=failed, tuner_id=candidate.tuner_id, guide_number=candidate.guide_number)
                return True
            return False
        finally:
            stream.failing_over = False

    # ── viewers ──────────────────────────────────────────────────────────

    def resolve_file(self, stream_id: str, token: str, name: str) -> Path:
        """Path of a playlist, init or segment for this viewer. Unknown token → 404."""
        if not name or "/" in name or "\\" in name or name.startswith("."):
            raise StreamNotFound("Not found.")
        if not (name == "index.m3u8" or name == "init.mp4" or (name.startswith("seg") and name.endswith(".m4s"))):
            raise StreamNotFound("Not found.")
        with self._lock:
            stream = self._streams.get(stream_id)
            viewer = stream.viewers.get(token) if stream and not stream.stopping else None
            if stream is None or viewer is None:
                raise StreamNotFound("Not found.")
            viewer.last_seen = self._clock()
            encoder = stream.encoders.get(viewer.quality)
            if encoder is None:
                raise StreamNotFound("Not found.")
            path = encoder.out_dir / name
        if not path.is_file():
            raise StreamNotFound("Not found.")
        return path

    def viewer(self, stream_id: str, token: str) -> Optional[Viewer]:
        with self._lock:
            stream = self._streams.get(stream_id)
            return stream.viewers.get(token) if stream else None

    def leave(self, stream_id: str, token: str) -> bool:
        with self._lock:
            stream = self._streams.get(stream_id)
            if stream is None or stream.viewers.pop(token, None) is None:
                return False
            self._trim(stream)
            return True

    def _trim(self, stream: LiveStream) -> None:
        in_use = {v.quality for v in stream.viewers.values()}
        for quality in [q for q in stream.encoders if q not in in_use]:
            stream.encoders.pop(quality).process.stop()
            shutil.rmtree(stream.folder / quality, ignore_errors=True)
        if not stream.encoders:
            self.stop_stream(stream.id, reason="no viewers")

    def reap(self) -> None:
        now = self._clock()
        with self._lock:
            for stream in list(self._streams.values()):
                if stream.stopping:
                    continue
                if now - stream.started_at > HARD_STOP_S:
                    self.stop_stream(stream.id, reason="8 hour limit")
                    continue
                if stream.failing_over:
                    continue
                if now - stream.last_data_at > NO_DATA_TIMEOUT_S * 2 and stream.bytes_in:
                    self.stop_stream(stream.id, reason="no data")
                    continue
                for token, viewer in list(stream.viewers.items()):
                    if now - viewer.last_seen > self.limits.idle_stop_s:
                        stream.viewers.pop(token, None)
                for quality, encoder in list(stream.encoders.items()):
                    if not encoder.process.alive() and now - encoder.started_at > 2:
                        logger.info("live_ota encoder %s/%s exited", stream.id, quality)
                        stream.encoders.pop(quality)
                        for token in [t for t, v in stream.viewers.items() if v.quality == quality]:
                            stream.viewers.pop(token, None)
                self._trim(stream)

    def stop_stream(self, stream_id: str, *, reason: str = "stopped") -> bool:
        with self._lock:
            stream = self._streams.get(stream_id)
            if stream is None or stream.stopping:
                return False
            stream.stopping = True
            stream.stop_reason = reason
            encoders = list(stream.encoders.values())
            stream.encoders.clear()
            stream.viewers.clear()
            if self._by_channel.get(stream.channel_id) == stream_id:
                self._by_channel.pop(stream.channel_id, None)
            self._streams.pop(stream_id, None)
        for encoder in encoders:
            encoder.process.stop()
        if stream.reader is not None:
            try:
                stream.reader.close()
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(stream.folder, ignore_errors=True)
        logger.info("live_ota stream stopped: %s channel=%s reason=%s", stream_id, stream.channel_id, reason)
        return True

    def stop_for_tuner(self, tuner_id: str) -> int:
        with self._lock:
            ids = [s.id for s in self._streams.values() if s.tuner_id == tuner_id]
        return sum(1 for stream_id in ids if self.stop_stream(stream_id, reason="tuner scan"))

    def snapshot(self) -> List[dict]:
        now = self._clock()
        with self._lock:
            return [
                {
                    "id": s.id,
                    "channel_id": s.channel_id,
                    "tuner_id": s.tuner_id,
                    "guide_number": s.guide_number,
                    "uptime_s": int(now - s.started_at),
                    "failovers": s.failovers,
                    "qualities": sorted(s.encoders),
                    "viewers": [
                        {"user_id": v.user_id, "quality": v.quality, "remote": v.remote}
                        for v in s.viewers.values()
                    ],
                    "bytes_in": s.bytes_in,
                    "dropped_chunks": sum(int(getattr(e.process, "dropped", 0)) for e in s.encoders.values()),
                    "log_tail": [line for e in s.encoders.values() for line in e.process.stderr_tail()[-20:]],
                }
                for s in self._streams.values()
            ]


_HUB: Optional[StreamHub] = None


def get_hub(data_dir: Path) -> StreamHub:
    global _HUB
    if _HUB is None:
        _HUB = StreamHub(Path(data_dir) / "live_ota" / "sessions")
        _HUB.clean_stale_folders()
    return _HUB


def peek_hub() -> Optional[StreamHub]:
    return _HUB
