"""First-run owner setup state machine (11h, design/specs/auth.md §4).

Tracks the post-owner onboarding flow:
  plex -> libraries -> invite -> done

Already-configured households (onboarding_complete set, or Plex plus libraries /
synced items already present) always report completed with no setup reminder so
existing installs are never trapped in a wizard.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from projectionist import security_audit as sa
from projectionist.config_store import Settings, save_settings
from projectionist.library.db import Database
from projectionist.web.setup import (
    _integration_certified,
    build_wizard_status,
    invalidate_certifications_on_settings_change,
    sync_settings_to_db,
    wizard_functionally_complete,
)

FIRST_RUN_CONFIG_KEY = "first_run_setup_state"
STEP_ORDER = ("plex", "libraries", "invite", "done")
VALID_STEPS = frozenset(STEP_ORDER)
OPTIONAL_STEPS = frozenset({"libraries", "invite"})
VALID_LIBRARY_ROLES = frozenset({"movies", "tv", "kids", "other"})

_ROLE_ALIASES = {
    "movie": "movies",
    "movies": "movies",
    "film": "movies",
    "films": "movies",
    "tv": "tv",
    "show": "tv",
    "shows": "tv",
    "series": "tv",
    "kid": "kids",
    "kids": "kids",
    "youth": "kids",
    "other": "other",
}


def normalize_library_role(raw: Any) -> str:
    cleaned = str(raw or "").strip().lower()
    return _ROLE_ALIASES.get(cleaned, "other")


def _clean_selected_libraries(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    cleaned: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        title = str(entry.get("title") or "").strip()
        if not title:
            continue
        key = str(entry.get("key") or title).strip()
        dedupe = key.lower()
        if dedupe in seen:
            continue
        seen.add(dedupe)
        role = normalize_library_role(entry.get("role"))
        youth_safe = bool(entry.get("youth_safe")) or role == "kids"
        item_count = entry.get("item_count")
        count_val = int(item_count) if isinstance(item_count, int) and item_count >= 0 else None
        path = str(entry.get("path") or "").strip()
        row: Dict[str, Any] = {
            "key": key,
            "title": title,
            "role": role,
            "youth_safe": youth_safe,
        }
        if count_val is not None:
            row["item_count"] = count_val
        if path:
            row["path"] = path
        cleaned.append(row)
    return cleaned


def load_first_run_state(db: Database) -> Dict[str, Any]:
    raw = db.get_config(FIRST_RUN_CONFIG_KEY)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}


def save_first_run_state(db: Database, state: Mapping[str, Any]) -> None:
    db.set_config(FIRST_RUN_CONFIG_KEY, json.dumps(dict(state), sort_keys=True))


def _has_synced_library_items(db: Database) -> bool:
    try:
        with db.connect() as conn:
            row = conn.execute("SELECT 1 FROM library_items LIMIT 1").fetchone()
            return row is not None
    except Exception:  # noqa: BLE001
        return False


def _household_counts(db: Database) -> tuple[int, int]:
    member_count = 1
    invite_count = 0
    try:
        with db.connect() as conn:
            u_row = conn.execute("SELECT COUNT(*) FROM users").fetchone()
            if u_row is not None and int(u_row[0]) > 0:
                member_count = int(u_row[0])
            i_row = conn.execute(
                "SELECT COUNT(*) FROM invites WHERE revoked_at IS NULL"
            ).fetchone()
            if i_row is not None:
                invite_count = int(i_row[0])
    except Exception:  # noqa: BLE001
        pass
    return member_count, invite_count


def _ordered_skipped(values: Sequence[Any]) -> List[str]:
    present = {str(v).strip().lower() for v in values if str(v).strip().lower() in OPTIONAL_STEPS}
    return [step for step in STEP_ORDER if step in present]


def build_first_run_setup_state(settings: Settings, db: Database) -> Dict[str, Any]:
    """Compute the owner's first-run setup state without exposing any secrets."""
    stored = load_first_run_state(db)

    plex_url = str(settings.plex_url or "").strip()
    plex_connected = bool(plex_url and str(settings.plex_token or "").strip())
    plex_verified = _integration_certified(db, "plex")

    movie_section = str(settings.plex_movie_section or "").strip()
    tv_section = str(settings.plex_tv_section or "").strip()
    kids_section = str(stored.get("kids_section") or "").strip()
    selected_libraries = _clean_selected_libraries(stored.get("selected_libraries"))
    if not selected_libraries and (movie_section or tv_section):
        if movie_section:
            selected_libraries.append(
                {"key": movie_section, "title": movie_section, "role": "movies", "youth_safe": False}
            )
        if tv_section and tv_section != movie_section:
            selected_libraries.append(
                {"key": tv_section, "title": tv_section, "role": "tv", "youth_safe": False}
            )

    libraries_configured = bool(movie_section or tv_section or selected_libraries)
    has_library_items = _has_synced_library_items(db)
    member_count, invite_count = _household_counts(db)
    invite_done = bool(stored.get("invite_reviewed") or member_count > 1 or invite_count > 0)

    llm_provider = str(settings.llm_provider or "").strip()
    llm_configured = bool(
        str(settings.llm_api_key or "").strip() or llm_provider.lower() == "ollama"
    )
    persona = db.get_persona()
    curator_name = str(persona["curator_name"] or "").strip() if persona else ""

    tmdb_configured = bool(str(settings.tmdb_api_key or "").strip())
    radarr_configured = bool(
        str(settings.radarr_url or "").strip() and str(settings.radarr_api_key or "").strip()
    )
    sonarr_configured = bool(
        str(settings.sonarr_url or "").strip() and str(settings.sonarr_api_key or "").strip()
    )

    already_configured = bool(
        settings.onboarding_complete
        or (plex_connected and (libraries_configured or has_library_items))
        or wizard_functionally_complete(build_wizard_status(settings, db)["steps"])
    )

    raw_skipped = _ordered_skipped(stored.get("skipped") or [])
    skipped: List[str] = []
    for item in raw_skipped:
        if item == "libraries" and libraries_configured:
            continue
        if item == "invite" and (member_count > 1 or invite_count > 0):
            continue
        skipped.append(item)

    completed = bool(already_configured or stored.get("completed"))

    if completed:
        current_step = "done"
    elif not plex_connected:
        current_step = "plex"
    elif not libraries_configured and "libraries" not in skipped:
        current_step = "libraries"
    elif not invite_done and "invite" not in skipped:
        current_step = "invite"
    else:
        current_step = "done"

    dismissed = bool(stored.get("dismissed", False))
    reminder = (not dismissed) and ((not completed) or bool(skipped))

    return {
        "step": current_step,
        "skipped": skipped,
        "completed": completed,
        "dismissed": dismissed,
        "reminder": reminder,
        "already_configured": already_configured,
        "steps": {
            "plex": {
                "complete": plex_connected,
                "required": True,
                "skipped": False,
                "connected": plex_connected,
                "verified": plex_verified,
                "server_url": plex_url,
            },
            "libraries": {
                "complete": libraries_configured,
                "required": False,
                "skipped": "libraries" in skipped,
                "movie_section": movie_section,
                "tv_section": tv_section,
                "kids_section": kids_section,
                "selected": selected_libraries,
            },
            "curator": {
                "complete": bool(curator_name or llm_configured),
                "required": False,
                "skipped": False,
                "llm_configured": llm_configured,
                "llm_provider": llm_provider,
                "curator_name": curator_name,
            },
            "invite": {
                "complete": invite_done,
                "required": False,
                "skipped": "invite" in skipped,
                "member_count": member_count,
                "invite_count": invite_count,
            },
            "extras": {
                "tmdb_configured": tmdb_configured,
                "radarr_configured": radarr_configured,
                "sonarr_configured": sonarr_configured,
            },
        },
    }


def owner_setup_reminder(settings: Settings, db: Database, user: Any) -> bool:
    """True only for owners of genuinely unfinished installs or with un-dismissed skipped steps."""
    if user is None:
        return False
    if str(getattr(user, "role", "") or "").lower() != "owner":
        return False
    return bool(build_first_run_setup_state(settings, db)["reminder"])


def apply_first_run_setup_update(
    *,
    db: Database,
    settings: Settings,
    data_dir: Path,
    actor_id: Optional[str] = None,
    step: Optional[str] = None,
    skip: bool = False,
    complete: Optional[bool] = None,
    dismiss_reminder: Optional[bool] = None,
    plex_url: Optional[str] = None,
    plex_token: Optional[str] = None,
    movie_section: Optional[str] = None,
    tv_section: Optional[str] = None,
    kids_section: Optional[str] = None,
    selected_libraries: Optional[Sequence[Mapping[str, Any]]] = None,
    curator_name: Optional[str] = None,
    tmdb_api_key: Optional[str] = None,
    invite_reviewed: Optional[bool] = None,
) -> Dict[str, Any]:
    """Apply an owner first-run setup update and return the refreshed state."""
    cleaned_step: Optional[str] = None
    if step is not None and str(step).strip():
        cleaned_step = str(step).strip().lower()
        if cleaned_step not in VALID_STEPS:
            raise ValueError(f"Unknown setup step: {cleaned_step}")

    skip_target: Optional[str] = None
    if skip:
        target = cleaned_step or build_first_run_setup_state(settings, db)["step"]
        if target == "plex":
            raise ValueError("Connect Plex cannot be skipped.")
        if target not in OPTIONAL_STEPS:
            raise ValueError(f"Step '{target}' cannot be skipped.")
        skip_target = target

    stored = load_first_run_state(db)
    skipped_set = set(_ordered_skipped(stored.get("skipped") or []))
    settings_updates: Dict[str, Any] = {}

    if plex_url is not None:
        cleaned_url = plex_url.strip().rstrip("/")
        if cleaned_url and not cleaned_url.startswith(("http://", "https://")):
            raise ValueError("Plex server URL must start with http:// or https://.")
        if cleaned_url:
            settings_updates["plex_url"] = cleaned_url

    if plex_token is not None:
        cleaned_token = plex_token.strip()
        if cleaned_token:
            settings_updates["plex_token"] = cleaned_token

    if cleaned_step == "plex" and not skip:
        eff_url = str(settings_updates.get("plex_url", settings.plex_url) or "").strip()
        eff_token = str(settings_updates.get("plex_token", settings.plex_token) or "").strip()
        if not eff_url or not eff_token:
            raise ValueError("Plex server URL and token are required.")

    if selected_libraries is not None:
        cleaned_libs = _clean_selected_libraries(selected_libraries)
        stored["selected_libraries"] = cleaned_libs
        derived_movie = ""
        derived_tv = ""
        derived_kids = ""
        for entry in cleaned_libs:
            if entry["role"] == "movies" and not derived_movie:
                derived_movie = entry["title"]
            elif entry["role"] == "tv" and not derived_tv:
                derived_tv = entry["title"]
            elif (entry["role"] == "kids" or entry["youth_safe"]) and not derived_kids:
                derived_kids = entry["title"]
        if movie_section is None and derived_movie:
            settings_updates["plex_movie_section"] = derived_movie
        if tv_section is None and derived_tv:
            settings_updates["plex_tv_section"] = derived_tv
        if kids_section is None:
            stored["kids_section"] = derived_kids
        if cleaned_libs:
            skipped_set.discard("libraries")

    if movie_section is not None:
        cleaned_movie = movie_section.strip()
        settings_updates["plex_movie_section"] = cleaned_movie
        if cleaned_movie:
            skipped_set.discard("libraries")

    if tv_section is not None:
        cleaned_tv = tv_section.strip()
        settings_updates["plex_tv_section"] = cleaned_tv
        if cleaned_tv:
            skipped_set.discard("libraries")

    if kids_section is not None:
        stored["kids_section"] = kids_section.strip()

    if tmdb_api_key is not None:
        cleaned_tmdb = tmdb_api_key.strip()
        if cleaned_tmdb:
            settings_updates["tmdb_api_key"] = cleaned_tmdb

    if curator_name is not None:
        cleaned_curator = curator_name.strip()
        if cleaned_curator:
            db.upsert_persona(curator_name=cleaned_curator)

    if skip and skip_target in OPTIONAL_STEPS:
        skipped_set.add(skip_target)
        if dismiss_reminder is None:
            stored["dismissed"] = False

    if invite_reviewed is True or (cleaned_step == "invite" and not skip):
        stored["invite_reviewed"] = True
        skipped_set.discard("invite")

    finishing = bool(complete is True or (cleaned_step == "done" and not skip))
    if finishing:
        stored["completed"] = True
        eff_url = str(settings_updates.get("plex_url", settings.plex_url) or "").strip()
        eff_token = str(settings_updates.get("plex_token", settings.plex_token) or "").strip()
        if eff_url and eff_token and not settings.onboarding_complete:
            settings_updates["onboarding_complete"] = True
    elif complete is False:
        stored["completed"] = False

    if dismiss_reminder is not None:
        stored["dismissed"] = bool(dismiss_reminder)

    stored["skipped"] = _ordered_skipped(list(skipped_set))
    stored["updated_at"] = time.time()

    updated_settings = settings
    if settings_updates:
        before = Settings.load(data_dir / "settings.json")
        updated_settings = Settings.from_mapping({**asdict(settings), **settings_updates})
        invalidate_certifications_on_settings_change(db, before, updated_settings, settings_updates)
        save_settings(data_dir, updated_settings)
        sync_settings_to_db(db, updated_settings)
        changed = sa.changed_setting_names(asdict(settings), asdict(updated_settings))
        if changed:
            sa.audit(db, sa.SETTINGS_SAVE, actor_id=actor_id, fields=changed)

    save_first_run_state(db, stored)
    return build_first_run_setup_state(updated_settings, db)
