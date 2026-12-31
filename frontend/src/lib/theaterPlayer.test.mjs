import assert from "node:assert/strict";
import test from "node:test";

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { WATCH_LONG_SKIP_SECONDS, WATCH_SKIP_SECONDS } from "./shortcutsKeymap";
import {
  engineSeekNeedsRestart,
  stableDurationMs,
  HOLD_PLAYBACK_RATE,
  OSD_IDLE_MS,
  RESUME_THRESHOLD_MS,
  SCRUB_MAX,
  SEEK_PICTURE_TIMEOUT_MS,
  SEEK_RESTART_DEBOUNCE_MS,
  canLocalSeekTo,
  capturePlaybackHoldFrame,
  createScrubCommit,
  dispatchPictureTap,
  bottomThirdTapResult,
  centerPlayHoldAfterOsdHide,
  pictureTapIntent,
  canResumeAttachedStream,
  clampTime,
  applyHoldPlaybackRate,
  clearTheaterTextSelection,
  createStageGesture,
  formatClockMs,
  holdToRateShouldCancelTap,
  libraryBufferingCopy,
  libraryBufferingHealth,
  restoreHoldPlaybackRate,
  shouldShowHoldRateChip,
  shouldShowLibraryBufferingChip,
  stepLibraryBufferingUi,
  EXPLORE_PATH,
  NEXT_EPISODE_MISSING_MESSAGE,
  NEXT_EPISODE_UNAVAILABLE_MESSAGE,
  libraryWatchPath,
  libraryWatchPopoutPath,
  nextEpisodeEndCardAction,
  runEndCardBackToExplore,
  runNextEpisodeEndCard,
  libraryWatchTo,
  watchRec,
  watchStartIntent,
  msFromScrubPct,
  playbackSrcForSeek,
  newStreamOffsetMs,
  playerStartPositionSec,
  playheadMsFromMedia,
  notePlayingBeforeHide,
  scrubPctFromMs,
  seekTimelineOriginMs,
  shouldRevealPlaybackPicture,
  shouldAutoResumePlayback,
  shouldPauseOnVisibilityHide,
  shouldPublishTheaterPauseStatus,
  shouldResumeOnPageShow,
  shouldResumeFromOffset,
  shouldStopSessionOnPageHide,
  shouldSendProgress,
  skipDeltaForZone,
  suppressHoldTextSelection,
  skipZoneFromClientX,
  theaterHlsConfig,
  dispatchLibraryPlayKey,
  isPlayShortcutBlockedTarget,
  theaterKeyAction,
  toggleTheaterFullscreen,
  isDocumentFullscreen,
  isIosSafariUserAgent,
  playStageChrome,
  shouldUseWebkitVideoFullscreen,
} from "./theaterPlayer.ts";

test("libraryWatchPath encodes the rating key", () => {
  assert.equal(libraryWatchPath("plex-949"), "/watch/plex-949");
  assert.equal(libraryWatchPath("abc/1"), "/watch/abc%2F1");
  assert.equal(libraryWatchPath(""), "");
  assert.equal(libraryWatchPopoutPath("9"), "/watch/9/popout");
});

test("seek restart debounce is short but non-zero", () => {
  assert.ok(SEEK_RESTART_DEBOUNCE_MS >= 100);
  assert.ok(SEEK_RESTART_DEBOUNCE_MS <= 500);
});

test("libraryWatchTo carries return state", () => {
  assert.deepEqual(libraryWatchTo("99", { pathname: "/chat", search: "" }), {
    pathname: "/watch/99",
    search: "?resume=1",
    state: { from: "/chat" },
  });
  assert.deepEqual(
    libraryWatchTo("99", { pathname: "/title/movie/1", search: "", state: { from: "/explore" } }),
    { pathname: "/watch/99", search: "?resume=1", state: { from: "/explore" } },
  );
});

test("the player asks only when nobody said resume or start", () => {
  const link = libraryWatchTo("99", { pathname: "/chat", search: "" });
  assert.equal(watchStartIntent(link), "resume");
  const over = libraryWatchTo("99", { pathname: "/chat", search: "" }, { startOver: true });
  assert.equal(over.search, "?start_over=1");
  assert.equal(watchStartIntent(over), "start");
  assert.equal(watchStartIntent({ pathname: "/watch/99", search: "", state: null }), "ask");
  assert.equal(watchStartIntent({ search: "", state: { play: "resume" } }), "resume");
  assert.equal(watchStartIntent({ search: "", state: { from: "/x", autoplayNext: true } }), "resume");
  assert.equal(watchStartIntent({ search: "" }, { popout: true }), "resume");
});

test("skip-zone math splits left / center / right thirds", () => {
  assert.equal(skipZoneFromClientX(10, 300), "left");
  assert.equal(skipZoneFromClientX(150, 300), "center");
  assert.equal(skipZoneFromClientX(290, 300), "right");
  assert.equal(skipZoneFromClientX(99, 300), "left");
  assert.equal(skipZoneFromClientX(101, 300), "center");
  assert.equal(skipZoneFromClientX(199, 300), "center");
  assert.equal(skipZoneFromClientX(201, 300), "right");
  assert.equal(skipZoneFromClientX("x", 0), "center");
  assert.equal(skipDeltaForZone("left"), -WATCH_LONG_SKIP_SECONDS);
  assert.equal(skipDeltaForZone("right"), WATCH_LONG_SKIP_SECONDS);
  assert.equal(skipDeltaForZone("center"), 0);
});

test("resume gate is 2 minutes", () => {
  assert.equal(shouldResumeFromOffset(0), false);
  assert.equal(shouldResumeFromOffset(119_999), false);
  assert.equal(shouldResumeFromOffset(RESUME_THRESHOLD_MS), true);
  assert.equal(shouldResumeFromOffset(10 * 60 * 1000), true);
  assert.equal(shouldResumeFromOffset("nope"), false);
});

test("progress throttle is 10 seconds", () => {
  assert.equal(shouldSendProgress(null, 1000), true);
  assert.equal(shouldSendProgress(1000, 10_999), false);
  assert.equal(shouldSendProgress(1000, 11_000), true);
});

test("formatClockMs is living-room readable", () => {
  assert.equal(formatClockMs(0), "0:00");
  assert.equal(formatClockMs(65_000), "1:05");
  assert.equal(formatClockMs(3_661_000), "1:01:01");
});

test("an engine playlist lets hls.js paint WebVTT while Live stays off", () => {
  const live = theaterHlsConfig();
  assert.equal(live.enableWebVTT, false);
  assert.equal(live.renderTextTracksNatively, false);
  const engine = theaterHlsConfig({ engine: true });
  assert.equal(engine.enableWebVTT, true);
  assert.equal(engine.renderTextTracksNatively, true);
});

test("an engine start position reaches hls.js; without one hls.js keeps its default", () => {
  assert.equal("startPosition" in theaterHlsConfig(), false);
  assert.equal("startPosition" in theaterHlsConfig({ engine: true }), false);
  assert.equal(theaterHlsConfig({ startPositionSec: 0 }).startPosition, 0);
  assert.equal(theaterHlsConfig({ engine: true, startPositionSec: 0 }).startPosition, 0);
  assert.equal(theaterHlsConfig({ engine: true, startPositionSec: 430 }).startPosition, 430);
  assert.equal("startPosition" in theaterHlsConfig({ startPositionSec: Number.NaN }), false);
  assert.equal("startPosition" in theaterHlsConfig({ startPositionSec: -1 }), false);
});

test("playerStartPositionSec pins engine offsets and Plex 0:00 starts, leaving Plex resumes alone", () => {
  assert.equal(playerStartPositionSec({ engine: true, view_offset_ms: 90000 }), 90);
  assert.equal(playerStartPositionSec({ engine: true, view_offset_ms: 0 }), 0);
  // A resume's playlist begins at the keyframe before the resume point, not at 0:00.
  assert.equal(playerStartPositionSec({ engine: true, view_offset_ms: 2_403_500, start_offset_ms: 2_400_000 }), 3.5);
  assert.equal(playerStartPositionSec({ engine: true, view_offset_ms: 2_400_000, start_offset_ms: 2_400_000 }), 0);
  assert.equal(playerStartPositionSec({ engine: true, view_offset_ms: 0, start_offset_ms: 600_000 }), 0);
  assert.equal(playerStartPositionSec({ view_offset_ms: 0 }), 0);
  assert.equal(playerStartPositionSec({}), 0);
  assert.equal(playerStartPositionSec({ view_offset_ms: 754000 }), undefined);
  assert.equal(playerStartPositionSec(null), undefined);
  assert.equal(playerStartPositionSec(undefined), undefined);
});

test("newStreamOffsetMs goes to the target unless the new stream was made for it", () => {
  // Made for the target: play from its keyframe.
  assert.equal(newStreamOffsetMs({ startOffsetMs: 2_400_000, targetMs: 2_403_500 }), 0);
  assert.equal(newStreamOffsetMs({ startOffsetMs: 2_400_000, targetMs: 2_403_500, exact: true }), 2_403_500);
  // Plex starts on a ten-second cut, so a 10-second skip could land where it began.
  assert.equal(newStreamOffsetMs({ startOffsetMs: 38_000, targetMs: 48_000, backend: "plex" }), 48_000);
  assert.equal(newStreamOffsetMs({ startOffsetMs: 38_000, targetMs: 48_000, backend: "file" }), 0);
  // A prepared file holds the whole film.
  assert.equal(newStreamOffsetMs({ startOffsetMs: 0, targetMs: 2_403_500 }), 2_403_500);
  assert.equal(newStreamOffsetMs({ startOffsetMs: 0, targetMs: 4_000 }), 4_000);
  assert.equal(newStreamOffsetMs({ startOffsetMs: 0, targetMs: 0 }), 0);
  assert.equal(newStreamOffsetMs({ startOffsetMs: null, targetMs: undefined }), 0);
});

test("theaterHlsConfig uses credentialed XHR (session cookies on proxy)", () => {
  const cfg = theaterHlsConfig();
  assert.equal(cfg.enableWorker, false);
  assert.equal(cfg.renderTextTracksNatively, false);
  assert.equal(cfg.enableWebVTT, false);
  assert.equal(cfg.enableIMSC1, false);
  assert.equal(typeof cfg.xhrSetup, "function");
  const xhr = { withCredentials: false };
  cfg.xhrSetup(xhr);
  assert.equal(xhr.withCredentials, true);
});

test("clampTime stays inside duration", () => {
  assert.equal(clampTime(-4, 100), 0);
  assert.equal(clampTime(40, 100), 40);
  assert.equal(clampTime(140, 100), 100);
});

test("scrub pct ↔ ms mapping is stable at ends and mid", () => {
  assert.equal(scrubPctFromMs(0, 120_000), 0);
  assert.equal(scrubPctFromMs(60_000, 120_000), SCRUB_MAX / 2);
  assert.equal(scrubPctFromMs(120_000, 120_000), SCRUB_MAX);
  assert.equal(scrubPctFromMs(999, 0), 0);
  assert.equal(msFromScrubPct(0, 120_000), 0);
  assert.equal(msFromScrubPct(SCRUB_MAX / 2, 120_000), 60_000);
  assert.equal(msFromScrubPct(SCRUB_MAX, 120_000), 120_000);
  assert.equal(msFromScrubPct(SCRUB_MAX + 50, 120_000), 120_000);
  assert.equal(msFromScrubPct(-10, 120_000), 0);
  assert.equal(msFromScrubPct(500, 0), 0);
  // Round-trip mid-point
  assert.equal(msFromScrubPct(scrubPctFromMs(45_000, 90_000), 90_000), 45_000);
});

test("canLocalSeekTo requires a buffered range covering the target", () => {
  assert.equal(canLocalSeekTo(null, 10), false);
  assert.equal(canLocalSeekTo({ buffered: { length: 0 } }, 10), false);
  const video = {
    buffered: {
      length: 1,
      start: () => 0,
      end: () => 30,
    },
  };
  assert.equal(canLocalSeekTo(video, 10), true);
  assert.equal(canLocalSeekTo(video, 30), true);
  assert.equal(canLocalSeekTo(video, 31), false);
  assert.equal(canLocalSeekTo(video, Number.NaN), false);
});

test("theaterKeyAction maps J/K/L and Minecraft A/S/D aliases", () => {
  assert.equal(theaterKeyAction(" "), "toggle");
  assert.equal(theaterKeyAction("k"), "toggle");
  assert.equal(theaterKeyAction("K"), "toggle");
  assert.equal(theaterKeyAction("s"), "toggle");
  assert.equal(theaterKeyAction("S"), "toggle");
  assert.equal(theaterKeyAction("j"), "skipBack");
  assert.equal(theaterKeyAction("a"), "skipBack");
  assert.equal(theaterKeyAction("A"), "skipBack");
  assert.equal(theaterKeyAction("ArrowLeft"), "skipBack");
  assert.equal(theaterKeyAction("l"), "skipForward");
  assert.equal(theaterKeyAction("d"), "skipForward");
  assert.equal(theaterKeyAction("D"), "skipForward");
  assert.equal(theaterKeyAction("ArrowRight"), "skipForward");
  assert.equal(theaterKeyAction("m"), "mute");
  assert.equal(theaterKeyAction("c"), "captions");
  assert.equal(theaterKeyAction("f"), "fullscreen");
  assert.equal(theaterKeyAction("Escape"), "escape");
  assert.equal(theaterKeyAction("x"), null);
});

test("library play arrows seek ±10 and space toggles unless typing", () => {
  const calls = [];
  const skipBy = (delta) => calls.push(["skip", delta]);
  const togglePlayback = () => calls.push(["toggle"]);
  function fire(key, target, extra = {}) {
    const event = {
      key,
      target,
      repeat: false,
      ...extra,
      preventDefault() {
        calls.push(["prevent", key]);
      },
    };
    return dispatchLibraryPlayKey(event, { skipBy, togglePlayback });
  }

  assert.equal(fire("ArrowLeft", { tagName: "DIV" }), true);
  assert.equal(fire("ArrowRight", { tagName: "BODY" }), true);
  assert.equal(fire(" ", { tagName: "DIV" }), true);
  assert.deepEqual(calls, [
    ["prevent", "ArrowLeft"],
    ["skip", -WATCH_SKIP_SECONDS],
    ["prevent", "ArrowRight"],
    ["skip", WATCH_SKIP_SECONDS],
    ["prevent", " "],
    ["toggle"],
  ]);

  const blocked = [];
  const typingTargets = [
    { tagName: "INPUT", type: "range" },
    { tagName: "INPUT", type: "text" },
    { tagName: "TEXTAREA" },
    { tagName: "SELECT" },
    { tagName: "DIV", isContentEditable: true },
  ];
  for (const target of typingTargets) {
    assert.equal(isPlayShortcutBlockedTarget(target), true);
    const key = target.tagName === "TEXTAREA" || target.isContentEditable ? " " : "ArrowRight";
    const event = {
      key,
      target,
      preventDefault() {
        blocked.push("prevent");
      },
    };
    assert.equal(
      dispatchLibraryPlayKey(event, {
        skipBy: () => blocked.push("skip"),
        togglePlayback: () => blocked.push("toggle"),
      }),
      false,
    );
  }
  assert.deepEqual(blocked, []);

  const alias = [];
  for (const key of ["a", "A", "d", "D", "s", "S"]) {
    dispatchLibraryPlayKey(
      { key, target: { tagName: "DIV" }, preventDefault() {} },
      {
        skipBy: (delta) => alias.push(["skip", delta]),
        togglePlayback: () => alias.push(["toggle"]),
      },
    );
  }
  assert.deepEqual(alias, [
    ["skip", -WATCH_SKIP_SECONDS],
    ["skip", -WATCH_SKIP_SECONDS],
    ["skip", WATCH_SKIP_SECONDS],
    ["skip", WATCH_SKIP_SECONDS],
    ["toggle"],
    ["toggle"],
  ]);
});

test("hold-to-2x sets rate, restores on release, and cancels the pending tap", async () => {
  const video = { playbackRate: 1 };
  assert.equal(HOLD_PLAYBACK_RATE, 2);
  assert.equal(applyHoldPlaybackRate(video), 2);
  assert.equal(video.playbackRate, 2);
  assert.equal(shouldShowHoldRateChip(video.playbackRate), true);
  assert.equal(restoreHoldPlaybackRate(video), 1);
  assert.equal(video.playbackRate, 1);
  assert.equal(shouldShowHoldRateChip(1), false);
  assert.equal(shouldShowHoldRateChip(2), true);

  assert.equal(holdToRateShouldCancelTap({ downAtMs: 0, upAtMs: 120, delayMs: 300 }), false);
  assert.equal(holdToRateShouldCancelTap({ downAtMs: 0, upAtMs: 300, delayMs: 300 }), true);
  assert.equal(holdToRateShouldCancelTap({ downAtMs: 0, upAtMs: 800, delayMs: 300 }), true);

  const singles = [];
  const doubles = [];
  const handle = createStageGesture({
    onSingle: () => singles.push(1),
    onDouble: () => doubles.push(1),
    delay: 40,
  });
  handle({});
  handle.cancel();
  await new Promise((resolve) => setTimeout(resolve, 60));
  assert.equal(singles.length, 0);
  assert.equal(doubles.length, 0);
});

test("hold pointerdown suppresses iOS text selection outside chrome", () => {
  const calls = [];
  const selection = {
    removeAllRanges() {
      calls.push("clear");
    },
  };
  const stageEvent = {
    target: { closest: () => null },
    preventDefault() {
      calls.push("prevent");
    },
  };
  assert.equal(suppressHoldTextSelection(stageEvent, { getSelection: () => selection }), true);
  assert.deepEqual(calls, ["prevent", "clear"]);
  assert.equal(
    clearTheaterTextSelection(() => selection),
    true,
  );

  calls.length = 0;
  const chromeEvent = {
    target: {
      closest(selector) {
        return String(selector).includes("input") ? {} : null;
      },
    },
    preventDefault() {
      calls.push("prevent");
    },
  };
  assert.equal(suppressHoldTextSelection(chromeEvent, { getSelection: () => selection }), false);
  assert.deepEqual(calls, []);
  assert.equal(suppressHoldTextSelection(null), false);
});

test("library buffering chip waits for holdMs then hides when playing with a frame", () => {
  assert.equal(
    libraryBufferingHealth({ playbackStatus: "playing", waiting: true, waitingMs: 200 }),
    "ok",
  );
  assert.equal(
    libraryBufferingHealth({ playbackStatus: "playing", waiting: true, waitingMs: 1200 }),
    "buffering",
  );
  assert.equal(
    libraryBufferingHealth({ playbackStatus: "playing", waiting: true, waitingMs: 4000 }),
    "stalled",
  );
  assert.equal(
    libraryBufferingHealth({ playbackStatus: "paused", waiting: true, waitingMs: 5000 }),
    "ok",
  );
  assert.equal(libraryBufferingCopy("buffering"), "Buffering");
  assert.equal(libraryBufferingCopy("stalled"), "Still waiting for this title…");
  assert.equal(
    shouldShowLibraryBufferingChip({
      displayedHealth: "buffering",
      waiting: true,
      readyState: 0,
      videoWidth: 0,
    }),
    true,
  );
  assert.equal(
    shouldShowLibraryBufferingChip({
      displayedHealth: "buffering",
      waiting: false,
      readyState: 4,
      videoWidth: 1920,
    }),
    false,
  );
  assert.equal(
    shouldShowLibraryBufferingChip({
      displayedHealth: "buffering",
      hasError: true,
      waiting: true,
    }),
    false,
  );
  assert.equal(
    shouldShowLibraryBufferingChip({
      displayedHealth: "buffering",
      seekFailed: true,
      waiting: true,
    }),
    false,
  );
  const shown = stepLibraryBufferingUi(
    { displayed: "ok", stickyUntil: null },
    { rawHealth: "buffering", nowMs: 1000 },
  );
  assert.equal(shown.displayed, "buffering");
});

test("Live and Weather mount TheaterPlayer; LibraryPlayer keeps session overlays", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const live = readFileSync(join(root, "../components/live/LivePlayer.tsx"), "utf8");
  const weather = readFileSync(join(root, "../components/live/WeatherChannelPlayer.tsx"), "utf8");
  const library = readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8");
  const theater = readFileSync(join(root, "../components/theater/TheaterPlayer.tsx"), "utf8");
  assert.match(live, /import TheaterPlayer from "\.\.\/theater\/TheaterPlayer"/);
  assert.match(live, /<TheaterPlayer/);
  assert.match(live, /tuneLiveChannel/);
  assert.match(live, /flexPlaybackPlan/);
  assert.match(live, /livePadHandoff/);
  assert.match(live, /liveFlexHoldMs/);
  assert.match(live, /padHandoff\.allowBumper/);
  assert.match(live, /padHandoff\.showSlate/);
  assert.match(live, /tryPlayLiveVideo/);
  assert.match(live, /liveHlsErrorPolicy/);
  assert.match(live, /liveSubtitleLookupSec/);
  assert.match(live, /downloadLiveChannelSubtitles/);
  assert.match(live, /offset_ms/);
  assert.match(live, /useSubtitleCues\(activePlexTrack\?\.proxyUrl/);
  assert.doesNotMatch(live, /liveProgramClockSec/);
  assert.doesNotMatch(live, /plex:\/\//);
  assert.doesNotMatch(live, /setError\(plexSubs/);
  assert.doesNotMatch(live, /new Hls\(/);
  assert.doesNotMatch(live, /holdToDoubleSpeed/);
  assert.match(weather, /import TheaterPlayer from "\.\.\/theater\/TheaterPlayer"/);
  assert.match(weather, /<TheaterPlayer/);
  assert.match(library, /<TheaterPlayer/);
  assert.match(library, /library-resume-gate/);
  assert.match(library, /rememberPlayedProgress/);
  assert.match(library, /LibraryPlayerOsd/);
  assert.match(theater, /onHlsError/);
  assert.match(theater, /playMedia/);
  assert.match(theater, /mediaMode = "hls"/);
  assert.match(theater, /attachKey = 0/);
  assert.match(theater, /skipProgressive/);
  assert.match(theater, /BUMPER_FIRST_FRAME_STALL_MS/);
});

test("library Play wires hold-to-2x and buffering; Live TV does not", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const library = readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8");
  const theater = readFileSync(join(root, "../components/theater/TheaterPlayer.tsx"), "utf8");
  const live = readFileSync(join(root, "../components/live/LivePlayer.tsx"), "utf8");
  const css = readFileSync(join(root, "../styles/13-watch.css"), "utf8");
  assert.match(library, /holdToDoubleSpeed/);
  assert.match(library, /bufferingEnabled=\{!error/);
  assert.match(theater, /holdToDoubleSpeed = false/);
  assert.match(theater, /applyHoldPlaybackRate/);
  assert.match(theater, /suppressHoldTextSelection/);
  assert.match(theater, /clearTheaterTextSelection/);
  assert.match(theater, /BufferingIndicator/);
  assert.doesNotMatch(live, /holdToDoubleSpeed/);
  assert.doesNotMatch(live, /playbackRate\s*=\s*2/);
  assert.doesNotMatch(live, /HOLD_PLAYBACK_RATE/);
  for (const selector of [
    ".theater-player.live-player",
    ".theater-player-video.live-player-video",
    ".theater-osd.live-osd",
    ".theater-rate-chip",
  ]) {
    const idx = css.indexOf(selector);
    assert.ok(idx >= 0, selector);
    const brace = css.indexOf("{", idx);
    const end = css.indexOf("}", brace);
    const rule = css.slice(brace, end);
    assert.match(rule, /user-select:\s*none/);
    assert.match(rule, /-webkit-user-select:\s*none/);
    assert.match(rule, /-webkit-touch-callout:\s*none/);
  }
});

test("stage gesture ignores the click that completes a double-tap", async () => {
  const singles = [];
  const doubles = [];
  const handle = createStageGesture({
    onSingle: () => singles.push(1),
    onDouble: () => doubles.push(1),
    delay: 40,
  });
  handle({});
  handle({});
  await new Promise((resolve) => setTimeout(resolve, 60));
  assert.equal(singles.length, 0);
  assert.equal(doubles.length, 1);

  handle({});
  await new Promise((resolve) => setTimeout(resolve, 60));
  assert.equal(singles.length, 1);
});

test("native pause during remount/load/recover is not a published pause", () => {
  assert.equal(shouldPublishTheaterPauseStatus({ ignoreMediaPause: true }), false);
  assert.equal(shouldPublishTheaterPauseStatus({ ignoreMediaPause: false }), true);
  assert.equal(shouldPublishTheaterPauseStatus({}), true);
  const theater = readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), "../components/theater/TheaterPlayer.tsx"),
    "utf8",
  );
  const parsed = theater.slice(
    theater.indexOf("Hls.Events.MANIFEST_PARSED"),
    theater.indexOf("Hls.Events.SUBTITLE_TRACKS_UPDATED"),
  );
  assert.doesNotMatch(parsed, /onStatus.*\("ready"\)/);
  assert.match(parsed, /startAutoplay/);
  assert.match(theater, /ignoreMediaPauseRef/);
  assert.match(theater, /shouldPublishTheaterPauseStatus/);
  const live = readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), "../components/live/LivePlayer.tsx"),
    "utf8",
  );
  assert.match(live, /liveUiStatusFromTheater/);
  assert.match(live, /liveShowsTapHint/);
  assert.match(live, /commitLiveUserPlaybackStatus\(statusRef, next\)/);
  assert.doesNotMatch(live, /statusRef\.current !== "paused"/);
});

test("Live remount rebases captions on remountLiveRef and recover, not only attachKey", () => {
  const live = readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), "../components/live/LivePlayer.tsx"),
    "utf8",
  );
  assert.match(live, /liveCaptionElapsedSecAfterRemount/);
  assert.match(live, /rebaseLiveCaptionsForRemount\(\{ snapshot: true \}\)/);
  assert.match(live, /rebaseLiveCaptionsForRemount\(\{ snapshot: false \}\)/);
  const attachApi = live.slice(
    live.indexOf("const handleAttachApi"),
    live.indexOf("}, [channelId, preroll, scheduleEpoch]"),
  );
  assert.match(attachApi, /rebaseLiveCaptionsForRemount\(\{ snapshot: true \}\)/);
  assert.match(attachApi, /api\.remount\(\)/);
  const recover = live.slice(
    live.indexOf('if (policy.action === "remount")'),
    live.indexOf('if (policy.action === "fatal")'),
  );
  assert.match(recover, /rebaseLiveCaptionsForRemount\(\{ snapshot: true \}\)/);
  assert.match(recover, /recoverMediaError/);
});

test("pause-on-hide is opt-in only; default keeps playing", () => {
  assert.equal(
    shouldPauseOnVisibilityHide({ pauseWhenBackgrounded: false, visibilityState: "hidden" }),
    false,
  );
  assert.equal(
    shouldPauseOnVisibilityHide({ pauseWhenBackgrounded: true, visibilityState: "hidden" }),
    true,
  );
  assert.equal(
    shouldPauseOnVisibilityHide({ pauseWhenBackgrounded: true, visibilityState: "visible" }),
    false,
  );
});

test("visibility hide remembers wasPlaying; visible resumes only when remembered", () => {
  assert.equal(notePlayingBeforeHide({ playing: true, visibilityState: "hidden" }), true);
  assert.equal(notePlayingBeforeHide({ playing: false, visibilityState: "hidden" }), false);
  assert.equal(notePlayingBeforeHide({ playing: true, visibilityState: "visible" }), null);
  assert.equal(shouldAutoResumePlayback({ wasPlaying: true, visibilityState: "visible" }), true);
  assert.equal(shouldAutoResumePlayback({ wasPlaying: true, visibilityState: "hidden" }), false);
  assert.equal(shouldAutoResumePlayback({ wasPlaying: false, visibilityState: "visible" }), false);
});

test("pagehide keeps session on bfcache; pageshow resumes when was playing", () => {
  assert.equal(shouldStopSessionOnPageHide({ persisted: true }), false);
  assert.equal(shouldStopSessionOnPageHide({ persisted: false }), true);
  assert.equal(shouldResumeOnPageShow({ persisted: true, wasPlaying: true }), true);
  assert.equal(shouldResumeOnPageShow({ persisted: true, wasPlaying: false }), false);
  assert.equal(shouldResumeOnPageShow({ persisted: false, wasPlaying: true }), false);
});

test("canResumeAttachedStream requires stream URL and media src", () => {
  assert.equal(canResumeAttachedStream({ video: { currentSrc: "x" }, streamUrl: "" }), false);
  assert.equal(canResumeAttachedStream({ video: null, streamUrl: "/api/stream" }), false);
  assert.equal(
    canResumeAttachedStream({ video: { currentSrc: "", src: "" }, streamUrl: "/api/stream" }),
    false,
  );
  assert.equal(
    canResumeAttachedStream({ video: { currentSrc: "blob:1" }, streamUrl: "/api/stream" }),
    true,
  );
  assert.equal(
    canResumeAttachedStream({ video: { currentSrc: "", src: "blob:2" }, streamUrl: "/api/stream" }),
    true,
  );
});

test("toggleTheaterFullscreen uses immersive CSS when requestFullscreen is missing", () => {
  const root = {
    classList: {
      _set: new Set(),
      contains(name) {
        return this._set.has(name);
      },
      add(name) {
        this._set.add(name);
      },
      remove(name) {
        this._set.delete(name);
      },
    },
  };
  assert.equal(isDocumentFullscreen(), false);
  assert.equal(toggleTheaterFullscreen(root), "immersive");
  assert.equal(root.classList.contains("theater-player--immersive"), true);
  assert.equal(toggleTheaterFullscreen(root), "exit");
  assert.equal(root.classList.contains("theater-player--immersive"), false);
  assert.equal(toggleTheaterFullscreen(null), "noop");
});

test("iPhone Safari Fullscreen tap calls video.webkitEnterFullscreen", () => {
  const entered = [];
  const video = {
    webkitSupportsFullscreen: true,
    webkitDisplayingFullscreen: false,
    webkitEnterFullscreen() {
      entered.push("enter");
    },
    webkitExitFullscreen() {
      entered.push("exit");
    },
  };
  const root = {
    requestFullscreen() {
      entered.push("div");
      return Promise.resolve();
    },
    classList: {
      _set: new Set(),
      contains(name) {
        return this._set.has(name);
      },
      add(name) {
        this._set.add(name);
      },
      remove(name) {
        this._set.delete(name);
      },
    },
  };
  const ua =
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1";
  assert.equal(isIosSafariUserAgent(ua), true);
  assert.equal(shouldUseWebkitVideoFullscreen(video, { userAgent: ua }), true);
  assert.equal(toggleTheaterFullscreen(root, { video, userAgent: ua }), "webkit");
  assert.deepEqual(entered, ["enter"]);
  assert.equal(root.classList.contains("theater-player--immersive"), false);
  video.webkitDisplayingFullscreen = true;
  assert.equal(toggleTheaterFullscreen(root, { video, userAgent: ua }), "exit");
  assert.deepEqual(entered, ["enter", "exit"]);
});

test("desktop Fullscreen still uses the theater root, not webkit video", () => {
  const entered = [];
  const video = {
    webkitSupportsFullscreen: true,
    webkitEnterFullscreen() {
      entered.push("webkit");
    },
  };
  const root = {
    requestFullscreen() {
      entered.push("div");
      return Promise.resolve();
    },
    classList: {
      _set: new Set(),
      contains(name) {
        return this._set.has(name);
      },
      add(name) {
        this._set.add(name);
      },
      remove(name) {
        this._set.delete(name);
      },
    },
  };
  const ua =
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";
  assert.equal(isIosSafariUserAgent(ua, { maxTouchPoints: 0 }), false);
  assert.equal(shouldUseWebkitVideoFullscreen(video, { userAgent: ua, maxTouchPoints: 0 }), false);
  const previousDocument = globalThis.document;
  globalThis.document = {
    fullscreenElement: null,
    webkitFullscreenElement: null,
  };
  try {
    const mode = toggleTheaterFullscreen(root, { video, userAgent: ua, maxTouchPoints: 0 });
    assert.notEqual(mode, "webkit");
    assert.ok(!entered.includes("webkit"));
    assert.equal(mode, "enter");
    assert.deepEqual(entered, ["div"]);
  } finally {
    globalThis.document = previousDocument;
  }
});

test("More black-frame toggle switches stage chrome class and background", () => {
  const art = playStageChrome(false);
  assert.equal(art.className, "");
  assert.equal(art.dataPlayFrame, "art");
  assert.equal(art.hidePoster, false);
  const black = playStageChrome(true);
  assert.equal(black.className, "theater-player--black-frame");
  assert.equal(black.dataPlayFrame, "black");
  assert.equal(black.hidePoster, true);
  const css = readFileSync(
    join(dirname(fileURLToPath(import.meta.url)), "../styles/13-watch.css"),
    "utf8",
  );
  assert.match(css, /\.theater-player\.theater-player--black-frame\s*\{[^}]*background:\s*#000/s);
  assert.match(
    css,
    /\.theater-player\.theater-player--black-frame \.theater-stage-poster\s*\{[^}]*display:\s*none/s,
  );
});

test("Play wires iOS fullscreen, black frame, and title-clock captions", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const player = [
    readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8"),
    readFileSync(join(root, "../components/theater/LibraryPlayerOsd.tsx"), "utf8"),
  ].join("\n");
  const stage = readFileSync(join(root, "../components/theater/TheaterPlayer.tsx"), "utf8");
  const picker = readFileSync(join(root, "../components/theater/SubtitlePicker.tsx"), "utf8");
  const cues = readFileSync(join(root, "./subtitleCues.ts"), "utf8");
  const css = readFileSync(join(root, "../styles/13-watch.css"), "utf8");
  const liveCss = readFileSync(join(root, "../styles/12-live.css"), "utf8");
  assert.match(player, /toggleTheaterFullscreen\(root,\s*\{\s*video:/);
  assert.match(player, /downloadLibraryItemSubtitles/);
  assert.match(player, /setLibraryPlaybackSubtitles/);
  assert.match(player, /resolvePlaySubtitleTracks/);
  assert.match(player, /restartPlaybackCaptions/);
  assert.match(player, /burnInTracks/);
  assert.match(picker, /burnInTracks/);
  assert.match(picker, /SUBTITLE_BURN_IN_NOTE/);
  assert.match(cues, /Plex captions restart playback/);
  assert.match(cues, /Timing is overlay-only/);
  assert.match(player, /blackFrame=\{blackFrame\}/);
  assert.match(player, /library-black-frame/);
  assert.match(player, /playheadMsFromMedia/);
  assert.match(stage, /toggleTheaterFullscreen\(rootRef\.current,\s*\{\s*video:/);
  assert.match(stage, /playStageChrome\(blackFrame\)/);
  assert.match(css, /\.theater-player\.theater-player--black-frame/);
  assert.match(css, /background:\s*#000/);
  assert.match(
    css,
    /\.theater-osd-skip,\s*\n\.theater-osd-secondary\s*\{[^}]*user-select:\s*none/s,
  );
  assert.doesNotMatch(picker, /can’t draw|can't draw/);
  assert.match(picker, /stepSubtitleDelay/);
  assert.match(picker, /sync-earlier/);
  assert.match(liveCss, /\.live-cc-option\s*\{[^}]*min-height:\s*var\(--tap-min\)/s);
  assert.match(liveCss, /\.live-cc-option\s*\{[^}]*user-select:\s*none/s);
});

test("Next Episode control opens the in-app watch route", () => {
  const calls = [];
  const messages = [];
  const decision = runNextEpisodeEndCard(
    { rating_key: "ep-2", play_rating_key: "ep-2-play" },
    "ep-1",
    {
      navigate: (path) => calls.push(path),
      onMessage: (message) => messages.push(message),
    },
  );
  assert.equal(decision.action, "play");
  assert.equal(decision.path, "/watch/ep-2-play");
  assert.deepEqual(calls, ["/watch/ep-2-play"]);
  assert.deepEqual(messages, []);
});

test("missing next episode surfaces a message instead of navigating", () => {
  const calls = [];
  const messages = [];
  for (const next of [null, undefined, {}, { rating_key: "  " }, { rating_key: "" }]) {
    const decision = runNextEpisodeEndCard(next, "ep-1", {
      navigate: (path) => calls.push(path),
      onMessage: (message) => messages.push(message),
    });
    assert.equal(decision.action, "message");
    assert.equal(decision.message, NEXT_EPISODE_MISSING_MESSAGE);
  }
  assert.deepEqual(calls, []);
  assert.ok(messages.length >= 1);
  assert.ok(messages.every((message) => message === NEXT_EPISODE_MISSING_MESSAGE));
});

test("Next Episode on the current watch route surfaces a message instead of a no-op", () => {
  const calls = [];
  const messages = [];
  const decision = nextEpisodeEndCardAction({ rating_key: "ep-9" }, "ep-9");
  assert.equal(decision.action, "message");
  assert.equal(decision.message, NEXT_EPISODE_UNAVAILABLE_MESSAGE);
  const ran = runNextEpisodeEndCard({ rating_key: "abc/1" }, "abc/1", {
    navigate: (path) => calls.push(path),
    onMessage: (message) => messages.push(message),
  });
  assert.equal(ran.action, "message");
  assert.deepEqual(calls, []);
  assert.deepEqual(messages, [NEXT_EPISODE_UNAVAILABLE_MESSAGE]);
});

test("Back to Explore opens /explore even when Next Episode cannot start", () => {
  const calls = [];
  const messages = [];
  const next = runNextEpisodeEndCard(null, "ep-1", {
    navigate: (path) => calls.push(path),
    onMessage: (message) => messages.push(message),
  });
  assert.equal(next.action, "message");
  assert.equal(messages[0], NEXT_EPISODE_MISSING_MESSAGE);
  const back = runEndCardBackToExplore({
    navigate: (path) => calls.push(path),
  });
  assert.equal(back.action, "explore");
  assert.equal(back.path, EXPLORE_PATH);
  assert.deepEqual(calls, ["/explore"]);
  const sameRoute = runNextEpisodeEndCard({ rating_key: "ep-9" }, "ep-9", {
    navigate: (path) => calls.push(`next:${path}`),
    onMessage: () => {},
  });
  assert.equal(sameRoute.action, "message");
  runEndCardBackToExplore({ navigate: (path) => calls.push(path) });
  assert.deepEqual(calls, ["/explore", "/explore"]);
});

test("a scrubber burst commits one seek, not one per input", async () => {
  const seeks = [];
  const scrub = createScrubCommit({
    onCommit: (pct) => seeks.push(pct),
    quietMs: 40,
    lostEndMs: 200,
  });
  scrub.begin();
  for (let i = 1; i <= 40; i += 1) scrub.input(i * 10);
  assert.equal(seeks.length, 0, "drag must not seek until release");
  scrub.end();
  assert.deepEqual(seeks, [400]);

  const burst = [];
  const loose = createScrubCommit({
    onCommit: (pct) => burst.push(pct),
    quietMs: 30,
    lostEndMs: 200,
  });
  for (let i = 0; i < 25; i += 1) loose.input(500 + i);
  assert.equal(burst.length, 0);
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.deepEqual(burst, [524]);
  loose.cancel();
});

test("slider drag previews the time and commits one seek on release", () => {
  const durationMs = 27 * 60 * 1000 + 52 * 1000;
  const commits = [];
  const previews = [];
  const scrub = createScrubCommit({
    onCommit: (pct) => commits.push(msFromScrubPct(pct, durationMs)),
    quietMs: 50,
    lostEndMs: 500,
  });
  scrub.begin();
  for (const pct of [120, 280, 360]) {
    scrub.input(pct);
    previews.push(msFromScrubPct(pct, durationMs));
  }
  assert.equal(commits.length, 0);
  assert.ok(previews[2] > previews[0]);
  assert.equal(previews[2], msFromScrubPct(360, durationMs));
  scrub.end();
  assert.deepEqual(commits, [previews[2]]);
  assert.ok(SEEK_RESTART_DEBOUNCE_MS >= 0);
  assert.ok(SEEK_PICTURE_TIMEOUT_MS >= 1000);
});

test("seek reload changes the playlist src once per committed epoch", () => {
  const base = "/api/library/playback/sess/index.m3u8";
  assert.equal(playbackSrcForSeek(base, 0), base);
  assert.equal(playbackSrcForSeek(base, 1), `${base}?seek=1`);
  assert.equal(playbackSrcForSeek(`${base}?x=1`, 2), `${base}?x=1&seek=2`);
  assert.equal(playbackSrcForSeek("", 3), "");
});

test("held seek does not present the video until a frame can paint", () => {
  assert.equal(
    shouldRevealPlaybackPicture({ holdingSeek: false, readyState: 0, videoWidth: 0 }),
    true,
  );
  assert.equal(
    shouldRevealPlaybackPicture({ holdingSeek: true, readyState: 0, videoWidth: 0 }),
    false,
  );
  assert.equal(
    shouldRevealPlaybackPicture({ holdingSeek: true, readyState: 1, videoWidth: 1280 }),
    false,
  );
  assert.equal(
    shouldRevealPlaybackPicture({ holdingSeek: true, readyState: 2, videoWidth: 0 }),
    false,
  );
  assert.equal(
    shouldRevealPlaybackPicture({ holdingSeek: true, readyState: 2, videoWidth: 16 }),
    true,
  );
  assert.equal(
    shouldRevealPlaybackPicture({ holdingSeek: true, readyState: 4, videoWidth: 1920 }),
    true,
  );
  assert.equal(capturePlaybackHoldFrame(null), "");
  assert.equal(capturePlaybackHoldFrame({ videoWidth: 0, videoHeight: 0 }), "");
});

test("seek playhead follows a 0-based transcoder timeline and copyts", () => {
  const committed = 10 * 60 * 1000 + 11 * 1000;
  assert.equal(
    seekTimelineOriginMs({ currentTimeSec: 0.4, committedOffsetMs: committed }),
    committed,
  );
  assert.equal(seekTimelineOriginMs({ currentTimeSec: 611, committedOffsetMs: committed }), 0);
  const origin = seekTimelineOriginMs({ currentTimeSec: 0.2, committedOffsetMs: committed });
  assert.equal(playheadMsFromMedia({ currentTimeSec: 4, originMs: origin }), committed + 4000);
  assert.equal(playheadMsFromMedia({ currentTimeSec: 611.5, originMs: 0 }), 611500);
});

test("Play seek holds the picture instead of the static tuning overlay", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const player = readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8");
  const stage = readFileSync(join(root, "../components/theater/TheaterPlayer.tsx"), "utf8");
  const css = readFileSync(join(root, "../styles/13-watch.css"), "utf8");
  assert.match(player, /playbackSrcForSeek\(session\.stream_url, seekEpoch\)/);
  assert.match(player, /pictureHold=\{pictureHold\}/);
  assert.match(player, /onPictureReady=\{handlePictureReady\}/);
  assert.doesNotMatch(player, /tuning=\{seeking\}/);
  assert.doesNotMatch(player, /\.setPointerCapture/);
  assert.match(stage, /shouldRevealPlaybackPicture/);
  assert.match(stage, /data-picture-hold=\{pictureHold \? "true" : "false"\}/);
  assert.match(
    css,
    /\.theater-player-video\[data-picture-hold="true"\]\s*\{\s*visibility:\s*hidden;/,
  );
});

test("bottom third open keeps the normal idle and a second tap hides", () => {
  assert.equal(pictureTapIntent(600, 900), "osd");
  const shown = bottomThirdTapResult({ visibleAtPointerDown: false });
  assert.equal(shown.effect, "show");
  assert.equal(shown.hideAfterMs, OSD_IDLE_MS);
  assert.ok(shown.hideAfterMs > 1000);

  let visible = false;
  let hideAt = null;
  function tap(at, visibleAtPointerDown) {
    const result = bottomThirdTapResult({ visibleAtPointerDown });
    if (result.effect === "show") {
      visible = true;
      hideAt = at + result.hideAfterMs;
      return;
    }
    visible = false;
    hideAt = null;
  }
  function at(t) {
    if (visible && hideAt != null && t >= hideAt) visible = false;
    return visible;
  }

  tap(0, false);
  assert.equal(at(OSD_IDLE_MS - 1), true);
  assert.equal(at(OSD_IDLE_MS), false);

  tap(OSD_IDLE_MS + 10, false);
  tap(OSD_IDLE_MS + 10, true);
  assert.equal(at(OSD_IDLE_MS + 10), false);
});

test("paused center Play outlives the bar by one idle timeout", () => {
  const hold = centerPlayHoldAfterOsdHide({ paused: true });
  assert.equal(hold.visible, true);
  assert.equal(hold.hideAfterMs, OSD_IDLE_MS);
  assert.equal(centerPlayHoldAfterOsdHide({ paused: false }).visible, false);

  let osd = true;
  let center = true;
  let centerHideAt = null;
  function tick(t) {
    if (osd && t >= OSD_IDLE_MS) {
      osd = false;
      const next = centerPlayHoldAfterOsdHide({ paused: true });
      center = next.visible;
      centerHideAt = t + next.hideAfterMs;
    }
    if (!osd && centerHideAt != null && t >= centerHideAt) center = false;
    return { osd, center };
  }

  assert.deepEqual(tick(OSD_IDLE_MS - 1), { osd: true, center: true });
  assert.deepEqual(tick(OSD_IDLE_MS), { osd: false, center: true });
  assert.deepEqual(tick(OSD_IDLE_MS + hold.hideAfterMs - 1), { osd: false, center: true });
  assert.deepEqual(tick(OSD_IDLE_MS + hold.hideAfterMs), { osd: false, center: false });
});

test("bottom third toggles the overlay and does not pause", () => {
  assert.equal(pictureTapIntent(0, 900), "toggle");
  assert.equal(pictureTapIntent(599, 900), "toggle");
  assert.equal(pictureTapIntent(600, 900), "osd");
  assert.equal(pictureTapIntent(899, 900), "osd");

  const calls = [];
  const bottom = dispatchPictureTap({
    offsetY: 800,
    height: 900,
    togglePlayback: () => calls.push("pause"),
    toggleOsd: () => calls.push("osd"),
  });
  assert.equal(bottom, "osd");
  assert.deepEqual(calls, ["osd"]);

  calls.length = 0;
  const upper = dispatchPictureTap({
    offsetY: 200,
    height: 900,
    togglePlayback: () => calls.push("pause"),
    toggleOsd: () => calls.push("osd"),
  });
  assert.equal(upper, "playback");
  assert.deepEqual(calls, ["pause"]);
});

test("libraryWatchTo carries a pick id only when given", () => {
  assert.deepEqual(libraryWatchTo("99", { pathname: "/chat", search: "" }, { rec: "chat:m1" }), {
    pathname: "/watch/99",
    // In the address, because a <Link> drops the state.
    search: "?resume=1&rec=chat%3Am1",
    state: { from: "/chat" },
  });
  assert.equal(libraryWatchTo("99", { pathname: "/chat", search: "" }, {}).search, "?resume=1");
  assert.equal(watchRec({ search: "?resume=1&rec=chat%3Am1" }), "chat:m1");
  assert.equal(watchRec({ search: "", state: { rec: "chat:m1" } }), "chat:m1");
  assert.equal(watchRec({ search: "?resume=1" }), "");
});

test("Start over reuses an open engine session; Plex and bare engine stop on the right route", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const library = readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8");
  const beginStart = library.indexOf("const begin = useCallback(");
  assert.ok(beginStart >= 0, "begin callback");
  const beginBody = library.slice(beginStart, library.indexOf("[key],", beginStart));

  // Engine session with stream_url: Start over reuses the open remux (no new open, no stop).
  const reuseMatch = beginBody.match(
    /if \(startOver && open\?\.engine && open\.session_id && open\.stream_url\) \{([\s\S]*?)\n {6}\}/,
  );
  assert.ok(reuseMatch, "engine Start over reuse block");
  const reuseBlock = reuseMatch[1];
  assert.doesNotMatch(reuseBlock, /openEnginePlayback/);
  assert.doesNotMatch(reuseBlock, /stopEnginePlayback|stopLibraryPlayback/);
  assert.match(reuseBlock, /view_offset_ms:\s*0/);
  assert.match(reuseBlock, /progressEnginePlayback\(open\.session_id,\s*\{[\s\S]*?time_ms:\s*0/);
  assert.match(reuseBlock, /setResumeOpen\(false\)/);
  assert.match(reuseBlock, /setStatus\("ready"\);\s*return;/);

  // Remaining Start over stop routes by engine vs Plex before opening a new session.
  assert.match(
    beginBody,
    /if \(sessionRef\.current\?\.session_id && startOver\) \{\s*const previous = sessionRef\.current;\s*try \{\s*if \(previous\.engine\) \{\s*await stopEnginePlayback\(previous\.session_id\);\s*\} else \{\s*await stopLibraryPlayback\(previous\.session_id, \{ time_ms: 0 \}\);/,
  );
  assert.match(beginBody, /startLibraryPlayback\(key,\s*\{[\s\S]*?startOver/);
  assert.match(beginBody, /openEnginePlayback\(key,\s*\{[\s\S]*?startOver/);
});

test("Start over on an engine remux starts at 0:00, not the EVENT playlist's live edge", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const library = readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8");
  const theater = readFileSync(join(root, "../components/theater/TheaterPlayer.tsx"), "utf8");

  // Engine offsets and Plex 0:00 starts pin the stream's start via playerStartPositionSec.
  assert.match(library, /startPositionSec=\{playerStartPositionSec\(session\)\}/);
  // hls.js gets it on the first attach; a recovery remount keeps the playhead.
  assert.match(
    theater,
    /hlsAttached && video\.currentTime > 0 \? video\.currentTime : startPositionRef\.current/,
  );
  assert.match(theater, /theaterHlsConfig\(\{ engine: playlistSubtitles, startPositionSec \}\)/);
  // Native HLS (Safari) seeks to it on loadedmetadata and once on first playing if still past start.
  assert.match(
    theater,
    /Native HLS \(Safari\) has no startPosition[\s\S]*?video\.currentTime = start;/,
  );
  assert.match(
    theater,
    /onNativeFirstPlaying[\s\S]*?removeEventListener\("playing", onNativeFirstPlaying\)[\s\S]*?video\.currentTime - start > 1\.5[\s\S]*?video\.currentTime = start;/,
  );
});

test("an engine first-frame fallback to Plex keeps Start over (no jump to the old resume point)", () => {
  const root = dirname(fileURLToPath(import.meta.url));
  const library = readFileSync(join(root, "../components/theater/LibraryPlayer.tsx"), "utf8");
  const start = library.indexOf("const runEngineFirstFrameFallback = useCallback(");
  assert.ok(start >= 0, "fallback callback");
  const body = library.slice(
    start,
    library.indexOf("[applyEngineFallback, key, noteTryFrame]", start),
  );
  assert.match(
    body,
    /startLibraryPlayback\(key, \{\s*startOver: !\(Number\(current\.view_offset_ms\) > 0\),/,
  );
  assert.doesNotMatch(body, /startOver: false/);
});

test("stableDurationMs keeps the title's runtime while an EVENT playlist grows", () => {
  const runtime = 5_400_000;
  assert.equal(stableDurationMs({ knownMs: runtime, mediaDurationSec: 780 }), runtime);
  assert.equal(stableDurationMs({ knownMs: runtime, mediaDurationSec: 1200 }), runtime);
});

test("stableDurationMs falls back to media duration, never shrinking, with the seek origin", () => {
  assert.equal(stableDurationMs({ mediaDurationSec: 600 }), 600_000);
  assert.equal(stableDurationMs({ mediaDurationSec: 300, currentMs: 600_000 }), 600_000);
  assert.equal(stableDurationMs({ mediaDurationSec: 600, originMs: 1_200_000 }), 1_800_000);
  assert.equal(stableDurationMs({ mediaDurationSec: Infinity, currentMs: 42 }), 42);
});

test("engineSeekNeedsRestart restarts beyond encoded EVENT edge or before origin, never inside window or direct play", () => {
  // 2h movie, ffmpeg has remuxed the first 5 minutes (300s) from origin 0.
  assert.equal(
    engineSeekNeedsRestart({
      targetSec: 120,
      originSec: 0,
      mediaDurationSec: 300,
      titleDurationSec: 7200,
      plan: "remux",
    }),
    false,
  );
  // Scrubbing to 1:15:00 (4500s) is past the remuxed 300s edge -> must restart at -ss 4500.
  assert.equal(
    engineSeekNeedsRestart({
      targetSec: 4500,
      originSec: 0,
      mediaDurationSec: 300,
      titleDurationSec: 7200,
      plan: "remux",
    }),
    true,
  );
  // After restarting at 4500s with 120s encoded so far:
  // - seeking within [4500, 4618] is local
  assert.equal(
    engineSeekNeedsRestart({
      targetSec: 4560,
      originSec: 4500,
      mediaDurationSec: 120,
      titleDurationSec: 7200,
      plan: "remux",
    }),
    false,
  );
  // - seeking backward to 600s (< origin 4500s) restarts
  assert.equal(
    engineSeekNeedsRestart({
      targetSec: 600,
      originSec: 4500,
      mediaDurationSec: 120,
      titleDurationSec: 7200,
      plan: "remux",
    }),
    true,
  );
  // - direct MP4 play never restarts
  assert.equal(
    engineSeekNeedsRestart({
      targetSec: 4500,
      originSec: 0,
      mediaDurationSec: 300,
      titleDurationSec: 7200,
      plan: "direct",
    }),
    false,
  );
  // - fully encoded VOD playlist (mediaDuration ~= titleDuration) never restarts forward
  assert.equal(
    engineSeekNeedsRestart({
      targetSec: 7198,
      originSec: 0,
      mediaDurationSec: 7200,
      titleDurationSec: 7200,
      plan: "remux",
    }),
    false,
  );
});
