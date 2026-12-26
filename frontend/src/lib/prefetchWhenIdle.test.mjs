import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, test } from "node:test";
import { prefetchWhenIdle } from "./prefetchWhenIdle.ts";

afterEach(() => {
  delete globalThis.window;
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

test("the curator panel is loaded on demand and fetched ahead when idle", () => {
  const provider = readFileSync(
    new URL("../components/CuratorPanelProvider.tsx", import.meta.url),
    "utf8",
  );
  assert.doesNotMatch(provider, /import CuratorPanel from/);
  assert.match(provider, /lazyPage\(loadCuratorPanel\)/);
  assert.match(provider, /prefetchWhenIdle\(loadCuratorPanel\)/);
});
