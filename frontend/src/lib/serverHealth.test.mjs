import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it } from "node:test";

import {
  isFrontDoorRefusal,
  backoffDelay,
  formatLastSeen,
  formatRetryCountdown,
  getLastSeenAt,
  getServerState,
  isServerDownStatus,
  markServerDown,
  markServerUp,
  noteServerSeen,
  markSignInNeeded,
  noteServerTrouble,
  probeServer,
  probeServerHealth,
  resetServerState,
  retryStatus,
  subscribeServerState,
} from "./serverHealth.ts";

describe("server health", () => {
  beforeEach(() => resetServerState());

  it("backs off 2 → 4 → 8 → 15 s and stays at 15", () => {
    assert.deepEqual([0, 1, 2, 3, 4, 9].map(backoffDelay), [2000, 4000, 8000, 15000, 15000, 15000]);
  });

  it("says when it tries again and how often it has tried", () => {
    assert.equal(retryStatus(4, 3), "Trying again in 4 s · tried 3 times");
    assert.equal(retryStatus(1.2, 1), "Trying again in 2 s · tried once");
    assert.equal(retryStatus(0, 2), "Trying again now · tried 2 times");
  });

  it("formats retry countdowns and last-seen timestamps for Brand v2 chrome", () => {
    assert.equal(formatRetryCountdown(8), "0:08");
    assert.equal(formatRetryCountdown(1.2), "0:02");
    assert.equal(formatRetryCountdown(15), "0:15");
    assert.equal(formatRetryCountdown(0), "0:00");
    const sample = new Date(2026, 11, 10, 9, 5, 0).getTime();
    assert.equal(formatLastSeen(sample), "09:05");
    noteServerSeen(sample);
    assert.equal(getLastSeenAt(), sample);
  });

  it("treats proxy errors as the server being down, not client errors", () => {
    assert.deepEqual([502, 503, 504].map(isServerDownStatus), [true, true, true]);
    assert.deepEqual([400, 401, 404, 500].map(isServerDownStatus), [false, false, false, false]);
  });

  it("goes ok → checking → down → ok and tells subscribers", () => {
    const seen = [];
    const off = subscribeServerState(() => seen.push(getServerState()));
    noteServerTrouble();
    noteServerTrouble();
    markServerDown();
    noteServerTrouble();
    markServerUp();
    off();
    assert.deepEqual(seen, ["checking", "down", "ok"]);
  });
});

describe("telling a sign-in page in front from a server that is down", () => {
  const realFetch = globalThis.fetch;
  beforeEach(() => resetServerState());
  afterEach(() => {
    globalThis.fetch = realFetch;
  });
  const answer = (response) => {
    const calls = [];
    globalThis.fetch = async (url, options) => {
      calls.push(options);
      if (response instanceof Error) throw response;
      return response;
    };
    return calls;
  };

  it("does not follow a redirect: health never redirects by itself", async () => {
    const calls = answer({ ok: false, status: 0, type: "opaqueredirect" });
    assert.equal(await probeServer(), "signin");
    assert.equal(calls[0].redirect, "manual");
    assert.equal(await probeServerHealth(), false);
  });

  it("reads a refusal as a sign-in page: health is open to everyone", async () => {
    for (const status of [401, 403]) {
      answer({ ok: false, status, type: "basic" });
      assert.equal(await probeServer(), "signin");
    }
  });

  it("still calls a broken or silent server down, and a good answer up", async () => {
    answer({ ok: false, status: 503, type: "basic" });
    assert.equal(await probeServer(), "down");
    answer(new TypeError("Failed to fetch"));
    assert.equal(await probeServer(), "down");
    answer({ ok: true, status: 200, type: "basic" });
    assert.equal(await probeServer(), "up");
  });

  it("stays on sign-in until the server answers again", () => {
    noteServerTrouble();
    markSignInNeeded();
    noteServerTrouble();
    assert.equal(getServerState(), "signin");
    markServerUp();
    assert.equal(getServerState(), "ok");
  });
});

it("only a refusal that isn't Projectionist's own points at a sign-in page in front", () => {
  const answer = (status, type) => ({ status, headers: new Headers(type ? { "content-type": type } : {}) });
  assert.equal(isFrontDoorRefusal(answer(401, "text/html")), true);
  assert.equal(isFrontDoorRefusal(answer(403, "")), true);
  assert.equal(isFrontDoorRefusal(answer(401, "application/json")), false);
  assert.equal(isFrontDoorRefusal(answer(404, "text/html")), false);
});
