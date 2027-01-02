"""Send-targets, throw consent, expiry, and stolen-bearer denial."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.devices.send import INTENT_TTL_SECONDS, THROW_CROSS_ACCOUNT_DETAIL
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


class SendTargetsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-send-targets-session-secret"
        os.environ["PROJECTIONIST_ALLOW_OPEN_JOIN"] = "1"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        self._enable_multi_user()

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "PROJECTIONIST_SESSION_SECRET",
            "DATA_DIR",
            "PROJECTIONIST_ALLOW_OPEN_JOIN",
            "PROJECTIONIST_SETUP_STATE",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _enable_multi_user(self) -> None:
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "open_auto_provision": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )

    def _plex_login(self, plex_id: int, title: str) -> dict:
        with patch(
            "projectionist.web.auth.fetch_plex_account",
            return_value={"id": plex_id, "title": title},
        ):
            resp = sign_in_plex_token(self.client, f"token-{plex_id}")
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["user"]

    def _pair(self, *, kind: str = "tv", label: str = "Living Room") -> tuple[str, str]:
        issued = self.client.post(
            "/api/devices/pair/issue", json={"kind": kind, "label": label}
        )
        self.assertEqual(issued.status_code, 200, issued.text)
        claimed = self.client.post(
            "/api/devices/pair/claim", json={"code": issued.json()["code"]}
        )
        self.assertEqual(claimed.status_code, 200, claimed.text)
        device_id = claimed.json()["device_id"]
        self.client.cookies.clear()
        pending = self.client.get(f"/api/devices/pair/pending/{issued.json()['pending_id']}")
        self.assertEqual(pending.status_code, 200, pending.text)
        return device_id, pending.json()["credential"]

    def _insert_title(self, rating_key: str, content_rating: str = "PG") -> None:
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db
        now = time.time()

        def _write() -> None:
            with db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO library_items (
                        rating_key, media_type, title, content_rating, updated_at
                    ) VALUES (?, 'movie', ?, ?, ?)
                    """,
                    (rating_key, rating_key, content_rating, now),
                )

        db.run_write(_write, label="test_insert_title")

    def test_member_device_list_stays_own_only_and_send_targets_are_separate(self) -> None:
        owner = self._plex_login(1, "Owner")
        tv_id, _tv_cred = self._pair(kind="tv", label="Living Room")
        member = self._plex_login(2, "Member")
        self.assertEqual(member["role"], "member")
        listed = self.client.get("/api/devices")
        self.assertEqual(listed.status_code, 200, listed.text)
        ids = {row["id"] for row in listed.json()["devices"]}
        self.assertNotIn(tv_id, ids)
        targets = self.client.get("/api/devices/send-targets")
        self.assertEqual(targets.status_code, 200, targets.text)
        target_ids = {row["id"] for row in targets.json()["targets"]}
        self.assertIn(tv_id, target_ids)
        house = [row for row in targets.json()["targets"] if row["id"] == tv_id][0]
        self.assertTrue(house["shared_screen"])
        self.assertTrue(house["starts_now"])
        self.assertEqual(owner["role"], "owner")

    def test_kind_alone_does_not_make_a_shared_screen(self) -> None:
        self._plex_login(1, "Owner")
        mac_id, _mac_cred = self._pair(kind="mac", label="Desk")
        self._plex_login(1, "Owner")
        listed = self.client.get("/api/devices")
        mac = [row for row in listed.json()["devices"] if row["id"] == mac_id][0]
        self.assertEqual(mac["kind"], "mac")
        self.assertFalse(mac["shared_screen"])
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db

        def _claim_tv() -> None:
            with db.connect() as conn:
                conn.execute(
                    "UPDATE paired_devices SET kind = 'tv' WHERE id = ?",
                    (mac_id,),
                )

        db.run_write(_claim_tv, label="claim_tv_kind")
        self._plex_login(1, "Owner")
        targets = self.client.get("/api/devices/send-targets")
        claimed = [row for row in targets.json()["targets"] if row["id"] == mac_id][0]
        self.assertEqual(claimed["kind"], "tv")
        self.assertFalse(claimed["shared_screen"])
        self.assertFalse(claimed["starts_now"])
        self._insert_title("rk-pg")
        self._plex_login(2, "Member")
        thrown = self.client.post(
            f"/api/devices/{mac_id}/throw",
            json={
                "kind": "title",
                "media_type": "movie",
                "item_id": "rk-pg",
                "id_type": "rating_key",
            },
        )
        self.assertEqual(thrown.status_code, 403, thrown.text)

    def test_same_account_sibling_mac_waits_for_play(self) -> None:
        self._plex_login(1, "Owner")
        mac_id, mac_cred = self._pair(kind="mac", label="Desk")
        self._insert_title("rk-pg")
        self._plex_login(1, "Owner")
        thrown = self.client.post(
            f"/api/devices/{mac_id}/throw",
            json={
                "kind": "title",
                "media_type": "movie",
                "item_id": "rk-pg",
                "id_type": "rating_key",
            },
        )
        self.assertEqual(thrown.status_code, 200, thrown.text)
        self.assertFalse(thrown.json()["starts_now"])
        headers = {"Authorization": f"Bearer {mac_cred}"}
        peek = self.client.get("/api/devices/me/intent", headers=headers)
        self.assertEqual(peek.status_code, 200, peek.text)
        self.assertEqual(peek.json()["intent"]["item_id"], "rk-pg")
        again = self.client.get("/api/devices/me/intent", headers=headers)
        self.assertEqual(again.json()["intent"]["item_id"], "rk-pg")
        played = self.client.post("/api/devices/me/intent/play", headers=headers)
        self.assertEqual(played.status_code, 200, played.text)
        empty = self.client.get("/api/devices/me/intent", headers=headers)
        self.assertIsNone(empty.json()["intent"])

    def test_stolen_bearer_cannot_throw_across_accounts(self) -> None:
        self._plex_login(1, "Owner")
        mac_id, _owner_mac = self._pair(kind="mac", label="Owner Mac")
        self._plex_login(2, "Member")
        member_mac, member_cred = self._pair(kind="mac", label="Member Mac")
        self._insert_title("rk-pg")
        stolen = self.client.post(
            f"/api/devices/{mac_id}/throw",
            headers={"Authorization": f"Bearer {member_cred}"},
            json={
                "kind": "title",
                "media_type": "movie",
                "item_id": "rk-pg",
                "id_type": "rating_key",
            },
        )
        self.assertEqual(stolen.status_code, 403, stolen.text)
        self.assertEqual(stolen.json()["detail"], THROW_CROSS_ACCOUNT_DETAIL)
        self.assertTrue(member_mac)

    def test_opt_in_and_accept_before_title_is_shown(self) -> None:
        self._plex_login(1, "Owner")
        owner_mac, owner_cred = self._pair(kind="mac", label="Owner Mac")
        headers = {"Authorization": f"Bearer {owner_cred}"}
        opted = self.client.post(
            "/api/devices/me/receive-sends",
            headers=headers,
            json={"allowed": True},
        )
        self.assertEqual(opted.status_code, 200, opted.text)
        self._plex_login(2, "Member")
        self._insert_title("rk-pg")
        thrown = self.client.post(
            f"/api/devices/{owner_mac}/throw",
            json={
                "kind": "title",
                "media_type": "movie",
                "item_id": "rk-pg",
                "id_type": "rating_key",
            },
        )
        self.assertEqual(thrown.status_code, 200, thrown.text)
        peek = self.client.get("/api/devices/me/intent", headers=headers)
        self.assertEqual(peek.status_code, 200, peek.text)
        self.assertTrue(peek.json()["intent"]["waiting"])
        self.assertNotIn("item_id", peek.json()["intent"])
        accepted = self.client.post("/api/devices/me/intent/accept", headers=headers)
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["intent"]["item_id"], "rk-pg")

    def test_expired_intent_is_gone(self) -> None:
        self._plex_login(1, "Owner")
        tv_id, tv_cred = self._pair()
        self._insert_title("rk-pg")
        self._plex_login(1, "Owner")
        thrown = self.client.post(
            f"/api/devices/{tv_id}/throw",
            json={
                "kind": "title",
                "media_type": "movie",
                "item_id": "rk-pg",
                "id_type": "rating_key",
            },
        )
        self.assertEqual(thrown.status_code, 200, thrown.text)
        from projectionist.web.jobs import get_job_manager

        db = get_job_manager().db

        def _age() -> None:
            with db.connect() as conn:
                conn.execute(
                    "UPDATE device_throw_intents SET expires_at = ? WHERE device_id = ?",
                    (time.time() - 1, tv_id),
                )

        db.run_write(_age, label="age_intent")
        gone = self.client.get(
            "/api/devices/me/intent", headers={"Authorization": f"Bearer {tv_cred}"}
        )
        self.assertEqual(gone.status_code, 200, gone.text)
        self.assertIsNone(gone.json()["intent"])
        self.assertGreater(INTENT_TTL_SECONDS, 60)
        self.client.cookies.delete(SESSION_COOKIE_NAME)

    def test_send_during_a_room_queues_and_does_not_interrupt(self) -> None:
        self._plex_login(1, "Owner")
        tv_id, tv_cred = self._pair()
        self._insert_title("rk-pg")
        self._insert_title("rk-two")
        self._plex_login(1, "Owner")
        opened = self.client.post(
            "/api/sessions", json={"screen_id": tv_id, "rating_key": "rk-pg"}
        )
        self.assertEqual(opened.status_code, 200, opened.text)
        thrown = self.client.post(
            f"/api/devices/{tv_id}/throw",
            json={
                "kind": "title",
                "media_type": "movie",
                "item_id": "rk-two",
                "id_type": "rating_key",
            },
        )
        self.assertEqual(thrown.status_code, 200, thrown.text)
        self.assertEqual(thrown.json()["status"], "queued_for_room")
        intent = self.client.get(
            "/api/devices/me/intent", headers={"Authorization": f"Bearer {tv_cred}"}
        )
        self.assertIsNone(intent.json()["intent"])
        queued = self.client.get(f"/api/sessions/{opened.json()['id']}/queued-sends")
        self.assertEqual(queued.status_code, 200, queued.text)
        self.assertEqual(len(queued.json()["sends"]), 1)
        still = self.client.get(f"/api/sessions/{opened.json()['id']}")
        self.assertEqual(still.json()["rating_key"], "rk-pg")
