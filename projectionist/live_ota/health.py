"""Tuner health: online checks, live signal, and the owner's Antenna notifications.

- Every 5 minutes each enabled tuner is probed. A tuner that answers is
  ``online`` (``last_seen_at`` moves); one that doesn't is ``offline`` and its
  channels leave the tune candidates, so the hub fails over to another tuner
  that carries them. A tune that can't reach a tuner asks for a check at once.
- A tuner offline for 15 minutes sends one household notification to the
  owners; coming back sends one more.
- The hub reports signal loss; one ``No signal`` notification per channel per
  hour. A finished channel scan sends its result.
- ``live_status`` reads each tuner's slots (in use, channel, signal) for the
  Admin tuner card and the Live guide's tuner strip, cached for a few seconds.

Notifications go to owners' inboxes (and Apprise when they use it), never email,
and never name the member who was watching.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

CHECK_INTERVAL_S = 5 * 60
OFFLINE_NOTIFY_AFTER_S = 15 * 60
NO_SIGNAL_NOTIFY_EVERY_S = 60 * 60
LIVE_CACHE_S = 8.0
NOTIFY_KIND = "live-antenna"

Notify = Callable[[str, str, Dict[str, Any]], None]


@dataclass
class TunerHealth:
    tuner_id: str
    online: bool = True
    checked_at: float = 0.0
    offline_since: Optional[float] = None
    notified_offline: bool = False
    upgrade_available: str = ""
    error: str = ""
    slots: List[Dict[str, Any]] = field(default_factory=list)
    slots_at: float = 0.0

    def public(self) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("notified_offline", None)
        return data


class TunerHealthMonitor:
    def __init__(
        self,
        *,
        db_factory: Callable[[], Any],
        settings_factory: Callable[[], Any],
        drivers: Optional[Dict[str, Any]] = None,
        notify: Optional[Notify] = None,
        data_dir: Any = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        from projectionist.live_ota.drivers import default_drivers

        self._db_factory = db_factory
        self._settings_factory = settings_factory
        self.drivers = drivers or default_drivers()
        self._notify = notify
        self._data_dir = data_dir
        self._clock = clock
        self._lock = threading.Lock()
        self._health: Dict[str, TunerHealth] = {}
        self._no_signal_at: Dict[str, float] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # lifecycle

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="live-ota-health")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _enabled(self) -> bool:
        return bool(self._settings_factory().features.live_ota_enabled)

    def _loop(self) -> None:
        if self._stop.wait(60):
            return
        while not self._stop.is_set():
            try:
                if self._enabled():
                    self.check_all()
            except Exception:  # noqa: BLE001 - keep checking
                logger.exception("live_ota health check failed")
            self._stop.wait(CHECK_INTERVAL_S)

    # checks

    def _entry(self, tuner_id: str) -> TunerHealth:
        entry = self._health.get(tuner_id)
        if entry is None:
            entry = self._health[tuner_id] = TunerHealth(tuner_id)
        return entry

    def _probe(self, row: Dict[str, Any]) -> tuple[bool, str, str]:
        """(answered, upgrade_available, error) for one adopted tuner."""
        from projectionist.live_ota import store

        kind = str(row.get("driver") or "")
        driver: Any = self.drivers.get(kind)
        if driver is None:
            return False, "", f"No driver for {kind}."
        device = store.device_info(row, data_dir=self._data_dir)
        try:
            if kind == "m3u":
                info = driver.probe(device.lineup_url, lineup_url=device.lineup_url, epg_url=device.epg_url)
            elif kind == "tvheadend":
                info = driver.probe(device.base_url, secret=device.secret)
            else:
                info = driver.probe(device.base_url)
        except Exception as error:  # noqa: BLE001 - offline is the answer
            return False, "", str(error) if str(error) else type(error).__name__
        if info is None:
            return False, "", "The tuner didn't answer."
        return True, str(getattr(info, "upgrade_available", "") or ""), ""

    def check_tuner(self, row: Dict[str, Any]) -> TunerHealth:
        from projectionist.live_ota import store

        tuner_id = str(row["id"])
        answered, upgrade, error = self._probe(row)
        now = self._clock()
        went_offline = came_back = False
        with self._lock:
            entry = self._entry(tuner_id)
            entry.checked_at = now
            entry.error = error
            if answered:
                came_back = entry.notified_offline
                entry.online = True
                entry.offline_since = None
                entry.notified_offline = False
                entry.upgrade_available = upgrade
            else:
                if entry.offline_since is None:
                    entry.offline_since = now
                entry.online = False
                if not entry.notified_offline and now - entry.offline_since >= OFFLINE_NOTIFY_AFTER_S:
                    entry.notified_offline = went_offline = True
        if row.get("status") != "scanning":
            db = self._db_factory()
            if answered:
                store.set_tuner_status(db, tuner_id, "online")
            elif row.get("status") != "offline":
                store.set_tuner_status(db, tuner_id, "offline")
                logger.info("live_ota tuner offline: %s (%s)", tuner_id, error)
        name = str(row.get("name") or "A tuner")
        if went_offline:
            self._send(
                f"{name} is offline",
                "Antenna channels on it can't play. Check that it's on and connected to the network.",
                {"event": "tuner_offline", "tuner_id": tuner_id},
            )
        elif came_back:
            self._send(f"{name} is back online", "Its antenna channels can play again.", {"event": "tuner_online", "tuner_id": tuner_id})
        return entry

    def check_all(self) -> Dict[str, TunerHealth]:
        from projectionist.live_ota import store

        out: Dict[str, TunerHealth] = {}
        for row in store.list_tuners(self._db_factory()):
            if not row.get("enabled"):
                continue
            out[str(row["id"])] = self.check_tuner(row)
        return out

    def check_soon(self, tuner_id: str) -> None:
        """A tune couldn't reach this tuner: check it now, off the request thread."""
        from projectionist.live_ota import store

        def run() -> None:
            try:
                row = store.get_tuner(self._db_factory(), tuner_id)
                if row is not None and row.get("enabled"):
                    self.check_tuner(row)
            except Exception:  # noqa: BLE001
                logger.exception("live_ota health re-check failed")

        threading.Thread(target=run, daemon=True, name="live-ota-health-now").start()

    def errors(self) -> List[str]:
        """Last check errors, from memory (no device reads)."""
        with self._lock:
            return [e.error for e in self._health.values() if e.error and not e.online]

    # live slots

    def live_status(self, rows: Optional[List[Dict[str, Any]]] = None, *, hub: Any = None) -> Dict[str, Dict[str, Any]]:
        """Per tuner: online, last check, slots (in use, channel, signal). Device reads cached a few seconds."""
        from projectionist.live_ota import store

        rows = rows if rows is not None else store.list_tuners(self._db_factory())
        now = self._clock()
        out: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            tuner_id = str(row["id"])
            with self._lock:
                entry = self._entry(tuner_id)
                fresh = now - entry.slots_at < LIVE_CACHE_S
            if not fresh and row.get("enabled") and row.get("status") != "offline":
                slots = self._read_slots(row)
                with self._lock:
                    entry.slots, entry.slots_at = slots, now
            with self._lock:
                data = entry.public()
            data["online"] = row.get("status") != "offline" and data["online"]
            data["status"] = row.get("status")
            data["last_seen_at"] = row.get("last_seen_at")
            if hub is not None:
                data["hub_streams"] = hub.tuner_in_use(tuner_id)
            out[tuner_id] = data
        return out

    def _read_slots(self, row: Dict[str, Any]) -> List[Dict[str, Any]]:
        from projectionist.live_ota import store

        driver = self.drivers.get(str(row.get("driver") or ""))
        if driver is None or not getattr(driver, "supports_signal", False):
            return []
        try:
            slots = driver.tuner_status(store.device_info(row, data_dir=self._data_dir))
        except Exception:  # noqa: BLE001 - a slow device just has no live slots
            return []
        # target_ip names a device on the LAN; the owner card doesn't need it.
        return [
            {
                "resource": s.resource,
                "channel": s.channel,
                "in_use": s.in_use,
                "signal_strength": s.signal_strength,
                "signal_quality": s.signal_quality,
                "symbol_quality": s.symbol_quality,
            }
            for s in slots
        ]

    def channel_signal(self, tuner_id: str, guide_number: str) -> Optional[Dict[str, Any]]:
        """The slot of a tuner that is on this channel, read from the device now."""
        from projectionist.live_ota import store

        for row in store.list_tuners(self._db_factory()):
            if str(row["id"]) == tuner_id:
                return next((s for s in self._read_slots(row) if s["channel"] == guide_number), None)
        return None

    # hub and scan events

    def on_hub_event(self, event: str, info: Dict[str, Any]) -> None:
        """Called by the stream hub (no lock held). ``info`` never names a member."""
        tuner_id = str(info.get("tuner_id") or "")
        if event == "tuner_unreachable" and tuner_id:
            self.check_soon(tuner_id)
        elif event == "no_signal":
            number = str(info.get("guide_number") or "")
            now = self._clock()
            with self._lock:
                last = self._no_signal_at.get(number, 0.0)
                if now - last < NO_SIGNAL_NOTIFY_EVERY_S:
                    return
                self._no_signal_at[number] = now
            signal = info.get("signal") or {}
            quality = signal.get("symbol_quality")
            if quality is None:
                quality = signal.get("signal_quality")
            figures = ""
            if quality is not None:
                strength = signal.get("signal_strength")
                figures = f" Quality {quality}%" + (f", strength {strength}%." if strength is not None else ".")
            self._send(
                f"No signal on {number}",
                "The tuner lost the signal on this channel."
                + figures
                + " Check the antenna, or try a channel scan if the station moved.",
                {"event": "no_signal", "tuner_id": tuner_id, "guide_number": number},
            )

    def on_scan_done(self, tuner: Dict[str, Any], merged: Optional[Dict[str, int]], error: str = "") -> None:
        name = str(tuner.get("name") or "A tuner")
        if error and not merged:
            self._send(f"Channel scan on {name} stopped", error, {"event": "scan_failed", "tuner_id": tuner.get("id")})
            return
        merged = merged or {}
        bits = [f"{merged.get('present', 0)} channels found"]
        if merged.get("added"):
            bits.append(f"{merged['added']} new")
        if merged.get("missing"):
            bits.append(f"{merged['missing']} not found this time")
        self._send(
            f"Channel scan on {name} finished",
            ", ".join(bits) + ". New subchannels start off; turn them on in Admin → Live → Antenna.",
            {"event": "scan_done", "tuner_id": tuner.get("id"), **{k: int(v) for k, v in merged.items()}},
        )

    def _send(self, title: str, body: str, payload: Dict[str, Any]) -> None:
        if self._notify is None:
            return
        try:
            self._notify(title, body, payload)
        except Exception:  # noqa: BLE001 - a notification never breaks playback
            logger.exception("live_ota notification failed")


def notify_owners(db_factory: Callable[[], Any], settings_factory: Callable[[], Any]) -> Notify:
    """Inbox (and Apprise) to every owner; never email."""

    def send(title: str, body: str, payload: Dict[str, Any]) -> None:
        from projectionist.notifications.service import deliver_notification

        db, settings = db_factory(), settings_factory()
        for user in db.list_users(limit=100):
            if user.get("role") != "owner" or user.get("disabled"):
                continue
            deliver_notification(
                db,
                settings,
                user_id=str(user["id"]),
                kind=NOTIFY_KIND,
                title=title,
                body=body,
                payload={**payload, "link": "/admin/live-channels?tab=antenna"},
                related_id=str(payload.get("tuner_id") or ""),
                allow_email=False,
                force_inbox=True,
            )

    return send


def tuner_strip(
    rows: List[Dict[str, Any]],
    status: Dict[str, Dict[str, Any]],
    *,
    hub_channels: Dict[str, List[str]],
    guide_until: Optional[float],
    without_guide: int,
) -> Dict[str, Any]:
    """The Live guide's tuner strip: one cell per enabled tuner, plus the guide line.

    Members see tuner names, how many are in use and the channel numbers on them,
    never who is watching. ``epg.until`` is formatted on the client.
    """
    cells: List[Dict[str, Any]] = []
    for row in rows:
        if not row.get("enabled"):
            continue
        tuner_id = str(row["id"])
        info = status.get(tuner_id) or {}
        slots = max(1, int(row.get("tuner_count") or 1))
        on = list(hub_channels.get(tuner_id) or [])
        for slot in info.get("slots") or []:
            channel = str(slot.get("channel") or "")
            if slot.get("in_use") and channel and channel not in on and len(on) < slots:
                on.append(channel)
        busy_slots = sum(1 for slot in info.get("slots") or [] if slot.get("in_use"))
        used = min(slots, max(len(on), busy_slots))
        if not info.get("online", row.get("status") != "offline"):
            state, detail = "error", "Offline"
        elif row.get("status") == "scanning":
            state, detail = "busy", "Scanning"
        elif used >= slots:
            state, detail = "busy", f"{used} of {slots} in use"
        elif used:
            state, detail = "active", " · ".join([f"{used} of {slots}", *on[:2]])
        else:
            state, detail = "idle", "Idle"
        cells.append({"id": tuner_id, "label": str(row.get("name") or "Tuner"), "state": state, "detail": detail})
    epg: Optional[Dict[str, Any]] = None
    if cells:
        epg = {
            "until": guide_until,
            "without_guide": int(without_guide),
            "state": "warn" if without_guide or not guide_until else "ok",
        }
    return {"tuners": cells, "epg": epg}


_MONITOR: Optional[TunerHealthMonitor] = None


def get_monitor(**kwargs: Any) -> TunerHealthMonitor:
    global _MONITOR
    if _MONITOR is None:
        _MONITOR = TunerHealthMonitor(**kwargs)
    return _MONITOR


def peek_monitor() -> Optional[TunerHealthMonitor]:
    return _MONITOR
