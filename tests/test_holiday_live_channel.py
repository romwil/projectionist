"""Tests for automatic Holiday Live channel creation, curation, and retirement."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from projectionist.config_store import FeatureFlags, Settings
from projectionist.library.db import Database
from projectionist.live_channels.guide import build_guide_snapshot, build_on_now_snapshot
from projectionist.live_channels.holiday_channel import (
    HOLIDAY_CHANNEL_SOURCE,
    holiday_channel_id,
    holiday_channel_map,
    sync_holiday_live_channels,
    sync_holiday_live_channels_async,
)
from projectionist.live_channels.native_schedule import (
    admin_channel_rows,
    load_schedule,
    save_schedule,
)
from projectionist.scheduler.tasks import seasonal_rail
from projectionist.web import holidays_routes
from projectionist.web.auth import get_current_user_dep


def _live_settings(*, llm_provider: str = "", llm_api_key: str = "") -> Settings:
    return Settings(
        llm_provider=llm_provider,
        llm_api_key=llm_api_key,
        features=FeatureFlags(live_channels_enabled=True),
    )


def _seed_winter_library(db: Database) -> dict[str, int]:
    """Synthetic placeholder library items matching Winter Solstice & Christmas."""
    first = db.upsert_library_item(
        {
            "rating_key": "rk-solstice-1",
            "media_type": "movie",
            "title": "Longest Night Lantern",
            "year": 1984,
            "runtime_minutes": 95,
            "summary": "A winter solstice and christmas gathering in a snowbound cabin.",
            "genres": ["Drama"],
            "keywords": ["christmas", "winter", "snow"],
            "content_rating": "PG",
        }
    )
    second = db.upsert_library_item(
        {
            "rating_key": "rk-solstice-2",
            "media_type": "movie",
            "title": "Hearthfire Evening",
            "year": 2001,
            "runtime_minutes": 102,
            "summary": "Neighbors trade christmas stories around the fireplace during a snowstorm.",
            "genres": ["Family"],
            "keywords": ["christmas", "fireplace", "cozy"],
            "content_rating": "G",
        }
    )
    third = db.upsert_library_item(
        {
            "rating_key": "rk-solstice-3",
            "media_type": "movie",
            "title": "Midwinter Express",
            "year": 2016,
            "runtime_minutes": 88,
            "summary": "A holiday train crossing a frozen mountain pass.",
            "genres": ["Adventure"],
            "keywords": ["winter", "christmas", "snow", "holiday"],
            "content_rating": "PG",
        }
    )
    return {"first": first, "second": second, "third": third}


def _seed_ordinary_channel(data_dir: Path, settings: Settings) -> str:
    """Write one user-created Live channel to verify holiday sync never touches it."""
    cid = "user-station-101"
    doc = {
        "version": 1,
        "channels": {
            cid: {
                "id": cid,
                "name": "Late Night Classics",
                "number": 101,
                "guide_flex_title": "Late Night Classics · Up next",
                "icon_url": "",
                "start_time_ms": 1_765_000_000_000,
                "items": [
                    {
                        "type": "content",
                        "duration_ms": 5_400_000,
                        "program_id": "rk-ordinary-1",
                        "title": "Midnight Harbor",
                        "show_title": "",
                        "season": None,
                        "episode": None,
                        "year": 1955,
                        "overview": "",
                        "content_rating": "PG",
                        "media_type": "movie",
                        "plex_rating_key": "rk-ordinary-1",
                    }
                ],
            }
        },
    }
    save_schedule(doc, settings, data_dir=data_dir)
    return cid


class HolidayLiveChannelTests(unittest.TestCase):
    def test_seasonal_task_creates_explore_rail_and_live_channel_offline_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            _seed_winter_library(db)
            settings = _live_settings()
            # Keep only Winter Solstice active with Live on for this date check.
            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] != "winter-solstice":
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {
                    "enabled": True,
                    "schedule_publish": True,
                    "pre_shoulder_days": 14,
                    "post_shoulder_days": 3,
                },
            )

            dec_9 = date(2026, 12, 9)
            now_ts = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc).timestamp()

            with patch.dict("os.environ", {"DATA_DIR": str(root)}):
                with patch(
                    "projectionist.live_channels.holiday_channel.date"
                ) as mock_hdate, patch(
                    "projectionist.live_channels.holiday_channel.time.time",
                    return_value=now_ts,
                ), patch(
                    "projectionist.library.feeds.date"
                ) as mock_fdate:
                    mock_hdate.today.return_value = dec_9
                    mock_fdate.today.return_value = dec_9
                    result = asyncio.run(seasonal_rail.run(db, settings, lambda: False))

                import json as _json0, threading as _th0
                _after_sync = _json0.loads((root / "live_lineup.json").read_text())
                _after_sync_starts = {k: v.get("start_time_ms") for k, v in _after_sync["channels"].items()}
                _threads0 = [t.name for t in _th0.enumerate()]
                # Explore rail snapshot built
                snap = result["snapshot"]
                self.assertEqual(snap["scope_id"], "winter-solstice")
                self.assertGreaterEqual(snap["item_count"], 2)

                # Dedicated holiday Live channel created
                live_sync = result["live_sync"]
                self.assertTrue(live_sync["ok"])
                self.assertEqual(len(live_sync["created"]), 1)
                created = live_sync["created"][0]
                self.assertEqual(created["holiday_id"], "winter-solstice")
                self.assertEqual(created["id"], holiday_channel_id("winter-solstice"))
                self.assertEqual(created["name"], "Winter Solstice")
                self.assertEqual(created["curated_by"], "library")
                self.assertGreaterEqual(created["title_count"], 2)

                # Visible in Live Guide, On Now, and Admin channel list
                guide = build_guide_snapshot(settings, now=now_ts, hours=6)
                self.assertTrue(guide["ready"])
                guide_ids = [ch["id"] for ch in guide["channels"]]
                self.assertIn(created["id"], guide_ids)
                row = next(ch for ch in guide["channels"] if ch["id"] == created["id"])
                self.assertEqual(row["name"], "Winter Solstice")
                self.assertEqual(row.get("source"), HOLIDAY_CHANNEL_SOURCE)
                self.assertEqual(row.get("holiday_id"), "winter-solstice")
                self.assertIn("Holiday channel", row.get("airing_why") or "")
                if not row.get("programs"):
                    import json as _json, time as _time, sys as _sys
                    _doc = _json.loads((root / "live_lineup.json").read_text())
                    _ch = _doc["channels"][created["id"]]
                    _diag = {
                        "now_ts": now_ts,
                        "real_time": _time.time(),
                        "time_time_type": repr(_time.time),
                        "start_time_ms": _ch.get("start_time_ms"),
                        "durations": [i.get("duration_ms") for i in _ch.get("items") or []],
                        "row_now": row.get("now"),
                        "after_sync_starts": _after_sync_starts,
                        "threads_after_sync": _threads0,
                        "threads_now": [t.name for t in __import__("threading").enumerate()],
                        "guide_keys": sorted(row.keys()),
                        "hc_mod": repr(_sys.modules.get("projectionist.live_channels.holiday_channel")),
                        "sr_fn_mod": getattr(seasonal_rail.sync_holiday_live_channels_async, "__module__", None),
                        "sr_fn_globals_time": repr(seasonal_rail.sync_holiday_live_channels_async.__globals__.get("time")),
                        "sr_fn_globals_id": id(seasonal_rail.sync_holiday_live_channels_async.__globals__),
                        "hc_globals_id": id(vars(_sys.modules["projectionist.live_channels.holiday_channel"])),
                    }
                    self.fail("DIAG " + _json.dumps(_diag, default=str))

                on_now = build_on_now_snapshot(settings, now=now_ts)
                self.assertIn(created["id"], [ch["id"] for ch in on_now["channels"]])

                doc = load_schedule(settings, data_dir=root)
                admin_rows = admin_channel_rows(settings, doc)
                admin_row = next(r for r in admin_rows if r["id"] == created["id"])
                self.assertEqual(admin_row["source"], HOLIDAY_CHANNEL_SOURCE)
                self.assertEqual(admin_row["holiday_id"], "winter-solstice")

    def test_sync_is_idempotent_and_preserves_channel_number(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            _seed_winter_library(db)
            settings = _live_settings()
            ordinary_id = _seed_ordinary_channel(root, settings)

            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] != "winter-solstice":
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 14, "post_shoulder_days": 3},
            )

            dec_9 = date(2026, 12, 9)
            now_ts = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc).timestamp()

            first = sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root, now=now_ts)
            self.assertEqual(len(first["created"]), 1)
            self.assertEqual(first["created"][0]["number"], 102)  # after ordinary 101

            second = sync_holiday_live_channels(
                db, settings, today=dec_9, data_dir=root, now=now_ts + 3600
            )
            self.assertFalse(second["changed"])
            self.assertEqual(second["created"], [])
            self.assertEqual(second["updated"], [])
            self.assertEqual(second["retired"], [])

            doc = load_schedule(settings, data_dir=root)
            self.assertEqual(len(doc["channels"]), 2)
            self.assertIn(ordinary_id, doc["channels"])
            self.assertEqual(doc["channels"][holiday_channel_id("winter-solstice")]["number"], 102)

    def test_retires_when_live_off_disabled_or_window_ends_without_touching_user_channels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            _seed_winter_library(db)
            settings = _live_settings()
            ordinary_id = _seed_ordinary_channel(root, settings)

            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] != "winter-solstice":
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 14, "post_shoulder_days": 3},
            )
            dec_9 = date(2026, 12, 9)
            hol_cid = holiday_channel_id("winter-solstice")

            # 1. Create while active
            res = sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root)
            self.assertEqual(len(res["created"]), 1)
            self.assertIn(hol_cid, load_schedule(settings, data_dir=root)["channels"])

            # 2. Turn OFF Live toggle -> retires holiday channel, keeps ordinary channel
            db.update_holiday_observance("winter-solstice", {"schedule_publish": False})
            off_res = sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root)
            self.assertEqual(len(off_res["retired"]), 1)
            self.assertEqual(off_res["retired"][0]["id"], hol_cid)
            channels_after_off = load_schedule(settings, data_dir=root)["channels"]
            self.assertNotIn(hol_cid, channels_after_off)
            self.assertIn(ordinary_id, channels_after_off)

            # 3. Re-enable Live -> recreated cleanly
            db.update_holiday_observance("winter-solstice", {"schedule_publish": True})
            re_res = sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root)
            self.assertEqual(len(re_res["created"]), 1)

            # 4. Turn OFF holiday enabled -> retired cleanly
            db.update_holiday_observance("winter-solstice", {"enabled": False})
            dis_res = sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root)
            self.assertEqual(len(dis_res["retired"]), 1)
            self.assertIn(ordinary_id, load_schedule(settings, data_dir=root)["channels"])

            # 5. Re-enable, recreate, then advance date past window -> retired cleanly
            db.update_holiday_observance("winter-solstice", {"enabled": True})
            sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root)
            self.assertIn(hol_cid, load_schedule(settings, data_dir=root)["channels"])

            jan_15 = date(2027, 1, 15)
            exp_res = sync_holiday_live_channels(db, settings, today=jan_15, data_dir=root)
            self.assertEqual(len(exp_res["retired"]), 1)
            channels_after_exp = load_schedule(settings, data_dir=root)["channels"]
            self.assertNotIn(hol_cid, channels_after_exp)
            self.assertIn(ordinary_id, channels_after_exp)

    def test_agent_curates_shelf_and_live_channel_when_llm_configured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            ids = _seed_winter_library(db)
            settings = _live_settings(llm_provider="ollama")

            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] != "winter-solstice":
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 14, "post_shoulder_days": 3},
            )
            dec_9 = date(2026, 12, 9)
            now_ts = datetime(2026, 12, 9, 19, 0, tzinfo=timezone.utc).timestamp()

            mocked_proposal = {
                "scope_id": "winter-solstice",
                "label": "Winter Solstice",
                "theme": "Lanterns against the longest night",
                "picks": [
                    {
                        "library_item_id": ids["second"],
                        "curator_note": "Warm hearthside opener for the longest night.",
                        "role": "Family",
                        "matched_because": "fireplace keyword",
                    },
                    {
                        "library_item_id": ids["first"],
                        "curator_note": "Classic solstice centerpiece.",
                        "role": "Classic",
                        "matched_because": "solstice keyword",
                    },
                ],
            }
            propose_mock = AsyncMock(return_value=mocked_proposal)

            with patch(
                "projectionist.live_channels.holiday_channel.propose_seasonal_shelf",
                propose_mock,
            ), patch.dict("os.environ", {"DATA_DIR": str(root)}):
                res = asyncio.run(
                    sync_holiday_live_channels_async(
                        db,
                        settings,
                        today=dec_9,
                        data_dir=root,
                        now=now_ts,
                        allow_llm_curate=True,
                    )
                )

            propose_mock.assert_awaited_once()
            self.assertEqual(res["curated_holidays"], ["winter-solstice"])
            self.assertEqual(len(res["created"]), 1)
            created = res["created"][0]
            self.assertEqual(created["curated_by"], "agent")
            self.assertEqual(created["theme"], "Lanterns against the longest night")
            self.assertEqual(created["title_count"], 2)

            # Verify curated order on the channel matches agent proposal order
            doc = load_schedule(settings, data_dir=root)
            ch = doc["channels"][holiday_channel_id("winter-solstice")]
            content_keys = [
                it["plex_rating_key"] for it in ch["items"] if it.get("type") == "content"
            ]
            self.assertEqual(content_keys, ["rk-solstice-2", "rk-solstice-1"])

            # Guide surfaces the agent theme in airing_why
            with patch.dict("os.environ", {"DATA_DIR": str(root)}):
                guide = build_guide_snapshot(settings, now=now_ts, hours=6)
            row = next(
                r for r in guide["channels"] if r["id"] == holiday_channel_id("winter-solstice")
            )
            self.assertIn("Lanterns against the longest night", row.get("airing_why") or "")

            # Re-running does NOT re-call the LLM once curated pins exist
            propose_mock.reset_mock()
            with patch(
                "projectionist.live_channels.holiday_channel.propose_seasonal_shelf",
                propose_mock,
            ):
                again = asyncio.run(
                    sync_holiday_live_channels_async(
                        db,
                        settings,
                        today=dec_9,
                        data_dir=root,
                        now=now_ts,
                        allow_llm_curate=True,
                    )
                )
            propose_mock.assert_not_awaited()
            self.assertFalse(again["changed"])

    def test_llm_error_falls_back_cleanly_to_library_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            _seed_winter_library(db)
            settings = _live_settings(llm_provider="ollama")

            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] != "winter-solstice":
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 14, "post_shoulder_days": 3},
            )
            dec_9 = date(2026, 12, 9)

            with patch(
                "projectionist.live_channels.holiday_channel.propose_seasonal_shelf",
                AsyncMock(side_effect=RuntimeError("provider unavailable")),
            ):
                res = asyncio.run(
                    sync_holiday_live_channels_async(
                        db,
                        settings,
                        today=dec_9,
                        data_dir=root,
                        allow_llm_curate=True,
                    )
                )

            self.assertTrue(res["ok"])
            self.assertEqual(res["curated_holidays"], [])
            self.assertEqual(len(res["created"]), 1)
            self.assertEqual(res["created"][0]["curated_by"], "library")

    def test_overlapping_active_holidays_each_get_distinct_channels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            _seed_winter_library(db)
            settings = _live_settings()

            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] not in {"winter-solstice", "christmas"}:
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 14, "post_shoulder_days": 3},
            )
            db.update_holiday_observance(
                "christmas",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 20, "post_shoulder_days": 3},
            )
            dec_9 = date(2026, 12, 9)

            res = sync_holiday_live_channels(db, settings, today=dec_9, data_dir=root)
            created_ids = {row["holiday_id"] for row in res["created"]}
            self.assertEqual(created_ids, {"winter-solstice", "christmas"})
            numbers = {row["number"] for row in res["created"]}
            self.assertEqual(len(numbers), 2)

    def test_tv_show_episodes_populate_holiday_channel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            show_id = db.upsert_library_item(
                {
                    "rating_key": "rk-show-1",
                    "media_type": "show",
                    "title": "Snowy Village Chronicles",
                    "year": 2019,
                    "summary": "A cozy winter solstice anthology series.",
                    "keywords": ["solstice", "winter"],
                    "content_rating": "TV-PG",
                }
            )
            db.upsert_library_episode(
                {
                    "show_item_id": show_id,
                    "rating_key": "rk-ep-101",
                    "season_number": 1,
                    "episode_number": 1,
                    "title": "Autumn Arrival",
                    "runtime_minutes": 42,
                    "summary": "The town prepares for cold weather.",
                }
            )
            db.upsert_library_episode(
                {
                    "show_item_id": show_id,
                    "rating_key": "rk-ep-102",
                    "season_number": 1,
                    "episode_number": 2,
                    "title": "The Winter Snow Feast",
                    "runtime_minutes": 45,
                    "summary": "A snowy winter lantern parade fills the square.",
                }
            )
            settings = _live_settings()
            for obs in db.list_holiday_observances(include_disabled=True):
                if obs["id"] != "winter-solstice":
                    db.update_holiday_observance(obs["id"], {"schedule_publish": False})
            db.update_holiday_observance(
                "winter-solstice",
                {"enabled": True, "schedule_publish": True, "pre_shoulder_days": 14, "post_shoulder_days": 3},
            )

            res = sync_holiday_live_channels(db, settings, today=date(2026, 12, 9), data_dir=root)
            self.assertEqual(len(res["created"]), 1)
            ch = load_schedule(settings, data_dir=root)["channels"][
                holiday_channel_id("winter-solstice")
            ]
            content = [it for it in ch["items"] if it.get("type") == "content"]
            # Holiday-matching episode is prioritized first
            self.assertEqual(content[0]["plex_rating_key"], "rk-ep-102")
            self.assertEqual(content[0]["media_type"], "episode")
            self.assertEqual(content[0]["show_title"], "Snowy Village Chronicles")

    def test_disabled_live_channels_feature_skips_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            _seed_winter_library(db)
            settings = Settings(features=FeatureFlags(live_channels_enabled=False))

            res = sync_holiday_live_channels(db, settings, today=date(2026, 12, 9), data_dir=root)
            self.assertTrue(res["skipped"])
            self.assertEqual(res["reason"], "live_channels_disabled")
            self.assertFalse((root / "live_lineup.json").exists())

    def test_http_routes_sync_immediately_for_already_active_holiday(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / "projectionist.db")
            ids = _seed_winter_library(db)
            settings = _live_settings()
            ordinary_id = _seed_ordinary_channel(root, settings)

            today = date.today()
            app = FastAPI()
            app.dependency_overrides[get_current_user_dep] = lambda: {
                "id": "owner-1",
                "role": "owner",
            }
            prev_db = holidays_routes._db_factory
            prev_settings = holidays_routes._settings_factory
            prev_data_dir = holidays_routes._data_dir_factory
            holidays_routes.register_holidays_routes(
                app,
                db_factory=lambda: db,
                settings_factory=lambda: settings,
                data_dir_factory=lambda: root,
            )
            try:
                client = TestClient(app)

                # Create a custom holiday active TODAY with Live block initially OFF
                create_resp = client.post(
                    "/api/admin/holidays",
                    json={
                        "id": "midwinter-fest",
                        "name": "Midwinter Fest",
                        "kind": "fixed",
                        "month": today.month,
                        "day": today.day,
                        "pre_shoulder_days": 5,
                        "post_shoulder_days": 5,
                        "search_terms": ["christmas", "winter"],
                        "enabled": True,
                        "schedule_publish": False,
                    },
                )
                self.assertEqual(create_resp.status_code, 200)
                self.assertNotIn(
                    "midwinter-fest", holiday_channel_map(settings, db=db, data_dir=root)
                )

                # Owner turns ON "Live carries a block for this holiday" -> created immediately!
                patch_on = client.patch(
                    "/api/admin/holidays/midwinter-fest",
                    json={"schedule_publish": True},
                )
                self.assertEqual(patch_on.status_code, 200)
                body = patch_on.json()
                self.assertTrue(body["live_sync"]["ok"])
                created_ids = [r["holiday_id"] for r in body["live_sync"]["created"]]
                self.assertIn("midwinter-fest", created_ids)

                # GET /api/admin/holidays surfaces the active Live channel metadata for the UI
                listed = client.get("/api/admin/holidays").json()
                self.assertTrue(listed["live_channels_enabled"])
                self.assertIn("midwinter-fest", listed["live_channels"])
                self.assertEqual(listed["live_channels"]["midwinter-fest"]["name"], "Midwinter Fest")

                # Applying curator picks immediately updates the Live channel lineup + theme
                apply_resp = client.post(
                    "/api/admin/holidays/midwinter-fest/rail/curate/apply",
                    json={
                        "theme": "Quiet winter classics",
                        "picks": [
                            {
                                "library_item_id": ids["second"],
                                "curator_note": "Best opener for a cold night.",
                                "role": "Family",
                            },
                            {
                                "library_item_id": ids["first"],
                                "curator_note": "Anchor pick for the festival.",
                                "role": "Classic",
                            },
                        ],
                    },
                )
                self.assertEqual(apply_resp.status_code, 200)
                listed_after_apply = client.get("/api/admin/holidays").json()
                self.assertEqual(
                    listed_after_apply["live_channels"]["midwinter-fest"]["theme"],
                    "Quiet winter classics",
                )
                self.assertEqual(
                    listed_after_apply["live_channels"]["midwinter-fest"]["curated_by"],
                    "agent",
                )

                # Turning OFF Live toggle retires the holiday channel right away
                patch_off = client.patch(
                    "/api/admin/holidays/midwinter-fest",
                    json={"schedule_publish": False},
                )
                self.assertEqual(patch_off.status_code, 200)
                retired_ids = [r["holiday_id"] for r in patch_off.json()["live_sync"]["retired"]]
                self.assertIn("midwinter-fest", retired_ids)
                self.assertNotIn(
                    "midwinter-fest", holiday_channel_map(settings, db=db, data_dir=root)
                )
                # Ordinary user channel untouched
                self.assertIn(ordinary_id, load_schedule(settings, data_dir=root)["channels"])

                # Re-enable and then delete holiday -> retires holiday channel
                client.patch(
                    "/api/admin/holidays/midwinter-fest",
                    json={"schedule_publish": True},
                )
                self.assertIn(
                    "midwinter-fest", holiday_channel_map(settings, db=db, data_dir=root)
                )
                del_resp = client.delete("/api/admin/holidays/midwinter-fest")
                self.assertEqual(del_resp.status_code, 200)
                self.assertNotIn(
                    "midwinter-fest", holiday_channel_map(settings, db=db, data_dir=root)
                )
                self.assertIn(ordinary_id, load_schedule(settings, data_dir=root)["channels"])
            finally:
                holidays_routes._db_factory = prev_db
                holidays_routes._settings_factory = prev_settings
                holidays_routes._data_dir_factory = prev_data_dir


if __name__ == "__main__":
    unittest.main()
