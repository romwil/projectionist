"""Year in Review snapshot + delivery + admin generate."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings
from projectionist.library.db import Database
from projectionist.watch_tracker.correlate import rebuild_watch_derivations
from projectionist.watch_tracker.models import WatchEventInput
from projectionist.watch_tracker.rollups import year_bounds_ms
from projectionist.watch_tracker.store import ingest_watch_events
from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from projectionist.year_in_review.delivery import (
    current_calendar_year,
    deliver_year_in_review,
    prior_calendar_year,
)
from projectionist.year_in_review.snapshot import build_reel_for_user, get_snapshot
from tests.admin_job_helpers import reset_admin_jobs, wait_admin_job
from projectionist.year_in_review.chapters import (
    build_honesty,
    build_monthly_rhythm,
    build_ratings,
    build_top_movies,
    build_tv_depth,
)
from projectionist.watch_tracker.rollups import counts_as_full_finish
from projectionist.year_in_review.voice import enrich_reel_with_curator_voice
from projectionist.year_in_review.signals import collect_social_signals
from projectionist.watch_tracker.rollups import build_year_rollup
from projectionist.reviews.store import save_review
from projectionist.watch_tracker.models import TitleRollup, YearRollup
from tests.plex_sign_in import sign_in_plex_token


class YearInReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "yir.db")
        self.settings = Settings()
        self.db.upsert_plex_user(
            user_id="owner-1",
            display_name="Owner",
            email="owner@example.com",
            plex_user_id="111",
            role="owner",
        )
        self.db.update_user_profile("owner-1", year_in_review_opt_in=True, notify_channel_inbox=True)
        self.db.create_local_user(
            user_id="guest-1",
            display_name="Guest",
            password_hash="x",
            role="guest",
        )

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _seed_completions(self, *, user_id: str, plex_id: str, year: int, count: int = 4) -> None:
        start_ms, _ = year_bounds_ms(year)
        events = [
            WatchEventInput(
                source="plex_history",
                source_event_id=f"{user_id}-{i}",
                source_event_kind="history_played",
                server_machine_id="srv",
                source_user_key=plex_id,
                rating_key=f"movie-{i}",
                media_type="movie",
                occurred_at_ms=start_ms + i * 86_400_000,
                terminal=True,
            )
            for i in range(count)
        ]
        ingest_watch_events(self.db, events)
        rebuild_watch_derivations(self.db, user_id=user_id)

    def test_calendar_year_helpers(self) -> None:
        mid_2026 = datetime(2026, 8, 6, tzinfo=timezone.utc).timestamp()
        self.assertEqual(current_calendar_year(mid_2026), 2026)
        self.assertEqual(prior_calendar_year(mid_2026), 2025)

    def test_build_reel_adaptive_chapters(self) -> None:
        year = 2024
        self._seed_completions(user_id="owner-1", plex_id="111", year=year)
        snap = build_reel_for_user(self.db, user_id="owner-1", year=year)
        self.assertEqual(snap["status"], "ready")
        chapters = snap["reel"]["chapters"]
        self.assertGreaterEqual(len(chapters), 3)
        kinds = {c["kind"] for c in chapters}
        self.assertIn("overture", kinds)
        self.assertIn("volume", kinds)
        self.assertNotIn("honesty", kinds)
        recap = snap["reel"]["recap"]
        self.assertIsNotNone(recap)
        self.assertTrue(recap["hero"])
        self.assertIn("honesty_footnote", recap)
        # No social signals → no ratings/shares/live chapters required
        self.assertNotIn("ratings", kinds)

    def test_guest_rejected(self) -> None:
        with self.assertRaises(ValueError):
            build_reel_for_user(self.db, user_id="guest-1", year=2024)

    def test_delivery_opt_in_and_inbox(self) -> None:
        year = 2024
        self._seed_completions(user_id="owner-1", plex_id="111", year=year)
        result = deliver_year_in_review(
            self.db,
            self.settings,
            year=year,
            user_ids=["owner-1"],
            status_hint="ready",
        )
        self.assertEqual(result["generated"], 1)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["path"], f"/year-in-review/{year}")
        notes = self.db.list_notifications_for_user("owner-1", kinds=["year-in-review"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["payload"].get("path"), f"/year-in-review/{year}")
        self.assertIn(str(year), notes[0]["title"])
        loaded = get_snapshot(self.db, user_id="owner-1", year=year)
        self.assertIsNotNone(loaded)
        self.assertIsNotNone(loaded["notified_at"])

    def test_force_delivers_inbox_without_opt_in(self) -> None:
        """Owner test-send must create the production-shaped inbox item even without opt-in."""
        year = current_calendar_year()
        self.db.update_user_profile("owner-1", year_in_review_opt_in=False)
        self._seed_completions(user_id="owner-1", plex_id="111", year=year)
        result = deliver_year_in_review(
            self.db,
            self.settings,
            year=year,
            user_ids=["owner-1"],
            status_hint="ready",
            force=True,
        )
        self.assertEqual(result["generated"], 1)
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["path"], f"/year-in-review/{year}")
        notes = self.db.list_notifications_for_user("owner-1", kinds=["year-in-review"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["kind"], "year-in-review")
        self.assertEqual(notes[0]["payload"].get("path"), f"/year-in-review/{year}")
        self.assertEqual(notes[0]["title"], f"Your {year} Year in Review is ready")

    def test_force_without_notify_gate_still_skips_empty(self) -> None:
        year = current_calendar_year()
        result = deliver_year_in_review(
            self.db,
            self.settings,
            year=year,
            user_ids=["owner-1"],
            force=True,
        )
        self.assertEqual(result["skipped_empty"], 1)
        self.assertEqual(result["delivered"], 0)
        self.assertEqual(result["status"], "empty")
        self.assertIsNone(result["path"])
        notes = self.db.list_notifications_for_user("owner-1", kinds=["year-in-review"])
        self.assertEqual(len(notes), 0)

    def test_empty_year_skips_delivery(self) -> None:
        result = deliver_year_in_review(
            self.db,
            self.settings,
            year=2020,
            user_ids=["owner-1"],
        )
        self.assertEqual(result["skipped_empty"], 1)
        self.assertEqual(result["delivered"], 0)


class YearInReviewAdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-yir-secret"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_jobs()
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _seed_owner_completions(self, year: int) -> str:
        db = self.app_mod._db()
        me = self.client.get("/api/auth/me").json()["user"]
        user_id = str(me["id"])
        db.update_user_profile(
            user_id,
            year_in_review_opt_in=True,
            notify_channel_inbox=True,
        )

        def _map_plex() -> None:
            with db.connect() as conn:
                conn.execute(
                    "UPDATE users SET plex_user_id = ? WHERE id = ?",
                    ("111", user_id),
                )

        db.run_write(_map_plex, label="map_bootstrap_plex")
        start_ms, _ = year_bounds_ms(year)
        events = [
            WatchEventInput(
                source="plex_history",
                source_event_id=f"api-{i}",
                source_event_kind="history_played",
                server_machine_id="srv",
                source_user_key="111",
                rating_key=f"api-movie-{i}",
                media_type="movie",
                occurred_at_ms=start_ms + i * 86_400_000,
                terminal=True,
            )
            for i in range(4)
        ]
        ingest_watch_events(db, events)
        rebuild_watch_derivations(db, user_id=user_id)
        return user_id

    def test_admin_generate_defaults_to_current_year_and_is_ready(self) -> None:
        year = current_calendar_year()
        user_id = self._seed_owner_completions(year)
        with patch(
            "projectionist.year_in_review.delivery.prior_calendar_year",
            return_value=year - 1,
        ):
            resp = self.client.post(
                "/api/admin/year-in-review/generate",
                json={"scope": "self", "notify": True},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = wait_admin_job(self.client, "/api/admin/year-in-review/status")
        result = body.get("result") or body
        self.assertEqual(result["year"], year)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["path"], f"/year-in-review/{year}")
        self.assertEqual(result["delivered"], 1)
        self.assertEqual(result["generated"], 1)

        got = self.client.get(f"/api/year-in-review/{year}")
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(got.json()["status"], "ready")
        self.assertGreaterEqual(len(got.json()["reel"]["chapters"]), 3)

        notes = self.app_mod._db().list_notifications_for_user(user_id, kinds=["year-in-review"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["payload"].get("path"), f"/year-in-review/{year}")
        self.assertEqual(notes[0]["title"], f"Your {year} Year in Review is ready")

    def test_admin_generate_empty_year_omits_path(self) -> None:
        year = current_calendar_year()
        resp = self.client.post(
            "/api/admin/year-in-review/generate",
            json={"scope": "self", "notify": False, "year": year},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = wait_admin_job(self.client, "/api/admin/year-in-review/status")
        result = body.get("result") or body
        self.assertEqual(result["year"], year)
        self.assertEqual(result["status"], "empty")
        self.assertIsNone(result.get("path"))
        self.assertEqual(
            self.client.get(f"/api/year-in-review/{year}").status_code,
            404,
        )

    def test_year_in_review_spa_route_serves_html(self) -> None:
        """Deep links must hit SPA index, not FastAPI JSON 404."""
        resp = self.client.get("/year-in-review/2026", headers={"Accept": "text/html"})
        self.assertEqual(resp.status_code, 200, resp.text[:200])
        self.assertIn("text/html", resp.headers.get("content-type", ""))
        self.assertNotEqual(resp.json if False else None, {"detail": "Not Found"})
        # Body is the Vite shell (or build-frontend placeholder), never API JSON.
        self.assertNotIn('"detail"', resp.text[:80])


def _title(
    *,
    rating_key: str,
    title: str,
    completions: int = 1,
    distinct_days: int = 1,
    full_finish_count: int | None = None,
    media_type: str = "movie",
    last_ms: int = 1_700_000_000_000,
) -> TitleRollup:
    finishes = int(full_finish_count) if full_finish_count is not None else max(1, int(completions))
    return TitleRollup(
        rating_key=rating_key,
        media_type=media_type,  # type: ignore[arg-type]
        parent_rating_key=None if media_type == "movie" else rating_key,
        title=title,
        year=2020,
        poster_url=None,
        completions=completions,
        confidence={"certain": 0, "likely": 0, "plex_event_only": completions},
        last_completed_at_ms=last_ms,
        distinct_days=distinct_days,
        full_finish_count=finishes,
    )


def _rollup(**overrides: object) -> YearRollup:
    base = dict(
        user_id="owner-1",
        year=2026,
        completion_count=10,
        movie_completions=4,
        episode_completions=6,
        unique_titles=5,
        unique_episodes=6,
        sittings_observed=12,
        confidence={"certain": 1, "likely": 2, "plex_event_only": 7},
        top_movies=[],
        top_shows=[],
        monthly_counts={6: 8, 7: 2},
        peak_month_titles=[],
        first_completion_at_ms=1,
        last_completion_at_ms=2,
        has_enough_data=True,
    )
    base.update(overrides)
    return YearRollup(**base)  # type: ignore[arg-type]


class YearInReviewChapterPolishTests(unittest.TestCase):
    """Copy + signal honesty: revisits, ratings sources, busy-month titles, plain methodology."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "yir-polish.db")
        self.db.upsert_plex_user(
            user_id="owner-1",
            display_name="Owner",
            email="owner@example.com",
            plex_user_id="111",
            role="owner",
        )

    def tearDown(self) -> None:
        self.db.close()
        self._tmp.cleanup()

    def _ingest_movie(
        self,
        *,
        rating_key: str,
        occurred_at_ms: int,
        source_event_id: str,
    ) -> None:
        ingest_watch_events(
            self.db,
            [
                WatchEventInput(
                    source="plex_history",
                    source_event_id=source_event_id,
                    source_event_kind="history_played",
                    server_machine_id="srv",
                    source_user_key="111",
                    rating_key=rating_key,
                    media_type="movie",
                    occurred_at_ms=occurred_at_ms,
                    terminal=True,
                )
            ],
        )

    def _ingest_full_finish(
        self,
        *,
        rating_key: str,
        occurred_at_ms: int,
        source_event_id: str,
        start_progress_ms: int = 0,
        client: str = "tv",
    ) -> None:
        """Observed sitting that starts near the beginning and crosses completion."""
        duration = 6_000_000
        ingest_watch_events(
            self.db,
            [
                WatchEventInput(
                    source="plex_sessions",
                    source_event_id=f"{source_event_id}-a",
                    source_event_kind="session_progress",
                    server_machine_id="srv",
                    source_user_key="111",
                    rating_key=rating_key,
                    media_type="movie",
                    occurred_at_ms=occurred_at_ms,
                    client_key=client,
                    progress_ms=start_progress_ms,
                    duration_ms=duration,
                ),
                WatchEventInput(
                    source="plex_sessions",
                    source_event_id=f"{source_event_id}-b",
                    source_event_kind="session_stop",
                    server_machine_id="srv",
                    source_user_key="111",
                    rating_key=rating_key,
                    media_type="movie",
                    occurred_at_ms=occurred_at_ms + 3_600_000,
                    client_key=client,
                    progress_ms=int(duration * 0.95),
                    duration_ms=duration,
                    terminal=True,
                ),
            ],
        )

    def test_same_day_completion_noise_is_not_a_rewatch(self) -> None:
        year = 2026
        start_ms, _ = year_bounds_ms(year)
        self.db.upsert_library_item(
            {
                "rating_key": "stuck-1",
                "media_type": "movie",
                "title": "The Autopsy of Jane Doe",
                "year": 2016,
            }
        )
        # Two finishes same UTC day, >6h apart so correlate keeps both rows —
        # still one distinct day (pause/restart / fragment noise ≠ rewatch).
        self._ingest_movie(
            rating_key="stuck-1",
            occurred_at_ms=start_ms + 1 * 3_600_000,
            source_event_id="same-a",
        )
        self._ingest_movie(
            rating_key="stuck-1",
            occurred_at_ms=start_ms + 8 * 3_600_000,
            source_event_id="same-b",
        )
        # Floor of 3 completions for YIR readiness.
        self._ingest_movie(
            rating_key="other-1",
            occurred_at_ms=start_ms + 86_400_000,
            source_event_id="other-a",
        )
        self._ingest_movie(
            rating_key="other-2",
            occurred_at_ms=start_ms + 2 * 86_400_000,
            source_event_id="other-b",
        )
        rebuild_watch_derivations(self.db, user_id="owner-1")
        rollup = build_year_rollup(self.db, user_id="owner-1", year=year)
        stuck = next(t for t in rollup.top_movies if t.rating_key == "stuck-1")
        self.assertGreaterEqual(stuck.completions, 2)
        self.assertEqual(stuck.distinct_days, 1)
        self.assertFalse(stuck.is_rewatch)

        chapter = build_top_movies(rollup, {})
        assert chapter is not None
        self.assertEqual(chapter["title"], "The movies")
        self.assertNotIn("revisited", chapter["body"].lower())
        self.assertNotIn("stuck", chapter["body"].lower())

    def test_played_marks_across_days_are_not_rewatch(self) -> None:
        """Multi-device / undated Plex played marks on two days ≠ a full rewatch."""
        year = 2026
        start_ms, _ = year_bounds_ms(year)
        self.db.upsert_library_item(
            {
                "rating_key": "noise-1",
                "media_type": "movie",
                "title": "Unfriended",
                "year": 2014,
            }
        )
        self._ingest_movie(
            rating_key="noise-1",
            occurred_at_ms=start_ms + 86_400_000,
            source_event_id="day1",
        )
        self._ingest_movie(
            rating_key="noise-1",
            occurred_at_ms=start_ms + 10 * 86_400_000,
            source_event_id="day2",
        )
        self._ingest_movie(
            rating_key="filler-1",
            occurred_at_ms=start_ms + 20 * 86_400_000,
            source_event_id="fill",
        )
        rebuild_watch_derivations(self.db, user_id="owner-1")
        rollup = build_year_rollup(self.db, user_id="owner-1", year=year)
        noise = next(t for t in rollup.top_movies if t.rating_key == "noise-1")
        self.assertGreaterEqual(noise.distinct_days, 2)
        self.assertEqual(noise.full_finish_count, 1)
        self.assertFalse(noise.is_rewatch)
        chapter = build_top_movies(rollup, {})
        assert chapter is not None
        self.assertNotEqual(chapter["title"], "Movies that stuck")
        self.assertNotIn("rewatch", chapter["body"].lower())

    def test_restart_from_start_counts_as_rewatch(self) -> None:
        year = 2026
        start_ms, _ = year_bounds_ms(year)
        self.db.upsert_library_item(
            {
                "rating_key": "rewatch-1",
                "media_type": "movie",
                "title": "Coherence",
                "year": 2013,
            }
        )
        self._ingest_full_finish(
            rating_key="rewatch-1",
            occurred_at_ms=start_ms + 86_400_000,
            source_event_id="day1",
            client="tv",
        )
        self._ingest_full_finish(
            rating_key="rewatch-1",
            occurred_at_ms=start_ms + 10 * 86_400_000,
            source_event_id="day2",
            client="tv",
        )
        self._ingest_movie(
            rating_key="filler-1",
            occurred_at_ms=start_ms + 20 * 86_400_000,
            source_event_id="fill",
        )
        rebuild_watch_derivations(self.db, user_id="owner-1")
        rollup = build_year_rollup(self.db, user_id="owner-1", year=year)
        stuck = next(t for t in rollup.top_movies if t.rating_key == "rewatch-1")
        self.assertGreaterEqual(stuck.full_finish_count, 2)
        self.assertTrue(stuck.is_rewatch)
        chapter = build_top_movies(rollup, {})
        assert chapter is not None
        self.assertEqual(chapter["title"], "Movies that stuck")
        self.assertIn("Coherence", chapter["body"])
        self.assertIn("separate times", chapter["body"])
        self.assertIn("not a multi-device resume", chapter["body"])
        self.assertGreaterEqual(len(chapter["posters"]), 1)

    def test_mid_title_resume_across_devices_is_not_rewatch(self) -> None:
        year = 2026
        start_ms, _ = year_bounds_ms(year)
        self.db.upsert_library_item(
            {
                "rating_key": "resume-1",
                "media_type": "movie",
                "title": "The Devils",
                "year": 1971,
            }
        )
        self._ingest_full_finish(
            rating_key="resume-1",
            occurred_at_ms=start_ms + 86_400_000,
            source_event_id="first",
            client="tv",
        )
        # Later day: pick up mid-title on another device and finish — not a rewatch.
        self._ingest_full_finish(
            rating_key="resume-1",
            occurred_at_ms=start_ms + 12 * 86_400_000,
            source_event_id="resume",
            start_progress_ms=3_000_000,
            client="tablet",
        )
        self._ingest_movie(
            rating_key="filler-2",
            occurred_at_ms=start_ms + 20 * 86_400_000,
            source_event_id="fill2",
        )
        rebuild_watch_derivations(self.db, user_id="owner-1")
        rollup = build_year_rollup(self.db, user_id="owner-1", year=year)
        title = next(t for t in rollup.top_movies if t.rating_key == "resume-1")
        self.assertEqual(title.full_finish_count, 1)
        self.assertFalse(title.is_rewatch)

    def test_ratings_preferred_over_rewatch_for_sticky_movies(self) -> None:
        rollup = _rollup(
            top_movies=[
                _title(
                    rating_key="rewatch-1",
                    title="Coherence",
                    completions=3,
                    distinct_days=3,
                    full_finish_count=3,
                ),
                _title(rating_key="rated-1", title="Sinners", completions=1),
            ]
        )
        chapter = build_top_movies(
            rollup,
            {
                "ratings": [
                    {
                        "title": "Sinners",
                        "rating_key": "rated-1",
                        "stars": 5,
                        "source": "projectionist",
                    }
                ]
            },
        )
        assert chapter is not None
        self.assertEqual(chapter["title"], "Movies that stuck")
        self.assertIn("Sinners", chapter["body"])
        self.assertIn("ratings", chapter["body"])
        self.assertEqual(chapter["posters"][0]["title"], "Sinners")

    def test_binge_chapter_includes_full_poster_set(self) -> None:
        shows = [
            _title(rating_key=f"s{i}", title=f"Show {i}", media_type="episode", completions=10 - i)
            for i in range(8)
        ]
        chapter = build_tv_depth(_rollup(top_shows=shows, episode_completions=40), {})
        assert chapter is not None
        self.assertEqual(len(chapter["posters"]), 8)
        self.assertEqual(chapter["posters_preview"], 6)

    def test_busy_month_lists_concrete_titles(self) -> None:
        titles = [
            _title(rating_key="m1", title="High Anxiety"),
            _title(rating_key="m2", title="Tucker and Dale vs Evil"),
            _title(rating_key="s1", title="Death Note", media_type="episode", completions=12),
            _title(rating_key="m3", title="Midway"),
            _title(rating_key="m4", title="Sisu"),
        ]
        rollup = _rollup(
            monthly_counts={6: 37, 7: 10},
            peak_month_titles=titles,
        )
        chapter = build_monthly_rhythm(rollup, {})
        assert chapter is not None
        self.assertIn("June", chapter["body"])
        self.assertIn("37", chapter["body"])
        self.assertIn("High Anxiety", chapter["body"])
        self.assertIn("Tucker and Dale vs Evil", chapter["body"])
        self.assertIn("Death Note", chapter["body"])
        self.assertIn("Midway", chapter["body"])
        self.assertIn("And 1 more", chapter["body"])
        self.assertEqual(len(chapter["posters"]), 5)
        self.assertEqual(chapter["posters_preview"], 4)

    def test_full_finish_helper_requires_restart_evidence(self) -> None:
        self.assertTrue(
            counts_as_full_finish(
                prior_full_finishes=0, start_progress_ms=None, duration_ms=None
            )
        )
        self.assertFalse(
            counts_as_full_finish(
                prior_full_finishes=1, start_progress_ms=None, duration_ms=6_000_000
            )
        )
        self.assertTrue(
            counts_as_full_finish(
                prior_full_finishes=1, start_progress_ms=100_000, duration_ms=6_000_000
            )
        )
        self.assertFalse(
            counts_as_full_finish(
                prior_full_finishes=1, start_progress_ms=3_000_000, duration_ms=6_000_000
            )
        )

    def test_curator_voice_falls_back_without_llm(self) -> None:
        reel = {
            "display_name": "Owner",
            "chapters": [{"id": "volume", "kind": "volume", "title": "The totals", "body": "Facts."}],
            "recap": {"headline": "Template"},
        }
        out = enrich_reel_with_curator_voice(
            self.db, Settings(), reel, user_id="owner-1", year=2026
        )
        self.assertEqual(out["voice"]["source"], "template")
        self.assertEqual(out["chapters"][0]["body"], "Facts.")

    def test_honesty_copy_is_plain_and_short(self) -> None:
        rollup = _rollup(
            confidence={"certain": 0, "likely": 3, "plex_event_only": 97},
        )
        chapter = build_honesty(rollup, {})
        assert chapter is not None
        body = chapter["body"]
        self.assertIn("your plex plays this year", body.lower())
        self.assertIn("not the household", body.lower())
        self.assertIn("not only titles played inside projectionist", body.lower())
        self.assertIn("3 reconstructed from progress", body)
        self.assertIn("97 marked played in Plex without progress data", body)
        for jargon in (
            "tracked completions",
            "household Plex totals",
            "uninterrupted",
            "reconstructed as likely",
            "without enough progress evidence",
            "crossing the finish line",
        ):
            self.assertNotIn(jargon, body)

    def test_ratings_include_plex_stars_on_finished_titles(self) -> None:
        year = 2026
        start_ms, _ = year_bounds_ms(year)
        self.db.upsert_library_item(
            {
                "rating_key": "plex-rated",
                "media_type": "movie",
                "title": "Arrival",
                "year": 2016,
                "plex_user_rating_stars": 5,
            }
        )
        self.db.upsert_library_item(
            {
                "rating_key": "proj-rated",
                "media_type": "movie",
                "title": "Death Note",
                "year": 2017,
            }
        )
        for i, key in enumerate(("plex-rated", "proj-rated", "filler")):
            if key == "filler":
                self.db.upsert_library_item(
                    {"rating_key": "filler", "media_type": "movie", "title": "Filler", "year": 2020}
                )
            self._ingest_movie(
                rating_key=key,
                occurred_at_ms=start_ms + (i + 1) * 86_400_000,
                source_event_id=f"r-{i}",
            )
        rebuild_watch_derivations(self.db, user_id="owner-1")
        save_review(
            self.db,
            stars=5,
            title="Death Note",
            media_type="movie",
            rating_key="proj-rated",
            user_id="owner-1",
        )
        # Backdate review into the year window (save_review uses now).
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE user_title_reviews SET created_at = ? WHERE rating_key = ?",
                (start_ms / 1000.0 + 10, "proj-rated"),
            )

        signals = collect_social_signals(self.db, user_id="owner-1", year=year)
        sources = {r["source"] for r in signals["ratings"]}
        titles = {r["title"] for r in signals["ratings"]}
        self.assertIn("projectionist", sources)
        self.assertIn("plex", sources)
        self.assertIn("Death Note", titles)
        self.assertIn("Arrival", titles)

        chapter = build_ratings(_rollup(), signals)
        assert chapter is not None
        self.assertIn("Projectionist", chapter["body"])
        self.assertTrue(
            "Plex" in chapter["body"] or "plex" in chapter["body"].lower(),
            chapter["body"],
        )

    def test_projectionist_only_ratings_say_so(self) -> None:
        chapter = build_ratings(
            _rollup(),
            {
                "ratings": [
                    {
                        "title": "Death Note",
                        "stars": 5.0,
                        "source": "projectionist",
                    }
                ],
                "ratings_sources": {
                    "projectionist": True,
                    "plex": False,
                    "plex_available": False,
                },
            },
        )
        assert chapter is not None
        self.assertIn("Projectionist", chapter["body"])
        self.assertIn("no Plex library stars synced yet", chapter["body"])


class YearInReviewSixCardContractTests(unittest.TestCase):
    """6-card contract, strict per-member privacy, Youth filter, and Dec-1 availability."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-yir-cards-secret"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_jobs()
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "DATA_DIR",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _enable_multi_user(self) -> None:
        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)

    def _login_as(self, plex_id: int, title: str) -> str:
        from projectionist.web.auth import has_real_owner
        from tests.owner_claim_helpers import grant_owner_claim

        db = self.app_mod._db()
        if not has_real_owner(db):
            grant_owner_claim(self.client)
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title.lower()}@example.com"},
        ):
            resp = sign_in_plex_token(self.client, f"tok-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)
        return str(resp.json()["user"]["id"])

    def _seed_library_item(
        self,
        *,
        rating_key: str,
        title: str,
        year: int,
        genres: list[str],
        content_rating: str = "PG-13",
        runtime_minutes: int = 110,
        vote_average: float = 7.8,
        poster_url: str = "https://image.tmdb.org/t/p/w500/sample.jpg",
    ) -> None:
        db = self.app_mod._db()
        db.upsert_library_item(
            {
                "rating_key": rating_key,
                "media_type": "movie",
                "title": title,
                "year": year,
                "runtime_minutes": runtime_minutes,
                "genres": genres,
                "content_rating": content_rating,
                "vote_average": vote_average,
                "poster_url": poster_url,
            }
        )

    def _seed_watch(
        self,
        *,
        plex_user_id: str,
        user_id: str,
        rating_key: str,
        occurred_at_ms: int,
        event_id: str,
        duration_ms: int = 6_600_000,
    ) -> None:
        db = self.app_mod._db()
        ingest_watch_events(
            db,
            [
                WatchEventInput(
                    source="plex_history",
                    source_event_id=event_id,
                    source_event_kind="history_played",
                    server_machine_id="srv",
                    source_user_key=plex_user_id,
                    rating_key=rating_key,
                    media_type="movie",
                    occurred_at_ms=occurred_at_ms,
                    duration_ms=duration_ms,
                    terminal=True,
                )
            ],
        )
        rebuild_watch_derivations(db, user_id=user_id)

    def test_six_cards_and_strict_household_privacy(self) -> None:
        """Card 5 reports household totals while strictly hiding other members' titles."""
        self._enable_multi_user()
        member_a_id = self._login_as(1001, "Alex")
        member_b_id = self._login_as(1002, "Jordan")

        year = 2025
        start_2025, _ = year_bounds_ms(year)
        start_2024, _ = year_bounds_ms(year - 1)
        shared_evening = start_2025 + 40 * 86_400_000 + 21 * 3_600_000

        # Member A library + watches (2024 Drama, 2025 Sci-Fi shift)
        self._seed_library_item(
            rating_key="a-2024-1",
            title="Quiet Meadow",
            year=1998,
            genres=["Drama"],
            runtime_minutes=120,
        )
        self._seed_library_item(
            rating_key="a-2025-1",
            title="Solar Drift",
            year=1999,
            genres=["Sci-Fi", "Mystery"],
            runtime_minutes=120,
        )
        self._seed_library_item(
            rating_key="a-2025-2",
            title="Velvet Orbit",
            year=1999,
            genres=["Sci-Fi"],
            runtime_minutes=105,
        )
        # Member B private title watched on the same night as Member A
        self._seed_library_item(
            rating_key="member-b-secret-rk",
            title="Private Vault Film",
            year=2021,
            genres=["Horror"],
            runtime_minutes=180,
        )
        # Unseen recommendation candidate matching Member A's Sci-Fi streak
        self._seed_library_item(
            rating_key="unseen-rec-1",
            title="Paper Lanterns",
            year=2022,
            genres=["Sci-Fi", "Adventure"],
            runtime_minutes=112,
            vote_average=8.6,
        )

        self._seed_watch(
            plex_user_id="1001",
            user_id=member_a_id,
            rating_key="a-2024-1",
            occurred_at_ms=start_2024 + 10 * 86_400_000,
            event_id="ev-a-2024-1",
        )
        self._seed_watch(
            plex_user_id="1001",
            user_id=member_a_id,
            rating_key="a-2025-1",
            occurred_at_ms=shared_evening,
            event_id="ev-a-2025-1",
        )
        self._seed_watch(
            plex_user_id="1001",
            user_id=member_a_id,
            rating_key="a-2025-2",
            occurred_at_ms=shared_evening + 86_400_000,
            event_id="ev-a-2025-2",
        )
        self._seed_watch(
            plex_user_id="1002",
            user_id=member_b_id,
            rating_key="member-b-secret-rk",
            occurred_at_ms=shared_evening + 1_800_000,
            event_id="ev-b-2025-1",
            duration_ms=10_800_000,
        )

        # Member B watches Live; Member A never does
        with self.app_mod._db().connect() as conn:
            conn.execute("INSERT INTO live_channels (id, number, name, created_at, updated_at) VALUES ('ch-1', 900, 'Night Owl', 0, 0)")
            conn.executemany(
                "INSERT INTO live_tunes (channel_id, user_id, airing_id, at_ms) VALUES ('ch-1', ?, ?, ?)",
                [(member_b_id, f"airing-{i}", shared_evening + i * 86_400_000) for i in range(3)],
            )
        live_b = self.client.get(f"/api/year-in-review/{year}").json()["cards"]
        self.assertEqual(live_b["overview"]["live_nights"], 3)
        self.assertEqual(live_b["live_nights"]["top_channel"], "Night Owl")
        self.assertIn("3 evenings", live_b["live_nights"]["note"])

        # Log back in as Member A and request Year in Review
        self._login_as(1001, "Alex")
        resp = self.client.get(f"/api/year-in-review/{year}")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()

        self.assertEqual(body["status"], "ready")
        self.assertTrue(body["available"])
        cards = body["cards"]
        self.assertIsNotNone(cards)

        # Card 1: Overview
        overview = cards["overview"]
        self.assertGreater(overview["hours_watched"], 0)
        self.assertEqual(overview["titles_finished"], 2)
        self.assertEqual(overview["favorite_year"], 1999)
        self.assertEqual(overview["live_nights"], 0)
        self.assertTrue(overview["curator_quote"])
        self.assertTrue(overview["curator_name"])
        self.assertGreaterEqual(len(overview["top_posters"]), 2)
        for poster in overview["top_posters"]:
            self.assertTrue(
                str(poster["poster_url"]).startswith("/api/library/art/"),
                f"Expected cached-art URL, got {poster['poster_url']}",
            )

        # Card 2: Top titles
        top_titles = cards["top_titles"]["items"]
        top_keys = {item["rating_key"] for item in top_titles}
        self.assertEqual(top_keys, {"a-2025-1", "a-2025-2"})

        # Card 3: Genre shift
        genre_shift = cards["genre_shift"]
        self.assertEqual(genre_shift["top_genre"], "Sci-Fi")
        self.assertEqual(genre_shift["previous_top_genre"], "Drama")
        self.assertIn("Drama", genre_shift["genre_change"])

        # Card 4: Live nights graceful fallback
        live_nights = cards["live_nights"]
        self.assertEqual(live_nights["live_nights"], 0)
        self.assertTrue(live_nights["note"])

        # Card 5: Household together aggregates WITHOUT leaking Member B titles
        household = cards["household_together"]
        self.assertGreaterEqual(household["household_titles_count"], 3)
        self.assertGreater(household["household_hours"], overview["hours_watched"])
        self.assertGreaterEqual(household["together_nights"], 1)
        self.assertNotIn("titles", household)
        self.assertNotIn("items", household)
        self.assertNotIn("members", household)

        # Card 6: Next year recommendations (excludes Member A's watched titles)
        rec_titles = {item["title"] for item in cards["next_year"]["recommendations"]}
        self.assertIn("Paper Lanterns", rec_titles)
        self.assertNotIn("Solar Drift", rec_titles)
        self.assertNotIn("Velvet Orbit", rec_titles)
        for rec in cards["next_year"]["recommendations"]:
            self.assertTrue(str(rec["poster_url"]).startswith("/api/library/art/"))

        # Privacy assertion across the ENTIRE response payload: Member B's watched title
        # must NEVER appear in Card 5 or anywhere else in Member A's response (except
        # that Member B's movie happens to be in the shared library so let's verify Card 1-5
        # and reel never mention it; note unseen library items CAN be recommended if in library,
        # so check Card 1-5 + reel explicitly AND verify Member B's identity never appears anywhere).
        serialized_all = json.dumps(body)
        self.assertNotIn("Jordan", serialized_all)
        self.assertNotIn(member_b_id, serialized_all)
        non_rec_payload = json.dumps(
            {
                "overview": cards["overview"],
                "top_titles": cards["top_titles"],
                "genre_shift": cards["genre_shift"],
                "live_nights": cards["live_nights"],
                "household_together": cards["household_together"],
                "reel": body.get("reel"),
            }
        )
        self.assertNotIn("Private Vault Film", non_rec_payload)
        self.assertNotIn("member-b-secret-rk", non_rec_payload)

    def test_youth_filter_blocks_mature_titles_across_all_cards(self) -> None:
        """Youth accounts never see R/NC-17 or unrated titles in overview, top titles, recs, or reel."""
        self._enable_multi_user()
        self._login_as(2001, "Owner")
        youth_id = self._login_as(2002, "Junior")
        db = self.app_mod._db()
        with db.connect() as conn:
            conn.execute(
                "UPDATE users SET is_youth = 1 WHERE id = ?",
                (youth_id,),
            )

        year = 2025
        start_ms, _ = year_bounds_ms(year)
        self._seed_library_item(
            rating_key="safe-watched",
            title="Maple Trail",
            year=2020,
            genres=["Adventure"],
            content_rating="PG",
        )
        self._seed_library_item(
            rating_key="mature-watched",
            title="Restricted Crimson",
            year=2021,
            genres=["Thriller"],
            content_rating="R",
        )
        self._seed_library_item(
            rating_key="safe-unseen",
            title="Cloud Harbor",
            year=2023,
            genres=["Adventure"],
            content_rating="PG",
            vote_average=8.2,
        )
        self._seed_library_item(
            rating_key="mature-unseen",
            title="Forbidden Vault",
            year=2023,
            genres=["Adventure"],
            content_rating="R",
            vote_average=9.5,
        )
        self._seed_watch(
            plex_user_id="2002",
            user_id=youth_id,
            rating_key="safe-watched",
            occurred_at_ms=start_ms + 5 * 86_400_000,
            event_id="ev-y-1",
        )
        self._seed_watch(
            plex_user_id="2002",
            user_id=youth_id,
            rating_key="mature-watched",
            occurred_at_ms=start_ms + 6 * 86_400_000,
            event_id="ev-y-2",
        )

        self._login_as(2002, "Junior")
        resp = self.client.get(f"/api/year-in-review/{year}")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        raw = json.dumps(body)
        self.assertNotIn("Restricted Crimson", raw)
        self.assertNotIn("Forbidden Vault", raw)
        self.assertNotIn("mature-watched", raw)
        self.assertNotIn("mature-unseen", raw)
        self.assertIn("Maple Trail", raw)
        self.assertIn("Cloud Harbor", raw)

    def test_an_older_saved_reel_is_made_again_and_no_username_is_shown(self) -> None:
        from projectionist.year_in_review import REEL_SCHEMA_VERSION
        from projectionist.year_in_review.snapshot import save_snapshot

        self._enable_multi_user()
        uid = self._login_as(501, "sam.example")
        db = self.app_mod._db()
        start_ms, _ = year_bounds_ms(2025)
        for n in range(4):
            self._seed_library_item(rating_key=f"m{n}", title=f"Film {n}", year=2001, genres=["Drama"])
            self._seed_watch(
                plex_user_id="501", user_id=uid, rating_key=f"m{n}",
                occurred_at_ms=start_ms + n * 86_400_000, event_id=f"old-{n}",
            )
        old = {"chapters": [{"id": "overture", "kind": "overture", "body": "sam.example, hello"}]}
        save_snapshot(db, user_id=uid, year=2025, status="tease", reel=old)
        kept = self.client.get("/api/year-in-review/2025").json()
        self.assertEqual(kept["reel"]["chapters"][0]["body"], "sam.example, hello")
        self.assertEqual(kept["member_name"], "You")

        with db.connect() as conn:
            conn.execute("UPDATE year_in_review_snapshots SET schema_version = ?", (REEL_SCHEMA_VERSION - 1,))
        again = self.client.get("/api/year-in-review/2025")
        self.assertEqual(again.json()["status"], "ready")
        self.assertNotIn("sam.example", again.text)

    def test_pre_december_availability_and_empty_past_year(self) -> None:
        """Current year reports not_open_yet before Dec 1; past empty year returns empty cleanly."""
        from datetime import datetime, timezone
        from projectionist.year_in_review.cards import year_availability

        before_dec = year_availability(2026, now=datetime(2026, 10, 15, tzinfo=timezone.utc))
        self.assertFalse(before_dec["available"])
        self.assertEqual(before_dec["opens_on"], "2026-12-01")

        on_dec = year_availability(2026, now=datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertTrue(on_dec["available"])

        past = year_availability(2025, now=datetime(2026, 2, 1, tzinfo=timezone.utc))
        self.assertTrue(past["available"])

        # API pre-Dec-1 notice for current year when no snapshot exists
        with patch(
            "projectionist.year_in_review.cards.year_availability",
            return_value={
                "available": False,
                "opens_on": "2026-12-01",
                "reason": "Opens December 1, 2026.",
            },
        ):
            resp = self.client.get("/api/year-in-review/2026")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["status"], "not_open_yet")
        self.assertFalse(data["available"])
        self.assertEqual(data["opens_on"], "2026-12-01")

        # Empty past year returns graceful empty status
        resp_empty = self.client.get("/api/year-in-review/2023")
        self.assertEqual(resp_empty.status_code, 200, resp_empty.text)
        empty_data = resp_empty.json()
        self.assertEqual(empty_data["status"], "empty")
        self.assertTrue(empty_data["available"])
        self.assertIsNone(empty_data["cards"])

    def test_guest_role_is_forbidden(self) -> None:
        """Guests cannot access household members' Year in Review."""
        from types import SimpleNamespace

        self._enable_multi_user()
        self._login_as(3001, "Owner")
        self.app_mod.app.dependency_overrides[self.app_mod.get_current_user_dep] = (
            lambda: SimpleNamespace(id="guest-1", display_name="Guest", role="guest")
        )
        try:
            resp = self.client.get("/api/year-in-review/2025")
        finally:
            self.app_mod.app.dependency_overrides.clear()
        self.assertEqual(resp.status_code, 403)


if __name__ == "__main__":
    unittest.main()
