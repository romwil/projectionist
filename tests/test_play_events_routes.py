"""POST /api/playback/events, server-side play events, and the capability."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.playback_log.events import emit_server_event
from projectionist.playback_log.store import PlayEvent, play_summary, record_play_events
from projectionist.web.auth import CurrentUser, get_current_user_dep
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache

_COUNTER = {"n": 0}


def event(**overrides):
    _COUNTER["n"] += 1
    body = {
        "event_id": f"evt-{_COUNTER['n']}",
        "session_id": "sess-web",
        "client": "appletv",
        "profile_id": "profile-a",
        "rating_key": "rk-1",
        "path": "engine",
        "kind": "first_frame",
        "at": 1_000.0,
        "value_ms": 800,
        "detail": {},
    }
    body.update(overrides)
    return body


def user(user_id: str) -> CurrentUser:
    return CurrentUser(id=user_id, display_name=user_id, role="member")


class PlayEventsRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = str(data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-play-events-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        (data_dir / "settings.json").write_text(
            json.dumps({"features": {"multi_user_enabled": False}, "llm_provider": "ollama"}),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app = app_mod.app
        self.client = TestClient(self.app)
        self.db = jobs.get_job_manager().db
        self.current = user("member-a")
        self.app.dependency_overrides[get_current_user_dep] = lambda: self.current

    def tearDown(self) -> None:
        from projectionist.engine.session import reset_engine_sessions
        from projectionist.library.playback import reset_playback_sessions

        self.app.dependency_overrides.clear()
        reset_engine_sessions()
        reset_playback_sessions()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def rows(self, where: str = "1=1"):
        self.db.later.flush(5)
        with self.db.connect() as conn:
            return conn.execute(f"SELECT * FROM play_events WHERE {where}").fetchall()

    def post(self, *events):
        return self.client.post("/api/playback/events", json={"events": list(events)})

    def put_engine_session(self, session_id: str, owner: str) -> None:
        from projectionist.engine import session as engine_session

        engine_session._SESSIONS[session_id] = engine_session.EngineSession(
            session_id=session_id,
            token="t",
            rating_key="rk-1",
            user_id=owner,
            plan="remux",
            reason="",
            playable=True,
            title="Film",
            duration_ms=1000,
            view_offset_ms=0,
            profile_id="profile-a",
        )

    def test_accepts_events_and_sets_user_from_caller(self) -> None:
        response = self.post(event(), event(kind="stall", value_ms=300))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"accepted": 2})
        self.assertEqual({r["user_id"] for r in self.rows()}, {"member-a"})

    def test_accepts_preroll_outcomes_including_live(self) -> None:
        asked = event(kind="preroll_asked", value_ms=None, detail={"context": "movie"})
        skipped = event(kind="preroll_skipped", value_ms=None, detail={"reason": "no_clip"})
        live = event(
            session_id="live-ch-1",
            path="live",
            kind="preroll_played",
            value_ms=None,
            detail={"context": "live"},
            client="web",
        )
        not_asked = event(kind="preroll_not_asked", value_ms=None, detail={"reason": "resumed"})
        response = self.post(asked, skipped, live, not_asked)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"accepted": 4})
        kinds = {row["kind"] for row in self.rows()}
        self.assertEqual(kinds, {"preroll_asked", "preroll_skipped", "preroll_played", "preroll_not_asked"})

    def test_duplicate_event_ids_are_not_counted(self) -> None:
        first = event()
        self.assertEqual(self.post(first).json(), {"accepted": 1})
        self.assertEqual(self.post(first).json(), {"accepted": 0})

    def test_member_cannot_post_events_for_another_members_session(self) -> None:
        self.put_engine_session("sess-engine-b", "member-b")
        response = self.post(event(session_id="sess-engine-b"))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.rows(), [])

    def test_member_cannot_post_events_for_another_members_plex_session(self) -> None:
        from projectionist.library.playback import PlaybackSession, _put_session

        _put_session(
            PlaybackSession(
                session_id="sess-plex-b",
                user_id="member-b",
                rating_key="rk-1",
                plex_base="http://plex.test",
                token="x",
            )
        )
        response = self.post(event(session_id="sess-plex-b", path="plex"))
        self.assertEqual(response.status_code, 403)

    def test_own_engine_session_is_accepted(self) -> None:
        self.put_engine_session("sess-engine-a", "member-a")
        self.assertEqual(self.post(event(session_id="sess-engine-a")).status_code, 200)

    def test_unknown_session_accepted_for_native_clients_only(self) -> None:
        self.assertEqual(self.post(event(session_id="gone", client="iphone")).status_code, 200)
        self.assertEqual(self.post(event(session_id="gone-web", client="web")).status_code, 403)

    def test_unknown_session_owned_by_another_member_in_history_is_403(self) -> None:
        record_play_events(
            self.db,
            [
                PlayEvent(
                    event_id="old-1",
                    session_id="sess-old",
                    user_id="member-b",
                    client="iphone",
                    profile_id="",
                    rating_key="rk-1",
                    path="engine",
                    kind="open",
                    at=1.0,
                )
            ],
        )
        self.assertEqual(self.post(event(session_id="sess-old", client="iphone")).status_code, 403)

    def test_late_web_stop_after_server_forgot_session_is_accepted_via_history(self) -> None:
        emit_server_event(self.db, "sess-ended", "member-a", "open", client="web", path="plex")
        self.assertTrue(self.db.later.flush(5))  # the open is saved in the background
        late = self.post(event(session_id="sess-ended", client="web", kind="stop", detail={"played_ms": 5}))
        self.assertEqual(late.status_code, 200, late.text)

    def test_more_than_50_events_is_413(self) -> None:
        response = self.post(*[event() for _ in range(51)])
        self.assertEqual(response.status_code, 413)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.post(*[event() for _ in range(50)]).status_code, 200)

    def test_clients_cannot_post_the_server_client(self) -> None:
        self.assertEqual(self.post(event(client="server")).status_code, 422)

    def test_future_at_is_stored_as_now_but_late_at_is_kept(self) -> None:
        import time

        before = time.time()
        self.post(event(event_id="future", at=before + 10_000), event(event_id="late", at=5.0))
        by_id = {r["event_id"]: r["at"] for r in self.rows()}
        self.assertEqual(by_id["late"], 5.0)
        self.assertGreaterEqual(by_id["future"], before)
        self.assertLess(by_id["future"], time.time() + 1)

    def test_unknown_kind_is_422(self) -> None:
        self.assertEqual(self.post(event(kind="explode")).status_code, 422)

    def test_unknown_client_and_path_are_422(self) -> None:
        self.assertEqual(self.post(event(client="toaster")).status_code, 422)
        self.assertEqual(self.post(event(path="carrier-pigeon")).status_code, 422)

    def test_negative_or_non_integer_value_ms_is_422(self) -> None:
        self.assertEqual(self.post(event(value_ms=-1)).status_code, 422)
        self.assertEqual(self.post(event(value_ms="soon")).status_code, 422)
        self.assertEqual(self.post(event(value_ms=None)).status_code, 200)

    def test_detail_must_be_flat_and_small(self) -> None:
        self.assertEqual(self.post(event(detail={"nested": {"a": 1}})).status_code, 422)
        self.assertEqual(self.post(event(detail={"list": [1]})).status_code, 422)
        self.assertEqual(self.post(event(detail={f"k{i}": i for i in range(33)})).status_code, 422)
        exactly_32 = {f"k{i}": i for i in range(29)} | {"flag": True, "s": "x", "f": 1.5}
        self.assertEqual(len(exactly_32), 32)
        self.assertEqual(self.post(event(detail=exactly_32)).status_code, 200)

    def test_at_must_be_a_number(self) -> None:
        self.assertEqual(self.post(event(at="yesterday")).status_code, 422)

    def test_user_id_in_body_is_ignored(self) -> None:
        response = self.post(event(user_id="member-b"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual({r["user_id"] for r in self.rows()}, {"member-a"})

    def test_declined_open_writes_no_fallback_event(self) -> None:
        response = self.client.post("/api/playback/sessions", json={"rating_key": "121986"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["plan"], "library")
        self.assertEqual(self.rows(), [])
        opted = self.client.post(
            "/api/playback/sessions", json={"rating_key": "121986", "engine_opt_in": True}
        )
        self.assertEqual(opted.status_code, 200, opted.text)
        self.assertEqual(self.rows("kind = 'fallback'"), [])

    def test_engine_fallback_records_reason(self) -> None:
        from unittest.mock import patch

        from projectionist.engine.routes import _emit_open_events
        from projectionist.engine.session import EngineSession

        session = EngineSession(
            session_id="sess-fb", token="t", rating_key="rk-1", user_id="member-a",
            plan="plex-fallback", reason="Webkit video is not playable on profile-a (no)", playable=False,
            title="Film", duration_ms=1, view_offset_ms=0, profile_id="profile-a",
        )
        with patch("projectionist.engine.routes._db", return_value=self.db):
            _emit_open_events(session, self.current)
        rows = self.rows("kind = 'fallback'")
        self.assertEqual(len(rows), 1)
        from projectionist.playback_log.events import FALLBACK_REASONS

        detail = json.loads(rows[0]["detail_json"])
        self.assertEqual(detail["reason"], "video_unsupported")
        self.assertIn(detail["reason"], FALLBACK_REASONS)
        self.assertIn("not playable", detail["message"])
        self.assertEqual(rows[0]["user_id"], "member-a")
        self.assertEqual(rows[0]["client"], "server")

    def test_emit_argument_errors_do_not_break_open_or_stop(self) -> None:
        from unittest.mock import patch

        from projectionist.engine.routes import _emit_open_events

        class Boom:
            def __str__(self) -> str:
                raise RuntimeError("cannot render")

        self.put_engine_session("sess-boom", "member-a")
        from projectionist.engine import session as engine_session

        engine_session._SESSIONS["sess-boom"].profile_id = Boom()
        _emit_open_events(engine_session._SESSIONS["sess-boom"], self.current)
        with patch("projectionist.engine.routes._db", side_effect=RuntimeError("db gone")):
            _emit_open_events(engine_session._SESSIONS["sess-boom"], self.current)
        stopped = self.client.post("/api/playback/sessions/sess-boom/stop", json={})
        self.assertEqual(stopped.status_code, 200, stopped.text)

    def test_features_lists_play_events(self) -> None:
        self.app.dependency_overrides.clear()
        body = self.client.get("/api/features").json()
        self.assertEqual(body["capabilities"]["play_events"], 1)


class EmitServerEventTests(unittest.TestCase):
    def setUp(self) -> None:
        from projectionist.library.db import Database

        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "p.db")

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def test_emit_writes_a_row_with_fresh_event_id(self) -> None:
        emit_server_event(self.db, "s1", "u1", "open", path="plex", rating_key="rk-1", reason="x")
        emit_server_event(self.db, "s1", "u1", "open", path="plex", rating_key="rk-1")
        self.assertTrue(self.db.later.flush(5))
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM play_events ORDER BY rowid").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["event_id"], rows[1]["event_id"])
        self.assertEqual(json.loads(rows[0]["detail_json"]), {"reason": "x"})
        self.assertEqual(rows[0]["client"], "server")

    def test_emit_never_raises(self) -> None:
        class Broken:
            def connect(self):
                raise RuntimeError("db down")

        emit_server_event(Broken(), "s1", "u1", "open")
        emit_server_event(None, "s1", "u1", "open")
        emit_server_event(self.db, "s1", "u1", "not-a-kind")  # swallowed or stored, never raised

    def test_summary_until_is_exclusive_and_since_inclusive(self) -> None:
        def ev(i, at):
            return PlayEvent(
                event_id=f"b{i}", session_id=f"s{i}", user_id="u", client="web", profile_id="",
                rating_key="rk", path="engine", kind="open", at=at,
            )

        record_play_events(self.db, [ev(1, 100.0), ev(2, 200.0), ev(3, 300.0)])
        summary = play_summary(self.db, 100.0, 300.0)
        self.assertEqual(summary.clients["web"].plays, 2)

    def _linked(self):
        def ev(i, sid, kind, path, at, detail=None, client="web"):
            return PlayEvent(
                event_id=f"l{i}", session_id=sid, user_id="u", client=client, profile_id="",
                rating_key="rk", path=path, kind=kind, at=at, detail=detail or {},
            )

        return [
            ev(1, "eng-1", "fallback", "plex", 10.0, {"reason": "x"}),
            ev(2, "plex-1", "open", "plex", 11.0, {"parent_session_id": "eng-1"}),
            ev(3, "eng-1", "stop", "engine", 20.0),
            ev(4, "plex-1", "stop", "plex", 21.0, {"parent_session_id": "eng-1", "played_ms": 1_800_000}),
            ev(5, "eng-1", "stop", "engine", 22.0, {"played_ms": 1_800_000}),
        ]

    def test_fallback_play_counts_once(self) -> None:
        record_play_events(self.db, self._linked())
        client = play_summary(self.db, 0.0, 100.0).clients["web"]
        self.assertEqual(client.plays, 1)
        self.assertEqual(client.plex_share, 1.0)

    def test_linked_sessions_played_time_not_doubled(self) -> None:
        record_play_events(self.db, self._linked())
        record_play_events(
            self.db,
            [
                PlayEvent(
                    event_id="st1", session_id="plex-1", user_id="u", client="web", profile_id="",
                    rating_key="rk", path="plex", kind="stall", at=30.0,
                )
            ],
        )
        client = play_summary(self.db, 0.0, 100.0).clients["web"]
        # 1 stall over 0.5 h (max of the two stops, not their 1 h sum) = 2.0/h
        self.assertEqual(client.stalls_per_hour, 2.0)

    def test_non_numeric_or_negative_played_ms_does_not_crash_summary(self) -> None:
        def stop(i, played):
            return PlayEvent(
                event_id=f"p{i}", session_id=f"s{i}", user_id="u", client="web", profile_id="",
                rating_key="rk", path="engine", kind="stop", at=10.0, detail={"played_ms": played},
            )

        record_play_events(self.db, [stop(1, "lots"), stop(2, -500), stop(3, 3_600_000)])
        summary = play_summary(self.db, 0.0, 100.0)
        self.assertIn("web", summary.clients)


class PlaybackReportRouteTests(unittest.TestCase):
    """GET /api/admin/playback/report: owner only, days clamped, titles by name."""

    def setUp(self) -> None:
        PlayEventsRouteTests.setUp(self)
        (Path(self._tmpdir.name) / "settings.json").write_text(
            json.dumps({"features": {"multi_user_enabled": True}, "llm_provider": "ollama"}),
            encoding="utf-8",
        )
        self.db.upsert_library_item(
            {
                "rating_key": "rk-fallback",
                "media_type": "movie",
                "title": "Sample Feature",
                "file_path": "/media/private/sample.mkv",
            }
        )
        self.app.dependency_overrides.clear()
        for uid, role in (("owner-a", "owner"), ("member-a", "member")):
            self.db.upsert_plex_user(
                user_id=uid, display_name=uid, email=None, plex_user_id=uid, role=role
            )
        self.login("owner-a")

    def login(self, user_id: str) -> None:
        from projectionist.web.session_tokens import SESSION_COOKIE_NAME, create_session_token

        self.client.cookies.clear()
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token(user_id))

    def tearDown(self) -> None:
        PlayEventsRouteTests.tearDown(self)

    def seed(self) -> None:
        import time

        now = time.time()
        events = [
            PlayEvent("r1", "s1", "owner-a", "appletv", "", "rk-fallback", "plex", "open", now - 60),
            PlayEvent("r2", "s1", "owner-a", "appletv", "", "rk-fallback", "plex", "first_frame", now - 59, 1800),
            PlayEvent(
                "r3", "s1", "owner-a", "appletv", "", "rk-fallback", "plex", "fallback", now - 58,
                detail={"reason": "no_audio"},
            ),
            PlayEvent("r4", "s2", "owner-a", "web", "", "rk-missing", "engine", "fallback", now - 50,
                      detail={"reason": "slow"}),
        ]
        record_play_events(self.db, events)

    def test_report_is_owner_only(self) -> None:
        self.login("member-a")
        self.assertEqual(self.client.get("/api/admin/playback/report").status_code, 403)

    def test_owner_gets_report_with_names_and_no_paths(self) -> None:
        self.seed()
        response = self.client.get("/api/admin/playback/report?days=7")
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["days"], 7)
        tv = body["clients"]["appletv"]
        self.assertEqual(tv["plays"], 1)
        self.assertEqual(tv["ttff_p50_ms"], 1800)
        self.assertEqual(tv["plex_share"], 1.0)
        titles = {t["rating_key"]: t for t in body["top_fallback_titles"]}
        self.assertEqual(titles["rk-fallback"]["title"], "Sample Feature")
        self.assertEqual(titles["rk-fallback"]["reason"], "no_audio")
        self.assertEqual(titles["rk-fallback"]["count"], 1)
        self.assertEqual(titles["rk-missing"]["title"], "rk-missing")
        self.assertNotIn("/media", response.text)
        self.assertNotIn("file_path", response.text)

    def test_days_is_clamped(self) -> None:
        self.assertEqual(self.client.get("/api/admin/playback/report?days=0").json()["days"], 1)
        self.assertEqual(self.client.get("/api/admin/playback/report?days=500").json()["days"], 90)
        self.assertEqual(self.client.get("/api/admin/playback/report").json()["days"], 7)

    def test_empty_report(self) -> None:
        body = self.client.get("/api/admin/playback/report").json()
        self.assertEqual(body["clients"], {})
        self.assertEqual(body["top_fallback_titles"], [])


if __name__ == "__main__":
    unittest.main()
