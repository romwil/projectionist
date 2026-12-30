"""Admin → Health summary: the four stat cards and Recent problems (owner only).

Every part degrades on its own: a missing log, an unreachable Plex or an empty
backup folder returns ``None`` for that card rather than failing the page.
"""

from __future__ import annotations

import logging
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from projectionist._version import __version__
from projectionist.watching import Watching, who_is_watching

logger = logging.getLogger(__name__)

PROBLEM_WINDOW_S = 24 * 60 * 60
PROBLEM_LIMIT = 8


def _server_card(uptime_s: float, problems: List[Dict[str, Any]]) -> Dict[str, Any]:
    errors = sum(1 for line in problems if line.get("level") in {"ERROR", "CRITICAL"})
    return {
        "version": __version__,
        "uptime_s": round(max(0.0, float(uptime_s)), 1),
        "status": "attention" if errors else "healthy",
        "errors_24h": errors,
    }


def _playing_card(watching: Watching) -> Dict[str, Any]:
    here = watching.here + watching.antenna
    return {"total": here + (watching.plex or 0), "engine": here, "plex": watching.plex if watching.plex_set_up else None}


def _disk_paths(settings: Any, data_dir: Optional[Path]) -> List[str]:
    paths: List[str] = []
    for attr in ("movies_root", "tv_root"):
        raw = str(getattr(settings, attr, "") or "").strip()
        if raw:
            paths.append(raw)
    if data_dir is not None:
        paths.append(str(data_dir))
    return paths


def _disk_card(settings: Any, data_dir: Optional[Path]) -> Optional[Dict[str, Any]]:
    """The fullest volume among the media roots and the data folder."""
    best: Optional[Dict[str, Any]] = None
    for raw in _disk_paths(settings, data_dir):
        try:
            usage = shutil.disk_usage(raw)
        except OSError:
            continue
        if usage.total <= 0:
            continue
        percent = round(100.0 * (usage.total - usage.free) / usage.total)
        if best is None or percent > best["used_percent"]:
            best = {"path": raw, "used_percent": percent, "free_bytes": usage.free, "total_bytes": usage.total}
    return best


def _backup_card(data_dir: Optional[Path]) -> Optional[Dict[str, Any]]:
    if data_dir is None:
        return None
    from projectionist.backups import list_snapshots

    snapshots = list_snapshots(Path(data_dir))
    if not snapshots:
        return None
    try:
        stat = snapshots[0].stat()
    except OSError:
        return None
    return {"latest_at": stat.st_mtime, "size_bytes": stat.st_size, "kept": len(snapshots)}


def _line_epoch(timestamp: str) -> Optional[float]:
    text = str(timestamp or "").strip().replace(",", ".").replace("Z", "+00:00")
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def recent_problems(*, now: float, reader: Optional[Callable[..., Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """WARNING and above from the last 24 hours, newest first."""
    if reader is None:
        from projectionist.web.log_viewer import read_log_tail

        reader = read_log_tail
    try:
        tail = reader(limit=200, min_level="WARNING")
    except Exception:  # noqa: BLE001
        logger.debug("health summary: log tail unavailable", exc_info=True)
        return []
    out: List[Dict[str, Any]] = []
    for line in reversed(tail.get("lines") or []):
        at = _line_epoch(line.get("timestamp", ""))
        if at is None or at < now - PROBLEM_WINDOW_S:
            continue
        out.append(
            {
                "at": at,
                "level": line.get("level", ""),
                "logger": line.get("logger", ""),
                "message": line.get("message", ""),
            }
        )
        if len(out) >= PROBLEM_LIMIT:
            break
    return out


def _arrivals_summary(
    settings: Any,
    data_dir: Optional[Path],
    *,
    db: Optional[Any],
    now: float,
    uptime_s: float,
) -> Dict[str, Any]:
    """Newest arrival timestamp, per-source breakdown, and quiet-source warning."""
    raw_poll = getattr(settings, "arrivals_poll_minutes", 15)
    try:
        poll_minutes = max(5, min(60, int(raw_poll)))
    except (TypeError, ValueError):
        poll_minutes = 15
    warn_after_s = 2 * poll_minutes * 60

    plex_configured = bool(
        str(getattr(settings, "plex_url", "") or "").strip()
        and str(getattr(settings, "plex_token", "") or "").strip()
    )
    arr_configured = bool(
        (
            str(getattr(settings, "sonarr_url", "") or "").strip()
            and str(getattr(settings, "sonarr_api_key", "") or "").strip()
        )
        or (
            str(getattr(settings, "radarr_url", "") or "").strip()
            and str(getattr(settings, "radarr_api_key", "") or "").strip()
        )
    )

    last_seen_at: Optional[float] = None
    last_source: Optional[str] = None
    per_source: Dict[str, Dict[str, Any]] = {}

    db_handle = db
    if db_handle is None and data_dir is not None:
        db_path = Path(data_dir) / "projectionist.db"
        if db_path.exists():
            try:
                from projectionist.library.db import Database

                db_handle = Database(db_path)
            except Exception:  # noqa: BLE001
                logger.debug("health summary: database unavailable for arrivals", exc_info=True)
                db_handle = None

    if db_handle is not None:
        try:
            cutoff_24h = now - PROBLEM_WINDOW_S
            with db_handle.connect() as conn:
                latest = conn.execute(
                    "SELECT source, processed_at FROM arrival_events "
                    "ORDER BY processed_at DESC LIMIT 1"
                ).fetchone()
                if latest is not None and latest["processed_at"] is not None:
                    last_seen_at = float(latest["processed_at"])
                    last_source = str(latest["source"] or "").strip() or None
                rows = conn.execute(
                    """
                    SELECT
                        source,
                        MAX(processed_at) AS last_at,
                        SUM(CASE WHEN processed_at >= ? THEN 1 ELSE 0 END) AS count_24h
                    FROM arrival_events
                    GROUP BY source
                    """,
                    (cutoff_24h,),
                ).fetchall()
                for row in rows:
                    src = str(row["source"] or "").strip()
                    if not src:
                        continue
                    per_source[src] = {
                        "last_at": float(row["last_at"]) if row["last_at"] is not None else None,
                        "count_24h": int(row["count_24h"] or 0),
                    }
        except Exception:  # noqa: BLE001
            logger.debug("health summary: arrival_events unavailable", exc_info=True)

    sonarr_stat = per_source.get("sonarr") or {}
    radarr_stat = per_source.get("radarr") or {}
    arr_times = [t for t in (sonarr_stat.get("last_at"), radarr_stat.get("last_at")) if t is not None]
    arr_last_at = max(arr_times) if arr_times else None
    arr_count_24h = int(sonarr_stat.get("count_24h") or 0) + int(radarr_stat.get("count_24h") or 0)

    webhook_stat = per_source.get("plex-webhook") or {}
    webhook_secret_set = bool(str(getattr(settings, "webhook_secret", "") or "").strip())
    webhook_registered_origin = str(
        getattr(settings, "plex_webhook_registered_origin", "") or ""
    ).strip()
    webhook_registered = bool(webhook_secret_set and webhook_registered_origin)
    webhook_configured = bool(
        webhook_stat.get("last_at") is not None
        or webhook_registered
        or webhook_secret_set
    )

    if not plex_configured:
        status = "idle"
        stale = False
    elif uptime_s > warn_after_s and (
        last_seen_at is None or (now - last_seen_at) > warn_after_s
    ):
        status = "warn"
        stale = True
    else:
        status = "healthy"
        stale = False

    return {
        "last_seen_at": last_seen_at,
        "last_source": last_source,
        "poll_interval_minutes": poll_minutes,
        "warn_after_seconds": warn_after_s,
        "status": status,
        "stale": stale,
        "sources": {
            "plex-poll": {
                "last_at": (per_source.get("plex-poll") or {}).get("last_at"),
                "count_24h": int((per_source.get("plex-poll") or {}).get("count_24h") or 0),
                "enabled": bool(getattr(settings, "arrivals_poll_enabled", True)),
                "configured": plex_configured,
            },
            "plex-events": {
                "last_at": (per_source.get("plex-events") or {}).get("last_at"),
                "count_24h": int((per_source.get("plex-events") or {}).get("count_24h") or 0),
                "enabled": bool(getattr(settings, "arrivals_event_stream", True)),
                "configured": plex_configured,
            },
            "plex-webhook": {
                "last_at": webhook_stat.get("last_at"),
                "count_24h": int(webhook_stat.get("count_24h") or 0),
                "configured": webhook_configured,
                "registered": webhook_registered,
                "registered_origin": webhook_registered_origin if webhook_registered else "",
            },
            "arr-imports": {
                "last_at": arr_last_at,
                "count_24h": arr_count_24h,
                "enabled": bool(getattr(settings, "arrivals_arr_poll_enabled", True)),
                "configured": arr_configured,
            },
        },
    }


def _antenna_card(settings: Any, db: Optional[Any]) -> Optional[Dict[str, Any]]:
    """One Antenna row: tuners online, guide left, last error. None while Antenna is off."""
    features = getattr(settings, "features", None)
    if db is None or not bool(getattr(features, "live_ota_enabled", False)):
        return None
    try:
        from projectionist.live_ota import store
        from projectionist.live_ota.health import peek_monitor

        tuners = [t for t in store.list_tuners(db) if t.get("enabled")]
        if not tuners:
            return None
        online = sum(1 for t in tuners if t.get("status") != "offline")
        coverage = store.guide_coverage(db, now=time.time())
        until = min((float(c["until"]) for c in coverage.values()), default=None)
        monitor = peek_monitor()
        errors = monitor.errors() if monitor is not None else []
        return {
            "tuners": len(tuners),
            "online": online,
            "guide_until": until,
            "last_error": errors[0] if errors else "",
        }
    except Exception:  # noqa: BLE001 - health never fails on one card
        return None


def build_health_summary(
    settings: Any,
    data_dir: Optional[Path],
    *,
    db: Optional[Any] = None,
    now: Optional[float] = None,
    uptime_s: Optional[float] = None,
    watching: Callable[[Any], Watching] = who_is_watching,
    log_reader: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    now = time.time() if now is None else float(now)
    if uptime_s is None:
        from projectionist.web.runtime_metrics import _STARTED_AT

        uptime_s = now - _STARTED_AT
    resolved_uptime = float(uptime_s or 0.0)
    problems = recent_problems(now=now, reader=log_reader)
    return {
        "server": _server_card(resolved_uptime, problems),
        "playing": _playing_card(watching(settings)),
        "disk": _disk_card(settings, data_dir),
        "backup": _backup_card(data_dir),
        "arrivals": _arrivals_summary(
            settings, data_dir, db=db, now=now, uptime_s=resolved_uptime
        ),
        "antenna": _antenna_card(settings, db),
        "preroll": _preroll_card(settings),
        "problems": problems,
        "generated_at": now,
    }


def _preroll_card(settings: Any) -> Optional[Dict[str, Any]]:
    """When Play pre-rolls are on and no clip is readable."""
    try:
        from projectionist.theater.preroll import preroll_folder_status, preroll_needs_attention

        play = getattr(getattr(settings, "preroll", None), "play", None)
        enabled = True if play is None else bool(getattr(play, "enabled", True))
        clips = "" if play is None else str(getattr(play, "clips", "") or "")
        status = preroll_folder_status(clips=clips)
        needs = preroll_needs_attention(settings) if play is not None else False
        return {
            "play_on": enabled,
            "files_readable": int(status.get("files_readable") or 0),
            "folder": str(status.get("folder") or ""),
            "needs_attention": bool(needs),
        }
    except Exception:  # noqa: BLE001 - health never fails on one card
        return None
