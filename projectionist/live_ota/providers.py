"""Antenna guide providers: the owner's list, and refreshing each one.

Kinds: ``psip`` (from the signal; always there, lowest priority),
``schedules_direct``, ``hdhomerun`` (the tuner's own guide, when entitled),
``xmltv_url``, ``xmltv_file``, and ``m3u_epg`` (added automatically for an M3U
source with a guide URL). Lower ``priority`` wins a time slot.

Secrets (XMLTV basic-auth password, the Schedules Direct password hash) are
encrypted with ``secrets_crypto`` and never returned; the API says
``has_secret`` instead. A failed refresh keeps the last good guide and records
the reason on the provider.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx

from projectionist.live_ota import guide_store
from projectionist.live_ota.matching import run_matching
from projectionist.live_ota.psip_store import PSIP_PROVIDER_ID
from projectionist.live_ota.xmltv import GuideChannel, GuideProgramme, XmltvError, iter_xmltv
from projectionist.secrets_crypto import decrypt_secret, encrypt_secret

logger = logging.getLogger(__name__)

KINDS = ("psip", "schedules_direct", "hdhomerun", "xmltv_url", "xmltv_file", "m3u_epg")
DEFAULT_PRIORITY = {"schedules_direct": 20, "hdhomerun": 30, "xmltv_url": 40, "xmltv_file": 40, "m3u_epg": 50}
DEFAULT_NAMES = {
    "schedules_direct": "Schedules Direct",
    "hdhomerun": "HDHomeRun guide",
    "xmltv_url": "XMLTV URL",
    "xmltv_file": "XMLTV file",
    "m3u_epg": "M3U source guide",
}
OUTSIDE_HOSTS = {"schedules_direct": "json.schedulesdirect.org", "hdhomerun": "api.hdhomerun.com"}
HDHOMERUN_GUIDE_URL = "https://api.hdhomerun.com/api/xmltv"
FETCH_TIMEOUT_S = 60.0
HDHR_MIN_GAP_S = 20 * 3600
HDHR_MAX_GAP_S = 28 * 3600
FILE_DIR = "live_ota/guide"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024


class ProviderError(ValueError):
    """Shown to the owner as is."""


class NotEntitled(ProviderError):
    pass


def http_client() -> httpx.Client:
    return httpx.Client(timeout=FETCH_TIMEOUT_S, follow_redirects=True)


# Tests replace these (never call real outside services).
client_factory: Callable[[], httpx.Client] = http_client
schedules_direct_factory: Optional[Callable[..., Any]] = None
device_auth_reader: Optional[Callable[[Dict[str, Any]], str]] = None


# ── rows ─────────────────────────────────────────────────────────────────


def _row(conn, provider_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM ota_guide_providers WHERE id = ?", (provider_id,)).fetchone()
    return dict(row) if row else None


def _config(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        data = json.loads(row.get("config_json") or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def get_provider(db, provider_id: str) -> Optional[Dict[str, Any]]:
    with db.connect() as conn:
        return _row(conn, provider_id)


def list_providers(db) -> List[Dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM ota_guide_providers ORDER BY priority, name").fetchall()
    return [dict(r) for r in rows]


def public_provider(row: Dict[str, Any]) -> Dict[str, Any]:
    config = _config(row)
    shown = {k: v for k, v in config.items() if k not in {"path"}}
    if row["kind"] == "xmltv_url" and config.get("url"):
        parts = urlsplit(str(config["url"]))
        host = parts.hostname or ""
        netloc = f"{host}:{parts.port}" if parts.port else host
        shown["url"] = parts._replace(netloc=netloc).geturl()  # never echo user:password@
    return {
        "id": row["id"],
        "kind": row["kind"],
        "name": row["name"],
        "priority": row["priority"],
        "enabled": bool(row["enabled"]),
        "config": shown,
        "has_secret": bool(row.get("secret_enc")),
        "last_refresh_at": row.get("last_refresh_at"),
        "last_status": row.get("last_status"),
        "last_error": row.get("last_error"),
        "guide_until": row.get("guide_until"),
        "outside_host": OUTSIDE_HOSTS.get(row["kind"]) or (
            urlsplit(str(config.get("url") or "")).hostname if row["kind"] in {"xmltv_url", "m3u_epg"} else None
        ),
    }


def create_provider(
    db,
    kind: str,
    *,
    name: str = "",
    config: Optional[Dict[str, Any]] = None,
    secret: str = "",
    priority: Optional[int] = None,
    enabled: bool = True,
    provider_id: Optional[str] = None,
    data_dir: Optional[Path] = None,
) -> str:
    if kind not in KINDS or kind == "psip":
        raise ProviderError("Unknown guide source.")
    pid = provider_id or f"{kind}:{uuid.uuid4().hex[:8]}"
    secret_enc = encrypt_secret(secret, data_dir=data_dir) if secret else None

    def write() -> str:
        with db.connect() as conn:
            if kind in {"schedules_direct", "hdhomerun"} and conn.execute(
                "SELECT 1 FROM ota_guide_providers WHERE kind = ? AND id != ?", (kind, pid)
            ).fetchone():
                raise ProviderError(f"{DEFAULT_NAMES[kind]} is already added.")
            conn.execute(
                "INSERT INTO ota_guide_providers (id, kind, name, priority, config_json, secret_enc, enabled) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    pid,
                    kind,
                    (name or DEFAULT_NAMES[kind])[:80],
                    int(priority if priority is not None else DEFAULT_PRIORITY[kind]),
                    json.dumps(config or {}),
                    secret_enc,
                    int(bool(enabled)),
                ),
            )
            conn.commit()
        return pid

    return db.run_write(write, label="live_ota guide provider add")


def update_provider(
    db,
    provider_id: str,
    *,
    name: Optional[str] = None,
    enabled: Optional[bool] = None,
    priority: Optional[int] = None,
    config: Optional[Dict[str, Any]] = None,
    secret: Optional[str] = None,
    data_dir: Optional[Path] = None,
) -> bool:
    row = get_provider(db, provider_id)
    if row is None:
        return False
    sets: List[str] = []
    params: List[Any] = []
    if name is not None and name.strip():
        sets.append("name = ?")
        params.append(name.strip()[:80])
    if enabled is not None:
        sets.append("enabled = ?")
        params.append(int(bool(enabled)))
    if priority is not None:
        sets.append("priority = ?")
        params.append(int(priority))
    if config is not None:
        sets.append("config_json = ?")
        params.append(json.dumps({**_config(row), **config}))
    if secret is not None:
        sets.append("secret_enc = ?")
        params.append(encrypt_secret(secret, data_dir=data_dir) if secret else None)
    if not sets:
        return True

    def write() -> bool:
        with db.connect() as conn:
            conn.execute(f"UPDATE ota_guide_providers SET {', '.join(sets)} WHERE id = ?", (*params, provider_id))
            conn.commit()
        return True

    done = db.run_write(write, label="live_ota guide provider update")
    if enabled is not None or priority is not None:
        run_matching(db)  # the channel's best provider may have changed
    return done


def delete_provider(db, provider_id: str, *, data_dir: Optional[Path] = None) -> bool:
    row = get_provider(db, provider_id)
    if row is None or row["kind"] == "psip":
        return False
    guide_store.delete_provider_data(db, provider_id)

    def write() -> None:
        with db.connect() as conn:
            conn.execute("DELETE FROM ota_guide_providers WHERE id = ?", (provider_id,))
            conn.commit()

    db.run_write(write, label="live_ota guide provider remove")
    path = _config(row).get("path")
    if row["kind"] == "xmltv_file" and path and data_dir is not None:
        target = _file_path(data_dir, str(path))
        if target is not None and target.parent == (Path(data_dir) / FILE_DIR).resolve():
            target.unlink(missing_ok=True)
    run_matching(db)
    return True


def _record(db, provider_id: str, *, status: str, error: str = "", until: Optional[float] = None, config: Optional[Dict[str, Any]] = None) -> None:
    ts = time.time()

    def write() -> None:
        with db.connect() as conn:
            row = _row(conn, provider_id)
            if row is None:
                return
            merged = {**_config(row), **(config or {})}
            conn.execute(
                "UPDATE ota_guide_providers SET last_refresh_at = ?, last_status = ?, last_error = ?, "
                "guide_until = COALESCE(?, guide_until), config_json = ? WHERE id = ?",
                (ts, status, error[:300] or None, until, json.dumps(merged), provider_id),
            )
            conn.commit()

    db.run_write(write, label="live_ota guide provider status")


# ── files ────────────────────────────────────────────────────────────────


def _file_path(data_dir: Path, relative: str) -> Optional[Path]:
    """A path under DATA_DIR only (no escaping with ``..`` or absolute paths)."""
    root = Path(data_dir).resolve()
    target = (root / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target


def save_upload(data_dir: Path, provider_id: str, chunks: Iterator[bytes]) -> str:
    """Write an uploaded XMLTV file; returns its path relative to DATA_DIR."""
    folder = Path(data_dir) / FILE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() else "-" for c in provider_id)
    relative = f"{FILE_DIR}/{safe}.xml"
    tmp = folder / f".{safe}.upload"
    total = 0
    with tmp.open("wb") as out:
        for chunk in chunks:
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                out.close()
                tmp.unlink(missing_ok=True)
                raise ProviderError("The file is larger than 200 MB.")
            out.write(chunk)
    tmp.replace(folder / f"{safe}.xml")
    return relative


# ── fetching ─────────────────────────────────────────────────────────────


class _StreamReader:
    """A file-like ``read`` over an httpx byte iterator."""

    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = chunks
        self._buffer = b""

    def read(self, size: int = -1) -> bytes:
        while size < 0 or len(self._buffer) < size:
            try:
                self._buffer += next(self._chunks)
            except StopIteration:
                break
        if size < 0:
            out, self._buffer = self._buffer, b""
        else:
            out, self._buffer = self._buffer[:size], self._buffer[size:]
        return out


@dataclass
class FetchResult:
    channels: List[GuideChannel] = field(default_factory=list)
    programmes: List[GuideProgramme] = field(default_factory=list)


def _read_xmltv(db, provider_id: str, stream: BinaryIO) -> FetchResult:
    """Parse, save the channel list as soon as it has been read, keep only programmes for matched channels."""
    result = FetchResult()
    wanted: Optional[set] = None
    for event in iter_xmltv(stream):
        if isinstance(event, GuideChannel):
            result.channels.append(event)
            continue
        if wanted is None:
            wanted = _wanted_after_channels(db, provider_id, result.channels)
        if not wanted or event.channel in wanted:
            result.programmes.append(event)
    if wanted is None:
        _wanted_after_channels(db, provider_id, result.channels)
    return result


def _wanted_after_channels(db, provider_id: str, channels: List[GuideChannel]) -> set:
    """Save the channel list and match it; the ids worth keeping programmes for (empty = keep all)."""
    if not channels:
        return set()
    guide_store.save_guide_channels(db, provider_id, channels)
    run_matching(db)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT guide_channel_id FROM ota_guide_matches WHERE provider_id = ? AND guide_channel_id IS NOT NULL "
            "UNION SELECT guide_channel_id FROM ota_channels WHERE guide_channel_id IS NOT NULL",
            (provider_id,),
        ).fetchall()
    return {str(r["guide_channel_id"]) for r in rows} or {"\0none"}


def _fetch_url(db, provider_id: str, url: str, *, auth: Optional[Tuple[str, str]] = None) -> FetchResult:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ProviderError("Enter an http or https address.")
    with client_factory() as client:
        try:
            with client.stream("GET", url, auth=auth) as response:
                if response.status_code in (401, 403):
                    raise NotEntitled(f"{parts.hostname} refused the request ({response.status_code}).")
                if response.status_code >= 400:
                    raise ProviderError(f"{parts.hostname} answered {response.status_code}.")
                return _read_xmltv(db, provider_id, _StreamReader(response.iter_bytes()))  # type: ignore[arg-type]
        except httpx.TimeoutException as error:
            raise ProviderError(f"{parts.hostname} took longer than 60 seconds.") from error
        except httpx.HTTPError as error:
            raise ProviderError(f"{parts.hostname} couldn't be reached.") from error


def _device_auth(db, config: Dict[str, Any], data_dir: Optional[Path]) -> str:
    """A fresh DeviceAuth from the tuner (it expires within a day), falling back to the stored one."""
    from projectionist.live_ota import store

    tuners = [t for t in store.list_tuners(db) if t["driver"] == "hdhomerun"]
    if config.get("tuner_id"):
        tuners = [t for t in tuners if t["id"] == config["tuner_id"]] or tuners
    for tuner in tuners:
        if device_auth_reader is not None:
            auth = device_auth_reader(tuner)
        else:
            auth = ""
            try:
                from projectionist.live_ota.drivers import default_drivers

                info = default_drivers()["hdhomerun"].probe(str(tuner["base_url"]))
                auth = info.secret if info else ""
            except Exception:  # noqa: BLE001 - fall back to the stored DeviceAuth
                auth = ""
            auth = auth or store.device_info(tuner, data_dir=data_dir).secret
        if auth:
            return auth
    raise NotEntitled("No HDHomeRun tuner with a guide sign-in is adopted.")


def hdhomerun_available(db) -> bool:
    """An adopted HDHomeRun (not an emulator) carries a DeviceAuth."""
    from projectionist.live_ota import store

    return any(t["driver"] == "hdhomerun" and t.get("secret_enc") for t in store.list_tuners(db))


def _schedules_direct(config: Dict[str, Any], secret: str):
    if schedules_direct_factory is not None:
        return schedules_direct_factory(str(config.get("username") or ""), secret)
    from projectionist.live_ota.schedules_direct import SchedulesDirect

    return SchedulesDirect(str(config.get("username") or ""), secret)


def fetch_provider(db, row: Dict[str, Any], *, data_dir: Optional[Path] = None) -> FetchResult:
    kind = row["kind"]
    config = _config(row)
    secret = decrypt_secret(row.get("secret_enc"), data_dir=data_dir) if row.get("secret_enc") else ""
    if kind == "xmltv_url":
        auth = (str(config.get("username")), secret) if config.get("username") else None
        return _fetch_url(db, row["id"], str(config.get("url") or ""), auth=auth)
    if kind == "m3u_epg":
        return _fetch_url(db, row["id"], str(config.get("url") or ""))
    if kind == "xmltv_file":
        path = _file_path(Path(data_dir or "."), str(config.get("path") or ""))
        if path is None or not path.is_file():
            raise ProviderError("The guide file isn't there any more.")
        with path.open("rb") as handle:
            return _read_xmltv(db, row["id"], handle)
    if kind == "hdhomerun":
        device_auth = _device_auth(db, config, data_dir)
        try:
            return _fetch_url(db, row["id"], f"{HDHOMERUN_GUIDE_URL}?DeviceAuth={device_auth}")
        except NotEntitled as error:
            raise NotEntitled("This tuner isn't entitled to the HDHomeRun guide (it needs a DVR subscription).") from error
    if kind == "schedules_direct":
        lineup = str(config.get("lineup") or "")
        if not lineup:
            raise ProviderError("Choose a Schedules Direct lineup.")
        client = _schedules_direct(config, secret)
        try:
            channels, programmes = client.fetch(lineup)
        except Exception as error:  # noqa: BLE001 - the message is shown on the provider card
            raise ProviderError(str(error) or "Schedules Direct failed.") from error
        guide_store.save_guide_channels(db, row["id"], channels)
        run_matching(db)
        return FetchResult(channels=channels, programmes=programmes)
    raise ProviderError("This source doesn't refresh.")


def _due(row: Dict[str, Any], now: float) -> bool:
    if row["kind"] != "hdhomerun":
        return True
    next_at = float(_config(row).get("next_refresh_at") or 0)
    return now >= next_at


def refresh_provider(db, row: Dict[str, Any], *, data_dir: Optional[Path] = None, now: Optional[float] = None) -> Dict[str, Any]:
    ts = float(now if now is not None else time.time())
    started = time.monotonic()
    try:
        result = fetch_provider(db, row, data_dir=data_dir)
        saved = guide_store.save_programmes(db, row["id"], result.programmes, now=ts)
    except NotEntitled as error:
        _record(db, row["id"], status="not_entitled", error=str(error))
        return {"id": row["id"], "status": "not_entitled", "error": str(error)}
    except (ProviderError, XmltvError) as error:
        _record(db, row["id"], status="failed", error=str(error))
        return {"id": row["id"], "status": "failed", "error": str(error)}
    extra: Dict[str, Any] = {}
    if row["kind"] == "hdhomerun":
        extra["next_refresh_at"] = ts + random.uniform(HDHR_MIN_GAP_S, HDHR_MAX_GAP_S)  # noqa: S311 - jitter only
    _record(db, row["id"], status="ok", until=saved.get("guide_until"), config=extra)
    return {
        "id": row["id"],
        "status": "ok",
        "channels": len(result.channels),
        "programmes": saved["programmes"],
        "guide_until": saved.get("guide_until"),
        "seconds": round(time.monotonic() - started, 2),
    }


def sync_m3u_providers(db) -> None:
    """Each M3U tuner with a guide URL gets an ``m3u_epg`` provider; removed tuners lose theirs."""
    from projectionist.live_ota import store

    tuners = {t["id"]: t for t in store.list_tuners(db) if t["driver"] == "m3u" and t.get("epg_url")}
    current = {r["id"]: r for r in list_providers(db) if r["kind"] == "m3u_epg"}
    for tuner_id, tuner in tuners.items():
        pid = f"m3u_epg:{tuner_id}"
        if pid not in current:
            create_provider(db, "m3u_epg", name=f"{tuner['name']} guide", config={"url": tuner["epg_url"], "tuner_id": tuner_id}, provider_id=pid)
        elif _config(current[pid]).get("url") != tuner["epg_url"]:
            update_provider(db, pid, config={"url": tuner["epg_url"]})
    for pid, row in current.items():
        if _config(row).get("tuner_id") not in tuners:
            delete_provider(db, pid)


_refresh_lock = threading.Lock()


def refresh_all(
    db,
    *,
    data_dir: Optional[Path] = None,
    force: bool = False,
    provider_id: Optional[str] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Refresh every enabled provider that is due (or one, when named). One run at a time."""
    if not _refresh_lock.acquire(blocking=False):
        return {"status": "busy", "results": []}
    try:
        ts = float(now if now is not None else time.time())
        try:
            sync_m3u_providers(db)
        except Exception:  # noqa: BLE001 - M3U sync never blocks the other providers
            logger.exception("live_ota: M3U guide sync failed")
        results = []
        for row in list_providers(db):
            if row["kind"] == "psip" or (provider_id and row["id"] != provider_id):
                continue
            if not row["enabled"] and not provider_id:
                continue
            if not force and not provider_id and not _due(row, ts):
                continue
            results.append(refresh_provider(db, row, data_dir=data_dir, now=ts))
        counts = run_matching(db)
        return {"status": "ok", "results": results, "matching": counts}
    finally:
        _refresh_lock.release()


# ── coverage ─────────────────────────────────────────────────────────────


def channel_coverage(db, *, now: Optional[float] = None) -> Dict[str, Dict[str, Any]]:
    """Per antenna channel: how far its guide runs and from which provider (best first)."""
    from projectionist.live_ota.psip_store import psip_channel_id

    ts = float(now if now is not None else time.time())
    with db.connect() as conn:
        spans = {
            (r["provider_id"], r["guide_channel_id"]): float(r["until"])
            for r in conn.execute(
                "SELECT provider_id, guide_channel_id, MAX(stop) AS until FROM ota_programs WHERE stop > ? "
                "GROUP BY provider_id, guide_channel_id",
                (ts,),
            ).fetchall()
        }
        priority = {r["id"]: (r["priority"], bool(r["enabled"])) for r in conn.execute("SELECT id, priority, enabled FROM ota_guide_providers").fetchall()}
        channels = [dict(r) for r in conn.execute("SELECT id, display_number, guide_channel_id, match_method FROM ota_channels").fetchall()]
        matches: Dict[str, List[Dict[str, Any]]] = {}
        for r in conn.execute("SELECT * FROM ota_guide_matches WHERE guide_channel_id IS NOT NULL").fetchall():
            matches.setdefault(r["channel_id"], []).append(dict(r))
    out: Dict[str, Dict[str, Any]] = {}
    for channel in channels:
        candidates: List[Tuple[int, str, str, float]] = []
        for match in matches.get(channel["id"], []):
            key = (match["provider_id"], match["guide_channel_id"])
            prio, enabled = priority.get(match["provider_id"], (1000, True))
            if key in spans and enabled:
                candidates.append((prio, match["provider_id"], match["method"], spans[key]))
        if channel.get("guide_channel_id"):
            for (pid, gid), until in spans.items():
                if gid == channel["guide_channel_id"] and pid != PSIP_PROVIDER_ID and priority.get(pid, (1000, True))[1]:
                    candidates.append((priority.get(pid, (1000, True))[0], pid, str(channel.get("match_method") or "manual"), until))
        psip_key = (PSIP_PROVIDER_ID, psip_channel_id(str(channel.get("display_number") or "")))
        if psip_key in spans:
            candidates.append((10_000, PSIP_PROVIDER_ID, "psip", spans[psip_key]))
        if not candidates:
            continue
        candidates.sort()
        best = candidates[0]
        out[channel["id"]] = {
            "provider_id": best[1],
            "via": best[2],
            "until": best[3],
            "longest_until": max(c[3] for c in candidates),
        }
    return out


def coverage_summary(db, *, now: Optional[float] = None, days: int = 7) -> Dict[str, Any]:
    """The phase gate: how many enabled channels have ``days`` of guide."""
    from projectionist.live_ota import store

    ts = float(now if now is not None else time.time())
    coverage = channel_coverage(db, now=ts)
    enabled = [c for c in store.list_channels(db) if c["enabled"] and c["state"] == "ok"]
    horizon = ts + days * 86400 - 3600  # an hour's slack for a schedule ending on the hour
    full = [c["id"] for c in enabled if (coverage.get(c["id"]) or {}).get("longest_until", 0) >= horizon]
    untils = [(coverage.get(c["id"]) or {}).get("longest_until", 0) for c in enabled]
    return {
        "enabled_channels": len(enabled),
        "full_week": len(full),
        "short": [c["display_number"] for c in enabled if c["id"] not in full],
        "shortest_until": min(untils) if untils else None,
    }
