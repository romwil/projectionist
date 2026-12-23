"""Owner actions on tuners: adopt, scan, refresh the lineup. Routes call these."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlsplit

from projectionist.live_ota import store
from projectionist.live_ota.addresses import AddressNotAllowed, check_address
from projectionist.live_ota.drivers import DriverError, TunerDriver, default_drivers, detect
from projectionist.live_ota.drivers.m3u import M3uDriver
from projectionist.live_ota.drivers.tvheadend import TvheadendDriver, pack_secret

logger = logging.getLogger(__name__)

SCAN_POLL_S = 2.0
SCAN_TIMEOUT_S = 15 * 60


class TunerNotFound(LookupError):
    pass


class AdoptError(ValueError):
    pass


@dataclass
class ScanJob:
    tuner_id: str
    started_at: float
    in_progress: bool = True
    progress: int = 0
    found: int = 0
    merged: Optional[Dict[str, int]] = None
    error: str = ""

    def as_dict(self) -> dict:
        return {
            "tuner_id": self.tuner_id,
            "running": self.in_progress,
            "progress": self.progress,
            "found": self.found,
            "result": self.merged,
            "error": self.error,
        }


class LiveOtaService:
    def __init__(
        self,
        *,
        drivers: Optional[Dict[str, TunerDriver]] = None,
        sleep: Callable[[float], None] = time.sleep,
        run_async: bool = True,
    ) -> None:
        self.drivers = drivers or default_drivers()
        self._sleep = sleep
        self._run_async = run_async
        self._scans: Dict[str, ScanJob] = {}
        self._lock = threading.Lock()
        # (tuner row, merge counts or None, error): the health monitor's scan notification.
        self.on_scan_done: Optional[Callable[[Dict[str, Any], Optional[Dict[str, int]], str], None]] = None

    def driver_for(self, kind: str) -> TunerDriver:
        driver = self.drivers.get(kind)
        if driver is None:
            raise AdoptError(f"No driver for {kind!r}.")
        return driver

    # ── Adopt ────────────────────────────────────────────────────────────

    def adopt(
        self,
        db,
        *,
        address: str = "",
        driver: str = "",
        lineup_url: str = "",
        epg_url: str = "",
        name: str = "",
        username: str = "",
        password: str = "",
        allow_public: bool = False,
        data_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        try:
            if driver == "tvheadend":
                base_url = check_address(address, allow_public=allow_public)
                tvh = self.driver_for("tvheadend")
                assert isinstance(tvh, TvheadendDriver)
                try:
                    info = tvh.probe(base_url, secret=pack_secret(username, password))
                except DriverError as error:
                    raise AdoptError(str(error)) from error
                if info is None:
                    raise AdoptError(
                        "Tvheadend didn't answer at that address. Check the address and port (usually 9981)."
                    )
            elif driver == "m3u":
                if not lineup_url:
                    raise AdoptError("Enter the playlist (M3U) address.")
                check_address(lineup_url, allow_public=allow_public)
                if epg_url:
                    check_address(epg_url, allow_public=allow_public)
                m3u = self.driver_for("m3u")
                assert isinstance(m3u, M3uDriver)
                info = m3u.probe(lineup_url, lineup_url=lineup_url, epg_url=epg_url)
                if info is None:
                    raise AdoptError("That address didn't return an M3U playlist.")
            else:
                base_url = check_address(address, allow_public=allow_public)
                info = detect(base_url, self.drivers)
                if info is None:
                    raise AdoptError(
                        "No tuner answered at that address. Check it's on and on the same network."
                    )
        except AddressNotAllowed as error:
            raise AdoptError(str(error)) from error
        tuner_id = store.adopt_tuner(db, info, data_dir=data_dir, name=name)
        counts: Dict[str, int] = {}
        try:
            counts = self.refresh_lineup(db, tuner_id, data_dir=data_dir, allow_public=allow_public)
        except (DriverError, AdoptError) as error:
            logger.info("live_ota adopt: lineup read deferred: %s", error)
        row = store.get_tuner(db, tuner_id) or {}
        return {"tuner": store.public_tuner(row), "lineup": counts}

    # ── Lineup ───────────────────────────────────────────────────────────

    def _device(self, db, tuner_id: str, data_dir: Optional[Path]):
        row = store.get_tuner(db, tuner_id)
        if row is None:
            raise TunerNotFound(tuner_id)
        return row, store.device_info(row, data_dir=data_dir)

    def refresh_lineup(
        self, db, tuner_id: str, *, data_dir: Optional[Path] = None, allow_public: bool = False
    ) -> Dict[str, int]:
        row, device = self._device(db, tuner_id, data_dir)
        driver = self.driver_for(str(row["driver"]))
        try:
            channels = driver.lineup(device)
        except DriverError:
            raise
        except Exception as error:  # noqa: BLE001 - httpx and friends
            store.set_tuner_status(db, tuner_id, "offline")
            raise DriverError("The tuner didn't answer.") from error
        if row["driver"] == "m3u" and not allow_public:
            # Playlist entries may name other hosts; refuse public ones (request-forgery guard).
            for channel in channels:
                host = urlsplit(channel.stream_path).hostname or ""
                try:
                    check_address(host, allow_public=False)
                except AddressNotAllowed:
                    channel.encrypted = True  # listed as unavailable; never played
        counts = store.merge_lineup(db, tuner_id, channels)
        store.set_tuner_status(db, tuner_id, "online")
        try:
            from projectionist.live_ota.matching import run_matching

            run_matching(db)  # new channels pick up their guide without waiting for the next refresh
        except Exception:  # noqa: BLE001 - a lineup refresh never fails on guide matching
            logger.exception("live_ota: guide matching after the lineup refresh failed")
        return counts

    # ── Scan ─────────────────────────────────────────────────────────────

    def start_scan(self, db, tuner_id: str, *, data_dir: Optional[Path] = None, on_start: Optional[Callable[[], object]] = None) -> ScanJob:
        row, device = self._device(db, tuner_id, data_dir)
        driver = self.driver_for(str(row["driver"]))
        if not driver.supports_scan:
            raise DriverError("This source doesn't scan. Use Refresh lineup instead.")
        with self._lock:
            current = self._scans.get(tuner_id)
            if current and current.in_progress:
                return current
            job = ScanJob(tuner_id=tuner_id, started_at=time.time())
            self._scans[tuner_id] = job
        if on_start is not None:
            on_start()  # the hub stops this device's streams before the scan takes every tuner
        try:
            driver.start_scan(device)
        except Exception as error:  # noqa: BLE001
            job.in_progress = False
            job.error = "The tuner wouldn't start a scan."
            raise DriverError(job.error) from error
        store.set_tuner_status(db, tuner_id, "scanning")
        if self._run_async:
            threading.Thread(target=self._watch_scan, args=(db, job, data_dir), daemon=True, name="live-ota-scan").start()
        else:
            self._watch_scan(db, job, data_dir)
        return job

    def scan_job(self, tuner_id: str) -> Optional[ScanJob]:
        with self._lock:
            return self._scans.get(tuner_id)

    def _watch_scan(self, db, job: ScanJob, data_dir: Optional[Path]) -> None:
        row, device = self._device(db, job.tuner_id, data_dir)
        driver = self.driver_for(str(row["driver"]))
        deadline = time.monotonic() + SCAN_TIMEOUT_S
        try:
            while time.monotonic() < deadline:
                self._sleep(SCAN_POLL_S)
                status = driver.scan_status(device)
                job.progress, job.found = status.progress, status.found
                if not status.in_progress:
                    break
            else:
                job.error = "The scan took longer than 15 minutes."
            job.merged = self.refresh_lineup(db, job.tuner_id, data_dir=data_dir)
            store.set_tuner_status(db, job.tuner_id, "online", scanned=True)
        except Exception as error:  # noqa: BLE001 - background job
            logger.warning("live_ota scan failed: %s", type(error).__name__)
            job.error = job.error or "The scan stopped. Check the tuner and try again."
            store.set_tuner_status(db, job.tuner_id, "online")
        finally:
            job.in_progress = False
            if self.on_scan_done is not None:
                try:
                    self.on_scan_done(row, job.merged, job.error)
                except Exception:  # noqa: BLE001 - a notification never fails a scan
                    logger.exception("live_ota scan notification failed")
            logger.info(
                "live_ota scan done: tuner=%s found=%d ms=%d",
                job.tuner_id,
                job.found,
                int((time.time() - job.started_at) * 1000),
            )


_SERVICE: Optional[LiveOtaService] = None


def get_service() -> LiveOtaService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = LiveOtaService()
    return _SERVICE
