"""Tests for the P3b notification + mail platform."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import AppriseSettings, MailSettings, Settings
from projectionist.library.db import Database
from projectionist.mail.transport import MailSendResult, mail_configured
from projectionist.notifications.apprise_transport import (
    AppriseSendResult,
    apprise_install_configured,
    split_apprise_urls,
)
from projectionist.notifications.arrivals import notify_arrivals
from projectionist.notifications.newsletters import (
    build_member_newsletter,
    deliver_weekly_newsletters,
    structured_digest_picks,
)
from projectionist.notifications.service import deliver_notification, notification_channel_offerings
from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.admin_job_helpers import reset_admin_jobs, wait_admin_job
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class MailTransportTests(unittest.TestCase):
    def test_mail_configured_requires_provider_and_from(self) -> None:
        self.assertFalse(mail_configured(MailSettings()))
        self.assertFalse(
            mail_configured(MailSettings(enabled=True, provider="smtp", smtp_host="smtp.example"))
        )
        self.assertTrue(
            mail_configured(
                MailSettings(
                    enabled=True,
                    provider="smtp",
                    smtp_host="smtp.example",
                    from_email="curator@example.com",
                )
            )
        )
        self.assertTrue(
            mail_configured(
                MailSettings(
                    enabled=True,
                    provider="resend",
                    resend_api_key="re_test",
                    from_email="curator@example.com",
                )
            )
        )


class AppriseTransportTests(unittest.TestCase):
    def test_split_and_install_configured(self) -> None:
        self.assertEqual(
            split_apprise_urls("discord://a/b\n# comment\ntgram://bot/chat"),
            ["discord://a/b", "tgram://bot/chat"],
        )
        self.assertFalse(apprise_install_configured(AppriseSettings()))
        self.assertFalse(
            apprise_install_configured(AppriseSettings(enabled=True, urls=""))
        )
        self.assertTrue(
            apprise_install_configured(
                AppriseSettings(enabled=True, urls="json://localhost/notify")
            )
        )

    def test_channel_offerings_flag_owner_required_email(self) -> None:
        offerings = {row["id"]: row for row in notification_channel_offerings(Settings())}
        self.assertFalse(offerings["inbox"]["requires_owner"])
        self.assertTrue(offerings["email"]["requires_owner"])
        self.assertFalse(offerings["email"]["available"])
        self.assertFalse(offerings["apprise"]["requires_owner"])
        self.assertIn("owner_configured", offerings["apprise"])


class NotificationPlatformTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-notif-session-secret-value"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_jobs()
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        os.environ.pop("PROJECTIONIST_ALLOW_OPEN_JOIN", None)
        os.environ.pop("PROJECTIONIST_SETUP_STATE", None)
        self._tmpdir.cleanup()

    def _enable_multi_user(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        payload = {
            "features": {"multi_user_enabled": True, "open_auto_provision": True},
            "auth": {"mode": "plex", "plex_login_enabled": True},
            "llm_provider": "ollama",
            "mail": {
                "enabled": True,
                "provider": "resend",
                "from_email": "curator@example.com",
                "resend_api_key": "re_test_key",
                "subject_prefix": "[CuratorX]",
            },
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _login(self, *, plex_id: int, title: str, email: str) -> dict:
        profile = {
            "id": plex_id,
            "title": title,
            "email": email,
            "thumb": None,
        }
        with patch("projectionist.web.auth.fetch_plex_account", return_value=profile):
            resp = sign_in_plex_token(self.client, f"tok-{plex_id}")
        self.assertEqual(resp.status_code, 200)
        return resp.json()["user"]

    def test_notification_prefs_round_trip(self) -> None:
        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        patched = self.client.patch(
            "/api/auth/me",
            json={
                "notification_email": "alerts@example.com",
                "notify_channel_email": True,
                "newsletter_opt_in": True,
                "notify_channel_apprise": True,
                "apprise_urls": "json://localhost/me",
            },
        )
        self.assertEqual(patched.status_code, 200)
        user = patched.json()["user"]
        self.assertEqual(user["notification_email"], "alerts@example.com")
        self.assertTrue(user["notify_channel_email"])
        self.assertTrue(user["newsletter_opt_in"])
        self.assertTrue(user["notify_channel_apprise"])
        self.assertEqual(user["apprise_urls"], "json://localhost/me")

    def test_my_apprise_test_endpoint(self) -> None:
        with patch(
            "projectionist.notifications.apprise_transport.send_apprise",
            return_value=AppriseSendResult(ok=True, notified=1),
        ) as mock_send:
            with patch(
                "projectionist.notifications.apprise_transport.apprise_available",
                return_value=True,
            ):
                resp = self.client.post(
                    "/api/auth/me/apprise/test",
                    json={"url": "json://localhost/personal-test"},
                )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(resp.json()["notified"], 1)
        mock_send.assert_called_once()
        self.assertEqual(mock_send.call_args.kwargs["urls"], ["json://localhost/personal-test"])

        bad = self.client.post("/api/auth/me/apprise/test", json={"url": "json://a\njson://b"})
        self.assertEqual(bad.status_code, 400)

    def test_apprise_settings_mask_and_delivery(self) -> None:
        self._enable_multi_user()
        path = Path(self._tmpdir.name) / "settings.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["apprise"] = {
            "enabled": True,
            "urls": "json://localhost/household",
            "config": "",
            "tag": "",
        }
        path.write_text(json.dumps(payload), encoding="utf-8")
        owner = self._login(plex_id=40, title="Owner", email="owner40@example.com")
        settings_resp = self.client.get("/api/settings")
        self.assertEqual(settings_resp.status_code, 200)
        apprise = settings_resp.json()["apprise"]
        self.assertTrue(apprise.get("urls_set"))
        self.assertEqual(apprise.get("urls"), "")
        self.assertTrue(apprise.get("configured"))

        features = self.client.get("/api/features")
        self.assertEqual(features.status_code, 200)
        channels = {row["id"]: row for row in features.json()["notifications"]["channels"]}
        self.assertTrue(channels["apprise"]["owner_configured"])

        self.db.update_user_profile(
            owner["id"],
            notify_channel_apprise=True,
            notify_channel_inbox=True,
            apprise_urls="json://localhost/personal",
        )
        settings = Settings.load(path)
        with patch(
            "projectionist.notifications.service.send_apprise",
            return_value=AppriseSendResult(ok=True, notified=2),
        ) as mock_send:
            result = deliver_notification(
                self.db,
                settings,
                user_id=owner["id"],
                kind="arrival",
                title="Apprise arrival",
                body="Body",
            )
        self.assertTrue(result["apprised"])
        mock_send.assert_called_once()
        kwargs = mock_send.call_args.kwargs
        self.assertIn("json://localhost/personal", kwargs["urls"])
        self.assertIn("json://localhost/household", kwargs["urls"])

        with patch(
            "projectionist.notifications.apprise_transport.send_apprise",
            return_value=AppriseSendResult(ok=True, notified=1),
        ):
            test_resp = self.client.post("/api/admin/apprise/test", json={})
        self.assertEqual(test_resp.status_code, 200, test_resp.text)
        self.assertTrue(test_resp.json()["ok"])

    def test_admin_previews_render_each_layout_with_inline_posters(self) -> None:
        self._enable_multi_user()
        self._login(plex_id=50, title="Owner", email="owner50@example.com")
        resp = self.client.get("/api/admin/mail/previews")
        self.assertEqual(resp.status_code, 200)
        layouts_seen = [row["layout"] for row in resp.json()["layouts"]]
        self.assertEqual(layouts_seen, ["letter", "house_letter", "one_title", "notice", "year_in_review"])
        letter = resp.json()["layouts"][0]
        self.assertIn("data:image/jpeg;base64,", letter["html"])
        self.assertNotIn("cid:", letter["html"])
        self.assertTrue(letter["text"].strip())

    def test_preview_routes_are_signed_in_and_owner_only_as_named(self) -> None:
        self._enable_multi_user()
        self._login(plex_id=51, title="Owner", email="owner51@example.com")
        self._login(plex_id=52, title="Member", email="member52@example.com")
        self.assertEqual(self.client.get("/api/admin/mail/previews").status_code, 403)
        self.assertEqual(
            self.client.post("/api/admin/mail/previews/send-test", json={"layout": "notice"}).status_code, 403
        )
        mine = self.client.get("/api/me/email/letter-preview")
        self.assertEqual(mine.status_code, 200)
        self.assertIn("empty", mine.json())
        self.client.cookies.clear()
        self.assertIn(self.client.get("/api/me/email/letter-preview").status_code, (401, 403))
        self.assertIn(self.client.get("/api/admin/mail/previews").status_code, (401, 403))

    def test_preview_send_test_goes_only_to_the_signed_in_person(self) -> None:
        self._enable_multi_user()
        owner = self._login(plex_id=53, title="Owner", email="owner53@example.com")
        unknown = self.client.post("/api/admin/mail/previews/send-test", json={"layout": "nope"})
        self.assertEqual(unknown.status_code, 400)
        with patch(
            "projectionist.mail.send_mail", return_value=MailSendResult(ok=True, provider="resend", message_id="m1")
        ) as sent:
            resp = self.client.post("/api/admin/mail/previews/send-test", json={"layout": "notice"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["to_email"], "owner53@example.com")
        sent.assert_called_once()
        self.assertEqual(sent.call_args.kwargs["to_email"], "owner53@example.com")
        self.assertEqual(sent.call_args.kwargs["rendered"].subject, "New sign-in to your account")
        del owner

    def test_member_letter_test_sends_the_members_own_letter(self) -> None:
        self._enable_multi_user()
        self._login(plex_id=54, title="Owner", email="owner54@example.com")
        member = self._login(plex_id=55, title="Member", email="member55@example.com")
        self.db.upsert_library_item(
            {"rating_key": "rk-new", "media_type": "movie", "title": "Sample New Film", "year": 2024, "added_at": int(time.time())}
        )
        with patch(
            "projectionist.mail.send_mail", return_value=MailSendResult(ok=True, provider="resend", message_id="m2")
        ) as sent:
            resp = self.client.post("/api/me/email/letter-test")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(sent.call_args.kwargs["to_email"], "member55@example.com")
        self.assertIn("this week from", sent.call_args.kwargs["rendered"].subject)
        del member

    def test_inbox_kinds_and_unread_badge(self) -> None:
        self._enable_multi_user()
        owner = self._login(plex_id=1, title="Owner", email="owner@example.com")
        member = self._login(plex_id=2, title="Member", email="member@example.com")
        del owner

        # Sign back in as member for inbox reads
        self._login(plex_id=2, title="Member", email="member@example.com")
        settings = Settings.load(Path(self._tmpdir.name) / "settings.json")
        deliver_notification(
            self.db,
            settings,
            user_id=member["id"],
            kind="arrival",
            title="Now in your library: Arrival Test (1999)",
            body="A collection gap just closed.",
            related_id="arrival-test-1",
        )
        inbox = self.client.get("/api/notifications?unread_only=true")
        self.assertEqual(inbox.status_code, 200)
        body = inbox.json()
        self.assertGreaterEqual(body["unread_count"], 1)
        self.assertEqual(body["items"][0]["kind"], "arrival")

        seen = self.client.post("/api/notifications/seen", json={"all_unread": True})
        self.assertEqual(seen.status_code, 200)
        again = self.client.get("/api/notifications?unread_only=true")
        self.assertEqual(again.json()["unread_count"], 0)

    def test_dismiss_all_persists_when_inbox_reloads_unread_only(self) -> None:
        """Clear-all must survive reopen: inbox UI loads unread_only=true.

        Marking seen leaves rows in SQLite; GET without unread_only still returns
        them. The bug was InboxPage fetching that history after dismiss.
        """
        self._enable_multi_user()
        member = self._login(plex_id=3, title="Member", email="member3@example.com")
        settings = Settings.load(Path(self._tmpdir.name) / "settings.json")
        for idx in range(2):
            deliver_notification(
                self.db,
                settings,
                user_id=member["id"],
                kind="arrival",
                title=f"Arrival {idx}",
                body="Now available",
                related_id=f"arrival-clear-{idx}",
            )

        before = self.client.get("/api/notifications?unread_only=true&limit=50")
        self.assertEqual(before.status_code, 200)
        items = before.json()["items"]
        self.assertGreaterEqual(len(items), 2)
        ids = [row["id"] for row in items]

        # Same payload shape the inbox used for "Dismiss all" (explicit ids).
        seen = self.client.post("/api/notifications/seen", json={"ids": ids})
        self.assertEqual(seen.status_code, 200)
        self.assertGreaterEqual(seen.json()["updated"], 2)

        # History still exists (API default) — must not be what the inbox loads.
        history = self.client.get("/api/notifications?unread_only=false&limit=50")
        self.assertEqual(history.status_code, 200)
        history_ids = {row["id"] for row in history.json()["items"]}
        self.assertTrue(set(ids).issubset(history_ids))

        # Reopen contract: unread-only list stays empty after clear-all.
        again = self.client.get("/api/notifications?unread_only=true&limit=50")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["unread_count"], 0)
        self.assertEqual(again.json()["items"], [])

        # all_unread path (current dismiss-all) is equivalent.
        deliver_notification(
            self.db,
            settings,
            user_id=member["id"],
            kind="digest",
            title="Weekly",
            body="Digest body",
            related_id="digest-clear-1",
        )
        clear = self.client.post("/api/notifications/seen", json={"all_unread": True})
        self.assertEqual(clear.status_code, 200)
        empty = self.client.get("/api/notifications?unread_only=true&limit=50")
        self.assertEqual(empty.json()["unread_count"], 0)
        self.assertEqual(empty.json()["items"], [])

    def test_recommendation_also_creates_notification(self) -> None:
        self._enable_multi_user()
        owner = self._login(plex_id=10, title="Owner", email="o@example.com")
        member = self._login(plex_id=11, title="Member", email="m@example.com")
        # Re-auth as owner to create recommendation
        self._login(plex_id=10, title="Owner", email="o@example.com")
        created = self.client.post(
            "/api/recommendations",
            json={
                "to_user_ids": [member["id"]],
                "media_type": "movie",
                "title": "Heat",
                "tmdb_id": 949,
                "year": 1995,
                "message": "Night drive energy",
            },
        )
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["count"], 1)

        self._login(plex_id=11, title="Member", email="m@example.com")
        inbox = self.client.get("/api/notifications?unread_only=true")
        self.assertEqual(inbox.status_code, 200)
        kinds = {item["kind"] for item in inbox.json()["items"]}
        self.assertIn("recommendation", kinds)
        del owner

    def test_mail_settings_mask_and_test_send(self) -> None:
        self._enable_multi_user()
        self._login(plex_id=20, title="Owner", email="owner@example.com")
        settings = self.client.get("/api/settings")
        self.assertEqual(settings.status_code, 200)
        mail = settings.json()["mail"]
        self.assertTrue(mail.get("resend_api_key_set"))
        self.assertEqual(mail.get("resend_api_key"), "")

        import projectionist.mail as mail_mod

        with patch.object(
            mail_mod,
            "send_mail",
            return_value=MailSendResult(ok=True, provider="resend", message_id="msg_1"),
        ) as mock_send:
            resp = self.client.post(
                "/api/admin/mail/test",
                json={"to_email": "owner@example.com"},
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            self.assertTrue(resp.json()["ok"])
            mock_send.assert_called_once()

    def test_structured_digest_picks_fail_closed_without_ids(self) -> None:
        picks = structured_digest_picks(
            [
                {
                    "title": "Heat",
                    "year": 1995,
                    "tmdb_id": 949,
                    "media_type": "movie",
                    "poster_url": "/heat.jpg",
                },
                {"title": "Id-less junk", "year": 1999, "media_type": "movie"},
                {"title": "Library only", "media_type": "show", "rating_key": "rk-1"},
            ]
        )
        self.assertEqual(len(picks), 2)
        self.assertEqual(picks[0]["tmdb_id"], 949)
        self.assertEqual(picks[0]["poster_path"], "/heat.jpg")
        self.assertEqual(picks[1]["rating_key"], "rk-1")

    def test_weekly_newsletter_opt_in(self) -> None:
        self._enable_multi_user()
        user = self.db.create_local_user(
            user_id="local-member-1",
            display_name="LocalMember",
            password_hash="x",
            role="member",
            email="local@example.com",
        )
        self.db.update_user_profile(
            user["id"],
            newsletter_opt_in=True,
            notify_channel_inbox=True,
            notify_channel_email=False,
        )
        import time as _time

        now = _time.time()
        self.db.upsert_library_item(
            {
                "rating_key": "rk-digest-heat",
                "media_type": "movie",
                "title": "Heat",
                "year": 1995,
                "tmdb_id": 949,
                "poster_url": "https://example.test/heat.jpg",
                "added_at": now - 3600,
            }
        )
        settings = Settings.load(Path(self._tmpdir.name) / "settings.json")
        refreshed = self.db._row_to_user(self.db.get_user(user["id"]))
        content = build_member_newsletter(self.db, settings, user=refreshed)
        self.assertIn("This week", content["subject"])
        self.assertTrue(content.get("blurb"))
        # Added this week, with nothing watched to link it to, is not a pick.
        self.assertEqual(content.get("picks"), [])
        self.assertNotIn("New in the library this week", content["body"])
        self.assertNotIn("Open CuratorX", content["body"])
        self.assertNotIn("• Heat", content["body"])
        self.assertTrue(content.get("quiet"))
        self.assertIn("Quiet week", content["body"])
        self.assertIn("Settings → Notifications", content["body"])
        # A quiet week still sends when something is new in the collection
        # (the letter carries it); with nothing new and nothing to pick up it does not.
        result = deliver_weekly_newsletters(self.db, settings)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["skipped_empty"], 0)
        with self.db.connect() as conn:
            conn.execute("DELETE FROM library_items")
            conn.execute("DELETE FROM user_notifications")
        empty = deliver_weekly_newsletters(self.db, settings)
        self.assertEqual(empty["delivered"], 0)
        self.assertGreaterEqual(empty["skipped_empty"], 1)

    def test_weekly_newsletter_scoped_skips_opt_out(self) -> None:
        self._enable_multi_user()
        opted = self.db.create_local_user(
            user_id="local-opted",
            display_name="OptedIn",
            password_hash="x",
            role="member",
            email="opted@example.com",
        )
        quiet = self.db.create_local_user(
            user_id="local-quiet",
            display_name="Quiet",
            password_hash="x",
            role="member",
            email="quiet@example.com",
        )
        self.db.update_user_profile(
            opted["id"],
            newsletter_opt_in=True,
            notify_channel_inbox=True,
        )
        self.db.update_user_profile(
            quiet["id"],
            newsletter_opt_in=False,
            notify_channel_inbox=True,
        )
        settings = Settings.load(Path(self._tmpdir.name) / "settings.json")
        result = deliver_weekly_newsletters(
            self.db,
            settings,
            user_ids=[opted["id"], quiet["id"]],
        )
        self.assertEqual(result["delivered"], 0)
        self.assertEqual(result["skipped_empty"], 1)
        self.assertEqual(result["skipped_opt_out"], 1)
        self.assertEqual(result["targeted"], 2)

    def test_admin_weekly_newsletter_generate_scopes(self) -> None:
        def _sent_or_quiet(done):
            result = done.get("result") or done
            return int(result.get("delivered") or 0) + int(result.get("skipped_empty") or 0)

        self._enable_multi_user()
        owner = self._login(plex_id=30, title="Owner", email="owner30@example.com")
        member = self.db.create_local_user(
            user_id="local-nl-member",
            display_name="NlMember",
            password_hash="x",
            role="member",
            email="nl@example.com",
        )
        self.db.update_user_profile(
            owner["id"],
            newsletter_opt_in=True,
            notify_channel_inbox=True,
        )
        self.db.update_user_profile(
            member["id"],
            newsletter_opt_in=True,
            notify_channel_inbox=True,
        )

        bad = self.client.post(
            "/api/admin/weekly-newsletter/generate",
            json={"scope": "users", "user_ids": []},
        )
        self.assertEqual(bad.status_code, 400)

        missing = self.client.post(
            "/api/admin/weekly-newsletter/generate",
            json={"scope": "users", "user_ids": ["no-such-user"]},
        )
        self.assertEqual(missing.status_code, 404)

        self_resp = self.client.post(
            "/api/admin/weekly-newsletter/generate",
            json={"scope": "self"},
        )
        self.assertEqual(self_resp.status_code, 200, self_resp.text)
        self.assertTrue(self_resp.json().get("accepted") or not self_resp.json().get("busy"))
        self_done = wait_admin_job(self.client, "/api/admin/weekly-newsletter/status")
        self.assertEqual((self_done.get("result") or self_done).get("scope") or "self", "self")
        self.assertGreaterEqual(_sent_or_quiet(self_done), 1)

        users_resp = self.client.post(
            "/api/admin/weekly-newsletter/generate",
            json={"scope": "users", "user_ids": [member["id"]]},
        )
        self.assertEqual(users_resp.status_code, 200, users_resp.text)
        users_done = wait_admin_job(self.client, "/api/admin/weekly-newsletter/status")
        self.assertGreaterEqual(_sent_or_quiet(users_done), 1)

        all_resp = self.client.post(
            "/api/admin/weekly-newsletter/generate",
            json={"scope": "all"},
        )
        self.assertEqual(all_resp.status_code, 200, all_resp.text)
        all_done = wait_admin_job(self.client, "/api/admin/weekly-newsletter/status")
        self.assertGreaterEqual(_sent_or_quiet(all_done), 1)

    def test_arrival_notifications_for_gap_title(self) -> None:
        self._enable_multi_user()
        owner = self.db.create_local_user(
            user_id="local-owner-1",
            display_name="LocalOwner",
            password_hash="x",
            role="owner",
            email="owner@example.com",
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cached_gap_analysis (
                    analysis_key TEXT PRIMARY KEY,
                    results_json TEXT NOT NULL,
                    generated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO cached_gap_analysis (analysis_key, results_json, generated_at)
                VALUES ('director_gaps', ?, '1')
                """,
                (json.dumps([{"missing": [{"tmdb_id": 42, "title": "Gap Movie"}]}]),),
            )
        settings = Settings()
        with patch(
            "projectionist.notifications.arrivals.feed_recently_added",
            return_value={
                "items": [
                    {
                        "title": "Gap Movie",
                        "year": 2001,
                        "tmdb_id": 42,
                        "media_type": "movie",
                        "rating_key": "rk-42",
                        "added_at": 9999999999.0,
                    }
                ]
            },
        ):
            result = notify_arrivals(self.db, settings, now=10000000000.0)
        self.assertGreaterEqual(result["created"], 1)
        unread = self.db.count_unread_notifications(owner["id"])
        self.assertGreaterEqual(unread, 1)
        inbox = self.db.list_notifications_for_user(owner["id"], limit=5)
        titles = " ".join(str(item.get("title") or "") for item in inbox)
        bodies = " ".join(str(item.get("body") or "") for item in inbox)
        self.assertNotIn("download complete", f"{titles} {bodies}".lower())
        self.assertNotIn("Now in your library", titles)


class NewsletterReasonMailTests(unittest.TestCase):
    """The weekly letter names a show once and does not use the keyword template."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "mail-reasons.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_body_has_no_keyword_template_and_one_line_per_show(self) -> None:
        from tests.test_household_bridges import (
            BAKE_PLOT,
            SPY_PLOT,
            _explainable_neighbor,
            _insert_completion,
            _title,
        )

        now = time.time()
        for index in range(3):
            seed = _title(
                self.db,
                rating_key=f"rk-fg-{index}",
                tmdb_id=2400 + index,
                title="Family Guy",
                year=1999,
                media_type="show",
                summary=BAKE_PLOT,
                added_at=int(now - 40 * 86400),
            )
            peer = _title(
                self.db,
                rating_key=f"rk-mail-{index}",
                tmdb_id=2500 + index,
                title=f"Arrival {index}",
                year=2024,
                summary=SPY_PLOT,
                added_at=int(now - 500 + index),
            )
            _explainable_neighbor(self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT)
            _insert_completion(
                self.db,
                user_id="will",
                rating_key=f"rk-fg-{index}",
                completed_at_ms=1_700_000_000_000 + index,
            )
        letter = build_member_newsletter(
            self.db,
            user={"preferred_name": "Will", "display_name": "Will", "role": "owner"},
            now=now,
        )
        body = letter["body"]
        self.assertNotIn("both stories turn on", body.lower())
        # Each pick line is "<title> (<year>): <reason>".
        reason_lines = [line for line in body.splitlines() if ": You " in line]
        self.assertEqual(len(reason_lines), 1)
        shows_in_lines: dict[str, int] = {}
        for line in reason_lines:
            for show in ("Family Guy", "Arrival 0", "Arrival 1", "Arrival 2"):
                if show.lower() in line.lower():
                    shows_in_lines[show] = shows_in_lines.get(show, 0) + 1
        self.assertTrue(shows_in_lines)
        self.assertTrue(all(count <= 1 for count in shows_in_lines.values()))
        self.assertEqual(shows_in_lines.get("Family Guy"), 1)


if __name__ == "__main__":
    unittest.main()
    def test_letter_names_each_pick_next_to_its_reason(self) -> None:
        """The picks bug: the letter wrote only reasons and never named the titles."""
        from projectionist.mail.links import text_to_html
        from tests.test_household_bridges import (
            BAKE_PLOT,
            SPY_PLOT,
            _explainable_neighbor,
            _insert_completion,
            _title,
        )

        now = time.time()
        for index in range(3):
            seed = _title(
                self.db,
                rating_key=f"rk-seed-{index}",
                tmdb_id=3400 + index,
                title=f"Seed Show {index}",
                year=2001 + index,
                media_type="show",
                summary=BAKE_PLOT,
                added_at=int(now - 40 * 86400),
            )
            peer = _title(
                self.db,
                rating_key=f"rk-pick-{index}",
                tmdb_id=3500 + index,
                title=f"Example Pick {index}",
                year=2020 + index,
                summary=SPY_PLOT,
                added_at=int(now - 500 + index),
            )
            _explainable_neighbor(self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT)
            _insert_completion(
                self.db,
                user_id="will",
                rating_key=f"rk-seed-{index}",
                completed_at_ms=1_700_000_000_000 + index,
            )
        letter = build_member_newsletter(
            self.db,
            user={"preferred_name": "Will", "display_name": "Will", "role": "owner"},
            now=now,
        )
        self.assertEqual(len(letter["picks"]), 3)
        html = text_to_html(letter["body"])
        for pick in letter["picks"]:
            line = f"{pick['title']} ({pick['year']}): {pick['why']}"
            self.assertIn(line, letter["body"])
            self.assertIn(line, letter["outbound_body"])
            self.assertIn(pick["title"], html)
        self.assertTrue(letter["blurb"].startswith(letter["picks"][0]["title"]))

