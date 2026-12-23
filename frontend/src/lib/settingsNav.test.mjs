import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { SETTINGS_NAV, SETTINGS_NAV_GROUPS } from "./settingsNav.ts";

describe("settingsNav", () => {
  it("groups the rail as the settings board does (You · Lists · Devices · Privacy)", () => {
    assert.deepEqual(
      SETTINGS_NAV_GROUPS.map((group) => group.label),
      ["You", "Lists", "Devices", "Privacy"],
    );
    const labels = Object.fromEntries(SETTINGS_NAV.map((item) => [item.id, item.label]));
    assert.equal(labels.profile, "Profile");
    assert.equal(labels.playback, "Playback");
    assert.equal(labels.notifications, "Notifications");
    assert.equal(labels.curator, "Your curator");
    assert.equal(labels.taste, "Taste");
    assert.deepEqual(
      SETTINGS_NAV_GROUPS[0].links.map((item) => item.id),
      ["profile", "playback", "notifications", "curator", "taste"],
    );
    assert.equal(labels.watchlist, "Watchlist");
    assert.equal(labels.lists, "Lists");
    assert.equal(labels.privacy, "Privacy & data");
    assert.equal(labels["apple-tv"], "Apple TV");
    assert.equal(labels.voice, "Voice");
  });

  it("keeps stable settings nav test ids via route ids", () => {
    for (const item of SETTINGS_NAV) {
      assert.match(item.to, /^\/settings\//);
      assert.ok(item.id, `missing id for ${item.to}`);
    }
    assert.equal(new Set(SETTINGS_NAV.map((item) => item.id)).size, SETTINGS_NAV.length);
  });
});
