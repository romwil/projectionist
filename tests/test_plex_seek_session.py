"""Fresh Plex transcode id per seek; public session id stays put."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.playback import (
    PlaybackError,
    get_session,
    reset_playback_sessions,
    rewrite_plex_hls_playlist,
    seek_playback,
    session_public_payload,
    start_playback,
)
from tests.playback_helpers import _ensure_playback_secret


def _session_param(url: str) -> str:
    return (parse_qs(urlparse(url).query).get("session") or [""])[0]


class PlexSeekSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        _ensure_playback_secret()
        self.db = Database(Path(self._tmpdir.name) / "play.db")
        self.db.upsert_library_item(
            {
                "rating_key": "movie-1",
                "media_type": "movie",
                "title": "Heat",
                "content_rating": "R",
                "view_offset_ms": 10_000,
                "duration_ms": 10_200_000,
            }
        )
        reset_playback_sessions()
        self.settings = Settings(plex_url="http://plex.test:32400", plex_token="server-token")
        self.user = type("U", (), {"id": "owner", "is_youth": False})()

    def tearDown(self) -> None:
        reset_playback_sessions()
        self._tmpdir.cleanup()

    def test_seek_uses_fresh_plex_session_and_keeps_public_stream_url(self) -> None:
        calls: list[str] = []

        def fake_fetch(url, **_kwargs):
            calls.append(url)
            return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

        started = start_playback(
            self.db,
            self.settings,
            rating_key="movie-1",
            user=self.user,
            fetch=fake_fetch,
        )
        session = get_session(started["session_id"], user_id="owner")
        before_plex = session.plex_session_id or session.session_id
        before_stream = session_public_payload(session)["stream_url"]
        calls.clear()

        payload = seek_playback(session, 60_000, fetch=fake_fetch, db=self.db)

        stop_urls = [url for url in calls if "/transcode/universal/stop" in url]
        start_urls = [url for url in calls if "start.m3u8" in url]
        self.assertTrue(stop_urls)
        self.assertTrue(start_urls)
        self.assertEqual(_session_param(stop_urls[0]), before_plex)
        after_plex = _session_param(start_urls[0])
        self.assertTrue(after_plex)
        self.assertNotEqual(after_plex, before_plex)
        self.assertEqual(payload["stream_url"], before_stream)
        self.assertEqual(session_public_payload(session)["stream_url"], before_stream)

        playlist = rewrite_plex_hls_playlist(
            "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nsession/abc/base/index.m3u8\n",
            session_id=session.session_id,
            plex_base=session.plex_base,
            playlist_path="video/:/transcode/universal/start.m3u8",
        )
        self.assertIn(f"/api/library/playback/{session.session_id}/", playlist)

    def test_failed_seek_restore_starts_with_a_third_plex_id(self) -> None:
        def ok_fetch(url, **_kwargs):
            return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

        started = start_playback(
            self.db,
            self.settings,
            rating_key="movie-1",
            user=self.user,
            fetch=ok_fetch,
        )
        session = get_session(started["session_id"], user_id="owner")
        first_plex = session.plex_session_id or session.session_id
        calls: list[str] = []

        def failing_fetch(url, **_kwargs):
            calls.append(url)
            if "start.m3u8" in url and "offset=30&" in url:
                raise PlaybackError("transcode failed")
            return b"#EXTM3U\n", "application/vnd.apple.mpegurl", 200, url

        with self.assertRaises(PlaybackError):
            seek_playback(session, 30_000, fetch=failing_fetch, db=self.db)

        start_urls = [url for url in calls if "start.m3u8" in url]
        self.assertEqual(len(start_urls), 2)
        second_plex = _session_param(start_urls[0])
        third_plex = _session_param(start_urls[1])
        self.assertNotEqual(second_plex, first_plex)
        self.assertNotEqual(third_plex, first_plex)
        self.assertNotEqual(third_plex, second_plex)
        self.assertEqual(session.plex_session_id, third_plex)
