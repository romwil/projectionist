"""Tests for bulk and season/episode mark-watched (single transaction, per-member, compact Plex sync)."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.connectors.plex import PlexClient, PlexEpisode
from projectionist.library import member_progress
from projectionist.library.db import Database
from projectionist.library.episodes import query_show_seasons
from projectionist.library.watch_state import (
    resolve_watched_bulk_target,
    wait_for_watched_sync_tasks,
)
from projectionist.web.auth import SESSION_COOKIE_NAME, clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache, create_session_token


def _seed_show_with_seasons(db: Database) -> int:
    show_id = db.upsert_library_item(
        {
            "rating_key": "show-harbor",
            "media_type": "show",
            "title": "Harbor Light",
            "view_count": 0,
        }
    )
    episodes = [
        # Season 1 (3 episodes, has season_rating_key)
        ("ep-s1e1", "season-1-rk", 1, 1, "First Watch"),
        ("ep-s1e2", "season-1-rk", 1, 2, "Fog Bell"),
        ("ep-s1e3", "season-1-rk", 1, 3, "High Water"),
        # Season 2 (3 episodes, has season_rating_key)
        ("ep-s2e1", "season-2-rk", 2, 1, "East Wind"),
        ("ep-s2e2", "season-2-rk", 2, 2, "Low Tide"),
        ("ep-s2e3", "season-2-rk", 2, 3, "Breakwater"),
    ]
    for rk, srk, sn, en, title in episodes:
        db.upsert_library_episode(
            {
                "show_item_id": show_id,
                "rating_key": rk,
                "season_rating_key": srk,
                "season_number": sn,
                "episode_number": en,
                "title": title,
                "runtime_minutes": 44,
                "view_count": 0,
            }
        )
    return show_id


class BulkWatchedUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "bulk.db")
        self.show_id = _seed_show_with_seasons(self.db)

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_plex_episode_parses_parent_rating_key_as_season_rating_key(self) -> None:
        xml = """<?xml version="1.0"?>
        <MediaContainer>
          <Video ratingKey="ep-99" parentRatingKey="season-9" title="Pilot"
                 parentIndex="1" index="1" duration="2640000" viewCount="0" />
        </MediaContainer>
        """
        root = ET.fromstring(xml)
        client = PlexClient("http://plex.example.test:32400", "tok")
        parsed = client._parse_episode_elements(root.findall("Video"))
        self.assertEqual(len(parsed), 1)
        self.assertIsInstance(parsed[0], PlexEpisode)
        self.assertEqual(parsed[0].season_rating_key, "season-9")

    def test_resolve_season_uses_single_season_plex_key(self) -> None:
        target = resolve_watched_bulk_target(self.db, season_rating_key="season-1-rk")
        self.assertEqual(target["episode_rating_keys"], ["ep-s1e1", "ep-s1e2", "ep-s1e3"])
        self.assertEqual(target["plex_sync_keys"], ["season-1-rk"])

        by_num = resolve_watched_bulk_target(self.db, show_id=self.show_id, season_number=2)
        self.assertEqual(by_num["episode_rating_keys"], ["ep-s2e1", "ep-s2e2", "ep-s2e3"])
        self.assertEqual(by_num["plex_sync_keys"], ["season-2-rk"])

    def test_resolve_up_to_episode_compacts_full_earlier_seasons(self) -> None:
        # Up to S02E02 = full Season 1 (1 season key) + partial Season 2 (2 episode keys)
        target = resolve_watched_bulk_target(self.db, up_to_rating_key="ep-s2e2")
        self.assertEqual(
            target["episode_rating_keys"],
            ["ep-s1e1", "ep-s1e2", "ep-s1e3", "ep-s2e1", "ep-s2e2"],
        )
        self.assertEqual(target["plex_sync_keys"], ["season-1-rk", "ep-s2e1", "ep-s2e2"])

        # Up to S02E03 = whole show -> 1 show key!
        full = resolve_watched_bulk_target(self.db, up_to_rating_key="ep-s2e3")
        self.assertEqual(full["plex_sync_keys"], ["show-harbor"])

    def test_mark_watched_bulk_writes_in_single_transaction_and_tracks_changed(self) -> None:
        # Pre-mark one episode watched so changed_rating_keys only includes newly flipped ones.
        member_progress.mark_watched(self.db, "member-a", "ep-s1e1", watched=True)

        connect_calls = 0
        real_connect = self.db.connect

        def counted_connect():
            nonlocal connect_calls
            connect_calls += 1
            return real_connect()

        with patch.object(self.db, "connect", side_effect=counted_connect):
            result = member_progress.mark_watched_bulk(
                self.db,
                "member-a",
                ["ep-s1e1", "ep-s1e2", "ep-s1e3"],
                watched=True,
            )

        self.assertEqual(connect_calls, 1)
        self.assertEqual(result["updated_rating_keys"], ["ep-s1e1", "ep-s1e2", "ep-s1e3"])
        self.assertEqual(result["changed_rating_keys"], ["ep-s1e2", "ep-s1e3"])

        # Member B stays completely unaffected.
        seasons_a = query_show_seasons(self.db, show_id=self.show_id, user_id="member-a")
        seasons_b = query_show_seasons(self.db, show_id=self.show_id, user_id="member-b")
        self.assertEqual(seasons_a["seasons"][0]["watched_count"], 3)
        self.assertEqual(seasons_a["watched_episodes"], 3)
        self.assertEqual(seasons_b["seasons"][0]["watched_count"], 0)
        self.assertEqual(seasons_b["watched_episodes"], 0)


class BulkWatchedApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        self._env_prev = {
            k: os.environ.get(k)
            for k in ("DATA_DIR", "PROJECTIONIST_SKIP_DOTENV", "CURATORX_SKIP_DOTENV")
        }
        os.environ["DATA_DIR"] = str(self.data_dir)
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["CURATORX_SKIP_DOTENV"] = "1"
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "plex_url": "http://plex.example.test:32400",
                    "plex_token": "server-token",
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()

        import projectionist.web.jobs as jobs

        jobs._manager = None

        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        self.db = app_mod._db()
        self.show_id = _seed_show_with_seasons(self.db)

        self.member_a = "plex-alice"
        self.db.upsert_plex_user(
            user_id=self.member_a,
            display_name="Alice",
            email="alice@example.com",
            plex_user_id="101",
            role="member",
        )
        self.member_b = "plex-bob"
        self.db.upsert_plex_user(
            user_id=self.member_b,
            display_name="Bob",
            email="bob@example.com",
            plex_user_id="102",
            role="member",
        )
        self.token_a = create_session_token(self.member_a)
        self.token_b = create_session_token(self.member_b)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        wait_for_watched_sync_tasks(timeout=5.0)
        jobs._manager = None
        clear_rate_limits()
        clear_pin_bindings()
        clear_session_secret_cache()
        for k, v in self._env_prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmpdir.cleanup()

    def _cookies(self, token: str) -> dict[str, str]:
        return {SESSION_COOKIE_NAME: token}

    def test_bulk_season_endpoint_scrobbles_season_key_once_and_isolates_members(self) -> None:
        scrobbled: list[str] = []
        unscrobbled: list[str] = []

        def fake_scrobble(self_client, key: str) -> None:
            del self_client
            scrobbled.append(key)

        def fake_unscrobble(self_client, key: str) -> None:
            del self_client
            unscrobbled.append(key)

        with (
            patch.object(PlexClient, "scrobble", fake_scrobble),
            patch.object(PlexClient, "unscrobble", fake_unscrobble),
            patch("projectionist.library.watch_state.cached_machine_identifier", return_value="m1"),
        ):
            res = self.client.post(
                "/api/library/items/watched/bulk",
                json={"show_id": self.show_id, "season_number": 1, "watched": True},
                cookies=self._cookies(self.token_a),
            )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["updated_count"], 3)
            self.assertEqual(body["changed_count"], 3)
            self.assertEqual(body["plex_sync_keys"], ["season-1-rk"])
            self.assertEqual(body["watched_episodes"], 3)
            self.assertEqual(body["total_episodes"], 6)
            wait_for_watched_sync_tasks(timeout=5.0)

        # Exactly ONE Plex scrobble call on the season key (not 3 per-episode calls).
        self.assertEqual(scrobbled, ["season-1-rk"])
        self.assertEqual(unscrobbled, [])

        # Member A sees Season 1 watched; Member B still sees 0 watched.
        resp_a = self.client.get(
            f"/api/library/tv/seasons?show_id={self.show_id}",
            cookies=self._cookies(self.token_a),
        )
        resp_b = self.client.get(
            f"/api/library/tv/seasons?show_id={self.show_id}",
            cookies=self._cookies(self.token_b),
        )
        self.assertEqual(resp_a.status_code, 200)
        self.assertEqual(resp_b.status_code, 200)
        self.assertEqual(resp_a.json()["seasons"][0]["watched_count"], 3)
        self.assertEqual(resp_a.json()["seasons"][0]["season_rating_key"], "season-1-rk")
        self.assertEqual(resp_b.json()["seasons"][0]["watched_count"], 0)

        # Household library_episodes.view_count was NOT mutated.
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT view_count FROM library_episodes WHERE rating_key = 'ep-s1e1'"
            ).fetchone()
        self.assertEqual(int(row["view_count"] or 0), 0)

    def test_single_watched_endpoint_also_accepts_season_rating_key(self) -> None:
        scrobbled: list[str] = []

        with (
            patch.object(PlexClient, "scrobble", lambda _s, k: scrobbled.append(k)),
            patch("projectionist.library.watch_state.cached_machine_identifier", return_value="m1"),
        ):
            res = self.client.post(
                "/api/library/items/watched",
                json={"rating_key": "season-2-rk", "watched": True},
                cookies=self._cookies(self.token_a),
            )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["media_type"], "season")
            self.assertEqual(body["updated_count"], 3)
            wait_for_watched_sync_tasks(timeout=5.0)

        self.assertEqual(scrobbled, ["season-2-rk"])

    def test_bulk_up_to_rating_key_and_undo_restore_exact_state(self) -> None:
        # Alice already watched S1E1; then marks watched up to S2E2.
        member_progress.mark_watched(self.db, self.member_a, "ep-s1e1", watched=True)
        scrobbled: list[str] = []
        unscrobbled: list[str] = []

        with (
            patch.object(PlexClient, "scrobble", lambda _s, k: scrobbled.append(k)),
            patch.object(PlexClient, "unscrobble", lambda _s, k: unscrobbled.append(k)),
            patch("projectionist.library.watch_state.cached_machine_identifier", return_value="m1"),
        ):
            res = self.client.post(
                "/api/library/items/watched/bulk",
                json={"up_to_rating_key": "ep-s2e2", "watched": True},
                cookies=self._cookies(self.token_a),
            )
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["updated_count"], 5)
            # S1E1 was already watched, so changed_rating_keys has only the 4 newly watched ones.
            self.assertEqual(
                body["changed_rating_keys"],
                ["ep-s1e2", "ep-s1e3", "ep-s2e1", "ep-s2e2"],
            )
            self.assertEqual(body["watched_episodes"], 5)
            wait_for_watched_sync_tasks(timeout=5.0)

            # Undo only the changed keys -> S1E1 stays watched!
            undo = self.client.post(
                "/api/library/items/watched/bulk",
                json={"rating_keys": body["changed_rating_keys"], "watched": False},
                cookies=self._cookies(self.token_a),
            )
            self.assertEqual(undo.status_code, 200, undo.text)
            self.assertEqual(undo.json()["watched_episodes"], 1)
            wait_for_watched_sync_tasks(timeout=5.0)

        self.assertEqual(scrobbled, ["season-1-rk", "ep-s2e1", "ep-s2e2"])
        self.assertEqual(unscrobbled, ["ep-s1e2", "ep-s1e3", "ep-s2e1", "ep-s2e2"])


if __name__ == "__main__":
    unittest.main()
