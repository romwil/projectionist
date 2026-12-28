"""Per-account sign-in lock (SEC-018).

Ten failures from one address lock that username for that address, or lock an
invite. The next ten lock for twice as long, up to 24 hours. A success clears
the count.

Fifty failures for one username from anywhere also lock it, for up to an hour,
but only for visitors from outside at an address where that account has not
signed in with its password lately. Plex and OIDC sign-ins are never locked. So guesses cannot be spread across many addresses, and a
stranger cannot keep a member out at home or on a device they already use.

State stays in process memory. The raw invite token and the password are never
stored.
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass

FAILURES_PER_LOCK = 10
BASE_LOCK_SECONDS = 15 * 60
MAX_LOCK_SECONDS = 24 * 60 * 60
ACCOUNT_FAILURES_PER_LOCK = 50
ACCOUNT_MAX_LOCK_SECONDS = 60 * 60
KNOWN_ADDRESS_SECONDS = 30 * 24 * 60 * 60
# Names and addresses come from strangers, so both tables have an end.
BUCKETS_CAP = 8192
KNOWN_CAP = 2048

GENERIC_LOGIN_DETAIL = "Invalid username or password"
GENERIC_INVITE_DETAIL = "This invite can't be used."


def lock_seconds_for_round(round_number: int, *, longest: int = MAX_LOCK_SECONDS) -> int:
    """``round_number`` 1 is 15 minutes. Each later round doubles, capped at a day."""
    if round_number < 1:
        return 0
    # 2**6 * 15 min is 16 hours; 2**7 is 32 hours, so the cap applies there.
    shift = min(round_number - 1, 16)
    return min(BASE_LOCK_SECONDS * (2**shift), longest)


def _account(username: str) -> str:
    """A fixed-length name for the account, however long the submitted one is."""
    name = " ".join(str(username or "").split()).casefold()
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]


def login_key(username: str, address: str) -> str:
    """One username from one address."""
    return f"login:{_account(username)}:{address}"


def account_key(username: str) -> str:
    """One username from anywhere."""
    return f"account:{_account(username)}"


def invite_key(token: str) -> str:
    """Key a redeem attempt by invite id, or by a hash when the token is not valid."""
    from projectionist.invites import parse_invite_token

    try:
        invite_id, _raw = parse_invite_token(token)
    except ValueError:
        digest = hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()
        return f"invite-unparsed:{digest}"
    return f"invite:{invite_id}"


@dataclass
class _Bucket:
    failures: int = 0
    locked_until: float = 0.0
    rounds: int = 0


class AccountThrottle:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, _Bucket] = {}
        self._known: dict[str, float] = {}
        self._now = time.monotonic

    def locked(self, key: str, *, now: float | None = None) -> bool:
        moment = self._now() if now is None else now
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                return False
            return bucket.locked_until > moment

    def record_failure(
        self,
        key: str,
        *,
        now: float | None = None,
        per_lock: int = FAILURES_PER_LOCK,
        longest: int = MAX_LOCK_SECONDS,
    ) -> int | None:
        """Count one failure. Return the new lock length in seconds when a lock starts."""
        moment = self._now() if now is None else now
        with self._lock:
            if key not in self._buckets:
                self._make_room(moment)
            bucket = self._buckets.setdefault(key, _Bucket())
            if bucket.locked_until > moment:
                return None
            bucket.failures += 1
            if bucket.failures % per_lock != 0:
                return None
            bucket.rounds += 1
            seconds = lock_seconds_for_round(bucket.rounds, longest=longest)
            bucket.locked_until = moment + seconds
            return seconds

    def record_success(self, key: str) -> None:
        with self._lock:
            self._buckets.pop(key, None)

    def _make_room(self, moment: float) -> None:
        """Drop the oldest counts that lock nothing. Only when every one is a lock do
        locks go, the ones nearest their end first."""
        if len(self._buckets) < BUCKETS_CAP:
            return
        spare = [key for key, bucket in self._buckets.items() if bucket.locked_until <= moment]
        ending = sorted(self._buckets, key=lambda key: self._buckets[key].locked_until)
        for key in (spare or ending)[: BUCKETS_CAP // 8]:
            del self._buckets[key]

    # --- password sign-in ---------------------------------------------------
    def sign_in_locked(self, username: str, *, address: str, outside: bool) -> bool:
        if self.locked(login_key(username, address)):
            return True
        return outside and self.locked(account_key(username)) and not self._is_known(username, address)

    def sign_in_failed(self, username: str, *, address: str) -> int | None:
        """Count it for this address and for the account. Returns a new lock's length."""
        here = self.record_failure(login_key(username, address))
        everywhere = self.record_failure(
            account_key(username), per_lock=ACCOUNT_FAILURES_PER_LOCK, longest=ACCOUNT_MAX_LOCK_SECONDS
        )
        return max((s for s in (here, everywhere) if s is not None), default=None)

    def sign_in_worked(self, username: str, *, address: str) -> None:
        """Forget this address's failures and remember the address. The account's own
        count stays: a member signing in must not give a stranger fifty more tries."""
        key = login_key(username, address)
        self.record_success(key)
        with self._lock:
            self._known.pop(key, None)
            self._known[key] = self._now()
            while len(self._known) > KNOWN_CAP:
                del self._known[next(iter(self._known))]

    def _is_known(self, username: str, address: str) -> bool:
        with self._lock:
            seen = self._known.get(login_key(username, address))
        return seen is not None and self._now() - seen < KNOWN_ADDRESS_SECONDS

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._known.clear()


account_throttle = AccountThrottle()


def clear_account_throttle() -> None:
    """Test helper."""
    account_throttle.clear()
