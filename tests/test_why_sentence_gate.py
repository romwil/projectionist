"""A "why" reaches a card only when it reads as a sentence (PRD-001, UX-012, EXP-004)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.library.db import Database
from projectionist.library.feeds import feed_for_you
from projectionist.library.plot_kinship import (
    checkable_plot_sentence,
    honest_plot_link,
    member_facing_why,
    readable_why,
    specific_plot_link,
)
from projectionist.notifications.recommendation_reasons import watched_bridge
from tests.test_household_bridges import _explainable_neighbor, _insert_completion, _title

# Wikipedia-style production history: the phrases the review saw on QA.
PRODUCTION_SEED = (
    "The series took place in Chicago and was a spin off of an earlier show. "
    "It began airing on a broadcasting company and won a primetime emmy."
)
PRODUCTION_PEER = (
    "The film took place in Ohio as a spin off; it began airing via a "
    "broadcasting company and earned a primetime emmy nomination."
)
# Corpus of reasons the 2026-11-01 walk saw on Explore and Inbox.
BROKEN_REASONS = (
    "both stories turn on a spin off",
    "both stories turn on a took place",
    "both stories turn on a broadcasting company and a began airing",
    "both stories turn on a primetime emmy",
    "both stories turn on",
    "both stories turn on american children",
    "both stories turn on a taking place",
    "worked on",
)
# Live For you junk sampled on production 1.40.1 (2026-11-19).
LIVE_1401_JUNK_TERMS = (
    "million worldwide",
    "third installment",
    "received generally",
    "generally positive",
    "grossed million",
    "best original",
    "american dystopian",
    "science fiction",
    "golden globe",
    "archival footage",
    "covid pandemic",
    "half hour",
    "best shows",
    "mid century",
    "modern audiences",
    "fifth highest",
)
BAKE_PLOT = "Amateur bakers compete around a signature bake inside a failing colony."
RIVAL_PLOT = "Rivals reunite after amateur bakers compete and ruin a signature bake tonight."


class ReadableWhyTests(unittest.TestCase):
    def test_reasons_seen_on_qa_are_refused(self) -> None:
        for reason in BROKEN_REASONS:
            with self.subTest(reason=reason):
                self.assertFalse(readable_why(reason))

    def test_live_1401_junk_terms_never_become_sentences(self) -> None:
        for term in LIVE_1401_JUNK_TERMS:
            with self.subTest(term=term):
                self.assertEqual(checkable_plot_sentence([term]), "")
                self.assertFalse(readable_why(f"They share a {term}."))
                self.assertFalse(readable_why(f"both are about a {term}"))

    def test_real_reasons_pass(self) -> None:
        for reason in (
            "both stories turn on amateur bakers",
            "both stories turn on a haunted house",
            "both stories turn on street racing",
            "Adam McKay is behind both",
            "both belong to The Godfather Collection",
            "They share amateur bakers.",
            "they share a buried treasure",
        ):
            with self.subTest(reason=reason):
                self.assertTrue(readable_why(reason))

    def test_account_handle_prefix_is_refused(self) -> None:
        bad = "qa-owner, You watched Heat (1995); Thief (1981) — they share a buried treasure."
        self.assertFalse(member_facing_why(bad))
        self.assertFalse(readable_why(bad))
        ok = (
            "You finished an episode of Colony Bake-Off (2018); "
            "Covert Kitchen (2019) — they share amateur bakers."
        )
        self.assertTrue(member_facing_why(ok))

    def test_production_history_never_becomes_a_plot_link(self) -> None:
        link = specific_plot_link(
            seed_text=PRODUCTION_SEED, peer_text=PRODUCTION_PEER, shelf_labels=set()
        )
        self.assertIsNone(link)

    def test_stored_junk_link_is_refused_on_read(self) -> None:
        stored = {
            "sentence": "Both stories turn on a took place and a spin off.",
            "terms": ["took place", "spin off", "began airing"],
        }
        self.assertIsNone(honest_plot_link(stored, shelf_labels=set()))

    def test_activity_noun_takes_no_article(self) -> None:
        link = specific_plot_link(
            seed_text="Two brothers join illegal street racing crews across the desert at dawn.",
            peer_text="A cop goes undercover with street racing gangs in the desert city.",
            shelf_labels=set(),
        )
        assert link is not None
        self.assertIn("street racing", link["sentence"])
        self.assertNotIn("a street racing", link["sentence"])

    def test_checkable_plot_uses_share_voice(self) -> None:
        sentence = checkable_plot_sentence(["buried treasure"])
        self.assertEqual(sentence, "They share a buried treasure.")


class WatchedBridgeGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "why.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_person_name_keeps_its_capital(self) -> None:
        seed = _title(self.db, rating_key="rk-a", tmdb_id=1, title="The Big Short", year=2015)
        peer = _title(self.db, rating_key="rk-b", tmdb_id=2, title="Vice", year=2018)
        credit = [
            {
                "tmdb_person_id": 55,
                "name": "Adam McKay",
                "department": "Directing",
                "job": "Director",
                "billing_order": 0,
            }
        ]
        self.db.upsert_credits_for_item(seed, credit)
        self.db.upsert_credits_for_item(peer, credit)
        seed_row = {"id": seed, "title": "The Big Short", "year": 2015, "seed_source": "completion"}
        peer_row = {"id": peer, "title": "Vice", "year": 2018}
        explanation = watched_bridge(self.db, peer_row, seed_row)
        assert explanation is not None
        self.assertIn("Adam McKay is behind both", explanation["sentence"])

    def test_lowercase_crew_name_is_title_cased(self) -> None:
        seed = _title(self.db, rating_key="rk-a2", tmdb_id=11, title="Seed", year=2015)
        peer = _title(self.db, rating_key="rk-b2", tmdb_id=12, title="Peer", year=2018)
        credit = [
            {
                "tmdb_person_id": 56,
                "name": "brandon Christensen",
                "department": "Directing",
                "job": "Director",
                "billing_order": 0,
            }
        ]
        self.db.upsert_credits_for_item(seed, credit)
        self.db.upsert_credits_for_item(peer, credit)
        explanation = watched_bridge(
            self.db,
            {"id": peer, "title": "Peer", "year": 2018},
            {"id": seed, "title": "Seed", "year": 2015, "seed_source": "completion"},
        )
        assert explanation is not None
        self.assertIn("Brandon Christensen is behind both", explanation["sentence"])
        self.assertNotIn("brandon Christensen", explanation["sentence"])

    def test_plot_phrase_does_not_become_a_reason(self) -> None:
        seed = _title(self.db, rating_key="rk-c", tmdb_id=3, title="Bake Off", summary=BAKE_PLOT)
        peer = _title(self.db, rating_key="rk-d", tmdb_id=4, title="Rivals", summary=RIVAL_PLOT)
        seed_row = {"id": seed, "title": "Bake Off", "year": 2015, "summary": BAKE_PLOT}
        peer_row = {"id": peer, "title": "Rivals", "year": 2015, "summary": RIVAL_PLOT}
        explanation = watched_bridge(self.db, peer_row, seed_row)
        self.assertIsNone(explanation)


class RankedLinkTests(unittest.TestCase):
    """Production pairs that only share a plot phrase get no reason sentence."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "ranked.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_golden_bad_pairs_have_no_share_sentence(self) -> None:
        pairs = (
            ("Example Seed Film", 1988, "Example Peer Film", 1998, "video games"),
            ("Family Guy", 1999, "Madden", 2026, "a super bowl"),
            ("Left", 1990, "Right", 1991, "a small town"),
            ("Commercial", 2001, "Spot", 2002, "commercial"),
            ("Variety", 1965, "Hour", 1966, "a live variety"),
        )
        for index, (seed_title, seed_year, peer_title, peer_year, phrase) in enumerate(pairs):
            summary = f"The story keeps returning to {phrase} in the middle of the plot."
            seed = _title(
                self.db,
                rating_key=f"bad-seed-{index}",
                tmdb_id=500 + index,
                title=seed_title,
                year=seed_year,
                summary=summary,
            )
            peer = _title(
                self.db,
                rating_key=f"bad-peer-{index}",
                tmdb_id=600 + index,
                title=peer_title,
                year=peer_year,
                summary=summary,
            )
            explanation = watched_bridge(
                self.db,
                {"id": peer, "title": peer_title, "year": peer_year, "summary": summary},
                {
                    "id": seed,
                    "title": seed_title,
                    "year": seed_year,
                    "summary": summary,
                    "seed_source": "completion",
                },
            )
            self.assertIsNone(explanation, phrase)

    def test_same_collection_outranks_a_shared_phrase(self) -> None:
        summary = "Both plots mention a small town and nothing else in common."
        seed = _title(
            self.db,
            rating_key="col-seed",
            tmdb_id=701,
            title="Heat",
            year=1995,
            summary=summary,
        )
        peer = _title(
            self.db,
            rating_key="col-peer",
            tmdb_id=702,
            title="Thief",
            year=1981,
            summary=summary,
        )
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE library_items SET tmdb_collection_id = ?, collection_name = ? WHERE id IN (?, ?)",
                (42, "Mann", seed, peer),
            )
        explanation = watched_bridge(
            self.db,
            {
                "id": peer,
                "title": "Thief",
                "year": 1981,
                "summary": summary,
                "tmdb_collection_id": 42,
                "collection_name": "Mann",
            },
            {
                "id": seed,
                "title": "Heat",
                "year": 1995,
                "summary": summary,
                "tmdb_collection_id": 42,
                "collection_name": "Mann",
                "seed_source": "completion",
            },
        )
        assert explanation is not None
        self.assertEqual(explanation["evidence"]["link_kind"], "collection")
        self.assertIn("both belong to Mann", explanation["sentence"])
        self.assertNotIn("share", explanation["sentence"].casefold())

    def test_shared_lead_is_named(self) -> None:
        seed = _title(self.db, rating_key="cast-seed", tmdb_id=801, title="Example Seed Film", year=1988)
        peer = _title(self.db, rating_key="cast-peer", tmdb_id=802, title="Batman", year=1989)
        credit = [
            {
                "tmdb_person_id": 90,
                "name": "Michael Keaton",
                "department": "Acting",
                "job": "Actor",
                "billing_order": 0,
            }
        ]
        self.db.upsert_credits_for_item(seed, credit)
        self.db.upsert_credits_for_item(peer, credit)
        explanation = watched_bridge(
            self.db,
            {"id": peer, "title": "Batman", "year": 1989},
            {"id": seed, "title": "Example Seed Film", "year": 1988, "seed_source": "completion"},
        )
        assert explanation is not None
        self.assertEqual(explanation["evidence"]["link_kind"], "shared_cast")
        self.assertIn("Michael Keaton leads both", explanation["sentence"])
        self.assertNotIn("share", explanation["sentence"].casefold())


class ForYouRailTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "rail.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_production_history_peer_gets_no_card(self) -> None:
        seed = _title(
            self.db, rating_key="rk-seed", tmdb_id=10, title="Seed Show", summary=PRODUCTION_SEED
        )
        peer = _title(
            self.db, rating_key="rk-peer", tmdb_id=11, title="Peer Film", summary=PRODUCTION_PEER
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, 0.9, 0.7, 1, ?)
                """,
                (
                    seed,
                    peer,
                    '{"sentence":"Both stories turn on a took place.","terms":["took place"]}',
                ),
            )
        _insert_completion(
            self.db, user_id="will", rating_key="rk-seed", completed_at_ms=1_700_000_000_000
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])

    def test_one_seed_explains_at_most_two_of_eight_cards(self) -> None:
        seed_a = _title(self.db, rating_key="rk-sa", tmdb_id=100, title="Seed A", summary=BAKE_PLOT)
        seed_b = _title(self.db, rating_key="rk-sb", tmdb_id=101, title="Seed B", summary=BAKE_PLOT)
        for index in range(6):
            peer = _title(
                self.db,
                rating_key=f"rk-p{index}",
                tmdb_id=200 + index,
                title=f"Peer {index}",
                summary=RIVAL_PLOT,
            )
            _explainable_neighbor(self.db, seed_a, peer, seed_text=BAKE_PLOT, peer_text=RIVAL_PLOT)
            _explainable_neighbor(self.db, seed_b, peer, seed_text=BAKE_PLOT, peer_text=RIVAL_PLOT)
        _insert_completion(
            self.db, user_id="will", rating_key="rk-sa", completed_at_ms=1_700_000_000_000
        )
        _insert_completion(
            self.db, user_id="will", rating_key="rk-sb", completed_at_ms=1_700_000_100_000
        )
        feed = feed_for_you(self.db, limit=8)
        per_seed: dict[int, int] = {}
        for item in feed["items"]:
            for seed_id in (item.get("explanation") or {}).get("seed_ids") or []:
                per_seed[int(seed_id)] = per_seed.get(int(seed_id), 0) + 1
        self.assertEqual(len(feed["items"]), 4)
        self.assertLessEqual(per_seed.get(seed_a, 0), 2)
        self.assertLessEqual(per_seed.get(seed_b, 0), 2)


if __name__ == "__main__":
    unittest.main()
