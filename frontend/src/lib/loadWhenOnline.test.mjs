import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { loadWhenOnline } from "./loadWhenOnline.ts";

const saved = {};
let online;

beforeEach(() => {
  online = true;
  for (const [name, value] of [
    ["window", new EventTarget()],
    ["navigator", { get onLine() { return online; } }],
  ]) {
    saved[name] = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, value });
  }
});

afterEach(() => {
  for (const [name, descriptor] of Object.entries(saved)) {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor);
    else delete globalThis[name];
  }
});

test("a failure while online is passed on", async () => {
  await assert.rejects(
    loadWhenOnline(() => Promise.reject(new Error("gone"))),
    /gone/,
  );
});

test("a failure while offline waits for the server to answer, then reloads once", async () => {
  online = false;
  const calls = [];
  let reloaded;
  const reload = new Promise((resolve) => { reloaded = resolve; });
  let probes = 0;
  void loadWhenOnline(() => Promise.reject(new Error("offline")), {
    probe: async () => { calls.push("probe"); probes += 1; return probes > 1; },
    wait: async (ms) => { calls.push(ms); },
    reload: () => { calls.push("reload"); reloaded(); },
  });
  await new Promise((resolve) => setTimeout(resolve, 5));
  assert.deepEqual(calls, []);
  online = true;
  window.dispatchEvent(new Event("online"));
  await reload;
  assert.deepEqual(calls, ["probe", 2000, "probe", "reload"]);
});
