"""settings.json never takes an environment secret, and every write says who wrote it."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import ENV_TO_FIELD, Settings, load_merged_settings, save_settings
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim

SAVED = "saved-light-key"
ENV = "env-free-key"
_OS_ENV = (
    "PROJECTIONIST_OPENSUBTITLES_API_KEY",
    "OPENSUBTITLES_API_KEY",
    "PROJECTIONIST_OPENSUBTITLES_USERNAME",
    "PROJECTIONIST_OPENSUBTITLES_PASSWORD",
)


def _clean_env() -> dict:
    """No variable that maps to a setting: other tests may leave one behind."""
    drop = set(_OS_ENV) | set(ENV_TO_FIELD)
    return {key: value for key, value in os.environ.items() if key not in drop}


class WriteGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmpdir.name)
        self.path = self.data_dir / "settings.json"
        self._env = patch.dict(os.environ, _clean_env(), clear=True)
        self._env.start()
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "write-guard-session-secret-xxxxxxxx"
        clear_session_secret_cache()
        settings = Settings()
        settings.opensubtitles_api_key = SAVED
        settings.tmdb_api_key = "tmdb-key"
        save_settings(self.data_dir, settings)

    def tearDown(self) -> None:
        self._env.stop()
        clear_session_secret_cache()
        self._tmpdir.cleanup()

    def _file_key(self) -> str:
        return Settings.load(self.path).opensubtitles_api_key

    def test_any_writer_keeps_the_saved_key_while_the_environment_sets_one(self) -> None:
        os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"] = ENV
        merged = load_merged_settings(self.data_dir)
        self.assertEqual(merged.opensubtitles_api_key, ENV)
        merged.tvdb_api_key = "another-change"
        with self.assertLogs("projectionist.config_store", level="INFO") as logs:
            save_settings(self.data_dir, merged)
        self.assertEqual(self._file_key(), SAVED)
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn(ENV, raw)
        joined = "\n".join(logs.output)
        kept = next(row for row in logs.output if "kept the saved value of" in row)
        self.assertIn("opensubtitles_api_key", kept)
        self.assertNotIn(ENV, joined)
        self.assertNotIn(SAVED, joined)

    def test_a_new_value_typed_while_the_environment_is_set_is_saved(self) -> None:
        os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"] = ENV
        merged = load_merged_settings(self.data_dir)
        merged.opensubtitles_api_key = "typed-new-key"
        save_settings(self.data_dir, merged)
        self.assertEqual(self._file_key(), "typed-new-key")

    def test_without_the_environment_the_saved_key_is_used_and_kept(self) -> None:
        merged = load_merged_settings(self.data_dir)
        merged.tvdb_api_key = "x"
        save_settings(self.data_dir, merged)
        self.assertEqual(self._file_key(), SAVED)

    def test_a_write_names_its_caller_and_the_changed_fields_only(self) -> None:
        settings = Settings.load(self.path)
        settings.tautulli_url = "http://tautulli.test:8181"
        with self.assertLogs("projectionist.config_store", level="INFO") as logs:
            save_settings(self.data_dir, settings)
        line = next(row for row in logs.output if "settings.json written by" in row)
        self.assertIn(
            f"{__name__}:test_a_write_names_its_caller_and_the_changed_fields_only", line
        )
        self.assertIn("changed: tautulli_url", line)
        self.assertNotIn("tautulli.test", line)

    def test_clearing_a_saved_secret_warns_with_the_writer(self) -> None:
        settings = Settings.load(self.path)
        settings.opensubtitles_api_key = ""
        with self.assertLogs("projectionist.config_store", level="WARNING") as logs:
            save_settings(self.data_dir, settings)
        line = "\n".join(logs.output)
        self.assertIn("clears saved secret(s): opensubtitles_api_key", line)
        self.assertIn(__name__, line)
        self.assertNotIn(SAVED, line)
        self.assertEqual(self._file_key(), "")


class CardSaveWithEnvironmentKeyTests(unittest.TestCase):
    """Production, 2026-12-01: clearing the username saved the host key over the saved one."""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _clean_env(), clear=True)
        self._env.start()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "card-save-env-session-secret-xxxx"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        self._env.stop()
        self._tmpdir.cleanup()

    def test_saving_the_card_keeps_the_saved_key(self) -> None:
        body = self.client.get("/api/settings").json()
        body.update({"opensubtitles_api_key": SAVED, "opensubtitles_username": "romwil"})
        self.assertEqual(self.client.put("/api/settings", json=body).status_code, 200)
        os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"] = ENV

        again = self.client.get("/api/settings").json()
        self.assertEqual(again["opensubtitles_api_key_source"], "env")
        again["opensubtitles_username"] = ""
        saved = self.client.put("/api/settings", json=again)
        self.assertEqual(saved.status_code, 200, saved.text)

        stored = Settings.load(Path(self._tmpdir.name) / "settings.json")
        self.assertEqual(stored.opensubtitles_api_key, SAVED)
        self.assertEqual(stored.opensubtitles_username, "")

        del os.environ["PROJECTIONIST_OPENSUBTITLES_API_KEY"]
        effective = load_merged_settings(Path(self._tmpdir.name))
        self.assertEqual(effective.opensubtitles_api_key, SAVED)


if __name__ == "__main__":
    unittest.main()
