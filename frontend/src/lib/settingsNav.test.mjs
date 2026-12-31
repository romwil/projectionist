import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { SETTINGS_NAV, SETTINGS_NAV_GROUPS, SETTINGS_REDIRECTS } from "./settingsNav.ts";

describe("settingsNav", () => {
  it("lists the six You pages", () => {
    assert.deepEqual(
      SETTINGS_NAV_GROUPS.map((group) => group.label),
      ["You"],
    );
    assert.deepEqual(
      SETTINGS_NAV.map((item) => item.id),
      ["profile", "watching", "curator", "letters", "devices", "privacy"],
    );
    const labels = Object.fromEntries(SETTINGS_NAV.map((item) => [item.id, item.label]));
    assert.equal(labels.watching, "Watching");
    assert.equal(labels.letters, "Letters & alerts");
    assert.equal(labels.devices, "Sign-in & devices");
    assert.equal(labels.privacy, "Privacy & data");
  });

  it("keeps stable settings nav test ids via route ids", () => {
    for (const item of SETTINGS_NAV) {
      assert.match(item.to, /^\/settings\//);
      assert.ok(item.id, `missing id for ${item.to}`);
    }
    assert.equal(new Set(SETTINGS_NAV.map((item) => item.id)).size, SETTINGS_NAV.length);
  });

  it("sends every old Settings path to its new home", () => {
    assert.equal(SETTINGS_REDIRECTS.playback, "/settings/watching");
    assert.equal(SETTINGS_REDIRECTS.taste, "/settings/curator");
    assert.equal(SETTINGS_REDIRECTS.voice, "/settings/curator");
    assert.equal(SETTINGS_REDIRECTS.notifications, "/settings/letters");
    assert.equal(SETTINGS_REDIRECTS["apple-tv"], "/settings/devices");
    assert.equal(SETTINGS_REDIRECTS.rooms, "/settings/devices");
    assert.equal(SETTINGS_REDIRECTS.watchlist, "/library?tab=watchlist");
    assert.equal(SETTINGS_REDIRECTS.lists, "/library?tab=shelves");
    assert.equal(SETTINGS_REDIRECTS["room-approvals"], "/inbox");
  });
});
