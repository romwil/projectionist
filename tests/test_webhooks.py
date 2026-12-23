"""Tests for Plex webhook ingest."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings, save_settings
from projectionist.library.db import Database
from projectionist.reviews.store import list_pending_prompts
from projectionist.web.webhooks import (
    completion_from_plex_metadata,
    handle_plex_webhook,
    media_type_from_plex_metadata,
    title_from_plex_metadata,
    webhook_secrets_match,
)


def _movie_stop_payload(
    *,
    view_offset: int = 5_400_000,
    duration: int = 6_000_000,
    plex_account_id: int | None = 4242,
) -> dict:
    payload = {
        "event": "media.stop",
        "user": True,
        "owner": True,
        "Metadata": {
            "librarySectionType": "movie",
            "ratingKey": "movie-plex-1",
            "type": "movie",
            "title": "Inception",
            "viewOffset": view_offset,
            "duration": duration,
        },
    }
    if plex_account_id is not None:
        payload["Account"] = {"id": plex_account_id, "title": "will"}
    return payload


def _episode_scrobble_payload(
    *,
    plex_account_id: int | None = 4242,
    view_offset: int | None = None,
    duration: int | None = None,
) -> dict:
    payload = {
        "event": "media.scrobble",
        "Metadata": {
            "librarySectionType": "show",
            "ratingKey": "episode-plex-9",
            "type": "episode",
            "grandparentTitle": "Severance",
            "parentIndex": 1,
            "index": 3,
            "title": "In Perpetuity",
        },
    }
    if view_offset is not None:
        payload["Metadata"]["viewOffset"] = view_offset
    if duration is not None:
        payload["Metadata"]["duration"] = duration
    if plex_account_id is not None:
        payload["Account"] = {"id": plex_account_id, "title": "will"}
    return payload


class PlexWebhookParserTests(unittest.TestCase):
    def test_completion_from_metadata(self) -> None:
        pct = completion_from_plex_metadata({"viewOffset": 5_400_000, "duration": 6_000_000})
        self.assertAlmostEqual(pct or 0, 90.0)

    def test_title_and_media_type_for_episode(self) -> None:
        metadata = _episode_scrobble_payload()["Metadata"]
        self.assertEqual(title_from_plex_metadata(metadata), "Severance — S01E03")
        self.assertEqual(media_type_from_plex_metadata(metadata), "show")


class PlexWebhookHandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "webhooks.db")
        self.user = self.db.upsert_plex_user(
            user_id="plex-4242",
            display_name="Will",
            email=None,
            plex_user_id="4242",
            role="owner",
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_stop_event_queues_near_complete_movie(self) -> None:
        result = handle_plex_webhook(self.db, _movie_stop_payload())
        self.assertTrue(result["handled"])
        self.assertTrue(result["queued"])
        prompts = list_pending_prompts(self.db, user_id=self.user["id"])
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0]["title"], "Inception")
        self.assertGreaterEqual(prompts[0]["completion_pct"], 85.0)

    def test_stop_event_ignores_unattributed_account(self) -> None:
        result = handle_plex_webhook(self.db, _movie_stop_payload(plex_account_id=None))
        self.assertTrue(result["handled"])
        self.assertFalse(result["queued"])
        self.assertEqual(result["reason"], "unattributed_account")
        self.assertEqual(list_pending_prompts(self.db, user_id=self.user["id"]), [])

    def test_stop_event_ignores_unknown_plex_account(self) -> None:
        result = handle_plex_webhook(self.db, _movie_stop_payload(plex_account_id=9999))
        self.assertTrue(result["handled"])
        self.assertFalse(result["queued"])
        self.assertEqual(result["reason"], "unattributed_account")

    def test_stop_event_ignores_low_completion(self) -> None:
        result = handle_plex_webhook(self.db, _movie_stop_payload(view_offset=1_000_000, duration=6_000_000))
        self.assertFalse(result["handled"])
        self.assertEqual(result["reason"], "below_threshold")
        self.assertEqual(list_pending_prompts(self.db, user_id=self.user["id"]), [])
        with self.db.connect() as conn:
            row = conn.execute(
                """
                SELECT source_event_kind, user_id, progress_ms, duration_ms, terminal
                FROM watch_events
                """
            ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["source_event_kind"], "session_stop")
        self.assertEqual(row["user_id"], self.user["id"])
        self.assertEqual(row["progress_ms"], 1_000_000)
        self.assertEqual(row["duration_ms"], 6_000_000)
        self.assertEqual(row["terminal"], 1)

    def test_pause_event_is_persisted_without_queueing_prompt(self) -> None:
        payload = _movie_stop_payload(view_offset=600_000, duration=6_000_000)
        payload["event"] = "media.pause"
        payload["Server"] = {"uuid": "plex-server-1", "title": "Private server name"}
        payload["Player"] = {
            "uuid": "client-uuid-1",
            "title": "Living Room",
            "publicAddress": "203.0.113.1",
        }
        payload["Session"] = {"id": "session-1", "bandwidth": 42_000}

        result = handle_plex_webhook(self.db, payload)

        self.assertFalse(result["handled"])
        self.assertTrue(result["tracker_ingested"])
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM watch_events").fetchone()
        self.assertEqual(row["source_event_kind"], "session_pause")
        self.assertEqual(row["server_machine_id"], "plex-server-1")
        self.assertEqual(row["client_key"], "client-uuid-1")
        self.assertEqual(row["session_key"], "session-1")
        self.assertEqual(row["terminal"], 0)
        stored = " ".join(str(value) for value in row)
        self.assertNotIn("Living Room", stored)
        self.assertNotIn("203.0.113.1", stored)
        self.assertNotIn("Private server name", stored)

    def test_scrobble_event_does_not_fake_completion_without_view_offset(self) -> None:
        result = handle_plex_webhook(self.db, _episode_scrobble_payload())
        self.assertFalse(result["handled"])
        self.assertEqual(result["reason"], "below_threshold")
        self.assertIsNone(result["completion_pct"])
        self.assertTrue(result["tracker_ingested"])
        self.assertEqual(list_pending_prompts(self.db, user_id=self.user["id"]), [])
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT source_event_kind, progress_ms FROM watch_events"
            ).fetchone()
        self.assertEqual(row["source_event_kind"], "plex_scrobble")
        self.assertIsNone(row["progress_ms"])

    def test_scrobble_event_queues_when_progress_crosses_85(self) -> None:
        result = handle_plex_webhook(
            self.db,
            _episode_scrobble_payload(view_offset=5_400_000, duration=6_000_000),
        )
        self.assertTrue(result["handled"])
        self.assertTrue(result["queued"])
        prompts = list_pending_prompts(self.db, user_id=self.user["id"])
        self.assertEqual(prompts[0]["title"], "Severance — S01E03")
        self.assertGreaterEqual(prompts[0]["completion_pct"], 85.0)

    def test_scrobble_event_ingests_below_85_without_queueing(self) -> None:
        result = handle_plex_webhook(
            self.db,
            _episode_scrobble_payload(view_offset=1_000_000, duration=6_000_000),
        )
        self.assertFalse(result["handled"])
        self.assertEqual(result["reason"], "below_threshold")
        self.assertTrue(result["tracker_ingested"])
        self.assertEqual(list_pending_prompts(self.db, user_id=self.user["id"]), [])

    def test_unknown_account_stays_unmapped_and_never_queues(self) -> None:
        result = handle_plex_webhook(
            self.db,
            _movie_stop_payload(plex_account_id=9999),
        )
        self.assertTrue(result["handled"])
        self.assertFalse(result["queued"])
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT source_user_key, user_id FROM watch_events"
            ).fetchone()
        self.assertEqual(row["source_user_key"], "9999")
        self.assertIsNone(row["user_id"])


class PlexWebhookApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        self._secret = "test-webhook-secret"
        save_settings(Path(self._tmpdir.name), Settings(webhook_secret=self._secret))
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        self._headers = {"X-Projectionist-Webhook-Secret": self._secret}
        self.db = jobs.get_job_manager().db
        self.db.upsert_plex_user(
            user_id="plex-4242",
            display_name="Will",
            email=None,
            plex_user_id="4242",
            role="owner",
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        self._tmpdir.cleanup()

    def test_post_multipart_payload_queues_prompt(self) -> None:
        payload = json.dumps(_movie_stop_payload())
        response = self.client.post(
            "/api/webhooks/plex",
            files={"payload": (None, payload, "application/json")},
            headers=self._headers,
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["handled"])
        self.assertTrue(body["queued"])

    def test_post_json_payload_queues_prompt(self) -> None:
        response = self.client.post(
            "/api/webhooks/plex",
            json=_movie_stop_payload(),
            headers=self._headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["queued"])

    def test_webhook_rejects_empty_secret_config(self) -> None:
        save_settings(Path(os.environ["DATA_DIR"]), Settings(webhook_secret=""))
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        client = TestClient(app_mod.app)
        response = client.post("/api/webhooks/plex", json=_movie_stop_payload())
        self.assertEqual(response.status_code, 401)
        body = str(response.json().get("detail") or "")
        self.assertNotIn("PROJECTIONIST_", body)
        self.assertNotIn("PROJECTIONIST_", body)
        self.assertNotIn("webhook_secret", body.lower())

    def test_webhook_rejects_missing_secret_when_configured(self) -> None:
        save_settings(
            Path(os.environ["DATA_DIR"]),
            Settings(webhook_secret="super-secret"),
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        client = TestClient(app_mod.app)
        response = client.post("/api/webhooks/plex", json=_movie_stop_payload())
        self.assertEqual(response.status_code, 401)

    def test_webhook_accepts_matching_secret_header(self) -> None:
        save_settings(
            Path(os.environ["DATA_DIR"]),
            Settings(webhook_secret="super-secret"),
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        client = TestClient(app_mod.app)
        jobs.get_job_manager().db.upsert_plex_user(
            user_id="plex-4242",
            display_name="Will",
            email=None,
            plex_user_id="4242",
            role="owner",
        )
        response = client.post(
            "/api/webhooks/plex",
            json=_movie_stop_payload(),
            headers={"X-Projectionist-Webhook-Secret": "super-secret"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["queued"])

    def test_webhook_rejects_mismatched_secret_lengths_as_401(self) -> None:
        save_settings(
            Path(os.environ["DATA_DIR"]),
            Settings(webhook_secret="super-secret"),
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        client = TestClient(app_mod.app)
        response = client.post(
            "/api/webhooks/plex",
            json=_movie_stop_payload(),
            headers={"X-Projectionist-Webhook-Secret": "x"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json().get("detail"), "Unauthorized")


class WebhookSecretCompareTests(unittest.TestCase):
    def test_empty_sides_do_not_match(self) -> None:
        self.assertFalse(webhook_secrets_match("", "secret"))
        self.assertFalse(webhook_secrets_match("secret", ""))
        self.assertFalse(webhook_secrets_match("", ""))

    def test_length_mismatch_is_false_not_error(self) -> None:
        self.assertFalse(webhook_secrets_match("short", "much-longer-secret"))
        self.assertTrue(webhook_secrets_match("same-secret", "same-secret"))


def _library_new_episode_payload(
    *,
    rating_key: str | None = "sample-ep-101",
    grandparent_rating_key: str = "sample-show-1",
    media_type: str = "episode",
) -> dict:
    metadata: dict = {
        "librarySectionType": "show" if media_type == "episode" else media_type,
        "librarySectionID": "2",
        "type": media_type,
        "title": "Sample Episode",
        "grandparentTitle": "Sample Show",
        "grandparentRatingKey": grandparent_rating_key,
        "parentRatingKey": "sample-season-1",
        "addedAt": 1_700_000_500,
    }
    if rating_key is not None:
        metadata["ratingKey"] = rating_key
    return {
        "event": "library.new",
        "user": False,
        "owner": True,
        "Metadata": metadata,
    }


class PlexLibraryNewWebhookTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmpdir.name) / "webhooks_arrivals.db")
        self.settings = Settings(
            plex_url="http://plex.example.test:32400",
            plex_token="test-token",
        )

    def tearDown(self) -> None:
        self._tmpdir.cleanup()

    def test_library_new_episode_calls_process_arrivals_once(self) -> None:
        with patch(
            "projectionist.web.webhooks.process_arrivals",
            return_value={"processed": 1, "upserted": 1, "deduped": 0, "errors": 0},
        ) as mock_pipeline:
            result = handle_plex_webhook(
                self.db,
                _library_new_episode_payload(),
                settings=self.settings,
            )

        self.assertTrue(result["handled"])
        self.assertEqual(result["event"], "library.new")
        self.assertEqual(result["rating_key"], "sample-ep-101")
        self.assertEqual(result["media_type"], "episode")
        self.assertEqual(result["upserted"], 1)
        mock_pipeline.assert_called_once()
        _db_arg, settings_arg, events_arg = mock_pipeline.call_args.args
        self.assertIs(settings_arg, self.settings)
        self.assertEqual(len(events_arg), 1)
        event = events_arg[0]
        self.assertEqual(event.source, "plex-webhook")
        self.assertEqual(event.platform, "plex")
        self.assertEqual(event.kind, "added")
        self.assertEqual(event.media_type, "episode")
        self.assertEqual(event.item_key, "sample-ep-101")
        self.assertEqual(event.ids.get("show_rating_key"), "sample-show-1")

    def test_library_new_missing_rating_key_is_ignored(self) -> None:
        with patch("projectionist.web.webhooks.process_arrivals") as mock_pipeline:
            result = handle_plex_webhook(
                self.db,
                _library_new_episode_payload(rating_key=None),
                settings=self.settings,
            )

        self.assertFalse(result["handled"])
        self.assertEqual(result["reason"], "missing_rating_key")
        mock_pipeline.assert_not_called()

    def test_library_new_unknown_rating_key_is_ignored_with_reason(self) -> None:
        with patch(
            "projectionist.web.webhooks.process_arrivals",
            return_value={"processed": 0, "upserted": 0, "deduped": 0, "errors": 1},
        ) as mock_pipeline:
            result = handle_plex_webhook(
                self.db,
                _library_new_episode_payload(rating_key="sample-missing-999"),
                settings=self.settings,
            )

        self.assertFalse(result["handled"])
        self.assertEqual(result["reason"], "unknown_rating_key")
        self.assertEqual(result["rating_key"], "sample-missing-999")
        mock_pipeline.assert_called_once()

    def test_library_new_unsupported_media_type_is_ignored(self) -> None:
        with patch("projectionist.web.webhooks.process_arrivals") as mock_pipeline:
            result = handle_plex_webhook(
                self.db,
                _library_new_episode_payload(media_type="track"),
                settings=self.settings,
            )

        self.assertFalse(result["handled"])
        self.assertEqual(result["reason"], "unsupported_media_type")
        self.assertEqual(result["type"], "track")
        mock_pipeline.assert_not_called()

    def test_media_scrobble_does_not_invoke_arrival_pipeline(self) -> None:
        self.db.upsert_plex_user(
            user_id="plex-4242",
            display_name="Member A",
            email=None,
            plex_user_id="4242",
            role="owner",
        )
        with patch("projectionist.web.webhooks.process_arrivals") as mock_pipeline:
            result = handle_plex_webhook(
                self.db,
                _episode_scrobble_payload(view_offset=5_400_000, duration=6_000_000),
                settings=self.settings,
            )

        self.assertTrue(result["handled"])
        self.assertTrue(result["queued"])
        mock_pipeline.assert_not_called()


class PlexLibraryNewWebhookApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        self._secret = "test-webhook-secret"
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                webhook_secret=self._secret,
                plex_url="http://plex.example.test:32400",
                plex_token="test-token",
            ),
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        self._headers = {"X-Projectionist-Webhook-Secret": self._secret}

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        self._tmpdir.cleanup()

    def test_post_library_new_multipart_feeds_arrivals_pipeline(self) -> None:
        payload = json.dumps(_library_new_episode_payload())
        with patch(
            "projectionist.web.webhooks.process_arrivals",
            return_value={"processed": 1, "upserted": 1, "deduped": 0, "errors": 0},
        ) as mock_pipeline:
            response = self.client.post(
                "/api/webhooks/plex",
                files={"payload": (None, payload, "application/json")},
                headers=self._headers,
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["handled"])
        self.assertEqual(body["event"], "library.new")
        self.assertEqual(body["upserted"], 1)
        mock_pipeline.assert_called_once()

    def test_post_library_new_rejects_bad_secret(self) -> None:
        with patch("projectionist.web.webhooks.process_arrivals") as mock_pipeline:
            response = self.client.post(
                "/api/webhooks/plex",
                json=_library_new_episode_payload(),
                headers={"X-Projectionist-Webhook-Secret": "wrong-secret"},
            )

        self.assertEqual(response.status_code, 401)
        mock_pipeline.assert_not_called()


if __name__ == "__main__":
    unittest.main()
