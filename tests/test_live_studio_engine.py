"""Live Studio phase 1: import, programme materialiser, and parity with the looping engine."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.live_channels import studio_store as store
from projectionist.live_channels.curator_channel import (
    build_native_lineup_body,
    resolve_native_programs_for_recipe,
)
from projectionist.live_channels.lineup_client import LocalLineupClient
from projectionist.live_channels.native_schedule import (
    guide_programs,
    load_schedule,
    save_schedule,
    with_studio_channels,
)
from projectionist.live_channels.programme import (
    DAY_MS,
    FREEZE_MS,
    HOUR_MS,
    AiringError,
    build_programme,
    edit_airing,
    preview,
    swap_options,
)
from projectionist.live_channels.publish import recipe_from_station_meta, set_station_meta
from projectionist.live_channels.recipes import recipe_from_mapping
from projectionist.live_channels.studio_import import import_lineup, parity_report
from projectionist.live_channels.studio_sources import resolve_source_pool

UTC = timezone.utc
# A Monday, 06:00 UTC, on a quarter hour.
ANCHOR_MS = int(datetime(2026, 3, 2, 6, 0, tzinfo=UTC).timestamp() * 1000)
MIN = 60 * 1000


class StudioFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self._env = patch.dict(os.environ, {"DATA_DIR": str(self.data_dir)})
        self._env.start()
        self.db = Database(self.data_dir / "projectionist.db")
        self.settings = Settings.from_mapping(
            {
                "features": {"live_channels_enabled": True, "live_studio": True},
                "tunarr": {"url": "", "channel_number_base": 100, "pad_flex_max_minutes": 15},
            }
        )
        self._seed_library()

    def tearDown(self) -> None:
        self._env.stop()
        self._tmp.cleanup()

    # Library: two shows and a dozen movies, placeholder titles only.
    def _seed_library(self) -> None:
        self.show_keys = {}
        for show_key, title, episodes, minutes, rating in (
            ("show-a", "Show A", [(1, e) for e in range(1, 9)] + [(2, e) for e in range(1, 7)], 22, "TV-G"),
            ("show-b", "Show B", [(1, e) for e in range(1, 9)], 44, "TV-14"),
        ):
            self.db.upsert_library_item(
                {
                    "rating_key": show_key,
                    "tmdb_id": 9000 + len(self.show_keys),
                    "media_type": "show",
                    "title": title,
                    "year": 2001,
                    "genres": ["Comedy"],
                    "content_rating": rating,
                    "runtime_minutes": minutes,
                }
            )
            row = self.db.library_item_by_rating_key(show_key)
            assert row is not None
            self.show_keys[show_key] = [f"{show_key}-s{s}e{e}" for s, e in episodes]
            with self.db.connect() as conn:
                for season, episode in episodes:
                    conn.execute(
                        """
                        INSERT INTO library_episodes
                            (show_item_id, rating_key, season_number, episode_number, title,
                             runtime_minutes, duration_ms)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            int(row["id"]),
                            f"{show_key}-s{season}e{episode}",
                            season,
                            episode,
                            f"Episode {season}x{episode}",
                            minutes,
                            minutes * MIN,
                        ),
                    )
        self.movie_keys = []
        for index in range(12):
            key = f"movie-{index:02d}"
            self.movie_keys.append(key)
            self.db.upsert_library_item(
                {
                    "rating_key": key,
                    "tmdb_id": 8000 + index,
                    "media_type": "movie",
                    "title": f"Movie {index:02d}",
                    "year": 1980 + index,
                    "genres": ["Science Fiction"] if index % 2 == 0 else ["Drama"],
                    "keywords": ["robot"] if index % 3 == 0 else [],
                    "content_rating": "PG" if index < 8 else "R",
                    "runtime_minutes": 85 + index * 3,
                    "duration_ms": (85 + index * 3) * MIN + 17_000,
                }
            )

    def _publish_old(self, name: str, number: int, meta: dict, *, seed: int = 7) -> str:
        """Today's publish path: recipe → resolve → padded cycle in live_lineup.json."""
        client = LocalLineupClient(self.settings)
        cid = client.create_channel({"name": name, "number": number})["id"]
        set_station_meta(self.settings, cid, **meta)
        recipe = recipe_from_station_meta(self.settings, cid, name=name, number=number)
        assert recipe is not None, name
        programs = resolve_native_programs_for_recipe(recipe, settings=self.settings, db=self.db)
        body = build_native_lineup_body(
            programs,
            programming_mode=recipe.programming_mode,
            start_time_ms=ANCHOR_MS,
            seed=seed,
        )
        client.set_channel_programming(cid, body)
        doc = load_schedule(self.settings)
        doc["channels"][cid]["start_time_ms"] = ANCHOR_MS
        save_schedule(doc, self.settings)
        return cid

    def _curated_list(self) -> str:
        list_id = "list-example"
        self.db.create_curated_list(list_id=list_id, user_id=None, name="Example List")
        for index, key in enumerate(("movie-01", "movie-04", "show-b", "movie-07")):
            row = self.db.library_item_by_rating_key(key)
            assert row is not None
            self.db.add_curated_list_item(
                item_id=f"item-{index}",
                list_id=list_id,
                user_id=None,
                tmdb_id=int(row["tmdb_id"]),
                tvdb_id=None,
                media_type=str(row["media_type"]),
                title=str(row["title"]),
                library_item_id=int(row["id"]),
                skip_owner_check=True,
            )
        return list_id

    def _all_kinds(self) -> dict:
        list_id = self._curated_list()
        ids = {
            "show": self._publish_old(
                "Show A Channel",
                101,
                {"source": "show", "programming_mode": "sequential", "media_scope": "tv", "item_rating_keys": ["show-a"]},
            ),
            "list": self._publish_old(
                "Example List Channel",
                102,
                {"source": "collection", "collection_id": list_id, "programming_mode": "sequential", "media_scope": "both"},
            ),
            "filter": self._publish_old(
                "Robots",
                103,
                {"source": "motif", "motif": "robot", "programming_mode": "shuffle", "media_scope": "movies"},
            ),
            "items": self._publish_old(
                "Picks",
                104,
                {"source": "collection", "item_rating_keys": ["movie-02", "show-b", "movie-05"], "programming_mode": "shuffle"},
            ),
            "craft": self._publish_old(
                "Sci-fi",
                105,
                {"source": "taste_cluster", "programming_mode": "shuffle", "media_scope": "movies", "craft_filters": {"genres": ["Science Fiction"]}},
                seed=11,
            ),
        }
        # A Tunarr-era channel with no recipe, and a holiday channel with its own sync.
        doc = load_schedule(self.settings)
        bare = dict(doc["channels"][ids["show"]], id="bare-channel", name="Bare", number=106)
        holiday = dict(doc["channels"][ids["list"]], id="holiday-channel", name="Holiday", number=107, source="holiday", holiday_id="example-holiday")
        doc["channels"]["bare-channel"] = bare
        doc["channels"]["holiday-channel"] = holiday
        save_schedule(doc, self.settings)
        ids["bare"] = "bare-channel"
        ids["holiday"] = "holiday-channel"
        return ids

    def _import(self, now_ms: int) -> dict:
        with self.db.connect() as conn:
            return import_lineup(conn, self.settings, db=self.db, now_ms=now_ms, tz=UTC)

    def _airings(self, cid: str, start: int, end: int) -> list:
        with self.db.connect() as conn:
            return store.airings_between(conn, cid, start, end)


class ImportAndParityTests(StudioFixture):
    def test_every_channel_imports_with_the_same_next_24_hours(self) -> None:
        ids = self._all_kinds()
        now = ANCHOR_MS + 3 * DAY_MS + 37 * MIN
        lineup_before = (self.data_dir / "live_lineup.json").read_bytes()
        report = self._import(now)
        self.assertEqual({o["id"] for o in report["imported"]}, set(ids.values()))
        self.assertEqual((self.data_dir / "live_lineup.json").read_bytes(), lineup_before)
        with self.db.connect() as conn:
            for kind, cid in ids.items():
                result = parity_report(conn, self.settings, cid, now_ms=now, hours=24)
                self.assertTrue(result["old_count"] > 0, kind)
                self.assertTrue(result["exact"], f"{kind}: {result}")

    def test_guide_times_match_the_loop(self) -> None:
        ids = self._all_kinds()
        now = ANCHOR_MS + 2 * DAY_MS + 5 * HOUR_MS + 3 * MIN
        old_doc = load_schedule(self.settings)
        self._import(now)
        new_doc = with_studio_channels(self.settings, old_doc)
        for kind, cid in ids.items():
            old = guide_programs(old_doc["channels"][cid], now=now / 1000, window_seconds=24 * 3600)
            new = guide_programs(new_doc["channels"][cid], now=now / 1000, window_seconds=24 * 3600, settings=self.settings)
            old_rows = [(p["type"], p["title"], p["start"]) for p in old if p["type"] == "content"]
            new_rows = [(p["type"], p["title"], p["start"]) for p in new if p["type"] == "content"]
            self.assertEqual(old_rows, new_rows, kind)
            self.assertEqual(old[0]["start"], new[0]["start"], f"{kind}: on now carries over")

    def test_import_keeps_number_name_icon_mode_and_is_idempotent(self) -> None:
        ids = self._all_kinds()
        self._import(ANCHOR_MS + HOUR_MS)
        again = self._import(ANCHOR_MS + 2 * HOUR_MS)
        self.assertEqual(again["imported"], [])
        self.assertEqual(len(again["skipped"]), len(ids))
        with self.db.connect() as conn:
            show = store.get_channel(conn, ids["show"])
            robots = store.get_channel(conn, ids["filter"])
            self.assertEqual((show["number"], show["name"]), (101, "Show A Channel"))
            self.assertEqual(show["rules"]["order"], "in_order")
            self.assertEqual(robots["rules"]["order"], "shuffle")
            sources = {cid: store.list_sources(conn, cid) for cid in ids.values()}
        self.assertEqual({len(s) for s in sources.values()}, {1})
        self.assertEqual(sources[ids["show"]][0]["kind"], "show")
        self.assertEqual(sources[ids["list"]][0]["kind"], "list")
        self.assertEqual(sources[ids["filter"]][0]["kind"], "filter")
        self.assertEqual(sources[ids["items"]][0]["kind"], "items")
        self.assertEqual(sources[ids["bare"]][0]["kind"], "items")
        self.assertEqual(sources[ids["holiday"]][0]["kind"], "holiday")
        self.assertEqual(
            sources[ids["craft"]][0]["rules"]["recipe"]["craft_filters"]["genres"], ["Science Fiction"]
        )

    def test_imported_source_pool_matches_todays_recipe_resolution(self) -> None:
        ids = self._all_kinds()
        self._import(ANCHOR_MS + HOUR_MS)
        with self.db.connect() as conn:
            for kind in ("show", "list", "filter", "items", "craft"):
                cid = ids[kind]
                source = store.list_sources(conn, cid)[0]
                recipe = recipe_from_mapping(source["rules"]["recipe"])
                today = [p["plex_rating_key"] for p in resolve_native_programs_for_recipe(recipe, settings=self.settings, db=self.db)]
                studio = [p["plex_rating_key"] for p in resolve_source_pool(source, settings=self.settings, db=self.db)]
                self.assertEqual(studio, today, kind)
                self.assertTrue(today, kind)


class ReadPathTests(StudioFixture):
    def test_flag_off_keeps_the_loop_in_charge(self) -> None:
        ids = self._all_kinds()
        now = ANCHOR_MS + DAY_MS
        self._import(now)
        with self.db.connect() as conn:
            conn.execute("DELETE FROM live_airings WHERE channel_id = ? AND starts_at_ms > ?", (ids["filter"], now + HOUR_MS))
        doc = load_schedule(self.settings)
        self.settings.features.live_studio = False
        off = with_studio_channels(self.settings, doc)
        self.assertNotIn("studio", off["channels"][ids["filter"]])
        programs = guide_programs(off["channels"][ids["filter"]], now=now / 1000, window_seconds=12 * 3600, settings=self.settings)
        self.assertGreater(len([p for p in programs if p["type"] == "content"]), 3)

    def test_disabled_channel_leaves_the_guide_and_new_lineup_channels_keep_the_loop(self) -> None:
        ids = self._all_kinds()
        self._import(ANCHOR_MS + HOUR_MS)
        with self.db.connect() as conn:
            store.update_channel(conn, ids["show"], {"enabled": False})
        doc = load_schedule(self.settings)
        doc["channels"]["late"] = dict(doc["channels"][ids["list"]], id="late", number=150)
        del doc["channels"][ids["holiday"]]
        overlay = with_studio_channels(self.settings, doc)
        self.assertNotIn(ids["holiday"], overlay["channels"], "a retired holiday channel leaves")
        self.assertNotIn(ids["show"], overlay["channels"])
        self.assertTrue(overlay["channels"][ids["list"]]["studio"])
        self.assertNotIn("studio", overlay["channels"]["late"])


class FilteredShowsTests(StudioFixture):
    def test_motif_recipe_with_tv_in_scope_resolves(self) -> None:
        recipe = recipe_from_mapping(
            {"name": "Mixed", "source": "motif", "motif": "comedy", "media_scope": "both", "craft_filters": {"themes": ["family"]}}
        )
        programs = resolve_native_programs_for_recipe(recipe, settings=self.settings, db=self.db)
        self.assertTrue(programs)


class MaterialiserTests(StudioFixture):
    def _studio_channel(self, *, sources: list, blocks: list = (), rules: dict | None = None) -> str:
        with self.db.connect() as conn:
            cid = store.insert_channel(conn, number=200, name="Example Channel", rules=rules or {})
            made = []
            for source in sources:
                made.append(store.insert_source(conn, cid, **source))
            for block in blocks:
                block = dict(block)
                block["source_ids"] = [made[i] for i in block.get("source_ids", [])]
                if isinstance(block.get("feature_source_id"), int):
                    block["feature_source_id"] = made[block["feature_source_id"]]
                store.insert_block(conn, cid, **block)
        self._source_ids = made
        return cid

    def _build(self, cid: str, now: int, **kwargs) -> dict:
        with self.db.connect() as conn:
            return build_programme(conn, cid, settings=self.settings, db=self.db, now_ms=now, tz=UTC, **kwargs)

    def test_continuity_across_rebuilds(self) -> None:
        cid = self._studio_channel(
            sources=[{"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "in_order"}}]
        )
        now = ANCHOR_MS
        self._build(cid, now, horizon_days=1)
        first_day = [a["rating_key"] for a in self._airings(cid, now, now + DAY_MS) if a["kind"] == "content"]
        # Next night: rebuild, keeping what already aired; the show carries on from the next episode.
        later = now + DAY_MS - 2 * HOUR_MS
        self._build(cid, later, horizon_days=2)
        whole = [a["rating_key"] for a in self._airings(cid, now, later + 2 * DAY_MS) if a["kind"] == "content"]
        self.assertEqual(whole[: len(first_day)], first_day)
        episodes = self.show_keys["show-a"]
        start = episodes.index(whole[0])
        expected = [episodes[(start + i) % len(episodes)] for i in range(len(whole))]
        self.assertEqual(whole, expected)

    def test_rotate_resumes_each_show_at_its_next_episode(self) -> None:
        cid = self._studio_channel(
            sources=[
                {"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "rotate"}},
                {"kind": "show", "ref": "show-b", "label": "Show B", "rules": {"order": "rotate"}},
            ]
        )
        self._build(cid, ANCHOR_MS, horizon_days=2)
        content = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + 2 * DAY_MS) if a["kind"] == "content"]
        for show in ("show-a", "show-b"):
            keys = [a["rating_key"] for a in content if a["rating_key"].startswith(show)]
            episodes = self.show_keys[show]
            self.assertEqual(keys, [episodes[i % len(episodes)] for i in range(len(keys))])

    def test_weights_hold_within_ten_percent_over_seven_days(self) -> None:
        cid = self._studio_channel(
            sources=[
                {"kind": "show", "ref": "show-a", "label": "Show A", "weight": 1, "rules": {"order": "in_order"}},
                {"kind": "show", "ref": "show-b", "label": "Show B", "weight": 2, "rules": {"order": "in_order"}},
            ],
        )
        a, b = self._source_ids
        self._build(cid, ANCHOR_MS, horizon_days=7)
        counts = {a: 0, b: 0}
        for airing in self._airings(cid, ANCHOR_MS, ANCHOR_MS + 7 * DAY_MS):
            if airing["kind"] == "content":
                counts[airing["source_id"]] += 1
        share_b = counts[b] / (counts[a] + counts[b])
        self.assertAlmostEqual(share_b, 2 / 3, delta=0.10 * 2 / 3)

    def test_no_repeats_within_the_window(self) -> None:
        cid = self._studio_channel(
            sources=[
                {"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "shuffle"}},
            ],
            rules={"no_repeat_days": 0.125},
        )
        self._build(cid, ANCHOR_MS, horizon_days=3)
        last = {}
        for airing in self._airings(cid, ANCHOR_MS, ANCHOR_MS + 3 * DAY_MS):
            if airing["kind"] != "content":
                continue
            key = airing["rating_key"]
            if key in last:
                self.assertGreaterEqual(airing["starts_at_ms"] - last[key], 3 * HOUR_MS, key)
            last[key] = airing["starts_at_ms"]

    def test_a_source_no_repeat_window_overrides_the_channel(self) -> None:
        cid = self._studio_channel(
            sources=[
                {"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "shuffle", "no_repeat_days": 0.125}},
            ],
            rules={"no_repeat_days": 0},
        )
        self._build(cid, ANCHOR_MS, horizon_days=2)
        last = {}
        for airing in self._airings(cid, ANCHOR_MS, ANCHOR_MS + 2 * DAY_MS):
            if airing["kind"] != "content":
                continue
            key = airing["rating_key"]
            if key in last:
                self.assertGreaterEqual(airing["starts_at_ms"] - last[key], 3 * HOUR_MS, key)
            last[key] = airing["starts_at_ms"]

    def test_block_boundaries_are_respected_and_feature_opens_the_block(self) -> None:
        cid = self._studio_channel(
            sources=[
                {"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "in_order"}},
                {"kind": "filter", "ref": "", "label": "Movies", "rules": {"order": "shuffle", "media_scope": "movies", "filters": {"genres": ["Drama"]}}},
            ],
            blocks=[
                {"days": "0000100", "start_min": 20 * 60, "end_min": 23 * 60, "pattern": "feature", "source_ids": [1]},
                {"days": "1111111", "start_min": 7 * 60, "end_min": 11 * 60, "pattern": "marathon", "source_ids": [0]},
            ],
        )
        movies_id = self._source_ids[1]
        self._build(cid, ANCHOR_MS, horizon_days=7)
        airings = self._airings(cid, ANCHOR_MS, ANCHOR_MS + 7 * DAY_MS)
        bounds = []
        for day in range(8):
            base = ANCHOR_MS - 6 * HOUR_MS + day * DAY_MS
            bounds += [base + 7 * HOUR_MS, base + 11 * HOUR_MS]
            if (day % 7) == 4:
                bounds += [base + 20 * HOUR_MS, base + 23 * HOUR_MS]
        for airing in airings:
            for bound in bounds:
                self.assertFalse(airing["starts_at_ms"] < bound < airing["ends_at_ms"], (airing, bound))
        friday_8pm = ANCHOR_MS - 6 * HOUR_MS + 4 * DAY_MS + 20 * HOUR_MS
        opener = [a for a in airings if a["starts_at_ms"] == friday_8pm]
        self.assertEqual(len(opener), 1)
        self.assertEqual(opener[0]["source_id"], movies_id)
        self.assertEqual(opener[0]["media_type"], "movie")
        self.assertEqual(opener[0]["why"], "Friday feature")
        morning = [a for a in airings if a["kind"] == "content" and ANCHOR_MS + HOUR_MS <= a["starts_at_ms"] < ANCHOR_MS + 5 * HOUR_MS]
        self.assertTrue(morning and all(a["rating_key"].startswith("show-a") for a in morning))

    def test_a_feature_source_opens_the_block_then_the_block_pool_plays(self) -> None:
        cid = self._studio_channel(
            sources=[
                {"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "in_order"}},
                {"kind": "filter", "ref": "", "label": "Movies", "rules": {"order": "shuffle", "media_scope": "movies", "filters": {"genres": ["Drama"]}}},
            ],
            blocks=[
                {
                    "days": "0000100", "start_min": 20 * 60, "end_min": 23 * 60, "pattern": "feature",
                    "source_ids": [0], "feature_source_id": 1, "label": "Friday Feature",
                },
            ],
        )
        show_id, movies_id = self._source_ids
        self._build(cid, ANCHOR_MS, horizon_days=7)
        airings = self._airings(cid, ANCHOR_MS, ANCHOR_MS + 7 * DAY_MS)
        friday_8pm = ANCHOR_MS - 6 * HOUR_MS + 4 * DAY_MS + 20 * HOUR_MS
        block = [a for a in airings if a["kind"] == "content" and friday_8pm <= a["starts_at_ms"] < friday_8pm + 3 * HOUR_MS]
        self.assertEqual(block[0]["starts_at_ms"], friday_8pm)
        self.assertEqual(block[0]["source_id"], movies_id)
        self.assertEqual(block[0]["media_type"], "movie")
        self.assertTrue(len(block) > 1 and all(a["source_id"] == show_id for a in block[1:]), block)

    def test_six_hour_freeze_and_pins_survive_a_rebuild(self) -> None:
        cid = self._studio_channel(
            sources=[{"kind": "filter", "ref": "", "label": "Movies", "rules": {"order": "shuffle", "media_scope": "movies"}}]
        )
        self._build(cid, ANCHOR_MS, horizon_days=3)
        before = self._airings(cid, ANCHOR_MS, ANCHOR_MS + 3 * DAY_MS)
        pin = next(a for a in before if a["kind"] == "content" and a["starts_at_ms"] > ANCHOR_MS + DAY_MS)
        with self.db.connect() as conn:
            edit_airing(conn, cid, pin["id"], "pin", now_ms=ANCHOR_MS)
            store.update_source(conn, cid, self._source_ids[0], {"rules": {"order": "shuffle", "media_scope": "tv"}})
        later = ANCHOR_MS + 2 * HOUR_MS
        self._build(cid, later, horizon_days=3)
        after = self._airings(cid, ANCHOR_MS, ANCHOR_MS + 3 * DAY_MS)
        frozen_before = [(a["id"], a["rating_key"]) for a in before if a["starts_at_ms"] < later + FREEZE_MS]
        frozen_after = [(a["id"], a["rating_key"]) for a in after if a["starts_at_ms"] < later + FREEZE_MS]
        self.assertEqual(frozen_after, frozen_before)
        self.assertIn(pin["id"], {a["id"] for a in after})
        self.assertTrue(any(a["kind"] == "content" and a["media_type"] == "episode" for a in after))
        ordered = sorted(after, key=lambda a: a["starts_at_ms"])
        for prev, nxt in zip(ordered, ordered[1:]):
            self.assertLessEqual(prev["ends_at_ms"], nxt["starts_at_ms"], (prev, nxt))

    def test_skip_air_next_swap_and_preview(self) -> None:
        cid = self._studio_channel(
            sources=[{"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "in_order"}}]
        )
        self._build(cid, ANCHOR_MS, horizon_days=1)
        content = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        with self.db.connect() as conn:
            # Edits are outside the 6-hour lock: "now" sits six hours before the anchor.
            edit_airing(conn, cid, content[2]["id"], "skip", settings=self.settings, db=self.db, now_ms=ANCHOR_MS - FREEZE_MS, tz=UTC)
        keys = [a["rating_key"] for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        self.assertEqual(keys[:2], [content[0]["rating_key"], content[1]["rating_key"]])
        self.assertEqual(keys[2], content[3]["rating_key"])

        later = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        target = later[6]
        with self.db.connect() as conn:
            edit_airing(conn, cid, target["id"], "air_next", settings=self.settings, db=self.db, now_ms=ANCHOR_MS + MIN - FREEZE_MS, tz=UTC)
        moved = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        self.assertEqual(moved[1]["rating_key"], target["rating_key"])
        self.assertTrue(moved[1]["pinned"])

        with self.db.connect() as conn:
            edit_airing(conn, cid, moved[3]["id"], "swap", rating_key="movie-03", settings=self.settings, db=self.db, now_ms=ANCHOR_MS + MIN - FREEZE_MS, tz=UTC)
        swapped = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        self.assertEqual(swapped[3]["rating_key"], "movie-03")
        self.assertEqual(swapped[4]["rating_key"], moved[3]["rating_key"], "the replaced episode airs next")

        with self.db.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM live_airings").fetchone()[0]
            rows = preview(
                conn,
                cid,
                {"sources": [{"kind": "show", "ref": "show-b", "label": "Show B", "rules": {"order": "in_order"}}]},
                settings=self.settings,
                db=self.db,
                now_ms=ANCHOR_MS + MIN,
                tz=UTC,
            )
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM live_airings").fetchone()[0], count)
        self.assertTrue(any(r["rating_key"].startswith("show-b") for r in rows if r["kind"] == "content"))

    def test_the_next_six_hours_are_locked_and_air_next_lands_after_them(self) -> None:
        cid = self._studio_channel(
            sources=[{"kind": "show", "ref": "show-a", "label": "Show A", "rules": {"order": "in_order"}}]
        )
        self._build(cid, ANCHOR_MS, horizon_days=1)
        content = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        soon = next(a for a in content if ANCHOR_MS < a["starts_at_ms"] < ANCHOR_MS + FREEZE_MS)
        for action in ("skip", "swap", "air_next"):
            with self.db.connect() as conn, self.assertRaises(AiringError):
                edit_airing(conn, cid, soon["id"], action, rating_key="movie-03", settings=self.settings, db=self.db, now_ms=ANCHOR_MS, tz=UTC)
        with self.db.connect() as conn:
            edit_airing(conn, cid, soon["id"], "pin", settings=self.settings, db=self.db, now_ms=ANCHOR_MS, tz=UTC)
        late = [a for a in content if a["starts_at_ms"] >= ANCHOR_MS + 10 * HOUR_MS][1]
        with self.db.connect() as conn:
            edit_airing(conn, cid, late["id"], "air_next", settings=self.settings, db=self.db, now_ms=ANCHOR_MS, tz=UTC)
            options = swap_options(conn, cid, soon["id"], settings=self.settings, db=self.db, now_ms=ANCHOR_MS)
        after = [a for a in self._airings(cid, ANCHOR_MS, ANCHOR_MS + DAY_MS) if a["kind"] == "content"]
        first_unlocked = next(a for a in after if a["starts_at_ms"] >= ANCHOR_MS + FREEZE_MS)
        self.assertEqual(first_unlocked["rating_key"], late["rating_key"])
        self.assertTrue(options["locked"])
        self.assertTrue(options["options"][0]["original"])


if __name__ == "__main__":
    unittest.main()
