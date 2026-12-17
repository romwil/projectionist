import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  clientLabel,
  formatSeconds,
  formatShare,
  formatStalls,
  reportRows,
  reasonLabel,
} from "./playbackReport.ts";

describe("playbackReport formatting", () => {
  it("formats times as seconds with one decimal", () => {
    assert.equal(formatSeconds(1800), "1.8 s");
    assert.equal(formatSeconds(0), "0.0 s");
    assert.equal(formatSeconds(null), "–");
  });
  it("formats Plex share as a percentage and stalls with one decimal", () => {
    assert.equal(formatShare(0.256), "26%");
    assert.equal(formatShare(1), "100%");
    assert.equal(formatStalls(2), "2.0");
    assert.equal(formatStalls(0.25), "0.3");
  });
  it("names clients", () => {
    assert.equal(clientLabel("appletv"), "Apple TV");
    assert.equal(clientLabel("iphone"), "iPhone");
    assert.equal(clientLabel("ipad"), "iPad");
    assert.equal(clientLabel("mac"), "Mac");
    assert.equal(clientLabel("web"), "Web");
  });
  it("shows only clients with plays, in a fixed order", () => {
    const rows = reportRows({
      mac: { plays: 0 },
      iphone: { plays: 2, ttff_p50_ms: 900, ttff_p95_ms: 2100, seek_p50_ms: 300, stalls_per_hour: 0.5, plex_share: 0.5 },
      web: { plays: 1, ttff_p50_ms: null, ttff_p95_ms: null, seek_p50_ms: null, stalls_per_hour: 0, plex_share: 0 },
    });
    assert.deepEqual(rows.map((r) => r.name), ["Web", "iPhone"]);
    assert.equal(rows[1].ttff, "0.9 s / 2.1 s");
    assert.equal(rows[1].seek, "0.3 s");
    assert.equal(rows[1].stalls, "0.5");
    assert.equal(rows[1].plex, "50%");
    assert.equal(rows[0].ttff, "–");
    assert.equal(rows[0].wrongStart, 0);
    assert.deepEqual(reportRows({}), []);
    assert.deepEqual(reportRows(undefined), []);
  });
  it("labels server-only plays Other, last, and carries wrong starts", () => {
    const rows = reportRows({
      unknown: { plays: 1 },
      mac: { plays: 2, wrong_start_count: 3 },
    });
    assert.deepEqual(rows.map((r) => r.name), ["Mac", "Other"]);
    assert.equal(rows[0].wrongStart, 3);
  });
  it("makes reasons readable", () => {
    assert.equal(reasonLabel("no_audio"), "No audio");
    assert.equal(reasonLabel(""), "Unknown");
  });
});
