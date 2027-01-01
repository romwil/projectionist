"""The library's facts, people and pictures come from Plex, not TMDB."""

from __future__ import annotations

import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from projectionist.connectors.plex import PlexClient
from projectionist.library.db import Database
from projectionist.media_server.plex import PlexServer
from projectionist.library.sync import _enrich_plex_item, _enrichment_still_fresh

FILM = """
<MediaContainer><Video ratingKey="11" title="Example Film" year="1999" summary="A plot."
 tagline="A line." studio="Example Pictures" contentRating="PG" duration="6000000"
 thumb="/library/metadata/11/thumb/5" art="/library/metadata/11/art/5" audienceRating="8.1"
 audienceRatingImage="rottentomatoes://image.rating.upright" originallyAvailableAt="1999-03-31">
 <Guid id="tmdb://7"/><Guid id="imdb://tt0000007"/>
 <Genre tag="Drama"/><Country tag="France"/><Collection tag="Example Collection"/>
 <Director tag="Pat Example" id="1" tagKey="aaaa" thumb="https://metadata-static.plex.tv/people/a.jpg"/>
 <Writer tag="Sam Example" id="2" tagKey="bbbb"/>
 <Producer tag="Lee Example" id="4" tagKey="dddd"/>
 <Role tag="Alex Example" id="3" tagKey="cccc" role="The Pilot" thumb="https://image.tmdb.org/t/p/x.jpg"/>
 <Role tag="Pat Example" id="1" tagKey="aaaa" role="Waiter"/>
</Video></MediaContainer>"""

SERVER = PlexServer(PlexClient("http://plex.test", "secret"))


def film(xml: str = FILM, media_type: str = "movie"):
    return PlexClient("http://plex.test", "secret")._parse_video(ET.fromstring(xml)[0], media_type, complete=True)


def enriched(item, stored=None):
    outcome = _enrich_plex_item(item, SERVER, set(), {}, stored)
    assert outcome.status == "ok", outcome.error
    return outcome.row


class FactsFromPlexTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(Path(folder.name) / "library.db")

    def test_a_film_is_filled_from_plex(self) -> None:
        row = enriched(film())
        self.assertEqual(row["tagline"], "A line.")
        self.assertEqual(row["production_companies"], ["Example Pictures"])
        self.assertEqual(row["countries"], ["France"])
        self.assertEqual(row["release_date"], "1999-03-31")
        self.assertEqual(row["collection_name"], "Example Collection")
        self.assertEqual(row["vote_average"], 8.1)
        self.assertEqual(row["directors"], ["Pat Example"])
        self.assertEqual(row["cast"], ["Alex Example", "Pat Example"])

    def test_no_address_holds_the_servers_token(self) -> None:
        row = enriched(film())
        self.assertEqual(row["poster_url"], "plex:/library/metadata/11/thumb/5")
        self.assertEqual(row["backdrop_url"], "plex:/library/metadata/11/art/5")
        self.assertNotIn("secret", json.dumps(row))

    def test_a_rating_that_came_from_tmdb_is_left_out(self) -> None:
        item = film(FILM.replace("rottentomatoes://image.rating.upright", "themoviedb://image.rating"))
        self.assertIsNone(enriched(item)["vote_average"])

    def test_people_have_jobs_and_photos(self) -> None:
        item_id = self.db.upsert_library_item(enriched(film()))
        people = {(row["name"], row["job"], row["character"]): row for row in self.db.list_credits_for_item(item_id)}
        self.assertIn(("Pat Example", "Director", ""), people)
        self.assertIn(("Sam Example", "Writer", ""), people)
        self.assertIn(("Lee Example", "Producer", ""), people)
        self.assertIn(("Alex Example", "Actor", "The Pilot"), people)
        director = people[("Pat Example", "Director", "")]
        self.assertEqual(director["profile_url"], "https://metadata-static.plex.tv/people/a.jpg")
        self.assertEqual(director["person_id"], people[("Pat Example", "Actor", "Waiter")]["person_id"])
        self.assertEqual(people[("Alex Example", "Actor", "The Pilot")]["profile_url"], "")
        self.assertIsNone(director["tmdb_person_id"])

    def test_titles_and_people_are_known_to_each_service_by_its_own_id(self) -> None:
        item_id = self.db.upsert_library_item(enriched(film()))
        self.assertEqual(self.db.external_ids("title", item_id), {"plex": "11", "tmdb": "7", "imdb": "tt0000007"})
        person = next(c for c in self.db.list_credits_for_item(item_id) if c["job"] == "Director")
        self.assertEqual(self.db.external_ids("person", person["person_id"]), {"plex": "aaaa"})
        self.db.upsert_library_item(enriched(film()))
        with self.db.connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM people").fetchone()[0], 4)
            conn.execute("DELETE FROM library_items")
        self.assertEqual(self.db.external_ids("title", item_id), {})

    def test_a_name_finds_the_person_who_has_titles(self) -> None:
        from projectionist.journey.exploration import _find_person_by_name

        with self.db.connect() as conn:
            conn.execute("INSERT INTO people (tmdb_person_id, name, created_at) VALUES (5, 'Pat Example', 1)")
        self.db.upsert_library_item(enriched(film()))
        found = _find_person_by_name(self.db, "Pat Example")
        self.assertIsNone(found["tmdb_person_id"])

    def test_the_server_adds_its_key_only_when_fetching_a_picture(self) -> None:
        from projectionist.config_store import Settings
        from projectionist.library.art_egress import plan_art_fetch

        settings = Settings(plex_url="http://plex.test:32400", plex_token="secret")
        plan = plan_art_fetch("plex:/library/metadata/11/thumb/5", settings)
        self.assertEqual(plan.url, "http://plex.test:32400/library/metadata/11/thumb/5")
        self.assertEqual(plan.headers["X-Plex-Token"], "secret")
        self.assertIsNone(plan_art_fetch("plex:/etc/passwd", settings))
        self.assertIsNone(plan_art_fetch("plex://evil.test/library/x", settings))

    def test_a_title_the_listing_only_half_describes_keeps_its_facts(self) -> None:
        self.db.upsert_library_item(enriched(film()))
        stored = self.db.library_item_by_rating_key("11")
        thin = film()
        thin.complete, thin.tagline, thin.people = False, "", []
        with patch("projectionist.library.sync._refresh_turn", return_value=True):
            self.assertEqual(enriched(thin, stored)["tagline"], "A line.")

    def test_values_that_came_from_tmdb_are_replaced(self) -> None:
        old = {
            "rating_key": "11", "media_type": "movie", "title": "Example Film", "year": 1999,
            "summary": "A plot.", "tmdb_id": 7, "tagline": "Old line", "tmdb_overview": "Old text",
            "vote_average": 6.6, "keywords": ["old word"], "status": "Released", "networks": ["Old"],
            "collection_name": "Old Collection", "tmdb_collection_id": 3, "original_language": "en",
            "poster_url": "https://image.tmdb.org/t/p/w500/x.jpg",
            "structured_credits": [{"tmdb_person_id": 9, "name": "Old Person", "job": "Actor"}],
        }
        self.db.upsert_library_item(old)
        stored = self.db.library_item_by_rating_key("11")
        self.assertFalse(_enrichment_still_fresh(film(), stored))
        bare = film(FILM.replace('tagline="A line."', "").replace('<Collection tag="Example Collection"/>', "")
                    .replace('audienceRating="8.1"', ""))
        item_id = self.db.upsert_library_item(enriched(bare, stored))
        row = self.db.library_item_by_id(item_id)
        for field in ("tagline", "tmdb_overview", "collection_name", "status"):
            self.assertEqual(row[field] or "", "", field)
        self.assertIsNone(row["vote_average"])
        self.assertIsNone(row["tmdb_collection_id"])
        self.assertEqual(row["networks"], "[]")
        # Wikidata is asked for these later. Until it answers, the old ones are better than none.
        self.assertEqual((row["keywords"], row["original_language"]), ('["old word"]', "en"))
        self.assertNotIn("tmdb", row["poster_url"])
        self.assertNotIn("Old Person", [c["name"] for c in self.db.list_credits_for_item(item_id)])

    def test_facts_added_later_from_elsewhere_are_kept(self) -> None:
        item_id = self.db.upsert_library_item(enriched(film()))
        with self.db.connect() as conn:
            conn.execute("UPDATE library_items SET keywords = '[\"desert\"]', original_language = 'fr'")
        stored = self.db.library_item_by_id(item_id)
        self.db.upsert_library_item(enriched(film(), stored))
        row = self.db.library_item_by_id(item_id)
        self.assertEqual((row["keywords"], row["original_language"]), ('["desert"]', "fr"))

    def _old_person(self, rating_key: str, *people) -> dict:
        """A title as versions that used TMDB wrote it; returns our number for each name."""
        item = self.db.upsert_library_item({
            "rating_key": rating_key, "media_type": "movie", "title": "Old Film", "year": 1999,
            "structured_credits": [{"tmdb_person_id": n, "name": name, "job": job} for n, name, job in people],
        })
        return {c["name"]: c["person_id"] for c in self.db.list_credits_for_item(item)}

    def _people_on(self, rating_key: str) -> dict:
        item = self.db.library_item_by_rating_key(rating_key)["id"]
        return {c["name"]: (c["person_id"], c["tmdb_person_id"]) for c in self.db.list_credits_for_item(item)}

    def test_someone_known_by_an_older_number_stays_the_same_person(self) -> None:
        old = self._old_person("11", (9, "pat example", "Director"), (10, "Alex Example", "Actor"))
        self.db.upsert_library_item(enriched(film()))
        now = self._people_on("11")
        self.assertEqual(now["Pat Example"], (old["pat example"], 9))
        self.assertEqual(now["Alex Example"], (old["Alex Example"], 10))
        self.assertEqual(self.db.external_ids("person", old["pat example"]), {"plex": "aaaa"})

    def test_the_older_number_is_found_even_when_another_title_was_read_first(self) -> None:
        old = self._old_person("11", (9, "Pat Example", "Director"))
        self.db.upsert_library_item({**enriched(film()), "rating_key": "12", "tmdb_id": 8})
        self.assertNotEqual(self._people_on("12")["Pat Example"][0], old["Pat Example"])
        self.db.upsert_library_item(enriched(film()))
        for key in ("11", "12"):
            self.assertEqual(self._people_on(key)["Pat Example"], (old["Pat Example"], 9))
        with self.db.connect() as conn:
            names = [r["name"] for r in conn.execute("SELECT name FROM people")]
        self.assertEqual(names.count("Pat Example"), 1)

    def test_two_people_with_one_name_on_a_title_are_not_guessed_at(self) -> None:
        old = self._old_person("11", (9, "Pat Example", "Director"), (10, "Pat Example", "Actor"))
        self.db.upsert_library_item(enriched(film()))
        self.assertNotIn(self._people_on("11")["Pat Example"][0], old.values())
        self.assertIsNone(self._people_on("11")["Pat Example"][1])

    def test_two_namesakes_on_the_media_server_stay_two_people(self) -> None:
        old = self._old_person("11", (9, "Pat Example", "Director"))
        self.db.upsert_library_item(enriched(film(FILM.replace('tag="Alex Example"', 'tag="Pat Example"'))))
        item = self.db.library_item_by_rating_key("11")["id"]
        pats = {c["person_id"] for c in self.db.list_credits_for_item(item) if c["name"] == "Pat Example"}
        self.assertEqual(len(pats), 2)
        self.assertNotIn(old["Pat Example"], pats)

    def test_an_old_composer_stays_until_wikidata_is_asked(self) -> None:
        self._old_person("11", (9, "Kim Example", "Original Music Composer"), (10, "Gone Example", "Editor"))
        self.db.upsert_library_item(enriched(film()))
        people = self._people_on("11")
        self.assertIn("Kim Example", people)
        self.assertNotIn("Gone Example", people)

    def test_an_unchanged_title_is_not_read_again(self) -> None:
        self.db.upsert_library_item(enriched(film()))
        stored = self.db.library_item_by_rating_key("11")
        with patch("projectionist.library.sync._refresh_turn", return_value=False):
            self.assertTrue(_enrichment_still_fresh(film(), stored))

    def test_a_series_gets_its_state_from_sonarr(self) -> None:
        xml = FILM.replace("Video", "Directory").replace('<Guid id="tmdb://7"/>', '<Guid id="tvdb://70"/>')
        item = film(xml, "show")
        sonarr = {70: {"status": "ended", "network": "Example TV", "last_aired": "2004-05-06"}}
        row = _enrich_plex_item(item, SERVER, set(), sonarr, None).row
        self.assertEqual((row["status"], row["networks"], row["last_air_date"]), ("Ended", ["Example TV"], "2004-05-06"))
        self.assertEqual(row["first_air_date"], "1999-03-31")
        self.assertTrue(row["in_sonarr"])

    def test_full_details_are_read_in_groups(self) -> None:
        asked = []

        def answer(path):
            asked.append(path)
            return ET.fromstring(FILM)

        plex = PlexClient("http://plex.test", "secret")
        with patch.object(plex, "_request_xml", side_effect=answer):
            found = plex.full_details([str(n) for n in range(1, 61)])
        self.assertEqual(len(asked), 2)
        self.assertEqual(found["11"].tagline, "A line.")


class PeopleMoveOverTests(unittest.TestCase):
    def test_old_people_and_their_credits_survive_the_upgrade(self) -> None:
        from projectionist.library.db.migrations import _people_from_plex

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "library.db")
            with db.connect() as conn:
                conn.executescript(
                    """
                    DROP TABLE credits; DROP TABLE people;
                    CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT,
                        tmdb_person_id INTEGER NOT NULL UNIQUE, name TEXT NOT NULL,
                        profile_url TEXT DEFAULT '', created_at REAL NOT NULL);
                    CREATE TABLE credits (item_id INTEGER NOT NULL, person_id INTEGER NOT NULL,
                        department TEXT NOT NULL DEFAULT '', job TEXT NOT NULL DEFAULT '',
                        character TEXT NOT NULL DEFAULT '', billing_order INTEGER DEFAULT 0,
                        PRIMARY KEY (item_id, person_id, department, job, character),
                        FOREIGN KEY(item_id) REFERENCES library_items(id) ON DELETE CASCADE,
                        FOREIGN KEY(person_id) REFERENCES people(id) ON DELETE CASCADE);
                    """
                )
                conn.execute("INSERT INTO people VALUES (5, 9, 'Old Person', '', 1.0)")
            item = db.upsert_library_item({"rating_key": "1", "media_type": "movie", "title": "Film", "year": 1})
            with db.connect() as conn:
                conn.execute("INSERT INTO credits VALUES (?, 5, 'Acting', 'Actor', 'X', 0)", (item,))
            with db.connect() as conn:
                _people_from_plex(db, conn)
                _people_from_plex(db, conn)
            self.assertEqual([c["name"] for c in db.list_credits_for_item(item)], ["Old Person"])
            self.assertEqual(db.external_ids("title", item), {"plex": "1"})


if __name__ == "__main__":
    unittest.main()
