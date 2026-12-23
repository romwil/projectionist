"""Tests for automatic Plex webhook configuration, path-token auth, and read-merge-write."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import Settings, load_merged_settings, save_settings
from projectionist.connectors.http import request_form
from projectionist.connectors.plex_account import (
    list_plex_webhooks,
    plex_account_has_webhooks,
    register_plex_webhook,
    set_plex_webhooks,
    unregister_plex_webhook,
)
from projectionist.web.addresses import (
    host_is_reachable_lan,
    normalize_webhook_base_url,
    suggested_webhook_base_url,
)
from projectionist.web.health_summary import _arrivals_summary
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


def _library_new_payload() -> dict:
    return {
        "event": "library.new",
        "user": False,
        "owner": True,
        "Metadata": {
            "librarySectionType": "show",
            "librarySectionID": "2",
            "type": "episode",
            "ratingKey": "sample-ep-202",
            "title": "Sample Episode",
            "grandparentTitle": "Sample Show",
            "grandparentRatingKey": "sample-show-2",
            "parentRatingKey": "sample-season-2",
            "addedAt": 1_700_000_900,
        },
    }


class PlexPassDetectionTests(unittest.TestCase):
    def test_active_subscription_with_webhooks_feature(self) -> None:
        self.assertTrue(
            plex_account_has_webhooks(
                {
                    "subscription": {"active": True, "features": ["sync", "webhooks"]},
                    "roles": [],
                }
            )
        )

    def test_active_subscription_with_plexpass_role(self) -> None:
        self.assertTrue(
            plex_account_has_webhooks(
                {
                    "subscription": {"active": True, "features": []},
                    "roles": ["plexpass"],
                }
            )
        )

    def test_active_subscription_without_feature_or_role_is_false(self) -> None:
        self.assertFalse(
            plex_account_has_webhooks(
                {
                    "subscription": {"active": True, "features": ["sync"]},
                    "roles": ["member"],
                }
            )
        )

    def test_inactive_subscription_is_false_even_with_feature(self) -> None:
        self.assertFalse(
            plex_account_has_webhooks(
                {
                    "subscription": {"active": False, "features": ["webhooks"]},
                    "roles": ["plexpass"],
                }
            )
        )

    def test_malformed_payload_is_false(self) -> None:
        self.assertFalse(plex_account_has_webhooks({}))
        self.assertFalse(plex_account_has_webhooks({"subscription": "invalid"}))


class PlexWebhookReadMergeWriteTests(unittest.TestCase):
    def test_request_form_encodes_repeated_keys(self) -> None:
        captured: dict = {}

        class _FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'[{"url": "http://192.0.2.10:8788/api/webhooks/plex/tok"}]'

        def _fake_urlopen(req, timeout=30):
            captured["url"] = req.full_url
            captured["method"] = req.get_method()
            captured["data"] = req.data
            captured["headers"] = dict(req.header_items())
            return _FakeResponse()

        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            payload = request_form(
                "https://plex.tv/api/v2/user/webhooks",
                fields=[
                    ("urls[]", "http://192.0.2.11:8181/tautulli"),
                    ("urls[]", "http://192.0.2.10:8788/api/webhooks/plex/tok"),
                ],
            )

        self.assertIsInstance(payload, list)
        self.assertEqual(captured["method"], "POST")
        body = captured["data"].decode("utf-8")
        self.assertEqual(body.count("urls%5B%5D="), 2)
        self.assertEqual(
            captured["headers"].get("Content-type"),
            "application/x-www-form-urlencoded",
        )

    def test_list_plex_webhooks_extracts_urls(self) -> None:
        with patch(
            "projectionist.connectors.plex_account.request_json",
            return_value=[
                {"url": "http://192.0.2.11:8181/tautulli"},
                {"url": "https://hooks.example.test/home-assistant"},
            ],
        ):
            urls = list_plex_webhooks("fake-token")
        self.assertEqual(
            urls,
            [
                "http://192.0.2.11:8181/tautulli",
                "https://hooks.example.test/home-assistant",
            ],
        )

    def test_set_plex_webhooks_uses_empty_urls_field_when_clearing(self) -> None:
        with patch(
            "projectionist.connectors.plex_account.request_form",
            return_value=[],
        ) as mock_form:
            result = set_plex_webhooks("fake-token", [])
        self.assertEqual(result, [])
        mock_form.assert_called_once()
        self.assertEqual(mock_form.call_args.kwargs["fields"], [("urls", "")])

    def test_register_preserves_third_party_webhooks_and_replaces_old_secret(self) -> None:
        tautulli = "http://192.0.2.11:8181/plex"
        ha = "https://ha.example.test/api/webhook/plex"
        old_proj = "http://192.0.2.10:8788/api/webhooks/plex/old-secret"
        new_proj = "http://192.0.2.10:8788/api/webhooks/plex/new-secret"

        with (
            patch(
                "projectionist.connectors.plex_account.list_plex_webhooks",
                return_value=[tautulli, old_proj, ha],
            ),
            patch(
                "projectionist.connectors.plex_account.set_plex_webhooks",
                side_effect=lambda _tok, urls, **_kw: list(urls),
            ) as mock_set,
        ):
            result = register_plex_webhook("fake-token", new_proj)

        self.assertTrue(result["changed"])
        self.assertEqual(result["urls"], [tautulli, new_proj, ha])
        mock_set.assert_called_once()
        self.assertEqual(mock_set.call_args.args[1], [tautulli, new_proj, ha])

    def test_register_skips_post_when_unchanged(self) -> None:
        tautulli = "http://192.0.2.11:8181/plex"
        target = "http://192.0.2.10:8788/api/webhooks/plex/same-secret"
        with (
            patch(
                "projectionist.connectors.plex_account.list_plex_webhooks",
                return_value=[tautulli, target],
            ),
            patch("projectionist.connectors.plex_account.set_plex_webhooks") as mock_set,
        ):
            result = register_plex_webhook("fake-token", target)

        self.assertFalse(result["changed"])
        self.assertEqual(result["urls"], [tautulli, target])
        mock_set.assert_not_called()

    def test_register_replaces_previous_url_when_origin_changed(self) -> None:
        tautulli = "http://192.0.2.11:8181/plex"
        prev = "http://192.0.2.10:8788/api/webhooks/plex/secret-a"
        target = "http://192.0.2.20:8788/api/webhooks/plex/secret-b"
        with (
            patch(
                "projectionist.connectors.plex_account.list_plex_webhooks",
                return_value=[tautulli, prev],
            ),
            patch(
                "projectionist.connectors.plex_account.set_plex_webhooks",
                side_effect=lambda _tok, urls, **_kw: list(urls),
            ) as mock_set,
        ):
            result = register_plex_webhook("fake-token", target, previous_url=prev)

        self.assertTrue(result["changed"])
        self.assertEqual(result["urls"], [tautulli, target])
        mock_set.assert_called_once()

    def test_unregister_preserves_third_party_and_clears_when_last(self) -> None:
        tautulli = "http://192.0.2.11:8181/plex"
        proj = "http://192.0.2.10:8788/api/webhooks/plex/secret-a"

        with (
            patch(
                "projectionist.connectors.plex_account.list_plex_webhooks",
                return_value=[tautulli, proj],
            ),
            patch(
                "projectionist.connectors.plex_account.set_plex_webhooks",
                side_effect=lambda _tok, urls, **_kw: list(urls),
            ) as mock_set,
        ):
            result = unregister_plex_webhook("fake-token", target_url=proj)

        self.assertTrue(result["changed"])
        self.assertEqual(result["removed"], 1)
        self.assertEqual(result["urls"], [tautulli])
        mock_set.assert_called_once_with("fake-token", [tautulli], client_id=None, timeout=15)

        # When Projectionist's webhook is the only entry, POST sends urls= via set_plex_webhooks([])
        with (
            patch(
                "projectionist.connectors.plex_account.list_plex_webhooks",
                return_value=[proj],
            ),
            patch(
                "projectionist.connectors.plex_account.request_form",
                return_value=[],
            ) as mock_form,
        ):
            cleared = unregister_plex_webhook("fake-token", webhook_secret="secret-a")

        self.assertTrue(cleared["changed"])
        self.assertEqual(cleared["urls"], [])
        mock_form.assert_called_once()
        self.assertEqual(mock_form.call_args.kwargs["fields"], [("urls", "")])

        # Idempotent when nothing matches
        with (
            patch(
                "projectionist.connectors.plex_account.list_plex_webhooks",
                return_value=[tautulli],
            ),
            patch("projectionist.connectors.plex_account.set_plex_webhooks") as mock_set2,
        ):
            noop = unregister_plex_webhook("fake-token", target_url=proj)

        self.assertFalse(noop["changed"])
        self.assertEqual(noop["removed"], 0)
        mock_set2.assert_not_called()


class WebhookAddressValidationTests(unittest.TestCase):
    def test_normalize_webhook_base_url(self) -> None:
        self.assertEqual(
            normalize_webhook_base_url("http://192.168.1.50:8788/"),
            "http://192.168.1.50:8788",
        )
        self.assertEqual(
            normalize_webhook_base_url("https://plex-hook.example.test///"),
            "https://plex-hook.example.test",
        )
        for bad in (
            "",
            "ftp://192.168.1.50:8788",
            "http://user:pass@192.168.1.50:8788",
            "http://192.168.1.50:8788/some/path",
            "http://192.168.1.50:8788?foo=1",
            "http://192.168.1.50:8788#frag",
            "not-a-url",
        ):
            with self.assertRaises(ValueError, msg=f"expected ValueError for {bad!r}"):
                normalize_webhook_base_url(bad)

    def test_host_is_reachable_lan_excludes_loopback_and_docker_bridge(self) -> None:
        self.assertTrue(host_is_reachable_lan("192.168.1.50"))
        self.assertTrue(host_is_reachable_lan("10.0.0.25"))
        self.assertTrue(host_is_reachable_lan("media-host.local"))
        self.assertFalse(host_is_reachable_lan("localhost"))
        self.assertFalse(host_is_reachable_lan("127.0.0.1"))
        self.assertFalse(host_is_reachable_lan("::1"))
        self.assertFalse(host_is_reachable_lan("172.17.0.2"))
        self.assertFalse(host_is_reachable_lan("172.20.0.5"))
        self.assertFalse(host_is_reachable_lan("projectionist.example.test"))

    def test_suggested_base_url_never_defaults_to_public_base_url(self) -> None:
        settings = Settings(
            network={"public_base_url": "https://public.example.test"},
            webhook_base_url="",
        )
        self.assertEqual(suggested_webhook_base_url(settings, request=None), "")


class PlexWebhookPathAuthAndAdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-webhook-admin-session-secret"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                webhook_secret="path-secret-token-xyz",
                plex_url="http://plex.example.test:32400",
                plex_token="fake-plex-token",
            ),
        )
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.app_mod = app_mod
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "DATA_DIR",
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _login_as(self, plex_id: int, title: str) -> None:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title, "email": f"{title}@example.test"},
        ):
            resp = sign_in_plex_token(self.client, f"tok-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_path_token_auth_accepts_valid_and_rejects_wrong_or_empty(self) -> None:
        with patch(
            "projectionist.web.webhooks.process_arrivals",
            return_value={"processed": 1, "upserted": 1, "deduped": 0, "errors": 0},
        ) as mock_pipeline:
            res = self.client.post(
                "/api/webhooks/plex/path-secret-token-xyz",
                files={"payload": (None, json.dumps(_library_new_payload()), "application/json")},
            )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertTrue(res.json()["handled"])
        mock_pipeline.assert_called_once()

        # Wrong path token -> 401
        res_bad = self.client.post(
            "/api/webhooks/plex/wrong-token",
            json=_library_new_payload(),
        )
        self.assertEqual(res_bad.status_code, 401)

        # Header auth still works alongside path-token route
        with patch(
            "projectionist.web.webhooks.process_arrivals",
            return_value={"processed": 1, "upserted": 1, "deduped": 0, "errors": 0},
        ):
            res_hdr = self.client.post(
                "/api/webhooks/plex",
                json=_library_new_payload(),
                headers={"X-Projectionist-Webhook-Secret": "path-secret-token-xyz"},
            )
        self.assertEqual(res_hdr.status_code, 200)

        # Empty webhook_secret fails closed (401) even on path-token route
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                webhook_secret="",
                plex_url="http://plex.example.test:32400",
                plex_token="fake-plex-token",
            ),
        )
        res_empty = self.client.post(
            "/api/webhooks/plex/anything",
            json=_library_new_payload(),
        )
        self.assertEqual(res_empty.status_code, 401)

    def test_admin_webhook_routes_are_owner_only(self) -> None:
        resp = self.client.put(
            "/api/settings",
            json={
                "features": {"multi_user_enabled": True, "open_auto_provision": True},
                "auth": {"mode": "plex", "plex_login_enabled": True},
            },
        )
        self.assertEqual(resp.status_code, 200)
        self._login_as(1001, "owner-user")
        self._login_as(1002, "member-user")

        self.assertEqual(self.client.get("/api/admin/plex-webhook/status").status_code, 403)
        self.assertEqual(
            self.client.post(
                "/api/admin/plex-webhook/register",
                json={"base_url": "http://192.168.1.50:8788"},
            ).status_code,
            403,
        )
        self.assertEqual(self.client.delete("/api/admin/plex-webhook").status_code, 403)

    def test_status_register_and_delete_full_lifecycle(self) -> None:
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                webhook_secret="",
                plex_url="http://plex.example.test:32400",
                plex_token="fake-plex-token",
            ),
        )
        account_with_pass = {
            "id": 1,
            "subscription": {"active": True, "features": ["webhooks"]},
            "roles": ["plexpass"],
        }
        third_party = "http://192.0.2.11:8181/tautulli"
        stored_remote: list[str] = [third_party]

        def _fake_list(_tok, **_kw):
            return list(stored_remote)

        def _fake_set(_tok, urls, **_kw):
            stored_remote[:] = list(urls)
            return list(stored_remote)

        with (
            patch("projectionist.web.webhooks.fetch_plex_account", return_value=account_with_pass),
            patch("projectionist.web.webhooks.list_plex_webhooks", side_effect=_fake_list),
            patch("projectionist.connectors.plex_account.list_plex_webhooks", side_effect=_fake_list),
            patch("projectionist.connectors.plex_account.set_plex_webhooks", side_effect=_fake_set),
        ):
            # 1) Initial status
            st = self.client.get("/api/admin/plex-webhook/status")
            self.assertEqual(st.status_code, 200, st.text)
            body = st.json()
            self.assertTrue(body["plex_connected"])
            self.assertTrue(body["plex_pass_webhooks"])
            self.assertFalse(body["registered"])
            self.assertFalse(body["has_secret"])

            # 2) Register without base_url over loopback TestClient -> 400
            bad_reg = self.client.post("/api/admin/plex-webhook/register", json={})
            self.assertEqual(bad_reg.status_code, 400)

            # 3) Register with explicit LAN base_url -> generates secret, registers, preserves third-party
            reg = self.client.post(
                "/api/admin/plex-webhook/register",
                json={"base_url": "http://192.168.1.50:8788/"},
            )
            self.assertEqual(reg.status_code, 200, reg.text)
            reg_body = reg.json()
            self.assertTrue(reg_body["registered"])
            self.assertEqual(reg_body["registered_origin"], "http://192.168.1.50:8788")
            self.assertTrue(reg_body["has_secret"])

            saved = load_merged_settings(Path(self._tmpdir.name))
            self.assertTrue(len(saved.webhook_secret) >= 32)
            self.assertNotIn(saved.webhook_secret, reg.text)
            self.assertEqual(saved.webhook_base_url, "http://192.168.1.50:8788")
            self.assertEqual(saved.plex_webhook_registered_origin, "http://192.168.1.50:8788")
            self.assertEqual(
                stored_remote,
                [
                    third_party,
                    f"http://192.168.1.50:8788/api/webhooks/plex/{saved.webhook_secret}",
                ],
            )

            from projectionist.web.jobs import get_job_manager

            import time

            summary = _arrivals_summary(
                saved,
                Path(self._tmpdir.name),
                db=get_job_manager().db,
                now=time.time(),
                uptime_s=60.0,
            )
            self.assertTrue(summary["sources"]["plex-webhook"]["configured"])
            self.assertTrue(summary["sources"]["plex-webhook"]["registered"])
            self.assertEqual(
                summary["sources"]["plex-webhook"]["registered_origin"],
                "http://192.168.1.50:8788",
            )

            # 4) Delete removes only Projectionist's webhook and clears registered state
            deleted = self.client.delete("/api/admin/plex-webhook")
            self.assertEqual(deleted.status_code, 200, deleted.text)
            del_body = deleted.json()
            self.assertFalse(del_body["registered"])
            self.assertEqual(del_body["registered_origin"], "")
            self.assertEqual(stored_remote, [third_party])

    def test_register_returns_422_without_plex_pass(self) -> None:
        account_no_pass = {
            "id": 1,
            "subscription": {"active": False, "features": []},
            "roles": [],
        }
        with patch("projectionist.web.webhooks.fetch_plex_account", return_value=account_no_pass):
            resp = self.client.post(
                "/api/admin/plex-webhook/register",
                json={"base_url": "http://192.168.1.50:8788"},
            )
        self.assertEqual(resp.status_code, 422)

    def test_status_degrades_gracefully_when_plex_tv_unreachable(self) -> None:
        with patch(
            "projectionist.web.webhooks.fetch_plex_account",
            side_effect=RuntimeError("plex.tv offline"),
        ):
            resp = self.client.get("/api/admin/plex-webhook/status")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["plex_connected"])
        self.assertIsNone(body["plex_pass_webhooks"])
        self.assertIn("error", body)

    def test_put_settings_auto_configures_webhook_on_lan_and_never_blocks_on_failure(self) -> None:
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                webhook_base_url="http://192.168.1.50:8788",
                webhook_secret="",
            ),
        )
        account_with_pass = {
            "id": 1,
            "subscription": {"active": True, "features": ["webhooks"]},
            "roles": ["plexpass"],
        }
        posted_urls: list[list[str]] = []

        with (
            patch("projectionist.web.webhooks.fetch_plex_account", return_value=account_with_pass),
            patch("projectionist.connectors.plex_account.list_plex_webhooks", return_value=[]),
            patch(
                "projectionist.connectors.plex_account.set_plex_webhooks",
                side_effect=lambda _tok, urls, **_kw: (posted_urls.append(list(urls)) or list(urls)),
            ),
        ):
            resp = self.client.put(
                "/api/settings",
                json={
                    "plex_url": "http://plex.example.test:32400",
                    "plex_token": "fresh-plex-token",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        saved = load_merged_settings(Path(self._tmpdir.name))
        self.assertEqual(saved.plex_webhook_registered_origin, "http://192.168.1.50:8788")
        self.assertTrue(bool(saved.webhook_secret))
        self.assertEqual(len(posted_urls), 1)
        self.assertEqual(
            posted_urls[0],
            [f"http://192.168.1.50:8788/api/webhooks/plex/{saved.webhook_secret}"],
        )

        # Skips cleanly without failing save when Plex.tv raises or no LAN origin exists
        save_settings(
            Path(self._tmpdir.name),
            Settings(
                webhook_base_url="",
                network={"public_base_url": "https://public.example.test"},
            ),
        )
        with patch(
            "projectionist.web.webhooks.fetch_plex_account",
            side_effect=RuntimeError("plex.tv down"),
        ):
            resp2 = self.client.put(
                "/api/settings",
                json={
                    "plex_url": "http://plex.example.test:32400",
                    "plex_token": "another-plex-token",
                },
            )
        self.assertEqual(resp2.status_code, 200, resp2.text)
        saved2 = load_merged_settings(Path(self._tmpdir.name))
        self.assertEqual(saved2.plex_webhook_registered_origin, "")


if __name__ == "__main__":
    unittest.main()
