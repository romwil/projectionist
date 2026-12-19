"""One media resolver: every playback path gets its file from ``describe_title``.

Plex part path → ``pathmap`` + media roots happens in ``engine/source.py`` (and
the owner's path-mapping routes). Nothing else in ``engine/`` or ``playback/``
maps a Plex path or reads Plex's own path to open a file; backends use
``MediaAsset.local_path``. A second resolver is how one title ends up playable
on one path and "file not found" on another.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "projectionist"
SCANNED = [*sorted((ROOT / "engine").rglob("*.py")), *sorted((ROOT / "playback").rglob("*.py"))]

# Modules allowed to import the path mapper: the resolver, its package and the owner routes.
PATHMAP_IMPORTERS = {"engine/pathmap.py", "engine/__init__.py", "engine/source.py", "engine/routes.py"}
# Modules allowed to ask Plex for a part path.
PART_PATH_USERS = {"engine/routes.py", "engine/source.py"}


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


class SingleMediaResolverTests(unittest.TestCase):
    def test_the_modules_are_found(self) -> None:
        names = {_rel(path) for path in SCANNED}
        self.assertIn("engine/source.py", names)
        self.assertIn("playback/backends/file.py", names)

    def test_only_the_resolver_imports_the_path_mapper(self) -> None:
        offenders = []
        for path in SCANNED:
            for node in ast.walk(_tree(path)):
                module = ""
                if isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    names = {alias.name for alias in node.names}
                    if module == "projectionist.engine" and "pathmap" in names:
                        module = "projectionist.engine.pathmap"
                elif isinstance(node, ast.Import):
                    module = next((a.name for a in node.names if a.name.endswith("engine.pathmap")), "")
                if module == "projectionist.engine.pathmap" and _rel(path) not in PATHMAP_IMPORTERS:
                    offenders.append(_rel(path))
        self.assertEqual(offenders, [])

    def test_only_the_resolver_asks_plex_for_part_paths(self) -> None:
        offenders = []
        for path in SCANNED:
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Name) and node.id == "plex_part_paths" and _rel(path) not in PART_PATH_USERS:
                    offenders.append(_rel(path))
                if isinstance(node, ast.Attribute) and node.attr == "plex_part_paths" and _rel(path) not in PART_PATH_USERS:
                    offenders.append(_rel(path))
        self.assertEqual(offenders, [])

    def test_native_playback_opens_only_the_resolved_local_path(self) -> None:
        """``playback/`` never reads ``source_path`` (Plex's path); it plays ``local_path``."""
        offenders = []
        for path in sorted((ROOT / "playback").rglob("*.py")):
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Attribute) and node.attr == "source_path":
                    offenders.append(f"{_rel(path)}:{node.lineno}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
