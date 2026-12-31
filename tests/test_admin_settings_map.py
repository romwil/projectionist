"""Every config_store field has an Admin home, and every home is a real sub-page."""

from __future__ import annotations

import re
from dataclasses import fields, is_dataclass
from pathlib import Path

from projectionist.config_store import NESTED_SETTINGS_TYPES, PrerollSettings, Settings
from projectionist.config_table import INTERNAL_CONFIG_KEYS, OWNER_CONFIG_KEYS

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "frontend" / "src" / "lib" / "adminSettingsMap.ts"
NAV_PATH = ROOT / "frontend" / "src" / "lib" / "adminNav.ts"


def _leaf_keys() -> set[str]:
    keys: set[str] = set()
    for field in fields(Settings):
        nested = NESTED_SETTINGS_TYPES.get(field.name)
        if not nested:
            keys.add(field.name)
            continue
        for nested_field in fields(nested):
            key = f"{field.name}.{nested_field.name}"
            keys.add(key)
            value_type = nested_field.type
            if nested is PrerollSettings and is_dataclass(value_type):
                for inner in fields(value_type):
                    keys.add(f"{key}.{inner.name}")
    # PrerollSettings.__post_init__ turns dicts into dataclasses; fields()
    # still names the inner types. Also accept the string form used above.
    from projectionist.config_store import PrerollLiveSettings, PrerollPlaySettings

    for inner in fields(PrerollPlaySettings):
        keys.add(f"preroll.play.{inner.name}")
    for inner in fields(PrerollLiveSettings):
        keys.add(f"preroll.live.{inner.name}")
    return keys


def _map_entries() -> dict[str, str]:
    text = MAP_PATH.read_text(encoding="utf-8")
    entries: dict[str, str] = {}
    for match in re.finditer(
        r'(?:"([^"]+)"|([A-Za-z_][\w.]*))\s*:\s*\{\s*'
        r'kind:\s*"(page|internal)"'
        r'(?:[^}]*?area:\s*"([^"]+)"[^}]*?sub:\s*"([^"]+)")?',
        text,
    ):
        quoted, bare, kind, area, sub = match.groups()
        key = quoted or bare
        entries[key] = f"{kind}:{area or ''}:{sub or ''}"
    return entries


def _subpages() -> set[tuple[str, str]]:
    text = NAV_PATH.read_text(encoding="utf-8")
    pages: set[tuple[str, str]] = set()
    for match in re.finditer(r'to: "(/admin/[^"]+)"', text):
        path = match.group(1)
        parts = path.strip("/").split("/")
        if parts == ["admin", "home"]:
            pages.add(("home", "home"))
        elif len(parts) == 3:
            pages.add((parts[1], parts[2]))
    return pages


def test_every_config_store_field_has_an_admin_home() -> None:
    missing = sorted(_leaf_keys() - set(_map_entries()))
    assert missing == [], f"settings with no adminSettingsMap entry: {missing}"


def test_every_map_page_exists_in_admin_nav() -> None:
    pages = _subpages()
    assert pages, "adminNav.ts listed no sub-pages"
    bad = []
    for key, home in _map_entries().items():
        kind, area, sub = home.split(":", 2)
        if kind != "page":
            continue
        if (area, sub) not in pages:
            bad.append(f"{key} -> {area}/{sub}")
    assert bad == [], f"map entries that point at a missing sub-page: {bad}"


def test_map_has_no_unknown_keys() -> None:
    allowed = _leaf_keys() | set(OWNER_CONFIG_KEYS)
    extra = sorted(set(_map_entries()) - allowed)
    assert extra == [], (
        "adminSettingsMap keys that are not config_store fields or owner config-table keys: "
        f"{extra}"
    )


def test_every_owner_config_key_has_an_admin_home() -> None:
    missing = sorted(set(OWNER_CONFIG_KEYS) - set(_map_entries()))
    assert missing == [], f"owner config-table keys with no adminSettingsMap entry: {missing}"


def test_owner_and_internal_config_keys_do_not_overlap() -> None:
    overlap = sorted(set(OWNER_CONFIG_KEYS) & set(INTERNAL_CONFIG_KEYS))
    assert overlap == [], f"config-table keys listed as both owner and internal: {overlap}"
