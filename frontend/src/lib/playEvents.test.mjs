import assert from "node:assert/strict";
import test from "node:test";

import {
  createFirstFrameGate,
  createLatencyTracker,
  createPlayEventLog,
  createPlayedMeter,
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

test("wrong start is more than 2 s from the requested point", () => {
  assert.equal(isWrongStart({ expectedMs: 0, actualMs: 1900 }), false);
  assert.equal(isWrongStart({ expectedMs: 0, actualMs: 2500 }), true);
  assert.equal(isWrongStart({ expectedMs: 600000, actualMs: 0 }), true);
  assert.equal(isWrongStart({ expectedMs: 600000, actualMs: 601500 }), false);
});

test("two starts on the same session id give two first_frame claims", () => {
  let t = 1000;
  const gate = createFirstFrameGate(() => t);
  t = 1500;
  const first = gate.claim("s1", 1000, 600000);
  assert.equal(first.ttffMs, 500);
  assert.equal(gate.claim("s1", 1000, 600000), null);
  t = 9000;
  gate.restart();
  t = 9400;
  const second = gate.claim("s1", 1000, 0);
  assert.equal(second.ttffMs, 400);
  assert.equal(second.expectedMs, 0);
  assert.equal(gate.claim("s1", 1000, 0), null);
});
