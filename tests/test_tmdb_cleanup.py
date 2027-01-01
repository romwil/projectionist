"""What older versions kept from TMDB goes, once the owner has said yes."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

from projectionist.config_store import Settings
from projectionist.library import tmdb_cleanup
from projectionist.library.db import Database
from projectionist.library.db.migrations import _tmdb_leftovers
from projectionist.scheduler.tasks import tmdb_cleanup as job
from projectionist.web.owner_ops import build_owner_ops_overview
from tests.test_phase6_owner_ops import _Household

PICTURE = "https://image.tmdb.org/t/p/w500/abc.jpg"
NOW = time.time()
OLD = NOW - 200 * 86400


class TmdbCleanupTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.db = Database(self.data / "t.db")
        self.item = self.db.upsert_library_item(
            {"rating_key": "1", "media_type": "movie", "title": "Example Film", "year": 1949, "tmdb_id": 7}
        )

    def sql(self, statement, *args):
        with self.db.connect() as conn:
            return conn.execute(statement, args).fetchall()

    def switch(self) -> None:
        """The library as it stands was written by a version that used TMDB."""
        with self.db.connect() as conn:
            _tmdb_leftovers(self.db, conn)

    def person(self, name: str, *, tmdb=None, photo="", credited=False) -> int:
        self.sql(
            "INSERT INTO people (tmdb_person_id, name, profile_url, created_at) VALUES (?, ?, ?, ?)",
            tmdb, name, photo, OLD,
        )
        number = self.sql("SELECT id FROM people WHERE name = ?", name)[0]["id"]
        if credited:
            self.sql("INSERT INTO credits (item_id, person_id, job) VALUES (?, ?, 'Director')", self.item, number)
        return number

    def message(self, blocks) -> None:
        self.sql("INSERT INTO chat_sessions (id, created_at, updated_at) VALUES ('s', 1, 1)")
        self.sql(
            "INSERT INTO chat_messages (id, session_id, role, blocks_json, created_at) VALUES ('m', 's', 'a', ?, 1)",
            json.dumps(blocks),
        )

    def blocks(self):
        return json.loads(self.sql("SELECT blocks_json FROM chat_messages")[0]["blocks_json"])

    def clean(self):
        tmdb_cleanup.approve(self.db)
        return tmdb_cleanup.clean(self.db, self.data)

    def counts(self):
        return {kind["id"]: kind["count"] for kind in tmdb_cleanup.holdings(self.db, self.data)["kinds"]}

    def test_a_new_library_has_nothing_to_clean(self) -> None:
        self.assertFalse(tmdb_cleanup.holdings(self.db, self.data)["needs_owner"])

    def test_nothing_goes_before_the_owner_says_yes(self) -> None:
        self.person("Unused", tmdb=5)
        self.switch()
        result = asyncio.run(job.run(self.db, Settings(), lambda: False, self.data))
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(len(self.sql("SELECT 1 FROM people")), 1)
        held = tmdb_cleanup.holdings(self.db, self.data)
        self.assertTrue(held["needs_owner"])
        self.assertEqual(self.counts()["people"], 1)
        self.assertAlmostEqual(held["oldest"], OLD, delta=1)

    def test_people_no_title_names_go_and_the_rest_stay(self) -> None:
        self.person("Unused", tmdb=5)
        self.person("Credited", tmdb=6, photo=PICTURE, credited=True)
        self.person("From the media server")
        self.switch()
        self.clean()
        self.assertEqual(
            [(row["name"], row["profile_url"]) for row in self.sql("SELECT name, profile_url FROM people ORDER BY id")],
            [("Credited", ""), ("From the media server", "")],
        )

    def test_a_kept_picture_address_becomes_our_own(self) -> None:
        self.message(
            [{"type": "title_cards", "payload": {"items": [
                {"title": "A", "media_type": "movie", "tmdb_id": 7, "poster_url": PICTURE, "backdrop_url": PICTURE,
                 "overview": "TMDB's words", "tagline": "Theirs", "recommendation_reason": "Ours"},
                {"title": "B", "poster_url": "/api/library/art/movie/8?id_type=tmdb&kind=poster", "overview": "Kept"},
                {"title": "Not owned", "media_type": "tv", "tmdb_id": 9, "poster_url": PICTURE},
            ]}}, {"type": "text", "payload": {"text": f"See ![x]({PICTURE}) here"}}]
        )
        self.switch()
        self.clean()
        first, second, outside = self.blocks()[0]["payload"]["items"]
        self.assertEqual(outside["poster_url"], "/api/library/art/show/9?id_type=outside&kind=poster")
        self.assertEqual(first["poster_url"], "/api/library/art/movie/7?id_type=tmdb&kind=poster")
        self.assertEqual(first["backdrop_url"], "/api/library/art/movie/7?id_type=tmdb&kind=backdrop")
        self.assertEqual((first["overview"], first["tagline"]), ("", ""))
        self.assertEqual(first["recommendation_reason"], "Ours")
        self.assertEqual(second["overview"], "Kept")
        self.assertEqual(self.blocks()[1]["payload"]["text"], "See ![x]() here")
        self.assertEqual(self.counts()["pages"], 0)

    def test_a_logline_written_from_tmdb_goes_and_a_new_one_stays(self) -> None:
        self.sql("UPDATE library_items SET llm_logline = 'old'")
        other = self.db.upsert_library_item({"rating_key": "2", "media_type": "movie", "title": "Two"})
        self.switch()
        self.sql("UPDATE library_items SET llm_logline = 'new' WHERE id = ?", other)
        self.clean()
        self.assertEqual(
            [row["llm_logline"] for row in self.sql("SELECT llm_logline FROM library_items ORDER BY id")], ["", "new"]
        )
        self.sql("UPDATE library_items SET llm_logline = 'rewritten' WHERE id = ?", self.item)
        self.clean()
        self.assertEqual(self.sql("SELECT llm_logline FROM library_items WHERE id = ?", self.item)[0][0], "rewritten")

    def test_a_title_waits_for_the_media_server_but_not_for_ever(self) -> None:
        self.sql("UPDATE library_items SET tmdb_overview = 'theirs', keywords = '[\"k\"]', updated_at = ?", NOW)
        self.person("Credited", tmdb=6, credited=True)
        self.switch()
        self.clean()
        self.assertEqual(self.sql("SELECT tmdb_overview FROM library_items")[0][0], "theirs")
        self.assertEqual(self.counts()["titles"], 1)
        self.sql("UPDATE library_items SET updated_at = ?", OLD)
        tmdb_cleanup.clean(self.db, self.data)
        row = self.sql("SELECT title, tmdb_overview, keywords FROM library_items")[0]
        self.assertEqual(tuple(row), ("Example Film", "", "[]"))
        self.assertEqual(self.sql("SELECT 1 FROM credits"), [])

    def test_what_waits_for_wikidata_does_not_wait_for_ever(self) -> None:
        self.sql("UPDATE library_items SET facts_from = 'plex', original_language = 'en'")
        self.person("Director", tmdb=6, credited=True)
        self.person("Composer", tmdb=7, credited=True)
        self.sql("UPDATE credits SET job = 'Original Music Composer' WHERE person_id = "
                 "(SELECT id FROM people WHERE name = 'Composer')")
        self.switch()
        self.clean()
        self.assertEqual(self.counts()["titles"], 1)
        self.assertEqual(self.sql("SELECT original_language FROM library_items")[0][0], "en")
        kept = json.loads(self.db.get_config(tmdb_cleanup.STATE_KEY))
        self.db.set_config(tmdb_cleanup.STATE_KEY, json.dumps({**kept, "since": OLD + 1}))
        tmdb_cleanup.clean(self.db, self.data)
        self.assertEqual(self.counts()["titles"], 0)
        self.assertEqual(self.sql("SELECT original_language FROM library_items")[0][0], "")
        self.assertEqual([r["job"] for r in self.sql("SELECT job FROM credits")], ["Director"])

    def test_research_notes_from_tmdb_go_and_later_ones_stay(self) -> None:
        self.sql("INSERT INTO memory_entities (id, entity_type, name, created_at, updated_at) "
                 "VALUES ('e', 'person', 'Pat', 1, 1)")
        for key, when in (("old", OLD), ("new", time.time() + 60)):
            self.sql("INSERT INTO memory_snapshots VALUES (?, 'e', '{\"tmdb_id\": 7}', '[\"tmdb\"]', ?, ?)", key, when, when)
        self.sql("INSERT INTO memory_relations VALUES ('r', 'e', 'e', 'x', 'old', 1)")
        self.switch()
        self.clean()
        self.assertEqual([row["id"] for row in self.sql("SELECT id FROM memory_snapshots")], ["new"])
        self.assertIsNone(self.sql("SELECT snapshot_id FROM memory_relations")[0][0])

    def test_kept_pictures_go_and_later_ones_stay_five_months(self) -> None:
        folder = self.data / "library-art-cache"
        folder.mkdir()
        self.switch()
        for name, stored in (("before", NOW - 86400), ("after", time.time() + 60)):
            (folder / f"{name}.jpg").write_bytes(b"x")
            (folder / f"{name}.meta.json").write_text(json.dumps({"stored_at": stored, "body": f"{name}.jpg"}))
        self.clean()
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["after.jpg", "after.meta.json"])
        tmdb_cleanup.clean(self.db, self.data, now=NOW + 151 * 86400)
        self.assertEqual(list(folder.iterdir()), [])


class TmdbCleanupRouteTests(_Household):
    def setUp(self) -> None:
        super().setUp()
        self.db = Database(self.data_dir / "projectionist.db")
        self.db.upsert_library_item({"rating_key": "1", "media_type": "movie", "title": "Example Film"})
        with self.db.connect() as conn:
            _tmdb_leftovers(self.db, conn)

    def _asked(self) -> bool:
        overview = build_owner_ops_overview(self.db, Settings(), self.data_dir, None)
        return any(row["id"] == "tmdb-data" for row in overview["needs_attention"])

    def test_a_save_that_leaves_the_tmdb_switch_out_keeps_it(self) -> None:
        client = self._client_for("owner")
        path = self.data_dir / "settings.json"
        for sent, on in (({"tmdb_enabled": True}, True), ({"tv_page_size": 60}, True), ({"tmdb_enabled": False}, False)):
            answer = client.put("/api/settings", json=sent)
            self.assertEqual(answer.status_code, 200, answer.text)
            self.assertEqual(Settings.load(path).tmdb_enabled, on, sent)

    def test_the_owner_is_asked_once_and_must_confirm(self) -> None:
        client = self._client_for("owner")
        self.assertTrue(self._asked())
        self.assertTrue(client.get("/api/admin/tmdb-data").json()["needs_owner"])
        self.assertEqual(client.post("/api/admin/tmdb-data/delete", json={"confirm": False}).status_code, 400)
        self.assertTrue(tmdb_cleanup.needs_owner(self.db))
        answer = client.post("/api/admin/tmdb-data/delete", json={"confirm": True})
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertFalse(answer.json()["needs_owner"])
        self.assertFalse(self._asked())

    def test_members_cannot_see_or_delete_it(self) -> None:
        client = self._client_for("member")
        self.assertEqual(client.get("/api/admin/tmdb-data").status_code, 403)
        self.assertEqual(client.post("/api/admin/tmdb-data/delete", json={"confirm": True}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
