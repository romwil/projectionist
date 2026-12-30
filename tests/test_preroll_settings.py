"""Play and Live pre-roll settings, 204 reasons, and owner admin routes."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from projectionist.config_store import Settings
from projectionist.theater.preroll import (
    choose_preroll,
    clear_preroll_cache,
    pick_preroll,
    preroll_folder_status,
    resolve_asset,
)
from projectionist.web.auth import _hash_password
from projectionist.web.health_summary import build_health_summary
from projectionist.web.owner_ops import build_needs_attention
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.web.setup import merge_secret_fields


class PrerollSettingsStoreTests(unittest.TestCase):
    def test_defaults_are_on_and_skip_off(self) -> None:
        settings = Settings()
        self.assertTrue(settings.preroll.play.enabled)
        self.assertTrue(settings.preroll.live.enabled)
        self.assertFalse(settings.preroll.play.members_can_skip)
        self.assertEqual(settings.preroll.live.when, "film_starts")

    def test_from_mapping_nests_play_and_live(self) -> None:
        settings = Settings.from_mapping(
            {
                "preroll": {
                    "play": {"enabled": False, "clips": "holiday", "members_can_skip": True},
                    "live": {"enabled": True, "clips": "live-only"},
                }
            }
        )
        self.assertFalse(settings.preroll.play.enabled)
        self.assertEqual(settings.preroll.play.clips, "holiday")
        self.assertTrue(settings.preroll.play.members_can_skip)
        self.assertEqual(settings.preroll.live.clips, "live-only")

    def test_clips_drop_parent_segments(self) -> None:
        settings = Settings.from_mapping({"preroll": {"play": {"clips": "../secret"}}})
        self.assertEqual(settings.preroll.play.clips, "secret")

    def test_put_settings_keeps_preroll(self) -> None:
        existing = Settings.from_mapping({"preroll": {"play": {"enabled": False}}})
        merged = merge_secret_fields({"plex_url": "http://plex.example"}, existing)
        self.assertFalse(merged["preroll"]["play"]["enabled"])


class PrerollPickReasonTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_preroll_cache()

    def tearDown(self) -> None:
        clear_preroll_cache()

    def test_off_returns_off(self) -> None:
        settings = Settings.from_mapping({"preroll": {"play": {"enabled": False}}})
        item, reason = choose_preroll(context="movie", settings=settings)
        self.assertIsNone(item)
        self.assertEqual(reason, "off")

    def test_live_off_does_not_turn_play_off(self) -> None:
        settings = Settings.from_mapping({"preroll": {"live": {"enabled": False}, "play": {"enabled": True}}})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "clip.mp4").write_bytes(b"xxxx")
            live, live_reason = choose_preroll(context="live", root=root, settings=settings)
            play, play_reason = choose_preroll(context="movie", root=root, settings=settings)
            self.assertIsNone(live)
            self.assertEqual(live_reason, "off")
            self.assertIsNotNone(play)
            self.assertIsNone(play_reason)

    def test_no_folder(self) -> None:
        with mock.patch("projectionist.theater.preroll.resolve_preroll_root", return_value=None):
            item, reason = choose_preroll(context="movie", settings=Settings())
        self.assertIsNone(item)
        self.assertEqual(reason, "no_folder")

    def test_empty_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            item, reason = choose_preroll(context="movie", root=Path(tmp), settings=Settings())
        self.assertIsNone(item)
        self.assertEqual(reason, "empty")

    def test_unreadable_clip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "clip.mp4").write_bytes(b"xxxx")
            with mock.patch("projectionist.theater.preroll.os.access", return_value=False):
                item, reason = choose_preroll(context="movie", root=root, settings=Settings())
        self.assertIsNone(item)
        self.assertEqual(reason, "unreadable")

    def test_subfolder_clips_resolve_as_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "holiday"
            nested.mkdir()
            (nested / "clip.mp4").write_bytes(b"xxxx")
            (root / "other.mp4").write_bytes(b"yyyy")
            settings = Settings.from_mapping({"preroll": {"play": {"clips": "holiday"}}})
            item, reason = choose_preroll(context="movie", root=root, settings=settings)
            self.assertIsNone(reason)
            self.assertIsNotNone(item)
            resolved = resolve_asset(item["id"], root=root)
            self.assertIsNotNone(resolved)
            status = preroll_folder_status(clips="holiday", root=root)
            self.assertEqual(status["files_readable"], 1)

    def test_pick_without_settings_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "clip.mp4").write_bytes(b"xxxx")
            self.assertIsNotNone(pick_preroll(root=root))

    def test_health_and_needs_you_when_play_is_on_and_no_clip(self) -> None:
        settings = Settings()
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "projectionist.theater.preroll.resolve_preroll_root", return_value=None
        ):
            summary = build_health_summary(
                settings,
                Path(tmp),
                log_reader=lambda **_kwargs: {"lines": []},
            )
            rows = build_needs_attention(
                secrets={"services": []},
                setup={"items": []},
                monday={"completed_at": 1},
                failed=[],
                preroll={"needs_attention": True},
            )
        self.assertTrue(summary["preroll"]["play_on"])
        self.assertTrue(summary["preroll"]["needs_attention"])
        self.assertIn("preroll-no-clip", [row["id"] for row in rows])

    def test_needs_you_stays_quiet_when_play_is_off(self) -> None:
        settings = Settings.from_mapping({"preroll": {"play": {"enabled": False}}})
        with mock.patch("projectionist.theater.preroll.resolve_preroll_root", return_value=None):
            from projectionist.theater.preroll import preroll_needs_attention

            self.assertFalse(preroll_needs_attention(settings))
        rows = build_needs_attention(
            secrets={"services": []},
            setup={"items": []},
            monday={"completed_at": 1},
            failed=[],
            preroll={"needs_attention": False},
        )
        self.assertNotIn("preroll-no-clip", [row["id"] for row in rows])


class PrerollAdminRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-preroll-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        (data_dir / "settings.json").write_text(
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
        self.app = app_mod.app
        self.client = TestClient(self.app)
        db = jobs.get_job_manager().db
        for name, role in (("owner", "owner"), ("alice", "member")):
            db.create_local_user(
                user_id=f"local-{name}",
                display_name=name,
                password_hash=_hash_password("correct-horse"),
                role=role,
            )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
            "DATA_DIR",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _login(self, name: str) -> None:
        from tests.totp_login import finish_sign_in_code

        self.client.cookies.clear()
        resp = self.client.post("/api/auth/local/login", json={"username": name, "password": "correct-horse"})
        resp = finish_sign_in_code(self.client, resp, name, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_member_cannot_read_admin_preroll(self) -> None:
        self._login("alice")
        self.assertEqual(self.client.get("/api/admin/preroll").status_code, 403)
        self.assertEqual(self.client.put("/api/admin/preroll", json={"play": {"enabled": False}}).status_code, 403)

    def test_owner_get_and_put(self) -> None:
        self._login("owner")
        body = self.client.get("/api/admin/preroll")
        self.assertEqual(body.status_code, 200, body.text)
        payload = body.json()
        self.assertTrue(payload["play"]["enabled"])
        self.assertTrue(payload["live"]["enabled"])
        self.assertFalse(payload["play"]["members_can_skip"])
        saved = self.client.put(
            "/api/admin/preroll",
            json={"play": {"enabled": False, "members_can_skip": True}, "live": {"enabled": True, "clips": ""}},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertFalse(saved.json()["play"]["enabled"])
        self.assertTrue(saved.json()["play"]["members_can_skip"])
        self.assertTrue(saved.json()["live"]["enabled"])

    def test_next_204_names_the_reason(self) -> None:
        self._login("alice")
        with mock.patch("projectionist.theater.preroll.resolve_preroll_root", return_value=None):
            response = self.client.get("/api/preroll/next?context=movie")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers.get("x-preroll-reason"), "no_folder")

    def test_next_204_when_play_is_off(self) -> None:
        self._login("owner")
        saved = self.client.put("/api/admin/preroll", json={"play": {"enabled": False}})
        self.assertEqual(saved.status_code, 200, saved.text)
        self._login("alice")
        response = self.client.get("/api/preroll/next?context=movie")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers.get("x-preroll-reason"), "off")

    def test_live_off_does_not_turn_movie_next_off(self) -> None:
        self._login("owner")
        saved = self.client.put("/api/admin/preroll", json={"live": {"enabled": False}, "play": {"enabled": True}})
        self.assertEqual(saved.status_code, 200, saved.text)
        self._login("alice")
        live = self.client.get("/api/preroll/next?context=live")
        self.assertEqual(live.status_code, 204)
        self.assertEqual(live.headers.get("x-preroll-reason"), "off")
        movie = self.client.get("/api/preroll/next?context=movie")
        self.assertNotEqual(movie.headers.get("x-preroll-reason"), "off")


if __name__ == "__main__":
    unittest.main()
