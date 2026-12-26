"""Tests for Item 11 Part 7: Scrubber thumbnails (trickplay).

Covers:
  - Roku/Plex BIF parser (valid BIF, timestamp multiplier 0 -> 1000 ms,
    custom multiplier, malformed magic, truncated header/index, bad version,
    missing sentinel, out-of-bounds / non-monotonic offsets)
  - Path containment / path traversal protection
  - FFmpeg sprite sheet command & generator + manifest + sheet serving
  - Watching/transcoding guard (media slot, engine sessions, Plex library
    sessions, Plex server active sessions, fail-safe error handling)
  - Scheduler job registration + toggle off + skip while watching
  - Playback thumbs HTTP routes for both Plex and Engine sessions + authz
  - Admin → Library knowledge trickplay coverage, disk size, and toggle API
"""

from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from projectionist.connectors.plex import PlexActiveSession
from projectionist.config_store import EngineSettings, Settings, load_merged_settings, save_settings
from projectionist.engine import media_slot
from projectionist.engine.routes import register_engine_routes
from projectionist.engine.session import (
    EngineSession,
    _LOCK as ENGINE_SESSIONS_LOCK,
    _SESSIONS as ENGINE_SESSIONS,
    reset_engine_sessions,
)
from projectionist.engine.trickplay import (
    BIF_MAGIC,
    BifParseError,
    SPRITE_COLS,
    SPRITE_INTERVAL_MS,
    SPRITE_ROWS,
    SPRITE_TILE_WIDTH,
    build_bif,
    drain_trickplay_queue,
    enqueue_trickplay_titles,
    generate_sprite_sheets,
    load_trickplay_manifest,
    parse_bif,
    public_thumbs_index,
    read_bif_frame,
    read_sprite_sheet,
    save_bif_cache,
    sprite_ffmpeg_command,
    title_trickplay_dir,
    trickplay_coverage_summary,
)
from projectionist.library.playback import (
    PlaybackError,
    PlaybackSession,
    _lock as LIB_SESSIONS_LOCK,
    _sessions as LIB_SESSIONS,
)
from projectionist.library.db import Database
from projectionist.scheduler.engine import IdleScheduler
from projectionist.scheduler.tasks import trickplay_thumbs as trickplay_task
from projectionist.web.auth import get_current_user_dep
from projectionist.web.knowledge_ops_routes import register_knowledge_ops_routes
from projectionist.watching import anyone_watching


def _minimal_jpeg(width: int = 240, height: int = 135) -> bytes:
    """Build a valid minimal JPEG header containing an SOF0 marker with dimensions."""
    sof0_payload = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
    sof0_segment = b"\xff\xc0" + struct.pack(">H", len(sof0_payload) + 2) + sof0_payload
    return b"\xff\xd8" + sof0_segment + b"\xff\xd9"


class _FakeUser:
    def __init__(self, user_id: str = "u-owner", role: str = "owner") -> None:
        self.id = user_id
        self.role = role
        self.display_name = "Owner"


class TestBifParser(unittest.TestCase):
    def test_valid_bif_default_multiplier_and_dimensions(self) -> None:
        frames = [_minimal_jpeg(320, 180), _minimal_jpeg(320, 180), _minimal_jpeg(320, 180)]
        raw = build_bif(frames, multiplier_ms=0)
        parsed = parse_bif(raw)

        self.assertEqual(parsed.version, 0)
        self.assertEqual(parsed.multiplier_ms, 1000)
        self.assertEqual(parsed.interval_ms, 1000)
        self.assertEqual(parsed.width, 320)
        self.assertEqual(parsed.height, 180)
        self.assertEqual(parsed.count, 3)
        for i, expected in enumerate(frames):
            offset, length = parsed.offsets[i]
            self.assertEqual(raw[offset : offset + length], expected)

    def test_custom_multiplier_and_timestamp_spacing(self) -> None:
        frames = [_minimal_jpeg(240, 135), _minimal_jpeg(240, 135)]
        raw = build_bif(frames, multiplier_ms=10000, timestamps=[0, 1])
        parsed = parse_bif(raw)

        self.assertEqual(parsed.multiplier_ms, 10000)
        self.assertEqual(parsed.interval_ms, 10000)
        self.assertEqual(parsed.timestamps_ms[0], 0)
        self.assertEqual(parsed.timestamps_ms[1], 10000)

    def test_malformed_magic_raises(self) -> None:
        raw = b"NOTABIF!" + b"\x00" * 100
        with self.assertRaises(BifParseError):
            parse_bif(raw)

    def test_truncated_header_raises(self) -> None:
        with self.assertRaises(BifParseError):
            parse_bif(BIF_MAGIC + b"\x00" * 10)

    def test_unsupported_version_raises(self) -> None:
        header = BIF_MAGIC + struct.pack("<III", 2, 1, 1000) + b"\x00" * 44
        with self.assertRaises(BifParseError):
            parse_bif(header + b"\x00" * 64)

    def test_truncated_index_raises(self) -> None:
        header = BIF_MAGIC + struct.pack("<III", 0, 5, 1000) + b"\x00" * 44
        with self.assertRaises(BifParseError):
            parse_bif(header + b"\x00" * 16)

    def test_bad_sentinel_raises(self) -> None:
        frame = _minimal_jpeg()
        header = BIF_MAGIC + struct.pack("<III", 0, 1, 1000) + b"\x00" * 44
        data_start = 64 + 16
        # Sentinel timestamp should be 0xFFFFFFFF; put 99 instead.
        index = struct.pack("<II", 0, data_start) + struct.pack("<II", 99, data_start + len(frame))
        with self.assertRaises(BifParseError):
            parse_bif(header + index + frame)

    def test_out_of_bounds_offset_raises(self) -> None:
        frame = _minimal_jpeg()
        header = BIF_MAGIC + struct.pack("<III", 0, 1, 1000) + b"\x00" * 44
        data_start = 64 + 16
        index = struct.pack("<II", 0, data_start) + struct.pack(
            "<II", 0xFFFFFFFF, data_start + len(frame) + 500
        )
        with self.assertRaises(BifParseError):
            parse_bif(header + index + frame)

    def test_non_monotonic_offsets_raise(self) -> None:
        f1 = _minimal_jpeg()
        f2 = _minimal_jpeg()
        header = BIF_MAGIC + struct.pack("<III", 0, 2, 1000) + b"\x00" * 44
        data_start = 64 + 24
        index = (
            struct.pack("<II", 0, data_start + 10)
            + struct.pack("<II", 1, data_start + 5)
            + struct.pack("<II", 0xFFFFFFFF, data_start + len(f1) + len(f2))
        )
        with self.assertRaises(BifParseError):
            parse_bif(header + index + f1 + f2)


class TestPathContainmentAndSprites(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_path_traversal_rejected(self) -> None:
        for bad in ("", "../secret", "../../etc/passwd", "a/b", "a\\b", "..", "."):
            with self.assertRaises((ValueError, PlaybackError), msg=f"expected rejection for {bad!r}"):
                title_trickplay_dir(self.data_dir, bad)

    def test_sprite_ffmpeg_command_flags(self) -> None:
        cmd = sprite_ffmpeg_command(Path("/media/sample.mkv"), self.data_dir / "sheet_%04d.jpg")
        joined = " ".join(cmd)
        self.assertIn(f"fps=1/{SPRITE_INTERVAL_MS // 1000}", joined)
        self.assertIn(f"scale={SPRITE_TILE_WIDTH}:-2:flags=fast_bilinear", joined)
        self.assertIn(f"tile={SPRITE_COLS}x{SPRITE_ROWS}", joined)
        self.assertIn("-q:v 6", joined)
        self.assertIn("-an", cmd)
        self.assertIn("-sn", cmd)
        self.assertIn("-dn", cmd)

    def test_generate_sprite_sheets_writes_manifest_and_serves_sheets(self) -> None:
        media_file = self.data_dir / "sample-film.mkv"
        media_file.write_bytes(b"placeholder")
        sheet_bytes = _minimal_jpeg(SPRITE_TILE_WIDTH * SPRITE_COLS, 135 * SPRITE_ROWS)

        def fake_run(cmd, **_kwargs):
            pattern = Path(cmd[-1])
            (pattern.parent / "sheet_0000.jpg").write_bytes(sheet_bytes)
            (pattern.parent / "sheet_0001.jpg").write_bytes(sheet_bytes)
            result = MagicMock()
            result.returncode = 0
            result.stderr = ""
            return result

        manifest = generate_sprite_sheets(
            media_file,
            self.data_dir,
            "rk-101",
            duration_ms=1_250_000,  # 125 frames -> 2 sheets
            runner=fake_run,
            ffmpeg="/usr/bin/ffmpeg",
        )

        self.assertIsNotNone(manifest)
        assert manifest is not None
        self.assertEqual(manifest["kind"], "sprite")
        self.assertEqual(manifest["mode"], "sprite")
        self.assertEqual(manifest["cols"], SPRITE_COLS)
        self.assertEqual(manifest["rows"], SPRITE_ROWS)
        self.assertEqual(manifest["sheet_count"], 2)
        self.assertEqual(manifest["count"], 125)
        self.assertEqual(manifest["width"], SPRITE_TILE_WIDTH)
        self.assertEqual(manifest["height"], 135)

        loaded = load_trickplay_manifest(self.data_dir, "rk-101")
        self.assertIsNotNone(loaded)
        self.assertEqual(read_sprite_sheet(self.data_dir, "rk-101", 0).read_bytes(), sheet_bytes)
        self.assertEqual(read_sprite_sheet(self.data_dir, "rk-101", 1).read_bytes(), sheet_bytes)
        self.assertIsNone(read_sprite_sheet(self.data_dir, "rk-101", 2))
        self.assertIsNone(read_sprite_sheet(self.data_dir, "rk-101", -1))

        pub = public_thumbs_index(manifest, "sess-abc")
        self.assertTrue(pub["available"])
        self.assertEqual(pub["mode"], "sprite")
        self.assertEqual(pub["sheet_url_template"], "/api/playback/sess-abc/thumbs/sheet/{s}.jpg")


class TestWatchingGuardAndScheduler(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "test.db")
        with ENGINE_SESSIONS_LOCK:
            ENGINE_SESSIONS.clear()
        with LIB_SESSIONS_LOCK:
            LIB_SESSIONS.clear()
        media_slot._PLAY.clear()

    def tearDown(self) -> None:
        with ENGINE_SESSIONS_LOCK:
            ENGINE_SESSIONS.clear()
        with LIB_SESSIONS_LOCK:
            LIB_SESSIONS.clear()
        media_slot._PLAY.clear()
        self._tmp.cleanup()

    def test_guard_blocks_when_media_slot_play_active(self) -> None:
        settings = Settings()
        self.assertFalse(anyone_watching(settings))
        media_slot._PLAY.set()
        try:
            self.assertTrue(anyone_watching(settings))
        finally:
            media_slot._PLAY.clear()

    def test_guard_blocks_when_engine_session_active(self) -> None:
        settings = Settings()
        session = EngineSession(
            session_id="eng-1",
            token="tok-1",
            rating_key="rk-1",
            user_id="u-1",
            plan="play",
            reason="",
            playable=True,
            title="Sample Film",
            duration_ms=600_000,
            view_offset_ms=0,
            profile_id="browser",
            media_type="movie",
            directory=self.data_dir / "work",
        )
        with ENGINE_SESSIONS_LOCK:
            ENGINE_SESSIONS["eng-1"] = session
        try:
            self.assertTrue(anyone_watching(settings))
        finally:
            reset_engine_sessions()

    def test_guard_blocks_when_library_session_active(self) -> None:
        settings = Settings()
        lib_session = PlaybackSession(
            session_id="lib-1",
            user_id="u-1",
            rating_key="rk-2",
            plex_base="http://example.invalid:32400",
            token="tok-placeholder",
            title="Sample Episode",
            media_type="episode",
            duration_ms=1_800_000,
        )
        with LIB_SESSIONS_LOCK:
            LIB_SESSIONS["lib-1"] = lib_session
        try:
            self.assertTrue(anyone_watching(settings))
        finally:
            with LIB_SESSIONS_LOCK:
                LIB_SESSIONS.pop("lib-1", None)

    def test_guard_blocks_when_plex_reports_active_viewer_or_error(self) -> None:
        settings = Settings(plex_url="http://example.invalid:32400", plex_token="tok-placeholder")
        with patch("projectionist.connectors.plex.PlexClient.active_sessions", return_value=[PlexActiveSession("1", "100001", "movie", state="playing")]):
            self.assertTrue(anyone_watching(settings))
        with patch("projectionist.connectors.plex.PlexClient.active_sessions", side_effect=RuntimeError("boom")):
            self.assertTrue(anyone_watching(settings))
        with patch("projectionist.connectors.plex.PlexClient.active_sessions", return_value=[]):
            self.assertFalse(anyone_watching(settings))

    def test_drain_skips_when_disabled_or_watching(self) -> None:
        enqueue_trickplay_titles(["rk-10"], data_dir=self.data_dir, reason="test")
        settings = Settings(engine=EngineSettings(trickplay_enabled=False))

        report_off = drain_trickplay_queue(
            db=self.db,
            settings=settings,
            data_dir=self.data_dir,
            locate=lambda _rk: None,
            should_stop=lambda: False,
        )
        self.assertEqual(report_off["status"], "disabled")
        self.assertEqual(report_off["processed"], 0)

        settings_on = Settings(engine=EngineSettings(trickplay_enabled=True))
        media_slot._PLAY.set()
        try:
            report_busy = drain_trickplay_queue(
                db=self.db,
                settings=settings_on,
                data_dir=self.data_dir,
                locate=lambda _rk: None,
                should_stop=lambda: False,
            )
        finally:
            media_slot._PLAY.clear()
        self.assertEqual(report_busy["status"], "deferred")
        self.assertEqual(report_busy["processed"], 0)

    def test_scheduler_task_registration_and_handler(self) -> None:
        scheduler = IdleScheduler(self.db, self.data_dir)
        trickplay_task.register(scheduler)
        self.assertIn("trickplay_thumbs", scheduler._definitions)

        settings_off = Settings(engine=EngineSettings(trickplay_enabled=False))
        save_settings(self.data_dir, settings_off)

        import asyncio

        result = asyncio.run(trickplay_task.run(self.db, settings_off, lambda: False))
        self.assertEqual(result["status"], "disabled")
        self.assertEqual(result["processed"], 0)


class TestTrickplayHttpRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.db = Database(self.data_dir / "test.db")
        self.settings = Settings(
            plex_url="http://example.invalid:32400",
            plex_token="tok-placeholder",
            engine=EngineSettings(trickplay_enabled=True),
        )
        save_settings(self.data_dir, self.settings)
        self.current_user = _FakeUser("u-owner", "owner")

        app = FastAPI()
        app.dependency_overrides[get_current_user_dep] = lambda: self.current_user
        register_engine_routes(
            app,
            settings_factory=lambda: load_merged_settings(self.data_dir),
            db_factory=lambda: self.db,
            data_dir=self.data_dir,
        )
        register_knowledge_ops_routes(
            app,
            db_factory=lambda: self.db,
            data_dir=self.data_dir,
            settings_factory=lambda: load_merged_settings(self.data_dir),
        )
        self.client = TestClient(app)

        with ENGINE_SESSIONS_LOCK:
            ENGINE_SESSIONS.clear()
        with LIB_SESSIONS_LOCK:
            LIB_SESSIONS.clear()

    def tearDown(self) -> None:
        with ENGINE_SESSIONS_LOCK:
            ENGINE_SESSIONS.clear()
        with LIB_SESSIONS_LOCK:
            LIB_SESSIONS.clear()
        self._tmp.cleanup()

    def test_plex_session_fetches_caches_and_serves_bif_frames(self) -> None:
        frame0 = _minimal_jpeg(240, 135)
        frame1 = _minimal_jpeg(240, 135)
        bif_bytes = build_bif([frame0, frame1], multiplier_ms=10000)

        lib_session = PlaybackSession(
            session_id="plexsess1234",
            user_id="u-owner",
            rating_key="rk-bif-1",
            plex_base="http://example.invalid:32400",
            token="tok-placeholder",
            title="Sample Movie",
            media_type="movie",
            duration_ms=120_000,
            part_id="777",
            plex_indexes="sd",
        )
        with LIB_SESSIONS_LOCK:
            LIB_SESSIONS["plexsess1234"] = lib_session

        with patch(
            "projectionist.connectors.plex.PlexClient.fetch_part_bif",
            return_value=bif_bytes,
        ) as mock_fetch:
            res = self.client.get("/api/playback/plexsess1234/thumbs")
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body["available"])
            self.assertEqual(body["kind"], "bif")
            self.assertEqual(body["mode"], "frames")
            self.assertEqual(body["count"], 2)
            self.assertEqual(body["interval_ms"], 10000)
            self.assertEqual(body["frame_url_template"], "/api/playback/plexsess1234/thumbs/{n}.jpg")
            self.assertEqual(mock_fetch.call_count, 1)

            # Second request serves from cache without re-hitting Plex.
            res2 = self.client.get("/api/playback/plexsess1234/thumbs/index.json")
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(mock_fetch.call_count, 1)

        img0 = self.client.get("/api/playback/plexsess1234/thumbs/0.jpg")
        self.assertEqual(img0.status_code, 200)
        self.assertEqual(img0.headers["content-type"], "image/jpeg")
        self.assertEqual(img0.content, frame0)

        img_oob = self.client.get("/api/playback/plexsess1234/thumbs/99.jpg")
        self.assertEqual(img_oob.status_code, 404)

        img_bad = self.client.get("/api/playback/plexsess1234/thumbs/-1.jpg")
        self.assertEqual(img_bad.status_code, 400)

        # Another household member cannot read someone else's Plex session thumbs.
        self.current_user = _FakeUser("u-other", "member")
        self.assertEqual(self.client.get("/api/playback/plexsess1234/thumbs").status_code, 403)
        self.assertEqual(self.client.get("/api/playback/plexsess1234/thumbs/0.jpg").status_code, 403)

    def test_engine_session_serves_cached_sprite_sheets_and_enforces_owner(self) -> None:
        media_file = self.data_dir / "movie.mkv"
        media_file.write_bytes(b"placeholder")
        sheet_bytes = _minimal_jpeg(2400, 1350)

        def fake_run(cmd, **_kwargs):
            pattern = Path(cmd[-1])
            (pattern.parent / "sheet_0000.jpg").write_bytes(sheet_bytes)
            r = MagicMock()
            r.returncode = 0
            r.stderr = ""
            return r

        generate_sprite_sheets(
            media_file,
            self.data_dir,
            "rk-eng-1",
            duration_ms=300_000,
            runner=fake_run,
            ffmpeg="/usr/bin/ffmpeg",
        )

        eng_session = EngineSession(
            session_id="engsess5678",
            token="tok-2",
            rating_key="rk-eng-1",
            user_id="u-owner",
            plan="play",
            reason="",
            playable=True,
            title="Sample Engine Film",
            duration_ms=300_000,
            view_offset_ms=0,
            profile_id="browser",
            media_type="movie",
            directory=self.data_dir / "work",
        )
        with ENGINE_SESSIONS_LOCK:
            ENGINE_SESSIONS["engsess5678"] = eng_session

        res = self.client.get("/api/playback/engsess5678/thumbs")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["available"])
        self.assertEqual(data["kind"], "sprite")
        self.assertEqual(data["cols"], 10)
        self.assertEqual(data["rows"], 10)

        sheet = self.client.get("/api/playback/engsess5678/thumbs/sheet/0.jpg")
        self.assertEqual(sheet.status_code, 200)
        self.assertEqual(sheet.content, sheet_bytes)

        bad_sheet = self.client.get("/api/playback/engsess5678/thumbs/sheet/-1.jpg")
        self.assertEqual(bad_sheet.status_code, 400)

        # Different user cannot inspect another user's session thumbs.
        self.current_user = _FakeUser("u-other", "member")
        denied = self.client.get("/api/playback/engsess5678/thumbs")
        self.assertIn(denied.status_code, (403, 404))
        denied_sheet = self.client.get("/api/playback/engsess5678/thumbs/sheet/0.jpg")
        self.assertIn(denied_sheet.status_code, (403, 404))

    def test_admin_knowledge_ops_trickplay_coverage_and_toggle(self) -> None:
        # Insert two placeholder library items and cache trickplay for one.
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO library_items (rating_key, media_type, title, year, updated_at) VALUES (?, ?, ?, ?, ?)",
                ("rk-1", "movie", "Sample Title One", 2020, 1700000000.0),
            )
            conn.execute(
                "INSERT INTO library_items (rating_key, media_type, title, year, updated_at) VALUES (?, ?, ?, ?, ?)",
                ("rk-2", "movie", "Sample Title Two", 2021, 1700000000.0),
            )
        save_bif_cache(self.data_dir, "rk-1", build_bif([_minimal_jpeg()], multiplier_ms=10000))

        summary_res = self.client.get("/api/admin/knowledge-ops/summary")
        self.assertEqual(summary_res.status_code, 200)
        tp = summary_res.json()["trickplay"]
        self.assertTrue(tp["enabled"])
        self.assertEqual(tp["total_titles"], 2)
        self.assertEqual(tp["covered_titles"], 1)
        self.assertEqual(tp["bif_count"], 1)
        self.assertGreater(tp["total_bytes"], 0)

        # Toggle off persists to settings.json
        put_res = self.client.put("/api/admin/knowledge-ops/trickplay", json={"enabled": False})
        self.assertEqual(put_res.status_code, 200)
        self.assertFalse(put_res.json()["enabled"])
        reloaded = load_merged_settings(self.data_dir)
        self.assertFalse(reloaded.engine.trickplay_enabled)

        # Non-owner cannot toggle when multi-user mode is enabled.
        self.current_user = _FakeUser("u-member", "member")
        multi_settings = Settings.from_mapping({"features": {"multi_user_enabled": True}})
        with patch("projectionist.web.auth._settings", return_value=multi_settings):
            denied = self.client.put("/api/admin/knowledge-ops/trickplay", json={"enabled": True})
        self.assertEqual(denied.status_code, 403)


if __name__ == "__main__":
    unittest.main()
