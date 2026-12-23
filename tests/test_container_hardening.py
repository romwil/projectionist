"""SEC-035: every shipped way to start the container drops the same privileges."""

from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CAPS = {"CHOWN", "DAC_OVERRIDE", "SETGID", "SETUID"}


def _flags(text: str) -> dict[str, object]:
    return {
        "read_only": bool(re.search(r"(?<!\S)--read-only(?!\S)", text)),
        "tmpfs": bool(re.search(r"--tmpfs[ =]/tmp:", text)),
        "drop": set(re.findall(r"--cap-drop[ =](\w+)", text)),
        "add": set(re.findall(r"--cap-add[ =](\w+)", text)),
        "nnp": bool(re.search(r"--security-opt[ =]no-new-privileges:true", text)),
    }


LOCKED = {"read_only": True, "tmpfs": True, "drop": {"ALL"}, "add": CAPS, "nnp": True}


class ContainerHardeningTests(unittest.TestCase):
    def test_compose_files_drop_privileges(self) -> None:
        for name in ("docker-compose.yml", "docker-compose.unraid.yml"):
            with self.subTest(name):
                service = yaml.safe_load((ROOT / name).read_text())["services"]["projectionist"]
                self.assertIs(service["read_only"], True)
                self.assertTrue(any(str(entry).startswith("/tmp") for entry in service["tmpfs"]))
                self.assertEqual(service["cap_drop"], ["ALL"])
                self.assertEqual(set(service["cap_add"]), CAPS)
                self.assertIn("no-new-privileges:true", service["security_opt"])
                self.assertNotIn("privileged", service)

    def test_rollout_template_and_ci_drop_the_same_privileges(self) -> None:
        for name in ("scripts/unraid-rollout.sh", ".github/workflows/ci.yml"):
            with self.subTest(name):
                self.assertEqual(_flags((ROOT / name).read_text()), LOCKED)
        for name in (f"{d}/{n}.xml" for d in ("unraid", "templates") for n in ("projectionist", "curatorx")):
            with self.subTest(name):
                extra = re.search(r"<ExtraParams>(.*?)</ExtraParams>", (ROOT / name).read_text())
                assert extra is not None
                self.assertEqual(_flags(extra.group(1)), LOCKED)
                self.assertNotIn("--group-add", extra.group(1))

    def test_unraid_templates_are_valid_xml(self) -> None:
        # Release notes land in <Changes>; a bare & or < there breaks the template.
        for path in [*ROOT.glob("unraid/*.xml"), *ROOT.glob("templates/*.xml")]:
            with self.subTest(path.name):
                self.assertEqual(ET.parse(path).getroot().tag, "Container")

    def test_library_folders_stay_writable(self) -> None:
        # Copies are saved beside the original and Investigate renames files.
        for name in ("docker-compose.yml", "docker-compose.unraid.yml"):
            volumes = yaml.safe_load((ROOT / name).read_text())["services"]["projectionist"]["volumes"]
            for target in ("/tv", "/movies"):
                with self.subTest(name=name, target=target):
                    self.assertTrue(any(v.endswith(f":{target}") for v in volumes))

    def test_sqlite_scratch_is_in_the_data_folder(self) -> None:
        # VACUUM writes a full copy of the database; a tmpfs /tmp is too small.
        self.assertIn("ENV SQLITE_TMPDIR=/config/", (ROOT / "Dockerfile").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp) / "config" / ".sqlite-tmp"
            subprocess.run(
                ["sh", str(ROOT / "scripts/docker-entrypoint.sh"), "true"],
                check=True,
                env={"PATH": "/usr/bin:/bin", "SQLITE_TMPDIR": str(scratch)},
            )
            self.assertTrue(scratch.is_dir())


if __name__ == "__main__":
    unittest.main()
