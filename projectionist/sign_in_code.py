"""A way back in when a sign-in code is lost (OPS-032).

Someone at the server runs::

    python -m projectionist.sign_in_code reset "Their name"

That only leaves a note in the config folder. For the next 15 minutes, the first
sign-in with that account's right password removes the old code, signs the account
out everywhere, records it in the security log, and shows a new code to set up.
The password is still needed, so the command alone opens nothing. No web page or
API can leave the note.

The command reads the database and never writes it, so it is safe to run beside
the server.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Optional, Sequence

NOTE_NAME = "sign-in-code-reset.json"
NOTE_SECONDS = 15 * 60


def note_path(data_dir: Path) -> Path:
    return Path(data_dir) / NOTE_NAME


def leave_note(data_dir: Path, user_id: str, *, now: Optional[float] = None) -> Path:
    path = note_path(data_dir)
    fresh = path.with_name(f".{NOTE_NAME}.{os.getpid()}")
    body = json.dumps({"user_id": user_id, "requested_at": time.time() if now is None else now})
    fresh.unlink(missing_ok=True)
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(body)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # Run as root in the container: the server still has to read and remove it.
        owner = Path(data_dir).stat()
        os.chown(fresh, owner.st_uid, owner.st_gid)
    os.replace(fresh, path)
    return path


def take_note(data_dir: Path, user_id: str, *, now: Optional[float] = None) -> bool:
    """True once, for the account the note names, while it is fresh.

    Call it only after the password was right. A note that can't be removed is not
    honoured, or it would work again. An old one is cleared away.
    """
    path = note_path(data_dir)
    try:
        note = json.loads(path.read_text(encoding="utf-8"))
        age = (time.time() if now is None else now) - float(note["requested_at"])
        named = str(note["user_id"])
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        age, named = -1.0, ""
    fresh = 0 <= age <= NOTE_SECONDS
    if fresh and named != user_id:
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return fresh


def find_account(data_dir: Path, name: str) -> dict[str, Any]:
    """The one account with a password and this name or email. Raises ``LookupError``."""
    database = Path(data_dir) / "projectionist.db"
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
    if not str(found[0]["password_hash"] or ""):
        raise LookupError(f"{found[0]['display_name']} signs in without a password, so there is no code to reset.")
    return found[0]


def _main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m projectionist.sign_in_code",
        description="Let someone who lost their sign-in code set up a new one.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset", help="Allow a new code at the next sign-in, for 15 minutes")
    reset.add_argument("name", help="The account's name or email")
    reset.add_argument("--data-dir", default=os.environ.get("DATA_DIR", "/config"))
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir)
    try:
        account = find_account(data_dir, args.name)
        leave_note(data_dir, str(account["id"]))
    except (LookupError, OSError, sqlite3.Error) as error:
        print(f"Nothing was changed: {error}", file=sys.stderr)
        return 1
    print(
        f"{account['display_name']} can set up a new sign-in code for the next 15 minutes.\n"
        "Sign in with the password now. That removes the old code and its recovery codes,\n"
        "signs the account out everywhere else, and shows a new code to set up."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
