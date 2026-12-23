"""generate-release-notes.sh keeps generated_at when releases are unchanged."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate-release-notes.sh"
CHANGELOG = ROOT / "CHANGELOG.md"


class GenerateReleaseNotesStableTests(unittest.TestCase):
    def test_second_run_keeps_generated_at_when_releases_match(self) -> None:
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(CHANGELOG.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            scripts_dir = work / "scripts"
            scripts_dir.mkdir()
            script = scripts_dir / "generate-release-notes.sh"
            changelog = work / "CHANGELOG.md"
            out = work / "frontend" / "public" / "release-notes.json"
            out.parent.mkdir(parents=True)
            shutil.copy2(CHANGELOG, changelog)
            shutil.copy2(SCRIPT, script)
            script.chmod(0o755)

            env = {**os.environ}
            first = subprocess.run(
                [str(script)],
                cwd=str(work),
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertTrue(out.is_file(), first.stdout + first.stderr)
            before = out.read_bytes()
            stamped = json.loads(before)["generated_at"]
            self.assertTrue(isinstance(stamped, str) and stamped)

            time.sleep(1.1)
            second = subprocess.run(
                [str(script)],
                cwd=str(work),
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(second.returncode, 0, second.stderr)
            after = out.read_bytes()
            self.assertEqual(after, before)
            self.assertEqual(json.loads(after)["generated_at"], stamped)
