"""Request rules: hold, monthly limit, Youth rating, owners unlimited."""

from __future__ import annotations

import importlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import RequestSettings, Settings, YouthSettings
from projectionist.library.db import Database
from projectionist.library.db.migrations import CURRENT_SCHEMA_VERSION
from projectionist.requests.held import (
    apply_confirmed_request,
    month_start,
    remaining_copy,
    used_this_month,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
    create_session_token,
)


class RequestRulesUnitTests(unittest.TestCase):
    def test_defaults(self) -> None:
        rules = RequestSettings()
        self.assertEqual(rules.adults, "direct")
        self.assertEqual(rules.monthly_limit, 0)
        self.assertEqual(rules.youth, "hold")

    def test_bad_values_fall_back(self) -> None:
        rules = RequestSettings(adults="nope", monthly_limit=7, youth="maybe")
        self.assertEqual(rules.adults, "direct")
        self.assertEqual(rules.monthly_limit, 0)
        self.assertEqual(rules.youth, "hold")

    def test_schema_includes_held_requests(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 105)


class RequestRulesFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-request-rules-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        self._write_settings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        db = app_mod._db()
        for user_id, name, plex_id, role in (
            ("owner-1", "Alex Owner", "1", "owner"),
            ("adult-1", "Jordan", "2", "member"),
            ("youth-1", "Sam", "3", "member"),
        ):
            db.upsert_plex_user(
                user_id=user_id,
                display_name=name,
                email=None,
                plex_user_id=plex_id,
                role=role,
            )
        db.set_user_youth("youth-1", True)
        db.upsert_library_item(
            {
                "rating_key": "film-ok",
                "media_type": "movie",
                "title": "Sunny Day",
                "year": 2001,
                "content_rating": "PG",
                "tmdb_id": 202,
                "summary": "A placeholder summary.",
            }
        )
        db.upsert_library_item(
            {
                "rating_key": "film-over",
                "media_type": "movie",
                "title": "Night Harbor",
                "year": 2001,
                "content_rating": "R",
                "tmdb_id": 201,
                "summary": "A placeholder summary.",
            }
        )
        db.upsert_library_item(
            {
                "rating_key": "film-none",
                "media_type": "movie",
                "title": "Unlabeled Reel",
                "year": 2001,
                "content_rating": "",
                "tmdb_id": 203,
                "summary": "A placeholder summary.",
            }
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        self._tmpdir.cleanup()

    def _write_settings(self, **request_kw) -> None:
        settings = Settings.from_mapping(
            {
                "seerr": {"url": "http://seerr.test", "api_key": "key"},
                "features": {"multi_user_enabled": True, "seerr_enabled": True},
                "auth": {"mode": "plex", "plex_login_enabled": True},
                "youth": {"max_content_rating": "PG-13"},
                "requests": request_kw,
                "onboarding_complete": True,
            }
        )
        settings.save(Path(self._tmpdir.name) / "settings.json")

    def _as(self, user_id: str, role: str) -> TestClient:
        del role
        token = create_session_token(user_id)
        client = TestClient(self.app_mod.app)
        client.cookies.set(SESSION_COOKIE_NAME, token)
        return client

    def test_direct_adult_request_calls_seerr_and_counts(self) -> None:
        adult = self._as("adult-1", "member")
        propose = adult.post(
            "/api/actions/propose",
            json={"action": "request_seerr", "tmdb_id": 202, "media_type": "movie", "title": "Sunny Day"},
        )
        self.assertEqual(propose.status_code, 200, propose.text)
        token = propose.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request", return_value={"id": 9, "status": 1}) as created:
            confirm = adult.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        created.assert_called_once()
        self.assertFalse(confirm.json().get("held"))
        rules = adult.get("/api/me/request-rules")
        self.assertEqual(rules.status_code, 200, rules.text)
        self.assertEqual(rules.json()["used"], 1)

    def test_hold_does_not_call_seerr_until_owner_sends(self) -> None:
        self._write_settings(adults="hold")
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        adult = self._as("adult-1", "member")
        propose = adult.post(
            "/api/actions/propose",
            json={"action": "request_seerr", "tmdb_id": 202, "media_type": "movie", "title": "Sunny Day"},
        )
        token = propose.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            confirm = adult.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        created.assert_not_called()
        body = confirm.json()
        self.assertTrue(body.get("held"))
        self.assertEqual(body.get("waiting_for"), "Alex Owner")
        owner = self._as("owner-1", "owner")
        held = owner.get("/api/requests/held")
        self.assertEqual(held.status_code, 200, held.text)
        rows = held.json()["held"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Sunny Day")
        held_id = rows[0]["id"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request", return_value={"id": 11, "status": 1}) as created:
            sent = owner.post(f"/api/requests/held/{held_id}", json={"decision": "send"})
        self.assertEqual(sent.status_code, 200, sent.text)
        created.assert_called_once()
        self.assertEqual(owner.get("/api/requests/held").json()["count"], 0)

    def test_decline_frees_the_monthly_slot_and_notifies(self) -> None:
        self._write_settings(adults="hold", monthly_limit=5)
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        adult = self._as("adult-1", "member")
        propose = adult.post(
            "/api/actions/propose",
            json={"action": "request_seerr", "tmdb_id": 202, "media_type": "movie", "title": "Sunny Day"},
        )
        token = propose.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            adult.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        created.assert_not_called()
        self.assertEqual(adult.get("/api/me/request-rules").json()["remaining"], 4)
        owner = self._as("owner-1", "owner")
        held_id = owner.get("/api/requests/held").json()["held"][0]["id"]
        declined = owner.post(f"/api/requests/held/{held_id}", json={"decision": "decline"})
        self.assertEqual(declined.status_code, 200, declined.text)
        rules = adult.get("/api/me/request-rules").json()
        self.assertEqual(rules["remaining"], 5)
        inbox = adult.get("/api/notifications")
        self.assertEqual(inbox.status_code, 200, inbox.text)

    def test_monthly_limit_refuses_the_sixth(self) -> None:
        self._write_settings(monthly_limit=5)
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        db = self.app_mod._db()
        now = time.time()
        with db.connect() as conn:
            for idx in range(5):
                conn.execute(
                    """
                    INSERT INTO held_requests (
                        id, member_id, media_type, tmdb_id, title, status, created_at
                    ) VALUES (?, 'adult-1', 'movie', ?, 'Sunny Day', 'sent', ?)
                    """,
                    (f"used-{idx}", 300 + idx, now),
                )
        adult = self._as("adult-1", "member")
        propose = adult.post(
            "/api/actions/propose",
            json={"action": "request_seerr", "tmdb_id": 202, "media_type": "movie", "title": "Sunny Day"},
        )
        token = propose.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            confirm = adult.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(confirm.status_code, 400, confirm.text)
        created.assert_not_called()
        self.assertEqual(adult.get("/api/me/request-rules").json()["remaining"], 0)

    def test_owner_is_never_limited(self) -> None:
        db = Database(Path(self._tmpdir.name) / "owner.db")
        settings = Settings.from_mapping(
            {
                "seerr": {"url": "http://seerr.test", "api_key": "key"},
                "features": {"seerr_enabled": True},
                "requests": {"monthly_limit": 5, "adults": "hold"},
            }
        )
        with patch("projectionist.connectors.seerr.SeerrClient.create_request", return_value={"id": 3, "status": 1}) as created:
            out = apply_confirmed_request(
                db,
                settings,
                {"media_type": "movie", "tmdb_id": 202, "title": "Sunny Day"},
                user_id="owner-1",
                actor_is_owner=True,
                actor_is_youth=False,
            )
        created.assert_called_once()
        self.assertEqual(out["result"]["id"], 3)

    def test_youth_hold_waits_and_above_limit_is_refused(self) -> None:
        youth = self._as("youth-1", "member")
        propose = youth.post(
            "/api/actions/propose",
            json={
                "action": "request_seerr",
                "tmdb_id": 202,
                "media_type": "movie",
                "title": "Sunny Day",
                "content_rating": "PG",
            },
        )
        self.assertEqual(propose.status_code, 200, propose.text)
        token = propose.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            confirm = youth.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        created.assert_not_called()
        self.assertTrue(confirm.json().get("held"))

        over = youth.post(
            "/api/actions/propose",
            json={
                "action": "request_seerr",
                "tmdb_id": 201,
                "media_type": "movie",
                "title": "Night Harbor",
                "content_rating": "R",
            },
        )
        token = over.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            refused = youth.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(refused.status_code, 400, refused.text)
        created.assert_not_called()

        unlabeled = youth.post(
            "/api/actions/propose",
            json={"action": "request_seerr", "tmdb_id": 203, "media_type": "movie", "title": "Unlabeled Reel"},
        )
        token = unlabeled.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            refused = youth.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(refused.status_code, 400, refused.text)
        created.assert_not_called()

        spoofed = youth.post(
            "/api/actions/propose",
            json={
                "action": "request_seerr",
                "tmdb_id": 201,
                "media_type": "movie",
                "title": "Night Harbor",
                "content_rating": "PG",
            },
        )
        token = spoofed.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request") as created:
            refused = youth.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(refused.status_code, 400, refused.text)
        created.assert_not_called()

    def test_youth_within_limit_sends_when_rating_allows(self) -> None:
        self._write_settings(youth="within_limit")
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        youth = self._as("youth-1", "member")
        propose = youth.post(
            "/api/actions/propose",
            json={
                "action": "request_seerr",
                "tmdb_id": 202,
                "media_type": "movie",
                "title": "Sunny Day",
                "content_rating": "PG",
            },
        )
        token = propose.json()["confirmation_token"]
        with patch("projectionist.connectors.seerr.SeerrClient.create_request", return_value={"id": 4, "status": 1}) as created:
            confirm = youth.post("/api/actions/confirm", json={"token": token, "confirmed": True})
        self.assertEqual(confirm.status_code, 200, confirm.text)
        created.assert_called_once()
        self.assertFalse(confirm.json().get("held"))

    def test_partial_settings_put_keeps_request_rules(self) -> None:
        owner = self._as("owner-1", "owner")
        saved = owner.put(
            "/api/settings",
            json={"requests": {"adults": "hold", "monthly_limit": 10, "youth": "within_limit"}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        again = owner.put("/api/settings", json={"plex_url": "http://plex.test"})
        self.assertEqual(again.status_code, 200, again.text)
        body = owner.get("/api/settings").json()
        self.assertEqual(body["requests"]["adults"], "hold")
        self.assertEqual(body["requests"]["monthly_limit"], 10)
        self.assertEqual(body["requests"]["youth"], "within_limit")

    def test_month_start_and_remaining_copy(self) -> None:
        start = month_start()
        self.assertLessEqual(start, time.time())
        self.assertEqual(remaining_copy({"owner": True, "limit": 5, "remaining": 2}), "")
        self.assertEqual(remaining_copy({"limit": 5, "remaining": 2}), "2 of 5 left this month")
        db = self.app_mod._db()
        self.assertEqual(used_this_month(db, "adult-1"), 0)
