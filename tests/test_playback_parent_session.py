"""POST /api/library/playback/start accepts parent_session_id only for the caller's engine session."""

from __future__ import annotations

from unittest.mock import patch

from projectionist.playback_log.store import PlayEvent, record_play_events
from tests import test_play_events_routes as _base


class ParentSessionTests(_base.PlayEventsRouteTests):
    def start(self, **extra):
        captured = {}

        def fake_start(*_args, **kwargs):
            captured.update(kwargs)
            return {"session_id": "plex-new", "stream_url": "/x", "rating_key": "rk-1"}

        with patch("projectionist.web.playback_routes.start_playback", side_effect=fake_start):
            response = self.client.post(
                "/api/library/playback/start", json={"rating_key": "rk-1", **extra}
            )
        self.assertEqual(response.status_code, 200, response.text)
        return captured

    def log_engine_session(self, session_id: str, owner: str) -> None:
        record_play_events(
            self.db,
            [
                PlayEvent(
                    event_id=f"open-{session_id}", session_id=session_id, user_id=owner,
                    client="web", profile_id="", rating_key="rk-1", path="engine",
                    kind="open", at=1.0,
                )
            ],
        )

    def test_live_engine_session_of_the_caller_is_linked(self) -> None:
        self.put_engine_session("eng-mine", "member-a")
        self.assertEqual(self.start(parent_session_id="eng-mine")["parent_session_id"], "eng-mine")

    def test_stopped_engine_session_the_caller_played_is_linked(self) -> None:
        self.log_engine_session("eng-gone", "member-a")
        self.assertEqual(self.start(parent_session_id="eng-gone")["parent_session_id"], "eng-gone")

    def test_another_members_engine_session_is_ignored_silently(self) -> None:
        self.put_engine_session("eng-theirs", "member-b")
        self.assertIsNone(self.start(parent_session_id="eng-theirs")["parent_session_id"])
        self.log_engine_session("eng-theirs-old", "member-b")
        self.assertIsNone(self.start(parent_session_id="eng-theirs-old")["parent_session_id"])

    def test_unknown_or_missing_parent_is_ignored(self) -> None:
        self.assertIsNone(self.start(parent_session_id="nope")["parent_session_id"])
        self.assertIsNone(self.start()["parent_session_id"])
