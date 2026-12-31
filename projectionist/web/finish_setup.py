"""Admin Home "Finish setting up" items, computed from status already on the box.

Hide-for-now is stored per owner. The card comes back when an open item
regresses (for example backups stop), because the hide fingerprint is the
current open set.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Sequence

from projectionist.web.owner_ops import BACKUP_STALE_DAYS, backup_health

FINISH_SETUP_HIDE_KEY = "finish_setup_hide"
FINISH_SETUP_REMOTE_READ_KEY = "finish_setup_remote_read"

ITEM_ORDER = (
    "plex",
    "curator",
    "household",
    "owner_code",
    "backup",
    "mail",
    "preroll",
    "remote",
    "antenna",
)


def _hide_map(db: Any) -> Dict[str, str]:
    raw = db.get_config(FINISH_SETUP_HIDE_KEY)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    out: Dict[str, str] = {}
    for key, value in parsed.items():
        uid = str(key or "").strip()
        stamp = str(value or "").strip()
        if uid and stamp:
            out[uid] = stamp
    return out


def _save_hide_map(db: Any, mapping: Mapping[str, str]) -> None:
    db.set_config(FINISH_SETUP_HIDE_KEY, json.dumps(dict(mapping), sort_keys=True))


def _read_ids(db: Any) -> set[str]:
    raw = db.get_config(FINISH_SETUP_REMOTE_READ_KEY)
    if not raw:
        return set()
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return set()
    if not isinstance(parsed, list):
        return set()
    return {str(item).strip() for item in parsed if str(item).strip()}


def _save_read_ids(db: Any, ids: set[str]) -> None:
    db.set_config(FINISH_SETUP_REMOTE_READ_KEY, json.dumps(sorted(ids)))


def open_fingerprint(items: Sequence[Mapping[str, Any]]) -> str:
    open_ids = [str(item["id"]) for item in items if item.get("status") != "done"]
    return ",".join(open_ids) if open_ids else "done"


def _item(
    item_id: str,
    *,
    label: str,
    detail: str,
    to: str,
    button: str,
    done: bool,
) -> Dict[str, Any]:
    return {
        "id": item_id,
        "label": label,
        "detail": detail,
        "to": to,
        "button": button,
        "status": "done" if done else "open",
    }


def _plex_done(secrets: Mapping[str, Any], settings: Any) -> bool:
    by_id = {s["id"]: s for s in secrets.get("services", [])}
    if by_id.get("plex", {}).get("state") == "connected":
        return True
    return bool(str(getattr(settings, "plex_url", "") or "").strip() and str(getattr(settings, "plex_token", "") or "").strip())


def _curator_done(db: Any, settings: Any, secrets: Mapping[str, Any]) -> bool:
    persona = db.get_persona()
    name = str(persona["curator_name"] or "").strip() if persona else ""
    if name:
        return True
    by_id = {s["id"]: s for s in secrets.get("services", [])}
    if by_id.get("llm", {}).get("state") == "connected":
        return True
    provider = str(getattr(settings, "llm_provider", "") or "").strip().lower()
    return bool(str(getattr(settings, "llm_api_key", "") or "").strip() or provider == "ollama")


def _household_done(db: Any, settings: Any) -> bool:
    if not bool(getattr(getattr(settings, "features", None), "multi_user_enabled", False)):
        return False
    try:
        if len(db.list_users(limit=2)) > 1:
            return True
        return bool(db.list_invites(limit=1))
    except Exception:  # noqa: BLE001
        return False


def _owner_code_done(db: Any, settings: Any, user: Any) -> bool:
    from projectionist.web.owner_code import status as owner_code_status

    if user is None:
        return False
    info = owner_code_status(db, settings, user)
    if not info.get("available"):
        return True
    return bool(info.get("set_up"))


def _backup_done(backup: Mapping[str, Any]) -> bool:
    if backup.get("latest_at") is None:
        return False
    age = backup.get("age_days")
    if age is None:
        return True
    try:
        return int(age) < BACKUP_STALE_DAYS
    except (TypeError, ValueError):
        return True


def _preroll_done(settings: Any) -> bool:
    from projectionist.theater.preroll import preroll_folder_status

    play = getattr(getattr(settings, "preroll", None), "play", None)
    clips = str(getattr(play, "clips", "") or "") if play is not None else ""
    status = preroll_folder_status(clips=clips)
    return int(status.get("files_readable") or 0) > 0


def _remote_done(db: Any, settings: Any, user: Any) -> bool:
    domain = str(getattr(settings, "household_domain", "") or "").strip()
    public = str(getattr(getattr(settings, "network", None), "public_base_url", "") or "").strip()
    trusted = bool(getattr(getattr(settings, "features", None), "trust_proxy_headers", False))
    if domain or public or trusted:
        return True
    user_id = str(getattr(user, "id", "") or "").strip()
    return bool(user_id) and user_id in _read_ids(db)


def _antenna_done(settings: Any) -> bool:
    return bool(getattr(getattr(settings, "features", None), "live_ota_enabled", False))


def build_finish_setup_items(
    db: Any,
    settings: Any,
    secrets: Mapping[str, Any],
    *,
    user: Any = None,
    data_dir: Any = None,
    scheduler: Any = None,
) -> List[Dict[str, Any]]:
    backup = backup_health(data_dir, scheduler, settings=settings)
    mail_on = bool(getattr(getattr(settings, "mail", None), "enabled", False))
    items = [
        _item(
            "plex",
            label="Plex",
            detail="Projectionist reads your library and plays through Plex.",
            to="/admin/system/connections",
            button="Connect Plex",
            done=_plex_done(secrets, settings),
        ),
        _item(
            "curator",
            label="Your curator",
            detail="Name the curator, or add an AI key. Browse and Play work without one.",
            to="/admin/system/connections",
            button="Name the curator",
            done=_curator_done(db, settings, secrets),
        ),
        _item(
            "household",
            label="Household",
            detail="Invite someone so they get their own picks and history.",
            to="/admin/people/invites",
            button="Invite someone",
            done=_household_done(db, settings),
        ),
        _item(
            "owner_code",
            label="Owner code",
            detail="A code from an authenticator app, for sign-in and letting a browser or TV in.",
            to="/settings/devices?owner-code=1",
            button="Set up the code",
            done=_owner_code_done(db, settings, user),
        ),
        _item(
            "backup",
            label="Backups",
            detail="A recent household copy of settings and the library database.",
            to="/admin/system/health#health-backups",
            button="Open backups",
            done=_backup_done(backup),
        ),
        _item(
            "mail",
            label="Letters by email",
            detail="Lets the weekly letter and invites reach people by email.",
            to="/admin/letters/email",
            button="Turn on mail",
            done=mail_on,
        ),
        _item(
            "preroll",
            label="Before the film",
            detail="A folder of clips to play before a film starts.",
            to="/admin/watching/before-the-film",
            button="Choose clips",
            done=_preroll_done(settings),
        ),
        _item(
            "remote",
            label="Watching from outside the home",
            detail="The safe remote-access guide: a tunnel or a private network, not a raw public port.",
            to="/admin/system/network",
            button="Open the guide",
            done=_remote_done(db, settings, user),
        ),
        _item(
            "antenna",
            label="Antenna",
            detail="Live channels from a tuner on this server.",
            to="/admin/live/antenna",
            button="Set up antenna",
            done=_antenna_done(settings),
        ),
    ]
    return items


def build_finish_setup(
    db: Any,
    settings: Any,
    secrets: Mapping[str, Any],
    *,
    user: Any = None,
    data_dir: Any = None,
    scheduler: Any = None,
) -> Dict[str, Any]:
    items = build_finish_setup_items(
        db, settings, secrets, user=user, data_dir=data_dir, scheduler=scheduler
    )
    done = sum(1 for item in items if item["status"] == "done")
    fingerprint = open_fingerprint(items)
    user_id = str(getattr(user, "id", "") or "").strip()
    hidden_for = _hide_map(db).get(user_id, "") if user_id else ""
    hidden = bool(hidden_for) and hidden_for == fingerprint and fingerprint != "done"
    return {
        "items": items,
        "done": done,
        "total": len(items),
        "hidden": hidden,
        "complete": fingerprint == "done",
        "fingerprint": fingerprint,
    }


def hide_finish_setup(db: Any, user: Any, payload: Mapping[str, Any]) -> Dict[str, Any]:
    user_id = str(getattr(user, "id", "") or "").strip()
    if not user_id:
        raise ValueError("Sign in as the owner first.")
    fingerprint = str(payload.get("fingerprint") or "").strip()
    mapping = _hide_map(db)
    if fingerprint and fingerprint != "done":
        mapping[user_id] = fingerprint
    else:
        mapping.pop(user_id, None)
    _save_hide_map(db, mapping)
    return {"hidden": bool(mapping.get(user_id)), "fingerprint": mapping.get(user_id, "")}


def mark_remote_guide_read(db: Any, user: Any) -> Dict[str, Any]:
    user_id = str(getattr(user, "id", "") or "").strip()
    if not user_id:
        raise ValueError("Sign in as the owner first.")
    ids = _read_ids(db)
    ids.add(user_id)
    _save_read_ids(db, ids)
    return {"read": True}
