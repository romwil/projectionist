"""Persistent settings for Projectionist."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Type

from projectionist.envcompat import resolve_env

NESTED_SETTINGS_TYPES: Dict[str, Type[Any]] = {}

ENV_TO_FIELD = {
    "PLEX_URL": "plex_url",
    "PLEX_TOKEN": "plex_token",
    "PLEX_MOVIE_SECTION": "plex_movie_section",
    "PLEX_TV_SECTION": "plex_tv_section",
    "RADARR_URL": "radarr_url",
    "RADARR_API_KEY": "radarr_api_key",
    "SONARR_URL": "sonarr_url",
    "SONARR_API_KEY": "sonarr_api_key",
    "MOVIES_ROOT": "movies_root",
    "TV_ROOT": "tv_root",
    "PROJECTIONIST_MOVIE_MEDIA": "movies_root",
    "PROJECTIONIST_TV_MEDIA": "tv_root",
    "RADARR_ROOT_FOLDER": "radarr_root_folder",
    "SONARR_ROOT_FOLDER": "sonarr_root_folder",
    "RADARR_QUALITY_PROFILE_ID": "radarr_quality_profile_id",
    "SONARR_QUALITY_PROFILE_ID": "sonarr_quality_profile_id",
    "TMDB_API_KEY": "tmdb_api_key",
    "TVDB_API_KEY": "tvdb_api_key",
    "FANART_API_KEY": "fanart_api_key",
    "OPENSUBTITLES_API_KEY": "opensubtitles_api_key",
    "PROJECTIONIST_OPENSUBTITLES_API_KEY": "opensubtitles_api_key",
    "PROJECTIONIST_OPENSUBTITLES_USERNAME": "opensubtitles_username",
    "PROJECTIONIST_OPENSUBTITLES_PASSWORD": "opensubtitles_password",
    "OMDB_API_KEY": "omdb_api_key",
    "PROJECTIONIST_LONG_SYNOPSIS_SOURCE": "long_synopsis_source",
    "TAUTULLI_URL": "tautulli_url",
    "TAUTULLI_API_KEY": "tautulli_api_key",
    "LLM_PROVIDER": "llm_provider",
    "LLM_BASE_URL": "llm_base_url",
    "LLM_API_KEY": "llm_api_key",
    "LLM_MODEL": "llm_model",
    "LLM_EMBEDDING_MODEL": "llm_embedding_model",
    "LLM_EMBEDDING_BASE_URL": "llm_embedding_base_url",
    "PROJECTIONIST_WEBHOOK_SECRET": "webhook_secret",
    "PROJECTIONIST_WEBHOOK_BASE_URL": "webhook_base_url",
    "PROJECTIONIST_ARRIVALS_POLL_MINUTES": "arrivals_poll_minutes",
    "PROJECTIONIST_ARRIVALS_EVENT_STREAM": "arrivals_event_stream",
    "PROJECTIONIST_MCP_API_KEY": "mcp_api_key",
    "PROJECTIONIST_MCP_FULL_API_KEY": "mcp_full_api_key",
}

FIELD_TO_ENV = {value: key for key, value in ENV_TO_FIELD.items()}

LLM_PROVIDER_DEFAULTS: Dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "mistral": "https://api.mistral.ai/v1",
    "together": "https://api.together.xyz/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "ollama": "http://localhost:11434/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "custom_openai_compatible": "",
    "openai_compatible": "https://api.openai.com/v1",
}

ANTHROPIC_MODEL_OPTIONS: tuple[str, ...] = (
    "claude-sonnet-4-6",
    "claude-sonnet-4-20250514",
    "claude-sonnet-4-5-20250929",
    "claude-3-5-haiku-20241022",
    "claude-3-haiku-20240307",
    "claude-haiku-4-5",
)

ANTHROPIC_MODEL_ALIASES: Dict[str, str] = {
    "claude-sonnet-4": "claude-sonnet-4-6",
    "claude-sonnet-4-5": "claude-sonnet-4-5-20250929",
    "claude-sonnet-4-0": "claude-sonnet-4-6",
    "claude-3-5-sonnet": "claude-sonnet-4-6",
    "claude-3-5-sonnet-latest": "claude-sonnet-4-6",
    "claude-3-sonnet": "claude-sonnet-4-6",
    "claude-3-5-haiku": "claude-3-5-haiku-20241022",
    "claude-3-5-haiku-latest": "claude-3-5-haiku-20241022",
    "claude-3-haiku": "claude-3-haiku-20240307",
    "claude-3-haiku-latest": "claude-3-haiku-20240307",
    "claude-haiku-4-5-20251001": "claude-haiku-4-5",
}

_DEPRECATED_ANTHROPIC_MODELS: Dict[str, str] = {
    "claude-3-5-sonnet-20241022": "claude-sonnet-4-6",
    "claude-3-5-sonnet-20240620": "claude-sonnet-4-6",
    "claude-3-opus-20240229": "claude-sonnet-4-6",
}

_ANTHROPIC_DATED_MODEL = re.compile(r"^claude-[a-z0-9.-]+-\d{8}$", re.IGNORECASE)

LLM_MODEL_DEFAULTS: Dict[str, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-6",
    "gemini": "gemini-2.0-flash",
    "groq": "llama-3.3-70b-versatile",
    "mistral": "mistral-small-latest",
    "together": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    "deepseek": "deepseek-chat",
    "ollama": "llama3",
    "openrouter": "openai/gpt-4o-mini",
    "custom_openai_compatible": "gpt-4o-mini",
    "openai_compatible": "gpt-4o-mini",
}

_OPENAI_MODEL_PREFIXES = ("gpt-", "o1", "o3", "o4", "text-embedding", "chatgpt-")
_OPENAI_COMPAT_PROVIDERS = frozenset({"openai", "openai_compatible", "custom_openai_compatible"})

PATH_FIELDS = (
    "movies_root",
    "tv_root",
    "radarr_root_folder",
    "sonarr_root_folder",
)

logger = logging.getLogger(__name__)


def model_looks_openai(model: str) -> bool:
    cleaned = str(model or "").lower().strip()
    return any(cleaned.startswith(prefix) for prefix in _OPENAI_MODEL_PREFIXES)


def model_looks_anthropic(model: str) -> bool:
    return str(model or "").lower().strip().startswith("claude")


def normalize_anthropic_model(model: str) -> str:
    """Map stale or alias Anthropic model IDs to pinned, API-valid snapshots."""
    default = LLM_MODEL_DEFAULTS["anthropic"]
    cleaned = str(model or "").strip()
    if not cleaned:
        return default
    if model_looks_openai(cleaned):
        return default

    lowered = cleaned.lower()
    if lowered in ANTHROPIC_MODEL_ALIASES:
        return ANTHROPIC_MODEL_ALIASES[lowered]
    if lowered in _DEPRECATED_ANTHROPIC_MODELS:
        return _DEPRECATED_ANTHROPIC_MODELS[lowered]
    if lowered.endswith("-latest"):
        return default
    if lowered in {option.lower() for option in ANTHROPIC_MODEL_OPTIONS}:
        for option in ANTHROPIC_MODEL_OPTIONS:
            if option.lower() == lowered:
                return option
    if _ANTHROPIC_DATED_MODEL.match(lowered):
        return lowered
    if model_looks_anthropic(lowered):
        return default
    return default


def resolve_llm_model(provider: str, model: str = "") -> str:
    normalized = (provider or "openai").lower().strip()
    cleaned = str(model or "").strip()
    default = LLM_MODEL_DEFAULTS.get(normalized, LLM_MODEL_DEFAULTS["openai"])
    if not cleaned:
        return default
    if normalized == "anthropic":
        return normalize_anthropic_model(cleaned)
    if normalized in {"openai", "openai_compatible", "custom_openai_compatible"} and model_looks_anthropic(cleaned):
        return LLM_MODEL_DEFAULTS["openai"]
    return cleaned


def api_key_implies_provider(api_key: str) -> str | None:
    """Infer LLM vendor from common API key prefixes when unambiguous."""
    cleaned = str(api_key or "").strip()
    if not cleaned:
        return None
    if cleaned.startswith("sk-ant-"):
        return "anthropic"
    return None


def reconcile_llm_provider(settings: Settings) -> Settings:
    """Align provider with API key prefix when the mismatch is unambiguous."""
    implied = api_key_implies_provider(settings.llm_api_key)
    if not implied:
        return settings
    provider = (settings.llm_provider or "openai").lower().strip()
    if implied == "anthropic" and provider in _OPENAI_COMPAT_PROVIDERS:
        return Settings.from_mapping({**asdict(settings), "llm_provider": "anthropic"})
    return settings


def resolve_radarr_root_folder(settings: Settings) -> str:
    for value in (settings.radarr_root_folder, settings.movies_root):
        cleaned = str(value or "").strip()
        if cleaned:
            return cleaned
    return "/media/movies"


def resolve_sonarr_root_folder(settings: Settings) -> str:
    for value in (settings.sonarr_root_folder, settings.tv_root):
        cleaned = str(value or "").strip()
        if cleaned:
            return cleaned
    return "/media/tv"


def normalize_root_path(path: str) -> str:
    return str(path or "").strip().rstrip("/")


def root_folder_paths_from_api(entries: List[Mapping[str, Any]]) -> List[str]:
    paths: List[str] = []
    for entry in entries:
        path = str(entry.get("path") or "").strip()
        if path:
            paths.append(path)
    return paths


def format_arr_root_folder_mismatch_error(
    service: str,
    configured: str,
    available: List[str],
) -> str:
    service_label = service.strip() or "Arr"
    setting_key = "radarr_root_folder" if service_label.lower() == "radarr" else "sonarr_root_folder"
    if not available:
        return (
            f"{service_label} has no root folders configured. "
            f"Add one in {service_label} Settings → Media Management → Root Folders, "
            f"then set {setting_key} in Configuration → Advanced settings."
        )
    listed = ", ".join(available)
    return (
        f"Configured {service_label.lower()} root folder '{configured}' is not registered in {service_label}. "
        f"Available root folders: {listed}. "
        f"Set {setting_key} in Configuration → Advanced settings to one of these paths."
    )


def pick_arr_root_folder(configured: str, available: List[str], *, service: str = "Arr") -> str:
    configured_clean = normalize_root_path(configured)
    if not configured_clean:
        raise RuntimeError(
            f"{service} root folder path is not configured. "
            f"Set radarr_root_folder or sonarr_root_folder in Configuration → Advanced settings."
        )
    if not available:
        raise RuntimeError(format_arr_root_folder_mismatch_error(service, configured_clean, available))

    for path in available:
        if normalize_root_path(path) == configured_clean:
            return path

    if len(available) == 1:
        return available[0]

    raise RuntimeError(format_arr_root_folder_mismatch_error(service, configured_clean, available))


def configured_arr_root_folder_mismatch(
    service: str,
    configured: str,
    root_folders: List[Mapping[str, Any]],
) -> str | None:
    configured_clean = normalize_root_path(configured)
    if not configured_clean:
        return None
    available = root_folder_paths_from_api(root_folders)
    if any(normalize_root_path(path) == configured_clean for path in available):
        return None
    return format_arr_root_folder_mismatch_error(service, configured_clean, available)


def validate_arr_root_folder(
    service: str,
    configured: str,
    root_folders: List[Mapping[str, Any]],
) -> str | None:
    try:
        pick_arr_root_folder(
            configured,
            root_folder_paths_from_api(root_folders),
            service=service,
        )
    except RuntimeError as error:
        return str(error)
    return None


def radarr_root_folder_configured(settings: Settings) -> bool:
    return bool(
        str(settings.radarr_root_folder or "").strip()
        or str(settings.movies_root or "").strip()
    )


def sonarr_root_folder_configured(settings: Settings) -> bool:
    return bool(
        str(settings.sonarr_root_folder or "").strip()
        or str(settings.tv_root or "").strip()
    )


def radarr_add_configuration_error(settings: Settings) -> str | None:
    if not str(settings.radarr_url or "").strip() or not str(settings.radarr_api_key or "").strip():
        return "Radarr is not configured. Add Radarr URL and API key in Configuration."
    if not radarr_root_folder_configured(settings):
        return (
            "Radarr root folder path is not configured. "
            "Open Configuration → Advanced settings and set radarr_root_folder or movies_root."
        )
    return None


def sonarr_add_configuration_error(settings: Settings) -> str | None:
    if not str(settings.sonarr_url or "").strip() or not str(settings.sonarr_api_key or "").strip():
        return "Sonarr is not configured. Add Sonarr URL and API key in Configuration."
    if not sonarr_root_folder_configured(settings):
        return (
            "Sonarr root folder path is not configured. "
            "Open Configuration → Advanced settings and set sonarr_root_folder or tv_root."
        )
    return None


def plex_configuration_error(settings: Settings) -> str | None:
    if not str(settings.plex_url or "").strip() or not str(settings.plex_token or "").strip():
        return "Plex is not configured. Add Plex URL and token in Configuration."
    return None


def seerr_configuration_error(settings: Settings) -> str | None:
    if not settings.features.seerr_enabled:
        return "Seerr is not enabled. Turn on features.seerr_enabled in Configuration."
    if not str(settings.seerr.url or "").strip() or not str(settings.seerr.api_key or "").strip():
        return "Seerr is not configured. Add Seerr URL and API key in Configuration."
    return None


def uses_seerr_request_path(settings: Settings, *, role: str) -> bool:
    return bool(settings.features.seerr_enabled and str(role or "").lower() != "owner")


def plex_collections_configuration_error(settings: Settings) -> str | None:
    if not settings.features.plex_collections_enabled:
        return (
            "Plex collection management is not enabled. "
            "Turn on features.plex_collections_enabled in Configuration."
        )
    return plex_configuration_error(settings)


def resolve_plex_section(settings: Settings, media_type: str) -> str:
    if media_type == "movie":
        return str(settings.plex_movie_section or "").strip()
    return str(settings.plex_tv_section or "").strip()


def normalize_path_settings(settings: Settings) -> Settings:
    fresh = Settings()
    merged = asdict(settings)
    updates: Dict[str, Any] = {}

    if not str(merged.get("movies_root") or "").strip():
        updates["movies_root"] = fresh.movies_root
    if not str(merged.get("tv_root") or "").strip():
        updates["tv_root"] = fresh.tv_root

    movies_root = str(updates.get("movies_root") or merged.get("movies_root") or "").strip()
    tv_root = str(updates.get("tv_root") or merged.get("tv_root") or "").strip()

    if not str(merged.get("radarr_root_folder") or "").strip():
        updates["radarr_root_folder"] = movies_root or fresh.radarr_root_folder
    if not str(merged.get("sonarr_root_folder") or "").strip():
        updates["sonarr_root_folder"] = tv_root or fresh.sonarr_root_folder

    if not updates:
        return settings
    return Settings.from_mapping({**merged, **updates})


def validate_llm_settings(settings: Settings) -> str | None:
    """Return a user-facing error when LLM settings cannot authenticate."""
    provider = (settings.llm_provider or "openai").lower().strip()
    api_key = str(settings.llm_api_key or "").strip()
    if provider == "ollama":
        return None
    if not api_key:
        return (
            "LLM API key is not configured. "
            "Open Configuration → LLM, enter your API key, verify, and save."
        )
    implied = api_key_implies_provider(api_key)
    if implied == "anthropic" and provider in _OPENAI_COMPAT_PROVIDERS:
        return (
            "Your API key is for Anthropic, but LLM provider is set to OpenAI. "
            "Open Configuration → LLM, select Anthropic, verify, and save."
        )
    if provider == "anthropic" and api_key.startswith("sk-") and not api_key.startswith("sk-ant-"):
        return (
            "Your API key looks like an OpenAI key, but LLM provider is set to Anthropic. "
            "Open Configuration → LLM, select OpenAI, verify, and save."
        )
    return None


def normalize_settings_llm(settings: Settings) -> Settings:
    settings = reconcile_llm_provider(settings)
    provider = (settings.llm_provider or "openai").lower().strip()
    resolved_model = resolve_llm_model(provider, settings.llm_model)
    resolved_base = resolve_llm_base_url(provider, settings.llm_base_url)
    updates: Dict[str, Any] = {}
    if (settings.llm_provider or "openai").lower().strip() != provider:
        updates["llm_provider"] = provider
    if resolved_model != settings.llm_model:
        updates["llm_model"] = resolved_model
    if resolved_base != settings.llm_base_url:
        updates["llm_base_url"] = resolved_base
    if not updates:
        return settings
    return Settings.from_mapping({**asdict(settings), **updates})


def load_dotenv_file(path: Path | None = None) -> None:
    """Load KEY=VALUE pairs from a .env file into os.environ (existing vars win)."""
    candidates: list[Path] = []
    if path is not None:
        candidates.append(path)
    else:
        candidates.append(Path.cwd() / ".env")
        candidates.append(Path(__file__).resolve().parents[1] / ".env")
    for candidate in candidates:
        if not candidate.is_file():
            continue
        loaded_any = False
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
                loaded_any = True
        if loaded_any:
            logger.debug("Loaded environment from %s", candidate)
            return


def resolve_llm_base_url(provider: str, base_url: str = "") -> str:
    normalized = (provider or "openai").lower().strip()
    if normalized == "anthropic":
        cleaned = base_url.strip().rstrip("/")
        default = LLM_PROVIDER_DEFAULTS["anthropic"]
        if not cleaned:
            return default
        stripped = cleaned.removesuffix("/v1")
        openai_hosts = {
            LLM_PROVIDER_DEFAULTS["openai"].removesuffix("/v1"),
            LLM_PROVIDER_DEFAULTS["openai_compatible"].removesuffix("/v1"),
        }
        if stripped in openai_hosts:
            return default
        return stripped
    if normalized == "custom_openai_compatible":
        return base_url.strip().rstrip("/")
    if base_url.strip():
        return base_url.strip().rstrip("/")
    return LLM_PROVIDER_DEFAULTS.get(normalized, LLM_PROVIDER_DEFAULTS["openai"])


@dataclass
class FeatureFlags:
    multi_user_enabled: bool = False
    seerr_enabled: bool = False
    plex_collections_enabled: bool = False
    # When multi-user is on, new Plex/OIDC identities require a valid invite by default.
    invite_only: bool = True
    # Opt-in LAN-open behavior: auto-provision new sign-ins as members (pre-1.26).
    # Ignored on Public Household. Requires PROJECTIONIST_ALLOW_OPEN_JOIN=1.
    open_auto_provision: bool = False
    # Ingress profile chosen at setup: "private" (LAN) or "public" (custom domain / tunnel).
    household_profile: str = "private"
    # Wizard / settings equivalent of PROJECTIONIST_TRUST_PROXY_HEADERS.
    trust_proxy_headers: bool = False
    # Public access-request queue (novice toggle).
    access_requests_enabled: bool = True
    # Idle prune of agent / movie-night Plex collections tagged ephemeral.
    ephemeral_collection_gc_enabled: bool = True
    # When true, collection_gc only logs what it would delete.
    ephemeral_collection_gc_dry_run: bool = False
    # Multi-user: when True, the agent may mutate personal data (watchlist, lists,
    # reviews, memory) for the acting user without a confirm token. Single-owner
    # mode ignores this flag and always allows immediate personal writes (H5).
    agent_may_mutate_personal_data: bool = False
    # Projectionist Live Channels. Off until the owner enables them.
    # Nav readiness is "enabled and at least one station", not a Tunarr URL.
    live_channels_enabled: bool = False
    # Live Antenna: over-the-air tuner channels in Live. Off until phase gates pass.
    live_ota_enabled: bool = False
    # Live Studio (phase 1): channels read their programme from SQLite airings.
    # Off: the looping live_lineup.json engine stays in charge.
    live_studio: bool = False
    # Native Play (phase 1): one PlaybackSession with copy, file and Plex backends.
    # Off: the engine and library playback paths stay exactly as they are.
    native_play: bool = False
    # App door listener. Off until the owner turns it on. Fresh installs stay off.
    app_door_enabled: bool = False
    # Count what became of the curator's picks. It only counts; answers never change.
    curator_ledger: bool = True


@dataclass
class AuthSettings:
    mode: str = "disabled"
    plex_login_enabled: bool = True
    oidc_enabled: bool = False
    local_login_enabled: bool = False
    passkeys_enabled: bool = True
    # Owner-set date (YYYY-MM-DD). After it, a Plex-only member cannot skip adding another way.
    plex_method_deadline: str = ""
    # When true, every local password also needs a sign-in code. Owners always do.
    require_totp: bool = False
    # When an owner's code is asked for after Plex or SSO and to approve a device:
    # off, ask (once they have one) or require. See web/owner_code.py.
    owner_code_mode: str = "off"
    oidc_issuer_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    oidc_provider_name: str = "SSO"


@dataclass
class SeerrSettings:
    url: str = ""
    api_key: str = ""
    link_on_login: bool = True
    require_linked_user_for_requests: bool = False


@dataclass
class TunarrSettings:
    """BYO Tunarr sibling + optional Docker orchestration for Live Channels.

    Env overrides (see docs/CONFIGURATION.md):
    - ``PROJECTIONIST_TUNARR_URL`` — fill gap when ``url`` is empty in settings.json
    - ``PROJECTIONIST_DOCKER_ORCHESTRATION`` — when set, wins over
      ``docker_orchestration`` (``1``/``true``/``yes``/``on``)
    - ``PROJECTIONIST_TUNARR_IMAGE`` — when set, wins over ``image_tag``
    - ``PROJECTIONIST_TUNARR_MEDIA_BINDS`` — when set, wins over ``media_binds``
    - ``PROJECTIONIST_TUNARR_FILLER_BINDS`` — deprecated; filler folders now live in
      ``live.filler_binds`` (``LiveSettings``). Still honoured when set.
    """

    # Base URL of a running Tunarr instance (e.g. http://192.168.1.50:8000).
    # API calls use ``{url}/api/...``. Empty = not configured (orchestration may
    # start a sibling later). May be host.docker.internal for sibling containers.
    url: str = ""
    # LAN-reachable Tunarr base for Plex Live TV attach paste URLs (never
    # host.docker.internal). Example: http://192.168.1.202:18765
    # Env gap-fill: PROJECTIONIST_TUNARR_PUBLIC_URL.
    public_url: str = ""
    # Preferred host port for managed Tunarr HTTP (probed; defaults to 18765).
    # 0 = use built-in default. Env: PROJECTIONIST_TUNARR_HOST_PORT.
    host_port: int = 0
    # Preferred host port for Tunarr HDHR remap (probed; defaults to 15004).
    # Env: PROJECTIONIST_TUNARR_HDHR_PORT.
    hdhr_port: int = 0
    # When true (or env PROJECTIONIST_DOCKER_ORCHESTRATION=1), Projectionist may
    # pull/start/stop a Tunarr container if a Docker socket is available.
    docker_orchestration: bool = False
    # Pinned image reference for orchestrated installs.
    image_tag: str = "chrisbenincasa/tunarr:1.3.9"
    # Relative directory under DATA_DIR for the Tunarr /config volume.
    volume_path: str = "tunarr"
    # Extra Docker bind mounts for Tunarr so ffmpeg can read Plex library files
    # locally (e.g. ``["/mnt/user/data/media:/data/media:ro"]``). Without these,
    # Tunarr falls back to HTTP part URLs and cold HDHR tunes often return an
    # empty MPEG-TS — Plex shows "This live TV session has ended."
    # Env (wins when set): PROJECTIONIST_TUNARR_MEDIA_BINDS (comma-separated).
    media_binds: List[str] = field(default_factory=list)
    # DEPRECATED legacy copy of ``live.filler_binds``. Read once to migrate old
    # settings files (see ``_migrate_filler_binds``) and mirrored on save so a
    # rollback to an older image keeps the folders. New code reads ``live``.
    filler_binds: List[str] = field(default_factory=list)
    # Container path of the Weather Channel music folder (owner Live admin).
    # Empty = no muzak. Must stay under a container-visible media root.
    muzak_folder: str = ""
    # Cached Tunarr id for the shared ``Projectionist Continuity`` filler list.
    continuity_filler_list_id: str = ""
    # Max flex pad per gap toward :00/:30 (commercial-cut default 15 minutes).
    # 0 = back-to-back (no pad-to-boundary flex).
    pad_flex_max_minutes: int = 15
    # Plex collection whose titles are skipped during recipe fill + starters.
    exclusion_collection_name: str = "NoLive"
    exclusion_collection_id: str = ""
    # After library sync / arrivals, refill stations that have stored recipes.
    auto_refresh_stations_after_sync: bool = True
    # Per-station Projectionist metadata keyed by Tunarr channel id
    # (media_scope, continuity toggles, craft_filters, etc.). Tunarr has no first-class scope.
    station_meta: Dict[str, Any] = field(default_factory=dict)
    # Default Tunarr ``subtitlesEnabled`` for newly created stations (Owner Admin).
    # Existing stations keep their Tunarr value until toggled in station Settings.
    subtitles_enabled_default: bool = False
    # Household subtitle language prefs (Plex download + picker default). ISO-ish codes.
    subtitle_language_primary: str = "en"
    subtitle_language_fallback: str = ""
    # Virtual channel number base (coexist with OTA HDHomeRun).
    channel_number_base: int = 100
    # Owner wizard confirm — Plex does not expose Pass on server identity.
    plex_pass_confirmed: bool = False
    # Last successful starter/collection publish (ISO UTC) and last error string.
    last_publish_at: str = ""
    last_error: str = ""
    # Last Plex XMLTV attach attempt (Admin → Attach Tunarr guide).
    last_guide_attach_at: str = ""
    last_guide_attach_ok: bool = False
    last_guide_attach_message: str = ""
    last_guide_attach_dvr_key: str = ""
    # Last Plex channel-map snapshot (Mapped N/N honesty for Admin).
    last_plex_mapped: int = 0
    last_plex_expected: int = 0
    last_plex_sync_ok: bool = False
    last_plex_sync_message: str = ""


@dataclass
class LiveSettings:
    """Live channel settings that are Projectionist's own (not the old broadcast sibling's).

    ``filler_binds``: host folders of short programming (bumpers / trailers /
    interstitials) that Live plays between programs. Entries are
    ``host:container[:ro]``; a bare host path maps to ``/data/filler/<basename>:ro``.
    Admin → Live → Filler folders edits this list. The container path must be
    mounted into the app by the host (``PROJECTIONIST_FILLER_BINDS`` in
    ``scripts/unraid-rollout.sh``, a Docker ``-v`` only; the app never reads it).
    """

    filler_binds: List[str] = field(default_factory=list)


@dataclass
class LiveOtaSettings:
    """Live Antenna (network tuner) settings. See docs/superpowers/specs/2026-12-09-live-antenna-design.md.

    Values are clamped at load so a hand-edited settings file cannot set a
    zero cap, a negative budget or an unknown quality.
    """

    max_concurrent_streams: int = 2
    profile: str = "balanced"
    remote_default_quality: str = "medium"
    remote_upload_budget_mbps: int = 10
    remote_streams_per_member: int = 2
    lan_cidrs: List[str] = field(default_factory=list)
    idle_stop_seconds: int = 30
    guide_order: str = "by_number"
    psip_sweep: bool = True
    discovery_cidrs: List[str] = field(default_factory=list)
    cloud_discovery: bool = False
    youth_unrated: str = "allow"
    allow_public_addresses: bool = False

    def __post_init__(self) -> None:
        def _int(value: object, default: int, low: int, high: int) -> int:
            try:
                number = int(value)  # type: ignore[call-overload]
            except (TypeError, ValueError):
                return default
            return max(low, min(high, number))

        def _choice(value: object, default: str, allowed: set[str]) -> str:
            text = str(value or "").strip().lower()
            return text if text in allowed else default

        def _cidrs(value: object) -> List[str]:
            import ipaddress

            out: List[str] = []
            for item in value if isinstance(value, list) else []:
                try:
                    out.append(str(ipaddress.ip_network(str(item).strip(), strict=False)))
                except ValueError:
                    continue
            return out

        self.max_concurrent_streams = _int(self.max_concurrent_streams, 2, 1, 16)
        self.profile = _choice(self.profile, "balanced", {"balanced", "full_motion"})
        self.remote_default_quality = _choice(
            self.remote_default_quality, "medium", {"high", "medium", "low"}
        )
        self.remote_upload_budget_mbps = _int(self.remote_upload_budget_mbps, 10, 1, 1000)
        self.remote_streams_per_member = _int(self.remote_streams_per_member, 2, 0, 8)
        self.lan_cidrs = _cidrs(self.lan_cidrs)
        self.idle_stop_seconds = _int(self.idle_stop_seconds, 30, 10, 600)
        self.guide_order = _choice(
            self.guide_order, "by_number", {"by_number", "antenna_first", "projectionist_first"}
        )
        self.psip_sweep = _settings_flag(self.psip_sweep, True)
        self.discovery_cidrs = _cidrs(self.discovery_cidrs)
        self.cloud_discovery = _settings_flag(self.cloud_discovery, False)
        self.youth_unrated = _choice(self.youth_unrated, "allow", {"allow", "block"})
        self.allow_public_addresses = _settings_flag(self.allow_public_addresses, False)


@dataclass
class MailSettings:
    """Owner-configured outbound mail (SMTP and/or Resend)."""

    enabled: bool = False
    # off | smtp | resend
    provider: str = "off"
    from_email: str = ""
    from_name: str = "Projectionist"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    resend_api_key: str = ""
    subject_prefix: str = "[Projectionist]"
    footer_text: str = ""
    logo_url: str = ""


@dataclass
class AppriseSettings:
    """Owner-configured Apprise destinations for the installation."""

    enabled: bool = False
    # Newline / comma separated Apprise URLs (discord://, tgram://, …).
    urls: str = ""
    # Optional Apprise config body (YAML/TEXT) understood by AppriseConfig.
    config: str = ""
    # Optional Apprise tag filter when notifying (empty = all).
    tag: str = ""
    # Sign-in and other security notices go by email only unless the owner turns this on.
    security_notices: bool = False
    # email / push / both. Empty means derive from security_notices.
    security_notices_channel: str = ""

    def __post_init__(self) -> None:
        channel = str(self.security_notices_channel or "").strip().lower()
        if channel not in {"email", "push", "both"}:
            channel = "both" if self.security_notices else "email"
        elif not self.security_notices:
            # The older boolean is still how Owner alerts turns notices off.
            channel = "email"
        self.security_notices_channel = channel
        self.security_notices = channel in {"push", "both"}


@dataclass
class BackupSettings:
    """Off-box copy of the daily household snapshot (Admin → Overview → Keep it safe)."""

    offsite_enabled: bool = False
    # A folder inside the container on other storage (a second disk, a share), mounted
    # read-write. Never the data folder itself.
    offsite_dir: str = "/backups"
    offsite_keep: int = 14

    def __post_init__(self) -> None:
        self.offsite_enabled = _settings_flag(self.offsite_enabled, False)
        self.offsite_dir = str(self.offsite_dir or "").strip()
        try:
            keep = int(self.offsite_keep)
        except (TypeError, ValueError):
            keep = 14
        self.offsite_keep = max(1, min(365, keep))


@dataclass
class OwnerAlertSettings:
    """Which red Needs-attention rows are sent to owners by email and push (Owner alerts)."""

    backup: bool = True
    secrets: bool = True
    people: bool = True
    recovery: bool = True

    def __post_init__(self) -> None:
        self.backup = _settings_flag(self.backup, True)
        self.secrets = _settings_flag(self.secrets, True)
        self.people = _settings_flag(self.people, True)
        self.recovery = _settings_flag(self.recovery, True)


@dataclass
class YouthSettings:
    """Owner Youth-mode content gate (fail-closed for unrated titles)."""

    # US movie/TV ladder; empty resolves to PG-13 at runtime.
    max_content_rating: str = "PG-13"
    # Curator memory for Youth accounts (read into prompts and written by chat,
    # ratings, and preference signals). Off unless the owner opts in.
    memory_enabled: bool = False
    # Which model Youth chats may use: "none" (no model call) or "local" (an
    # OpenAI-compatible server on the home network). Never the household model.
    chat_route: str = "none"
    local_base_url: str = ""
    local_model: str = ""
    # Titles above the cap: "hidden" (today) or "locked" (Search and curator
    # suggestions may show a stub the member can ask about). Anything else
    # falls back to hidden.
    above_limit: str = "hidden"
    # How long an owner yes lasts: "24", "48", or "until_watched".
    exception_hours: str = "24"

    def __post_init__(self) -> None:
        above = str(self.above_limit or "").strip().lower()
        self.above_limit = above if above in {"hidden", "locked"} else "hidden"
        hours = str(self.exception_hours or "").strip().lower()
        if hours in {"24", "48", "until_watched"}:
            self.exception_hours = hours
        else:
            self.exception_hours = "24"


@dataclass
class RequestSettings:
    """Household request rules. Owners are never limited."""

    # Adults: "direct" (straight to Seerr) or "hold" (wait for an owner).
    adults: str = "direct"
    # Per-member monthly cap. 0 means no limit. Allowed: 0, 5, 10, 20.
    monthly_limit: int = 0
    # Youth: "hold" (always wait) or "within_limit" (send if the rating allows).
    youth: str = "hold"

    def __post_init__(self) -> None:
        adults = str(self.adults or "").strip().lower()
        self.adults = adults if adults in {"direct", "hold"} else "direct"
        try:
            limit = int(self.monthly_limit)
        except (TypeError, ValueError):
            limit = 0
        self.monthly_limit = limit if limit in {0, 5, 10, 20} else 0
        youth = str(self.youth or "").strip().lower()
        self.youth = youth if youth in {"hold", "within_limit"} else "hold"


@dataclass
class AcrcloudSettings:
    """ACRCloud Identification API (Music / Audio Recognition). Env wins."""

    # Region host, e.g. identify-us-west-2.acrcloud.com — not Broadcast Monitoring.
    host: str = ""
    access_key: str = ""
    access_secret: str = ""


@dataclass
class TheaterSettings:
    """Lobby theater kiosk (open LAN display on a dedicated port)."""

    enabled: bool = False
    # landscape | portrait
    orientation: str = "landscape"
    # everyone | household
    audience: str = "everyone"
    # empty | now_available
    idle_mode: str = "empty"
    # rotator | panelled
    multi_mode: str = "rotator"
    # dynamic | static
    header_mode: str = "dynamic"
    static_label: str = ""
    # Idle carousel interval (seconds).
    rotate_seconds: int = 12


@dataclass
class NetworkSettings:
    """How clients reach this household when they are away.

    ``public_base_url`` is an http(s) origin the owner sets. The home address
    is observed from requests and is not stored here. An invalid value is
    dropped at load so a bad settings file cannot stop startup.

    ``trusted_proxies`` lists the proxies in front (one IP or CIDR each) and
    ``proxy_kind`` says which header they name the visitor in: ``cloudflare``,
    ``forwarded`` or ``none`` (SEC-017, ``web/visitor.py``). Empty means it was
    never chosen; a list on its own then means Cloudflare.
    ``PROJECTIONIST_TRUSTED_PROXIES`` and ``PROJECTIONIST_PROXY_KIND`` override them.
    """

    public_base_url: str = ""
    trusted_proxies: list = field(default_factory=list)
    proxy_kind: str = ""

    def __post_init__(self) -> None:
        from projectionist.public_url import sanitize_stored_public_base_url
        from projectionist.web.rate_limit import normalize_trusted_proxies

        self.public_base_url = sanitize_stored_public_base_url(self.public_base_url)
        from projectionist.web.visitor import normalize_proxy_kind

        self.trusted_proxies = normalize_trusted_proxies(self.trusted_proxies)
        self.proxy_kind = normalize_proxy_kind(self.proxy_kind)


@dataclass
class EngineSettings:
    """Playback engine (ENG-001).

    ``path_mappings`` rewrite Plex ``Part.file`` prefixes onto mounts this
    container can read. Invalid rows are dropped at load so a bad settings
    file cannot take the household offline.
    """

    path_mappings: list = field(default_factory=list)
    # ENG-007. Off until the owner turns on Play through Projectionist.
    play_through_projectionist: bool = False
    # ENG-014. Overnight copies beside the originals. Off until the owner turns it on.
    overnight_copies: bool = False
    copy_budget_bytes: int = 200 * 1024 * 1024 * 1024
    # Owner quality ceiling. Titles above this are listed on the playability report.
    quality_ceiling: str = "1080p"
    # Watch scrubber thumbnails (trickplay): background sprite job default on.
    trickplay_enabled: bool = True

    def __post_init__(self) -> None:
        from projectionist.engine.pathmap import salvage_mappings
        from projectionist.engine.quality import normalize_quality_ceiling

        self.path_mappings = salvage_mappings(self.path_mappings)
        flag = self.play_through_projectionist
        if isinstance(flag, str):
            self.play_through_projectionist = flag.strip().lower() in {"1", "true", "yes", "on"}
        else:
            self.play_through_projectionist = bool(flag)
        self.overnight_copies = _settings_flag(self.overnight_copies, False)
        try:
            budget = int(self.copy_budget_bytes)
        except (TypeError, ValueError):
            budget = 200 * 1024 * 1024 * 1024
        if budget <= 0:
            budget = 200 * 1024 * 1024 * 1024
        self.copy_budget_bytes = budget
        self.quality_ceiling = normalize_quality_ceiling(self.quality_ceiling)
        self.trickplay_enabled = _settings_flag(self.trickplay_enabled, True)


def _settings_flag(value: object, default: bool) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if value is None:
        return default
    return bool(value)


def _preroll_clips(value: object) -> str:
    """A subfolder name under the preroll folder, or empty for the whole folder."""
    raw = str(value or "").strip().replace("\\", "/").strip("/")
    if not raw or raw in {".", ".."}:
        return ""
    parts = [part for part in raw.split("/") if part and part not in {".", ".."}]
    if not parts:
        return ""
    return "/".join(parts[:4])


@dataclass
class PrerollPlaySettings:
    """Play pre-rolls: films that start from the beginning."""

    enabled: bool = True
    clips: str = ""
    members_can_skip: bool = False

    def __post_init__(self) -> None:
        self.enabled = _settings_flag(self.enabled, True)
        self.members_can_skip = _settings_flag(self.members_can_skip, False)
        self.clips = _preroll_clips(self.clips)


@dataclass
class PrerollLiveSettings:
    """Live pre-rolls: only when a movie is starting."""

    enabled: bool = True
    clips: str = ""
    when: str = "film_starts"

    def __post_init__(self) -> None:
        self.enabled = _settings_flag(self.enabled, True)
        self.clips = _preroll_clips(self.clips)
        self.when = "film_starts"


@dataclass
class PrerollSettings:
    """Two independent pre-roll blocks. Play and Live do not share a switch."""

    play: PrerollPlaySettings = field(default_factory=PrerollPlaySettings)
    live: PrerollLiveSettings = field(default_factory=PrerollLiveSettings)

    def __post_init__(self) -> None:
        if isinstance(self.play, Mapping):
            known = {item.name for item in PrerollPlaySettings.__dataclass_fields__.values()}  # type: ignore[attr-defined]
            self.play = PrerollPlaySettings(**{k: v for k, v in self.play.items() if k in known})
        elif not isinstance(self.play, PrerollPlaySettings):
            self.play = PrerollPlaySettings()
        if isinstance(self.live, Mapping):
            known = {item.name for item in PrerollLiveSettings.__dataclass_fields__.values()}  # type: ignore[attr-defined]
            self.live = PrerollLiveSettings(**{k: v for k, v in self.live.items() if k in known})
        elif not isinstance(self.live, PrerollLiveSettings):
            self.live = PrerollLiveSettings()


@dataclass
class WeatherSettings:
    """Weather Channel narration (local TTS) and the optional Windy webcam key."""

    # Off until the owner turns on Weather narration; enabling downloads the voice model.
    narration_enabled: bool = False
    # kokoro (default) | piper (lighter fallback)
    tts_engine: str = "kokoro"
    tts_voice: str = ""
    tts_rate: float = 1.0
    # Windy Webcams API key. Empty = no webcams board.
    windy_api_key: str = ""
    # EXP-015. On until the owner turns headlines off. That also stops the news fetches.
    headlines_enabled: bool = True
    # Youth sessions hide headlines unless the owner allows them.
    youth_headlines: bool = False

    def __post_init__(self) -> None:
        self.headlines_enabled = _settings_flag(self.headlines_enabled, True)
        self.youth_headlines = _settings_flag(self.youth_headlines, False)


NESTED_SETTINGS_TYPES.update(
    {
        "features": FeatureFlags,
        "auth": AuthSettings,
        "seerr": SeerrSettings,
        "tunarr": TunarrSettings,
        "live": LiveSettings,
        "live_ota": LiveOtaSettings,
        "mail": MailSettings,
        "apprise": AppriseSettings,
        "backup": BackupSettings,
        "owner_alerts": OwnerAlertSettings,
        "youth": YouthSettings,
        "requests": RequestSettings,
        "theater": TheaterSettings,
        "acrcloud": AcrcloudSettings,
        "weather": WeatherSettings,
        "preroll": PrerollSettings,
        "engine": EngineSettings,
        "network": NetworkSettings,
    }
)


@dataclass
class Settings:
    plex_url: str = ""
    plex_token: str = ""
    plex_movie_section: str = ""
    plex_tv_section: str = ""
    radarr_url: str = ""
    radarr_api_key: str = ""
    sonarr_url: str = ""
    sonarr_api_key: str = ""
    movies_root: str = "/media/movies"
    tv_root: str = "/media/tv"
    radarr_root_folder: str = "/media/movies"
    sonarr_root_folder: str = "/media/tv"
    radarr_quality_profile_id: int = 1
    sonarr_quality_profile_id: int = 1
    tmdb_api_key: str = ""
    # Off: a saved key is not used. TMDB's terms rule out use with a language model, so
    # only pages nobody's model reads may ask it, and only once the owner turns it on.
    tmdb_enabled: bool = False
    tvdb_api_key: str = ""
    fanart_api_key: str = ""
    opensubtitles_api_key: str = ""
    opensubtitles_username: str = ""
    opensubtitles_password: str = ""
    omdb_api_key: str = ""
    # Long-synopsis idle source: "wikipedia" (default), "omdb", "auto", or "off".
    # Missing/unset → wikipedia. Explicit empty / off / none / disabled → trickle off.
    long_synopsis_source: str = "wikipedia"
    tautulli_url: str = ""
    tautulli_api_key: str = ""
    llm_provider: str = "openai"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_embedding_model: str = "text-embedding-3-small"
    llm_embedding_base_url: str = ""
    onboarding_complete: bool = False
    setup_wizard_pending: bool = False
    # Public household domain for invite URLs and cookie/HSTS guidance.
    household_domain: str = ""
    library_sync_interval_hours: int = 24
    # Preferred local hour (0–23) for daily sync; None = interval-only scheduling.
    library_sync_hour: Optional[int] = None
    # Incremental arrival poll cadence (minutes, allowed 5–60).
    arrivals_poll_minutes: int = 15
    # Per-source arrival toggles & member bell card fan-out.
    arrivals_poll_enabled: bool = True
    arrivals_event_stream: bool = True
    arrivals_arr_poll_enabled: bool = True
    arrivals_new_episode_cards: bool = True
    tv_page_size: int = 500
    library_enrich_workers: int = 6
    sync_reviews_to_plex: bool = True
    # Owner typed-DELETE gate for library removal. True asks; False skips the word.
    # Default stays on until an owner opts out from the dialog or Admin → Libraries.
    ask_delete_confirmation: bool = True
    # TTL for agent-created / movie-night ephemeral Plex collections (hours).
    ephemeral_collection_ttl_hours: int = 168
    # Explicit allowlist: empty keeps all reported repairs owner-approved.
    auto_repair_issue_codes: list[str] = field(default_factory=list)
    webhook_secret: str = ""
    webhook_base_url: str = ""
    plex_webhook_registered_origin: str = ""
    plex_webhook_registered_at: float = 0.0
    # Dual-mode MCP HTTP keys (PROJECTIONIST_MCP_* env).
    mcp_api_key: str = ""
    mcp_full_api_key: str = ""
    # Active-curation scope for the full key: when true, the full MCP key may
    # confirm/execute its own *arr proposals (add/remove). Chosen at key
    # creation (Admin rotate, or env PROJECTIONIST_MCP_FULL_CONFIRM for
    # stdio/CA). Default false → the full key can propose but not self-confirm;
    # a human confirms on the web plane. See review finding H3.
    mcp_full_confirm_enabled: bool = False
    # HTTP MCP is home-network only until the owner turns this on (SEC-024).
    mcp_remote_enabled: bool = False
    # MCP / privacy image CDN sizes (image.tmdb.org/t/p/{size}/…).
    mcp_tmdb_poster_size: str = "w500"
    mcp_tmdb_backdrop_size: str = "w1280"
    features: FeatureFlags = field(default_factory=FeatureFlags)
    auth: AuthSettings = field(default_factory=AuthSettings)
    seerr: SeerrSettings = field(default_factory=SeerrSettings)
    tunarr: TunarrSettings = field(default_factory=TunarrSettings)
    live: LiveSettings = field(default_factory=LiveSettings)
    live_ota: LiveOtaSettings = field(default_factory=LiveOtaSettings)
    mail: MailSettings = field(default_factory=MailSettings)
    apprise: AppriseSettings = field(default_factory=AppriseSettings)
    backup: BackupSettings = field(default_factory=BackupSettings)
    owner_alerts: OwnerAlertSettings = field(default_factory=OwnerAlertSettings)
    youth: YouthSettings = field(default_factory=YouthSettings)
    requests: RequestSettings = field(default_factory=RequestSettings)
    theater: TheaterSettings = field(default_factory=TheaterSettings)
    acrcloud: AcrcloudSettings = field(default_factory=AcrcloudSettings)
    weather: WeatherSettings = field(default_factory=WeatherSettings)
    preroll: PrerollSettings = field(default_factory=PrerollSettings)
    engine: EngineSettings = field(default_factory=EngineSettings)
    network: NetworkSettings = field(default_factory=NetworkSettings)

    def apply_to_environ(self) -> None:
        for env_name, field_name in ENV_TO_FIELD.items():
            value = getattr(self, field_name)
            if value is not None and value != "":
                os.environ[env_name] = str(value)

    @property
    def active_tmdb_key(self) -> str:
        """The TMDB key when the owner has turned TMDB on, else empty."""
        return str(self.tmdb_api_key or "").strip() if self.tmdb_enabled else ""

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "Settings":
        data = _migrate_filler_binds(data)
        known = {field.name for field in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered: Dict[str, Any] = {}
        for key in known:
            if key not in data:
                continue
            value = data[key]
            nested_cls = NESTED_SETTINGS_TYPES.get(key)
            if nested_cls and isinstance(value, Mapping):
                nested_known = {field.name for field in nested_cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
                nested_filtered = {k: v for k, v in value.items() if k in nested_known}
                filtered[key] = nested_cls(**nested_filtered)
            elif key.endswith("_id") and value is not None:
                filtered[key] = int(value)
            elif key == "library_sync_hour":
                if value is None or value == "":
                    filtered[key] = None
                else:
                    hour = int(value)
                    filtered[key] = hour if 0 <= hour <= 23 else None
            elif key == "arrivals_poll_minutes":
                if value is None or value == "":
                    filtered[key] = 15
                else:
                    filtered[key] = max(5, min(60, int(value)))
            elif key in {
                "arrivals_poll_enabled",
                "arrivals_event_stream",
                "arrivals_arr_poll_enabled",
                "arrivals_new_episode_cards",
            }:
                filtered[key] = _settings_flag(value, True)
            elif key == "tmdb_enabled":
                filtered[key] = _settings_flag(value, False)
            elif key in {"webhook_base_url", "plex_webhook_registered_origin"}:
                from projectionist.web.addresses import sanitize_stored_webhook_base_url

                filtered[key] = sanitize_stored_webhook_base_url(str(value or ""))
            elif key == "plex_webhook_registered_at":
                try:
                    filtered[key] = max(0.0, float(value or 0.0))
                except (TypeError, ValueError):
                    filtered[key] = 0.0
            elif key.endswith("_hours") or key in {"tv_page_size", "library_enrich_workers"}:
                filtered[key] = int(value) if value is not None else value
            else:
                filtered[key] = value
        return cls(**filtered)

    @classmethod
    def from_env(cls) -> "Settings":
        values: Dict[str, Any] = {}
        for env_name, field_name in ENV_TO_FIELD.items():
            env_value = resolve_env(env_name)
            if env_value is not None:
                values[field_name] = env_value
        for int_field in (
            "radarr_quality_profile_id",
            "sonarr_quality_profile_id",
            "library_sync_interval_hours",
            "arrivals_poll_minutes",
            "tv_page_size",
            "library_enrich_workers",
        ):
            env_key = FIELD_TO_ENV.get(int_field, "")
            env_value = resolve_env(env_key) if env_key else None
            if env_value is not None:
                values[int_field] = int(env_value)
        return cls.from_mapping(values)

    @classmethod
    def load(cls, path: Path) -> "Settings":
        if not path.exists():
            return cls()
        from projectionist.secrets_crypto import decrypt_settings_mapping

        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_mapping(decrypt_settings_mapping(data, data_dir=path.parent))

    def save(self, path: Path) -> None:
        from projectionist.secrets_crypto import encrypt_settings_mapping

        with _settings_write_lock:
            before = _saved_settings_or_none(path)
            data = asdict(self)
            if before is not None:
                for section in SECTION_OWNED_SETTINGS:
                    data[section] = before[section]
            _mirror_filler_binds_for_rollback(data)
            kept = _keep_file_secrets_over_env(data, before)
            payload = encrypt_settings_mapping(data, data_dir=path.parent)
            _atomic_write_json(path, payload)
        _log_settings_write(before, data, kept=kept)


def _migrate_filler_binds(data: Mapping[str, Any]) -> Mapping[str, Any]:
    """Carry the old ``tunarr.filler_binds`` into ``live.filler_binds``.

    Runs only when the new key has never been written (absent), so an owner who
    clears the list in Admin does not get the old folders back. Nothing is
    removed from the old key.
    """
    live = data.get("live")
    if isinstance(live, Mapping) and "filler_binds" in live:
        return data
    tunarr = data.get("tunarr")
    legacy = tunarr.get("filler_binds") if isinstance(tunarr, Mapping) else None
    if not isinstance(legacy, (list, tuple)) or not legacy:
        return data
    migrated = dict(data)
    migrated["live"] = {**(dict(live) if isinstance(live, Mapping) else {}), "filler_binds": list(legacy)}
    logger.info("Settings: moved %d filler folder(s) from tunarr.filler_binds to live.filler_binds", len(legacy))
    return migrated


def _mirror_filler_binds_for_rollback(data: Dict[str, Any]) -> None:
    """Keep the deprecated ``tunarr.filler_binds`` equal to ``live.filler_binds`` on disk.

    One release of dual-write so rolling back to an image that only knows the
    old key does not lose the owner's folders. Remove the mirror (and the old
    field) after that.
    """
    live = data.get("live") or {}
    tunarr = data.get("tunarr")
    if isinstance(tunarr, dict):
        tunarr["filler_binds"] = list(live.get("filler_binds") or [])


def _saved_settings_or_none(path: Path) -> Optional[Dict[str, Any]]:
    """What settings.json holds now (secrets decrypted), or None when it is absent or unreadable."""
    if not path.exists():
        return None
    try:
        return asdict(Settings.load(path))
    except Exception:  # noqa: BLE001
        logger.debug("Could not read %s before writing it", path, exc_info=True)
        return None


def _secret_env_overrides() -> Dict[str, str]:
    """Top-level secret fields whose value comes from the environment right now."""
    from projectionist.secrets_crypto import SETTINGS_SECRET_FIELDS

    secrets = set(SETTINGS_SECRET_FIELDS)
    out: Dict[str, str] = {}
    for env_name, field_name in ENV_TO_FIELD.items():
        if field_name not in secrets:
            continue
        value = resolve_env(env_name)
        if value is not None:
            out[field_name] = value
    return out


def _keep_file_secrets_over_env(data: Dict[str, Any], before: Optional[Mapping[str, Any]]) -> List[str]:
    """Never write an environment secret into settings.json.

    Writers load the merged settings, where the environment wins for secrets,
    and save the whole object. Without this, any save while a key is set on
    the host copies that key over the one saved in Admin. A secret that still
    equals its environment value keeps the file's own value. A new value the
    owner typed is written as usual. Returns the fields kept.
    """
    kept: List[str] = []
    for field_name, env_value in _secret_env_overrides().items():
        if str(data.get(field_name) or "") != env_value:
            continue
        data[field_name] = (before or {}).get(field_name, "") or ""
        kept.append(field_name)
    return kept


def _settings_writer() -> str:
    """``module:function`` of the code that asked for this write (outside this module)."""
    import inspect

    frame = inspect.currentframe()
    try:
        current = frame.f_back if frame else None
        while current is not None:
            module = str(current.f_globals.get("__name__") or "")
            if module != __name__:
                return f"{module}:{current.f_code.co_name}"
            current = current.f_back
    finally:
        del frame
    return "unknown"


def _log_settings_write(
    before: Optional[Mapping[str, Any]], after: Mapping[str, Any], *, kept: Sequence[str] = ()
) -> None:
    """Name the writer and the changed fields. Names only: values never reach the log."""
    from projectionist.secrets_crypto import SETTINGS_SECRET_FIELDS

    writer = _settings_writer()
    if before is None:
        logger.info("settings.json written by %s (new file)", writer)
        return
    changed = [
        name
        for name in sorted(set(before) | set(after))
        if before.get(name) != after.get(name)
    ]
    if changed:
        logger.info("settings.json written by %s (changed: %s)", writer, ", ".join(changed))
    cleared = [
        name
        for name in SETTINGS_SECRET_FIELDS
        if str(before.get(name) or "").strip() and not str(after.get(name) or "").strip()
    ]
    if cleared:
        logger.warning(
            "settings.json write by %s clears saved secret(s): %s", writer, ", ".join(cleared)
        )
    if kept:
        logger.info(
            "settings.json write by %s kept the saved value of %s (the environment sets it)",
            writer,
            ", ".join(kept),
        )


class SettingsCorruptError(RuntimeError):
    """settings.json exists but cannot be parsed. Callers must not fall back to defaults."""


# Every write of settings.json holds this, so a read-modify-write never interleaves.
_settings_write_lock = threading.RLock()

# Sections written only by ``save_settings_section``. A whole-settings save keeps
# what the file holds for them, whatever the caller loaded earlier.
SECTION_OWNED_SETTINGS = ("backup", "owner_alerts")


def settings_file_readiness(data_dir: Path) -> str | None:
    """None when this process can read, write, and load settings.

    A missing file is fine: first boot uses defaults. An existing file the
    app user cannot use, or a file that does not load, is not ready.
    The reason is a fixed phrase and never includes file contents.
    """
    path = data_dir / "settings.json"
    if not path.exists():
        if os.access(data_dir, os.W_OK):
            return None
        return "settings directory not writable"
    if not os.access(path, os.R_OK):
        return "settings not readable"
    if not os.access(path, os.W_OK):
        return "settings not writable"
    try:
        Settings.load(path)
    except Exception:
        logger.warning("Settings load failed during readiness")
        return "settings load failed"
    return None


def database_file_readiness(path: Path) -> str | None:
    """None when this process can read and write an existing database file."""
    if not path.is_file():
        return None
    if not os.access(path, os.R_OK):
        return "database not readable"
    if not os.access(path, os.W_OK):
        return "database not writable"
    return None


def _atomic_write_json(path: Path, payload: Any) -> None:
    """Write JSON via temp file + fsync + ``os.replace`` so readers never see a partial file.

    settings.json holds secrets (encrypted at rest when a secrets key is
    available), so the file is owner read/write only, like the session secret.
    """
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            logger.debug("Could not chmod %s to 0600 (unsupported filesystem?)", tmp_name)
        # A root docker exec must not leave settings.json owned by root.
        # The entrypoint drops to uid 1000 before the app migrates; this is
        # the backstop when a write still happens as root.
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(tmp_name, 1000, 1000)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load_settings_file_data(data_dir: Path) -> Dict[str, Any]:
    settings_path = data_dir / "settings.json"
    if not settings_path.exists():
        logger.debug("No settings.json at %s; using defaults and env", data_dir)
        return {}
    from projectionist.secrets_crypto import decrypt_settings_mapping

    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        logger.error("Unreadable settings.json at %s: %s", settings_path, error)
        raise SettingsCorruptError(f"settings.json at {settings_path} is unreadable") from error
    if not isinstance(raw, dict):
        logger.error("settings.json at %s is not a JSON object", settings_path)
        raise SettingsCorruptError(f"settings.json at {settings_path} is not a JSON object")
    return decrypt_settings_mapping(raw, data_dir=data_dir)


def _file_field_explicitly_set(file_data: Mapping[str, Any], field_name: str) -> bool:
    if field_name not in file_data:
        return False
    value = file_data[field_name]
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip() != ""
    return True


def load_merged_settings(data_dir: Path) -> Settings:
    """Merge settings.json with environment variables.

    Non-secret fields: values explicitly saved in settings.json take precedence;
    environment variables fill gaps when a field is missing or empty in the file.

    Secret fields (H4 Hybrid): **environment wins when set** and is never written
    back into settings.json as plaintext. File values are used only when env is unset.
    """
    from projectionist.secrets_crypto import SETTINGS_SECRET_FIELDS

    file_data = _load_settings_file_data(data_dir)
    settings = Settings.from_mapping(file_data) if file_data else Settings()
    merged = asdict(settings)
    secret_set = set(SETTINGS_SECRET_FIELDS)
    for env_name, field_name in ENV_TO_FIELD.items():
        env_value = resolve_env(env_name)
        if env_value is None:
            continue
        if field_name in secret_set:
            merged[field_name] = env_value
            logger.debug("Secret field %s taken from env %s (env wins)", field_name, env_name)
            continue
        if _file_field_explicitly_set(file_data, field_name):
            continue
        merged[field_name] = env_value
        logger.debug("Settings field %s filled from env %s", field_name, env_name)
    for int_field in (
        "radarr_quality_profile_id",
        "sonarr_quality_profile_id",
        "library_sync_interval_hours",
        "arrivals_poll_minutes",
        "tv_page_size",
        "library_enrich_workers",
    ):
        env_key = FIELD_TO_ENV.get(int_field, "")
        env_value = resolve_env(env_key) if env_key else None
        if env_value is None:
            continue
        if _file_field_explicitly_set(file_data, int_field):
            continue
        merged[int_field] = int(env_value)
    merged = _apply_tunarr_env_overrides(merged, file_data)
    merged = _apply_acrcloud_env_overrides(merged)
    merged = _apply_media_root_env_overrides(merged)
    return normalize_path_settings(normalize_settings_llm(Settings.from_mapping(merged)))


def _apply_media_root_env_overrides(merged: Dict[str, Any]) -> Dict[str, Any]:
    """TV / movie library roots: branded env wins when set (Docker bind source of truth)."""
    tv = resolve_env("PROJECTIONIST_TV_MEDIA")
    movies = resolve_env("PROJECTIONIST_MOVIE_MEDIA")
    if tv:
        merged["tv_root"] = tv.strip()
        logger.debug("Settings field tv_root taken from env PROJECTIONIST_TV_MEDIA (env wins)")
    if movies:
        merged["movies_root"] = movies.strip()
        logger.debug(
            "Settings field movies_root taken from env PROJECTIONIST_MOVIE_MEDIA (env wins)"
        )
    return merged


def _apply_acrcloud_env_overrides(merged: Dict[str, Any]) -> Dict[str, Any]:
    """H4: ACRCloud host / keys — environment wins when set."""
    nested = dict(merged.get("acrcloud") or {})
    host = resolve_env("PROJECTIONIST_ACRCLOUD_HOST") or resolve_env("ACRCLOUD_HOST")
    key = resolve_env("PROJECTIONIST_ACRCLOUD_ACCESS_KEY") or resolve_env("ACRCLOUD_ACCESS_KEY")
    secret = resolve_env("PROJECTIONIST_ACRCLOUD_ACCESS_SECRET") or resolve_env(
        "ACRCLOUD_ACCESS_SECRET"
    )
    if host:
        nested["host"] = host.strip()
        logger.debug("Secret field acrcloud.host taken from env (env wins)")
    if key:
        nested["access_key"] = key.strip()
        logger.debug("Secret field acrcloud.access_key taken from env (env wins)")
    if secret:
        nested["access_secret"] = secret.strip()
        logger.debug("Secret field acrcloud.access_secret taken from env (env wins)")
    if nested:
        merged["acrcloud"] = nested
    return merged


def _apply_tunarr_env_overrides(
    merged: Dict[str, Any], file_data: Mapping[str, Any]
) -> Dict[str, Any]:
    """Historical hook. Live no longer reads a broadcast URL, image, or ports from the environment."""
    del file_data
    return merged


def secret_field_sources(data_dir: Path) -> Dict[str, str]:
    """Return per-secret source: 'env', 'file', or '' (unset).

    When both env and file are set, reports ``env`` (H4: env wins at runtime).
    """
    # Read raw file (may be ciphertext) only to detect presence — decrypt for emptiness.
    settings_path = data_dir / "settings.json"
    raw_file: Dict[str, Any] = {}
    if settings_path.exists():
        try:
            raw_file = json.loads(settings_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raw_file = {}
    file_data = _load_settings_file_data(data_dir)
    sources: Dict[str, str] = {}
    secret_fields = (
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
    for field in secret_fields:
        env_key = FIELD_TO_ENV.get(field, "")
        env_set = bool(env_key and resolve_env(env_key) is not None)
        file_set = _file_field_explicitly_set(file_data, field) or (
            field in raw_file and str(raw_file.get(field) or "").strip() != ""
        )
        if env_set:
            sources[field] = "env"
        elif file_set:
            sources[field] = "file"
        else:
            sources[field] = ""
    return sources


def migrate_plaintext_settings_secrets(data_dir: Path) -> bool:
    """Encrypt any plaintext secrets already on disk (boot migration). Returns True if rewritten."""
    from projectionist.secrets_crypto import (
        encrypt_settings_mapping,
        mapping_needs_secret_migration,
    )

    path = data_dir / "settings.json"
    if not path.exists():
        return False
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    if not isinstance(raw, dict) or not mapping_needs_secret_migration(raw):
        return False
    encrypted = encrypt_settings_mapping(raw, data_dir=data_dir)
    _atomic_write_json(path, encrypted)
    logger.info("Migrated plaintext settings secrets to encrypted-at-rest form in %s", path)
    return True


def save_settings(data_dir: Path, settings: Settings) -> Path:
    path = data_dir / "settings.json"
    settings.save(path)
    return path


def save_settings_section(data_dir: Path, section: str, values: Mapping[str, Any]) -> Dict[str, Any]:
    """Lay ``values`` over one section of settings.json and leave the rest of the file as it is.

    For the sections in ``SECTION_OWNED_SETTINGS``, which only their own Admin route
    changes. Nothing else is loaded, defaulted, or merged with the environment, and
    the read and the write happen under the settings write lock. Returns the section
    as saved (checked by its dataclass).
    """
    if section not in SECTION_OWNED_SETTINGS:
        raise ValueError(f"{section} is not saved on its own")
    path = data_dir / "settings.json"
    with _settings_write_lock:
        raw: Dict[str, Any] = {}
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise SettingsCorruptError(f"settings.json at {path} is unreadable") from error
            if not isinstance(raw, dict):
                raise SettingsCorruptError(f"settings.json at {path} is not a JSON object")
        current = raw.get(section)
        laid = {**(current if isinstance(current, dict) else {}), **dict(values)}
        saved = asdict(getattr(Settings.from_mapping({section: laid}), section))
        raw[section] = saved
        _atomic_write_json(path, raw)
    logger.info("settings.json written by %s (changed: %s)", _settings_writer(), section)
    return saved


def _env_bool(name: str) -> bool | None:
    """Return True/False when env is set, else None (unset).

    Branded ``PROJECTIONIST_*`` names via envcompat.
    """
    from projectionist.envcompat import env_bool

    return env_bool(name)


def household_profile_name(settings: Settings | None = None) -> str:
    flags = getattr(settings, "features", None) if settings is not None else None
    raw = str(getattr(flags, "household_profile", "private") or "private").strip().lower()
    return "public" if raw == "public" else "private"


def invite_required_for_new_users(settings: Settings | None = None) -> bool:
    """True when new Plex/OIDC identities must redeem a valid invite.

    Public Household always requires an invite. Private Household may open join
    only with ``PROJECTIONIST_ALLOW_OPEN_JOIN=1`` plus ``open_auto_provision``
    (or ``invite_only`` off).
    """
    flags = getattr(settings, "features", None) if settings is not None else None
    if flags is None:
        return False
    if not bool(getattr(flags, "multi_user_enabled", False)):
        return False
    if household_profile_name(settings) == "public":
        return True
    allow_open = _env_bool("PROJECTIONIST_ALLOW_OPEN_JOIN")
    if allow_open and bool(getattr(flags, "open_auto_provision", False)):
        return False
    if bool(getattr(flags, "open_auto_provision", False)) and not allow_open:
        return bool(getattr(flags, "invite_only", True))
    return bool(getattr(flags, "invite_only", True))
