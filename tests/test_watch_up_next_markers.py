"""Tests for Watch Item 11 Part 3: enriched next_episode, Plex markers, DB cache, episode thumb art."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.connectors.plex import (
    PlexClient,
    empty_markers,
    parse_markers_json,
    parse_plex_markers,
    serialize_markers_json,
)
from projectionist.engine.probe import MediaStream, ProbeResult
from projectionist.engine.profiles import CHROME
from projectionist.engine.session import open_engine_session
from projectionist.engine.source import MediaAsset
from projectionist.library.cached_art import ArtNotFound, load_cached_art, resolve_art_row
from projectionist.library.db import Database
from projectionist.library.db.migrations import (
    CURRENT_SCHEMA_VERSION,
    _library_episodes_markers_and_thumb,
)
from projectionist.library.episodes import get_episode_detail
from projectionist.library.playback import (
    first_sentence_summary,
    reset_playback_sessions,
    resolve_episode_markers,
    resolve_playable_item,
    start_playback,
)
from tests.playback_helpers import _ensure_playback_secret


def _seed_show_with_episodes(db: Database) -> int:
    with db.connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO library_items (
                media_type, title, year, rating_key, content_rating, poster_url, updated_at
            ) VALUES (
                'show', 'Signal Archive', 2024, 'show-100', 'TV-14',
                '/library/metadata/show-100/thumb', '2026-12-05T00:00:00Z'
            )
            """
        )
        show_id = int(cur.lastrowid)
    db.upsert_library_episodes(
        [
            {
                "show_item_id": show_id,
                "rating_key": "ep-201",
                "season_number": 2,
                "episode_number": 5,
                "title": "Cold Open",
                "summary": "First episode summary. Second sentence ignored.",
                "duration_ms": 2_700_000,
                "runtime_minutes": 45,
                "thumb_url": "/library/metadata/ep-201/thumb/111",
                "markers_json": serialize_markers_json(
                    {
                        "intro": {"start_ms": 15_000, "end_ms": 75_000},
                        "credits": {"start_ms": 2_520_000, "end_ms": 2_690_000},
                    }
                ),
            },
            {
                "show_item_id": show_id,
                "rating_key": "ep-202",
                "season_number": 2,
                "episode_number": 6,
                "title": "Afterglow",
                "summary": (
                    "Dr. Rivera decodes the station log before midnight. "
                    "Meanwhile the crew prepares to leave orbit in a hurry."
                ),
                "duration_ms": 2_520_000,
                "runtime_minutes": 42,
                "thumb_url": "/library/metadata/ep-202/thumb/222",
                "markers_json": "",
            },
        ],
    )
    return show_id


class WatchMarkersAndNextEpisodeTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_playback_sessions()
        self._tmp = tempfile.TemporaryDirectory()
        _ensure_playback_secret()
        self.db_path = Path(self._tmp.name) / "test.db"
        self.db = Database(self.db_path)

    def tearDown(self) -> None:
        reset_playback_sessions()
        self._tmp.cleanup()

    def test_first_sentence_summary_respects_sentences_and_140_limit(self) -> None:
        self.assertEqual(first_sentence_summary(""), "")
        self.assertEqual(
            first_sentence_summary("First sentence. Second sentence."),
            "First sentence.",
        )
        self.assertEqual(
            first_sentence_summary("Dr. Rivera decodes the log. Second sentence."),
            "Dr. Rivera decodes the log.",
        )
        self.assertEqual(
            first_sentence_summary("What happens next? Find out later."),
            "What happens next?",
        )
        long_sentence = " ".join(["archive"] * 30) + "."
        trimmed = first_sentence_summary(long_sentence)
        self.assertLessEqual(len(trimmed), 140)
        self.assertTrue(trimmed.endswith("…"))

    def test_parse_plex_markers_handles_json_and_xml_and_roundtrips(self) -> None:
        xml_meta = """<?xml version="1.0" encoding="UTF-8"?>
        <MediaContainer>
          <Video ratingKey="ep-1" title="Signal" thumb="/library/metadata/ep-1/thumb/9">
            <Media><Part><Stream streamType="1" codec="h264" /></Part></Media>
            <Marker type="intro" startTimeOffset="12000" endTimeOffset="68000" />
            <Marker type="credits" startTimeOffset="2400000" endTimeOffset="2460000" final="0" />
            <Marker type="credits" startTimeOffset="2500000" endTimeOffset="2610000" final="1" />
          </Video>
        </MediaContainer>
        """
        calls: list[str] = []

        def fake_request_xml(path: str):
            calls.append(path)
            return ET.fromstring(xml_meta)

        client = PlexClient("http://plex.local:32400", "secret-token")
        with patch.object(client, "_request_xml", side_effect=fake_request_xml):
            meta = client.playback_metadata("ep-1")

        self.assertEqual(calls[0], "/library/metadata/ep-1?includeMarkers=1")
        self.assertEqual(meta["thumb"], "/library/metadata/ep-1/thumb/9")
        self.assertEqual(
            meta["markers"],
            {
                "intro": {"start_ms": 12000, "end_ms": 68000},
                "credits": {"start_ms": 2500000, "end_ms": 2610000},
            },
        )
        encoded = serialize_markers_json(meta["markers"])
        self.assertEqual(parse_markers_json(encoded), meta["markers"])

        json_markers = parse_plex_markers(
            [
                {"type": "intro", "startTimeOffset": 5000, "endTimeOffset": 45000},
                {"type": "credits", "startTimeOffset": 1800000, "endTimeOffset": 1860000},
                {"type": "intro", "startTimeOffset": 90000, "endTimeOffset": 80000},
            ]
        )
        self.assertEqual(
            json_markers,
            {
                "intro": {"start_ms": 5000, "end_ms": 45000},
                "credits": {"start_ms": 1800000, "end_ms": 1860000},
            },
        )
        self.assertEqual(parse_plex_markers([]), empty_markers())

    def test_show_all_episodes_requests_include_markers_and_parses_thumb_and_markers(self) -> None:
        xml_leaves = """<?xml version="1.0" encoding="UTF-8"?>
        <MediaContainer>
          <Video ratingKey="ep-7" title="Signal" parentIndex="1" index="2"
                 thumb="/library/metadata/ep-7/thumb/55" duration="2400000" summary="Short plot.">
            <Marker type="intro" startTimeOffset="10000" endTimeOffset="50000" />
            <Marker type="credits" startTimeOffset="2280000" endTimeOffset="2400000" />
          </Video>
        </MediaContainer>
        """
        seen: list[str] = []

        def fake_request_xml(path: str):
            seen.append(path)
            return ET.fromstring(xml_leaves)

        client = PlexClient("http://plex.local:32400", "secret-token")
        with patch.object(client, "_request_xml", side_effect=fake_request_xml):
            episodes = client.show_all_episodes("show-7")

        self.assertIn("includeMarkers=1", seen[0])
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0].thumb, "/library/metadata/ep-7/thumb/55")
        self.assertEqual(
            episodes[0].markers,
            {
                "intro": {"start_ms": 10000, "end_ms": 50000},
                "credits": {"start_ms": 2280000, "end_ms": 2400000},
            },
        )

    def test_migration_83_adds_thumb_and_markers_columns_and_preserves_existing_values(self) -> None:
        self.assertGreaterEqual(CURRENT_SCHEMA_VERSION, 83)
        with self.db.connect() as conn:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(library_episodes)").fetchall()}
        self.assertIn("thumb_url", cols)
        self.assertIn("markers_json", cols)

        # Simulate pre-83 table without thumb_url / markers_json and upgrade via migration 83.
        legacy_path = Path(self._tmp.name) / "legacy.db"
        conn = sqlite3.connect(legacy_path)
        conn.row_factory = sqlite3.Row
        conn.execute(
            "CREATE TABLE library_episodes (id INTEGER PRIMARY KEY, show_item_id INTEGER, rating_key TEXT UNIQUE)"
        )
        conn.commit()
        _library_episodes_markers_and_thumb(self.db, conn)
        upgraded_cols = {row[1] for row in conn.execute("PRAGMA table_info(library_episodes)").fetchall()}
        # Re-running migration 83 is idempotent.
        _library_episodes_markers_and_thumb(self.db, conn)
        conn.close()
        self.assertIn("thumb_url", upgraded_cols)
        self.assertIn("markers_json", upgraded_cols)

        # Non-destructive upsert keeps cached markers_json & thumb_url when later sync omits them.
        show_id = _seed_show_with_episodes(self.db)
        self.db.upsert_library_episodes(
            [
                {
                    "show_item_id": show_id,
                    "rating_key": "ep-201",
                    "season_number": 2,
                    "episode_number": 5,
                    "title": "Cold Open",
                    "summary": "Updated summary.",
                    "duration_ms": 2_700_000,
                    "thumb_url": "",
                    "markers_json": "",
                }
            ],
        )
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT thumb_url, markers_json FROM library_episodes WHERE rating_key = 'ep-201'"
            ).fetchone()
        self.assertEqual(row["thumb_url"], "/library/metadata/ep-201/thumb/111")
        self.assertEqual(
            parse_markers_json(row["markers_json"]),
            {
                "intro": {"start_ms": 15_000, "end_ms": 75_000},
                "credits": {"start_ms": 2_520_000, "end_ms": 2_690_000},
            },
        )

    def test_resolve_playable_and_playback_start_enrich_next_episode_and_markers(self) -> None:
        _seed_show_with_episodes(self.db)
        playable = resolve_playable_item(self.db, "ep-201")
        nxt = playable["next_episode"]
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt["rating_key"], "ep-202")
        self.assertEqual(nxt["title"], "Afterglow")
        self.assertEqual(nxt["season"], 2)
        self.assertEqual(nxt["episode"], 6)
        self.assertEqual(nxt["duration_ms"], 2_520_000)
        self.assertEqual(nxt["summary"], "Dr. Rivera decodes the station log before midnight.")
        self.assertEqual(
            nxt["thumb"],
            "/api/library/art/episode/ep-202?id_type=rating_key&kind=thumb",
        )
        self.assertNotIn("X-Plex-Token", nxt["thumb"])
        self.assertEqual(
            playable["markers"],
            {
                "intro": {"start_ms": 15_000, "end_ms": 75_000},
                "credits": {"start_ms": 2_520_000, "end_ms": 2_690_000},
            },
        )

        settings = Settings(
            plex_url="http://127.0.0.1:32400",
            plex_token="owner-plex-token",
        )
        user = SimpleNamespace(id="u-1", role="owner", plex_token="", is_youth=False)
        m3u8 = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\nsession/s1/base/index.m3u8\n"
        payload = start_playback(
            self.db,
            settings,
            rating_key="ep-201",
            user=user,
            fetch=lambda url, **_kwargs: (m3u8, "application/vnd.apple.mpegurl", 200, url),
        )
        self.assertEqual(payload["markers"], playable["markers"])
        self.assertEqual(payload["next_episode"]["thumb"], nxt["thumb"])
        self.assertEqual(payload["next_episode"]["duration_ms"], 2_520_000)
        self.assertEqual(payload["next_episode"]["summary"], nxt["summary"])
        self.assertNotIn("owner-plex-token", json.dumps(payload))

        # Episode detail also exposes markers and enriched next_episode.
        detail = get_episode_detail(self.db, "ep-201")
        self.assertIsNotNone(detail)
        self.assertEqual(detail["markers"], playable["markers"])
        self.assertEqual(detail["next_episode"]["thumb"], nxt["thumb"])
        self.assertEqual(detail["next_episode"]["season"], 2)
        self.assertEqual(detail["next_episode"]["episode"], 6)

    def test_engine_session_exposes_markers_and_lazy_caches_from_plex(self) -> None:
        _seed_show_with_episodes(self.db)
        playable = resolve_playable_item(self.db, "ep-202")
        settings = SimpleNamespace(plex_url="http://127.0.0.1:32400", plex_token="tok")

        fetched_markers = {
            "intro": {"start_ms": 8_000, "end_ms": 52_000},
            "credits": {"start_ms": 2_380_000, "end_ms": 2_510_000},
        }
        calls = 0

        def fake_meta(_url: str, _token: str, _rk: str):
            nonlocal calls
            calls += 1
            return {
                "video": {},
                "markers": fetched_markers,
                "thumb": "/library/metadata/ep-202/thumb/fresh",
            }

        markers = resolve_episode_markers(self.db, settings, playable, fetch_metadata=fake_meta)
        self.assertEqual(calls, 1)
        self.assertEqual(markers, fetched_markers)

        # Second call reads from DB cache without hitting Plex again.
        playable_again = resolve_playable_item(self.db, "ep-202")
        markers_cached = resolve_episode_markers(self.db, settings, playable_again, fetch_metadata=fake_meta)
        self.assertEqual(calls, 1)
        self.assertEqual(markers_cached, fetched_markers)

        asset = MediaAsset(
            rating_key="ep-202",
            source_path="/plex/ep-202.mkv",
            local_path="",
            readable=True,
            probe=ProbeResult(
                container="mkv",
                format_name="matroska",
                duration_s=2520.0,
                bitrate=4_000_000,
                size=1_000_000_000,
                streams=(MediaStream(index=0, codec_type="video", codec="h264", width=1920, height=1080),),
            ),
        )
        engine_session = open_engine_session(
            asset,
            CHROME,
            user_id="u-1",
            title="Afterglow",
            duration_ms=2_520_000,
            view_offset_ms=0,
            next_episode=playable.get("next_episode"),
            markers=markers,
            data_dir=Path(self._tmp.name),
            force_reason="test",
        )
        pub = engine_session.public()
        self.assertEqual(pub["markers"], fetched_markers)

    def test_episode_thumb_art_row_resolves_and_enforces_youth_gate(self) -> None:
        _seed_show_with_episodes(self.db)
        settings = SimpleNamespace(
            plex_url="http://127.0.0.1:32400",
            plex_token="tok",
            youth_max_rating="TV-PG",
        )
        youth = SimpleNamespace(id="u-youth", role="youth", is_youth=True, max_rating="TV-PG")

        row = resolve_art_row(
            self.db,
            media_type="episode",
            item_id="ep-202",
            id_type="rating_key",
        )
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["thumb_url"], "/library/metadata/ep-202/thumb/222")
        self.assertEqual(row["content_rating"], "TV-14")

        with self.assertRaises(ArtNotFound):
            asyncio.run(
                load_cached_art(
                    self.db,
                    settings,
                    media_type="episode",
                    item_id="ep-202",
                    id_type="rating_key",
                    kind="thumb",
                    user=youth,
                    data_dir=self._tmp.name,
                )
            )


if __name__ == "__main__":
    unittest.main()
