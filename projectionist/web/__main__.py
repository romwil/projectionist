"""Uvicorn entry point — main app, plus Lobby theater and the app door when enabled."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# Hostnames that resolve to the local loopback interface only.
_LOOPBACK_HOSTNAMES = frozenset({"localhost", "ip6-localhost"})

# Bare uvicorn (QA :8790 has no Caddy) must drop Slowloris / incomplete clients.
UVICORN_TIMEOUT_KEEP_ALIVE = 5
UVICORN_H11_MAX_INCOMPLETE_EVENT_SIZE = 16 * 1024


def resolve_host() -> str:
    """Bind host for the server.

    Defaults to ``0.0.0.0`` so the container port mapping works out of the box
    on Docker / Unraid (the app must listen on all interfaces *inside* the
    container). Operators running bare-metal can restrict exposure by setting
    ``HOST`` (uvicorn convention) or ``PROJECTIONIST_HOST`` to e.g. ``127.0.0.1``.
    """
    from projectionist.envcompat import branded_env

    host = (os.environ.get("HOST") or branded_env("HOST") or "").strip()
    return host or "0.0.0.0"


def resolve_theater_port() -> int:
    from projectionist.theater import DEFAULT_THEATER_PORT

    raw = (os.environ.get("PROJECTIONIST_THEATER_PORT") or "").strip()
    try:
        return int(raw) if raw else DEFAULT_THEATER_PORT
    except ValueError:
        return DEFAULT_THEATER_PORT


def resolve_app_door_port() -> int:
    from projectionist.web.app_door import resolve_app_door_port as _resolve

    return _resolve()


def _is_loopback_host(host: str) -> bool:
    normalized = (host or "").strip().lower()
    if normalized in _LOOPBACK_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def bind_exposed_without_auth(host: str, *, multi_user_enabled: bool) -> bool:
    """True when the server will listen beyond loopback with no login gate.

    In single-owner mode (multi-user disabled) there is no authentication, so
    anyone who can reach the port gets full admin. Binding that to a
    non-loopback interface is the exposure called out by SECURITY.md S3 /
    review finding C2. Returns ``False`` for loopback binds or when multi-user
    auth is enabled.
    """
    return not _is_loopback_host(host) and not multi_user_enabled


def _multi_user_enabled() -> bool:
    """Best-effort read of the auth posture for the startup warning.

    Never raises: a config problem must not stop the server from booting.
    """
    try:
        from projectionist.config_store import load_merged_settings

        data_dir = Path(os.environ.get("DATA_DIR", "/config"))
        return bool(load_merged_settings(data_dir).features.multi_user_enabled)
    except Exception:  # pragma: no cover - defensive; warning is advisory only
        logger.debug("Could not resolve auth posture for exposure check", exc_info=True)
        return False


def _env_flag(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in {"1", "true", "yes"}


def app_door_listener_enabled() -> bool:
    from projectionist.web.app_door import app_door_enabled

    return app_door_enabled()


def lobby_theater_enabled() -> bool:
    """True when the owner turned on Admin → Lobby (``theater.enabled``).

    The theater port is unauthenticated, so a fresh install does not listen on
    it. ``PROJECTIONIST_THEATER_DISABLE=1`` forces it off. A config problem
    keeps it off rather than stopping the main server from booting.
    """
    if _env_flag("PROJECTIONIST_THEATER_DISABLE"):
        return False
    try:
        from projectionist.config_store import load_merged_settings

        data_dir = Path(os.environ.get("DATA_DIR", "/config"))
        return bool(load_merged_settings(data_dir).theater.enabled)
    except Exception:  # pragma: no cover - defensive
        logger.debug("Could not read Lobby setting; theater stays off", exc_info=True)
        return False


def warn_if_exposed_without_auth(host: str, port: int) -> None:
    if bind_exposed_without_auth(host, multi_user_enabled=_multi_user_enabled()):
        logger.warning(
            "Projectionist is binding to %s:%s with authentication DISABLED "
            "(single-owner mode): anyone who can reach this port has full admin "
            "access. To harden, set HOST=127.0.0.1 (or PROJECTIONIST_HOST), put "
            "Projectionist behind an authenticating reverse proxy, or enable "
            "multi-user auth. See SECURITY.md (S3).",
            host,
            port,
        )


def _uvicorn_config(app: str, *, host: str, port: int, log_level: str):
    import uvicorn

    return uvicorn.Config(
        app,
        host=host,
        port=port,
        reload=False,
        log_level=log_level,
        proxy_headers=False,  # PeerMiddleware applies the same rule and keeps the peer
        timeout_keep_alive=UVICORN_TIMEOUT_KEEP_ALIVE,
        h11_max_incomplete_event_size=UVICORN_H11_MAX_INCOMPLETE_EVENT_SIZE,
    )


def _theater_app():
    from projectionist.theater.app import create_theater_app
    from projectionist.web.jobs import get_job_manager

    data_dir = Path(os.environ.get("DATA_DIR", "/config"))
    manager = get_job_manager()

    def settings_factory():
        from projectionist.config_store import load_merged_settings

        return load_merged_settings(data_dir)

    return create_theater_app(
        data_dir=data_dir,
        db_factory=lambda: manager.db,
        settings_factory=settings_factory,
    )


def _side_config(app, *, host: str, port: int, log_level: str):
    import uvicorn

    return uvicorn.Config(
        app,
        host=host,
        port=port,
        reload=False,
        log_level=log_level,
        proxy_headers=False,
        timeout_keep_alive=UVICORN_TIMEOUT_KEEP_ALIVE,
        h11_max_incomplete_event_size=UVICORN_H11_MAX_INCOMPLETE_EVENT_SIZE,
    )


async def _serve_dual(*, host: str, main_port: int, theater_port: int, log_level: str) -> None:
    import uvicorn

    from projectionist.web.jobs import get_job_manager

    # Ensure job manager / DB exist before theater binds (shared DATA_DIR).
    get_job_manager()
    theater_app = _theater_app()

    main_config = _uvicorn_config(
        "projectionist.web.app:app",
        host=host,
        port=main_port,
        log_level=log_level,
    )
    theater_config = _side_config(theater_app, host=host, port=theater_port, log_level=log_level)
    main_server = uvicorn.Server(main_config)
    theater_server = uvicorn.Server(theater_config)
    logger.info(
        "Lobby theater listening on %s:%s (LAN-only gate; never publish via public proxy)",
        host,
        theater_port,
    )
    await asyncio.gather(main_server.serve(), theater_server.serve())


async def _serve_listeners(
    *,
    host: str,
    main_port: int,
    log_level: str,
    theater_port: int | None = None,
    app_door_port: int | None = None,
) -> None:
    import uvicorn

    from projectionist.web.app_door import create_app_door
    from projectionist.web.jobs import get_job_manager

    get_job_manager()
    servers = [
        uvicorn.Server(
            _uvicorn_config(
                "projectionist.web.app:app",
                host=host,
                port=main_port,
                log_level=log_level,
            )
        )
    ]
    if theater_port is not None:
        theater_app = _theater_app()
        logger.info(
            "Lobby theater listening on %s:%s (LAN-only gate; never publish via public proxy)",
            host,
            theater_port,
        )
        servers.append(
            uvicorn.Server(
                _side_config(theater_app, host=host, port=theater_port, log_level=log_level)
            )
        )
    if app_door_port is not None:
        door = create_app_door()
        logger.info(
            "App door listening on %s:%s (bearer only; never publish on a tunnel)",
            host,
            app_door_port,
        )
        servers.append(
            uvicorn.Server(
                _side_config(door, host=host, port=app_door_port, log_level=log_level)
            )
        )
    await asyncio.gather(*(server.serve() for server in servers))


def main() -> None:
    import uvicorn

    from projectionist.config_store import load_dotenv_file
    from projectionist.envcompat import skip_dotenv
    from projectionist.logging_config import configure_logging

    if not skip_dotenv():
        load_dotenv_file()

    level = configure_logging()
    host = resolve_host()
    port = int(os.environ.get("PORT", "8788"))
    theater_port = resolve_theater_port()
    app_door_port = resolve_app_door_port()
    log_level = logging.getLevelName(level).lower()
    warn_if_exposed_without_auth(host, port)
    theater_on = lobby_theater_enabled()
    door_on = app_door_listener_enabled()

    if not theater_on:
        logger.info(
            "Lobby theater is off; turn it on under Admin → Lobby and restart to listen on :%s",
            theater_port,
        )
    if not door_on:
        logger.info(
            "App door is off; the owner turns it on after its checks pass. It is not mapped until then (:%s)",
            app_door_port,
        )

    from projectionist.web.bonjour import start_bonjour

    start_bonjour(port=app_door_port if door_on else port)

    if not theater_on and not door_on:
        uvicorn.run(
            "projectionist.web.app:app",
            host=host,
            port=port,
            reload=False,
            log_level=log_level,
            proxy_headers=False,  # PeerMiddleware applies the same rule and keeps the peer
            timeout_keep_alive=UVICORN_TIMEOUT_KEEP_ALIVE,
            h11_max_incomplete_event_size=UVICORN_H11_MAX_INCOMPLETE_EVENT_SIZE,
        )
        return

    if theater_on and not door_on:
        try:
            asyncio.run(
                _serve_dual(
                    host=host,
                    main_port=port,
                    theater_port=theater_port,
                    log_level=log_level,
                )
            )
        except OSError as exc:
            logger.error(
                "Failed to bind dual servers (main=%s theater=%s): %s",
                port,
                theater_port,
                exc,
            )
            raise
        return

    try:
        asyncio.run(
            _serve_listeners(
                host=host,
                main_port=port,
                log_level=log_level,
                theater_port=theater_port if theater_on else None,
                app_door_port=app_door_port,
            )
        )
    except OSError as exc:
        logger.error(
            "Failed to bind listeners (main=%s theater=%s app_door=%s): %s",
            port,
            theater_port if theater_on else "off",
            app_door_port,
            exc,
        )
        raise


if __name__ == "__main__":
    main()
