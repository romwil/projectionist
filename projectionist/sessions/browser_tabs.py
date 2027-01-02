"""A signed-in browser tab as a Watch together host.

A cookie is shared by tabs, so the screen id is per tab and kept alive by a
heartbeat. Closing the tab ends the room. A tab never appears in Play in….
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Optional

from projectionist.library.db._shared import begin_immediate

TAB_LEASE_SECONDS = 120
TAB_KIND = "browser"


def _now() -> float:
    return time.time()


def create_tab(db: Any, *, user_id: str, session_jti: str, label: str = "This browser") -> dict[str, Any]:
    tab_id = str(uuid.uuid4())
    now = _now()
    name = " ".join(str(label or "This browser").split())[:40] or "This browser"

    def _write() -> dict[str, Any]:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute(
                """
                INSERT INTO browser_tab_screens (
                    id, user_id, session_jti, label, created_at, last_heartbeat_at, ended_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (tab_id, str(user_id), str(session_jti or ""), name, now, now),
            )
        return {
            "id": tab_id,
            "kind": TAB_KIND,
            "label": name,
            "user_id": str(user_id),
        }

    return db.run_write(_write, label="browser_tab_create")


def heartbeat_tab(db: Any, tab_id: str, *, user_id: str, session_jti: str) -> Optional[dict[str, Any]]:
    tab = get_live_tab(db, tab_id)
    if tab is None:
        return None
    if tab["user_id"] != str(user_id or ""):
        return None
    if tab["session_jti"] and session_jti and tab["session_jti"] != str(session_jti):
        return None

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute(
                """
                UPDATE browser_tab_screens
                SET last_heartbeat_at = ?
                WHERE id = ? AND ended_at IS NULL
                """,
                (_now(), tab["id"]),
            )

    db.run_write(_write, label="browser_tab_heartbeat")
    tab["last_heartbeat_at"] = _now()
    return tab


def end_tab(db: Any, tab_id: str, *, user_id: str) -> bool:
    tab = get_tab(db, tab_id)
    if tab is None or tab["user_id"] != str(user_id or ""):
        return False

    def _write() -> None:
        with db.connect() as conn:
            begin_immediate(conn)
            conn.execute(
                """
                UPDATE browser_tab_screens
                SET ended_at = ?
                WHERE id = ? AND ended_at IS NULL
                """,
                (_now(), tab["id"]),
            )

    db.run_write(_write, label="browser_tab_end")
    from projectionist.sessions.shared import end_shared_session, get_shared_session_for_screen

    session = get_shared_session_for_screen(tab["id"])
    if session is not None and session.state != "ended":
        end_shared_session(session)
    return True


def get_tab(db: Any, tab_id: str) -> Optional[dict[str, Any]]:
    device = str(tab_id or "").strip().lower()
    if not device:
        return None
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT id, user_id, session_jti, label, created_at, last_heartbeat_at, ended_at
            FROM browser_tab_screens
            WHERE id = ?
            """,
            (device,),
        ).fetchone()
    if row is None:
        return None
    return {
        "id": str(row["id"]),
        "user_id": str(row["user_id"] or ""),
        "session_jti": str(row["session_jti"] or ""),
        "label": str(row["label"] or "This browser"),
        "created_at": float(row["created_at"] or 0),
        "last_heartbeat_at": float(row["last_heartbeat_at"] or 0),
        "ended": row["ended_at"] is not None,
        "kind": TAB_KIND,
    }


def get_live_tab(db: Any, tab_id: str) -> Optional[dict[str, Any]]:
    tab = get_tab(db, tab_id)
    if tab is None or tab["ended"]:
        return None
    if tab["last_heartbeat_at"] + TAB_LEASE_SECONDS < _now():
        end_tab(db, tab["id"], user_id=tab["user_id"])
        return None
    return tab


def list_live_tabs(db: Any) -> list[dict[str, Any]]:
    now = _now()
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, user_id, session_jti, label, created_at, last_heartbeat_at, ended_at
            FROM browser_tab_screens
            WHERE ended_at IS NULL
            """
        ).fetchall()
    live: list[dict[str, Any]] = []
    for row in rows:
        last = float(row["last_heartbeat_at"] or 0)
        tab_id = str(row["id"])
        user_id = str(row["user_id"] or "")
        if last + TAB_LEASE_SECONDS < now:
            end_tab(db, tab_id, user_id=user_id)
            continue
        live.append(
            {
                "id": tab_id,
                "user_id": user_id,
                "label": str(row["label"] or "This browser"),
                "kind": TAB_KIND,
            }
        )
    return live


def tab_signed_in_user(db: Any, tab_id: str) -> Optional[str]:
    tab = get_live_tab(db, tab_id)
    if tab is None:
        return None
    return tab["user_id"] or None
