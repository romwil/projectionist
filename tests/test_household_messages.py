"""Household messages (design/specs/system.md §3): audience, expiry, withdraw, banner."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings
from projectionist.library.admin_execution import reset_admin_execution_for_tests
from projectionist.library.db import Database
from projectionist.notifications.household_messages import (
    DAY,
    HouseholdMessageError,
    dismiss_banner,
    list_household_messages,
    live_messages_for_user,
    resolve_recipients,
    send_household_message,
    withdraw_household_message,
)

OWNER = "bootstrap-owner"


def _seed(db: Database) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE users SET display_name = 'Owner' WHERE id = ?", (OWNER,))
        for uid, name, youth, disabled in (
            ("adult-1", "Adult One", 0, 0),
            ("adult-2", "Adult Two", 0, 0),
            ("youth-1", "Young One", 1, 0),
            ("gone-1", "Gone", 0, 1),
        ):
            conn.execute(
                "INSERT INTO users (id, display_name, role, created_at, is_youth, disabled) "
                "VALUES (?, ?, 'member', 1.0, ?, ?)",
                (uid, name, youth, disabled),
            )


class HouseholdMessageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        _seed(self.db)
        self.settings = Settings()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def send(self, **kwargs):
        args = {"sender_id": OWNER, "body": "Movie night moves to Saturday.", "now": 1_000.0}
        args.update(kwargs)
        return send_household_message(self.db, self.settings, **args)

    def test_everyone_and_adults_skip_youth_disabled_and_the_sender(self) -> None:
        for audience in ("everyone", "adults"):
            got = resolve_recipients(self.db, audience=audience, sender_id=OWNER)
            self.assertEqual(sorted(got), ["adult-1", "adult-2"])

    def test_youth_get_messages_sent_to_them_by_name(self) -> None:
        got = resolve_recipients(self.db, audience="members", member_ids=["youth-1", "gone-1"], sender_id=OWNER)
        self.assertEqual(got, ["youth-1"])

    def test_empty_body_or_no_one_is_refused(self) -> None:
        with self.assertRaises(HouseholdMessageError):
            self.send(body="   ")
        with self.assertRaises(HouseholdMessageError):
            self.send(audience="members", member_ids=[])
        with self.assertRaises(HouseholdMessageError):
            self.send(audience="nobody")

    def test_send_lands_in_each_inbox_and_is_live_with_a_banner(self) -> None:
        sent = self.send()
        self.assertEqual(sent["recipients"], 2)
        self.assertEqual(sent["delivered"], 2)
        self.assertEqual(sent["expires_at"], 1_000.0 + 7 * DAY)
        live = live_messages_for_user(self.db, "adult-1", now=2_000.0)
        self.assertEqual(len(live), 1)
        self.assertEqual(live[0]["from_name"], "Owner")
        self.assertTrue(live[0]["banner"])
        self.assertEqual(live_messages_for_user(self.db, "youth-1", now=2_000.0), [])
        inbox = self.db.list_notifications_for_user("adult-1", limit=5)
        self.assertEqual(inbox[0]["kind"], "household-message")
        self.assertEqual(inbox[0]["title"], "From Owner")

    def test_closing_the_banner_is_per_member_and_keeps_the_note(self) -> None:
        sent = self.send()
        self.assertTrue(dismiss_banner(self.db, "adult-1", sent["id"], now=2_000.0))
        self.assertFalse(live_messages_for_user(self.db, "adult-1", now=2_000.0)[0]["banner"])
        self.assertTrue(live_messages_for_user(self.db, "adult-2", now=2_000.0)[0]["banner"])
        self.assertFalse(dismiss_banner(self.db, "youth-1", sent["id"], now=2_000.0))

    def test_no_banner_when_the_owner_unticks_it(self) -> None:
        self.send(banner=False)
        self.assertFalse(live_messages_for_user(self.db, "adult-1", now=2_000.0)[0]["banner"])

    def test_it_expires_and_can_be_withdrawn(self) -> None:
        sent = self.send(days=1)
        self.assertEqual(live_messages_for_user(self.db, "adult-1", now=1_000.0 + DAY + 1), [])
        other = self.send(body="Plex is down for an hour tonight.")
        self.assertTrue(withdraw_household_message(self.db, other["id"], now=3_000.0))
        self.assertEqual(live_messages_for_user(self.db, "adult-2", now=3_000.0)[0]["id"], sent["id"])
        kinds = [n["related_id"] for n in self.db.list_notifications_for_user("adult-2", limit=10)]
        self.assertNotIn(other["id"], kinds)
        listed = {m["id"]: m["status"] for m in list_household_messages(self.db, now=3_000.0)}
        self.assertEqual(listed[other["id"]], "withdrawn")
        self.assertEqual(listed[sent["id"]], "live")
        self.assertFalse(withdraw_household_message(self.db, "nope"))

    def test_email_and_push_only_when_ticked(self) -> None:
        with patch("projectionist.notifications.service.deliver_notification") as deliver:
            deliver.return_value = {"notification": {"id": "n"}}
            self.send()
            kwargs = deliver.call_args.kwargs
            self.assertFalse(kwargs["allow_email"])
            self.assertFalse(kwargs["allow_apprise"])
            self.send(email=True, push=True)
            kwargs = deliver.call_args.kwargs
            self.assertTrue(kwargs["allow_email"])
            self.assertTrue(kwargs["force_email"])
            self.assertTrue(kwargs["allow_apprise"])


class HouseholdMessageRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_execution_for_tests()
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        _seed(app_mod._db())

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_execution_for_tests()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        self._tmpdir.cleanup()

    def test_send_list_withdraw(self) -> None:
        bad = self.client.post("/api/admin/household-messages", json={"body": " "})
        self.assertEqual(bad.status_code, 400)
        sent = self.client.post(
            "/api/admin/household-messages",
            json={"body": "Popcorn's on me.", "audience": "members", "member_ids": ["adult-1"]},
        )
        self.assertEqual(sent.status_code, 200, sent.text)
        message = sent.json()["message"]
        self.assertEqual(message["recipients"], 1)
        listed = self.client.get("/api/admin/household-messages").json()["items"]
        self.assertEqual(listed[0]["id"], message["id"])
        self.assertEqual(listed[0]["status"], "live")
        gone = self.client.post(f"/api/admin/household-messages/{message['id']}/withdraw")
        self.assertEqual(gone.status_code, 200)
        self.assertIsNotNone(gone.json()["message"]["withdrawn_at"])
        self.assertEqual(self.client.post("/api/admin/household-messages/nope/withdraw").status_code, 404)

    def test_member_reads_live_and_closes_the_banner(self) -> None:
        # The owner can be a recipient when sent to by name; the member API is the same for all.
        db = self.app_mod._db()
        sent = send_household_message(
            db, Settings(), sender_id="adult-1", body="Hello house.", audience="members", member_ids=[OWNER]
        )
        live = self.client.get("/api/household-messages").json()["items"]
        self.assertEqual([m["id"] for m in live], [sent["id"]])
        self.assertTrue(live[0]["banner"])
        self.assertEqual(self.client.post(f"/api/household-messages/{sent['id']}/dismiss").status_code, 200)
        self.assertFalse(self.client.get("/api/household-messages").json()["items"][0]["banner"])
        self.assertEqual(self.client.post("/api/household-messages/nope/dismiss").status_code, 404)


if __name__ == "__main__":
    unittest.main()
