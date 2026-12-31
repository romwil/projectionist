import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ROUTES } from "./backNav.ts";
import {
  ADMIN_AREAS,
  ADMIN_LEGACY_REDIRECTS,
  adminMatch,
  adminNavLinks,
  buildAdminDrawerItems,
  isAdminPath,
  resolveAdminAreas,
} from "./adminNav.ts";

describe("adminNav", () => {
  it("lists the seven areas and their sub-pages", () => {
    assert.deepEqual(
      ADMIN_AREAS.map((area) => area.label),
      ["Home", "Watching", "Library", "Live & Lobby", "People", "Letters & alerts", "System"],
    );
    assert.equal(ADMIN_AREAS[0].to, "/admin/home");
    assert.equal(adminNavLinks().find((item) => item.id === "health")?.to, "/admin/system/health");
    assert.equal(
      adminNavLinks().find((item) => item.id === "how-it-plays")?.to,
      "/admin/watching/how-it-plays",
    );
    assert.equal(adminNavLinks().find((item) => item.id === "health")?.badge, "openIssues");
    assert.ok(adminNavLinks().some((item) => item.id === "before-the-film"));
    assert.ok(adminNavLinks().some((item) => item.id === "year-in-review"));
  });

  it("sends every old Admin URL to a new home", () => {
    assert.equal(ADMIN_LEGACY_REDIRECTS["/admin/overview"], "/admin/home");
    assert.equal(ADMIN_LEGACY_REDIRECTS["/admin/playback"], "/admin/watching/how-it-plays");
    assert.equal(ADMIN_LEGACY_REDIRECTS["/admin/libraries"], "/admin/library/plex");
    assert.equal(ADMIN_LEGACY_REDIRECTS["/admin/household"], "/admin/people/members");
    assert.equal(ADMIN_LEGACY_REDIRECTS["/admin/health"], "/admin/system/health");
    assert.equal(ADMIN_LEGACY_REDIRECTS["/admin/live-channels"], "/admin/live/channels");
  });

  it("matches studio URLs to Live Channels", () => {
    const match = adminMatch("/admin/live/channels/studio/fn/schedule");
    assert.equal(match?.area.id, "live");
    assert.equal(match?.page.id, "channels");
  });

  it("detects /admin paths", () => {
    assert.equal(isAdminPath(ROUTES.admin), true);
    assert.equal(isAdminPath("/admin/home"), true);
    assert.equal(isAdminPath("/admin/system/health"), true);
    assert.equal(isAdminPath("/settings"), false);
  });

  it("builds drawer items with stable test ids (including headings)", () => {
    const items = buildAdminDrawerItems();
    assert.equal(items[0].kind, "heading");
    assert.equal(items[0].id, "admin-heading-home");
    const home = items.find((item) => item.id === "admin-home");
    assert.equal(home?.kind, "admin");
    assert.equal(home?.testId, "app-nav-admin-home");
    assert.equal(items.find((item) => item.id === "admin-health")?.badge, "openIssues");
  });

  it("hides household People pages on a solo install", () => {
    const areas = resolveAdminAreas({ multiUserEnabled: false });
    const people = areas.find((area) => area.id === "people");
    assert.deepEqual(
      people.pages.map((page) => page.id),
      ["sign-in", "curators"],
    );
    const links = adminNavLinks({ multiUserEnabled: false });
    assert.equal(
      links.some((item) => item.id === "members"),
      false,
    );
    assert.equal(
      links.some((item) => item.id === "how-it-plays"),
      true,
    );
    assert.equal(
      links.some((item) => item.id === "email"),
      false,
    );
  });

  it("keeps Requests on a solo install when Seerr is on", () => {
    const library = resolveAdminAreas({ multiUserEnabled: false, seerrEnabled: true }).find(
      (area) => area.id === "library",
    );
    assert.ok(library.pages.some((page) => page.id === "requests"));
  });

  it("keeps Requests on a solo install even when Seerr is off", () => {
    const library = resolveAdminAreas({ multiUserEnabled: false, seerrEnabled: false }).find(
      (area) => area.id === "library",
    );
    assert.ok(library.pages.some((page) => page.id === "requests"));
  });
});
