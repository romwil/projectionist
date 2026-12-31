"""Tests for P3c taste, weekly rail, and engagement substrate."""

from __future__ import annotations

import asyncio
import importlib
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from projectionist.curator_ledger import picks
from projectionist.library.db import DEFAULT_LENS_ID, Database
from projectionist.models.schemas import MessageFeedbackRequest
from projectionist.scheduler.tasks import taste_refresh
from projectionist.taste import build_weekly_rail_for_user, deliver_member_weekly_rails, feed_for_you_weekly
from projectionist.engagement import engagement_summary, sync_review_challenges
from projectionist.config_store import Settings
from projectionist.web import chat_routes
from projectionist.web.auth import clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.admin_job_helpers import reset_admin_jobs, wait_admin_job


class TasteEngagementDbTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")
        self.user_id = "bootstrap-owner"

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_user_taste_override_merges_over_lens(self) -> None:
        self.db.set_lens_taste_weight(DEFAULT_LENS_ID, "noir", 0.7, explicit_lock=False)
        self.db.set_user_taste_weight(self.user_id, "noir", 0.95, explicit_lock=True)
        profile = self.db.get_effective_taste_profile(self.user_id, limit=10)
        noir = next(c for c in profile if c["cluster_tag"] == "noir")
        self.assertEqual(noir["weight"], 0.95)
        self.assertTrue(noir["explicit_lock"])
        self.assertEqual(noir["source"], "user")

    def test_weekly_rail_persists_items_with_why(self) -> None:
        self.db.upsert_library_item(
            {
                "rating_key": "rk-br",
                "media_type": "movie",
                "title": "Blade Runner",
                "year": 1982,
                "genres": ["Science Fiction", "Noir"],
                "keywords": ["cyberpunk"],
                "view_count": 0,
                "vote_average": 8.1,
            }
        )
        self.db.set_user_taste_weight(self.user_id, "noir", 0.9, explicit_lock=True)
        rail = build_weekly_rail_for_user(
            self.db,
            Settings(),
            user={"id": self.user_id, "display_name": "Will", "role": "owner"},
        )
        self.assertTrue(rail["items"])
        self.assertTrue(all(item.get("why") for item in rail["items"]))
        self.assertTrue(all(item.get("rating_key") for item in rail["items"]))
        self.assertTrue(all(item.get("id") is not None for item in rail["items"]))
        latest = self.db.get_latest_user_weekly_rail(self.user_id)
        assert latest is not None
        self.assertEqual(latest["id"], rail["id"])
        feed = feed_for_you_weekly(self.db, user_id=self.user_id)
        self.assertTrue(feed["items"])
        self.assertTrue(all(item.get("recommendation_reason") for item in feed["items"]))
        self.assertTrue(all(item.get("in_library") for item in feed["items"]))
        self.assertEqual(feed.get("rail_id"), rail["id"])

    def test_engagement_summary_seeds_challenges(self) -> None:
        summary = engagement_summary(self.db, user_id=self.user_id)
        self.assertIn("challenges", summary)
        self.assertTrue(any(c["slug"] == "rate-5-films" for c in summary["challenges"]))
        self.assertTrue(any(e["slug"] == "taste-weights" for e in summary["explainers"]))
        badges = self.db.list_engagement_badges()
        self.assertGreaterEqual(len(badges), 3)

    def test_no_badge_or_payload_rewards_chatting(self) -> None:
        """PRD-008: engagement rewards watching and rating, not chat days."""
        summary = engagement_summary(self.db, user_id=self.user_id)
        for key in ("streak", "streak_visible", "session_count_30d"):
            self.assertNotIn(key, summary)
        events = {(b.get("criteria") or {}).get("event") for b in self.db.list_engagement_badges()}
        self.assertNotIn("chat_streak", events)

    def test_badge_already_earned_for_chatting_stays_visible(self) -> None:
        now = 1.0
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO engagement_badges (
                    id, slug, name, description, criteria_json, youth_safe, created_at
                ) VALUES ('badge-chat-streak-3', 'chat-streak-3', 'Three-day chat streak',
                          'Earned before streaks were retired', '{"event":"chat_streak","min_count":3}', 1, ?)
                """,
                (now,),
            )
        self.assertTrue(self.db.award_badge(self.user_id, "badge-chat-streak-3"))
        summary = engagement_summary(self.db, user_id=self.user_id)
        self.assertIn("chat-streak-3", {b["slug"] for b in summary["badges"]})

    def test_review_challenge_progress(self) -> None:
        with self.db.connect() as conn:
            for i in range(5):
                conn.execute(
                    """
                    INSERT INTO user_title_reviews (
                        id, media_type, title, stars, created_at, updated_at, user_id
                    ) VALUES (?, 'movie', ?, 5, 1.0, 1.0, ?)
                    """,
                    (f"rev-{i}", f"Film {i}", self.user_id),
                )
        result = sync_review_challenges(self.db, self.user_id)
        self.assertEqual(result["review_count"], 5)
        progress = self.db.get_user_challenge_progress(self.user_id)
        rate5 = next(c for c in progress if c["slug"] == "rate-5-films")
        self.assertEqual(rate5["progress"], 5)
        self.assertIsNotNone(rate5["completed_at"])


class AnswerFeedbackTests(unittest.TestCase):
    """A thumbs-down is about the answer. It never teaches a dislike of what the answer was about."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")
        self.db.create_local_user(user_id="u1", display_name="u1", password_hash="x", role="member")
        self.db.ensure_chat_session("s1", DEFAULT_LENS_ID, user_id="u1")
        blocks = [{"type": "text", "content": "A bleak western noir."},
                  {"type": "title_cards", "items": [{"rating_key": "rk-1", "title": "Film", "media_type": "movie"}]}]
        for message in ("m1", "m2"):
            self.db.save_chat_message("s1", message, "assistant", blocks, lens_id=DEFAULT_LENS_ID)
            picks.record_shown(self.db, user_id="u1", session_id="s1", message_id=message, surface="chat",
                               blocks=blocks)

    def vote(self, feedback: str | None, reason: str | None = None) -> dict:
        body = MessageFeedbackRequest(session_id="s1", feedback=feedback, reason=reason)
        user = SimpleNamespace(id="u1", role="member")
        with patch.multiple(chat_routes, _db=lambda: self.db, _telemetry=MagicMock(),
                            _scoped_user_id=lambda _u: "u1", _include_orphan_threads=lambda _u: False):
            return chat_routes.submit_message_feedback("m1", body, user)

    def weights(self) -> dict[str, float]:
        return {c["cluster_tag"]: c["weight"] for c in self.db.get_effective_taste_profile("u1", limit=50)}

    def dismissed(self) -> list[str]:
        with self.db.connect() as conn:
            return [r["message_id"] for r in conn.execute(
                "SELECT message_id FROM curator_picks WHERE dismissed_at IS NOT NULL")]

    def refresh(self) -> None:
        asyncio.run(taste_refresh.run(self.db, Settings(), lambda: False))

    def test_thumbs_down_on_an_answer_leaves_taste_alone(self) -> None:
        self.refresh()
        before = self.weights()
        for reason in (None, "wrong_facts", "not_for_me", "missed_the_ask"):
            self.vote("not_helpful", reason)
            self.assertEqual(self.weights(), before)
            self.refresh()
            self.assertEqual(self.weights(), before)

    def test_thumbs_up_still_teaches_taste(self) -> None:
        self.vote("helpful")
        self.assertIn("noir", self.weights())

    def test_reason_not_for_me_marks_the_picks(self) -> None:
        self.assertEqual(self.vote("not_helpful", "wrong_facts")["feedback"]["reason"], "wrong_facts")
        self.assertEqual(self.dismissed(), [])
        self.vote("not_helpful", "not_for_me")
        self.assertEqual(self.dismissed(), ["m1"])

    def test_changing_or_taking_back_the_vote_unmarks_the_picks(self) -> None:
        self.vote("not_helpful", "not_for_me")
        self.assertIsNone(self.vote("helpful", "not_for_me")["feedback"]["reason"])
        self.assertEqual(self.dismissed(), [])
        self.vote("not_helpful", "not_for_me")
        self.vote(None)
        self.assertEqual(self.dismissed(), [])


class TasteEngagementApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-taste-session-secret-value"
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
        self.db = Database(Path(self._tmpdir.name) / "projectionist.db")

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        self._tmpdir.cleanup()

    def test_taste_get_and_patch(self) -> None:
        self.db.set_lens_taste_weight(DEFAULT_LENS_ID, "comedy", 0.6)
        resp = self.client.get("/api/taste")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("clusters", body)
        patch = self.client.patch(
            "/api/taste",
            json={"clusters": [{"cluster_tag": "comedy", "weight": 0.85, "explicit_lock": True}]},
        )
        self.assertEqual(patch.status_code, 200)
        comedy = next(c for c in patch.json()["clusters"] if c["cluster_tag"] == "comedy")
        self.assertAlmostEqual(comedy["weight"], 0.85)
        self.assertTrue(comedy["explicit_lock"])

    def test_taste_patch_defaults_unlocked_and_hides_rabbit_plot(self) -> None:
        self.db.set_lens_taste_weight(DEFAULT_LENS_ID, "comedy", 0.6)
        with self.db.connect() as conn:
            for junk in ("rabbit", "plot"):
                conn.execute(
                    """
                    INSERT INTO lens_taste_profile (lens_id, cluster_tag, weight, explicit_lock)
                    VALUES ('general', ?, 2.0, 1)
                    """,
                    (junk,),
                )
        hidden = self.client.get("/api/taste")
        self.assertEqual(hidden.status_code, 200)
        tags = {c["cluster_tag"] for c in hidden.json()["clusters"]}
        self.assertIn("comedy", tags)
        self.assertNotIn("rabbit", tags)
        self.assertNotIn("plot", tags)
        for cluster in hidden.json()["clusters"]:
            self.assertLessEqual(float(cluster["weight"]), 1.0)

        unlocked = self.client.patch(
            "/api/taste",
            json={"clusters": [{"cluster_tag": "comedy", "weight": 0.4}]},
        )
        self.assertEqual(unlocked.status_code, 200)
        comedy = next(c for c in unlocked.json()["clusters"] if c["cluster_tag"] == "comedy")
        self.assertFalse(comedy["explicit_lock"])
        self.assertEqual(comedy["source"], "user")

    def test_taste_quiz_writes_unlocked_user_override(self) -> None:
        resp = self.client.post("/api/taste/quiz", json={"likes": ["comedy", "rabbit"]})
        self.assertEqual(resp.status_code, 200)
        tags = {c["cluster_tag"]: c for c in resp.json()["clusters"]}
        self.assertIn("comedy", tags)
        self.assertNotIn("rabbit", tags)
        self.assertEqual(tags["comedy"]["source"], "user")
        self.assertFalse(tags["comedy"]["explicit_lock"])

    def test_engagement_summary_endpoint(self) -> None:
        resp = self.client.get("/api/engagement/summary")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertIn("badges", body)
        self.assertIn("challenges", body)
        self.assertIn("explainers", body)

    def test_chat_streak_endpoint_is_gone(self) -> None:
        self.assertEqual(self.client.get("/api/engagement/streak").status_code, 404)

    def test_for_you_feed_and_generate(self) -> None:
        self.db.upsert_library_item(
            {
                "rating_key": "rk-mx",
                "media_type": "movie",
                "title": "The Matrix",
                "year": 1999,
                "genres": ["Science Fiction", "Action"],
                "keywords": ["cyberpunk"],
                "view_count": 0,
                "vote_average": 8.5,
            }
        )
        self.db.set_user_taste_weight("bootstrap-owner", "science fiction", 0.9, explicit_lock=True)
        gen = self.client.post("/api/admin/weekly-rail/generate")
        self.assertEqual(gen.status_code, 200)
        wait_admin_job(self.client, "/api/admin/weekly-rail/status")
        # Explore For you is watched_bridge (inbox refusal rules), not the weekly rail cache.
        feed = self.client.get("/api/library/feeds/for-you")
        self.assertEqual(feed.status_code, 200)
        payload = feed.json()
        self.assertEqual(payload.get("feed"), "for-you")
        self.assertEqual(payload.get("mode"), "watched_bridge")
        self.assertIn("items", payload)

    def test_deliver_weekly_rails_helper(self) -> None:
        result = deliver_member_weekly_rails(self.db, Settings())
        self.assertIn("built", result)
        self.assertEqual(result["llm_cap"], 5)


if __name__ == "__main__":
    unittest.main()
