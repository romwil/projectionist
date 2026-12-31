"""Youth asks: a grant is per member and per title, and the gate stays fail-closed."""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from projectionist.config_store import Settings, YouthSettings
from projectionist.library.db import Database
from projectionist.web.session_tokens import (
    SESSION_COOKIE_NAME,
    clear_session_secret_cache,
    create_session_token,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.library.member_progress import mark_watched
from projectionist.youth.apply import art_allowed_for_user
from projectionist.youth.grants import create_grant, grant_allows, revoke_grant
from projectionist.youth.scrub import scrub_youth_chat_blocks

_HARNESS = Path(__file__).resolve().parents[1] / "scripts" / "security" / "pentest"
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))
from lib.surface import collect_routes, fill_path  # noqa: E402


# SEC-044 title addresses that name one rating key. Same fail-closed answers as
# the authz matrix. A live grant for that member and that title is the only
# other way through.
_TITLE_GETS = (
    "/api/library/items/{key}/subtitles",
    "/api/library/timeline/files/{key}",
    "/api/playback/media/{key}",
    "/api/me/title-prefs/{key}",
    "/api/title/movie/{key}?id_type=rating_key&enrich=false",
    "/api/title/movie/{key}/neighbors?id_type=rating_key",
    "/api/title/movie/{key}/relations?id_type=rating_key",
    "/api/title/movie/{key}/relations/walk?id_type=rating_key",
)


class YouthAskTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-youth-ask-secret-value"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        self._write_settings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        db = app_mod._db()
        for user_id, name, plex_id, role in (
            ("owner-1", "Alex Owner", "1", "owner"),
            ("youth-1", "Sam", "2", "member"),
            ("youth-2", "Riley", "3", "member"),
            ("adult-1", "Jordan", "4", "member"),
        ):
            db.upsert_plex_user(
                user_id=user_id,
                display_name=name,
                email=None,
                plex_user_id=plex_id,
                role=role,
            )
        db.set_user_youth("youth-1", True)
        db.set_user_youth("youth-2", True)
        for key, title, rating, tmdb in (
            ("film-over", "Night Harbor", "R", 201),
            ("film-ok", "Sunny Day", "PG", 202),
            ("film-none", "Unlabeled Reel", "", 203),
        ):
            db.upsert_library_item(
                {
                    "rating_key": key,
                    "media_type": "movie",
                    "title": title,
                    "year": 2001,
                    "content_rating": rating,
                    "tmdb_id": tmdb,
                    "summary": "A placeholder summary.",
                    "duration_ms": 1000,
                }
            )
        show_id = db.upsert_library_item(
            {
                "rating_key": "show-over",
                "media_type": "show",
                "title": "Night Harbor Show",
                "year": 2001,
                "content_rating": "R",
                "tmdb_id": 204,
                "summary": "A placeholder summary.",
            }
        )
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO library_episodes (show_item_id, rating_key, season_number, episode_number, title)"
                " VALUES (?, ?, 1, 1, ?)",
                (show_id, "ep-over", "Harbor Night"),
            )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "DATA_DIR",
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _write_settings(self, **youth: str) -> None:
        bag = {
            "features": {"multi_user_enabled": True},
            "auth": {"mode": "local", "local_login_enabled": True},
            "llm_provider": "ollama",
            "youth": {"max_content_rating": "PG-13", **youth},
        }
        Path(self._tmpdir.name, "settings.json").write_text(json.dumps(bag), encoding="utf-8")

    def _as(self, user_id: str) -> None:
        self.client.cookies.set(SESSION_COOKIE_NAME, create_session_token(user_id))

    def _lock(self) -> None:
        self._write_settings(above_limit="locked", exception_hours="24")

    def test_settings_default_hidden(self) -> None:
        settings = Settings()
        self.assertEqual(settings.youth.above_limit, "hidden")
        self.assertEqual(settings.youth.exception_hours, "24")
        clamped = YouthSettings(above_limit="open", exception_hours="12")
        self.assertEqual(clamped.above_limit, "hidden")
        self.assertEqual(clamped.exception_hours, "24")
        self._as("owner-1")
        youth = self.client.get("/api/settings").json().get("youth") or {}
        self.assertEqual(youth.get("above_limit"), "hidden")
        self.assertEqual(youth.get("exception_hours"), "24")

    def test_hidden_search_does_not_reveal_an_over_limit_title(self) -> None:
        self._as("youth-1")
        payload = self.client.get("/api/library/query", params={"query": "Night", "search": "true"})
        self.assertEqual(payload.status_code, 200, payload.text)
        blob = payload.text
        self.assertNotIn("Night Harbor", blob)
        self.assertNotIn("film-over", blob)

    def test_locked_search_returns_a_stub_and_title_pages_stay_closed(self) -> None:
        self._lock()
        self._as("youth-1")
        found = self.client.get("/api/library/query", params={"query": "Night", "search": "true"})
        self.assertEqual(found.status_code, 200, found.text)
        items = found.json().get("items") or []
        stub = next((row for row in items if row.get("title") == "Night Harbor"), None)
        self.assertIsNotNone(stub)
        self.assertTrue(stub.get("locked"))
        self.assertEqual(stub.get("content_rating"), "R")
        self.assertEqual(stub.get("rating_key"), "film-over")
        self.assertNotIn("summary", stub)
        hidden = self.client.get("/api/library/query", params={"query": "Night"})
        self.assertNotIn("Night Harbor", hidden.text)
        detail = self.client.get("/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"})
        self.assertEqual(detail.status_code, 404)
        self.assertNotIn("Night Harbor", detail.text)
        unrated = self.client.get("/api/library/query", params={"query": "Unlabeled", "search": "true"})
        self.assertNotIn("Unlabeled Reel", unrated.text)

    def test_ask_is_youth_only_and_hidden_mode_refuses(self) -> None:
        self._as("youth-1")
        hidden = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(hidden.status_code, 404)
        self._lock()
        self._as("adult-1")
        adult = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(adult.status_code, 403)
        self._as("owner-1")
        owner = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(owner.status_code, 403)
        self._as("youth-1")
        asked = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(asked.status_code, 200, asked.text)
        self.assertEqual(asked.json()["status"], "pending")
        self.assertIn("rated R", asked.json()["why"])
        again = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(again.status_code, 200)
        self.assertFalse(again.json()["created"])
        unrated = self.client.post("/api/youth/asks", json={"rating_key": "film-none"})
        self.assertEqual(unrated.status_code, 404)

    def test_allow_once_opens_that_title_for_that_member_only(self) -> None:
        self._lock()
        self._as("youth-1")
        asked = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(asked.status_code, 200, asked.text)
        self._as("owner-1")
        listed = self.client.get("/api/youth/asks")
        self.assertEqual(listed.status_code, 200, listed.text)
        approval_id = listed.json()["asks"][0]["id"]
        self._as("youth-1")
        self_grant = self.client.post(
            f"/api/youth/asks/{approval_id}", json={"decision": "allow_once"}
        )
        self.assertEqual(self_grant.status_code, 403)
        self._as("adult-1")
        member = self.client.post(
            f"/api/youth/asks/{approval_id}", json={"decision": "allow_once"}
        )
        self.assertEqual(member.status_code, 403)
        self._as("owner-1")
        allowed = self.client.post(
            f"/api/youth/asks/{approval_id}", json={"decision": "allow_once"}
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        grant = allowed.json()["grant"]
        self.assertEqual(grant["member_id"], "youth-1")
        self.assertEqual(grant["rating_key"], "film-over")
        self._as("youth-1")
        opened = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(opened.json().get("title"), "Night Harbor")
        for path in _TITLE_GETS:
            response = self.client.get(path.format(key="film-over"))
            self.assertNotIn(response.status_code, {403, 404}, f"{path} {response.text[:200]}")
        self._as("youth-2")
        other = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(other.status_code, 404)
        self._as("youth-1")
        other_title = self.client.get(
            "/api/title/movie/film-none", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(other_title.status_code, 404)

    def test_not_this_one_and_later_write_no_grant(self) -> None:
        self._lock()
        self._as("youth-1")
        asked = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(asked.status_code, 200, asked.text)
        self._as("owner-1")
        approval_id = self.client.get("/api/youth/asks").json()["asks"][0]["id"]
        declined = self.client.post(
            f"/api/youth/asks/{approval_id}", json={"decision": "not_this_one"}
        )
        self.assertEqual(declined.status_code, 200, declined.text)
        self.assertIsNone(declined.json().get("grant"))
        grants = self.client.get("/api/youth/grants").json()["grants"]
        self.assertFalse(any(row.get("live") for row in grants))
        self._as("youth-1")
        closed = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(closed.status_code, 404)

    def test_grant_expires_and_revoke_closes_it(self) -> None:
        db = self.app_mod._db()
        settings = Settings(youth=YouthSettings(exception_hours="24"))
        grant = create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=settings,
            now=1_000.0,
        )
        user = {"id": "youth-1", "is_youth": True}
        item = {"rating_key": "film-over", "content_rating": "R"}
        self.assertTrue(grant_allows(db, user, item, now=1_000.0 + 10))
        self.assertFalse(grant_allows(db, user, item, now=1_000.0 + 24 * 3600 + 1))
        self.assertFalse(grant_allows(db, {"id": "youth-2"}, item, now=1_000.0 + 10))
        self.assertTrue(revoke_grant(db, grant["id"], actor_id="owner-1", now=1_010.0))
        self.assertFalse(grant_allows(db, user, item, now=1_020.0))

    def test_a_member_cannot_grant_themselves(self) -> None:
        db = Database(Path(self._tmpdir.name) / "self.db")
        with self.assertRaises(ValueError):
            create_grant(
                db,
                member_id="youth-1",
                rating_key="film-over",
                granted_by="youth-1",
                settings=Settings(),
            )

    def test_grant_still_opens_after_the_setting_returns_to_hidden(self) -> None:
        self._lock()
        db = self.app_mod._db()
        create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        self._write_settings(above_limit="hidden")
        self._as("youth-1")
        opened = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(opened.status_code, 200, opened.text)
        search = self.client.get("/api/library/query", params={"query": "Night", "search": "true"})
        titles = {row.get("title") for row in (search.json().get("items") or [])}
        self.assertIn("Night Harbor", titles)
        locked = [
            row
            for row in (search.json().get("items") or [])
            if row.get("title") == "Night Harbor"
        ]
        self.assertFalse(locked[0].get("locked"))

    def test_later_writes_no_grant(self) -> None:
        self._lock()
        self._as("youth-1")
        asked = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertEqual(asked.status_code, 200, asked.text)
        self._as("owner-1")
        approval_id = self.client.get("/api/youth/asks").json()["asks"][0]["id"]
        later = self.client.post(
            f"/api/youth/asks/{approval_id}", json={"decision": "later"}
        )
        self.assertEqual(later.status_code, 200, later.text)
        self.assertIsNone(later.json().get("grant"))
        grants = self.client.get("/api/youth/grants").json()["grants"]
        self.assertFalse(any(row.get("live") for row in grants))
        self._as("youth-1")
        closed = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(closed.status_code, 404)

    def test_owner_can_revoke_a_live_grant(self) -> None:
        self._lock()
        db = self.app_mod._db()
        grant = create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        self._as("youth-1")
        opened = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(opened.status_code, 200, opened.text)
        self._as("youth-1")
        denied = self.client.delete(f"/api/youth/grants/{grant['id']}")
        self.assertEqual(denied.status_code, 403)
        self._as("owner-1")
        revoked = self.client.delete(f"/api/youth/grants/{grant['id']}")
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self._as("youth-1")
        closed = self.client.get(
            "/api/title/movie/film-over", params={"id_type": "rating_key", "enrich": "false"}
        )
        self.assertEqual(closed.status_code, 404)

    def test_until_watched_closes_after_the_title_is_finished(self) -> None:
        db = self.app_mod._db()
        settings = Settings(youth=YouthSettings(exception_hours="until_watched"))
        grant = create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=settings,
        )
        user = {"id": "youth-1", "is_youth": True}
        item = {"rating_key": "film-over", "content_rating": "R"}
        self.assertTrue(grant_allows(db, user, item))
        mark_watched(db, "youth-1", "film-over", watched=True)
        self.assertFalse(grant_allows(db, user, item))
        self._as("owner-1")
        listed = self.client.get("/api/youth/grants").json().get("grants") or []
        match = next((row for row in listed if row.get("id") == grant["id"]), None)
        self.assertIsNotNone(match)
        self.assertFalse(match.get("live"))

    def test_grant_opens_every_title_address_for_that_member_only(self) -> None:
        self._lock()
        self._as("youth-1")
        blocked = []
        for path in _TITLE_GETS:
            response = self.client.get(path.format(key="film-over"))
            self.assertIn(response.status_code, {403, 404}, f"{path} {response.text[:200]}")
            blocked.append(path)
        self.assertEqual(blocked, list(_TITLE_GETS))
        db = self.app_mod._db()
        create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        self._as("youth-1")
        for path in _TITLE_GETS:
            response = self.client.get(path.format(key="film-over"))
            self.assertNotIn(response.status_code, {403, 404}, f"{path} {response.text[:200]}")
        self._as("youth-2")
        for path in _TITLE_GETS:
            response = self.client.get(path.format(key="film-over"))
            self.assertIn(response.status_code, {403, 404}, f"other {path} {response.text[:200]}")
        self._as("youth-1")
        unrated = self.client.get("/api/library/timeline/files/film-none")
        self.assertIn(unrated.status_code, {403, 404})
        episode = self.client.get("/api/library/tv/episode/ep-over")
        self.assertEqual(episode.status_code, 404)
        self.assertNotIn("Night Harbor Show", episode.text)
        create_grant(
            db,
            member_id="youth-1",
            rating_key="ep-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        self._as("youth-1")
        opened_ep = self.client.get("/api/library/tv/episode/ep-over")
        self.assertEqual(opened_ep.status_code, 200, opened_ep.text)
        self._as("youth-2")
        other_ep = self.client.get("/api/library/tv/episode/ep-over")
        self.assertEqual(other_ep.status_code, 404)

    def test_every_rating_key_get_stays_closed_until_that_grant(self) -> None:
        own_data = {
            "/api/watch-tracker/summary/{rating_key}",
            "/api/watch-tracker/shows/{rating_key}/summary",
        }
        routes = [
            row
            for row in collect_routes(self.app_mod.app)
            if row["method"] == "GET"
            and "{rating_key}" in row["path"]
            and row["path"].startswith("/api/")
            and row["path"] not in own_data
            and row["auth"] != "owner"
        ]
        self.assertGreaterEqual(len(routes), 7)
        self._lock()
        self._as("youth-1")
        for row in routes:
            url = fill_path(row["path"], {"rating_key": "film-over"})
            if row["path"].endswith("/search"):
                response = self.client.get(url, params={"language": "en"})
            else:
                response = self.client.get(url)
            self.assertIn(response.status_code, {403, 404}, f"{url} {response.text[:200]}")
            self.assertNotIn("Night Harbor", response.text)
        db = self.app_mod._db()
        create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        opened = 0
        for row in routes:
            url = fill_path(row["path"], {"rating_key": "film-over"})
            params = {"language": "en"} if row["path"].endswith("/search") else None
            self._as("owner-1")
            owner = self.client.get(url, params=params)
            self._as("youth-1")
            granted = self.client.get(url, params=params)
            if owner.status_code not in {403, 404}:
                self.assertNotIn(
                    granted.status_code,
                    {403, 404},
                    f"{url} owner {owner.status_code} youth {granted.status_code} {granted.text[:200]}",
                )
                opened += 1
        self.assertGreaterEqual(opened, 4)
        self._as("youth-2")
        for row in routes:
            url = fill_path(row["path"], {"rating_key": "film-over"})
            response = self.client.get(url)
            self.assertIn(response.status_code, {403, 404}, f"other {url} {response.text[:200]}")

    def test_art_opens_for_a_locked_rated_stub_or_a_grant(self) -> None:
        youth = SimpleNamespace(is_youth=True, role="member", id="youth-1")
        item = {"rating_key": "film-over", "content_rating": "R"}
        unrated = {"rating_key": "film-none", "content_rating": ""}
        hidden = Settings(youth=YouthSettings(max_content_rating="PG-13", above_limit="hidden"))
        locked = Settings(youth=YouthSettings(max_content_rating="PG-13", above_limit="locked"))
        db = self.app_mod._db()
        self.assertFalse(art_allowed_for_user(item, user=youth, settings=hidden, db=db))
        self.assertTrue(art_allowed_for_user(item, user=youth, settings=locked, db=db))
        self.assertFalse(art_allowed_for_user(unrated, user=youth, settings=locked, db=db))
        create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        self.assertTrue(art_allowed_for_user(item, user=youth, settings=hidden, db=db))

    def test_ask_is_rate_limited(self) -> None:
        self._lock()
        self._as("youth-1")
        last = None
        for _ in range(9):
            last = self.client.post("/api/youth/asks", json={"rating_key": "film-over"})
        self.assertIsNotNone(last)
        self.assertEqual(last.status_code, 429, last.text)

    def test_locked_scrub_keeps_a_granted_card(self) -> None:
        self._lock()
        db = self.app_mod._db()
        create_grant(
            db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=Settings(youth=YouthSettings(exception_hours="24")),
        )
        settings = Settings(youth=YouthSettings(max_content_rating="PG-13", above_limit="locked"))
        blocks = [
            {
                "type": "title_cards",
                "items": [
                    {
                        "title": "Night Harbor",
                        "content_rating": "R",
                        "media_type": "movie",
                        "rating_key": "film-over",
                    }
                ],
            }
        ]
        kept = scrub_youth_chat_blocks(
            blocks,
            settings=settings,
            user={"is_youth": True, "id": "youth-1"},
            db=db,
        )
        cards = next(block for block in kept if block["type"] == "title_cards")
        self.assertFalse(cards["items"][0].get("locked"))
        other = scrub_youth_chat_blocks(
            blocks,
            settings=settings,
            user={"is_youth": True, "id": "youth-2"},
            db=db,
        )
        stub = next(block for block in other if block["type"] == "title_cards")
        self.assertTrue(stub["items"][0].get("locked"))


class YouthAskCuratorToolTests(unittest.IsolatedAsyncioTestCase):
    """Locked discovery must stub curator tool JSON. Title pages stay closed."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")
        self.settings = Settings(
            youth=YouthSettings(max_content_rating="PG-13", above_limit="locked")
        )
        self.db.upsert_plex_user(
            user_id="youth-1",
            display_name="Sam",
            email=None,
            plex_user_id="2",
            role="member",
        )
        self.db.set_user_youth("youth-1", True)
        for key, title, rating, summary in (
            ("film-ok", "Sunny Day", "PG", "A kind day."),
            ("film-over", "Night Harbor", "R", "A secret plot the model must not see."),
            ("film-none", "Unlabeled Reel", "", "Unrated plot."),
        ):
            self.db.upsert_library_item(
                {
                    "rating_key": key,
                    "media_type": "movie",
                    "title": title,
                    "year": 2001,
                    "content_rating": rating,
                    "summary": summary,
                    "genres": ["Drama"],
                    "tmdb_id": 300,
                }
            )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def _registry(self):
        from projectionist.agent.tools import ToolRegistry

        return ToolRegistry(
            self.db,
            self.settings,
            "default",
            user_id="youth-1",
            is_youth=True,
        )

    async def test_locked_query_library_stubs_over_limit_and_hides_unrated(self) -> None:
        youth = self._registry()
        payload = json.loads(await youth.execute("query_library", {"query": "Night"}))
        blob = json.dumps(payload)
        self.assertNotIn("secret plot", blob)
        self.assertNotIn("Drama", blob)
        stub = next(item for item in payload["items"] if item.get("title") == "Night Harbor")
        self.assertTrue(stub.get("locked"))
        self.assertEqual(stub.get("content_rating"), "R")
        self.assertNotIn("genres", stub)
        self.assertNotIn("tmdb_id", stub)
        unrated = json.loads(await youth.execute("query_library", {"query": "Unlabeled"}))
        self.assertNotIn("Unlabeled Reel", json.dumps(unrated))

        from projectionist.agent.tools import ToolRegistry

        hidden = ToolRegistry(
            self.db,
            Settings(youth=YouthSettings(max_content_rating="PG-13", above_limit="hidden")),
            "default",
            user_id="youth-1",
            is_youth=True,
        )
        closed = json.loads(await hidden.execute("query_library", {"query": "Night"}))
        self.assertNotIn("Night Harbor", json.dumps(closed))
        self.assertNotIn("film-over", json.dumps(closed))

    async def test_locked_title_detail_stays_closed_without_a_grant(self) -> None:
        youth = self._registry()
        blocked = json.loads(
            await youth.execute(
                "get_title_detail",
                {"media_type": "movie", "rating_key": "film-over"},
            )
        )
        self.assertIn("error", blocked)
        self.assertNotIn("secret plot", json.dumps(blocked))
        self.assertNotIn("Night Harbor", {card.title for card in youth.cards})

    async def test_grant_opens_query_and_detail_for_that_member_only(self) -> None:
        create_grant(
            self.db,
            member_id="youth-1",
            rating_key="film-over",
            granted_by="owner-1",
            settings=self.settings,
        )
        youth = self._registry()
        payload = json.loads(await youth.execute("query_library", {"query": "Night"}))
        opened = next(item for item in payload["items"] if item.get("title") == "Night Harbor")
        self.assertFalse(opened.get("locked"))
        self.assertIn("Drama", opened.get("genres") or [])
        detail = json.loads(
            await youth.execute(
                "get_title_detail",
                {"media_type": "movie", "rating_key": "film-over"},
            )
        )
        self.assertNotIn("error", detail)
        self.assertEqual(detail.get("title"), "Night Harbor")

        from projectionist.agent.tools import ToolRegistry as Registry

        other = Registry(
            self.db,
            self.settings,
            "default",
            user_id="youth-2",
            is_youth=True,
        )
        closed = json.loads(await other.execute("query_library", {"query": "Night"}))
        stub = next(item for item in closed["items"] if item.get("title") == "Night Harbor")
        self.assertTrue(stub.get("locked"))
        self.assertNotIn("Drama", stub.get("genres") or [])


if __name__ == "__main__":
    unittest.main()
