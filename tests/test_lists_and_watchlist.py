"""Tests for 11j Lists & Watchlist contract: sharing, reorder, curator copy-on-edit, youth gate."""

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


class ListsAndWatchlistContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._env_backup = {
            k: os.environ.get(k)
            for k in (
                "DATA_DIR",
                "PROJECTIONIST_SKIP_DOTENV",
                "LLM_PROVIDER",
                "PROJECTIONIST_SESSION_SECRET",
                "PROJECTIONIST_SETUP_STATE",
            )
        }
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-lists-contract-secret"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        Path(self._tmpdir.name, "settings.json").write_text(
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
        self.app_mod = app_mod
        self.db = jobs.get_job_manager().db

        pw = _hash_password("correct-horse")
        self.db.create_local_user(
            user_id="user-owner",
            display_name="Owner One",
            password_hash=pw,
            role="owner",
            email="owner@example.test",
        )
        self.db.create_local_user(
            user_id="user-sam",
            display_name="Sam",
            password_hash=pw,
            role="member",
            email="sam@example.test",
        )
        self.db.create_local_user(
            user_id="user-jules",
            display_name="Jules",
            password_hash=pw,
            role="member",
            email="jules@example.test",
        )
        self.db.create_local_user(
            user_id="user-kid",
            display_name="Kid",
            password_hash=pw,
            role="member",
            email="kid@example.test",
        )
        self.db.set_user_youth("user-kid", True)

        # Seed synthetic placeholder library items with ratings and runtimes.
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO library_items (
                    rating_key, media_type, title, year, tmdb_id,
                    runtime_minutes, content_rating, poster_url, updated_at
                ) VALUES
                    ('rk-1', 'movie', 'Placeholder Feature One', 1998, 900001, 110, 'PG', '/api/media/poster/rk-1', 1.0),
                    ('rk-2', 'movie', 'Placeholder Feature Two', 2004, 900002, 125, 'PG-13', '/api/media/poster/rk-2', 1.0),
                    ('rk-3', 'movie', 'Placeholder Mature Title', 2011, 900003, 140, 'R', '/api/media/poster/rk-3', 1.0),
                    ('rk-4', 'movie', 'Placeholder Unrated Title', 2019, 900004, 95, '', '/api/media/poster/rk-4', 1.0)
                """
            )

        self.owner = self._login("Owner One")
        self.sam = self._login("Sam")
        self.jules = self._login("Jules")
        self.kid = self._login("Kid")

    def tearDown(self) -> None:
        clear_rate_limits()
        for k, v in self._env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmpdir.cleanup()

    def _login(self, username: str) -> TestClient:
        from tests.totp_login import finish_sign_in_code

        clear_rate_limits()
        client = TestClient(self.app_mod.app)
        resp = client.post(
            "/api/auth/local/login",
            json={"username": username, "password": "correct-horse"},
        )
        resp = finish_sign_in_code(client, resp, username, "correct-horse")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn(SESSION_COOKIE_NAME, client.cookies)
        return client

    def test_enriched_fields_and_reorder_and_sharing_authz(self) -> None:
        create = self.owner.post(
            "/api/lists",
            json={"name": "Weekend Picks", "description": "Three placeholder films"},
        )
        self.assertEqual(create.status_code, 200, create.text)
        created = create.json()
        list_id = created["id"]
        self.assertEqual(created["source"], "mine")
        self.assertEqual(created["owner"]["name"], "Owner One")
        self.assertTrue(created["is_owner"])
        self.assertTrue(created["can_edit"])

        a = self.owner.post(
            f"/api/lists/{list_id}/items",
            json={
                "tmdb_id": 900001,
                "media_type": "movie",
                "title": "Placeholder Feature One",
                "note": "Start here",
            },
        ).json()
        b = self.owner.post(
            f"/api/lists/{list_id}/items",
            json={
                "tmdb_id": 900002,
                "media_type": "movie",
                "title": "Placeholder Feature Two",
            },
        ).json()
        c = self.owner.post(
            f"/api/lists/{list_id}/items",
            json={
                "tmdb_id": 900003,
                "media_type": "movie",
                "title": "Placeholder Mature Title",
            },
        ).json()

        detail = self.owner.get(f"/api/lists/{list_id}").json()
        self.assertEqual(detail["item_count"], 3)
        self.assertEqual(detail["total_runtime_min"], 375)
        self.assertEqual(detail["total_runtime_ms"], 375 * 60_000)
        self.assertEqual(len(detail["preview_posters"]), 3)
        self.assertEqual(detail["items"][0]["note"], "Start here")
        self.assertEqual(detail["items"][0]["added_by_name"], "Owner One")
        self.assertEqual([i["id"] for i in detail["items"]], [a["id"], b["id"], c["id"]])

        # Unrelated user cannot view, reorder, or share (404).
        self.assertEqual(self.sam.get(f"/api/lists/{list_id}").status_code, 404)
        self.assertEqual(
            self.sam.patch(
                f"/api/lists/{list_id}/items/order", json={"item_ids": [c["id"], a["id"], b["id"]]}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.sam.post(
                f"/api/lists/{list_id}/share", json={"member_id": "user-jules", "can_edit": False}
            ).status_code,
            404,
        )

        # Owner shares read-only with Sam.
        shared = self.owner.post(
            f"/api/lists/{list_id}/share",
            json={"member_id": "user-sam", "can_edit": False},
        )
        self.assertEqual(shared.status_code, 200, shared.text)
        self.assertEqual(
            shared.json()["shared_with"],
            [{"member_id": "user-sam", "name": "Sam", "can_edit": False}],
        )

        # Sam sees it under source=shared with can_edit=False, cannot reorder or share.
        sam_lists = self.sam.get("/api/lists?source=shared").json()
        self.assertEqual(sam_lists["count"], 1)
        self.assertEqual(sam_lists["items"][0]["id"], list_id)
        self.assertEqual(sam_lists["items"][0]["source"], "shared")
        self.assertFalse(sam_lists["items"][0]["can_edit"])
        self.assertFalse(sam_lists["items"][0]["is_owner"])

        self.assertEqual(
            self.sam.patch(
                f"/api/lists/{list_id}/items/order", json={"item_ids": [c["id"], b["id"], a["id"]]}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.sam.post(
                f"/api/lists/{list_id}/share", json={"member_id": "user-jules", "can_edit": False}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.sam.delete(f"/api/lists/{list_id}/items/{a['id']}").status_code,
            403,
        )

        # Owner upgrades Sam to can_edit=True.
        upgraded = self.owner.post(
            f"/api/lists/{list_id}/share",
            json={"member_id": "user-sam", "can_edit": True},
        )
        self.assertEqual(upgraded.status_code, 200)
        self.assertTrue(upgraded.json()["shared_with"][0]["can_edit"])

        # Sam can now reorder items and edit notes, but STILL cannot share or unshare (owner only!).
        reordered = self.sam.patch(
            f"/api/lists/{list_id}/items/order",
            json={"item_ids": [c["id"], a["id"], b["id"]]},
        )
        self.assertEqual(reordered.status_code, 200, reordered.text)
        self.assertEqual(
            [i["id"] for i in reordered.json()["items"]],
            [c["id"], a["id"], b["id"]],
        )
        # Reload persists new order.
        reloaded = self.owner.get(f"/api/lists/{list_id}").json()
        self.assertEqual(
            [i["id"] for i in reloaded["items"]],
            [c["id"], a["id"], b["id"]],
        )
        # Editor still blocked from sharing or deleting the list.
        self.assertEqual(
            self.sam.post(
                f"/api/lists/{list_id}/share", json={"member_id": "user-jules", "can_edit": False}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.sam.delete(f"/api/lists/{list_id}/share/user-sam").status_code,
            403,
        )
        self.assertEqual(self.sam.delete(f"/api/lists/{list_id}").status_code, 403)

        # Owner unshares Sam; Sam loses access.
        unshared = self.owner.delete(f"/api/lists/{list_id}/share/user-sam")
        self.assertEqual(unshared.status_code, 200)
        self.assertEqual(unshared.json()["shared_with"], [])
        self.assertEqual(self.sam.get(f"/api/lists/{list_id}").status_code, 404)

    def test_curator_list_copy_on_edit(self) -> None:
        create = self.owner.post(
            "/api/lists",
            json={
                "name": "Curator Shelf",
                "description": "Hand-picked placeholder titles",
                "curator_name": "Curator Guide",
            },
        )
        self.assertEqual(create.status_code, 200, create.text)
        orig_id = create.json()["id"]
        self.assertEqual(create.json()["source"], "curator")
        self.assertEqual(create.json()["owner"]["name"], "Curator Guide")

        # Publish so household members see the curator list.
        pub = self.owner.patch(f"/api/lists/{orig_id}", json={"visibility": "published"})
        self.assertEqual(pub.status_code, 200, pub.text)

        # Seed two items directly via DB so original curator list stays pristine.
        item1 = self.db.add_curated_list_item(
            item_id="cur-item-1",
            list_id=orig_id,
            user_id="user-owner",
            tmdb_id=900001,
            tvdb_id=None,
            media_type="movie",
            title="Placeholder Feature One",
            skip_owner_check=True,
        )
        item2 = self.db.add_curated_list_item(
            item_id="cur-item-2",
            list_id=orig_id,
            user_id="user-owner",
            tmdb_id=900002,
            tvdb_id=None,
            media_type="movie",
            title="Placeholder Feature Two",
            skip_owner_check=True,
        )

        # Sam sees it under source=curator.
        sam_curator = self.sam.get("/api/lists?source=curator").json()
        self.assertEqual(sam_curator["count"], 1)
        self.assertEqual(sam_curator["items"][0]["id"], orig_id)
        self.assertEqual(sam_curator["items"][0]["owner"]["name"], "Curator Guide")

        # On first edit (reorder), server copies to Sam's personal list!
        reordered = self.sam.patch(
            f"/api/lists/{orig_id}/items/order",
            json={"item_ids": [item2["id"], item1["id"]]},
        )
        self.assertEqual(reordered.status_code, 200, reordered.text)
        copied = reordered.json()
        self.assertNotEqual(copied["id"], orig_id)
        self.assertEqual(copied["copied_from_list_id"], orig_id)
        self.assertEqual(copied["source"], "mine")
        self.assertTrue(copied["is_owner"])
        self.assertEqual(
            [i["title"] for i in copied["items"]],
            ["Placeholder Feature Two", "Placeholder Feature One"],
        )

        # Original curator list is untouched for Jules!
        jules_orig = self.jules.get(f"/api/lists/{orig_id}").json()
        self.assertEqual(
            [i["title"] for i in jules_orig["items"]],
            ["Placeholder Feature One", "Placeholder Feature Two"],
        )

    def test_youth_filter_applies_to_lists_and_watchlist(self) -> None:
        # Owner creates a list with PG, PG-13, R, and unrated titles, shares with Kid.
        lid = self.owner.post("/api/lists", json={"name": "Family Night"}).json()["id"]
        for tmdb_id, title in [
            (900001, "Placeholder Feature One"),
            (900002, "Placeholder Feature Two"),
            (900003, "Placeholder Mature Title"),
            (900004, "Placeholder Unrated Title"),
        ]:
            self.owner.post(
                f"/api/lists/{lid}/items",
                json={"tmdb_id": tmdb_id, "media_type": "movie", "title": title},
            )
        self.owner.post(
            f"/api/lists/{lid}/share", json={"member_id": "user-kid", "can_edit": False}
        )

        # Kid sees only PG and PG-13 (fail-closed hides R and unrated).
        kid_detail = self.kid.get(f"/api/lists/{lid}").json()
        self.assertEqual(kid_detail["item_count"], 2)
        self.assertEqual(kid_detail["total_runtime_min"], 235)
        self.assertEqual(
            [i["title"] for i in kid_detail["items"]],
            ["Placeholder Feature One", "Placeholder Feature Two"],
        )
        self.assertEqual(
            kid_detail["preview_posters"],
            ["/api/media/poster/rk-1", "/api/media/poster/rk-2"],
        )

        # Watchlist also filters out R and unrated titles for Kid (even when enrich=false).
        for tmdb_id, title in [
            (900001, "Placeholder Feature One"),
            (900003, "Placeholder Mature Title"),
            (900004, "Placeholder Unrated Title"),
        ]:
            self.kid.post(
                "/api/watchlist",
                json={"tmdb_id": tmdb_id, "media_type": "movie", "title": title},
            )
        wl_plain = self.kid.get("/api/watchlist").json()
        self.assertEqual(wl_plain["count"], 1)
        self.assertEqual(wl_plain["items"][0]["title"], "Placeholder Feature One")

        wl_enriched = self.kid.get("/api/watchlist?enrich=true").json()
        self.assertEqual(wl_enriched["count"], 1)
        self.assertEqual(wl_enriched["items"][0]["title"], "Placeholder Feature One")
