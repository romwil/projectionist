"""One approvals object: single-use, expiry, actor re-check, and youth-join shape."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from projectionist.approvals import create_approval, finish, open_for_actor
from projectionist.library.db import Database
from projectionist.sessions.approvals import ensure_youth_approval, finish_approval, list_approvals, open_approval


class ApprovalsObjectTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "projectionist.db")
        for uid, name in (("youth-1", "Sam"), ("owner-1", "Owner")):
            self.db.create_local_user(
                user_id=uid,
                display_name=name,
                password_hash="x",
                role="owner" if uid == "owner-1" else "member",
            )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_reuse_and_single_use(self) -> None:
        first = create_approval(
            self.db,
            kind="youth_join",
            requester_id="youth-1",
            actor_id="owner-1",
            payload={"session_id": "sess-1"},
            match={"session_id": "sess-1"},
        )
        again = create_approval(
            self.db,
            kind="youth_join",
            requester_id="youth-1",
            actor_id="owner-1",
            payload={"session_id": "sess-1"},
            match={"session_id": "sess-1"},
        )
        self.assertEqual(first, again)
        self.assertIsNone(open_for_actor(self.db, first, actor_id="youth-1"))
        opened = open_for_actor(self.db, first, actor_id="owner-1")
        self.assertIsNotNone(opened)
        self.assertTrue(finish(self.db, first, actor_id="owner-1", decision="approve"))
        self.assertFalse(finish(self.db, first, actor_id="owner-1", decision="approve"))

    def test_expired_row_cannot_be_answered(self) -> None:
        approval_id = create_approval(
            self.db,
            kind="youth_join",
            requester_id="youth-1",
            actor_id="owner-1",
            payload={"session_id": "sess-2"},
            ttl_seconds=0.01,
        )
        time.sleep(0.02)
        self.assertFalse(finish(self.db, approval_id, actor_id="owner-1", decision="not_now"))

    def test_youth_join_keeps_the_old_public_shape(self) -> None:
        approval_id = ensure_youth_approval(
            self.db,
            session_id="sess-3",
            requester_id="youth-1",
            requester_name="Sam",
            owner_id="owner-1",
            ceiling="PG",
            title="Placeholder",
            content_rating="R",
            title_above=True,
        )
        listed = list_approvals(self.db, viewer_id="youth-1")["approvals"][0]
        self.assertEqual(listed["id"], approval_id)
        self.assertNotIn("title", listed)
        owner_view = list_approvals(self.db, viewer_id="owner-1")["approvals"][0]
        self.assertEqual(owner_view["title"], "Placeholder")
        self.assertIsNotNone(open_approval(self.db, approval_id, actor_id="owner-1"))
        self.assertTrue(finish_approval(self.db, approval_id, actor_id="owner-1", decision="not_now"))
