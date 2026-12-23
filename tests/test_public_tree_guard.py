"""The public-tree guard: no screenshot images under e2e/visual/, no stray private addresses."""
from __future__ import annotations

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_public_tree", ROOT / "scripts/security/check-public-tree.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


def make_repo(files: dict[str, bytes]) -> Path:
    root = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    allow = (ROOT / guard.ALLOWLIST).read_bytes()
    files = {guard.ALLOWLIST: allow, **files}
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


class PublicTreeGuardTests(unittest.TestCase):
    def test_this_repo_passes(self) -> None:
        self.assertEqual(guard.check(ROOT), [])

    def test_image_under_e2e_visual_fails(self) -> None:
        root = make_repo({"e2e/visual/baseline/desktop/explore.png": b"\x89PNG\r\n"})
        problems = guard.check(root)
        self.assertEqual(len(problems), 1)
        self.assertIn("stored privately", problems[0])

    def test_image_elsewhere_passes(self) -> None:
        root = make_repo({"frontend/public/icon.png": b"\x89PNG\r\n"})
        self.assertEqual(guard.check(root), [])

    def test_private_address_outside_allowlist_fails(self) -> None:
        # Built at run time so this file does not trip the guard itself.
        addr = ".".join(["10", "44", "2", "7"])
        root = make_repo({"docs/note.md": f"Prod is http://{addr}:8788 on the LAN.\n".encode()})
        problems = guard.check(root)
        self.assertEqual(len(problems), 1)
        self.assertIn("docs/note.md:1", problems[0])
        self.assertIn(addr, problems[0])

    def test_allowlisted_and_public_addresses_pass(self) -> None:
        text = b"192.168.1.20, 172.17.0.1, 10.0.0.8, 127.0.0.1, 8.8.8.8, version 1.47.10.2\n"
        root = make_repo({"tests/fixture.py": text})
        self.assertEqual(guard.check(root), [])


if __name__ == "__main__":
    unittest.main()
