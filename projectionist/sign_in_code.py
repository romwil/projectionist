"""A way back in when a sign-in code is lost (OPS-032).

Someone at the server runs::

    python -m projectionist.sign_in_code reset "Their name"

It prints a one-time code that works for 15 minutes, and leaves only its hash in
the config folder. Signing in with the password and that code removes the old
code, signs the account out everywhere, records it in the security log, and shows
a new code to set up. An owner who signs in with Plex or single sign-on types it at
step 2 instead, and sets up a new code from Settings. Both are needed, so neither the command nor a stolen
password opens anything alone. No web page or API can make one.

The command reads the database and never writes it, so it is safe to run beside
the server.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Optional, Sequence

from projectionist.dbfiles import AmbiguousDatabaseError, resolve_database_path
from projectionist.web.totp import hash_recovery, new_recovery_codes

NOTE_NAME = "sign-in-code-reset.json"
NOTE_SECONDS = 15 * 60


def note_path(data_dir: Path) -> Path:
    return Path(data_dir) / NOTE_NAME


def leave_note(data_dir: Path, user_id: str, *, now: Optional[float] = None) -> str:
    """Write the note and return its one-time code. A new one replaces the last."""
    path = note_path(data_dir)
    fresh = path.with_name(f".{NOTE_NAME}.{os.getpid()}")
    codes, hashes = new_recovery_codes()
    body = json.dumps(
        {
            "user_id": user_id,
            "requested_at": time.time() if now is None else now,
            "code_hash": json.loads(hashes)[0],
        }
    )
    fresh.unlink(missing_ok=True)
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(body)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # Run as root in the container: the server still has to read and remove it.
        owner = Path(data_dir).stat()
        os.chown(fresh, owner.st_uid, owner.st_gid)
    os.replace(fresh, path)
    return codes[0]


def take_note(data_dir: Path, user_id: str, code: str, *, now: Optional[float] = None) -> bool:
    """True once, for the account the note names and its code, while it is fresh.

    Call it only after the password was right. A note that can't be removed is not
    honoured, or it would work again. An old one is cleared away.
    """
    path = note_path(data_dir)
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
        age = (time.time() if now is None else now) - float(note["requested_at"])
        named, wanted = str(note["user_id"]), str(note["code_hash"])
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        age, named, wanted = -1.0, "", ""
    fresh = 0 <= age <= NOTE_SECONDS
    if fresh and (named != user_id or not hmac.compare_digest(hash_recovery(code), wanted)):
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return fresh


def find_account(data_dir: Path, name: str) -> dict[str, Any]:
    """The one account with this name or email that can have a code. Raises ``LookupError``."""
    database = resolve_database_path(Path(data_dir))
    if not database.is_file():
        raise LookupError(f"No Projectionist database in {data_dir}.")
    wanted = " ".join(str(name or "").split()).casefold()
    conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, display_name, email, role, password_hash, totp_confirmed FROM users"
        ).fetchall()
    finally:
        conn.close()
    found = [
        dict(row)
        for row in rows
        if wanted and wanted in {str(row["display_name"] or "").casefold(), str(row["email"] or "").casefold()}
    ]
    if not found:
        raise LookupError(f"No account is called {name!r}.")
    if len(found) > 1:
        raise LookupError(f"More than one account matches {name!r}. Use the email address.")
    if not str(found[0]["password_hash"] or "") and str(found[0]["role"] or "") != "owner":
        raise LookupError(f"{found[0]['display_name']} signs in without a password, so there is no code to reset.")
    return found[0]


def _main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m projectionist.sign_in_code",
        description="Let someone who lost their sign-in code set up a new one.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset", help="Print a one-time code to set up a new one with")
    reset.add_argument("name", help="The account's name or email")
    reset.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "/config"))
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir)
    try:
        account = find_account(data_dir, args.name)
        code = leave_note(data_dir, str(account["id"]))
    except (LookupError, OSError, sqlite3.Error, AmbiguousDatabaseError) as error:
        print(f"Nothing was changed: {error}", file=sys.stderr)
        return 1
    print(
        f"One-time code for {account['display_name']}, good for 15 minutes:\n\n    {code}\n\n"
        "Sign in as usual, and type this where it asks for the code.\n"
        "That removes the old code and its recovery codes and signs the account out\n"
        "everywhere. Then set up a new one."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
