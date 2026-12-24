"""The Unraid template has to work for someone who accepts its defaults."""

from __future__ import annotations

import re
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from projectionist.live_channels.filler import parse_filler_binds

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "projectionist.xml"
MEDIA = {
    "/tv": "PROJECTIONIST_TV_MEDIA",
    "/movies": "PROJECTIONIST_MOVIE_MEDIA",
    "/preroll": "PROJECTIONIST_PREROLL_MEDIA",
}
SECRET = re.compile(r"(TOKEN|API_KEY|PASSWORD|SECRET|SECRETS_KEY)$")


class UnraidTemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = ET.parse(TEMPLATE).getroot()
        self.configs = {c.get("Target"): c for c in self.root.findall("Config")}

    def value(self, target: str) -> str:
        """What Unraid passes: the value, or the default when it is blank."""
        config = self.configs[target]
        return (config.text or "") or (config.get("Default") or "")

    def test_the_servers_time_zone_is_kept(self) -> None:
        # Unraid passes its own TZ first; one from the template would replace it.
        self.assertNotIn("TZ", self.configs)

    def test_library_folders_are_chosen_not_guessed(self) -> None:
        # Unraid creates a missing host folder, so a guess makes a stray share.
        for target in MEDIA:
            with self.subTest(target):
                self.assertEqual(self.value(target), "")
                self.assertEqual(self.configs[target].get("Mode"), "rw")
                self.assertEqual(self.configs[target].get("Required"), "false")

    def test_library_settings_name_folders_the_container_can_see(self) -> None:
        for target, variable in MEDIA.items():
            with self.subTest(variable):
                self.assertEqual(self.value(variable), target)

    def test_the_filler_path_people_are_told_to_enter_is_the_mounted_one(self) -> None:
        # Live maps a bare path by its folder name, so the host path would not match.
        target = "/data/filler/commercials"
        self.assertIn(f"add {target} ", self.configs[target].get("Description") or "")
        self.assertEqual(parse_filler_binds([target]), [f"{target}:{target}:ro"])

    def test_a_new_install_must_set_the_setup_passcode(self) -> None:
        # Without it a new install stops at the lock page.
        password = self.configs["PROJECTIONIST_OWNER_PASSWORD"]
        self.assertEqual(password.get("Required"), "true")
        self.assertEqual(password.get("Display"), "always")

    def test_secrets_are_masked_and_blank(self) -> None:
        for target, config in self.configs.items():
            if config.get("Type") == "Variable" and SECRET.search(target or ""):
                with self.subTest(target):
                    self.assertEqual(config.get("Mask"), "true")
                    self.assertEqual(self.value(target or ""), "")

    def test_every_variable_is_one_the_app_reads(self) -> None:
        source = subprocess.run(
            ["grep", "-rhoE", "--include=*.py", r"[A-Z][A-Z0-9_]{3,}", str(ROOT / "projectionist")],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
        names = set(source) | {f"PROJECTIONIST_{name}" for name in source}
        for target, config in self.configs.items():
            if config.get("Type") == "Variable":
                with self.subTest(target):
                    self.assertIn(target, names)

    def test_a_crash_restarts_but_unraid_keeps_autostart(self) -> None:
        # unless-stopped would start the container behind Unraid's Autostart switch.
        extra = self.root.findtext("ExtraParams") or ""
        self.assertRegex(extra, r"--restart=on-failure(:\d+)?(\s|$)")

    def test_release_notes_stay_short(self) -> None:
        # Unraid saves the whole file on the USB stick for every install.
        changes = self.root.findtext("Changes") or ""
        self.assertLessEqual(len(re.findall(r"^### ", changes, flags=re.MULTILINE)), 10)
        self.assertIn("CHANGELOG.md", changes)


if __name__ == "__main__":
    unittest.main()
