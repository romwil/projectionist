"""Remux must not fill a pipe with ffmpeg stats."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from projectionist.engine.remux import remux_command, start_remux


class RemuxNostatsTests(unittest.TestCase):
    def test_remux_command_includes_nostats(self) -> None:
        cmd = remux_command("ffmpeg", Path("film.mkv"))
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("-nostats", cmd)
        self.assertLess(cmd.index("-nostats"), cmd.index("-y"))

    def test_start_remux_does_not_pipe_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "film.mkv"
            source.write_bytes(b"x")
            session = root / "session"
            fake = MagicMock()
            with patch("subprocess.Popen", return_value=fake) as popen:
                process = start_remux(
                    source,
                    session,
                    probe=None,
                    file_size=1,
                    duration_ms=1_000,
                    ffmpeg="ffmpeg",
                )
            self.assertIs(process, fake)
            kwargs = popen.call_args.kwargs
            self.assertIsNot(kwargs.get("stderr"), subprocess.PIPE)
            self.assertTrue((session / "av" / "ffmpeg.log").is_file())
