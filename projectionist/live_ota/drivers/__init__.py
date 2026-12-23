"""Tuner drivers. ``detect`` picks the HDHomeRun-API driver for an address."""

from __future__ import annotations

from typing import Dict, Optional

from projectionist.live_ota.drivers.base import (
    DeviceInfo,
    DriverError,
    ScanStatus,
    TunerChannel,
    TunerDriver,
    TunerSlot,
)
from projectionist.live_ota.drivers.hdhomerun import HdhrCompatibleDriver, HdHomeRunDriver
from projectionist.live_ota.drivers.m3u import M3uDriver
from projectionist.live_ota.drivers.tvheadend import TvheadendDriver

__all__ = [
    "DeviceInfo",
    "DriverError",
    "ScanStatus",
    "TunerChannel",
    "TunerDriver",
    "TunerSlot",
    "HdHomeRunDriver",
    "HdhrCompatibleDriver",
    "M3uDriver",
    "TvheadendDriver",
    "default_drivers",
    "detect",
]


def default_drivers() -> Dict[str, TunerDriver]:
    return {
        "hdhomerun": HdHomeRunDriver(),
        "hdhr_compatible": HdhrCompatibleDriver(),
        "m3u": M3uDriver(),
        "tvheadend": TvheadendDriver(),
    }


def detect(base_url: str, drivers: Optional[Dict[str, TunerDriver]] = None) -> Optional[DeviceInfo]:
    """Probe an address with the HDHomeRun-API drivers.

    M3U needs a playlist URL and Tvheadend is chosen by name (it usually needs a login).
    """
    pool = drivers or default_drivers()
    for kind in ("hdhomerun", "hdhr_compatible"):
        driver = pool.get(kind)
        if driver is None:
            continue
        info = driver.probe(base_url)
        if info is not None:
            return info
    return None
