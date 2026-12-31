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
      if (!pages.has(`${home.area}/${home.sub}`))
        missing.push(`${key} -> ${home.area}/${home.sub}`);
    }
    assert.deepEqual(missing, []);
  });

  it("gives Library settings their own sub-page homes", () => {
    assert.deepEqual(ADMIN_SETTING_HOMES["plex_movie_section"], {
      kind: "page",
      area: "library",
      sub: "plex",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["arrivals_poll_minutes"], {
      kind: "page",
      area: "library",
      sub: "arrivals",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["features.seerr_enabled"], {
      kind: "page",
      area: "library",
      sub: "requests",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["ask_delete_confirmation"], {
      kind: "page",
      area: "library",
      sub: "cleanup",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["library_sync_interval_hours"], {
      kind: "page",
      area: "library",
      sub: "plex",
    });
  });

  it("gives Letters & alerts each mail setting one home", () => {
    assert.deepEqual(ADMIN_SETTING_HOMES["mail.enabled"], {
      kind: "page",
      area: "letters",
      sub: "email",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["apprise.security_notices"], {
      kind: "page",
      area: "letters",
      sub: "owner-alerts",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["apprise.security_notices_channel"], {
      kind: "page",
      area: "letters",
      sub: "owner-alerts",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["owner_alerts.backup"], {
      kind: "page",
      area: "letters",
      sub: "owner-alerts",
    });
  });

  it("gives config-table owner keys a home", () => {
    assert.deepEqual(ADMIN_SETTING_HOMES["weekly_letter_settings"], {
      kind: "page",
      area: "letters",
      sub: "letters",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["curator_name"], {
      kind: "page",
      area: "people",
      sub: "curators",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["active_lens_id"], {
      kind: "page",
      area: "people",
      sub: "curators",
    });
    assert.deepEqual(ADMIN_SETTING_HOMES["llm_provider"], {
      kind: "page",
      area: "system",
      sub: "connections",
    });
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
