"""Live Studio phase 4: station IDs, mid-programme breaks and each channel's filler."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from projectionist.live_channels import studio_layout
from projectionist.live_channels import studio_store as store
from projectionist.live_channels.filler_pool import FillerClip, clips_for_channel
from projectionist.live_channels.native_schedule import play_source_for_channel
from projectionist.live_channels.programme import DAY_MS, HOUR_MS, build_programme
from tests.test_live_studio_engine import ANCHOR_MS, MIN, UTC, StudioFixture


class LayoutTests(unittest.TestCase):
    def test_no_breaks_by_default_and_short_programmes_have_none(self) -> None:
        self.assertEqual(studio_layout.break_points(44 * MIN, "none"), [])
        self.assertEqual(studio_layout.break_points(5 * MIN, "classic"), [])
        self.assertEqual(studio_layout.break_points(15 * MIN, "light"), [])

    def test_light_and_classic_counts(self) -> None:
        self.assertEqual(len(studio_layout.break_points(22 * MIN, "light")), 1)
        self.assertEqual(len(studio_layout.break_points(90 * MIN, "light")), 3)
        self.assertEqual(len(studio_layout.break_points(22 * MIN, "classic")), 2)
        self.assertEqual(len(studio_layout.break_points(44 * MIN, "classic")), 4)
        self.assertEqual(len(studio_layout.break_points(180 * MIN, "classic")), 8)
        for point in studio_layout.break_points(44 * MIN, "classic"):
            self.assertGreaterEqual(point["at_ms"], 3 * MIN)
            self.assertLessEqual(point["at_ms"], 41 * MIN)
            self.assertEqual(point["at_ms"] % 1000, 0)
            self.assertEqual(point["len_ms"], 2 * MIN)

    def test_first_break_snaps_to_the_end_of_the_intro(self) -> None:
        points = studio_layout.break_points(44 * MIN, "classic", intro_end_ms=4 * MIN + 12_345)
        self.assertEqual(points[0]["at_ms"], 4 * MIN + 12_000)
        self.assertEqual(len(points), 4)
        self.assertEqual(points, sorted(points, key=lambda p: p["at_ms"]))
        # An intro marker past the first third is ignored.
        late = studio_layout.break_points(44 * MIN, "classic", intro_end_ms=30 * MIN)
        self.assertEqual(late, studio_layout.break_points(44 * MIN, "classic"))

    def test_position_walks_ident_content_breaks_content(self) -> None:
        layout = {"ident_ms": 5000, "breaks": [{"at_ms": 10 * MIN, "len_ms": 2 * MIN}]}
        self.assertEqual(studio_layout.extra_ms(layout), 5000 + 2 * MIN)
        self.assertEqual(studio_layout.position(layout, 0), {"part": "ident", "until_ms": 5000})
        first = studio_layout.position(layout, 5000 + MIN)
        self.assertEqual(first, {"part": "content", "offset_ms": MIN, "until_ms": 5000 + 10 * MIN})
        brk = studio_layout.position(layout, 5000 + 11 * MIN)
        self.assertEqual(brk, {"part": "break", "index": 0, "until_ms": 5000 + 12 * MIN})
        after = studio_layout.position(layout, 5000 + 13 * MIN)
        self.assertEqual(after, {"part": "content", "offset_ms": 11 * MIN, "until_ms": None})

    def test_rules_have_safe_defaults(self) -> None:
        self.assertEqual(
            studio_layout.station_id_rule({}), {"enabled": False, "every": "programme"}
        )
        self.assertEqual(studio_layout.break_style({"breaks": "loud"}), "none")
        self.assertEqual(
            studio_layout.filler_rule({"filler": {"mode": "card", "folders": ["commercials"]}}),
            {"mode": "card", "folders": ["commercials"], "trailers": False},
        )


class FillerChoiceTests(unittest.TestCase):
    def test_a_channel_gets_its_folders_and_trailers_only_when_asked(self) -> None:
        roots = [Path("/filler/commercials"), Path("/filler/bumpers")]
        clips = [
            FillerClip("a", "/filler/commercials", "a.mp4", 30_000, 1, 1),
            FillerClip("b", "/filler/bumpers", "b.mp4", 10_000, 1, 1),
            FillerClip("t", "/preroll", "t.mp4", 120_000, 1, 1),
        ]
        with (
            patch("projectionist.live_channels.filler_pool.filler_roots", return_value=roots),
            patch(
                "projectionist.live_channels.filler_pool.trailer_root",
                return_value=Path("/preroll"),
            ),
            patch("projectionist.live_channels.filler_pool._real", side_effect=str),
        ):
            ids = lambda **kw: [c.pool_id for c in clips_for_channel(clips, None, **kw)]  # noqa: E731
            self.assertEqual(ids(), ["a", "b"])
            self.assertEqual(ids(folders=["bumpers"]), ["b"])
            self.assertEqual(ids(folders=[], trailers=True), ["t"])
            self.assertEqual(ids(folders=None, trailers=True), ["a", "b", "t"])


class PlanTests(StudioFixture):
    def _channel(self, rules: dict) -> str:
        with self.db.connect() as conn:
            cid = store.insert_channel(conn, number=200, name="Example Channel", rules=rules)
            store.insert_source(
                conn, cid, kind="show", ref="show-b", label="Show B", rules={"order": "in_order"}
            )
        return cid

    def _build(self, cid: str, now: int) -> None:
        with self.db.connect() as conn:
            build_programme(
                conn, cid, settings=self.settings, db=self.db, now_ms=now, tz=UTC, horizon_days=1
            )

    def _content(self, cid: str) -> list:
        with self.db.connect() as conn:
            rows = store.airings_between(conn, cid, ANCHOR_MS, ANCHOR_MS + DAY_MS)
        return [a for a in rows if a["kind"] == "content"]

    def test_station_ids_and_breaks_lengthen_each_airing(self) -> None:
        cid = self._channel(
            {
                "station_ids": {"enabled": True, "every": "programme"},
                "breaks": "classic",
                "pad_max_ms": 0,
            }
        )
        self._build(cid, ANCHOR_MS)
        content = self._content(cid)
        self.assertTrue(content)
        for airing in content:
            layout = studio_layout.loads(airing["layout_json"])
            self.assertEqual(layout["ident_ms"], 5000)
            self.assertEqual(len(layout["breaks"]), 4)
            self.assertEqual(
                int(airing["ends_at_ms"]) - int(airing["starts_at_ms"]), 44 * MIN + 5000 + 8 * MIN
            )
        # Back to back: each airing starts where the last one ended.
        for before, after in zip(content, content[1:]):
            self.assertEqual(int(before["ends_at_ms"]), int(after["starts_at_ms"]))

    def test_hourly_station_ids_skip_programmes_inside_the_hour(self) -> None:
        with self.db.connect() as conn:
            cid = store.insert_channel(
                conn,
                number=201,
                name="Example Channel",
                rules={"station_ids": {"enabled": True, "every": "hour"}, "pad_max_ms": 0},
            )
            store.insert_source(
                conn, cid, kind="show", ref="show-a", label="Show A", rules={"order": "in_order"}
            )
        self._build(cid, ANCHOR_MS)
        content = self._content(cid)
        with_ident = [a for a in content if studio_layout.loads(a["layout_json"]).get("ident_ms")]
        self.assertTrue(0 < len(with_ident) < len(content))
        for before, after in zip(with_ident, with_ident[1:]):
            self.assertGreaterEqual(
                int(after["starts_at_ms"]) - int(before["starts_at_ms"]), 55 * MIN
            )

    def test_breaks_snap_to_cached_intro_markers(self) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE library_episodes SET markers_json = ? WHERE rating_key LIKE 'show-b-%'",
                ('{"credits":null,"intro":{"end_ms":245000,"start_ms":5000}}',),
            )
        cid = self._channel({"breaks": "light"})
        self._build(cid, ANCHOR_MS)
        first = studio_layout.loads(self._content(cid)[0]["layout_json"])
        self.assertEqual(first["breaks"][0]["at_ms"], 245_000)

    def test_guide_rows_and_programme_api_carry_the_layout(self) -> None:
        from projectionist.live_channels.programme import guide_rows, public_airing

        cid = self._channel({"breaks": "light"})
        self._build(cid, ANCHOR_MS)
        airing = self._content(cid)[0]
        self.assertEqual(public_airing(airing)["layout"]["breaks"][0]["len_ms"], MIN)
        self.assertNotIn("layout_json", public_airing(airing))
        row = guide_rows([airing], flex_title="Between programs")[0]
        self.assertEqual(row["layout"]["breaks"][0]["len_ms"], MIN)


class TuneTests(StudioFixture):
    def setUp(self) -> None:
        super().setUp()
        with self.db.connect() as conn:
            self.cid = store.insert_channel(
                conn,
                number=210,
                name="Example Channel",
                rules={
                    "station_ids": {"enabled": True},
                    "breaks": "classic",
                    "pad_max_ms": 0,
                    "filler": {"mode": "card"},
                },
            )
            store.insert_source(
                conn,
                self.cid,
                kind="show",
                ref="show-b",
                label="Show B",
                rules={"order": "in_order"},
            )
            build_programme(
                conn,
                self.cid,
                settings=self.settings,
                db=self.db,
                now_ms=ANCHOR_MS,
                tz=UTC,
                horizon_days=1,
            )
            self.airing = [
                a
                for a in store.airings_between(conn, self.cid, ANCHOR_MS, ANCHOR_MS + HOUR_MS)
                if a["kind"] == "content"
            ][0]
        self.layout = studio_layout.loads(self.airing["layout_json"])
        self.start = int(self.airing["starts_at_ms"])
        self.calls: list = []

    def _tune(self, at_ms: int) -> dict:
        def fake_start(db, settings, *, rating_key, user, start_over, offset_ms):
            self.calls.append((rating_key, offset_ms))
            return {"stream_url": "/stream", "session_id": "s1", "duration_ms": 44 * MIN}

        out = play_source_for_channel(
            self.db, self.settings, None, self.cid, now=at_ms / 1000, start_playback_fn=fake_start
        )
        assert out is not None
        return out

    def test_station_id_is_a_card_before_the_programme(self) -> None:
        out = self._tune(self.start + 2000)
        self.assertTrue(out["is_flex"])
        self.assertTrue(out["slate"])
        self.assertEqual(out["ident"]["name"], "Example Channel")
        self.assertEqual(out["ident"]["number"], 210)
        self.assertAlmostEqual(out["ends_at"], (self.start + 5000) / 1000)
        self.assertEqual(self.calls, [])

    def test_content_seeks_in_the_file_and_is_cut_at_the_break(self) -> None:
        first_break = self.layout["breaks"][0]
        out = self._tune(self.start + 5000 + MIN)
        self.assertFalse(out["is_flex"])
        self.assertEqual(self.calls, [(self.airing["rating_key"], MIN)])
        self.assertAlmostEqual(out["cut_at"], (self.start + 5000 + first_break["at_ms"]) / 1000)
        # After the first break, the file resumes where it stopped.
        self.calls.clear()
        resume = self.start + 5000 + first_break["at_ms"] + first_break["len_ms"] + 30_000
        self._tune(resume)
        self.assertEqual(self.calls, [(self.airing["rating_key"], first_break["at_ms"] + 30_000)])

    def test_a_break_fills_from_the_channel_filler_or_shows_the_card(self) -> None:
        first_break = self.layout["breaks"][0]
        at = self.start + 5000 + first_break["at_ms"] + 10_000
        out = self._tune(at)
        self.assertTrue(out["is_flex"])
        self.assertTrue(out["break"])
        self.assertTrue(out["slate"])
        self.assertEqual(out["reason"], "card_only")
        self.assertTrue(out["slate_copy"].startswith("Back after the break"))
        self.assertAlmostEqual(
            out["ends_at"],
            (self.start + 5000 + first_break["at_ms"] + first_break["len_ms"]) / 1000,
        )
        self.assertEqual(self.calls, [])

    def test_break_plays_a_clip_from_the_channel_folders(self) -> None:
        with self.db.connect() as conn:
            channel = store.get_channel(conn, self.cid)
            assert channel is not None
            rules = dict(
                channel["rules"],
                filler={"mode": "clips", "folders": ["commercials"], "trailers": False},
            )
            store.update_channel(conn, self.cid, {"rules": rules})
        first_break = self.layout["breaks"][0]
        seen = {}

        def fake_clip(settings, user, channel_id, **kwargs):
            seen.update(kwargs)
            return {
                "stream_url": "/clip",
                "session_id": "c1",
                "duration_ms": 30_000,
                "playback_kind": "hls",
                "engine_session": True,
            }

        with patch(
            "projectionist.live_channels.filler_session.start_filler_clip", side_effect=fake_clip
        ):
            out = self._tune(self.start + 5000 + first_break["at_ms"] + 1000)
        self.assertEqual(out["stream_url"], "/clip")
        self.assertTrue(out["filler"])
        self.assertEqual(seen["folders"], ["commercials"])
        self.assertFalse(seen["trailers"])
        self.assertLessEqual(seen["remaining_ms"], first_break["len_ms"])


if __name__ == "__main__":
    unittest.main()


class AutoLogoTests(unittest.TestCase):
    def test_renders_a_square_png_on_the_channel_colour(self) -> None:
        from io import BytesIO

        from PIL import Image

        from projectionist.live_channels.studio_look import SOURCE_COLOURS, render_auto_logo

        channel = {"id": "c1", "name": "Friday Noir", "number": 104, "look": {"colour": 2}}
        image = Image.open(BytesIO(render_auto_logo(channel, 256))).convert("RGBA")
        self.assertEqual(image.size, (256, 256))
        self.assertEqual(image.getpixel((0, 0))[3], 0, "rounded corner is transparent")
        edge = image.getpixel((128, 6))
        self.assertEqual("#%02x%02x%02x" % edge[:3], SOURCE_COLOURS[1])
        ink = [p for p in image.get_flattened_data() if p[3] == 255 and p[0] < 60]
        self.assertTrue(ink, "the logo text is drawn")

    def test_logo_text_colour_and_cache_key_match_the_web(self) -> None:
        from projectionist.live_channels.studio_look import auto_logo_key, channel_colour, logo_text

        self.assertEqual(logo_text({"name": "Friday Noir"}), "FN")
        self.assertEqual(logo_text({"name": "Cartoons!"}), "CA")
        self.assertEqual(logo_text({"name": "x", "look": {"logo_text": "noir tv"}}), "NOIR")
        self.assertEqual(logo_text({"name": ""}), "CH")
        # Same hash as frontend/src/lib/liveStudio.ts channelColour for an id with no saved colour.
        value = 0
        for ch in "abc123":
            value = (value * 31 + ord(ch)) & 0xFFFFFFFF
        self.assertEqual(channel_colour({"id": "abc123"}), value % 6 + 1)
        a = {"id": "c1", "name": "Friday Noir", "number": 104}
        self.assertNotEqual(auto_logo_key(a), auto_logo_key({**a, "number": 105}))

    def test_cached_on_disk_by_size(self) -> None:
        import tempfile

        from projectionist.live_channels.studio_look import auto_logo_png

        with tempfile.TemporaryDirectory() as tmp:
            channel = {"id": "c1", "name": "Friday Noir", "number": 104}
            first = auto_logo_png(Path(tmp), channel, 500)
            self.assertTrue(first.name.endswith("-512.png"))
            self.assertEqual(auto_logo_png(Path(tmp), channel, 512), first)


class GuideLogoTests(StudioFixture):
    def test_studio_channels_without_an_upload_carry_the_auto_logo_url(self) -> None:
        from projectionist.live_channels.native_schedule import load_schedule, with_studio_channels

        with self.db.connect() as conn:
            cid = store.insert_channel(conn, number=220, name="Example Channel", rules={})
        doc = with_studio_channels(self.settings, load_schedule(self.settings))
        self.assertRegex(
            doc["channels"][cid]["icon_url"], rf"^/api/live-studio/logos/{cid}\?v=[0-9a-f]{{10}}$"
        )


class InsightsTests(StudioFixture):
    def setUp(self) -> None:
        super().setUp()
        from projectionist.live_channels.programme import build_programme as build

        with self.db.connect() as conn:
            for uid, name in (("u-1", "Member One"), ("u-2", "Member Two")):
                conn.execute(
                    "INSERT INTO users (id, display_name, role, created_at) VALUES (?, ?, 'member', 0)",
                    (uid, name),
                )
            self.cid = store.insert_channel(
                conn, number=230, name="Example Channel", rules={"pad_max_ms": 0}
            )
            store.insert_source(
                conn,
                self.cid,
                kind="show",
                ref="show-b",
                label="Show B",
                rules={"order": "in_order"},
            )
            build(
                conn,
                self.cid,
                settings=self.settings,
                db=self.db,
                now_ms=ANCHOR_MS,
                tz=UTC,
                horizon_days=1,
            )
            self.content = [
                a
                for a in store.airings_between(conn, self.cid, ANCHOR_MS, ANCHOR_MS + DAY_MS)
                if a["kind"] == "content"
            ]

    def _tune(self, user_id: str, index: int, late_ms: int = 60_000) -> None:
        user = type("U", (), {"id": user_id})()
        airing = self.content[index]
        at = int(airing["starts_at_ms"]) + late_ms

        def fake_start(db, settings, *, rating_key, user, start_over, offset_ms):
            return {"stream_url": "/s", "session_id": "s", "duration_ms": 1}

        play_source_for_channel(
            self.db, self.settings, user, self.cid, now=at / 1000, start_playback_fn=fake_start
        )

    def test_tunes_are_logged_once_per_member_and_airing(self) -> None:
        self._tune("u-1", 0)
        self._tune("u-1", 0, late_ms=5 * MIN)
        self._tune("u-2", 0)
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT user_id, airing_id FROM live_tunes ORDER BY user_id"
            ).fetchall()
        self.assertEqual(
            [(r[0], r[1]) for r in rows],
            [("u-1", self.content[0]["id"]), ("u-2", self.content[0]["id"])],
        )

    def test_evenings_count_once_however_many_programmes(self) -> None:
        from datetime import datetime, timezone

        from projectionist.live_channels.studio_insights import member_evenings

        def at(day: int, hour: int) -> int:
            return int(datetime(2026, 12, day, hour, tzinfo=timezone.utc).timestamp() * 1000)

        # One long evening past midnight, the next evening, and someone else's.
        tunes = [("u-1", at(20, 20)), ("u-1", at(20, 23)), ("u-1", at(21, 1)), ("u-1", at(21, 21)), ("u-2", at(22, 20))]
        with self.db.connect() as conn:
            conn.executemany(
                "INSERT INTO live_tunes (channel_id, user_id, airing_id, at_ms) VALUES (?, ?, ?, ?)",
                [(self.cid, user, f"a-{i}", ms) for i, (user, ms) in enumerate(tunes)],
            )
            name = conn.execute("SELECT name FROM live_channels WHERE id = ?", (self.cid,)).fetchone()[0]
            self.assertEqual(member_evenings(conn, "u-1", year=2026, tz=timezone.utc), (2, name))
            self.assertEqual(member_evenings(conn, "u-3", year=2026, tz=timezone.utc), (0, None))

    def test_new_years_eve_belongs_to_the_old_year_on_the_household_clock(self) -> None:
        from datetime import datetime, timedelta, timezone

        from projectionist.live_channels.studio_insights import member_evenings

        for hours in (-5, 0, 10):
            tz = timezone(timedelta(hours=hours))
            user = f"u{hours}"
            eve = datetime(2026, 12, 31, 21, tzinfo=tz)
            with self.db.connect() as conn:
                conn.executemany(
                    "INSERT INTO live_tunes (channel_id, user_id, airing_id, at_ms) VALUES (?, ?, ?, ?)",
                    [
                        (self.cid, user, f"n-{i}", int((eve + timedelta(hours=i)).timestamp() * 1000))
                        for i in (0, 2, 4)
                    ],
                )
                self.assertEqual(member_evenings(conn, user, year=2026, tz=tz)[0], 1)
                self.assertEqual(member_evenings(conn, user, year=2027, tz=tz), (0, None))

    def test_who_when_and_who_stays(self) -> None:
        from projectionist.live_channels.studio_insights import channel_insights

        # Member One stays for three programmes; Member Two leaves after the first.
        for i in range(3):
            self._tune("u-1", i)
        self._tune("u-2", 0)
        now = int(self.content[3]["starts_at_ms"])
        with self.db.connect() as conn:
            out = channel_insights(conn, self.cid, now_ms=now, tz=UTC)
        self.assertEqual(out["tunes"], 4)
        self.assertEqual(
            [(m["name"], m["programmes"]) for m in out["members"]],
            [("Member One", 3), ("Member Two", 1)],
        )
        self.assertEqual(sum(out["by_hour"]), 4)
        self.assertEqual(out["by_day"][0], 4)  # the anchor is a Monday
        # Finished programmes: One on 0, 1, 2 (stayed, stayed, left), Two on 0 (left).
        self.assertEqual(out["stayed"], {"rate": 0.5, "counted": 4})
        self.assertEqual(out["top"], [{"title": "Show B", "viewers": 2}])

    def test_leave_line_needs_a_clear_gap(self) -> None:
        from projectionist.live_channels.studio_insights import leave_line

        parts = [
            {"label": "Evenings", "tunes": 10, "stayed_rate": 0.8},
            {"label": "Late nights", "tunes": 6, "stayed_rate": 0.2},
            {"label": "Mornings", "tunes": 2, "stayed_rate": 0.0},
        ]
        self.assertEqual(
            leave_line(parts), "Late nights lose the most viewers after a programme ends."
        )
        self.assertIsNone(leave_line([{"label": "Evenings", "tunes": 10, "stayed_rate": 0.5}]))
        close = [dict(parts[0]), dict(parts[1], stayed_rate=0.75)]
        self.assertIsNone(leave_line(close))

    def test_old_tunes_are_pruned(self) -> None:
        from projectionist.live_channels.studio_insights import prune_live_tunes

        self._tune("u-1", 0)
        later = int(self.content[0]["starts_at_ms"]) / 1000 + 91 * 86400
        self.assertEqual(prune_live_tunes(self.db, now=later), 1)
