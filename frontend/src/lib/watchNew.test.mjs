import assert from "node:assert/strict";
import test from "node:test";

import { dispatchLibraryPlayKey, theaterKeyAction } from "./theaterPlayer.ts";
import {
  autoplayStreakKey,
  createShiftHold,
  formatRemainingMs,
  formatWatchDuration,
  hoverTimeMs,
  isRelatedRailHash,
  isStillWatchingContinueKey,
  loadAutoplayStreak,
  loadSubtitleStyle,
  movieEndCardDestinations,
  movieEndCardHeading,
  persistAutoplayStreak,
  persistSubtitleStyle,
  resolveAutoplayCountdownSeconds,
  shouldPromptStillWatching,
  shouldShowNewMovieEndCard,
  skipIntroVisible,
  stepPlaybackSpeed,
  subtitleStyleKey,
  toggleDoubleSpeed,
  upNextCreditsMs,
  upNextEpisodeCode,
  upNextState,
  watchKeyAction,
  watchTitleBlock,
} from "./watchNew.ts";

/** The spec's keyboard table, pinned so a later change can't drop a key. */
const WATCH_KEY_MAP = [
  [{ key: " " }, { type: "toggle" }],
  [{ key: "k" }, { type: "toggle" }],
  [{ key: "K" }, { type: "toggle" }],
  [{ key: "s" }, { type: "toggle" }],
  [{ key: "S" }, { type: "toggle" }],
  [{ key: "ArrowLeft" }, { type: "skip", seconds: -10 }],
  [{ key: "j" }, { type: "skip", seconds: -10 }],
  [{ key: "J" }, { type: "skip", seconds: -10 }],
  [{ key: "a" }, { type: "skip", seconds: -10 }],
  [{ key: "A" }, { type: "skip", seconds: -10 }],
  [{ key: "ArrowRight" }, { type: "skip", seconds: 10 }],
  [{ key: "l" }, { type: "skip", seconds: 10 }],
  [{ key: "L" }, { type: "skip", seconds: 10 }],
  [{ key: "d" }, { type: "skip", seconds: 10 }],
  [{ key: "D" }, { type: "skip", seconds: 10 }],
  [
    { key: "ArrowLeft", shiftKey: true },
    { type: "skip", seconds: -30 },
  ],
  [
    { key: "ArrowRight", shiftKey: true },
    { type: "skip", seconds: 30 },
  ],
  [{ key: "ArrowUp" }, { type: "volume", delta: 0.1 }],
  [{ key: "ArrowDown" }, { type: "volume", delta: -0.1 }],
  [{ key: "m" }, { type: "mute" }],
  [{ key: "M" }, { type: "mute" }],
  [{ key: "c" }, { type: "captions" }],
  [{ key: "C" }, { type: "captions" }],
  [{ key: "f" }, { type: "fullscreen" }],
  [{ key: "F" }, { type: "fullscreen" }],
  [{ key: "Escape" }, { type: "escape" }],
  [{ key: "2" }, { type: "speed2x" }],
  [
    { key: ">", shiftKey: true },
    { type: "speedStep", direction: 1 },
  ],
  [
    { key: "<", shiftKey: true },
    { type: "speedStep", direction: -1 },
  ],
  [{ key: "n" }, { type: "next" }],
  [{ key: "N" }, { type: "next" }],
  [{ key: "[" }, { type: "subtitleDelay", delta: -0.1 }],
  [{ key: "]" }, { type: "subtitleDelay", delta: 0.1 }],
];

test("watchKeyAction pins the full Watch keyboard table", () => {
  for (const [event, expected] of WATCH_KEY_MAP) {
    assert.deepEqual(watchKeyAction(event), expected, `key ${JSON.stringify(event)}`);
  }
  for (const key of ["x", "Enter", "Tab", "?", "1", "Shift"]) {
    assert.equal(watchKeyAction({ key }), null, key);
  }
  // Browser modifier chords (e.g. Cmd+[ back) are never hijacked.
  assert.equal(watchKeyAction({ key: "[", metaKey: true }), null);
  assert.equal(watchKeyAction({ key: "]", ctrlKey: true }), null);
  assert.equal(watchKeyAction({ key: "[", altKey: true }), null);
});

test("every key the classic player handles still does something in the new look", () => {
  const classic = [
    " ",
    "k",
    "K",
    "s",
    "S",
    "j",
    "J",
    "a",
    "A",
    "ArrowLeft",
    "l",
    "L",
    "d",
    "D",
    "ArrowRight",
    "m",
    "M",
    "c",
    "C",
    "f",
    "F",
    "Escape",
  ];
  for (const key of classic) {
    assert.ok(theaterKeyAction(key), `classic ${key}`);
    assert.ok(watchKeyAction({ key }), `new ${key}`);
  }
});

test("dispatchLibraryPlayKey defaults to 10 s and honors a custom skip interval", () => {
  const seen = [];
  const skipBy = (s) => seen.push(s);
  const ev = (key) => ({ key, preventDefault() {}, target: null });
  dispatchLibraryPlayKey(ev("ArrowLeft"), { skipBy });
  dispatchLibraryPlayKey(ev("ArrowRight"), { skipBy, skipSeconds: 30 });
  assert.deepEqual(seen, [-10, 30]);
});

test("speed steps and the 2 toggle", () => {
  assert.equal(stepPlaybackSpeed(1, 1), 1.25);
  assert.equal(stepPlaybackSpeed(1, -1), 0.75);
  assert.equal(stepPlaybackSpeed(2, 1), 2);
  assert.equal(stepPlaybackSpeed(0.5, -1), 0.5);
  assert.equal(stepPlaybackSpeed(1.1, 1), 1.25);
  assert.equal(toggleDoubleSpeed(1), 2);
  assert.equal(toggleDoubleSpeed(1.5), 2);
  assert.equal(toggleDoubleSpeed(2), 1);
});

function fakeTimers() {
  const timers = new Map();
  let id = 0;
  return {
    setTimer(fn) {
      id += 1;
      timers.set(id, fn);
      return id;
    },
    clearTimer(i) {
      timers.delete(i);
    },
    fire() {
      const fns = [...timers.values()];
      timers.clear();
      fns.forEach((fn) => fn());
    },
  };
}

test("Shift held alone starts 2× and release restores", () => {
  const t = fakeTimers();
  const log = [];
  const hold = createShiftHold({
    onStart: () => log.push("start"),
    onEnd: () => log.push("end"),
    ...t,
  });
  hold.keyDown({ key: "Shift" });
  assert.deepEqual(log, []);
  t.fire();
  assert.deepEqual(log, ["start"]);
  hold.keyDown({ key: "Shift", repeat: true });
  hold.keyUp({ key: "Shift" });
  assert.deepEqual(log, ["start", "end"]);
});

test("Shift+arrow chords never trigger 2×", () => {
  const t = fakeTimers();
  const log = [];
  const hold = createShiftHold({
    onStart: () => log.push("start"),
    onEnd: () => log.push("end"),
    ...t,
  });
  hold.keyDown({ key: "Shift" });
  hold.keyDown({ key: "ArrowRight", shiftKey: true });
  t.fire();
  hold.keyDown({ key: "ArrowRight", shiftKey: true });
  hold.keyUp({ key: "Shift" });
  assert.deepEqual(log, []);
  hold.keyDown({ key: "Shift" });
  t.fire();
  assert.deepEqual(log, ["start"]);
});

test("losing focus releases the Shift hold", () => {
  const t = fakeTimers();
  const log = [];
  const hold = createShiftHold({
    onStart: () => log.push("start"),
    onEnd: () => log.push("end"),
    ...t,
  });
  hold.keyDown({ key: "Shift" });
  t.fire();
  hold.blur();
  assert.deepEqual(log, ["start", "end"]);
  assert.equal(hold.isActive(), false);
});

test("Next episode pill from the last 10 %, Up next card in the last 30 s or at credits", () => {
  const d = 3_000_000;
  assert.deepEqual(upNextState({ nowMs: 100_000, durationMs: d, hasNext: true }), {
    pill: false,
    card: false,
  });
  assert.deepEqual(upNextState({ nowMs: 2_700_000, durationMs: d, hasNext: true }), {
    pill: true,
    card: false,
  });
  assert.deepEqual(upNextState({ nowMs: 2_975_000, durationMs: d, hasNext: true }), {
    pill: true,
    card: true,
  });
  assert.deepEqual(upNextState({ nowMs: 2_975_000, durationMs: d, hasNext: false }), {
    pill: false,
    card: false,
  });
  assert.deepEqual(
    upNextState({ nowMs: 2_500_000, durationMs: d, hasNext: true, creditsMs: 2_400_000 }),
    { pill: true, card: true },
  );
});

test("remaining time and hover time", () => {
  assert.equal(formatRemainingMs(0, 2_506_000), "−41:46");
  assert.equal(formatRemainingMs(0, 0), "–:––");
  assert.equal(hoverTimeMs(150, 100, 200, 1_000_000), 250_000);
  assert.equal(hoverTimeMs(0, 100, 200, 1_000_000), 0);
});

function memoryStorage() {
  const data = new Map();
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
  };
}

test("subtitle Size and Position persist per profile", () => {
  const storage = memoryStorage();
  assert.deepEqual(loadSubtitleStyle("7", storage), { size: "m", position: "bottom", color: "white", background: "box" });
  persistSubtitleStyle("7", { size: "l" }, storage);
  persistSubtitleStyle("7", { position: "top" }, storage);
  assert.deepEqual(loadSubtitleStyle("7", storage), { size: "l", position: "top", color: "white", background: "box" });
  assert.deepEqual(loadSubtitleStyle("8", storage), { size: "m", position: "bottom", color: "white", background: "box" });
  assert.equal(subtitleStyleKey(""), "projectionist.subtitle_style.device");
});

test("title block for a movie and an episode", () => {
  assert.deepEqual(watchTitleBlock({ title: "[Title]", year: 2001 }, 6_000_000), {
    kicker: "",
    title: "[Title]",
    year: "2001",
    meta: "1 h 40 min",
  });
  assert.deepEqual(
    watchTitleBlock({ title: "[Episode]", show_title: "[Show]", season: 2, episode: 5 }, 3_480_000),
    { kicker: "[Show]", title: "S2 E5 · [Episode]", year: "", meta: "58 min" },
  );
});

test("autoplay countdown resolves allowed options and falls back to 8 s", () => {
  assert.equal(resolveAutoplayCountdownSeconds(5), 5);
  assert.equal(resolveAutoplayCountdownSeconds(8), 8);
  assert.equal(resolveAutoplayCountdownSeconds(15), 15);
  assert.equal(resolveAutoplayCountdownSeconds(10), 8);
  assert.equal(resolveAutoplayCountdownSeconds(undefined), 8);
});

test("autoplay streak persists per member and show and prompts before the 4th episode", () => {
  const storage = memoryStorage();
  assert.equal(autoplayStreakKey("u-1", "show-a"), "projectionist.autoplay_streak.u-1.show-a");
  assert.equal(loadAutoplayStreak("u-1", "show-a", storage), 0);
  persistAutoplayStreak("u-1", "show-a", 2, storage);
  assert.equal(loadAutoplayStreak("u-1", "show-a", storage), 2);
  assert.equal(loadAutoplayStreak("u-2", "show-a", storage), 0);
  assert.equal(loadAutoplayStreak("u-1", "show-b", storage), 0);
  persistAutoplayStreak("u-1", "show-a", 0, storage);
  assert.equal(loadAutoplayStreak("u-1", "show-a", storage), 0);

  // Limit 3: Ep 1 (streak 0) -> Ep 2 (streak 1) -> Ep 3 (streak 2 -> prompt before Ep 4).
  assert.equal(shouldPromptStillWatching({ streak: 0, stillWatchingAfter: 3 }), false);
  assert.equal(shouldPromptStillWatching({ streak: 1, stillWatchingAfter: 3 }), false);
  assert.equal(shouldPromptStillWatching({ streak: 2, stillWatchingAfter: 3 }), true);
  assert.equal(shouldPromptStillWatching({ streak: 5, stillWatchingAfter: 0 }), false);
});

test("isStillWatchingContinueKey accepts regular keys and ignores modifiers/Tab", () => {
  assert.equal(isStillWatchingContinueKey({ key: " " }), true);
  assert.equal(isStillWatchingContinueKey({ key: "Enter" }), true);
  assert.equal(isStillWatchingContinueKey({ key: "ArrowRight" }), true);
  assert.equal(isStillWatchingContinueKey({ key: "k" }), true);
  assert.equal(isStillWatchingContinueKey({ key: "Shift" }), false);
  assert.equal(isStillWatchingContinueKey({ key: "Tab" }), false);
  assert.equal(isStillWatchingContinueKey({ key: "r", metaKey: true }), false);
  assert.equal(isStillWatchingContinueKey({ key: "w", ctrlKey: true }), false);
});

test("skipIntroVisible matches [start_ms, end_ms) boundaries and rejects invalid markers", () => {
  const intro = { start_ms: 15_000, end_ms: 75_000 };
  assert.equal(skipIntroVisible({ nowMs: 14_999, intro }), false);
  assert.equal(skipIntroVisible({ nowMs: 15_000, intro }), true);
  assert.equal(skipIntroVisible({ nowMs: 42_000, intro }), true);
  assert.equal(skipIntroVisible({ nowMs: 74_999, intro }), true);
  assert.equal(skipIntroVisible({ nowMs: 75_000, intro }), false);
  assert.equal(skipIntroVisible({ nowMs: 20_000, intro: null }), false);
  assert.equal(
    skipIntroVisible({ nowMs: 20_000, intro: { start_ms: 50_000, end_ms: 50_000 } }),
    false,
  );
  assert.equal(
    skipIntroVisible({ nowMs: 20_000, intro: { start_ms: 50_000, end_ms: 10_000 } }),
    false,
  );
});

test("upNextCreditsMs, upNextEpisodeCode, and formatWatchDuration", () => {
  assert.equal(upNextCreditsMs({ credits: { start_ms: 2_400_000, end_ms: 2_520_000 } }), 2_400_000);
  assert.equal(upNextCreditsMs({ credits: null }), null);
  assert.equal(upNextCreditsMs(null), null);
  assert.equal(upNextEpisodeCode({ season: 2, episode: 6 }), "S2 · E6");
  assert.equal(upNextEpisodeCode({ season: 2, episode: null }), "");
  assert.equal(upNextEpisodeCode(null), "");
  assert.equal(formatWatchDuration(2_520_000), "42 min");
  assert.equal(formatWatchDuration(3_600_000), "1 h");
  assert.equal(formatWatchDuration(4_500_000), "1 h 15 min");
  assert.equal(formatWatchDuration(null), "");
});

test("movie end card heading, destinations, visibility, and #related hash", () => {
  assert.equal(movieEndCardHeading("[Sample film]"), "You finished [Sample film]");
  assert.equal(movieEndCardHeading("  "), "You finished this title");
  assert.equal(movieEndCardHeading(null), "You finished this title");

  assert.deepEqual(movieEndCardDestinations({ tmdb_id: 949, rating_key: "rk-949" }), {
    titlePath: "/title/movie/949",
    moreLikeThisPath: "/title/movie/949#related",
  });
  assert.deepEqual(movieEndCardDestinations({ rating_key: "rk-949" }), {
    titlePath: "/title/movie/rk-949?id_type=rating_key",
    moreLikeThisPath: "/title/movie/rk-949?id_type=rating_key#related",
  });
  assert.deepEqual(movieEndCardDestinations({}), {
    titlePath: "",
    moreLikeThisPath: "",
  });

  assert.equal(isRelatedRailHash("#related"), true);
  assert.equal(isRelatedRailHash("#RELATED"), true);
  assert.equal(isRelatedRailHash("#other"), false);
  assert.equal(isRelatedRailHash(""), false);

  assert.equal(shouldShowNewMovieEndCard({ ended: true, mediaType: "movie" }), true);
  assert.equal(
    shouldShowNewMovieEndCard({ ended: false, mediaType: "movie" }),
    false,
  );
  assert.equal(
    shouldShowNewMovieEndCard({ ended: true, mediaType: "episode" }),
    false,
  );
  assert.equal(
    shouldShowNewMovieEndCard({ ended: true, mediaType: "movie", hasError: true }),
    false,
  );
});

test("subtitle color and background persist and fall back safely", () => {
  const map = new Map();
  const storage = { getItem: (k) => map.get(k) ?? null, setItem: (k, v) => map.set(k, v) };
  persistSubtitleStyle("9", { color: "yellow", background: "outline" }, storage);
  assert.deepEqual(loadSubtitleStyle("9", storage), {
    size: "m",
    position: "bottom",
    color: "yellow",
    background: "outline",
  });
  map.set("projectionist.subtitle_style.9", JSON.stringify({ color: "magenta", background: "x" }));
  assert.deepEqual(loadSubtitleStyle("9", storage), {
    size: "m",
    position: "bottom",
    color: "white",
    background: "box",
  });
});
