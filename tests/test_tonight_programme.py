"""Tonight's programme on GET /api/library/feeds/hub."""

from __future__ import annotations

import importlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from projectionist.config_store import Settings
from projectionist.library.art_accent import (
    CREAM_TEXT,
    accent_from_image_bytes,
    contrast_ratio,
    parse_hex_colour,
)
from projectionist.library.cached_art import ART_CACHE_NAME
from projectionist.library.db import Database
from projectionist.library.explore_hub import get_explore_hub, invalidate_explore_hub_cache
from projectionist.library.tonight_programme import (
    TONIGHT_LIMIT,
    assemble_tonight_block,
    select_tonight_hero_candidates,
)
from projectionist.theater.poster_cache import get_poster_cache, reset_poster_caches_for_tests
from projectionist.web.auth import _hash_password, clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache


def _jpeg(colour: tuple[int, int, int]) -> bytes:
    image = Image.new("RGB", (32, 18), colour)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90)
    return out.getvalue()


class TonightChooserTests(unittest.TestCase):
    def test_curated_prefers_for_you_reasons_then_pick_for_me(self) -> None:
        chosen = select_tonight_hero_candidates(
            for_you=[
                {"title": "Plain Pick", "tmdb_id": 1, "media_type": "movie"},
                {
                    "title": "Harbor Watch",
                    "tmdb_id": 2,
                    "media_type": "movie",
                    "reason": {
                        "sentence": "You watched Salt Fog; Harbor Watch shares the coast.",
                        "seed_title": "Salt Fog",
                    },
                },
            ],
            pick_for_me=[{"title": "Signal Tower", "tmdb_id": 3, "media_type": "movie"}],
            recently_added=[],
            llm_configured=True,
        )
        self.assertEqual(chosen["mode"], "curated")
        self.assertEqual(chosen["candidates"][0]["item"]["title"], "Harbor Watch")
        self.assertEqual(chosen["candidates"][0]["seedTitle"], "Salt Fog")
        titles = [row["item"]["title"] for row in chosen["candidates"]]
        self.assertEqual(titles, ["Harbor Watch", "Signal Tower", "Plain Pick"])

    def test_first_run_sorts_recent_arrivals_by_rating(self) -> None:
        chosen = select_tonight_hero_candidates(
            for_you=[],
            pick_for_me=[],
            recently_added=[
                {"title": "Quiet Pier", "tmdb_id": 10, "media_type": "movie", "vote_average": 7.2},
                {"title": "Lantern Bay", "tmdb_id": 11, "media_type": "movie", "vote_average": 8.6},
            ],
            llm_configured=True,
        )
        self.assertEqual(chosen["mode"], "first-run")
        self.assertEqual(chosen["candidates"][0]["item"]["title"], "Lantern Bay")
        self.assertEqual(chosen["candidates"][0]["reasonSentence"], "")

    def test_no_llm_strips_reasons_and_starts_with_pick_for_me(self) -> None:
        chosen = select_tonight_hero_candidates(
            for_you=[{"title": "Harbor Watch", "tmdb_id": 2, "media_type": "movie", "why": "Should be stripped"}],
            pick_for_me=[{"title": "Signal Tower", "tmdb_id": 3, "media_type": "movie"}],
            recently_added=[],
            llm_configured=False,
        )
        self.assertEqual(chosen["mode"], "no-llm")
        self.assertEqual(chosen["candidates"][0]["item"]["title"], "Signal Tower")
        self.assertEqual(chosen["candidates"][0]["reasonSentence"], "")

    def test_duplicates_drop_and_the_block_caps_at_six(self) -> None:
        picks = [
            {"title": f"Pick {index}", "tmdb_id": index, "media_type": "movie"}
            for index in range(1, 9)
        ]
        picks.append({"title": "Pick 1", "tmdb_id": 1, "media_type": "movie"})
        block = assemble_tonight_block(
            for_you=[],
            pick_for_me=picks,
            recently_added=[],
            llm_configured=True,
        )
        self.assertEqual(block["mode"], "curated")
        self.assertEqual(len(block["items"]), TONIGHT_LIMIT)
        titles = [row["item"]["title"] for row in block["items"]]
        self.assertEqual(titles, [f"Pick {index}" for index in range(1, 7)])
        self.assertEqual(block["items"][0]["reason"], {"sentence": "", "seed_title": ""})
        self.assertIsNone(block["items"][0]["accent"])


class ArtAccentTests(unittest.TestCase):
    def test_cream_text_meets_contrast_on_the_stored_accent(self) -> None:
        accent = accent_from_image_bytes(_jpeg((220, 180, 90)))
        self.assertIsNotNone(accent)
        assert accent is not None
        rgb = parse_hex_colour(accent)
        cream = parse_hex_colour(CREAM_TEXT)
        self.assertIsNotNone(rgb)
        self.assertIsNotNone(cream)
        assert rgb is not None and cream is not None
        self.assertGreaterEqual(contrast_ratio(rgb, cream), 4.5)

    def test_hub_reads_a_stored_accent_and_does_not_compute_one(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            db = Database(data_dir / "test.db")
            now = int(time.time())
            db.upsert_library_item(
                {
                    "rating_key": "rk-pier",
                    "media_type": "movie",
                    "title": "Quiet Pier",
                    "year": 2001,
                    "tmdb_id": 42,
                    "poster_url": "https://image.tmdb.org/t/p/w500/pier.jpg",
                    "backdrop_url": "https://image.tmdb.org/t/p/w780/pier-bg.jpg",
                    "vote_average": 8.1,
                    "content_rating": "PG",
                    "added_at": now - 100,
                    "in_library": True,
                }
            )
            cache = get_poster_cache(data_dir, cache_name=ART_CACHE_NAME)
            cache.put_accent("tmdb:movie:42:backdrop", "#3a2a1c")
            invalidate_explore_hub_cache()
            with patch(
                "projectionist.library.art_accent.accent_from_image_bytes",
                side_effect=AssertionError("hub must not compute an accent"),
            ):
                payload = get_explore_hub(
                    db, Settings(llm_provider="ollama"), rail_limit=8, bypass_cache=True
                )
            tonight = payload["tonight"]
            self.assertEqual(tonight["mode"], "curated")
            self.assertEqual(tonight["items"][0]["item"]["title"], "Quiet Pier")
            self.assertEqual(tonight["items"][0]["accent"], "#3a2a1c")
            reset_poster_caches_for_tests()


class TonightHubRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                "DATA_DIR": str(self.data_dir),
                "PROJECTIONIST_SKIP_DOTENV": "1",
                "LLM_PROVIDER": "ollama",
                "PROJECTIONIST_SESSION_SECRET": "tonight-programme-secret",
                "PROJECTIONIST_SETUP_STATE": "active",
            },
        )
        self._env.start()
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {
                        "mode": "local",
                        "plex_login_enabled": False,
                        "local_login_enabled": True,
                    },
                    "llm_provider": "ollama",
                    "youth": {"max_content_rating": "PG-13"},
                }
            ),
            encoding="utf-8",
        )
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        from projectionist.web.jobs import reset_job_manager_for_tests

        reset_job_manager_for_tests()
        self.addCleanup(reset_job_manager_for_tests)
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        import projectionist.web.jobs as jobs

        self.db = jobs.get_job_manager().db
        for user_id, name, role in (
            ("local-owner", "owner", "owner"),
            ("local-member", "member", "member"),
            ("local-youth", "youth", "member"),
        ):
            self.db.create_local_user(
                user_id=user_id,
                display_name=name,
                password_hash=_hash_password("correct-horse"),
                role=role,
            )
        self.db.set_user_youth("local-youth", True)
        now = int(time.time())
        self.db.upsert_library_item(
            {
                "rating_key": "rk-family",
                "media_type": "movie",
                "title": "Family Night",
                "year": 2004,
                "tmdb_id": 101,
                "poster_url": "https://image.tmdb.org/t/p/w500/family.jpg",
                "backdrop_url": "https://image.tmdb.org/t/p/w780/family-bg.jpg",
                "vote_average": 7.4,
                "content_rating": "PG",
                "added_at": now - 200,
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "rk-slash",
                "media_type": "movie",
                "title": "Slash Fest",
                "year": 2008,
                "tmdb_id": 102,
                "poster_url": "https://image.tmdb.org/t/p/w500/slash.jpg",
                "backdrop_url": "https://image.tmdb.org/t/p/w780/slash-bg.jpg",
                "vote_average": 8.8,
                "content_rating": "R",
                "added_at": now - 100,
            }
        )
        invalidate_explore_hub_cache()

    def tearDown(self) -> None:
        self.client.close()
        self._env.stop()
        self._tmp.cleanup()
        reset_poster_caches_for_tests()
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()

    def _login(self, username: str) -> None:
        self.client.cookies.clear()
        resp = self.client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse"},
        )
        from tests.totp_login import finish_sign_in_code

        resp = finish_sign_in_code(self.client, resp, username, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)
        clear_rate_limits()

    def _tonight(self, username: str, **params: object) -> dict:
        self._login(username)
        resp = self.client.get("/api/library/feeds/hub", params=params or None)
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertIn("tonight", body)
        self.assertNotIn("_tonight_picks", body)
        blob = json.dumps(body["tonight"])
        self.assertNotIn("/Users/", blob)
        self.assertNotIn("/mnt/", blob)
        return body["tonight"]

    def test_owner_member_and_youth_each_get_tonight(self) -> None:
        owner = self._tonight("owner", refresh=True)
        member = self._tonight("member", refresh=True)
        youth = self._tonight("youth", refresh=True)
        for block in (owner, member, youth):
            self.assertIn(block["mode"], {"curated", "no-llm", "first-run"})
            self.assertLessEqual(len(block["items"]), TONIGHT_LIMIT)
            self.assertTrue(block["items"])
            first = block["items"][0]
            self.assertIn("item", first)
            self.assertIn("reason", first)
            self.assertIn("backdrop_url", first)
            self.assertIn("poster_url", first)
            self.assertIn("accent", first)
        owner_titles = [row["item"]["title"] for row in owner["items"]]
        youth_titles = [row["item"]["title"] for row in youth["items"]]
        self.assertIn("Slash Fest", owner_titles)
        self.assertNotIn("Slash Fest", youth_titles)
        self.assertIn("Family Night", youth_titles)

    def test_refresh_rebuilds_tonight_and_cache_keeps_it(self) -> None:
        first = self._tonight("owner", refresh=True)
        cached = self._tonight("owner")
        self.assertEqual(cached["mode"], first["mode"])
        self.assertEqual(
            [row["item"]["title"] for row in cached["items"]],
            [row["item"]["title"] for row in first["items"]],
        )
        rebuilt = self._tonight("owner", refresh=True)
        self.assertEqual(rebuilt["mode"], first["mode"])
        self.assertTrue(rebuilt["items"])

    def test_title_detail_reads_a_stored_accent_and_does_not_compute_one(self) -> None:
        cache = get_poster_cache(self.data_dir, cache_name=ART_CACHE_NAME)
        cache.put_accent("tmdb:movie:101:backdrop", "#3a2a1c")
        self._login("owner")
        with patch(
            "projectionist.library.art_accent.accent_from_image_bytes",
            side_effect=AssertionError("title detail must not compute an accent"),
        ):
            resp = self.client.get(
                "/api/title/movie/101",
                params={"id_type": "tmdb", "enrich": "false"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["title"], "Family Night")
        self.assertEqual(body["accent"], "#3a2a1c")
        self.assertNotIn("/Users/", json.dumps(body))
        self.assertNotIn("/mnt/", json.dumps(body))

        self._login("member")
        member = self.client.get(
            "/api/title/movie/101",
            params={"id_type": "tmdb", "enrich": "false"},
        )
        self.assertEqual(member.status_code, 200, member.text)
        self.assertEqual(member.json()["accent"], "#3a2a1c")

        self._login("youth")
        allowed = self.client.get(
            "/api/title/movie/101",
            params={"id_type": "tmdb", "enrich": "false"},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(allowed.json()["accent"], "#3a2a1c")
        blocked = self.client.get(
            "/api/title/movie/102",
            params={"id_type": "tmdb", "enrich": "false"},
        )
        self.assertEqual(blocked.status_code, 404)

    def test_title_detail_accent_is_null_until_stored(self) -> None:
        self._login("owner")
        with patch(
            "projectionist.library.art_accent.accent_from_image_bytes",
            side_effect=AssertionError("title detail must not compute an accent"),
        ):
            resp = self.client.get(
                "/api/title/movie/101",
                params={"id_type": "tmdb", "enrich": "false"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIsNone(resp.json()["accent"])
