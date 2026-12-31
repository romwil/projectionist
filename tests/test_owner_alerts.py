"""Red Needs-attention rows reach owners by email and Apprise, once a day per kind (OPS-035)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.config_store import MailSettings, OwnerAlertSettings, Settings
from projectionist.library.db import Database
from projectionist.notifications import owner_alerts
from projectionist.web.auth import _hash_password
from tests.test_phase6_owner_ops import _Household

NOW = 1_800_000_000.0

RED_BACKUP = {
    "id": "backup-offsite-stale",
    "kind": "backup",
    "severity": "high",
    "title": "Last off-box backup was 40 hours ago",
    "detail": "Press Check destination on Health, then Copy now.",
    "to": "/admin/system/health#admin-backup-offsite",
}
RED_SECRETS = {
    "id": "secrets-unreadable",
    "kind": "secrets",
    "severity": "high",
    "title": "Saved keys can't be read",
    "detail": "Re-enter each key and press Test.",
    "to": "/admin/connections",
}
AMBER_TASKS = {"id": "tasks-failed", "kind": "tasks", "severity": "medium", "title": "1 task failed", "detail": "x"}
AMBER_BACKUP = {"id": "backup-off", "kind": "backup", "severity": "medium", "title": "Backups are off", "detail": "x"}


def _mail_settings(**alerts: bool) -> Settings:
    settings = Settings()
    settings.mail = MailSettings(enabled=True, provider="smtp", smtp_host="smtp.invalid", from_email="pj@example.com")
    settings.owner_alerts = OwnerAlertSettings(**alerts)
    return settings


class SendOwnerAlertsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "projectionist.db")
        self.db.create_local_user(
            user_id="owner-1", display_name="owner", password_hash=_hash_password("x" * 12), role="owner",
            email="owner@example.com",
        )
        self.db.create_local_user(
            user_id="member-1", display_name="member", password_hash=_hash_password("x" * 12), role="member",
            email="member@example.com",
        )
        self.sent: list = []
        mailer = patch(
            "projectionist.notifications.service.send_mail",
            side_effect=lambda settings, *, to_email, rendered: self.sent.append((to_email, rendered)),
        )
        mailer.start()
        self.addCleanup(mailer.stop)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _send(self, items, settings=None, now=NOW):
        return owner_alerts.send_owner_alerts(self.db, settings or _mail_settings(), self.data_dir, items, now=now)

    def test_only_red_rows_of_known_kinds_are_sent(self) -> None:
        grouped = owner_alerts.red_rows([RED_BACKUP, AMBER_TASKS, AMBER_BACKUP, RED_SECRETS])
        self.assertEqual(set(grouped), {"backup", "secrets"})
        self.assertEqual(grouped["backup"], [RED_BACKUP])

    def test_red_row_is_emailed_to_owners_only_and_not_put_in_the_inbox(self) -> None:
        result = self._send([RED_BACKUP, AMBER_TASKS])
        self.assertEqual(result["sent"], ["backup"])
        self.assertEqual([to for to, _ in self.sent], ["owner@example.com"])
        rendered = self.sent[0][1]
        self.assertIn("Needs attention: Last off-box backup was 40 hours ago", rendered.subject)
        self.assertIn("Copy now", rendered.text)
        self.assertIn("Mail & alerts", rendered.text)
        self.assertEqual(self.db.count_unread_notifications("owner-1"), 0)

    def test_each_kind_goes_at_most_once_a_day(self) -> None:
        self.assertEqual(self._send([RED_BACKUP])["sent"], ["backup"])
        again = self._send([RED_BACKUP, RED_SECRETS], now=NOW + 3600)
        self.assertEqual(again["sent"], ["secrets"])
        self.assertEqual(again["recent"], ["backup"])
        self.assertEqual(len(self.sent), 2)
        next_day = self._send([RED_BACKUP], now=NOW + 24 * 3600)
        self.assertEqual(next_day["sent"], ["backup"])
        state = json.loads((self.data_dir / owner_alerts.STATE_NAME).read_text())
        self.assertEqual(state["sent"]["backup"], NOW + 24 * 3600)

    def test_a_kind_switched_off_is_not_sent(self) -> None:
        result = self._send([RED_BACKUP, RED_SECRETS], settings=_mail_settings(backup=False))
        self.assertEqual(result["muted"], ["backup"])
        self.assertEqual(result["sent"], ["secrets"])

    def test_nothing_set_up_to_send_through(self) -> None:
        result = self._send([RED_BACKUP], settings=Settings())
        self.assertEqual(result["status"], "no_channel")
        self.assertFalse((self.data_dir / owner_alerts.STATE_NAME).exists())

    def test_a_failed_send_is_tried_again_next_hour(self) -> None:
        from projectionist.mail import MailSendError

        with patch("projectionist.notifications.service.send_mail", side_effect=MailSendError("refused")):
            failed = self._send([RED_BACKUP])
        self.assertEqual(failed["sent"], [])
        self.assertEqual(failed["failed"][0]["kind"], "backup")
        self.assertIn("refused", failed["failed"][0]["errors"][0])
        self.assertEqual(self._send([RED_BACKUP], now=NOW + 3600)["sent"], ["backup"])

    def test_only_the_destinations_that_failed_are_tried_again(self) -> None:
        from projectionist.mail import MailSendError

        self.db.create_local_user(
            user_id="owner-2", display_name="owner2", password_hash=_hash_password("x" * 12), role="owner",
            email="second@example.com",
        )
        settings = _mail_settings()
        settings.apprise.enabled = True
        settings.apprise.urls = "json://localhost/hook"

        def flaky_mail(settings, *, to_email, rendered):
            if to_email == "second@example.com":
                raise MailSendError("mailbox full")
            self.sent.append((to_email, rendered))

        pushes: list = []
        with patch("projectionist.notifications.service.send_mail", side_effect=flaky_mail), patch(
            "projectionist.notifications.apprise_transport.send_apprise",
            side_effect=lambda settings, **kw: pushes.append(kw),
        ):
            first = self._send([RED_BACKUP], settings=settings)
        self.assertEqual(first["sent"], ["backup"])
        self.assertIn("mailbox full", first["failed"][0]["errors"][0])
        self.assertEqual(len(pushes), 1)

        self.sent.clear()
        with patch(
            "projectionist.notifications.apprise_transport.send_apprise",
            side_effect=lambda settings, **kw: pushes.append(kw),
        ):
            retry = self._send([RED_BACKUP], settings=settings, now=NOW + 3600)
        self.assertEqual(retry["sent"], ["backup"])
        self.assertEqual([to for to, _ in self.sent], ["second@example.com"])
        self.assertEqual(len(pushes), 1)
        later = self._send([RED_BACKUP], settings=settings, now=NOW + 7200)
        self.assertEqual(later["recent"], ["backup"])

    def test_a_failed_push_is_tried_again_without_emailing_again(self) -> None:
        from projectionist.notifications.apprise_transport import AppriseSendError

        settings = _mail_settings()
        settings.apprise.enabled = True
        settings.apprise.urls = "json://localhost/hook"
        with patch(
            "projectionist.notifications.apprise_transport.send_apprise", side_effect=AppriseSendError("down")
        ):
            first = self._send([RED_BACKUP], settings=settings)
        self.assertEqual(first["sent"], ["backup"])
        self.assertEqual(len(self.sent), 1)
        pushes: list = []
        with patch(
            "projectionist.notifications.apprise_transport.send_apprise",
            side_effect=lambda settings, **kw: pushes.append(kw),
        ):
            self._send([RED_BACKUP], settings=settings, now=NOW + 3600)
        self.assertEqual(len(pushes), 1)
        self.assertEqual(len(self.sent), 1)

    def test_an_owner_added_after_many_members_still_gets_it(self) -> None:
        for n in range(100):
            self.db.create_local_user(user_id=f"m-{n}", display_name=f"m{n}", password_hash="x", role="member")
        self.db.create_local_user(
            user_id="owner-late", display_name="late", password_hash="x", role="owner", email="late@example.com"
        )
        self._send([RED_BACKUP])
        self.assertEqual(sorted(to for to, _ in self.sent), ["late@example.com", "owner@example.com"])

    def test_channel_status_counts_owner_destinations(self) -> None:
        owners = owner_alerts.alert_owners(self.db)
        self.assertEqual(owner_alerts.channel_status(Settings(), owners), {"email": False, "apprise": False})
        self.db.update_user_profile("owner-1", apprise_urls="json://localhost/owner")
        owners = owner_alerts.alert_owners(self.db)
        self.assertEqual(owner_alerts.channel_status(Settings(), owners), {"email": False, "apprise": True})
        self.db.update_user_profile("owner-1", apprise_urls="")
        no_address = [{**o, "email": None, "notification_email": None} for o in owners]
        self.assertFalse(owner_alerts.channel_status(_mail_settings(), no_address)["email"])

    def test_apprise_gets_a_short_push_with_the_overview_link(self) -> None:
        settings = Settings()
        settings.apprise.enabled = True
        settings.apprise.urls = "json://localhost/hook"
        settings.household_domain = "pj.example.com"
        pushes: list = []
        with patch(
            "projectionist.notifications.apprise_transport.send_apprise",
            side_effect=lambda settings, **kw: pushes.append(kw),
        ):
            result = self._send([RED_BACKUP], settings=settings)
        self.assertEqual(result["sent"], ["backup"])
        self.assertEqual(len(pushes), 1)
        self.assertIn("needs attention", pushes[0]["title"])
        self.assertIn("/admin/system/health#admin-backup-offsite", pushes[0]["body"])
        self.assertEqual(self.sent, [])


class OwnerAlertSettingsTests(unittest.TestCase):
    def test_defaults_on_and_survive_a_round_trip(self) -> None:
        self.assertTrue(all(vars(Settings().owner_alerts).values()))
        loaded = Settings.from_mapping({"owner_alerts": {"backup": False, "people": "no"}})
        self.assertFalse(loaded.owner_alerts.backup)
        self.assertFalse(loaded.owner_alerts.people)
        self.assertTrue(loaded.owner_alerts.secrets)

    def test_settings_put_keeps_the_switches(self) -> None:
        from projectionist.web.setup import preserve_backup_settings

        existing = Settings.from_mapping({"owner_alerts": {"secrets": False}})
        merged: dict = {"owner_alerts": {"secrets": True}}
        preserve_backup_settings(existing, merged)
        self.assertFalse(merged["owner_alerts"]["secrets"])


class OwnerAlertTaskTests(unittest.TestCase):
    def test_task_sends_the_off_box_row(self) -> None:
        from projectionist.scheduler.tasks import owner_alerts as task

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            db = Database(data_dir / "projectionist.db")
            db.create_local_user(
                user_id="owner-1", display_name="owner", password_hash=_hash_password("x" * 12), role="owner",
                email="owner@example.com",
            )
            settings = _mail_settings()
            settings.backup.offsite_enabled = True
            sent: list = []
            with patch(
                "projectionist.notifications.service.send_mail",
                side_effect=lambda settings, *, to_email, rendered: sent.append(rendered.subject),
            ):
                result = asyncio.run(task.make_run(None)(db, settings, lambda: False))
        self.assertIn("backup", result["sent"])
        self.assertTrue(any("off-box" in subject for subject in sent), sent)


class OwnerAlertRouteTests(_Household):
    def test_owner_reads_and_saves_switches_members_cannot(self) -> None:
        owner = self._client_for("owner")
        resp = owner.get("/api/admin/owner-alerts")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual([k["id"] for k in body["kinds"]], ["backup", "secrets", "people", "recovery"])
        self.assertTrue(all(k["enabled"] for k in body["kinds"]))
        self.assertFalse(body["email_ready"])

        resp = owner.put("/api/admin/owner-alerts", json={"people": False})
        self.assertEqual(resp.status_code, 200, resp.text)
        kinds = {k["id"]: k["enabled"] for k in resp.json()["kinds"]}
        self.assertEqual(kinds, {"backup": True, "secrets": True, "people": False, "recovery": True})
        saved = Settings.load(self.data_dir / "settings.json")
        self.assertFalse(saved.owner_alerts.people)
        self.assertTrue(self._events("owner_alerts.saved"))

        for name in ("member", "youth"):
            client = self._client_for(name)
            self.assertEqual(client.get("/api/admin/owner-alerts").status_code, 403)
            self.assertEqual(client.put("/api/admin/owner-alerts", json={"backup": False}).status_code, 403)

    def test_saves_write_only_the_section_and_toggles_do_not_undo_each_other(self) -> None:
        from projectionist.config_store import save_settings

        owner = self._client_for("owner")
        path = self.data_dir / "settings.json"
        stale = Settings.load(path)
        before = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(owner.put("/api/admin/owner-alerts", json={"people": False}).status_code, 200)
        self.assertEqual(owner.put("/api/admin/owner-alerts", json={"secrets": False}).status_code, 200)
        after = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual({k: after[k] for k in before if k != "owner_alerts"}, {k: v for k, v in before.items() if k != "owner_alerts"})
        self.assertEqual(set(after) - set(before), {"owner_alerts"})
        save_settings(self.data_dir, stale)
        saved = Settings.load(path).owner_alerts
        self.assertFalse(saved.people)
        self.assertFalse(saved.secrets)
        self.assertTrue(saved.backup)

    def test_channel_warning_counts_an_owners_own_apprise(self) -> None:
        owner = self._client_for("owner")
        self.assertFalse(owner.get("/api/admin/owner-alerts").json()["apprise_ready"])
        self.db.update_user_profile("local-owner", apprise_urls="json://localhost/owner")
        self.assertTrue(owner.get("/api/admin/owner-alerts").json()["apprise_ready"])

    def test_last_sent_time_is_shown(self) -> None:
        (self.data_dir / owner_alerts.STATE_NAME).write_text(json.dumps({"sent": {"backup": time.time()}}))
        body = self._client_for("owner").get("/api/admin/owner-alerts").json()
        backup = next(k for k in body["kinds"] if k["id"] == "backup")
        self.assertIsNotNone(backup["last_sent_at"])


if __name__ == "__main__":
    unittest.main()
