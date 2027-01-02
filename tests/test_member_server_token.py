"""A member plays through Plex with the token Plex gives them for this server."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from projectionist.config_store import Settings
from projectionist.connectors import plex_account
from projectionist.library import watch_state
from projectionist.library.db import Database
from projectionist.library.feeds import member_plex_client
from projectionist.library.playback import PlaybackError, reset_playback_sessions, start_playback
from tests.playback_helpers import _ensure_playback_secret

MACHINE = "machine-1"
WS = "projectionist.library.watch_state"


class MemberServerTokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        _ensure_playback_secret()
        self.db = Database(Path(self.tmp.name) / "t.db")
        with self.db.connect() as conn:
            for uid, role in (("m1", "member"), ("o1", "owner")):
                conn.execute(
                    "INSERT INTO users (id, display_name, role, created_at) VALUES (?, ?, ?, 0)", (uid, uid, role)
                )
        self.settings = Settings(plex_url="http://plex.test:32400", plex_token="server-token")
        watch_state._SERVER_TOKENS.clear()
        self.addCleanup(watch_state._SERVER_TOKENS.clear)
        # An open play makes background tasks in later tests wait.
        self.addCleanup(reset_playback_sessions)
        self.clock = 1000.0
        self.answers = ["member-server-token"]
        self.asked = []

        def fetch(token, machine_id, **_):
            self.asked.append((token, machine_id))
            answer = self.answers[min(len(self.asked), len(self.answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer

        self.account = {"token": "account-token", "source": "plex_token_enc"}
        for target, value in (
            ("fetch_plex_server_token", fetch),
            ("cached_machine_identifier", lambda *a, **k: MACHINE),
            ("resolve_account_token", lambda _db, _s, user_id: {**self.account, "user_id": user_id}),
            ("time", SimpleNamespace(monotonic=lambda: self.clock, time=lambda: self.clock)),
        ):
            patcher = patch(f"{WS}.{target}", value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def token(self, user_id="m1"):
        return watch_state.resolve_plex_watch_token(self.db, self.settings, user_id=user_id)["token"]

    def test_a_member_gets_the_server_token_and_plex_is_asked_once(self) -> None:
        self.assertEqual([self.token(), self.token()], ["member-server-token"] * 2)
        self.assertEqual(self.asked, [("account-token", MACHINE)])

    def test_the_last_answer_is_kept_while_plex_tv_is_out_of_reach(self) -> None:
        self.answers = ["member-server-token", RuntimeError("down"), "newer"]
        self.token()
        self.clock += watch_state._SERVER_TOKEN_TTL_S + 1
        self.assertEqual(self.token(), "member-server-token")
        self.clock += watch_state._SERVER_TOKEN_RETRY_S + 1
        self.assertEqual(self.token(), "newer")

    def test_a_sign_in_plex_rejects_loses_the_kept_token(self) -> None:
        for status, expected in ((401, None), (403, None), (500, "member-server-token")):
            with self.subTest(status=status):
                watch_state._SERVER_TOKENS.clear()
                self.asked.clear()
                error = RuntimeError(f"HTTP {status}")
                error.__cause__ = HTTPError("https://plex.tv", status, "", None, None)  # type: ignore[arg-type]
                self.answers = ["member-server-token", error]
                self.token()
                self.clock += watch_state._SERVER_TOKEN_TTL_S + 1
                self.assertEqual(self.token(), expected)

    def test_a_failed_lookup_keeps_a_token_another_request_just_got(self) -> None:
        def slow_failure(_token, _machine_id, **_):
            with patch(f"{WS}.fetch_plex_server_token", lambda *a, **k: "member-server-token"):
                self.token()
            raise RuntimeError("down")

        with patch(f"{WS}.fetch_plex_server_token", slow_failure):
            self.assertEqual(self.token(), "member-server-token")
        self.assertEqual(self.token(), "member-server-token")
        self.assertEqual(self.asked, [])

    def test_a_member_without_a_server_token_never_borrows_one(self) -> None:
        for answer in ("", RuntimeError("down")):
            with self.subTest(answer=answer):
                watch_state._SERVER_TOKENS.clear()
                self.answers = [answer]
                self.assertIsNone(self.token())
                self.assertIsNone(member_plex_client(self.db, self.settings, "m1"))

    def test_the_owner_keeps_playing_when_plex_tv_is_out_of_reach(self) -> None:
        self.answers = [RuntimeError("down")]
        self.assertEqual(self.token("o1"), "account-token")

    def test_someone_who_signs_in_another_way_still_uses_the_server(self) -> None:
        self.account = {"token": None, "source": None}
        self.assertEqual(self.token(), "server-token")
        self.assertEqual(self.asked, [])

    def test_the_members_shelf_is_read_with_the_server_token(self) -> None:
        self.assertEqual(member_plex_client(self.db, self.settings, "m1").token, "member-server-token")

    def test_a_play_starts_with_the_server_token(self) -> None:
        self.db.upsert_library_item(
            {"rating_key": "501", "tmdb_id": 1, "media_type": "movie", "title": "Example Film", "year": 2000}
        )
        used = []

        def plex(url, *, headers=None, **_):
            used.append((headers or {}).get("X-Plex-Token"))
            return b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nsession/x/base/index.m3u8\n", "application/x-mpegURL", 200, url

        user = SimpleNamespace(id="m1", role="member", is_youth=False)
        start_playback(self.db, self.settings, rating_key="501", user=user, offset_ms=0, fetch=plex)
        self.assertTrue(used)
        self.assertEqual(set(used), {"member-server-token"})

        watch_state._SERVER_TOKENS.clear()
        self.answers = [""]
        with self.assertRaises(PlaybackError) as caught:
            start_playback(self.db, self.settings, rating_key="501", user=user, offset_ms=0, fetch=plex)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIn("confirm your access", caught.exception.message)


class FetchServerTokenTests(unittest.TestCase):
    def test_the_household_server_is_picked_from_the_list(self) -> None:
        listed = [
            {"clientIdentifier": "other", "accessToken": "no"},
            {"clientIdentifier": MACHINE, "accessToken": "yes"},
        ]
        with (
            patch.object(plex_account, "request_json", return_value=listed) as asked,
            patch.object(plex_account, "get_or_create_client_id", return_value="client"),
        ):
            self.assertEqual(plex_account.fetch_plex_server_token(" t ", MACHINE), "yes")
            self.assertEqual(plex_account.fetch_plex_server_token("t", "gone"), "")
        self.assertEqual(asked.call_args.kwargs["headers"]["X-Plex-Token"], "t")


if __name__ == "__main__":
    unittest.main()
