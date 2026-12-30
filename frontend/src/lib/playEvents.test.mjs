import assert from "node:assert/strict";
import test from "node:test";

import {
  createFirstFrameGate,
  createLatencyTracker,
  markFallback,
  fallbackReasonCode,
  createPlayEventLog,
  createPlayedMeter,
  isAdvancing,
  isWrongStart,
} from "./playEvents.ts";

function harness(extra = {}) {
  const posts = [];
  const beacons = [];
  const listeners = {};
  const win = {
    addEventListener: (n, f) => (listeners[n] = f),
    removeEventListener: (n) => delete listeners[n],
  };
  let t = 1_000_000;
  const now = () => t;
  const log = createPlayEventLog({
    sessionId: "s1",
    ratingKey: "rk",
    path: "engine",
    profileId: "p1",
    post: async (events) => posts.push(events),
    beacon: (events) => (beacons.push(events), true),
    win,
    now,
    flushEveryMs: 1e9,
    ...extra,
  });
  return { log, posts, beacons, listeners, tick: (ms) => (t += ms), now };
}

test("flushes at 20 events", () => {
  const { log, posts } = harness();
  for (let i = 0; i < 19; i++) log.mark("seek", 10);
  assert.equal(posts.length, 0);
  log.mark("seek", 10);
  assert.equal(posts.length, 1);
  assert.equal(posts[0].length, 20);
  log.close();
});

test("pagehide uses sendBeacon and marks stop on a real exit", () => {
  const { log, posts, beacons, listeners } = harness({ stopDetail: () => ({ played_ms: 5 }) });
  log.mark("first_frame", 900);
  listeners.pagehide({ persisted: false });
  assert.equal(posts.length, 0);
  assert.equal(beacons.length, 1);
  assert.deepEqual(beacons[0].map((e) => e.kind), ["first_frame", "stop"]);
  assert.equal(beacons[0][1].detail.played_ms, 5);
  log.close();
});

test("a persisted pagehide does not stop the session", () => {
  const { log, beacons, listeners } = harness();
  log.mark("seek", 5);
  listeners.pagehide({ persisted: true });
  assert.deepEqual(beacons[0].map((e) => e.kind), ["seek"]);
  log.close();
});

test("each event has a unique event_id and the contract fields", () => {
  const { log, posts } = harness();
  log.mark("seek", 12.6, { a: 1 });
  log.mark("seek", 5);
  log.close();
  const [a, b, stop] = posts[0];
  assert.notEqual(a.event_id, b.event_id);
  assert.equal(a.value_ms, 13);
  assert.equal(a.client, "web");
  assert.equal(a.path, "engine");
  assert.equal(a.at, 1000);
  assert.equal(a.profile_id, "p1");
  assert.equal(stop.kind, "stop");
});

test("stop is sent once", () => {
  const { log, posts } = harness();
  log.stop();
  log.close();
  assert.equal(posts[0].filter((e) => e.kind === "stop").length, 1);
});

test("a failing post is dropped without throwing", async () => {
  const { log } = harness({ post: async () => { throw new Error("down"); } });
  log.mark("seek", 1);
  assert.doesNotThrow(() => log.flush());
  log.close();
  const sync = harness({ post: () => { throw new Error("sync"); } });
  sync.log.mark("seek", 1);
  assert.doesNotThrow(() => sync.log.flush());
  sync.log.close();
  await new Promise((r) => setTimeout(r, 0));
});

test("seek latency is seeking to seeked", () => {
  let t = 0;
  const marks = [];
  const tr = createLatencyTracker({ mark: (k, v) => marks.push([k, v]) }, () => t);
  tr.seeking();
  t = 420;
  tr.seeked();
  assert.deepEqual(marks, [["seek", 420]]);
  tr.seeked();
  assert.equal(marks.length, 1);
});

test("stall is waiting to playing, ignored under 250 ms", () => {
  let t = 0;
  const marks = [];
  const tr = createLatencyTracker({ mark: (k, v) => marks.push([k, v]) }, () => t);
  tr.waiting();
  t = 200;
  tr.playing();
  assert.equal(marks.length, 0);
  t = 1000;
  tr.waiting();
  t = 1600;
  tr.playing();
  assert.deepEqual(marks, [["stall", 600]]);
  tr.waiting();
  tr.seeking();
  t = 5000;
  tr.playing();
  assert.equal(marks.length, 1);
});

test("played meter counts wall time while playing only", () => {
  let t = 0;
  const m = createPlayedMeter(() => t);
  m.playing();
  t = 1000;
  m.paused();
  t = 9000;
  m.playing();
  t = 9500;
  assert.equal(m.playedMs(), 1500);
});

test("a skip inside the buffer keeps the played time counting", () => {
  let t = 0;
  const m = createPlayedMeter(() => t);
  const video = { paused: false, ended: false, readyState: 4 };
  m.playing();
  t = 1000;
  m.paused(); // seeking
  t = 1300;
  if (isAdvancing(video)) m.playing(); // seeked; no "playing" event follows
  t = 61_300;
  assert.equal(m.playedMs(), 61_000);
  assert.equal(isAdvancing({ ...video, paused: true }), false);
  assert.equal(isAdvancing({ ...video, readyState: 1 }), false);
});

test("wrong start is more than 2 s from the requested point", () => {
  assert.equal(isWrongStart({ expectedMs: 0, actualMs: 1900 }), false);
  assert.equal(isWrongStart({ expectedMs: 0, actualMs: 2500 }), true);
  assert.equal(isWrongStart({ expectedMs: 600000, actualMs: 0 }), true);
  assert.equal(isWrongStart({ expectedMs: 600000, actualMs: 601500 }), false);
});

test("a stale frame after Start over logs nothing; the real frame logs without wrong_start", () => {
  let t = 1000;
  const gate = createFirstFrameGate(() => t, 8000);
  assert.ok(gate.claim("s1", 1000, 600000, 600000));
  t = 9000;
  gate.restart();
  t = 9005;
  assert.equal(gate.claim("s1", 1000, 0, 600000), null);
  t = 9400;
  const real = gate.claim("s1", 1000, 0, 300);
  assert.equal(real.ttffMs, 400);
  assert.equal(isWrongStart({ expectedMs: real.expectedMs, actualMs: 300 }), false);
  assert.equal(gate.claim("s1", 1000, 0, 400), null);
});

test("a seeked after Start over lets the frame through", () => {
  let t = 0;
  const gate = createFirstFrameGate(() => t, 8000);
  gate.restart();
  assert.equal(gate.claim("s1", 0, 0, 500000), null);
  gate.noteSeeked();
  assert.ok(gate.claim("s1", 0, 0, 500000));
});

test("no seeked and no near-0 frame before the timeout logs the real position as wrong", () => {
  let t = 0;
  const gate = createFirstFrameGate(() => t, 8000);
  gate.restart();
  t = 7999;
  assert.equal(gate.claim("s1", 0, 0, 500000), null);
  t = 8000;
  const late = gate.claim("s1", 0, 0, 500000);
  assert.equal(late.ttffMs, 8000);
  assert.equal(isWrongStart({ expectedMs: late.expectedMs, actualMs: 500000 }), true);
});

test("after a consumed Start over a new session id uses its own expected position and ttff base", () => {
  let t = 0;
  const gate = createFirstFrameGate(() => t, 8000);
  gate.restart();
  t = 100;
  gate.claim("s1", 0, 0, 0);
  t = 50_000;
  const next = gate.claim("s2", 49_000, 600000, 600000);
  assert.equal(next.expectedMs, 600000);
  assert.equal(next.ttffMs, 1000);
});

test("a restart seek is timed from the commit to the first picture, once", () => {
  let t = 0;
  const marks = [];
  const tr = createLatencyTracker({ mark: (k, v) => marks.push([k, v]) }, () => t);
  tr.restartBegin();
  t = 300;
  tr.restartBegin(); // a second scrub step keeps the first commit
  tr.seeking();
  t = 900;
  tr.seeked(); // the element's own pair must not log it again
  assert.deepEqual(marks, []);
  t = 2500;
  tr.playing();
  assert.deepEqual(marks, [["seek", 2500]]);
  tr.playing();
  assert.equal(marks.length, 1);
  // after the restart finishes, an in-buffer seek logs normally
  tr.seeking();
  t = 2600;
  tr.seeked();
  assert.deepEqual(marks[1], ["seek", 100]);
});

test("markFallback records the reason and never throws", () => {
  const marks = [];
  markFallback({ mark: (k, v, d) => marks.push([k, v, d]) }, "engine_failed");
  assert.deepEqual(marks, [["fallback", null, { reason: "engine_failed" }]]);
  markFallback({ mark: (k, v, d) => marks.push([k, v, d]) }, "Engine session was not ready within 8 seconds");
  assert.deepEqual(marks[1], [
    "fallback",
    null,
    { reason: "engine_not_ready", message: "Engine session was not ready within 8 seconds" },
  ]);
  assert.equal(fallbackReasonCode("Engine session made no progress for 5 seconds"), "engine_no_progress");
  assert.equal(fallbackReasonCode("Engine session failed before the first frame: boom"), "engine_failed");
  assert.equal(fallbackReasonCode("whatever"), "other");
  markFallback({ mark: () => { throw new Error("x"); } }, "r");
  markFallback(null, "r");
});

test("reset drops a pending stall, seek and restart so a new session never logs them", () => {
  let t = 0;
  const marks = [];
  const tr = createLatencyTracker({ mark: (k, v) => marks.push([k, v]) }, () => t);
  tr.waiting();
  tr.reset();
  t = 2000;
  tr.playing();
  tr.seeking();
  tr.reset();
  t = 3000;
  tr.seeked();
  tr.restartBegin();
  tr.reset();
  t = 4000;
  tr.playing();
  tr.pictureReady();
  assert.deepEqual(marks, []);
});

test("a restart seek made while paused ends when the picture is ready, once", () => {
  let t = 0;
  const marks = [];
  const tr = createLatencyTracker({ mark: (k, v) => marks.push([k, v]) }, () => t);
  tr.restartBegin();
  t = 1200;
  tr.pictureReady();
  assert.deepEqual(marks, [["seek", 1200]]);
  t = 90_000; // the user presses play much later
  tr.playing();
  assert.equal(marks.length, 1);
});
