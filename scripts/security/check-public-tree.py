#!/usr/bin/env python3
"""Keep private data out of the public tree.

Fails when a tracked file:
  1. is an image under e2e/visual/ (the screenshot baseline is stored privately), or
  2. contains a private (RFC 1918) IPv4 address outside
     scripts/security/private-address-allowlist.txt.

Usage: python3 scripts/security/check-public-tree.py [--root PATH]
"""
from __future__ import annotations

import argparse
import ipaddress
import re
import subprocess
import sys
from pathlib import Path

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp"}
VISUAL_DIR = "e2e/visual/"
ALLOWLIST = "scripts/security/private-address-allowlist.txt"
PRIVATE_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
IPV4 = re.compile(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3})(?![\w.]*\d)")
SKIP_SUFFIXES = IMAGE_SUFFIXES | {".ico", ".woff", ".woff2", ".ttf", ".otf", ".mp4", ".webm", ".mkv", ".pdf", ".zip", ".gz", ".db", ".sqlite"}


def tracked_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8", "replace").split("\0") if p]


def load_allowlist(root: Path) -> list[ipaddress.IPv4Network]:
    nets = []
    for line in (root / ALLOWLIST).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            nets.append(ipaddress.ip_network(line))
    return nets


def private_address_findings(rel: str, text: str, allow: list) -> list[str]:
    found = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for match in IPV4.finditer(line):
            try:
                addr = ipaddress.ip_address(match.group(1))
            except ValueError:
                continue
            if not any(addr in net for net in PRIVATE_NETS):
                continue
            if any(addr in net for net in allow):
                continue
            found.append(f"{rel}:{lineno}: private address {addr} is not in the allow-list")
    return found


def check(root: Path) -> list[str]:
    problems: list[str] = []
    allow = load_allowlist(root)
    for rel in tracked_files(root):
        suffix = Path(rel).suffix.lower()
        if rel.startswith(VISUAL_DIR) and suffix in IMAGE_SUFFIXES:
            problems.append(f"{rel}: images under {VISUAL_DIR} are stored privately, not in this repo")
            continue
        if suffix in SKIP_SUFFIXES or rel == ALLOWLIST:
            continue
        path = root / rel
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        problems.extend(private_address_findings(rel, data.decode("utf-8", "replace"), allow))
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=Path(__file__).resolve().parents[2], type=Path)
    args = parser.parse_args()
    problems = check(args.root)
    for line in problems:
        print(line)
    if problems:
        print(f"\n{len(problems)} problem(s). Use an address from {ALLOWLIST} for examples.")
        return 1
    print("Public tree check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
