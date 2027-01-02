"""API authorization when multi-user auth is enabled."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    DEV_SESSION_SECRET,
    clear_session_secret_cache,
    ensure_session_secret,
)
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class ApiAuthzTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-api-authz-session-secret-value"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_TRUST_PROXY_HEADERS",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _write_multi_user_settings(self, *, seerr: bool = False) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        payload = {
            "features": {"multi_user_enabled": True, "open_auto_provision": True, "seerr_enabled": seerr},
            "auth": {"mode": "plex", "plex_login_enabled": True},
            "llm_provider": "ollama",
        }
        if seerr:
            payload["seerr"] = {"url": "http://seerr.test", "api_key": "secret"}
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _enable_multi_user_via_api(self) -> None:
        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True, "seerr_enabled": False},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)

    def _login_as(self, plex_id: int, title: str) -> None:
        from projectionist.web.auth import has_real_owner
        from projectionist.web.jobs import get_job_manager

        if not has_real_owner(get_job_manager().db):
            grant_owner_claim(self.client)
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title}@example.com"},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_unauthenticated_mutating_routes_require_session(self) -> None:
        self._enable_multi_user_via_api()
        self.client.cookies.clear()

        settings = self.client.put("/api/settings", json={"features": {"multi_user_enabled": True, "open_auto_provision": True}})
        self.assertEqual(settings.status_code, 401)

        chat = self.client.post("/api/chat", json={"message": "hi", "session_id": "s1"})
        self.assertEqual(chat.status_code, 401)

        confirm = self.client.post(
            "/api/actions/confirm",
            json={"token": "not-a-real-token", "confirmed": True},
        )
        self.assertEqual(confirm.status_code, 401)

        room_cmd = self.client.post(
            "/api/rooms/00000000-0000-4000-8000-0000000000aa/command",
            json={"command": "pause"},
        )
        self.assertEqual(room_cmd.status_code, 401)

    def test_member_cannot_put_settings_owner_can(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")

        denied = self.client.put(
            "/api/settings",
            json={"features": {"multi_user_enabled": True, "open_auto_provision": True}},
        )
        self.assertEqual(denied.status_code, 403)

        self.client.post("/api/auth/logout")
        self._login_as(1, "Owner")
        allowed = self.client.put(
            "/api/settings",
            json={"features": {"multi_user_enabled": True, "open_auto_provision": True}},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertTrue(allowed.json()["features"]["multi_user_enabled"])

    def test_auth_middleware_fail_closed_when_db_unavailable(self) -> None:
        with patch("projectionist.web.jobs.get_job_manager", side_effect=RuntimeError("db down")):
            stats = self.client.get("/api/library/stats")
            self.assertEqual(stats.status_code, 503, stats.text)
            self.assertEqual(stats.json()["detail"], "Service unavailable")
            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 200, health.text)

    def test_public_allowlist_stays_open(self) -> None:
        self._write_multi_user_settings()
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        features = self.client.get("/api/features")
        self.assertEqual(features.status_code, 200)
        self.assertTrue(features.json()["features"]["multi_user_enabled"])
        self.assertFalse(features.json()["authenticated"])
        self.assertNotIn("household_domain", features.json())
        self.assertNotIn("youth", features.json())
        self.assertNotIn("arr", features.json())
        self.assertIn("access_requests_enabled", features.json()["features"])

    def test_guest_features_include_access_request_flag(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {
                        "multi_user_enabled": True,
                        "access_requests_enabled": False,
                    },
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        self.client.cookies.clear()
        features = self.client.get("/api/features")
        self.assertEqual(features.status_code, 200)
        self.assertFalse(features.json()["features"]["access_requests_enabled"])
        self.assertFalse(features.json()["authenticated"])

    def test_member_features_include_arr_readiness(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "open_auto_provision": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "llm_provider": "ollama",
                    "radarr_url": "http://radarr.test",
                    "radarr_api_key": "radarr-secret",
                    "sonarr_url": "http://sonarr.test",
                    "sonarr_api_key": "sonarr-secret",
                }
            ),
            encoding="utf-8",
        )
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        features = self.client.get("/api/features")
        self.assertEqual(features.status_code, 200)
        self.assertTrue(features.json()["authenticated"])
        self.assertTrue(features.json()["arr"]["radarr_configured"])
        self.assertTrue(features.json()["arr"]["sonarr_configured"])
        self.client.cookies.clear()
        guest = self.client.get("/api/features")
        self.assertNotIn("arr", guest.json())

    def test_setup_status_requires_owner(self) -> None:
        self._enable_multi_user_via_api()
        self.client.cookies.clear()
        unauth = self.client.get("/api/setup/status")
        self.assertIn(unauth.status_code, (401, 403))
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        member = self.client.get("/api/setup/status")
        self.assertEqual(member.status_code, 403)
        self.client.post("/api/auth/logout")
        self._login_as(1, "Owner")
        owner = self.client.get("/api/setup/status")
        self.assertEqual(owner.status_code, 200)
        self.assertIn("onboarding_complete", owner.json())

    def test_kinship_miss_list_is_owner_only(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        self.assertEqual(self.client.get("/api/library/kinship-miss").status_code, 403)
        self.client.post("/api/auth/logout")
        self._login_as(1, "Owner")
        resp = self.client.get("/api/library/kinship-miss?limit=50")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("items", body)
        self.assertIn("count", body)
        self.assertIn("note", body)

    def test_library_csv_export_requires_auth_and_uses_requested_columns(self) -> None:
        self._enable_multi_user_via_api()
        from projectionist.web.jobs import get_job_manager

        get_job_manager().db.upsert_library_item(
            {"rating_key": "csv-1", "media_type": "movie", "title": "CSV Title", "year": 2024}
        )
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/library/export.csv").status_code, 401)
        self._login_as(1, "Owner")
        response = self.client.get("/api/library/export.csv?columns=title,year")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.text.splitlines()[0], "title,year")
        self.assertIn("CSV Title,2024", response.text)
        self.assertIn("projectionist-library-", response.headers["content-disposition"])

    def test_member_can_report_but_cannot_repair_media_issue(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        created = self.client.post(
            "/api/media-issues",
            json={"media_type": "movie", "title": "Broken Movie", "tmdb_id": 1, "code": "bad_video"},
        )
        self.assertEqual(created.status_code, 200, created.text)
        issue_id = created.json()["id"]
        self.assertEqual(self.client.get("/api/media-issues").status_code, 403)
        self.assertEqual(self.client.post(f"/api/media-issues/{issue_id}/repair").status_code, 403)
        self.client.post("/api/auth/logout")
        self._login_as(1, "Owner")
        repaired = self.client.post(f"/api/media-issues/{issue_id}/repair")
        self.assertEqual(repaired.status_code, 200, repaired.text)
        self.assertEqual(repaired.json()["repair_action"], "skipped")

    def test_refuse_multi_user_when_dev_session_secret(self) -> None:
        os.environ["PROJECTIONIST_SESSION_SECRET"] = DEV_SESSION_SECRET
        clear_session_secret_cache()
        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("session secret", resp.json()["detail"].lower())

    def test_session_secret_auto_persisted(self) -> None:
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        clear_session_secret_cache()
        secret = ensure_session_secret(Path(self._tmpdir.name))
        path = Path(self._tmpdir.name) / "session_secret"
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_text(encoding="utf-8").strip(), secret)
        self.assertNotEqual(secret, DEV_SESSION_SECRET)

    def test_system_config_requires_auth_when_multi_user(self) -> None:
        self._enable_multi_user_via_api()
        self.client.cookies.clear()
        resp = self.client.get("/api/system-config")
        self.assertEqual(resp.status_code, 401)

    def test_system_config_accessible_to_owner(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        resp = self.client.get("/api/system-config")
        self.assertEqual(resp.status_code, 200)
        self.assertIsInstance(resp.json(), dict)

    def test_system_config_blocked_for_member(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        resp = self.client.get("/api/system-config")
        self.assertEqual(resp.status_code, 403)

    def test_jobs_unauthenticated_is_401(self) -> None:
        self._enable_multi_user_via_api()
        self.client.cookies.clear()
        self.assertEqual(self.client.get("/api/jobs").status_code, 401)
        self.assertEqual(self.client.get("/api/jobs/any-id").status_code, 401)

    def test_jobs_blocked_for_member(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        self.assertEqual(self.client.get("/api/jobs").status_code, 403)
        self.assertEqual(self.client.get("/api/jobs/any-id").status_code, 403)

    def test_jobs_accessible_to_owner(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        listed = self.client.get("/api/jobs")
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertIsInstance(listed.json(), list)
        missing = self.client.get("/api/jobs/nonexistent-id")
        self.assertEqual(missing.status_code, 404)

    def test_sonarr_missing_blocked_for_member(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self.client.post("/api/auth/logout")
        self._login_as(2, "Member")
        self.assertEqual(self.client.post("/api/admin/sonarr/missing/scan", json={}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/sonarr/missing/status").status_code, 403)
        self.assertEqual(
            self.client.post("/api/admin/sonarr/missing/search", json={"search_all": True}).status_code,
            403,
        )
        self.assertEqual(self.client.post("/api/admin/sonarr/missing/cancel", json={}).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/radarr/register-existing", json={}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/radarr/register-existing/status").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/radarr/register-existing/cancel").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/weekly-newsletter/status").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/weekly-newsletter/cancel").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/year-in-review/status").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/weekly-digest/cancel").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/investigate/health").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/rematch/scan").status_code, 403)
        self.assertEqual(self.client.post("/api/admin/rematch/skip", json={"item_id": 1}).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/rematch/retry", json={"item_id": 1}).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/weekly-letter").status_code, 403)
        self.assertEqual(self.client.put("/api/admin/weekly-letter", json={"weekly": False}).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/weekly-letter/send").status_code, 403)
        self.assertEqual(
            self.client.put("/api/admin/holidays/halloween/rail/order", json={"library_item_ids": [1]}).status_code,
            403,
        )
        self.assertEqual(self.client.get("/api/library/kinship-miss").status_code, 403)
        # The old House admin surface is gone — no stub left behind.
        self.assertEqual(self.client.get("/api/admin/house/letter").status_code, 404)

    def test_guest_role_patch_rejected(self) -> None:
        self._enable_multi_user_via_api()
        self._login_as(1, "Owner")
        self._login_as(2, "Member")
        from projectionist.web.jobs import get_job_manager

        member_id = next(
            user["id"]
            for user in get_job_manager().db.list_users()
            if user["display_name"] == "Member"
        )
        self.client.post("/api/auth/logout")
        self._login_as(1, "Owner")
        resp = self.client.patch(f"/api/users/{member_id}", json={"role": "guest"})
        self.assertIn(resp.status_code, (400, 422))

    def _get_user_id(self, plex_id: int, title: str) -> str:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={
                "id": plex_id,
                "title": title,
                "email": f"{title}@example.com",
            },
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        return resp.json()["user"]["id"]

    def test_secure_cookie_ignored_without_trusted_proxy(self) -> None:
        self._enable_multi_user_via_api()
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": 9, "title": "Secure User"},
        ):
            resp = sign_in_plex_token(self.client, "secure-token", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(resp.status_code, 200)
        set_cookie = resp.headers.get("set-cookie", "")
        self.assertIn("curatorx_session=", set_cookie)
        self.assertNotIn("Secure", set_cookie)

    def test_secure_cookie_when_proxy_is_trusted(self) -> None:
        os.environ["PROJECTIONIST_TRUST_PROXY_HEADERS"] = "1"
        try:
            self._enable_multi_user_via_api()
            with patch(
                "projectionist.web.auth.fetch_plex_account",
                return_value={"id": 11, "title": "Trusted User"},
            ):
                resp = sign_in_plex_token(self.client, "trusted-token", headers={"X-Forwarded-Proto": "https"})
        finally:
            os.environ.pop("PROJECTIONIST_TRUST_PROXY_HEADERS", None)
        self.assertEqual(resp.status_code, 200)
        set_cookie = resp.headers.get("set-cookie", "")
        self.assertIn("curatorx_session=", set_cookie)
        self.assertIn("Secure", set_cookie)

    def test_exhaustive_public_handshake(self) -> None:
        from projectionist.web.auth import PUBLIC_HANDSHAKE_EXACT, is_public_handshake

        documented = {
            ("GET", "/api/health"),
            ("GET", "/api/features"),
            ("GET", "/api/curators"),
            ("POST", "/api/access-requests"),
            ("GET", "/api/invites/validate"),
            ("POST", "/api/invites/redeem/local"),
            ("POST", "/api/auth/local/login"),
            ("POST", "/api/auth/passkey/login/begin"),
            ("POST", "/api/auth/passkey/login/finish"),
            ("POST", "/api/auth/plex/pin"),
            ("POST", "/api/auth/logout"),
            ("GET", "/api/auth/oidc/authorize"),
            ("POST", "/api/auth/oidc/authorize"),
            ("GET", "/api/auth/oidc/callback"),
            ("POST", "/api/auth/oidc/exchange"),
            ("POST", "/api/auth/native/exchange"),
            ("GET", "/api/mail/unsubscribe"),
            ("POST", "/api/mail/unsubscribe"),
            ("POST", "/api/devices/pair/issue"),
            ("POST", "/api/devices/pair/rotate"),
            ("POST", "/api/devices/setup/look"),
            ("POST", "/api/auth/device-code"),
            ("GET", "/api/auth/owner-code/step"),
            ("POST", "/api/auth/owner-code/step"),
            ("DELETE", "/api/auth/owner-code/step"),
        }
        self.assertEqual(PUBLIC_HANDSHAKE_EXACT, documented)
        self.assertTrue(is_public_handshake("GET", "/api/auth/plex/pin/42"))
        self.assertTrue(is_public_handshake("GET", "/api/devices/pair/pending/abcDEF_123-pending"))
        self.assertTrue(
            is_public_handshake("GET", "/api/auth/device-code/abcDEF_123456789012345678")
        )
        self.assertFalse(is_public_handshake("POST", "/api/auth/device-code/approve"))
        self.assertTrue(
            is_public_handshake(
                "GET",
                "/api/playback/sessions/11111111-1111-1111-1111-111111111111/tok/master.m3u8",
            )
        )
        self.assertTrue(
            is_public_handshake(
                "GET",
                "/api/playback/sessions/11111111-1111-1111-1111-111111111111/tok/av/seg_0000.m4s",
            )
        )
        self.assertFalse(is_public_handshake("POST", "/api/playback/sessions"))
        self.assertFalse(
            is_public_handshake("GET", "/api/playback/sessions/11111111-1111-1111-1111-111111111111")
        )
        self.assertFalse(
            is_public_handshake(
                "POST",
                "/api/playback/sessions/11111111-1111-1111-1111-111111111111/quality",
            )
        )
        self.assertFalse(
            is_public_handshake(
                "POST",
                "/api/library/playback/11111111-1111-1111-1111-111111111111/quality",
            )
        )
        self.assertTrue(
            is_public_handshake(
                "GET",
                "/api/library/playback/11111111-1111-1111-1111-111111111111/t/tok/index.m3u8",
            )
        )
        self.assertFalse(
            is_public_handshake(
                "GET",
                "/api/library/playback/11111111-1111-1111-1111-111111111111/index.m3u8",
            )
        )
        self.assertTrue(
            is_public_handshake("GET", "/api/live/weather/t/tok/audio/" + "a" * 32 + ".opus")
        )
        self.assertFalse(is_public_handshake("GET", "/api/live/weather/audio/" + "a" * 32 + ".opus"))
        self.assertFalse(is_public_handshake("POST", "/api/devices/pair/claim"))
        self.assertFalse(is_public_handshake("GET", "/api/devices"))
        self.assertFalse(is_public_handshake("GET", "/api/auth/me"))
        self.assertFalse(is_public_handshake("POST", "/api/auth/local/register"))
        self.assertFalse(is_public_handshake("GET", "/api/guest/tour"))

        self._write_multi_user_settings()
        self.client.cookies.clear()
        for method, path in sorted(PUBLIC_HANDSHAKE_EXACT):
            if method == "GET":
                resp = self.client.get(path)
            else:
                resp = self.client.post(path, json={})
            self.assertNotIn(
                resp.status_code,
                {401, 404},
                f"{method} {path} must stay on the documented handshake (got {resp.status_code})",
            )
        pin_poll = self.client.get("/api/auth/plex/pin/1")
        self.assertNotEqual(pin_poll.status_code, 401)
        self.assertNotEqual(pin_poll.status_code, 404)
        pending = self.client.get("/api/devices/pair/pending/not-a-real-pending-id")
        self.assertNotEqual(pending.status_code, 401)
        self.assertEqual(pending.status_code, 410)
        guessed_playlist = self.client.get(
            "/api/playback/sessions/11111111-1111-1111-1111-111111111111/not-the-token/master.m3u8"
        )
        self.assertNotEqual(guessed_playlist.status_code, 401)
        self.assertEqual(guessed_playlist.status_code, 404)
        guessed_segment = self.client.get(
            "/api/playback/sessions/11111111-1111-1111-1111-111111111111/not-the-token/av/seg_0000.m4s"
        )
        self.assertNotEqual(guessed_segment.status_code, 401)
        self.assertEqual(guessed_segment.status_code, 404)
        self.assertEqual(self.client.post("/api/playback/sessions", json={}).status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/playback/sessions/11111111-1111-1111-1111-111111111111/quality",
                json={"quality": "720p"},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/library/playback/11111111-1111-1111-1111-111111111111/quality",
                json={"quality": "720p"},
            ).status_code,
            401,
        )
        self.assertEqual(pending.json()["status"], "issue_again")

        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        register = self.client.post(
            "/api/auth/local/register",
            json={"username": "intruder", "password": "correct-horse"},
        )
        self.assertEqual(register.status_code, 403)
        self.assertEqual(self.client.get("/api/guest/tour").status_code, 404)
        self.assertEqual(self.client.get("/api/users").status_code, 401)
        self.assertEqual(self.client.get("/api/setup/handshake").status_code, 404)
        self.assertIn(self.client.get("/api/auth/local/register").status_code, (401, 404, 405))
        self.assertEqual(self.client.post("/api/chat", json={"message": "hi"}).status_code, 401)

    def test_cold_get_tour_redirects_to_login(self) -> None:
        """Retired /tour must HTTP-redirect to /login, never JSON 404."""
        self._write_multi_user_settings()
        self.client.cookies.clear()
        resp = self.client.get("/tour", follow_redirects=False)
        self.assertIn(resp.status_code, {302, 307}, resp.text[:80])
        location = (resp.headers.get("location") or "").split("?", 1)[0]
        self.assertTrue(location.endswith("/login"), f"expected Location /login, got {location!r}")
        self.assertNotIn("application/json", (resp.headers.get("content-type") or "").lower())
        self.assertNotEqual(resp.text.strip(), '{"detail":"Not Found"}')

        slash = self.client.get("/tour/", follow_redirects=False)
        self.assertIn(slash.status_code, {301, 302, 307, 308}, slash.text[:80])
        slash_loc = (slash.headers.get("location") or "").split("?", 1)[0]
        self.assertTrue(
            slash_loc.endswith("/login") or slash_loc.rstrip("/") == "/tour",
            f"/tour/ should go to /login (or slash-normalize to /tour), got {slash_loc!r}",
        )
        self.assertNotIn("application/json", (slash.headers.get("content-type") or "").lower())

    def test_health_and_documents_skip_setup_sqlite(self) -> None:
        import projectionist.web.setup_mode as setup_mode

        def boom(_db):
            raise AssertionError("document path consulted setup sqlite")

        with patch.object(setup_mode, "is_setup_mode", boom):
            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 200, health.text)
            about = self.client.get("/about")
            self.assertNotEqual(about.status_code, 500)

    def test_active_setup_mode_is_remembered_on_the_database(self) -> None:
        from projectionist.web.jobs import get_job_manager
        from projectionist.web import setup_mode

        db = get_job_manager().db
        with patch.object(setup_mode, "resolve_setup_state", return_value="active") as resolve:
            self.assertFalse(setup_mode.is_setup_mode(db))
            self.assertFalse(setup_mode.is_setup_mode(db))
            self.assertEqual(resolve.call_count, 1)

    def test_audio_switch_routes_require_auth_and_session_ownership(self) -> None:
        from projectionist.engine.session import (
            EngineSession,
            _SESSIONS as ENGINE_SESSIONS,
            reset_engine_sessions,
        )
        from projectionist.library.playback import (
            PlaybackSession,
            _sessions as PLEX_SESSIONS,
            reset_playback_sessions,
        )

        self._enable_multi_user_via_api()
        self.client.cookies.clear()
        self.assertEqual(
            self.client.post(
                "/api/library/playback/sess-1/audio",
                json={"audio_stream_id": "202", "offset_ms": 1000},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.post(
                "/api/playback/sessions/sess-1/audio",
                json={"audio_stream_id": "2"},
            ).status_code,
            401,
        )

        reset_playback_sessions()
        reset_engine_sessions()
        try:
            self._login_as(1, "Owner")
            member_a = self.client.get("/api/auth/me").json()["user"]["id"]
            self.client.post("/api/auth/logout")
            self._login_as(2, "Member")

            plex_session = PlaybackSession(
                session_id="plex-authz-1",
                user_id=member_a,
                rating_key="rk-authz",
                media_type="movie",
                title="Sample Feature",
                plex_base="http://plex.test:32400",
                token="tok-a",
                part_id="part-1",
                selected_audio_stream_id="201",
                audio_tracks=[{"id": "201", "language": "English", "channels": 2, "selected": True}],
            )
            PLEX_SESSIONS[plex_session.session_id] = plex_session
            resp_plex = self.client.post(
                f"/api/library/playback/{plex_session.session_id}/audio",
                json={"audio_stream_id": "201", "offset_ms": 0},
            )
            self.assertEqual(resp_plex.status_code, 403)

            eng_session = EngineSession(
                session_id="eng-authz-1",
                token="tok-eng",
                rating_key="rk-authz",
                user_id=member_a,
                plan="remux",
                reason="ok",
                playable=True,
                title="Sample Feature",
                duration_ms=1_200_000,
                view_offset_ms=0,
                profile_id="chrome",
            )
            ENGINE_SESSIONS[eng_session.session_id] = eng_session
            resp_eng = self.client.post(
                f"/api/playback/sessions/{eng_session.session_id}/audio",
                json={"audio_stream_id": "1"},
            )
            self.assertEqual(resp_eng.status_code, 404)
        finally:
            reset_playback_sessions()
            reset_engine_sessions()



if __name__ == "__main__":
    unittest.main()
