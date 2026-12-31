"""SEC-019: owner passwords need a sign-in code. New passwords skip the common list."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from projectionist.web.account_throttle import GENERIC_LOGIN_DETAIL, clear_account_throttle
from projectionist.web.passwords import COMMON_PASSWORD_DETAIL, SHORT_PASSWORD_DETAIL, password_rejection
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import SESSION_COOKIE_NAME
from projectionist.web.owner_code import CODE_USED
from projectionist.web.totp import SIGN_IN_CODE_REQUIRED, current_code, totp_matches


class PasswordListTests(unittest.TestCase):
    def test_short_and_common_passwords_are_refused(self) -> None:
        self.assertEqual(password_rejection("short"), SHORT_PASSWORD_DETAIL)
        self.assertEqual(password_rejection("password123"), COMMON_PASSWORD_DETAIL)
        self.assertEqual(password_rejection("Password123"), COMMON_PASSWORD_DETAIL)
        self.assertIsNone(password_rejection("correct-horse"))

    def test_rfc6238_sha1_vector(self) -> None:
        from projectionist.web.totp import totp_at

        secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(totp_at(secret, 59 // 30), "287082")
        self.assertEqual(totp_at(secret, 1111111109 // 30), "081804")


class OwnerSignInCodeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-owner-totp-secret"
        from projectionist.web.session_tokens import clear_session_secret_cache

        clear_session_secret_cache()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        clear_rate_limits()
        clear_account_throttle()
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {
                        "mode": "local",
                        "plex_login_enabled": False,
                        "local_login_enabled": True,
                    },
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        from projectionist.web.auth import _hash_password

        self.db = app_mod._db()
        self.db.create_local_user(
            user_id="ada",
            display_name="Ada",
            password_hash=_hash_password("correct-horse"),
            role="owner",
        )
        self.db.create_local_user(
            user_id="beau",
            display_name="Beau",
            password_hash=_hash_password("correct-horse"),
            role="member",
        )

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_rate_limits()
        clear_account_throttle()
        from projectionist.web.session_tokens import clear_session_secret_cache

        clear_session_secret_cache()
        for key in (
            "PROJECTIONIST_SKIP_DOTENV",
            "LLM_PROVIDER",
            "DATA_DIR",
            "PROJECTIONIST_SESSION_SECRET",
        ):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _login(self, username: str, password: str = "correct-horse", **extra: object):
        body = {"username": username, "password": password, **extra}
        return self.client.post("/api/auth/local/login", json=body)

    def test_wrong_password_matches_a_missing_account(self) -> None:
        missing = self._login("nobody", "not-the-password")
        known = self._login("Ada", "not-the-password")
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(missing.json(), known.json())
        self.assertEqual(missing.json()["detail"], GENERIC_LOGIN_DETAIL)
        self.assertNotIn("secret", missing.json())
        self.assertNotIn("secret", known.json())
        features = self.client.get("/api/features")
        self.assertNotIn("secret", features.text)
        self.assertNotIn("recovery_codes", features.text)

    def test_owner_password_sets_up_a_code_before_a_session(self) -> None:
        setup = self._login("Ada")
        self.assertEqual(setup.status_code, 401, setup.text)
        body = setup.json()
        self.assertEqual(body["detail"], "Set up a sign-in code to finish signing in.")
        self.assertTrue(body["secret"])
        self.assertEqual(len(body["recovery_codes"]), 8)
        self.assertNotIn("correct-horse", json.dumps(body))
        self.assertIsNone(setup.cookies.get(SESSION_COOKIE_NAME))

        # The step before this one, so the current code is still unused below.
        code = current_code(body["secret"], now=time.time() - 30)
        self.assertTrue(totp_matches(body["secret"], code))
        clear_rate_limits()
        signed_in = self._login("Ada", code=code)
        self.assertEqual(signed_in.status_code, 200, signed_in.text)
        self.assertTrue(signed_in.json()["authenticated"])

        clear_rate_limits()
        again = self._login("Ada")
        self.assertEqual(again.status_code, 401)
        self.assertEqual(again.json(), {"detail": SIGN_IN_CODE_REQUIRED})
        self.assertNotIn("secret", again.json())

        clear_rate_limits()
        with_code = self._login("Ada", code=current_code(body["secret"]))
        self.assertEqual(with_code.status_code, 200, with_code.text)

    def test_a_sign_in_code_works_once(self) -> None:
        secret = self._login("Ada").json()["secret"]
        first = current_code(secret, now=time.time() - 30)
        second = current_code(secret)
        for code in (first, second):
            clear_rate_limits()
            self.assertEqual(self._login("Ada", code=code).status_code, 200)
            self.client.cookies.clear()
            clear_rate_limits()
            replay = self._login("Ada", code=code)
            self.assertEqual(replay.status_code, 401, replay.text)
            self.assertEqual(replay.json()["detail"], CODE_USED)
            self.assertIsNone(replay.cookies.get(SESSION_COOKIE_NAME))
        with self.db.connect() as conn:
            set_at = conn.execute("SELECT totp_set_at FROM users WHERE id = 'ada'").fetchone()[0]
        self.assertAlmostEqual(set_at, time.time(), delta=60)

    def test_recovery_code_works_once(self) -> None:
        setup = self._login("Ada")
        recovery = setup.json()["recovery_codes"][0]
        clear_rate_limits()
        self._login("Ada", code=current_code(setup.json()["secret"]))
        self.client.cookies.clear()
        clear_rate_limits()
        used = self._login("Ada", code=recovery)
        self.assertEqual(used.status_code, 200, used.text)
        self.client.cookies.clear()
        clear_rate_limits()
        replay = self._login("Ada", code=recovery)
        self.assertEqual(replay.status_code, 401)
        self.assertEqual(replay.json()["detail"], "That sign-in code isn't valid.")

    def test_member_password_signs_in_until_the_owner_requires_a_code(self) -> None:
        member = self._login("Beau")
        self.assertEqual(member.status_code, 200, member.text)
        self.client.cookies.clear()
        settings = json.loads((Path(self._tmpdir.name) / "settings.json").read_text(encoding="utf-8"))
        settings["auth"]["require_totp"] = True
        (Path(self._tmpdir.name) / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        clear_rate_limits()
        challenged = self._login("Beau")
        self.assertEqual(challenged.status_code, 401, challenged.text)
        self.assertIn("secret", challenged.json())

    def test_a_new_common_password_is_refused(self) -> None:
        self._login("Beau")
        changed = self.client.post(
            "/api/auth/password",
            json={"current_password": "correct-horse", "new_password": "password123"},
        )
        self.assertEqual(changed.status_code, 400, changed.text)
        self.assertEqual(changed.json()["detail"], COMMON_PASSWORD_DETAIL)


    # -- a lost code (OPS-032) -------------------------------------------------

    def _enrolled_owner(self) -> str:
        secret = self._login("Ada").json()["secret"]
        clear_rate_limits()
        self.assertEqual(self._login("Ada", code=current_code(secret)).status_code, 200)
        clear_rate_limits()
        return secret

    def _reset(self, name: str) -> tuple[int, str]:
        import contextlib
        import io
        import re

        from projectionist.sign_in_code import _main

        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
            status = _main(["reset", name, "--data-dir", self._tmpdir.name])
        found = re.search(r"^    (\S+)$", printed.getvalue(), re.MULTILINE)
        return status, found.group(1) if found else ""

    def _note(self) -> Path:
        from projectionist.sign_in_code import note_path

        return note_path(Path(self._tmpdir.name))

    def test_the_one_time_code_opens_nothing_without_the_password(self) -> None:
        self._enrolled_owner()
        status, once = self._reset("ada")
        self.assertEqual(status, 0)
        self.assertEqual(self._note().stat().st_mode & 0o777, 0o600)
        self.assertNotIn(once, self._note().read_text(encoding="utf-8"))
        self.assertEqual(self._login("Ada", "not-the-password", code=once).status_code, 401)
        # The password alone doesn't start a new setup while the note waits.
        self.assertEqual(self._login("Ada").json(), {"detail": SIGN_IN_CODE_REQUIRED})
        wrong = self._login("Ada", code="AAAA-BBBB")
        self.assertEqual(wrong.json()["detail"], "That sign-in code isn't valid.")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertTrue(self._note().exists())

    def test_a_reset_signs_out_everywhere_and_works_once(self) -> None:
        old_secret = self._enrolled_owner()
        _, once = self._reset("Ada")
        started = self._login("Ada", code=once)
        self.assertEqual(started.status_code, 401, started.text)
        body = started.json()
        self.assertNotEqual(body["secret"], old_secret)
        self.assertEqual(len(body["recovery_codes"]), 8)
        self.assertFalse(self._note().exists())
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        clear_rate_limits()
        self.assertEqual(self._login("Ada", code=current_code(body["secret"])).status_code, 200)
        clear_rate_limits()
        again = self._login("Ada", code=once)
        self.assertEqual(again.json()["detail"], "That sign-in code isn't valid.")
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT target_id FROM security_audit_log WHERE event = 'sign_in_code_reset'"
            ).fetchall()
        self.assertEqual([row["target_id"] for row in rows], ["ada"])

    def test_a_note_for_someone_else_an_old_one_or_a_broken_one_is_refused(self) -> None:
        from projectionist.sign_in_code import leave_note

        self._enrolled_owner()
        data_dir = Path(self._tmpdir.name)
        refused = {"detail": "That sign-in code isn't valid."}
        other = leave_note(data_dir, "beau")
        self.assertEqual(self._login("Ada", code=other).json(), refused)
        self.assertTrue(self._note().exists())
        for offset in (-16 * 60, 3600):
            clear_rate_limits()
            clear_account_throttle()
            once = leave_note(data_dir, "ada", now=time.time() + offset)
            self.assertEqual(self._login("Ada", code=once).json(), refused)
            self.assertFalse(self._note().exists())
        self._note().write_text("[]", encoding="utf-8")
        self.assertEqual(self._login("Ada", code="AAAA-BBBB").json(), refused)

    def test_the_command_refuses_an_unknown_name(self) -> None:
        self.assertEqual(self._reset("nobody")[0], 1)
        self.assertEqual(self._reset("")[0], 1)
        self.assertFalse(self._note().exists())
