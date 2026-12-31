"""The owner's code after Plex or single sign-on, and when approving a device.

An owner who has set up an authenticator app is asked for its code after a Plex or
OIDC sign-in, and before their account is handed to another browser or TV. Plex or
the identity provider vouching for them is then not enough by itself.

``auth.owner_code_mode`` decides when:

- ``off``: not asked. Clients can learn the step first (``capabilities.owner_code``).
- ``ask``: asked of every owner who has set one up.
- ``require``: also, an owner without one can only sign in from home, and can't
  approve a device until it is set up.

Password sign-ins have their own rule in ``auth.authenticate_local_user``.

A sign-in that waits for its code is kept in memory for ten minutes and five tries.
A browser holds it in an HttpOnly cookie. An app gets it in the response body.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, Request, Response

from projectionist.web.totp import (
    SIGN_IN_CODE_INVALID,
    new_recovery_codes,
    new_secret,
    otpauth_uri,
    take_recovery_code,
    totp_step,
)

logger = logging.getLogger(__name__)

MODES = ("off", "ask", "require")
STEP_COOKIE = "projectionist_owner_step"
STEP_PATH = "/api/auth/owner-code/step"
STEP_SECONDS = 10 * 60
STEP_TRIES = 5
STEPS_CAP = 1024
SETUP_SECONDS = 15 * 60
# Whoever gets this far already has the owner's Plex or SSO account, so tries from
# anywhere run out sooner than a password's do, and the lock grows to a day.
ACCOUNT_FAILURES_PER_LOCK = 20
# Someone holding an owner's session could set up a code of their own. This gives the
# owner a day to act on the notice before that code can make sign-in easier.
NEW_CODE_SECONDS = 24 * 60 * 60

CODE_NEEDED = "Your owner code is needed to finish signing in."
SET_UP_FIRST = (
    "This household asks owners for a code, and yours isn't set up. Sign in from home, "
    "or use a one-time code made on the server."
)
APPROVE_NEEDS_CODE = "Enter your owner code to approve this."
APPROVE_NEEDS_SETUP = "Set up your owner code before you approve a device."
CODE_TOO_NEW = "Your code is less than a day old. It can turn this down 24 hours after you set it up."
CODE_USED = "That code was already used. Wait for the next one."
CODE_LOCKED = "Too many wrong codes. Try again later."
STEP_GONE = "That took too long. Start signing in again."
SETUP_GONE = "That took too long. Start setting up the code again."
SETUP_WRONG = "That code doesn't match. Check the one your app shows now."


def mode(settings: Any) -> str:
    value = str(getattr(getattr(settings, "auth", None), "owner_code_mode", "off") or "off")
    return value if value in MODES else "off"


# --- What is stored ----------------------------------------------------------
def _data_dir():
    from projectionist.web.auth import _data_dir as data_dir

    return data_dir()


def seal(secret: str) -> str:
    """Encrypt a code's secret for the database. The key is not in the database (SEC-053)."""
    from projectionist.secrets_crypto import encrypt_secret

    return encrypt_secret(secret, data_dir=_data_dir())


def unseal(stored: str) -> str:
    """The secret, or empty when it can't be read. Rows from before this are plain."""
    from projectionist.secrets_crypto import decrypt_secret

    return decrypt_secret(stored, data_dir=_data_dir())


def seal_stored(db: Any) -> int:
    """Encrypt secrets written before they were encrypted. Runs at startup."""
    from projectionist.secrets_crypto import is_encrypted_secret

    changed = 0
    for user_id, column, value in db.list_user_totp_secrets():
        if value and not is_encrypted_secret(value):
            changed += int(db.replace_user_totp_secret(user_id, column, old=value, new=seal(value)))
    return changed


def _text(row: Any, key: str) -> str:
    return str(row[key]) if key in row.keys() and row[key] is not None else ""


def is_set_up(row: Any) -> bool:
    return row is not None and _text(row, "totp_confirmed") == "1"


def can_lower_at(row: Any) -> Optional[float]:
    """When this code is old enough to turn the mode down. None when it already is.

    A code from before ages were kept has no time, and doesn't wait.
    """
    if not is_set_up(row) or not _text(row, "totp_set_at"):
        return None
    at = float(row["totp_set_at"]) + NEW_CODE_SECONDS
    return at if at > time.time() else None


def recovery_left(row: Any) -> int:
    try:
        return len(json.loads(_text(row, "totp_recovery_hashes") or "[]"))
    except (ValueError, TypeError):
        return 0


# --- Checking a code ---------------------------------------------------------
def _lock_keys(user_id: str, address: str) -> Tuple[str, str]:
    from projectionist.web.account_throttle import account_key, login_key

    name = f"owner-code:{user_id}"
    return login_key(name, address), account_key(name)


def check_code(db: Any, user_id: str, code: str, request: Request, *, method: str) -> None:
    """Raise unless ``code`` is this account's current code or an unused recovery code.

    Each code works once. Every wrong one counts, wherever it was typed.
    """
    from projectionist import security_audit as sa
    from projectionist.web.account_throttle import account_throttle
    from projectionist.web.rate_limit import limit_key
    from projectionist.web.visitor import identify

    visitor = identify(request)
    here, everywhere = _lock_keys(user_id, limit_key(visitor.address))
    if account_throttle.locked(here) or (visitor.outside and account_throttle.locked(everywhere)):
        raise HTTPException(status_code=429, detail=CODE_LOCKED)

    row = db.get_user(user_id)
    submitted = str(code or "").strip()
    if is_set_up(row) and submitted:
        step = totp_step(unseal(_text(row, "totp_secret")), submitted)
        if step is not None:
            if not db.use_user_totp_step(user_id, step):
                raise HTTPException(status_code=403, detail=CODE_USED)
            account_throttle.record_success(here)
            return
        stored = _text(row, "totp_recovery_hashes")
        remaining = take_recovery_code(stored, submitted)
        if remaining is not None and db.swap_user_recovery_hashes(
            user_id, old=stored, new=remaining
        ):
            account_throttle.record_success(here)
            return

    locks = (
        account_throttle.record_failure(here),
        account_throttle.record_failure(everywhere, per_lock=ACCOUNT_FAILURES_PER_LOCK),
    )
    sa.audit(db, sa.SIGN_IN_FAILED, outcome="denied", target_id=user_id, method=method)
    started = max((s for s in locks if s is not None), default=None)
    if started is not None:
        minutes = max(1, int(started / 60))
        sa.audit(
            db,
            sa.SIGN_IN_LOCKED,
            outcome="locked",
            target_id=user_id,
            kind="owner_code",
            lock_minutes=minutes,
        )
    raise HTTPException(status_code=403, detail=SIGN_IN_CODE_INVALID)


# --- Step 2 of a sign-in -----------------------------------------------------
@dataclass
class _Step:
    user_id: str
    name: str
    method: str
    epoch: int
    set_up: bool
    native: Optional[Dict[str, str]]
    expires_at: float
    tries: int = 0


_steps_lock = threading.Lock()
_steps: Dict[str, _Step] = {}


def clear_steps() -> None:
    """Test helper."""
    with _steps_lock:
        _steps.clear()


def _digest(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _epoch(row: Any) -> int:
    from projectionist.web.auth import _session_epoch_from_row

    return _session_epoch_from_row(row)


def begin_step(
    db: Any,
    settings: Any,
    request: Request,
    *,
    user_id: str,
    method: str,
    native: Optional[Dict[str, str]] = None,
) -> Optional[Tuple[str, Dict[str, Any]]]:
    """``(token, body)`` when this sign-in still needs a code. None when it is complete."""
    from projectionist.web.visitor import identify

    chosen = mode(settings)
    row = db.get_user(user_id)
    if chosen == "off" or row is None or str(row["role"] or "") != "owner":
        return None
    ready = is_set_up(row)
    if not ready:
        if chosen != "require":
            return None
        visitor = identify(request)
        if visitor.known and not visitor.outside:
            return None
    token = secrets.token_urlsafe(32)
    now = time.time()
    step = _Step(
        user_id=user_id,
        name=str(row["display_name"] or ""),
        method=method,
        epoch=_epoch(row),
        set_up=ready,
        native=native,
        expires_at=now + STEP_SECONDS,
    )
    with _steps_lock:
        for key in [k for k, s in _steps.items() if s.expires_at < now]:
            del _steps[key]
        while len(_steps) >= STEPS_CAP:
            del _steps[next(iter(_steps))]
        _steps[_digest(token)] = step
    return token, _describe(step)


def _describe(step: _Step) -> Dict[str, Any]:
    return {
        "detail": CODE_NEEDED if step.set_up else SET_UP_FIRST,
        "code_required": True,
        "set_up": step.set_up,
        "name": step.name,
        "method": step.method,
        "expires_in_seconds": max(0, int(step.expires_at - time.time())),
    }


def _find(token: str, *, app: bool) -> _Step:
    with _steps_lock:
        step = _steps.get(_digest(token))
    # A browser's step is only ever read from its cookie, an app's only from the body.
    if step is None or step.expires_at < time.time() or (step.native is not None) != app:
        raise HTTPException(status_code=410, detail=STEP_GONE)
    return step


def describe_step(token: str) -> Dict[str, Any]:
    return _describe(_find(token, app=False))


def drop_step(token: str) -> None:
    with _steps_lock:
        _steps.pop(_digest(token), None)


def finish_step(
    db: Any, token: str, code: str, request: Request, *, app: bool
) -> Tuple[Any, _Step]:
    """The account's row once its code is right. The step works once."""
    from projectionist.web.auth import _take_sign_in_code_reset, _user_is_disabled

    step = _find(token, app=app)
    with _steps_lock:
        step.tries += 1
        spent = step.tries > STEP_TRIES
    if spent:
        drop_step(token)
        raise HTTPException(status_code=410, detail=STEP_GONE)
    row = db.get_user(step.user_id)
    if row is None or _user_is_disabled(row) or _epoch(row) != step.epoch:
        drop_step(token)
        raise HTTPException(status_code=410, detail=STEP_GONE)
    # Made by someone at the server. It takes the old code away (OPS-032).
    if not _take_sign_in_code_reset(db, step.user_id, str(code or "").strip()):
        check_code(db, step.user_id, code, request, method=f"{step.method}_code")
    with _steps_lock:
        if _steps.pop(_digest(token), None) is None:
            raise HTTPException(status_code=410, detail=STEP_GONE)
    return db.get_user(step.user_id), step


def set_step_cookie(response: Response, token: str, request: Request) -> None:
    from projectionist.web.auth import _cookie_should_be_secure

    response.set_cookie(
        key=STEP_COOKIE,
        value=token,
        max_age=STEP_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_cookie_should_be_secure(request),
        path=STEP_PATH,
    )


def clear_step_cookie(response: Response, request: Request) -> None:
    from projectionist.web.auth import _cookie_should_be_secure

    response.delete_cookie(
        key=STEP_COOKIE, path=STEP_PATH, secure=_cookie_should_be_secure(request)
    )


# --- Approving another device ------------------------------------------------
def approval_needs(db: Any, settings: Any, user: Any) -> str:
    """``""``, ``"code"`` or ``"set_up"``: what this person must do to approve a device."""
    chosen = mode(settings)
    if chosen == "off" or str(getattr(user, "role", "") or "") != "owner":
        return ""
    if is_set_up(db.get_user(str(user.id))):
        return "code"
    return "set_up" if chosen == "require" else ""


def check_approval(
    db: Any, settings: Any, user: Any, code: Optional[str], request: Request
) -> None:
    needs = approval_needs(db, settings, user)
    if needs == "set_up":
        raise HTTPException(status_code=403, detail=APPROVE_NEEDS_SETUP)
    if needs == "code":
        if not str(code or "").strip():
            raise HTTPException(status_code=403, detail=APPROVE_NEEDS_CODE)
        check_code(db, str(user.id), str(code), request, method="approve_code")


# --- Setting one up while signed in ------------------------------------------
def status(db: Any, settings: Any, user: Any) -> Dict[str, Any]:
    """What an owner's pages show. The banner and "Finish setting up" both read ``remind``."""
    row = db.get_user(str(user.id))
    chosen = mode(settings)
    ready = is_set_up(row)
    return {
        # False with household login off: there is no account to put a code on.
        "available": row is not None,
        "mode": chosen,
        "set_up": ready,
        "recovery_codes_left": recovery_left(row) if ready else 0,
        "remind": row is not None and chosen != "off" and not ready,
        "can_lower_at": can_lower_at(row),
    }


def owner_code_reminder(settings: Any, db: Any, user: Any) -> bool:
    """For ``/api/features``, so an owner's pages know without another request."""
    if str(getattr(user, "role", "") or "") != "owner" or mode(settings) == "off":
        return False
    return bool(status(db, settings, user)["remind"])


def start_setup(db: Any, user: Any, *, code: Optional[str], request: Request) -> Dict[str, Any]:
    """A new key to scan. Replacing a working code needs that code first."""
    user_id = str(user.id)
    row = db.get_user(user_id)
    if row is None:
        raise HTTPException(status_code=409, detail="Sign in with your own account first.")
    if is_set_up(row):
        if not str(code or "").strip():
            raise HTTPException(status_code=403, detail="Enter your current code first.")
        check_code(db, user_id, str(code), request, method="replace_code")
    secret = new_secret()
    _save_setup(db, user_id, {"secret": secret, "at": time.time()})
    return {"secret": secret, "otpauth_uri": otpauth_uri(secret, str(row["display_name"] or ""))}


def _save_setup(db: Any, user_id: str, setup: Dict[str, Any]) -> None:
    db.set_user_totp_setup(user_id, seal(json.dumps(setup)))


def _load_setup(db: Any, user_id: str) -> Dict[str, Any]:
    row = db.get_user(user_id)
    try:
        setup = json.loads(unseal(_text(row, "totp_setup")) if row is not None else "")
        if time.time() - float(setup["at"]) <= SETUP_SECONDS:
            return setup
    except (ValueError, KeyError, TypeError):
        pass
    raise HTTPException(status_code=410, detail=SETUP_GONE)


def check_setup(db: Any, user: Any, code: str) -> List[str]:
    """Prove the app shows the right code, then hand out recovery codes. Nothing is on yet."""
    user_id = str(user.id)
    setup = _load_setup(db, user_id)
    step = totp_step(str(setup["secret"]), code)
    if step is None:
        raise HTTPException(status_code=400, detail=SETUP_WRONG)
    codes, hashes = new_recovery_codes()
    _save_setup(db, user_id, {**setup, "hashes": hashes, "step": step})
    return codes


def finish_setup(db: Any, settings: Any, user: Any, request: Request) -> Dict[str, Any]:
    """Turn the checked code on, and tell the account holder."""
    from projectionist import security_audit as sa

    user_id = str(user.id)
    setup = _load_setup(db, user_id)
    if not setup.get("hashes"):
        raise HTTPException(status_code=409, detail="Check the code from your app first.")
    db.activate_user_totp(
        user_id,
        secret=seal(str(setup["secret"])),
        recovery_hashes_json=str(setup["hashes"]),
        step=int(setup["step"]),
    )
    sa.audit(db, sa.SIGN_IN_CODE_SET, actor_id=user_id, target_id=user_id)
    _tell(db, settings, user_id)
    return status(db, settings, user)


def _tell(db: Any, settings: Any, user_id: str) -> None:
    from projectionist.mail.kit.build import notice_email
    from projectionist.mail.links import front_door
    from projectionist.notifications.service import deliver_notification

    title = "Owner code set up"
    body = "A new owner code was set up on your account. If this was not you, sign out everywhere."
    try:
        deliver_notification(
            db,
            settings,
            user_id=user_id,
            kind="account",
            title=title,
            body=body,
            payload={"event": "sign_in", "path": "/settings/apple-tv"},
            security=True,
            force_inbox=True,
            render=lambda: notice_email(
                None,
                settings,
                None,
                kind="account",
                subject=title,
                eyebrow="Security",
                headline="A new owner code was set up",
                sentence="Signing in to your account can now ask for a code from an authenticator app.",
                facts=[("When", time.strftime("%B %-d, %-I:%M %p UTC", time.gmtime()))],
                button_label="Review devices",
                button_url=front_door(settings, "/settings/apple-tv"),
                second_line="If this was not you, sign out everywhere and tell whoever runs the server.",
                security=True,
            ),
        )
    except Exception:  # noqa: BLE001 - the code is on; a notice that fails must not say otherwise
        logger.warning("Owner code notice could not be delivered", exc_info=True)


def change_mode(
    db: Any, settings: Any, user: Any, *, wanted: str, code: Optional[str], request: Request
) -> None:
    """Raise unless this owner may switch the household to ``wanted``.

    An owner who has a code proves it works first, so nobody locks themself out by
    turning this on. Once it is on, only an owner with a code can change it, and a new
    code waits a day before it can turn it down, so a stolen session can't.
    """
    if wanted not in MODES:
        raise HTTPException(status_code=400, detail="Choose off, ask or require.")
    current = mode(settings)
    row = db.get_user(str(user.id))
    if is_set_up(row):
        if not str(code or "").strip():
            raise HTTPException(status_code=403, detail="Enter your owner code to change this.")
        if MODES.index(wanted) < MODES.index(current) and can_lower_at(row) is not None:
            raise HTTPException(status_code=409, detail=CODE_TOO_NEW)
        check_code(db, str(user.id), str(code), request, method="mode_code")
    elif current != "off" or wanted == "require":
        raise HTTPException(status_code=409, detail="Set up your own code first.")
