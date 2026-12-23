"""Native Play scratch folders: ``<data>/playback/sessions/<session id>``.

A session writes its runs (HLS segments) and captions there. The folder goes
when the session closes; the prune removes what a crash or an older release
left behind. An open session's folder is never touched.
"""

from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# A folder this young may belong to a session that is still being opened.
FOLDER_GRACE_S = 10 * 60.0


def sessions_root(data_dir: Path) -> Path:
    return Path(data_dir) / "playback" / "sessions"


def remove_session_folder(data_dir: Path, session_id: str) -> bool:
    """Delete one session's folder. Only ever a real, direct child of the sessions root."""
    name = str(session_id or "")
    if not name or name in {".", ".."} or "/" in name or "\\" in name:
        return False
    target = sessions_root(data_dir) / name
    if target.is_symlink() or not target.is_dir():
        return False
    # ffmpeg was just told to stop and may still write; the prune takes what is left.
    shutil.rmtree(target, ignore_errors=True)
    return not target.exists()


def prune_session_folders(
    db: Any, data_dir: Path, *, now: Optional[float] = None, grace_s: float = FOLDER_GRACE_S
) -> int:
    """Delete the folders no open session owns. Returns how many went."""
    from projectionist.playback.store import SessionStore

    root = sessions_root(data_dir)
    if not root.is_dir():
        return 0
    moment = time.time() if now is None else float(now)
    children = [child for child in root.iterdir() if child.is_dir() and not child.is_symlink()]
    # Read the open sessions after listing, so one opened meanwhile is never a candidate.
    open_ids = {session.id for session in SessionStore(db).active()}
    removed = 0
    for child in children:
        if child.name in open_ids:
            continue
        try:
            if child.stat().st_mtime > moment - grace_s:
                continue
        except OSError:
            continue
        removed += int(remove_session_folder(data_dir, child.name))
    if removed:
        logger.info("Native Play session folders: removed %d", removed)
    return removed
