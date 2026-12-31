"""Every config-table key the app reads or writes is classified."""

from __future__ import annotations

import ast
from pathlib import Path

from projectionist.config_table import (
    INTERNAL_CONFIG_KEYS,
    OWNER_CONFIG_KEYS,
    classified_config_keys,
)

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "projectionist"
GENERIC_PUT_NAMES = frozenset({"key", "key_clean"})


def _module_string_constants() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
                continue
            found[target.id] = node.value.value
    return found


def _call_name(func: ast.AST) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _config_keys_in_package() -> tuple[set[str], list[str]]:
    constants = _module_string_constants()
    keys: set[str] = set()
    unresolved: list[str] = []
    for path in PACKAGE.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node.func)
            if name not in {"get_config", "set_config"}:
                continue
            if not node.args:
                unresolved.append(f"{path.relative_to(ROOT)}:{node.lineno} missing key")
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                keys.add(arg.value)
                continue
            if isinstance(arg, ast.Name) and arg.id in GENERIC_PUT_NAMES:
                continue
            if isinstance(arg, ast.Name) and arg.id in constants:
                keys.add(constants[arg.id])
                continue
            unresolved.append(f"{path.relative_to(ROOT)}:{node.lineno} {ast.dump(arg)}")
    return keys, unresolved


def test_owner_and_internal_lists_are_disjoint() -> None:
    overlap = sorted(set(OWNER_CONFIG_KEYS) & set(INTERNAL_CONFIG_KEYS))
    assert overlap == [], f"listed as both owner and internal: {overlap}"


def test_every_config_table_key_is_classified() -> None:
    found, unresolved = _config_keys_in_package()
    assert unresolved == [], f"config-table calls whose key could not be read: {unresolved}"
    missing = sorted(found - classified_config_keys())
    extra = sorted(classified_config_keys() - found)
    assert missing == [], f"config-table keys with no owner or internal home: {missing}"
    assert extra == [], f"classified keys that the app no longer reads or writes: {extra}"
