import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  buildLibrarySavePayload,
  FIRST_RUN_STEPS,
  formatLibraryMeta,
  inferLibraryRole,
  mergePlexSectionsWithSelection,
  nextStep,
  prevStep,
  setupReminderSummary,
  stepRailStatus,
  uiStepFromServer,
  curatorFirstLine,
} from "./firstRunSetup.ts";

describe("firstRunSetup helpers", () => {
  it("defines the six first-hour steps plus Done and keeps Plex required", () => {
    assert.deepEqual(
      FIRST_RUN_STEPS.map((s) => [s.id, s.skippable]),
      [
        ["unlock", false],
        ["you", false],
        ["plex", false],
        ["libraries", true],
        ["curator", true],
        ["invite", true],
        ["done", false],
      ],
    );
    assert.equal(nextStep("plex"), "libraries");
    assert.equal(nextStep("libraries"), "curator");
    assert.equal(nextStep("curator"), "invite");
    assert.equal(nextStep("done"), "done");
    assert.equal(prevStep("libraries"), "plex");
    assert.equal(prevStep("plex"), "plex");
    assert.equal(uiStepFromServer("invite"), "curator");
    assert.equal(uiStepFromServer("invite", true), "invite");
    assert.equal(curatorFirstLine("Nora"), "Hi — I'm Nora. What should we dig into today?");
  });

  it("infers sensible library roles and merges Plex sections with saved picks", () => {
    assert.equal(inferLibraryRole("Movies", "movie"), "movies");
    assert.equal(inferLibraryRole("TV Shows", "show"), "tv");
    assert.equal(inferLibraryRole("Kids Corner", "movie"), "kids");
    assert.equal(inferLibraryRole("Home Videos", "video"), "other");

    const fresh = mergePlexSectionsWithSelection(
      [
        { key: "1", title: "Movies", type: "movie", count: 2860, path: "/data/movies" },
        { key: "2", title: "TV Shows", type: "show", count: 312, path: "/data/tv" },
        { key: "3", title: "Kids", type: "movie", count: 410, path: "/data/kids" },
        { key: "4", title: "Home videos", type: "video", count: 88, path: "/data/home" },
      ],
      [],
    );
    assert.deepEqual(
      fresh.map((r) => [r.title, r.role, r.selected, r.youthSafe]),
      [
        ["Movies", "movies", true, false],
        ["TV Shows", "tv", true, false],
        ["Kids", "kids", true, true],
        ["Home videos", "other", false, false],
      ],
    );

    const payload = buildLibrarySavePayload(fresh);
    assert.equal(payload.selected_libraries.length, 3);
    assert.equal(payload.movie_section, "Movies");
    assert.equal(payload.tv_section, "TV Shows");
    assert.equal(payload.kids_section, "Kids");
  });

  it("respects saved library selections instead of re-selecting unselected rows", () => {
    const merged = mergePlexSectionsWithSelection(
      [
        { key: "1", title: "Movies", type: "movie", count: 120 },
        { key: "2", title: "TV Shows", type: "show", count: 40 },
      ],
      [{ key: "1", title: "Movies", role: "movies", youth_safe: false }],
    );
    assert.equal(merged[0].selected, true);
    assert.equal(merged[1].selected, false);
  });

  it("formats library metadata and step rail statuses cleanly", () => {
    assert.equal(
      formatLibraryMeta({ role: "movies", itemCount: 2860, path: "/data/movies" }),
      "2,860 titles · /data/movies",
    );
    assert.equal(formatLibraryMeta({ role: "tv", itemCount: 1, path: "" }), "1 show");
    assert.equal(
      formatLibraryMeta({ role: "other", itemCount: 88, path: "/data/home" }),
      "88 items · /data/home",
    );

    const state = {
      step: "invite",
      skipped: ["libraries"],
      completed: false,
      dismissed: false,
      reminder: true,
      already_configured: false,
      steps: {
        plex: {
          complete: true,
          required: true,
          skipped: false,
          connected: true,
          verified: true,
          server_url: "http://plex.local:32400",
        },
        libraries: {
          complete: false,
          required: false,
          skipped: true,
          movie_section: "",
          tv_section: "",
          kids_section: "",
          selected: [],
        },
        curator: {
          complete: false,
          required: false,
          skipped: false,
          llm_configured: false,
          llm_provider: "",
          curator_name: "",
        },
        invite: {
          complete: false,
          required: false,
          skipped: false,
          member_count: 1,
          invite_count: 0,
        },
        extras: { tmdb_configured: false, radarr_configured: false, sonarr_configured: false },
      },
    };
    assert.equal(stepRailStatus("unlock", "invite", state), "done");
    assert.equal(stepRailStatus("you", "invite", state), "done");
    assert.equal(stepRailStatus("plex", "invite", state), "done");
    assert.equal(stepRailStatus("libraries", "invite", state), "skipped");
    assert.equal(stepRailStatus("invite", "invite", state), "current");
    assert.equal(stepRailStatus("done", "invite", state), "pending");
    assert.match(setupReminderSummary(["libraries"]), /choose libraries/);
  });
});
