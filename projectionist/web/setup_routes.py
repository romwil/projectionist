"""Setup wizard, settings, and connection-test HTTP routes.

Registered via ``register_setup_routes`` so app.py stays the composition root.
"""


def register_setup_routes(app):
    """Attach setup / settings / test routes to the FastAPI app."""
    from typing import Any, Dict, List, Optional

    from fastapi import APIRouter, Depends, HTTPException, Request, Response
    from pydantic import BaseModel, Field

    import projectionist.web.app as app_mod
    from projectionist import security_audit as sa
    from projectionist.web.setup import (
        merge_live_settings_payload,
        merge_youth_settings_payload,
        merge_requests_settings_payload,
        preserve_apprise_security_notices,
        preserve_arrivals_settings,
        preserve_tmdb_switch,
        preserve_backup_settings,
        preserve_engine_settings,
        preserve_mcp_remote,
        preserve_network_settings,
        preserve_require_totp,
    )

    ANTHROPIC_MODEL_OPTIONS = app_mod.ANTHROPIC_MODEL_OPTIONS
    DATA_DIR = app_mod.DATA_DIR
    LLM_MODEL_DEFAULTS = app_mod.LLM_MODEL_DEFAULTS
    LLM_PROVIDER_DEFAULTS = app_mod.LLM_PROVIDER_DEFAULTS
    McpKeyWhichPayload = app_mod.McpKeyWhichPayload
    PlexClient = app_mod.PlexClient
    REVEALABLE_SECRET_FIELDS = app_mod.REVEALABLE_SECRET_FIELDS
    RevealSecretPayload = app_mod.RevealSecretPayload
    Settings = app_mod.Settings
    SettingsPayload = app_mod.SettingsPayload
    TestPayload = app_mod.TestPayload
    _db = app_mod._db
    _mask_settings = app_mod._mask_settings
    _normalize_mcp_image_sizes = app_mod._normalize_mcp_image_sizes
    _resolve_test_payload = app_mod._resolve_test_payload
    _secret_hint = app_mod._secret_hint
    _settings = app_mod._settings
    _validate_distinct_mcp_keys = app_mod._validate_distinct_mcp_keys
    asdict = app_mod.asdict
    build_certifications_status = app_mod.build_certifications_status
    build_setup_status = app_mod.build_setup_status
    build_wizard_status = app_mod.build_wizard_status
    has_usable_session_secret = app_mod.has_usable_session_secret
    invalidate_certifications_on_settings_change = (
        app_mod.invalidate_certifications_on_settings_change
    )
    logger = app_mod.logger
    merge_secret_fields = app_mod.merge_secret_fields
    merge_theater_settings_payload = app_mod.merge_theater_settings_payload
    preserve_omitted_ask_delete_confirmation = app_mod.preserve_omitted_ask_delete_confirmation
    normalize_path_settings = app_mod.normalize_path_settings
    normalize_plex_type = app_mod.normalize_plex_type
    normalize_settings_llm = app_mod.normalize_settings_llm
    complete_service_test = app_mod.complete_service_test

    def _finish_test(service: str, payload: TestPayload, result: Dict[str, Any], **extra: Any) -> None:
        complete_service_test(
            _db(),
            app_mod.DATA_DIR,
            service,
            payload.model_dump(),
            ok=bool(result.get("ok")),
            **extra,
        )
    require_role = app_mod.require_role
    resolve_radarr_root_folder = app_mod.resolve_radarr_root_folder
    resolve_sonarr_root_folder = app_mod.resolve_sonarr_root_folder
    save_settings = app_mod.save_settings
    secret_field_sources = app_mod.secret_field_sources
    secrets = app_mod.secrets
    set_session_cookie = app_mod.set_session_cookie
    sync_settings_to_db = app_mod.sync_settings_to_db
    test_fanart = app_mod.test_fanart
    test_opensubtitles = app_mod.test_opensubtitles
    test_llm = app_mod.test_llm
    test_plex = app_mod.test_plex
    test_radarr = app_mod.test_radarr
    test_seerr = app_mod.test_seerr
    test_sonarr = app_mod.test_sonarr
    test_tautulli = app_mod.test_tautulli
    test_tmdb = app_mod.test_tmdb
    test_tunarr = app_mod.test_tunarr

    router = APIRouter(tags=["setup"])

    @router.get("/api/setup/status")
    def setup_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        del user
        return build_setup_status(_settings(), _db())

    class SetupCommitPayload(BaseModel):
        profile: str = Field(min_length=3, max_length=16)
        username: str = Field(min_length=2, max_length=80)
        password: str = Field(min_length=8, max_length=256)
        household_domain: str = ""
        trust_proxy: bool = False
        proxy_kind: str = Field(default="", max_length=20)
        allow_access_requests: Optional[bool] = None
        invite_only: Optional[bool] = None
        plex_url: str = ""
        plex_token: str = ""

    @router.post("/api/setup/unlock")
    async def setup_unlock(request: Request):
        """Accept the container owner passcode and unlock this browser for setup."""
        from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

        from projectionist.web.rate_limit import enforce_rate_limit
        from projectionist.web.setup_lock import (
            MISMATCH_DETAIL,
            UNSET_DETAIL,
            issue_setup_unlock,
            lock_page_html,
            passcode_configured,
            passcode_matches,
            set_setup_unlock_cookie,
        )

        from projectionist.web.auth import has_real_owner
        from projectionist.web.addresses import public_address_configured
        from projectionist.web.ingress import SETUP_EXTERNAL_DETAIL, request_is_external

        if has_real_owner(_db()):
            raise HTTPException(status_code=404, detail="Not found")
        if public_address_configured() and request_is_external(request):
            raise HTTPException(status_code=403, detail=SETUP_EXTERNAL_DETAIL)
        enforce_rate_limit(request, bucket="setup-unlock", limit=10, window_seconds=60.0)
        content_type = (request.headers.get("content-type") or "").lower()
        wants_json = "application/json" in content_type
        if wants_json:
            try:
                body = await request.json()
            except Exception:  # noqa: BLE001
                body = {}
            passcode = str((body or {}).get("passcode") or "")
        else:
            form = await request.form()
            passcode = str(form.get("passcode") or "")

        if not passcode_configured():
            if wants_json:
                raise HTTPException(status_code=403, detail=UNSET_DETAIL)
            return HTMLResponse(
                lock_page_html(configured=False, error=UNSET_DETAIL),
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )
        if not passcode_matches(passcode):
            if wants_json:
                raise HTTPException(status_code=401, detail=MISMATCH_DETAIL)
            return HTMLResponse(
                lock_page_html(configured=True, error=MISMATCH_DETAIL),
                status_code=401,
                headers={"Cache-Control": "no-store"},
            )

        raw = issue_setup_unlock(_db())
        if wants_json:
            response = JSONResponse({"ok": True})
        else:
            response = RedirectResponse("/setup", status_code=303)
        set_setup_unlock_cookie(response, raw, request)
        return response

    @router.get("/api/setup/handshake")
    def setup_handshake_get(request: Request) -> Dict[str, Any]:
        from projectionist.web.setup_mode import handshake_payload

        return handshake_payload(request, _db(), persist=True)

    @router.post("/api/setup/handshake")
    def setup_handshake_post(request: Request) -> Dict[str, Any]:
        from projectionist.web.setup_mode import handshake_payload

        return handshake_payload(request, _db(), persist=True)

    @router.post("/api/setup/commit")
    def setup_commit_endpoint(
        payload: SetupCommitPayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        from projectionist.web.setup_mode import commit_setup

        result = commit_setup(
            request,
            _db(),
            _settings(),
            DATA_DIR,
            profile=payload.profile,
            username=payload.username,
            password=payload.password,
            household_domain=payload.household_domain,
            trust_proxy=payload.trust_proxy,
            proxy_kind=payload.proxy_kind,
            allow_access_requests=payload.allow_access_requests,
            invite_only=payload.invite_only,
            plex_url=payload.plex_url,
            plex_token=payload.plex_token,
        )
        set_session_cookie(response, str(result["user"]["id"]), request, db=_db())
        if result.get("plex_bound"):
            from projectionist.web.webhooks import auto_configure_plex_webhook

            auto_configure_plex_webhook(_settings(), DATA_DIR, request=request)
        return result

    @router.get("/api/setup/wizard")
    def setup_wizard() -> Dict[str, Any]:
        return build_wizard_status(_settings(), _db())

    @router.get("/api/setup/certifications")
    def setup_certifications() -> Dict[str, Any]:
        return build_certifications_status(_db(), DATA_DIR)

    @router.get("/api/setup/llm-providers")
    def llm_providers() -> Dict[str, Any]:
        from projectionist.telemetry.llm_usage import model_price_row

        return {
            "base_urls": LLM_PROVIDER_DEFAULTS,
            "models": LLM_MODEL_DEFAULTS,
            "anthropic_models": list(ANTHROPIC_MODEL_OPTIONS),
            "anthropic_model_rows": [model_price_row(m) for m in ANTHROPIC_MODEL_OPTIONS],
        }

    @router.get("/api/settings")
    def get_settings(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        del user
        return _mask_settings(_settings())

    @router.post("/api/settings/secrets/reveal")
    def reveal_settings_secret(
        payload: RevealSecretPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        """Owner-only plaintext for one connection secret. Never logged."""
        field = str(payload.field or "").strip()
        if field not in REVEALABLE_SECRET_FIELDS:
            raise HTTPException(status_code=400, detail="Unknown or non-revealable secret field")
        settings = _settings()
        if field == "seerr.api_key":
            value = str(settings.seerr.api_key or "").strip()
        else:
            value = str(getattr(settings, field, "") or "").strip()
        if not value:
            raise HTTPException(status_code=404, detail="Secret is not configured")
        # Intentionally no logger call with *value* — the audit row names the field only.
        sa.audit(_db(), sa.SECRET_REVEAL, actor_id=user.id, field=field)
        return {"field": field, "value": value}

    @router.put("/api/settings")
    def put_settings(
        payload: SettingsPayload,
        request: Request,
        response: Response,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        settings_path = DATA_DIR / "settings.json"
        before = Settings.load(settings_path)
        existing = _settings()
        merged = merge_secret_fields(payload.model_dump(), existing)
        merge_theater_settings_payload(payload, existing, merged)
        merge_youth_settings_payload(payload, existing, merged)
        merge_requests_settings_payload(payload, existing, merged)
        merge_live_settings_payload(payload, existing, merged)
        preserve_omitted_ask_delete_confirmation(payload, existing, merged)
        preserve_arrivals_settings(payload, existing, merged)
        preserve_tmdb_switch(payload, existing, merged)
        preserve_engine_settings(payload, existing, merged)
        preserve_network_settings(payload, existing, merged)
        preserve_backup_settings(existing, merged)
        preserve_apprise_security_notices(payload, existing, merged)
        preserve_require_totp(payload, existing, merged)
        preserve_mcp_remote(payload, existing, merged)
        # Live Antenna's switch is owned by Admin → Live; a save that leaves it out keeps it.
        _features_sent = getattr(getattr(payload, "features", None), "model_fields_set", set()) or set()
        if isinstance(merged.get("features"), dict):
            from dataclasses import fields as _feature_fields
            from projectionist.config_store import FeatureFlags

            for _flag in _feature_fields(FeatureFlags):
                if _flag.name not in _features_sent:
                    merged["features"][_flag.name] = getattr(existing.features, _flag.name)
        settings = _normalize_mcp_image_sizes(
            normalize_path_settings(normalize_settings_llm(Settings.from_mapping(merged)))
        )
        _validate_distinct_mcp_keys(settings)
        from projectionist.web.addresses import stored_public_base_url
        from projectionist.web.ingress import LOGIN_STAYS_ON_DETAIL

        feature_payload = getattr(payload, "features", None)
        feature_fields = getattr(feature_payload, "model_fields_set", set()) or set()
        turning_login_off = (
            existing.features.multi_user_enabled
            and "multi_user_enabled" in feature_fields
            and not bool(getattr(feature_payload, "multi_user_enabled", True))
        )
        if turning_login_off and (
            stored_public_base_url(existing) or stored_public_base_url(settings)
        ):
            raise HTTPException(status_code=400, detail=LOGIN_STAYS_ON_DETAIL)
        if (
            existing.auth.plex_login_enabled
            and not settings.auth.plex_login_enabled
        ):
            owner_row = _db().get_user(user.id)
            has_password = bool(owner_row and str(owner_row["password_hash"] or ""))
            has_totp = bool(owner_row and int(owner_row["totp_confirmed"] or 0))
            if not (_db().user_has_passkey(user.id) or (has_password and has_totp)):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "To turn this off, first add a passkey, or a password with a "
                        "sign-in code, to your own account."
                    ),
                )
        if existing.auth.passkeys_enabled and not settings.auth.passkeys_enabled:
            owner_row = _db().get_user(user.id)
            has_password = bool(owner_row and str(owner_row["password_hash"] or ""))
            has_totp = bool(owner_row and int(owner_row["totp_confirmed"] or 0))
            plex_still_on = bool(settings.auth.plex_login_enabled)
            if not plex_still_on and not (has_password and has_totp):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Keep passkeys on, or add a password with a sign-in code, "
                        "so you can still get in."
                    ),
                )
        if settings.features.multi_user_enabled and not has_usable_session_secret(DATA_DIR):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Cannot enable multi-user auth without a strong session secret. "
                    "Set PROJECTIONIST_SESSION_SECRET "
                    "to a long random value (not the development default), or remove that "
                    "env var so Projectionist can generate one under DATA_DIR."
                ),
            )
        wizard_status = build_wizard_status(settings, _db())
        if not settings.onboarding_complete and wizard_status["onboarding_complete"]:
            settings = Settings.from_mapping({**asdict(settings), "onboarding_complete": True})
        invalidate_certifications_on_settings_change(_db(), before, settings, payload.model_dump())
        save_settings(DATA_DIR, settings)
        sync_settings_to_db(_db(), settings)
        changed = sa.changed_setting_names(asdict(existing), asdict(settings))
        if changed:
            sa.audit(_db(), sa.SETTINGS_SAVE, actor_id=user.id, fields=changed)
        try:
            from projectionist.theater.hub import get_theater_hub

            get_theater_hub().notify_settings_changed()
        except RuntimeError:
            pass
        except Exception:  # noqa: BLE001
            logger.debug("theater settings notify skipped", exc_info=True)
        # Disable→re-enable should re-nudge; clear once-ever dedupe when Live turns off.
        before_live = bool(getattr(before.features, "live_channels_enabled", False))
        after_live = bool(getattr(settings.features, "live_channels_enabled", False))
        if before_live and not after_live:
            try:
                from projectionist.live_channels.nudges import reset_live_channels_ready_nudge

                reset_live_channels_ready_nudge(_db())
            except Exception:  # noqa: BLE001
                logger.debug("Live Channels ready-nudge reset skipped", exc_info=True)
        # Seed the env-injected owner the moment multi-user is turned on, so there
        # is no window for a LAN neighbor to race the first login (H2).
        if settings.features.multi_user_enabled:
            try:
                from projectionist.web.auth import seed_env_owner

                seed_env_owner(_db())
            except Exception:  # noqa: BLE001
                logger.exception("Owner seeding after settings update failed (continuing)")
            # Without an env owner, bind the first owner sign-in to this browser (SEC-008).
            from projectionist.web.auth import has_real_owner
            from projectionist.web.owner_claim import issue_owner_claim, set_owner_claim_cookie

            if not has_real_owner(_db()):
                set_owner_claim_cookie(response, issue_owner_claim(_db()), request)
        plex_fields_provided = (
            ("plex_token" in payload.model_fields_set and bool(str(payload.plex_token or "").strip()))
            or (settings.plex_url != existing.plex_url)
            or (settings.plex_token != existing.plex_token)
        )
        if plex_fields_provided and settings.plex_url and settings.plex_token:
            from projectionist.web.webhooks import auto_configure_plex_webhook

            auto_configure_plex_webhook(settings, DATA_DIR, request=request)
            settings = _settings()
        return _mask_settings(settings)

    class AskDeleteConfirmationPayload(BaseModel):
        ask_delete_confirmation: bool

    @router.get("/api/settings/ask-delete-confirmation")
    def get_ask_delete_confirmation(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        """Owner-only typed-DELETE preference. Missing installs still ask."""
        del user
        settings = _settings()
        return {"ask_delete_confirmation": bool(getattr(settings, "ask_delete_confirmation", True))}

    @router.put("/api/settings/ask-delete-confirmation")
    def put_ask_delete_confirmation(
        payload: AskDeleteConfirmationPayload,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        """Turn the typed DELETE step on or off without rewriting other settings."""
        del user
        existing = _settings()
        updated = Settings.from_mapping(
            {
                **asdict(existing),
                "ask_delete_confirmation": bool(payload.ask_delete_confirmation),
            }
        )
        save_settings(DATA_DIR, updated)
        return {
            "ask_delete_confirmation": bool(updated.ask_delete_confirmation),
        }

    def _mcp_key_field(which: str) -> str:
        return "mcp_api_key" if which == "privacy" else "mcp_full_api_key"

    @router.post("/api/settings/mcp-keys/rotate")
    def rotate_mcp_key(
        payload: McpKeyWhichPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        """Generate a new MCP key, persist to settings.json, return plaintext once."""
        field = _mcp_key_field(payload.which)
        settings_path = DATA_DIR / "settings.json"
        before = Settings.load(settings_path) if settings_path.exists() else Settings()
        existing = _settings()
        new_key = secrets.token_urlsafe(32)
        other_field = "mcp_full_api_key" if field == "mcp_api_key" else "mcp_api_key"
        other_value = str(getattr(existing, other_field) or "").strip()
        if other_value and new_key == other_value:
            raise HTTPException(status_code=500, detail="Generated MCP key collided; retry rotate.")
        overrides: Dict[str, Any] = {field: new_key}
        # The active-curation scope is bound to full-key issuance (H3).
        if payload.which == "full" and payload.confirm_scope is not None:
            overrides["mcp_full_confirm_enabled"] = bool(payload.confirm_scope)
        updated = Settings.from_mapping({**asdict(existing), **overrides})
        _validate_distinct_mcp_keys(updated)
        invalidate_certifications_on_settings_change(_db(), before, updated, overrides)
        save_settings(DATA_DIR, updated)
        sync_settings_to_db(_db(), updated)
        sa.audit(_db(), sa.MCP_KEY_ROTATE, actor_id=user.id, which=payload.which)
        return {
            "which": payload.which,
            "field": field,
            "key": new_key,
            "hint": _secret_hint(new_key),
            "settings": _mask_settings(updated),
        }

    @router.post("/api/settings/mcp-keys/clear")
    def clear_mcp_key(
        payload: McpKeyWhichPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        """Clear a file-persisted MCP key. Env/Unraid-sourced keys must be removed from the template."""
        field = _mcp_key_field(payload.which)
        sources = secret_field_sources(DATA_DIR)
        if sources.get(field) == "env":
            env_name = (
                "PROJECTIONIST_MCP_API_KEY"
                if payload.which == "privacy"
                else "PROJECTIONIST_MCP_FULL_API_KEY"
            )

            raise HTTPException(
                status_code=400,
                detail=(
                    f"This key is set via {env_name} (container / Unraid). "
                    "Remove that environment variable and restart, or rotate in Admin to "
                    "persist a new key in settings.json (file overrides env)."
                ),
            )
        settings_path = DATA_DIR / "settings.json"
        before = Settings.load(settings_path) if settings_path.exists() else Settings()
        existing = _settings()
        overrides: Dict[str, Any] = {field: ""}
        # Clearing the full key also drops its active-curation scope (H3).
        if payload.which == "full":
            overrides["mcp_full_confirm_enabled"] = False
        updated = Settings.from_mapping({**asdict(existing), **overrides})
        invalidate_certifications_on_settings_change(_db(), before, updated, overrides)
        save_settings(DATA_DIR, updated)
        sync_settings_to_db(_db(), updated)
        sa.audit(_db(), sa.MCP_KEY_CLEAR, actor_id=user.id, which=payload.which)
        return {"which": payload.which, "field": field, "settings": _mask_settings(updated)}

    @router.post("/api/setup/test/plex")
    def api_test_plex(payload: TestPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_plex(resolved["plex_url"], resolved["plex_token"])
        _finish_test(
            "plex",
            payload,
            result,
            base_url=payload.plex_url or resolved["plex_url"],
            api_token=resolved["plex_token"],
        )
        return result

    @router.post("/api/setup/test/radarr")
    def api_test_radarr(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        del user
        settings = _settings()
        resolved = _resolve_test_payload(payload)
        result = test_radarr(
            resolved["radarr_url"],
            resolved["radarr_api_key"],
            configured_root_folder=resolve_radarr_root_folder(settings),
        )
        _finish_test(
            "radarr",
            payload,
            result,
            base_url=resolved["radarr_url"],
            api_token=resolved["radarr_api_key"],
        )
        return result

    @router.post("/api/setup/test/sonarr")
    def api_test_sonarr(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        del user
        settings = _settings()
        resolved = _resolve_test_payload(payload)
        result = test_sonarr(
            resolved["sonarr_url"],
            resolved["sonarr_api_key"],
            configured_root_folder=resolve_sonarr_root_folder(settings),
        )
        _finish_test(
            "sonarr",
            payload,
            result,
            base_url=resolved["sonarr_url"],
            api_token=resolved["sonarr_api_key"],
        )
        return result

    @router.post("/api/setup/test/tmdb")
    def api_test_tmdb(payload: TestPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_tmdb(resolved["tmdb_api_key"])
        _finish_test("tmdb", payload, result, api_token=resolved["tmdb_api_key"])
        return result

    @router.post("/api/setup/test/fanart")
    def api_test_fanart(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_fanart(resolved["fanart_api_key"])
        _finish_test("fanart", payload, result, api_token=resolved["fanart_api_key"])
        return result

    @router.post("/api/setup/test/opensubtitles")
    def api_test_opensubtitles(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_opensubtitles(
            resolved["opensubtitles_api_key"],
            resolved.get("opensubtitles_username", ""),
            resolved.get("opensubtitles_password", ""),
        )
        _finish_test(
            "opensubtitles", payload, result, api_token=resolved["opensubtitles_api_key"]
        )
        return result

    @router.post("/api/setup/opensubtitles/diagnostics")
    def api_opensubtitles_diagnostics(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        """Step-by-step OpenSubtitles check. Saves nothing and certifies nothing."""
        del user
        import os

        from projectionist.config_store import Settings
        from projectionist.web.setup import opensubtitles_diagnostics

        typed = payload.model_dump()
        resolved = _resolve_test_payload(payload)
        env_key = str(
            os.environ.get("PROJECTIONIST_OPENSUBTITLES_API_KEY")
            or os.environ.get("OPENSUBTITLES_API_KEY")
            or ""
        ).strip()
        stored = Settings.load(DATA_DIR / "settings.json")
        file_key = str(stored.opensubtitles_api_key or "").strip()
        typed_key = str(typed.get("opensubtitles_api_key") or "").strip()
        key_source = "form" if typed_key else ("env" if env_key else ("file" if file_key else ""))
        typed_user = str(typed.get("opensubtitles_username") or "").strip()
        env_user = str(os.environ.get("PROJECTIONIST_OPENSUBTITLES_USERNAME") or "").strip()
        typed_password = str(typed.get("opensubtitles_password") or "")
        env_password = str(os.environ.get("PROJECTIONIST_OPENSUBTITLES_PASSWORD") or "")
        return opensubtitles_diagnostics(
            api_key=str(resolved.get("opensubtitles_api_key") or ""),
            key_source=key_source,
            username=str(resolved.get("opensubtitles_username") or ""),
            username_source="form" if typed_user else ("env" if env_user else "file"),
            password=str(resolved.get("opensubtitles_password") or ""),
            password_source="form" if typed_password else ("env" if env_password else "file"),
            saved_key_shadowed=bool(
                not typed_key and env_key and file_key and file_key != env_key
            ),
        )

    @router.post("/api/setup/test/tautulli")
    def api_test_tautulli(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_tautulli(resolved["tautulli_url"], resolved["tautulli_api_key"])
        _finish_test(
            "tautulli",
            payload,
            result,
            base_url=resolved["tautulli_url"],
            api_token=resolved["tautulli_api_key"],
        )
        return result

    @router.post("/api/setup/test/seerr")
    def api_test_seerr(payload: TestPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_seerr(resolved["seerr_url"], resolved["seerr_api_key"])
        _finish_test(
            "seerr",
            payload,
            result,
            base_url=resolved["seerr_url"],
            api_token=resolved["seerr_api_key"],
        )
        return result

    @router.post("/api/setup/test/tunarr")
    def api_test_tunarr(
        payload: TestPayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_tunarr(resolved.get("tunarr_url") or "")
        _finish_test(
            "tunarr",
            payload,
            result,
            base_url=resolved.get("tunarr_url") or "",
            api_token="",
        )
        return result

    @router.post("/api/setup/test/llm")
    def api_test_llm(payload: TestPayload, user=Depends(require_role("owner"))) -> Dict[str, Any]:
        del user
        resolved = _resolve_test_payload(payload)
        result = test_llm(
            resolved["llm_provider"],
            resolved["llm_base_url"],
            resolved["llm_api_key"],
            resolved["llm_model"],
        )
        _finish_test(
            "llm",
            payload,
            result,
            base_url=resolved["llm_base_url"],
            api_token=resolved["llm_api_key"],
        )
        return result

    @router.get("/api/plex/sections")
    def plex_sections() -> List[Dict[str, str]]:
        settings = _settings()
        if not settings.plex_url or not settings.plex_token:
            raise HTTPException(status_code=400, detail="Plex not configured")
        client = PlexClient(settings.plex_url, settings.plex_token)
        return [
            {
                "key": s.key,
                "title": s.title,
                "type": normalize_plex_type(s.type),
            }
            for s in client.list_sections()
        ]

    class SetupLibrarySelectionPayload(BaseModel):
        key: str = Field(default="", max_length=64)
        title: str = Field(min_length=1, max_length=200)
        role: str = Field(default="movies", max_length=32)
        youth_safe: bool = False
        item_count: Optional[int] = None
        path: str = Field(default="", max_length=512)

    class FirstRunSetupPayload(BaseModel):
        step: Optional[str] = Field(default=None, max_length=32)
        skip: bool = False
        complete: Optional[bool] = None
        dismiss_reminder: Optional[bool] = None
        plex_url: Optional[str] = Field(default=None, max_length=512)
        plex_token: Optional[str] = Field(default=None, max_length=512)
        movie_section: Optional[str] = Field(default=None, max_length=200)
        tv_section: Optional[str] = Field(default=None, max_length=200)
        kids_section: Optional[str] = Field(default=None, max_length=200)
        selected_libraries: Optional[List[SetupLibrarySelectionPayload]] = None
        curator_name: Optional[str] = Field(default=None, max_length=120)
        invite_reviewed: Optional[bool] = None

    def _run_first_run_setup_update(
        payload: FirstRunSetupPayload,
        user: Any,
        *,
        request: Optional[Request] = None,
        step_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        from projectionist.web.first_run_setup import apply_first_run_setup_update

        selected = (
            [item.model_dump() for item in payload.selected_libraries]
            if payload.selected_libraries is not None
            else None
        )
        try:
            state = apply_first_run_setup_update(
                db=_db(),
                settings=_settings(),
                data_dir=app_mod.DATA_DIR,
                actor_id=str(getattr(user, "id", "") or "") or None,
                step=step_override if step_override is not None else payload.step,
                skip=bool(payload.skip),
                complete=payload.complete,
                dismiss_reminder=payload.dismiss_reminder,
                plex_url=payload.plex_url,
                plex_token=payload.plex_token,
                movie_section=payload.movie_section,
                tv_section=payload.tv_section,
                kids_section=payload.kids_section,
                selected_libraries=selected,
                curator_name=payload.curator_name,
                invite_reviewed=payload.invite_reviewed,
            )
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        if (payload.plex_url or payload.plex_token) and _settings().plex_url and _settings().plex_token:
            from projectionist.web.webhooks import auto_configure_plex_webhook

            auto_configure_plex_webhook(_settings(), app_mod.DATA_DIR, request=request)
        return state

    @router.get("/api/setup")
    def get_first_run_setup(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        """Owner-only first-run setup state machine (11h, design/specs/auth.md §4)."""
        del user
        from projectionist.web.first_run_setup import build_first_run_setup_state

        return build_first_run_setup_state(_settings(), _db())

    @router.post("/api/setup")
    def post_first_run_setup(
        payload: FirstRunSetupPayload,
        request: Request,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        """Save first-run setup step choices, complete setup, or dismiss the reminder."""
        return _run_first_run_setup_update(payload, user, request=request)

    @router.post("/api/setup/{step}")
    def post_first_run_setup_step(
        step: str,
        payload: FirstRunSetupPayload,
        request: Request,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        """Advance or skip one first-run setup step (plex, libraries, invite, done)."""
        return _run_first_run_setup_update(payload, user, request=request, step_override=step)

    app.include_router(router)
