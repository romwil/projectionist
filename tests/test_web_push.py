"""Web Push: content-free payloads, subscriptions, and expired endpoints."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.library.db import Database
from projectionist.notifications.events import fan_out_web_push, raise_event
from projectionist.notifications.push_subscriptions import (
    list_subscriptions,
    mark_missed,
    push_state,
    save_subscription,
)
from projectionist.notifications.web_push import (
    encrypt_payload,
    endpoint_allowed,
    payload_for,
    payload_has_content,
    public_vapid_key,
)


def _browser_keys() -> tuple[str, str]:
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    import base64
    import os as _os

    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    p256dh = base64.urlsafe_b64encode(public).decode("ascii").rstrip("=")
    auth = base64.urlsafe_b64encode(_os.urandom(16)).decode("ascii").rstrip("=")
    return p256dh, auth


class PayloadTests(unittest.TestCase):
    def test_payload_is_content_free(self) -> None:
        body = payload_for("approval_needed", "abc123", "/settings/room-approvals")
        self.assertEqual(set(body), {"kind", "id", "href"})
        self.assertFalse(payload_has_content(body))
        self.assertNotIn("title", body)
        self.assertTrue(payload_has_content({"kind": "approval_needed", "id": "x", "href": "/inbox", "title": "Nope"}))

    def test_only_known_push_hosts_are_allowed(self) -> None:
        self.assertTrue(endpoint_allowed("https://fcm.googleapis.com/fcm/send/placeholder"))
        self.assertFalse(endpoint_allowed("https://evil.example/push"))
        self.assertFalse(endpoint_allowed("http://fcm.googleapis.com/fcm/send/placeholder"))


class VapidStoreTests(unittest.TestCase):
    def test_keys_are_made_once_and_the_private_half_is_encrypted(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        previous_dir = os.environ.get("DATA_DIR")
        previous_secret = os.environ.get("PROJECTIONIST_SESSION_SECRET")
        os.environ["DATA_DIR"] = tmp.name
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-web-push-session-secret-value"

        def _restore() -> None:
            if previous_dir is None:
                os.environ.pop("DATA_DIR", None)
            else:
                os.environ["DATA_DIR"] = previous_dir
            if previous_secret is None:
                os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
            else:
                os.environ["PROJECTIONIST_SESSION_SECRET"] = previous_secret

        self.addCleanup(_restore)
        first = public_vapid_key(Path(tmp.name))
        second = public_vapid_key(Path(tmp.name))
        self.assertEqual(first, second)
        stored = json.loads(Path(tmp.name, "web-push-vapid.json").read_text(encoding="utf-8"))
        self.assertTrue(str(stored["private_key"]).startswith("enc:v1:"))
        self.assertNotEqual(stored["private_key"], first)
        self.assertNotIn(stored["private_key"], first)

    def test_encrypt_payload_is_not_plaintext(self) -> None:
        p256dh, auth = _browser_keys()
        body = json.dumps(payload_for("something_ready", "opaque", "/inbox")).encode("utf-8")
        packed = encrypt_payload(body, p256dh=p256dh, auth=auth)
        self.assertNotIn(b"something_ready", packed)
        self.assertGreater(len(packed), len(body))


class PushApiTests(unittest.TestCase):
    def setUp(self) -> None:
        from projectionist.web.auth import _hash_password, clear_pin_bindings
        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

        self._tmp = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-push-api-session-secret-value"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        Path(self._tmp.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "local", "plex_login_enabled": False, "local_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        self.db = jobs.get_job_manager().db
        self.db.create_local_user(
            user_id="local-alice",
            display_name="alice",
            password_hash=_hash_password("correct-horse"),
            role="member",
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs
        from projectionist.web.rate_limit import clear_rate_limits
        from projectionist.web.session_tokens import clear_session_secret_cache

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmp.cleanup()

    def _login(self) -> None:
        from tests.totp_login import finish_sign_in_code

        self.client.cookies.clear()
        resp = self.client.post(
            "/api/auth/local/login",
            json={"username": "alice", "password": "correct-horse"},
        )
        resp = finish_sign_in_code(self.client, resp, "alice", "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_subscription_round_trip_and_prefs_carry_push_state(self) -> None:
        self.assertEqual(self.client.get("/api/me/push-key").status_code, 401)
        self._login()
        key = self.client.get("/api/me/push-key")
        self.assertEqual(key.status_code, 200, key.text)
        self.assertTrue(key.json()["public_key"])
        self.assertNotIn("private", key.text.lower())
        p256dh, auth = _browser_keys()
        saved = self.client.post(
            "/api/me/push-subscriptions",
            json={
                "endpoint": "https://fcm.googleapis.com/fcm/send/placeholder",
                "keys": {"p256dh": p256dh, "auth": auth},
            },
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        prefs = self.client.get("/api/me/notification-prefs").json()
        self.assertTrue(prefs["push"]["subscribed"])
        self.assertIn("push", prefs["prefs"]["arrival"])
        refused = self.client.post(
            "/api/me/push-subscriptions",
            json={
                "endpoint": "https://evil.example/push",
                "keys": {"p256dh": p256dh, "auth": auth},
            },
        )
        self.assertEqual(refused.status_code, 422)
        dropped = self.client.request(
            "DELETE",
            "/api/me/push-subscriptions",
            json={"endpoint": "https://fcm.googleapis.com/fcm/send/placeholder"},
        )
        self.assertEqual(dropped.status_code, 200, dropped.text)
        self.assertTrue(dropped.json()["removed"])

    def test_gone_subscription_is_dropped_and_a_miss_is_recorded(self) -> None:
        p256dh, auth = _browser_keys()
        save_subscription(
            self.db,
            user_id="local-alice",
            endpoint="https://fcm.googleapis.com/fcm/send/placeholder",
            p256dh=p256dh,
            auth=auth,
        )
        from projectionist.config_store import Settings

        with patch("projectionist.notifications.events.send_web_push", return_value=410):
            sent = fan_out_web_push(
                self.db,
                Settings(),
                user_id="local-alice",
                event="something_ready",
                opaque_id="opaque",
                href="/inbox",
                delivery_kind="arrival",
            )
        self.assertFalse(sent)
        self.assertEqual(list_subscriptions(self.db, "local-alice"), [])
        self.assertTrue(push_state(self.db, "local-alice")["missed"])

    def test_raise_event_payload_never_includes_the_inbox_title(self) -> None:
        from projectionist.config_store import Settings

        p256dh, auth = _browser_keys()
        save_subscription(
            self.db,
            user_id="local-alice",
            endpoint="https://fcm.googleapis.com/fcm/send/placeholder",
            p256dh=p256dh,
            auth=auth,
        )
        captured: list[dict] = []

        def _capture(subscription, payload, root=None):
            captured.append(dict(payload))
            return 201

        with patch("projectionist.notifications.events.send_web_push", side_effect=_capture):
            raise_event(
                self.db,
                Settings(),
                user_id="local-alice",
                event="something_ready",
                opaque_id="opaque",
                title="A placeholder title the push must not carry",
                body="A placeholder title the push must not carry",
            )
        self.assertTrue(captured)
        self.assertFalse(payload_has_content(captured[0]))
        self.assertNotIn("placeholder title", json.dumps(captured[0]).lower())
        mark_missed(self.db, "local-alice")
        self.assertTrue(push_state(self.db, "local-alice")["missed"])


class MigrationPushTests(unittest.TestCase):
    def test_fresh_database_has_the_new_tables(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Database(Path(tmp.name) / "projectionist.db")
        with db.connect() as conn:
            names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("approvals", names)
        self.assertIn("web_push_subscriptions", names)
        self.assertIn("user_push_state", names)
