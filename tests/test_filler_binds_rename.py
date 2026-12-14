"""Filler folders live in ``live.filler_binds``; the old ``tunarr.filler_binds`` still migrates."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.config_store import (
    ENV_TO_FIELD,
    LiveSettings,
    Settings,
    TunarrSettings,
    load_merged_settings,
    save_settings,
)
from projectionist.live_channels.filler import resolve_filler_binds, settings_filler_binds
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim

OLD = "/mnt/a:/data/filler/a:ro"
NEW = "/mnt/b:/data/filler/b:ro"


def _clean_env() -> dict:
    drop = set(ENV_TO_FIELD) | {
        "PROJECTIONIST_TUNARR_FILLER_BINDS",
        "TUNARR_FILLER_BINDS",
        "PROJECTIONIST_FILLER_BINDS",
    }
    return {k: v for k, v in os.environ.items() if k not in drop}


def _raw(data_dir: Path) -> dict:
    return json.loads((data_dir / "settings.json").read_text(encoding="utf-8"))


class FillerBindsMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self._env = patch.dict(os.environ, _clean_env(), clear=True)
        self._env.start()
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"

    def tearDown(self) -> None:
        self._env.stop()
        self._tmp.cleanup()

    def _write(self, data: dict) -> None:
        (self.data_dir / "settings.json").write_text(json.dumps(data), encoding="utf-8")

    def test_old_file_copies_folders_into_the_new_key(self) -> None:
        self._write({"tunarr": {"filler_binds": [OLD]}})
        loaded = load_merged_settings(self.data_dir)
        self.assertEqual(loaded.live.filler_binds, [OLD])
        self.assertEqual(settings_filler_binds(loaded), [OLD])

    def test_the_migration_does_not_touch_the_file_until_a_save(self) -> None:
        self._write({"tunarr": {"filler_binds": [OLD]}})
        load_merged_settings(self.data_dir)
        self.assertNotIn("live", _raw(self.data_dir))

    def test_a_save_writes_the_new_key_and_mirrors_the_old_one_for_rollback(self) -> None:
        self._write({"tunarr": {"filler_binds": [OLD], "url": "http://keep.test"}})
        save_settings(self.data_dir, load_merged_settings(self.data_dir))
        raw = _raw(self.data_dir)
        self.assertEqual(raw["live"]["filler_binds"], [OLD])
        self.assertEqual(raw["tunarr"]["filler_binds"], [OLD])
        self.assertEqual(raw["tunarr"]["url"], "http://keep.test")

    def test_the_new_key_wins_when_both_are_present(self) -> None:
        self._write({"tunarr": {"filler_binds": [OLD]}, "live": {"filler_binds": [NEW]}})
        self.assertEqual(load_merged_settings(self.data_dir).live.filler_binds, [NEW])

    def test_an_emptied_new_key_is_not_refilled_from_the_old_one(self) -> None:
        self._write({"tunarr": {"filler_binds": [OLD]}, "live": {"filler_binds": []}})
        loaded = load_merged_settings(self.data_dir)
        self.assertEqual(loaded.live.filler_binds, [])
        self.assertEqual(settings_filler_binds(loaded), [])
        self.assertEqual(resolve_filler_binds(loaded), [])

    def test_clearing_the_list_stays_cleared_across_save_and_load(self) -> None:
        self._write({"tunarr": {"filler_binds": [OLD]}})
        settings = load_merged_settings(self.data_dir)
        settings.live.filler_binds = []
        save_settings(self.data_dir, settings)
        raw = _raw(self.data_dir)
        self.assertEqual(raw["live"]["filler_binds"], [])
        self.assertEqual(raw["tunarr"]["filler_binds"], [])
        self.assertEqual(load_merged_settings(self.data_dir).live.filler_binds, [])

    def test_an_edit_in_the_new_key_is_mirrored_to_the_old_key(self) -> None:
        settings = Settings(live=LiveSettings(filler_binds=[NEW]))
        save_settings(self.data_dir, settings)
        self.assertEqual(_raw(self.data_dir)["tunarr"]["filler_binds"], [NEW])

    def test_nothing_to_migrate_leaves_both_empty(self) -> None:
        self._write({"plex_url": "http://plex.test"})
        loaded = load_merged_settings(self.data_dir)
        self.assertEqual(loaded.live.filler_binds, [])


class ResolveFillerBindsOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = patch.dict(os.environ, _clean_env(), clear=True)
        self._env.start()
        import projectionist.live_channels.filler as filler

        filler._LEGACY_FILLER_ENV_WARNED = False

    def tearDown(self) -> None:
        self._env.stop()

    def test_reads_live_filler_binds(self) -> None:
        settings = Settings(live=LiveSettings(filler_binds=[NEW]))
        self.assertEqual(resolve_filler_binds(settings), [NEW])

    def test_live_wins_over_the_legacy_tunarr_copy(self) -> None:
        settings = Settings(
            live=LiveSettings(filler_binds=[NEW]), tunarr=TunarrSettings(filler_binds=[OLD])
        )
        self.assertEqual(resolve_filler_binds(settings), [NEW])

    def test_explicit_empty_live_list_does_not_fall_back_to_legacy_tunarr(self) -> None:
        settings = Settings(
            live=LiveSettings(filler_binds=[]), tunarr=TunarrSettings(filler_binds=[OLD])
        )
        self.assertEqual(settings_filler_binds(settings), [])
        self.assertEqual(resolve_filler_binds(settings), [])

    def test_falls_back_to_the_legacy_copy_when_live_is_absent(self) -> None:
        settings = SimpleNamespace(tunarr=SimpleNamespace(filler_binds=[OLD]))
        self.assertEqual(resolve_filler_binds(settings), [OLD])

    def test_bare_host_paths_map_under_data_filler(self) -> None:
        settings = Settings(live=LiveSettings(filler_binds=["/mnt/commercials"]))
        self.assertEqual(
            resolve_filler_binds(settings), ["/mnt/commercials:/data/filler/commercials:ro"]
        )

    def test_the_host_mount_variable_is_not_read_by_the_app(self) -> None:
        os.environ["PROJECTIONIST_FILLER_BINDS"] = "/host/x:/data/filler/x:ro"
        settings = Settings(live=LiveSettings(filler_binds=[NEW]))
        self.assertEqual(resolve_filler_binds(settings), [NEW])
        self.assertEqual(resolve_filler_binds(Settings()), [])

    def test_the_deprecated_env_still_wins_and_warns_once(self) -> None:
        os.environ["PROJECTIONIST_TUNARR_FILLER_BINDS"] = "/env:/data/filler/env:ro"
        settings = Settings(live=LiveSettings(filler_binds=[NEW]))
        with self.assertLogs("projectionist.live_channels.filler", level="WARNING") as logs:
            self.assertEqual(resolve_filler_binds(settings), ["/env:/data/filler/env:ro"])
            self.assertEqual(resolve_filler_binds(settings), ["/env:/data/filler/env:ro"])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("deprecated", logs.output[0])


class FillerBindsSettingsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _clean_env(), clear=True)
        self._env.start()
        os.environ["DATA_DIR"] = self._tmp.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "filler-rename-session-secret-xxxx"
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        self.data_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        self._env.stop()
        self._tmp.cleanup()

    def _saved(self) -> Settings:
        return Settings.load(self.data_dir / "settings.json")

    def test_get_settings_reports_live_filler_binds_from_an_old_file(self) -> None:
        (self.data_dir / "settings.json").write_text(
            json.dumps({"tunarr": {"filler_binds": [OLD]}}), encoding="utf-8"
        )
        body = self.client.get("/api/settings").json()
        self.assertEqual(body["live"]["filler_binds"], [OLD])

    def test_put_saves_the_new_key_and_the_form_roundtrip_can_clear_it(self) -> None:
        body = self.client.get("/api/settings").json()
        body["live"] = {"filler_binds": [NEW]}
        self.assertEqual(self.client.put("/api/settings", json=body).status_code, 200)
        self.assertEqual(self._saved().live.filler_binds, [NEW])

        again = self.client.get("/api/settings").json()
        self.assertEqual(again["live"]["filler_binds"], [NEW])
        again["live"] = {"filler_binds": []}
        self.assertEqual(self.client.put("/api/settings", json=again).status_code, 200)
        self.assertEqual(self._saved().live.filler_binds, [])
        self.assertEqual(self._saved().tunarr.filler_binds, [])

    def test_a_stale_tab_that_sends_only_the_old_key_is_still_saved(self) -> None:
        body = self.client.get("/api/settings").json()
        body.pop("live")
        body["tunarr"] = {**body["tunarr"], "filler_binds": [OLD]}
        self.assertEqual(self.client.put("/api/settings", json=body).status_code, 200)
        self.assertEqual(self._saved().live.filler_binds, [OLD])

    def test_a_partial_put_keeps_the_saved_folders(self) -> None:
        save_settings(self.data_dir, Settings(live=LiveSettings(filler_binds=[NEW])))
        self.assertEqual(
            self.client.put("/api/settings", json={"sync_reviews_to_plex": False}).status_code, 200
        )
        self.assertEqual(self._saved().live.filler_binds, [NEW])


if __name__ == "__main__":
    unittest.main()
