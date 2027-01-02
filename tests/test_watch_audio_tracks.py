"""Tests for Part 5: Audio track switching (Plex path + Engine path)."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from projectionist.connectors.plex import PlexClient
from projectionist.engine.probe import MediaStream, ProbeResult, parse_ffprobe
from projectionist.engine.profiles import named_profile
from projectionist.engine.remux import write_master
from projectionist.engine.session import (
    open_engine_session,
    reset_engine_sessions,
    resolve_session_file,
    select_engine_audio,
    stop_engine_session,
)
from projectionist.engine.source import MediaAsset
from projectionist.library.playback import (
    PlaybackError,
    PlaybackSession,
    _sessions,
    reset_playback_sessions,
    switch_playback_audio,
)
from tests.playback_helpers import _ensure_playback_secret


_MULTI_AUDIO_XML = """<?xml version="1.0" encoding="UTF-8"?>
<MediaContainer size="1">
  <Video ratingKey="rk-audio" title="Sample Feature" type="movie" duration="5400000" viewOffset="120000">
    <Media id="m1">
      <Part id="part-42" key="/library/parts/42/file.mkv">
        <Stream id="100" streamType="1" codec="h264" />
        <Stream id="201" streamType="2" codec="ac3" channels="6" audioChannelLayout="5.1(side)"
                language="English" languageCode="eng" displayTitle="English (AC3 5.1)"
                default="1" selected="1" />
        <Stream id="202" streamType="2" codec="aac" channels="2" audioChannelLayout="stereo"
                language="Japanese" languageCode="jpn" displayTitle="Japanese (AAC Stereo)" />
        <Stream id="203" streamType="2" codec="ac3" channels="2" audioChannelLayout="stereo"
                language="English" languageCode="eng" title="Director Commentary"
                displayTitle="Director Commentary (AC3 Stereo)" />
        <Stream id="301" streamType="3" codec="srt" language="English" languageCode="eng" />
      </Part>
    </Media>
  </Video>
</MediaContainer>
"""


class FakeProc:
    def __init__(self, *, exit_code=None) -> None:
        self._exit_code = exit_code
        self.terminated = False

    def poll(self):
        return self._exit_code

    def terminate(self) -> None:
        self.terminated = True
        self._exit_code = 0


class PlexAudioParsingTests(unittest.TestCase):
    def test_playback_media_info_parses_all_audio_streams_and_part_id(self) -> None:
        client = PlexClient("http://plex.test:32400", "server-token")
        root = ET.fromstring(_MULTI_AUDIO_XML)
        with mock.patch.object(client, "_request_xml", return_value=root):
            info = client.playback_media_info("rk-audio")

        self.assertEqual(info["part_id"], "part-42")
        tracks = info["audio_tracks"]
        self.assertEqual(len(tracks), 3)
        self.assertEqual(tracks[0]["id"], "201")
        self.assertEqual(tracks[0]["language"], "English")
        self.assertEqual(tracks[0]["language_code"], "eng")
        self.assertEqual(tracks[0]["channels"], 6)
        self.assertEqual(tracks[0]["channel_layout"], "5.1(side)")
        self.assertEqual(tracks[0]["codec"], "ac3")
        self.assertTrue(tracks[0]["default"])
        self.assertTrue(tracks[0]["selected"])

        self.assertEqual(tracks[1]["id"], "202")
        self.assertEqual(tracks[1]["language"], "Japanese")
        self.assertEqual(tracks[1]["channels"], 2)
        self.assertEqual(tracks[1]["channel_layout"], "stereo")
        self.assertFalse(tracks[1]["default"])

        self.assertEqual(tracks[2]["id"], "203")
        self.assertEqual(tracks[2]["title"], "Director Commentary")

    def test_set_part_audio_stream_sends_put_with_all_parts(self) -> None:
        client = PlexClient("http://plex.test:32400", "member-token")
        captured: dict[str, object] = {}

        def fake_empty(path: str, *, method: str = "GET") -> None:
            captured["path"] = path
            captured["method"] = method

        with mock.patch.object(client, "_request_empty", side_effect=fake_empty):
            client.set_part_audio_stream("part-42", "202")

        self.assertEqual(captured["method"], "PUT")
        self.assertEqual(captured["path"], "/library/parts/part-42?audioStreamID=202&allParts=1")


class PlexPlaybackAudioSwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_playback_sessions()
        _ensure_playback_secret()

    def tearDown(self) -> None:
        reset_playback_sessions()

    def _start_sample(self) -> PlaybackSession:
        session = PlaybackSession(
            session_id="sess-audio-1",
            user_id="member-1",
            rating_key="rk-audio",
            media_type="movie",
            title="Sample Feature",
            plex_base="http://plex.test:32400",
            token="member-tok",
            plex_session_id="plex-tx-initial",
            duration_ms=5400000,
            part_id="part-42",
            selected_audio_stream_id="201",
            audio_tracks=[
                {
                    "id": "201",
                    "language": "English",
                    "language_code": "eng",
                    "channels": 6,
                    "channel_layout": "5.1",
                    "codec": "ac3",
                    "title": "",
                    "default": True,
                    "selected": True,
                },
                {
                    "id": "202",
                    "language": "Japanese",
                    "language_code": "jpn",
                    "channels": 2,
                    "channel_layout": "stereo",
                    "codec": "aac",
                    "title": "",
                    "default": False,
                    "selected": False,
                },
            ],
        )
        _sessions[session.session_id] = session
        return session

    def test_switch_audio_updates_plex_restarts_transcode_and_preserves_subtitles(self) -> None:
        session = self._start_sample()
        session.subtitle_stream_id = "301"
        old_transcode = session.plex_session_id
        called_urls: list[str] = []
        put_calls: list[tuple[str, str, str, str]] = []

        def fake_fetch(url: str, headers: dict[str, str], timeout: int = 30):
            called_urls.append(url)
            if "/transcode/universal/start.m3u8" in url:
                return (
                    200,
                    "application/vnd.apple.mpegurl",
                    b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=4000000\nsession/new/base/index.m3u8\n",
                )
            return 200, "text/plain", b""

        def fake_put(sess: PlaybackSession, stream_id: str, **_kwargs) -> None:
            put_calls.append((sess.plex_base, sess.token, sess.part_id, stream_id))

        with mock.patch(
            "projectionist.library.playback.set_plex_part_audio_stream",
            side_effect=fake_put,
        ):
            payload = switch_playback_audio(session, "202", 42500, fetch=fake_fetch)

        self.assertEqual(put_calls, [("http://plex.test:32400", "member-tok", "part-42", "202")])
        self.assertEqual(payload["selected_audio_stream_id"], "202")
        self.assertEqual(payload["subtitle_stream_id"], "301")
        self.assertEqual(payload["view_offset_ms"], 42500)
        self.assertNotEqual(session.plex_session_id, old_transcode)
        self.assertTrue(
            any(f"/transcode/universal/stop?session={old_transcode}" in u for u in called_urls)
        )
        start_urls = [u for u in called_urls if "/transcode/universal/start.m3u8" in u]
        self.assertEqual(len(start_urls), 1)
        self.assertIn("offset=42", start_urls[0])
        self.assertIn("subtitleStreamID=301", start_urls[0])
        selected_ids = [t["id"] for t in payload["audio_tracks"] if t["selected"]]
        self.assertEqual(selected_ids, ["202"])

    def test_switch_audio_failure_preserves_active_session(self) -> None:
        session = self._start_sample()
        original_transcode = session.plex_session_id
        called_urls: list[str] = []

        def fake_fetch(url: str, headers: dict[str, str], timeout: int = 30):
            called_urls.append(url)
            return 200, "text/plain", b""

        with mock.patch(
            "projectionist.library.playback.set_plex_part_audio_stream",
            side_effect=PlaybackError("Plex did not accept the audio track change.", status_code=502),
        ):
            with self.assertRaises(PlaybackError) as ctx:
                switch_playback_audio(session, "202", 30000, fetch=fake_fetch)

        self.assertEqual(ctx.exception.status_code, 502)
        self.assertEqual(session.selected_audio_stream_id, "201")
        self.assertEqual(session.plex_session_id, original_transcode)
        self.assertEqual(called_urls, [])

    def test_switch_audio_restores_previous_track_if_transcode_restart_fails(self) -> None:
        session = self._start_sample()
        put_calls: list[str] = []

        def fake_put(_sess: PlaybackSession, stream_id: str, **_kwargs) -> None:
            put_calls.append(stream_id)

        calls = {"start": 0}

        def fake_fetch(url: str, headers: dict[str, str], timeout: int = 30):
            if "/transcode/universal/start.m3u8" in url:
                calls["start"] += 1
                if calls["start"] == 1:
                    raise PlaybackError("Plex transcode failed", status_code=502)
                return 200, "application/vnd.apple.mpegurl", b"#EXTM3U\n"
            return 200, "text/plain", b""

        with mock.patch(
            "projectionist.library.playback.set_plex_part_audio_stream",
            side_effect=fake_put,
        ):
            with self.assertRaises(PlaybackError):
                switch_playback_audio(session, "202", 60000, fetch=fake_fetch)

        self.assertEqual(put_calls, ["202", "201"])
        self.assertEqual(session.selected_audio_stream_id, "201")


class EngineAudioTrackTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_engine_sessions()

    def tearDown(self) -> None:
        reset_engine_sessions()

    def test_parse_ffprobe_extracts_title_and_default_disposition(self) -> None:
        raw = {
            "format": {"format_name": "matroska", "duration": "600.0", "size": "1000000"},
            "streams": [
                {
                    "index": 0,
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                },
                {
                    "index": 1,
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "channels": 6,
                    "channel_layout": "5.1",
                    "tags": {"language": "eng", "title": "English 5.1"},
                    "disposition": {"default": 1},
                },
                {
                    "index": 2,
                    "codec_type": "audio",
                    "codec_name": "truehd",
                    "channels": 8,
                    "channel_layout": "7.1",
                    "tags": {"language": "eng", "title": "Director Commentary"},
                    "disposition": {"default": 0},
                },
            ],
        }
        probe = parse_ffprobe(raw)
        audio = [s for s in probe.streams if s.codec_type == "audio"]
        self.assertEqual(len(audio), 2)
        self.assertEqual(audio[0].title, "English 5.1")
        self.assertTrue(audio[0].default)
        self.assertEqual(audio[1].title, "Director Commentary")
        self.assertFalse(audio[1].default)

    def test_multi_audio_master_playlist_and_on_demand_transcode_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            media_file = root / "feature.mkv"
            media_file.write_bytes(b"fake-media")
            probe = ProbeResult(
                container="matroska",
                format_name="matroska",
                duration_s=1200.0,
                bitrate=6_000_000,
                size=10_000_000,
                streams=[
                    MediaStream(codec_type="video", codec="h264", index=0, width=1920, height=1080),
                    MediaStream(
                        codec_type="audio",
                        codec="aac",
                        index=1,
                        language="eng",
                        channels=2,
                        title="Main",
                        default=True,
                    ),
                    MediaStream(
                        codec_type="audio",
                        codec="truehd",
                        index=2,
                        language="jpn",
                        channels=6,
                        title="",
                        default=False,
                    ),
                ],
            )
            asset = MediaAsset(
                rating_key="rk-eng-multi",
                source_path="/media/feature.mkv",
                local_path=str(media_file),
                readable=True,
                probe=probe,
            )
            profile = named_profile("chrome")
            assert profile is not None
            spawned_cmds: list[list[str]] = []
            procs: list[FakeProc] = []

            def fake_runner(cmd, **kwargs):
                spawned_cmds.append(list(cmd))
                proc = FakeProc()
                procs.append(proc)
                cwd = Path(kwargs.get("cwd") or ".")
                out_path = cwd / cmd[-1]
                out_path.parent.mkdir(parents=True, exist_ok=True)
                if out_path.parent.name != "2":
                    out_path.write_text("#EXTM3U\n#EXT-X-VERSION:7\n", encoding="utf-8")
                return proc

            session = open_engine_session(
                asset,
                profile,
                data_dir=root,
                user_id="member-1",
                title="Sample Feature",
                duration_ms=1_200_000,
                view_offset_ms=0,
                runner=fake_runner,
                ffmpeg="/usr/bin/ffmpeg",
            )
            self.assertTrue(session.playable)
            assert session.directory is not None
            master = (session.directory / "master.m3u8").read_text(encoding="utf-8")
            self.assertIn('#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio"', master)
            self.assertIn('URI="audio/1/stream.m3u8"', master)
            self.assertIn('URI="audio/2/stream.m3u8"', master)
            self.assertIn('AUDIO="audio"', master)

            pub = session.public()
            self.assertEqual(len(pub["audio_tracks"]), 2)
            self.assertEqual(pub["selected_audio_stream_id"], "1")
            track1, track2 = pub["audio_tracks"]
            self.assertEqual(track1["status"], "ready")
            self.assertFalse(track1["needs_transcode"])
            self.assertEqual(track2["status"], "idle")
            self.assertTrue(track2["needs_transcode"])

            updated = select_engine_audio(session, "2")
            self.assertEqual(updated["selected_audio_stream_id"], "2")
            self.assertEqual(updated["audio_tracks"][1]["status"], "preparing")
            self.assertFalse(updated["audio_tracks"][1]["ready"])
            cmd_count_after_first = len(spawned_cmds)
            select_engine_audio(session, "2")
            self.assertEqual(len(spawned_cmds), cmd_count_after_first)
            self.assertIn("aac", spawned_cmds[-1])
            self.assertIn("0:a:1", spawned_cmds[-1])

            (session.directory / "audio" / "2" / "stream.m3u8").write_text(
                "#EXTM3U\n", encoding="utf-8"
            )
            ready_pub = session.public()
            self.assertEqual(ready_pub["audio_tracks"][1]["status"], "ready")
            self.assertTrue(ready_pub["audio_tracks"][1]["ready"])
            resolved = resolve_session_file(session, "audio/2/stream.m3u8", wait_s=0)
            self.assertTrue(resolved.is_file())

            stop_engine_session(session)
            self.assertEqual(len(procs), 3)
            self.assertTrue(all(p.terminated for p in procs[1:]))
            self.assertEqual(session.audio_processes, {})

    def test_single_audio_master_omits_audio_group_for_backward_compat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            master = write_master(Path(tmp), probe=None, file_size=0, duration_ms=0)
            text = master.read_text(encoding="utf-8")
            self.assertNotIn("EXT-X-MEDIA:TYPE=AUDIO", text)
            self.assertNotIn('AUDIO="audio"', text)


class AudioRouteIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._old_env = {k: os.environ.get(k) for k in ("DATA_DIR", "PROJECTIONIST_SKIP_DOTENV")}
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        Path(self._tmp.name, "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.test:32400",
                    "plex_token": "server-token",
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        db = jobs.get_job_manager().db
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO library_items
                (rating_key, media_type, title, year, duration_ms, view_offset_ms, updated_at)
                VALUES ('rk-1', 'movie', 'Sample Movie', 2024, 3600000, 0, 1700000000)
                """
            )
        reset_playback_sessions()
        reset_engine_sessions()

    def tearDown(self) -> None:
        reset_playback_sessions()
        reset_engine_sessions()
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def test_library_audio_route_switches_and_rejects_unknown_track(self) -> None:
        media_info = {
            "video": {"codec": "h264", "width": 1920, "height": 1080},
            "part_id": "part-7",
            "audio_tracks": [
                {
                    "id": "10",
                    "language": "English",
                    "language_code": "eng",
                    "channels": 6,
                    "channel_layout": "5.1",
                    "codec": "ac3",
                    "title": "",
                    "default": True,
                    "selected": True,
                },
                {
                    "id": "11",
                    "language": "Spanish",
                    "language_code": "spa",
                    "channels": 2,
                    "channel_layout": "stereo",
                    "codec": "aac",
                    "title": "",
                    "default": False,
                    "selected": False,
                },
            ],
        }
        with (
            mock.patch(
                "projectionist.library.playback.read_playback_media_info",
                return_value=media_info,
            ),
            mock.patch(
                "projectionist.library.playback.set_plex_part_audio_stream",
            ) as mock_put,
            mock.patch(
                "projectionist.library.playback.fetch_plex_bytes",
                return_value=(200, "application/vnd.apple.mpegurl", b"#EXTM3U\n"),
            ),
        ):
            started = self.client.post("/api/library/playback/start", json={"rating_key": "rk-1"})
            self.assertEqual(started.status_code, 200, started.text)
            body = started.json()
            self.assertEqual(len(body["audio_tracks"]), 2)
            self.assertEqual(body["selected_audio_stream_id"], "10")

            switched = self.client.post(
                f"/api/library/playback/{body['session_id']}/audio",
                json={"audio_stream_id": "11", "offset_ms": 15000},
            )
            self.assertEqual(switched.status_code, 200, switched.text)
            self.assertEqual(switched.json()["selected_audio_stream_id"], "11")
            mock_put.assert_called_once()

            bad = self.client.post(
                f"/api/library/playback/{body['session_id']}/audio",
                json={"audio_stream_id": "999", "offset_ms": 15000},
            )
            self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
