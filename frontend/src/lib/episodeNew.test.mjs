import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  airedLabel,
  episodeEyebrow,
  episodeShortCode,
  formatSize,
  progressPercent,
  resumeLabel,
  seasonHref,
  stripLabel,
  yourProgressLabel,
} from "./episodeNew.ts";

describe("episodeNew", () => {
  it("formats codes", () => {
    assert.equal(episodeEyebrow(2, 5), "Season 2 · Episode 5");
    assert.equal(episodeShortCode(2, 5), "S2 · E5");
    assert.equal(episodeEyebrow(null, 5), "Episode 5");
  });

  it("reads only the member's own progress", () => {
    assert.equal(progressPercent(null), 0);
    assert.equal(progressPercent({ offset_ms: 0, duration_ms: 100 }), 0);
    assert.equal(progressPercent({ offset_ms: 2_400_000, duration_ms: 3_480_000 }), 69);
    assert.equal(progressPercent({ offset_ms: 600_000 }, 50), 20);
    assert.equal(progressPercent({ completed: true }), 100);
    assert.equal(
      yourProgressLabel({ offset_ms: 2_400_000, duration_ms: 3_480_000 }),
      "40 of 58 min",
    );
    assert.equal(yourProgressLabel({ completed: true }), "Watched");
    assert.equal(yourProgressLabel({ offset_ms: 0 }), "");
  });

  it("labels resume and the season strip", () => {
    assert.equal(resumeLabel(null), "Play");
    assert.equal(resumeLabel({ minutes_left: 18 }), "Resume · 18 min left");
    assert.equal(stripLabel({ episode_number: 5, current: true }), "E5 · Now viewing");
    assert.equal(stripLabel({ episode_number: 3, progress: { completed: true } }), "E3 · Watched");
    assert.equal(stripLabel({ episode_number: 6, progress: {} }), "E6");
  });

  it("formats dates, sizes and the season link", () => {
    assert.equal(airedLabel("2003-07-13"), "Jul 2003");
    assert.equal(airedLabel("2003-07-13", { long: true }), "Jul 13, 2003");
    assert.equal(formatSize(3.1 * 1024 ** 3), "3.1 GB");
    assert.equal(formatSize(0), "");
    assert.equal(seasonHref("/title/show/9", 2), "/title/show/9?season=2");
    assert.equal(seasonHref("", 2), "");
  });
});
