"""Tests for Explore tag pages (GET /api/explore/tags/{kind}/{slug})."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.web.auth import _hash_password
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache


class ExploreTagsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._prev_env = {
            key: os.environ.get(key)
            for key in (
                "DATA_DIR",
                "PROJECTIONIST_SKIP_DOTENV",
                "LLM_PROVIDER",
                "PROJECTIONIST_SESSION_SECRET",
                "PROJECTIONIST_SETUP_STATE",
            )
        }
        os.environ["DATA_DIR"] = cls._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-explore-tags-secret"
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
                    "youth": {"max_content_rating": "PG-13"},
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
        cls.client = TestClient(cls.app)
        from projectionist.web.jobs import get_job_manager

        cls.db = get_job_manager().db
        pw = _hash_password("correct-horse-battery")
        cls.db.create_local_user(
            user_id="tag-owner",
            display_name="tag-owner",
            password_hash=pw,
            role="owner",
            email="owner@example.test",
        )
        cls.db.create_local_user(
            user_id="tag-member",
            display_name="tag-member",
            password_hash=pw,
            role="member",
            email="member@example.test",
        )
        cls.db.create_local_user(
            user_id="tag-youth",
            display_name="tag-youth",
            password_hash=pw,
            role="member",
            email="youth@example.test",
        )
        cls.db.set_user_youth("tag-youth", True)

        cls._seed_library()
        cls.cookies = {
            "tag-owner": cls._issue_cookie("tag-owner"),
            "tag-member": cls._issue_cookie("tag-member"),
            "tag-youth": cls._issue_cookie("tag-youth"),
        }

    @classmethod
    def _issue_cookie(cls, username: str) -> str:
        from tests.totp_login import finish_sign_in_code

        clear_rate_limits()
        client = TestClient(cls.app)
        res = client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse-battery"},
        )
        res = finish_sign_in_code(client, res, username, "correct-horse-battery")
        if res.status_code != 200:
            raise AssertionError(f"{username} login failed: {res.status_code} {res.text}")
        token = client.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            raise AssertionError(f"{username} login did not return a session cookie")
        return str(token)

    @classmethod
    def _seed_library(cls) -> None:
        items = [
            {
                "rating_key": "rk-1",
                "media_type": "movie",
                "title": "Lantern Harbor",
                "year": 1994,
                "runtime_minutes": 92,
                "vote_average": 8.4,
                "view_count": 3,
                "added_at": 1700000100,
                "content_rating": "PG",
                "genres": ["Comedy", "Family"],
                "directors": ["Maya Linwood"],
                "cast": ["Tomas Vega", "Elena Marsh"],
                "keywords": ["cozy", "found family", "rainy day"],
                "production_companies": ["North Star Pictures"],
                "networks": [],
                "poster_url": "http://10.0.0.5:32400/library/metadata/1/thumb?X-Plex-Token=secret-token",
                "summary": "A warm coastal bakery keeps neighbors together through a stormy week.",
            },
            {
                "rating_key": "rk-2",
                "media_type": "movie",
                "title": "Autumn Express",
                "year": 1998,
                "runtime_minutes": 114,
                "vote_average": 7.9,
                "view_count": 0,
                "added_at": 1700000300,
                "content_rating": "PG-13",
                "genres": ["Comedy", "Romance"],
                "directors": ["Maya Linwood"],
                "cast": ["Elena Marsh"],
                "keywords": ["comfort", "train journey"],
                "production_companies": ["North Star Pictures"],
                "networks": [],
                "poster_url": "http://10.0.0.5:32400/library/metadata/2/thumb?X-Plex-Token=secret-token",
                "summary": "Two strangers share a sleeper car across autumn valleys.",
            },
            {
                "rating_key": "rk-3",
                "media_type": "show",
                "title": "Paper Kites",
                "year": 2018,
                "runtime_minutes": 48,
                "vote_average": 8.6,
                "view_count": 0,
                "total_episode_count": 8,
                "unwatched_episode_count": 8,
                "added_at": 1700000500,
                "content_rating": "TV-PG",
                "genres": ["Comedy", "Drama"],
                "directors": ["Samir Patel"],
                "cast": ["Tomas Vega"],
                "keywords": ["heartwarming", "found family"],
                "production_companies": [],
                "networks": ["Harborline Television"],
                "poster_url": "http://10.0.0.5:32400/library/metadata/3/thumb?X-Plex-Token=secret-token",
                "summary": "Neighbors restore an old kite workshop over one quiet season.",
            },
            {
                "rating_key": "rk-4",
                "media_type": "movie",
                "title": "Clockwork Alley",
                "year": 2016,
                "runtime_minutes": 96,
                "vote_average": 7.5,
                "view_count": 0,
                "added_at": 1700000200,
                "content_rating": "R",
                "genres": ["Comedy", "Thriller"],
                "directors": ["Noel Sterling"],
                "cast": ["Clara Reyes"],
                "keywords": ["noir", "cozy", "heist"],
                "production_companies": ["Midnight Reel"],
                "networks": [],
                "poster_url": "http://10.0.0.5:32400/library/metadata/4/thumb?X-Plex-Token=secret-token",
                "summary": "A late-night heist in a rain-slicked clocktower district.",
            },
            {
                "rating_key": "rk-5",
                "media_type": "movie",
                "title": "Silver Compass",
                "year": 2022,
                "runtime_minutes": 108,
                "vote_average": 8.1,
                "view_count": 1,
                "added_at": 1700000400,
                "content_rating": "PG",
                "genres": ["Science Fiction", "Adventure"],
                "directors": ["Samir Patel"],
                "cast": ["Tomas Vega"],
                "keywords": ["expedition", "journey"],
                "production_companies": ["Orbit Works"],
                "networks": [],
                "poster_url": "http://10.0.0.5:32400/library/metadata/5/thumb?X-Plex-Token=secret-token",
                "summary": "Explorers chart an unseen orbital lighthouse.",
            },
            {
                "rating_key": "rk-6",
                "media_type": "movie",
                "title": "Crimson Signal",
                "year": 2019,
                "runtime_minutes": 88,
                "vote_average": 7.2,
                "view_count": 0,
                "added_at": 1700000050,
                "content_rating": "R",
                "genres": ["Horror"],
                "directors": ["Noel Sterling"],
                "cast": ["Clara Reyes"],
                "keywords": ["midnight", "suspense"],
                "production_companies": ["Midnight Reel"],
                "networks": [],
                "poster_url": "http://10.0.0.5:32400/library/metadata/6/thumb?X-Plex-Token=secret-token",
                "summary": "A midnight radio broadcast warns a quiet town.",
            },
        ]
        item_ids = {}
        for item in items:
            item_ids[item["rating_key"]] = cls.db.upsert_library_item(item)

        # Ensure JSON columns (production_companies, networks, keywords) and people/credits exist
        with cls.db.connect() as conn:
            for item in items:
                conn.execute(
                    """
                    UPDATE library_items
                    SET production_companies = ?, networks = ?, keywords = ?,
                        runtime_minutes = ?, vote_average = ?, added_at = ?,
                        total_episode_count = ?, unwatched_episode_count = ?
                    WHERE rating_key = ?
                    """,
                    (
                        json.dumps(item["production_companies"]),
                        json.dumps(item["networks"]),
                        json.dumps(item["keywords"]),
                        item["runtime_minutes"],
                        item["vote_average"],
                        item["added_at"],
                        item.get("total_episode_count", 0),
                        item.get("unwatched_episode_count", 0),
                        item["rating_key"],
                    ),
                )
            conn.execute(
                """
                INSERT OR IGNORE INTO people (tmdb_person_id, name, profile_url, created_at)
                VALUES (9001, 'Maya Linwood', '', 1700000000)
                """
            )
            person_row = conn.execute(
                "SELECT id FROM people WHERE tmdb_person_id = 9001"
            ).fetchone()
            for rk in ("rk-1", "rk-2"):
                conn.execute(
                    """
                    INSERT OR IGNORE INTO credits (item_id, person_id, department, job, character, billing_order)
                    VALUES (?, ?, 'Directing', 'Director', '', 0)
                    """,
                    (item_ids[rk], person_row["id"]),
                )
            # Mark rk-2 as watched for tag-member in watch_completions
            conn.execute(
                """
                INSERT INTO watch_events (
                    id, source, source_event_kind, server_machine_id, user_id, source_user_key,
                    rating_key, media_type, occurred_at_ms, terminal, manual, payload_hash, ingested_at
                ) VALUES (
                    'ev-1', 'projectionist_player', 'complete', 'srv-1', 'tag-member', 'tag-member',
                    'rk-2', 'movie', 1700001000000, 1, 0, 'hash-ev-1', 1700001000.0
                )
                """
            )
            conn.execute(
                """
                INSERT INTO watch_sessions (
                    id, user_id, source_user_key, rating_key, media_type,
                    started_at_ms, ended_at_ms, first_event_id, last_event_id,
                    event_count, algorithm_version, created_at, updated_at
                ) VALUES (
                    'ws-1', 'tag-member', 'tag-member', 'rk-2', 'movie',
                    1700000000000, 1700001000000, 'ev-1', 'ev-1',
                    1, 1, 1700001000.0, 1700001000.0
                )
                """
            )
            conn.execute(
                """
                INSERT INTO watch_completions (
                    id, session_id, user_id, rating_key, media_type, completed_at_ms,
                    confidence, basis, threshold_pct, evidence_event_id, algorithm_version, created_at
                ) VALUES (
                    'wc-1', 'ws-1', 'tag-member', 'rk-2', 'movie', 1700001000000,
                    'certain', 'test', 90.0, 'ev-1', 1, 1700001000.0
                )
                """
            )
            conn.commit()

    @classmethod
    def tearDownClass(cls) -> None:
        for key, prev in cls._prev_env.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
        cls._tmpdir.cleanup()

    def _login(self, username: str) -> TestClient:
        client = TestClient(self.app)
        client.cookies.set(SESSION_COOKIE_NAME, self.cookies[username])
        return client

    def test_anonymous_rejected(self) -> None:
        anon = TestClient(self.app)
        res = anon.get("/api/explore/tags/mood/rainy-day-comfort")
        self.assertEqual(res.status_code, 401)

    def test_validation_and_404_errors(self) -> None:
        client = self._login("tag-owner")
        self.assertEqual(client.get("/api/explore/tags/invalid/foo").status_code, 400)
        self.assertEqual(
            client.get("/api/explore/tags/genre/comedy?type=podcast").status_code, 400
        )
        self.assertEqual(
            client.get("/api/explore/tags/genre/comedy?sort=random").status_code, 400
        )
        self.assertEqual(
            client.get("/api/explore/tags/genre/comedy?max_runtime=0").status_code, 400
        )
        self.assertEqual(
            client.get("/api/explore/tags/mood/totally-unknown-mood").status_code, 404
        )
        self.assertEqual(
            client.get("/api/explore/tags/genre/unknown-genre").status_code, 404
        )
        self.assertEqual(client.get("/api/explore/tags/decade/1985s").status_code, 404)
        self.assertEqual(client.get("/api/explore/tags/decade/1950s").status_code, 404)
        self.assertEqual(
            client.get("/api/explore/tags/studio/no-such-studio").status_code, 404
        )
        self.assertEqual(
            client.get("/api/explore/tags/person/nobody-here").status_code, 404
        )

    def test_curated_mood_and_shared_serializer(self) -> None:
        client = self._login("tag-owner")
        res = client.get("/api/explore/tags/mood/rainy-day-comfort")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["kind"], "mood")
        self.assertEqual(body["slug"], "rainy-day-comfort")
        self.assertEqual(body["title"], "Rainy-day comfort")
        self.assertTrue(len(body["description"]) > 20)
        self.assertGreaterEqual(body["counts"]["all"], 3)
        self.assertEqual(body["total"], body["counts"]["all"])
        self.assertFalse(body["has_more"])
        self.assertTrue(len(body["nearby"]) >= 1)
        for chip in body["nearby"]:
            self.assertEqual(chip["kind"], "mood")
            self.assertNotEqual(chip["slug"], "rainy-day-comfort")
            self.assertGreater(chip["count"], 0)
        # Verify shared cached-art serializer ran (never leaks raw Plex token URL)
        for item in body["items"]:
            self.assertIn("rating_key", item)
            self.assertIn("runtime_min", item)
            self.assertIn("kind", item)
            self.assertIn("watched", item)
            poster = str(item.get("poster_url") or "")
            self.assertNotIn("X-Plex-Token", poster)
            self.assertTrue(
                poster == "" or poster.startswith("/api/library/art/"),
                f"Unexpected poster_url: {poster}",
            )

    def test_dynamic_facet_mood(self) -> None:
        client = self._login("tag-owner")
        res = client.get("/api/explore/tags/mood/found-family")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["kind"], "mood")
        self.assertEqual(body["slug"], "found-family")
        titles = {i["title"] for i in body["items"]}
        self.assertEqual(titles, {"Lantern Harbor", "Paper Kites"})

    def test_genre_decade_studio_person_kinds(self) -> None:
        client = self._login("tag-owner")

        # Genre (including sci-fi alias)
        g_res = client.get("/api/explore/tags/genre/sci-fi")
        self.assertEqual(g_res.status_code, 200, g_res.text)
        g_body = g_res.json()
        self.assertEqual(g_body["title"], "Science Fiction")
        self.assertEqual([i["title"] for i in g_body["items"]], ["Silver Compass"])
        self.assertTrue(any(n["slug"] == "comedy" for n in g_body["nearby"]))

        # Decade
        d_res = client.get("/api/explore/tags/decade/1990s")
        self.assertEqual(d_res.status_code, 200, d_res.text)
        d_body = d_res.json()
        self.assertEqual(d_body["title"], "1990s")
        self.assertEqual(
            {i["title"] for i in d_body["items"]},
            {"Lantern Harbor", "Autumn Express"},
        )
        self.assertTrue(any(n["slug"] == "2010s" for n in d_body["nearby"]))

        # Studio (production_companies & networks)
        s_res = client.get("/api/explore/tags/studio/north-star-pictures")
        self.assertEqual(s_res.status_code, 200, s_res.text)
        self.assertEqual(
            {i["title"] for i in s_res.json()["items"]},
            {"Lantern Harbor", "Autumn Express"},
        )
        n_res = client.get("/api/explore/tags/studio/harborline-television")
        self.assertEqual(n_res.status_code, 200, n_res.text)
        self.assertEqual([i["title"] for i in n_res.json()["items"]], ["Paper Kites"])

        # Person (by slug and by numeric tmdb_person_id)
        p_res = client.get("/api/explore/tags/person/maya-linwood")
        self.assertEqual(p_res.status_code, 200, p_res.text)
        self.assertEqual(
            {i["title"] for i in p_res.json()["items"]},
            {"Lantern Harbor", "Autumn Express"},
        )
        p_id_res = client.get("/api/explore/tags/person/9001")
        self.assertEqual(p_id_res.status_code, 200, p_id_res.text)
        self.assertEqual(p_id_res.json()["slug"], "maya-linwood")

    def test_filters_sort_counts_and_pagination(self) -> None:
        client = self._login("tag-owner")

        # Comedy has 4 items for owner: Lantern Harbor (movie, 92m, watched),
        # Autumn Express (movie, 114m, unseen), Paper Kites (show, 48m, unseen),
        # Clockwork Alley (movie, 96m, unseen).
        base = client.get("/api/explore/tags/genre/comedy").json()
        self.assertEqual(
            base["counts"],
            {"all": 4, "movie": 3, "show": 1, "under_100": 3, "unseen": 3},
        )

        # type=show
        shows = client.get("/api/explore/tags/genre/comedy?type=show").json()
        self.assertEqual(shows["total"], 1)
        self.assertEqual([i["title"] for i in shows["items"]], ["Paper Kites"])
        # Base counts stay intact while filtered!
        self.assertEqual(shows["counts"]["all"], 4)

        # max_runtime=100
        short = client.get("/api/explore/tags/genre/comedy?max_runtime=100").json()
        self.assertEqual(short["total"], 3)
        self.assertTrue(all(i["runtime_min"] <= 100 for i in short["items"]))

        # unseen=true for owner vs member (member watched Autumn Express via watch_completions)
        owner_unseen = client.get("/api/explore/tags/genre/comedy?unseen=true").json()
        self.assertEqual(
            {i["title"] for i in owner_unseen["items"]},
            {"Autumn Express", "Paper Kites", "Clockwork Alley"},
        )

        member = self._login("tag-member")
        member_unseen = member.get("/api/explore/tags/genre/comedy?unseen=true").json()
        self.assertEqual(member_unseen["counts"]["unseen"], 2)
        self.assertEqual(
            {i["title"] for i in member_unseen["items"]},
            {"Paper Kites", "Clockwork Alley"},
        )

        # Sort modes
        by_title = client.get("/api/explore/tags/genre/comedy?sort=title").json()
        self.assertEqual(
            [i["title"] for i in by_title["items"]],
            ["Autumn Express", "Clockwork Alley", "Lantern Harbor", "Paper Kites"],
        )
        by_rating = client.get("/api/explore/tags/genre/comedy?sort=rating").json()
        self.assertEqual(by_rating["items"][0]["title"], "Paper Kites")
        by_year = client.get("/api/explore/tags/genre/comedy?sort=year").json()
        self.assertEqual(by_year["items"][0]["title"], "Paper Kites")
        by_runtime = client.get("/api/explore/tags/genre/comedy?sort=runtime").json()
        self.assertEqual(by_runtime["items"][0]["title"], "Paper Kites")
        by_added = client.get("/api/explore/tags/genre/comedy?sort=added").json()
        self.assertEqual(by_added["items"][0]["title"], "Paper Kites")
        by_popular = client.get("/api/explore/tags/genre/comedy?sort=popular").json()
        self.assertEqual(by_popular["items"][0]["title"], "Lantern Harbor")

        # Pagination
        p1 = client.get("/api/explore/tags/genre/comedy?sort=title&limit=2&offset=0").json()
        self.assertEqual(p1["total"], 4)
        self.assertEqual(len(p1["items"]), 2)
        self.assertTrue(p1["has_more"])
        p2 = client.get("/api/explore/tags/genre/comedy?sort=title&limit=2&offset=2").json()
        self.assertEqual(len(p2["items"]), 2)
        self.assertFalse(p2["has_more"])
        self.assertEqual(
            [i["title"] for i in p1["items"]] + [i["title"] for i in p2["items"]],
            ["Autumn Express", "Clockwork Alley", "Lantern Harbor", "Paper Kites"],
        )

    def test_youth_filter_applies_to_items_counts_and_nearby(self) -> None:
        youth = self._login("tag-youth")

        # Comedy: R-rated Clockwork Alley MUST be hidden from items AND counts.
        res = youth.get("/api/explore/tags/genre/comedy")
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        titles = {i["title"] for i in body["items"]}
        self.assertEqual(titles, {"Lantern Harbor", "Autumn Express", "Paper Kites"})
        self.assertNotIn("Clockwork Alley", titles)
        self.assertEqual(
            body["counts"],
            {"all": 3, "movie": 2, "show": 1, "under_100": 2, "unseen": 2},
        )
        # Nearby genres must NOT expose adult-only Horror or Thriller!
        nearby_slugs = {n["slug"] for n in body["nearby"]}
        self.assertNotIn("horror", nearby_slugs)
        self.assertNotIn("thriller", nearby_slugs)

        # Studio nearby must NOT expose adult-only Midnight Reel
        studio_res = youth.get("/api/explore/tags/studio/north-star-pictures")
        self.assertEqual(studio_res.status_code, 200, studio_res.text)
        studio_nearby = {n["slug"] for n in studio_res.json()["nearby"]}
        self.assertNotIn("midnight-reel", studio_nearby)

        # Direct access to adult-only genre/studio/person fails closed (404)
        self.assertEqual(youth.get("/api/explore/tags/genre/horror").status_code, 404)
        self.assertEqual(
            youth.get("/api/explore/tags/studio/midnight-reel").status_code, 404
        )
        self.assertEqual(
            youth.get("/api/explore/tags/person/noel-sterling").status_code, 404
        )

    def test_spa_route_serves_shell(self) -> None:
        client = self._login("tag-owner")
        res = client.get("/explore/tag/mood/rainy-day-comfort")
        self.assertEqual(res.status_code, 200)
        self.assertIn("text/html", res.headers.get("content-type", ""))
