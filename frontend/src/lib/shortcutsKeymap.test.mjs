import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  GLOBAL_SHORTCUT_ENTRIES,
  LIVE_SHORTCUT_ENTRIES,
  SHORTCUT_GROUPS,
  WATCH_KEY_SETS,
  WATCH_LONG_SKIP_SECONDS,
  WATCH_SHORTCUTS,
  WATCH_SKIP_SECONDS,
  WATCHING_SHORTCUT_ENTRIES,
  isEditableShortcutTarget,
  isShortcutsHelpKey,
} from "./shortcutsKeymap.ts";
import { watchKeyAction } from "./watchNew.ts";

describe("shortcutsKeymap integrity", () => {
  it("keeps every binding unique within each scope", () => {
    for (const group of SHORTCUT_GROUPS) {
      const seen = new Set();
      assert.ok(group.entries.length > 0, `group ${group.id} should not be empty`);
      for (const entry of group.entries) {
        assert.ok(entry.id.trim().length > 0, "entry id must be non-empty");
        assert.ok(entry.keycaps.length > 0, `entry ${entry.id} must have keycaps`);
        assert.ok(entry.description.trim().length > 0, `entry ${entry.id} must have a description`);
        for (const binding of entry.bindings) {
          assert.equal(
            seen.has(binding),
            false,
            `duplicate binding "${binding}" in scope "${group.id}"`,
          );
          seen.add(binding);
        }
      }
    }
  });

  it("matches every key handled by watchKeyAction and design/specs/watch.md", () => {
    const watchingBindings = new Set(WATCHING_SHORTCUT_ENTRIES.flatMap((e) => [...e.bindings]));

    // Every single-key binding in WATCH_KEY_SETS (lowercased for letters) must appear in the Watching table.
    const expectedSingleKeys = [
      ...WATCH_KEY_SETS.toggle,
      ...WATCH_KEY_SETS.skipBack,
      ...WATCH_KEY_SETS.skipForward,
      ...WATCH_KEY_SETS.volumeUp,
      ...WATCH_KEY_SETS.volumeDown,
      ...WATCH_KEY_SETS.mute,
      ...WATCH_KEY_SETS.captions,
      ...WATCH_KEY_SETS.fullscreen,
      ...WATCH_KEY_SETS.escape,
      ...WATCH_KEY_SETS.speed2x,
      ...WATCH_KEY_SETS.speedUp,
      ...WATCH_KEY_SETS.speedDown,
      ...WATCH_KEY_SETS.next,
      ...WATCH_KEY_SETS.subtitleEarlier,
      ...WATCH_KEY_SETS.subtitleLater,
    ];

    for (const rawKey of expectedSingleKeys) {
      const normalized = rawKey.length === 1 && /[A-Z]/.test(rawKey) ? rawKey.toLowerCase() : rawKey;
      assert.equal(
        watchingBindings.has(normalized),
        true,
        `Watch key "${rawKey}" (normalized "${normalized}") is missing from WATCHING_SHORTCUT_ENTRIES`,
      );
      assert.ok(
        watchKeyAction({ key: rawKey }),
        `watchKeyAction should still handle "${rawKey}"`,
      );
    }

    // Chord / hold / focus keys from design/specs/watch.md
    for (const special of ["Shift+ArrowLeft", "Shift+ArrowRight", "Hold:Shift", "Tab"]) {
      assert.equal(
        watchingBindings.has(special),
        true,
        `Watch spec key "${special}" missing from WATCHING_SHORTCUT_ENTRIES`,
      );
    }

    // Skip intervals in descriptions match constants
    assert.equal(WATCH_SKIP_SECONDS, 10);
    assert.equal(WATCH_LONG_SKIP_SECONDS, 30);
    const back = WATCHING_SHORTCUT_ENTRIES.find((e) => e.id === "watch-skip-back");
    const longSkip = WATCHING_SHORTCUT_ENTRIES.find((e) => e.id === "watch-long-skip");
    const subTiming = WATCHING_SHORTCUT_ENTRIES.find((e) => e.id === "watch-subtitle-timing");
    assert.match(back?.description || "", /\b10 seconds\b/);
    assert.match(longSkip?.description || "", /\b30 seconds\b/);
    assert.ok(subTiming, "watch-subtitle-timing entry should exist");
    assert.deepEqual([...subTiming.keycaps], ["[", "]"]);
    assert.match(subTiming.description, /0\.1 s/);
  });

  it("keeps WATCH_SHORTCUTS in lockstep with WATCHING_SHORTCUT_ENTRIES", () => {
    assert.equal(WATCH_SHORTCUTS.length, WATCHING_SHORTCUT_ENTRIES.length);
    for (let i = 0; i < WATCHING_SHORTCUT_ENTRIES.length; i += 1) {
      assert.deepEqual(WATCH_SHORTCUTS[i], {
        keys: WATCHING_SHORTCUT_ENTRIES[i].keys,
        description: WATCHING_SHORTCUT_ENTRIES[i].description,
      });
    }
  });

  it("includes global and live shortcut groups", () => {
    assert.ok(GLOBAL_SHORTCUT_ENTRIES.some((e) => e.bindings.includes("?")));
    assert.ok(GLOBAL_SHORTCUT_ENTRIES.some((e) => e.bindings.includes("/")));
    assert.ok(LIVE_SHORTCUT_ENTRIES.some((e) => e.bindings.includes("g")));
    assert.ok(LIVE_SHORTCUT_ENTRIES.some((e) => e.bindings.includes("i")));
  });
});

describe("isEditableShortcutTarget & isShortcutsHelpKey", () => {
  it("blocks form controls and contentEditable targets", () => {
    assert.equal(isEditableShortcutTarget({ tagName: "INPUT" }), true);
    assert.equal(isEditableShortcutTarget({ tagName: "textarea" }), true);
    assert.equal(isEditableShortcutTarget({ tagName: "SELECT" }), true);
    assert.equal(isEditableShortcutTarget({ tagName: "DIV", isContentEditable: true }), true);
    assert.equal(
      isEditableShortcutTarget({
        tagName: "DIV",
        getAttribute: (name) => (name === "contenteditable" ? "true" : null),
      }),
      true,
    );
    assert.equal(
      isEditableShortcutTarget({
        tagName: "SPAN",
        closest: () => ({ tagName: "DIV" }),
      }),
      true,
    );
  });

  it("allows non-editable elements and null targets", () => {
    assert.equal(isEditableShortcutTarget(null), false);
    assert.equal(isEditableShortcutTarget(undefined), false);
    assert.equal(isEditableShortcutTarget({ tagName: "BODY" }), false);
    assert.equal(isEditableShortcutTarget({ tagName: "BUTTON" }), false);
    assert.equal(isEditableShortcutTarget({ tagName: "A" }), false);
    assert.equal(
      isEditableShortcutTarget({
        tagName: "DIV",
        isContentEditable: false,
        getAttribute: () => "false",
        closest: () => null,
      }),
      false,
    );
  });

  it("triggers global ? dialog only on plain ? outside editable fields", () => {
    assert.equal(isShortcutsHelpKey({ key: "?", target: { tagName: "BODY" } }), true);
    assert.equal(isShortcutsHelpKey({ key: "?", target: null }), true);

    assert.equal(isShortcutsHelpKey({ key: "?", target: { tagName: "INPUT" } }), false);
    assert.equal(isShortcutsHelpKey({ key: "?", target: { tagName: "TEXTAREA" } }), false);
    assert.equal(isShortcutsHelpKey({ key: "?", target: { tagName: "SELECT" } }), false);
    assert.equal(
      isShortcutsHelpKey({ key: "?", target: { tagName: "DIV", isContentEditable: true } }),
      false,
    );

    assert.equal(isShortcutsHelpKey({ key: "?", ctrlKey: true }), false);
    assert.equal(isShortcutsHelpKey({ key: "?", metaKey: true }), false);
    assert.equal(isShortcutsHelpKey({ key: "?", altKey: true }), false);
    assert.equal(isShortcutsHelpKey({ key: "?", repeat: true }), false);
    assert.equal(isShortcutsHelpKey({ key: "?", defaultPrevented: true }), false);
    assert.equal(isShortcutsHelpKey({ key: "/" }), false);
    assert.equal(isShortcutsHelpKey(null), false);
  });
});
