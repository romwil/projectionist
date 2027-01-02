"""Auth, household users, invites, and access-request HTTP routes.

Registered via ``register_auth_routes`` so app.py stays the composition root.
"""

import logging

logger = logging.getLogger(__name__)


def _note_invite_failure(db, *, key: str) -> None:
    """Count a failed invite redeem. A new lock is written for the owner."""
    from projectionist import security_audit as sa
    from projectionist.web.account_throttle import account_throttle

    started = account_throttle.record_failure(key)
    if started is None:
        return
    if key.startswith("invite:") and not key.startswith("invite-unparsed:"):
        subject = key.split(":", 1)[1][:64]
    else:
        subject = "unparsed"
    minutes = max(1, int(started / 60))
    sa.audit(
        db,
        sa.SIGN_IN_LOCKED,
        outcome="locked",
        kind="invite",
        subject=subject,
        lock_minutes=minutes,
    )
    logger.warning(
        "sign-in locked kind=invite subject=%s minutes=%s",
        subject,
        minutes,
    )


def register_auth_routes(app):
    """Attach auth / household routes to the FastAPI app."""
    from typing import Any, Dict, Literal, Optional

    from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, Response, UploadFile
    from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
    from pydantic import BaseModel, Field

    import projectionist.web.app as app_mod
    from projectionist import authz
    from projectionist import security_audit as sa

    _APPRISE_OWNER_ONLY = (
        "Only the household owner can set Apprise destinations. "
        "Inbox and email still work for your account."
    )

    AccessRequestApprovePayload = app_mod.AccessRequestApprovePayload
    AuthMeUpdatePayload = app_mod.AuthMeUpdatePayload
    DEFAULT_TTL_SECONDS = app_mod.DEFAULT_TTL_SECONDS
    InviteConflict = app_mod.InviteConflict
    InviteCreatePayload = app_mod.InviteCreatePayload
    InviteRedeemLocalPayload = app_mod.InviteRedeemLocalPayload
    LocalLoginPayload = app_mod.LocalLoginPayload
    LocalRegisterPayload = app_mod.LocalRegisterPayload
    MemoryAccessError = app_mod.MemoryAccessError
    MyAppriseTestPayload = app_mod.MyAppriseTestPayload
    OwnerPasswordResetPayload = app_mod.OwnerPasswordResetPayload
    PasswordChangePayload = app_mod.PasswordChangePayload
    SESSION_COOKIE_NAME = app_mod.SESSION_COOKIE_NAME
    SeerrSyncPayload = app_mod.SeerrSyncPayload
    UserMemoryService = app_mod.UserMemoryService
    UserUpdatePayload = app_mod.UserUpdatePayload
    _db = app_mod._db
    _hash_password = app_mod._hash_password
    _safe_error_detail = app_mod._safe_error_detail
    _settings = app_mod._settings
    _verify_password = app_mod._verify_password
    authenticate_local_user = app_mod.authenticate_local_user
    clear_pin_nonce_cookie = app_mod.clear_pin_nonce_cookie
    clear_session_cookie = app_mod.clear_session_cookie
    enforce_rate_limit = app_mod.enforce_rate_limit
    from projectionist.web.rate_limit import enforce_household_limit
    get_current_user_dep = app_mod.get_current_user_dep
    handle_oidc_callback = app_mod.handle_oidc_callback
    link_plex_identity = app_mod.link_plex_identity
    peek_plex_pin_authorized = app_mod.peek_plex_pin_authorized
    poll_plex_pin_login = app_mod.poll_plex_pin_login
    register_local_user = app_mod.register_local_user
    require_role = app_mod.require_role
    set_session_cookie = app_mod.set_session_cookie
    start_oidc_authorize = app_mod.start_oidc_authorize
    start_plex_pin_login = app_mod.start_plex_pin_login
    sync_user_seerr_from_token = app_mod.sync_user_seerr_from_token
    time = app_mod.time
    uuid = app_mod.uuid

    from projectionist.devices.native_login import (
        NativeClientError,
        attach_device_credential,
        issue_device_credential,
        parse_native_client,
    )
    from projectionist.web import owner_code
    from projectionist.web.auth import NativeOidcRedirect, exchange_native_oidc, native_client_for_pin

    def _needs_owner_code(
        request: Request, *, user_id: str, method: str, native: Optional[Dict[str, str]] = None
    ) -> Optional[JSONResponse]:
        """The answer to a Plex or OIDC sign-in that still needs the owner's code."""
        step = owner_code.begin_step(
            _db(), _settings(), request, user_id=user_id, method=method, native=native
        )
        if step is None:
            return None
        token, body = step
        if native is not None:
            body["step_token"] = token
        answer = JSONResponse(body, status_code=401, headers={"Cache-Control": "no-store"})
        if native is None:
            owner_code.set_step_cookie(answer, token, request)
        return answer

    def _client_or_400(value: Any) -> Optional[Dict[str, str]]:
        try:
            return parse_native_client(value)
        except NativeClientError as error:
            raise HTTPException(status_code=400, detail=error.detail) from error

    def _with_device(
        body: Dict[str, Any],
        *,
        user_id: str,
        client: Dict[str, str],
        request: Request,
    ) -> Dict[str, Any]:
        issued = issue_device_credential(
            _db(), user_id=user_id, kind=client["kind"], label=client["label"]
        )
        from projectionist.web.sign_in_notice import notice_new_sign_in

        notice_new_sign_in(
            _db(),
            request,
            user_id=user_id,
            label=issued["label"],
            kind=issued["kind"],
        )
        return attach_device_credential(body, issued)

    router = APIRouter(tags=["auth"])

    @router.get("/api/auth/me")
    def auth_me(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        from projectionist.notifications.newsletters import member_curator

        payload = user.to_dict()
        payload["curator_name"] = member_curator(_db(), {"id": user.id})["name"]
        if bool(getattr(user, "is_youth", False)):
            from projectionist.youth.asks import owner_display_name
            from projectionist.youth.grants import above_limit_locked
            from projectionist.youth.rating_gate import resolve_youth_max_rating

            settings = _settings()
            payload["youth_above_limit"] = "locked" if above_limit_locked(settings) else "hidden"
            payload["youth_max_rating"] = resolve_youth_max_rating(settings)
            payload["youth_owner_name"] = owner_display_name(_db())
        from projectionist.identity.method_reminder import reminder_payload

        reminder = reminder_payload(_db(), _settings(), str(user.id))
        if reminder is not None:
            payload["add_another_method"] = reminder
        return {"user": payload, "authenticated": True}

    @router.post("/api/me/method-reminder/skip")
    def skip_method_reminder(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        from projectionist.identity.method_reminder import reminder_payload

        reminder = reminder_payload(_db(), _settings(), str(user.id))
        if reminder is None:
            return {"skipped": True}
        if not reminder.get("skippable"):
            raise HTTPException(
                status_code=400,
                detail="Add a passkey or a password now. The date the owner set has passed.",
            )
        _db().skip_method_reminder(str(user.id))
        return {"skipped": True}


    def _memory_service() -> UserMemoryService:
        return UserMemoryService(_db())

    ERASE_CONFIRM_PHRASE = "delete my data"

    def _blocks_text(blocks: Any) -> str:
        """Readable text from stored chat blocks (text/content fields only)."""
        parts = []
        for block in blocks if isinstance(blocks, list) else []:
            if not isinstance(block, dict):
                continue
            for key in ("content", "text"):
                value = block.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
                    break
        return "\n\n".join(parts)


    @router.get("/api/me/memory")
    def export_my_memory(
        format: Literal["json", "markdown"] = "json",
        user=Depends(get_current_user_dep),
    ):
        payload = _db().export_user_memory(user.id)
        if format == "json":
            return JSONResponse(
                content=payload,
                headers={"Content-Disposition": 'attachment; filename="projectionist-memory.json"'},
            )
        lines = ["# Projectionist memory export", ""]

        lines.append("## Private notes")
        if payload["notes"]:
            for note in payload["notes"]:
                lines.extend([f"### {note['kind']}", note["text"], ""])
        else:
            lines.extend(["_No private notes._", ""])

        lines.append("## Saved library pages")
        saved_pages = payload.get("saved_library_pages") or []
        if saved_pages:
            for page in saved_pages:
                summary = (page.get("summary") or "").strip()
                lines.append(f"### {page.get('name', 'Untitled')}")
                if summary:
                    lines.append(summary)
                lines.append("")
        else:
            lines.extend(["_No saved library pages._", ""])

        lines.append("## Chat threads")
        chat_threads = payload.get("chat_threads") or []
        if chat_threads:
            for thread in chat_threads:
                messages = thread.get("messages") or []
                lines.append(f"### {thread.get('thread_title') or 'Conversation'}")
                lines.append("")
                for message in messages:
                    speaker = "You" if message.get("role") == "user" else "Curator"
                    text = _blocks_text(message.get("blocks")) or "_(no text)_"
                    lines.extend([f"**{speaker}:** {text}", ""])
        else:
            lines.extend(["_No chat threads._", ""])

        lines.append("## Preference facts")
        preference_facts = payload.get("preference_facts") or []
        if preference_facts:
            for fact in preference_facts:
                lines.append(f"- **{fact.get('signal_type', 'signal')}**: {fact.get('text', '')}")
            lines.append("")
        else:
            lines.extend(["_No preference facts._", ""])

        lines.append("## Everything else")
        lines.append("Row counts per store. The JSON download has every row.")
        lines.append("")
        for table, rows in sorted((payload.get("stores") or {}).items()):
            lines.append(f"- `{table}`: {len(rows)}")
        lines.append("")

        return Response(
            content="\n".join(lines),
            media_type="text/markdown",
            headers={"Content-Disposition": 'attachment; filename="projectionist-memory.md"'},
        )


    @router.delete("/api/me/memory")
    def purge_my_memory(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        """Hard-delete private notes and every private chat transcript together."""
        return {"purged": _db().purge_user_memory_and_chats(user.id)}

    @router.get("/api/me/memory/notes")
    def list_my_memory_notes(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        return {"notes": _db().list_user_memory_notes(user.id, limit=500)}

    @router.delete("/api/me/memory/notes/{note_id}")
    def delete_my_memory_note(note_id: str, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        if not _db().delete_user_memory_note(note_id, user_id=user.id):
            raise HTTPException(status_code=404, detail="Note not found")
        return {"deleted": True, "id": note_id}

    class EraseMyDataPayload(BaseModel):
        confirm: str = Field(default="", max_length=64)

    @router.post("/api/me/data/erase")
    def erase_my_data(payload: EraseMyDataPayload, user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        """Delete my data: every registry store except the account row itself."""
        if payload.confirm.strip().lower() != ERASE_CONFIRM_PHRASE:
            raise HTTPException(
                status_code=400, detail=f'Type "{ERASE_CONFIRM_PHRASE}" to confirm.'
            )
        counts = _db().erase_user_data(user.id)
        return {"erased": counts, "total": sum(counts.values())}


    @router.get("/api/me/owner-access")
    def my_owner_access_log(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        """What the owner did to my account (PRIV-023). Never includes memory text."""
        return {"items": _db().owner_actions_on_user(user.id)}


    @router.get("/api/users/{user_id}/memory")
    def review_youth_memory(user_id: str, user=Depends(require_role("owner"))) -> Dict[str, Any]:
        try:
            notes = _memory_service().recall(
                caller_id=user.id, caller_role=user.role, target_id=user_id, limit=500
            )
        except MemoryAccessError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        from projectionist.youth.memory_policy import youth_memory_enabled

        if user_id != user.id:
            sa.audit(
                _db(),
                sa.YOUTH_MEMORY_READ,
                actor_id=user.id,
                target_id=user_id,
                note_count=len(notes),
            )
        return {
            "user_id": user_id,
            "notes": notes,
            "youth_since": _db().youth_since(user_id),
            "memory_enabled": youth_memory_enabled(_settings()),
        }


    @router.patch("/api/auth/me")
    def patch_auth_me(
        payload: AuthMeUpdatePayload,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Self-service profile updates (preferred conversation name, UI prefs)."""
        from projectionist.web.avatars import resolve_avatar_url

        fields_set = getattr(payload, "model_fields_set", None) or getattr(payload, "__fields_set__", set())
        updates: Dict[str, Any] = {}
        if "preferred_name" in fields_set:
            updates["preferred_name"] = payload.preferred_name
        if "ui_font_size" in fields_set:
            updates["ui_font_size"] = payload.ui_font_size
        if "ui_theme" in fields_set:
            updates["ui_theme"] = payload.ui_theme
        if "notification_email" in fields_set:
            updates["notification_email"] = payload.notification_email
        if "notify_channel_inbox" in fields_set:
            updates["notify_channel_inbox"] = payload.notify_channel_inbox
        if "notify_channel_email" in fields_set:
            updates["notify_channel_email"] = payload.notify_channel_email
        if "newsletter_opt_in" in fields_set:
            updates["newsletter_opt_in"] = payload.newsletter_opt_in
        if "nudge_opt_in" in fields_set:
            updates["nudge_opt_in"] = payload.nudge_opt_in
        if "year_in_review_opt_in" in fields_set:
            updates["year_in_review_opt_in"] = payload.year_in_review_opt_in
        if "notify_channel_apprise" in fields_set:
            updates["notify_channel_apprise"] = payload.notify_channel_apprise
        if "apprise_urls" in fields_set:
            if str(payload.apprise_urls or "").strip() and not authz.acts_as_owner(
                _settings(), user.role
            ):
                raise HTTPException(status_code=403, detail=_APPRISE_OWNER_ONLY)
            updates["apprise_urls"] = payload.apprise_urls
        if "default_page" in fields_set:
            updates["default_page"] = payload.default_page
        if "email_muted_kinds" in fields_set:
            updates["email_muted_kinds"] = payload.email_muted_kinds or []
        if "play_through_just_for_me" in fields_set:
            updates["play_through_just_for_me"] = bool(payload.play_through_just_for_me)
        if "playback" in fields_set and payload.playback is not None:
            pb_fields = (
                getattr(payload.playback, "model_fields_set", None)
                or getattr(payload.playback, "__fields_set__", None)
                or set()
            )
            pb_patch = {
                key: getattr(payload.playback, key)
                for key in pb_fields
                if getattr(payload.playback, key) is not None
            }
            if pb_patch:
                updates["playback"] = pb_patch
        if "curator_id" in fields_set or "default_persona_id" in fields_set:
            if (
                "curator_id" in fields_set
                and "default_persona_id" in fields_set
                and str(payload.curator_id or "").strip()
                != str(payload.default_persona_id or "").strip()
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Conflicting curator_id and default_persona_id values.",
                )
            requested_curator = (
                payload.curator_id
                if "curator_id" in fields_set
                else payload.default_persona_id
            )
            from projectionist.persona.curators import (
                CuratorLockedError,
                CuratorSelectionError,
                validate_member_curator_update,
            )

            try:
                updates["default_persona_id"] = validate_member_curator_update(
                    requested_curator,
                    is_youth=bool(user.is_youth),
                )
            except CuratorLockedError as error:
                raise HTTPException(status_code=403, detail=str(error)) from error
            except CuratorSelectionError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        if payload.clear_weather_location:
            updates["weather_location"] = None
        elif any(key in fields_set for key in ("weather_place", "weather_lat", "weather_lon")):
            if not all(key in fields_set for key in ("weather_place", "weather_lat", "weather_lon")):
                raise HTTPException(
                    status_code=400,
                    detail="Save a place together with its map coordinates.",
                )
            from projectionist.theater.weather_geo import normalize_saved_location

            try:
                updates["weather_location"] = normalize_saved_location(
                    payload.weather_place,
                    payload.weather_lat,
                    payload.weather_lon,
                )
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
        if not updates:
            return {"user": user.to_dict(), "authenticated": True}
        try:
            updated = _db().update_user_profile(user.id, **updates)
        except ValueError as error:
            raise HTTPException(
                status_code=404,
                detail=_safe_error_detail(error, "User not found"),
            ) from error
        # Prefer resolved local avatar path when a cached/uploaded file exists.
        updated["avatar_url"] = resolve_avatar_url(user.id, updated.get("avatar_url"))
        return {"user": updated, "authenticated": True}


    @router.get("/api/auth/avatar/{user_id}")
    def get_user_avatar(user_id: str, user=Depends(get_current_user_dep)) -> FileResponse:
        """Serve a locally stored avatar for an authenticated household user."""
        from projectionist.web.avatars import find_local_avatar_file, media_type_for_avatar, safe_user_id

        del user  # auth gate only
        try:
            safe_user_id(user_id)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        path = find_local_avatar_file(user_id)
        if path is None:
            raise HTTPException(status_code=404, detail="Avatar not found")
        return FileResponse(path, media_type=media_type_for_avatar(path))


    @router.post("/api/auth/me/avatar")
    async def upload_my_avatar(
        file: UploadFile = File(...),
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Upload a profile picture; stored under DATA_DIR/avatars/{user_id}.*."""
        from projectionist.web.avatars import local_avatar_api_path, save_avatar_bytes

        raw = await file.read()
        try:
            api_path = save_avatar_bytes(user.id, raw, file.content_type or "")
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        try:
            updated = _db().update_user_profile(user.id, avatar_url=api_path)
        except ValueError as error:
            raise HTTPException(
                status_code=404,
                detail=_safe_error_detail(error, "User not found"),
            ) from error
        updated["avatar_url"] = local_avatar_api_path(user.id)
        return {"user": updated, "authenticated": True}


    @router.post("/api/auth/me/apprise/test")
    def test_my_apprise_send(
        request: Request,
        payload: MyAppriseTestPayload,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Send a short test notification to one self-serve Apprise URL."""
        if not authz.acts_as_owner(_settings(), user.role):
            raise HTTPException(status_code=403, detail=_APPRISE_OWNER_ONLY)
        from projectionist.notifications.apprise_transport import (
            AppriseSendError,
            apprise_available,
            send_apprise,
            split_apprise_urls,
        )

        enforce_rate_limit(request, bucket="apprise_me_test", limit=10, window_seconds=60)
        if not apprise_available():
            raise HTTPException(
                status_code=400,
                detail="Apprise is not installed. Ask the owner to reinstall with the web extras.",
            )
        urls = split_apprise_urls(payload.url)
        if len(urls) != 1:
            raise HTTPException(
                status_code=400,
                detail="Provide exactly one Apprise URL to test.",
            )
        try:
            result = send_apprise(
                None,
                title="Projectionist Apprise test",
                body=(
                    "This is a test notification from your Projectionist notification settings.\n\n"
                    "If you received it, this destination is working."
                ),
                urls=urls,
            )
        except AppriseSendError as exc:
            # Detail is safe (transport already avoids echoing raw URLs in common paths).
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {
            "ok": True,
            "notified": result.notified,
            "detail": result.detail,
        }


    class PlexPinStartPayload(BaseModel):
        client: Optional[Dict[str, Any]] = None
        invite_token: Optional[str] = None
        preferred_name: Optional[str] = Field(default=None, max_length=80)
        curator_id: Optional[str] = Field(default=None, max_length=64)
        ui_theme: Optional[str] = Field(
            default=None, pattern="^(lights_up|lights_down|system)$"
        )

    @router.post("/api/auth/plex/pin")
    def auth_plex_pin_start(
        request: Request,
        response: Response,
        invite_token: Optional[str] = None,
        payload: Optional[PlexPinStartPayload] = Body(default=None),
    ) -> Dict[str, Any]:
        """Start Overseerr-style Plex PIN login; client opens auth_url and polls."""
        body = payload or PlexPinStartPayload()
        native = _client_or_400(body.client)
        token = str(body.invite_token or invite_token or "").strip() or None
        started = start_plex_pin_login(
            request,
            response,
            invite_token=token,
            native=native,
            preferred_name=body.preferred_name,
            curator_id=body.curator_id,
            ui_theme=body.ui_theme,
        )
        if native is not None:
            response.headers["Cache-Control"] = "no-store"
        return started


    @router.get("/api/auth/plex/pin/{pin_id}")
    def auth_plex_pin_poll(
        pin_id: int,
        request: Request,
        response: Response,
        peek: bool = Query(False, description="Link Plex: status only, no session bind."),
    ) -> Dict[str, Any]:
        """Poll Plex PIN. Login/join complete the household session when claimed.

        Pass ``peek=1`` for Link Plex: plex.tv status only — no cookie, no user bind.
        An existing household session is not enough to force peek-only.
        """
        if peek:
            authorized = peek_plex_pin_authorized(pin_id, request)
            return {
                "authenticated": authorized,
                "pending": not authorized,
                "authorized": authorized,
                "bound": False,
            }
        user = poll_plex_pin_login(pin_id, request, _db())
        if user is None:
            return {"authenticated": False, "pending": True}
        native = native_client_for_pin(pin_id, request)
        waiting = _needs_owner_code(request, user_id=user.id, method="plex_pin", native=native)
        if waiting is not None:
            clear_pin_nonce_cookie(waiting, request)
            return waiting
        audit_detail: Dict[str, Any] = {"method": "plex_pin"}
        if native is not None:
            audit_detail["client_kind"] = native["kind"]
        sa.audit(_db(), sa.SIGN_IN, actor_id=user.id, **audit_detail)
        clear_pin_nonce_cookie(response, request)
        body = {"user": user.to_dict(), "authenticated": True, "pending": False}
        if native is not None:
            response.headers["Cache-Control"] = "no-store"
            return _with_device(body, user_id=user.id, client=native, request=request)
        set_session_cookie(response, user.id, request, db=_db())
        return body


    class PlexLinkPayload(BaseModel):
        pin_id: int
        password: str = Field(default="", max_length=256)


    @router.post("/api/auth/plex/link")
    def auth_plex_link(
        payload: PlexLinkPayload,
        request: Request,
        response: Response,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Bind Plex to the signed-in account. Password accounts confirm with the password."""
        linked = link_plex_identity(
            pin_id=payload.pin_id,
            password=payload.password,
            request=request,
            db=_db(),
            user=user,
        )
        clear_pin_nonce_cookie(response, request)
        return {"user": linked.to_dict(), "authenticated": True, "linked": True}


    @router.post("/api/auth/local/register")
    def auth_local_register(
        payload: LocalRegisterPayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Owner-authenticated local account create. Anonymous always 403."""
        enforce_rate_limit(request, bucket="auth_local_register", limit=5, window_seconds=60)
        db = _db()
        if not _settings().features.multi_user_enabled:
            raise HTTPException(
                status_code=403,
                detail="Local registration is disabled. Ask the household admin for a join link.",
            )
        requesting_user = get_current_user_dep(request)
        native = _client_or_400(payload.client)
        user = register_local_user(
            username=payload.username,
            password=payload.password,
            db=db,
            requesting_user=requesting_user,
        )
        create_detail: Dict[str, Any] = {"role": user.role}
        if native is not None:
            create_detail["client_kind"] = native["kind"]
        sa.audit(
            db,
            sa.ACCOUNT_CREATE,
            actor_id=getattr(requesting_user, "id", None),
            target_id=user.id,
            **create_detail,
        )
        # The caller is the owner; their session must not switch to the new account.
        body = {"user": user.to_dict(), "created": True}
        if native is None:
            return body
        sa.audit(db, sa.SIGN_IN, actor_id=user.id, method="local", client_kind=native["kind"])
        response.headers["Cache-Control"] = "no-store"
        return _with_device(body, user_id=user.id, client=native, request=request)


    @router.post("/api/auth/local/login")
    def auth_local_login(
        payload: LocalLoginPayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Authenticate with username/password and set session cookie."""
        native = _client_or_400(payload.client)
        from projectionist.web.totp import (
            SIGN_IN_CODE_REQUIRED,
            SIGN_IN_CODE_SETUP,
            SignInCodeEnrollment,
            SignInCodeRequired,
        )

        try:
            user = authenticate_local_user(
                username=payload.username,
                password=payload.password,
                db=_db(),
                request=request,
                code=payload.code,
                reset_sign_in_code=payload.reset_sign_in_code,
            )
        except SignInCodeRequired:
            return JSONResponse(
                status_code=401,
                content={"detail": SIGN_IN_CODE_REQUIRED},
            )
        except SignInCodeEnrollment as enrollment:
            return JSONResponse(
                status_code=401,
                content={
                    "detail": SIGN_IN_CODE_SETUP,
                    "secret": enrollment.secret,
                    "otpauth_uri": enrollment.otpauth_uri,
                    "recovery_codes": enrollment.recovery_codes,
                },
            )
        except HTTPException as error:
            if error.status_code in (401, 403):
                sa.audit(
                    _db(),
                    sa.SIGN_IN_FAILED,
                    outcome="denied",
                    method="local",
                    username=str(payload.username or "")[:64],
                    status=error.status_code,
                )
            raise
        audit_detail = {"method": "local"}
        if native is not None:
            audit_detail["client_kind"] = native["kind"]
        sa.audit(_db(), sa.SIGN_IN, actor_id=user.id, **audit_detail)
        body = {"user": user.to_dict(), "authenticated": True}
        if native is not None:
            response.headers["Cache-Control"] = "no-store"
            return _with_device(body, user_id=user.id, client=native, request=request)
        set_session_cookie(response, user.id, request, db=_db())
        return body


    @router.get("/api/auth/oidc/authorize")
    def auth_oidc_authorize(
        request: Request,
        invite_token: Optional[str] = None,
        preferred_name: Optional[str] = None,
        curator_id: Optional[str] = None,
        ui_theme: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Start OIDC login — returns the provider authorization URL."""
        return start_oidc_authorize(
            request,
            invite_token=invite_token,
            preferred_name=preferred_name,
            curator_id=curator_id,
            ui_theme=ui_theme,
        )

    class OidcNativeAuthorizePayload(BaseModel):
        client: Dict[str, Any]
        code_challenge: str = Field(min_length=43, max_length=128)
        code_challenge_method: str = "S256"
        invite_token: Optional[str] = None

    @router.post("/api/auth/oidc/authorize")
    def auth_oidc_authorize_native(
        payload: OidcNativeAuthorizePayload,
        request: Request,
    ) -> Dict[str, Any]:
        """Start OIDC for a native client. PKCE is required. The redirect stays the server callback."""
        native = _client_or_400(payload.client)
        if native is None:
            raise HTTPException(status_code=400, detail="client must be an object with kind and label")
        return start_oidc_authorize(
            request,
            invite_token=payload.invite_token,
            native=native,
            code_challenge=payload.code_challenge,
            code_challenge_method=payload.code_challenge_method,
        )

    @router.get("/api/auth/oidc/callback", response_model=None)
    def auth_oidc_callback(
        code: str,
        state: str,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Handle OIDC provider callback — exchange code, create/find user, set session.

        A native sign-in redirects to the allowlisted app scheme with a one-time code.
        The device credential is not in that URL.
        """
        result = handle_oidc_callback(code=code, state=state, db=_db(), request=request)
        if isinstance(result, NativeOidcRedirect):
            return RedirectResponse(
                result.location,
                status_code=302,
                headers={"Cache-Control": "no-store"},
            )
        waiting = _needs_owner_code(request, user_id=result.id, method="oidc")
        if waiting is not None:
            # The provider sent a whole page here, so go to one that can ask.
            to_step = RedirectResponse(
                "/login?step=code", status_code=302, headers={"Cache-Control": "no-store"}
            )
            to_step.headers.append("set-cookie", waiting.headers["set-cookie"])
            return to_step
        sa.audit(_db(), sa.SIGN_IN, actor_id=result.id, method="oidc")
        set_session_cookie(response, result.id, request, db=_db())
        return {"user": result.to_dict(), "authenticated": True}

    class OidcExchangePayload(BaseModel):
        code: str = Field(min_length=20, max_length=256)
        code_verifier: str = Field(min_length=43, max_length=128)
        client: Dict[str, Any]

    @router.post("/api/auth/oidc/exchange")
    def auth_oidc_exchange(
        payload: OidcExchangePayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Exchange the one-time app code and PKCE verifier for a device credential."""
        native = _client_or_400(payload.client)
        if native is None:
            raise HTTPException(status_code=400, detail="client must be an object with kind and label")
        user = exchange_native_oidc(
            code=payload.code,
            code_verifier=payload.code_verifier,
            client=native,
            db=_db(),
            request=request,
        )
        waiting = _needs_owner_code(request, user_id=user.id, method="oidc", native=native)
        if waiting is not None:
            return waiting
        sa.audit(
            _db(),
            sa.SIGN_IN,
            actor_id=user.id,
            method="oidc",
            client_kind=native["kind"],
        )
        response.headers["Cache-Control"] = "no-store"
        return _with_device(
            {"user": user.to_dict(), "authenticated": True},
            user_id=user.id,
            client=native,
            request=request,
        )

    class NativeSheetFinishPayload(BaseModel):
        kind: str = Field(min_length=2, max_length=16)
        label: str = Field(default="", max_length=80)
        code_challenge: str = Field(min_length=43, max_length=128)
        state: str = Field(default="", max_length=128)

    class NativeSheetExchangePayload(BaseModel):
        code: str = Field(min_length=8, max_length=200)
        code_verifier: str = Field(min_length=43, max_length=128)
        client: Dict[str, Any]

    @router.post("/api/auth/native/sheet/finish")
    def auth_native_sheet_finish(
        payload: NativeSheetFinishPayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Cookie session in the sheet. Returns a one-time code, never the credential."""
        from projectionist.devices.native_sheet import NativeSheetError, issue_sheet_code
        from projectionist.web.auth import require_cookie_session

        user = require_cookie_session(request)
        try:
            issued = issue_sheet_code(
                user_id=str(user.id),
                client={"kind": payload.kind, "label": payload.label},
                code_challenge=payload.code_challenge,
                state=payload.state,
            )
        except NativeSheetError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        except NativeClientError as error:
            raise HTTPException(status_code=400, detail=error.detail) from error
        response.headers["Cache-Control"] = "no-store"
        return {
            "redirect": issued["redirect"],
            "expires_in": int(issued["expires_in"]),
        }

    @router.post("/api/auth/native/exchange")
    def auth_native_exchange(
        payload: NativeSheetExchangePayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Redeem the sheet's one-time code plus PKCE verifier for a device credential."""
        from projectionist.devices.native_sheet import NativeSheetError, redeem_sheet_code
        from projectionist.web.addresses import addresses_payload

        native = _client_or_400(payload.client)
        if native is None:
            raise HTTPException(status_code=400, detail="client must be an object with kind and label")
        enforce_rate_limit(request, bucket="auth_native_exchange", limit=10, window_seconds=60)
        try:
            redeemed = redeem_sheet_code(
                code=payload.code,
                code_verifier=payload.code_verifier,
                client=native,
            )
        except NativeSheetError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        from projectionist.web.auth import row_to_current_user

        row = _db().get_user(redeemed["user_id"])
        if row is None:
            raise HTTPException(status_code=401, detail="That sign-in code is no longer valid.")
        user = row_to_current_user(row)
        sa.audit(
            _db(),
            sa.SIGN_IN,
            actor_id=user.id,
            method="sheet",
            client_kind=native["kind"],
        )
        response.headers["Cache-Control"] = "no-store"
        body = _with_device(
            {"user": user.to_dict(), "authenticated": True},
            user_id=user.id,
            client=native,
            request=request,
        )
        body["household_addresses"] = addresses_payload(request, _settings())
        return body

    @router.post("/api/auth/logout")
    def auth_logout(request: Request, response: Response) -> Dict[str, bool]:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if token:
            from projectionist.web.session_tokens import hash_session_jti, parse_session_claims

            claims = parse_session_claims(token)
            jti = str(claims.get("jti") or "") if claims else ""
            if jti:
                _db().revoke_session_jti(
                    hash_session_jti(jti),
                    # Longer than any copy of this session could still last.
                    expires_at=time.time() + DEFAULT_TTL_SECONDS,
                )
        clear_session_cookie(response, request)
        return {"logged_out": True}


    @router.post("/api/auth/password")
    def change_password(
        payload: PasswordChangePayload,
        request: Request,
        response: Response,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Self-service password change. Requires the current password (SEC-011)."""
        enforce_rate_limit(request, bucket="auth_password_change", limit=10, window_seconds=60)
        db = _db()
        row = db.get_user(user.id)
        if row is None:
            raise HTTPException(status_code=404, detail="User not found")
        stored_hash = row["password_hash"] if "password_hash" in row.keys() else None
        if not stored_hash:
            raise HTTPException(
                status_code=400,
                detail="Password change is only available for local-password accounts",
            )
        if not _verify_password(payload.current_password, str(stored_hash)):
            sa.audit(db, sa.PASSWORD_CHANGE, actor_id=user.id, target_id=user.id, outcome="denied")
            raise HTTPException(status_code=401, detail="Current password is incorrect")
        from projectionist.web.passwords import password_rejection

        rejection = password_rejection(payload.new_password)
        if rejection:
            raise HTTPException(status_code=400, detail=rejection)
        updated = db.update_user_password(user.id, _hash_password(payload.new_password))
        sa.audit(db, sa.PASSWORD_CHANGE, actor_id=user.id, target_id=user.id)
        # Changing the password bumps the session epoch (signs out every other
        # session). Re-mint this cookie against the fresh epoch so the caller
        # is not logged out by their own change.
        set_session_cookie(response, user.id, request, db=db)
        return {"user": updated, "signed_out_everywhere_else": True}

    class PasswordSetPayload(BaseModel):
        new_password: str = Field(min_length=8, max_length=256)

    @router.post("/api/auth/password/set")
    def set_password(
        payload: PasswordSetPayload,
        request: Request,
        response: Response,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Add a password to an account that does not have one yet."""
        from projectionist.web.auth import require_cookie_session

        user = require_cookie_session(request)
        enforce_rate_limit(request, bucket="auth_password_change", limit=10, window_seconds=60)
        db = _db()
        row = db.get_user(user.id)
        if row is None:
            raise HTTPException(status_code=404, detail="User not found")
        stored_hash = row["password_hash"] if "password_hash" in row.keys() else None
        if stored_hash:
            raise HTTPException(status_code=400, detail="This account already has a password.")
        from projectionist.web.passwords import password_rejection

        rejection = password_rejection(payload.new_password)
        if rejection:
            raise HTTPException(status_code=400, detail=rejection)
        updated = db.update_user_password(user.id, _hash_password(payload.new_password))
        sa.audit(db, sa.PASSWORD_CHANGE, actor_id=user.id, target_id=user.id)
        set_session_cookie(response, user.id, request, db=db)
        return {"user": updated, "password_added": True}


    @router.post("/api/auth/sign-out-everywhere")
    def sign_out_everywhere(
        request: Request,
        response: Response,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        """Invalidate every other session for this account (SEC-011, OPS-016)."""
        enforce_rate_limit(request, bucket="auth_sign_out_everywhere", limit=10, window_seconds=60)
        db = _db()
        db.bump_session_epoch(user.id)
        sa.audit(db, sa.SIGN_OUT_EVERYWHERE, actor_id=user.id, target_id=user.id)
        set_session_cookie(response, user.id, request, db=db)
        return {"signed_out_everywhere": True}


    class AccessRequestCreatePayload(BaseModel):
        display_name: str = Field(min_length=2, max_length=120)
        email: Optional[str] = Field(default=None, max_length=320)
        message: Optional[str] = Field(default=None, max_length=2000)
        organization_url: Optional[str] = Field(default=None, max_length=2000)


    @router.post("/api/access-requests")
    def create_access_request_endpoint(
        payload: AccessRequestCreatePayload,
        request: Request,
    ) -> Dict[str, Any]:
        """Public: ask the owner for household membership (queue only)."""
        settings = _settings()
        if not bool(getattr(settings.features, "access_requests_enabled", True)):
            raise HTTPException(status_code=404, detail="Not found")
        enforce_rate_limit(request, bucket="access_request", limit=3, window_seconds=3600)
        enforce_household_limit(request, bucket="access_request", limit=20, window_seconds=24 * 3600)
        honeypot = str(payload.organization_url or "").strip()
        if honeypot:
            from projectionist.web.ingress import log_honeypot_ping

            log_honeypot_ping(request, honeypot="organization_url")
            return {
                "request": {
                    "id": uuid.uuid4().hex,
                    "status": "pending",
                    "created_at": time.time(),
                }
            }
        from projectionist.access_requests import notify_owners_of_access_request

        try:
            row = _db().create_access_request(
                display_name=payload.display_name,
                email=payload.email,
                message=payload.message,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Invalid access request"),
            ) from error
        notify_owners_of_access_request(_db(), _settings(), row)
        return {"request": {"id": row["id"], "status": row["status"], "created_at": row["created_at"]}}


    @router.get("/api/curators")
    def list_curators_endpoint(
        request: Request,
        youth_only: bool = Query(default=False),
    ) -> Dict[str, Any]:
        """Public: static built-in curator roster for invite onboarding (no private household data)."""
        enforce_rate_limit(request, bucket="curators_list", limit=60, window_seconds=60)
        from projectionist.persona.curators import (
            DEFAULT_CURATOR_ID,
            DEFAULT_YOUTH_CURATOR_ID,
            list_public_curators,
        )

        return {
            "curators": list_public_curators(youth_only=youth_only),
            "default_curator_id": DEFAULT_CURATOR_ID,
            "default_youth_curator_id": DEFAULT_YOUTH_CURATOR_ID,
        }


    @router.get("/api/invites/validate")
    def validate_invite_endpoint(token: str, request: Request) -> Dict[str, Any]:
        """Public: validate a join token before redeem UI offers sign-in methods."""
        enforce_rate_limit(request, bucket="invite_validate", limit=30, window_seconds=60)
        from projectionist.invites import (
            _inviter_name,
            lookup_pending_invite,
            public_validate_view,
        )
        from projectionist.youth.rating_gate import resolve_youth_max_rating

        try:
            invite = lookup_pending_invite(_db(), token)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {
            "invite": public_validate_view(
                invite,
                inviter_display_name=_inviter_name(_db(), str(invite.get("created_by") or "")),
                youth_max_rating=resolve_youth_max_rating(_settings()),
            ),
            "valid": True,
        }


    @router.post("/api/invites/redeem/local")
    def redeem_invite_local_endpoint(
        payload: InviteRedeemLocalPayload,
        request: Request,
        response: Response,
    ) -> Dict[str, Any]:
        """Public: redeem invite by creating a local-password account."""
        enforce_rate_limit(request, bucket="invite_redeem_local", limit=10, window_seconds=60)
        native = _client_or_400(payload.client)
        from projectionist.invites import redeem_local_invite
        from projectionist.persona.curators import CuratorSelectionError
        from projectionist.web.account_throttle import (
            GENERIC_INVITE_DETAIL,
            account_throttle,
            invite_key,
        )
        from projectionist.web.auth import _ensure_local_login_enabled
        from projectionist.web.passwords import WeakPasswordError

        _ensure_local_login_enabled()
        token_key = invite_key(payload.token)
        if account_throttle.locked(token_key):
            raise HTTPException(status_code=400, detail=GENERIC_INVITE_DETAIL)
        try:
            result = redeem_local_invite(
                _db(),
                _settings(),
                raw_token=payload.token,
                username=payload.username,
                password=payload.password,
                preferred_name=payload.preferred_name,
                curator_id=payload.curator_id,
                ui_theme=payload.ui_theme,
            )
        except (WeakPasswordError, CuratorSelectionError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except (InviteConflict, ValueError) as error:
            _note_invite_failure(_db(), key=token_key)
            raise HTTPException(status_code=400, detail=GENERIC_INVITE_DETAIL) from error
        account_throttle.record_success(token_key)
        new_user_id = str(result["user"]["id"])
        redeem_detail: Dict[str, Any] = {"method": "local"}
        if native is not None:
            redeem_detail["client_kind"] = native["kind"]
        sa.audit(
            _db(),
            sa.INVITE_REDEEM,
            actor_id=new_user_id,
            target_id=new_user_id,
            **redeem_detail,
        )
        body = {"authenticated": True, **result}
        if native is not None:
            response.headers["Cache-Control"] = "no-store"
            return _with_device(body, user_id=new_user_id, client=native, request=request)
        set_session_cookie(response, new_user_id, request, db=_db())
        return body


    @router.get("/api/admin/access-requests")
    def list_access_requests_endpoint(
        status: Optional[str] = None,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        del user
        try:
            items = _db().list_access_requests(status=status, limit=100)
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Invalid status filter"),
            ) from error
        return {"items": items, "count": len(items)}


    @router.post("/api/admin/access-requests/{request_id}/approve")
    def approve_access_request_endpoint(
        request_id: str,
        request: Request,
        payload: Optional[AccessRequestApprovePayload] = None,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        from projectionist.access_requests import approve_access_request

        body = payload or AccessRequestApprovePayload()
        base_url = str(request.base_url).rstrip("/")
        try:
            result = approve_access_request(
                _db(),
                _settings(),
                request_id=request_id,
                owner_id=str(user.id),
                role=body.role,
                is_youth=body.is_youth,
                allowed_methods=body.allowed_methods,
                expires_in_seconds=body.expires_in_seconds,
                base_url=base_url,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Could not approve request"),
            ) from error
        sa.audit(
            _db(),
            sa.ACCESS_REQUEST_APPROVE,
            actor_id=user.id,
            target_id=request_id,
            role=body.role,
            is_youth=bool(body.is_youth),
        )
        return result


    @router.post("/api/admin/access-requests/deny-all")
    def deny_all_access_requests_endpoint(
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        from projectionist.access_requests import deny_access_request

        pending = _db().list_access_requests(status="pending", limit=200)
        denied = []
        for row in pending:
            request_id = str(row.get("id") or "")
            if not request_id:
                continue
            try:
                denied.append(deny_access_request(_db(), request_id=request_id, owner_id=str(user.id)))
            except ValueError:
                continue
            sa.audit(_db(), sa.ACCESS_REQUEST_DENY, actor_id=user.id, target_id=request_id)
        return {"denied": len(denied), "items": denied}

    @router.post("/api/admin/access-requests/{request_id}/deny")
    def deny_access_request_endpoint(
        request_id: str,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        from projectionist.access_requests import deny_access_request

        try:
            denied = deny_access_request(_db(), request_id=request_id, owner_id=str(user.id))
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Could not deny request"),
            ) from error
        sa.audit(_db(), sa.ACCESS_REQUEST_DENY, actor_id=user.id, target_id=request_id)
        return {"request": denied}


    @router.get("/api/admin/invites")
    def list_invites_endpoint(
        status: Optional[str] = None,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        del user
        from projectionist.invites import public_invite_view

        try:
            items = _db().list_invites(status=status, limit=100)
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Invalid status filter"),
            ) from error
        return {"items": [public_invite_view(i) for i in items], "count": len(items)}


    @router.post("/api/admin/invites")
    def create_invite_endpoint(
        payload: InviteCreatePayload,
        request: Request,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        from projectionist.invites import create_household_invite

        base_url = str(request.base_url).rstrip("/")
        try:
            created = create_household_invite(
                _db(),
                _settings(),
                owner_id=str(user.id),
                role=payload.role,
                is_youth=payload.is_youth,
                allowed_methods=payload.allowed_methods,
                email=payload.email,
                expected_plex_user_id=payload.expected_plex_user_id,
                expected_oidc_sub=payload.expected_oidc_sub,
                curator_id=payload.curator_id,
                expires_in_seconds=payload.expires_in_seconds or (7 * 24 * 3600),
                base_url=base_url,
                send_email=True,
            )
        except ValueError as error:
            _safe_error_detail(error, "Could not create invite")
            raise HTTPException(status_code=400, detail=str(error)) from error
        invite_view = created.get("invite") if isinstance(created, dict) else None
        sa.audit(
            _db(),
            sa.INVITE_CREATE,
            actor_id=user.id,
            target_id=(invite_view or {}).get("id") if isinstance(invite_view, dict) else None,
            role=payload.role,
            is_youth=bool(payload.is_youth),
        )
        return created


    @router.post("/api/admin/invites/{invite_id}/revoke")
    def revoke_invite_endpoint(
        invite_id: str,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        from projectionist.invites import public_invite_view

        try:
            invite = _db().revoke_invite(invite_id, revoked_by=str(user.id))
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=_safe_error_detail(error, "Could not revoke invite"),
            ) from error
        sa.audit(_db(), sa.INVITE_REVOKE, actor_id=user.id, target_id=invite_id)
        return {"invite": public_invite_view(invite)}


    @router.get("/api/users")
    def list_users(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        items = _db().list_users()
        from projectionist.devices.pairing import list_devices
        from projectionist.web.sign_in_notice import list_sign_in_clients

        counts: Dict[str, int] = {}
        for device in list_devices(_db()) + list_sign_in_clients(_db()):
            uid = str(device.get("user_id") or "")
            if uid:
                counts[uid] = counts.get(uid, 0) + 1
        for item in items:
            if isinstance(item, dict):
                item["device_count"] = counts.get(str(item.get("id") or ""), 0)
        return {"items": items, "count": len(items)}


    @router.patch("/api/users/{user_id}")
    def patch_user(
        user_id: str,
        payload: UserUpdatePayload,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        if (
            payload.role is None
            and payload.disabled is None
            and payload.is_youth is None
            and payload.autoconfirm_adds is None
        ):
            raise HTTPException(
                status_code=400, detail="Provide role, disabled, is_youth, and/or autoconfirm_adds"
            )
        db = _db()
        target = db.get_user(user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found")
        was_youth = bool(target["is_youth"])
        turning_youth_on = payload.is_youth is True and not was_youth
        # Checked before any field changes so an unconfirmed request changes nothing.
        if turning_youth_on and not payload.confirm_youth:
            raise HTTPException(
                status_code=409,
                detail=(
                    "Turning on Youth mode for an existing account needs confirmation. "
                    "They will be notified, and the change is recorded in the security log."
                ),
            )
        if payload.autoconfirm_adds:
            final_role = payload.role or str(target["role"])
            final_youth = was_youth if payload.is_youth is None else bool(payload.is_youth)
            if final_youth:
                raise HTTPException(
                    status_code=409,
                    detail="Youth accounts can't add to Radarr or Sonarr without your confirm.",
                )
            if final_role != "member":
                raise HTTPException(
                    status_code=400,
                    detail="Adding without confirm is a setting for adult member accounts.",
                )
        was_autoconfirm = bool(target["autoconfirm_adds"]) if "autoconfirm_adds" in target.keys() else False
        updated: Optional[Dict[str, Any]] = None
        if payload.role is not None:
            if user_id == user.id and payload.role != "owner":
                raise HTTPException(status_code=400, detail="Cannot demote your own owner account")
            if str(target["role"]) == "owner" and payload.role != "owner":
                if db.count_users_with_role("owner") <= 1:
                    raise HTTPException(status_code=400, detail="Cannot demote the last owner")
            try:
                updated = db.update_user_role(user_id, payload.role)
            except ValueError as error:
                raise HTTPException(
                    status_code=404,
                    detail=_safe_error_detail(error, "User not found"),
                ) from error
            if str(target["role"]) != payload.role:
                sa.audit(
                    db,
                    sa.ROLE_CHANGE,
                    actor_id=user.id,
                    target_id=user_id,
                    before=str(target["role"]),
                    after=payload.role,
                )
                if was_autoconfirm and payload.autoconfirm_adds is None:
                    sa.audit(
                        db,
                        sa.AUTOCONFIRM_CHANGE,
                        actor_id=user.id,
                        target_id=user_id,
                        autoconfirm_adds=False,
                        reason="role_change",
                    )
                    was_autoconfirm = False
        if payload.disabled is not None:
            if user_id == user.id and payload.disabled:
                raise HTTPException(status_code=400, detail="Cannot disable your own account")
            if payload.disabled and str(target["role"]) == "owner":
                if db.count_users_with_role("owner") <= 1:
                    raise HTTPException(status_code=400, detail="Cannot disable the last owner")
            try:
                updated = db.set_user_disabled(user_id, payload.disabled)
            except ValueError as error:
                raise HTTPException(
                    status_code=404,
                    detail=_safe_error_detail(error, "User not found"),
                ) from error
            sa.audit(
                db,
                sa.ACCOUNT_DISABLE,
                actor_id=user.id,
                target_id=user_id,
                disabled=bool(payload.disabled),
            )
        if payload.is_youth is not None:
            try:
                updated = db.set_user_youth(user_id, payload.is_youth)
            except ValueError as error:
                raise HTTPException(status_code=404, detail=_safe_error_detail(error, "User not found")) from error
            notified = False
            if turning_youth_on:
                from projectionist.youth.notice import notify_youth_mode_on

                notified = notify_youth_mode_on(
                    db, _settings(), target_id=user_id, actor_id=str(user.id)
                )
            sa.audit(
                db,
                sa.YOUTH_CHANGE,
                actor_id=user.id,
                target_id=user_id,
                is_youth=bool(payload.is_youth),
                was_youth=was_youth,
                confirmed=bool(payload.confirm_youth),
                member_notified=notified,
            )
            if payload.is_youth and was_autoconfirm and payload.autoconfirm_adds is None:
                sa.audit(
                    db,
                    sa.AUTOCONFIRM_CHANGE,
                    actor_id=user.id,
                    target_id=user_id,
                    autoconfirm_adds=False,
                    reason="youth_on",
                )
                was_autoconfirm = False
        if payload.autoconfirm_adds is not None:
            try:
                updated = db.set_user_autoconfirm_adds(user_id, payload.autoconfirm_adds)
            except ValueError as error:
                raise HTTPException(
                    status_code=404 if "not found" in str(error).lower() else 409,
                    detail=_safe_error_detail(error, "Could not change that setting"),
                ) from error
            if bool(payload.autoconfirm_adds) != was_autoconfirm:
                sa.audit(
                    db,
                    sa.AUTOCONFIRM_CHANGE,
                    actor_id=user.id,
                    target_id=user_id,
                    autoconfirm_adds=bool(payload.autoconfirm_adds),
                )
        assert updated is not None
        return {"user": updated}


    @router.delete("/api/users/{user_id}")
    def delete_user(
        user_id: str,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        if user_id == user.id:
            raise HTTPException(status_code=400, detail="Cannot remove your own account")
        db = _db()
        target = db.get_user(user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found")
        if str(target["role"]) == "owner" and db.count_users_with_role("owner") <= 1:
            raise HTTPException(status_code=400, detail="Cannot remove the last owner")
        try:
            db.delete_user(user_id)
        except ValueError as error:
            raise HTTPException(
                status_code=404,
                detail=_safe_error_detail(error, "User not found"),
            ) from error
        from projectionist.web.avatars import clear_local_avatar

        try:
            clear_local_avatar(user_id)
        except ValueError:
            pass
        sa.audit(db, sa.ACCOUNT_DELETE, actor_id=user.id, target_id=user_id)
        return {"deleted": True, "id": user_id}


    @router.post("/api/users/{user_id}/reset-password")
    def reset_user_password(
        user_id: str,
        payload: OwnerPasswordResetPayload,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        """Owner resets a member's local password without the old one (OPS-016)."""
        db = _db()
        target = db.get_user(user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found")
        auth_method = (
            str(target["auth_method"])
            if "auth_method" in target.keys() and target["auth_method"]
            else "plex"
        )
        if auth_method != "local":
            raise HTTPException(
                status_code=400,
                detail="This account signs in with Plex, not a password — there is nothing to reset here.",
            )
        from projectionist.web.passwords import password_rejection

        rejection = password_rejection(payload.new_password)
        if rejection:
            raise HTTPException(status_code=400, detail=rejection)
        updated = db.update_user_password(user_id, _hash_password(payload.new_password))
        sa.audit(db, sa.PASSWORD_RESET, actor_id=user.id, target_id=user_id)
        return {"user": updated}


    @router.post("/api/users/{user_id}/sync-seerr")
    def sync_user_seerr(
        user_id: str,
        payload: SeerrSyncPayload,
        user=Depends(require_role("owner")),
    ) -> Dict[str, Any]:
        del user
        updated = sync_user_seerr_from_token(user_id, payload.auth_token, _db())
        return {"user": updated}

    class DeviceCodeIssuePayload(BaseModel):
        label: Optional[str] = Field(default=None, max_length=60)

    class DeviceCodeApprovePayload(BaseModel):
        code: str = Field(..., min_length=1, max_length=32)
        owner_code: Optional[str] = Field(default=None, max_length=64)

    class DeviceCodePayload(BaseModel):
        code: str = Field(..., min_length=1, max_length=32)

    @router.post("/api/auth/device-code")
    def auth_device_code_issue(
        request: Request,
        payload: Optional[DeviceCodeIssuePayload] = Body(default=None),
    ) -> JSONResponse:
        """Start an unsigned browser code sign-in (11h).

        Returns a short 6-character code (XXX-XXX) and a 192-bit poll_token.
        Never issues a session or reveals household account data.
        """
        enforce_rate_limit(
            request, bucket="auth_device_code_issue", limit=20, window_seconds=60
        )
        enforce_household_limit(
            request, bucket="auth_device_code_issue", limit=60, window_seconds=60
        )
        from projectionist.devices.pairing import DevicePairError, issue_browser_code
        from projectionist.web.visitor import asked_from

        label = payload.label if payload is not None else None
        try:
            issued = issue_browser_code(_db(), label=label, asked_from=asked_from(request))
        except DevicePairError as error:
            raise HTTPException(
                status_code=error.status_code, detail=error.detail
            ) from error
        return JSONResponse(
            status_code=200,
            content=issued,
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/auth/device-code/approve")
    def auth_device_code_approve(
        request: Request,
        payload: DeviceCodeApprovePayload,
        user=Depends(get_current_user_dep),
    ) -> JSONResponse:
        """Signed-in member approves a waiting browser code from /link."""
        from projectionist.devices.pairing import COOKIE_ONLY_DETAIL
        from projectionist.web.auth import request_has_bearer

        if request_has_bearer(request):
            raise HTTPException(status_code=403, detail=COOKIE_ONLY_DETAIL)
        enforce_rate_limit(
            request, bucket="auth_device_code_approve", limit=20, window_seconds=60
        )
        from projectionist.devices.pairing import (
            DevicePairError,
            approve_browser_code,
            look_up_code,
        )

        try:
            # The browser's code first, so a mistyped one doesn't use up the owner's.
            look_up_code(_db(), payload.code)
            try:
                owner_code.check_approval(_db(), _settings(), user, payload.owner_code, request)
            except HTTPException:
                from projectionist.devices.pairing import note_claim_failure

                note_claim_failure(_db(), payload.code)
                raise
            approved = approve_browser_code(
                _db(), code=payload.code, user_id=str(user.id)
            )
        except DevicePairError as error:
            raise HTTPException(
                status_code=error.status_code, detail=error.detail
            ) from error
        sa.audit(
            _db(),
            sa.SIGN_IN,
            actor_id=user.id,
            method="device_code_approve",
        )
        return JSONResponse(
            status_code=200,
            content=approved,
            headers={"Cache-Control": "no-store"},
        )

    @router.post("/api/auth/device-code/look")
    def auth_device_code_look(
        request: Request, payload: DeviceCodePayload, user=Depends(get_current_user_dep)
    ) -> JSONResponse:
        """What a TV's or browser's code would sign in, before a member approves it.

        ``needs`` is empty, ``code`` (send ``owner_code`` with the approval) or
        ``set_up`` (this owner has to set one up first).
        """
        from projectionist.devices.pairing import COOKIE_ONLY_DETAIL
        from projectionist.web.auth import request_has_bearer

        if request_has_bearer(request):
            raise HTTPException(status_code=403, detail=COOKIE_ONLY_DETAIL)
        enforce_rate_limit(request, bucket="auth_device_code_look", limit=20, window_seconds=60)
        from projectionist.devices.pairing import DevicePairError, look_up_code

        try:
            found = look_up_code(_db(), payload.code)
        except DevicePairError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        found["needs"] = owner_code.approval_needs(_db(), _settings(), user)
        return JSONResponse(found, headers={"Cache-Control": "no-store"})

    @router.post("/api/auth/device-code/refuse")
    def auth_device_code_refuse(
        request: Request, payload: DeviceCodePayload, user=Depends(get_current_user_dep)
    ) -> JSONResponse:
        """Not me: end a TV's or browser's code."""
        from projectionist.devices.pairing import COOKIE_ONLY_DETAIL
        from projectionist.web.auth import request_has_bearer

        if request_has_bearer(request):
            raise HTTPException(status_code=403, detail=COOKIE_ONLY_DETAIL)
        enforce_rate_limit(request, bucket="auth_device_code_refuse", limit=20, window_seconds=60)
        from projectionist.devices.pairing import DevicePairError, refuse_code

        try:
            refuse_code(_db(), payload.code)
        except DevicePairError as error:
            raise HTTPException(status_code=error.status_code, detail=error.detail) from error
        sa.audit(_db(), sa.SIGN_IN_FAILED, outcome="denied", actor_id=user.id, method="device_code")
        return JSONResponse({"status": "refused"}, headers={"Cache-Control": "no-store"})

    class OwnerCodeStepPayload(BaseModel):
        code: str = Field(..., min_length=1, max_length=64)
        step_token: Optional[str] = Field(default=None, max_length=128)

    @router.get("/api/auth/owner-code/step")
    def auth_owner_code_step(request: Request) -> JSONResponse:
        """The sign-in this browser still has to finish. 410 when there is none."""
        enforce_rate_limit(request, bucket="auth_owner_code_step", limit=30, window_seconds=60)
        token = request.cookies.get(owner_code.STEP_COOKIE) or ""
        return JSONResponse(owner_code.describe_step(token), headers={"Cache-Control": "no-store"})

    @router.post("/api/auth/owner-code/step")
    def auth_owner_code_finish(request: Request, payload: OwnerCodeStepPayload) -> JSONResponse:
        """Step 2: the code. A browser gets its session, an app its device credential."""
        enforce_rate_limit(request, bucket="auth_owner_code_finish", limit=10, window_seconds=60)
        from projectionist.web.auth import row_to_current_user

        app_token = str(payload.step_token or "").strip()
        token = app_token or request.cookies.get(owner_code.STEP_COOKIE) or ""
        db = _db()
        row, step = owner_code.finish_step(db, token, payload.code, request, app=bool(app_token))
        user = row_to_current_user(row)
        detail: Dict[str, Any] = {"method": step.method, "owner_code": True}
        if step.native is not None:
            detail["client_kind"] = step.native["kind"]
        sa.audit(db, sa.SIGN_IN, actor_id=user.id, **detail)
        body: Dict[str, Any] = {"user": user.to_dict(), "authenticated": True}
        if step.native is not None:
            body = _with_device(body, user_id=user.id, client=step.native, request=request)
        answer = JSONResponse(body, headers={"Cache-Control": "no-store"})
        if step.native is None:
            owner_code.clear_step_cookie(answer, request)
            set_session_cookie(answer, user.id, request, db=db)
        return answer

    @router.delete("/api/auth/owner-code/step")
    def auth_owner_code_leave(request: Request) -> JSONResponse:
        """Not you: forget the sign-in that was waiting."""
        enforce_rate_limit(request, bucket="auth_owner_code_step", limit=30, window_seconds=60)
        owner_code.drop_step(request.cookies.get(owner_code.STEP_COOKIE) or "")
        answer = JSONResponse({"status": "gone"}, headers={"Cache-Control": "no-store"})
        owner_code.clear_step_cookie(answer, request)
        return answer

    class OwnerCodePayload(BaseModel):
        code: Optional[str] = Field(default=None, max_length=64)

    class OwnerCodeModePayload(BaseModel):
        mode: Literal["off", "ask", "require"]
        code: Optional[str] = Field(default=None, max_length=64)

    def _setup_answer(body: Dict[str, Any]) -> JSONResponse:
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    @router.get("/api/auth/owner-code")
    def auth_owner_code_status(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        """Whether this owner's code is set up, and when the household asks for it."""
        return owner_code.status(_db(), _settings(), user)

    @router.post("/api/auth/owner-code/setup")
    def auth_owner_code_setup(
        request: Request, payload: OwnerCodePayload, user=Depends(require_role("owner"))
    ) -> JSONResponse:
        """Step 1: a key to scan. Replacing a working code needs the current one."""
        enforce_rate_limit(request, bucket="auth_owner_code_setup", limit=10, window_seconds=60)
        return _setup_answer(
            owner_code.start_setup(_db(), user, code=payload.code, request=request)
        )

    @router.post("/api/auth/owner-code/setup/check")
    def auth_owner_code_check(
        request: Request, payload: OwnerCodePayload, user=Depends(require_role("owner"))
    ) -> JSONResponse:
        """Step 2: the app's code matches, so here are the recovery codes. Shown once."""
        enforce_rate_limit(request, bucket="auth_owner_code_setup", limit=10, window_seconds=60)
        return _setup_answer(
            {"recovery_codes": owner_code.check_setup(_db(), user, str(payload.code or ""))}
        )

    @router.post("/api/auth/owner-code/setup/finish")
    def auth_owner_code_finish_setup(
        request: Request, user=Depends(require_role("owner"))
    ) -> JSONResponse:
        """Step 3: turn it on."""
        enforce_rate_limit(request, bucket="auth_owner_code_setup", limit=10, window_seconds=60)
        return _setup_answer(owner_code.finish_setup(_db(), _settings(), user, request))

    @router.post("/api/auth/owner-code/mode")
    def auth_owner_code_mode(
        request: Request, payload: OwnerCodeModePayload, user=Depends(require_role("owner"))
    ) -> Dict[str, Any]:
        """When the household asks owners for their code."""
        from dataclasses import replace

        from projectionist.config_store import save_settings

        enforce_rate_limit(request, bucket="auth_owner_code_mode", limit=10, window_seconds=60)
        settings = _settings()
        owner_code.change_mode(
            _db(), settings, user, wanted=payload.mode, code=payload.code, request=request
        )
        settings = replace(settings, auth=replace(settings.auth, owner_code_mode=payload.mode))
        save_settings(app_mod.DATA_DIR, settings)
        sa.audit(_db(), sa.SETTINGS_SAVE, actor_id=user.id, fields=["auth.owner_code_mode"])
        return owner_code.status(_db(), settings, user)

    @router.get("/api/auth/device-code/{poll_token}")
    def auth_device_code_poll(
        poll_token: str,
        request: Request,
    ) -> JSONResponse:
        """Poll a browser code using its 192-bit poll_token.

        Once approved by a signed-in member, establishes the waiting browser's
        session cookie once and consumes the code so it cannot be replayed.
        """
        enforce_rate_limit(
            request, bucket="auth_device_code_poll", limit=120, window_seconds=60
        )
        from projectionist.devices.pairing import (
            BROWSER_EXPIRED_DETAIL,
            poll_browser_code,
        )
        from projectionist.web.auth import _user_is_disabled, row_to_current_user

        db = _db()
        result = poll_browser_code(db, poll_token)
        body = dict(result["body"])
        status_code = int(result["http"])
        if status_code != 200 or body.get("status") != "approved":
            return JSONResponse(
                status_code=status_code,
                content=body,
                headers={"Cache-Control": "no-store"},
            )
        user_id = str(body.pop("user_id", "") or "")
        row = db.get_user(user_id) if user_id else None
        if row is None or _user_is_disabled(row):
            return JSONResponse(
                status_code=410,
                content={"status": "expired", "detail": BROWSER_EXPIRED_DETAIL},
                headers={"Cache-Control": "no-store"},
            )
        user = row_to_current_user(row)
        sa.audit(db, sa.SIGN_IN, actor_id=user.id, method="device_code")
        resp = JSONResponse(
            status_code=200,
            content={"status": "approved", "authenticated": True, "user": user.to_dict()},
            headers={"Cache-Control": "no-store"},
        )
        set_session_cookie(resp, user.id, request, db=db)
        return resp

    @router.get("/api/linked-accounts")
    def linked_accounts_list(user=Depends(get_current_user_dep)) -> Dict[str, Any]:
        from projectionist.linked_accounts import public_linked_accounts

        return {"items": public_linked_accounts(_db(), str(user.id))}

    @router.post("/api/linked-accounts/{provider}/unlink")
    def linked_accounts_unlink(
        provider: str,
        user=Depends(get_current_user_dep),
    ) -> Dict[str, Any]:
        from projectionist.linked_accounts import public_linked_accounts, unlink_provider

        try:
            unlink_provider(_db(), str(user.id), provider)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return {"items": public_linked_accounts(_db(), str(user.id)), "unlinked": True}

    @router.get("/api/admin/plex-users")
    def admin_plex_users(user=Depends(require_role("owner"))) -> Dict[str, Any]:
        from projectionist.linked_accounts import plex_users_for_invite

        del user
        return {"items": plex_users_for_invite(_db(), _settings())}

    app.include_router(router)
