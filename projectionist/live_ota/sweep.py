"""PSIP idle sweep: read each broadcast frequency's guide while the tuners are idle.

An HDHomeRun's per-channel stream carries only that channel's video and audio,
not the station guide (PSIP). The whole multiplex does, at ``/auto/ch<Hz>``. So
every ``SWEEP_INTERVAL_S``, when Antenna is on, ``psip_sweep`` is on and nobody is
watching antenna TV, one tuner reads each frequency for up to ``DWELL_S`` and the
PSIP parser turns what it hears into guide rows.

- Only ``hdhomerun`` tuners (real RF). Emulators and M3U sources are skipped.
- A viewer always wins: the hub cancels a sweep the moment a tune needs its tuner.
- The first sweep tries every US broadcast frequency (RF 2–36). Frequencies that
  answer are remembered in ``DATA_DIR/live_ota/psip_sweep.json`` and later sweeps
  read only those; a full pass runs again daily and after a channel scan.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from projectionist.live_ota.psip import PsipCollector

logger = logging.getLogger(__name__)

SWEEP_INTERVAL_S = 4 * 3600
FULL_PASS_INTERVAL_S = 24 * 3600
DWELL_S = 25.0
QUIET_STOP_S = 8.0
MIN_DWELL_S = 12.0
TICK_S = 60.0
STREAM_PORT = 5004


def us_broadcast_frequencies() -> List[int]:
    """Centre frequencies (Hz) of US broadcast RF channels 2–36 (post-repack band)."""
    low = {2: 57, 3: 63, 4: 69, 5: 79, 6: 85}
    out = [low[ch] * 1_000_000 for ch in range(2, 7)]
    out += [(177 + 6 * (ch - 7)) * 1_000_000 for ch in range(7, 14)]
    out += [(473 + 6 * (ch - 14)) * 1_000_000 for ch in range(14, 37)]
    return out


class SweepCancelled(Exception):
    pass


@dataclass
class SweepState:
    known: Dict[str, List[int]] = field(default_factory=dict)  # tuner_id -> frequencies that locked
    last_full: Dict[str, float] = field(default_factory=dict)
    last_sweep_at: float = 0.0
    last_result: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "SweepState":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(
            known={str(k): [int(f) for f in v] for k, v in (raw.get("known") or {}).items()},
            last_full={str(k): float(v) for k, v in (raw.get("last_full") or {}).items()},
            last_sweep_at=float(raw.get("last_sweep_at") or 0.0),
            last_result=dict(raw.get("last_result") or {}),
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "known": self.known,
                    "last_full": self.last_full,
                    "last_sweep_at": self.last_sweep_at,
                    "last_result": self.last_result,
                }
            ),
            encoding="utf-8",
        )
        tmp.replace(path)


ReadMux = Callable[[str, threading.Event, float], Optional[PsipCollector]]


def read_mux(url: str, cancel: threading.Event, dwell_s: float = DWELL_S) -> Optional[PsipCollector]:
    """Read one multiplex for PSIP. None when the frequency has no signal or the tuner is busy."""
    import httpx

    from projectionist.live_ota.hub import TS_PACKET

    collector = PsipCollector()
    started = time.monotonic()
    last_new = started
    seen = 0
    try:
        with httpx.Client(timeout=httpx.Timeout(5.0, connect=3.0), follow_redirects=False) as client:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    if response.headers.get("x-hdhomerun-error", "").startswith("805"):
                        raise SweepCancelled()  # tuners busy outside Projectionist (DVR, another app)
                    return None
                remainder = b""
                for chunk in response.iter_bytes(chunk_size=TS_PACKET * 348):
                    if cancel.is_set():
                        raise SweepCancelled()
                    buf = remainder + chunk
                    cut = len(buf) - (len(buf) % TS_PACKET)
                    collector.feed(buf[:cut])
                    remainder = buf[cut:]
                    now = time.monotonic()
                    if collector.sections_seen != seen:
                        seen = collector.sections_seen
                        last_new = now
                    elapsed = now - started
                    if elapsed >= dwell_s:
                        break
                    if elapsed >= MIN_DWELL_S and now - last_new >= QUIET_STOP_S:
                        break
    except SweepCancelled:
        raise
    except Exception as error:  # noqa: BLE001 - timeout, reset: count as no signal
        logger.info("live_ota sweep: read failed (%s)", type(error).__name__)
        return collector if collector.sections_seen else None
    return collector


class PsipSweeper:
    def __init__(
        self,
        *,
        data_dir: Path,
        db_factory: Callable[[], Any],
        settings_factory: Callable[[], Any],
        hub_factory: Callable[[], Any],
        read: ReadMux = read_mux,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = Path(data_dir) / "live_ota" / "psip_sweep.json"
        self._db_factory = db_factory
        self._settings_factory = settings_factory
        self._hub_factory = hub_factory
        self._read = read
        self._clock = clock
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._run_lock = threading.Lock()
        self.state = SweepState.load(self.path)
        self.running_tuner: Optional[str] = None
        self.force_full: set = set()

    # lifecycle

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="live-ota-psip-sweep")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        # Spread start-up load: first look 2–5 minutes after boot.
        if self._stop.wait(random.uniform(120, 300)):
            return
        while not self._stop.is_set():
            try:
                if self.due():
                    self.run_once()
            except Exception:  # noqa: BLE001 - keep the loop alive
                logger.exception("live_ota PSIP sweep failed")
            self._stop.wait(TICK_S)

    # decisions

    def enabled(self) -> bool:
        settings = self._settings_factory()
        return bool(settings.features.live_ota_enabled and settings.live_ota.psip_sweep)

    def due(self) -> bool:
        return self.enabled() and self._clock() - self.state.last_sweep_at >= SWEEP_INTERVAL_S

    def request_full_pass(self, tuner_id: str) -> None:
        """After a channel scan: the next sweep of this tuner tries every frequency."""
        self.force_full.add(tuner_id)

    def _plan(self, tuner_id: str) -> List[int]:
        now = self._clock()
        known = self.state.known.get(tuner_id) or []
        full_due = now - self.state.last_full.get(tuner_id, 0.0) >= FULL_PASS_INTERVAL_S
        if not known or full_due or tuner_id in self.force_full:
            return us_broadcast_frequencies()
        return list(known)

    def _tuners(self) -> List[Dict[str, Any]]:
        from projectionist.live_ota import store
        from projectionist.live_ota.addresses import host_of

        out = []
        for row in store.list_tuners(self._db_factory()):
            if row.get("driver") != "hdhomerun" or not row.get("enabled") or row.get("status") == "offline":
                continue
            host = host_of(str(row.get("base_url") or ""))
            if host:
                out.append({"id": str(row["id"]), "host": host})
        return out

    # the sweep

    def run_once(self, *, force: bool = False) -> Dict[str, Any]:
        """Sweep every eligible tuner's frequencies once. Returns a summary."""
        if not force and not self.enabled():
            return {"ok": False, "reason": "off"}
        if not self._run_lock.acquire(blocking=False):
            return {"ok": False, "reason": "running"}
        try:
            return self._sweep_all()
        finally:
            self._run_lock.release()

    def _sweep_all(self) -> Dict[str, Any]:
        from projectionist.live_ota.psip_store import save_psip_programs

        hub = self._hub_factory()
        summary: Dict[str, Any] = {"ok": True, "frequencies": 0, "locked": 0, "programmes": 0, "cancelled": False}
        started = self._clock()
        done_hosts: set = set()
        for tuner in self._tuners():
            if tuner["host"] in done_hosts:
                continue  # one sweep per physical device
            plan = self._plan(tuner["id"])
            full = len(plan) == len(us_broadcast_frequencies())
            locked: List[int] = []
            cancelled = False
            for freq in plan:
                cancel = hub.begin_sweep(tuner["id"])
                if cancel is None:
                    cancelled = True  # someone is watching; try again next tick
                    break
                self.running_tuner = tuner["id"]
                try:
                    url = f"http://{tuner['host']}:{STREAM_PORT}/auto/ch{freq}"
                    collector = self._read(url, cancel, DWELL_S)
                except SweepCancelled:
                    cancelled = True
                    break
                finally:
                    hub.end_sweep(tuner["id"])
                    self.running_tuner = None
                summary["frequencies"] += 1
                if collector is None or not collector.channels:
                    continue
                locked.append(freq)
                programs = collector.programs()
                if programs:
                    summary["programmes"] += save_psip_programs(self._db_factory(), programs, now=self._clock())
            summary["locked"] += len(locked)
            if cancelled:
                summary["cancelled"] = True
                break
            done_hosts.add(tuner["host"])
            if full:
                self.state.known[tuner["id"]] = locked
                self.state.last_full[tuner["id"]] = self._clock()
                self.force_full.discard(tuner["id"])
            elif locked:
                self.state.known[tuner["id"]] = sorted(set(self.state.known.get(tuner["id"], [])) | set(locked))
        if not summary["cancelled"]:
            self.state.last_sweep_at = self._clock()
        summary["seconds"] = round(self._clock() - started, 1)
        summary["finished_at"] = self._clock()
        self.state.last_result = summary
        try:
            self.state.save(self.path)
        except OSError:
            logger.warning("live_ota: could not save PSIP sweep state")
        logger.info(
            "live_ota PSIP sweep: %s frequencies, %s locked, %s programmes, cancelled=%s",
            summary["frequencies"],
            summary["locked"],
            summary["programmes"],
            summary["cancelled"],
        )
        return summary

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled(),
            "running": self.running_tuner is not None,
            "last_sweep_at": self.state.last_sweep_at or None,
            "last_result": self.state.last_result,
            "known_frequencies": {k: len(v) for k, v in self.state.known.items()},
        }


_SWEEPER: Optional[PsipSweeper] = None


def get_sweeper(**kwargs: Any) -> PsipSweeper:
    global _SWEEPER
    if _SWEEPER is None:
        _SWEEPER = PsipSweeper(**kwargs)
    return _SWEEPER


def peek_sweeper() -> Optional[PsipSweeper]:
    return _SWEEPER
