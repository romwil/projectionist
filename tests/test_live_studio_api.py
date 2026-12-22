"""Live Studio owner API (phase 1c)."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

MIN = 60 * 1000
HOUR = 60 * MIN


class LiveStudioApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        (self.data_dir / "settings.json").write_text(
            json.dumps({"features": {"live_channels_enabled": True, "live_studio": True}}),
            encoding="utf-8",
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        self.db = app_mod._db()
        self._seed()

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        for key in ("PROJECTIONIST_SKIP_DOTENV", "LLM_PROVIDER"):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _seed(self) -> None:
        self.db.upsert_library_item(
            {"rating_key": "show-a", "tmdb_id": 9001, "media_type": "show", "title": "Show A", "content_rating": "TV-G", "runtime_minutes": 22}
        )
        show = self.db.library_item_by_rating_key("show-a")
        with self.db.connect() as conn:
            for episode in range(1, 11):
                conn.execute(
                    """
                    INSERT INTO library_episodes
                        (show_item_id, rating_key, season_number, episode_number, title, runtime_minutes, duration_ms)
                    VALUES (?, ?, 1, ?, ?, 22, ?)
                    """,
                    (int(show["id"]), f"show-a-e{episode}", episode, f"Episode {episode}", 22 * MIN),
                )
        for index in range(4):
            self.db.upsert_library_item(
                {
                    "rating_key": f"movie-{index}",
                    "tmdb_id": 8000 + index,
                    "media_type": "movie",
                    "title": f"Movie {index}",
                    "content_rating": "PG",
                    "runtime_minutes": 95,
                    "duration_ms": 95 * MIN,
                }
            )

    def _wait(self, channel_id: str) -> dict:
        for _ in range(200):
            job = self.client.get(f"/api/admin/live-studio/channels/{channel_id}/job").json()
            if job.get("state") != "running":
                return job
            time.sleep(0.02)
        self.fail("rebuild never finished")

    def _create(self, **extra) -> str:
        body = {
            "name": "Example Channel",
            "sources": [{"kind": "show", "ref": "show-a", "label": "Show A", "order": "in_order"}],
            **extra,
        }
        resp = self.client.post("/api/admin/live-studio/channels", json=body)
        self.assertEqual(resp.status_code, 200, resp.text)
        cid = resp.json()["id"]
        self.assertEqual(self._wait(cid)["state"], "done")
        return cid

    def test_off_answers_404(self) -> None:
        path = self.data_dir / "settings.json"
        path.write_text(json.dumps({"features": {"live_channels_enabled": True, "live_studio": False}}), encoding="utf-8")
        self.assertFalse(self.app_mod._settings().features.live_studio)
        self.assertEqual(self.client.get("/api/admin/live-studio/channels").status_code, 404)
        path.write_text(json.dumps({"features": {"live_channels_enabled": True, "live_studio": True}}), encoding="utf-8")
        self.assertEqual(self.client.get("/api/admin/live-studio/channels").status_code, 200)

    def test_board_list_carries_health_tonight_and_summary(self) -> None:
        cid = self._create(number=130)
        self._create(number=131, name="Off channel", enabled=False)
        body = self.client.get("/api/admin/live-studio/channels").json()
        row = next(c for c in body["channels"] if c["id"] == cid)
        self.assertEqual(row["sources_brief"], [{"kind": "show", "label": "Show A"}])
        self.assertEqual(row["block_count"], 0)
        self.assertIn(row["health"]["state"], {"ok", "warn"})
        self.assertIn("thinnest_day", row["health"])
        self.assertIn("tonight", row)
        board = body["board"]
        self.assertEqual((board["on_air"], board["total"]), (1, 2))
        self.assertEqual(board["next_rebuild_at"], "04:00")
        self.assertGreater(board["built_to_ms"], 0)
        # Ten 22-minute episodes loop within the day: the board says so.
        self.assertTrue(any("repeats titles" in n["text"] for n in board["needs_a_look"]))

    def test_pool_stats_probe_and_show_picker(self) -> None:
        cid = self._create(number=140)
        source = self.client.get(f"/api/admin/live-studio/channels/{cid}/sources").json()["sources"][0]
        self.assertEqual((source["match_count"], source["match_minutes"]), (10, 220))
        probe = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/sources/probe",
            json={"kind": "show", "ref": "show-a", "label": "Show A", "season_from": 2},
        ).json()
        self.assertEqual(probe["match_count"], 0)
        probe = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/sources/probe",
            json={"kind": "show", "ref": "show-a", "label": "Show A"},
        ).json()
        self.assertEqual(probe["match_count"], 10)
        self.assertEqual(probe["sample"][0]["show_title"], "Show A")
        shows = self.client.get("/api/admin/live-studio/picker/shows", params={"q": "show"}).json()["shows"]
        self.assertEqual(len(shows), 1)
        self.assertEqual(
            {k: shows[0][k] for k in ("rating_key", "season_count", "seasons", "episode_count", "minutes")},
            {"rating_key": "show-a", "season_count": 1, "seasons": [1], "episode_count": 10, "minutes": 220},
        )
        self.assertEqual(self.client.get("/api/admin/live-studio/picker/shows", params={"q": "nope"}).json()["shows"], [])
        week = self.client.post(f"/api/admin/live-studio/channels/{cid}/preview", json={"hours": 168}).json()
        self.assertEqual(week["hours"], 168)
        self.assertGreater(week["airings"][-1]["ends_at_ms"] - week["airings"][0]["starts_at_ms"], 6 * 24 * 3600 * 1000)

    def test_look_and_health_missing_titles_logo_and_quarter_hour(self) -> None:
        self.db.create_curated_list(list_id="list-1", user_id=None, name="Example List")
        self.db.add_curated_list_item(
            item_id="i-in", list_id="list-1", user_id=None, tmdb_id=8000, tvdb_id=None, media_type="movie", title="Movie 0"
        )
        self.db.add_curated_list_item(
            item_id="i-out", list_id="list-1", user_id=None, tmdb_id=7777, tvdb_id=None, media_type="movie", title="Missing Movie"
        )
        cid = self._create(sources=[{"kind": "list", "ref": "list-1", "label": "Example List"}])
        look = self.client.get(f"/api/admin/live-studio/channels/{cid}/look-health")
        self.assertEqual(look.status_code, 200, look.text)
        body = look.json()
        self.assertEqual([m["title"] for m in body["missing"]], ["Missing Movie"])
        self.assertEqual(body["missing"][0]["source_label"], "Example List")
        self.assertTrue(body["missing"][0]["can_remove"])
        self.assertFalse(body["seerr"])
        self.assertEqual(body["filler"]["configured"], bool(body["filler"]["folders"]))
        no_seerr = self.client.post(f"/api/admin/live-studio/channels/{cid}/missing/request", json={"item_ids": ["i-out"]})
        self.assertEqual(no_seerr.status_code, 400)
        removed = self.client.post(f"/api/admin/live-studio/channels/{cid}/missing/remove", json={"item_ids": ["i-out", "i-in"]})
        self.assertEqual(removed.json()["removed"], ["i-out"])
        self._wait(cid)
        self.assertEqual(self.client.get(f"/api/admin/live-studio/channels/{cid}/look-health").json()["missing"], [])

        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        bad = self.client.post(f"/api/admin/live-studio/channels/{cid}/logo", files={"file": ("x.svg", b"<svg/>", "image/svg+xml")})
        self.assertEqual(bad.status_code, 400)
        up = self.client.post(f"/api/admin/live-studio/channels/{cid}/logo", files={"file": ("logo.png", png, "image/png")})
        self.assertEqual(up.status_code, 200, up.text)
        icon = up.json()["icon_url"]
        self.assertTrue(icon.startswith(f"/api/live-studio/logos/{cid}?v="))
        served = self.client.get(icon)
        self.assertEqual((served.status_code, served.headers["content-type"]), (200, "image/png"))
        self.assertEqual(self.client.delete(f"/api/admin/live-studio/channels/{cid}/logo").status_code, 200)
        self.assertEqual(self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["icon_url"], "")
        # Back to the auto logo, drawn as a PNG.
        auto = self.client.get(icon)
        self.assertEqual((auto.status_code, auto.headers["content-type"]), (200, "image/png"))
        self.assertNotEqual(auto.content, png)
        self.assertEqual(self.client.get("/api/live-studio/logos/no-such-channel").status_code, 404)

        self.client.patch(f"/api/admin/live-studio/channels/{cid}", json={"rules": {"pad_max_ms": 0}})
        self.assertEqual(self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["rules"]["pad_max_ms"], 0)
        self._wait(cid)
        self.client.patch(f"/api/admin/live-studio/channels/{cid}", json={"rules": {"pad_max_ms": None}})
        self.assertNotIn("pad_max_ms", self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["rules"])
        self._wait(cid)

    def test_draft_from_a_sentence_previews_without_saving_then_creates_with_blocks(self) -> None:
        from unittest.mock import patch

        answer = {
            "name": "Example Draft",
            "summary": "Show A in the morning, movies at night.",
            "sources": [
                {"key": "a", "use": "S1", "weight": "high"},
                {"key": "b", "use": "filter", "genres": ["Drama"], "label": "Drama"},
            ],
            "blocks": [{"label": "Mornings", "days": "daily", "start": "06:00", "end": "12:00", "sources": ["a"]}],
        }
        self.db.upsert_library_item(
            {"rating_key": "movie-d", "tmdb_id": 8100, "media_type": "movie", "title": "Movie D",
             "genres": "Drama", "runtime_minutes": 95, "duration_ms": 95 * MIN}
        )
        with patch(
            "projectionist.live_channels.studio_draft.household_llm",
            return_value=lambda _messages: json.dumps(answer),
        ):
            resp = self.client.post("/api/admin/live-studio/draft", json={"sentence": "Show A mornings, drama at night"})
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["source"], "curator")
        self.assertEqual(body["channel"]["name"], "Example Draft")
        self.assertFalse(body["channel"]["enabled"])
        self.assertEqual(body["channel"]["rules"]["intent"], "Show A mornings, drama at night")
        self.assertEqual(body["channel"]["blocks"][0]["source_ids"], ["#0"])
        self.assertTrue(body["airings"], "the draft's first day is previewed")
        self.assertEqual(self.client.get("/api/admin/live-studio/channels").json()["channels"], [], "nothing saved")
        again = self.client.get(f"/api/admin/live-studio/draft/{body['id']}").json()
        self.assertEqual(again["channel"]["name"], "Example Draft")
        self.assertEqual(self.client.get("/api/admin/live-studio/draft/nope").status_code, 404)

        created = self.client.post("/api/admin/live-studio/channels", json=body["channel"])
        self.assertEqual(created.status_code, 200, created.text)
        cid = created.json()["id"]
        self._wait(cid)
        detail = self.client.get(f"/api/admin/live-studio/channels/{cid}").json()
        first = detail["sources"][0]["id"]
        self.assertEqual(detail["blocks"][0]["source_ids"], [first])
        self.assertEqual(detail["blocks"][0]["label"], "Mornings")
        bad = dict(body["channel"], number=None, blocks=[dict(body["channel"]["blocks"][0], source_ids=["#9"])])
        self.assertEqual(self.client.post("/api/admin/live-studio/channels", json=bad).status_code, 400)

    def test_a_long_description_drafts_and_a_refusal_says_why(self) -> None:
        import asyncio
        from unittest.mock import patch

        from projectionist.agent.tools import ToolRegistry
        from projectionist.config_store import load_merged_settings
        from projectionist.library.db import DEFAULT_LENS_ID

        registry = ToolRegistry(
            self.db, load_merged_settings(self.data_dir), DEFAULT_LENS_ID, user_id="owner", user_role="owner"
        )
        sentence = "Show A around the clock, in order, with filler between episodes. " * 15 + "Start every show on the quarter hour."
        seen = []

        def llm(messages):
            seen.append(messages[1]["content"])
            return json.dumps({"name": "Example", "sources": [{"use": "S1"}]})

        def draft():
            return json.loads(asyncio.run(registry.execute("draft_live_channel", {"sentence": sentence})))

        with patch("projectionist.live_channels.studio_draft.household_llm", return_value=llm):
            out = draft()
        self.assertTrue(out.get("ok"), out)
        self.assertIn("quarter hour", seen[0], "the whole description reaches the curator")
        with patch(
            "projectionist.live_channels.studio_draft.household_llm", return_value=lambda _m: "no"
        ):
            out = draft()
        self.assertTrue(out["error"])
        self.assertTrue(out["stop_retrying"], "rewording the same thing never helps")

    def test_draft_without_an_llm_is_a_keyword_match_and_a_bad_answer_is_422(self) -> None:
        from unittest.mock import patch

        with patch("projectionist.live_channels.studio_draft.household_llm", return_value=None):
            body = self.client.post("/api/admin/live-studio/draft", json={"sentence": "comedy movies"}).json()
        self.assertEqual(body["source"], "keywords")
        with patch(
            "projectionist.live_channels.studio_draft.household_llm",
            return_value=lambda _messages: "no idea",
        ):
            resp = self.client.post("/api/admin/live-studio/draft", json={"sentence": "comedy movies"})
        self.assertEqual(resp.status_code, 422)

    def test_the_curator_gets_the_draft_tool_only_with_live_studio_on(self) -> None:
        from projectionist.agent.tools._definitions import build_tool_definitions

        def names(settings):
            return {t["function"]["name"] for t in build_tool_definitions(settings, role="owner")}

        on = self.app_mod._settings()
        self.assertIn("draft_live_channel", names(on))
        self.assertNotIn("create_live_channel", names(on))
        import copy

        off = copy.deepcopy(on)
        off.features.live_studio = False
        self.assertIn("create_live_channel", names(off))
        self.assertNotIn("draft_live_channel", names(off))
        household = copy.deepcopy(on)
        household.features.multi_user_enabled = True
        member_tools = {t["function"]["name"] for t in build_tool_definitions(household, role="member")}
        self.assertNotIn("draft_live_channel", member_tools)

    def _drama_channel(self, **rules) -> str:
        for index in range(6):
            self.db.upsert_library_item(
                {"rating_key": f"drama-{index}", "tmdb_id": 8200 + index, "media_type": "movie", "title": f"Drama {index}",
                 "genres": "Drama", "content_rating": "PG", "runtime_minutes": 95, "duration_ms": 95 * MIN}
            )
        self.db.upsert_library_item(
            {"rating_key": "comedy-0", "tmdb_id": 8300, "media_type": "movie", "title": "Comedy 0",
             "genres": "Comedy", "runtime_minutes": 95, "duration_ms": 95 * MIN}
        )
        return self._create(
            sources=[{"kind": "items", "label": "Two dramas", "rating_keys": ["drama-0", "drama-1"]}],
            rules=rules,
        )

    def test_restock_asks_now_suggests_titles_and_applies_the_ones_chosen(self) -> None:
        from unittest.mock import patch

        cid = self._drama_channel(intent="Quiet dramas")
        state = self.client.get(f"/api/admin/live-studio/channels/{cid}/curator").json()
        self.assertEqual((state["restock_mode"], state["restock"]), ("off", None))
        with patch("projectionist.live_channels.studio_draft.household_llm", return_value=None):
            made = self.client.post(f"/api/admin/live-studio/channels/{cid}/restock").json()["restock"]
        self.assertEqual(made["status"], "pending")
        self.assertEqual(made["picked_by"], "genres")
        keys = [p["rating_key"] for p in made["picks"]]
        self.assertTrue(set(keys) <= {f"drama-{i}" for i in range(2, 6)}, keys)
        self.assertNotIn("comedy-0", keys)
        self.assertNotIn("drama-0", keys, "already on the channel")
        self.assertEqual(self.client.get(f"/api/admin/live-studio/channels/{cid}/curator").json()["restock"]["id"], made["id"])

        applied = self.client.post(
            f"/api/admin/live-studio/suggestions/{made['id']}/apply", json={"rating_keys": keys[:1]}
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        self._wait(cid)
        sources = self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["sources"]
        restock = [s for s in sources if s["label"] == "Curator restock"]
        self.assertEqual(len(restock), 1)
        self.assertEqual(restock[0]["rules"]["rating_keys"], keys[:1])
        again = self.client.post(f"/api/admin/live-studio/suggestions/{made['id']}/apply", json={})
        self.assertEqual(again.status_code, 409)

    def test_restock_with_the_llm_keeps_only_candidates_and_dismiss_closes_it(self) -> None:
        from unittest.mock import patch

        cid = self._drama_channel()
        answer = json.dumps({"picks": [{"id": "T1", "why": "A quiet one."}, {"id": "T99", "why": "Invented."}]})
        with patch("projectionist.live_channels.studio_draft.household_llm", return_value=lambda _m: answer):
            made = self.client.post(f"/api/admin/live-studio/channels/{cid}/restock").json()["restock"]
        self.assertEqual(made["picked_by"], "curator")
        self.assertEqual([p["why"] for p in made["picks"]], ["A quiet one."])
        self.assertEqual(self.client.post(f"/api/admin/live-studio/suggestions/{made['id']}/dismiss").status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/admin/live-studio/channels/{cid}/curator").json()["restock"]["status"], "dismissed"
        )

    def test_the_nightly_pass_restocks_thin_channels_by_mode_and_tells_the_owner(self) -> None:
        from unittest.mock import patch

        from projectionist.live_channels import studio_curator as cur

        suggest = self._drama_channel(restock="suggest")
        settings = self.app_mod._settings()
        with patch.object(cur, "needs_restock", return_value=None):
            self.assertEqual(cur.run_all_restocks(settings, self.db), 0, "not thin: nothing to do")
        with patch.object(cur, "needs_restock", return_value="Thursday runs thin"), patch(
            "projectionist.live_channels.studio_draft.household_llm", return_value=None
        ):
            self.assertEqual(cur.run_all_restocks(settings, self.db), 1)
            self.assertEqual(cur.run_all_restocks(settings, self.db), 0, "quiet for a week after a suggestion")
        latest = self.client.get(f"/api/admin/live-studio/channels/{suggest}/curator").json()["restock"]
        self.assertEqual((latest["status"], latest["reason"]), ("pending", "Thursday runs thin"))
        owners = cur.owner_ids(self.db)
        self.assertTrue(owners)
        cards = [n for n in self.db.list_notifications_for_user(owners[0]) if n["kind"] == "live-studio"]
        self.assertEqual(len(cards), 1)
        self.assertIn("suggests", cards[0]["title"])
        self.assertEqual(cards[0]["payload"]["path"], f"/admin/live-channels/studio/{suggest}/pool")

        self.client.patch(f"/api/admin/live-studio/channels/{suggest}", json={"rules": {"restock": "auto"}})
        self._wait(suggest)
        with patch.object(cur, "needs_restock", return_value="titles repeat too often"), patch(
            "projectionist.live_channels.studio_draft.household_llm", return_value=None
        ):
            self.assertIsNotNone(cur.run_restock(settings, self.db, suggest, now=time.time() + 8 * 86400))
        self._wait(suggest)
        latest = self.client.get(f"/api/admin/live-studio/channels/{suggest}/curator").json()["restock"]
        self.assertEqual(latest["status"], "applied")
        labels = [s["label"] for s in self.client.get(f"/api/admin/live-studio/channels/{suggest}").json()["sources"]]
        self.assertIn("Curator restock", labels)

    def test_weekly_tune_up_reads_what_was_watched_and_applies_in_one_tap(self) -> None:
        from projectionist.live_channels import studio_curator as cur
        from projectionist.live_channels import studio_store as store

        self._drama_channel()
        cid = self._create(
            sources=[
                {"kind": "items", "label": "Loved", "rating_keys": ["drama-0"]},
                {"kind": "items", "label": "Ignored", "rating_keys": ["drama-1"]},
            ]
        )
        self._wait(cid)
        settings = self.app_mod._settings()
        now = time.time()
        with store.connect(settings, db=self.db) as conn:
            src = {s["label"]: s["id"] for s in store.list_sources(conn, cid)}
            for day in range(1, 6):
                start = int((now - day * 86400) * 1000)
                for offset, (label, key) in enumerate((("Loved", "drama-0"), ("Ignored", "drama-1"))):
                    s0 = start + offset * 2 * HOUR
                    conn.execute(
                        "INSERT INTO live_airings (id, channel_id, starts_at_ms, ends_at_ms, kind, rating_key, title, source_id)"
                        " VALUES (?, ?, ?, ?, 'content', ?, ?, ?)",
                        (f"past-{day}-{offset}", cid, s0, s0 + HOUR, key, label, src[label]),
                    )
                    if label == "Loved" and day <= 4:
                        conn.execute(
                            "INSERT INTO play_events (event_id, session_id, user_id, client, rating_key, kind, at)"
                            " VALUES (?, ?, 'u1', 'web', ?, 'open', ?)",
                            (f"ev-{day}", f"s-{day}", key, (s0 + 60_000) / 1000),
                        )
        made = cur.run_tuneup(settings, self.db, cid, now=now)
        self.assertIsNotNone(made)
        moves = {c["label"]: (c["from"], c["to"]) for c in made["changes"]}
        self.assertEqual(moves, {"Loved": ("normal", "high"), "Ignored": ("normal", "low")})
        self.assertIsNone(cur.run_tuneup(settings, self.db, cid, now=now + 3600), "once a week")
        card = [n for n in self.db.list_notifications_for_user(cur.owner_ids(self.db)[0]) if n["kind"] == "live-studio"][0]
        self.assertEqual(card["payload"]["suggestion_id"], made["id"])
        self.assertIn("Play more Loved", card["body"])

        state = self.client.get(f"/api/admin/live-studio/channels/{cid}/curator").json()
        self.assertEqual((state["week"]["aired"], state["week"]["watched"]), (10, 4))
        applied = self.client.post(f"/api/admin/live-studio/suggestions/{made['id']}/apply", json={}).json()
        self.assertEqual(applied["changed"], 2)
        self._wait(cid)
        weights = {s["label"]: s["weight"] for s in self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["sources"]}
        self.assertEqual(weights, {"Loved": store.WEIGHTS["high"], "Ignored": store.WEIGHTS["low"]})

    def test_the_guide_carries_why_and_the_curator_explains_it(self) -> None:
        from unittest.mock import patch

        from projectionist.live_channels import studio_curator as cur
        from projectionist.live_channels.guide import _normalize_program
        from projectionist.live_channels.native_schedule import guide_programs

        cid = self._drama_channel()
        self._wait(cid)
        settings = self.app_mod._settings()
        rows = guide_programs({"id": cid, "studio": True}, now=time.time(), window_seconds=6 * 3600, settings=settings)
        cell = next(_normalize_program(r) for r in rows if r.get("airing_id"))
        self.assertEqual(cell["why"], "From Two dramas")
        aid = cell["airing_id"]

        url = f"/api/live-studio/channels/{cid}/airings/{aid}/why"
        with patch("projectionist.live_channels.studio_draft.household_llm", return_value=None):
            plain = self.client.get(url).json()
        self.assertEqual((plain["by"], plain["because"]), ("schedule", "Airing because: from Two dramas on Example Channel."))
        cur._WHY_CACHE.clear()
        seen = []

        def llm(messages):
            seen.append(messages[1]["content"])
            return "Airing because the channel saves its quiet dramas for now."

        with patch("projectionist.live_channels.studio_draft.household_llm", return_value=llm):
            told = self.client.get(url).json()
            again = self.client.get(url).json()
        self.assertEqual(told["by"], "curator")
        self.assertTrue(told["because"].startswith("Airing because the channel"))
        self.assertEqual(again["because"], told["because"])
        self.assertEqual(len(seen), 1, "an expansion is asked for once")
        self.assertIn("SCHEDULER'S REASON: From Two dramas", seen[0])
        self.assertEqual(self.client.get(f"/api/live-studio/channels/{cid}/airings/nope/why").status_code, 404)

        from projectionist.web.auth import get_current_user_dep

        self.app_mod.app.dependency_overrides[get_current_user_dep] = lambda: {
            "id": "kid-1", "role": "member", "is_youth": True,
        }
        try:
            self.assertEqual(self.client.get(url).status_code, 404, "an adults channel stays hidden from a youth member")
        finally:
            self.app_mod.app.dependency_overrides.pop(get_current_user_dep, None)

    def _members(self) -> None:
        with self.db.connect() as conn:
            for uid, youth in (("adult-1", 0), ("youth-1", 1)):
                conn.execute(
                    "INSERT INTO users (id, display_name, role, created_at, is_youth, disabled) VALUES (?, ?, 'member', 1.0, ?, 0)",
                    (uid, uid, youth),
                )

    def _live_cards(self, uid: str) -> list:
        return [n for n in self.db.list_notifications_for_user(uid) if n["kind"] == "live-studio"]

    def test_a_watch_party_with_notify_reaches_the_bells_of_those_who_can_watch(self) -> None:
        self._members()
        cid = self._drama_channel()
        self._wait(cid)
        start = int(time.time() * 1000) + 2 * 24 * 3600 * 1000
        made = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/specials",
            json={"kind": "airing", "starts_at_ms": start, "rating_key": "drama-3", "title": "Watch party",
                  "why": "Popcorn at eight.", "notify": True},
        )
        self.assertEqual(made.status_code, 200, made.text)
        self.assertGreaterEqual(made.json()["notified"], 1)
        card = self._live_cards("adult-1")[0]
        self.assertTrue(card["title"].startswith("Watch party · "), card["title"])
        self.assertIn("on Example Channel", card["title"])
        self.assertEqual(card["body"], "Popcorn at eight.")
        self.assertEqual(card["payload"]["path"], f"/live/watch?channel={cid}")
        self.assertEqual(self._live_cards("youth-1"), [], "not a youth-safe channel")

        quiet = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/specials",
            json={"kind": "airing", "starts_at_ms": start + 6 * HOUR, "rating_key": "drama-4", "title": "Quiet one"},
        ).json()
        self.assertNotIn("notified", quiet)
        self.assertEqual(len(self._live_cards("adult-1")), 1)
        later = self.client.patch(
            f"/api/admin/live-studio/channels/{cid}/specials/{quiet['id']}", json={"notify": True}
        ).json()
        self.assertGreaterEqual(later["notified"], 1)
        self.assertEqual(len(self._live_cards("adult-1")), 2)
        again = self.client.patch(f"/api/admin/live-studio/channels/{cid}/specials/{quiet['id']}", json={"notify": True}).json()
        self.assertEqual(again["notified"], 0, "turning it on twice tells nobody twice")

        from projectionist.live_channels.guide import _normalize_program
        from projectionist.live_channels.native_schedule import guide_programs

        rows = guide_programs(
            {"id": cid, "studio": True}, now=start / 1000 - 60, window_seconds=3600, settings=self.app_mod._settings()
        )
        party = next(_normalize_program(r) for r in rows if r.get("why") == "Popcorn at eight.")
        self.assertTrue(party["special"])

    def test_channels_that_join_holidays_get_a_takeover_from_the_holiday_lineup(self) -> None:
        from datetime import date
        from unittest.mock import patch

        from projectionist.live_channels import studio_curator as cur
        from projectionist.live_channels import studio_store as store
        from projectionist.live_channels.native_schedule import load_schedule, save_schedule

        cid = self._drama_channel(holiday_takeover={"start_min": 18 * 60, "end_min": 22 * 60})
        other = self._create(sources=[{"kind": "items", "label": "Plain", "rating_keys": ["drama-2"]}])
        self._wait(cid)
        self._wait(other)
        settings = self.app_mod._settings()
        doc = load_schedule(settings)
        doc.setdefault("channels", {})["holiday-example"] = {
            "id": "holiday-example", "name": "Example Holiday", "number": 190,
            "items": [{"type": "content", "plex_rating_key": "drama-5", "title": "Drama 5", "duration_ms": 95 * MIN}],
        }
        save_schedule(doc, settings)
        today = date.today()
        noon = time.mktime((today.year, today.month, today.day, 12, 0, 0, 0, 0, -1))
        holidays = [{"id": "example", "name": "Example Holiday"}]
        with patch("projectionist.live_channels.holiday_channel.active_live_holidays", return_value=holidays), patch(
            "projectionist.live_channels.holiday_channel.holiday_channel_id", return_value="holiday-example"
        ):
            self.assertEqual(cur.run_holiday_takeovers(settings, self.db, today=today, now=noon), 2, "tonight and tomorrow")
            self.assertEqual(cur.run_holiday_takeovers(settings, self.db, today=today, now=noon), 0, "made once")
        with store.connect(settings, db=self.db) as conn:
            specials = store.list_specials(conn, cid)
            holiday_src = [s for s in store.list_sources(conn, cid) if s["kind"] == "holiday"]
            self.assertEqual(store.list_specials(conn, other), [], "only channels that join holidays")
        self.assertEqual({s["kind"] for s in specials}, {"takeover"})
        self.assertEqual(len(holiday_src), 1)
        self.assertTrue(holiday_src[0]["rules"]["takeover_only"])
        self._wait(cid)
        tonight = self.client.get(
            f"/api/admin/live-studio/channels/{cid}/programme",
            params={"from": int((noon + 7 * 3600) * 1000), "to": int((noon + 9 * 3600) * 1000)},
        ).json()["airings"]
        self.assertTrue(any(a["rating_key"] == "drama-5" for a in tonight), tonight)
        morning = self.client.get(
            f"/api/admin/live-studio/channels/{cid}/programme",
            params={"from": int((noon + 22 * 3600) * 1000), "to": int((noon + 30 * 3600) * 1000)},
        ).json()["airings"]
        self.assertFalse(any(a["rating_key"] == "drama-5" for a in morning), "the holiday lineup stays in its block")

    def test_settings_save_without_the_flag_keeps_it(self) -> None:
        resp = self.client.put("/api/settings", json={"features": {"live_channels_enabled": True}})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(self.app_mod._settings().features.live_studio)

    def test_channel_crud_programme_and_preview(self) -> None:
        cid = self._create(number=120)
        detail = self.client.get(f"/api/admin/live-studio/channels/{cid}").json()
        self.assertEqual(detail["number"], 120)
        self.assertEqual(detail["sources"][0]["match_count"], 10)
        self.assertIsNotNone(detail["on_now"])
        programme = self.client.get(f"/api/admin/live-studio/channels/{cid}/programme").json()
        content = [a for a in programme["airings"] if a["kind"] == "content"]
        self.assertTrue(content)
        self.assertTrue(content[0]["why"].startswith("Next episode of Show A"))

        other = self._create(number=121, name="Second")
        self.assertEqual(
            self.client.patch(f"/api/admin/live-studio/channels/{other}", json={"number": 120}).status_code, 409
        )
        resp = self.client.post(
            "/api/admin/live-studio/channels/reorder", json={"ids": [other, cid], "renumber": True, "start_number": 300}
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        listed = self.client.get("/api/admin/live-studio/channels").json()["channels"]
        self.assertEqual([(c["id"], c["number"]) for c in listed], [(other, 300), (cid, 301)])
        # The Board's drag: no start number, so the channels swap today's numbers.
        resp = self.client.post("/api/admin/live-studio/channels/reorder", json={"ids": [cid, other], "renumber": True})
        self.assertEqual(resp.status_code, 200, resp.text)
        listed = self.client.get("/api/admin/live-studio/channels").json()["channels"]
        self.assertEqual([(c["id"], c["number"]) for c in listed], [(cid, 300), (other, 301)])

        dup = self.client.post(f"/api/admin/live-studio/channels/{cid}/duplicate").json()
        self.assertFalse(dup["enabled"])
        self._wait(dup["id"])
        self.assertEqual(len(self.client.get(f"/api/admin/live-studio/channels/{dup['id']}/sources").json()["sources"]), 1)

        before = self.client.get(f"/api/admin/live-studio/channels/{cid}/programme").json()["airings"]
        preview = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/preview",
            json={"sources": [{"kind": "items", "label": "Movies", "rating_keys": ["movie-0", "movie-1"], "order": "in_order"}]},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        keys = {a["rating_key"] for a in preview.json()["airings"] if a["kind"] == "content"}
        self.assertIn("movie-0", keys)
        after = self.client.get(f"/api/admin/live-studio/channels/{cid}/programme").json()["airings"]
        self.assertEqual(before, after)

        self.assertEqual(self.client.delete(f"/api/admin/live-studio/channels/{dup['id']}").status_code, 200)

    def test_sources_blocks_airings_and_specials(self) -> None:
        cid = self._create()
        add = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/sources",
            json={"kind": "items", "label": "Movies", "rating_keys": ["movie-0", "movie-1", "movie-2"], "weight": "high"},
        )
        self.assertEqual(add.status_code, 200, add.text)
        self.assertEqual(add.json()["match_count"], 3)
        movies = add.json()["id"]
        self._wait(cid)
        bad = self.client.post(f"/api/admin/live-studio/channels/{cid}/blocks", json={"start_min": 60, "end_min": 60})
        self.assertEqual(bad.status_code, 400)
        foreign = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/blocks",
            json={"start_min": 1200, "end_min": 1380, "source_ids": ["nope"]},
        )
        self.assertEqual(foreign.status_code, 400)
        block = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/blocks",
            json={"days": "0000100", "start_min": 1200, "end_min": 1380, "pattern": "feature", "source_ids": [movies]},
        )
        self.assertEqual(block.status_code, 200, block.text)
        self._wait(cid)
        bad_feature = self.client.patch(
            f"/api/admin/live-studio/channels/{cid}/blocks/{block.json()['id']}", json={"feature_source_id": "nope"}
        )
        self.assertEqual(bad_feature.status_code, 400)
        named = self.client.patch(
            f"/api/admin/live-studio/channels/{cid}/blocks/{block.json()['id']}",
            json={"label": "  Friday Feature ", "feature_source_id": movies},
        )
        self.assertEqual(named.status_code, 200, named.text)
        listed = self.client.get(f"/api/admin/live-studio/channels/{cid}/blocks").json()["blocks"]
        self.assertEqual((listed[0]["label"], listed[0]["feature_source_id"]), ("Friday Feature", movies))
        self._wait(cid)
        self.assertEqual(
            self.client.patch(f"/api/admin/live-studio/channels/{cid}/sources/{movies}", json={"weight": "low"}).status_code,
            200,
        )
        self._wait(cid)

        programme = self.client.get(f"/api/admin/live-studio/channels/{cid}/programme").json()
        locked_until = programme["locked_until_ms"]
        soon = next(a for a in programme["airings"] if a["kind"] == "content" and a["starts_at_ms"] < locked_until)
        locked = self.client.post(f"/api/admin/live-studio/channels/{cid}/airings/{soon['id']}/skip")
        self.assertEqual(locked.status_code, 400)
        self.assertIn("locked", locked.json()["detail"])
        airings = self.client.get(
            f"/api/admin/live-studio/channels/{cid}/programme",
            params={"from": locked_until, "to": locked_until + 2 * 24 * 3600 * 1000},
        ).json()["airings"]
        airings = [a for a in airings if a["starts_at_ms"] >= locked_until]
        later = [a for a in airings if a["kind"] == "content"][4]
        before = self.client.get(f"/api/admin/live-studio/channels/{cid}/programme").json()["airings"]
        replay = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/preview",
            json={"hours": 72, "airing_edits": [{"airing_id": later["id"], "action": "skip"}]},
        )
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertNotIn(later["id"], [a["id"] for a in replay.json()["airings"]])
        after = self.client.get(f"/api/admin/live-studio/channels/{cid}/programme").json()["airings"]
        self.assertEqual([a["id"] for a in after], [a["id"] for a in before], "a preview writes nothing")
        self.assertIn(later["id"], [a["id"] for a in self.client.get(
            f"/api/admin/live-studio/channels/{cid}/programme",
            params={"from": locked_until, "to": locked_until + 2 * 24 * 3600 * 1000},
        ).json()["airings"]])
        self.assertEqual(self.client.get("/api/admin/live-studio/picker/titles", params={"q": "z"}).json(), {"titles": []})
        found = self.client.get("/api/admin/live-studio/picker/titles", params={"q": "movie"})
        self.assertEqual(found.status_code, 200, found.text)
        options = self.client.get(f"/api/admin/live-studio/channels/{cid}/airings/{later['id']}/swap-options")
        self.assertEqual(options.status_code, 200, options.text)
        self.assertFalse(options.json()["locked"])
        self.assertTrue(options.json()["options"][0]["original"])
        searched = self.client.get(
            f"/api/admin/live-studio/channels/{cid}/airings/{later['id']}/swap-options", params={"q": "zzz-nothing"}
        ).json()["options"]
        self.assertEqual([o for o in searched if not o["original"]], [])
        pin = self.client.post(f"/api/admin/live-studio/channels/{cid}/airings/{later['id']}/pin")
        self.assertEqual(pin.status_code, 200, pin.text)
        bad_swap = self.client.post(f"/api/admin/live-studio/channels/{cid}/airings/{later['id']}/swap", json={})
        self.assertEqual(bad_swap.status_code, 400)
        skip_target = [a for a in airings if a["kind"] == "content"][6]
        self.assertEqual(
            self.client.post(f"/api/admin/live-studio/channels/{cid}/airings/{skip_target['id']}/skip").status_code, 200
        )

        start = int(time.time() * 1000) + 3 * 24 * 3600 * 1000
        special = self.client.post(
            f"/api/admin/live-studio/channels/{cid}/specials",
            json={"kind": "airing", "starts_at_ms": start, "rating_key": "movie-3", "why": "Watch party"},
        )
        self.assertEqual(special.status_code, 200, special.text)
        window = self.client.get(
            f"/api/admin/live-studio/channels/{cid}/programme", params={"from": start - 1, "to": start + 1}
        ).json()["airings"]
        self.assertTrue(any(a["rating_key"] == "movie-3" and a["pinned"] and a["kind"] == "special" for a in window))
        sid = special.json()["id"]
        self.assertEqual(
            self.client.patch(f"/api/admin/live-studio/channels/{cid}/specials/{sid}", json={"notify": True}).status_code, 200
        )
        self.assertEqual(self.client.delete(f"/api/admin/live-studio/channels/{cid}/specials/{sid}").status_code, 200)
        window = self.client.get(
            f"/api/admin/live-studio/channels/{cid}/programme", params={"from": start - 1, "to": start + 1}
        ).json()["airings"]
        self.assertFalse(any(a["kind"] == "special" for a in window))

        all_ = self.client.post("/api/admin/live-studio/rebuild-all").json()
        self.assertIn(cid, all_["started"] + all_["busy"])
        self._wait(cid)
        self.assertEqual(self.client.delete(f"/api/admin/live-studio/channels/{cid}/sources/{movies}").status_code, 200)
        blocks = self.client.get(f"/api/admin/live-studio/channels/{cid}/blocks").json()["blocks"]
        self.assertEqual(blocks[0]["source_ids"], [])

    def test_import_and_parity(self) -> None:
        start = int(time.time() * 1000) // (15 * MIN) * (15 * MIN) - 3 * 3600 * 1000
        items = []
        for episode in range(1, 11):
            items.append(
                {
                    "type": "content",
                    "duration_ms": 22 * MIN,
                    "plex_rating_key": f"show-a-e{episode}",
                    "title": f"Episode {episode}",
                    "show_title": "Show A",
                    "media_type": "episode",
                    "season": 1,
                    "episode": episode,
                }
            )
            items.append({"type": "flex", "duration_ms": 8 * MIN})
        (self.data_dir / "live_lineup.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "channels": {
                        "lineup-1": {"id": "lineup-1", "name": "Show A Channel", "number": 101, "start_time_ms": start, "items": items}
                    },
                }
            ),
            encoding="utf-8",
        )
        report = self.client.post("/api/admin/live-studio/import").json()
        self.assertEqual([o["id"] for o in report["imported"]], ["lineup-1"])
        parity = self.client.get("/api/admin/live-studio/channels/lineup-1/parity").json()
        self.assertTrue(parity["exact"], parity)
        again = self.client.post("/api/admin/live-studio/import").json()
        self.assertEqual(again["imported"], [])


    def test_a_channel_for_chosen_members_is_hidden_from_everyone_else(self) -> None:
        from unittest.mock import patch

        from projectionist.web.auth import get_current_user_dep

        self._members()
        cid = self._drama_channel()
        self._wait(cid)
        patched = self.client.patch(
            f"/api/admin/live-studio/channels/{cid}", json={"rules": {"audience": {"user_ids": ["adult-1"]}}}
        )
        self.assertEqual(patched.status_code, 200, patched.text)
        self._wait(cid)
        self.assertEqual(
            self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["rules"]["audience"],
            {"user_ids": ["adult-1"]},
        )
        rows = self.client.get("/api/admin/live-studio/channels/" + cid + "/programme").json()["airings"]
        aid = next(a["id"] for a in rows if a["kind"] == "content")
        why = f"/api/live-studio/channels/{cid}/airings/{aid}/why"

        def as_member(uid: str):
            self.app_mod.app.dependency_overrides[get_current_user_dep] = lambda: {"id": uid, "role": "member"}

        snapshot = {"enabled": True, "ready": True, "channels": [{"id": cid, "name": "Example Channel"}, {"id": "other"}]}

        def guide_ids() -> list:
            with patch("projectionist.live_channels.guide_cache.get_guide_snapshot", return_value=dict(snapshot)), patch(
                "projectionist.library.cached_art.serialize_live_guide", side_effect=lambda snap, *a, **k: snap
            ):
                body = self.client.get("/api/live-channels/guide?hours=2").json()
            return [str(c.get("id")) for c in body.get("channels") or []]

        try:
            self.assertIn(cid, guide_ids(), "the owner sees every channel")
            as_member("adult-2")
            self.assertEqual(guide_ids(), ["other"])
            self.assertEqual(self.client.post("/api/live-channels/tune", json={"channel_id": cid}).status_code, 404)
            self.assertEqual(self.client.get(f"/api/live-channels/stream/{cid}/index.m3u8").status_code, 404)
            with patch("projectionist.live_channels.studio_draft.household_llm", return_value=None):
                self.assertEqual(self.client.get(why).status_code, 404)
            self.assertEqual(self.client.get(f"/api/live-studio/logos/{cid}").status_code, 404)
            as_member("adult-1")
            self.assertEqual(self.client.get(f"/api/live-studio/logos/{cid}?size=64").status_code, 200)
            with patch("projectionist.live_channels.studio_draft.household_llm", return_value=None):
                self.assertEqual(self.client.get(why).status_code, 200)
            self.assertIn(cid, guide_ids())
        finally:
            self.app_mod.app.dependency_overrides.pop(get_current_user_dep, None)

        # A watch party on it reaches the chosen member only.
        start = int(time.time() * 1000) + 2 * 24 * 3600 * 1000
        self.client.post(
            f"/api/admin/live-studio/channels/{cid}/specials",
            json={"kind": "airing", "starts_at_ms": start, "rating_key": "drama-3", "title": "Watch party", "notify": True},
        )
        self.assertEqual(len(self._live_cards("adult-1")), 1)
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO users (id, display_name, role, created_at, is_youth, disabled) VALUES ('adult-2', 'adult-2', 'member', 1.0, 0, 0)"
            )
        self.client.post(
            f"/api/admin/live-studio/channels/{cid}/specials",
            json={"kind": "airing", "starts_at_ms": start + 6 * HOUR, "rating_key": "drama-4", "title": "Second", "notify": True},
        )
        self.assertEqual(self._live_cards("adult-2"), [])

        # Back to everyone.
        self.client.patch(f"/api/admin/live-studio/channels/{cid}", json={"rules": {"audience": None}})
        self._wait(cid)
        self.assertNotIn("audience", self.client.get(f"/api/admin/live-studio/channels/{cid}").json()["rules"])


if __name__ == "__main__":
    unittest.main()
