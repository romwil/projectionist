"""B2: an owner's code after Plex or single sign-on, and to approve a device."""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from projectionist.web import owner_code
from projectionist.web.account_throttle import clear_account_throttle
from projectionist.web.auth import clear_oidc_states, clear_pin_bindings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME, clear_session_secret_cache
from projectionist.web.totp import SIGN_IN_CODE_INVALID, current_code, totp_at

HOME = ("192.168.1.20", 50000)
AWAY = ("8.8.8.8", 50000)
STEP = "/api/auth/owner-code/step"
ENV = {
    "PROJECTIONIST_SKIP_DOTENV": "1",
    "LLM_PROVIDER": "ollama",
    "PROJECTIONIST_SESSION_SECRET": "test-owner-code-session-secret",
    "PROJECTIONIST_SETUP_STATE": "active",
}


def code_for(secret: str, ahead: int = 0) -> str:
    """The current code, or the one ``ahead`` steps later (one ahead is accepted)."""
    return totp_at(secret, int(time.time() // 30) + ahead)


class OwnerCodeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        env = patch.dict(os.environ, {**ENV, "DATA_DIR": self._tmpdir.name})
        env.start()
        self.addCleanup(env.stop)
        self._clear()
        self.addCleanup(self._clear)
        import projectionist.web.app as app_mod
        import projectionist.web.jobs as jobs

        jobs._manager = None
        self.addCleanup(setattr, jobs, "_manager", None)
        # Avatars and watchlists come from plex.tv. Nothing here needs them.
        followups = patch("projectionist.web.auth.schedule_plex_login_followups")
        followups.start()
        self.addCleanup(followups.stop)
        importlib.reload(app_mod)
        self.app = app_mod.app
        self.settings_path = Path(self._tmpdir.name) / "settings.json"
        self.mode("ask")
        self.db = app_mod._db()
        for user_id, role in (("owner-1", "owner"), ("member-1", "member")):
            self.db.upsert_plex_user(
                user_id=user_id,
                display_name=user_id,
                email=f"{user_id}@example.test",
                plex_user_id=f"plex-{user_id}",
                role=role,
            )

    @staticmethod
    def _clear() -> None:
        clear_session_secret_cache()
        clear_rate_limits()
        clear_pin_bindings()
        clear_oidc_states()
        clear_account_throttle()
        owner_code.clear_steps()

    def mode(self, value: str) -> None:
        self.settings_path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True, "invite_only": True},
                    "auth": {
                        "mode": "plex",
                        "plex_login_enabled": True,
                        "oidc_enabled": True,
                        "oidc_issuer_url": "https://idp.example.test",
                        "oidc_client_id": "projectionist",
                        "owner_code_mode": value,
                    },
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )

    def browser(self, address=AWAY) -> TestClient:
        return TestClient(self.app, client=address)

    def plex(self, client: TestClient, user_id: str = "owner-1", app: dict | None = None):
        clear_rate_limits()
        with patch(
            "projectionist.web.auth.create_plex_pin",
            return_value={"id": 7, "code": "ABCD", "auth_url": "https://x.test", "expires_in": 900},
        ):
            started = client.post("/api/auth/plex/pin", json={"client": app} if app else {})
        self.assertEqual(started.status_code, 200, started.text)
        with (
            patch("projectionist.web.auth.fetch_plex_pin", return_value={"authToken": "t"}),
            patch(
                "projectionist.web.auth.fetch_plex_account",
                return_value={"id": f"plex-{user_id}", "title": user_id},
            ),
        ):
            nonce = started.json().get("pin_nonce")
            headers = {"X-Projectionist-Pin-Nonce": nonce} if nonce else {}
            return client.get("/api/auth/plex/pin/7", headers=headers)

    def signed_in(self, client: TestClient) -> bool:
        return client.get("/api/auth/me").status_code == 200

    def owner(self) -> TestClient:
        """An owner's browser, signed in before any code existed."""
        client = self.browser(HOME)
        answer = self.plex(client)
        self.assertEqual(answer.status_code, 200, answer.text)
        return client

    def set_up(self, client: TestClient | None = None) -> tuple[str, list[str]]:
        client = client or self.owner()
        clear_rate_limits()
        secret = client.post("/api/auth/owner-code/setup", json={}).json()["secret"]
        # The step before this one, so the tests can still use the current code.
        checked = client.post(
            "/api/auth/owner-code/setup/check", json={"code": code_for(secret, -1)}
        )
        self.assertEqual(checked.status_code, 200, checked.text)
        done = client.post("/api/auth/owner-code/setup/finish")
        self.assertEqual(done.status_code, 200, done.text)
        self.assertTrue(done.json()["set_up"])
        return secret, checked.json()["recovery_codes"]

    # --- signing in ---------------------------------------------------------
    def test_plex_alone_does_not_sign_an_owner_in(self) -> None:
        secret, _ = self.set_up()
        client = self.browser()
        asked = self.plex(client)
        self.assertEqual(asked.status_code, 401, asked.text)
        self.assertTrue(asked.json()["code_required"])
        self.assertNotIn("step_token", asked.json())
        self.assertIsNone(client.cookies.get(SESSION_COOKIE_NAME))
        self.assertIn("httponly", asked.headers["set-cookie"].lower())
        self.assertFalse(self.signed_in(client))
        self.assertEqual(client.get(STEP).json()["name"], "owner-1")

        done = client.post(STEP, json={"code": code_for(secret)})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertTrue(self.signed_in(client))
        self.assertEqual(client.get(STEP).status_code, 410)

    def test_members_and_owners_without_a_code_see_no_change(self) -> None:
        self.assertEqual(self.plex(self.browser(), "member-1").status_code, 200)
        self.assertEqual(self.plex(self.browser()).status_code, 200)

    def test_off_never_asks(self) -> None:
        self.set_up()
        self.mode("off")
        self.assertEqual(self.plex(self.browser()).status_code, 200)

    def test_another_browser_cannot_finish_the_step(self) -> None:
        secret, _ = self.set_up()
        self.plex(self.browser())
        other = self.browser()
        self.assertEqual(other.post(STEP, json={"code": code_for(secret)}).status_code, 410)

    def test_a_code_works_once(self) -> None:
        secret, _ = self.set_up()
        code = code_for(secret)
        first, second = self.browser(), self.browser()
        self.plex(first)
        self.plex(second)
        self.assertEqual(first.post(STEP, json={"code": code}).status_code, 200)
        again = second.post(STEP, json={"code": code})
        self.assertEqual((again.status_code, again.json()["detail"]), (403, owner_code.CODE_USED))
        self.assertFalse(self.signed_in(second))

    def test_a_recovery_code_works_once(self) -> None:
        _, recovery = self.set_up()
        first, second = self.browser(), self.browser()
        self.plex(first)
        self.plex(second)
        self.assertEqual(first.post(STEP, json={"code": recovery[0]}).status_code, 200)
        self.assertEqual(second.post(STEP, json={"code": recovery[0]}).status_code, 403)
        self.assertEqual(first.get("/api/auth/owner-code").json()["recovery_codes_left"], 7)

    def test_wrong_codes_end_the_step_and_then_lock_everywhere_but_home(self) -> None:
        secret, _ = self.set_up()
        wrong = "000000" if code_for(secret) != "000000" else "111111"
        for attempt in range(4):
            client = self.browser((f"8.8.4.{attempt + 1}", 50000))
            self.plex(client)
            for _ in range(5):
                answer = client.post(STEP, json={"code": wrong})
                self.assertEqual(answer.status_code, 403, answer.text)
                self.assertEqual(answer.json()["detail"], SIGN_IN_CODE_INVALID)
            self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 410)
        # Twenty wrong ones, from four addresses. A fifth can't guess on.
        client = self.browser(("8.8.4.9", 50000))
        self.plex(client)
        self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 429)
        home = self.browser(HOME)
        self.plex(home)
        self.assertEqual(home.post(STEP, json={"code": code_for(secret)}).status_code, 200)

    def test_signing_out_everywhere_ends_a_waiting_step(self) -> None:
        owner = self.owner()
        secret, _ = self.set_up(owner)
        client = self.browser()
        self.plex(client)
        self.assertEqual(owner.post("/api/auth/sign-out-everywhere").status_code, 200)
        self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 410)

    def test_not_you_forgets_the_step(self) -> None:
        secret, _ = self.set_up()
        client = self.browser()
        self.plex(client)
        token = client.cookies.get(owner_code.STEP_COOKIE)
        self.assertEqual(client.delete(STEP).status_code, 200)
        client.cookies.set(owner_code.STEP_COOKIE, token)
        self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 410)

    def test_an_app_gets_the_step_in_the_body_and_ends_with_a_credential(self) -> None:
        secret, _ = self.set_up()
        app = {"kind": "iphone", "label": "Kitchen phone"}
        client = self.browser()
        asked = self.plex(client, app=app)
        self.assertEqual(asked.status_code, 401, asked.text)
        self.assertNotIn("credential", asked.json())
        self.assertNotIn(owner_code.STEP_COOKIE, asked.headers.get("set-cookie", ""))
        token = asked.json()["step_token"]
        # An app's step can't be turned into a browser session through the cookie.
        thief = self.browser()
        thief.cookies.set(owner_code.STEP_COOKIE, token)
        self.assertEqual(thief.post(STEP, json={"code": code_for(secret)}).status_code, 410)

        done = client.post(STEP, json={"code": code_for(secret), "step_token": token})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json()["kind"], "iphone")
        bare = self.browser()
        me = bare.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {done.json()['credential']}"}
        )
        self.assertEqual(me.status_code, 200)
        self.assertIsNone(client.cookies.get(SESSION_COOKIE_NAME))

    def _oidc(self, client: TestClient, *, native: bool):
        with self.db.connect() as conn:
            conn.execute("UPDATE users SET oidc_sub = 'sub-owner' WHERE id = 'owner-1'")
        clear_rate_limits()
        discovery = MagicMock()
        discovery.json.return_value = {
            "authorization_endpoint": "https://idp.example.test/authorize",
            "token_endpoint": "https://idp.example.test/token",
            "userinfo_endpoint": "https://idp.example.test/userinfo",
        }
        verifier = "a" * 43
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        app = {"kind": "iphone", "label": "Phone"}
        with patch("projectionist.web.auth.httpx.get", return_value=discovery):
            if native:
                started = client.post(
                    "/api/auth/oidc/authorize",
                    json={"client": app, "code_challenge": challenge.rstrip(b"=").decode()},
                )
            else:
                started = client.get("/api/auth/oidc/authorize")
        state = parse_qs(urlparse(started.json()["authorize_url"]).query)["state"][0]
        token, info = MagicMock(), MagicMock()
        token.json.return_value = {"access_token": "at"}
        info.json.return_value = {"sub": "sub-owner", "name": "Owner"}
        with (
            patch("projectionist.web.auth.httpx.post", return_value=token),
            patch("projectionist.web.auth.httpx.get", return_value=info),
        ):
            back = client.get(
                f"/api/auth/oidc/callback?code=idp&state={state}", follow_redirects=False
            )
            if not native:
                return back
            one_time = parse_qs(urlparse(back.headers["location"]).query)["code"][0]
            return client.post(
                "/api/auth/oidc/exchange",
                json={"code": one_time, "code_verifier": verifier, "client": app},
            )

    def test_single_sign_on_asks_too(self) -> None:
        secret, _ = self.set_up()
        client = self.browser()
        back = self._oidc(client, native=False)
        self.assertEqual((back.status_code, back.headers["location"]), (302, "/login?step=code"))
        self.assertFalse(self.signed_in(client))
        self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 200)
        self.assertTrue(self.signed_in(client))

        asked = self._oidc(self.browser(), native=True)
        self.assertEqual(asked.status_code, 401, asked.text)
        self.assertNotIn("credential", asked.json())
        self.assertTrue(asked.json()["step_token"])

    # --- a household that requires it ---------------------------------------
    def test_require_keeps_an_owner_without_a_code_at_home(self) -> None:
        self.mode("require")
        away = self.browser()
        asked = self.plex(away)
        self.assertEqual(asked.status_code, 401, asked.text)
        self.assertFalse(asked.json()["set_up"])
        self.assertEqual(away.post(STEP, json={"code": "123456"}).status_code, 403)
        self.assertEqual(self.plex(self.browser(HOME)).status_code, 200)

    def test_a_one_time_code_from_the_server_gets_a_plex_owner_back_in(self) -> None:
        from projectionist.sign_in_code import find_account, leave_note

        owner = self.owner()
        self.set_up(owner)
        data_dir = Path(self._tmpdir.name)
        code = leave_note(data_dir, find_account(data_dir, "owner-1")["id"])
        with self.assertRaises(LookupError):
            find_account(data_dir, "member-1")
        client = self.browser()
        self.plex(client)
        self.assertEqual(client.post(STEP, json={"code": code}).status_code, 200)
        self.assertTrue(self.signed_in(client))
        self.assertFalse(self.signed_in(owner))
        self.assertTrue(client.get("/api/auth/owner-code").json()["remind"])

    # --- setting up ---------------------------------------------------------
    def test_an_abandoned_replacement_leaves_the_working_code_alone(self) -> None:
        owner = self.owner()
        secret, recovery = self.set_up(owner)
        self.assertEqual(owner.post("/api/auth/owner-code/setup", json={}).status_code, 403)
        started = owner.post("/api/auth/owner-code/setup", json={"code": code_for(secret)})
        self.assertEqual(started.status_code, 200, started.text)
        new = started.json()["secret"]
        self.assertEqual(
            owner.post(
                "/api/auth/owner-code/setup/check", json={"code": current_code(new)}
            ).status_code,
            200,
        )
        client = self.browser()
        self.plex(client)
        self.assertEqual(client.post(STEP, json={"code": recovery[0]}).status_code, 200)

    def test_setup_cannot_skip_the_check(self) -> None:
        owner = self.owner()
        self.assertEqual(owner.post("/api/auth/owner-code/setup/finish").status_code, 410)
        owner.post("/api/auth/owner-code/setup", json={})
        self.assertEqual(owner.post("/api/auth/owner-code/setup/finish").status_code, 409)

    def test_setup_and_mode_are_for_owners(self) -> None:
        member = self.browser(HOME)
        self.plex(member, "member-1")
        self.assertEqual(member.get("/api/auth/owner-code").status_code, 403)
        self.assertEqual(member.post("/api/auth/owner-code/setup", json={}).status_code, 403)
        self.assertEqual(
            member.post("/api/auth/owner-code/mode", json={"mode": "off"}).status_code, 403
        )

    MODE = "/api/auth/owner-code/mode"

    def age_code(self, seconds: float) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE users SET totp_set_at = ? WHERE id = 'owner-1'", (time.time() - seconds,)
            )

    def test_changing_the_mode_needs_a_working_code(self) -> None:
        owner = self.owner()
        self.assertEqual(owner.post(self.MODE, json={"mode": "require"}).status_code, 409)
        secret, _ = self.set_up(owner)
        self.assertEqual(owner.post(self.MODE, json={"mode": "require"}).status_code, 403)
        done = owner.post(self.MODE, json={"mode": "require", "code": code_for(secret)})
        self.assertEqual((done.status_code, done.json()["mode"]), (200, "require"))
        saved = json.loads(self.settings_path.read_text())
        self.assertEqual(saved["auth"]["owner_code_mode"], "require")

    def test_an_owner_without_a_code_cannot_change_a_mode_that_is_on(self) -> None:
        owner = self.owner()
        for current, wanted in (("ask", "off"), ("require", "ask"), ("require", "off")):
            with self.subTest(current=current, wanted=wanted):
                self.mode(current)
                self.assertEqual(owner.post(self.MODE, json={"mode": wanted}).status_code, 409)
                saved = json.loads(self.settings_path.read_text())
                self.assertEqual(saved["auth"]["owner_code_mode"], current)

    def test_a_new_code_waits_a_day_before_it_lowers_the_mode(self) -> None:
        owner = self.owner()
        secret, recovery = self.set_up(owner)
        lower = {"mode": "off", "code": code_for(secret)}
        self.assertGreater(
            owner.get("/api/auth/owner-code").json()["can_lower_at"], time.time() + 23 * 3600
        )
        self.age_code(owner_code.NEW_CODE_SECONDS - 60)
        early = owner.post(self.MODE, json=lower)
        self.assertEqual((early.status_code, early.json()["detail"]), (409, owner_code.CODE_TOO_NEW))
        early = owner.post(self.MODE, json={"mode": "off", "code": recovery[0]})
        self.assertEqual(early.status_code, 409)
        self.age_code(owner_code.NEW_CODE_SECONDS + 60)
        self.assertIsNone(owner.get("/api/auth/owner-code").json()["can_lower_at"])
        # The refused try didn't use the code up.
        done = owner.post(self.MODE, json=lower)
        self.assertEqual((done.status_code, done.json()["mode"]), (200, "off"))

    def test_replacing_a_code_keeps_its_age(self) -> None:
        owner = self.owner()
        for age, waits in ((60, True), (owner_code.NEW_CODE_SECONDS + 60, False)):
            with self.subTest(age=age):
                if age == 60:
                    _, recovery = self.set_up(owner)
                self.age_code(age)
                clear_rate_limits()
                started = owner.post("/api/auth/owner-code/setup", json={"code": recovery[0]})
                new = started.json()["secret"]
                checked = owner.post(
                    "/api/auth/owner-code/setup/check", json={"code": code_for(new, -1)}
                )
                recovery = checked.json()["recovery_codes"]
                done = owner.post("/api/auth/owner-code/setup/finish").json()
                self.assertEqual(done["can_lower_at"] is not None, waits)

    def test_a_code_from_before_ages_were_kept_does_not_wait(self) -> None:
        owner = self.owner()
        secret, _ = self.set_up(owner)
        with self.db.connect() as conn:
            conn.execute("UPDATE users SET totp_set_at = NULL")
        done = owner.post(self.MODE, json={"mode": "off", "code": code_for(secret)})
        self.assertEqual(done.status_code, 200, done.text)

    def test_a_normal_settings_save_cannot_change_the_mode(self) -> None:
        owner = self.owner()
        settings = owner.get("/api/settings").json()
        settings = settings.get("settings", settings)
        settings["auth"]["owner_code_mode"] = "off"
        saved = owner.put("/api/settings", json=settings)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(
            json.loads(self.settings_path.read_text())["auth"]["owner_code_mode"], "ask"
        )

    # --- approving a device -------------------------------------------------
    def test_approving_shows_who_asks_and_needs_the_owners_code(self) -> None:
        owner = self.owner()
        secret, recovery = self.set_up(owner)
        codes = iter([code_for(secret), recovery[0]])
        cases = (
            ("/api/devices/pair/issue", "/api/devices/pair/claim", "tv"),
            ("/api/auth/device-code", "/api/auth/device-code/approve", "browser"),
        )
        for issue, approve, kind in cases:
            with self.subTest(kind=kind):
                clear_rate_limits()
                code = self.browser().post(issue, json={"label": "Den"}).json()["code"]
                found = owner.post("/api/auth/device-code/look", json={"code": code}).json()
                self.assertEqual(
                    (found["kind"], found["label"], found["asked_from"], found["needs"]),
                    (kind, "Den", "outside", "code"),
                )
                bare = owner.post(approve, json={"code": code})
                self.assertEqual(
                    (bare.status_code, bare.json()["detail"]), (403, owner_code.APPROVE_NEEDS_CODE)
                )
                wrong = owner.post(approve, json={"code": code, "owner_code": "nope"})
                self.assertEqual(wrong.status_code, 403)
                done = owner.post(approve, json={"code": code, "owner_code": next(codes)})
                self.assertEqual(done.status_code, 200, done.text)

    def test_a_mistyped_device_code_does_not_use_up_the_owners(self) -> None:
        owner = self.owner()
        _, recovery = self.set_up(owner)
        body = {"code": "ABCD-EFGH", "owner_code": recovery[0]}
        self.assertEqual(owner.post("/api/devices/pair/claim", json=body).status_code, 400)
        self.assertEqual(owner.get("/api/auth/owner-code").json()["recovery_codes_left"], 8)

    def test_not_me_ends_the_code(self) -> None:
        owner = self.owner()
        waiting = self.browser()
        issued = waiting.post("/api/auth/device-code").json()
        body = {"code": issued["code"]}
        self.assertEqual(owner.post("/api/auth/device-code/refuse", json=body).status_code, 200)
        self.assertEqual(owner.post("/api/auth/device-code/approve", json=body).status_code, 400)
        self.assertEqual(
            waiting.get(f"/api/auth/device-code/{issued['poll_token']}").status_code, 410
        )

    def test_members_approve_without_a_code(self) -> None:
        self.set_up()
        member = self.browser(HOME)
        self.plex(member, "member-1")
        code = self.browser(HOME).post("/api/devices/pair/issue", json={}).json()["code"]
        found = member.post("/api/auth/device-code/look", json={"code": code}).json()
        self.assertEqual((found["asked_from"], found["needs"]), ("home", ""))
        self.assertEqual(
            member.post("/api/devices/pair/claim", json={"code": code}).status_code, 200
        )

    def test_require_stops_an_owner_without_a_code_approving(self) -> None:
        self.mode("require")
        owner = self.owner()
        code = self.browser(HOME).post("/api/devices/pair/issue", json={}).json()["code"]
        answer = owner.post("/api/devices/pair/claim", json={"code": code})
        self.assertEqual(
            (answer.status_code, answer.json()["detail"]), (403, owner_code.APPROVE_NEEDS_SETUP)
        )

    # --- at rest ------------------------------------------------------------
    def _database_text(self) -> str:
        found = []
        for path in Path(self._tmpdir.name).glob("*.db"):
            conn = sqlite3.connect(path)
            found.append("\n".join(conn.iterdump()))
            conn.close()
        self.assertTrue(found)
        return "\n".join(found)

    def test_no_secret_is_readable_in_the_database(self) -> None:
        owner = self.owner()
        secret = owner.post("/api/auth/owner-code/setup", json={}).json()["secret"]
        self.assertNotIn(secret, self._database_text())
        owner.post("/api/auth/owner-code/setup/check", json={"code": current_code(secret)})
        owner.post("/api/auth/owner-code/setup/finish")
        text = self._database_text()
        self.assertNotIn(secret, text)
        self.assertTrue(re.search(r"enc:v1:", text))

    def test_older_plain_secrets_are_encrypted_and_still_work(self) -> None:
        secret, _ = self.set_up()
        with self.db.connect() as conn:
            conn.execute("UPDATE users SET totp_secret = ? WHERE id = 'owner-1'", (secret,))
        self.assertIn(secret, self._database_text())
        self.assertEqual(owner_code.seal_stored(self.db), 1)
        self.assertEqual(owner_code.seal_stored(self.db), 0)
        self.assertNotIn(secret, self._database_text())
        client = self.browser()
        self.plex(client)
        self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 200)

    def test_a_lost_key_refuses_every_code(self) -> None:
        secret, _ = self.set_up()
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "a-different-session-secret"
        clear_session_secret_cache()
        client = self.browser()
        self.plex(client)
        self.assertEqual(client.post(STEP, json={"code": code_for(secret)}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
