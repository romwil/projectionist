import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, test } from "node:test";
import { prefetchWhenIdle } from "./prefetchWhenIdle.ts";

let online = true;
// Node 20 has no navigator; later versions have one without onLine.
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  value: {
    get onLine() {
      return online;
    },
  },
});

afterEach(() => {
  delete globalThis.window;
  online = true;
});

/** A window that runs nothing until told to, with or without requestIdleCallback (Safari). */
function fakeWindow({ idle }) {
  const waiting = new Map();
  let next = 1;
  const add = (run) => {
    waiting.set(next, run);
    return next++;
  };
  const drop = (handle) => waiting.delete(handle);
  globalThis.window = idle
    ? { requestIdleCallback: add, cancelIdleCallback: drop }
    : { setTimeout: add, clearTimeout: drop };
  return () => [...waiting.values()].forEach((run) => run());
}

for (const idle of [true, false]) {
  const browser = idle ? "with idle callbacks" : "without idle callbacks";

  test(`fetches once the page is idle, not before, ${browser}`, () => {
    const goIdle = fakeWindow({ idle });
    let loads = 0;
    prefetchWhenIdle(async () => {
      loads += 1;
    });
    assert.equal(loads, 0);
    goIdle();
    assert.equal(loads, 1);
  });

  test(`cancelling stops the fetch, ${browser}`, () => {
    const goIdle = fakeWindow({ idle });
    let loads = 0;
    const cancel = prefetchWhenIdle(async () => {
      loads += 1;
    });
    cancel();
    goIdle();
    assert.equal(loads, 0);
  });
}

test("a failed fetch is left for the first real use to report", async () => {
  const goIdle = fakeWindow({ idle: true });
  let unhandled = null;
  const note = (reason) => {
    unhandled = reason;
  };
  process.on("unhandledRejection", note);
  prefetchWhenIdle(() => Promise.reject(new Error("offline")));
  goIdle();
  await new Promise((resolve) => setImmediate(resolve));
  process.off("unhandledRejection", note);
  assert.equal(unhandled, null);
});

test("nothing is fetched while offline: some browsers never retry a failed module", () => {
  const goIdle = fakeWindow({ idle: true });
  online = false;
  let loads = 0;
  prefetchWhenIdle(async () => {
    loads += 1;
  });
  goIdle();
  assert.equal(loads, 0);
});

test("the curator panel opens at once; its reply formatter is fetched ahead when idle", () => {
  const read = (name) => readFileSync(new URL(`../components/${name}`, import.meta.url), "utf8");
  assert.doesNotMatch(read("CuratorPanel.tsx"), /import MessageText from/);
  assert.match(read("CuratorPanelProvider.tsx"), /import CuratorPanel from/);
  assert.match(read("CuratorPanelProvider.tsx"), /prefetchWhenIdle\(loadMessageText\)/);
});
