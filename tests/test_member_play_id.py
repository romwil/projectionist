"""Who gets ``rating_key``, the ID every play route needs, from the library API."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings, YouthSettings
from projectionist.privacy import sanitize
from projectionist.web.library_privacy import sanitize_library_payload
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
    create_session_token,
)

ENV = {
    "PROJECTIONIST_SKIP_DOTENV": "1",
    "PROJECTIONIST_SESSION_SECRET": "test-member-play-id-secret",
    "LLM_PROVIDER": "ollama",
}


def keys_in(value) -> set[str]:
    if isinstance(value, dict):
        own = {str(value["rating_key"])} if value.get("rating_key") else set()
        return own.union(*(keys_in(child) for child in value.values()))
    if isinstance(value, list):
        return set().union(*(keys_in(child) for child in value))
    return set()


class PlayIdRuleTests(unittest.TestCase):
    ITEMS = [
        {
            "title": "Family",
            "rating_key": "g",
            "content_rating": "PG",
            "file_size": 5,
            "view_count": 2,
        },
        {"title": "Adult", "rating_key": "r", "content_rating": "R", "file_size": 5},
        {"title": "Unrated", "rating_key": "u", "content_rating": ""},
        {"title": "No rating given", "rating_key": "n"},
    ]

    def given(self, role: str, *, youth: bool = False) -> set[str]:
        settings = Settings(youth=YouthSettings(max_content_rating="PG-13"))
        settings.features.multi_user_enabled = True
        user = SimpleNamespace(id="u", role=role, is_youth=youth)
        out = sanitize_library_payload({"items": self.ITEMS}, settings=settings, user=user)
        if role != "owner":
            self.assertNotIn("file_size", json.dumps(out))
            self.assertNotIn("view_count", json.dumps(out))
        return keys_in(out)

    def test_each_viewer(self) -> None:
        self.assertEqual(self.given("owner"), {"g", "r", "u", "n"})
        self.assertEqual(self.given("member"), {"g", "r", "u", "n"})
        self.assertEqual(self.given("member", youth=True), {"g"})
        self.assertEqual(self.given("guest"), set())

    def test_outside_tools_and_chat_never_get_it(self) -> None:
        for audience in ("privacy", "member"):
            self.assertEqual(keys_in(sanitize(self.ITEMS, audience=audience)), set())


class PlayIdApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {**ENV, "DATA_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        clear_session_secret_cache()
        self.addCleanup(clear_session_secret_cache)
        Path(tmp.name, "settings.json").write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "youth": {"max_content_rating": "PG-13"},
                    "engine": {"play_through_projectionist": True},
                    "onboarding_complete": True,
                }
            )
        )
        import projectionist.web.app as app_mod
        import projectionist.web.jobs as jobs

        jobs._manager = None
        self.addCleanup(setattr, jobs, "_manager", None)
        importlib.reload(app_mod)
        app_mod.DATA_DIR = Path(tmp.name)
        from projectionist.playback.routes import set_service

        set_service(None)  # the service keeps the first database it sees
        self.addCleanup(set_service, None)
        self.app = app_mod.app
        db = app_mod._db()
        for number, (user_id, role) in enumerate(
            (("own", "owner"), ("adult", "member"), ("kid", "member"))
        ):
            db.upsert_plex_user(
                user_id=user_id,
                display_name=user_id,
                email=None,
                plex_user_id=str(900 + number),
                role=role,
            )
        with db.connect() as conn:
            conn.execute("UPDATE users SET is_youth = 1 WHERE id = 'kid'")
        self.shows = {}
        for number, (name, rating) in enumerate((("family", "PG"), ("adult", "R"))):
            db.upsert_library_item(
                {
                    "rating_key": f"film-{name}",
                    "media_type": "movie",
                    "title": f"Film {name}",
                    "tmdb_id": 100 + number,
                    "content_rating": rating,
                }
            )
            show_id = db.upsert_library_item(
                {
                    "rating_key": f"show-{name}",
                    "media_type": "show",
                    "title": f"Show {name}",
                    "tmdb_id": 200 + number,
                    "content_rating": rating,
                }
            )
            self.shows[name] = show_id
            with db.connect() as conn:
                for episode in (1, 2):
                    conn.execute(
                        "INSERT INTO library_episodes (show_item_id, rating_key, season_number, episode_number, title)"
                        " VALUES (?, ?, 1, ?, ?)",
                        (show_id, f"{name}-e{episode}", episode, f"Part {episode}"),
                    )

    def client(self, user_id: str) -> TestClient:
        client = TestClient(self.app)
        client.cookies.set(SESSION_COOKIE_NAME, create_session_token(user_id))
        return client

    def test_a_member_gets_it_from_search_the_title_and_its_episodes(self) -> None:
        member = self.client("adult")
        self.assertEqual(
            keys_in(member.get("/api/library/query", params={"query": "Film adult"}).json()),
            {"film-adult"},
        )
        title = member.get("/api/title/movie/101", params={"enrich": "false"})
        self.assertEqual(title.json()["rating_key"], "film-adult")
        seasons = member.get(
            "/api/library/tv/seasons", params={"show_id": self.shows["adult"]}
        ).json()
        self.assertEqual(keys_in(seasons), {"show-adult", "adult-e1", "adult-e2"})

    def test_a_youth_member_gets_it_only_inside_the_limit(self) -> None:
        kid = self.client("kid")
        self.assertEqual(
            keys_in(kid.get("/api/library/query", params={"query": "Film"}).json()), {"film-family"}
        )
        self.assertEqual(
            kid.get("/api/title/movie/100", params={"enrich": "false"}).json()["rating_key"],
            "film-family",
        )
        self.assertEqual(
            kid.get("/api/title/movie/101", params={"enrich": "false"}).status_code, 404
        )
        seasons = kid.get(
            "/api/library/tv/seasons", params={"show_id": self.shows["family"]}
        )
        self.assertEqual(seasons.status_code, 200, seasons.text)
        self.assertEqual(keys_in(seasons.json()), {"show-family", "family-e1", "family-e2"})
        adult_seasons = kid.get(
            "/api/library/tv/seasons", params={"show_id": self.shows["adult"]}
        )
        self.assertEqual(adult_seasons.status_code, 404)
        self.assertNotIn("Show adult", adult_seasons.text)
        self.assertEqual(
            keys_in(kid.get("/api/library/tv/episode/family-e1").json()),
            {"show-family", "family-e1", "family-e2"},
        )
        over = kid.get("/api/library/tv/episode/adult-e1")
        self.assertEqual(over.status_code, 404)
        self.assertNotIn("Show adult", over.text)
        self.assertNotIn("adult-e1", over.text)

    def test_every_way_to_start_refuses_a_youth_member_who_knows_the_id(self) -> None:
        kid = self.client("kid")
        for native in (False, True):
            for key in ("film-adult", "adult-e1", "show-adult"):
                for path in ("/api/library/playback/start", "/api/playback/sessions"):
                    with self.subTest(native=native, key=key, path=path):
                        with patch(
                            "projectionist.playback.routes.native_play_on", return_value=native
                        ):
                            response = kid.post(
                                path, json={"rating_key": key, "engine_opt_in": True}
                            )
                        self.assertEqual(response.status_code, 403, response.text)


if __name__ == "__main__":
    unittest.main()
