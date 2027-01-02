"""Setup wizard helpers."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from projectionist.agent.providers import get_chat_provider
from projectionist.config_store import (
    PATH_FIELDS,
    Settings,
    resolve_llm_base_url,
    resolve_llm_model,
    root_folder_paths_from_api,
    configured_arr_root_folder_mismatch,
    validate_arr_root_folder,
    validate_llm_settings,
)
from projectionist.connectors.fanart import FanartClient
from projectionist.connectors.plex import PlexClient
from projectionist.connectors.radarr import RadarrClient
from projectionist.connectors.seerr import SeerrClient
from projectionist.connectors.sonarr import SonarrClient
from projectionist.connectors.tautulli import TautulliClient
from projectionist.connectors.tmdb import TMDBClient
from projectionist.library.db import Database
from projectionist.secrets_crypto import decrypt_secret, is_encrypted_secret

CheckResult = Dict[str, Any]

SECRET_FIELDS = (
    "plex_token",
    "radarr_api_key",
    "sonarr_api_key",
    "tmdb_api_key",
    "tvdb_api_key",
    "fanart_api_key",
    "opensubtitles_api_key",
    "opensubtitles_password",
    "omdb_api_key",
    "tautulli_api_key",
    "llm_api_key",
    "webhook_secret",
    "mcp_api_key",
    "mcp_full_api_key",
)

# Owner-only reveal via POST /api/settings/secrets/reveal.
# MCP keys use rotate (one-time plaintext) instead of reveal-in-place.
# A saved OpenSubtitles account password is replaced, never shown again.
REVEALABLE_SECRET_FIELDS = frozenset(
    field
    for field in SECRET_FIELDS
    if field not in {"mcp_api_key", "mcp_full_api_key", "opensubtitles_password"}
) | frozenset({"seerr.api_key"})

# Masked or omitted in partial PUT payloads — preserve existing when incoming is empty.
PRESERVE_IF_EMPTY_FIELDS = (
    "plex_movie_section",
    "plex_tv_section",
)

CERTIFIED_SERVICES = (
    "llm",
    "plex",
    "radarr",
    "sonarr",
    "tmdb",
    "fanart",
    "opensubtitles",
    "tautulli",
    "seerr",
)

ONBOARDING_HINTS = [
    "Name me — I'll adapt my voice as we explore your library together.",
    "Verify LLM, Plex, Radarr, and Sonarr so I can read and act on your collection.",
    "Pick your movie and TV Plex libraries — I'll handle the rest automatically.",
]

PLEX_TYPE_ALIASES = {
    "movie": "movie",
    "movies": "movie",
    "show": "show",
    "shows": "show",
    "tv": "show",
}


def normalize_plex_type(raw_type: str) -> str:
    return PLEX_TYPE_ALIASES.get(str(raw_type or "").lower().strip(), str(raw_type or "").lower().strip())


def _integration_token_marker(token: str) -> str:
    cleaned = str(token or "").strip()
    if not cleaned:
        return ""
    return "***configured***"


_SERVICE_FIELDS = {
    "plex": ("plex_url", "plex_token"),
    "radarr": ("radarr_url", "radarr_api_key"),
    "sonarr": ("sonarr_url", "sonarr_api_key"),
    "tmdb": ("tmdb_api_key",),
    "fanart": ("fanart_api_key",),
    "opensubtitles": ("opensubtitles_api_key", "opensubtitles_username", "opensubtitles_password"),
    "tautulli": ("tautulli_url", "tautulli_api_key"),
    "llm": ("llm_provider", "llm_base_url", "llm_api_key", "llm_model"),
    "seerr": ("seerr_url", "seerr_api_key"),
    "tunarr": ("tunarr_url",),
}


def service_credential_stored(settings: Any, service_name: str) -> bool:
    """True when this service has the credential a Connected badge requires."""
    if settings is None:
        return False
    if service_name == "plex":
        return bool(str(settings.plex_url or "").strip() and str(settings.plex_token or "").strip())
    if service_name == "radarr":
        return bool(
            str(settings.radarr_url or "").strip() and str(settings.radarr_api_key or "").strip()
        )
    if service_name == "sonarr":
        return bool(
            str(settings.sonarr_url or "").strip() and str(settings.sonarr_api_key or "").strip()
        )
    if service_name == "tmdb":
        return bool(str(settings.tmdb_api_key or "").strip())
    if service_name == "fanart":
        return bool(str(settings.fanart_api_key or "").strip())
    if service_name == "opensubtitles":
        return bool(str(settings.opensubtitles_api_key or "").strip())
    if service_name == "tautulli":
        return bool(
            str(settings.tautulli_url or "").strip() and str(settings.tautulli_api_key or "").strip()
        )
    if service_name == "llm":
        if str(settings.llm_provider or "").strip().lower() == "ollama":
            return bool(str(settings.llm_base_url or "").strip() or str(settings.llm_model or "").strip())
        return bool(str(settings.llm_api_key or "").strip())
    if service_name == "seerr":
        return bool(str(settings.seerr.url or "").strip() and str(settings.seerr.api_key or "").strip())
    if service_name == "tunarr":
        return bool(str(getattr(settings.tunarr, "url", "") or "").strip())
    return False


def persist_tested_fields(data_dir: Path, service_name: str, incoming: Mapping[str, Any]) -> None:
    """Save the fields the owner just tested. A blank field keeps the stored secret."""
    from projectionist.config_store import Settings

    fields = _SERVICE_FIELDS.get(service_name)
    if not fields:
        return
    path = Path(data_dir) / "settings.json"
    settings = Settings.load(path) if path.exists() else Settings()
    changed = False
    if service_name == "seerr":
        url = str(incoming.get("seerr_url") or "").strip()
        key = str(incoming.get("seerr_api_key") or "").strip()
        if url and settings.seerr.url != url:
            settings.seerr.url = url
            changed = True
        if key and settings.seerr.api_key != key:
            settings.seerr.api_key = key
            changed = True
    elif service_name == "tunarr":
        url = str(incoming.get("tunarr_url") or "").strip()
        if url and settings.tunarr.url != url:
            settings.tunarr.url = url
            changed = True
    else:
        for field in fields:
            value = str(incoming.get(field) or "").strip()
            if not value or getattr(settings, field) == value:
                continue
            setattr(settings, field, value)
            changed = True
    if changed:
        settings.save(path)


def complete_service_test(
    db: Database,
    data_dir: Path,
    service_name: str,
    incoming: Mapping[str, Any],
    *,
    base_url: str = "",
    api_token: str = "",
    ok: bool,
) -> None:
    """Record the test. A pass saves fields and requires a stored credential."""
    from projectionist.config_store import load_merged_settings

    if ok:
        persist_tested_fields(data_dir, service_name, incoming)
        ok = service_credential_stored(load_merged_settings(Path(data_dir)), service_name)
    record_service_integration(
        db,
        service_name,
        base_url=base_url,
        api_token=api_token,
        ok=ok,
    )


def record_service_integration(
    db: Database,
    service_name: str,
    *,
    base_url: str = "",
    api_token: str = "",
    ok: bool,
) -> None:
    db.upsert_service_integration(
        service_name,
        base_url=base_url.strip().rstrip("/"),
        credential_marker=_integration_token_marker(api_token),
        connection_status="verified" if ok else "failed",
        last_tested_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        certified=1 if ok else 0,
    )


def test_plex(plex_url: str, plex_token: str) -> CheckResult:
    if not plex_url or not plex_token:
        return {"ok": False, "message": "Plex URL and token are required.", "sections": []}
    try:
        client = PlexClient(plex_url.strip().rstrip("/"), plex_token.strip())
        sections = [
            {
                "key": s.key,
                "title": s.title,
                "type": normalize_plex_type(s.type),
            }
            for s in client.list_sections()
        ]
        return {
            "ok": True,
            "message": f"Connected — {len(sections)} libraries found.",
            "sections": sections,
        }
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error), "sections": []}


def test_radarr(
    radarr_url: str,
    radarr_api_key: str,
    *,
    configured_root_folder: str = "",
) -> CheckResult:
    if not radarr_url or not radarr_api_key:
        return {"ok": False, "message": "Radarr URL and API key are required."}
    try:
        client = RadarrClient(radarr_url.strip().rstrip("/"), radarr_api_key.strip())
        status = client.system_status()
        movies = client.movies()
        root_folders = root_folder_paths_from_api(client.root_folders())
        version = status.get("version", "unknown")
        count = len(movies)
        message = f"Connected — Radarr v{version} | {count:,} Movies Found"
        if root_folders:
            message = f"{message} | Root folders: {', '.join(root_folders)}"
        result: CheckResult = {
            "ok": True,
            "message": message,
            "version": version,
            "movie_count": count,
            "root_folders": root_folders,
        }
        configured = str(configured_root_folder or "").strip()
        if configured:
            mismatch = configured_arr_root_folder_mismatch("Radarr", configured, client.root_folders())
            if mismatch:
                result["root_folder_warning"] = mismatch
                if len(root_folders) == 1:
                    result["suggested_root_folder"] = root_folders[0]
                    result["message"] = (
                        f"{message} | Configured root folder mismatch — "
                        f"set radarr_root_folder to {root_folders[0]}"
                    )
                else:
                    result["message"] = f"{message} | {mismatch}"
        return result
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def test_sonarr(
    sonarr_url: str,
    sonarr_api_key: str,
    *,
    configured_root_folder: str = "",
) -> CheckResult:
    if not sonarr_url or not sonarr_api_key:
        return {"ok": False, "message": "Sonarr URL and API key are required."}
    try:
        client = SonarrClient(sonarr_url.strip().rstrip("/"), sonarr_api_key.strip())
        status = client.system_status()
        series = client.series_list()
        root_folders = root_folder_paths_from_api(client.root_folders())
        version = status.get("version", "unknown")
        count = len(series)
        message = f"Connected — Sonarr v{version} | {count:,} Series Found"
        if root_folders:
            message = f"{message} | Root folders: {', '.join(root_folders)}"
        result: CheckResult = {
            "ok": True,
            "message": message,
            "version": version,
            "series_count": count,
            "root_folders": root_folders,
        }
        configured = str(configured_root_folder or "").strip()
        if configured:
            mismatch = configured_arr_root_folder_mismatch("Sonarr", configured, client.root_folders())
            if mismatch:
                result["root_folder_warning"] = mismatch
                if len(root_folders) == 1:
                    result["suggested_root_folder"] = root_folders[0]
                    result["message"] = (
                        f"{message} | Configured root folder mismatch — "
                        f"set sonarr_root_folder to {root_folders[0]}"
                    )
                else:
                    result["message"] = f"{message} | {mismatch}"
        return result
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def test_tmdb(api_key: str) -> CheckResult:
    if not api_key:
        return {"ok": False, "message": "TMDB API key is required."}
    try:
        TMDBClient(api_key.strip()).genre_list_movies()
        return {"ok": True, "message": "TMDB connected."}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def test_fanart(api_key: str) -> CheckResult:
    if not api_key:
        return {"ok": False, "message": "Fanart API key is required."}
    try:
        FanartClient(api_key.strip()).movie(550)
        return {"ok": True, "message": "Fanart.tv connected."}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def test_opensubtitles(api_key: str, username: str = "", password: str = "") -> CheckResult:
    """Key only: a search. With an account: a forced fresh sign-in. Never echoes secrets."""
    if not api_key:
        return {"ok": False, "message": "OpenSubtitles API key is required."}
    from projectionist.library.subtitle_cache import (
        OpenSubtitlesAuthError,
        OpenSubtitlesClient,
    )

    user = str(username or "").strip()
    client = OpenSubtitlesClient(
        api_key.strip(), username=user, password=str(password or ""), timeout=10
    )
    if not user:
        try:
            client.search({"imdb_id": 133093, "languages": "en"})
            return {
                "ok": True,
                "message": "OpenSubtitles connected (API key only, anonymous download allowance).",
            }
        except Exception as error:  # noqa: BLE001
            return {"ok": False, "message": str(error)}
    if not str(password or ""):
        return {"ok": False, "message": "Enter the OpenSubtitles account password to sign in."}
    try:
        session = client._session(force=True)
    except OpenSubtitlesAuthError as error:
        return {"ok": False, "message": str(error)}
    except Exception:  # noqa: BLE001
        return {"ok": False, "message": "OpenSubtitles sign-in failed."}
    if not session:
        return {"ok": False, "message": "OpenSubtitles sign-in failed."}
    allowed = session.get("allowed")
    if allowed is None:
        return {"ok": True, "message": f"Signed in as {user}."}
    if session.get("vip"):
        return {"ok": True, "message": f"Signed in as {user} — VIP, {allowed} downloads a day."}
    return {"ok": True, "message": f"Signed in as {user} — {allowed} downloads a day."}


_OS_KEY_SOURCES = {
    "form": "Using the key typed above (not saved yet).",
    "env": "Using the key from the host environment "
    "(PROJECTIONIST_OPENSUBTITLES_API_KEY or OPENSUBTITLES_API_KEY).",
    "file": "Using the key saved in Connections.",
}
_OS_SOURCE_WORDS = {"form": "typed above", "env": "host environment", "file": "saved"}


def opensubtitles_diagnostics(
    *,
    api_key: str,
    key_source: str,
    username: str = "",
    username_source: str = "",
    password: str = "",
    password_source: str = "",
    saved_key_shadowed: bool = False,
) -> Dict[str, Any]:
    """Each OpenSubtitles step on its own line, for the owner. Never echoes a secret.

    Steps: which key, a key-only search, the username, the password, a fresh
    sign-in, and the account's allowance. Stops at the first failure.
    """
    from projectionist.library.subtitle_cache import (
        OpenSubtitlesAuthError,
        OpenSubtitlesClient,
        _http_status,
        opensubtitles_error_message,
    )

    steps: List[Dict[str, str]] = []

    def add(step: str, status: str, detail: str) -> None:
        steps.append({"step": step, "status": status, "detail": detail})

    def done() -> Dict[str, Any]:
        return {"ok": not any(row["status"] == "fail" for row in steps), "steps": steps}

    key = str(api_key or "").strip()
    if not key:
        add(
            "API key",
            "fail",
            "No key. Add one above, or set PROJECTIONIST_OPENSUBTITLES_API_KEY on the host.",
        )
        return done()
    detail = _OS_KEY_SOURCES.get(key_source, "Using the configured key.")
    if saved_key_shadowed:
        detail += " A different key is saved in Connections; it is not used while the environment key is set."
    add("API key", "ok", detail)

    try:
        OpenSubtitlesClient(key, timeout=10).search({"imdb_id": 133093, "languages": "en"})
        add("Key check", "ok", "A key-only search answered.")
    except Exception as error:  # noqa: BLE001
        status = _http_status(error)
        said = opensubtitles_error_message(error)
        add(
            "Key check",
            "fail",
            f"The search failed (HTTP {status})" + (f": {said}" if said else ".")
            if status
            else "OpenSubtitles did not answer.",
        )
        return done()

    user = str(username or "").strip()
    if not user:
        add("Account", "skip", "No username: downloads use the key's anonymous allowance.")
        return done()
    where = _OS_SOURCE_WORDS.get(username_source, "configured")
    if "@" in user:
        add(
            "Username",
            "warn",
            f"“{user}” ({where}) looks like an email address. OpenSubtitles signs in "
            "with the username shown on your profile.",
        )
    else:
        add("Username", "ok", f"{user} ({where}).")
    secret = str(password or "")
    if not secret:
        add("Password", "fail", "No password. Enter it above.")
        return done()
    note = f"Set ({_OS_SOURCE_WORDS.get(password_source, 'configured')})."
    if secret != secret.strip():
        add("Password", "warn", note + " It starts or ends with a space; check that is intended.")
    else:
        add("Password", "ok", note)

    account = OpenSubtitlesClient(key, username=user, password=secret, timeout=10)
    try:
        session = account._session(force=True)
    except OpenSubtitlesAuthError as error:
        add("Sign-in", "fail", str(error))
        return done()
    except Exception:  # noqa: BLE001
        add("Sign-in", "fail", "OpenSubtitles did not answer the sign-in.")
        return done()
    if not session:
        add("Sign-in", "fail", "OpenSubtitles sign-in returned no session.")
        return done()
    add(
        "Sign-in",
        "ok",
        f"Signed in as {user}. VIP: {'yes' if session.get('vip') else 'no'}. "
        f"API server: {session.get('base_url') or 'api.opensubtitles.com'}.",
    )

    try:
        info = account.user_info()
    except Exception as error:  # noqa: BLE001
        said = opensubtitles_error_message(error)
        add("Allowance", "warn", "Could not read the allowance" + (f": {said}" if said else "."))
        return done()
    remaining = info.get("remaining_downloads")
    allowed = info.get("allowed_downloads", session.get("allowed"))
    if remaining is not None and allowed is not None:
        add("Allowance", "ok", f"{remaining} of {allowed} downloads left today.")
    elif allowed is not None:
        add("Allowance", "ok", f"{allowed} downloads a day.")
    else:
        add("Allowance", "warn", "OpenSubtitles did not report an allowance.")
    if not session.get("vip"):
        add(
            "Sign-in or key?",
            "warn",
            "This account is not VIP, and while it is signed in every download counts "
            "against its allowance above. If your API key has a paid API package "
            "(Light or higher), that quota applies to downloads without sign-in: clear the "
            "username and password so downloads use the key.",
        )
    return done()


def test_tautulli(url: str, api_key: str) -> CheckResult:
    if not url or not api_key:
        return {"ok": False, "message": "Tautulli URL and API key are required."}
    try:
        libraries = TautulliClient(url.strip().rstrip("/"), api_key.strip()).get_libraries()
        return {"ok": True, "message": f"Tautulli connected — {len(libraries)} libraries."}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def test_seerr(url: str, api_key: str) -> CheckResult:
    if not url or not api_key:
        return {"ok": False, "message": "Seerr URL and API key are required."}
    try:
        client = SeerrClient(url.strip().rstrip("/"), api_key.strip())
        user = client.get_user()
        display = str(user.get("displayName") or user.get("email") or "service account")
        pending = client.list_requests(take=1, filter="pending")
        pending_count = int((pending.get("pageInfo") or {}).get("results") or 0)
        return {
            "ok": True,
            "message": f"Connected — signed in as {display} | {pending_count} pending requests",
            "user_id": user.get("id"),
            "pending_requests": pending_count,
        }
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def test_tunarr(url: str) -> CheckResult:
    """Live no longer has a broadcast-engine connection test."""
    del url
    from projectionist.live_channels.native_schedule import schedule_has_channels

    count = 0
    try:
        from projectionist.config_store import load_merged_settings
        import os
        from pathlib import Path

        settings = load_merged_settings(Path(os.environ.get("DATA_DIR", "/config")))
        doc_ready = schedule_has_channels(settings)
        count = 1 if doc_ready else 0
    except Exception:  # noqa: BLE001
        doc_ready = False
    return {
        "ok": True,
        "message": (
            "Live uses Projectionist's lineup."
            + (" Channels are saved." if doc_ready else " No lineup saved yet.")
        ),
        "channel_count": count,
    }


async def _ping_llm(settings: Settings) -> None:
    provider = get_chat_provider(settings)
    response = await provider.chat([{"role": "user", "content": "ping"}])
    if not response:
        raise RuntimeError("Empty response from LLM provider.")


def test_llm(
    llm_provider: str,
    llm_base_url: str,
    llm_api_key: str,
    llm_model: str,
) -> CheckResult:
    provider = (llm_provider or "openai").lower().strip()
    model = resolve_llm_model(provider, llm_model)
    if not model:
        return {"ok": False, "message": "LLM model identifier is required."}
    if provider != "ollama" and not str(llm_api_key or "").strip():
        return {"ok": False, "message": "LLM API key is required for this provider."}
    resolved_base = resolve_llm_base_url(provider, llm_base_url)
    if provider == "custom_openai_compatible" and not resolved_base:
        return {"ok": False, "message": "Base URL is required for custom OpenAI-compatible providers."}
    settings = Settings(
        llm_provider=provider,
        llm_base_url=resolved_base,
        llm_api_key=str(llm_api_key or "").strip(),
        llm_model=model,
    )
    config_error = validate_llm_settings(settings)
    if config_error:
        return {"ok": False, "message": config_error}
    try:
        asyncio.run(_ping_llm(settings))
        return {
            "ok": True,
            "message": f"LLM connected — {provider} / {model}",
            "hint": ONBOARDING_HINTS[0],
            "hints": ONBOARDING_HINTS,
        }
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "message": str(error)}


def _integration_certified(db: Database, service_name: str) -> bool:
    row = db.get_service_integration(service_name)
    if not row:
        return False
    keys = row.keys()
    if "certified" in keys:
        return bool(row["certified"])
    return str(row["connection_status"]) == "verified"


def _saved_secret_value(raw: Mapping[str, Any], service_name: str) -> Any:
    if service_name == "seerr":
        seerr = raw.get("seerr")
        return seerr.get("api_key") if isinstance(seerr, Mapping) else None
    field = "plex_token" if service_name == "plex" else f"{service_name}_api_key"
    return raw.get(field)


def unreadable_secret_services(data_dir: Optional[Path]) -> set[str]:
    """Services whose saved secret is ciphertext that no longer decrypts.

    Decrypt failures (swapped key, MAC mismatch) load as an empty string, which is
    indistinguishable from "never saved" once settings are merged.
    """
    if data_dir is None:
        return set()
    path = Path(data_dir) / "settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(raw, Mapping):
        return set()
    unreadable: set[str] = set()
    for service_name in CERTIFIED_SERVICES:
        value = _saved_secret_value(raw, service_name)
        if isinstance(value, str) and is_encrypted_secret(value):
            if not decrypt_secret(value, data_dir=Path(data_dir)).strip():
                unreadable.add(service_name)
    return unreadable


SECRET_UNREADABLE_MESSAGE = "The saved key can't be read. Re-enter it and press Test."


def build_certifications_status(db: Database, data_dir: Optional[Path] = None) -> Dict[str, Any]:
    services: Dict[str, Any] = {}
    unreadable = unreadable_secret_services(data_dir)
    for service_name in CERTIFIED_SERVICES:
        row = db.get_service_integration(service_name)
        if row:
            certified = _integration_certified(db, service_name)
            status = str(row["connection_status"] or "unverified")
            message = ""
            if certified and service_name in unreadable:
                certified = False
                status = "needs_key"
                message = SECRET_UNREADABLE_MESSAGE
            elif certified and data_dir is not None:
                try:
                    from projectionist.config_store import load_merged_settings

                    stored = load_merged_settings(Path(data_dir))
                except Exception:  # noqa: BLE001
                    stored = None
                if stored is not None and not service_credential_stored(stored, service_name):
                    certified = False
                    status = "needs_key"
                    message = ""
            services[service_name] = {
                "certified": certified,
                "connection_status": status,
                "message": message,
                "last_tested_at": row["last_tested_at"],
            }
        else:
            services[service_name] = {
                "certified": False,
                "connection_status": "unverified",
                "message": "",
                "last_tested_at": None,
            }
    return {"services": services}


def _incoming_secret_changed(
    incoming: Mapping[str, Any],
    field: str,
    before_value: str,
) -> bool:
    incoming_value = str(incoming.get(field) or "").strip()
    if not incoming_value:
        return False
    return incoming_value != str(before_value or "").strip()


def _incoming_seerr_secret_changed(incoming: Mapping[str, Any], before_value: str) -> bool:
    seerr = incoming.get("seerr")
    if not isinstance(seerr, Mapping):
        return _incoming_secret_changed(incoming, "seerr_api_key", before_value)
    incoming_value = str(seerr.get("api_key") or "").strip()
    if not incoming_value:
        return False
    return incoming_value != str(before_value or "").strip()


def invalidate_certifications_on_settings_change(
    db: Database,
    before: Settings,
    after: Settings,
    incoming: Mapping[str, Any],
) -> None:
    checks = {
        "llm": (
            before.llm_base_url != after.llm_base_url
            or before.llm_provider != after.llm_provider
            or before.llm_model != after.llm_model
            or _incoming_secret_changed(incoming, "llm_api_key", before.llm_api_key)
        ),
        "plex": (
            before.plex_url != after.plex_url
            or _incoming_secret_changed(incoming, "plex_token", before.plex_token)
        ),
        "radarr": (
            before.radarr_url != after.radarr_url
            or _incoming_secret_changed(incoming, "radarr_api_key", before.radarr_api_key)
        ),
        "sonarr": (
            before.sonarr_url != after.sonarr_url
            or _incoming_secret_changed(incoming, "sonarr_api_key", before.sonarr_api_key)
        ),
        "tmdb": (
            before.tmdb_api_key != after.tmdb_api_key
            or _incoming_secret_changed(incoming, "tmdb_api_key", before.tmdb_api_key)
        ),
        "fanart": (
            before.fanart_api_key != after.fanart_api_key
            or _incoming_secret_changed(incoming, "fanart_api_key", before.fanart_api_key)
        ),
        "opensubtitles": (
            before.opensubtitles_api_key != after.opensubtitles_api_key
            or _incoming_secret_changed(
                incoming, "opensubtitles_api_key", before.opensubtitles_api_key
            )
            or before.opensubtitles_username != after.opensubtitles_username
            or _incoming_secret_changed(
                incoming, "opensubtitles_password", before.opensubtitles_password
            )
        ),
        "tautulli": (
            before.tautulli_url != after.tautulli_url
            or _incoming_secret_changed(incoming, "tautulli_api_key", before.tautulli_api_key)
        ),
        "seerr": (
            before.seerr.url != after.seerr.url
            or _incoming_seerr_secret_changed(incoming, before.seerr.api_key)
            or before.features.seerr_enabled != after.features.seerr_enabled
        ),
        "tunarr": (
            before.tunarr.url != after.tunarr.url
            or before.features.live_channels_enabled != after.features.live_channels_enabled
        ),
    }
    for service_name, changed in checks.items():
        if changed:
            db.invalidate_service_certification(service_name)


def wizard_functionally_complete(steps: Mapping[str, Any]) -> bool:
    return bool(
        steps.get("identity_seed", {}).get("complete")
        and steps.get("infrastructure", {}).get("complete")
        and steps.get("dropdown_mapping", {}).get("complete")
    )


def build_wizard_status(settings: Settings, db: Database) -> Dict[str, Any]:
    llm_verified = _integration_certified(db, "llm")
    plex_verified = _integration_certified(db, "plex")
    sections_set = bool(settings.plex_movie_section and settings.plex_tv_section)
    radarr_verified = _integration_certified(db, "radarr")
    sonarr_verified = _integration_certified(db, "sonarr")
    persona = db.get_persona()
    identity_complete = bool(persona and str(persona["curator_name"] or "").strip())

    # Plex is the only required connection to finish first-run (UX-009,
    # UX-013). LLM, Radarr, and Sonarr are optional integrations — the owner
    # can verify and connect them later from Admin without being blocked at
    # setup. A Plex-only household (watch, browse, rate) is a fully
    # supported shape, not a degraded one.
    infrastructure_complete = plex_verified
    mapping_complete = plex_verified and sections_set

    steps = {
        "identity_seed": {
            "complete": identity_complete,
            "curator_name_set": identity_complete,
        },
        "infrastructure": {
            "complete": infrastructure_complete,
            "llm_verified": llm_verified,
            "plex_verified": plex_verified,
            "radarr_verified": radarr_verified,
            "sonarr_verified": sonarr_verified,
        },
        "dropdown_mapping": {
            "complete": mapping_complete,
            "plex_verified": plex_verified,
            "sections_set": sections_set,
        },
    }

    if settings.onboarding_complete:
        current_step = -1
    elif not identity_complete:
        current_step = 0
    elif not infrastructure_complete:
        current_step = 1
    elif not mapping_complete:
        current_step = 2
    else:
        current_step = 2

    return {
        "current_step": current_step,
        "steps": steps,
        "onboarding_complete": settings.onboarding_complete or wizard_functionally_complete(steps),
        "certifications": build_certifications_status(db)["services"],
    }


def build_setup_status(settings: Settings, db: Database | None = None) -> Dict[str, Any]:
    plex_ok = bool(settings.plex_url and settings.plex_token)
    radarr_ok = bool(settings.radarr_url and settings.radarr_api_key)
    sonarr_ok = bool(settings.sonarr_url and settings.sonarr_api_key)
    tmdb_ok = bool(settings.active_tmdb_key)
    llm_ok = bool(settings.llm_api_key or settings.llm_provider == "ollama")

    onboarding_complete = settings.onboarding_complete
    if not onboarding_complete and db is not None:
        onboarding_complete = wizard_functionally_complete(
            build_wizard_status(settings, db)["steps"]
        )

    return {
        "onboarding_complete": onboarding_complete,
        "ready_to_curate": plex_ok,
        "checks": {
            "plex": {"ok": plex_ok, "message": "Configured" if plex_ok else "Plex required."},
            "radarr": {"ok": radarr_ok, "message": "Configured" if radarr_ok else "Optional for movie adds."},
            "sonarr": {"ok": sonarr_ok, "message": "Configured" if sonarr_ok else "Optional for TV adds."},
            "tmdb": {"ok": tmdb_ok, "message": "Configured" if tmdb_ok else "Optional. Pictures for titles you don't own."},
            "llm": {"ok": llm_ok, "message": "Configured" if llm_ok else "LLM API key or Ollama required."},
        },
    }


def preserve_require_totp(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep the household sign-in-code setting when a save does not mention it.

    ``owner_code_mode`` is never taken from here: only its own route changes it,
    and that asks for the owner's code.
    """
    merged["auth"] = {
        **(merged.get("auth") or {}),
        "owner_code_mode": getattr(getattr(existing, "auth", None), "owner_code_mode", "off"),
    }
    auth_payload = getattr(payload, "auth", None)
    fields_set = getattr(auth_payload, "model_fields_set", set()) or set()
    auth = dict(merged.get("auth") or {})
    if "require_totp" not in fields_set:
        auth["require_totp"] = bool(getattr(getattr(existing, "auth", None), "require_totp", False))
    if "passkeys_enabled" not in fields_set:
        auth["passkeys_enabled"] = bool(
            getattr(getattr(existing, "auth", None), "passkeys_enabled", True)
        )
    if "plex_method_deadline" not in fields_set:
        auth["plex_method_deadline"] = str(
            getattr(getattr(existing, "auth", None), "plex_method_deadline", "") or ""
        )
    existing_auth = getattr(existing, "auth", None)
    if existing_auth is not None:
        for name in (
            "mode",
            "plex_login_enabled",
            "oidc_enabled",
            "local_login_enabled",
            "oidc_issuer_url",
            "oidc_client_id",
            "oidc_redirect_uri",
            "oidc_provider_name",
        ):
            if name not in fields_set:
                auth[name] = getattr(existing_auth, name)
        if "oidc_client_secret" not in fields_set or not str(auth.get("oidc_client_secret") or "").strip():
            auth["oidc_client_secret"] = getattr(existing_auth, "oidc_client_secret", "")
    merged["auth"] = auth


def preserve_mcp_remote(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep remote MCP when a settings save does not mention it.

    The default is off. A partial save must not turn a deliberate on back off.
    """
    fields_set = getattr(payload, "model_fields_set", set())
    if "mcp_remote_enabled" in fields_set:
        return
    merged["mcp_remote_enabled"] = bool(getattr(existing, "mcp_remote_enabled", False))


def preserve_network_settings(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep the away address when a settings PUT does not mention it.

    The admin settings form does not edit ``network``. A partial PUT must
    not clear the public base URL.
    """
    from dataclasses import asdict

    fields_set = getattr(payload, "model_fields_set", set())
    if "network" not in fields_set:
        network = getattr(existing, "network", None)
        if network is not None:
            merged["network"] = asdict(network)


def preserve_backup_settings(existing: Settings, merged: Dict[str, Any]) -> None:
    """The off-box backup and owner alerts are saved only by their own Admin routes; a settings PUT keeps them."""
    from dataclasses import asdict

    merged["backup"] = asdict(existing.backup)
    merged["owner_alerts"] = asdict(existing.owner_alerts)


def preserve_apprise_security_notices(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep security-notice push when a settings PUT does not mention it.

    Email & push saves the rest of Apprise and must not turn this switch off.
    """
    nested = getattr(payload, "apprise", None)
    nested_set = getattr(nested, "model_fields_set", set()) or set()
    if "security_notices" in nested_set or "security_notices_channel" in nested_set:
        if isinstance(merged.get("apprise"), dict):
            notices = bool(merged["apprise"].get("security_notices"))
            channel = str(merged["apprise"].get("security_notices_channel") or "").strip().lower()
            if "security_notices" in nested_set and not notices:
                channel = "email"
            elif channel not in {"email", "push", "both"}:
                channel = "both" if notices else "email"
            merged["apprise"]["security_notices_channel"] = channel
            merged["apprise"]["security_notices"] = channel in {"push", "both"}
        return
    if isinstance(merged.get("apprise"), dict):
        merged["apprise"]["security_notices"] = bool(
            getattr(existing.apprise, "security_notices", False)
        )
        merged["apprise"]["security_notices_channel"] = str(
            getattr(existing.apprise, "security_notices_channel", "") or ""
        )


def merge_live_settings_payload(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Decide the filler folders a settings PUT saves.

    A client that sends ``live`` wins (the web app always does). An older
    client sends only ``tunarr.filler_binds``; that is accepted as the new
    value so a stale tab still saves what the owner typed. A PUT that names
    neither keeps the saved folders.
    """
    fields_set = getattr(payload, "model_fields_set", set())
    if "live" in fields_set:
        return
    tunarr_payload = getattr(payload, "tunarr", None)
    tunarr_fields = getattr(tunarr_payload, "model_fields_set", set()) or set()
    if "tunarr" in fields_set and "filler_binds" in tunarr_fields:
        merged["live"] = {"filler_binds": list(tunarr_payload.filler_binds or [])}
        return
    live = getattr(existing, "live", None)
    merged["live"] = {"filler_binds": list(getattr(live, "filler_binds", None) or [])}


def preserve_engine_settings(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep engine path mappings when a settings PUT does not mention them.

    The settings form does not edit the playback engine. A partial PUT must
    not wipe the owner's path map back to the default empty list.
    """
    from dataclasses import asdict

    fields_set = getattr(payload, "model_fields_set", set())
    if "engine" not in fields_set:
        engine = getattr(existing, "engine", None)
        if engine is not None:
            merged["engine"] = asdict(engine)


def preserve_omitted_ask_delete_confirmation(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep the typed-DELETE preference when a partial settings PUT omits it.

    ``SettingsPayload`` defaults ``ask_delete_confirmation`` to True. A PUT that
    only changes another field must not turn the confirmation back on.
    """
    fields_set = getattr(payload, "model_fields_set", set())
    if "ask_delete_confirmation" not in fields_set:
        merged["ask_delete_confirmation"] = bool(
            getattr(existing, "ask_delete_confirmation", True)
        )


def preserve_tmdb_switch(payload: Any, existing: Settings, merged: Dict[str, Any]) -> None:
    """A save that leaves the switch out keeps it."""
    if "tmdb_enabled" not in getattr(payload, "model_fields_set", set()):
        merged["tmdb_enabled"] = bool(getattr(existing, "tmdb_enabled", False))


def preserve_arrivals_settings(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep saved arrival source toggles and poll cadence when omitted on partial PUT."""
    fields_set = getattr(payload, "model_fields_set", set())
    if "arrivals_poll_minutes" not in fields_set:
        merged["arrivals_poll_minutes"] = int(getattr(existing, "arrivals_poll_minutes", 15))
    for flag in (
        "arrivals_poll_enabled",
        "arrivals_event_stream",
        "arrivals_arr_poll_enabled",
        "arrivals_new_episode_cards",
    ):
        if flag not in fields_set:
            merged[flag] = bool(getattr(existing, flag, True))
    for str_field in ("webhook_base_url", "plex_webhook_registered_origin"):
        if str_field not in fields_set:
            merged[str_field] = str(getattr(existing, str_field, "") or "")
    if "plex_webhook_registered_at" not in fields_set:
        merged["plex_webhook_registered_at"] = float(
            getattr(existing, "plex_webhook_registered_at", 0.0) or 0.0
        )


def merge_theater_settings_payload(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Apply theater block for PUT /api/settings without clobbering on partial payloads.

    SettingsPayload fills omitted top-level keys with dataclass defaults. A partial
    PUT (e.g. only ``features``) would otherwise reset ``theater.enabled`` to false.
    """
    from dataclasses import asdict

    from projectionist.theater.normalize import normalize_theater_settings

    fields_set = getattr(payload, "model_fields_set", set())
    if "theater" not in fields_set:
        merged["theater"] = asdict(existing.theater)
        return

    incoming = merged.get("theater")
    if not isinstance(incoming, Mapping):
        merged["theater"] = asdict(existing.theater)
        return

    base = asdict(existing.theater)
    nested = getattr(payload, "theater", None)
    nested_set = getattr(nested, "model_fields_set", set()) if nested is not None else set()
    theater_in = dict(incoming)
    for key, value in base.items():
        if key not in nested_set:
            theater_in[key] = value

    theater_norm = normalize_theater_settings(theater_in)
    merged["theater"] = {
        "enabled": theater_norm.enabled,
        "orientation": theater_norm.orientation,
        "audience": theater_norm.audience,
        "idle_mode": theater_norm.idle_mode,
        "multi_mode": theater_norm.multi_mode,
        "header_mode": theater_norm.header_mode,
        "static_label": theater_norm.static_label,
        "rotate_seconds": theater_norm.rotate_seconds,
    }


def merge_youth_settings_payload(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep saved Youth fields a partial PUT /api/settings did not send.

    Older clients send only ``youth.max_content_rating``; without this merge the
    payload defaults would silently reset the owner's memory and model choices.
    """
    from dataclasses import asdict

    from projectionist.youth.chat_route import normalize_chat_route

    base = asdict(existing.youth)
    fields_set = getattr(payload, "model_fields_set", set())
    incoming = merged.get("youth")
    if "youth" not in fields_set or not isinstance(incoming, Mapping):
        merged["youth"] = base
        return
    nested = getattr(payload, "youth", None)
    nested_set = getattr(nested, "model_fields_set", set()) if nested is not None else set()
    youth_in = dict(base)
    for key in nested_set:
        if key in incoming:
            youth_in[key] = incoming[key]
    youth_in["chat_route"] = normalize_chat_route(youth_in.get("chat_route"))
    youth_in["local_base_url"] = str(youth_in.get("local_base_url") or "").strip()
    youth_in["local_model"] = str(youth_in.get("local_model") or "").strip()
    above = str(youth_in.get("above_limit") or "hidden").strip().lower()
    youth_in["above_limit"] = above if above in {"hidden", "locked"} else "hidden"
    hours = str(youth_in.get("exception_hours") or "24").strip().lower()
    youth_in["exception_hours"] = hours if hours in {"24", "48", "until_watched"} else "24"
    merged["youth"] = youth_in


def merge_requests_settings_payload(
    payload: Any,
    existing: Settings,
    merged: Dict[str, Any],
) -> None:
    """Keep saved request rules a partial PUT /api/settings did not send."""
    from dataclasses import asdict

    base = asdict(existing.requests)
    fields_set = getattr(payload, "model_fields_set", set())
    incoming = merged.get("requests")
    if "requests" not in fields_set or not isinstance(incoming, Mapping):
        merged["requests"] = base
        return
    nested = getattr(payload, "requests", None)
    nested_set = getattr(nested, "model_fields_set", set()) if nested is not None else set()
    rules_in = dict(base)
    for key in nested_set:
        if key in incoming:
            rules_in[key] = incoming[key]
    adults = str(rules_in.get("adults") or "direct").strip().lower()
    rules_in["adults"] = adults if adults in {"direct", "hold"} else "direct"
    try:
        limit = int(rules_in.get("monthly_limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    rules_in["monthly_limit"] = limit if limit in {0, 5, 10, 20} else 0
    youth = str(rules_in.get("youth") or "hold").strip().lower()
    rules_in["youth"] = youth if youth in {"hold", "within_limit"} else "hold"
    merged["requests"] = rules_in


def merge_secret_fields(incoming: Mapping[str, Any], existing: Settings) -> Dict[str, Any]:
    merged = dict(incoming)
    defaults = Settings()
    for field in SECRET_FIELDS:
        if not str(merged.get(field) or "").strip():
            merged[field] = getattr(existing, field)
    seerr_incoming = merged.get("seerr")
    if isinstance(seerr_incoming, Mapping):
        seerr_merged = dict(seerr_incoming)
        if not str(seerr_merged.get("api_key") or "").strip():
            seerr_merged["api_key"] = existing.seerr.api_key
        merged["seerr"] = seerr_merged
    elif not str(merged.get("seerr_api_key") or "").strip():
        merged["seerr_api_key"] = existing.seerr.api_key
    mail_incoming = merged.get("mail")
    if isinstance(mail_incoming, Mapping):
        mail_merged = dict(mail_incoming)
        if not str(mail_merged.get("smtp_password") or "").strip():
            mail_merged["smtp_password"] = existing.mail.smtp_password
        if not str(mail_merged.get("resend_api_key") or "").strip():
            mail_merged["resend_api_key"] = existing.mail.resend_api_key
        merged["mail"] = mail_merged
    apprise_incoming = merged.get("apprise")
    if isinstance(apprise_incoming, Mapping):
        apprise_merged = dict(apprise_incoming)
        if not str(apprise_merged.get("urls") or "").strip():
            apprise_merged["urls"] = existing.apprise.urls
        if not str(apprise_merged.get("config") or "").strip():
            apprise_merged["config"] = existing.apprise.config
        merged["apprise"] = apprise_merged
    existing_acrcloud = getattr(existing, "acrcloud", None)
    acrcloud_incoming = merged.get("acrcloud")
    if isinstance(acrcloud_incoming, Mapping) and existing_acrcloud is not None:
        acr_merged = dict(acrcloud_incoming)
        if not str(acr_merged.get("access_key") or "").strip():
            acr_merged["access_key"] = existing_acrcloud.access_key
        if not str(acr_merged.get("access_secret") or "").strip():
            acr_merged["access_secret"] = existing_acrcloud.access_secret
        if not str(acr_merged.get("host") or "").strip():
            acr_merged["host"] = existing_acrcloud.host
        merged["acrcloud"] = acr_merged
    elif existing_acrcloud is not None:
        from dataclasses import asdict

        merged["acrcloud"] = asdict(existing_acrcloud)
    existing_weather = getattr(existing, "weather", None)
    if existing_weather is not None:
        from dataclasses import asdict

        # Weather narration and the Windy key are saved only by their own Live admin route.
        merged["weather"] = asdict(existing_weather)
    existing_preroll = getattr(existing, "preroll", None)
    if existing_preroll is not None:
        from dataclasses import asdict

        # Play and Live pre-rolls are saved only by their own admin route.
        merged["preroll"] = asdict(existing_preroll)
    existing_live_ota = getattr(existing, "live_ota", None)
    if existing_live_ota is not None:
        from dataclasses import asdict

        # Antenna settings, including Youth unrated programmes, are saved by Live admin.
        merged["live_ota"] = asdict(existing_live_ota)
    for field in PRESERVE_IF_EMPTY_FIELDS:
        if not str(merged.get(field) or "").strip():
            merged[field] = getattr(existing, field)
    if not merged.get("onboarding_complete") and existing.onboarding_complete:
        merged["onboarding_complete"] = True
    movies_root = str(merged.get("movies_root") or existing.movies_root or defaults.movies_root).strip()
    tv_root = str(merged.get("tv_root") or existing.tv_root or defaults.tv_root).strip()
    for field in PATH_FIELDS:
        if str(merged.get(field) or "").strip():
            continue
        existing_val = getattr(existing, field)
        if str(existing_val or "").strip():
            merged[field] = existing_val
            continue
        if field == "radarr_root_folder" and movies_root:
            merged[field] = movies_root
        elif field == "sonarr_root_folder" and tv_root:
            merged[field] = tv_root
        else:
            merged[field] = getattr(defaults, field)
    return merged


def _attach_secret_if_host_matches(
    merged: Dict[str, Any],
    *,
    url_field: str,
    secret_field: str,
    incoming_url: str,
    saved_url: str,
    saved_secret: str,
) -> None:
    """Backfill secrets only for empty URL (saved connection) or matching host."""
    from projectionist.connectors.http import hosts_match

    supplied_url = str(incoming_url or "").strip()
    if not supplied_url:
        if not str(merged.get(url_field) or "").strip():
            merged[url_field] = saved_url
        if not str(merged.get(secret_field) or "").strip():
            merged[secret_field] = saved_secret
        return
    if hosts_match(supplied_url, saved_url) and not str(merged.get(secret_field) or "").strip():
        merged[secret_field] = saved_secret


def resolve_test_payload(payload: Mapping[str, Any], existing: Settings) -> Dict[str, Any]:
    """Fill empty test fields carefully — secrets only when host matches saved URL."""
    from projectionist.connectors.http import validate_outbound_url

    merged = dict(payload)
    seerr_incoming = merged.get("seerr")
    if isinstance(seerr_incoming, Mapping):
        if not str(merged.get("seerr_url") or "").strip():
            merged["seerr_url"] = str(seerr_incoming.get("url") or "")
        if not str(merged.get("seerr_api_key") or "").strip():
            merged["seerr_api_key"] = str(seerr_incoming.get("api_key") or "")

    pairs = (
        ("plex_url", "plex_token", existing.plex_url, existing.plex_token),
        ("radarr_url", "radarr_api_key", existing.radarr_url, existing.radarr_api_key),
        ("sonarr_url", "sonarr_api_key", existing.sonarr_url, existing.sonarr_api_key),
        ("tautulli_url", "tautulli_api_key", existing.tautulli_url, existing.tautulli_api_key),
        ("seerr_url", "seerr_api_key", existing.seerr.url, existing.seerr.api_key),
        ("llm_base_url", "llm_api_key", existing.llm_base_url, existing.llm_api_key),
    )
    for url_field, secret_field, saved_url, saved_secret in pairs:
        incoming_url = str(payload.get(url_field) or "").strip()
        if url_field == "seerr_url" and not incoming_url and isinstance(seerr_incoming, Mapping):
            incoming_url = str(seerr_incoming.get("url") or "").strip()
        _attach_secret_if_host_matches(
            merged,
            url_field=url_field,
            secret_field=secret_field,
            incoming_url=incoming_url,
            saved_url=saved_url,
            saved_secret=saved_secret,
        )
        # Non-secret empty fields still backfill.
        if not str(merged.get(url_field) or "").strip():
            merged[url_field] = saved_url

    if not str(merged.get("llm_provider") or "").strip():
        merged["llm_provider"] = existing.llm_provider
    if not str(merged.get("llm_model") or "").strip():
        merged["llm_model"] = existing.llm_model
    for key_field in (
        "tmdb_api_key",
        "fanart_api_key",
        "tvdb_api_key",
        "opensubtitles_api_key",
        "opensubtitles_username",
        "opensubtitles_password",
    ):
        if not str(merged.get(key_field) or "").strip():
            merged[key_field] = getattr(existing, key_field)

    # Tunarr has no secret — backfill URL from nested settings or saved value.
    tunarr_incoming = merged.get("tunarr")
    if isinstance(tunarr_incoming, Mapping) and not str(merged.get("tunarr_url") or "").strip():
        merged["tunarr_url"] = str(tunarr_incoming.get("url") or "")
    if not str(merged.get("tunarr_url") or "").strip():
        merged["tunarr_url"] = existing.tunarr.url

    for url_field in (
        "plex_url",
        "radarr_url",
        "sonarr_url",
        "tautulli_url",
        "seerr_url",
        "llm_base_url",
        "tunarr_url",
    ):
        candidate = str(merged.get(url_field) or "").strip()
        if candidate:
            try:
                merged[url_field] = validate_outbound_url(candidate)
            except ValueError as error:
                raise ValueError(f"{url_field}: {error}") from error
    return merged


def sync_settings_to_db(db: Database, settings: Settings) -> None:
    db.sync_llm_config(
        llm_provider=settings.llm_provider,
        llm_base_url=settings.llm_base_url,
        llm_model=settings.llm_model,
    )
    persona = db.get_persona()
    if persona:
        db.set_config("curator_name", str(persona["curator_name"] or "Curator"))
