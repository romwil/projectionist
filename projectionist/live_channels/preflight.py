"""Live Channels enable-wizard preflight checks."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import shutil


_MIN_FREE_BYTES = 1_200_000_000


def disk_free_bytes(path: Path | str | None = None) -> int | None:
    try:
        return int(shutil.disk_usage(Path(path or ".")).free)
    except OSError:
        return None


def run_preflight(
    settings: Any,
    *,
    data_dir: Optional[Path | str] = None,
    owner_confirmed_plex_pass: Optional[bool] = None,
) -> Dict[str, Any]:
    """Return structured preflight checklist for the owner enable flow."""
    features = getattr(settings, "features", None)
    enabled = bool(getattr(features, "live_channels_enabled", False))

    free = disk_free_bytes(data_dir or Path.cwd())
    disk_ok = free is None or free >= _MIN_FREE_BYTES
    disk_check = {
        "id": "disk_space",
        "ok": disk_ok,
        "soft": True,
        "label": "Disk space",
        "message": (
            "Could not measure free disk."
            if free is None
            else f"{free // (1024 * 1024)} MB free."
        ),
        "free_bytes": free,
    }

    plex_url = str(getattr(settings, "plex_url", "") or "").strip()
    plex_token = str(getattr(settings, "plex_token", "") or "").strip()
    plex_reachable = False
    plex_message = "Plex URL and token are not configured."
    if plex_url and plex_token:
        try:
            from projectionist.connectors.plex import PlexClient

            client = PlexClient(plex_url, plex_token)
            machine_id, friendly = client.server_identity()
            plex_reachable = True
            plex_message = f"Plex reachable — {friendly or machine_id or 'server'}."
        except Exception as error:  # noqa: BLE001
            plex_message = f"Plex not reachable: {error}"[:200]

    plex_check = {
        "id": "plex_reachable",
        "ok": plex_reachable,
        "soft": False,
        "label": "Plex reachable",
        "message": plex_message,
    }

    # Live plays in Projectionist, so Plex Pass (needed only for Plex's own
    # Live TV) is no longer on the checklist. The argument stays for old callers.
    del owner_confirmed_plex_pass

    from projectionist.live_channels.native_schedule import schedule_has_channels

    lineup_ready = schedule_has_channels(settings)
    lineup_check = {
        "id": "lineup",
        "ok": True,
        "soft": True,
        "label": "Lineup",
        "message": (
            "Channels are saved in Projectionist."
            if lineup_ready
            else "No lineup saved yet. Create a channel when you are ready."
        ),
    }

    gpu_check = {
        "id": "gpu",
        "ok": True,
        "soft": True,
        "label": "GPU (optional)",
        "message": (
            "Soft-transcode without a GPU is fine for a single stream. "
            "Multi-stream or heavy libraries may need GPU later — not a hard block."
        ),
    }

    checks: List[Dict[str, Any]] = [
        disk_check,
        plex_check,
        lineup_check,
        gpu_check,
    ]
    hard_failures = [c for c in checks if not c["ok"] and not c.get("soft")]
    ready = not hard_failures and plex_check["ok"]

    return {
        "ok": ready,
        "ready": ready,
        "live_channels_enabled": enabled,
        "checks": checks,
        "summary": (
            "Preflight looks good — you can continue."
            if ready
            else "Fix the failing required checks before publishing channels."
        ),
    }


def _docker_message(orch: bool, sock: Dict[str, Any] | bool, *, byo_url: bool = False) -> str:
    if isinstance(sock, bool):
        socket_ok = sock
        present = sock
        err = None if sock else "not_found"
    else:
        socket_ok = bool(sock.get("accessible"))
        present = bool(sock.get("present"))
        err = sock.get("error")
    if orch and socket_ok:
        return "Docker orchestration is on and a socket is available."
    if byo_url and orch and not socket_ok:
        return (
            "Tunarr URL is set (BYO path OK). Managed Docker cannot use the socket "
            "yet — skip Start engine, or fix socket group access (--group-add)."
        )
    if socket_ok and not orch:
        return (
            "Docker socket is present, but orchestration is off. "
            "Enable it in settings or set PROJECTIONIST_DOCKER_ORCHESTRATION=1."
        )
    if orch and present and err == "permission_denied":
        return (
            "Orchestration is on, but the Docker socket is not accessible "
            "(permission denied for the app user). Recreate with --group-add "
            "matching the sock group (Unraid: 281), or use a BYO Tunarr URL "
            "and skip Start engine — Propose starters still works when Tunarr is up."
        )
    if orch and present and not socket_ok:
        detail = err or "inaccessible"
        return (
            f"Orchestration is on, but the Docker socket is {detail} — "
            "use a BYO Tunarr URL or fix socket access."
        )
    if orch and not socket_ok:
        return "Orchestration is on, but no Docker socket was found — use a BYO Tunarr URL."
    return "No Docker socket; Live Channels can still use a BYO Tunarr URL."
