#!/usr/bin/env python3
"""Print the backend test files for one CI shard.

Usage: scripts/ci-test-shard.py <shard> <total>   (shard counts from 1)

Files are spread by run time, longest first, onto the shard with the least so
far. Times come from scripts/ci-test-durations.json (seconds per file, from a
CI run); a file not listed yet is estimated from its size at the average rate
of the listed files. The split is the same on every runner, and every file
lands on exactly one shard. Refresh the times now and then; a stale list only
makes the shards less even, never skips a test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DURATIONS = Path(__file__).with_name("ci-test-durations.json")


def estimates(files: list[Path]) -> dict[str, float]:
    known: dict[str, float] = json.loads(DURATIONS.read_text()) if DURATIONS.exists() else {}
    sized = [(known[str(p)], p.stat().st_size) for p in files if str(p) in known]
    rate = sum(t for t, _ in sized) / max(1, sum(b for _, b in sized)) if sized else 1.0
    return {str(p): float(known.get(str(p), p.stat().st_size * rate)) for p in files}


def shards(total: int, root: Path = Path("tests")) -> list[list[str]]:
    files = sorted(root.rglob("test_*.py"))
    cost = estimates(files)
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
    if not 1 <= shard <= total:
        raise SystemExit(f"shard must be 1..{total}")
    print("\n".join(sorted(shards(total)[shard - 1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
