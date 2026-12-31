import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  describePlaybackPlan,
  formatRuntimeMs,
  groupTaskLogByTask,
  looksLikeFilePath,
  mapRepairApiItem,
  runtimeAreaRows,
  runtimeTone,
  watchLedgerLines,
  watchLedgerNeedsRepair,
  withoutFilePaths,
} from "./ownerTools.ts";

describe("describePlaybackPlan", () => {
  it("names direct, copy, converted, and Plex in plain words", () => {
    assert.equal(
      describePlaybackPlan({ plan: "direct" }).headline,
      "This title would play as it is.",
    );
    assert.equal(
      describePlaybackPlan({ plan: "direct", from_copy: true }).headline,
      "A prepared copy would play.",
    );
    assert.equal(
      describePlaybackPlan({ plan: "audio" }).headline,
      "The picture stays; the sound is converted.",
    );
    assert.equal(
      describePlaybackPlan({ plan: "transcode" }).headline,
      "The picture is converted for this device.",
    );
    assert.equal(
      describePlaybackPlan({ plan: "plex-fallback" }).headline,
      "This title would play through Plex.",
    );
  });

  it("keeps the server reason and drops file paths", () => {
    const clean = describePlaybackPlan({
      plan: "remux",
      reason: "MKV container; H.264 + AAC playable on chrome",
    });
    assert.equal(clean.why, "MKV container; H.264 + AAC playable on chrome");
    const dirty = describePlaybackPlan({
      plan: "remux",
      reason: "Could not read /data/media/movies/Film.mkv",
    });
    assert.equal(dirty.why, "");
    assert.equal(looksLikeFilePath("/data/media/movies/Film.mkv"), true);
    assert.equal(withoutFilePaths("plays on chrome"), "plays on chrome");
  });
});

describe("runtime speed", () => {
  it("marks green, amber, and red against the fixed limits", () => {
    assert.equal(runtimeTone({ window: 8, p50_ms: 40, max_ms: 90 }, "api"), "ok");
    assert.equal(runtimeTone({ window: 8, p50_ms: 250, max_ms: 400 }, "api"), "warn");
    assert.equal(runtimeTone({ window: 8, p50_ms: 40, max_ms: 900 }, "api"), "err");
    assert.equal(runtimeTone({ window: 0 }, "api"), "mut");
  });

  it("lists one line per area", () => {
    const rows = runtimeAreaRows({
      latency: {
        api: { window: 4, p50_ms: 40, max_ms: 80 },
        chat: { window: 0 },
      },
    });
    assert.equal(rows.length, 6);
    assert.equal(rows[1].label, "Other pages");
    assert.equal(rows[1].typical, "40 ms");
    assert.equal(rows[5].empty, true);
    assert.equal(formatRuntimeMs(1500), "1.5 s");
  });
});

describe("watch ledger and repairs", () => {
  it("summarises counts without titles", () => {
    const lines = watchLedgerLines({
      events_total: 4,
      events_mapped: 3,
      events_unmapped: 1,
      sessions: 2,
      completions: 1,
      sources: [{ source: "plex_history", capability: "available" }],
    });
    assert.match(lines.join(" "), /4 watch events/);
    assert.match(lines.join(" "), /1 not linked/);
    assert.equal(watchLedgerNeedsRepair({ events_unmapped: 1 }), true);
    assert.equal(watchLedgerNeedsRepair({ events_unmapped: 0 }), false);
    for (const line of lines) {
      assert.equal(looksLikeFilePath(line), false);
    }
  });

  it("maps a rematch repair into the existing fix row", () => {
    const item = mapRepairApiItem({
      id: 12,
      source: "radarr_register",
      title: "Night Ferry",
      year: 1998,
      kind: "path_conflict",
      message: "The folder does not match.",
      media_type: "movie",
      plex_tmdb_id: 11,
      radarr_tmdb_id: 22,
      folder_path: "Movies/Night Ferry",
      soft_match: true,
    });
    assert.equal(item.plexTmdbId, 11);
    assert.equal(item.folderPath, "Movies/Night Ferry");
    assert.ok(item.actions.includes("use_radarr"));
  });
});

describe("task run log", () => {
  it("groups last runs under each task", () => {
    const grouped = groupTaskLogByTask([
      { seq: 1, task: "household_backup", message: "Started" },
      { seq: 2, task: "member_weekly_rail", message: "Finished" },
      { seq: 3, task: "household_backup", message: "Finished" },
    ]);
    assert.equal(grouped.household_backup.length, 2);
    assert.equal(grouped.member_weekly_rail.length, 1);
  });
});
