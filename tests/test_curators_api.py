"""Tests for 11h Join: GET /api/curators, invite curator persistence, and Youth guardrails."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.persona.curators import (
    DEFAULT_CURATOR_ID,
    DEFAULT_YOUTH_CURATOR_ID,
    YOUTH_FRIENDLY_CURATOR_IDS,
)
from projectionist.web.account_throttle import account_throttle
from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
    create_session_token,
)


class CuratorsAndJoinOnboardingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._env_backup = {
            key: os.environ.get(key)
            for key in (
                "DATA_DIR",
                "PROJECTIONIST_SKIP_DOTENV",
                "LLM_PROVIDER",
                "PROJECTIONIST_SESSION_SECRET",
                "PROJECTIONIST_SETUP_STATE",
            )
        }
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-curators-join-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        account_throttle.clear()
        Path(self._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {
                        "mode": "local",
                        "local_login_enabled": True,
                        "plex_login_enabled": False,
                        "invite_required": True,
                    },
                    "youth": {"max_content_rating": "PG"},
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
            user_id="owner-1",
            display_name="OwnerOne",
            password_hash=_hash_password("correct-horse-99"),
            role="owner",
            email="owner@example.test",
        )
        # Seed a private custom template to prove GET /api/curators never leaks DB personas.
        self.db.create_persona_template(
            template_id="private-secret-voice",
            name="Household Secret Voice",
            visibility="private",
            owner_user_id="owner-1",
            system_prompt_override="Never expose this private prompt.",
        )

    def tearDown(self) -> None:
        clear_rate_limits()
        account_throttle.clear()
        for key, value in self._env_backup.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmpdir.cleanup()

    def _owner_client(self) -> TestClient:
        client = TestClient(self.app_mod.app)
        client.cookies.set(SESSION_COOKIE_NAME, create_session_token("owner-1"))
        return client

    def test_public_curators_roster_hides_private_templates(self) -> None:
        resp = self.client.get("/api/curators")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["default_curator_id"], DEFAULT_CURATOR_ID)
        self.assertEqual(body["default_youth_curator_id"], DEFAULT_YOUTH_CURATOR_ID)
        curators = body["curators"]
        self.assertGreaterEqual(len(curators), 5)
        ids = {c["id"] for c in curators}
        self.assertIn("classic-curator", ids)
        self.assertIn("enthusiastic-scout", ids)
        self.assertNotIn("private-secret-voice", ids)
        self.assertNotIn("Household Secret Voice", resp.text)
        for item in curators:
            for key in (
                "id",
                "name",
                "preset_name",
                "tagline",
                "personality",
                "voice",
                "sample_note",
                "youth_friendly",
                "avatar",
                "avatar_key",
                "accent_tone",
            ):
                self.assertIn(key, item, key)

    def test_public_curators_youth_only_filter(self) -> None:
        resp = self.client.get("/api/curators", params={"youth_only": "true"})
        self.assertEqual(resp.status_code, 200, resp.text)
        curators = resp.json()["curators"]
        self.assertTrue(curators)
        for item in curators:
            self.assertTrue(item["youth_friendly"])
            self.assertIn(item["id"], YOUTH_FRIENDLY_CURATOR_IDS)

    def test_adult_invite_persists_chosen_curator_and_preferred_name(self) -> None:
        owner = self._owner_client()
        created = owner.post(
            "/api/admin/invites",
            json={"role": "member", "is_youth": False, "allowed_methods": ["local"]},
        )
        self.assertEqual(created.status_code, 200, created.text)
        token = created.json()["token"]

        validated = self.client.get("/api/invites/validate", params={"token": token})
        self.assertEqual(validated.status_code, 200, validated.text)
        inv = validated.json()["invite"]
        self.assertFalse(inv["is_youth"])
        self.assertFalse(inv["curator_locked"])
        self.assertIsNone(inv["youth_max_rating"])

        # Unknown curator fails closed without burning the invite.
        bad = self.client.post(
            "/api/invites/redeem/local",
            json={
                "token": token,
                "username": "MemberOne",
                "password": "correct-horse",
                "curator_id": "not-a-curator",
            },
        )
        self.assertEqual(bad.status_code, 400)

        redeemed = self.client.post(
            "/api/invites/redeem/local",
            json={
                "token": token,
                "username": "MemberOne",
                "password": "correct-horse",
                "preferred_name": "Sam",
                "curator_id": "night-owl-host",
                "ui_theme": "lights_down",
            },
        )
        self.assertEqual(redeemed.status_code, 200, redeemed.text)
        payload = redeemed.json()
        self.assertTrue(payload["authenticated"])
        self.assertEqual(payload["curator_id"], "night-owl-host")
        self.assertEqual(payload["user"]["preferred_name"], "Sam")
        self.assertEqual(payload["user"]["ui_theme"], "lights_down")
        self.assertEqual(
            self.db.get_user_default_persona_id(payload["user"]["id"]),
            "night-owl-host",
        )
        self.assertIn(SESSION_COOKIE_NAME, redeemed.cookies)

    def test_youth_invite_enforces_youth_curator_and_exposes_ceiling(self) -> None:
        owner = self._owner_client()

        # Owner cannot create a Youth invite with a non-youth-friendly curator.
        bad_create = owner.post(
            "/api/admin/invites",
            json={
                "role": "member",
                "is_youth": True,
                "allowed_methods": ["local"],
                "curator_id": "blunt-archivist",
            },
        )
        self.assertEqual(bad_create.status_code, 400)

        # Default youth invite assigns DEFAULT_YOUTH_CURATOR_ID and locks it.
        created = owner.post(
            "/api/admin/invites",
            json={"role": "member", "is_youth": True, "allowed_methods": ["local"]},
        )
        self.assertEqual(created.status_code, 200, created.text)
        token = created.json()["token"]
        self.assertEqual(created.json()["invite"]["curator_id"], DEFAULT_YOUTH_CURATOR_ID)

        validated = self.client.get("/api/invites/validate", params={"token": token})
        self.assertEqual(validated.status_code, 200, validated.text)
        inv = validated.json()["invite"]
        self.assertTrue(inv["is_youth"])
        self.assertTrue(inv["curator_locked"])
        self.assertEqual(inv["curator_id"], DEFAULT_YOUTH_CURATOR_ID)
        self.assertEqual(inv["curator"]["id"], DEFAULT_YOUTH_CURATOR_ID)
        self.assertTrue(inv["curator"]["youth_friendly"])
        self.assertEqual(inv["youth_max_rating"], "PG")

        # Client cannot override locked Youth curator to a non-youth-friendly or different preset.
        override_adult = self.client.post(
            "/api/invites/redeem/local",
            json={
                "token": token,
                "username": "KidMember",
                "password": "sunny-bicycle-77",
                "curator_id": "blunt-archivist",
            },
        )
        self.assertEqual(override_adult.status_code, 400)

        override_other_youth = self.client.post(
            "/api/invites/redeem/local",
            json={
                "token": token,
                "username": "KidMember",
                "password": "sunny-bicycle-77",
                "curator_id": "classic-curator",
            },
        )
        self.assertEqual(override_other_youth.status_code, 400)

        # Redeeming with no override (or the locked curator) succeeds and locks default persona.
        redeemed = self.client.post(
            "/api/invites/redeem/local",
            json={
                "token": token,
                "username": "KidMember",
                "password": "sunny-bicycle-77",
                "preferred_name": "Riley",
            },
        )
        self.assertEqual(redeemed.status_code, 200, redeemed.text)
        user_data = redeemed.json()["user"]
        self.assertTrue(user_data["is_youth"])
        self.assertEqual(user_data["preferred_name"], "Riley")
        self.assertEqual(redeemed.json()["curator_id"], DEFAULT_YOUTH_CURATOR_ID)
        self.assertEqual(
            self.db.get_user_default_persona_id(user_data["id"]),
            DEFAULT_YOUTH_CURATOR_ID,
        )

        # Signed-in Youth user cannot switch default persona to a non-youth-friendly voice.
        switch_denied = self.client.put("/api/personas/blunt-archivist/default")
        self.assertEqual(switch_denied.status_code, 403)
        switch_ok = self.client.put("/api/personas/classic-curator/default")
        self.assertEqual(switch_ok.status_code, 200)

    def test_expired_and_invalid_invites_rejected(self) -> None:
        bad = self.client.get("/api/invites/validate", params={"token": "not-valid.token.here"})
        self.assertEqual(bad.status_code, 400)

        owner = self._owner_client()
        created = owner.post(
            "/api/admin/invites",
            json={"role": "member", "is_youth": False, "allowed_methods": ["local"]},
        )
        invite_id = created.json()["invite"]["id"]
        token = created.json()["token"]
        # Force expiry in DB.
        with self.db.connect() as conn:
            conn.execute("UPDATE invites SET expires_at = 1.0 WHERE id = ?", (invite_id,))

        expired = self.client.get("/api/invites/validate", params={"token": token})
        self.assertEqual(expired.status_code, 400)
        self.assertIn("expired", expired.json()["detail"].lower())

    def test_auth_me_curator_read_update_and_isolation(self) -> None:
        self.db.create_local_user(
            user_id="member-a",
            display_name="MemberA",
            password_hash=_hash_password("correct-horse-11"),
            role="member",
            email="a@example.test",
        )
        self.db.create_local_user(
            user_id="member-b",
            display_name="MemberB",
            password_hash=_hash_password("correct-horse-22"),
            role="member",
            email="b@example.test",
        )
        client_a = TestClient(self.app_mod.app)
        client_a.cookies.set(SESSION_COOKIE_NAME, create_session_token("member-a"))
        client_b = TestClient(self.app_mod.app)
        client_b.cookies.set(SESSION_COOKIE_NAME, create_session_token("member-b"))

        me_before = client_a.get("/api/auth/me")
        self.assertEqual(me_before.status_code, 200, me_before.text)
        self.assertIsNone(me_before.json()["user"]["curator_id"])
        self.assertIsNone(me_before.json()["user"]["default_persona_id"])

        # Unknown, empty, null, or conflicting values fail with 400.
        for bad_body in (
            {"curator_id": "not-a-curator"},
            {"curator_id": ""},
            {"curator_id": None},
            {"default_persona_id": "private-secret-voice"},
            {"curator_id": "night-owl-host", "default_persona_id": "blunt-archivist"},
        ):
            bad = client_a.patch("/api/auth/me", json=bad_body)
            self.assertEqual(bad.status_code, 400, f"{bad_body} -> {bad.status_code} {bad.text}")

        # Update via curator_id persists to GET /api/auth/me and DB.
        patched = client_a.patch("/api/auth/me", json={"curator_id": "night-owl-host"})
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertEqual(patched.json()["user"]["curator_id"], "night-owl-host")
        self.assertEqual(patched.json()["user"]["default_persona_id"], "night-owl-host")

        reloaded = client_a.get("/api/auth/me")
        self.assertEqual(reloaded.status_code, 200)
        self.assertEqual(reloaded.json()["user"]["curator_id"], "night-owl-host")
        self.assertEqual(reloaded.json()["user"]["default_persona_id"], "night-owl-host")
        self.assertEqual(self.db.get_user_default_persona_id("member-a"), "night-owl-host")

        # Alias default_persona_id also works.
        alias_patch = client_a.patch("/api/auth/me", json={"default_persona_id": "academic-critic"})
        self.assertEqual(alias_patch.status_code, 200, alias_patch.text)
        self.assertEqual(alias_patch.json()["user"]["curator_id"], "academic-critic")
        self.assertEqual(self.db.get_user_default_persona_id("member-a"), "academic-critic")

        # Member B is untouched (per-member isolation).
        me_b = client_b.get("/api/auth/me")
        self.assertEqual(me_b.status_code, 200)
        self.assertIsNone(me_b.json()["user"]["curator_id"])

    def test_auth_me_youth_curator_is_locked(self) -> None:
        self.db.create_local_user(
            user_id="youth-locked",
            display_name="YouthLocked",
            password_hash=_hash_password("sunny-bicycle-88"),
            role="member",
            email="youth@example.test",
        )
        self.db.set_user_youth("youth-locked", True)
        self.db.set_user_default_persona("youth-locked", DEFAULT_YOUTH_CURATOR_ID)

        youth = TestClient(self.app_mod.app)
        youth.cookies.set(SESSION_COOKIE_NAME, create_session_token("youth-locked"))

        me = youth.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertTrue(me.json()["user"]["is_youth"])
        self.assertEqual(me.json()["user"]["curator_id"], DEFAULT_YOUTH_CURATOR_ID)

        # Youth cannot change curator via PATCH /api/auth/me (even to another youth-friendly voice).
        for payload in (
            {"curator_id": "blunt-archivist"},
            {"curator_id": "classic-curator"},
            {"default_persona_id": "classic-curator"},
        ):
            denied = youth.patch("/api/auth/me", json=payload)
            self.assertEqual(denied.status_code, 403, f"{payload} -> {denied.status_code}")

        # Other self-service profile updates still work without touching curator_id.
        ok = youth.patch("/api/auth/me", json={"preferred_name": "Riley"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["user"]["preferred_name"], "Riley")
        self.assertEqual(ok.json()["user"]["curator_id"], DEFAULT_YOUTH_CURATOR_ID)
        self.assertEqual(
            self.db.get_user_default_persona_id("youth-locked"),
            DEFAULT_YOUTH_CURATOR_ID,
        )


if __name__ == "__main__":
    unittest.main()
