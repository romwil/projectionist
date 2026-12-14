import assert from "node:assert/strict";
import test from "node:test";

import {
  CHOICE_AFTER_MS,
  WARMUP_AFTER_MS,
  artFace,
  choicesDue,
  filmReadyForHandoff,
  honestStatus,
  jokeForHumor,
  nextWarmupLine,
  shouldPreloadDuringPreroll,
  warmupShouldShow,
} from "./warmupScreen.ts";

const lines = {
  general: ["rewinding. be kind.", "dusting off the good copy."],
  steps: {
    encoding_audio: ["teaching your surround sound to share.", "folding seven speakers into fewer speakers."],
    remuxing: ["reading the label on the reel."],
  },
};

test("a quiet start shows the warm-up, and a picture or a preroll hides it", () => {
  assert.equal(warmupShouldShow({ elapsedMs: WARMUP_AFTER_MS - 1, hasPicture: false, prerollPlaying: false }), false);
  assert.equal(warmupShouldShow({ elapsedMs: WARMUP_AFTER_MS, hasPicture: false, prerollPlaying: false }), true);
  assert.equal(warmupShouldShow({ elapsedMs: 5_000, hasPicture: true, prerollPlaying: false }), false);
  assert.equal(warmupShouldShow({ elapsedMs: 5_000, hasPicture: false, prerollPlaying: true }), false);
});

test("lines prefer the step pool, never repeat, and dry humor stays quiet", () => {
  const used = new Set();
  const first = nextWarmupLine(lines, "encoding_audio", used, () => 0);
  assert.equal(first, "teaching your surround sound to share.");
  used.add(first);
  const second = nextWarmupLine(lines, "encoding_audio", used, () => 0);
  assert.equal(second, "folding seven speakers into fewer speakers.");
  used.add(second);
  const fromGeneral = nextWarmupLine(lines, "encoding_audio", used, () => 0);
  assert.equal(fromGeneral, "rewinding. be kind.");
  used.add(fromGeneral);
  used.add("dusting off the good copy.");
  assert.equal(nextWarmupLine(lines, "encoding_audio", used, () => 0), "");
  assert.equal(jokeForHumor("on", first, false), first);
  assert.equal(jokeForHumor("dry", first, false), "");
  assert.equal(jokeForHumor("on", first, true), "");
});

test("nextWarmupLine shuffles among unused step lines", () => {
  const used = new Set();
  const pickLast = nextWarmupLine(lines, "encoding_audio", used, () => 0.99);
  assert.equal(pickLast, "folding seven speakers into fewer speakers.");
  used.add(pickLast);
  const remaining = nextWarmupLine(lines, "encoding_audio", used, () => 0);
  assert.equal(remaining, "teaching your surround sound to share.");
  assert.ok(lines.steps.encoding_audio.includes(pickLast));
  assert.ok(lines.steps.encoding_audio.includes(remaining));
});

test("the status names the step and the 45 second choices wait for a picture", () => {
  assert.equal(honestStatus("encoding_audio", 6_200), "Preparing the sound for your speakers · 6 s");
  assert.equal(choicesDue({ elapsedMs: CHOICE_AFTER_MS - 1, hasPicture: false }), false);
  assert.equal(choicesDue({ elapsedMs: CHOICE_AFTER_MS, hasPicture: false }), true);
  assert.equal(choicesDue({ elapsedMs: CHOICE_AFTER_MS + 1, hasPicture: true }), false);
});

test("the film preloads in the last seconds of a ready preroll", () => {
  assert.equal(shouldPreloadDuringPreroll({ currentTime: 10, duration: 20, filmReady: true }), false);
  assert.equal(shouldPreloadDuringPreroll({ currentTime: 16, duration: 20, filmReady: true }), true);
  assert.equal(shouldPreloadDuringPreroll({ currentTime: 19, duration: 20, filmReady: false }), false);
  assert.equal(filmReadyForHandoff({ state: "preparing", engine: true }), false);
  assert.equal(filmReadyForHandoff({ state: "ready", engine: true }), true);
  assert.equal(filmReadyForHandoff({ plan: "library", state: "", engine: true }), true);
});

test("reduced motion holds one art face", () => {
  assert.equal(artFace(0, false), "backdrop");
  assert.equal(artFace(8_000, false), "poster");
  assert.equal(artFace(8_000, true), "backdrop");
});

test("warm-up stage letterboxes 1920×1080 and turns into a page on phones", async () => {
  const { WARMUP_STAGE, warmupStageFit } = await import("./warmupScreen.ts");
  assert.deepEqual(warmupStageFit(1920, 1080), { page: false, scale: 1, x: 0, y: 0 });
  const mac = warmupStageFit(1440, 900);
  assert.equal(mac.scale, 0.75);
  assert.equal(mac.x, 0);
  assert.equal(mac.y, (900 - WARMUP_STAGE.height * 0.75) / 2);
  assert.equal(warmupStageFit(390, 844).page, true);
  assert.equal(warmupStageFit(768, 1024).page, false);
});

test("warm-up runtime reads like the board", async () => {
  const { runtimeLabel } = await import("./warmupScreen.ts");
  assert.equal(runtimeLabel(170 * 60_000), "2h 50m");
  assert.equal(runtimeLabel(65 * 60_000), "1h 05m");
  assert.equal(runtimeLabel(48 * 60_000), "48m");
  assert.equal(runtimeLabel(0), "");
});
