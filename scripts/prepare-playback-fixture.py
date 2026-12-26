#!/usr/bin/env python3
"""Make the ready copy of one playback fixture, the way the app makes them.

Run with PROJECTIONIST_FIXTURE_MEDIA_DIR set, before the fixture server starts.

Usage:
  python3 scripts/prepare-playback-fixture.py DATA_DIR RATING_KEY
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from projectionist.engine.beside_copies import make_copy
from projectionist.engine.fixture_source import try_fixture_media_source


def _run(command: list[str], _destination: Path) -> str:
    return "complete" if subprocess.run(command, check=False).returncode == 0 else "failed"


def main() -> int:
    data_dir, key = Path(sys.argv[1]), sys.argv[2]
    source = try_fixture_media_source()
    probes = data_dir / "engine" / "probes"
    asset = source.locate(key, cache_dir=probes, runner=subprocess.run) if source is not None else None
    if asset is None or asset.probe is None or not asset.local_path:
        print(f"no playback fixture for {key}", file=sys.stderr)
        return 1
    made = make_copy(
        data_dir, key, Path(asset.local_path), asset.probe, plan="remux", budget_bytes=10 * 1024**3, runner=_run
    )
    print(f"ready copy of {key}: {made}")
    return 0 if made in {"made", "ready"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
