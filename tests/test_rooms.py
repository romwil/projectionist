"""SES-002 / 11j: named screens, viewer-scoped playback state, and remote commands."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.library.db._shared import begin_immediate
from projectionist.sessions.shared import reset_shared_sessions
from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
    create_session_token,
)

TV = "00000000-0000-4000-8000-0000000000aa"
TV2 = "00000000-0000-4000-8000-0000000000ad"
PHONE = "00000000-0000-4000-8000-0000000000bb"
GONE = "00000000-0000-4000-8000-0000000000cc"


class RoomsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-rooms-session-secret-value"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        reset_shared_sessions()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_shared_sessions()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        for key in (
            "DATA_DIR",
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _add(self, device_id: str, user_id: str, label: str, kind: str, *, revoked: float | None = None) -> None:
        db = self.app_mod._db()

        def _write() -> None:
            with db.connect() as conn:
                begin_immediate(conn)
                conn.execute(
                    """
                    INSERT INTO paired_devices (
                        id, user_id, label, credential_hash, created_at, revoked_at, kind
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (device_id, user_id, label, f"hash-{device_id}", 10.0, revoked, kind),
                )

        db.run_write(_write, label="test_room")

    def _enable_multi_user(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "local", "local_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )

    def test_screens_are_rooms_and_idle_playback_is_absent(self) -> None:
        self.client.get("/api/features")
        owner_id = self.client.get("/api/features").json()["user"]["id"]
        self._add(TV, owner_id, "Living Room", "tv")
        self._add(PHONE, owner_id, "Pocket", "iphone")
        self._add(GONE, owner_id, "Old TV", "tv", revoked=20.0)
        body = self.client.get("/api/rooms")
        self.assertEqual(body.status_code, 200, body.text)
        self.assertEqual(
            body.json()["rooms"],
            [
                {
                    "id": TV,
                    "name": "Living Room",
                    "kind": "tv",
                    "status": "idle",
                    "session_id": None,
                    "started_by": None,
                    "can_control": False,
                    "now_playing": None,
                }
            ],
        )
        self.assertEqual(self.client.get("/api/features").json()["capabilities"]["rooms"], 1)
        renamed = self.client.patch(f"/api/rooms/{TV}", json={"name": "  Den  "})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["name"], "Den")
        missing = self.client.patch(f"/api/rooms/{PHONE}", json={"name": "Nope"})
        self.assertEqual(missing.status_code, 404, missing.text)
        blank = self.client.patch(f"/api/rooms/{TV}", json={"name": "   "})
        self.assertEqual(blank.status_code, 400, blank.text)

    def test_a_member_can_see_rooms_and_cannot_rename_someone_elses(self) -> None:
        self._enable_multi_user()
        db = self.app_mod._db()
        db.upsert_plex_user(
            user_id="owner-1",
            display_name="Owner",
            email=None,
            plex_user_id="1",
            role="owner",
        )
        db.upsert_plex_user(
            user_id="member-1",
            display_name="Member",
            email=None,
            plex_user_id="2",
            role="member",
        )
        self._add(TV, "owner-1", "Living Room", "tv")
        signed_out = self.client.get("/api/rooms")
        self.assertEqual(signed_out.status_code, 401, signed_out.text)
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("member-1"))
        seen = self.client.get("/api/rooms")
        self.assertEqual(seen.status_code, 200, seen.text)
        self.assertEqual(seen.json()["rooms"][0]["name"], "Living Room")
        self.assertNotIn("user_id", seen.json()["rooms"][0])
        denied = self.client.patch(f"/api/rooms/{TV}", json={"name": "Mine"})
        self.assertEqual(denied.status_code, 403, denied.text)
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("owner-1"))
        allowed = self.client.patch(f"/api/rooms/{TV}", json={"name": "Den"})
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(allowed.json(), {"id": TV, "name": "Den", "kind": "tv"})

    def test_active_room_status_privacy_and_youth_filter(self) -> None:
        self._enable_multi_user()
        db = self.app_mod._db()
        db.upsert_plex_user(
            user_id="owner-1",
            display_name="Alex",
            email=None,
            plex_user_id="1",
            role="owner",
        )
        db.upsert_plex_user(
            user_id="member-2",
            display_name="Jordan",
            email=None,
            plex_user_id="2",
            role="member",
        )
        db.upsert_plex_user(
            user_id="youth-1",
            display_name="Riley",
            email=None,
            plex_user_id="3",
            role="member",
        )
        db.set_user_youth("youth-1", True)
        db.upsert_library_item(
            {
                "rating_key": "movie-r-1",
                "media_type": "movie",
                "title": "Sample Thriller",
                "year": 1995,
                "content_rating": "R",
                "duration_ms": 5_400_000,
                "tmdb_id": 4242,
                "poster_url": "https://image.tmdb.org/t/p/w500/sample.jpg",
            }
        )
        self._add(TV, "owner-1", "Living Room", "tv")
        self._add(TV2, "youth-1", "Den TV", "tv")

        # Owner starts an R-rated film on Living Room and also on Youth's Den TV.
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("owner-1"))
        opened = self.client.post(
            "/api/sessions",
            json={"screen_id": TV, "rating_key": "movie-r-1", "position_ms": 120_000},
        )
        self.assertEqual(opened.status_code, 200, opened.text)
        opened_den = self.client.post(
            "/api/sessions",
            json={"screen_id": TV2, "rating_key": "movie-r-1", "position_ms": 60_000},
        )
        self.assertEqual(opened_den.status_code, 200, opened_den.text)

        # Starter sees full now_playing with cached-art poster_url and started_by.
        owner_rooms = {r["id"]: r for r in self.client.get("/api/rooms").json()["rooms"]}
        living = owner_rooms[TV]
        self.assertEqual(living["status"], "playing")
        self.assertEqual(living["started_by"], "Alex")
        self.assertTrue(living["can_control"])
        np = living["now_playing"]
        self.assertIsNotNone(np)
        self.assertEqual(np["title"], "Sample Thriller")
        self.assertEqual(np["rating_key"], "movie-r-1")
        self.assertEqual(np["year"], 1995)
        self.assertEqual(np["duration_ms"], 5_400_000)
        self.assertGreaterEqual(np["position_ms"], 120_000)
        self.assertEqual(np["poster_url"], "/api/library/art/movie/4242?id_type=tmdb&kind=poster")

        # Unjoined member does NOT see another member's private playback or started_by.
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("member-2"))
        other_rooms = {r["id"]: r for r in self.client.get("/api/rooms").json()["rooms"]}
        self.assertEqual(other_rooms[TV]["status"], "idle")
        self.assertIsNone(other_rooms[TV]["now_playing"])
        self.assertIsNone(other_rooms[TV]["started_by"])
        self.assertFalse(other_rooms[TV]["can_control"])
        other_cmd = self.client.post(f"/api/rooms/{TV}/command", json={"command": "pause"})
        self.assertEqual(other_cmd.status_code, 409)
        self.assertEqual(other_cmd.json()["code"], "room_idle")

        # Youth member signed in on Den TV does NOT receive R-rated now_playing details.
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("youth-1"))
        youth_rooms = {r["id"]: r for r in self.client.get("/api/rooms").json()["rooms"]}
        self.assertIsNone(youth_rooms[TV2]["now_playing"])
        self.assertNotIn("Sample Thriller", json.dumps(youth_rooms))

    def test_room_commands_transport_dpad_volume_subtitles_next_and_errors(self) -> None:
        self._enable_multi_user()
        db = self.app_mod._db()
        db.upsert_plex_user(
            user_id="owner-1",
            display_name="Alex",
            email=None,
            plex_user_id="1",
            role="owner",
        )
        db.upsert_plex_user(
            user_id="guest-1",
            display_name="Sam",
            email=None,
            plex_user_id="2",
            role="member",
        )
        db.upsert_library_item(
            {
                "rating_key": "movie-1",
                "media_type": "movie",
                "title": "Harbor Light",
                "year": 1951,
                "content_rating": "PG",
                "duration_ms": 5_452_000,
                "tmdb_id": 5151,
            }
        )
        show_id = db.upsert_library_item(
            {
                "rating_key": "show-1",
                "media_type": "show",
                "title": "Night Desk",
                "year": 2021,
                "content_rating": "TV-14",
                "tmdb_id": 6161,
            }
        )
        db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-101",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "First Shift",
                    "runtime_minutes": 45,
                },
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-102",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "Late Call",
                    "runtime_minutes": 48,
                },
            ]
        )
        self._add(TV, "owner-1", "Living Room", "tv")
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("owner-1"))

        # Unknown room -> 404 structured error.
        missing = self.client.post(f"/api/rooms/{PHONE}/command", json={"command": "play"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "room_not_found")

        # Idle room -> 409 structured error.
        idle = self.client.post(f"/api/rooms/{TV}/command", json={"command": "play"})
        self.assertEqual(idle.status_code, 409)
        self.assertEqual(idle.json()["code"], "room_idle")

        # Start movie session.
        opened = self.client.post(
            "/api/sessions",
            json={"screen_id": TV, "rating_key": "movie-1", "position_ms": 60_000},
        )
        self.assertEqual(opened.status_code, 200, opened.text)
        session_id = opened.json()["id"]

        # Unsupported command -> 400 structured error.
        bad = self.client.post(f"/api/rooms/{TV}/command", json={"command": "eject_tape"})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["code"], "unsupported_command")

        # Pause, toggle, play.
        paused = self.client.post(f"/api/rooms/{TV}/command", json={"command": "pause"})
        self.assertEqual(paused.status_code, 200, paused.text)
        self.assertEqual(paused.json()["status"], "paused")

        toggled = self.client.post(f"/api/rooms/{TV}/command", json={"command": "toggle"})
        self.assertEqual(toggled.status_code, 200, toggled.text)
        self.assertEqual(toggled.json()["status"], "playing")

        paused_again = self.client.post(f"/api/rooms/{TV}/command", json={"command": "toggle"})
        self.assertEqual(paused_again.status_code, 200, paused_again.text)
        self.assertEqual(paused_again.json()["status"], "paused")

        # Seek exact + seek-10 + seek+10 + seek_delta.
        sought = self.client.post(f"/api/rooms/{TV}/command", json={"command": "seek", "ms": 30_000})
        self.assertEqual(sought.status_code, 200, sought.text)
        self.assertEqual(sought.json()["position_ms"], 30_000)

        back10 = self.client.post(f"/api/rooms/{TV}/command", json={"command": "seek-10"})
        self.assertEqual(back10.status_code, 200, back10.text)
        self.assertEqual(back10.json()["position_ms"], 20_000)

        fwd10 = self.client.post(f"/api/rooms/{TV}/command", json={"command": "seek+10"})
        self.assertEqual(fwd10.status_code, 200, fwd10.text)
        self.assertEqual(fwd10.json()["position_ms"], 30_000)

        delta = self.client.post(f"/api/rooms/{TV}/command", json={"command": "seek_delta", "delta_ms": 15_000})
        self.assertEqual(delta.status_code, 200, delta.text)
        self.assertEqual(delta.json()["position_ms"], 45_000)

        bad_seek = self.client.post(f"/api/rooms/{TV}/command", json={"command": "seek", "ms": -5})
        self.assertEqual(bad_seek.status_code, 400)
        self.assertEqual(bad_seek.json()["code"], "invalid_argument")

        # D-pad navigation commands.
        for nav in ("up", "down", "left", "right", "ok", "back"):
            res = self.client.post(f"/api/rooms/{TV}/command", json={"command": nav})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["command"], nav)
            self.assertEqual(res.json()["event"]["type"], "navigation")

        # Subtitles toggle on -> off.
        subs_on = self.client.post(f"/api/rooms/{TV}/command", json={"command": "subtitles"})
        self.assertEqual(subs_on.status_code, 200, subs_on.text)
        self.assertTrue(subs_on.json()["subtitles_on"])
        subs_off = self.client.post(f"/api/rooms/{TV}/command", json={"command": "subtitles"})
        self.assertEqual(subs_off.status_code, 200, subs_off.text)
        self.assertFalse(subs_off.json()["subtitles_on"])

        # Volume down, up, mute, explicit volume.
        vd = self.client.post(f"/api/rooms/{TV}/command", json={"command": "volume_down"})
        self.assertEqual(vd.status_code, 200, vd.text)
        self.assertEqual(vd.json()["volume"], 90)
        vu = self.client.post(f"/api/rooms/{TV}/command", json={"command": "volume_up"})
        self.assertEqual(vu.status_code, 200, vu.text)
        self.assertEqual(vu.json()["volume"], 100)
        muted = self.client.post(f"/api/rooms/{TV}/command", json={"command": "mute"})
        self.assertEqual(muted.status_code, 200, muted.text)
        self.assertTrue(muted.json()["muted"])
        vol = self.client.post(f"/api/rooms/{TV}/command", json={"command": "volume", "level": 65})
        self.assertEqual(vol.status_code, 200, vol.text)
        self.assertEqual(vol.json()["volume"], 65)
        self.assertFalse(vol.json()["muted"])

        # Next on standalone movie -> clean 422 structured error.
        no_next = self.client.post(f"/api/rooms/{TV}/command", json={"command": "next"})
        self.assertEqual(no_next.status_code, 422)
        self.assertEqual(no_next.json()["code"], "no_next_item")

        # Guest joined without remote permission gets 403 remote_locked.
        code = self.client.get(f"/api/sessions/{session_id}/code").json()["code"]
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("guest-1"))
        joined = self.client.post(f"/api/rooms/{TV}/join", json={"code": code})
        self.assertEqual(joined.status_code, 200, joined.text)
        locked = self.client.post(f"/api/rooms/{TV}/command", json={"command": "pause"})
        self.assertEqual(locked.status_code, 403)
        self.assertEqual(locked.json()["code"], "remote_locked")

        # Episode session -> now_playing has episode info and `next` advances to ep-102.
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token("owner-1"))
        ep_session = self.client.post(
            "/api/sessions",
            json={"screen_id": TV, "rating_key": "ep-101", "position_ms": 10_000},
        )
        self.assertEqual(ep_session.status_code, 200, ep_session.text)
        ep_room = self.client.get("/api/rooms").json()["rooms"][0]
        self.assertEqual(ep_room["now_playing"]["title"], "Night Desk")
        self.assertEqual(ep_room["now_playing"]["subtitle"], "S01E01 · First Shift")
        self.assertEqual(ep_room["now_playing"]["poster_url"], "/api/library/art/show/6161?id_type=tmdb&kind=poster")

        advanced = self.client.post(f"/api/rooms/{TV}/command", json={"command": "next"})
        self.assertEqual(advanced.status_code, 200, advanced.text)
        self.assertEqual(advanced.json()["now_playing"]["rating_key"], "ep-102")
        self.assertEqual(advanced.json()["now_playing"]["subtitle"], "S01E02 · Late Call")

        # Stop ends the session cleanly.
        stopped = self.client.post(f"/api/rooms/{TV}/command", json={"command": "stop"})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertEqual(stopped.json()["status"], "idle")
        self.assertIsNone(stopped.json()["now_playing"])
