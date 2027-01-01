"""Owner operations on Admin: stewardship checklist, Monday pass, secrets card, needs attention.

Everything is computed from data already on the box (settings.json, SQLite,
cached library stats, scheduler state). No network probes, no phone-home.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from projectionist.envcompat import resolve_env
from projectionist.secrets_crypto import (
    NESTED_SECRET_PATHS,
    SETTINGS_SECRET_FIELDS,
    decrypt_secret,
    is_encrypted_secret,
)

logger = logging.getLogger(__name__)

SCOPE_SETUP = "setup"
SCOPE_MONDAY = "monday"
MONDAY_COMPLETE_ITEM = "complete"
MONDAY_REOPENED_ITEM = "reopened"
MONDAY_STEP_IDS = ("kinship", "issues", "purge", "catchup")
KINSHIP_TARGET_PCT = 50

WARM_EXPLORE_TASKS = (
    "metadata_enrichment",
    "summary_motifs",
    "plot_neighbors",
    "title_relations_refresh",
    "semantic_embeddings",
)

SERVICE_LABELS = {
    "llm": "Curator (LLM)",
    "plex": "Plex",
    "radarr": "Radarr",
    "sonarr": "Sonarr",
    "tmdb": "TMDB",
    "fanart": "Fanart",
    "tautulli": "Tautulli",
    "seerr": "Seerr",
}

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
_warm_explore_jobs: set = set()


def current_period(now: Optional[float] = None) -> str:
    """ISO week on the server clock, e.g. ``2026-W44``."""
    stamp = time.localtime(time.time() if now is None else now)
    year, week, _ = time.strftime("%G %V %u", stamp).split()
    return f"{year}-W{week}"


# --- Secrets & connections (OPS-031) -------------------------------------------------


def unreadable_secret_fields(data_dir: Optional[Path]) -> List[str]:
    """Saved secrets in settings.json that are ciphertext the current key can't open."""
    if data_dir is None:
        return []
    path = Path(data_dir) / "settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, Mapping):
        return []

    def _bad(value: Any) -> bool:
        return (
            isinstance(value, str)
            and is_encrypted_secret(value)
            and not decrypt_secret(value, data_dir=Path(data_dir)).strip()
        )

    names = [field for field in SETTINGS_SECRET_FIELDS if _bad(raw.get(field))]
    for parent, child in NESTED_SECRET_PATHS:
        section = raw.get(parent)
        if isinstance(section, Mapping) and _bad(section.get(child)):
            names.append(f"{parent}.{child}")
    return names


def _service_key_set(settings: Any, service: str) -> bool:
    if service == "seerr":
        return bool(str(getattr(settings.seerr, "api_key", "") or "").strip())
    if service == "plex":
        return bool(str(settings.plex_token or "").strip())
    if service == "llm":
        if str(settings.llm_api_key or "").strip():
            return True
        provider = str(getattr(settings, "llm_provider", "") or "").strip().lower()
        return provider == "ollama" and bool(str(getattr(settings, "llm_base_url", "") or "").strip())
    return bool(str(getattr(settings, f"{service}_api_key", "") or "").strip())


def _service_field(service: str) -> str:
    if service == "seerr":
        return "seerr.api_key"
    if service == "plex":
        return "plex_token"
    return f"{service}_api_key"


def build_secrets_health(db: Any, settings: Any, data_dir: Optional[Path]) -> Dict[str, Any]:
    from projectionist.web.setup import CERTIFIED_SERVICES, build_certifications_status

    unreadable = unreadable_secret_fields(data_dir)
    certs = build_certifications_status(db, data_dir).get("services", {})
    services = []
    for service in CERTIFIED_SERVICES:
        cert = certs.get(service) or {}
        certified = bool(cert.get("certified"))
        row = db.get_service_integration(service)
        raw_certified = bool(row and ("certified" in row.keys()) and row["certified"])
        key_unreadable = _service_field(service) in unreadable
        key_set = _service_key_set(settings, service) and not key_unreadable
        if key_unreadable:
            state = "needs_key"
        elif certified and key_set:
            state = "connected"
        elif raw_certified and not key_set:
            state = "stale"
        elif key_set:
            state = "untested"
        else:
            state = "off"
        services.append(
            {
                "id": service,
                "label": SERVICE_LABELS.get(service, service.title()),
                "state": state,
                "certified": certified,
                "key_set": key_set,
                "key_unreadable": key_unreadable,
                "last_tested_at": cert.get("last_tested_at"),
            }
        )
    dedicated = bool((resolve_env("PROJECTIONIST_SECRETS_KEY") or "").strip())
    disagree = [s["id"] for s in services if s["state"] in ("stale", "untested")]
    if unreadable:
        status = "fail"
    elif disagree:
        status = "warn"
    else:
        status = "ok"
    return {
        "status": status,
        "key_source": "dedicated" if dedicated else "derived",
        "unreadable_fields": unreadable,
        "disagreements": disagree,
        "services": services,
    }


# --- Stewardship checklist (UX-036) -------------------------------------------------


def _backup_downloaded(db: Any) -> bool:
    from projectionist.web.backup import household_backup_log

    return bool(household_backup_log(db))


def _household_invited(db: Any) -> bool:
    try:
        if len(db.list_users(limit=2)) > 1:
            return True
        return bool(db.list_invites(limit=1))
    except Exception:  # noqa: BLE001
        return False


def _setup_definitions(db: Any, settings: Any, secrets: Mapping[str, Any]) -> List[Dict[str, Any]]:
    by_id = {s["id"]: s for s in secrets.get("services", [])}
    multi_user = bool(settings.features.multi_user_enabled)
    libraries_mapped = bool(
        str(settings.plex_movie_section or "").strip() or str(settings.plex_tv_section or "").strip()
    )
    synced = bool(db.get_sync_state("last_sync"))
    items = [
        {
            "id": "plex",
            "label": "Connect Plex",
            "detail": "Projectionist reads your library and plays titles through Plex.",
            "to": "/admin/system/connections",
            "optional": False,
            "verified": by_id.get("plex", {}).get("state") == "connected",
        },
        {
            "id": "libraries",
            "label": "Map and sync your libraries",
            "detail": "Pick the movie and TV libraries, then run the first sync.",
            "to": "/admin/library/plex",
            "optional": False,
            "verified": libraries_mapped and synced,
        },
        {
            "id": "curator",
            "label": "Connect the curator",
            "detail": "Chat and written picks need an LLM. Browse and Play work without one.",
            "to": "/admin/system/connections",
            "optional": True,
            "verified": by_id.get("llm", {}).get("state") == "connected",
        },
        {
            "id": "secrets_key",
            "label": "Pin a dedicated secrets key",
            "detail": (
                "Set PROJECTIONIST_SECRETS_KEY so saved keys survive a restore. "
                "Keep it with your backups."
            ),
            "to": "/admin/system/connections#secrets-connections",
            "optional": False,
            "verified": secrets.get("key_source") == "dedicated"
            and not secrets.get("unreadable_fields"),
        },
        {
            "id": "invite",
            "label": "Invite someone in your household" if multi_user else "Turn on household accounts",
            "detail": (
                "Send a join link so they get their own picks and history."
                if multi_user
                else "Each person gets their own sign-in, picks, and history."
            ),
            "to": "/admin/people/invites" if multi_user else "/admin/people/members",
            "optional": True,
            "verified": multi_user and _household_invited(db),
        },
        {
            "id": "backup",
            "label": "Download a household backup",
            "detail": "One zip with settings and the library database. Store it like a password vault.",
            "to": "/admin/system/health#admin-backup-snapshot",
            "optional": False,
            "verified": _backup_downloaded(db),
        },
        {
            "id": "mail",
            "label": "Turn on mail",
            "detail": "Lets the weekly letter and invites reach people by email.",
            "to": "/admin/letters/email",
            "optional": True,
            "verified": bool(getattr(settings.mail, "enabled", False)),
        },
    ]
    return items


def build_setup_checklist(db: Any, settings: Any, secrets: Mapping[str, Any]) -> Dict[str, Any]:
    marks = db.list_checklist_marks(SCOPE_SETUP)
    items = []
    for item in _setup_definitions(db, settings, secrets):
        mark = marks.get(item["id"])
        if item["verified"]:
            status = "done"
        elif mark and mark["status"] == "skipped":
            status = "skipped"
        else:
            status = "pending"
        items.append(
            {
                **item,
                "status": status,
                "skipped_at": mark["updated_at"] if mark and mark["status"] == "skipped" else None,
            }
        )
    done = sum(1 for i in items if i["status"] == "done")
    return {"items": items, "done": done, "total": len(items)}


# --- Monday pass (OPS-030) ----------------------------------------------------------


def _kinship_pct(coverage: Mapping[str, Any]) -> Optional[int]:
    def _pct(value: Any) -> Optional[int]:
        try:
            num = float(value)
        except (TypeError, ValueError):
            return None
        return max(0, min(100, round(num)))

    opened_count = int(coverage.get("opened_title_count") or 0)
    opened = _pct(coverage.get("with_explainable_neighbors_opened_pct"))
    if opened_count > 0 and opened is not None:
        return opened
    explainable = _pct(coverage.get("with_explainable_neighbors_pct"))
    if explainable is not None:
        return explainable
    return _pct(coverage.get("with_overview_pct"))


def _monday_metrics(db: Any) -> Dict[str, Optional[int]]:
    from projectionist.library.derived_caches import get_knowledge_coverage
    from projectionist.scheduler.tasks.purge_candidates import read_cached_purge_candidates

    kinship: Optional[int] = None
    issues: Optional[int] = None
    purge: Optional[int] = None
    try:
        coverage = get_knowledge_coverage(db, cold_wait=0.0)
        if isinstance(coverage, Mapping):
            kinship = _kinship_pct(coverage)
    except Exception:  # noqa: BLE001
        logger.debug("Monday pass: coverage unavailable", exc_info=True)
    try:
        issues = len(db.list_media_issues(status="open", limit=500))
    except Exception:  # noqa: BLE001
        logger.debug("Monday pass: media issues unavailable", exc_info=True)
    try:
        cached = read_cached_purge_candidates(db)
        if isinstance(cached, Mapping):
            count = cached.get("count")
            purge = int(count) if isinstance(count, (int, float)) else len(cached.get("items") or [])
    except Exception:  # noqa: BLE001
        logger.debug("Monday pass: purge cache unavailable", exc_info=True)
    return {"kinship": kinship, "issues": issues, "purge": purge}


def build_monday_pass(db: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
    period = current_period(now)
    marks = db.list_checklist_marks(SCOPE_MONDAY, period=period)
    metrics = _monday_metrics(db)
    kinship, issues, purge = metrics["kinship"], metrics["issues"], metrics["purge"]
    steps = [
        {
            "id": "kinship",
            "label": "Named kinship",
            "metric": None if kinship is None else f"{kinship}%",
            "detail": (
                "Share of opened titles whose More Like This names a real link."
                f" Done at {KINSHIP_TARGET_PCT}% or when you mark it reviewed."
            ),
            "to": "/admin/system/tasks",
            "auto_done": kinship is not None and kinship >= KINSHIP_TARGET_PCT,
        },
        {
            "id": "issues",
            "label": "Open issues",
            "metric": None if issues is None else str(issues),
            "detail": "Media problems members reported. Done when none are open.",
            "to": "/admin/library/fix-ups",
            "auto_done": issues == 0,
        },
        {
            "id": "purge",
            "label": "Purge pressure",
            "metric": None if purge is None else str(purge),
            "detail": "Titles nobody is watching that hold disk. Done when the buffer is clear.",
            "to": "/admin/library/cleanup#storage-intelligence",
            "auto_done": purge == 0,
        },
        {
            "id": "catchup",
            "label": "Tasks catch-up",
            "metric": None,
            "detail": "Run catch-up to queue Warm Explore, or review the Tasks shortlist.",
            "to": "/admin/system/tasks",
            "auto_done": False,
        },
    ]
    for step in steps:
        mark = marks.get(step["id"])
        if step["auto_done"]:
            step["status"] = "done"
        elif mark and mark["status"] in ("done", "reviewed"):
            step["status"] = mark["status"]
        else:
            step["status"] = "pending"
        step["marked_at"] = mark["updated_at"] if mark else None
    complete = marks.get(MONDAY_COMPLETE_ITEM)
    reopened = marks.get(MONDAY_REOPENED_ITEM)
    if complete and reopened and reopened["updated_at"] >= complete["updated_at"]:
        complete = None
    last = db.last_checklist_mark(SCOPE_MONDAY, MONDAY_COMPLETE_ITEM)
    return {
        "period": period,
        "steps": steps,
        "ready": all(step["status"] != "pending" for step in steps),
        "completed_at": complete["updated_at"] if complete else None,
        "last_completed_at": last["updated_at"] if last else None,
        "last_completed_period": last["period"] if last else None,
    }


async def _run_warm_explore(scheduler: Any, names: Iterable[str]) -> None:
    for name in names:
        for _ in range(900):
            try:
                result = await scheduler.trigger_task(name)
            except Exception:  # noqa: BLE001
                logger.exception("Monday catch-up: %s crashed", name)
                break
            if result.get("status") != "busy":
                break
            await asyncio.sleep(2)


def queue_warm_explore(scheduler: Any) -> List[str]:
    """Queue Warm Explore tasks to run one after another in the background."""
    available = {str(state.get("name")) for state in scheduler.get_task_states()}
    names = [name for name in WARM_EXPLORE_TASKS if name in available]
    if names:
        job = asyncio.get_running_loop().create_task(
            _run_warm_explore(scheduler, names), name="monday-catch-up"
        )
        _warm_explore_jobs.add(job)
        job.add_done_callback(_warm_explore_jobs.discard)
    return names


# --- Failed tasks + Needs attention ---------------------------------------------------


def _task_label(name: str) -> str:
    text = str(name or "").replace("_", " ").strip()
    return text[:1].upper() + text[1:] if text else "Unknown task"


def failed_tasks(scheduler: Any) -> List[Dict[str, Any]]:
    if scheduler is None:
        return []
    try:
        states = scheduler.get_task_states()
    except Exception:  # noqa: BLE001
        return []
    failed = []
    for state in states:
        if not state.get("enabled"):
            continue
        status = str(state.get("last_status") or "")
        quarantined = bool((state.get("quarantine") or {}).get("is_quarantined"))
        if status.startswith("error") or quarantined:
            failed.append(
                {
                    "name": str(state.get("name")),
                    "quarantined": quarantined,
                    "last_run_at": state.get("last_run_at"),
                }
            )
    return failed


ACCESS_REQUEST_URGENT_DAYS = 2
INVITE_EXPIRY_WARNING_SECONDS = 24 * 60 * 60
BACKUP_STALE_DAYS = 3
# A day's copy plus half a day of slack for a late task run.
OFFSITE_STALE_HOURS = 36


def _days(seconds: float) -> int:
    return max(0, int(seconds // 86400))


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def people_waiting(db: Any, *, now: Optional[float] = None) -> Dict[str, Any]:
    """Pending join requests and invites about to lapse (OPS-006)."""
    now = time.time() if now is None else float(now)
    out: Dict[str, Any] = {"requests": 0, "oldest_request_days": 0, "invites_expiring": 0, "invites_expired": 0}
    try:
        requests = db.list_access_requests(status="pending", limit=200)
    except Exception:  # noqa: BLE001
        logger.debug("Needs attention: access requests unavailable", exc_info=True)
        requests = []
    if requests:
        oldest = min(float(r.get("created_at") or now) for r in requests)
        out["requests"] = len(requests)
        out["oldest_request_days"] = _days(now - oldest)
    try:
        invites = db.list_invites(status="pending", limit=200)
    except Exception:  # noqa: BLE001
        logger.debug("Needs attention: invites unavailable", exc_info=True)
        invites = []
    for invite in invites:
        expires_at = float(invite.get("expires_at") or 0)
        if not expires_at:
            continue
        if expires_at <= now:
            out["invites_expired"] += 1
        elif expires_at - now <= INVITE_EXPIRY_WARNING_SECONDS:
            out["invites_expiring"] += 1
    return out


def backup_health(
    data_dir: Optional[Path],
    scheduler: Any,
    *,
    settings: Any = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Automatic backup freshness from DATA_DIR/backups and the scheduler (OPS-009),
    plus the off-box copy when the owner turned it on."""
    now = time.time() if now is None else float(now)
    out: Dict[str, Any] = {"latest_at": None, "age_days": None, "task_enabled": None}
    offsite = getattr(settings, "backup", None)
    out["offsite_enabled"] = bool(offsite is not None and offsite.offsite_enabled)
    if data_dir is not None:
        from projectionist.backups import latest_snapshot_at, read_offsite_state

        latest = latest_snapshot_at(Path(data_dir))
        if latest is not None:
            out["latest_at"] = latest
            out["age_days"] = _days(now - latest)
        if out["offsite_enabled"]:
            state = read_offsite_state(Path(data_dir), offsite.offsite_dir)
            ok_at = state.get("last_ok_at")
            out["offsite_last_ok_at"] = ok_at
            out["offsite_age_hours"] = int((now - float(ok_at)) // 3600) if ok_at else None
            out["offsite_last_error"] = str(state.get("last_error") or "")
    if scheduler is not None:
        try:
            for state in scheduler.get_task_states():
                if state.get("name") == "household_backup":
                    out["task_enabled"] = bool(state.get("enabled"))
        except Exception:  # noqa: BLE001
            logger.debug("Needs attention: scheduler state unavailable", exc_info=True)
    return out


def _owner_attention_items(
    people: Optional[Mapping[str, Any]],
    backup: Optional[Mapping[str, Any]],
    env_owner: str,
    proxy: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if proxy:
        items.append(
            {
                "id": "proxy-unrecognised",
                "kind": "network",
                "severity": "high",
                "title": "Visitors are coming through a proxy that isn't set up",
                "detail": (
                    f"Everyone behind {proxy.get('address')} looks like one visitor, so sign-in limits "
                    "are shared. If it's yours, name it under System → Network."
                ),
                "to": "/admin/system/network#proxy",
            }
        )
    if env_owner:
        items.append(
            {
                "id": "env-owner-skipped",
                "kind": "recovery",
                "severity": "high",
                "title": "Owner password from the container didn't apply",
                "detail": (
                    "PROJECTIONIST_OWNER_PASSWORD is shorter than 8 characters."
                    if env_owner == "weak"
                    else "PROJECTIONIST_OWNER_PASSWORD is set, but PROJECTIONIST_OWNER_USERNAME "
                    "doesn't match an owner. Set it to the owner's username and restart, or remove both."
                ),
                "to": "/help#owner-recovery",
            }
        )
    people = people or {}
    requests = int(people.get("requests") or 0)
    if requests:
        oldest = int(people.get("oldest_request_days") or 0)
        items.append(
            {
                "id": "access-requests",
                "kind": "people",
                "severity": "high" if oldest >= ACCESS_REQUEST_URGENT_DAYS else "medium",
                "count": requests,
                "title": f"{requests} {'person' if requests == 1 else 'people'} asked to join",
                "detail": "Oldest waiting less than a day." if oldest == 0 else f"Oldest waiting {_plural(oldest, 'day')}.",
                "to": "/admin/people/invites",
            }
        )
    expired = int(people.get("invites_expired") or 0)
    expiring = int(people.get("invites_expiring") or 0)
    if expired or expiring:
        parts = []
        if expired:
            parts.append(f"{_plural(expired, 'invite')} expired before anyone joined")
        if expiring:
            parts.append(f"{_plural(expiring, 'invite')} expire within a day")
        items.append(
            {
                "id": "invites-expiring",
                "kind": "people",
                "severity": "medium",
                "title": "Join links are running out",
                "detail": "; ".join(parts) + ". Revoke and send a new link if they still want in.",
                "to": "/admin/people/invites",
            }
        )
    backup = backup or {}
    if backup.get("task_enabled") is False:
        items.append(
            {
                "id": "backup-off",
                "kind": "backup",
                "severity": "medium",
                "title": "Automatic backups are off",
                "detail": "Turn Household backup back on in Tasks so a bad upgrade or disk error is recoverable.",
                "to": "/admin/system/tasks",
            }
        )
    elif backup.get("age_days") is not None and int(backup["age_days"]) >= BACKUP_STALE_DAYS:
        items.append(
            {
                "id": "backup-stale",
                "kind": "backup",
                "severity": "medium",
                "title": f"Last automatic backup was {_plural(int(backup['age_days']), 'day')} ago",
                "detail": "Check Household backup in Tasks.",
                "to": "/admin/system/tasks",
            }
        )
    if backup.get("offsite_enabled"):
        age = backup.get("offsite_age_hours")
        if age is None or int(age) >= OFFSITE_STALE_HOURS:
            error = str(backup.get("offsite_last_error") or "")
            items.append(
                {
                    "id": "backup-offsite-stale",
                    "kind": "backup",
                    "severity": "high",
                    "title": "No off-box backup yet"
                    if age is None
                    else f"Last off-box backup was {_plural(int(age), 'hour')} ago",
                    "detail": (f"{error} " if error else "")
                    + "Press Check destination on Health, then Copy now.",
                    "to": "/admin/system/health#admin-backup-offsite",
                }
            )
    return items


def _preroll_attention(settings: Any) -> Optional[Dict[str, Any]]:
    try:
        from projectionist.theater.preroll import preroll_needs_attention

        return {"needs_attention": preroll_needs_attention(settings)}
    except Exception:  # noqa: BLE001
        logger.debug("Needs attention: preroll unavailable", exc_info=True)
        return None


def build_needs_attention(
    *,
    secrets: Mapping[str, Any],
    setup: Mapping[str, Any],
    monday: Mapping[str, Any],
    failed: List[Mapping[str, Any]],
    people: Optional[Mapping[str, Any]] = None,
    backup: Optional[Mapping[str, Any]] = None,
    env_owner: str = "",
    proxy: Optional[Mapping[str, Any]] = None,
    preroll: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = _owner_attention_items(people, backup, env_owner, proxy)
    if preroll and preroll.get("needs_attention"):
        items.append(
            {
                "id": "preroll-no-clip",
                "kind": "preroll",
                "severity": "medium",
                "title": "Play pre-rolls are on, but no clip can be read",
                "detail": "Films will start with no trailer until a readable clip is in the preroll folder.",
                "to": "/admin/watching/before-the-film",
            }
        )
    labels = {s["id"]: s["label"] for s in secrets.get("services", [])}
    unreadable_services = [s["label"] for s in secrets.get("services", []) if s.get("key_unreadable")]
    if secrets.get("unreadable_fields"):
        items.append(
            {
                "id": "secrets-unreadable",
                "kind": "secrets",
                "severity": "high",
                "title": "Saved keys can't be read",
                "detail": (
                    "The secrets key changed since these were saved"
                    + (f": {', '.join(unreadable_services)}" if unreadable_services else "")
                    + ". Re-enter each key and press Test, or restore the old key."
                ),
                "to": "/admin/system/connections",
            }
        )
    for service_id in secrets.get("disagreements", []):
        service = next((s for s in secrets.get("services", []) if s["id"] == service_id), {})
        stale = service.get("state") == "stale"
        items.append(
            {
                "id": f"secrets-{service_id}",
                "kind": "secrets",
                "severity": "medium",
                "title": f"{labels.get(service_id, service_id)} "
                + ("is marked connected but has no saved key" if stale else "has a key that was never tested"),
                "detail": "Open Connections and press Test so the badge matches the key.",
                "to": "/admin/system/connections",
            }
        )
    if failed:
        names = ", ".join(_task_label(t["name"]) for t in failed[:4])
        more = f" and {len(failed) - 4} more" if len(failed) > 4 else ""
        items.append(
            {
                "id": "tasks-failed",
                "kind": "tasks",
                "severity": "medium",
                "title": f"{len(failed)} task{'s' if len(failed) != 1 else ''} failed last run",
                "detail": f"{names}{more}.",
                "to": "/admin/system/tasks",
            }
        )
    for item in setup.get("items", []):
        if item["status"] == "pending" and not item["optional"]:
            items.append(
                {
                    "id": f"setup-{item['id']}",
                    "kind": "setup",
                    "severity": "low",
                    "title": item["label"],
                    "detail": item["detail"],
                    "to": item["to"],
                }
            )
    if not monday.get("completed_at"):
        pending = sum(1 for s in monday.get("steps", []) if s["status"] == "pending")
        items.append(
            {
                "id": "monday-pass",
                "kind": "monday",
                "severity": "low",
                "title": "This week's check-up isn't done",
                "detail": f"{pending} of 4 steps left." if pending else "All steps done. Mark the check-up done.",
                "to": "/admin/system/health#monday-pass",
            }
        )
    items.sort(key=lambda entry: _SEVERITY_ORDER.get(entry["severity"], 9))
    return items


def build_owner_ops_overview(
    db: Any,
    settings: Any,
    data_dir: Optional[Path],
    scheduler: Any,
    *,
    user: Any = None,
) -> Dict[str, Any]:
    secrets = build_secrets_health(db, settings, data_dir)
    setup = build_setup_checklist(db, settings, secrets)
    monday = build_monday_pass(db)
    failed = failed_tasks(scheduler)
    people = people_waiting(db)
    backup = backup_health(data_dir, scheduler, settings=settings)
    from projectionist.web.auth import env_owner_status
    from projectionist.web.visitor import unrecognised_proxy

    env_owner = env_owner_status(db)
    try:
        activity = db.local_event_counts(days=7)
    except Exception:  # noqa: BLE001
        activity = {"chat_turns": 0, "plays": 0, "plays_from_picks": 0, "plays_likely_from_picks": 0}
    attention = build_needs_attention(
        secrets=secrets,
        setup=setup,
        monday=monday,
        failed=failed,
        people=people,
        backup=backup,
        env_owner=env_owner,
        proxy=unrecognised_proxy(),
        preroll=_preroll_attention(settings),
    )
    from projectionist.library import tmdb_cleanup

    if tmdb_cleanup.needs_owner(db):
        attention.append(
            {
                "id": "tmdb-data",
                "kind": "library",
                "severity": "medium",
                "title": "Older TMDB data is waiting to be deleted",
                "detail": "TMDB allows its data to be kept for six months. See what is left and agree to delete it.",
                "to": "/admin/system/health#health-tmdb-data",
            }
        )
    try:
        from projectionist.youth.asks import pending_ask_count

        pending_asks = pending_ask_count(db)
    except Exception:  # noqa: BLE001
        pending_asks = 0
    if pending_asks:
        attention.append(
            {
                "id": "youth-asks",
                "kind": "people",
                "severity": "medium",
                "title": (
                    "A Youth member asked about a title"
                    if pending_asks == 1
                    else f"{pending_asks} Youth asks are waiting"
                ),
                "detail": "Open People → Youth to allow once, decline, or ask later.",
                "to": "/admin/people/youth",
            }
        )
    try:
        from projectionist.requests.held import pending_held_count

        pending_held = pending_held_count(db)
    except Exception:  # noqa: BLE001
        pending_held = 0
    if pending_held:
        attention.append(
            {
                "id": "held-requests",
                "kind": "people",
                "severity": "medium",
                "title": (
                    "A request is waiting for you"
                    if pending_held == 1
                    else f"{pending_held} requests are waiting"
                ),
                "detail": "Open Library → Requests to send it to Seerr or decline.",
                "to": "/admin/library/requests",
            }
        )
    return {
        "setup": setup,
        "monday": monday,
        "secrets": secrets,
        "failed_tasks": failed,
        "people_waiting": people,
        "backup": backup,
        "needs_attention": attention,
        "needs_you": visible_needs_you(db, attention, people=people),
        "activity_7d": activity,
        "watch": watch_hours(db),
        "finish_setup": _finish_setup_payload(
            db, settings, secrets, user=user, data_dir=data_dir, scheduler=scheduler
        ),
    }


def _finish_setup_payload(
    db: Any,
    settings: Any,
    secrets: Mapping[str, Any],
    *,
    user: Any,
    data_dir: Optional[Path],
    scheduler: Any,
) -> Dict[str, Any]:
    from projectionist.web.finish_setup import build_finish_setup

    return build_finish_setup(
        db, settings, secrets, user=user, data_dir=data_dir, scheduler=scheduler
    )


_SEVERITY_RANK = {"high": 3, "medium": 2, "low": 1}
_CAUSE_ORDER = (
    "network",
    "recovery",
    "people",
    "secrets",
    "backup",
    "tasks",
    "preroll",
    "library",
    "setup",
    "monday",
)


def _item_count(item: Mapping[str, Any]) -> int:
    try:
        count = int(item.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    return count if count > 0 else 1


def _fingerprint(severity: str, count: int) -> str:
    return f"{severity}:{int(count)}"


def _parse_fingerprint(raw: str) -> tuple[int, int]:
    severity, _, count = str(raw or "").partition(":")
    try:
        n = int(count)
    except ValueError:
        n = 0
    return _SEVERITY_RANK.get(severity, 0), max(0, n)


def _is_worse(current: str, dismissed: str) -> bool:
    now_sev, now_count = _parse_fingerprint(current)
    old_sev, old_count = _parse_fingerprint(dismissed)
    return now_sev > old_sev or now_count > old_count


def _cause_title(kind: str, members: List[Mapping[str, Any]], count: int) -> str:
    if kind == "people":
        return members[0]["title"] if len(members) == 1 else f"{count} people items need a look"
    if kind == "secrets":
        return "Saved keys need a look" if count == 1 else f"{count} saved-key items need a look"
    if kind == "backup":
        return members[0]["title"] if len(members) == 1 else f"{count} backup items need a look"
    if kind == "setup":
        return "A setup step is still to do" if count == 1 else f"{count} setup steps still to do"
    if kind == "tasks":
        return members[0]["title"]
    return str(members[0].get("title") or kind)


def group_needs_you(
    items: List[Mapping[str, Any]],
    *,
    people: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """One row per cause, with a count, the first fix, and bulk actions."""
    buckets: Dict[str, List[Mapping[str, Any]]] = {}
    for item in items:
        kind = str(item.get("kind") or "other")
        buckets.setdefault(kind, []).append(item)
    people = people or {}
    rows: List[Dict[str, Any]] = []
    kinds = [k for k in _CAUSE_ORDER if k in buckets] + [k for k in buckets if k not in _CAUSE_ORDER]
    for kind in kinds:
        members = buckets[kind]
        count = sum(_item_count(m) for m in members)
        if kind == "people":
            count = max(
                count,
                int(people.get("requests") or 0)
                + int(people.get("invites_expired") or 0)
                + int(people.get("invites_expiring") or 0),
            )
        severity = max(members, key=lambda m: _SEVERITY_RANK.get(str(m.get("severity")), 0))["severity"]
        first = members[0]
        bulk = []
        if kind == "people" and int(people.get("requests") or 0) > 0:
            bulk.append("decline_all")
        rows.append(
            {
                "id": f"cause-{kind}",
                "kind": kind,
                "severity": severity,
                "count": count,
                "title": _cause_title(kind, members, count),
                "detail": str(first.get("detail") or ""),
                "to": str(first.get("to") or "/admin/home"),
                "fingerprint": _fingerprint(str(severity), count),
                "bulk": bulk,
                "member_ids": [str(m.get("id")) for m in members],
            }
        )
    rows.sort(key=lambda row: (-_SEVERITY_RANK.get(str(row["severity"]), 0), _CAUSE_ORDER.index(row["kind"]) if row["kind"] in _CAUSE_ORDER else 99))
    return rows


def _list_dismissals(db: Any) -> Dict[str, str]:
    try:
        with db.connect() as conn:
            rows = conn.execute("SELECT key, fingerprint FROM attention_dismissals").fetchall()
    except Exception:  # noqa: BLE001
        logger.debug("Needs you: dismissals unavailable", exc_info=True)
        return {}
    return {str(row["key"]): str(row["fingerprint"]) for row in rows}


def visible_needs_you(
    db: Any,
    items: List[Mapping[str, Any]],
    *,
    people: Optional[Mapping[str, Any]] = None,
) -> List[Dict[str, Any]]:
    grouped = group_needs_you(items, people=people)
    dismissed = _list_dismissals(db)
    visible = []
    for row in grouped:
        previous = dismissed.get(row["id"])
        if previous and not _is_worse(row["fingerprint"], previous):
            continue
        visible.append(row)
    return visible


def dismiss_attention(db: Any, key: str, overview: Mapping[str, Any]) -> Dict[str, Any]:
    """Hide a Needs you cause until its fingerprint gets worse."""
    wanted = str(key or "").strip()
    if not wanted.startswith("cause-"):
        raise ValueError("Unknown Needs you row")
    current = None
    for row in group_needs_you(list(overview.get("needs_attention") or []), people=overview.get("people_waiting")):
        if row["id"] == wanted:
            current = row
            break
    if current is None:
        raise ValueError("That row is not asking for you now")
    now = time.time()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO attention_dismissals (key, fingerprint, dismissed_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET fingerprint = excluded.fingerprint, dismissed_at = excluded.dismissed_at
            """,
            (wanted, current["fingerprint"], now),
        )
    return {"ok": True, "key": wanted, "fingerprint": current["fingerprint"]}


def _watched_ms(row: Mapping[str, Any]) -> int:
    start = row["start_progress_ms"]
    peak = row["max_progress_ms"]
    if peak is not None:
        base = int(start or 0)
        return max(0, int(peak) - base)
    started = row["started_at_ms"]
    ended = row["ended_at_ms"]
    if started is not None and ended is not None:
        return max(0, int(ended) - int(started))
    return 0


def watch_hours(db: Any, *, days: int = 14, now_ms: Optional[int] = None) -> Dict[str, Any]:
    """Hours watched from the watch ledger. Telemetry summary has no per-day hours."""
    days = max(1, min(int(days), 90))
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    since_ms = now_ms - days * 86_400_000
    week_since_ms = now_ms - 7 * 86_400_000
    daily_ms = [0] * days
    week_ms = 0
    by_title: Dict[str, int] = {}
    try:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT rating_key, started_at_ms, ended_at_ms, start_progress_ms, max_progress_ms
                FROM watch_sessions
                WHERE started_at_ms >= ?
                """,
                (since_ms,),
            ).fetchall()
            titles = {
                str(item["rating_key"]): str(item["title"])
                for item in conn.execute("SELECT rating_key, title FROM library_items").fetchall()
                if item["rating_key"]
            }
    except Exception:  # noqa: BLE001
        logger.debug("Watch hours unavailable", exc_info=True)
        rows = []
        titles = {}
    for row in rows:
        watched = _watched_ms(row)
        started = int(row["started_at_ms"] or 0)
        age_days = int((now_ms - started) // 86_400_000)
        if 0 <= age_days < days:
            daily_ms[days - 1 - age_days] += watched
        if started >= week_since_ms:
            week_ms += watched
            key = str(row["rating_key"] or "")
            if key:
                by_title[key] = by_title.get(key, 0) + watched
    most = None
    if by_title:
        top_key = max(by_title, key=by_title.get)
        most = {
            "title": titles.get(top_key) or "A title",
            "hours": round(by_title[top_key] / 3_600_000, 1),
        }
    return {
        "days": days,
        "hours_14d": round(sum(daily_ms) / 3_600_000, 1),
        "hours_7d": round(week_ms / 3_600_000, 1),
        "daily_hours": [round(ms / 3_600_000, 2) for ms in daily_ms],
        "most_watched": most,
    }
