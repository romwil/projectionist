"""One playback session per play, with backends behind it (Native Play phase 1).

``PlaybackSession`` is the one source of truth for a play: member, title,
position, the fallback chain and the step in use, quality, audio and subtitle
choice, the media token, and every backend run so far. It is saved to SQLite
(``SessionStore``) so a worker restart can pick it up again.

``SessionRuntime`` holds the live backends and runs the lifecycle: ``open``,
``seek``, ``set_quality``, ``set_audio``, ``failover``, ``watch_backend`` and
``stop``. The client sees one master playlist for the whole session. A
failover appends a new run to the current epoch behind an
``EXT-X-DISCONTINUITY`` (no reload), if the next step starts exactly there; if
not, it starts a new epoch. A seek, quality or audio change always starts a
new epoch: the master URL stays the same and the client reloads it at the new
position, as both playback paths do today.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Optional

from projectionist.playback.backends.base import Backend, PLAYLIST_NAME

logger = logging.getLogger(__name__)

STATES = ("starting", "playing", "paused", "stopped")
# A backend whose playlist has not grown this long while the client keeps asking is stalled.
STALL_AFTER_S = 15.0
END_OF_CHAIN_MESSAGE = "We can't play this right now. Try again in a moment."

_EXTINF = re.compile(r"^#EXTINF:([0-9.]+)")


def derive_native_media_token(session_id: str, nonce: str) -> str:
    """HMAC of the session secret over the session id and a stored nonce (SEC-046).

    The playlist URL can be rebuilt after a restart. SQLite holds the nonce, not the token.
    """
    from projectionist.web.session_tokens import resolve_session_secret

    digest = hmac.new(
        resolve_session_secret().encode("utf-8"),
        f"{session_id}:{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


@dataclass(frozen=True)
class PlanStep:
    """One rung of the fallback chain: which backend, which plan on it, and why."""

    kind: str  # copy, file, plex
    plan: str  # direct, remux, audio, try, transcode
    reason: str

    def as_public(self) -> dict[str, str]:
        return {"kind": self.kind, "plan": self.plan, "reason": self.reason}


@dataclass
class Run:
    """One backend run: what produced it, where it started in the title, where it wrote."""

    index: int
    epoch: int
    kind: str
    plan: str
    start_ms: int
    directory: str
    # Segments of this run the playlist keeps after a swap (None while it is the live run).
    frozen_segments: Optional[int] = None

    def path(self) -> Path:
        return Path(self.directory)


@dataclass
class PlaybackSession:
    id: str
    user_id: str
    client: str
    profile_id: str
    rating_key: str
    position_ms: int
    chain: list[PlanStep]
    step_index: int = 0
    quality: str = "original"
    audio_id: Optional[str] = None
    subtitle_id: Optional[str] = None
    media_nonce: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    media_token: str = ""
    state: str = "starting"
    swaps: list[dict[str, Any]] = field(default_factory=list)
    opened_at: float = field(default_factory=time.time)
    last_seen_at: float = field(default_factory=time.time)
    # Everything below is the session's own bookkeeping.
    epoch: int = 1
    runs: list[Run] = field(default_factory=list)
    duration_ms: int = 0
    needs_respawn: bool = False
    # Where the viewer asked this epoch to start. Its first run starts there or a keyframe earlier.
    target_ms: Optional[int] = None
    # The device profile the client reported (or the named one), so a re-spawn plans the same way.
    profile: dict[str, Any] = field(default_factory=dict)
    # Title facts the open answer repeats (title, art, markers, Up next...).
    info: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    def __post_init__(self) -> None:
        if self.media_nonce:
            self.media_token = derive_native_media_token(self.id, self.media_nonce)
            return
        if self.media_token:
            return
        self.media_nonce = secrets.token_urlsafe(16)
        self.media_token = derive_native_media_token(self.id, self.media_nonce)

    @property
    def step(self) -> Optional[PlanStep]:
        if 0 <= self.step_index < len(self.chain):
            return self.chain[self.step_index]
        return None

    def epoch_runs(self) -> list[Run]:
        return [run for run in self.runs if run.epoch == self.epoch]

    def current_run(self) -> Optional[Run]:
        runs = self.epoch_runs()
        return runs[-1] if runs else None

    def epoch_origin_ms(self) -> int:
        runs = self.epoch_runs()
        return int(runs[0].start_ms) if runs else int(self.position_ms)

    def version(self) -> tuple[int, int]:
        """Grows with every new stream, so an older copy of the session can be told apart."""
        return (int(self.epoch), len(self.runs))

    def adopt(self, other: "PlaybackSession") -> None:
        """Become ``other``: this copy was loaded before a change that has since been saved."""
        for item in fields(self):
            setattr(self, item.name, getattr(other, item.name))

    def master_url(self) -> str:
        return f"/api/playback/sessions/{self.id}/{self.media_token}/master.m3u8"

    def to_row(self) -> dict[str, Any]:
        data = {
            "chain": [asdict(step) for step in self.chain],
            "step_index": self.step_index,
            "quality": self.quality,
            "audio_id": self.audio_id,
            "subtitle_id": self.subtitle_id,
            "media_nonce": self.media_nonce,
            "swaps": self.swaps,
            "epoch": self.epoch,
            "runs": [asdict(run) for run in self.runs],
            "duration_ms": self.duration_ms,
            "needs_respawn": self.needs_respawn,
            "target_ms": self.target_ms,
            "profile": self.profile,
            "info": self.info,
            "error": self.error,
        }
        return {
            "id": self.id,
            "user_id": self.user_id,
            "client": self.client,
            "profile_id": self.profile_id,
            "rating_key": self.rating_key,
            "position_ms": int(self.position_ms),
            "state": self.state,
            "data_json": json.dumps(data, separators=(",", ":"), sort_keys=True),
            "opened_at": float(self.opened_at),
            "last_seen_at": float(self.last_seen_at),
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "PlaybackSession":
        try:
            data = json.loads(row.get("data_json") or "{}")
        except (TypeError, ValueError):
            data = {}
        return cls(
            id=str(row["id"]),
            user_id=str(row.get("user_id") or ""),
            client=str(row.get("client") or ""),
            profile_id=str(row.get("profile_id") or ""),
            rating_key=str(row.get("rating_key") or ""),
            position_ms=int(row.get("position_ms") or 0),
            chain=[PlanStep(**step) for step in data.get("chain") or []],
            step_index=int(data.get("step_index") or 0),
            quality=str(data.get("quality") or "original"),
            audio_id=data.get("audio_id"),
            subtitle_id=data.get("subtitle_id"),
            media_nonce=str(data.get("media_nonce") or ""),
            media_token=str(data.get("media_token") or ""),
            state=str(row.get("state") or "starting"),
            swaps=list(data.get("swaps") or []),
            opened_at=float(row.get("opened_at") or 0.0),
            last_seen_at=float(row.get("last_seen_at") or 0.0),
            epoch=int(data.get("epoch") or 1),
            runs=[Run(**run) for run in data.get("runs") or []],
            duration_ms=int(data.get("duration_ms") or 0),
            needs_respawn=bool(data.get("needs_respawn")),
            target_ms=data.get("target_ms"),
            profile=dict(data.get("profile") or {}),
            info=dict(data.get("info") or {}),
            error=str(data.get("error") or ""),
        )


def new_session(
    *,
    user_id: str,
    client: str,
    profile_id: str,
    rating_key: str,
    position_ms: int,
    chain: list[PlanStep],
    duration_ms: int = 0,
    profile: Optional[dict[str, Any]] = None,
    info: Optional[dict[str, Any]] = None,
    now: Optional[float] = None,
) -> PlaybackSession:
    moment = time.time() if now is None else float(now)
    return PlaybackSession(
        id=str(uuid.uuid4()),
        user_id=str(user_id or ""),
        client=str(client or "web"),
        profile_id=str(profile_id or ""),
        rating_key=str(rating_key or ""),
        position_ms=max(0, int(position_ms or 0)),
        chain=list(chain),
        duration_ms=max(0, int(duration_ms or 0)),
        profile=dict(profile or {}),
        info=dict(info or {}),
        opened_at=moment,
        last_seen_at=moment,
    )


def playlist_duration_ms(text: Optional[str]) -> int:
    """Sum of ``EXTINF`` durations in a media playlist, in milliseconds."""
    if not text:
        return 0
    total = 0.0
    for line in text.splitlines():
        match = _EXTINF.match(line.strip())
        if match:
            total += float(match.group(1))
    return int(round(total * 1000))


def playlist_segment_count(text: Optional[str]) -> int:
    return sum(1 for line in (text or "").splitlines() if _EXTINF.match(line.strip()))


def read_run_playlist(run: Run) -> Optional[str]:
    path = run.path() / PLAYLIST_NAME
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


class SessionEnded(Exception):
    """The session was stopped while this request was under way. It stays stopped."""

    status_code = 404
    message = "This playback session is over."


class EndOfChain(Exception):
    """Every backend in the chain failed. The member sees an honest message."""

    status_code = 503

    def __init__(self, message: str = END_OF_CHAIN_MESSAGE) -> None:
        super().__init__(message)
        self.message = message


def end_of_chain_message(errors: list[Exception], client: str) -> str:
    """What the member reads. "Try again" only when trying again could help."""
    from projectionist.library.playback import PlexCannotPlayError

    refused = errors[-1] if errors else None
    if isinstance(refused, PlexCannotPlayError) and all(isinstance(e, PlexCannotPlayError) for e in errors):
        return refused.explain("in this browser" if client == "web" else "on this device")
    return END_OF_CHAIN_MESSAGE


def _why(error: Exception) -> str:
    """The reason a step gives for not starting. A choice it can't serve is no fault of its own."""
    return str(getattr(error, "reason", "") or "start_failed")


BackendFactory = Callable[[PlaybackSession, PlanStep], Backend]
EventSink = Callable[..., None]


@dataclass
class _Live:
    backend: Backend
    # Playlist growth tracking for the stall watchdog.
    last_length_ms: int = -1
    last_growth_at: float = 0.0


def _starts_exactly(step: PlanStep) -> bool:
    """Whether a stream begins at the very place asked for, so it can follow another one in
    the same playlist. A copied picture begins on an earlier keyframe and Plex up to many
    seconds early: joined on, they would show the film late and the clock would run ahead."""
    return step.kind == "file" and step.plan == "transcode"


class SessionRuntime:
    """Live backends for open sessions, and the lifecycle that moves between them."""

    def __init__(
        self,
        store: Any,
        factory: BackendFactory,
        *,
        emit: Optional[EventSink] = None,
        on_end_of_chain: Optional[Callable[[PlaybackSession], None]] = None,
        clock: Callable[[], float] = time.time,
        stall_after_s: float = STALL_AFTER_S,
    ) -> None:
        self.store = store
        self.factory = factory
        self.emit = emit or (lambda *args, **kwargs: None)
        self.on_end_of_chain = on_end_of_chain or (lambda session: None)
        self.clock = clock
        self.stall_after_s = float(stall_after_s)
        self._live: dict[str, _Live] = {}
        self._lock = threading.RLock()

    # --- reading --------------------------------------------------------
    def backend(self, session: PlaybackSession) -> Optional[Backend]:
        live = self._live.get(session.id)
        return live.backend if live else None

    def _catch_up(self, session: PlaybackSession) -> None:
        """Requests load their own copy of the session before they get here. Another request
        may have started a new stream since, so work on that one, not on what it replaced."""
        saved = self.store.newer(session)
        if saved is not None:
            session.adopt(saved)

    def live_pids(self) -> dict[str, list[int]]:
        with self._lock:
            return {sid: list(live.backend.pids()) for sid, live in self._live.items()}

    # --- lifecycle ------------------------------------------------------
    def open(self, session: PlaybackSession) -> PlaybackSession:
        """Start the first step that starts, at the session's position."""
        with self._lock:
            self._start_from(session, session.step_index, session.position_ms, reason="")
            return session

    def respawn(self, session: PlaybackSession) -> PlaybackSession:
        """After a restart: start the step in use again at the saved position, in a new epoch."""
        with self._lock:
            self._catch_up(session)
            if session.id in self._live:
                return session
            if self._take_up(session):
                return session
            session.epoch += 1
            session.needs_respawn = False
            self._start_from(session, session.step_index, session.position_ms, reason="")
            return session

    def _take_up(self, session: PlaybackSession) -> bool:
        """Go on with the run the player already has, when nothing about it died with the app."""
        run, step = session.current_run(), session.step
        if run is None or step is None or not run.kind == step.kind == "copy" or self.store.is_stopped(session.id):
            return False
        try:
            backend = self.factory(session, step)
            attach = getattr(backend, "attach", None)
            if not callable(attach) or not attach(run.path()):
                return False
        except Exception:  # noqa: BLE001 - the step starts again instead
            logger.info("could not take up %s again", session.id, exc_info=True)
            return False
        self._live[session.id] = _Live(backend=backend, last_growth_at=self.clock())
        session.needs_respawn = False
        self.store.save(session)
        return True

    def seek(self, session: PlaybackSession, at_ms: int) -> PlaybackSession:
        with self._lock:
            self._catch_up(session)
            target = max(0, int(at_ms))
            session.position_ms = target
            session.epoch += 1
            live = self._live.get(session.id)
            if live is None:
                self._start_from(session, session.step_index, target, reason="")
                return session
            try:
                started = live.backend.seek(target)
            except Exception as error:  # noqa: BLE001
                logger.info("seek on %s failed, moving on: %s", session.id, error)
                previous = session.step
                self._drop(session)
                self._start_from(
                    session, session.step_index + 1, target, reason=_why(error), previous=previous
                )
                return session
            self._add_run(session, started)
            return session

    def set_quality(self, session: PlaybackSession, quality: str, at_ms: Optional[int] = None) -> PlaybackSession:
        with self._lock:
            self._catch_up(session)
            if at_ms is not None:
                session.position_ms = max(0, int(at_ms))
            session.quality = str(quality or "original")
            session.epoch += 1
            live = self._live.get(session.id)
            if live is None:
                self._start_from(session, session.step_index, session.position_ms, reason="")
                return session
            note = getattr(live.backend, "note_position", None)
            if callable(note):
                note(session.position_ms)
            try:
                started = live.backend.set_quality(session.quality)
            except ValueError as error:
                # A copy, or a 4K/HDR file, cannot make that quality here: the next step can.
                logger.info("quality %s not on %s: %s", session.quality, session.id, error)
                previous = session.step
                self._drop(session)
                why = str(getattr(error, "reason", "") or "quality_unavailable")  # the file itself may be gone
                self._start_from(session, session.step_index + 1, session.position_ms, reason=why, previous=previous)
                return session
            self._add_run(session, started)
            return session

    def set_audio(self, session: PlaybackSession, track_id: str, at_ms: Optional[int] = None) -> PlaybackSession:
        with self._lock:
            self._catch_up(session)
            wanted = str(track_id or "")
            live = self._live.get(session.id)
            if live is not None:
                live.backend.set_audio(wanted)  # a refusal leaves the play as it was
            if at_ms is not None:
                session.position_ms = max(0, int(at_ms))
            session.audio_id = wanted or None
            return self.seek(session, session.position_ms)

    def failover(self, session: PlaybackSession, reason: str) -> PlaybackSession:
        """Move to the next step at the point the stable playlist has reached.

        That point is the end of what the failed run produced (never before the
        player, which cannot be past produced media), or the run's own start
        when it produced nothing, which after a seek is the seek target.

        A step that can't start exactly there (see ``_starts_exactly``) gets a new
        epoch at the viewer's place instead. The player finds its playlist refused
        and loads the session's new one.
        """
        with self._lock:
            self._catch_up(session)
            live = self._live.get(session.id)
            if live is not None and getattr(live.backend, "complete", False):
                # Its playlist was the whole film, so its end isn't where the viewer is.
                return self.player_failed(session, session.position_ms, reason)
            resume = self._produced_end_ms(session)
            run = session.current_run()
            if run is not None:
                run.frozen_segments = playlist_segment_count(read_run_playlist(run))
            previous = session.step
            self._drop(session)
            again = reason == "backend_dead" and self._deserves_another_try(session, run)
            index = session.step_index if again else session.step_index + 1
            self._start_from(session, index, resume, reason=reason, previous=previous)
            return session

    @staticmethod
    def _deserves_another_try(session: PlaybackSession, run: Optional[Run]) -> bool:
        """The last way to play died before its first segment. Plex's converter does that
        now and then and works the next time, so it gets one more start per session."""
        step = session.step
        if step is None or session.step_index != len(session.chain) - 1:
            return False
        if run is not None and run.frozen_segments:
            return False
        name = f"{step.kind}:{step.plan}"
        return not any(swap.get("from") == name and swap.get("to") == name for swap in session.swaps)

    def player_failed(self, session: PlaybackSession, at_ms: int, reason: str) -> PlaybackSession:
        """The player could not play what this step made (it could not decode or
        parse it), though the backend is healthy. Move to the next step at the
        player's position, in a new epoch, so the player reloads clean media
        instead of appending more of what it could not play."""
        with self._lock:
            self._catch_up(session)
            target = max(0, int(at_ms))
            previous = session.step
            session.position_ms = target
            session.epoch += 1
            self._drop(session)
            self._start_from(session, session.step_index + 1, target, reason=reason, previous=previous)
            return session

    def watch_backend(self, session: PlaybackSession) -> None:
        """Called on each playlist or segment request: fail over a dead or stalled backend."""
        with self._lock:
            self._catch_up(session)
            if session.state == "stopped":
                return
            live = self._live.get(session.id)
            if live is None:
                return
            health = live.backend.health()
            if health == "dead":
                self.failover(session, "backend_dead")
                return
            now = self.clock()
            length = playlist_duration_ms(live.backend.media_playlist())
            finished = "#EXT-X-ENDLIST" in (live.backend.media_playlist() or "")
            if length != live.last_length_ms:
                live.last_length_ms = length
                live.last_growth_at = now
                return
            if not finished and now - live.last_growth_at >= self.stall_after_s:
                self.failover(session, "backend_stalled")

    def stop(self, session: PlaybackSession) -> list[int]:
        """Stop this session's backend only. Returns the pids that were running."""
        with self._lock:
            live = self._live.pop(session.id, None)
            pids: list[int] = []
            if live is not None:
                pids = list(live.backend.pids())
                live.backend.stop()
            session.state = "stopped"
            session.last_seen_at = self.clock()
            self.store.record_pids(session.id, [])
            self.store.save(session)
            return pids

    def stop_all(self) -> None:
        with self._lock:
            for sid in list(self._live):
                live = self._live.pop(sid)
                try:
                    live.backend.stop()
                except Exception:  # noqa: BLE001
                    logger.debug("backend stop failed", exc_info=True)

    def touch(self, session: PlaybackSession) -> None:
        session.last_seen_at = self.clock()

    # --- internals --------------------------------------------------------
    def _produced_end_ms(self, session: PlaybackSession) -> int:
        run = session.current_run()
        if run is None:
            return int(session.position_ms)
        produced = playlist_duration_ms(read_run_playlist(run))
        return int(run.start_ms) + produced

    def _drop(self, session: PlaybackSession) -> None:
        live = self._live.pop(session.id, None)
        if live is not None:
            try:
                live.backend.stop()
            except Exception:  # noqa: BLE001
                logger.debug("backend stop failed", exc_info=True)

    def _start_from(
        self,
        session: PlaybackSession,
        index: int,
        at_ms: int,
        *,
        reason: str,
        previous: Optional[PlanStep] = None,
    ) -> None:
        if session.state != "stopped" and self.store.is_stopped(session.id):
            raise SessionEnded()
        position = max(0, int(at_ms))
        errors: list[Exception] = []
        while index < len(session.chain):
            step = session.chain[index]
            # Another stream came before this one in the same playlist (a failover).
            apart = bool(session.epoch_runs()) and not _starts_exactly(step)
            at = max(0, int(session.position_ms)) if apart else position
            try:
                backend = self.factory(session, step)
                started = backend.start(at)
            except Exception as error:  # noqa: BLE001 - any start failure moves down the chain
                logger.info("step %s/%s did not start for %s: %s", step.kind, step.plan, session.id, error)
                errors.append(error)
                index += 1
                reason = reason or _why(error)
                previous = previous or step
                continue
            session.step_index = index
            if apart:
                session.epoch += 1
            playing = getattr(backend, "playing_audio_id", None)
            if session.audio_id and callable(playing):
                # Plex may not have taken the chosen track: say what is really playing.
                session.audio_id = playing()
            self._live[session.id] = _Live(backend=backend, last_growth_at=self.clock())
            if previous is not None and reason:
                swap = {
                    "from": f"{previous.kind}:{previous.plan}",
                    "to": f"{step.kind}:{step.plan}",
                    "at_ms": at,
                    "reason": reason,
                }
                session.swaps.append(swap)
                self.emit(
                    session,
                    "fallback",
                    path=step.kind,
                    reason=reason,
                    message=f"{swap['from']} -> {swap['to']}",
                    position_ms=at,
                )
            self._add_run(session, started)
            return
        session.step_index = len(session.chain)
        message = end_of_chain_message(errors, session.client)
        session.error = message
        session.state = "stopped"
        self.store.save(session, reopen=True)
        self.emit(session, "error", path="", reason="end_of_chain", message=message)
        self.on_end_of_chain(session)
        raise EndOfChain(message)

    def _add_run(self, session: PlaybackSession, started: Any) -> None:
        step = session.step
        directory = getattr(started, "directory", None)
        run = Run(
            index=len(session.runs) + 1,
            epoch=session.epoch,
            kind=step.kind if step else "",
            plan=step.plan if step else "",
            start_ms=int(getattr(started, "actual_start_ms", session.position_ms) or 0),
            directory=str(directory or ""),
        )
        if not session.epoch_runs():
            session.target_ms = int(session.position_ms)
        session.runs.append(run)
        if session.state == "stopped":
            session.state = "starting"
        live = self._live.get(session.id)
        if live is not None:
            live.last_length_ms = -1
            live.last_growth_at = self.clock()
            self.store.record_pids(session.id, live.backend.pids())
        self.store.save(session, reopen=True)
