"""Every member setting field has a You home, and every page home is a real page."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "frontend" / "src" / "lib" / "youSettingsMap.ts"
NAV_PATH = ROOT / "frontend" / "src" / "lib" / "settingsNav.ts"
APP_PATH = ROOT / "projectionist" / "web" / "app.py"
PLAYBACK_PATH = ROOT / "projectionist" / "web" / "playback_prefs.py"

YOU_PAGES = {"profile", "watching", "curator", "letters", "devices", "privacy"}


def _class_fields(path: Path, class_name: str) -> set[str]:
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"class {class_name}\b.*?:\n((?:    .*\n)+)", text)
    assert match, f"{class_name} not found in {path.name}"
    names: set[str] = set()
    for line in match.group(1).splitlines():
        field = re.match(r"    ([a-z_][a-z0-9_]*)\s*:", line)
        if field:
            names.add(field.group(1))
    return names


def _map_entries() -> dict[str, str]:
    text = MAP_PATH.read_text(encoding="utf-8")
    entries: dict[str, str] = {}
    for match in re.finditer(
        r'(?:"([^"]+)"|([A-Za-z_][\w.]*))\s*:\s*\{\s*'
        r'kind:\s*"(page|moved|internal)"'
        r'(?:[^}]*?page:\s*"([^"]+)")?',
        text,
    ):
        quoted, bare, kind, page = match.groups()
        key = quoted or bare
        entries[key] = f"{kind}:{page or ''}"
    return entries


def _nav_pages() -> set[str]:
    text = NAV_PATH.read_text(encoding="utf-8")
    pages: set[str] = set()
    for match in re.finditer(r'to: "/settings/([^"]+)"', text):
        pages.add(match.group(1))
    return pages


def test_every_auth_me_field_has_a_you_home() -> None:
    missing = sorted(_class_fields(APP_PATH, "AuthMeUpdatePayload") - set(_map_entries()))
    assert missing == [], f"AuthMeUpdatePayload fields with no youSettingsMap entry: {missing}"


def test_every_playback_prefs_field_has_a_you_home() -> None:
    fields = _class_fields(PLAYBACK_PATH, "PlaybackPrefsPayload")
    missing = sorted({f"playback.{name}" for name in fields} - set(_map_entries()))
    assert missing == [], f"PlaybackPrefsPayload fields with no youSettingsMap entry: {missing}"


def test_every_map_page_exists_in_you_nav() -> None:
    pages = _nav_pages()
    assert pages, "settingsNav.ts listed no You pages"
    bad = []
    for key, home in _map_entries().items():
        kind, page = home.split(":", 1)
        if kind != "page":
            continue
        if page not in pages and page not in YOU_PAGES:
            bad.append(f"{key} -> {page}")
        if page not in pages:
            bad.append(f"{key} -> {page} (not in settings nav)")
    assert bad == [], f"map entries that point at a missing You page: {bad}"


def test_map_page_homes_are_the_six_you_pages() -> None:
    assert _nav_pages() == YOU_PAGES
