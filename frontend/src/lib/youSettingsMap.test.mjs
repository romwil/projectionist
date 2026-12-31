import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { YOU_PAGES, YOU_SETTING_HOMES } from "./youSettingsMap.ts";

describe("youSettingsMap", () => {
  it("points every page home at a real You page", () => {
    const pages = new Set(YOU_PAGES);
    const missing = [];
    for (const [key, home] of Object.entries(YOU_SETTING_HOMES)) {
      if (home.kind !== "page") continue;
      if (!pages.has(home.page)) missing.push(`${key} -> ${home.page}`);
    }
    assert.deepEqual(missing, []);
  });

  it("gives Watching, Letters, and Look their own homes", () => {
    assert.deepEqual(YOU_SETTING_HOMES["playback.subtitle_language"], {
      kind: "page",
      page: "watching",
    });
    assert.deepEqual(YOU_SETTING_HOMES.default_page, { kind: "page", page: "watching" });
    assert.deepEqual(YOU_SETTING_HOMES.newsletter_opt_in, { kind: "page", page: "letters" });
    assert.deepEqual(YOU_SETTING_HOMES.nudge_opt_in, { kind: "page", page: "letters" });
    assert.deepEqual(YOU_SETTING_HOMES.email_muted_kinds, { kind: "page", page: "letters" });
    assert.deepEqual(YOU_SETTING_HOMES.taste_export, { kind: "page", page: "privacy" });
  });

  it("moves lists, watchlist, and room approvals out of You", () => {
    assert.equal(YOU_SETTING_HOMES.watchlist.kind, "moved");
    assert.equal(YOU_SETTING_HOMES.lists.kind, "moved");
    assert.equal(YOU_SETTING_HOMES.room_approvals.kind, "moved");
  });
});
