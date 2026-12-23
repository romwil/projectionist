"""Focused API tests for Live Channels Phase 2 owner endpoints."""

from __future__ import annotations

import importlib
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


class LiveChannelsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        import projectionist.web.jobs as jobs

        jobs._manager = None
        from projectionist.live_channels.continuity_progress import (
            reset_progress_for_tests as reset_continuity_progress,
        )
        from projectionist.live_channels.job import reset_live_job_for_tests
        from projectionist.live_channels.lifecycle_progress import reset_progress_for_tests
        from projectionist.live_channels.publish_progress import (
            reset_progress_for_tests as reset_publish_progress,
        )

        reset_progress_for_tests()
        reset_continuity_progress()
        reset_publish_progress()
        reset_live_job_for_tests()
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs
        from projectionist.live_channels.continuity_progress import (
            reset_progress_for_tests as reset_continuity_progress,
        )
        from projectionist.live_channels.job import reset_live_job_for_tests
        from projectionist.live_channels.lifecycle_progress import reset_progress_for_tests
        from projectionist.live_channels.publish_progress import (
            reset_progress_for_tests as reset_publish_progress,
        )

        jobs._manager = None
        reset_progress_for_tests()
        reset_continuity_progress()
        reset_publish_progress()
        reset_live_job_for_tests()
        for key in ("PROJECTIONIST_SKIP_DOTENV", "PROJECTIONIST_SKIP_DOTENV", "LLM_PROVIDER"):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _enable(self, **tunarr_extra) -> None:
        tunarr = {
            "url": "http://tunarr.test:8000",
            "docker_orchestration": False,
            "image_tag": "chrisbenincasa/tunarr:1.3.9",
            **tunarr_extra,
        }
        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"live_channels_enabled": True},
                "tunarr": tunarr,
                "plex_url": "http://plex.test",
                "plex_token": "plex-token",
                "plex_movie_section": "1",
                "plex_tv_section": "2",
            },
        )
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_captions_follow_the_programme_on_air_not_a_saved_on_now_list(self) -> None:
        def row(key: str) -> dict:
            now = {"title": key, "plex_rating_key": key, "start": time.time() - 60, "stop": time.time() + 600}
            return {"ready": True, "channels": [{"id": "ch-1", "now": now, "next": None}]}

        def payload(settings, *, channel_id, now_program, db=None):
            return {"plex_rating_key": now_program["plex_rating_key"]}

        with patch("projectionist.live_channels.guide.build_on_now_snapshot", return_value=row("on-air")), patch(
            "projectionist.live_channels.guide_cache.get_on_now_snapshot", return_value=row("ended")
        ), patch("projectionist.library.subtitles.live_subtitles_payload", side_effect=payload), patch(
            "projectionist.web.live_channels_routes._refuse_hidden_channel"
        ), patch("projectionist.web.live_channels_routes._settings") as loaded:
            loaded.return_value.features.live_channels_enabled = True
            body = self.client.get("/api/live-channels/channels/ch-1/subtitles").json()
        self.assertEqual(body["plex_rating_key"], "on-air")

    @unittest.skip("Tunarr HTTP removed")
    def test_setup_test_tunarr_records_certification(self) -> None:
        with patch(
            "projectionist.connectors.tunarr.TunarrClient.check",
            return_value={"ok": True, "tunarr_version": "1.3.1"},
        ), patch(
            "projectionist.connectors.tunarr.TunarrClient.list_channels",
            return_value=[],
        ):
            resp = self.client.post(
                "/api/setup/test/tunarr",
                json={"tunarr_url": "http://tunarr.test:8000"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()["ok"])
        certs = self.client.get("/api/setup/certifications").json()
        self.assertTrue(certs["services"]["tunarr"]["certified"])

    @unittest.skip("Tunarr HTTP removed")
    def test_preflight_and_status(self) -> None:
        self._enable(plex_pass_confirmed=True)
        with patch(
            "projectionist.connectors.plex.PlexClient.server_identity",
            return_value=("mid", "Plex"),
        ), patch(
            "projectionist.live_channels.status.tunarr_reachable",
            return_value={"reachable": True, "tunarr_version": "1.3.2"},
        ), patch(
            "projectionist.live_channels.status.TunarrClient.list_channels",
            return_value=[{"id": "1", "name": "Chaos", "number": 100}],
        ):
            pre = self.client.post(
                "/api/admin/live-channels/preflight",
                json={"plex_pass_confirmed": True},
            )
            status = self.client.get("/api/admin/live-channels/status")
        self.assertEqual(pre.status_code, 200, pre.text)
        self.assertTrue(pre.json()["ready"])
        self.assertEqual(status.status_code, 200)
        body = status.json()
        self.assertEqual(body["channel_count"], 1)
        self.assertIn("broadcast", body)

    def test_tunarr_logs_endpoint(self) -> None:
        self._enable()
        with patch(
            "projectionist.live_channels.logs.fetch_tunarr_logs",
            return_value={
                "ok": True,
                "source": "tunarr_api",
                "lines": 200,
                "text": "log-line",
                "message": "Recent Tunarr API logs.",
            },
        ):
            resp = self.client.get("/api/admin/live-channels/tunarr-logs?lines=50")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["text"], "log-line")
        self.assertEqual(body["source"], "tunarr_api")

    @unittest.skip("Tunarr HTTP removed")
    def test_guide_tune_and_stream_proxy(self) -> None:
        self._enable()
        features = self.client.get("/api/features")
        self.assertEqual(features.status_code, 200)
        self.assertTrue(features.json()["features"]["live_channels_ready"])

        guide_payload = {
            "enabled": True,
            "ready": True,
            "channels": [
                {
                    "id": "ch-1",
                    "name": "Chaos",
                    "number": 100,
                    "now": {"title": "Heat", "content_rating": "R"},
                    "next": None,
                    "programs": [{"title": "Heat", "start": 1, "stop": 2}],
                }
            ],
            "count": 1,
            "hours": 6.0,
            "plex_hint": "Watch in Projectionist",
            "watch_hint": "Watch in Projectionist",
        }
        with patch(
            "projectionist.live_channels.guide.build_guide_snapshot",
            return_value=guide_payload,
        ):
            from projectionist.live_channels.guide_cache import GUIDE_CACHE

            # Cold start returns a warming skeleton; the built guide paints on the next read.
            warming = self.client.get("/api/live-channels/guide?hours=6")
            self.assertEqual(warming.status_code, 200, warming.text)
            self.assertTrue(GUIDE_CACHE.wait_idle(3))
            guide = self.client.get("/api/live-channels/guide?hours=6")
        self.assertEqual(guide.status_code, 200, guide.text)
        self.assertEqual(guide.json()["channels"][0]["id"], "ch-1")

        with patch(
            "projectionist.live_channels.publish.tunarr_client_from_settings",
            return_value=MagicMock(),
        ), patch(
            "projectionist.live_channels.publish.prepare_channels_for_playback",
            return_value={"ok": True, "count_warmed_ok": 1},
        ), patch(
            "projectionist.live_channels.publish.resolve_channel_icon_url",
            return_value="",
        ):
            tune = self.client.post(
                "/api/live-channels/tune",
                json={"channel_id": "ch-1"},
            )
        self.assertEqual(tune.status_code, 200, tune.text)
        self.assertIn("/api/live-channels/stream/ch-1/", tune.json()["stream_url"])

        with patch(
            "projectionist.live_channels.stream_proxy.proxy_channel_stream",
            return_value={
                "body": b"#EXTM3U\n",
                "media_type": "application/vnd.apple.mpegurl",
                "status": 200,
                "path": "index.m3u8",
            },
        ):
            stream = self.client.get("/api/live-channels/stream/ch-1/index.m3u8")
        self.assertEqual(stream.status_code, 200, stream.text)
        self.assertIn("mpegurl", stream.headers.get("content-type", ""))

    @unittest.skip("Tunarr HTTP removed")
    def test_guide_get_returns_while_tunarr_hangs(self) -> None:
        self._enable()

        def hang(*_a, **_k):
            time.sleep(2.0)
            return {
                "enabled": True,
                "ready": True,
                "channels": [{"id": "slow", "name": "Slow", "programs": []}],
                "count": 1,
            }

        with patch(
            "projectionist.live_channels.guide.build_guide_snapshot",
            side_effect=hang,
        ):
            from projectionist.live_channels.guide_cache import GUIDE_CACHE

            started = time.perf_counter()
            resp = self.client.get("/api/live-channels/guide?hours=6")
            took = time.perf_counter() - started
            GUIDE_CACHE.wait_idle(4)
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertLess(took, 0.4)
        body = resp.json()
        self.assertTrue(body.get("warming"))
        self.assertFalse(body.get("ready"))

    def test_publish_requires_confirm(self) -> None:
        self._enable()
        resp = self.client.post(
            "/api/admin/live-channels/starters/publish",
            json={"recipes": [], "confirm": False},
        )
        self.assertEqual(resp.status_code, 400)

    @unittest.skip("Tunarr HTTP removed")
    def test_publish_starters(self) -> None:
        self._enable()
        client = MagicMock()
        client.list_media_sources.return_value = []
        client.create_media_source.return_value = {"id": "ms-1", "type": "plex"}
        client.list_media_source_libraries.return_value = [
            {
                "id": "lib-m",
                "name": "Movies",
                "mediaType": "movies",
                "externalKey": "1",
                "enabled": False,
            }
        ]
        client.set_library_enabled.return_value = {"enabled": True}
        client.scan_library.return_value = {}
        client.list_library_programs.return_value = []
        client.list_channels.return_value = []
        client.default_transcode_config_id.return_value = "tc-default"
        client.create_channel.side_effect = lambda body: {
            "id": "ch-new",
            "name": body["channel"]["name"],
            "number": body["channel"]["number"],
        }
        client.set_channel_programming.return_value = {"programs": []}

        with patch(
            "projectionist.live_channels.publish.TunarrClient",
            return_value=client,
        ):
            resp = self.client.post(
                "/api/admin/live-channels/starters/publish",
                json={
                    "confirm": True,
                    "wire_plex": True,
                    "recipes": [
                        {
                            "name": "Chaos",
                            "number": 100,
                            "source": "chaos",
                            "programming_mode": "chaos",
                        }
                    ],
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["count_published"], 1)
        self.assertTrue(body["media_source"]["ok"])
        create_body = client.create_media_source.call_args.args[0]
        self.assertEqual(create_body["type"], "plex")
        self.assertIn("userId", create_body)
        self.assertIn("username", create_body)
        self.assertEqual(create_body["pathReplacements"], [])

    @unittest.skip("Tunarr HTTP removed")
    def test_lifecycle_noop_without_orchestration(self) -> None:
        self._enable(docker_orchestration=False)
        resp = self.client.post(
            "/api/admin/live-channels/lifecycle",
            json={"action": "ensure_running"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"], "unavailable")

    @unittest.skip("Tunarr HTTP removed")
    def test_lifecycle_status_ready_via_http(self) -> None:
        self._enable(docker_orchestration=True, url="http://tunarr.test:18765")
        with patch(
            "projectionist.live_channels.docker.docker_socket_available",
            return_value=True,
        ), patch(
            "projectionist.live_channels.lifecycle_progress.probe_tunarr_http_ready",
            return_value=True,
        ), patch(
            "projectionist.live_channels.lifecycle_progress.probe_ready_from_docker",
            return_value={
                "container_running": True,
                "container_id": "abc123def456",
                "logs_ready": False,
                "log_snippet": "",
            },
        ):
            # fresh=1: assert synchronous probe semantics (SWR paints warming otherwise).
            resp = self.client.get("/api/admin/live-channels/lifecycle-status?fresh=1")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ready"])
        self.assertEqual(body["phase"], "ready")
        self.assertEqual(body["percent"], 100)
        self.assertTrue(body["http_ready"])
        self.assertEqual(body["container_id"], "abc123def456")

    @unittest.skip("Tunarr HTTP removed")
    def test_lifecycle_status_logs_alone_still_starting(self) -> None:
        self._enable(docker_orchestration=True, url="http://tunarr.test:18765")
        with patch(
            "projectionist.live_channels.docker.docker_socket_available",
            return_value=True,
        ), patch(
            "projectionist.live_channels.lifecycle_progress.probe_tunarr_http_ready",
            return_value=False,
        ), patch(
            "projectionist.live_channels.lifecycle_progress.probe_ready_from_docker",
            return_value={
                "container_running": True,
                "container_id": "deadbeef0001",
                "logs_ready": True,
                "log_snippet": "Tunarr is ready!",
                "transient_noise": False,
            },
        ):
            resp = self.client.get("/api/admin/live-channels/lifecycle-status?fresh=1")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertFalse(body["ready"])
        self.assertTrue(body["logs_ready"])
        self.assertTrue(body["still_starting"])
        self.assertEqual(body["phase"], "waiting_ready")

    def test_continuity_repair_accepts_async_job(self) -> None:
        self._enable()
        started = threading.Event()

        def fake_execute(*_args, **_kwargs):
            from projectionist.live_channels.continuity_progress import progress_store

            started.wait(timeout=2)
            progress_store().set_phase("attaching", "Attaching continuity")
            return {
                "ok": True,
                "message": "Attached continuity to 4 station(s).",
                "filler": {"filler_list_id": "fl-1", "ready": True},
                "repair": {"ok": True, "count_attached": 4},
                "docker": {"skipped": True},
                "ready": {"skipped": True},
                "libraries": {"skipped": True},
            }

        with patch(
            "projectionist.live_channels.continuity_progress.execute_continuity_repair",
            side_effect=fake_execute,
        ):
            resp = self.client.post(
                "/api/admin/live-channels/continuity/repair",
                json={"confirm": True, "rescan": True, "repair": True},
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            body = resp.json()
            self.assertTrue(body["accepted"])
            self.assertTrue(body["async"])
            self.assertTrue(body["busy"])
            status = self.client.get("/api/admin/live-channels/continuity/status")
            self.assertEqual(status.status_code, 200)
            self.assertTrue(status.json()["busy"])
            started.set()
            deadline = time.time() + 3
            final = status.json()
            while time.time() < deadline:
                final = self.client.get(
                    "/api/admin/live-channels/continuity/status"
                ).json()
                if final.get("phase") in {"done", "error"}:
                    break
                time.sleep(0.05)
            self.assertEqual(final.get("phase"), "done", final)
            self.assertFalse(final.get("busy"))

    def test_continuity_repair_sync_path(self) -> None:
        self._enable()
        with patch(
            "projectionist.live_channels.continuity_progress.execute_continuity_repair",
            return_value={
                "ok": True,
                "message": "Repair finished.",
                "filler": {"filler_list_id": "fl-1", "ready": True, "ok": True},
                "repair": {"ok": True},
                "docker": {"skipped": True},
                "ready": {"skipped": True},
                "libraries": {"skipped": True},
            },
        ):
            resp = self.client.post(
                "/api/admin/live-channels/continuity/repair",
                json={
                    "confirm": True,
                    "rescan": False,
                    "repair": True,
                    "refill_lineups": False,
                    "sync": True,
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["async"])
        self.assertIn("Repair finished", body["message"])

    def test_continuity_repair_sync_unexpected_exception_clears_busy(self) -> None:
        """Sync path must clear busy on unexpected errors (not only ContinuityRepairError)."""
        self._enable()
        with patch(
            "projectionist.live_channels.continuity_progress.execute_continuity_repair",
            side_effect=RuntimeError("boom unexpected"),
        ):
            resp = self.client.post(
                "/api/admin/live-channels/continuity/repair",
                json={
                    "confirm": True,
                    "rescan": False,
                    "repair": True,
                    "refill_lineups": False,
                    "sync": True,
                },
            )
        self.assertEqual(resp.status_code, 500, resp.text)
        status = self.client.get("/api/admin/live-channels/continuity/status").json()
        self.assertEqual(status.get("phase"), "error", status)
        self.assertFalse(status.get("busy"), status)
        # A later repair must not stick on 409 "already running".
        with patch(
            "projectionist.live_channels.continuity_progress.execute_continuity_repair",
            return_value={
                "ok": True,
                "message": "Repair finished.",
                "filler": {},
                "repair": {"ok": True},
                "docker": {"skipped": True},
                "ready": {"skipped": True},
                "libraries": {"skipped": True},
            },
        ):
            retry = self.client.post(
                "/api/admin/live-channels/continuity/repair",
                json={
                    "confirm": True,
                    "rescan": False,
                    "repair": True,
                    "refill_lineups": False,
                    "sync": True,
                },
            )
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertTrue(retry.json().get("ok"))

    @unittest.skip("Tunarr HTTP removed")
    def test_plex_attach(self) -> None:
        self._enable()
        with patch(
            "projectionist.live_channels.plex_attach.probe_tuner_discovery",
            return_value={"ok": True, "message": "ok"},
        ), patch(
            "projectionist.live_channels.plex_attach.probe_existing_plex_livetv",
            return_value={
                "status": "detected",
                "ok": True,
                "device_count": 1,
                "message": "Existing Live TV setup detected — Tunarr will be added as another tuner.",
            },
        ):
            resp = self.client.get("/api/admin/live-channels/plex-attach")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertIn("api/xmltv.xml", body["guide_url"])
        self.assertTrue(body["steps"])
        self.assertEqual(body["coexistence"]["mode"], "additional_tuner")
        self.assertEqual(body["existing_livetv"]["status"], "detected")
        self.assertIn("another tuner", body["existing_livetv"]["message"].lower())


    def test_plex_attach_guide(self) -> None:
        self._enable(public_url="http://192.168.1.202:18765")
        with patch(
            "projectionist.live_channels.plex_attach.attach_tunarr_xmltv_to_plex",
            return_value={
                "ok": True,
                "dvr_key": "12",
                "mapped": 3,
                "expected": 3,
                "message": "Mapped 3/3 Tunarr channel(s) on Plex DVR 12.",
                "steps": ["reused_xmltv_dvr"],
            },
        ):
            resp = self.client.post("/api/admin/live-channels/plex-attach-guide")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["dvr_key"], "12")

    def test_plex_attach_guide_fails_on_short_map(self) -> None:
        self._enable(public_url="http://192.168.1.202:18765")
        with patch(
            "projectionist.live_channels.plex_attach.attach_tunarr_xmltv_to_plex",
            return_value={
                "ok": False,
                "dvr_key": "12",
                "mapped": 4,
                "expected": 6,
                "error": "Plex still maps only 4/6 Tunarr channels after attach.",
                "message": "Plex still maps only 4/6 Tunarr channels after attach.",
                "steps": ["mapped_4_channels"],
            },
        ):
            resp = self.client.post("/api/admin/live-channels/plex-attach-guide")
        self.assertEqual(resp.status_code, 400, resp.text)
        self.assertIn("4/6", resp.json()["detail"])

    def test_plex_repair(self) -> None:
        self._enable(public_url="http://192.168.1.202:18765")
        with patch(
            "projectionist.live_channels.plex_attach.repair_plex_tunarr_livetv",
            return_value={
                "ok": True,
                "dvr_key": "12",
                "mapped": 6,
                "expected": 6,
                "message": "Mapped 6/6 Tunarr channel(s) on Plex DVR 12.",
                "steps": ["force_recreate", "mapped_6_channels"],
            },
        ):
            resp = self.client.post("/api/admin/live-channels/plex-repair")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["mapped"], 6)
        self.assertEqual(body["expected"], 6)

    def test_plex_refresh_conflicts_when_job_busy(self) -> None:
        from projectionist.live_channels.job import KIND_PLEX_REFRESH, owned_store

        self._enable(public_url="http://192.168.1.202:18765")
        store = owned_store()
        self.assertTrue(store.begin(KIND_PLEX_REFRESH))
        resp = self.client.post("/api/admin/live-channels/plex-attach-guide")
        self.assertEqual(resp.status_code, 409, resp.text)
        self.assertIn("Another Live job", resp.json()["detail"])

    def test_plex_attach_guide_clears_busy_when_attach_raises(self) -> None:
        from projectionist.live_channels.job import KIND_PLEX_REFRESH, begin_owned_job, owned_store

        self._enable(public_url="http://192.168.1.202:18765")
        with patch(
            "projectionist.live_channels.plex_attach.attach_tunarr_xmltv_to_plex",
            side_effect=RuntimeError("plex dvr exploded"),
        ):
            resp = self.client.post("/api/admin/live-channels/plex-attach-guide")
        self.assertEqual(resp.status_code, 502, resp.text)
        snap = owned_store().snapshot()
        self.assertFalse(snap.get("busy"))
        self.assertEqual(snap.get("phase"), "error")
        self.assertIn("plex dvr exploded", str(snap.get("error") or snap.get("message") or ""))
        self.assertTrue(begin_owned_job(KIND_PLEX_REFRESH))

    def test_plex_repair_clears_busy_when_repair_raises(self) -> None:
        from projectionist.live_channels.job import KIND_PLEX_REBUILD, begin_owned_job, owned_store

        self._enable(public_url="http://192.168.1.202:18765")
        with patch(
            "projectionist.live_channels.plex_attach.repair_plex_tunarr_livetv",
            side_effect=RuntimeError("tuner rebuild exploded"),
        ):
            resp = self.client.post("/api/admin/live-channels/plex-repair")
        self.assertEqual(resp.status_code, 502, resp.text)
        snap = owned_store().snapshot()
        self.assertFalse(snap.get("busy"))
        self.assertEqual(snap.get("phase"), "error")
        self.assertIn("tuner rebuild exploded", str(snap.get("error") or snap.get("message") or ""))
        self.assertTrue(begin_owned_job(KIND_PLEX_REBUILD))

    def test_status_includes_idle_job(self) -> None:
        self._enable()
        resp = self.client.get("/api/admin/live-channels/status")
        self.assertEqual(resp.status_code, 200, resp.text)
        job = resp.json().get("job") or {}
        self.assertIn("phase", job)
        self.assertFalse(job.get("busy"))

    @unittest.skip("Tunarr HTTP removed")
    def test_plex_attach_uses_public_url_not_docker_internal(self) -> None:
        self._enable(
            url="http://host.docker.internal:8000",
            public_url="http://192.168.1.202:8000",
        )
        with patch(
            "projectionist.live_channels.plex_attach.probe_tuner_discovery",
            return_value={"ok": True, "message": "ok"},
        ), patch(
            "projectionist.live_channels.plex_attach.probe_existing_plex_livetv",
            return_value={
                "status": "none",
                "ok": True,
                "device_count": 0,
                "message": "No existing tuners.",
            },
        ):
            resp = self.client.get("/api/admin/live-channels/plex-attach")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["tuner_url"], "http://192.168.1.202:8000/")
        self.assertEqual(body["guide_url"], "http://192.168.1.202:8000/api/xmltv.xml")
        self.assertNotIn("host.docker.internal", body["tuner_url"])
        self.assertFalse(body.get("docker_only_url"))

    @unittest.skip("Tunarr HTTP removed")
    def test_craft_options(self) -> None:
        self._enable()
        with patch(
            "projectionist.live_channels.publish.TunarrClient.list_channels",
            return_value=[{"id": "1", "number": 100, "name": "Chaos"}],
        ):
            resp = self.client.get("/api/admin/live-channels/craft-options")
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertIn("sources", body)
        self.assertEqual(body["next_channel_number"], 101)
        self.assertTrue(any(s["id"] == "motif" for s in body["sources"]))

    @unittest.skip("Tunarr HTTP removed")
    def test_publish_custom_channel(self) -> None:
        self._enable()
        client = MagicMock()
        client.list_media_sources.return_value = []
        client.create_media_source.return_value = {"id": "ms-1", "type": "plex"}
        client.list_media_source_libraries.return_value = []
        client.list_library_programs.return_value = []
        client.list_channels.return_value = []
        client.list_sessions.return_value = {}
        client.default_transcode_config_id.return_value = "tc-default"
        client.create_channel.side_effect = lambda body: {
            "id": "ch-craft",
            "name": body["channel"]["name"],
            "number": body["channel"]["number"],
        }
        client.set_channel_programming.return_value = {"programs": []}

        with patch(
            "projectionist.live_channels.publish.TunarrClient",
            return_value=client,
        ), patch(
            "projectionist.live_channels.publish.prepare_channels_for_playback",
            return_value={
                "ok": True,
                "labels": {},
                "warmed": [],
                "count_aligned": 0,
                "count_warmed_ok": 0,
            },
        ), patch(
            "projectionist.live_channels.filler.ensure_continuity_filler_list",
            return_value={
                "ok": False,
                "ready": False,
                "filler_list_id": "",
                "program_count": 0,
                "message": "no filler",
            },
        ), patch(
            "projectionist.live_channels.plex_attach.refresh_plex_live_tv_channels",
            return_value={
                "ok": True,
                "mapped": 1,
                "attach_needed": False,
                "message": "Mapped 1 channel(s) in Plex · guide reloading.",
            },
        ):
            resp = self.client.post(
                "/api/admin/live-channels/channels/publish",
                json={
                    "confirm": True,
                    "sync": True,
                    "wire_plex": True,
                    "name": "Noir Night",
                    "number": 107,
                    "source": "motif",
                    "motif": "noir",
                    "programming_mode": "shuffle",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["count_published"], 1)
        self.assertEqual(body["recipe"]["name"], "Noir Night")
        self.assertEqual(body["recipe"]["motif"], "noir")
        self.assertIn("Mapped 1 channel", body.get("note") or "")
        self.assertTrue(body.get("plex_sync", {}).get("ok"))
        create_channel = client.create_channel.call_args.args[0]
        self.assertEqual(create_channel["channel"]["number"], 107)

    def test_from_collection_async_accepts_job(self) -> None:
        self._enable()
        with patch(
            "projectionist.web.live_channels_routes._finalize_live_channels_publish",
            return_value={"ok": True, "note": "done", "count_published": 1},
        ), patch(
            "projectionist.live_channels.publish.publish_collection_channel",
            return_value={"ok": True, "count_published": 1, "note": "matched"},
        ), patch(
            "projectionist.live_channels.publish.tunarr_client_from_settings",
            return_value=MagicMock(),
        ):
            resp = self.client.post(
                "/api/admin/live-channels/channels/from-collection",
                json={
                    "confirm": True,
                    "collection_id": "99",
                    "collection_title": "Martial Arts",
                    "programming_mode": "shuffle",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body.get("accepted"))
        self.assertTrue(body.get("async"))
        status = self.client.get("/api/admin/live-channels/publish/status")
        self.assertEqual(status.status_code, 200)
        # Job may already be done (fast mock) or still busy.
        self.assertIn(status.json().get("phase"), {"queued", "matching", "publishing", "plex_sync", "warming", "done", "error", "idle"})

    def test_from_show_async_accepts_job(self) -> None:
        self._enable()
        with patch(
            "projectionist.web.live_channels_routes._finalize_live_channels_publish",
            return_value={"ok": True, "note": "done", "count_published": 1},
        ), patch(
            "projectionist.live_channels.publish.publish_show_channel",
            return_value={"ok": True, "count_published": 1, "note": "matched"},
        ), patch(
            "projectionist.live_channels.publish.tunarr_client_from_settings",
            return_value=MagicMock(),
        ):
            resp = self.client.post(
                "/api/admin/live-channels/channels/from-show",
                json={
                    "confirm": True,
                    "show_rating_key": "4242",
                    "show_title": "Deep Space Nine",
                    "programming_mode": "shuffle",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body.get("accepted"))
        self.assertTrue(body.get("async"))
        self.assertEqual(body.get("mode"), "show")
        status = self.client.get("/api/admin/live-channels/publish/status")
        self.assertEqual(status.status_code, 200)
        # Job may already be done (fast mock) or still busy.
        self.assertIn(
            status.json().get("phase"),
            {"queued", "matching", "publishing", "plex_sync", "warming", "done", "error", "idle"},
        )

    def test_from_show_sync_passes_show_through(self) -> None:
        """sync=true runs inline and forwards the resolved show + mode."""
        self._enable()
        with patch(
            "projectionist.web.live_channels_routes._finalize_live_channels_publish",
            side_effect=lambda _settings, result, **_kw: result,
        ), patch(
            "projectionist.live_channels.publish.publish_show_channel",
            return_value={"ok": True, "count_published": 1, "note": "matched"},
        ) as publish_show, patch(
            "projectionist.live_channels.publish.tunarr_client_from_settings",
            return_value=MagicMock(),
        ):
            resp = self.client.post(
                "/api/admin/live-channels/channels/from-show",
                json={
                    "confirm": True,
                    "sync": True,
                    "show_rating_key": "4242",
                    "show_title": "Deep Space Nine",
                    "programming_mode": "sequential",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertFalse(resp.json().get("async"))
        kwargs = publish_show.call_args.kwargs
        self.assertEqual(kwargs["show_rating_key"], "4242")
        self.assertEqual(kwargs["show_title"], "Deep Space Nine")
        self.assertEqual(kwargs["programming_mode"], "sequential")

    def test_from_show_requires_confirm(self) -> None:
        self._enable()
        resp = self.client.post(
            "/api/admin/live-channels/channels/from-show",
            json={"show_rating_key": "4242", "confirm": False},
        )
        self.assertEqual(resp.status_code, 400)

    def test_from_show_requires_a_show_key(self) -> None:
        self._enable()
        resp = self.client.post(
            "/api/admin/live-channels/channels/from-show",
            json={"confirm": True, "show_title": "Nameless"},
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("ratingKey", resp.json().get("detail", ""))

    def test_publish_custom_requires_confirm(self) -> None:
        self._enable()
        resp = self.client.post(
            "/api/admin/live-channels/channels/publish",
            json={"name": "X", "source": "chaos", "confirm": False},
        )
        self.assertEqual(resp.status_code, 400)

    def test_from_show_forwards_queue_pad(self) -> None:
        self._enable()
        with patch(
            "projectionist.web.live_channels_routes._finalize_live_channels_publish",
            side_effect=lambda _settings, result, **_kw: result,
        ), patch(
            "projectionist.live_channels.publish.publish_show_channel",
            return_value={"ok": True, "count_published": 1, "note": "matched"},
        ) as publish_show, patch(
            "projectionist.live_channels.publish.tunarr_client_from_settings",
            return_value=MagicMock(),
        ):
            resp = self.client.post(
                "/api/admin/live-channels/channels/from-show",
                json={
                    "confirm": True,
                    "sync": True,
                    "show_rating_key": "4242",
                    "show_title": "Deep Space Nine",
                    "queue_pad": {"up_to": 4, "feed": "recently_released"},
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(
            publish_show.call_args.kwargs["queue_pad"],
            {"up_to": 4, "feed": "recently_released"},
        )

    @unittest.skip("Tunarr HTTP removed")
    def test_station_settings_saves_queue_pad(self) -> None:
        from pathlib import Path

        from projectionist.config_store import load_merged_settings, save_settings
        from projectionist.live_channels.publish import set_station_meta

        self._enable()
        settings = load_merged_settings(Path(self._tmpdir.name))
        set_station_meta(settings, "ch-107", media_scope="both", source="show")
        save_settings(Path(self._tmpdir.name), settings)
        client = MagicMock()
        client.list_channels.return_value = [{"id": "ch-107", "name": "Block", "number": 107}]
        client.get_channel.return_value = {"id": "ch-107", "name": "Block", "number": 107}
        with patch("projectionist.live_channels.publish.TunarrClient", return_value=client):
            resp = self.client.patch(
                "/api/admin/live-channels/channels/ch-107/settings",
                json={"confirm": True, "queue_pad": {"up_to": 3, "feed": "recently_added"}},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["queue_pad"], {"up_to": 3, "feed": "recently_added"})
        reloaded = load_merged_settings(Path(self._tmpdir.name))
        meta = (reloaded.tunarr.station_meta or {}).get("ch-107") or {}
        self.assertEqual(meta.get("queue_pad"), {"up_to": 3, "feed": "recently_added"})

    @unittest.skip("Tunarr HTTP removed")
    def test_station_settings_craft_filters_round_trip(self) -> None:
        """PATCH settings persists decade/genre; Save does not refill lineup."""
        from pathlib import Path

        from projectionist.config_store import load_merged_settings, save_settings
        from projectionist.live_channels.publish import set_station_meta

        self._enable()
        settings = load_merged_settings(Path(self._tmpdir.name))
        set_station_meta(
            settings,
            "ch-106",
            media_scope="movies",
            source="motif",
            programming_mode="shuffle",
            motif="sci-fi",
            craft_filters={"decade": 1970},
        )
        save_settings(Path(self._tmpdir.name), settings)

        client = MagicMock()
        client.list_channels.return_value = [
            {"id": "ch-106", "name": "Creature 70s", "number": 106}
        ]
        client.get_channel.return_value = {
            "id": "ch-106",
            "name": "Creature 70s",
            "number": 106,
            "subtitlesEnabled": True,
        }
        client.update_channel.return_value = {"id": "ch-106", "subtitlesEnabled": False}

        with patch(
            "projectionist.live_channels.publish.TunarrClient",
            return_value=client,
        ):
            resp = self.client.patch(
                "/api/admin/live-channels/channels/ch-106/settings",
                json={
                    "confirm": True,
                    "media_scope": "movies",
                    "motif": "creature feature",
                    "craft_filters": {"genres": ["Horror"], "decade": 1970},
                    "subtitles_enabled": False,
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body.get("refill_required"))
        self.assertEqual(body["craft_filters"]["decade"], 1970)
        self.assertEqual(body["craft_filters"]["genres"], ["Horror"])
        self.assertEqual(body["motif"], "creature feature")
        self.assertIn("Refill", body["message"])
        client.set_channel_programming.assert_not_called()

        reloaded = load_merged_settings(Path(self._tmpdir.name))
        meta = (reloaded.tunarr.station_meta or {}).get("ch-106") or {}
        self.assertEqual((meta.get("craft_filters") or {}).get("decade"), 1970)
        self.assertEqual((meta.get("craft_filters") or {}).get("genres"), ["Horror"])
        self.assertEqual(meta.get("motif"), "creature feature")

    @unittest.skip("Tunarr HTTP removed")
    def test_station_settings_rename_updates_tunarr_name(self) -> None:
        """PATCH settings with name renames the Tunarr station immediately."""
        self._enable()
        client = MagicMock()
        client.list_channels.return_value = [
            {"id": "ch-101", "name": "Sci-Fi", "number": 101}
        ]
        client.get_channel.return_value = {
            "id": "ch-101",
            "name": "Sci-Fi",
            "number": 101,
            "guideFlexTitle": "Sci-Fi · Up next",
            "subtitlesEnabled": False,
        }
        client.update_channel.return_value = {
            "id": "ch-101",
            "name": "Late Night Sci-Fi",
            "number": 101,
        }

        with patch(
            "projectionist.live_channels.publish.TunarrClient",
            return_value=client,
        ):
            resp = self.client.patch(
                "/api/admin/live-channels/channels/ch-101/settings",
                json={
                    "confirm": True,
                    "media_scope": "both",
                    "name": "Late Night Sci-Fi",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["name"], "Late Night Sci-Fi")
        self.assertIn("renamed", body["message"].lower())
        client.update_channel.assert_called()
        put_body = client.update_channel.call_args.args[1]
        self.assertEqual(put_body["name"], "Late Night Sci-Fi")
        self.assertEqual(put_body["guideFlexTitle"], "Late Night Sci-Fi · Up next")
        client.set_channel_programming.assert_not_called()

    @unittest.skip("Tunarr HTTP removed")
    def test_refill_and_delete_channel(self) -> None:
        self._enable()
        client = MagicMock()
        client.list_channels.return_value = [
            {"id": "ch-del", "name": "Chaos", "number": 100}
        ]
        client.list_media_sources.return_value = [
            {"id": "ms-1", "type": "plex"}
        ]
        client.list_media_source_libraries.return_value = [
            {
                "id": "lib-m",
                "name": "Movies",
                "mediaType": "movies",
                "externalKey": "1",
                "enabled": True,
            }
        ]
        client.get_library_scan_status.return_value = {"state": "idle"}
        client.list_library_programs.return_value = [
            {
                "id": "prog-1",
                "duration": 5_400_000,
                "title": "Demo",
                "genres": ["thriller"],
            }
        ]
        client.set_channel_programming.return_value = {"ok": True}
        client.delete_channel.return_value = None

        with patch(
            "projectionist.live_channels.publish.TunarrClient",
            return_value=client,
        ):
            refill = self.client.post(
                "/api/admin/live-channels/channels/ch-del/refill",
                json={"confirm": True},
            )
            delete = self.client.delete("/api/admin/live-channels/channels/ch-del")
        self.assertEqual(refill.status_code, 200, refill.text)
        self.assertTrue(refill.json()["ok"])
        self.assertGreaterEqual(refill.json()["program_count"], 1)
        self.assertEqual(delete.status_code, 200, delete.text)
        self.assertTrue(delete.json()["deleted"])
        client.delete_channel.assert_called_once_with("ch-del")

    def test_station_settings_llm_fill_preserves_scope_and_native_refill_succeeds(self) -> None:
        self._enable()
        from projectionist.live_channels.lineup_client import LocalLineupClient

        settings = self.app_mod._settings()
        local = LocalLineupClient(settings)
        created = local.create_channel({"name": "Sample Action", "number": 104})
        cid = created["id"]

        # Seed media_scope="movies" and an unmatched item_hint so refill hits search_programs.
        first = self.client.patch(
            f"/api/admin/live-channels/channels/{cid}/settings",
            json={
                "confirm": True,
                "name": "Sample Action",
                "media_scope": "movies",
                "motif": "action",
            },
        )
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["media_scope"], "movies")

        # Partial PATCH toggling llm_fill without media_scope must preserve "movies".
        second = self.client.patch(
            f"/api/admin/live-channels/channels/{cid}/settings",
            json={"confirm": True, "llm_fill": True},
        )
        self.assertEqual(second.status_code, 200, second.text)
        body = second.json()
        self.assertTrue(body["llm_fill"])
        self.assertEqual(body["media_scope"], "movies")

        # Refill with an item_hint that misses the pool must not 502 with AttributeError.
        refill = self.client.post(
            f"/api/admin/live-channels/channels/{cid}/refill",
            json={
                "confirm": True,
                "recipe": {
                    "name": "Sample Action",
                    "number": 104,
                    "source": "motif",
                    "media_scope": "movies",
                    "item_hints": ["Missing Hint Show"],
                },
            },
        )
        self.assertEqual(refill.status_code, 200, refill.text)
        self.assertIn("ok", refill.json())


    def test_station_settings_edits_number_mode_source_and_youth(self) -> None:
        self._enable()
        from projectionist.live_channels.lineup_client import LocalLineupClient

        local = LocalLineupClient(self.app_mod._settings())
        cid = local.create_channel({"name": "Sample One", "number": 110})["id"]
        local.create_channel({"name": "Sample Two", "number": 111})

        taken = self.client.patch(
            f"/api/admin/live-channels/channels/{cid}/settings",
            json={"confirm": True, "number": 111},
        )
        self.assertEqual(taken.status_code, 409, taken.text)

        with patch(
            "projectionist.live_channels.publish.plex_collection_children",
            return_value=[],
        ):
            res = self.client.patch(
                f"/api/admin/live-channels/channels/{cid}/settings",
                json={
                    "confirm": True,
                    "number": 120,
                    "programming_mode": "shuffle",
                    "collection_id": "list-abc",
                    "collection_title": "Example List",
                    "youth_safe": True,
                },
            )
        self.assertEqual(res.status_code, 200, res.text)
        body = res.json()
        self.assertEqual(body["programming_mode"], "shuffle")
        self.assertEqual(body["collection_id"], "list-abc")
        self.assertTrue(body["youth_safe"])
        self.assertEqual(LocalLineupClient(self.app_mod._settings()).get_channel(cid)["number"], 120)
        meta = self.app_mod._settings().tunarr.station_meta[cid]
        self.assertEqual(meta["source"], "collection")
        self.assertEqual(meta["item_rating_keys"], [])

        bad = self.client.patch(
            f"/api/admin/live-channels/channels/{cid}/settings",
            json={"confirm": True, "programming_mode": "random"},
        )
        self.assertEqual(bad.status_code, 400)

    def test_refill_all_rebuilds_every_channel_with_a_recipe(self) -> None:
        self._enable()
        refused = self.client.post("/api/admin/live-channels/refill-all", json={})
        self.assertEqual(refused.status_code, 400)
        with patch(
            "projectionist.live_channels.publish.refresh_stations_with_stored_recipes",
            return_value={
                "ok": True,
                "refreshed": [
                    {"channel_id": "a", "ok": True},
                    {"channel_id": "b", "ok": True},
                ],
                "errors": [{"channel_id": "c", "error": "boom"}],
            },
        ) as refresh:
            res = self.client.post("/api/admin/live-channels/refill-all", json={"confirm": True})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["rebuilt"], 2)
        self.assertEqual(res.json()["total"], 3)
        self.assertEqual(res.json()["message"], "Rebuilt 2 of 3 channels.")
        self.assertTrue(refresh.call_args.kwargs["force"])


if __name__ == "__main__":
    unittest.main()
