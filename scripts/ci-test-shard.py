#!/usr/bin/env python3
"""Print the backend test files for one CI shard.

Usage: scripts/ci-test-shard.py <shard> <total>   (shard counts from 1)

Files are spread by size, largest first, onto the shard with the least so far.
Size stands in for run time; the split is the same on every runner, and every
file lands on exactly one shard.
"""

from __future__ import annotations

import sys
from pathlib import Path


def shards(total: int, root: Path = Path("tests")) -> list[list[str]]:
    files = sorted(root.rglob("test_*.py"), key=lambda p: (-p.stat().st_size, str(p)))
    buckets: list[list[str]] = [[] for _ in range(total)]
    loads = [0] * total
    for path in files:
        i = loads.index(min(loads))
        buckets[i].append(str(path))
        loads[i] += path.stat().st_size
    return buckets


def main() -> int:
    shard, total = int(sys.argv[1]), int(sys.argv[2])
    if not 1 <= shard <= total:
        raise SystemExit(f"shard must be 1..{total}")
    print("\n".join(sorted(shards(total)[shard - 1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
