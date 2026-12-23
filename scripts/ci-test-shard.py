#!/usr/bin/env python3
"""Print the test files for one CI shard.

Usage: scripts/ci-test-shard.py <shard> <total> [backend|e2e]   (shard counts from 1)

Files are spread by run time, longest first, onto the shard with the least so
far. Times come from scripts/ci-test-durations.json (backend) and
scripts/ci-e2e-durations.json (browser): seconds per file, from a CI run. A
file not listed yet is estimated from its size at the average rate of the
listed files. The split is the same on every runner, and every file lands on
exactly one shard. Refresh the times now and then; a stale list only makes the
shards less even, never skips a test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# suite: (folder, file pattern, measured times)
SUITES = {
    "backend": ("tests", "test_*.py", "ci-test-durations.json"),
    "e2e": ("e2e", "*.spec.ts", "ci-e2e-durations.json"),
}


def estimates(files: list[Path], durations: Path) -> dict[str, float]:
    known: dict[str, float] = json.loads(durations.read_text()) if durations.exists() else {}
    sized = [(known[str(p)], p.stat().st_size) for p in files if str(p) in known]
    rate = sum(t for t, _ in sized) / max(1, sum(b for _, b in sized)) if sized else 1.0
    return {str(p): float(known.get(str(p), p.stat().st_size * rate)) for p in files}


def shards(total: int, suite: str = "backend") -> list[list[str]]:
    root, pattern, durations = SUITES[suite]
    files = sorted(Path(root).rglob(pattern))
    cost = estimates(files, Path(__file__).with_name(durations))
    order = sorted(cost, key=lambda f: (-cost[f], f))
    buckets: list[list[str]] = [[] for _ in range(total)]
    loads = [0.0] * total
    for name in order:
        i = loads.index(min(loads))
        buckets[i].append(name)
        loads[i] += cost[name]
    return buckets


def main() -> int:
    shard, total = int(sys.argv[1]), int(sys.argv[2])
    suite = sys.argv[3] if len(sys.argv) > 3 else "backend"
    if not 1 <= shard <= total:
        raise SystemExit(f"shard must be 1..{total}")
    print("\n".join(sorted(shards(total, suite)[shard - 1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
