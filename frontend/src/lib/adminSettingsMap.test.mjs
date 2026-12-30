import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ADMIN_SETTING_HOMES } from "./adminSettingsMap.ts";
import { ADMIN_AREAS } from "./adminNav.ts";

describe("adminSettingsMap", () => {
  it("points every page home at a real sub-page", () => {
    const pages = new Set(
      ADMIN_AREAS.flatMap((area) => area.pages.map((page) => `${area.id}/${page.id}`)),
    );
    const missing = [];
    for (const [key, home] of Object.entries(ADMIN_SETTING_HOMES)) {
      if (home.kind !== "page") continue;
      if (!pages.has(`${home.area}/${home.sub}`)) missing.push(`${key} -> ${home.area}/${home.sub}`);
    }
    assert.deepEqual(missing, []);
  });

  it("gives Play and Live pre-rolls independent homes", () => {
    assert.deepEqual(ADMIN_SETTING_HOMES["preroll.play.enabled"], {
      kind: "page",
      area: "watching",
      sub: "before-the-film",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["preroll.live.enabled"], {
      kind: "page",
      area: "live",
      sub: "filler",
    });
  });
});
