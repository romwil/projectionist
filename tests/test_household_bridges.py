"""Release 2 — household bridges: watch/watchlist seeds with watched_bridge why."""

from __future__ import annotations

import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import Optional

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.library.plot_kinship import (
    parse_plot_link_json,
    plot_link_json,
    readable_why,
    specific_plot_link,
)
from projectionist.notifications.newsletters import (
    build_member_newsletter,
    deliver_weekly_newsletters,
)
from projectionist.notifications.nudges import pick_nudge_title
from projectionist.library.feeds import feed_for_you
from projectionist.library.tonight_programme import assemble_tonight_block
from projectionist.notifications.recommendation_reasons import (
    bridge_between,
    list_linked_unwatched,
    pick_linked_unwatched,
    watched_bridge,
    watched_library_rows,
)
from projectionist.notifications.whisper import pick_whisper_title
from projectionist.youth.rating_gate import filter_items_for_youth

BAKE_PLOT = "Amateur bakers compete around a signature bake inside a failing colony."
SPY_PLOT = "Rivals reunite after amateur bakers compete and ruin a signature bake tonight."
GRAVITY_PLOT = "Astronauts fight to survive after debris destroys their orbiting shuttle."


def _title(db: Database, **fields) -> int:
    payload = {
        "media_type": "movie",
        "year": 2015,
        "genres": ["Drama"],
        "keywords": [],
        "summary": "",
        "view_count": 0,
    }
    payload.update(fields)
    return db.upsert_library_item(payload)


def _shared_director(db: Database, *item_ids: int, name: str = "Adam McKay", person_id: int = 55) -> None:
    credit = [
        {
            "tmdb_person_id": person_id,
            "name": name,
            "department": "Directing",
            "job": "Director",
            "billing_order": 0,
        }
    ]
    for item_id in item_ids:
        db.upsert_credits_for_item(int(item_id), credit)


def _explainable_neighbor(db: Database, seed_id: int, peer_id: int, *, seed_text: str, peer_text: str) -> None:
    link = specific_plot_link(seed_text=seed_text, peer_text=peer_text, shelf_labels=set())
    link_json = plot_link_json(link) or "{}"
    explainable = 1 if link else 0
    with db.connect() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO item_neighbors
                (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (int(seed_id), int(peer_id), 0.92, 0.8, explainable, link_json),
        )
    if link:
        _shared_director(db, seed_id, peer_id)


def _ensure_user(db: Database, user_id: str) -> None:
    db.upsert_plex_user(
        user_id=user_id,
        display_name=user_id.title(),
        email=f"{user_id}@example.com",
        plex_user_id=f"plex-{user_id}",
        role="member",
    )


def _insert_completion(
    db: Database,
    *,
    user_id: Optional[str],
    rating_key: str,
    completed_at_ms: int,
    media_type: str = "movie",
    parent_rating_key: Optional[str] = None,
) -> None:
    if user_id:
        _ensure_user(db, user_id)
    session_id = f"sess-{uuid.uuid4().hex[:12]}"
    event_id = f"evt-{uuid.uuid4().hex[:12]}"
    completion_id = f"cmp-{uuid.uuid4().hex[:12]}"
    source_user_key = str(user_id or "household")
    now = time.time()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO watch_events (
                id, source, source_event_id, source_event_kind, server_machine_id,
                source_user_key, user_id, rating_key, parent_rating_key, media_type,
                occurred_at_ms, terminal, manual, payload_hash, ingested_at
            ) VALUES (?, 'plex', ?, 'scrobble', 'server', ?, ?, ?, ?, ?, ?, 1, 0, ?, ?)
            """,
            (
                event_id,
                event_id,
                source_user_key,
                user_id,
                rating_key,
                parent_rating_key,
                media_type,
                completed_at_ms,
                f"hash-{event_id}",
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO watch_sessions (
                id, user_id, source_user_key, rating_key, parent_rating_key, media_type,
                started_at_ms, ended_at_ms, first_event_id, last_event_id,
                client_count, event_count, algorithm_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 1, ?, ?)
            """,
            (
                session_id,
                user_id,
                source_user_key,
                rating_key,
                parent_rating_key,
                media_type,
                completed_at_ms - 1000,
                completed_at_ms,
                event_id,
                event_id,
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO watch_completions (
                id, session_id, user_id, rating_key, parent_rating_key, media_type,
                completed_at_ms, confidence, basis, threshold_pct, evidence_event_id,
                algorithm_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'certain', 'threshold', 0.9, ?, 1, ?)
            """,
            (
                completion_id,
                session_id,
                user_id,
                rating_key,
                parent_rating_key,
                media_type,
                completed_at_ms,
                event_id,
                now,
            ),
        )


class HouseholdBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "bridges.db")

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_no_watch_evidence_does_not_invent_because_you_watched(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-bake",
            tmdb_id=1,
            title="Bake Show",
            summary=BAKE_PLOT,
        )
        peer = _title(
            self.db,
            rating_key="rk-spy",
            tmdb_id=2,
            title="Covert Kitchen",
            summary=SPY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        # Neither title has watch ledger, pins, or view_count.
        seeds = watched_library_rows(self.db)
        self.assertEqual(seeds, [])
        self.assertIsNone(pick_linked_unwatched(self.db))
        self.assertIsNone(pick_nudge_title(self.db))
        self.assertIsNone(pick_whisper_title(self.db, user_id="member-1"))

    def test_completion_seed_plus_explainable_peer_cites_seed_title(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-heat",
            tmdb_id=949,
            title="Heat",
            year=1995,
            summary=BAKE_PLOT,
        )
        peer = _title(
            self.db,
            rating_key="rk-thief",
            tmdb_id=11334,
            title="Thief",
            year=1981,
            summary=SPY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-heat",
            completed_at_ms=1_700_000_000_000,
        )

        pick = pick_linked_unwatched(self.db)
        self.assertIsNotNone(pick)
        assert pick is not None
        why = str(pick["why"])
        self.assertIn("Heat", why)
        self.assertIn("Thief", why)
        self.assertIn("adam mckay", why.lower())
        self.assertTrue(why.lower().startswith("you finished"))
        self.assertTrue(why.endswith("."))
        explanation = pick.get("explanation") or {}
        self.assertEqual(explanation.get("kind"), "watched_bridge")
        self.assertEqual(explanation.get("seed_ids"), [seed])
        self.assertEqual(explanation.get("peer_id"), peer)

    def test_high_cosine_without_plot_link_is_excluded(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-bake",
            tmdb_id=1,
            title="Bake Show",
            summary=BAKE_PLOT,
            view_count=1,
            last_viewed_at=1_700_000_000.0,
        )
        noise = _title(
            self.db,
            rating_key="rk-gravity",
            tmdb_id=2,
            title="Gravity",
            summary=GRAVITY_PLOT,
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (seed, noise, 0.99, 0.9, "{}"),
            )
        self.assertIsNone(pick_linked_unwatched(self.db))
        explanation = bridge_between(
            self.db,
            {"id": noise, "title": "Gravity", "year": 2013, "summary": GRAVITY_PLOT},
            {
                "id": seed,
                "title": "Bake Show",
                "year": 2015,
                "summary": BAKE_PLOT,
                "seed_source": "library_view",
            },
        )
        self.assertIsNone(explanation)

    def test_watchlist_pin_uses_pinned_verb(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-heat",
            tmdb_id=949,
            title="Heat",
            year=1995,
            summary=BAKE_PLOT,
        )
        peer = _title(
            self.db,
            rating_key="rk-thief",
            tmdb_id=11334,
            title="Thief",
            year=1981,
            summary=SPY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        self.db.add_watchlist_pin(
            pin_id="pin-heat",
            user_id=None,
            tmdb_id=949,
            tvdb_id=None,
            media_type="movie",
            title="Heat",
            plex_rating_key="rk-heat",
        )
        pick = pick_linked_unwatched(self.db)
        self.assertIsNotNone(pick)
        assert pick is not None
        self.assertTrue(str(pick["why"]).lower().startswith("you pinned"))
        self.assertIn("Heat", pick["why"])

    def test_multi_user_uses_only_the_members_own_completion(self) -> None:
        seed_a = _title(
            self.db,
            rating_key="rk-heat",
            tmdb_id=949,
            title="Heat",
            year=1995,
            summary=BAKE_PLOT,
        )
        peer = _title(
            self.db,
            rating_key="rk-thief",
            tmdb_id=11334,
            title="Thief",
            year=1981,
            summary=SPY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed_a, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        _insert_completion(
            self.db,
            user_id="alice",
            rating_key="rk-heat",
            completed_at_ms=1_700_000_000_000,
        )
        member_pick = pick_linked_unwatched(
            self.db, user_id="alice", multi_user_enabled=True
        )
        self.assertIsNotNone(member_pick)
        assert member_pick is not None
        self.assertIn("Heat", member_pick["why"])

        stranger_pick = pick_linked_unwatched(
            self.db, user_id="bob", multi_user_enabled=True
        )
        # Bob has no personal evidence; Alice's viewing never becomes his "You watched" (PRIV-001).
        self.assertIsNone(stranger_pick)

    def test_list_and_feed_for_you_reuse_watched_bridge_refusal(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-heat",
            tmdb_id=949,
            title="Heat",
            year=1995,
            summary=BAKE_PLOT,
        )
        peer = _title(
            self.db,
            rating_key="rk-thief",
            tmdb_id=11334,
            title="Thief",
            year=1981,
            summary=SPY_PLOT,
        )
        noise = _title(
            self.db,
            rating_key="rk-gravity",
            tmdb_id=2,
            title="Gravity",
            summary=GRAVITY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (seed, noise, 0.99, 0.9, "{}"),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-heat",
            completed_at_ms=1_700_000_000_000,
        )

        wide = "https://image.tmdb.org/t/p/w1280/thief-wide.jpg"
        with self.db.connect() as conn:
            conn.execute("UPDATE library_items SET backdrop_url = ? WHERE title = 'Thief'", (wide,))

        picks = list_linked_unwatched(self.db, limit=8)
        self.assertEqual(len(picks), 1)
        self.assertEqual(picks[0]["title"], "Thief")
        # Tonight's programme is made of these cards: without this the hero is a blurred poster.
        self.assertEqual(picks[0]["backdrop_url"], wide)
        block = assemble_tonight_block(
            for_you=feed_for_you(self.db, limit=8)["items"],
            pick_for_me=[],
            recently_added=[],
            llm_configured=True,
        )
        self.assertEqual(block["items"][0]["backdrop_url"], wide)
        self.assertEqual((picks[0].get("explanation") or {}).get("kind"), "watched_bridge")

        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["feed"], "for-you")
        self.assertEqual(feed["mode"], "watched_bridge")
        self.assertEqual(feed["total"], 1)
        self.assertEqual(feed["items"][0]["title"], "Thief")
        self.assertIn("Heat", feed["items"][0]["why"])
        # Cosine-only Gravity stays refused.
        self.assertFalse(any(item.get("title") == "Gravity" for item in feed["items"]))

    def test_tv_episode_completion_prefers_episode_plot_peer_not_cosine_movie(self) -> None:
        show = _title(
            self.db,
            rating_key="rk-colony",
            tmdb_id=101,
            title="Colony Bake-Off",
            year=2018,
            media_type="show",
            summary="A workplace competition series about craft and teamwork.",
        )
        peer = _title(
            self.db,
            rating_key="rk-spy",
            tmdb_id=2,
            title="Covert Kitchen",
            year=2019,
            summary=SPY_PLOT,
        )
        noise = _title(
            self.db,
            rating_key="rk-gravity",
            tmdb_id=3,
            title="Gravity",
            year=2013,
            summary=GRAVITY_PLOT,
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (show, noise, 0.99, 0.9, "{}"),
            )
        self.db.upsert_library_episode(
            {
                "show_item_id": show,
                "rating_key": "ep-signature",
                "season_number": 1,
                "episode_number": 8,
                "title": "Signature Bake",
                "summary": BAKE_PLOT,
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-signature",
            parent_rating_key="rk-colony",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )
        _shared_director(self.db, show, peer)

        pick = pick_linked_unwatched(self.db)
        self.assertIsNotNone(pick)
        assert pick is not None
        self.assertEqual(pick["title"], "Covert Kitchen")
        why = str(pick["why"]).lower()
        self.assertIn("colony bake-off", why)
        self.assertIn("an episode of colony bake-off", why)
        self.assertNotIn("colony bake-off (2018) — signature bake", why)
        self.assertIn("adam mckay", why)
        self.assertTrue(str(pick["why"]).lower().startswith("you finished"))
        evidence = (pick.get("explanation") or {}).get("evidence") or {}
        self.assertEqual(evidence.get("episode_rating_key"), "ep-signature")
        self.assertEqual(evidence.get("episode_title"), "Signature Bake")
        self.assertNotEqual(pick["title"], "Gravity")

        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["mode"], "watched_bridge")
        self.assertEqual(feed["items"][0]["title"], "Covert Kitchen")
        self.assertFalse(any(item.get("title") == "Gravity" for item in feed["items"]))

    def test_boilerplate_overlap_is_not_a_for_you_reason(self) -> None:
        house_plot = (
            "The team try to cure complex and rare diseases from very ill ordinary people "
            "in the United States of America."
        )
        beauty_plot = (
            "They uncover a sexually transmitted virus that transforms ordinary people "
            "into visions of physical perfection, but with terrifying consequences."
        )
        seed = _title(
            self.db,
            rating_key="rk-house",
            tmdb_id=1408,
            title="House",
            year=2004,
            media_type="show",
            summary=house_plot,
        )
        peer = _title(
            self.db,
            rating_key="rk-beauty",
            tmdb_id=99,
            title="The Beauty",
            year=2026,
            summary=beauty_plot,
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.91,
                    0.8,
                    '{"sentence":"Both stories turn on an ordinary people.","terms":["ordinary people"]}',
                ),
            )
        self.db.upsert_library_episode(
            {
                "show_item_id": seed,
                "rating_key": "ep-not-cancer",
                "season_number": 8,
                "episode_number": 2,
                "title": "Not Cancer",
                "summary": "",
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-not-cancer",
            parent_rating_key="rk-house",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )

        self.assertIsNone(specific_plot_link(seed_text=house_plot, peer_text=beauty_plot))
        self.assertIsNone(pick_linked_unwatched(self.db))
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        self.assertTrue(feed["empty"])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("ordinary people", why_blob)
        self.assertNotIn("an ordinary", why_blob)
        self.assertNotIn("not cancer", why_blob)

    def test_tv_wiki_glue_is_not_a_for_you_reason(self) -> None:
        high_plot = (
            "High Potential is an American crime comedy drama television series created "
            "by Drew Goddard for ABC. A second season which premiered on September 16, 2025."
        )
        ted_plot = (
            "Ted Lasso is an American sports comedy-drama television series developed "
            "by Jason Sudeikis. A fourth season which premiered on August 5, 2026."
        )
        seed = _title(
            self.db,
            rating_key="rk-high",
            tmdb_id=11,
            title="High Potential",
            year=2024,
            media_type="show",
            summary=high_plot,
        )
        peer = _title(
            self.db,
            rating_key="rk-ted",
            tmdb_id=12,
            title="Ted Lasso",
            year=2020,
            media_type="show",
            summary=ted_plot,
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.9,
                    0.7,
                    '{"sentence":"Both stories turn on a drama television and a which premiered.",'
                    '"terms":["drama television","which premiered"]}',
                ),
            )
        self.db.upsert_library_episode(
            {
                "show_item_id": seed,
                "rating_key": "ep-ghosts",
                "season_number": 1,
                "episode_number": 4,
                "title": "Chasing Ghosts",
                "summary": "",
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-ghosts",
            parent_rating_key="rk-high",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )
        self.assertIsNone(specific_plot_link(seed_text=high_plot, peer_text=ted_plot))
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("drama television", why_blob)
        self.assertNotIn("which premiered", why_blob)

    def test_for_you_empty_without_bridges_is_honest(self) -> None:
        empty = feed_for_you(self.db, limit=8)
        self.assertEqual(empty["feed"], "for-you")
        self.assertEqual(empty["mode"], "watched_bridge")
        self.assertEqual(empty["items"], [])
        self.assertTrue(empty["empty"])
        self.assertIn("no named link to something you finished", empty["note"].lower())
        self.assertNotIn("cosine", empty["note"].lower())
        self.assertNotIn("scheduled tasks", empty["note"].lower())

    def test_house_episode_title_is_not_the_watched_work(self) -> None:
        """XC-02 / HV-01: House S8E2 *Not Cancer* never appears as the watched title."""
        house = _title(
            self.db,
            rating_key="rk-house",
            tmdb_id=1408,
            title="House",
            year=2004,
            media_type="show",
            summary="A diagnostician leads a team through rare medical mysteries.",
            content_rating="TV-14",
        )
        contagion = _title(
            self.db,
            rating_key="rk-contagion",
            tmdb_id=99,
            title="Contagion",
            year=2011,
            summary=SPY_PLOT,
            content_rating="PG-13",
        )
        _explainable_neighbor(
            self.db, house, contagion, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": house,
                "rating_key": "ep-not-cancer",
                "season_number": 8,
                "episode_number": 2,
                "title": "Not Cancer",
                "summary": BAKE_PLOT,
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-not-cancer",
            parent_rating_key="rk-house",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )

        pick = pick_linked_unwatched(self.db)
        self.assertIsNotNone(pick)
        assert pick is not None
        sentence = str((pick.get("explanation") or {}).get("sentence") or pick["why"])
        self.assertEqual((pick.get("explanation") or {}).get("kind"), "watched_bridge")
        self.assertIn("House (2004)", sentence)
        self.assertIn("Contagion (2011)", sentence)
        self.assertIn("an episode of House (2004)", sentence)
        self.assertNotIn("Not Cancer", sentence)
        self.assertNotIn("House (2004) — Not Cancer", sentence)
        evidence = (pick.get("explanation") or {}).get("evidence") or {}
        self.assertEqual(evidence.get("episode_title"), "Not Cancer")
        self.assertEqual(evidence.get("episode_rating_key"), "ep-not-cancer")

        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"][0]["why"], sentence)
        self.assertNotIn("Not Cancer", feed["items"][0]["why"])

    def test_empty_episode_plot_does_not_search_episode_title(self) -> None:
        """XC-02: empty *Not Cancer* plot must not search that title string."""
        house = _title(
            self.db,
            rating_key="rk-house",
            tmdb_id=1408,
            title="House",
            year=2004,
            media_type="show",
            summary=GRAVITY_PLOT,
        )
        leak = _title(
            self.db,
            rating_key="rk-leak",
            tmdb_id=77,
            title="Oncology Night",
            year=2012,
            summary=(
                "A specialist proves the tumor is not cancer after all, then "
                "walks the family through a long recovery on the ward."
            ),
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": house,
                "rating_key": "ep-not-cancer",
                "season_number": 8,
                "episode_number": 2,
                "title": "Not Cancer",
                "summary": "",
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-not-cancer",
            parent_rating_key="rk-house",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )
        self.assertIsNone(pick_linked_unwatched(self.db))
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        self.assertTrue(feed["empty"])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"])
        self.assertNotIn("Not Cancer", why_blob)

    def test_for_you_inbox_and_newsletter_share_watched_bridge(self) -> None:
        """XC-01 / CA-03: one builder, one sentence across For you / inbox / letter."""
        now = time.time()
        seed = _title(
            self.db,
            rating_key="rk-house",
            tmdb_id=1408,
            title="House",
            year=2004,
            media_type="show",
            summary=BAKE_PLOT,
            added_at=int(now - 30 * 86400),
        )
        peer = _title(
            self.db,
            rating_key="rk-contagion",
            tmdb_id=99,
            title="Contagion",
            year=2011,
            summary=SPY_PLOT,
            added_at=int(now - 1800),
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": seed,
                "rating_key": "ep-not-cancer",
                "season_number": 8,
                "episode_number": 2,
                "title": "Not Cancer",
                "summary": BAKE_PLOT,
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-not-cancer",
            parent_rating_key="rk-house",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )

        picks = list_linked_unwatched(self.db, limit=8)
        self.assertEqual(len(picks), 1)
        explanation = picks[0].get("explanation") or {}
        self.assertEqual(explanation.get("kind"), "watched_bridge")
        sentence = str(explanation.get("sentence") or "")
        self.assertTrue(sentence)
        self.assertIs(watched_bridge, bridge_between)
        self.assertEqual(picks[0]["why"], sentence)
        self.assertNotIn("Not Cancer", sentence)
        self.assertNotIn("ordinary people", sentence.lower())
        self.assertNotIn("good pick for tonight", sentence.lower())

        nudge = pick_nudge_title(self.db)
        self.assertIsNotNone(nudge)
        assert nudge is not None
        self.assertEqual(nudge["why"], sentence)
        self.assertEqual((nudge.get("explanation") or {}).get("sentence"), sentence)

        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"][0]["why"], sentence)

        letter = build_member_newsletter(
            self.db,
            user={"preferred_name": "Will", "display_name": "Will", "role": "owner"},
            now=now,
        )
        self.assertIn(sentence, letter["body"])
        self.assertNotIn("Not Cancer", letter["body"])
        self.assertNotIn("an ordinary people", letter["body"].lower())
        self.assertEqual(letter["picks"][0]["title"], "Contagion")
        self.assertEqual(letter["picks"][0]["why"], sentence)
        self.assertEqual(
            (letter["picks"][0].get("explanation") or {}).get("kind"),
            "watched_bridge",
        )

    def test_youth_skips_adult_house_to_r_peer(self) -> None:
        """YT-01: PG-13 youth never sees an R For you card from an adult House finish."""
        house = _title(
            self.db,
            rating_key="rk-house",
            tmdb_id=1408,
            title="House",
            year=2004,
            media_type="show",
            summary=BAKE_PLOT,
            content_rating="TV-14",
        )
        peer = _title(
            self.db,
            rating_key="rk-contagion",
            tmdb_id=99,
            title="Contagion",
            year=2011,
            summary=SPY_PLOT,
            content_rating="R",
        )
        _explainable_neighbor(
            self.db, house, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-house",
            completed_at_ms=1_700_000_000_000,
        )

        adult = feed_for_you(self.db, limit=8)
        self.assertEqual([item["title"] for item in adult["items"]], ["Contagion"])
        self.assertEqual(adult["items"][0].get("content_rating"), "R")

        youth = feed_for_you(self.db, limit=8, youth_max_rating="PG-13")
        self.assertEqual(youth["items"], [])
        self.assertTrue(youth["empty"])
        self.assertIn("no named link to something you finished", youth["note"].lower())
        self.assertNotIn("cosine", youth["note"].lower())
        self.assertNotIn("scheduled tasks", youth["note"].lower())

        kept = filter_items_for_youth(adult["items"], max_rating="PG-13")
        self.assertEqual(kept, [])

    def test_wikipedia_trivia_is_not_a_for_you_reason(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-claw",
            tmdb_id=26774,
            title="The Blood on Satan's Claw",
            year=1971,
            summary=(
                "A village is haunted. Mixed reviews in the United States followed "
                "principal photography at Pinewood Studios."
            ),
        )
        peer = _title(
            self.db,
            rating_key="rk-mufasa",
            tmdb_id=762509,
            title="Mufasa: The Lion King",
            year=2024,
            summary=(
                "A young lion rises. Mixed reviews in the United States and a cult "
                "following at the box office. The working title leaked."
            ),
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.9,
                    0.8,
                    '{"sentence":"Both stories turn on mixed reviews and united states.",'
                    '"terms":["mixed reviews","united states"]}',
                ),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-claw",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("united states", why_blob)
        self.assertNotIn("mixed reviews", why_blob)
        self.assertNotIn("cult following", why_blob)

    def test_team_investigates_is_not_a_for_you_reason(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-high",
            tmdb_id=241757,
            title="High Potential",
            year=2024,
            media_type="show",
            summary="A consultant joins a detective squad in Los Angeles.",
        )
        peer = _title(
            self.db,
            rating_key="rk-hole",
            tmdb_id=1781,
            title="The Black Hole",
            year=2006,
            summary="A ship vanishes near a gravity well.",
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.88,
                    0.7,
                    '{"sentence":"Both stories turn on team investigates.",'
                    '"terms":["team investigates"]}',
                ),
            )
        self.db.upsert_library_episode(
            {
                "show_item_id": seed,
                "rating_key": "ep-high-1",
                "season_number": 1,
                "episode_number": 1,
                "title": "Pilot",
                "summary": "The team investigates a murder in a victorian mansion.",
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-high-1",
            parent_rating_key="rk-high",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("team investigates", why_blob)
        self.assertNotIn("victorian mansion", why_blob)

    def test_episode_prefix_survives_when_the_plot_link_is_honest(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-high",
            tmdb_id=241757,
            title="High Potential",
            year=2024,
            media_type="show",
            summary="A consultant joins a detective squad in Los Angeles.",
        )
        peer = _title(
            self.db,
            rating_key="rk-spy",
            tmdb_id=2,
            title="Covert Kitchen",
            year=2019,
            summary=SPY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        self.db.upsert_library_episode(
            {
                "show_item_id": seed,
                "rating_key": "ep-high-bake",
                "season_number": 1,
                "episode_number": 8,
                "title": "Signature Bake",
                "summary": BAKE_PLOT,
            }
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="ep-high-bake",
            parent_rating_key="rk-high",
            media_type="episode",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(len(feed["items"]), 1)
        why = str(feed["items"][0].get("why") or "")
        self.assertIn("an episode of High Potential (2024)", why)
        self.assertIn("adam mckay", why.lower())
        self.assertNotIn("Signature Bake", why)
        self.assertNotIn("team investigates", why.lower())

    def test_previously_used_is_not_a_for_you_reason(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-blood-beast",
            tmdb_id=26774,
            title="Night of the Blood Beast",
            year=1958,
            summary=(
                "An astronaut crash lands and a previously used alien organism "
                "infects the crew in the woods."
            ),
        )
        peer = _title(
            self.db,
            rating_key="rk-cars-3",
            tmdb_id=260513,
            title="Cars 3",
            year=2017,
            summary=(
                "Lightning McQueen trains at a previously used racing facility "
                "before one last season around the oval."
            ),
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.9,
                    0.8,
                    '{"sentence":"Both stories turn on a previously used.",'
                    '"terms":["previously used"]}',
                ),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-blood-beast",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("previously used", why_blob)

    def test_american_international_is_not_a_for_you_plot_subject(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-blood-beast",
            tmdb_id=10,
            title="Night of the Blood Beast",
            year=1958,
            summary=(
                "Distributed by American International Pictures and directed by "
                "Bernard Kowalski, an astronaut faces an alien in the woods."
            ),
        )
        peer = _title(
            self.db,
            rating_key="rk-leeches",
            tmdb_id=11,
            title="Attack of the Giant Leeches",
            year=1959,
            summary=(
                "An American International Pictures swamp horror directed by "
                "Bernard Kowalski, where leeches drag swimmers under."
            ),
        )
        credit = [
            {
                "tmdb_person_id": 1001,
                "name": "Bernard Kowalski",
                "department": "Directing",
                "job": "Director",
                "billing_order": 0,
            }
        ]
        self.db.upsert_credits_for_item(seed, credit)
        self.db.upsert_credits_for_item(peer, credit)
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.88,
                    0.7,
                    '{"sentence":"Both stories turn on an american international '
                    'and a bernard kowalski.",'
                    '"terms":["american international","bernard kowalski"]}',
                ),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-blood-beast",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("american international", why_blob)
        self.assertNotIn("turn on a bernard", why_blob)
        self.assertNotIn("both stories turn on", why_blob)
        if feed["items"]:
            self.assertIn("bernard kowalski is behind both", why_blob)

    def test_roger_corman_crew_sentence_is_allowed_not_plot_subject(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-blood-beast",
            tmdb_id=12,
            title="Night of the Blood Beast",
            year=1958,
            summary="Produced by Roger Corman. An astronaut faces an alien in the woods.",
        )
        peer = _title(
            self.db,
            rating_key="rk-cave",
            tmdb_id=13,
            title="Beast from Haunted Cave",
            year=1959,
            summary="Produced by Roger Corman. A gang hides in a cavern after a robbery.",
        )
        credit = [
            {
                "tmdb_person_id": 2710,
                "name": "Roger Corman",
                "department": "Directing",
                "job": "Director",
                "billing_order": 0,
            }
        ]
        self.db.upsert_credits_for_item(seed, credit)
        self.db.upsert_credits_for_item(peer, credit)
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.9,
                    0.75,
                    '{"sentence":"Both stories turn on a roger corman.",'
                    '"terms":["roger corman"]}',
                ),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-blood-beast",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(len(feed["items"]), 1)
        why = str(feed["items"][0].get("why") or "").lower()
        self.assertNotIn("turn on a roger", why)
        self.assertNotIn("both stories turn on", why)
        self.assertIn("roger corman is behind both", why)

    def test_kill_again_is_not_a_for_you_reason(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-magician",
            tmdb_id=20,
            title="The Mad Magician",
            year=1954,
            summary=(
                "A Victorian magician uses a crematorium to hide bodies and vows "
                "to kill again after his wife betrays him."
            ),
        )
        peer = _title(
            self.db,
            rating_key="rk-comeback",
            tmdb_id=21,
            title="The Comeback",
            year=1978,
            summary=(
                "A faded singer returns to a seaside hotel; the killer will kill "
                "again before the comeback concert."
            ),
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.87,
                    0.7,
                    '{"sentence":"Both stories turn on a kill again.",'
                    '"terms":["kill again"]}',
                ),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-magician",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("kill again", why_blob)

    def test_crash_lands_is_not_a_for_you_reason(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-blood-beast",
            tmdb_id=30,
            title="Night of the Blood Beast",
            year=1958,
            summary="An astronaut crash lands in the woods and an alien infects the crew.",
        )
        peer = _title(
            self.db,
            rating_key="rk-apes",
            tmdb_id=31,
            title="Beneath the Planet of the Apes",
            year=1970,
            summary=(
                "An astronaut crash lands on a planet ruled by apes and finds an "
                "underground city of mutants."
            ),
        )
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO item_neighbors
                    (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (
                    seed,
                    peer,
                    0.91,
                    0.8,
                    '{"sentence":"Both stories turn on crash lands.",'
                    '"terms":["crash lands"]}',
                ),
            )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-blood-beast",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(feed["items"], [])
        why_blob = " ".join(str(item.get("why") or "") for item in feed["items"]).lower()
        self.assertNotIn("crash lands", why_blob)

    def test_collection_still_renders_when_plot_is_junk(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-blood-beast",
            tmdb_id=40,
            title="Night of the Blood Beast",
            year=1958,
            tmdb_collection_id=9001,
            collection_name="AIP Horror",
            summary="An astronaut crash lands. A previously used capsule sits in the woods.",
        )
        peer = _title(
            self.db,
            rating_key="rk-leeches",
            tmdb_id=41,
            title="Attack of the Giant Leeches",
            year=1959,
            tmdb_collection_id=9001,
            collection_name="AIP Horror",
            summary="Swamp creatures drag swimmers under after a previously used dock collapses.",
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-blood-beast",
            completed_at_ms=1_700_000_000_000,
        )
        feed = feed_for_you(self.db, limit=8)
        self.assertEqual(len(feed["items"]), 1)
        why = str(feed["items"][0].get("why") or "").lower()
        self.assertIn("both belong to aip horror", why)
        self.assertNotIn("previously used", why)
        self.assertNotIn("crash lands", why)

    def test_tracker_watched_title_is_not_recommended_as_unwatched(self) -> None:
        seed = _title(
            self.db,
            rating_key="rk-heat",
            tmdb_id=949,
            title="Heat",
            year=1995,
            summary=BAKE_PLOT,
        )
        peer = _title(
            self.db,
            rating_key="rk-thief",
            tmdb_id=11334,
            title="Thief",
            year=1981,
            summary=SPY_PLOT,
        )
        _explainable_neighbor(
            self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-heat",
            completed_at_ms=1_700_000_000_000,
        )
        _insert_completion(
            self.db,
            user_id="will",
            rating_key="rk-thief",
            completed_at_ms=1_700_000_100_000,
        )
        picks = list_linked_unwatched(self.db, limit=8)
        self.assertEqual(picks, [])
        self.assertFalse(any(item.get("title") == "Thief" for item in picks))

    def test_screenshot_keyword_sentences_never_become_a_reason(self) -> None:
        """Keyword overlap is not a checkable link for inbox or the newsletter."""
        for sentence in (
            "both stories turn on american children",
            "both stories turn on a taking place",
        ):
            with self.subTest(sentence=sentence):
                self.assertFalse(readable_why(sentence))

        now = time.time()
        children_seed = (
            "Harsh winter traps american children indoors beside the mountains "
            "until the roads reopen."
        )
        children_peer = (
            "Late spring frees american children outdoors beside the harbor "
            "until the ferry returns."
        )
        place_seed = (
            "Detectives learn a confession is taking place under the courthouse "
            "before midnight arrives."
        )
        place_peer = (
            "Reporters learn a meeting is taking place under the stadium "
            "before sunrise arrives."
        )
        pairs = (
            ("rk-child-seed", "rk-child-peer", "County Road", children_seed, children_peer, 1),
            ("rk-place-seed", "rk-place-peer", "Night Court", place_seed, place_peer, 2),
        )
        for seed_key, peer_key, peer_title, seed_plot, peer_plot, tmdb in pairs:
            seed = _title(
                self.db,
                rating_key=seed_key,
                tmdb_id=800 + tmdb,
                title=f"Seed {tmdb}",
                summary=seed_plot,
                added_at=int(now - 40 * 86400),
            )
            peer = _title(
                self.db,
                rating_key=peer_key,
                tmdb_id=900 + tmdb,
                title=peer_title,
                summary=peer_plot,
                added_at=int(now - 600),
            )
            link = specific_plot_link(
                seed_text=seed_plot, peer_text=peer_plot, shelf_labels=set()
            )
            self.assertIsNone(link)
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO item_neighbors
                        (item_id, neighbor_id, score, surprise_score, explainable, plot_link_json)
                    VALUES (?, ?, 0.9, 0.7, 1, ?)
                    """,
                    (
                        seed,
                        peer,
                        '{"sentence":"Both stories turn on american children.",'
                        '"terms":["american children","taking place"]}',
                    ),
                )
            self.assertIsNone(
                parse_plot_link_json(
                    '{"sentence":"Both stories turn on american children.","terms":["american children"]}'
                )
            )
            _insert_completion(
                self.db,
                user_id="will",
                rating_key=seed_key,
                completed_at_ms=1_700_000_000_000 + tmdb,
            )

        picks = list_linked_unwatched(self.db, limit=8)
        why_blob = " ".join(str(item.get("why") or "") for item in picks).lower()
        self.assertNotIn("both stories turn on", why_blob)
        self.assertNotIn("american children", why_blob)
        self.assertNotIn("taking place", why_blob)

        letter = build_member_newsletter(
            self.db,
            user={"id": "will", "preferred_name": "Will", "display_name": "Will", "role": "owner"},
            now=now,
        )
        self.assertTrue(letter["quiet"])
        self.assertNotIn("both stories turn on", letter["body"].lower())
        self.assertNotIn("american children", letter["body"].lower())
        self.assertNotIn("taking place", letter["body"].lower())

        member = self.db.create_local_user(
            user_id="quiet-member",
            display_name="Quiet",
            password_hash="x",
            role="member",
            email="quiet@example.com",
        )
        self.db.update_user_profile(
            member["id"],
            newsletter_opt_in=True,
            notify_channel_inbox=True,
            notify_channel_email=False,
        )
        sent = deliver_weekly_newsletters(
            self.db,
            Settings(),
            now=now,
            user_ids=[member["id"]],
        )
        # Email-kit spec: a quiet week still sends when the library has something new to show
        # (the letter then says it was a quiet week). Only a week with nothing at all is skipped.
        # The point of this test stands: the junk sentence is in neither the inbox item nor the email.
        self.assertEqual(sent["delivered"], 1)
        self.assertEqual(sent["emailed"], 0)
        self.assertEqual(sent["skipped_empty"], 0)
        inbox = self.db.list_notifications_for_user(member["id"])
        inbox_blob = " ".join(f"{row.get('title')} {row.get('body')}" for row in inbox).lower()
        from projectionist.mail.kit.build import member_letter_email

        member_row = {"id": member["id"], "preferred_name": "Quiet", "display_name": "Quiet"}
        content = build_member_newsletter(self.db, user=member_row, now=now)
        self.assertEqual(content["linked"], [])
        kit = member_letter_email(
            self.db, Settings(), member_row,
            linked=content["linked"], new_titles=content["new_titles"], new_count=content["new_count"],
            now=now, fetch_posters=False,
        )
        self.assertIsNotNone(kit)
        self.assertIn("quiet week", kit.html.lower())
        for junk in ("both stories turn on", "american children", "taking place"):
            self.assertNotIn(junk, inbox_blob)
            self.assertNotIn(junk, kit.html.lower())
            self.assertNotIn(junk, kit.text.lower())

        # Nothing new, nothing to pick up, no picks (an empty library): nothing is sent.
        with tempfile.TemporaryDirectory() as tmp:
            bare = Database(Path(tmp) / "bare.db")
            empty = bare.create_local_user(
                user_id="empty-member",
                display_name="Empty",
                password_hash="x",
                role="member",
                email="empty@example.com",
            )
            bare.update_user_profile(empty["id"], newsletter_opt_in=True, notify_channel_inbox=True)
            skipped = deliver_weekly_newsletters(bare, Settings(), now=now, user_ids=[empty["id"]])
        self.assertEqual(skipped["delivered"], 0)
        self.assertGreaterEqual(skipped["skipped_empty"], 1)

    def test_family_guy_is_one_pick_per_issue(self) -> None:
        """Episode seeds of one show explain at most one line in the issue."""
        now = time.time()
        for index in range(3):
            seed = _title(
                self.db,
                rating_key=f"rk-fg-{index}",
                tmdb_id=1400 + index,
                title="Family Guy",
                year=1999,
                media_type="show",
                summary=BAKE_PLOT,
                added_at=int(now - 40 * 86400),
            )
            peer = _title(
                self.db,
                rating_key=f"rk-new-{index}",
                tmdb_id=1500 + index,
                title=f"New Arrival {index}",
                year=2024,
                summary=SPY_PLOT,
                added_at=int(now - 1000 + index),
            )
            _explainable_neighbor(self.db, seed, peer, seed_text=BAKE_PLOT, peer_text=SPY_PLOT)
            _insert_completion(
                self.db,
                user_id="will",
                rating_key=f"rk-fg-{index}",
                completed_at_ms=1_700_000_000_000 + index,
                media_type="episode",
            )

        letter = build_member_newsletter(
            self.db,
            user={"id": "will", "preferred_name": "Will", "display_name": "Will", "role": "owner"},
            now=now,
        )
        self.assertFalse(letter["quiet"])
        # Each pick line is "<title> (<year>): <reason>".
        reason_lines = [line for line in letter["body"].splitlines() if ": You " in line]
        self.assertEqual(len(reason_lines), 1)
        self.assertEqual(reason_lines[0].lower().count("family guy"), 1)
        self.assertNotIn("both stories turn on", letter["body"].lower())
        self.assertIn("adam mckay", letter["body"].lower())
        guy_picks = [
            pick for pick in letter["picks"] if "family guy" in str(pick.get("why") or "").lower()
        ]
        self.assertEqual(len(guy_picks), 1)
        shows = [str(pick.get("title") or "") for pick in letter["picks"]]
        self.assertEqual(len(shows), len(set(shows)))


if __name__ == "__main__":
    unittest.main()
