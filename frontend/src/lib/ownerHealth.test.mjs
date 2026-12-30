import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { buildHealthHeroTiles, buildLibraryHealthStory } from "./ownerHealth.ts";
import { readAllStyles } from "./readStyles.mjs";

const styles = readAllStyles();

describe("buildHealthHeroTiles", () => {
  it("quotes opened-title Named kinship, not Similar cache", () => {
    const tiles = buildHealthHeroTiles({
      health: { total: 10, watched_count: 4, unwatched_pct: 20 },
      coverage: {
        with_overview_pct: 91,
        with_neighbors_pct: 88,
        with_explainable_neighbors_pct: 72,
        with_explainable_neighbors_opened_pct: 41,
        opened_title_count: 12,
      },
      openIssues: 0,
    });
    const byId = Object.fromEntries(tiles.map((t) => [t.id, t]));
    assert.equal(byId.coverage.label, "Named kinship");
    assert.equal(byId.coverage.value, "41%");
    assert.equal(byId.coverage.detail, "Opened titles with a named More Like This link");
    assert.equal(byId.coverage.tone, "warn");
  });

  it("derives tiles from aggregations including purge pressure", () => {
    const tiles = buildHealthHeroTiles({
      health: {
        total: 1234,
        watched_count: 400,
        unwatched_pct: 68,
        stale_adds: 12,
        rating_coverage_pct: 55,
      },
      coverage: { with_overview_pct: 91, with_explainable_neighbors_pct: 42 },
      openIssues: 3,
      purgeCount: 8,
    });
    const byId = Object.fromEntries(tiles.map((t) => [t.id, t]));
    assert.equal(tiles.length, 6);
    assert.equal(byId.titles.value, "1,234");
    assert.equal(byId.titles.to, "/explore/browse");
    assert.equal(byId.unwatched.value, "68%");
    assert.match(byId.unwatched.to, /watch_state=unwatched/);
    assert.equal(byId.coverage.label, "Named kinship");
    assert.equal(byId.coverage.value, "42%");
    assert.equal(byId.coverage.tone, "warn");
    assert.equal(byId.coverage.to, "/admin/scheduled-tasks");
    assert.equal(byId.rating.value, "55%");
    assert.equal(byId.rating.detail, "Watched titles rated");
    assert.match(byId.rating.to, /watch_state=watched/);
    assert.equal(byId.issues.value, "3");
    assert.equal(byId.issues.tone, "warn");
    assert.equal(byId.issues.to, "/admin/health?tab=issues");
    assert.equal(byId.purge.value, "8");
    assert.equal(byId.purge.tone, "warn");
    assert.equal(byId.purge.to, "/admin/health?tab=sync#storage-intelligence");
    assert.equal(byId.streak, undefined);
  });

  it("surfaces rating coverage note when watched join is empty", () => {
    const tiles = buildHealthHeroTiles({
      health: {
        total: 10,
        watched_count: 4,
        rating_coverage_pct: 0,
        rating_coverage_note: "Ratings not yet linked to watched titles",
      },
      coverage: { with_overview_pct: 30, with_explainable_neighbors_pct: 12 },
      openIssues: 0,
    });
    const byId = Object.fromEntries(tiles.map((t) => [t.id, t]));
    assert.equal(byId.rating.value, "0%");
    assert.equal(byId.rating.detail, "Ratings not yet linked to watched titles");
    assert.equal(byId.rating.tone, "warn");
    assert.equal(byId.issues.tone, "good");
    assert.equal(byId.coverage.tone, "warn");
  });

  it("marks issues clear and coverage warn when sparse", () => {
    const tiles = buildHealthHeroTiles({
      health: { total: 10, unwatched_pct: 20 },
      coverage: { with_overview_pct: 30, with_explainable_neighbors_pct: 8 },
      openIssues: 0,
    });
    const byId = Object.fromEntries(tiles.map((t) => [t.id, t]));
    assert.equal(byId.issues.tone, "good");
    assert.equal(byId.issues.detail, "All clear");
    assert.equal(byId.coverage.tone, "warn");
  });

  it("falls back to em dash on unknown values", () => {
    const tiles = buildHealthHeroTiles({});
    const byId = Object.fromEntries(tiles.map((t) => [t.id, t]));
    assert.equal(byId.titles.value, "—");
    assert.equal(byId.issues.value, "—");
    assert.equal(byId.purge.value, "—");
  });
});

describe("buildLibraryHealthStory", () => {
  it("quotes opened-title kinship in the Monday narrative", () => {
    const story = buildLibraryHealthStory({
      coverage: {
        with_explainable_neighbors_pct: 72,
        with_explainable_neighbors_opened_pct: 41,
        opened_title_count: 8,
      },
      openIssues: 0,
      purgeCount: 0,
    });
    assert.match(story.body, /Named kinship on opened titles is at 41%/);
    assert.equal(story.body.includes("72%"), false);
  });

  it("ties kinship, issues, purge, and catch-up into one narrative", () => {
    const story = buildLibraryHealthStory({
      health: { stale_adds: 4 },
      coverage: { with_explainable_neighbors_pct: 18 },
      openIssues: 2,
      purgeCount: 5,
    });
    assert.equal(story.headline, "Weekly check-up");
    assert.equal(story.tone, "warn");
    assert.match(story.body, /About 20 minutes/);
    assert.match(story.body, /Named kinship → open issues → purge pressure → Scheduled Tasks catch-up/);
    assert.match(story.body, /Named kinship is at 18%/);
    assert.match(story.body, /Scheduled Tasks/);
    assert.match(story.body, /2 open issues/);
    assert.match(story.body, /5 purge candidates/);
  });

  it("reads calm when kinship is healthy and queues are clear", () => {
    const story = buildLibraryHealthStory({
      coverage: { with_explainable_neighbors_pct: 72 },
      openIssues: 0,
      purgeCount: 0,
    });
    assert.equal(story.tone, "good");
    assert.match(story.body, /72%/);
    assert.match(story.body, /No open media issues/);
    assert.match(story.body, /Purge buffer is clear/);
  });
});

describe("owner health hero theme-safe styles", () => {
  it("defines hero tile styles using shared theme tokens (light/dark parity)", () => {
    assert.match(styles, /\.owner-health-hero\b/);
    assert.match(styles, /\.owner-health-story-headline\b/);
    assert.match(styles, /\.owner-health-tile\b/);
    assert.match(styles, /\.owner-health-tile\.tone-warn\b/);
    assert.match(styles, /\.admin-rail-badge\b/);
    assert.match(
      styles,
      /\.owner-health-grid\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/s,
    );
    assert.match(styles, /\.kinship-miss-panel\b/);
    assert.match(styles, /\.kinship-miss-link:focus-visible\b/);
  });
});
