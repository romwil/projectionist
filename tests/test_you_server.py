"""Brief 46: title prefs, subtitle look, sign-ins, profile, taste export."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from projectionist.web.totp import SIGN_IN_CODE_REQUIRED
from tests.totp_login import unused_code


def _seed_completion(
    db,
    *,
    user_id: str,
    rating_key: str,
    media_type: str = "movie",
    completed_at_ms: int,
    parent_rating_key: str | None = None,
) -> None:
    session_id = f"sess-{uuid.uuid4().hex[:12]}"
    event_id = f"evt-{uuid.uuid4().hex[:12]}"
    completion_id = f"cmp-{uuid.uuid4().hex[:12]}"
    now = time.time()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO watch_events (
                id, source, source_event_id, source_event_kind, server_machine_id,
                source_user_key, user_id, rating_key, parent_rating_key, media_type,
                occurred_at_ms, terminal, manual, payload_hash, ingested_at
            ) VALUES (?, 'plex', ?, 'scrobble', 'server', ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
            """,
            (
                event_id,
                event_id,
                user_id,
                user_id,
                rating_key,
                parent_rating_key,
                media_type,
                completed_at_ms,
                f"hash-{event_id}",
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO watch_sessions (
                id, user_id, source_user_key, rating_key, parent_rating_key, media_type,
                started_at_ms, ended_at_ms, first_event_id, last_event_id,
                client_count, event_count, algorithm_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 1, ?, ?)
            """,
            (
                session_id,
                user_id,
                user_id,
                rating_key,
                parent_rating_key,
                media_type,
                completed_at_ms - 1000,
                completed_at_ms,
                event_id,
                event_id,
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO watch_completions (
                id, session_id, user_id, rating_key, parent_rating_key, media_type,
                completed_at_ms, confidence, basis, threshold_pct, evidence_event_id,
                algorithm_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'certain', 'threshold', 0.9, ?, 1, ?)
            """,
            (
                completion_id,
                session_id,
                user_id,
                rating_key,
                parent_rating_key,
                media_type,
                completed_at_ms,
                event_id,
                now,
            ),
        )


class YouServerApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = cls._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-you-server-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        Path(cls._tmpdir.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {
                        "mode": "local",
                        "local_login_enabled": True,
                        "plex_login_enabled": False,
                    },
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        cls.app = app_mod.app
        cls.db = jobs.get_job_manager().db
        pw = _hash_password("correct-horse-battery")
        for user_id, role, youth in (
            ("you-owner", "owner", False),
            ("you-member-a", "member", False),
            ("you-member-b", "member", False),
            ("you-youth", "member", True),
        ):
            cls.db.create_local_user(
                user_id=user_id,
                display_name=user_id,
                password_hash=pw,
                role=role,
                email=f"{user_id}@example.test",
            )
            if youth:
                cls.db.set_user_youth(user_id, True)
        cls.db.upsert_library_item(
            {
                "rating_key": "movie-1",
                "media_type": "movie",
                "title": "Placeholder Film",
                "year": 1995,
                "content_rating": "R",
                "duration_ms": 7_200_000,
                "genres": ["Drama"],
            }
        )
        cls.db.upsert_library_item(
            {
                "rating_key": "movie-2",
                "media_type": "movie",
                "title": "Placeholder Family Film",
                "year": 2001,
                "content_rating": "PG",
                "duration_ms": 5_400_000,
                "genres": ["Comedy"],
            }
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def setUp(self) -> None:
        clear_rate_limits()

    def _client_for(self, username: str, *, agent: str = "TestBrowser/1.0") -> TestClient:
        client = TestClient(self.app)
        headers = {"User-Agent": agent}
        payload = {"username": username, "password": "correct-horse-battery"}
        resp = client.post("/api/auth/local/login", json=payload, headers=headers)
        if not hasattr(self.__class__, "_sign_in_secrets"):
            self.__class__._sign_in_secrets = {}
        secrets = self.__class__._sign_in_secrets
        for _ in range(2):
            if resp.status_code == 200:
                break
            try:
                body = resp.json()
            except Exception:
                break
            if resp.status_code != 401 or not isinstance(body, dict):
                break
            secret = str(body.get("secret") or "")
            if secret:
                secrets[username] = secret
            elif body.get("detail") == SIGN_IN_CODE_REQUIRED:
                secret = secrets.get(username, "")
            else:
                break
            if not secret:
                break
            sent = dict(payload)
            sent["code"] = unused_code(secret)
            resp = client.post("/api/auth/local/login", json=sent, headers=headers)
        self.assertEqual(resp.status_code, 200, f"login failed ({resp.status_code})")
        self.assertIn(SESSION_COOKIE_NAME, resp.cookies)
        return client

    def test_title_prefs_follow_the_member_across_sessions(self) -> None:
        first = self._client_for("you-member-a", agent="BrowserA/1.0")
        saved = first.put(
            "/api/me/title-prefs/movie-1",
            json={"audio_track": "3", "subtitle_delay_s": 1.5},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["audio_track"], "3")
        self.assertEqual(saved.json()["subtitle_delay_s"], 1.5)

        second = self._client_for("you-member-a", agent="BrowserB/1.0")
        loaded = second.get("/api/me/title-prefs/movie-1")
        self.assertEqual(loaded.status_code, 200, loaded.text)
        self.assertEqual(loaded.json()["audio_track"], "3")
        self.assertEqual(loaded.json()["subtitle_delay_s"], 1.5)

        other = self._client_for("you-member-b")
        empty = other.get("/api/me/title-prefs/movie-1")
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertIsNone(empty.json()["audio_track"])
        self.assertEqual(empty.json()["subtitle_delay_s"], 0.0)

        youth = self._client_for("you-youth")
        self.assertEqual(youth.get("/api/me/title-prefs/movie-1").status_code, 404)
        self.assertEqual(
            youth.put(
                "/api/me/title-prefs/movie-1",
                json={"audio_track": "2", "subtitle_delay_s": 0.5},
            ).status_code,
            404,
        )
        within = youth.get("/api/me/title-prefs/movie-2")
        self.assertEqual(within.status_code, 200, within.text)

    def test_subtitle_look_and_auto_quality_save_on_the_account(self) -> None:
        member = self._client_for("you-member-a")
        patched = member.patch(
            "/api/auth/me",
            json={
                "playback": {
                    "subtitle_color": "yellow",
                    "subtitle_background": "outline",
                    "default_quality": "auto",
                }
            },
        )
        self.assertEqual(patched.status_code, 200, patched.text)
        playback = patched.json()["user"]["playback"]
        self.assertEqual(playback["subtitle_color"], "yellow")
        self.assertEqual(playback["subtitle_background"], "outline")
        self.assertEqual(playback["default_quality"], "auto")
        again = member.get("/api/auth/me").json()["user"]["playback"]
        self.assertEqual(again["subtitle_color"], "yellow")
        self.assertEqual(again["subtitle_background"], "outline")

    def test_sign_ins_lists_this_browser_and_one_can_be_signed_out(self) -> None:
        first = self._client_for("you-member-a", agent="BrowserA/1.0")
        second = self._client_for("you-member-a", agent="BrowserB/1.0")
        listed = first.get("/api/me/sign-ins", headers={"User-Agent": "BrowserA/1.0"})
        self.assertEqual(listed.status_code, 200, listed.text)
        rows = listed.json()["sign_ins"]
        self.assertGreaterEqual(len(rows), 2)
        self.assertTrue(any(row.get("this_one") for row in rows))
        self.assertTrue(all("label" in row and "first_seen" in row and "last_seen" in row for row in rows))
        other = next(row for row in rows if not row.get("this_one"))
        gone = first.post(f"/api/me/sign-ins/{other['id']}/sign-out")
        self.assertEqual(gone.status_code, 200, gone.text)
        self.assertEqual(gone.json()["status"], "signed_out")
        self.assertFalse(gone.json()["this_one"])
        self.assertEqual(second.get("/api/auth/me").status_code, 401)
        self.assertEqual(first.get("/api/auth/me").status_code, 200)
        leftover = first.get("/api/me/sign-ins").json()["sign_ins"]
        self.assertFalse(any(row["id"] == other["id"] for row in leftover))

        stranger = self._client_for("you-member-b")
        self.assertEqual(
            stranger.post(f"/api/me/sign-ins/{other['id']}/sign-out").status_code,
            404,
        )

    def test_profile_summary_for_owner_member_and_youth(self) -> None:
        now_ms = int(time.time() * 1000)
        _seed_completion(
            self.db,
            user_id="you-owner",
            rating_key="movie-1",
            completed_at_ms=now_ms,
        )
        _seed_completion(
            self.db,
            user_id="you-member-a",
            rating_key="movie-2",
            completed_at_ms=now_ms,
        )
        _seed_completion(
            self.db,
            user_id="you-youth",
            rating_key="movie-1",
            completed_at_ms=now_ms,
        )
        _seed_completion(
            self.db,
            user_id="you-youth",
            rating_key="movie-2",
            completed_at_ms=now_ms - 1000,
        )
        self.db.award_badge("you-member-a", "badge-first-review")
        with self.db.connect() as conn:
            conn.execute("DELETE FROM user_profile_notes")

        with patch("projectionist.agent.providers.get_chat_provider") as mocked:
            mocked.side_effect = AssertionError("profile GET must not call a model")
            owner = self._client_for("you-owner").get("/api/me/profile")
            member = self._client_for("you-member-a").get("/api/me/profile")
            youth = self._client_for("you-youth").get("/api/me/profile")

        self.assertEqual(owner.status_code, 200, owner.text)
        self.assertEqual(member.status_code, 200, member.text)
        self.assertEqual(youth.status_code, 200, youth.text)
        for body in (owner.json(), member.json(), youth.json()):
            self.assertIn("films", body)
            self.assertIn("episodes", body)
            self.assertIn("hours", body)
            self.assertIn("top_genre", body)
            self.assertIn("longest_streak_days", body)
            self.assertIn("recent_titles", body)
            self.assertIn("badges", body)
            self.assertEqual(body["curator_note"], "")
            self.assertIn("member_since", body)
            self.assertGreater(float(body["member_since"] or 0), 0)
        self.assertIsNone(owner.json()["youth_limit"])
        self.assertIsNone(member.json()["youth_limit"])
        self.assertTrue(str(youth.json()["youth_limit"] or "").strip())

        self.assertGreaterEqual(owner.json()["films"], 1)
        self.assertGreaterEqual(member.json()["films"], 1)
        self.assertEqual(member.json()["badges"], 1)
        youth_titles = {item["rating_key"] for item in youth.json()["recent_titles"]}
        self.assertIn("movie-2", youth_titles)
        self.assertNotIn("movie-1", youth_titles)

    def test_profile_returns_cached_note_and_hides_it_from_youth(self) -> None:
        now = time.time()
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO user_profile_notes (user_id, note, generated_at)
                VALUES (?, ?, ?)
                """,
                ("you-member-a", "A quiet week of dramas.", now),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO user_profile_notes (user_id, note, generated_at)
                VALUES (?, ?, ?)
                """,
                ("you-youth", "Should stay hidden.", now),
            )
        member = self._client_for("you-member-a").get("/api/me/profile")
        youth = self._client_for("you-youth").get("/api/me/profile")
        self.assertEqual(member.json()["curator_note"], "A quiet week of dramas.")
        self.assertEqual(youth.json()["curator_note"], "")

    def test_raw_reply_saved_as_a_note_is_hidden_and_written_again(self) -> None:
        from projectionist.profile_note import _existing, _store_note

        raw = "{'id': 'msg_1', 'choices': [{'index': 0, 'message': {'content': 'A good"
        _store_note(self.db, user_id="you-member-a", note=raw, generated_at=time.time())
        member = self._client_for("you-member-a").get("/api/me/profile")
        self.assertEqual(member.json()["curator_note"], "")
        self.assertIsNone(_existing(self.db, "you-member-a"))

    def test_taste_export_is_caller_only(self) -> None:
        self.db.add_preference("explicit", "owner-only-taste", user_id="you-owner")
        self.db.add_preference("explicit", "member-only-taste", user_id="you-member-a")
        self.db.add_preference("explicit", "unowned-legacy-taste", user_id=None)
        member = self._client_for("you-member-a").get("/api/me/taste-export")
        owner = self._client_for("you-owner").get("/api/me/taste-export")
        other = self._client_for("you-member-b").get("/api/me/taste-export")
        self.assertEqual(member.status_code, 200, member.text)
        self.assertIn("member-only-taste", member.text)
        self.assertNotIn("owner-only-taste", member.text)
        self.assertNotIn("unowned-legacy-taste", member.text)
        self.assertIn("owner-only-taste", owner.text)
        self.assertNotIn("member-only-taste", owner.text)
        self.assertNotIn("member-only-taste", other.text)
        self.assertNotIn("owner-only-taste", other.text)

    def test_new_routes_require_sign_in(self) -> None:
        anon = TestClient(self.app)
        self.assertEqual(anon.get("/api/me/profile").status_code, 401)
        self.assertEqual(anon.get("/api/me/sign-ins").status_code, 401)
        self.assertEqual(anon.get("/api/me/title-prefs/movie-1").status_code, 401)


if __name__ == "__main__":
    unittest.main()
