import assert from "node:assert/strict";
import test from "node:test";

import {
  clampTooltipLeftPct,
  formatTrickplayBytes,
  frameIndexForTimeMs,
  preloadUrlsForTimeMs,
  resolveTrickplayCue,
} from "./trickplay.ts";

test("frameIndexForTimeMs clamps cleanly to available bounds", () => {
  const idx = { available: true, count: 12, interval_ms: 10000 };
  assert.equal(frameIndexForTimeMs(0, idx), 0);
  assert.equal(frameIndexForTimeMs(9999, idx), 0);
  assert.equal(frameIndexForTimeMs(10000, idx), 1);
  assert.equal(frameIndexForTimeMs(55000, idx), 5);
  assert.equal(frameIndexForTimeMs(999999, idx), 11);
  assert.equal(frameIndexForTimeMs(-5000, idx), 0);
  assert.equal(
    frameIndexForTimeMs(5000, { available: false, count: 12, interval_ms: 10000 }),
    null,
  );
  assert.equal(frameIndexForTimeMs(5000, null), null);
});

test("resolveTrickplayCue computes sprite sheet coordinates across sheets", () => {
  const index = {
    available: true,
    kind: "sprite",
    mode: "sprite",
    interval_ms: 10000,
    count: 125,
    width: 240,
    height: 135,
    cols: 10,
    rows: 10,
    sheet_count: 2,
    frames_per_sheet: 100,
    sheet_url_template: "/api/playback/s1/thumbs/sheet/{s}.jpg",
  };

  // Frame 0 -> sheet 0, row 0, col 0
  const first = resolveTrickplayCue(0, index);
  assert.equal(first?.mode, "sprite");
  assert.equal(first?.sheetIndex, 0);
  assert.equal(first?.col, 0);
  assert.equal(first?.row, 0);
  assert.equal(first?.bgPosX, 0);
  assert.equal(first?.bgPosY, 0);
  assert.equal(first?.url, "/api/playback/s1/thumbs/sheet/0.jpg");

  // Frame 23 (230 s) -> sheet 0, row 2, col 3
  const mid = resolveTrickplayCue(230_000, index);
  assert.equal(mid?.mode, "sprite");
  assert.equal(mid?.sheetIndex, 0);
  assert.equal(mid?.row, 2);
  assert.equal(mid?.col, 3);
  assert.ok(Math.abs(mid.bgPosX - (3 / 9) * 100) < 0.001);
  assert.ok(Math.abs(mid.bgPosY - (2 / 9) * 100) < 0.001);

  // Frame 105 (1050 s) -> sheet 1, row 0, col 5
  const sheet2 = resolveTrickplayCue(1_050_000, index);
  assert.equal(sheet2?.mode, "sprite");
  assert.equal(sheet2?.sheetIndex, 1);
  assert.equal(sheet2?.row, 0);
  assert.equal(sheet2?.col, 5);
  assert.equal(sheet2?.url, "/api/playback/s1/thumbs/sheet/1.jpg");
});

test("resolveTrickplayCue resolves BIF frame URLs", () => {
  const index = {
    available: true,
    kind: "bif",
    mode: "frames",
    interval_ms: 10000,
    count: 50,
    width: 320,
    height: 180,
    frame_url_template: "/api/playback/s2/thumbs/{n}.jpg",
  };
  const cue = resolveTrickplayCue(42_000, index);
  assert.deepEqual(cue, {
    mode: "frames",
    index: 4,
    url: "/api/playback/s2/thumbs/4.jpg",
    width: 320,
    height: 180,
  });
});

test("preloadUrlsForTimeMs returns deduplicated active and neighbor URLs", () => {
  const spriteIndex = {
    available: true,
    mode: "sprite",
    interval_ms: 10000,
    count: 250,
    cols: 10,
    rows: 10,
    sheet_count: 3,
    frames_per_sheet: 100,
    sheet_url_template: "/api/playback/s1/thumbs/sheet/{s}.jpg",
  };
  assert.deepEqual(preloadUrlsForTimeMs(50_000, spriteIndex), [
    "/api/playback/s1/thumbs/sheet/0.jpg",
    "/api/playback/s1/thumbs/sheet/1.jpg",
  ]);
  assert.deepEqual(preloadUrlsForTimeMs(1_100_000, spriteIndex), [
    "/api/playback/s1/thumbs/sheet/1.jpg",
    "/api/playback/s1/thumbs/sheet/2.jpg",
    "/api/playback/s1/thumbs/sheet/0.jpg",
  ]);

  const bifIndex = {
    available: true,
    mode: "frames",
    interval_ms: 10000,
    count: 5,
    frame_url_template: "/api/playback/s2/thumbs/{n}.jpg",
  };
  assert.deepEqual(preloadUrlsForTimeMs(0, bifIndex), [
    "/api/playback/s2/thumbs/0.jpg",
    "/api/playback/s2/thumbs/1.jpg",
    "/api/playback/s2/thumbs/2.jpg",
  ]);
});

test("clampTooltipLeftPct keeps tooltip inside scrubber edges", () => {
  // 200px wide tooltip on a 1000px track -> half is 10%
  assert.equal(clampTooltipLeftPct(2, 1000, 200), 10);
  assert.equal(clampTooltipLeftPct(98, 1000, 200), 90);
  assert.equal(clampTooltipLeftPct(50, 1000, 200), 50);
  // Very narrow track centers tooltip at 50%
  assert.equal(clampTooltipLeftPct(10, 150, 200), 50);
});

test("formatTrickplayBytes formats readable disk sizes", () => {
  assert.equal(formatTrickplayBytes(0), "0 B");
  assert.equal(formatTrickplayBytes(512), "512 B");
  assert.equal(formatTrickplayBytes(2048), "2.0 KB");
  assert.equal(formatTrickplayBytes(2.4 * 1024 * 1024), "2.4 MB");
  assert.equal(formatTrickplayBytes(1.25 * 1024 * 1024 * 1024), "1.25 GB");
});
