"""Verify GET /api/library/feeds/hub exposes member-scoped curator identity."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class TestExploreHubCurator(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self._env_patch = patch.dict(
            os.environ,
            {
                "DATA_DIR": str(self.data_dir),
                "PROJECTIONIST_SKIP_DOTENV": "1",
            },
        )
        self._env_patch.start()
        # An earlier test's manager points at a database that is already deleted.
        from projectionist.web.jobs import reset_job_manager_for_tests

        reset_job_manager_for_tests()
        self.addCleanup(reset_job_manager_for_tests)
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        self.client.close()
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_hub_includes_default_curator_identity(self) -> None:
        resp = self.client.get("/api/library/feeds/hub")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        curator = body.get("curator")
        self.assertIsInstance(curator, dict)
        self.assertTrue(curator.get("name"))
        self.assertTrue(curator.get("accent", "").startswith("#"))
        self.assertEqual(len(curator.get("initial", "")), 1)


if __name__ == "__main__":
    unittest.main()
